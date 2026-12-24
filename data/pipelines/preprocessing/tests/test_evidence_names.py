"""효능 문장의 성분 바로잡기·표시와 제품 이름 나누기 (2026-12-23)"""

import pytest
from _evidence_names import NOT_BODY, TITLE, UNSURE, resolve, trim_page
from _product_names import is_other


@pytest.mark.parametrize(
    ("inci", "sentence", "want"),
    [
        ("DIPOTASSIUM GLYCYRRHIZATE", "Glabridin inhibits melanogenesis.", ["GLABRIDIN"]),
        ("GLUCONOLACTONE", "Lactobionic acid improved hydration.", ["LACTOBIONIC ACID"]),
        ("ALPHA-ARBUTIN", "Arbutin reduced melanin.", ["ARBUTIN"]),
        ("ARBUTIN", "α-Arbutin reduced melanin.", ["ALPHA-ARBUTIN"]),
        ("NIACINAMIDE", "Nicotinamide mononucleotide (NMN) is studied.", ["NICOTINAMIDE MONONUCLEOTIDE"]),
        ("NIACINAMIDE", "Niacinamide and NMN were compared.", ["NIACINAMIDE"]),
        ("ASCORBIC ACID", "Vitamin C and 3-O-ethyl ascorbic acid were used.", ["ASCORBIC ACID"]),
        ("LACTIC ACID", "Poly-L-lactic acid fillers improved wrinkles.", ["POLYLACTIC ACID"]),
        ("RETINOL", "Retinol reduced wrinkles.", ["RETINOL"]),
    ],
)
def test_sentence_goes_to_the_named_ingredient(inci, sentence, want):
    assert resolve(inci, sentence) == (want, "")


def test_owner_of_the_effect_is_checked():
    """PR #66 재검토: 이름이 나와도 효능의 주인이 아니면 옮기지 않음"""
    precursor = "As a precursor to nicotinamide adenine dinucleotide (NAD+), it has anti-aging benefits."
    assert resolve("NIACINAMIDE", precursor) == (["NIACINAMIDE"], "")
    assert resolve("ADENOSINE", "It raised adenosine triphosphate (ATP).") == (["ADENOSINE"], UNSURE)
    assert resolve("NIACINAMIDE", "It raised the NAD+/NADH ratio.") == (["NIACINAMIDE"], UNSURE)
    assert resolve("GLYCOLIC ACID", "PLGA particles reduced melanin.") == (["GLYCOLIC ACID"], UNSURE)
    # 두 성분을 붙여 만든 새 물질의 결과
    for text in ("NAM-Cer is a safer, multi-target agent.", "The ceramide conjugation strengthens the capacity of NAM."):
        assert resolve("NIACINAMIDE", text) == (["NIACINAMIDE"], UNSURE)
        assert resolve("CERAMIDE NP", text) == (["CERAMIDE NP"], UNSURE)
    # 약을 담은 재료(PLGA)가 아니라 안에 든 성분으로
    assert resolve("GLYCOLIC ACID", "PLGA with alpha-arbutin reduced melanin.") == (["ALPHA-ARBUTIN"], "")


def test_page_settings_are_cut_from_the_sentence():
    assert trim_page("Azelaic acid treats acne. status released display-pdf yes") == "Azelaic acid treats acne."
    assert trim_page("Azelaic acid treats acne.") == "Azelaic acid treats acne."


def test_unusable_sentences_are_kept_with_a_label():
    assert resolve("SODIUM PCA", "Natural moisturizing factor keeps skin hydrated.") == (["SODIUM PCA"], UNSURE)
    assert resolve("RETINOL", "Keywords: retinol, wrinkles") == (["RETINOL"], NOT_BODY)
    search = "PubMed was searched using MeSH and free-text terms related to EGF."
    assert resolve("SH-OLIGOPEPTIDE-1", search) == (["SH-OLIGOPEPTIDE-1"], NOT_BODY)
    assert resolve("RETINOL", "Retinol for wrinkles..", "Retinol for wrinkles.") == (["RETINOL"], TITLE)


@pytest.mark.parametrize(
    ("name", "other"),
    [
        ("Gel douche amande", True),
        ("Transforming Hair Mask", True),
        ("Shampoo & Duschgel", True),
        ("Makeup Remover Cleansing Oil", False),
        ("Bath & Body Works Body Lotion", False),
        ("Bath & Body Works Shower Gel", True),
        ("Makeup Wipes", False),
        ("Fragrance Free Hand Cream", False),
        ("Lotion après-rasage", False),
        ("Hydrating Face Serum", False),
    ],
)
def test_hair_and_shower_products_by_name(name, other):
    assert is_other(name) is other
