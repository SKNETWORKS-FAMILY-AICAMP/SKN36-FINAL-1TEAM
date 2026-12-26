"""_regulation_fixes.py: 규제 표를 원문과 다시 맞추는 규칙(데이터 없이)"""

import csv
import os
import re
from collections import Counter

import _regulation_fixes as fixes
import pytest
from _common import CheckError
from _limits import NEED_CHECK
from apply_regulation_fixes import recounted

COLUMNS = (
    "reg_id ingredient_id jurisdiction_code raw_name list_type status ref_no max_conc_pct"
    " leave_on_max_pct rinse_off_max_pct limit_scope conc_basis basis_factor limit_note"
    " product_scope conditions source_id"
).split()
FOLDER = os.path.dirname(fixes.__file__)
INGREDIENTS = [
    {"ingredient_id": f"I{n}", "inci_name": name}
    for n, name in enumerate(
        (
            "UREA PEROXIDE",
            "ZINC PEROXIDE",
            "LYSOPHOSPHATIDYLETHANOLAMINE",
            "PIROCTONE OLAMINE",
            "POLYURETHANE-17",
            "ISOBUTYLPARABEN",
            "SODIUM ISOBUTYLPARABEN",
        )
    )
]
ID_OF = {i["inci_name"]: i["ingredient_id"] for i in INGREDIENTS}


def table(name):
    with open(os.path.join(FOLDER, f"{name}.csv"), encoding="utf-8", newline="") as f:
        return list(csv.DictReader(f))


RULES = fixes.IngredientRules(table("regulation_ingredient_rules"), INGREDIENTS)
GROUPS = {g["reg_id"]: re.compile(g["inci_pattern"]) for g in table("regulation_groups")}


def reg(country, kind, ref, conditions="", **values):
    row = dict.fromkeys(COLUMNS, "")
    return (
        row
        | {"jurisdiction_code": country, "list_type": kind, "ref_no": ref, "conditions": conditions}
        | values
    )


def limits(row):
    return row["max_conc_pct"], row["leave_on_max_pct"], row["rinse_off_max_pct"]


def test_merged_number_moves_only_when_different():
    merged = reg("EU", "restricted", "158", "원문묶음: EU 표 157번 한 행: x")
    same = reg("EU", "restricted", "157", "원문묶음: EU 표 157번 한 행: x")
    uk = reg("UK", "restricted", "158", "원문묶음: EU 표 157번 한 행: x")
    for row in (merged, same, uk):
        fixes.fix_number(row)
    assert (merged["ref_no"], same["ref_no"], uk["ref_no"]) == ("157", "157", "158")
    assert "옛 번호: 158" in merged["conditions"]


@pytest.mark.parametrize(
    ("country", "conditions", "expected"),
    [
        (
            "ASEAN",
            "색: Violet | other_limitations: 5 ppm max. concentration in the finished product"
            " | PDF쪽: 1",
            "0.0005",
        ),
        ("ASEAN", "other_limitations: 3% max. concentration in the finished product", "3"),
        # 색소 원료 속 불순물 기준은 완제품 한도가 아님
        (
            "ASEAN",
            "other_limitations: Max. 5 ppm 3,3'-dimethylbenzidine in the colouring agent",
            "",
        ),
        ("EU", "최대농도: 5ppm | PDF쪽: 398", "0.0005"),
        ("EU", "최대농도: (a) 5 ppm (b) 1 ppm", ""),
        ("MX", "observaciones: Al 0,2% máximo en producto terminado. | estado: vigente", "0.2"),
        ("MX", "observaciones: Máximo 3% en productos para labios | estado: vigente", ""),
    ],
)
def test_color_limit(country, conditions, expected):
    assert fixes.color_limit(reg(country, "colorant", "1", conditions)) == expected


def test_color_limit_keeps_rinse_off_scope():
    row = reg(
        "EU", "colorant", "67", "최대농도: 5ppm | PDF쪽: 398", product_scope="Rinse-off products"
    )
    fixes.fix_color_limit(row)
    assert limits(row) == ("0.0005", "", "0.0005")


@pytest.mark.parametrize(
    ("text", "scope", "number"),
    [
        (
            "3% 눈 주위 및 입술에 사용할 수 없음",
            "눈 주위 및 입술에 사용할 수 없음",
            ("3", "3", "3"),
        ),
        ("눈 주위에 사용할 수 없음", "눈 주위에 사용할 수 없음", ("", "", "")),
        ("0.5% 염모용 화장품에만 사용", "염모용 화장품만", ("0.5", "", "")),
        ("입술에 적용을 목적으로 하는 화장품의 경우만 3%", "", ("", "", "")),
        ("4%", "", ("4", "4", "4")),
    ],
)
def test_korean_color_text(text, scope, number):
    row = reg("KR", "colorant", "", f"* 배합한도 : {text} | 비고: x")
    fixes.fix_korean_color(row)
    assert (row["product_scope"], limits(row)) == (scope, number)


def test_peroxide_factor_only_for_known_formula():
    text = "최대농도: (a) 12 % of H2O2 (b) 4 % of H2O2 , present or released (c) 2 % of H2O2"
    known = reg("EU", "restricted", "12", text, ingredient_id=ID_OF["UREA PEROXIDE"])
    zinc = reg("EU", "restricted", "12", text, ingredient_id=ID_OF["ZINC PEROXIDE"])
    other = reg("EU", "restricted", "12", "최대농도: (a) 1 %", ingredient_id=ID_OF["UREA PEROXIDE"])
    for row in (known, zinc, other):
        fixes.fix_split_limits(row, RULES)
    assert (known["leave_on_max_pct"], known["basis_factor"]) == ("4", "0.3615")
    assert zinc["basis_factor"] == "" and "환산 계수가 없어" in zinc["limit_note"]
    assert limits(other) == ("", "", "")


def test_wrong_amine_removed_but_korean_row_stays():
    assert RULES.find(
        fixes.DROP,
        reg("EU", "restricted", "61", ingredient_id=ID_OF["LYSOPHOSPHATIDYLETHANOLAMINE"]),
    )
    assert not RULES.find(
        fixes.DROP,
        reg("KR", "restricted", "61", ingredient_id=ID_OF["LYSOPHOSPHATIDYLETHANOLAMINE"]),
    )
    assert not RULES.find(
        fixes.DROP, reg("EU", "restricted", "61", ingredient_id=ID_OF["PIROCTONE OLAMINE"])
    )


def test_need_check_rows_have_no_number():
    row = reg(
        "MX",
        "restricted",
        "84-2",
        ingredient_id=ID_OF["POLYURETHANE-17"],
        max_conc_pct="2.5",
        leave_on_max_pct="2.5",
    )
    fixes.fix_doubtful(row, RULES)
    assert row["limit_note"].startswith(NEED_CHECK) and limits(row) == ("", "", "")


@pytest.mark.parametrize(
    ("name", "expected"),
    [
        ("ALUMINUM STARCH OCTENYLSUCCINATE", True),
        ("ALUMINUM CHLOROHYDRATE", True),
        ("POTASSIUM ALUM", True),
        # 원문이 뺀 색소·불소·지르코늄 항목과 같은 물질일 수 있는 것
        ("ALUMINUM HYDROXIDE", False),
        ("ALUMINUM STEARATE", False),
        ("ALUMINUM FLUORIDE", False),
        ("ALUMINUM ZIRCONIUM TETRACHLOROHYDRATE", False),
        ("MAGNESIUM ALUMINUM SILICATE", False),
        ("ALUMINA", False),
    ],
)
def test_aluminium_members(name, expected):
    assert bool(GROUPS["REG-EU-dd47380e64c4"].fullmatch(name)) is expected


@pytest.mark.parametrize(
    ("name", "expected"),
    [("NONOXYNOL-9", True), ("NONOXYNOL-9 PHOSPHATE", False), ("NONYL NONOXYNOL-10", False)],
)
def test_nonoxynol_members(name, expected):
    assert bool(GROUPS["REG-EU-25fe2eb41871"].fullmatch(name)) is expected


def test_edit_stops_when_current_value_changed():
    edit = {"reg_id": "A", "column": "max_conc_pct", "old_value": "7", "new_value": ""}
    rows = {"A": reg("MX", "restricted", "48", max_conc_pct="7")}
    assert fixes.apply_edits(rows, [edit]) == 1
    assert fixes.apply_edits(rows, [edit]) == 0  # 다시 돌려도 그대로
    rows["A"]["max_conc_pct"] = "5"
    with pytest.raises(CheckError):
        fixes.apply_edits(rows, [edit])


def test_edit_cannot_touch_key_columns():
    edit = {"reg_id": "A", "column": "ref_no", "old_value": "1", "new_value": "2"}
    with pytest.raises(CheckError):
        fixes.apply_edits({"A": reg("EU", "restricted", "1")}, [edit])


def test_fix_table_has_one_reason_per_edit():
    edits = table("regulation_fixes")
    assert edits and all(e["reason"].startswith("AI 확인") and e["issue"].isdigit() for e in edits)
    for edit in edits:
        if edit["column"] == "limit_note" and edit["new_value"].startswith(NEED_CHECK):
            numbers = [
                e for e in edits if e["reg_id"] == edit["reg_id"] and e["column"].endswith("_pct")
            ]
            assert not any(e["new_value"] for e in numbers)


# 아직 시행 전인 규제 → limit_note에 있어야 하는 날짜(공식 원문 기준, #100)
EU_DATES = ("2027-01-01", "2028-07-01")
START_DATES = {
    "REG-EU-13c0d72cd567": EU_DATES,  # 부속서 II 각주 13
    "REG-EU-1e2c2722cc50": EU_DATES,  # 여기부터 부속서 III 각주 46
    "REG-EU-14e0ba810feb": EU_DATES,
    "REG-EU-2320a5aa3782": EU_DATES,
    "REG-EU-964d13cf09df": EU_DATES,
    "REG-EU-e3d99fe90b98": EU_DATES,
    "REG-EU-abbe7b6f171e": EU_DATES,
    "REG-EU-dd47380e64c4": EU_DATES,
    "REG-EU-a38958eb73a4": EU_DATES,
    "REG-EU-fd7b6142346e": EU_DATES,
    "REG-EU-9ec2e0b2fe15": (*EU_DATES, "2028-08-01"),  # 각주 46·47
    "REG-EU-76a59ebd2b83": EU_DATES,  # 부속서 VI 각주 10
    "REG-ASEAN-8de02214035f": ("2027-04-24",),
    "REG-ASEAN-8a6012dd0455": ("2027-04-24", "말레이시아는 예외"),
    "REG-ASEAN-51c91bd0bf5f": ("2027-11-17",),
    "REG-ASEAN-30829bbe8fa5": ("2027-11-17",),
    "REG-ASEAN-1cbc97a9a47f": ("2027-11-19",),
    "REG-ASEAN-9c794bf2b6c6": ("2028-04-29",),
    "REG-ASEAN-438126787c6c": ("2028-04-29",),
    "REG-ASEAN-0cbd05fc5cbd": ("2028-11-17", "2027-11-17"),
    "REG-ASEAN-18c8fc0d4dcf": ("2029-04-29",),
    "REG-KR-9d94d88fd3c8": ("2025-09-02", "3년", "아직 시행 전"),
}
ALUMINUM_GROUP = "REG-EU-dd47380e64c4"


@pytest.mark.parametrize(("reg_id", "expected"), START_DATES.items())
def test_pending_rule_keeps_its_start_date(reg_id, expected):
    """시행일이 빠지면 아직 시행 전인 규제가 이미 시행 중으로 보임"""
    notes = [
        e["new_value"]
        for e in table("regulation_fixes")
        if (e["reg_id"], e["column"]) == (reg_id, "limit_note")
    ]
    assert notes and all(text in notes[-1] for text in expected)


def test_aluminum_members_get_the_start_dates():
    """묶음의 구성원 행은 묶음 표의 문구를 받으므로 거기에도 날짜가 있어야 함"""
    (group,) = [g for g in table("regulation_groups") if g["reg_id"] == ALUMINUM_GROUP]
    assert all(date in group["limit_note"] for date in EU_DATES)


def test_missing_member_is_copied_once():
    row = reg("MX", "preservative", "4", raw_name="x", ingredient_id=ID_OF["ISOBUTYLPARABEN"])
    other = reg("EU", "preservative", "4", ingredient_id=ID_OF["ISOBUTYLPARABEN"])
    (new,) = fixes.copied_rows([row, other], RULES)
    assert new["ingredient_id"] == ID_OF["SODIUM ISOBUTYLPARABEN"]
    assert new["raw_name"] == "sodium isobutylparaben" and new["reg_id"] != row["reg_id"]


def test_broken_name_is_repaired_only_for_its_number():
    broken = "Gases (petroleum), C catalytic reformer, if 6-8 they contain"
    rows = [reg("EU", "prohibited", ref, raw_name=broken) for ref in ("510", "999")]
    for row in rows:
        fixes.fix_name(row, RULES)
    assert "C6-8 catalytic reformer, if they" in rows[0]["raw_name"]
    assert rows[1]["raw_name"] == broken


def test_country_counts_can_go_down():
    text = "규제 1,001행(원문 900·식약처 보충 101 | 금지 10·제한 5) · 원문 변환"
    before = Counter({"규제": 1001, "원문": 900, "식약처 보충": 101, "금지": 10, "제한": 5})
    after = Counter({"규제": 999, "원문": 898, "식약처 보충": 101, "금지": 10, "제한": 3})
    assert (
        recounted(text, before, after)
        == "규제 999행(원문 898·식약처 보충 101 | 금지 10·제한 3) · 원문 변환"
    )
    with pytest.raises(CheckError):
        recounted(text, after, before)
