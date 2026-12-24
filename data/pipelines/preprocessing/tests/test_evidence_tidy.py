"""_evidence_tidy.py: 근거 문장 정리·중복·성분별 판정(데이터 없이)"""

import _evidence_tidy as tidy
import pytest
from _common import CheckError

INCI = {"I1": "RETINOL", "I2": "BAKUCHIOL"}


def row(sentence="Retinol reduced wrinkles.", **values):
    return {
        "evidence_type": "efficacy",
        "ingredient_id": "I1",
        "ingredient_b": "",
        "effect_code": "주름",
        "conc_pct": "",
        "relation": "",
        "paper_id": "P1",
        "sentence": sentence,
    } | values


def label_fix(**values):
    return {
        "paper_id": "P1",
        "evidence_type": "efficacy",
        "inci_a": "RETINOL",
        "inci_b": "",
        "effect_code": "주름",
        "sentence_start": "Retinol reduced",
        "field": "result_direction",
        "new_value": "섞임",
        "reason": "AI 확인: 시험",
    } | values


@pytest.mark.parametrize(
    ("before", "after"),
    [
        ("Conclusion Retinol worked.", "Retinol worked."),
        ("ABSTRACT Background Retinol is used.", "Retinol is used."),
        ("Retinol raised collagen. 2.2.", "Retinol raised collagen."),
        # 떼면 안 되는 것: 쌍점 머리말, 문장의 첫 낱말, 줄임말 뒤 번호, 문장 끝 숫자
        ("Results: Retinol worked.", "Results: Retinol worked."),
        ("Results of the trial were good.", "Results of the trial were good."),
        ("Collagen rose, as shown in Fig. 4.", "Collagen rose, as shown in Fig. 4."),
        ("The score fell to 2.2.", "The score fell to 2.2."),
    ],
)
def test_tidy(before, after):
    assert tidy.tidy(before) == after


@pytest.mark.parametrize(
    ("first", "second", "same"),
    [
        ("Results: Anti-aging effect (p < 0.05).", "Anti‐aging effect (p<0.05)", True),
        ("Wrinkles fell by 1.5%.", "Wrinkles fell by 15%.", False),
        ("Change was p < 0.05.", "Change was p > 0.05.", False),
        ("Retinol helped.", "Retinal helped.", False),
    ],
)
def test_compare_key(first, second, same):
    assert (tidy.compare_key(first) == tidy.compare_key(second)) is same


def test_repeats_keep_the_unmarked_row():
    marked = row(relation="이름 확인 필요")
    plain = row("Retinol reduced wrinkles")
    other = row(effect_code="보습")
    kept, dropped = tidy.drop_repeats([marked, plain, other])
    assert kept == [plain, other] and dropped == [marked]


def test_label_changes_only_its_ingredient():
    labels = tidy.RowLabels([label_fix()], INCI)
    label = {"result_direction": "좋음"}
    assert labels.apply(label, row())["result_direction"] == "섞임"
    assert labels.apply(label, row(ingredient_id="I2"))["result_direction"] == "좋음"
    assert label == {"result_direction": "좋음"}  # 같은 문장의 다른 성분이 쓰므로 그대로
    labels.check_used()


def test_label_that_matches_nothing_stops():
    labels = tidy.RowLabels([label_fix(paper_id="P2")], INCI)
    labels.apply({}, row())
    with pytest.raises(CheckError):
        labels.check_used()


def test_label_needs_known_field_and_reason():
    for wrong in ({"field": "sentence"}, {"reason": ""}):
        with pytest.raises(CheckError):
            tidy.RowLabels([label_fix(**wrong)], INCI)
