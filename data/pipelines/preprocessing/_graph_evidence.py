"""load_neo4j.py가 쓰는 순수 함수: 그래프에 넣을 논문 근거를 고름

PostgreSQL의 evidence에는 근거 번호·결과 방향이 없어 27_evidence_labels.py가 만든
Neo4j용/evidence_neo4j.csv에서 가져온다. 두 표가 같은 시점의 것이 아니면 멈춘다.
"""

from collections import Counter

from _common import EVIDENCE_LABELS, require

FALSE_MATCH = "오탐 제외"
NO_BENEFIT = ("차이 없음", "나쁨")
# counter_evidence.csv의 decision: 그래프에 넣음 · 판단을 미룸 · 읽고 뺌
ADDED, HELD, EXCLUDED = "넣음", "보류", "제외"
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


def read_decisions(rows):
    """counter_evidence.csv의 행 → {근거 번호: 넣음·보류·제외}"""
    decisions = {row["evidence_key"]: row["decision"] for row in rows}
    require(len(decisions) == len(rows), "반대 근거 목록에 같은 번호가 두 번 있음")
    unknown = set(decisions.values()) - {ADDED, HELD, EXCLUDED}
    require(not unknown, f"반대 근거 목록의 decision이 잘못됨: {sorted(unknown)}")
    return decisions


def is_counter(row):
    """성분을 직접 시험했지만 효과가 없거나 나빠진 결과인지"""
    return (
        row["evidence_type"] == "efficacy"
        and row["finding_type"] == "직접 결과"
        and row["result_direction"] in NO_BENEFIT
        and row["review_status"] != FALSE_MATCH
    )


def counter_rows(labeled, keys):
    """번호로 골라 둔 '효과 없음·나쁨' 근거. 상반된 결과를 보여 줄 때만 쓰고 추천에는 쓰지 않는다

    표시(relation)나 in_evidence_csv 때문에 usable에서 빠지므로 번호로 고른다.
    좋은 결과나 간접 근거가 목록에 섞이면 멈춘다.
    """
    rows = [typed(row) for row in labeled if row["evidence_key"] in keys]
    lost = keys - {row["evidence_key"] for row in rows}
    require(not lost, f"반대 근거 목록에 있지만 근거 표에 없음: {sorted(lost)[:3]}")
    wrong = [row["evidence_key"] for row in rows if not is_counter(row)]
    require(not wrong, f"반대 근거가 아닌 행이 목록에 있음: {wrong[:3]}")
    return rows


def check_reviewed(labeled, seen):
    """반대 근거는 모두 그래프에 들어가거나 목록에 적혀 있어야(seen) 한다. 아니면 멈춘다"""
    unread = [
        row["evidence_key"]
        for row in labeled
        if is_counter(row) and row["evidence_key"] not in seen
    ]
    require(
        not unread,
        f"검토하지 않은 '효과 없음·나쁨' 근거 {len(unread)}행: {unread[:3]} — 문장을 읽고 "
        f"counter_evidence.csv에 {ADDED}·{HELD}·{EXCLUDED} 중 하나로 적으세요",
    )


def select_evidence(stored, labeled, decisions=None):
    """stored: PostgreSQL의 evidence, labeled: evidence_neo4j.csv → 그래프에 넣을 근거 행

    decisions: 반대 근거를 읽고 정한 것(read_decisions). '넣음'만 그래프에 넣는다
    """
    decisions = decisions or {}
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
    check_reviewed(labeled, known | decisions.keys())
    counter = counter_rows(labeled, {key for key, d in decisions.items() if d == ADDED})
    return chosen + [row for row in counter if row["evidence_key"] not in known]


def node(row):
    return {c: row[c] for c in NODE_COLS}
