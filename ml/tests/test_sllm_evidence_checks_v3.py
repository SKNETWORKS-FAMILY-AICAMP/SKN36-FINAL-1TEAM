"""evidence_checks_v3 보강 검사. 가짜 카드 · 가짜 답만 쓴다."""

from __future__ import annotations

from sllm import evidence_checks_v3 as c3


def _card(**kw):
    card = {
        "ingredient": "가나다추출물",
        "subject": "사람(성인 30명)",
        "dose": "1% 크림",
        "duration": "4주",
        "result": "피부 수분이 12.5% 유의하게 증가함 (p < 0.05)",
        "kind": "사람",
        "direction": "좋아짐",
    }
    card.update(kw)
    card.setdefault(
        "value",
        f"{card['ingredient']} 관련 논문 정리: 시험 대상: {card['subject']} / "
        f"결과: {card['result']}",
    )
    return card


GOOD = (
    "사람 연구에서는 성인 30명이 가나다추출물 1% 크림을 4주 쓴 결과, "
    "피부 수분이 12.5% 유의하게 증가했어요 [F1]."
)


def test_good_answer_passes_all_new_checks():
    assert c3.failed_new(GOOD, _card()) == []


def test_group_total():
    card = _card(subject="사람(시험 참가자 40명, 비교한 두 군 합계)")
    bad = "시험 참가자 40명이 가나다추출물을 쓴 결과, 피부 수분이 12.5% 증가했어요 [F1]."
    ok = "사람 연구(두 군 합계 40명)에서 가나다추출물을 쓴 군은 피부 수분이 12.5% 증가했어요 [F1]."
    assert c3.group_total(bad, card)["status"] == c3.FAIL
    assert c3.group_total(ok, card)["status"] == c3.PASS
    assert c3.group_total(bad, _card())["status"] == c3.NA


def test_result_numbers_ignores_p_value():
    lost = GOOD.replace("12.5% ", "")
    assert c3.result_numbers(lost, _card())["items"] == ["12.5%"]
    assert c3.result_numbers(GOOD, _card())["status"] == c3.PASS  # p < 0.05는 필수가 아니다


def test_cite_in_paren_and_repeat():
    bad = (
        "피부 수분 점수가 위약군보다 유의하게 높아졌어요"
        "(피부 수분 점수가 위약군보다 유의하게 높아짐 [F1])."
    )
    assert c3.cite_in_paren(bad, _card())["status"] == c3.FAIL
    assert c3.repeated_phrase(bad, _card())["status"] == c3.FAIL
    assert c3.cite_in_paren(GOOD, _card())["status"] == c3.PASS
    assert c3.repeated_phrase(GOOD, _card())["status"] == c3.PASS


def test_absent_together():
    bad = "생쥐에 가나다추출물과 XY12를 함께 바른 결과, 피부염이 악화했어요 [F1]."
    assert c3.absent_together(bad, _card())["status"] == c3.FAIL
    with_word = _card(result="가나다추출물과 XY12를 함께 바르면 악화함")
    assert c3.absent_together(bad, with_word)["status"] == c3.NA


def test_nonhuman_note():
    card = _card(subject="세포(사람 섬유아세포)", kind="세포")
    no_note = "세포 시험에서 가나다추출물을 처리한 결과, 콜라겐이 12.5% 증가했어요 [F1]."
    note = (
        no_note + " 세포 시험 결과라서, 사람 피부에서도 같은 결과가 나오는지는 받은 자료에 없어요."
    )
    assert c3.nonhuman_note(no_note, card)["status"] == c3.FAIL
    assert c3.nonhuman_note(note, card)["status"] == c3.PASS
    assert c3.nonhuman_note(no_note, _card())["status"] == c3.NA


def test_card_typo_skips_particle_change():
    card = _card(result="피부과 전문의가 평가한 주름이 12.5% 개선됨")
    typo = "피부과 전문이가 평가한 주름이 12.5% 개선됐어요 [F1]."
    particle = "피부과 전문의는 평가한 주름이 12.5% 개선됐어요 [F1]."  # 끝 글자(조사)만 다름
    name = GOOD.replace("가나다추출물", "가나타추출물")
    assert c3.card_typo(typo, card)["status"] == c3.FAIL
    assert c3.card_typo(particle, card)["status"] == c3.PASS
    assert c3.card_typo(name, _card())["status"] == c3.FAIL
