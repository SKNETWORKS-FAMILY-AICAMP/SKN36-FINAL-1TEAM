"""빈칸인데 답이 될 만한 글이 데이터 안에 있는 행을 찾는다 (verify_outputs.py에서 사용).

blank_reasons.csv는 빈칸에 이유가 적혔는지만 본다. 이 검사는 '찾지 못함'·'확인 필요'로 적은
빈칸 가운데 같은 행이나 다른 표에 단서가 있는 행을 세어, blank_hints.csv에 적은 수와 다르면
알린다(담당자 요청 2026-12-27).

값을 채우거나 고치지 않는다. 단서는 답이 아닐 수 있다(예: 한도 숫자가 염모제 것).
use가 '판정·등급'인 칸은 채우면 규제 판정이나 효능 등급이 바뀔 수 있어 담당자가 정한다.
"""

import json
import os
import re
from collections import defaultdict
from collections.abc import Callable, Collection

from _blank_reasons import NOT_APPLICABLE, Row, is_blank
from _common import rd, require
from _matching import name_key
from _regulation_fixes import LIMITS

Data = dict[str, list[Row]]
HINTS = os.path.join(os.path.dirname(os.path.abspath(__file__)), "blank_hints.csv")
JUDGED, INFO = "판정·등급", "안내"
EXAMPLES = 3
UNUSED_RANK = "9"  # 효능 근거로 쓰지 않는 문장

CAS = re.compile(r"CAS\s*(?:No\.?|번호)?\s*:?\s*(\d{2,7}-\d\d-\d)\b")
REF_NO = re.compile(r"원문번호: *\d+|원문묶음: [^|']*?\d+번")
USE = re.compile(r"\[범위:|Field of application|사용 범위】")
LIMIT = re.compile(
    r"(?:max_concentration|최대농도|concentracion_maxima|사용한도|배합한도 ?|상한[^:|]*"
    r"|Maximum (?:authorised )?concentration[^:|]*)\s*:\s*[^|]*?\d+(?:[.,]\d+)?",
    re.IGNORECASE,
)
PH = re.compile(r"\d(?:\.\d+)?\s*[~–-]\s*\d|pH\s*\d")
PERCENT = re.compile(r"\d(?:\.\d+)?\s*%")
QUANTITY = re.compile(r"\d[\d,]*\s*(?:개|ea|pcs|kg)", re.IGNORECASE)
PAPER_NO = re.compile(r"PMC\d+|PMID|https?:")
DATE = re.compile(
    r"(?:시행|effective|개정|발효)[^/|]{0,25}20\d\d|20\d\d[-.]\d+[-.]\d+[^/|]{0,8}(?:시행|개정|발효)",
    re.IGNORECASE,
)


def _blank_with(file: str, column: str, clue: str, pattern: re.Pattern[str]):
    """한 행 안에서 column은 비었는데 clue 칸에 pattern이 있는 행"""

    def find(data: Data) -> list[Row]:
        return [r for r in data[file] if is_blank(r[column]) and pattern.search(r[clue])]

    return find


def _one_name(file: str, column: str, name: str):
    """성분 번호는 비었는데 이름이 성분 사전의 한 성분과 똑같은 행"""

    def find(data: Data) -> list[Row]:
        owners = defaultdict(set)
        for alias in data["ingredient_aliases.csv"]:
            owners[alias["alias_key"]].add(alias["ingredient_id"])
        rows = (r for r in data[file] if is_blank(r[column]))
        return [r for r in rows if len(owners.get(name_key(r[name]), ())) == 1]

    return find


def _limits(data: Data) -> list[Row]:
    return [
        r
        for r in data["regulations.csv"]
        if r["status"] != "prohibited"
        and all(is_blank(r[c]) for c in (*LIMITS, "limit_note"))
        and LIMIT.search(r["conditions"])
    ]


def _inci(data: Data) -> list[Row]:
    named = {a["ingredient_id"] for a in data["ingredient_aliases.csv"] if a["kind"] == "표준 INCI"}
    rows = data["ingredients.csv"]
    return [r for r in rows if is_blank(r["inci_name"]) and r["ingredient_id"] in named]


def _cas(data: Data) -> list[Row]:
    found = defaultdict(set)
    for r in data["regulations.csv"]:
        if r["ingredient_id"] and "원문묶음" not in r["conditions"]:
            found[r["ingredient_id"]].update(CAS.findall(r["conditions"]))
    rows = data["ingredients.csv"]
    return [
        r for r in rows if is_blank(r["cas_no"]) and len(found.get(r["ingredient_id"], ())) == 1
    ]


def _effect_codes(data: Data) -> list[Row]:
    def graded(row: Row) -> bool:
        basis = json.loads(row["effect_basis"] or "{}")
        return any(
            isinstance(v, dict) and v.get("등급") in ("A", "B", "C")
            for k, v in basis.items()
            if not k.startswith("_")
        )

    return [r for r in data["ingredients.csv"] if is_blank(r["effect_codes"]) and graded(r)]


def _effect_basis(data: Data) -> list[Row]:
    used = {
        r["ingredient_id"]
        for r in data["evidence.csv"]
        if r["evidence_type"] == "efficacy" and r["evidence_rank"] != UNUSED_RANK
    }
    rows = data["ingredients.csv"]
    return [r for r in rows if is_blank(r["effect_basis"]) and r["ingredient_id"] in used]


def _ph(data: Data) -> list[Row]:
    return [
        r
        for r in data["rules.csv"]
        if r["rule_type"] == "ph"
        and (is_blank(r["ph_min"]) or is_blank(r["ph_max"]))
        and PH.search(r["message"])
    ]


# (표, 열) → 단서가 있는 행을 찾는 함수
CHECKS: dict[tuple[str, str], Callable[[Data], list[Row]]] = {
    ("sources.csv", "effective_date"): _blank_with(
        "sources.csv", "effective_date", "check_note", DATE
    ),
    ("sources.csv", "license_url"): _blank_with(
        "sources.csv", "license_url", "license_terms", re.compile("https?://")
    ),
    ("ingredients.csv", "inci_name"): _inci,
    ("ingredients.csv", "cas_no"): _cas,
    ("ingredients.csv", "effect_codes"): _effect_codes,
    ("ingredients.csv", "effect_basis"): _effect_basis,
    ("regulations.csv", "ingredient_id"): _one_name("regulations.csv", "ingredient_id", "raw_name"),
    ("regulations.csv", "ref_no"): _blank_with("regulations.csv", "ref_no", "conditions", REF_NO),
    ("regulations.csv", "max_conc_pct"): _limits,
    ("regulations.csv", "product_scope"): _blank_with(
        "regulations.csv", "product_scope", "conditions", USE
    ),
    ("rules.csv", "ph_min"): _ph,
    ("rules.csv", "source_id"): _blank_with("rules.csv", "source_id", "message", PAPER_NO),
    ("papers.csv", "doi"): _blank_with("papers.csv", "doi", "url", re.compile(r"10\.\d{4}")),
    ("manufacturers.csv", "public_moq"): _blank_with(
        "manufacturers.csv", "public_moq", "moq_condition", QUANTITY
    ),
    ("market_entry_checks.csv", "fee_amount"): _blank_with(
        "market_entry_checks.csv", "fee_amount", "fee_note", re.compile(r"\d")
    ),
    ("evidence.csv", "conc_pct"): lambda data: [
        r
        for r in data["evidence.csv"]
        if r["evidence_type"] in ("efficacy", "combo")
        and is_blank(r["conc_pct"])
        and PERCENT.search(r["sentence"])
    ],
    ("ingredient_market.csv", "ingredient_id"): _one_name(
        "ingredient_market.csv", "ingredient_id", "ingredient_name"
    ),
}
# 단서를 볼 칸이 없거나 다른 검사가 함께 보는 열 → 까닭
NO_CLUE = {
    ("regulations.csv", "leave_on_max_pct"): "max_conc_pct와 함께 봄",
    ("regulations.csv", "rinse_off_max_pct"): "max_conc_pct와 함께 봄",
    ("regulations.csv", "limit_note"): "검사 7-10-2가 봄(_regulation_scope.py)",
    ("regulations.csv", "basis_factor"): "계산할 수 없는 까닭이 limit_note에 있음",
    ("rules.csv", "ph_max"): "ph_min과 함께 봄",
    ("manufacturers.csv", "biz_no"): "표 안에 단서가 될 칸이 없음",
    ("manufacturers.csv", "formulations"): "표 안에 단서가 될 칸이 없음",
    ("market_entry_checks.csv", "currency"): "fee_amount와 함께 봄",
    ("price_bands.csv", "price_low"): "검사 7-11이 status와 함께 봄",
    ("price_bands.csv", "price_mid"): "검사 7-11이 status와 함께 봄",
    ("price_bands.csv", "price_high"): "검사 7-11이 status와 함께 봄",
}


def read_hints(path: str = HINTS) -> dict[tuple[str, str], Row]:
    hints = rd(path)
    for h in hints:
        require(
            h["rows"].isdigit() and h["use"] in (JUDGED, INFO) and h["reason"].strip(),
            ("행 수·쓰임·이유가 잘못됨", h),
        )
    by_column = {(h["file"], h["column"]): h for h in hints}
    require(len(by_column) == len(hints), "blank_hints.csv: 같은 열이 두 번 나옴")
    require(by_column.keys() == CHECKS.keys(), "blank_hints.csv와 CHECKS의 열이 다름")
    return by_column


def uncovered(reasons: list[Row]) -> list[tuple[str, str]]:
    """'찾지 못함'·'확인 필요'로 비워 두고 단서 검사도, 하지 않는 까닭도 없는 열"""
    open_columns = {(r["file"], r["column"]) for r in reasons if r["status"] != NOT_APPLICABLE}
    return sorted(open_columns - CHECKS.keys() - NO_CLUE.keys())


def check_hints(
    data: Data,
    hints: dict[tuple[str, str], Row],
    reasons: list[Row],
    grown: Collection[str] = (),
) -> list[str]:
    """실패 목록. 필요한 표가 없으면 다른 검사가 알리므로 건너뛴다

    grown: 새 논문을 더한 표. 행 수가 늘어나므로 견주지 않는다"""
    errors = [
        f"{file}: {column}의 빈칸에 단서 검사가 없음 — _blank_hints.py의 CHECKS나 NO_CLUE에 적을 것"
        for file, column in uncovered(reasons)
    ]
    needed = {file for file, _ in CHECKS} | {"ingredient_aliases.csv"}
    if any(not data.get(file) for file in needed):
        return errors
    for (file, column), find in CHECKS.items():
        if file in grown:
            continue
        rows, hint = find(data), hints[file, column]
        if len(rows) == int(hint["rows"]):
            continue
        keys = [next(iter(r.values())) for r in rows[:EXAMPLES]]
        advice = "값을 바로 채우지 말고 담당자에게 확인" if hint["use"] == JUDGED else "원문 확인"
        errors.append(
            f"{file}: {column}이 비었는데 단서가 있는 행 수가 다름 (적힌 {hint['rows']}행, "
            f"실제 {len(rows)}행, 예: {keys}) — {advice} 후 blank_hints.csv를 고칠 것"
        )
    return errors
