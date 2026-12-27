"""TL-03과 논문 검색의 연결: 가짜 검색 결과로 문장 순서와 설정 확인만 본다(Neo4j·모델 없이)."""

from dataclasses import replace
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient

from backend.app.ai.retrieval.connect import MODEL_DIR_ENV, NEO4J_ENV, paper_search_from_env
from backend.app.ai.retrieval.paper_search import PaperChunk, SearchResult
from backend.app.domains.ingredients.api import create_app
from backend.app.domains.ingredients.evidence import sentence_key
from backend.app.domains.ingredients.source import IngredientRows

NEW = "Niacinamide brightens skin."
MIDDLE = "Niacinamide lowers <i>melanin</i>."
OLD = "Niacinamide fades dark spots."
MOUSE = "Niacinamide lowers melanin in mice."
HYDRATES = "Niacinamide improves hydration."
PANTHENOL = "Panthenol hydrates skin."


@pytest.fixture(scope="module")
def rows() -> IngredientRows:
    evidence = [
        ("ING04", "미백", "PMC1", 2026, NEW),
        ("ING04", "미백", "PMC2", 2025, MIDDLE),
        ("ING04", "미백", "PMC3", 2023, OLD),
        ("ING04", "미백", "PMC4", 2024, MOUSE),
        ("ING04", "보습", "PMC5", 2024, HYDRATES),
        ("ING02", "보습", "PMC6", 2023, PANTHENOL),
    ]
    ingredients = [
        ("ING02", "판테놀", "PANTHENOL", ["보습"], True, "3", "", None),
        ("ING04", "나이아신아마이드", "NIACINAMIDE", ["미백"], True, "3", "미백 2~5%", None),
        ("ING05", "정제수", "WATER", [], False, "3", "", None),
    ]
    return IngredientRows(
        ingredients=ingredients,
        aliases=[(row[1], row[0]) for row in ingredients],
        type_share=[("serum", "ING04", 50.0)],
        evidence=[(*row, "", 1) for row in evidence],
    )


def chunk(*sentences: str) -> PaperChunk:
    empty = dict.fromkeys(name for name in PaperChunk.__dataclass_fields__ if name != "score")
    return PaperChunk(**{**empty, "evidence": [{"sentence": text} for text in sentences]})


class FakeSearch:
    """성분 번호마다 정해 둔 결과를 돌려주고, 받은 질문을 적어 둔다."""

    def __init__(self, results: dict[str, SearchResult]) -> None:
        self.results = results
        self.asked: list[tuple[str, list[list[str]]]] = []
        self.missing: set[str] = set()

    def papers_without_chunks(self, paper_ids: set[str]) -> list[str]:
        return sorted(self.missing & paper_ids)

    def search(self, question: str, ingredients: list[list[str]], limit: int) -> SearchResult:
        self.asked.append((question, ingredients))
        result = self.results[ingredients[0][0]]
        return SearchResult(chunks=result.chunks[:limit], has_evidence=result.has_evidence)


def found(*chunks: PaperChunk) -> SearchResult:
    return SearchResult(chunks=list(chunks), has_evidence=True)


NOTHING = SearchResult(chunks=[chunk(OLD)], has_evidence=False)


def ask(rows: IngredientRows, search: FakeSearch | None, question: str, ids: list[str]) -> list:
    body = {
        "project_id": str(uuid4()),
        "condition_version": 1,
        "market_country": "JP",
        "product_type": "세럼",
        "question": question,
        "ingredient_ids": ids,
        "concentrations": [],
    }
    response = TestClient(create_app(rows, search)).post("/api/ingredients/evidence", json=body)
    assert response.status_code == 200
    return response.json()["facts"]


def paper_keys(facts: list[dict]) -> list[str]:
    return [fact["fact_id"].split(":")[-1] for fact in facts if fact["kind"] == "literature"]


def keys(*sentences: str) -> list[str]:
    return [sentence_key(text) for text in sentences]


def test_search_rank_beats_year(rows: IngredientRows) -> None:
    question = "나이아신아마이드 미백 근거"
    assert paper_keys(ask(rows, None, question, ["ING04"])) == keys(NEW, MIDDLE)
    # 태그·마침표 모양이 달라도 같은 문장으로 찾는다
    search = FakeSearch({"ING04": found(chunk(OLD), chunk("Niacinamide lowers melanin"))})
    assert paper_keys(ask(rows, search, question, ["ING04"])) == keys(OLD, MIDDLE)


def test_sentences_not_found_come_after_found(rows: IngredientRows) -> None:
    search = FakeSearch({"ING04": found(chunk(), chunk("Another paper."), chunk(OLD))})
    assert paper_keys(ask(rows, search, "미백 근거", ["ING04"])) == keys(OLD, NEW)


def test_sentence_in_a_late_chunk_is_found(rows: IngredientRows) -> None:
    others = [chunk("Another paper.") for _ in range(60)]
    search = FakeSearch({"ING04": found(*others, chunk(OLD))})
    assert paper_keys(ask(rows, search, "미백 근거", ["ING04"])) == keys(OLD, NEW)


def test_effect_and_topical_studies_come_before_search_rank(rows: IngredientRows) -> None:
    search = FakeSearch({"ING04": found(chunk(HYDRATES), chunk(MOUSE), chunk(OLD))})
    assert paper_keys(ask(rows, search, "미백 근거", ["ING04"])) == keys(OLD, NEW)
    # 효능을 말하지 않은 질문은 검색 순위대로, 동물실험은 그래도 뒤로 간다
    assert paper_keys(ask(rows, search, "근거", ["ING04"])) == keys(HYDRATES, OLD)


def test_no_evidence_keeps_profile_and_notice_only(rows: IngredientRows) -> None:
    facts = ask(rows, FakeSearch({"ING04": NOTHING}), "미백 근거", ["ING04"])
    assert [fact["kind"] for fact in facts] == ["ingredient_profile", "functional_notice"]


def test_each_ingredient_is_searched_alone(rows: IngredientRows) -> None:
    search = FakeSearch({"ING04": NOTHING, "ING02": found(chunk(PANTHENOL))})
    facts = ask(rows, search, "보습에 좋아?", ["ING04", "ING02", "ING05", "NONE"])
    assert paper_keys(facts) == keys(PANTHENOL)
    # 논문 문장이 없는 성분(정제수)과 자료에 없는 번호는 찾지 않는다
    assert [ingredients for _, ingredients in search.asked] == [[["ING04"]], [["ING02"]]]
    questions = [question for question, _ in search.asked]
    assert "NIACINAMIDE" in questions[0] and "PANTHENOL" not in questions[0]
    assert all("moisturizing" in question and question.isascii() for question in questions)


def test_search_failure_is_not_hidden(rows: IngredientRows) -> None:
    class Broken(FakeSearch):
        def search(self, *_: object, **__: object) -> SearchResult:
            raise ConnectionError("Neo4j")

    with pytest.raises(ConnectionError):
        ask(rows, Broken({}), "미백 근거", ["ING04"])


def test_missing_chunks_stop_the_server(rows: IngredientRows) -> None:
    """적재가 덜 된 Neo4j로 켜지면 근거가 있는 성분도 '근거 없음'으로 나간다"""
    search = FakeSearch({})
    search.missing = {"PMC2", "PMC6"}
    with pytest.raises(RuntimeError, match=r"6편 중 2편.*PMC2, PMC6"):
        create_app(rows, search)


def test_paper_without_usable_sentence_needs_no_chunk(rows: IngredientRows) -> None:
    marked = ("ING04", "미백", "PMC9", 2024, "Niacinamide was reviewed.", "본문 아님", 1)
    search = FakeSearch({})
    search.missing = {"PMC9"}
    create_app(replace(rows, evidence=[*rows.evidence, marked]), search)


def test_search_settings(monkeypatch: pytest.MonkeyPatch) -> None:
    for name in (*NEO4J_ENV, MODEL_DIR_ENV):
        monkeypatch.delenv(name, raising=False)
    assert paper_search_from_env() is None
    monkeypatch.setenv("NEO4J_URI", "bolt://127.0.0.1:7687")
    with pytest.raises(RuntimeError, match=f"NEO4J_USER, NEO4J_PASSWORD, {MODEL_DIR_ENV}"):
        paper_search_from_env()
