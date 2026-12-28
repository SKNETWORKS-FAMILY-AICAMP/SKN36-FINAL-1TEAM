"""논문 조각과 벡터 → Neo4j (이슈 #86). load_neo4j.py로 성분·논문·근거를 넣은 뒤 실행한다.

  python -X utf8 load_neo4j_chunks.py --data-dir <데이터 폴더>

읽는 것: 30번의 rag_chunks.csv·evidence_chunk_link.csv, embed_chunks.py의 벡터 파일
접속 정보: 환경변수 NEO4J_URI · NEO4J_USER · NEO4J_PASSWORD
만드는 것: (Chunk)-[PART_OF]->(Paper), (Chunk)-[MENTIONS]->(Ingredient),
          (Evidence)-[FOUND_IN]->(Chunk), 벡터 색인과 키워드 색인
규칙:
  - 파일과 그래프를 먼저 모두 검사하고, 하나라도 어긋나면 쓰기 전에 멈춘다(전 조각이 남음)
  - 글·표시·연결이 바뀐 논문만 논문 단위로 바꾼다. 중간에 멈추면 다시 실행해 이어 간다
  - 근거 가운데 그래프에 없는 것(오탐·표시가 붙은 문장)은 잇지 않는다
"""

import hashlib
import json
import os
import sys
from collections import defaultdict
from datetime import UTC, datetime

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from _common import paths, rd, require
from _rag_settings import CHUNKS_FILE, LINKS_FILE, rag_folder
from _rag_vectors import read_vectors, text_hash, vector_file
from load_neo4j import connection

from backend.app.ai.retrieval.settings import (
    EMBED_MODEL,
    KEYWORD_ANALYZER,
    KEYWORD_INDEX,
    VECTOR_INDEX,
)

TEXT_COLS = (
    "chunk_id",
    "section",
    "section_title",
    "content",
    "content_basis",
    "test_subject",
    "subject_basis",
    "topic_check",
)
PAPERS_PER_WRITE = 20
INDEX_WAIT_SECONDS = 600

REPLACE_PAPERS = """
UNWIND $papers AS paper
MATCH (p:Paper {paper_id: paper.paper_id})
CALL (p) { MATCH (old:Chunk)-[:PART_OF]->(p) DETACH DELETE old }
SET p.chunk_version = paper.version
WITH p, paper
UNWIND paper.chunks AS row
CREATE (c:Chunk)-[:PART_OF]->(p)
SET c = row.props
WITH c, row
CALL db.create.setNodeVectorProperty(c, 'embedding', row.embedding)
CALL (c, row) {
  UNWIND row.mentions AS mention
  MATCH (i:Ingredient {ingredient_id: mention.ingredient_id})
  CREATE (c)-[:MENTIONS {name_match: mention.name_match}]->(i)
}
CALL (c, row) {
  UNWIND row.evidence_keys AS key
  MATCH (e:Evidence {evidence_key: key})
  CREATE (e)-[:FOUND_IN]->(c)
}
"""
DELETE_LOST = """
MATCH (c:Chunk)-[:PART_OF]->(p:Paper) WHERE p.paper_id IN $papers
DETACH DELETE c SET p.chunk_version = null
"""
COUNTS = {
    "Chunk": "MATCH (n:Chunk) RETURN count(n) AS n",
    "PART_OF": "MATCH (:Chunk)-[r:PART_OF]->(:Paper) RETURN count(r) AS n",
    "MENTIONS": "MATCH (:Chunk)-[r:MENTIONS]->(:Ingredient) RETURN count(r) AS n",
    "FOUND_IN": "MATCH (:Evidence)-[r:FOUND_IN]->(:Chunk) RETURN count(r) AS n",
}


def split_ids(value: str) -> list[str]:
    return [part for part in value.split(";") if part]


def make_mentions(row: dict) -> list[dict]:
    exact = [(i, "같은 이름") for i in split_ids(row["ingredient_ids"])]
    broad = [(i, "넓은 이름") for i in split_ids(row["ingredient_ids_broad"])]
    return [{"ingredient_id": i, "name_match": match} for i, match in exact + broad]


def make_chunk(row: dict, vectors: dict, evidence_keys: list[str]) -> dict:
    vector = vectors[text_hash(EMBED_MODEL.passage_prefix, row["content"])]
    props = {name: row[name] or None for name in TEXT_COLS}
    props |= {
        "paper_id": row["paper_id"],
        "chunk_order": int(row["chunk_order"]),
        "has_concentration": row["has_concentration"] == "true",
        "embed_model": EMBED_MODEL.name,
    }
    return {
        "props": props,
        "embedding": [float(value) for value in vector],
        "mentions": make_mentions(row),
        "evidence_keys": evidence_keys,
    }


def version_of(chunks: list[dict]) -> str:
    """조각의 글·표시·연결·벡터가 하나라도 바뀌면 달라지는 값"""
    text = json.dumps(chunks, ensure_ascii=False, sort_keys=True)
    return hashlib.sha256(text.encode()).hexdigest()


def build_papers(rows: list[dict], links: list[dict], vectors: dict, evidence: set[str]) -> dict:
    """{논문 번호: {'paper_id', 'version', 'chunks'}}"""
    prefix = EMBED_MODEL.passage_prefix
    require(rows, "조각이 없음: 30_rag_chunks.py를 먼저 실행하세요")
    require(len({r["chunk_id"] for r in rows}) == len(rows), "조각 번호가 겹침")
    require(all(r["content"].strip() for r in rows), "빈 조각이 있음")
    waiting = sum(text_hash(prefix, r["content"]) not in vectors for r in rows)
    require(not waiting, f"벡터가 없는 조각 {waiting}개: embed_chunks.py를 먼저 실행하세요")
    sizes = {len(vectors[text_hash(prefix, r["content"])]) for r in rows}
    require(sizes == {EMBED_MODEL.dimensions}, f"벡터 크기가 설정과 다름: {sizes}")
    chunk_ids = {row["chunk_id"] for row in rows}
    keys_of: dict[str, list[str]] = defaultdict(list)
    for item in links:
        if item["chunk_id"] and item["evidence_key"] in evidence:
            require(item["chunk_id"] in chunk_ids, f"없는 조각을 가리킴: {item['evidence_key']}")
            keys_of[item["chunk_id"]].append(item["evidence_key"])
    chunks_of: dict[str, list[dict]] = defaultdict(list)
    for row in rows:
        chunks_of[row["paper_id"]].append(make_chunk(row, vectors, keys_of[row["chunk_id"]]))
    return {
        paper_id: {"paper_id": paper_id, "version": version_of(chunks), "chunks": chunks}
        for paper_id, chunks in chunks_of.items()
    }


def expected_counts(papers: dict) -> dict[str, int]:
    chunks = [chunk for paper in papers.values() for chunk in paper["chunks"]]
    return {
        "Chunk": len(chunks),
        "PART_OF": len(chunks),
        "MENTIONS": sum(len(chunk["mentions"]) for chunk in chunks),
        "FOUND_IN": sum(len(chunk["evidence_keys"]) for chunk in chunks),
    }


def index_queries() -> list[str]:
    return [
        "CREATE CONSTRAINT chunk_chunk_id IF NOT EXISTS FOR (c:Chunk) REQUIRE c.chunk_id IS UNIQUE",
        f"CREATE VECTOR INDEX {VECTOR_INDEX} IF NOT EXISTS FOR (c:Chunk) ON c.embedding "
        f"OPTIONS {{indexConfig: {{`vector.dimensions`: {EMBED_MODEL.dimensions}, "
        "`vector.similarity_function`: 'cosine'}}",
        f"CREATE FULLTEXT INDEX {KEYWORD_INDEX} IF NOT EXISTS FOR (c:Chunk) ON EACH [c.content] "
        f"OPTIONS {{indexConfig: {{`fulltext.analyzer`: '{KEYWORD_ANALYZER}'}}}}",
    ]


def read_ids(session, label: str, key: str) -> set[str]:
    return {row["id"] for row in session.run(f"MATCH (n:{label}) RETURN n.{key} AS id")}


def check_graph(papers: dict, paper_ids: set[str], ingredient_ids: set[str]) -> None:
    lost = set(papers) - paper_ids
    require(not lost, f"그래프에 없는 논문 {len(lost)}편: load_neo4j.py를 먼저 실행하세요")
    mentioned = {
        mention["ingredient_id"]
        for paper in papers.values()
        for chunk in paper["chunks"]
        for mention in chunk["mentions"]
    }
    unknown = mentioned - ingredient_ids
    require(not unknown, f"그래프에 없는 성분: {sorted(unknown)[:3]}")


def load(session, rows: list[dict], links: list[dict], vectors: dict) -> dict[str, int]:
    papers = build_papers(rows, links, vectors, read_ids(session, "Evidence", "evidence_key"))
    check_graph(
        papers,
        read_ids(session, "Paper", "paper_id"),
        read_ids(session, "Ingredient", "ingredient_id"),
    )
    for query in index_queries():
        session.run(query).consume()
    stored = {
        row["id"]: row["version"]
        for row in session.run(
            "MATCH (p:Paper) WHERE p.chunk_version IS NOT NULL "
            "RETURN p.paper_id AS id, p.chunk_version AS version"
        )
    }
    changed = [paper for key, paper in papers.items() if stored.get(key) != paper["version"]]
    lost = sorted(set(stored) - set(papers))
    now = datetime.now(UTC)
    for paper in changed:
        for chunk in paper["chunks"]:
            chunk["props"]["embedded_at"] = now
    print(
        f"논문 {len(papers)}편 가운데 바뀐 {len(changed)}편을 넣고 {len(lost)}편을 지움", flush=True
    )
    for start in range(0, len(changed), PAPERS_PER_WRITE):
        part = changed[start : start + PAPERS_PER_WRITE]
        session.execute_write(lambda tx, part=part: tx.run(REPLACE_PAPERS, papers=part).consume())
    if lost:
        session.execute_write(lambda tx: tx.run(DELETE_LOST, papers=lost).consume())
    session.run("CALL db.awaitIndexes($seconds)", seconds=INDEX_WAIT_SECONDS).consume()
    want = expected_counts(papers)
    got = {name: session.run(query).single()["n"] for name, query in COUNTS.items()}
    wrong = {name: (want[name], got[name]) for name in want if want[name] != got[name]}
    require(not wrong, f"파일과 Neo4j의 수가 다름(파일, Neo4j): {wrong}")
    return got


def main() -> None:
    from neo4j import GraphDatabase  # 테스트는 이 패키지 없이 돈다

    folder = rag_folder(paths()["OUT"])
    uri, auth = connection()
    rows = rd(os.path.join(folder, CHUNKS_FILE))
    links = rd(os.path.join(folder, LINKS_FILE))
    vectors = read_vectors(vector_file(folder, EMBED_MODEL.name))
    with GraphDatabase.driver(uri, auth=auth) as driver, driver.session() as session:
        for name, count in load(session, rows, links, vectors).items():
            print(f"{name:10} {count:>7}")


if __name__ == "__main__":
    main()
