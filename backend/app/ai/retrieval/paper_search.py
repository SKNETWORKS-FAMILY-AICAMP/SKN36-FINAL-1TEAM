"""논문 조각 검색(TL-03): 키워드 + 의미 검색을 합치고, 물어본 성분을 다룬 논문의 조각을 위로 올린다.

이 파일은 찾은 원문과 출처까지만 돌려준다. 한 줄 결론은 sLLM이 이 원문만 보고 쓴다.
질문은 영어로 넘긴다(논문이 영어). 번역기가 없을 때는 query_terms.keyword_query를 쓴다.
SearchResult.has_evidence가 거짓이면 답을 만들지 않고 "근거를 찾지 못했어요"라고 한다.
"""

import re
from collections.abc import Callable, Collection, Sequence
from dataclasses import dataclass, field
from typing import Any

from backend.app.ai.retrieval.settings import KEYWORD_INDEX, VECTOR_INDEX
from backend.app.domains.ingredients.evidence_filters import is_about_sunscreen

CANDIDATES = 50  # 검색 방법마다 먼저 뽑는 조각 수
RESULT_LIMIT = 10
CARD_LIMIT = 3  # 화면에 처음 보여 줄 논문 수
RRF_CONSTANT = 60
INGREDIENT_BOOST = 0.2  # 물어본 성분의 근거가 있는 논문의 조각 점수를 이 비율만큼 올린다
# 질문과 가장 가까운 조각의 코사인 유사도가 이 값 이상이면 근거가 있다고 본다.
# multilingual-e5-small, 논문 140편, 검수한 질문 81개에서 정했다(2026-12-25).
# 전체 논문 2,235편에서는 답 있는 질문 75개를 모두 통과시키고, 답 없는 18개 중 13개를 걸렀다.
# 모델을 바꾸거나 논문이 크게 늘면 다시 잰다
MIN_SIMILARITY = 0.88
SUNSCREEN_SHARE = 0.5  # 선크림 문장이 이 비율 이상인 조각은 맨 뒤로 보낸다
SENTENCE_END = re.compile(r"(?<=[.!?])\s+(?=[A-Z(])")
HUMAN = "사람"
UNKNOWN = "확인 필요"

VECTOR_QUERY = """
CALL db.index.vector.queryNodes($index, $limit, $vector) YIELD node, score
RETURN node.chunk_id AS chunk_id, score ORDER BY score DESC, chunk_id
"""
KEYWORD_QUERY = """
CALL db.index.fulltext.queryNodes($index, $text, {limit: $limit}) YIELD node, score
RETURN node.chunk_id AS chunk_id ORDER BY score DESC, chunk_id
"""
# 순위는 조각 글이 아니라 논문의 근거로 올린다. 조각에는 약어나 '이 크림'처럼만 적힌 곳이
# 많아, 글에 나온 이름으로 올리면 정답 조각이 밀려났다
# (2026-12-25 비교: 정답 64개 가운데 22개에 성분 이름이 없음).
# mentioned는 근거가 있는지 볼 때만 쓴다
CANDIDATE_QUERY = """
MATCH (c:Chunk)-[:PART_OF]->(p:Paper) WHERE c.chunk_id IN $chunk_ids
WITH p, collect(c {.chunk_id, .content}) AS chunks
RETURN chunks,
       COLLECT {
         MATCH (p)<-[:FROM_PAPER]-(:Evidence)-[:ABOUT]->(i:Ingredient)
         WHERE i.ingredient_id IN $ingredient_ids RETURN DISTINCT i.ingredient_id
       } AS evidenced,
       COLLECT {
         MATCH (p)<-[:PART_OF]-(:Chunk)-[:MENTIONS {name_match: '같은 이름'}]->(i:Ingredient)
         WHERE i.ingredient_id IN $ingredient_ids RETURN DISTINCT i.ingredient_id
       } AS mentioned
"""
DETAIL_QUERY = """
MATCH (c:Chunk)-[:PART_OF]->(p:Paper) WHERE c.chunk_id IN $chunk_ids
RETURN c.chunk_id AS chunk_id, c.content AS content, c.section AS section,
       c.test_subject AS test_subject, c.subject_basis AS subject_basis,
       c.has_concentration AS has_concentration, p.paper_id AS paper_id, p.title AS title,
       p.year AS year, p.authors AS authors, p.license AS license, p.url AS url, p.doi AS doi,
       COLLECT { MATCH (c)-[:MENTIONS]->(i:Ingredient) RETURN i.ingredient_id } AS ingredient_ids,
       COLLECT {
         MATCH (e:Evidence)-[:FOUND_IN]->(c)
         RETURN e {.evidence_key, .evidence_type, .sentence, .conc_pct, .test_subject,
                   .test_condition, .result_direction, .evidence_rank, .review_status}
         ORDER BY e.evidence_rank, e.evidence_key
       } AS evidence
"""

# 조각 본문 없이 근거 문장만 읽는다. 순서는 DETAIL_QUERY의 근거와 같다
EVIDENCE_QUERY = """
MATCH (e:Evidence)-[:FOUND_IN]->(c:Chunk) WHERE c.chunk_id IN $chunk_ids
WITH c, e ORDER BY e.evidence_rank, e.evidence_key
RETURN c.chunk_id AS chunk_id, collect(e.sentence) AS sentences
"""
MISSING_PAPERS_QUERY = """
UNWIND $paper_ids AS paper_id
WITH paper_id WHERE NOT EXISTS { MATCH (:Chunk)-[:PART_OF]->(:Paper {paper_id: paper_id}) }
RETURN paper_id ORDER BY paper_id
"""

# 트랜잭션을 받아 조회 결과를 돌려주는 함수
ReadWork = Callable[[Any], list[dict[str, Any]]]


@dataclass(frozen=True)
class PaperChunk:
    chunk_id: str
    paper_id: str
    title: str
    year: int | None
    authors: str | None
    license: str
    url: str
    doi: str | None
    section: str | None
    content: str
    test_subject: str
    subject_basis: str | None
    has_concentration: bool
    ingredient_ids: list[str]
    evidence: list[dict[str, Any]] = field(default_factory=list)
    score: float = 0.0


@dataclass(frozen=True)
class SearchResult:
    chunks: list[PaperChunk]
    # 거짓이면 가까운 조각이 있어도 질문의 근거로 쓰지 않는다. 참이어도 "임신부", "두피"처럼
    # 질문의 조건까지 맞는지는 모르므로 답을 쓰는 쪽에서 원문으로 확인한다
    has_evidence: bool


@dataclass(frozen=True)
class Candidate:
    """검색에 걸린 조각의 논문에서 확인한 것"""

    evidenced: frozenset[str]  # 논문에 근거가 있는 성분(물어본 것 가운데)
    mentioned: frozenset[str]  # 논문에 이름이 나온 성분(물어본 것 가운데)
    sunscreen: bool

    def covers(self, ingredients: Sequence[Collection[str]]) -> bool:
        """물어본 성분을 모두 다룬 논문인가"""
        known = self.evidenced | self.mentioned
        return bool(ingredients) and all(known.intersection(ids) for ids in ingredients)


def is_mostly_sunscreen(content: str) -> bool:
    """선크림은 서비스 범위 밖이다. 한 번 언급한 조각까지 미루지 않도록 문장 비율로 본다"""
    sentences = [text for text in SENTENCE_END.split(content) if text.strip()]
    found = sum(is_about_sunscreen(text) for text in sentences)
    return bool(sentences) and found / len(sentences) >= SUNSCREEN_SHARE


def lucene_query(text: str) -> str:
    """낱말만 남겨 OR로 찾는다. 기호를 넘기면 Lucene이 명령으로 읽는다"""
    words = dict.fromkeys(re.findall(r"[^\W_]+", text.lower()))
    return " OR ".join(f'"{word}"' for word in words)


def merge_rankings(
    rankings: Sequence[Sequence[str]], matched: set[str], boost: float = INGREDIENT_BOOST
) -> list[tuple[str, float]]:
    """순위 합치기(RRF). 성분이 다른 조각도 빼지 않고, 맞는 조각의 점수만 올린다"""
    scores: dict[str, float] = {}
    for ranking in rankings:
        for position, chunk_id in enumerate(ranking):
            scores[chunk_id] = scores.get(chunk_id, 0.0) + 1 / (RRF_CONSTANT + position)
    raised = {i: score * (1 + boost * (i in matched)) for i, score in scores.items()}
    return sorted(raised.items(), key=lambda item: (-item[1], item[0]))


class PaperSearch:
    """driver는 앱이 하나만 만들어 넘긴다. embed_query는 영어 질문을 벡터로 바꾸는 함수.

    limit_time은 읽기 작업에 시간 제한을 거는 함수(neo4j의 unit_of_work). neo4j 패키지 없이도
    이 파일을 쓸 수 있게 밖에서 받는다.
    """

    def __init__(
        self,
        driver: Any,
        embed_query: Callable[[str], list[float]],
        limit_time: Callable[[ReadWork], ReadWork] = lambda work: work,
    ) -> None:
        self._driver = driver
        self._embed_query = embed_query
        self._limit_time = limit_time

    def close(self) -> None:
        self._driver.close()

    def read(self, query: str, **params: Any) -> list[dict[str, Any]]:
        def work(tx: Any) -> list[dict[str, Any]]:
            return tx.run(query, **params).data()

        with self._driver.session(default_access_mode="READ") as session:
            return session.execute_read(self._limit_time(work))

    def papers_without_chunks(self, paper_ids: Collection[str]) -> list[str]:
        """조각이 하나도 없어 검색되지 않는 논문"""
        rows = self.read(MISSING_PAPERS_QUERY, paper_ids=sorted(paper_ids))
        return [row["paper_id"] for row in rows]

    def by_word(self, question: str) -> list[str]:
        text = lucene_query(question)
        if not text:
            return []
        rows = self.read(KEYWORD_QUERY, index=KEYWORD_INDEX, text=text, limit=CANDIDATES)
        return [row["chunk_id"] for row in rows]

    def by_similarity(self, question: str) -> list[tuple[str, float]]:
        """(조각 번호, 코사인 유사도). Neo4j의 점수는 (1 + 코사인) / 2라서 되돌린다"""
        vector = self._embed_query(question)
        rows = self.read(VECTOR_QUERY, index=VECTOR_INDEX, vector=vector, limit=CANDIDATES)
        return [(row["chunk_id"], 2 * row["score"] - 1) for row in rows]

    def by_meaning(self, question: str) -> list[str]:
        return [chunk_id for chunk_id, _ in self.by_similarity(question)]

    def candidates(
        self, chunk_ids: Collection[str], ingredient_ids: Collection[str]
    ) -> dict[str, Candidate]:
        rows = self.read(
            CANDIDATE_QUERY, chunk_ids=sorted(chunk_ids), ingredient_ids=sorted(ingredient_ids)
        )
        return {
            chunk["chunk_id"]: Candidate(
                evidenced=frozenset(row["evidenced"]),
                mentioned=frozenset(row["mentioned"]),
                sunscreen=is_mostly_sunscreen(chunk["content"]),
            )
            for row in rows
            for chunk in row["chunks"]
        }

    def matched(self, chunk_ids: Collection[str], ingredient_ids: Collection[str]) -> set[str]:
        """물어본 성분의 근거가 있는 논문의 조각"""
        found = self.candidates(chunk_ids, ingredient_ids)
        return {chunk_id for chunk_id, item in found.items() if item.evidenced}

    def search(
        self,
        question: str,
        ingredients: Sequence[Collection[str]] = (),
        limit: int = RESULT_LIMIT,
    ) -> SearchResult:
        """ingredients: 질문에 나온 이름마다 그 이름이 가리키는 성분 번호들.

        한 이름이 여러 번호를 가리킬 수 있어 나눠 받는다. "A와 B를 함께"라고 물으면 둘을 모두 다룬
        논문이 있어야 근거로 본다. 예: [["ING00001"], ["ING00002", "ING00003"]]
        """
        ranked, has_evidence = self.rank(question, ingredients, limit)
        return SearchResult(chunks=self.read_chunks(ranked), has_evidence=has_evidence)

    def evidence_sentences(
        self, question: str, ingredients: Sequence[Collection[str]], limit: int
    ) -> list[list[str]] | None:
        """앞 순위부터 조각마다 들어 있는 근거 문장. 질문에 맞는 근거가 없으면 None.

        search와 순위·근거 판단이 같고, 쓰지 않는 조각 본문과 논문 정보는 읽지 않는다.
        """
        ranked, has_evidence = self.rank(question, ingredients, limit)
        if not has_evidence:
            return None
        chunk_ids = [chunk_id for chunk_id, _ in ranked]
        rows = self.read(EVIDENCE_QUERY, chunk_ids=chunk_ids)
        sentences = {row["chunk_id"]: row["sentences"] for row in rows}
        return [sentences.get(chunk_id, []) for chunk_id in chunk_ids]

    def rank(
        self, question: str, ingredients: Sequence[Collection[str]], limit: int
    ) -> tuple[list[tuple[str, float]], bool]:
        """(조각 번호와 점수를 앞 순위부터, 질문의 근거로 쓸 수 있는지)"""
        if not question.strip():
            return [], False
        words, similar = self.by_word(question), self.by_similarity(question)
        meaning = [chunk_id for chunk_id, _ in similar]
        found = self.candidates({*words, *meaning}, {i for ids in ingredients for i in ids})
        matched = {chunk_id for chunk_id, item in found.items() if item.evidenced}
        merged = merge_rankings([words, meaning], matched)
        ranked = sorted(merged, key=lambda item: found[item[0]].sunscreen)[:limit]
        close = max((score for _, score in similar), default=0.0) >= MIN_SIMILARITY
        # 조각을 많이 읽는 곳에서도 근거 판단이 느슨해지지 않게 늘 앞 순위만 본다
        top = ranked[:RESULT_LIMIT]
        covered = any(found[chunk_id].covers(ingredients) for chunk_id, _ in top)
        return ranked, close or covered

    def read_chunks(self, ranked: Sequence[tuple[str, float]]) -> list[PaperChunk]:
        if not ranked:
            return []
        rows = self.read(DETAIL_QUERY, chunk_ids=[chunk_id for chunk_id, _ in ranked])
        detail = {row["chunk_id"]: row for row in rows}
        for row in rows:
            row["test_subject"] = row["test_subject"] or UNKNOWN
        return [PaperChunk(**detail[chunk_id], score=score) for chunk_id, score in ranked]


def pick_cards(chunks: Sequence[PaperChunk], limit: int = CARD_LIMIT) -> list[PaperChunk]:
    """처음 보여 줄 근거: 논문마다 가장 앞선 조각 하나, 사람 시험 먼저, 나머지는 검색 순위대로"""
    best: dict[str, PaperChunk] = {}
    for chunk in chunks:
        best.setdefault(chunk.paper_id, chunk)
    return sorted(best.values(), key=lambda chunk: HUMAN not in chunk.test_subject)[:limit]
