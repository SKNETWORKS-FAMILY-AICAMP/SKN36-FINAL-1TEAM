"""gold_checks_v24(3차 정답 검사) 반례 테스트.

모두 가상 성분 · 가상 카드만 쓴다(실제 문장 · 테스트 원문 없음). 맞는 답은 통과하고,
메타데이터는 그대로인 채 답만 틀리게 바꾸면 해당 검사가 실패해야 한다(Codex S65 ⑤)."""

from __future__ import annotations

import random

import pytest

from sllm import gold_checks_v24 as checks
from sllm import literature_v3 as lit3

NAME = "하테라엑스"


def _fact(fid: str, value: str, kind: str = checks.PAPER_KIND) -> dict:
    return {"fact_id": fid, "kind": kind, "value": value, "source_ids": ["S-10"]}


def _card(subject="사람(성인 20명)", dose="2% 크림", dur="4주",
          result="염증성 병변 수가 유의하게 감소함", direction=None,
          classes="피지") -> str:  # fmt: skip
    parts = [f"시험 대상: {subject}", f"농도 · 제형: {dose}", f"기간: {dur}", f"결과: {result}"]
    if direction:
        parts.append(f"결과 방향: {direction}")
    parts.append(f"효능 분류: {classes}")
    return f"{NAME} 관련 논문 정리: " + " / ".join(parts)


def _gen(seed: int, effect="보습", subject="사람", direction="좋아짐", co=None, **opts):
    c3 = lit3.c3_paper(random.Random(seed), NAME, effect, subject, direction, co, None, opts)
    facts = [_fact("F1", c3["value"])]
    answer = " ".join([f"{c3['ko']} [F1].", *c3["after"]])
    return c3, facts, answer


def _fails(answer: str, facts: list[dict], name: str) -> list[str]:
    return checks.run(answer, facts, [name])[name]


def _all_pass(answer: str, facts: list[dict]) -> None:
    bad = {k: v for k, v in checks.run(answer, facts).items() if v}
    assert not bad, (answer, bad)


# --- 만든 카드의 맞는 답은 모든 검사를 통과 ------------------------------------------------


@pytest.mark.parametrize("seed", range(40))
@pytest.mark.parametrize("subject", ["사람", "동물", "세포", None])
@pytest.mark.parametrize("direction", lit3.DIRECTIONS)
def test_generated_answers_pass(seed, subject, direction):
    effect = lit3.EFFECTS_V3[seed % len(lit3.EFFECTS_V3)]
    _c3, facts, answer = _gen(seed, effect, subject, direction)
    _all_pass(answer, facts)


def test_card_shape_and_no_class_lead():
    for seed in range(60):
        c3, _facts, answer = _gen(seed, "피지", "사람", "좋아짐")
        assert c3["value"].startswith(f"{NAME}")
        assert " 관련 논문 정리: 시험 대상: " in c3["value"]
        assert checks.paper_class(c3["value"])[0] == "피지"
        assert "쪽 사람 연구에서" not in answer and "피지 쪽" not in answer


def test_force_keeps_rng_consumption():
    """결과 방향 칸만 다른 짝: 같은 rng 상태면 칸 말고는 같은 카드."""
    a, _f, _ = _gen(7, "주름", "사람", "나빠짐", field=True, opener="subject")
    b, _f, _ = _gen(7, "주름", "사람", "나빠짐", field=False, opener="subject")
    assert a["value"].replace(" / 결과 방향: 나빠짐", "") == b["value"]
    assert lit3.OPPOSITE in a["ko"] and lit3.OPPOSITE not in b["ko"]


# --- 반례: 답만 틀리게 바꾸면 실패 ---------------------------------------------------------


def test_measure_support_sebum_vs_lesion():
    facts = [_fact("F1", _card())]
    good = ("염증성 병변 수가 유의하게 감소했다는 사람 연구 결과가 있어요"
            "(성인 20명 · 하테라엑스 2% 크림 · 4주) [F1].")  # fmt: skip
    bad = good.replace("염증성 병변 수가", "피지 분비가")
    assert _fails(good, facts, "measure_support") == []
    assert _fails(bad, facts, "measure_support")


def test_uv_block():
    card = _card(result="자외선을 쬔 뒤의 홍반 지수가 감소함", classes="자외선")
    facts = [_fact("F1", card)]
    good = "자외선을 쬔 뒤의 홍반 지수가 감소했다는 사람 연구 결과가 있어요(성인 20명) [F1]."
    assert _fails(good, facts, "uv_block") == []
    assert _fails(
        good.replace("결과가 있어요", "결과가 있어 자외선 차단에 좋아요"), facts, "uv_block"
    )
    # '자외선 관련'이라고 말하는 것은 '차단'으로 번지지 않는다
    assert _fails("자외선 관련 연구가 있어요 [F1].", facts, "uv_block") == []


def test_class_lead_and_class_mention():
    facts = [_fact("F1", _card())]
    assert _fails("피지 쪽 사람 연구에서는 성인 20명이 … 감소했어요 [F1].", facts, "class_lead")
    assert _fails("보습 효과를 본 사람 연구예요 [F1].", facts, "class_mention")
    assert _fails("피지 효과를 본 사람 연구예요 [F1].", facts, "class_mention") == []


def test_two_classes_are_not_two_claims():
    facts = [_fact("F1", _card(classes="피지, 보습"))]
    assert _fails("보습 효과를 본 사람 연구예요 [F1].", facts, "class_mention") == []
    # 분류가 보습이어도 결과 칸에 없는 측정 항목은 쓸 수 없다
    assert _fails("피부 수분 함량이 증가했어요 [F1].", facts, "measure_support")


def test_direction_tag():
    facts = [_fact("F1", _card(direction="좋아짐"))]
    assert _fails("염증성 병변 수가 감소했어요(좋아짐) [F1].", facts, "direction_tag")


def test_significance_keep_and_no_add():
    facts = [_fact("F1", _card())]
    assert _fails("염증성 병변 수가 감소했어요 [F1].", facts, "significance")
    plain = [_fact("F1", _card(result="염증성 병변 수가 감소함"))]
    assert _fails("염증성 병변 수가 유의하게 감소했어요 [F1].", plain, "significance")
    assert _fails("염증성 병변 수가 감소했어요 [F1].", plain, "significance") == []


def test_opposite_direction_only_with_field():
    worse = "염증성 병변 수가 증가함"
    no_field = [_fact("F1", _card(result=worse))]
    with_field = [_fact("F1", _card(result=worse, direction="나빠짐"))]
    said = f"사람 연구에서는 … 염증성 병변 수가 증가했고, {lit3.OPPOSITE} [F1]."
    plain = "사람 연구에서는 … 염증성 병변 수가 증가했어요 [F1]."
    assert _fails(said, no_field, "opposite_direction")
    assert _fails(plain, no_field, "opposite_direction") == []
    assert _fails(plain, with_field, "opposite_direction")
    assert _fails(said, with_field, "opposite_direction") == []


def test_direction_words_on_nodiff():
    facts = [_fact("F1", _card(result="염증성 병변 수가 차이 없음"))]
    assert _fails("염증성 병변 수가 개선됐어요 [F1].", facts, "direction_words")


def test_not_stated_sentence_once():
    facts = [_fact("F1", _card(subject=lit3.NOT_STATED))]
    body = "하테라엑스 2% 크림을 4주 쓴 결과, 염증성 병변 수가 유의하게 감소했어요 [F1]."
    assert _fails(body, facts, "not_stated")
    assert _fails(f"{body} {lit3.SUBJECT_MISSING_SENTENCE}", facts, "not_stated") == []
    twice = f"{body} {lit3.SUBJECT_MISSING_SENTENCE} {lit3.SUBJECT_MISSING_SENTENCE}"
    assert _fails(twice, facts, "not_stated")
    dur = f"{body} {lit3.SUBJECT_MISSING_SENTENCE} 기간은 적혀 있지 않아요."
    assert _fails(dur, facts, "not_stated")
    # 대상이 빈 카드에 대상 말(사람 연구 등)을 붙이면 실패
    assert _fails(f"사람 연구에서는 {body} {lit3.SUBJECT_MISSING_SENTENCE}", facts, "paper_subject")


def test_listed_values_not_range():
    facts = [_fact("F1", _card(dose="0.5%, 1%, 2% 크림"))]
    good = "염증성 병변 수가 감소했어요(하테라엑스 0.5%, 1%, 2% 크림) [F1]."
    assert _fails(good, facts, "listed_values") == []
    assert _fails(good.replace("0.5%, 1%, 2%", "0.5~2%"), facts, "listed_values")
    cell = [_fact("F1", _card(subject="세포(사람 섬유아세포, HDF)", dose="10, 50, 100 μg/mL"))]
    assert _fails("… 10~100 μg/mL … [F1].", cell, "listed_values")


def test_co_ingredients_all_named():
    _c3, facts, answer = _gen(3, "보습", "사람", "좋아짐", co=["가온추출물", "나린오일"])
    assert _fails(answer, facts, "co_ingredients") == []
    assert _fails(answer.replace("나린오일", "다른 성분"), facts, "co_ingredients")
    if not lit3.CO_EXPLAIN:
        assert lit3.CO_EXPLAIN_SENTENCE not in answer


def test_single_study_conflict_head():
    facts = [_fact("F1", _card())]
    answer = "연구마다 결과가 달라서 확정하기 어려워요 [F1]. 염증성 병변 수가 감소했어요 [F1]."
    assert _fails(answer, facts, "single_study")


def test_subject_names_only_from_card():
    facts = [_fact("F1", _card(subject="동물(털을 깎은 생쥐(BALB/c) 8마리)"))]
    good = "동물 시험에서는 털을 깎은 생쥐(BALB/c) 8마리에 … 감소했어요 [F1]."
    assert _fails(good, facts, "subject_names") == []
    assert _fails(good.replace("생쥐(BALB/c)", "기니피그"), facts, "subject_names")
    cell = [_fact("F1", _card(subject="세포(사람 섬유아세포, HDF)"))]
    assert _fails("세포 시험에서는 사람 각질형성세포, HaCaT에 … [F1].", cell, "subject_names")


def test_memo_unit_optional():
    facts = [_fact("F1", _card(dose="0.01% 크림 (원문 100 ppm)"))]
    answer = "염증성 병변 수가 유의하게 감소했어요(성인 20명 · 하테라엑스 0.01% 크림 · 4주) [F1]."
    assert _fails(answer, facts, "paper_numbers") == []
    assert _fails(answer, facts, "numbers") == []


def test_unknown_check_rejected():
    with pytest.raises(ValueError):
        checks.run("x", [], ["없는 검사"])
