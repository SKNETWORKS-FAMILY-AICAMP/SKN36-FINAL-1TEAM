"""공통 앱에 붙인 참조 자료 조회 API: 누가 부를 수 있는지, 설정이 없거나 틀렸을 때 어떻게 되는지."""

import os
import socket
import time
import traceback
from contextlib import nullcontext
from threading import Thread
from types import SimpleNamespace

import httpx2
import pytest
import uvicorn
from anyio import from_thread, to_thread
from fastapi import Request
from fastapi.testclient import TestClient

from backend.app.ai.retrieval import embedding
from backend.app.ai.retrieval.connect import MODEL_DIR_ENV, NEO4J_ENV, paper_search_from_env
from backend.app.api import reference
from backend.app.core.reference_db import DATABASE_URL_ENV, database_url_from_env
from backend.app.main import create_app

KEY = "test-internal-key"
WITH_KEY = {"X-Internal-Key": KEY}
LAB_BODY = {
    "project_id": "11111111-1111-1111-1111-111111111111",
    "condition_version": 1,
    "market_country": "JP",
    "product_type": "serum",
    "question": "레티놀이 주름에 도움이 돼?",
}
EVIDENCE_BODY = LAB_BODY | {"ingredient_ids": ["ING04403", "ING01229"], "concentrations": []}
CONDITIONS = {
    "market_country": "JP",
    "product_type": "세럼",
    "quantity": 500,
    "budget": 1000,
    "launch_date": "2027-06-01",
}
# (메서드, 주소, 본문)
CALLS = [
    ("POST", "/api/ingredients/candidates", LAB_BODY | {"recent_ingredients": []}),
    ("POST", "/api/ingredients/evidence", EVIDENCE_BODY),
    ("GET", "/api/ingredients/shelf?query=레티놀", None),
    ("GET", "/api/ingredients/shelf/ING04403?market_country=FR", None),
    ("POST", "/api/ingredients/relations", EVIDENCE_BODY),
    ("GET", "/api/market/indicators", None),
    ("GET", "/api/market/indicators/JP", None),
    ("GET", "/api/market/exports/JP", None),
    (
        "POST",
        "/api/manufacturers/recommendations",
        {"condition_version": 1, "conditions": CONDITIONS},
    ),
]


@pytest.fixture
def app(tmp_path, monkeypatch):
    monkeypatch.setenv("INTERNAL_API_KEY", KEY)
    return create_app(tmp_path / "lab.sqlite3")


def test_server_starts_without_settings_and_says_not_ready(app):
    with TestClient(app, headers=WITH_KEY) as client:
        for method, url, body in CALLS:
            assert client.request(method, url, json=body).status_code == 503, url
        assert client.get("/openapi.json").status_code == 200


def test_radar_mock_works_without_settings_and_says_it_is_mock(app):
    with TestClient(app, headers=WITH_KEY) as client:
        for path in ("/api/radar/markets", "/api/radar/markets/US/serum"):
            response = client.get(path)
            assert response.status_code == 200, path
            assert response.json()["is_mock"] is True, path


def test_broken_radar_mock_stops_the_server(app, monkeypatch):
    def broken():
        raise ValueError("목업의 시장 목록이 다릅니다")

    monkeypatch.setattr(reference, "load_radar_mock", broken)
    with pytest.raises(ValueError, match="시장 목록"), TestClient(app):
        pass


def test_every_reference_api_rejects_a_caller_without_the_key(app):
    routes = [
        (method.upper(), path)
        for path, methods in app.openapi()["paths"].items()
        if path.startswith("/api/")
        for method in methods
    ]
    assert len(routes) >= len(CALLS)
    assert ("GET", "/api/radar/markets") in routes
    client = TestClient(app)
    # 주소를 속이는 머리글을 붙여도 열리지 않는다
    for headers in ({}, {"X-Internal-Key": "wrong"}, {"X-Forwarded-For": "127.0.0.1"}):
        for method, path in routes:
            assert client.request(method, path, headers=headers).status_code == 401, path


def test_same_server_can_call_without_the_key(app):
    # 랩실 도구(FITCH_TL03_URL 등)는 키를 보내지 않는다. 막혔다면 503이 아니라 401이다
    client = TestClient(app, client=("127.0.0.1", 50000))
    assert client.get("/api/market/indicators").status_code == 503


class FakeDriver:
    def __init__(self):
        self.closed = 0

    def close(self):
        self.closed += 1


@pytest.fixture
def connected(monkeypatch):
    """DB와 Neo4j를 가짜로 바꾸고 연결 횟수를 센다"""
    seen = SimpleNamespace(databases=0, driver=FakeDriver(), search_driver=None, loaded=True)

    def open_database(_url):
        seen.databases += 1
        return nullcontext()

    def open_search(driver):
        seen.search_driver = driver

    class FakeGraph:
        def __init__(self, driver, _limit):
            assert driver is seen.driver

        def require_loaded(self):
            if not seen.loaded:
                raise RuntimeError("Neo4j에 관계가 없습니다")

    monkeypatch.setenv(DATABASE_URL_ENV, "postgresql://test")
    monkeypatch.setenv(NEO4J_ENV[0], "bolt://test")
    monkeypatch.setattr(reference, "read_only_connection", open_database)
    for name in ("read_ingredient_rows", "read_shelf_rows", "read_manufacturers"):
        monkeypatch.setattr(reference, name, lambda _conn: None)
    monkeypatch.setattr(reference, "read_market_rows", lambda _conn: (None, None))
    for module in (reference.ingredients_api, reference.market_api, reference.manufacturers_api):
        monkeypatch.setattr(module, "attach_data", lambda *_: None)
    monkeypatch.setattr(reference, "neo4j_driver_from_env", lambda: seen.driver)
    monkeypatch.setattr(reference, "query_time_limit", lambda: None)
    monkeypatch.setattr(reference, "IngredientGraph", FakeGraph)
    monkeypatch.setattr(reference, "paper_search_from_env", open_search)
    return seen


@pytest.mark.reference_data
def test_one_connection_each_is_shared_and_closed(app, connected):
    with TestClient(app):
        assert connected.databases == 1
        assert connected.search_driver is connected.driver
        assert connected.driver.closed == 0
    assert connected.driver.closed == 1


@pytest.mark.reference_data
def test_database_alone_leaves_only_relations_off(app, connected, monkeypatch):
    monkeypatch.delenv(NEO4J_ENV[0])
    with TestClient(app, headers=WITH_KEY) as client:
        assert app.state.reference_database_ready
        assert client.post("/api/ingredients/relations", json=EVIDENCE_BODY).status_code == 503
    assert connected.driver.closed == 0


@pytest.mark.reference_data
def test_neo4j_alone_leaves_only_relations_on(app, connected, monkeypatch):
    monkeypatch.delenv(DATABASE_URL_ENV)
    with TestClient(app, headers=WITH_KEY) as client:
        assert app.state.ingredient_graph is not None
        assert client.get("/api/market/indicators").status_code == 503
    assert connected.databases == 0
    assert connected.search_driver is None
    assert connected.driver.closed == 1


@pytest.mark.reference_data
def test_unreachable_neo4j_stops_the_server(app, connected, monkeypatch):
    def unreachable():
        raise ConnectionError("Neo4j에 연결할 수 없습니다")

    monkeypatch.setattr(reference, "neo4j_driver_from_env", unreachable)
    with pytest.raises(ConnectionError), TestClient(app):
        pass


@pytest.mark.parametrize(
    "url",
    [
        "postgres//user:hidden-pw@host/db",
        "postgresql://user:hidden-pw%zz@host/db",
        "postgresql://user:hidden@hidden-pw@host/db",
        "postgresql://user:hidden-pw/1@host/db",
    ],
)
def test_wrong_database_url_does_not_show_the_password(monkeypatch, url):
    monkeypatch.setenv(DATABASE_URL_ENV, url)
    with pytest.raises(RuntimeError, match=DATABASE_URL_ENV) as raised:
        database_url_from_env()
    shown = "".join(traceback.format_exception(raised.value))
    assert "hidden" not in shown


@pytest.mark.parametrize(
    "url",
    [
        "postgresql://user:p%40ss%2F1@127.0.0.1:55432/fitch",
        "postgresql://user:pw@host/db",
        "host=127.0.0.1 port=5432 dbname=fitch",
    ],
)
def test_right_database_url_is_used_as_written(monkeypatch, url):
    monkeypatch.setenv(DATABASE_URL_ENV, f" {url} ")
    assert database_url_from_env() == url


@pytest.mark.reference_data
def test_half_loaded_graph_stops_the_server_and_closes(app, connected):
    connected.loaded = False
    with pytest.raises(RuntimeError, match="관계가 없습니다"), TestClient(app):
        pass
    assert connected.driver.closed == 1


@pytest.mark.reference_data
def test_unreadable_database_stops_the_server(app, connected, monkeypatch):
    def broken(_conn):
        raise RuntimeError("참조 데이터가 비어 있습니다")

    monkeypatch.setattr(reference, "read_ingredient_rows", broken)
    with pytest.raises(RuntimeError, match="비어 있습니다"), TestClient(app):
        pass


@pytest.mark.reference_data
def test_real_data_every_api(app):
    if not all(os.environ.get(name) for name in (DATABASE_URL_ENV, *NEO4J_ENV)):
        pytest.skip("DB와 Neo4j 접속 정보가 있을 때만")
    with TestClient(app, headers=WITH_KEY) as client:
        for method, url, body in CALLS:
            response = client.request(method, url, json=body)
            assert response.status_code == 200, (url, response.text[:200])
            assert response.json(), url


def test_tool_api_answers_while_the_caller_holds_the_last_thread(app, monkeypatch):
    """상담이 몰려 기본 작업 자리가 꽉 차도, 상담이 다시 부르는 도구 API는 답해야 한다"""
    monkeypatch.setattr(reference.ingredients_api, "find_evidence", lambda *_: [])

    @app.get("/consult")
    def consult(request: Request) -> int:
        limiter = from_thread.run_sync(to_thread.current_default_thread_limiter)
        from_thread.run_sync(setattr, limiter, "total_tokens", 1)
        url = f"http://127.0.0.1:{request.url.port}/api/ingredients/evidence"
        return httpx2.post(url, json=EVIDENCE_BODY, timeout=3).status_code

    with socket.create_server(("127.0.0.1", 0)) as listener:
        server = uvicorn.Server(uvicorn.Config(app, log_level="critical"))
        thread = Thread(target=server.run, kwargs={"sockets": [listener]})
        thread.start()
        try:
            while not server.started:
                time.sleep(0.01)
            app.state.reference_database_ready = True
            app.state.ingredient_catalog = app.state.evidence_index = app.state.paper_search = None
            port = listener.getsockname()[1]
            assert httpx2.get(f"http://127.0.0.1:{port}/consult", timeout=10).json() == 200
        finally:
            server.should_exit = True
            thread.join()


@pytest.mark.reference_data
def test_search_model_without_neo4j_stops_the_server(app, connected, monkeypatch):
    def attach(app, *_):
        app.state.paper_search = None

    monkeypatch.delenv(NEO4J_ENV[0])
    monkeypatch.setattr(reference.ingredients_api, "attach_data", attach)
    monkeypatch.setattr(reference, "paper_search_from_env", paper_search_from_env)
    monkeypatch.setattr(embedding, "Embedder", lambda _: SimpleNamespace(query=None))
    monkeypatch.setenv(MODEL_DIR_ENV, "test")
    with pytest.raises(RuntimeError, match=NEO4J_ENV[0]), TestClient(app):
        pass
