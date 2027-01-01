"""3차 상담 배분표(consult_v3) 테스트. 모두 가상 성분 · 가상 논문으로 메모리에서만 만든다."""

from __future__ import annotations

import copy
import json
import random
import re
from collections import Counter

import pytest

from sllm import consult_v3 as c
from sllm import literature_v3 as lit3
from sllm import train_data_v3 as td3


@pytest.fixture(scope="module")
def built():
    plan, recs, pools = c.dry_run()
    return plan, recs, pools


def test_plan_passes_validator():
    plan = {s: c.expand(s) for s in c.SPLITS}
    assert c.validate_plan(plan) == []
    train, test = (c.plan_stats(plan[s]) for s in c.SPLITS)
    assert (train["n"], test["n"]) == (216, 24)
    assert train["targets"] + test["targets"] == 326
    assert train["distractors"] + test["distractors"] == 34
    assert train["defer"] + test["defer"] == 16


def test_plan_is_deterministic():
    a, b = c.expand("train"), c.expand("train")
    assert [x.__dict__ for x in a] == [x.__dict__ for x in b]


def test_split_modes_match_mixed_v3():
    modes = c.split_modes()
    for b, mix in c.MIXED_V3.items():
        for m, n in mix.items():
            assert modes["train"].get((b, m), 0) + modes["test"].get((b, m), 0) == n
    assert sum(modes["test"].values()) == 24


def test_subject_shape_quotas_per_split():
    for s in c.SPLITS:
        tps = [p for j in c.expand(s) for p in j.papers]
        want = c._quota(c.SUBJECT_SHARE, len(tps))
        assert Counter(p.subject for p in tps) == Counter(want)
        assert Counter(p.shape for p in tps) == Counter(c._quota(c.SHAPE_SHARE, len(tps)))
        counts = Counter(p.effect for p in tps)
        assert max(counts.values()) - min(counts.values()) <= 2


def test_full_rows_have_human_or_empty_subject():
    for s in c.SPLITS:
        for j in c.expand(s):
            assert not c._job_problems(j), c._job_problems(j)


def test_dry_run_passes_all_checks(built):
    plan, recs, pools = built
    records = recs["train"] + recs["test"]
    for s in c.SPLITS:
        for r, j in zip(recs[s], plan[s], strict=True):
            assert c.conformance(r, j) == [], r["id"]
    assert td3.check_dataset(records, pools) == []
    assert not [x for x in td3.run_checks(records) if any(x["checks"].values())]


def test_no_side_opener_and_defer_only_in_defer_rows(built):
    _plan, recs, _pools = built
    for r in recs["train"] + recs["test"]:
        answer = r["messages"][-1]["content"]
        assert " 쪽에서는" not in answer and not answer.startswith("피지 쪽")
        if r["behavior"] not in td3.DEFER_BEHAVIORS:
            assert "[근거 부족]" not in answer


def test_class_diff_branches(built):
    _plan, recs, _pools = built
    seen = Counter()
    for r in recs["train"] + recs["test"]:
        if r["behavior"] != "consult_class_diff":
            continue
        cd = r["meta"]["class_diff"]
        answer = r["messages"][-1]["content"]
        line = f"질문한 {cd['question_item']} 결과는 받은 자료에 없어요."
        seen[cd["branch"]] += 1
        assert "효능 분류" not in answer
        assert cd["words_version"] == c.CLASS_WORDS_VERSION
        if cd["branch"] == "나":
            assert answer.count(line) == 1 and answer.index(line) > answer.index("[F")
            assert td3.answer_mode(r) == "일부만 답하기"
        else:
            assert "결과는 받은 자료에 없" not in answer
            assert td3.answer_mode(r) == "전부 답하기"
    assert seen == {"가": 16, "나": 8}


def test_class_diff_questions_do_not_flip_meaning(built):
    _plan, recs, _pools = built
    for r in recs["train"]:
        if r["behavior"] == "consult_class_diff":
            q = r["meta"]["question"]
            assert f"{r['meta']['class_diff']['question_item']}에" in q


def test_new_checks_catch_bad_class_diff(built):
    _plan, recs, _pools = built
    rec = next(r for r in recs["train"] if r["behavior"] == "consult_class_diff"
               and r["meta"]["class_diff"]["branch"] == "나")  # fmt: skip
    word = rec["meta"]["class_diff"]["question_item"]
    line = f"질문한 {word} 결과는 받은 자료에 없어요."
    bad = copy.deepcopy(rec)
    body = bad["messages"][-1]["content"].replace(line, "").strip()
    bad["messages"][-1]["content"] = f"{line} {body}"
    assert any("앞" in p for p in c.new_checks(bad))
    bad2 = copy.deepcopy(rec)
    bad2["messages"][-1]["content"] = "[근거 부족] " + rec["messages"][-1]["content"]
    assert any("[근거 부족]" in p for p in c.new_checks(bad2))
    bad3 = copy.deepcopy(rec)
    bad3["messages"][-1]["content"] += " 효능 분류로는 좋아요."
    assert any("효능 분류" in p for p in c.new_checks(bad3))


def test_partial_regeneration_keeps_other_jobs(built):
    """단어 분류가 바뀌면 그 단어가 든 일만 다시 만든다: 일마다 난수가 고정이라 한 일만
    따로 만들어도 전체에서 만든 것과 같다(Codex S69)."""
    plan, recs, pools = built
    k, job = next((k, j) for k, j in enumerate(plan["train"])
                  if j.behavior == "consult_class_diff")  # fmt: skip
    again = c.build_jobs([job], pools["train"])[0]
    assert again["messages"] == recs["train"][k]["messages"]
    assert again["id"] == recs["train"][k]["id"]


def test_profile_rule_v3_unrelated_not_cited(built):
    _plan, recs, pools = built
    rec = next(r for r in recs["train"] if r["meta"]["job"]["profile_related"] is False)
    assert td3.check_dataset([rec], pools) == []
    prof = next(f for f in rec["meta"]["profiles"]
                if f["ingredient_id"] in rec["meta"]["asked_ingredient_ids"])  # fmt: skip
    assert prof["fact_id"] not in rec["meta"]["expected"]["used_fact_ids"]
    old = copy.deepcopy(rec)
    del old["meta"]["plan_version"]  # r4까지의 규칙이면 인용해야 한다
    assert any("성분 소개" in p for p in td3.check_dataset([old], pools))


def test_sources_are_mixed(built):
    _plan, recs, _pools = built
    st = c.record_stats(recs["train"])
    total = sum(st["sources"].values())
    assert 0.45 < st["sources"]["numeric8"] / total < 0.65
    assert 0.25 < st["sources"]["doi_hex"] / total < 0.45
    assert td3._SOURCE_MIX_ON is False  # 만든 뒤에는 원래대로


def test_cmp_pair_uses_same_comparison():
    m = lit3.MEASURES[("미백", "사람")][0]
    good = lit3.result_text(random.Random(1), m, "사람", "좋아짐", {"cmp": "pair"})
    nd = lit3.result_text(random.Random(2), m, "사람", "차이 없음", {"cmp": "pair", "sig": False})
    assert good["card"].startswith("위약군보다") or good["style"] == "fromto"
    assert "위약군과 비교해" in nd["card"]


def test_sample_pick_covers_groups():
    jobs = c.expand("train")
    picked = c.pick_sample(jobs, 40)
    assert len(picked) == 40 and all(j.split == "train" for j in picked)
    groups = {(j.behavior, j.variant, j.cards, j.mode, j.branch) for j in jobs}
    assert groups <= {(j.behavior, j.variant, j.cards, j.mode, j.branch) for j in picked}
    pair = [j for j in picked if j.pair]
    assert len(pair) >= 2 and len({j.pair for j in pair}) < len(pair)


def test_cli_requires_sample_flag():
    with pytest.raises(SystemExit):
        c.main([])


def test_conflict_head_cites_only_clashing_papers(built):
    """1/1 사용자: 엇갈림 결론 문장은 엇갈린 논문만 인용한다(3건이면 동물 · 세포 결과는 뺀다)."""
    _plan, recs, _pools = built
    three = [r for r in recs["train"] if r["meta"]["job"]["mix"] == "same"
             and len(r["meta"]["papers"]) == 3]  # fmt: skip
    assert three
    for r in three:
        head = r["messages"][-1]["content"].split(".")[0]
        assert len(re.findall(r"\[F\d+\]", head)) == 2
    bad = copy.deepcopy(three[0])
    ids = [p["fact_id"] for p in bad["meta"]["papers"]]
    answer = bad["messages"][-1]["content"]
    first, rest = answer.split(".", 1)
    bad["messages"][-1]["content"] = (
        "연구마다 결과가 달라서 확정하기 어려워요 "
        + "".join(f"[{x}]" for x in sorted(ids))
        + "."
        + rest
    )
    assert any("'연구마다' 문장 인용" in p for p in c.new_checks(bad))
    del first


def test_cell_names_in_sentence_use_parentheses(built):
    """1/1 사용자: 문장 안은 "사람 각질형성세포(HaCaT)에", 괄호 나열형(… · …)은 그대로."""
    _plan, recs, _pools = built
    answers = [r["messages"][-1]["content"] for r in recs["train"] + recs["test"]]
    assert not [a for a in answers if re.search(r"세포, [^ ·)]+에 ", a)]
    assert any(re.search(r"세포\([^)]+\)에 ", a) for a in answers)
    assert lit3.cell_in_sentence("사람 각질형성세포, HaCaT") == "사람 각질형성세포(HaCaT)"


def test_oil_named_ingredient_has_no_oil_form(built):
    _plan, recs, _pools = built
    for r in recs["train"] + recs["test"]:
        text = r["messages"][-1]["content"] + json.dumps(r["meta"]["facts"], ensure_ascii=False)
        assert "오일 오일" not in text and "오일, 오일" not in text
    for seed in range(200):
        dose = lit3.dose_text(random.Random(seed), "사람", [], {"dose": "partial"}, "예나텔오일")
        assert dose["form"] != "오일"


def test_writes_use_lf_newlines():
    """Windows에서도 r4 파일처럼 \\n으로 쓴다(텍스트 모드 기본값은 \\r\\n)."""
    import inspect

    src = inspect.getsource(c)
    opens = re.findall(r'\.open\("x"[^)]*\)', src)
    assert opens and all('newline="\\n"' in o for o in opens)
