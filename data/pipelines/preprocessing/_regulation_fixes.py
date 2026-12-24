"""규제 표를 원문과 다시 맞추는 규칙 (apply_regulation_fixes.py에서 사용).

2026-12-24 독립 검토에서 남은 규제 줄을 원문으로 다시 확인해 고친다.
원문 확인은 AI가 했다(사람 검수 아님).
여러 줄에 같이 적용되는 규칙만 여기 두고, 성분·번호마다 다른 값은 표에서 읽는다.
  regulation_fixes.csv           : 한 줄씩 고칠 값
  regulation_ingredient_rules.csv: 뺄 성분, 확인이 필요한 성분, 환산 계수, 빠진 성분, 깨진 이름
  regulation_groups.csv          : 묶음 규제와 그 구성원의 이름 규칙·한도
모든 규칙은 여러 번 돌려도 결과가 같다.
"""

import re

from _common import REG_KEY, reg_id, require
from _limits import NEED_CHECK

Row = dict[str, str]
ItemKey = tuple[str, str, str]
ONE_LIMIT = "원문 한도 하나 · 제품 구분 없음"
NO_FACTOR = " · 한도는 H2O2 환산량 — 환산 계수가 없어 성분 함량과 바로 비교할 수 없음"
LIMITS = ("max_conc_pct", "leave_on_max_pct", "rinse_off_max_pct")
GROUP_LIMITS = (*LIMITS[1:], "limit_scope", "conc_basis", "limit_note")
EU_STYLE = ("EU", "UK", "ASEAN")  # 부속서 번호와 (a)(b) 구분이 같은 관할
PPM_PER_PERCENT = 10_000
PARENT_NAME_LENGTH = 80  # 구성원 행 설명에 적는 묶음 이름의 길이
# regulation_ingredient_rules.csv의 action
DROP, DOUBT, FACTOR, COPY, NAME = "제외", "확인 필요", "환산 계수", "복사", "깨진 이름"
ACTIONS = {DROP, DOUBT, FACTOR, COPY, NAME}


def item_key(row: Row) -> ItemKey:
    return row["jurisdiction_code"], row["list_type"], row["ref_no"]


class IngredientRules:
    """regulation_ingredient_rules.csv를 (처리, 규제 항목, 성분 이름)으로 한 번에 찾는다"""

    def __init__(self, rules: list[Row], ingredients: list[Row]) -> None:
        self.inci_of = {i["ingredient_id"]: i["inci_name"] for i in ingredients}
        self.id_of = {i["inci_name"]: i["ingredient_id"] for i in ingredients}
        self.rules: dict[tuple[str, ItemKey, str], Row] = {}
        for rule in rules:
            require(rule["action"] in ACTIONS and rule["note"], ("없는 처리거나 이유 없음", rule))
            self.rules[rule["action"], item_key(rule), rule["inci_name"]] = rule

    def find(self, action: str, row: Row) -> Row | None:
        inci = "" if action == NAME else self.inci_of.get(row["ingredient_id"], "")
        return self.rules.get((action, item_key(row), inci))


# ── 1. 원문 번호·이름 ──
def fix_number(row: Row) -> None:
    """합쳐진 옛 번호 → 지금 번호, 이웃 칸이 붙은 번호"""
    merged = re.search(r"원문묶음: EU 표 (\w+)번 한 행", row["conditions"])
    if row["jurisdiction_code"] == "EU" and merged and row["ref_no"] != merged[1]:
        row["conditions"] += f" | 옛 번호: {row['ref_no']}(통합본에서 {merged[1]}번으로 합쳐짐)"
        row["ref_no"] = merged[1]
    if (row["jurisdiction_code"], row["ref_no"]) == ("ASEAN", "338 A"):
        row["ref_no"] = "338"


def fix_name(row: Row, rules: IngredientRules) -> None:
    rule = rules.find(NAME, row)
    if rule and row["raw_name"].startswith(rule["value"]):
        row["raw_name"] = row["raw_name"].replace(rule["value"], rule["raw_name"], 1)


# ── 2. 색소: 원문에 숫자 하나로 적힌 완제품 한도 ──
NUMBER = r"(\d+(?:[.,]\d+)?) ?"
COLUMN_END = r"\.?(?= \||$)"
COLOR_LIMITS = {
    "ASEAN": [
        rf"other_limitations: {NUMBER}(%|ppm) max\. concentration"
        r" in the finished products?(?![\w,])"
    ],
    "EU": [rf"최대농도: {NUMBER}(ppm){COLUMN_END}"],
    "UK": [rf"max_concentration: {NUMBER}(ppm){COLUMN_END}"],
    "MX": [
        rf"observaciones: {text}{COLUMN_END}"
        for text in (
            rf"En todos los productos en una concentración no mayor al {NUMBER}(%)",
            rf"{NUMBER}(%) en producto terminado",
            rf"No deberá rebasar el {NUMBER}(%) en el producto terminado",
            rf"Máximo {NUMBER}(%)",
            rf"Al {NUMBER}(%) máximo en producto terminado",
        )
    ],
}


def number(text: str, unit: str = "%") -> str:
    """'0,2' → '0.2', '5' ppm → '0.0005'(%)"""
    value = float(text.replace(",", ".")) / (PPM_PER_PERCENT if unit == "ppm" else 1)
    return f"{value:.6f}".rstrip("0").rstrip(".")


def color_limit(row: Row) -> str:
    """제품 구분 없이 숫자 하나로 적힌 색소 한도(%). 용도가 여럿이거나 원료 순도 기준이면 ''"""
    if row["list_type"] != "colorant":
        return ""
    for pattern in COLOR_LIMITS.get(row["jurisdiction_code"], []):
        if found := re.search(pattern, row["conditions"]):
            return number(found[1], found[2])
    return ""


def fix_color_limit(row: Row) -> None:
    if row["max_conc_pct"]:
        return
    value = color_limit(row)
    if not value:
        return
    row["max_conc_pct"] = row["rinse_off_max_pct"] = value
    if re.search(r"Rinse-off|잠깐 닿는", row["product_scope"]):
        row["limit_note"] = "원문 한도 하나 · 씻어내는 제품만"
    else:
        row["leave_on_max_pct"] = value
        row["limit_note"] = ONE_LIMIT


# ── 3. 한국 색소: 제한조건 글에만 있던 사용 부위와 한도 ──
HAIR_ONLY = "염모용 화장품에만 사용"
LIPS_ONLY = re.compile(r"입술에 적용을 목적으로 하는 화장품의 경우만 (\d+)%")


def fix_korean_color(row: Row) -> None:
    """식약처 보충 색소의 '배합한도 : …' 글을 사용 부위와 숫자 칸으로 옮긴다. 별표 1과 대조함"""
    if (row["jurisdiction_code"], row["list_type"]) != ("KR", "colorant"):
        return
    found = re.search(r"\* 배합한도 : *(.*?) \| 비고:", row["conditions"])
    if not found or not found[1].strip() or row["product_scope"] or row["max_conc_pct"]:
        return
    text = found[1].strip()
    if lips := LIPS_ONLY.fullmatch(text):
        row["limit_note"] = (
            f"입술용 화장품만 사용한도 {lips[1]} % · 그 밖의 제품은 원문에 숫자 한도 없음"
        )
        return
    limit, scope = re.fullmatch(r"(?:(\d+(?:\.\d+)?)%)? ?(.*)", text).groups()
    row["product_scope"] = "염모용 화장품만" if scope == HAIR_ONLY else scope
    if not limit:
        return
    row["max_conc_pct"] = number(limit)
    if scope == HAIR_ONLY:
        row["limit_scope"] = "염모용"
        return
    row["leave_on_max_pct"] = row["rinse_off_max_pct"] = number(limit)
    row["limit_note"] = "원문 한도 하나 · 쓸 수 없는 부위는 product_scope" if scope else ONE_LIMIT


def fix_korean_total(row: Row) -> None:
    """'…의 합계량'으로 적힌 한도: 성분 하나가 아니라 묶음 성분을 더한 값"""
    is_total = row["jurisdiction_code"] == "KR" and "합계량" in row["conditions"]
    if is_total and row["limit_note"] == ONE_LIMIT:
        row["limit_note"] = f"묶음 성분 합계 한도(같은 묶음을 모두 더한 값) · {ONE_LIMIT}"


# ── 4. (a)(b)로 제품을 나눈 한도에서 우리 제품에 맞는 값 ──
PEROXIDE_REF, CHLORATE_REF = "12", "6"


def fix_split_limits(row: Row, rules: IngredientRules) -> None:
    country, kind, ref = item_key(row)
    if country not in EU_STYLE or kind != "restricted" or row["leave_on_max_pct"]:
        return
    peroxide = re.search(r"\(b\) (\d+) ?% of H2O2", row["conditions"])
    if ref == PEROXIDE_REF and peroxide:
        # 징크퍼옥사이드는 원료 순도가 일정하지 않아 계수가 표에 없음
        rule = rules.find(FACTOR, row)
        row["leave_on_max_pct"] = row["rinse_off_max_pct"] = peroxide[1]
        row["conc_basis"], row["basis_factor"] = "H2O2", rule["value"] if rule else ""
        row["limit_note"] = (
            f"수동 확인 · (b) 피부 제품 {peroxide[1]} % · 들어 있거나 나오는 과산화수소 양"
            " · 두발·손톱·구강 제품 별도" + ("" if rule else NO_FACTOR)
        )
    chlorate = re.search(r"\(a\) (\d+) ?% ?\(b\) (\d+) ?%", row["conditions"])
    if ref == CHLORATE_REF and chlorate:
        row["leave_on_max_pct"] = row["rinse_off_max_pct"] = chlorate[2]
        row["limit_note"] = (
            f"원문 번호별 확인 · (b) 치약 외 제품 {chlorate[2]} % · (a) 치약 {chlorate[1]} %"
        )


# ── 5. 이름만으로 대상인지 알 수 없는 성분 ──
def fix_doubtful(row: Row, rules: IngredientRules) -> None:
    """값을 정하지 않고 이유만 적는다"""
    rule = rules.find(DOUBT, row)
    if rule and not row["limit_note"].startswith(NEED_CHECK):
        row["limit_note"] = f"{NEED_CHECK}: {rule['note']}"
        row.update(dict.fromkeys(LIMITS, ""))


# ── 6. 빠진 성분 연결 ──
def with_note(text: str, note: str) -> str:
    return text if note in text else f"{text} | {note}"


def linked_row(row: Row, ingredient_id: str, raw_name: str, **changes: str) -> Row:
    """규제 행을 본떠 다른 성분에 이은 새 행"""
    new = {**row, "ingredient_id": ingredient_id, "raw_name": raw_name, **changes}
    new["reg_id"] = reg_id(new)
    return new


def copied_rows(rows: list[Row], rules: IngredientRules) -> list[Row]:
    """같은 원문 줄에 드는데 빠졌던 성분: 이미 이어진 구성원 행을 본떠 붙인다"""
    new = []
    for row in rows:
        rule = rules.find(COPY, row)
        if rule:
            why = re.sub(r"\(구성원은 식약처가[^)]*\)", f"({rule['note']})", row["conditions"])
            target = rules.id_of[rule["value"]]
            new.append(linked_row(row, target, rule["raw_name"], conditions=why))
    return new


def group_members(rows: dict[str, Row], groups: list[Row], ingredients: list[Row]) -> list[Row]:
    """묶음 규제에서 대상이 분명한 성분 행. 부모 행은 두고, 원료별로 확인할 성분을 적는다"""
    new = []
    for group in groups:
        parent = rows[group["reg_id"]]
        conditions = parent["conditions"]
        if group["members_note"]:
            note = f"성분 연결: {group['members_note']} "
            conditions = re.sub(r"성분 연결: [^|]+", note, conditions)
        country, _, ref = item_key(parent)
        title = f"원문묶음: {country} {ref}번 '{parent['raw_name'][:PARENT_NAME_LENGTH]}'의 구성원"
        changes = {c: group[c] for c in GROUP_LIMITS if group[c]}
        pattern = re.compile(group["inci_pattern"])
        members = [
            linked_row(
                parent,
                i["ingredient_id"],
                i["inci_name"],
                conditions=f"{title} | {conditions}",
                **changes,
            )
            for i in ingredients
            if pattern.fullmatch(i["inci_name"]) and i["inci_name"] != group["except_inci"]
        ]
        require(members, ("묶음의 구성원을 못 찾음", group["reg_id"]))
        new += members
        if group["parent_note"]:
            check = f"{NEED_CHECK}: {group['parent_note']}"
            parent["conditions"] = with_note(parent["conditions"], check)
    return new


# ── 7. 한 줄씩 고치는 표 ──
def apply_edits(rows: dict[str, Row], edits: list[Row]) -> int:
    """regulation_fixes.csv 적용. 지금 값이 표에 적힌 값과 다르면 멈춘다.

    conditions는 글의 일부만 바꾸고, 바꿀 글이 비면 끝에 붙인다
    """
    count = 0
    for edit in edits:
        key, column, old, new = (edit[c] for c in ("reg_id", "column", "old_value", "new_value"))
        require(column not in REG_KEY, ("번호를 바꾸는 칸", key, column))
        require(key in rows, ("고칠 규제 행이 없음", key))
        row = rows[key]
        if column != "conditions":
            if row[column] == new:
                continue
            require(row[column] == old, ("지금 값이 표와 다름", key, column, row[column], old))
            row[column] = new
        else:
            if new and new in row[column]:
                continue
            require(old in row[column], ("바꿀 글이 없음", key, old))
            row[column] = row[column].replace(old, new) if old else with_note(row[column], new)
        count += 1
    return count


ROW_RULES = (fix_number, fix_color_limit, fix_korean_color, fix_korean_total)
INGREDIENT_RULES = (fix_name, fix_split_limits, fix_doubtful)


def fix_rows(
    rows: list[Row],
    edits: list[Row],
    ingredient_rules: list[Row],
    groups: list[Row],
    ingredients: list[Row],
) -> list[Row]:
    """규칙 → 한 줄씩 고침 → 빠진 성분 붙임 순서"""
    rules = IngredientRules(ingredient_rules, ingredients)
    kept = [dict(r) for r in rows if not rules.find(DROP, r)]
    for row in kept:
        for fix in ROW_RULES:
            fix(row)
        for fix in INGREDIENT_RULES:
            fix(row, rules)
    by_id = {r["reg_id"]: r for r in kept}
    apply_edits(by_id, edits)
    new = copied_rows(kept, rules) + group_members(by_id, groups, ingredients)
    for row in kept:
        row["reg_id"] = reg_id(row)
    have = {r["reg_id"] for r in kept}
    kept += [r for r in new if r["reg_id"] not in have]
    require(len({r["reg_id"] for r in kept}) == len(kept), "규제 번호 중복")
    return kept
