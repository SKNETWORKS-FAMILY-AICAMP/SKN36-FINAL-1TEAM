"""시장 지표(TL-06)와 제조사(TL-09) 조회 API.

DB 테스트는 시장 자료를 적재한 로컬 DB에 reader_app으로 접속할 때만 돈다. 읽기만 한다.
"""

import os
from collections.abc import Iterator
from contextlib import contextmanager
from typing import Any

import psycopg
import pytest
from fastapi.testclient import TestClient

from backend.app.api import manufacturers, market
from backend.app.core import database
from backend.app.main import create_app

KEY = "test-internal-key"
HEADERS = {"X-Internal-Key": KEY}
TEST_URL = os.environ.get("FITCH_TEST_READER_URL", "")
needs_db = pytest.mark.skipif(not TEST_URL, reason="FITCH_TEST_READER_URL이 없음")
PATHS = [
    "/internal/market/export-comparison",
    "/internal/market/sales-share/US",
    "/internal/manufacturers?product_type=serum",
]


@pytest.fixture
def client(monkeypatch: pytest.MonkeyPatch) -> Iterator[TestClient]:
    monkeypatch.setenv("INTERNAL_API_KEY", KEY)
    monkeypatch.setenv(database.URL_NAME, TEST_URL)
    database.close_reference_db()
    yield TestClient(create_app())
    database.close_reference_db()


def get(client: TestClient, path: str) -> Any:
    response = client.get(path, headers=HEADERS)
    assert response.status_code == 200, response.text
    return response.json()


@pytest.mark.parametrize("path", PATHS)
def test_needs_internal_key(client: TestClient, path: str) -> None:
    assert client.get(path).status_code == 401


@pytest.mark.parametrize(
    "path",
    [
        "/internal/market/sales-share/usa",
        "/internal/manufacturers",
        "/internal/manufacturers?product_type=cleanser",
        "/internal/manufacturers?product_type=serum&quantity=0",
    ],
)
def test_rejects_malformed_request(client: TestClient, path: str) -> None:
    assert client.get(path, headers=HEADERS).status_code == 422


@pytest.mark.parametrize("path", PATHS)
def test_database_failure_is_503_without_secrets(
    client: TestClient,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
    path: str,
) -> None:
    @contextmanager
    def broken() -> Iterator[Any]:
        raise psycopg.OperationalError("password=secret-pw")
        yield

    monkeypatch.setattr(market, "reference_db", broken)
    monkeypatch.setattr(manufacturers, "reference_db", broken)
    response = client.get(path, headers=HEADERS)
    assert response.status_code == 503
    assert "secret-pw" not in response.text + caplog.text


@needs_db
def test_export_comparison(client: TestClient) -> None:
    data = get(client, PATHS[0])
    countries = data["countries"]
    assert (data["status"], data["unit"]) == ("available", "USD")
    assert [c["rank_6m"] for c in countries] == list(range(1, 15))
    amounts = [c["export_6m_usd"] for c in countries]
    assert amounts == sorted(amounts, reverse=True)
    assert "KR" not in {c["country_code"] for c in countries}
    assert data["sources"][0]["provider"] == "관세청"


@needs_db
def test_sales_share_of_every_country(client: TestClient) -> None:
    for country in get(client, PATHS[0])["countries"]:
        share = get(client, f"/internal/market/sales-share/{country['country_code']}")
        assert (share["status"], share["month"]) == ("available", "2026-11")
        assert {item["product_type"] for item in share["items"]} == {"serum", "toner", "cream"}
        known = [item for item in share["items"] if item["status"] == "available"]
        assert sum(item["share_pct"] for item in known) == pytest.approx(100, abs=0.2)
        assert share["product_count"] == sum(item["product_count"] for item in share["items"])
        assert share["sources"][0]["provider"] == "FastMoss"


@needs_db
def test_missing_product_type_is_not_zero(client: TestClient) -> None:
    items = get(client, "/internal/market/sales-share/MY")["items"]
    cream = next(item for item in items if item["product_type"] == "cream")
    assert cream == {
        "product_type": "cream",
        "name": "크림",
        "status": "unavailable",
        "share_pct": None,
        "units_sold": None,
        "product_count": 0,
    }


@needs_db
@pytest.mark.parametrize("code", ["KR", "ZZ"])
def test_sales_share_of_other_countries_is_404(client: TestClient, code: str) -> None:
    response = client.get(f"/internal/market/sales-share/{code}", headers=HEADERS)
    assert response.status_code == 404


@needs_db
@pytest.mark.parametrize("product_type", ["serum", "toner", "cream"])
def test_manufacturers_keep_every_candidate(client: TestClient, product_type: str) -> None:
    data = get(client, f"/internal/manufacturers?product_type={product_type}&quantity=500")
    candidates = data["candidates"]
    with database.reference_db() as conn:
        row = conn.execute("SELECT count(*) AS n FROM v_manufacturer_candidate").fetchone()
    assert row and data["total"] == len(candidates) == row["n"] > 0
    assert all(c["moq_status"] == "확인 필요" for c in candidates if c["public_moq"] is None)
    below = [c["public_moq"] is not None and c["public_moq"] > 500 for c in candidates]
    assert below == sorted(below)
    assert data["sources"]
