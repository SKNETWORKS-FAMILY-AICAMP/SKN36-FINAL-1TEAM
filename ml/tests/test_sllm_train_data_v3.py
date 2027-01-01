"""synth-v0.3(3차 데이터) 표본 · 성분 상담 시험 계산 · 17건 겹침 검사 테스트.

모두 가상 데이터만 쓴다(실제 문장 · 테스트 원문 없음). 17건 겹침 검사는 가짜 행으로 본다."""

from __future__ import annotations

import copy
import re
from collections import Counter

import pytest

from sllm import evidence_card as ec
from sllm import gold_checks_v23 as v23
from sllm import literature_v3 as lit3
from sllm import real17_leak
from sllm import train_data_v3 as v3


@pytest.fixture(scope="module")
def sample():
    records, pools = v3.build_sample(v3.SEED)
    return records, pools


@pytest.fixture(scope="module")
def dry():
    records, pools = v3.consult_dry_run(v3.SEED)
    return records, pools


def _targets(records):
    return [p for r in records for p in r["meta"].get("papers", []) if p["role"] == "target"]


# --- 기존 버전 파일은 그대로 ----------------------------------------------------------


def test_old_versions_untouched():
    assert "피부결" in v23.EFFECT_CLASSES and "자외선" not in v23.EFFECT_CLASSES
    assert v23.CHECKS_VERSION != v3.checks.CHECKS_VERSION
    assert set(lit3.EFFECTS_V3) == set(v3.EFFECTS)
    assert v3.checks.EFFECT_CLASSES == lit3.EFFECTS_V3


def test_full_generation_blocked():
    with pytest.raises(SystemExit, match="표본 확인 뒤"):
        v3.main(["--full"])


# --- 표본 40건 -----------------------------------------------------------------------


def test_sample_counts_and_no_failures(sample):
    records, pools = sample
    assert len(records) == v3.SAMPLE_TOTAL == 40
    assert v3.check_dataset(records, pools) == []
    fails = [x for x in v3.run_checks(records) if any(x["checks"].values())]
    assert fails == []


def test_sample_no_class_lead(sample):
    for r in sample[0]:
        answer = r["messages"][-1]["content"]
        assert not re.search(r"\S+ 쪽 (?:사람 연구|동물 시험|세포 시험)에서", answer), r["id"]


def test_sample_worse_pairs(sample):
    worse = [r for r in sample[0] if r["behavior"] == "consult_worse"]
    assert len(worse) >= 2
    with_field = [r for r in worse if "결과 방향: 나빠짐" in r["messages"][1]["content"]]
    without = [r for r in worse if r not in with_field]
    assert with_field and without
    assert all(lit3.OPPOSITE in r["messages"][-1]["content"] for r in with_field)
    assert all("반대 방향" not in r["messages"][-1]["content"] for r in without)


# --- 메타데이터는 그대로, 답만 틀리게 → check_papers_v3 실패 -------------------------


def _with_answer(record, answer):
    r = copy.deepcopy(record)
    r["messages"][-1]["content"] = answer
    return r


def test_check_papers_v3_counterexamples(sample):
    records = sample[0]
    worse = next(r for r in records if r["behavior"] == "consult_worse"
                 and "결과 방향: 나빠짐" not in r["messages"][1]["content"])  # fmt: skip
    answer = worse["messages"][-1]["content"]
    assert v3.check_papers_v3(worse) == []
    fid = next(p["fact_id"] for p in worse["meta"]["papers"] if p["role"] == "target")
    bad = answer.replace(f" [{fid}].", f", {lit3.OPPOSITE} [{fid}].", 1)
    assert v3.check_papers_v3(_with_answer(worse, bad))

    single = next(r for r in records if r["behavior"] == "consult_nodiff")
    head = "연구마다 결과가 달라서 확정하기 어려워요. "
    assert v3.check_papers_v3(_with_answer(single, head + single["messages"][-1]["content"]))

    animal = next(r for r in records if r["behavior"] == "consult_animal")
    text = animal["messages"][-1]["content"]
    no_note = re.sub(r"[^.\n]*사람 피부에서도 같은[^.\n]*\.\s*", "", text)
    assert no_note != text and v3.check_papers_v3(_with_answer(animal, no_note))

    human = next(r for r in records if r["behavior"] == "consult_ok")
    added = (
        human["messages"][-1]["content"]
        + " 사람 피부에서도 같은 결과가 나오는지는 받은 자료에 없어요."
    )
    assert v3.check_papers_v3(_with_answer(human, added))

    co = next(r for r in records if r["behavior"] == "consult_coingredient")
    extra = co["messages"][-1]["content"] + " " + lit3.CO_EXPLAIN_SENTENCE
    assert v3.check_papers_v3(_with_answer(co, extra))


# --- 성분 상담 240건 시험 계산 ----------------------------------------------------------


def test_dry_run_counts_and_checks(dry):
    records, pools = dry
    by_split = Counter(r["split"] for r in records)
    assert by_split == {"train": 216, "test": 24}
    assert v3.check_dataset(records, pools) == []
    assert not [x for x in v3.run_checks(records) if any(x["checks"].values())]


def test_dry_run_multi_cite_floor(dry):
    records = dry[0]
    for split, floor in (("train", 65), ("test", 8)):
        n = sum(1 for r in records if r["split"] == split
                and len(r["meta"]["expected"]["used_fact_ids"]) >= 3)  # fmt: skip
        assert n >= floor, (split, n)


def test_dry_run_ratios_near_target(dry):
    tgt = _targets(dry[0])
    n = len(tgt)
    shape = Counter(p["shape"] for p in tgt)
    subject = Counter(p["subject"] for p in tgt)
    direction = Counter(p["direction"] for p in tgt)
    assert abs(shape["C"] / n - 0.80) < 0.05
    assert abs(subject["사람"] / n - 0.50) < 0.07
    assert subject["동물"] / n > 0.14 and subject["세포"] / n > 0.14
    assert direction["나빠짐"] / n > 0.06 and direction["차이 없음"] / n > 0.18
    # 나빠짐 · 함께 든 성분 · 대상 빈 카드는 C만
    for p in tgt:
        if p["direction"] == "나빠짐" or p["subject"] is None and p["shape"] != "B":
            assert p["shape"] == "C"


def test_dry_run_effects_are_nine(dry):
    used = {e for p in _targets(dry[0]) for e in p["effects"]}
    assert used <= set(lit3.EFFECTS_V3)
    assert not used & {"피부결", "피부 톤", "여드름"}


# --- 17건 겹침 검사(가짜 행) ----------------------------------------------------------


def _row(no, ingredient="가짜추출물", subject="사람(가짜 대상 31명)", dose="3.7% 크림",
         duration="9주",
         result="가짜 측정 지수가 가짜 조건에서 17.3% 감소함") -> ec.Row:  # fmt: skip
    return ec.Row(row=str(no), ingredient=ingredient, subject=subject, dose=dose,
                  duration=duration, result=result, effects=("보습",), paper_id="P-1",
                  english="", hidden={})  # fmt: skip


def _rec(rid, *lines):
    return {"id": rid, "messages": [{"content": "sys"}, {"content": "\n".join(lines)}]}


def test_leak_scan_kinds():
    rows = [_row(1)]
    recs = [
        _rec("a", "가짜추출물 관련 논문"),
        _rec("b", "결과: 가짜 측정 지수가 가짜 조건에서 비슷함"),
        _rec("c", "시험 대상: 사람(가짜 대상 31명) / …"),
        _rec("d", "3.7% 크림 · 17.3% 감소"),
        _rec("e", "3.7% 크림", "다른 줄 17.3%"),  # 줄이 다르면 숫자 겹침이 아님
        _rec("f", "p = 0.02, 31명 · 3.7%"),
        _rec("g", "아무 관련 없는 글"),
    ]
    res = real17_leak.scan(recs, rows)
    kinds = {h["record"]: h["kinds"] for h in res["unique_hits"]}
    assert kinds["a"] == ["성분 이름"]
    assert kinds["b"] == ["결과 문장 조각"]
    assert kinds["c"] == ["시험 대상 칸"]
    assert kinds["d"] == ["특징 숫자 2개 이상"]
    assert "e" not in kinds and "g" not in kinds
    assert kinds["f"] == ["특징 숫자 2개 이상"]  # 31 · 3.7


def test_leak_p_value_not_distinct():
    row = _row(
        2, result="가짜 지수가 감소함 (p = 0.02)", subject="사람(가짜 22명)", dose="3.7% 크림"
    )
    assert "0.02" not in real17_leak.distinct_numbers(row)
    # 합성 글의 p 값도 세지 않는다: 실제 행의 '0.02%'와 합성 'p = 0.02'는 다른 값
    listed = _row(4, dose="0.01%, 0.02% 크림", result="가짜 지표 IL-22가 감소함")
    res = real17_leak.scan([_rec("p", "22 women … (p = 0.02)")], [listed])
    assert res["unique_records"] == []
    assert "22" not in real17_leak.distinct_numbers(listed)  # IL-22는 이름


def test_leak_general_subject_and_report():
    rows = [_row(3, subject="세포(사람 각질형성세포, HaCaT)")]
    res = real17_leak.scan([_rec("x", "시험 대상: 세포(사람 각질형성세포, HaCaT) / …")], rows)
    assert res["unique_records"] == []
    md = real17_leak.report_md(res, "abc")
    assert "가짜" not in md  # 실제 글자는 보고에 넣지 않는다
