"""_paper_extract.py: 후보 문장 규칙이 잘못 잡는 예와 놓치면 안 되는 예(데이터·네트워크 없이)"""

import json

import _paper_extract
import pytest
from _common import CheckError
from _paper_extract import (
    DIRECT,
    IngredientMatcher,
    IngredientRules,
    PaperFinder,
    direction,
    extract,
    harm_words,
    topic,
)
from _paper_library import EARLIER_LISTS, SEARCH_FILE, TEAM_ADDED, Library
from extract_papers import Report, excluded_reason, term_table

RULES = IngredientRules.from_rows(
    [
        {"rule": "대조 물질", "inci_name": "KOJIC ACID", "value": ""},
        {"rule": "약어 아님", "inci_name": "UVB", "value": ""},
        {"rule": "같은 계열", "inci_name": "CENTELLA", "value": "ASIATIC"},
        {"rule": "문장에 없어야 함", "inci_name": "KOJIC ACID", "value": "dipalmitate"},
        {"rule": "문장에 있어야 함", "inci_name": "PEPTIDE", "value": "(?i:palmitoyl)"},
    ]
)
TERMS = {
    "niacinamide": "NIACINAMIDE",
    "kojic acid": "KOJIC ACID",
    "retinol": "RETINOL",
    "lactic acid": "LACTIC ACID",
    "centella asiatica": "CENTELLA ASIATICA EXTRACT",
    "asiatic acid": "ASIATIC ACID",
}
MATCHER = IngredientMatcher(TERMS, RULES)


def paper(title, abstract, **kw):
    base = {"paper_id": "PMC1", "title": title, "abstract": abstract, "pub_types": ""}
    return {**base, **kw}


def run(title, abstract, xml=""):
    return extract(paper(title, abstract), xml, MATCHER)


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("Kojic-acid was used", {"KOJIC ACID"}),
        ("poly-lactic acid nanofibers", set()),  # 고분자는 락틱애씨드가 아님
        ("lactic acid bacteria grew", set()),
        ("retinol dehydrogenase rose", set()),
        ("retinols", set()),
    ],
)
def test_name_matching(text, expected):
    assert set(PaperFinder(MATCHER, []).find(text)) == expected


def test_abbreviation_only_when_defined_in_paper():
    texts = ["Niacinamide (NAM) was tested.", "Retinol (UVB) was used."]
    finder = PaperFinder(MATCHER, texts)
    assert set(finder.find("NAM reduced melanin")) == {"NIACINAMIDE"}
    assert not finder.find("UVB raised ROS")
    assert not PaperFinder(MATCHER, []).find("NAM reduced melanin")


def test_abbreviation_with_two_meanings_is_dropped():
    finder = PaperFinder(MATCHER, ["Niacinamide (NA) rose.", "Retinol (NA) fell."])
    assert finder.abbreviations == {}


def test_efficacy_sentence():
    text = "Niacinamide cream significantly improved skin hydration in 30 women after 4 weeks."
    row = run("Topical niacinamide for skin hydration", f"Results: {text}")["efficacy"][-1]
    assert (row["inci"], row["effects"], row["direction"]) == ("NIACINAMIDE", "보습", "좋아짐")
    assert (row["origin"], row["test"], row["test_from"]) == (DIRECT, "사람", "문장")


def test_long_abstract_does_not_hide_methods(monkeypatch):
    """글자 수 제한은 방법 부분에만 건다. 초록까지 합쳐 자르면 시험 대상을 놓쳤다"""
    monkeypatch.setattr(_paper_extract, "METHOD_TEXT_LENGTH", 40)
    text = "Niacinamide improved skin hydration and was well received overall."
    xml = "<body><sec><title>Methods</title><p>HaCaT keratinocytes were used.</p></sec></body>"
    row = run("Niacinamide", f"Results: {text}", xml)["efficacy"][-1]
    assert (row["test"], row["test_from"]) == ("세포·시험관", "논문 전체")


def test_comparator_is_marked():
    text = "The extract inhibited tyrosinase more strongly than kojic acid in melanocytes."
    note = run("A plant extract for skin", f"Results: {text}")["efficacy"][-1]["note"]
    assert "비교 대상" in note and "비교 물질일 수 있음" in note


def test_combination_better_than_alone():
    text = "Niacinamide combined with retinol reduced wrinkles more than either agent alone."
    rows = run("Niacinamide and retinol for skin", f"Results: {text}")["combos"]
    last = rows[-1]  # 앞 행은 제목
    assert (last["inci_a"], last["inci_b"], last["relation"]) == (
        "NIACINAMIDE",
        "RETINOL",
        "시너지",
    )


def test_expected_synergy_is_not_a_result():
    text = "Niacinamide combined with retinol may reduce wrinkles more than either agent alone."
    rows = run("Niacinamide and retinol for skin", f"Results: {text}")["combos"]
    assert all(r["relation"] != "시너지" for r in rows)


def test_same_family_is_not_a_combination():
    text = "Centella asiatica combined with asiatic acid improved the skin barrier in patients."
    assert run("Skin barrier", f"Results: {text}")["combos"] == []


def test_formula_result_in_next_sentence():
    abstract = (
        "Results: The serum containing niacinamide and retinol was applied daily. "
        "Skin hydration was significantly improved after eight weeks."
    )
    rows = run("A serum for skin", abstract)["combos"]
    assert any(r["formula"] and r["relation"] == "함께 시험한 결과" for r in rows)


def test_harm_and_direction():
    assert harm_words("The mixture caused irritation")
    assert harm_words("Niacinamide reduced irritation") == []
    assert direction("There was no significant difference in hydration") == "차이 없음"


def test_topic_filters():
    assert topic("Retinol in melanoma cells", "") == "암 연구"
    assert topic("Retinol cream for photoaging skin", "") == "바르는 화장품 관련"
    assert topic("Soil quality", "Plant growth") == "주제 밖"


def test_wrong_links():
    assert RULES.is_wrong_link("KOJIC ACID", "kojic acid dipalmitate")
    assert not RULES.is_wrong_link("KOJIC ACID", "kojic acid")
    assert RULES.is_wrong_link("PEPTIDE", "acetyl tripeptide")


def test_unknown_rule_stops():
    with pytest.raises(ValueError):
        IngredientRules.from_rows([{"rule": "오타", "inci_name": "", "value": ""}])


def test_one_term_cannot_mean_two_ingredients():
    rows = [{"term": "x", "match_inci": "A"}, {"term": "x", "match_inci": "B"}]
    with pytest.raises(CheckError):
        term_table(rows)
    assert term_table([{"term": "retinoids", "match_inci": ""}]) == {}


@pytest.mark.parametrize(
    ("topic_name", "has_body", "license_name", "expected"),
    [
        ("", True, "CC BY", ""),
        ("", False, "", ""),
        ("", True, "NC/ND/SA", "본문 라이선스가 CC BY·CC0 아님"),
        ("", True, "표기 없음", "본문 라이선스 표기 없음"),
        ("철회·정정", True, "CC BY", "철회·정정"),
    ],
)
def test_excluded_reason(topic_name, has_body, license_name, expected):
    result = {"topic": topic_name, "has_body": has_body, "body_license": license_name}
    assert excluded_reason(result) == expected


def test_paper_with_doi_number_links_to_doi():
    """후보 문장 표와 논문 목록 모두 PubMed가 아닌 DOI 주소를 쓴다"""
    pid, link = "DOI009e2538901c", "https://doi.org/10.3390/x"
    paper = dict.fromkeys(("pmid", "year", "title", "journal", "authors", "license"), "")
    report = Report(
        {pid: {**paper, "paper_id": pid, "doi": "10.3390/x", "earlier": True}}, RULES, []
    )
    result = {"paper_id": pid, "body_license": "", "topic": "", "is_review": False}
    assert report.source(pid)["링크"] == link
    assert report.paper_row({**result, "has_body": True}, "")["링크"] == link


def test_team_added_paper_is_not_new(tmp_path):
    """목록 파일 없이 본문만 넣은 논문도 전부터 있던 논문으로 센다"""
    for name in EARLIER_LISTS:
        (tmp_path / name).parent.mkdir(parents=True, exist_ok=True)
        (tmp_path / name).write_text("pmcid,pmid\n", encoding="utf-8")
    (tmp_path / TEAM_ADDED).mkdir()
    (tmp_path / TEAM_ADDED / "PMC1.xml").write_text("<x/>", encoding="utf-8")
    (tmp_path / "run").mkdir()
    found = [{"paper_id": "PMC1"}, {"paper_id": "PMC2"}, {"paper_id": "PMC3"}]
    (tmp_path / "run" / SEARCH_FILE).write_text(json.dumps(found), encoding="utf-8")
    papers = Library(str(tmp_path), "run").papers([{"paper_id": "PMC1"}, {"paper_id": "PMC2"}])
    assert [p["earlier"] for p in papers.values()] == [True, False, False]
