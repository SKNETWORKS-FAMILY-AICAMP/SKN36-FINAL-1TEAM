"""빈칸인데 단서가 있는 행 찾기 (_blank_hints.py)"""

import copy

import pytest
from _blank_hints import CHECKS, JUDGED, NO_CLUE, check_hints, read_hints, uncovered
from _blank_reasons import read_reasons
from _common import CheckError

BASE = {
    "sources.csv": {
        "source_id": "1",
        "effective_date": "",
        "check_note": "",
        "license_url": "",
        "license_terms": "",
    },
    "ingredients.csv": {
        "ingredient_id": "I1",
        "inci_name": "",
        "cas_no": "",
        "effect_codes": "",
        "effect_basis": "",
    },
    "ingredient_aliases.csv": {
        "ingredient_id": "I1",
        "alias_key": "urea",
        "alias": "Urea",
        "kind": "별칭",
    },
    "regulations.csv": {
        "reg_id": "R1",
        "ingredient_id": "",
        "raw_name": "Other",
        "status": "restricted",
        "ref_no": "",
        "max_conc_pct": "",
        "leave_on_max_pct": "",
        "rinse_off_max_pct": "",
        "limit_note": "",
        "product_scope": "",
        "conditions": "",
    },
    "rules.csv": {
        "rule_id": "PH1",
        "rule_type": "ph",
        "ph_min": "",
        "ph_max": "",
        "message": "",
        "source_id": "",
    },
    "papers.csv": {"paper_id": "P1", "doi": "", "url": ""},
    "manufacturers.csv": {"name": "업체", "public_moq": "", "moq_condition": ""},
    "market_entry_checks.csv": {"country_code": "KOR", "fee_amount": "", "fee_note": ""},
    "evidence.csv": {
        "evidence_type": "efficacy",
        "ingredient_id": "I2",
        "conc_pct": "",
        "sentence": "",
        "evidence_rank": "1",
    },
    "ingredient_market.csv": {
        "country_code": "KOR",
        "ingredient_id": "",
        "ingredient_name": "다른 이름",
    },
}
CLUES = [
    ("sources.csv", "effective_date", "sources.csv", {"check_note": "2026-01-02 시행"}),
    ("sources.csv", "license_url", "sources.csv", {"license_terms": "https://example.org"}),
    ("ingredients.csv", "inci_name", "ingredient_aliases.csv", {"kind": "표준 INCI"}),
    (
        "ingredients.csv",
        "cas_no",
        "regulations.csv",
        {"ingredient_id": "I1", "conditions": "CAS No 57-13-6"},
    ),
    (
        "ingredients.csv",
        "effect_codes",
        "ingredients.csv",
        {"effect_basis": '{"보습": {"등급": "B"}}'},
    ),
    ("ingredients.csv", "effect_basis", "evidence.csv", {"ingredient_id": "I1"}),
    ("regulations.csv", "ingredient_id", "regulations.csv", {"raw_name": "UREA"}),
    ("regulations.csv", "ref_no", "regulations.csv", {"conditions": "원문번호: 12"}),
    ("regulations.csv", "max_conc_pct", "regulations.csv", {"conditions": "사용한도: 두발용 5%"}),
    ("regulations.csv", "product_scope", "regulations.csv", {"conditions": "[범위: 크림] 1"}),
    ("rules.csv", "ph_min", "rules.csv", {"message": "pH 4 이하"}),
    ("rules.csv", "source_id", "rules.csv", {"message": "근거: PMC123"}),
    ("papers.csv", "doi", "papers.csv", {"url": "https://doi.org/10.1000/x"}),
    ("manufacturers.csv", "public_moq", "manufacturers.csv", {"moq_condition": "1,000개부터"}),
    ("market_entry_checks.csv", "fee_amount", "market_entry_checks.csv", {"fee_note": "100달러"}),
    ("evidence.csv", "conc_pct", "evidence.csv", {"sentence": "5% cream"}),
    (
        "ingredient_market.csv",
        "ingredient_id",
        "ingredient_market.csv",
        {"ingredient_name": "Urea"},
    ),
]


def data(file=None, **changes):
    rows = {name: [dict(row)] for name, row in BASE.items()}
    if file:
        rows[file][0].update(changes)
    return rows


def hints(rows=0):
    return {key: {"rows": str(rows), "use": JUDGED} for key in CHECKS}


def test_every_check_has_a_clue_example():
    assert {(file, column) for file, column, *_ in CLUES} == CHECKS.keys()


@pytest.mark.parametrize(("file", "column", "clue_file", "changes"), CLUES)
def test_blank_with_clue_is_found(file, column, clue_file, changes):
    assert CHECKS[file, column](data()) == []
    filled = data(clue_file, **changes)
    assert len(CHECKS[file, column](filled)) == 1
    assert any(f"{file}: {column}" in e for e in check_hints(filled, hints(), []))


def test_values_are_never_changed():
    rows = data("regulations.csv", conditions="사용한도: 5%", raw_name="UREA")
    before = copy.deepcopy(rows)
    errors = check_hints(rows, hints(), [])
    assert rows == before
    assert errors and all("바로 채우지 말고" in e for e in errors)


def test_accepted_count_passes_and_a_change_fails():
    rows = data("papers.csv", url="https://doi.org/10.1000/x")
    accepted = hints() | {("papers.csv", "doi"): {"rows": "1", "use": JUDGED}}
    assert check_hints(rows, accepted, []) == []
    rows["papers.csv"] *= 2
    assert len(check_hints(rows, accepted, [])) == 1


def test_new_open_blank_column_needs_a_check():
    new = {"file": "papers.csv", "column": "authors", "status": "찾지 못함"}
    assert uncovered([new]) == [("papers.csv", "authors")]
    assert uncovered([new | {"status": "해당 없음"}]) == []


def test_real_files_match():
    assert read_hints().keys() == CHECKS.keys()
    assert uncovered(read_reasons()) == []
    assert not CHECKS.keys() & NO_CLUE.keys()


def test_bad_hint_file_is_rejected(tmp_path):
    path = tmp_path / "hints.csv"
    path.write_text(
        "file,column,rows,use,reason\npapers.csv,doi,x,안내,이유\n", encoding="utf-8-sig"
    )
    with pytest.raises(CheckError):
        read_hints(str(path))
