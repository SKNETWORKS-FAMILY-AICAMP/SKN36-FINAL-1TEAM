"""load_neo4j.py가 쓰는 순수 함수: 성분끼리의 관계(ERD 2026-12-25)

  - 규칙(rules)의 성분 그룹과 충돌·시너지, 논문에서 확인한 시너지
  - 함께 쓰는 성분, 비슷한 성분, 제품 유형별 성분
판정은 PostgreSQL의 규칙과 규칙 코드가 한다. 이 관계는 에이전트가 후보를 찾는 데만 쓴다.
"""

import re

from _common import require

GROUP_PREFIX = "G-"
SYNERGY = (
    "시너지"  # rules.kind의 앞말이자 evidence.relation의 값. '시너지 후보'는 관계로 만들지 않는다
)
CO_USE_PROPS = ("product_type", "product_count", "share_pct")
USED_IN_PROPS = ("product_count", "type_product_total", "share_pct")
RELATED_PROPS = ("relation", "note", "review_status")


def pick(row: dict, names: tuple[str, ...]) -> dict:
    return {name: row[name] for name in names}


def with_source(row: dict, names: tuple[str, ...], sources: dict) -> dict:
    """집계값에는 출처 표기가 꼭 있어야 한다(Open Beauty Facts, ODbL)"""
    return {**pick(row, names), "source_name": sources[row["source_id"]]}


def link(start: str, end: str, props: dict | None = None) -> dict:
    return {"start": start, "end": end, "props": props or {}}


def rule_graph(rules: list[dict], ingredients: list[dict]) -> tuple[list[dict], dict]:
    """(그룹 노드, {관계 이름: 행}). 그룹 정규식은 규칙 코드와 같이 대문자 INCI 이름에 맞춘다"""
    groups = {
        r["rule_id"].removeprefix(GROUP_PREFIX): r for r in rules if r["rule_type"] == "group"
    }
    members = []
    for group_id, rule in groups.items():
        pattern = re.compile(rule["target_a"])
        members += [
            link(i["ingredient_id"], group_id)
            for i in ingredients
            if i["inci_name"] and pattern.search(i["inci_name"].upper())
        ]
    pairs: dict[str, list[dict]] = {"RULE_CONFLICT": [], "RULE_SYNERGY": []}
    for rule in rules:
        if rule["rule_type"] != "conflict":
            continue
        ends = (rule["target_a"], rule["target_b"])
        require(set(ends) <= set(groups), f"규칙이 없는 그룹을 가리킴: {rule['rule_id']} {ends}")
        name = "RULE_SYNERGY" if rule["kind"].startswith(SYNERGY) else "RULE_CONFLICT"
        pairs[name].append(link(*ends, pick(rule, ("rule_id", "kind", "severity", "message"))))
    nodes = [{"group_id": group_id, "message": r["message"]} for group_id, r in groups.items()]
    return nodes, {"IN_GROUP": members, **pairs}


def paper_synergies(evidence: list[dict]) -> list[dict]:
    """논문 근거가 시너지라고 한 성분 쌍. 근거마다 하나씩이라 검수 상태와 출처를 따라갈 수 있다"""
    names = ("evidence_key", "paper_id", "review_status", "test_subject")
    return [
        link(row["ingredient_id"], row["ingredient_b"], pick(row, names))
        for row in evidence
        if row["relation"] == SYNERGY and row["ingredient_id"] and row["ingredient_b"]
    ]


def usage_graph(source: dict) -> tuple[list[dict], dict]:
    """(제품 유형 노드, {관계 이름: 행})"""
    sources = {row["source_id"]: row["name"] for row in source["sources"]}
    used, together = source["product_type_ingredients"], source["ingredient_co_use"]
    types = sorted({row["product_type"] for row in used})
    return [{"product_type": name} for name in types], {
        "USED_IN": [
            link(r["ingredient_id"], r["product_type"], with_source(r, USED_IN_PROPS, sources))
            for r in used
        ],
        "CO_USED_WITH": [
            link(r["ingredient_a"], r["ingredient_b"], with_source(r, CO_USE_PROPS, sources))
            for r in together
        ],
        "RELATED_TO": [
            link(r["ingredient_id"], r["related_id"], pick(r, RELATED_PROPS))
            for r in source["ingredient_related"]
        ],
    }
