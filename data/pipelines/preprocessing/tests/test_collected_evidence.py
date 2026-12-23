"""export_collected_evidence.py·build_neo4j_tables.py: 고른 근거를 붙이는 규칙(데이터 없이)"""

import pytest
from _common import CheckError
from _paper_text import sentence_key
from build_neo4j_tables import (
    MIN_REVIEWS,
    adjust_ratings,
    manufacturer_table,
)
from export_collected_evidence import evidence_rows, is_effective, new_papers

IDS = {"A": "ING2", "B": "ING1"}
TEXT = "A and B improved hydration."


def choice(**kw):
    columns = (
        "paper_id evidence_type inci_name inci_name_b effect_code conc_pct relation finding_type "
        "result_direction test_subject test_condition sentence_section"
    ).split()
    base = {**dict.fromkeys(columns, ""), "paper_id": "PMC1", "inci_name": "A"}
    return {**base, "sentence_key": sentence_key(TEXT), **kw}


def rows(*choices):
    return evidence_rows(list(choices), {("PMC1", sentence_key(TEXT)): TEXT}, IDS)


def test_combo_is_ordered_and_marked_as_ai_checked():
    row = rows(choice(evidence_type="combo", inci_name_b="B", relation="시너지"))[0]
    assert (row["ingredient_id"], row["ingredient_b"]) == ("ING1", "ING2")
    assert (row["sentence"], row["review_status"]) == (TEXT, "AI 확인")


def test_duplicate_choice_stops():
    with pytest.raises(CheckError):
        rows(choice(evidence_type="efficacy"), choice(evidence_type="efficacy"))


@pytest.mark.parametrize(
    ("kind", "direction", "expected"),
    [
        ("efficacy", "좋음", True),
        ("efficacy", "차이 없음", False),
        ("efficacy", "나쁨", False),
        ("combo", "차이 없음", True),
    ],
)
def test_ineffective_result_is_not_efficacy_evidence(kind, direction, expected):
    assert is_effective({"evidence_type": kind, "result_direction": direction}) is expected


def listed(**kw):
    base = {"paper_id": "PMC1", "doi": "", "제목": "T", "연도": "2024", "저자": "", "링크": ""}
    return {**base, "라이선스(검색)": "CC BY", "본문": "예", "제외 이유": "", **kw}


def test_new_papers_must_be_allowed_and_listed():
    assert new_papers([listed()], {"PMC1"})[0]["has_fulltext"] == "true"
    with pytest.raises(CheckError):
        new_papers([listed(**{"제외 이유": "철회·정정"})], {"PMC1"})
    with pytest.raises(CheckError):
        new_papers([], {"PMC1"})


def test_ratings_need_enough_reviews():
    reviews = [{"country": "MYS", "rating": str(4 + i % 2)} for i in range(MIN_REVIEWS)]
    reviews += [{"country": "THA", "rating": "5"}] * (MIN_REVIEWS - 1)
    result = adjust_ratings(reviews, {"MYS": "말레이시아"})
    assert (result[0]["site"], result[0]["rating_adjusted"]) == ("틱톡샵 말레이시아", "-1.0000")
    assert (result[-1]["rating_adjusted"], result[-1]["rating_adjusted_status"]) == (
        "",
        "데이터 부족",
    )


def test_manufacturer_key_falls_back_to_name():
    made = manufacturer_table([{"biz_no": "123", "name": "가"}, {"biz_no": "", "name": "나"}])
    assert made[0]["manufacturer_key"] == "MF-123"
    assert made[1]["manufacturer_key"].startswith("MF-") and made[1]["manufacturer_key"] != "MF-"
    with pytest.raises(CheckError):
        manufacturer_table([{"biz_no": "1", "name": "가"}, {"biz_no": "1", "name": "나"}])
