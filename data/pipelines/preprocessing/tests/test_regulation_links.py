"""apply_regulation_links.py: 묶음 규제에 빠진 성분 잇기(데이터 없이)"""

import csv

import apply_regulation_links as links
import pytest
from _common import CheckError, reg_id

COLUMNS = (
    "reg_id ingredient_id jurisdiction_code raw_name list_type status ref_no max_conc_pct"
    " leave_on_max_pct rinse_off_max_pct limit_scope conc_basis basis_factor limit_note"
    " product_scope conditions source_id"
).split()
MODES = ("", links.DIRECT, links.CONDITIONAL)
INGREDIENTS = [
    {"ingredient_id": "I1", "name_ko": "가염", "inci_name": "A SALT"},
    {"ingredient_id": "I2", "name_ko": "나염", "inci_name": "B SALT"},
    {"ingredient_id": "I3", "name_ko": "인체배양액", "inci_name": ""},
]


def reg(country, name, conditions="", ingredient="", source="22"):
    row = dict.fromkeys(COLUMNS, "") | {
        "jurisdiction_code": country,
        "raw_name": name,
        "list_type": "restricted",
        "status": "restricted",
        "ref_no": "2a",
        "leave_on_max_pct": "1",
        "conditions": conditions,
        "ingredient_id": ingredient,
        "source_id": source,
    }
    return row | {"reg_id": reg_id(row)}


def link(row, name="나염", inci="B SALT", mode=""):
    return {
        "like_reg_id": row["reg_id"],
        "mode": mode,
        "name_ko": name,
        "inci_name": inci,
        "note": "염",
        "approved_on": "2026-12-27",
    }


def test_member_copies_rule_and_is_repeatable():
    parent = reg("EU", "Acid and its salts", "PDF쪽: 1", ingredient="I1")
    once = links.link_rows([parent], [link(parent)], INGREDIENTS)
    assert once[0] == parent
    new = once[1]
    assert (new["ingredient_id"], new["raw_name"], new["leave_on_max_pct"]) == ("I2", "B SALT", "1")
    assert new["reg_id"] == reg_id(new) != parent["reg_id"]
    assert new["conditions"].startswith(
        "원문묶음: EU 2a번 'Acid and its salts'의 구성원 | PDF쪽: 1"
    )
    assert links.APPROVED in new["conditions"]
    assert links.link_rows(once, [link(parent)], INGREDIENTS) == once


def test_korean_and_missing_inci_use_korean_name():
    korean = reg("KR", "가염", "원료명: 산 및 그 염류", ingredient="I1")
    parent = reg("EU", "Human products")
    rows = links.link_rows(
        [korean, parent], [link(korean), link(parent, "인체배양액", "")], INGREDIENTS
    )
    assert [r["raw_name"] for r in rows[2:]] == ["나염", "인체배양액"]
    assert "원문묶음" not in rows[2]["conditions"]


def test_sibling_glossary_name_is_dropped():
    row = reg("UK", "a salt", "원문묶음: x | glossary_name: a salt, | max: 1", ingredient="I1")
    assert links.link_rows([row], [link(row)], INGREDIENTS)[1]["conditions"].startswith(
        "원문묶음: x | max: 1"
    )


def test_direct_fills_only_empty_link():
    empty, taken = reg("KR", "나"), reg("KR", "다", ingredient="I1")
    rows = links.link_rows([empty], [link(empty, mode=links.DIRECT)], INGREDIENTS)
    assert [r["ingredient_id"] for r in rows] == ["I2"]
    with pytest.raises(CheckError):
        links.link_rows([taken], [link(taken, mode=links.DIRECT)], INGREDIENTS)


def test_conditional_ban_is_not_a_plain_ban():
    parent = reg(
        "KR", "배양액(기준에 맞으면 제외)", "예외 있는 금지: 단서 | PDF쪽: 70", source="38"
    )
    parent |= {"list_type": "prohibited", "status": "prohibited", "limit_note": "확인 필요: 메모"}
    parent["reg_id"] = reg_id(parent)
    item = link(parent, "인체배양액", "", links.CONDITIONAL) | {"note": "기준에 안 맞을 때만 금지"}
    once = links.link_rows([parent], [item], INGREDIENTS)
    new = once[1]
    assert once[0] == parent
    assert (new["list_type"], new["status"], new["limit_note"]) == ("prohibited", "restricted", "")
    assert new["conditions"].startswith("조건부 금지: 기준에 안 맞을 때만 금지 | 원문묶음: KR")
    assert "예외 있는 금지" not in new["conditions"] and "PDF쪽: 70" in new["conditions"]
    assert links.link_rows(once, [item], INGREDIENTS) == once
    with pytest.raises(CheckError):
        links.link_rows([parent | {"status": "restricted"}], [item], INGREDIENTS)


@pytest.mark.parametrize(
    "change", [{"like_reg_id": "없음"}, {"name_ko": "없음"}, {"inci_name": "C"}]
)
def test_unknown_link_stops(change):
    row = reg("EU", "x")
    with pytest.raises(CheckError):
        links.link_rows([row], [link(row) | change], INGREDIENTS)


def test_table_has_no_duplicates_and_reasons():
    with open(links.LINKS, encoding="utf-8", newline="") as f:
        table = list(csv.DictReader(f))
    keys = {(r["like_reg_id"], r["name_ko"]) for r in table}
    assert len(keys) == len(table) == 388
    assert all(r["note"] and r["approved_on"] and r["mode"] in MODES for r in table)
