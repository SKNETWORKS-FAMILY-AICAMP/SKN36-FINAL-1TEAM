# PostgreSQL 참조 표 → Neo4j 성분·효능·규제·논문 근거 그래프 적재 (이슈 #86)
# 실행(load_postgres.py로 PostgreSQL을 채운 뒤):
#   python -X utf8 load_neo4j.py --evidence <evidence_neo4j.csv> [--psql "<psql 명령>"]
#   --evidence : 27_evidence_labels.py가 만든 근거 표(결과 폴더의 Neo4j용/)
#   --psql : PostgreSQL 접속 명령(load_postgres.py와 같음)
#   Neo4j 접속 정보는 환경변수 NEO4J_URI · NEO4J_USER · NEO4J_PASSWORD
# 규칙:
#   - 원본은 PostgreSQL. 한 번의 조회로 읽어 표끼리 시점이 어긋나지 않음
#   - 한 트랜잭션: 하나라도 실패하거나 수가 다르면 아무것도 바뀌지 않음(유일 제약만 먼저 만듦)
#   - 다시 적재해도 중복이 없음: 노드는 번호로 찾아 고치고, 이 파일이 만드는 관계는 지우고 다시 만듦
#   - 원본에서 빠진 노드는 지움. 논문 조각처럼 다른 적재가 만든 관계가 붙어 있으면 지우지 않고 멈춤
#   - 규제 한도 숫자와 사용 조건 원문은 넣지 않음. 판정은 PostgreSQL의 규제표로 함(TL-04)
#   - 성분에 연결되지 않은 규제도 노드로 남김. 규제가 안 나와도 "규제 없음"이 아님("확인 필요")
import json
import os
import shlex
import subprocess
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))  # python -I에서도 _common을 찾게
from _common import REFER, _arg, rd, require
from _graph_evidence import SHARED_COLS, node, select_evidence

SOURCE_COLS = {
    "countries": ("country_code", "name_ko", "jurisdiction_code", "is_market_target"),
    "ingredients": (
        "ingredient_id",
        "name_ko",
        "inci_name",
        "cas_no",
        "aliases",
        "group_ids",
        "is_core",
        "effect_codes",
        "effect_basis",
    ),
    "regulations": (
        "reg_id",
        "ingredient_id",
        "jurisdiction_code",
        "raw_name",
        "list_type",
        "status",
        "ref_no",
        "product_scope",
        "source_id",
    ),
    "papers": (
        "paper_id",
        "title",
        "year",
        "doi",
        "authors",
        "license",
        "has_fulltext",
        "url",
    ),
    "evidence": SHARED_COLS,
}
# {노드 이름: 고유 번호}. 지울 때 다른 노드에 기대는 순서는 없음(관계를 먼저 지움)
NODE_KEYS = {
    "Country": "country_code",
    "Jurisdiction": "jurisdiction_code",
    "Ingredient": "ingredient_id",
    "Effect": "effect_code",
    "Regulation": "reg_id",
    "Paper": "paper_id",
    "Evidence": "evidence_key",
}
# {관계 이름: (시작 노드, 끝 노드)}
RELATIONS = {
    "FOLLOWS": ("Country", "Jurisdiction"),
    "HAS_EFFECT": ("Ingredient", "Effect"),  # 추천에 쓰는 효능
    "EFFECT_REFERENCE": ("Ingredient", "Effect"),  # 근거가 부족해 추천에 쓰지 않는 참고 효능
    "APPLIES_TO": ("Regulation", "Ingredient"),
    "ISSUED_BY": ("Regulation", "Jurisdiction"),
    "ABOUT": ("Evidence", "Ingredient"),  # 조합 근거는 두 성분에 하나씩
    "ON_EFFECT": ("Evidence", "Effect"),
    "FROM_PAPER": ("Evidence", "Paper"),
}
# effect_basis(JSONB)의 이름 → 관계에 적는 이름
BASIS_PROPS = {
    "근거": "basis",
    "등급": "grade",
    "표시": "label",
    "검수": "review_status",
    "논문 수": "paper_count",
    "사람 논문 수": "human_paper_count",
    "직접 논문 수": "direct_paper_count",
    "효과 없음 논문 수": "no_effect_paper_count",
}
BASIS_MEMO = {"설명"}  # 자료를 확인할 때 보는 메모. 성분 조회 API처럼 넘기지 않음
BATCH = 5000


def source_sql():
    """표들을 JSON 하나로 읽는 조회(한 문장이라 읽는 동안 다른 적재가 끝나도 섞이지 않음)"""
    parts = [
        f"'{table}', (SELECT coalesce(json_agg(t), '[]') FROM "
        f"(SELECT {', '.join(cols)} FROM {table} ORDER BY {cols[0]}) t)"
        for table, cols in SOURCE_COLS.items()
    ]
    return f"SELECT json_build_object({', '.join(parts)});"


def read_source(psql):
    options = ["-X", "-q", "-At", "-v", "ON_ERROR_STOP=1"]
    command = psql + options + ["-c", "SET client_encoding = 'UTF8'", "-c", source_sql()]
    done = subprocess.run(command, capture_output=True, encoding="utf-8")
    if done.returncode != 0:
        raise SystemExit(f"PostgreSQL을 읽지 못했습니다:\n{done.stderr}")
    return json.loads(done.stdout)


def effect_link(ingredient_id, effect, detail):
    unknown = set(detail) - set(BASIS_PROPS) - BASIS_MEMO
    require(not unknown, f"effect_basis에 모르는 항목: {ingredient_id} {effect} {unknown}")
    props = {prop: detail[name] for name, prop in BASIS_PROPS.items() if name in detail}
    return {"start": ingredient_id, "end": effect, "props": props}


def effect_links(ingredient):
    """성분 한 행 → (추천에 쓰는 효능 관계, 참고 효능 관계)"""
    number = ingredient["ingredient_id"]
    basis = dict(ingredient["effect_basis"] or {})
    reference = basis.pop(REFER, {})
    codes = ingredient["effect_codes"] or []
    require(set(codes) == set(basis), f"effect_codes와 effect_basis의 효능이 다름: {number}")
    both = set(basis) & set(reference)
    require(not both, f"추천 효능과 참고 효능에 함께 있음: {number} {both}")
    return (
        [effect_link(number, effect, detail) for effect, detail in basis.items()],
        [effect_link(number, effect, detail) for effect, detail in reference.items()],
    )


def link(start, end):
    return {"start": start, "end": end, "props": {}}


def without(row, *names):
    return {name: value for name, value in row.items() if name not in names}


def build_graph(source, labeled):
    """원본 표·근거 표 → {'nodes': {노드 이름: 행}, 'relations': {관계 이름: 행}}. 빈 표면 멈춤"""
    for table in SOURCE_COLS:
        require(source[table], f"{table}가 비어 있음: PostgreSQL 적재를 먼저 하세요")
    countries, ingredients = source["countries"], source["ingredients"]
    regulations = source["regulations"]
    links = [effect_links(row) for row in ingredients]
    recommended = [item for first, _ in links for item in first]
    reference = [item for _, second in links for item in second]
    evidence = select_evidence(source["evidence"], labeled)
    on_effect = [link(r["evidence_key"], r["effect_code"]) for r in evidence if r["effect_code"]]
    effects = sorted({item["end"] for item in recommended + reference + on_effect})
    jurisdictions = sorted({row["jurisdiction_code"] for row in countries})
    graph = {
        "nodes": {
            "Country": [without(row, "jurisdiction_code") for row in countries],
            "Jurisdiction": [{"jurisdiction_code": code} for code in jurisdictions],
            "Ingredient": [without(row, "effect_codes", "effect_basis") for row in ingredients],
            "Effect": [{"effect_code": code} for code in effects],
            "Regulation": [without(r, "ingredient_id", "jurisdiction_code") for r in regulations],
            "Paper": source["papers"],
            "Evidence": [node(row) for row in evidence],
        },
        "relations": {
            "FOLLOWS": [link(r["country_code"], r["jurisdiction_code"]) for r in countries],
            "HAS_EFFECT": recommended,
            "EFFECT_REFERENCE": reference,
            "APPLIES_TO": [
                link(r["reg_id"], r["ingredient_id"]) for r in regulations if r["ingredient_id"]
            ],
            "ISSUED_BY": [link(r["reg_id"], r["jurisdiction_code"]) for r in regulations],
            "ABOUT": [
                link(row["evidence_key"], row[col])
                for row in evidence
                for col in ("ingredient_id", "ingredient_b")
                if row[col]
            ],
            "ON_EFFECT": on_effect,
            "FROM_PAPER": [link(r["evidence_key"], r["paper_id"]) for r in evidence],
        },
    }
    check_graph(graph)
    return graph


def check_graph(graph):
    """번호가 겹치거나 없는 노드를 가리키면 멈춤"""
    numbers = {}
    for label, rows in graph["nodes"].items():
        numbers[label] = {row[NODE_KEYS[label]] for row in rows}
        require(len(numbers[label]) == len(rows), f"{label} 번호가 겹침")
    for name, (start, end) in RELATIONS.items():
        rows = graph["relations"][name]
        lost = [r for r in rows if r["start"] not in numbers[start] or r["end"] not in numbers[end]]
        require(not lost, f"{name}: 없는 노드를 가리킴 {lost[:3]}")


def constraint_queries():
    return [
        f"CREATE CONSTRAINT {label.lower()}_{key} IF NOT EXISTS "
        f"FOR (n:{label}) REQUIRE n.{key} IS UNIQUE"
        for label, key in NODE_KEYS.items()
    ]


def delete_relation_query(name):
    start, end = RELATIONS[name]
    return f"MATCH (:{start})-[r:{name}]->(:{end}) DELETE r"


def node_query(label):
    key = NODE_KEYS[label]
    return f"UNWIND $rows AS row MERGE (n:{label} {{{key}: row.{key}}}) SET n = row"


def stale_node_query(label):
    """DETACH를 쓰지 않음: 다른 적재가 만든 관계가 남아 있으면 Neo4j가 오류를 내고 전체가 취소됨"""
    return f"MATCH (n:{label}) WHERE NOT n.{NODE_KEYS[label]} IN $keys DELETE n"


def relation_query(name):
    start, end = RELATIONS[name]
    return (
        f"UNWIND $rows AS row MATCH (a:{start} {{{NODE_KEYS[start]}: row.start}}) "
        f"MATCH (b:{end} {{{NODE_KEYS[end]}: row.end}}) "
        f"CREATE (a)-[r:{name}]->(b) SET r = row.props"
    )


def count_query(name):
    if name in NODE_KEYS:
        return f"MATCH (n:{name}) RETURN count(n) AS n"
    start, end = RELATIONS[name]
    return f"MATCH (:{start})-[r:{name}]->(:{end}) RETURN count(r) AS n"


def batches(rows):
    return [rows[i : i + BATCH] for i in range(0, len(rows), BATCH)]


def replace_graph(tx, graph):
    """한 트랜잭션 안에서 바꾸고 세어 봄. 수가 다르면 멈춰 되돌림. 돌려주는 값: {이름: 수}"""
    for name in RELATIONS:
        tx.run(delete_relation_query(name)).consume()
    for label, rows in graph["nodes"].items():
        keys = [row[NODE_KEYS[label]] for row in rows]
        tx.run(stale_node_query(label), keys=keys).consume()
        for part in batches(rows):
            tx.run(node_query(label), rows=part).consume()
    for name, rows in graph["relations"].items():
        for part in batches(rows):
            tx.run(relation_query(name), rows=part).consume()
    want = {name: len(rows) for group in graph.values() for name, rows in group.items()}
    got = {name: tx.run(count_query(name)).single()["n"] for name in want}
    wrong = {name: (want[name], got[name]) for name in want if want[name] != got[name]}
    require(not wrong, f"원본과 Neo4j의 수가 다름(원본, Neo4j): {wrong}")
    return got


def connection():
    names = ("NEO4J_URI", "NEO4J_USER", "NEO4J_PASSWORD")
    missing = [name for name in names if not os.environ.get(name)]
    if missing:
        raise SystemExit(f"환경변수를 지정하세요: {', '.join(missing)}")
    uri, user, password = (os.environ[name] for name in names)
    return uri, (user, password)


def main():
    from neo4j import GraphDatabase  # 테스트는 이 패키지 없이 돈다

    uri, auth = connection()
    evidence_file = _arg("--evidence")
    if not evidence_file:
        raise SystemExit("근거 표를 지정하세요: --evidence <결과 폴더>/Neo4j용/evidence_neo4j.csv")
    source = read_source(shlex.split(_arg("--psql") or "psql"))
    graph = build_graph(source, rd(evidence_file))
    with GraphDatabase.driver(uri, auth=auth) as driver, driver.session() as session:
        for query in constraint_queries():
            session.run(query).consume()
        counts = session.execute_write(replace_graph, graph)
    for name, count in counts.items():
        print(f"{name:18} {count:>7}")
    unlinked = counts["Regulation"] - counts["APPLIES_TO"]
    left_out = len(source["evidence"]) - counts["Evidence"]
    print(f"\n오탐이거나 표시가 붙어 넣지 않은 근거 {left_out}행")
    print(f"적재 완료 · 성분에 연결되지 않은 규제 {unlinked}행은 '확인 필요'로 답할 것")


if __name__ == "__main__":
    main()
