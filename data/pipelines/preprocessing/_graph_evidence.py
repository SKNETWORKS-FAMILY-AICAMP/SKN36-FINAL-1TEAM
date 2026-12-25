"""load_neo4j.py가 쓰는 순수 함수: 그래프에 넣을 논문 근거를 고름

PostgreSQL의 evidence에는 근거 번호·결과 방향이 없어 27_evidence_labels.py가 만든
Neo4j용/evidence_neo4j.csv에서 가져온다. 두 표가 같은 시점의 것이 아니면 멈춘다.
"""

from collections import Counter

from _common import EVIDENCE_LABELS, require

FALSE_MATCH = "오탐 제외"
# PostgreSQL의 evidence와 견줄 열(농도·쓰는 순서는 숫자로 바꿔 견줌)
SHARED_COLS = (
    "evidence_type",
    "ingredient_id",
    "ingredient_b",
    "effect_code",
    "conc_pct",
    "relation",
    "paper_id",
    "sentence",
    "review_status",
    "evidence_rank",
)
LINK_COLS = ("ingredient_id", "ingredient_b", "effect_code", "paper_id")
NODE_COLS = (
    "evidence_key",
    "evidence_type",
    "sentence",
    "conc_pct",
    "relation",
    "review_status",
    "finding_type",
    "result_direction",
    "test_subject",
    "test_route",
    "test_condition",
    "sentence_section",
    "label_method",
    "evidence_rank",
    "exclude_reason",
)
NUMBERS = {"conc_pct": float, "evidence_rank": int}


def typed(row):
    """CSV의 빈 칸은 없음(None)으로, 숫자 열은 숫자로"""
    return {c: NUMBERS.get(c, str)(v) if v not in ("", None) else None for c, v in row.items()}


def shared(row):
    return tuple(row[c] for c in SHARED_COLS)


def usable(row):
    """오탐과 표시가 붙은 문장은 그 성분의 근거가 아니므로 넣지 않음(이슈 #86)"""
    return row["review_status"] != FALSE_MATCH and row["relation"] not in EVIDENCE_LABELS


def select_evidence(stored, labeled):
    """stored: PostgreSQL의 evidence, labeled: evidence_neo4j.csv → 그래프에 넣을 근거 행"""
    in_db = [typed(row) for row in labeled if row["in_evidence_csv"] == "true"]
    left = Counter(shared(typed(row)) for row in stored)
    right = Counter(shared(row) for row in in_db)
    require(
        left == right,
        "PostgreSQL의 evidence와 evidence_neo4j.csv가 다름: 27_evidence_labels.py와 "
        f"load_postgres.py를 같은 결과로 다시 돌리세요(PostgreSQL에만 {(left - right).total()}행, "
        f"CSV에만 {(right - left).total()}행)",
    )
    return [row for row in in_db if usable(row)]


def node(row):
    return {c: row[c] for c in NODE_COLS}
