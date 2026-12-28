"""평가 질문으로 Neo4j 검색 방법을 견준다: 키워드 / 의미 / 혼합 / 혼합 + 성분 순위 올리기

  python -X utf8 compare_rag_search.py --questions <검수표 xlsx> --names <평가질문 csv> \
      --vectors <벡터 npz> [--model-dir <모델 폴더>] [--out <결과 CSV>]

질문·정답은 검수표의 '질문검수' 시트에서 읽는다. '뺌'은 제외하고, 고친 값이 있으면 그것을 쓴다.
벡터 파일에 없는 질문은 --model-dir이 있으면 계산하고, 없으면 견줄 때 뺀 뒤 그 수를 적는다.
정답 논문이 Neo4j에 없는 질문도 빼고 수를 적는다.
"""

import argparse
import os
import sys
from pathlib import Path

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from _common import rd, require, write
from _rag_labels import ChunkKey, link_sentence
from _rag_settings import REPO_DIR  # noqa: F401 - backend를 찾을 수 있게 경로를 넣는다
from _rag_text import text_key
from _rag_vectors import read_vectors, text_hash
from load_neo4j import connection

from backend.app.ai.retrieval.paper_search import PaperSearch, merge_rankings
from backend.app.ai.retrieval.settings import EMBED_MODEL

SHEET, HEADER_ROW = "질문검수", 4
DROPPED = "뺌"
CUTOFFS = (3, 5, 10)
BOOSTS = (0.0, 0.1, 0.2, 0.5, 1.0)
GOLD_QUERY = (
    "MATCH (c:Chunk {paper_id: $paper_id}) RETURN c.chunk_id AS id, c.content AS content "
    "ORDER BY c.chunk_order"
)


def read_review(path: str, names_path: str) -> list[dict]:
    """검수가 끝난 질문. 답이 있는 것만(근거 없음 판정은 여기서 재지 않는다)"""
    from openpyxl import load_workbook

    rows = load_workbook(path, read_only=True)[SHEET].iter_rows(
        min_row=HEADER_ROW, values_only=True
    )
    head = next(rows)
    originals = {row["질문 번호"]: row for row in rd(names_path)}
    questions = []
    for values in rows:
        row = dict(zip(head, values, strict=False))
        first = originals.get(row["번호"])
        if not first or row["결정"] == DROPPED or first["답 있음"] != "있음":
            continue
        ids = [i for i in first["성분 번호"].replace(",", ";").split(";") if i]
        questions.append(
            {
                "id": row["번호"],
                "english": row["고친 영어 질문"] or row["영어 질문"],
                "gold": row["고친 원문 문장"] or row["원문 문장"],
                "paper_id": first["논문 번호"],
                "ingredient_ids": ids,
            }
        )
    return questions


def gold_chunks(search: PaperSearch, question: dict) -> set[str]:
    rows = search.read(GOLD_QUERY, paper_id=question["paper_id"])
    chunks = [ChunkKey(row["id"], "", text_key(row["content"])) for row in rows]
    return {chunk.chunk_id for chunk in link_sentence(question["gold"], chunks, "")[1]}


def score(ranks: list[int]) -> dict[str, str]:
    result = {f"{n}위 안": sum(0 < r <= n for r in ranks) / len(ranks) for n in CUTOFFS}
    result["MRR"] = sum(1 / r for r in ranks if r) / len(ranks)
    return {name: f"{value:.3f}" for name, value in result.items()}


def rank_of(found: list[str], gold: set[str]) -> int:
    top = found[: max(CUTOFFS)]
    return next((rank for rank, chunk_id in enumerate(top, 1) if chunk_id in gold), 0)


def compare(search: PaperSearch, questions: list[dict]) -> list[dict]:
    ranks: dict[str, list[int]] = {}
    for question in questions:
        gold = question["gold_chunks"]
        words = search.by_word(question["english"])
        meaning = search.by_meaning(question["english"])
        matched = search.matched([*words, *meaning], question["ingredient_ids"])
        found = {"키워드": words, "의미": meaning}
        for boost in BOOSTS:
            merged = merge_rankings([words, meaning], matched, boost)
            name = f"혼합 + 성분 {boost:.0%}" if boost else "혼합"
            found[name] = [chunk_id for chunk_id, _ in merged]
        for name, ranking in found.items():
            ranks.setdefault(name, []).append(rank_of(ranking, gold))
    return [{"방법": name, "질문 수": len(r), **score(r)} for name, r in ranks.items()]


def main() -> None:
    from neo4j import GraphDatabase

    parser = argparse.ArgumentParser()
    parser.add_argument("--questions", required=True)
    parser.add_argument("--names", required=True)
    parser.add_argument("--vectors", required=True)
    parser.add_argument("--model-dir", type=Path)
    parser.add_argument("--out")
    args = parser.parse_args()
    saved = read_vectors(args.vectors)
    prefix = EMBED_MODEL.query_prefix
    embedder = None
    if args.model_dir:
        from backend.app.ai.retrieval.embedding import Embedder

        embedder = Embedder(args.model_dir)

    def vector_of(text: str) -> list[float] | None:
        if embedder:
            return embedder.query(text)
        vector = saved.get(text_hash(prefix, text))
        return None if vector is None else vector.tolist()

    reviewed = read_review(args.questions, args.names)
    uri, auth = connection()
    with GraphDatabase.driver(uri, auth=auth) as driver:
        search = PaperSearch(driver, vector_of)
        for question in reviewed:
            question["gold_chunks"] = gold_chunks(search, question)
        no_gold = [q["id"] for q in reviewed if not q["gold_chunks"]]
        no_vector = [q["id"] for q in reviewed if vector_of(q["english"]) is None]
        used = [q for q in reviewed if q["id"] not in {*no_gold, *no_vector}]
        require(used, "견줄 질문이 없음")
        rows = compare(search, used)
    print(f"검수를 통과한 답 있는 질문 {len(reviewed)} · 견준 질문 {len(used)}")
    print(f"정답 조각이 없어 뺀 질문 {no_gold}\n질문 벡터가 없어 뺀 질문 {no_vector}")
    for row in rows:
        print(" · ".join(f"{name} {value}" for name, value in row.items()))
    if args.out:
        write(args.out, rows, list(rows[0]), bom=True)


if __name__ == "__main__":
    main()
