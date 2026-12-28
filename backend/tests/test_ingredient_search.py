"""TL-03과 논문 검색의 연결: 가짜 검색 결과로 문장 순서와 설정 확인만 본다(Neo4j·모델 없이)."""

import asyncio
import sys
from contextlib import nullcontext
from dataclasses import replace
from types import SimpleNamespace
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient

from backend.app.ai.retrieval import embedding
from backend.app.ai.retrieval.connect import MODEL_DIR_ENV, NEO4J_ENV, paper_search_from_env
from backend.app.domains.ingredients import api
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


def chunk(*sentences: str) -> list[str]:
    """조각 하나에 든 근거 문장"""
    return list(sentences)


class FakeSearch:
    """성분 번호마다 정해 둔 결과를 돌려주고, 받은 질문을 적어 둔다."""

    def __init__(self, results: dict[str, list[list[str]] | None]) -> None:
        self.results = results
        self.asked: list[tuple[str, list[list[str]]]] = []
        self.missing: set[str] = set()
        self.closed = 0

    def close(self) -> None:
        self.closed += 1

    def papers_without_chunks(self, paper_ids: set[str]) -> list[str]:
        return sorted(self.missing & paper_ids)

    def evidence_sentences(
        self, question: str, ingredients: list[list[str]], limit: int
    ) -> list[list[str]] | None:
        self.asked.append((question, ingredients))
        chunks = self.results[ingredients[0][0]]
        return None if chunks is None else chunks[:limit]


def found(*chunks: list[str]) -> list[list[str]]:
    return list(chunks)


NOTHING = None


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
        def evidence_sentences(self, *_: object, **__: object) -> None:
            raise ConnectionError("Neo4j")

    with pytest.raises(ConnectionError):
        ask(rows, Broken({}), "미백 근거", ["ING04"])


def test_missing_chunks_stop_the_server(rows: IngredientRows) -> None:
    """적재가 덜 된 Neo4j로 켜지면 근거가 있는 성분도 '근거 없음'으로 나간다"""
    search = FakeSearch({})
    search.missing = {"PMC2", "PMC6"}
    with pytest.raises(RuntimeError, match=r"6편 중 2편.*PMC2, PMC6"):
        create_app(rows, search)
    assert search.closed == 1


def test_connection_opens_only_after_the_data_is_ready(
    rows: IngredientRows, monkeypatch: pytest.MonkeyPatch
) -> None:
    """자료 준비가 실패하면 닫아 줄 곳이 없으므로 아직 연결하지 않아야 한다"""
    opened: list[FakeSearch] = []

    def connect() -> FakeSearch:
        opened.append(FakeSearch({}))
        return opened[-1]

    def fail(_: IngredientRows) -> None:
        raise ValueError("자료 준비 실패")

    monkeypatch.setattr(api, "database_url_from_env", lambda: "")
    monkeypatch.setattr(api, "read_ingredient_rows", lambda _: rows)
    monkeypatch.setattr(api, "read_only_connection", lambda _: nullcontext())
    monkeypatch.setattr(api, "read_shelf_rows", lambda _: None)
    monkeypatch.setattr(api, "paper_search_from_env", connect)
    assert create_app().state.paper_search is opened[0]
    monkeypatch.setattr(api, "build_evidence", fail)
    with pytest.raises(ValueError, match="자료 준비 실패"):
        create_app()
    assert len(opened) == 1


def test_connection_is_closed_when_the_server_stops(rows: IngredientRows) -> None:
    loops: list[bool] = []

    class Watched(FakeSearch):
        def close(self) -> None:
            super().close()
            try:
                asyncio.get_running_loop()
            except RuntimeError:
                loops.append(False)
            else:
                loops.append(True)

    search = Watched({})
    with TestClient(create_app(rows, search)):
        assert search.closed == 0
    assert search.closed == 1
    assert loops == [False]  # 닫는 동안 이벤트 루프를 막지 않는다


def test_paper_without_usable_sentence_needs_no_chunk(rows: IngredientRows) -> None:
    marked = ("ING04", "미백", "PMC9", 2024, "Niacinamide was reviewed.", "본문 아님", 1)
    search = FakeSearch({})
    search.missing = {"PMC9"}
    create_app(replace(rows, evidence=[*rows.evidence, marked]), search)


def test_search_settings(monkeypatch: pytest.MonkeyPatch) -> None:
    for name in (*NEO4J_ENV, MODEL_DIR_ENV):
        monkeypatch.delenv(name, raising=False)
    assert paper_search_from_env() is None
    # Neo4j 설정은 TL-16도 쓴다. 모델 폴더가 없는 팀원의 서버도 검색 없이 켜져야 한다
    for name in NEO4J_ENV:
        monkeypatch.setenv(name, "test")
    assert paper_search_from_env() is None


def test_search_with_model_needs_neo4j_settings(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(embedding, "Embedder", lambda _: SimpleNamespace(query=None))
    for name in NEO4J_ENV:
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv(MODEL_DIR_ENV, "test")
    monkeypatch.setenv("NEO4J_URI", "bolt://127.0.0.1:7687")
    with pytest.raises(RuntimeError, match="NEO4J_USER, NEO4J_PASSWORD"):
        paper_search_from_env()


class FakeDriver:
    def __init__(self, reachable: bool) -> None:
        self.reachable = reachable
        self.closed = 0

    def verify_connectivity(self) -> None:
        if not self.reachable:
            raise ConnectionError("Neo4j")

    def close(self) -> None:
        self.closed += 1


@pytest.mark.parametrize("reachable", [True, False])
def test_connection_has_time_limits(monkeypatch: pytest.MonkeyPatch, reachable: bool) -> None:
    driver, limits = FakeDriver(reachable), {}

    def connect(uri: str, **options: object) -> FakeDriver:
        limits.update(
            connect=options["connection_timeout"], retry=options["max_transaction_retry_time"]
        )
        return driver

    def unit_of_work(timeout: float) -> object:
        limits.update(query=timeout)
        return lambda work: work

    fake = SimpleNamespace(GraphDatabase=SimpleNamespace(driver=connect), unit_of_work=unit_of_work)
    monkeypatch.setitem(sys.modules, "neo4j", fake)
    monkeypatch.setattr(embedding, "Embedder", lambda _: SimpleNamespace(query=None))
    for name in (*NEO4J_ENV, MODEL_DIR_ENV):
        monkeypatch.setenv(name, "test")
    if reachable:
        paper_search_from_env()
        assert limits == {"connect": 5, "retry": 3, "query": 30}
        assert driver.closed == 0
    else:
        # 연결을 확인하다 실패해도 열어 둔 연결을 남기지 않는다
        with pytest.raises(ConnectionError):
            paper_search_from_env()
        assert driver.closed == 1
