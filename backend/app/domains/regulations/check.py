"""TL-04 규제 판정. 판매 국가의 조항을 읽어 규칙 코드로 정한다. 화면 API와 Agent가 함께 쓴다.

한도가 문장으로 저장돼 있어 농도와 비교하지 않는다. 형식과 규칙: docs/api/regulation-check-v1.md
"""

from collections.abc import Sequence
from typing import Any, Literal

import psycopg
from pydantic import BaseModel

from backend.app.domains.sources import Source, read_sources

Decision = Literal["prohibited", "restricted", "allowed", "needs_verification"]

NO_COUNTRY = "판매 국가가 정해지지 않았거나 규제 자료가 없는 국가예요."
NO_INGREDIENT = "성분 자료에서 찾지 못한 성분 번호예요."
NO_CLAUSE = "조항 없음: 규제 자료에서 이 성분을 찾지 못했어요. 허용된다는 뜻은 아니에요."
UNCLEAR_CLAUSE = "예외나 용도 조건이 있어 판정을 확정할 수 없는 조항이 있어요."
MIXED_CLAUSES = "금지 조항과 조건부로 쓸 수 있는 조항이 함께 있어요."
MORE_CONDITIONS = "추가 조건이 적힌 조항이 있어요. 원문을 확인해 주세요."
LIMIT_NOT_CHECKED = "한도 초과 여부는 확인하지 않았어요. 한도와 배합 농도를 직접 비교해 주세요."

LIST_NAMES = {"banned": "금지 목록", "restricted": "제한 목록", "allowed_list": "허용 목록"}

COUNTRY_SQL = "SELECT 1 FROM country WHERE country_code = %s AND is_sales_market"

# 합쳐진 옛 번호는 지금 번호로 바꿔 찾는다.
INGREDIENT_SQL = """
SELECT asked.id AS asked_id, i.ingredient_id
FROM unnest(%s::text[]) AS asked(id)
LEFT JOIN ingredient_merge m ON m.old_ingredient_id = asked.id
JOIN ingredient i ON i.ingredient_id = COALESCE(m.ingredient_id, asked.id)
"""

# 어느 관할의 조항이 그 국가에 적용되는지는 View에 있다. 출처를 알려고 조항을 다시 잇는다.
CLAUSE_SQL = """
SELECT v.ingredient_regulation_id, v.ingredient_id, v.list_type, v.needs_verification,
       v.max_concentration, v.product_scope, v.reference, v.source_as_of,
       v.conditions IS NOT NULL AS has_conditions,
       j.name_ko AS jurisdiction, r.source_file_id, s.source_code
FROM v_regulation_by_country v
JOIN ingredient_regulation r USING (ingredient_regulation_id)
JOIN jurisdiction j ON j.jurisdiction_code = v.jurisdiction_code
JOIN source_file f USING (source_file_id)
JOIN data_source s USING (data_source_id)
WHERE v.country_code = %s AND v.ingredient_id = ANY(%s)
ORDER BY array_position(ARRAY['banned', 'restricted', 'allowed_list'], v.list_type::text),
         v.ingredient_regulation_id
"""


class RegulationFact(BaseModel):
    """출처가 있는 조항 하나."""

    fact_id: str
    kind: Literal["regulation"] = "regulation"
    value: str
    source_ids: list[str]
    # 자료에 적힌 기준일. 연도만 있거나(2010) 없을 수 있다.
    as_of_date: str | None


class RegulationCheck(BaseModel):
    ingredient_id: str
    decision: Decision
    # null은 "비교하지 않음"이다. "초과 아님"으로 보여 주면 안 된다.
    limit_exceeded: bool | None = None
    facts: list[RegulationFact] = []
    # 출처가 없는 사유
    reasons: list[str] = []
    # 조항 중 가장 오래된 기준일. 기준일을 모르는 조항이 하나라도 있으면 null이다.
    as_of_date: str | None = None


class RegulationReport(BaseModel):
    country_code: str | None
    items: list[RegulationCheck]
    sources: list[Source]


def decide(clauses: Sequence[dict[str, Any]]) -> tuple[Decision, list[str]]:
    """모든 조항을 본 뒤 하나로 정한다. 금지는 모든 조항이 분명한 금지일 때만이다."""
    if not clauses:
        return "needs_verification", [NO_CLAUSE]
    kinds = {clause["list_type"] for clause in clauses}
    reasons = []
    if any(clause["needs_verification"] for clause in clauses):
        reasons.append(UNCLEAR_CLAUSE)
    if "banned" in kinds and len(kinds) > 1:
        reasons.append(MIXED_CLAUSES)

    decision: Decision
    if reasons:
        decision = "needs_verification"
    elif kinds == {"banned"}:
        return "prohibited", []
    else:
        decision = "restricted" if "restricted" in kinds else "allowed"

    if any(clause["has_conditions"] for clause in clauses):
        reasons.append(MORE_CONDITIONS)
    return decision, [*reasons, LIMIT_NOT_CHECKED]


def _fact(clause: dict[str, Any]) -> RegulationFact:
    title = f"{clause['jurisdiction']} {LIST_NAMES[clause['list_type']]}"
    if clause["reference"]:
        title += f"({clause['reference']})"
    parts = [title]
    if clause["max_concentration"]:
        parts.append(f"최대 농도: {clause['max_concentration']}")
    if clause["product_scope"]:
        parts.append(f"적용 범위: {clause['product_scope']}")
    return RegulationFact(
        fact_id=f"regulation:{clause['ingredient_regulation_id']}",
        value=" · ".join(parts),
        source_ids=[clause["source_code"]],
        as_of_date=clause["source_as_of"],
    )


def _check(ingredient_id: str, clauses: Sequence[dict[str, Any]]) -> RegulationCheck:
    decision, reasons = decide(clauses)
    dates = [clause["source_as_of"] for clause in clauses]
    return RegulationCheck(
        ingredient_id=ingredient_id,
        decision=decision,
        facts=[_fact(clause) for clause in clauses],
        reasons=reasons,
        as_of_date=min(dates) if dates and all(dates) else None,
    )


def check_regulations(
    conn: psycopg.Connection[Any], country: str | None, ingredient_ids: Sequence[str]
) -> RegulationReport:
    """물어본 순서와 번호 그대로 돌려준다. 확인하지 못한 성분도 빼지 않고 사유를 적는다."""

    def unknown(ingredient_id: str, reason: str) -> RegulationCheck:
        return RegulationCheck(
            ingredient_id=ingredient_id, decision="needs_verification", reasons=[reason]
        )

    asked = list(dict.fromkeys(ingredient_ids))
    if country is None or not conn.execute(COUNTRY_SQL, (country,)).fetchone():
        items = [unknown(one, NO_COUNTRY) for one in asked]
        return RegulationReport(country_code=country, items=items, sources=[])

    current = {
        row["asked_id"]: row["ingredient_id"]
        for row in conn.execute(INGREDIENT_SQL, (asked,)).fetchall()
    }
    rows = conn.execute(CLAUSE_SQL, (country, list(current.values()))).fetchall()
    return RegulationReport(
        country_code=country,
        items=[
            _check(one, [row for row in rows if row["ingredient_id"] == current[one]])
            if one in current
            else unknown(one, NO_INGREDIENT)
            for one in asked
        ],
        sources=read_sources(conn, {row["source_file_id"] for row in rows}),
    )
