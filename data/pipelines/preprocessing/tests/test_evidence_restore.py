"""되살린 조합·수치 문장(_evidence_restore) 테스트"""

import pytest
from _evidence_restore import combo_rows, number_kind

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
            pair(signal="시너지 후보", pid="PMC10650847"),
        ]
    )
    assert [r["relation"] for r in rows] == ["함께 언급", "시너지 후보", "주의 후보", "함께 언급"]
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
