"""load_neo4j.py가 쓰는 순수 함수: 그래프에 넣을 논문 근거를 고름

PostgreSQL의 evidence에는 근거 번호·결과 방향이 없어 27_evidence_labels.py가 만든
Neo4j용/evidence_neo4j.csv에서 가져온다. 두 표가 같은 시점의 것이 아니면 멈춘다.
"""

from collections import Counter

from _common import EVIDENCE_LABELS, require

FALSE_MATCH = "오탐 제외"
NO_BENEFIT = ("차이 없음", "나쁨")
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


def counter_rows(labeled, keys):
    """번호로 골라 둔 '효과 없음·나쁨' 근거. 상반된 결과를 보여 줄 때만 쓰고 추천에는 쓰지 않는다

    표시(relation)나 in_evidence_csv 때문에 usable에서 빠지므로 번호로 고른다.
    좋은 결과나 간접 근거가 목록에 섞이면 멈춘다.
    """
    rows = [typed(row) for row in labeled if row["evidence_key"] in keys]
    lost = keys - {row["evidence_key"] for row in rows}
    require(not lost, f"반대 근거 목록에 있지만 근거 표에 없음: {sorted(lost)[:3]}")
    wrong = [
        row["evidence_key"]
        for row in rows
        if row["evidence_type"] != "efficacy"
        or row["finding_type"] != "직접 결과"
        or row["result_direction"] not in NO_BENEFIT
        or row["review_status"] == FALSE_MATCH
    ]
    require(not wrong, f"반대 근거가 아닌 행이 목록에 있음: {wrong[:3]}")
    return rows


def select_evidence(stored, labeled, counter_keys=frozenset()):
    """stored: PostgreSQL의 evidence, labeled: evidence_neo4j.csv → 그래프에 넣을 근거 행

    counter_keys: 골라 둔 반대 근거 번호(counter_evidence.csv)
    """
    in_db = [typed(row) for row in labeled if row["in_evidence_csv"] == "true"]
    left = Counter(shared(typed(row)) for row in stored)
    right = Counter(shared(row) for row in in_db)
    require(
        left == right,
        "PostgreSQL의 evidence와 evidence_neo4j.csv가 다름: 27_evidence_labels.py와 "
        f"load_postgres.py를 같은 결과로 다시 돌리세요(PostgreSQL에만 {(left - right).total()}행, "
        f"CSV에만 {(right - left).total()}행)",
    )
    chosen = [row for row in in_db if usable(row)]
    known = {row["evidence_key"] for row in chosen}
    counter = counter_rows(labeled, counter_keys)
    return chosen + [row for row in counter if row["evidence_key"] not in known]


def node(row):
    return {c: row[c] for c in NODE_COLS}
