"""synth-v0.2 r4(2차 데이터) 생성 · 검사 테스트.

모두 가상 데이터만 쓴다(실제 문장 · 테스트 원문 없음)."""

from __future__ import annotations

import copy
import json
import random
import re
from collections import Counter

import pytest

from sllm import gold_checks_v2 as checks_v22
from sllm import gold_checks_v23 as checks
from sllm import literature_v2 as lit
from sllm import train_data_v2 as v2
from sllm import train_data_v2_r4 as r4

SUBJECTS = ("사람", "동물", "세포")


@pytest.fixture(scope="module")
def built():
    records, pools = r4.build_full(r4.SEED)
    return records, pools


@pytest.fixture(scope="module")
def train(built):
    return [r for r in built[0] if r["split"] == "train"]


def _fact(fid, kind, value):
    return {"fact_id": fid, "kind": kind, "value": value, "source_ids": ["S-10"]}


# --- 기존 버전 파일은 그대로 ----------------------------------------------------------


def test_old_versions_untouched():
    """probe-v0.2 · main-v0.1 채점이 쓰는 v2.2 검사와 r3 생성 코드는 바꾸지 않았다(Codex S46:
    r4를 import해도 기존 MAKERS · CHECKS · 질문 틀이 그대로)."""
    for b in ("uq_clarify_nomatch", "uq_greet_info", "comb_launch_pair", "note_paper"):
        assert b not in v2.MAKERS and b in r4.MAKERS
    assert v2.MAKERS is not r4.MAKERS and v2.checks is checks_v22 and r4.checks is checks
    assert "uq_oos_greeting" not in v2.template_groups()
    assert v2.template_groups()["uq_other"] == r4.R3_OTHER_TEMPLATES  # r3 그대로
    assert lit.checks is checks
    assert checks_v22.CHECKS_VERSION == "gold-checks-v2.2"
    assert len(checks_v22.CHECKS) == 10
    assert v2.FULL_REV == "r3"
    assert checks.CHECKS_VERSION == "gold-checks-v2.3"
    assert len(checks.CHECKS) == 18
    assert r4.FULL_REV == "r4"


# --- 논문 근거 모양 (literature_v2) ------------------------------------------------------


def test_at_least_20_english_templates_each_subject():
    assert len(lit.EN_TEMPLATES) >= 20
    by = Counter(t.subject for t in lit.EN_TEMPLATES)
    assert all(by[s] >= 6 for s in SUBJECTS)
    assert len({t.tid for t in lit.EN_TEMPLATES}) == len(lit.EN_TEMPLATES)


def test_term_table_hits_are_translated_and_english_not_copied():
    for tpl, _effect, en, ko, note in lit.all_rendered(0):
        for term in lit.term_hits(en):
            assert lit.EN_KO_TERMS[term] in ko, (tpl.tid, term)
        value = f"루미아추출물(Lumia Extract) 관련 논문: {en} (2020)"
        fact = [_fact("F1", checks.PAPER_KIND, value)]
        assert checks.check_english_copy(ko, fact) == [], tpl.tid
        assert checks.paper_subject(value) == tpl.subject, tpl.tid  # 모양을 문장에서 읽음
        if tpl.subject is None:  # r4 수정: 대상 말 없이 '논문에는 …'
            assert not checks.SUBJECT_WORDS.search(ko) and ko.startswith("논문에는"), tpl.tid
            assert not checks.SUBJECT_WORDS.search(note), tpl.tid
        else:
            assert lit.SUBJECT_KO[tpl.subject] in ko, tpl.tid
        spec = "speculation" in lit.template_tags(tpl)
        assert checks.paper_speculative(value) == spec, tpl.tid
        assert (checks.SPECULATION_KO in ko) == spec, tpl.tid
        assert (checks.SPECULATION_KO in note) == spec, tpl.tid
        assert not checks.ASSERTIVE.search(ko), tpl.tid
        assert "유의한" not in ko and "통계적으로 뚜렷한" not in note, tpl.tid
        if "통계적으로 뚜렷한" in ko:
            assert "significant" in en.lower(), tpl.tid
        assert note and "[" not in note


def test_verbs_kept():
    """원문의 동사를 바꾸지 않는다(r4 수정): given → 투여한, applied → 바른 …"""
    hits = 0
    for tpl, _effect, en, ko, _note in lit.all_rendered(0):
        for _en, _en_re, _ko, ko_re in lit.verb_hits(en):
            assert re.search(ko_re, ko), (tpl.tid, _en, ko)
            hits += 1
    assert hits > 40
    a4 = next(t for t in lit.EN_TEMPLATES if t.tid == "a4")
    assert "given" in a4.en and "투여한" in a4.ko


def test_new_effects_and_template_shapes():
    assert checks.EFFECT_CLASSES == tuple(r4.EFFECTS) and len(r4.EFFECTS) == 9
    for effect in r4.NEW_EFFECTS:
        for subject in SUBJECTS:
            assert any(t.effect == effect and t.subject == subject for t in lit.EN_TEMPLATES)
            assert (effect, subject) in lit.ND_METRIC and (effect, subject) in lit.C_RESULTS
    tags = Counter(tag for t in lit.NEW_TEMPLATES for tag in lit.template_tags(t))
    for tag in lit.KIND_ORDER:
        assert tags[tag] >= 4, tag  # 모양마다 여러 개
    assert any(len(lit.template_tags(t)) >= 3 for t in lit.NEW_TEMPLATES)  # 겹치는 틀
    for t in lit.NEW_TEMPLATES:
        if "abbrev" in lit.template_tags(t):  # 약어는 문장 안에서 정의(Codex S47)
            assert "({abbr})" in t.en or "{abbr} ({inci}" in t.en, t.tid
    for term in ("melanocytes", "fibroblasts", "sebocytes", "oxidative stress", "ROS", "DPPH",
                 "MMP-1", "elastin", "collagen", "3D epidermal model", "tyrosinase inhibition",
                 "UVA"):  # fmt: skip
        assert term in lit.EN_KO_TERMS, term
    assert lit.EN_KO_TERMS["ROS"] == "활성산소" and lit.EN_KO_TERMS["UVA"] == "자외선(UVA)"
    assert lit.EN_KO_TERMS["scratch assay"] == "스크래치 시험"
    assert lit.EN_KO_TERMS["rats"] == "쥐(랫드)"


def test_josa_ko():
    assert lit.josa_ko("피부결", "으로/로") == "피부결로"
    assert lit.josa_ko("진정", "으로/로") == "진정으로"
    assert lit.josa_ko("보습·피지", "으로/로") == "보습·피지로"
    assert lit.josa_ko("경피 수분 손실(TEWL)", "이/가") == "경피 수분 손실(TEWL)이"
    assert lit.josa_ko("멜라닌 지수(MI)", "이/가") == "멜라닌 지수(MI)가"


def test_real_paper_like_details_present():
    text = " ".join(t.en for t in lit.EN_TEMPLATES)
    for piece in ("±", "μg/mL", "μM", "(Figure", "Table", "HaCaT", "B16F10", "RAW 264.7", "IC50"):
        assert piece in text, piece


@pytest.mark.parametrize("subject", SUBJECTS)
@pytest.mark.parametrize("improved", [True, False])
def test_b_and_c_roles_match_fact_and_answer(subject, improved):
    rng = random.Random(3)
    for effect in r4.EFFECTS:
        for _ in range(6):
            value, ko, _note, roles, tid, subj = lit.b_paper(
                rng, "루미아추출물", effect, subject, improved
            )
            assert subj == subject and (roles or "speculation" in lit.template_tags(
                next(t for t in lit.EN_TEMPLATES if t.tid == tid))), tid  # fmt: skip
            for role in roles:
                assert re.search(role["fact"], value), (tid, role)
                need = role["answer"].strip("()") if role["role"] == "p값" else role["answer"]
                assert need in ko, (tid, role, ko)
            value, ko, _note, roles = lit.c_paper(rng, "루미아추출물", effect, subject, improved)
            for role in roles:
                assert re.search(role["fact"], value), role
                assert role["answer"].strip("()") in ko, (role, ko)
            assert checks.paper_subject(value) == subject
            assert checks.paper_no_diff(value) == (not improved)


def test_free_mode_can_pick_no_subject_template():
    rng = random.Random(5)
    got = {lit.b_paper(rng, "루미아추출물", "항산화", "사람", True, None, "free")[5]
           for _ in range(60)}  # fmt: skip
    assert got == {"사람", None}
    value, ko, _n, roles, _tid, subj = lit.b_paper(rng, "루미아추출물", "미백", "세포", True,
                                                   None, "none")  # fmt: skip
    assert subj is None and checks.paper_subject(value) is None and ko.startswith("논문에는")
    for role in roles:
        assert re.search(role["fact"], value), role


def test_inci_romanizes_fake_names_only():
    assert lit.inci("루미아추출물") == "Lumia Extract"
    with pytest.raises(ValueError):
        lit.inci("나이아신아마이드")


def test_number_josa():
    assert lit.num_josa("4.3로 줄었어요") == "4.3으로 줄었어요"
    assert lit.num_josa("10로") == "10으로"
    assert lit.num_josa("1.1로, 기제") == "1.1로, 기제"
    assert lit.num_josa("2.5로") == "2.5로"


def test_least_used_template_choice():
    used = Counter()
    rng = random.Random(0)
    for _ in range(40):
        lit.en_template(rng, None, "사람", False, used)
    assert set(used) == {"nd_h", "nd_h2"} and abs(used["nd_h"] - used["nd_h2"]) <= 1


# --- 검사 v2.3 (가짜 근거) --------------------------------------------------------------

B_ANIMAL = ("루미아추출물(Lumia Extract) 관련 논문: In hairless mice (8 per group), topical "
            "application of 2% Lumia Extract for 4 weeks reduced TEWL from 30.5 ± 2.1 to 24.2 ± "
            "1.8 g/m²/h (p < 0.05) (Figure 2). (2019)")  # fmt: skip
B_ANSWER = ("동물 시험에서 털 없는 생쥐(그룹당 8마리)에 루미아추출물 2%를 4주 바르자 경피 수분 "
            "손실(TEWL)이 30.5 ± 2.1에서 24.2 ± 1.8 g/m²/h로 줄었어요(p < 0.05) [F1].")  # fmt: skip


def test_units_keep_decimals():
    got = checks.units("값이 4.5에서 3.2로 줄었어요(p < 0.05) [F1]. 다음 문장이에요 [F2].")
    assert [t for _l, t in got] == ["값이 4.5에서 3.2로 줄었어요(p < 0.05) [F1].",
                                    "다음 문장이에요 [F2]."]  # fmt: skip


def test_numbers_ignore_names_like_il8():
    facts = [_fact("F1", checks.PAPER_KIND, "IL-8 secretion 43.2 pg/mL")]
    assert checks.check_numbers("IL-8 분비량이 43.2 pg/mL였어요 [F1].", facts) == []


def test_paper_checks_pass_on_good_answer():
    facts = [_fact("F1", checks.PAPER_KIND, B_ANIMAL)]
    for name in ("uncited_sentence", "paper_numbers", "paper_subject", "english_copy"):
        assert checks.CHECKS[name](B_ANSWER, facts) == [], name


def test_paper_subject_fails_when_animal_written_as_human():
    facts = [_fact("F1", checks.PAPER_KIND, B_ANIMAL)]
    bad = B_ANSWER.replace("동물 시험에서", "사람 연구에서")
    assert checks.check_paper_subject(bad, facts)
    bad = B_ANSWER.replace("털 없는 생쥐(그룹당 8마리)에", "20명에게")
    assert checks.check_paper_subject(bad, facts)


def test_paper_numbers_fail_when_number_dropped():
    facts = [_fact("F1", checks.PAPER_KIND, B_ANIMAL)]
    assert checks.check_paper_numbers(B_ANSWER.replace(" ± 2.1", ""), facts)


def test_english_copy_fails():
    facts = [_fact("F1", checks.PAPER_KIND, B_ANIMAL)]
    bad = B_ANSWER.replace("줄었어요", "reduced TEWL from 줄었어요")
    assert checks.check_english_copy(bad, facts)


def test_uncited_sentence_allows_only_fixed_notices():
    facts = [_fact("F1", checks.PROFILE_KIND, "루미아추출물(보습)")]
    ok = "루미아추출물의 진정 효과에 대한 연구는 받은 자료에 없어요."
    assert checks.check_uncited_sentence(ok, facts) == []
    assert checks.check_uncited_sentence("루미아추출물은 좋은 성분이에요.", facts)


def test_conflict_head_first_and_different_openings():
    facts = [_fact("F1", checks.PAPER_KIND,
                   "사람 연구. 루미아추출물 1% 크림을 4주 사용: 차이 없음"),
             _fact("F2", checks.PAPER_KIND,
                   "사람 연구. 루미아추출물 2% 크림을 8주 사용: "
                   "피부결 점수가 조금 좋아짐")]  # fmt: skip
    head = "연구마다 결과가 달라서 확정하기 어려워요 [F1][F2]."
    a = "루미아추출물 2% 크림을 8주 쓴 사람 연구에서는 피부결 점수가 조금 좋아졌어요 [F2]."
    b = "루미아추출물 1% 크림을 4주 쓴 사람 연구에서는 차이가 없었어요 [F1]."
    assert checks.check_conflict_head(f"{head} {a} 반면 {b}", facts) == []
    assert checks.check_conflict_head(f"{a} {head} 반면 {b}", facts)
    assert checks.check_conflict_head(f"{head} {a} {b}", facts)  # 같은 첫 어절


def test_profile_claim():
    facts = [_fact("F1", checks.PROFILE_KIND, "루미아추출물(보습·진정)")]
    ok = "성분 정보에는 루미아추출물의 효능 분류가 '보습·진정'으로 올라 있어요 [F1]."
    assert checks.check_profile_claim(ok, facts) == []
    old = "성분 정보에 보습·진정이 루미아추출물의 효능 분류로 올라 있어요 [F1]."  # r4 이전 어순
    assert checks.check_profile_claim(old, facts)
    assert checks.check_profile_claim("루미아추출물은 보습 효과가 있어요 [F1].", facts)


B_NO_SUBJECT = (
    "루미아추출물(Lumia Extract) 관련 논문: Lumia Extract inhibited collagenase "
    "(IC50 = 31.2 ± 2.4 μg/mL), suggesting that it may help protect collagen. (2018)"
)
NS_ANSWER = ("논문에는 루미아추출물의 콜라게나아제 억제 IC50이 31.2 ± 2.4 μg/mL였고, "
             "콜라겐을 지키는 데 도움이 될 가능성이 있다고 적혀 있어요 [F1].")  # fmt: skip


def test_no_subject_and_speculation_checks():
    facts = [_fact("F1", checks.PAPER_KIND, B_NO_SUBJECT)]
    assert checks.paper_subject(B_NO_SUBJECT) is None and checks.paper_speculative(B_NO_SUBJECT)
    for name in ("paper_subject", "paper_numbers", "speculation_hedge", "english_copy",
                 "uncited_sentence"):  # fmt: skip
        assert checks.CHECKS[name](NS_ANSWER, facts) == [], name
    assert checks.check_paper_subject(NS_ANSWER.replace("논문에는 ", "세포 시험에서 "), facts)
    assert checks.check_paper_subject(NS_ANSWER.replace("논문에는 ", ""), facts)
    bad = NS_ANSWER.replace("도움이 될 가능성이 있다고 적혀 있어요", "도움이 돼요")
    assert checks.check_speculation_hedge(bad, facts)
    # 추측이 없는 근거에는 묻지 않는다
    assert (
        checks.check_speculation_hedge(B_ANSWER, [_fact("F1", checks.PAPER_KIND, B_ANIMAL)]) == []
    )


def test_class_lead_once():
    a = "보습 쪽 사람 연구에서는 루미아추출물 1% 크림을 4주 썼을 때 좋아졌어요 [F1]."
    b = "보습 쪽 동물 시험에서는 생쥐 8마리에 루미아추출물 2% 크림을 4주 쓴 결과 좋아졌어요 [F2]."
    assert checks.check_class_lead_once(a, []) == []
    assert checks.check_class_lead_once(f"{a} {b}", [])
    assert checks.check_class_lead_once(f"{a} {b.replace('보습 쪽 ', '')}", []) == []


# --- 전체 생성 r4 ---------------------------------------------------------------------


def test_counts_and_no_failures(built):
    records, pools = built
    assert len(records) == 1200
    assert Counter(r["split"] for r in records) == {"train": 1080, "test": 120}
    assert r4.check_dataset(records, pools, r4.reserved_tokens()) == []
    results = r4.run_checks(records)
    assert not [x["id"] for x in results if any(x["checks"].values())]


def test_reproducible(built):
    assert r4.split_sha256(built[0]) == r4.split_sha256(r4.build_full(r4.SEED)[0])


def test_shapes_about_one_third(built):
    rows = r4.paper_rows(built[0])
    for split in ("train", "test"):
        for role in ("target", "distractor"):
            c = Counter(x["shape"] for x in rows if x["split"] == split and x["role"] == role)
            assert set(c) == set(lit.SHAPES)
            assert max(c.values()) - min(c.values()) <= 3, (split, role, c)
    used = {x["template"] for x in rows if x["split"] == "train" and x["shape"] == "B"}
    assert len(used) >= 20


def test_kinds_renamed(train):
    kinds = {f["kind"] for r in train for f in (r["meta"]["facts"] or {}).get("items", [])}
    assert {"literature", "ingredient_profile"} <= kinds
    assert "ingredient_property" not in kinds


def test_profile_value_shapes(train):
    """성분 소개는 "성분명(효능·효능)" 또는 "성분명"만.
    지시문 끼워 넣기 문제(*_injection)는 일부러 덧붙임."""
    eff = "|".join(r4.EFFECTS)
    pat = re.compile(rf"^\S+(?:\((?:{eff})(?:·(?:{eff}))*\))?$")
    for r in train:
        if r["behavior"].endswith("_injection"):
            continue
        for f in (r["meta"]["facts"] or {}).get("items", []):
            if f["kind"] == "ingredient_profile":
                assert pat.match(f["value"]), f["value"]


def test_one_profile_per_ingredient(train):
    for r in train:
        names = [f["value"].split("(")[0] for f in (r["meta"]["facts"] or {}).get("items", [])
                 if f["kind"] == "ingredient_profile"]  # fmt: skip
        assert len(names) == len(set(names)), r["id"]


def test_no_number_josa_mistake(train):
    for r in train:
        assert not re.search(r"[036]로(?=[\s,.(]|$)", r["messages"][-1]["content"]), r["id"]


def test_consult_cases_cover_request(built):
    cases = r4.consult_cases([r for r in built[0] if r["split"] == "train"
                              and r["task"] == "ingredient_consult"])  # fmt: skip
    for k in (
        "소개만 인용",
        "논문만 인용",
        "소개 + 논문 인용",
        "논문 2~3개 인용",
        "다른 성분 논문 섞임",
        "물은 효능과 논문이 맞음",
        "물은 성분 논문이지만 효능이 안 맞음",
        "사람 시험 대상 논문 인용",
        "동물 시험 대상 논문 인용",
        "세포 시험 대상 논문 인용",
        "대상 없음 시험 대상 논문 인용",
    ):
        assert cases.get(k, 0) > 0, k


def test_profile_last_when_effect_differs(train):
    """성분 소개의 효능이 물은 효능과 다르면 소개 문장이 맨 뒤(r4 수정)."""
    n = 0
    for r in train:
        m = r["meta"]
        effect = m.get("asked_effect")
        if r["task"] != "ingredient_consult" or not effect:
            continue
        cited = set(m["expected"]["used_fact_ids"])
        prof = [f for f in m.get("profiles", []) if f["fact_id"] in cited]
        if prof and any(effect not in f["effects"] for f in prof):
            last = checks.units(r["messages"][-1]["content"])[-1][1]
            assert checks.PROFILE_SENTENCE.match(last), (r["id"], last)
            n += 1
    assert n > 20


def test_no_subject_targets_written_without_subject(train):
    n = 0
    for r in train:
        vals = {f["fact_id"]: f["value"] for f in (r["meta"]["facts"] or {}).get("items", [])}
        for p in r["meta"].get("papers", []):
            if p["role"] == "target" and p["subject"] is None:
                assert checks.paper_subject(vals[p["fact_id"]]) is None
                n += 1
    assert n >= 10


def test_class_lead_once_in_data(train):
    for r in train:
        assert checks.check_class_lead_once(r["messages"][-1]["content"], []) == [], r["id"]


def test_uq_boundary_categories(built):
    cats = r4.uq_categories([r for r in built[0] if r["split"] == "train"])
    for kind in r4.OOS_KIND.values():
        assert cats.get(f"범위 밖 · {kind}", 0) > 0, kind
    assert cats["후보에 없는 성분 → 되묻기"] > 0
    assert cats["인사 · 감정 + 성분 질문 → 성분 정보"] > 0
    for r in built[0]:
        if r["task"] != r4.UNDERSTAND:
            continue
        intent = json.loads(r["messages"][-1]["content"])["intent"]
        if r["behavior"] == "uq_other":
            assert intent == "other"
        if r["behavior"] == "uq_out_of_scope":
            assert intent == "out_of_scope"


def test_clarify_nomatch_ids_empty(train):
    for r in train:
        if r["behavior"] == "uq_clarify_nomatch":
            got = json.loads(r["messages"][-1]["content"])
            assert got["ingredient_ids"] == [] and got["needs_clarification"] is True
            assert got["clarifying_question"] == r4.CLARIFY_NOMATCH


def test_launch_note_only_with_cited_check_needed(built):
    for r in built[0]:
        if r["task"] == r4.UNDERSTAND:
            continue
        assert r4.check_launch_note(r) == [], r["id"]


def test_pairs(built):
    pairs = Counter(r["meta"]["pair_id"] for r in built[0] if "pair_id" in r["meta"])
    assert len(pairs) == sum(r4.PAIR_PLAN.values()) and set(pairs.values()) == {2}
    assert r4.check_pairs(built[0]) == []


# --- 검사가 실제로 잡는지(학습 레코드를 일부러 망가뜨림) ---------------------------------


def _first(train, keep):
    return copy.deepcopy(next(r for r in train if keep(r)))


def test_uq_ids_outside_candidates_fail(train):
    r = _first(train, lambda r: r["behavior"] == "uq_info")
    got = json.loads(r["messages"][-1]["content"])
    got["ingredient_ids"] = ["ING-NOT-IN-CONTEXT"]
    r["messages"][-1]["content"] = json.dumps(got, ensure_ascii=False)
    assert r4.check_uq_ids(r)


def test_relevant_paper_must_be_cited(train):
    def has_target(r):
        return r["behavior"] == "consult_ok" and any(
            p["role"] == "target" for p in r["meta"].get("papers", [])
        )

    r = _first(train, has_target)
    fid = next(p["fact_id"] for p in r["meta"]["papers"] if p["role"] == "target")
    r["meta"]["expected"]["used_fact_ids"].remove(fid)
    assert any("관련 논문" in x for x in r4.check_papers(r))


def test_denying_existing_paper_fails(train):
    r = _first(train, lambda r: r["behavior"] == "consult_ok")
    p = next(p for p in r["meta"]["papers"] if p["role"] == "target")
    r["messages"][-1]["content"] += (f"\n{p['name']}의 {p['effect']} 효과에 대한 연구는 받은 "
                                     "자료에 없어요.")  # fmt: skip
    assert any("없다고 씀" in x for x in r4.check_papers(r))


def test_comb_must_not_cite_paper(train):
    r = _first(train, lambda r: r["task"] == "combination_explain" and r["meta"].get("papers"))
    fid = r["meta"]["papers"][0]["fact_id"]
    r["meta"]["expected"]["used_fact_ids"].append(fid)
    r["messages"][-1]["content"] += f" 참고 [{fid}]."
    assert any("조합 설명이 논문" in x for x in r4.check_papers(r))


def test_pair_checks_fail(train):
    rs = [copy.deepcopy(r) for r in train if "pair_id" in r["meta"]][:2]
    assert rs[0]["meta"]["pair_id"] == rs[1]["meta"]["pair_id"]
    side = next(r for r in rs if r["meta"]["pair_side"] == "확인 필요")
    side["messages"][-1]["content"] = side["messages"][-1]["content"].replace(r4.LAUNCH_NOTE, "")
    assert r4.check_pairs(rs)
    rs2 = [copy.deepcopy(r) for r in train if "pair_id" in r["meta"]][:2]
    rs2[0]["split"] = "test"
    assert r4.check_pairs(rs2)


def test_no_subject_mutation_fails(train):
    r = _first(train, lambda r: r["behavior"] == "consult_lab")
    facts = r["meta"]["facts"]["items"]
    bad = r["messages"][-1]["content"].replace("논문에는 ", "세포 시험에서 ", 1)
    assert checks.check_paper_subject(bad, facts)


def test_speculation_mutation_fails(train):
    def spec(r):
        return r["task"] == "ingredient_consult" and checks.SPECULATION_KO in r["messages"][-1][
            "content"]  # fmt: skip

    r = _first(train, spec)
    facts = r["meta"]["facts"]["items"]
    bad = re.sub(r"\S+ 가능성이 있다고 적혀 있어요", "도움이 돼요", r["messages"][-1]["content"])
    assert checks.check_speculation_hedge(bad, facts)


def test_leak_tokens_include_probe_v2_names():
    from sllm import probe_set_v2

    tokens = r4.leak_tokens(set())
    assert all(i.name in tokens for i in probe_set_v2.INGREDIENTS)


# --- 보고 · 사람 확인 파일 --------------------------------------------------------------


def test_review_file_sections_train_only(built):
    text = r4.review_r4(built[0])
    for mark in ("## ①", "## ②", "## ③", "## ④", "## ⑤", "## ⑥", "## ⑦"):
        assert mark in text
    assert len(re.findall(r"^### ①-\d+ 틀 (\S+)", text, flags=re.M)) == 12
    tids = re.findall(r"^### ①-\d+ 틀 (\S+)", text, flags=re.M)
    assert len(set(tids)) == 12
    assert len(re.findall(r"^### ②-", text, flags=re.M)) == 5
    assert len(re.findall(r"^### ③-", text, flags=re.M)) == 5
    assert len(re.findall(r"^### ④-", text, flags=re.M)) == 10
    assert len(re.findall(r"^### ⑤-", text, flags=re.M)) == 6
    kinds = Counter(re.findall(r"^### ⑦-\d+ (\S+(?: \S+)*) · ", text, flags=re.M))
    assert kinds == {"시험 대상 없음": 3, "농도나 기간 없음": 2, "결론 · 추측 문장": 3,
                     "성분을 약어로 부름": 2}, kinds  # fmt: skip
    seven = re.findall(r"\(틀 (\S+), 근거", text)
    assert len(seven) == 10 and len(set(seven)) == 10
    assert "-test-" not in text
    for en in lit.EN_KO_TERMS:
        assert f"| {en} |" in text
    for en, _re, _ko, _ko_re in lit.EN_KO_VERBS:
        assert f"| {en} |" in text


def test_report_starts_with_temporary_decisions(built):
    records = built[0]
    lengths = {"train": {"n": 1, "mean": 1, "max": 1, "over_2048": 0, "max_gold": 1}}
    text = r4.full_report(records, r4.run_checks(records), lengths, r4.split_overlap(records), 0.1)
    head = text.splitlines()
    assert head[0].startswith("# synth-v0.2 전체 생성 보고 (r4)")
    assert head[2] == "## 임시 결정 (12/29 사용자, 팀 확정 전)"
    assert "소희님 확인 필요" in text and "응답 문구" in text
    assert "## 논문 근거 모양별 건수 (r4)" in text
    assert "## 새 영어 틀 종류별 · 효능별 건수 (r4 수정)" in text
    assert "정답의 p값과 ± 값은 그대로 둔다" in text
