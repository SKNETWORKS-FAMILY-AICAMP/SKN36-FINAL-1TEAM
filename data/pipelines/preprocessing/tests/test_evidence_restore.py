"""되살린 조합·수치 문장(_evidence_restore) 테스트"""

import csv
from pathlib import Path

import pytest
from _evidence_restore import combo_rows, judge_number, load_review, number_kind

REVIEW = Path(__file__).resolve().parents[1] / "evidence_restore_review.csv"
IDS = {"A": "ING2", "B": "ING1", "Glycolic Acid": "ING3"}


@pytest.mark.parametrize(
    "text, kind",
    [
        ("Wrinkle depth was reduced by 41.04% after 8 weeks.", "result"),
        ("Hydration improved (+5.3%) with retinol.", "result"),
        ("A 17.42% increase in wound closure was seen.", "result"),
        ("Kojic acid (purity > 99.0%) was purchased.", "purity"),
        ("Glycerin (99.5% purity) was used.", "purity"),
        ("A cream with 0.1% pure retinol was used.", ""),  # 배합 농도
        ("Panthenol reduced the odds (OR 0.14; 95% CI 0.05-0.41).", ""),
        ("The 5% niacinamide solution was added.", ""),
    ],
)
def test_number_kind(text, kind):
    assert number_kind(text) == kind


def pair(a="A", b="B", signal="언급만", pid="PMC1", text="A and B."):
    return {
        "pair": "x",
        "a_inci": a,
        "b_inci": b,
        "signal": signal,
        "pmcid": pid,
        "evidence_sentences": text,
    }


def build(rows, have=()):
    return combo_rows(rows, lambda n: IDS.get(n, ""), {"PMC1", "PMC10650847"}, set(have), str.strip)


def test_relations_are_never_verified_synergy():
    rows, out = build(
        [
            pair(),
            pair(signal="시너지 후보"),
            pair(signal="시너지 후보 / 주의 후보"),
        ]
    )
    assert [r["relation"] for r in rows] == ["함께 언급", "시너지 후보", "주의 후보"]
    assert all(r["ingredient_id"] < r["ingredient_b"] for r in rows) and out == []


def test_wrong_rows_are_logged():
    rows, out = build(
        [
            pair(b="Exosome"),
            pair(pid="PMC9"),
            pair(b="Glycolic Acid", text="PLGA, poly(lactic-co-glycolic acid), and A."),
        ]
    )
    assert rows == [] and len(out) == 3
    assert build([pair()], have={("ING1", "ING2", "PMC1")})[0] == []
    assert len(build([pair(b="Glycolic Acid", text="Glycolic acid in PLGA with A.")])[0]) == 1


def judged(kind="조합", decision="제외", **kw):
    row = {"kind": kind, "paper_id": "PMC1", "inci_a": "A", "inci_b": "B", "anchor": "", "decision": decision}
    return {**row, "value": "", "inci_to": "", "reason": "이유", **kw}


def with_review(rows, review):
    names = {v: k for k, v in IDS.items()}
    combo, _ = load_review(review)
    return combo_rows(rows, lambda n: IDS.get(n, ""), {"PMC1", "PMC2"}, set(), str.strip, combo, names)


def test_review_applies_to_one_pair_only():
    """논문 전체가 아니라 그 논문의 그 짝만 바꾼다. 성분 순서는 가리지 않는다"""
    raw = [
        pair(signal="시너지 후보"),
        pair(b="Glycolic Acid", signal="시너지 후보"),
        pair(pid="PMC2", signal="시너지 후보"),
    ]
    rows, out = with_review(raw, [judged(inci_a="B", inci_b="A")])
    assert [r["relation"] for r in rows] == ["시너지 후보"] * 2 and out[0]["사유"] == "읽고 뺌: 이유"
    rows, _ = with_review(raw, [judged(decision="함께 언급")])
    assert [r["relation"] for r in rows] == ["함께 언급", "시너지 후보", "시너지 후보"]
    rows, _ = with_review(raw[:1], [judged(decision="함께 언급", inci_to="A>Glycolic Acid")])
    assert (rows[0]["ingredient_id"], rows[0]["ingredient_b"]) == ("ING1", "ING3")


def test_wrong_ingredient_moves_to_the_named_one():
    """고분자 PLGA 문장도 옮길 성분을 적으면 버리지 않는다. 두 성분을 함께 바꿀 수 있고, 모르는 이름이면 멈춘다"""
    raw = [pair(b="Glycolic Acid", text="PLGA nanoparticles with A.")]
    fix = {"inci_b": "Glycolic Acid", "decision": "함께 언급"}
    assert with_review(raw, [])[0] == []
    rows, _ = with_review(raw, [judged(**fix, inci_to="Glycolic Acid>B")])
    assert (rows[0]["ingredient_id"], rows[0]["ingredient_b"]) == ("ING1", "ING2")
    rows, _ = with_review(raw, [judged(**fix, inci_to="Glycolic Acid>A;A>B")])
    assert (rows[0]["ingredient_id"], rows[0]["ingredient_b"]) == ("ING1", "ING2")
    with pytest.raises(ValueError):
        with_review(raw, [judged(**fix, inci_to="Glycolic Acid>없는 성분")])


def test_number_review_needs_one_match():
    _, number = load_review([judged("수치", "개선율", anchor="Wrinkle depth")])
    assert judge_number(number, "PMC1", "A", "Wrinkle depth was reduced by 41%.")["decision"] == "개선율"
    assert judge_number(number, "PMC1", "A", "The market grew by 7.8%.") is None
    _, number = load_review([judged("수치", "개선율", anchor="W"), judged("수치", "제외", anchor="Wr")])
    with pytest.raises(ValueError):
        judge_number(number, "PMC1", "A", "Wrinkle")


@pytest.mark.parametrize(
    "row",
    [
        judged(decision="시너지"),  # 판정표로는 확인된 시너지를 만들 수 없음
        judged("수치", "모름"),
        judged("수치", "배합 농도"),  # 값이 없음
        judged("수치", "개선율", value="5"),
    ],
)
def test_bad_review_rows_stop(row):
    with pytest.raises(ValueError):
        load_review([row])


@pytest.mark.parametrize(
    "paper, a, b, start, decision",
    [
        # 바른 성분이 아니라 피부·세포 속 물질을 잰 조합
        ("PMC11743331", "BAKUCHIOL", "SODIUM HYALURONATE", "", "제외"),
        ("PMC13702442", "RETINOL", "SODIUM HYALURONATE", "", "제외"),
        # 문장의 값은 피부 속 양이지만 두 성분을 한 제품에 함께 넣음
        ("PMC12440843", "CERAMIDE NP", "CHOLESTEROL", "", "함께 언급"),
        ("PMC13280165", "GLYCERIN", "", "Corneometer", "주사·시술"),
        ("PMC13264829", "SODIUM DNA", "", "The effect size", "개선율"),
        ("PMC10600523", "ORYZA SATIVA (RICE) EXTRACT", "", "Also, the", "시험 농도"),
        ("PMC11743331", "BAKUCHIOL", "", "In contrast, bak", "부작용"),
        ("PMC11743331", "BAKUCHIOL", "", "In contrast, treat", "부작용"),
        # 약물 패치의 투과 촉진제 농도는 화장품 배합 농도가 아님
        ("PMC10650847", "SALICYLIC ACID", "", "Eleven patches", "흡수·제형"),
        ("PMC10650847", "GLYCOLIC ACID", "", "Eleven patches", "흡수·제형"),
        ("PMC10650847", "ALLANTOIN", "", "Eleven patches", "흡수·제형"),
        ("PMC10650847", "GLYCERIN", "", "Eleven patches", "흡수·제형"),
        ("PMC10650847", "UREA", "", "Eleven patches", "흡수·제형"),
        # 2.5%는 개선율이 아니라 생쥐 시험에 쓴 농도
        ("PMC11845947", "NIACINAMIDE", "", "In mice, 2.5%", "시험 농도"),
        # 효과가 작아도 그 성분의 결과이므로 개선율로 둠
        ("PMC11845947", "NIACINAMIDE", "", "Our data also", "개선율"),
    ],
)
def test_reviewed_decisions_kept(paper, a, b, start, decision):
    """원문과 대조해 정한 판정(#71)이 되돌아가지 않게 함"""
    with open(REVIEW, encoding="utf-8-sig", newline="") as f:
        found = [
            r["decision"]
            for r in csv.DictReader(f)
            if (r["paper_id"], r["inci_a"], r["inci_b"]) == (paper, a, b)
            and r["anchor"].startswith(start)
        ]
    assert found == [decision]
