"""수출 실적·예측 조회(TL-07).

DB 테스트는 마이그레이션만 한 빈 로컬 DB가 있을 때만 돈다. 시험값은 커밋하지 않고 되돌린다.
    FITCH_TEST_OWNER_URL=postgresql://fitch:dev-only-refdb@127.0.0.1:5433/fitch
"""

import os
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from datetime import UTC, date, datetime
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit
from uuid import uuid4

import psycopg
import pytest
from fastapi.testclient import TestClient
from psycopg.rows import dict_row

from backend.app.api import market
from backend.app.core import database
from backend.app.domains.market.exports import FORECAST_SQL, HS_CODE, MODEL_VERSION, read_exports
from backend.app.main import create_app

KEY = "test-internal-key"
HEADERS = {"X-Internal-Key": KEY}
OWNER_URL = os.environ.get("FITCH_TEST_OWNER_URL", "")
needs_db = pytest.mark.skipif(not OWNER_URL, reason="FITCH_TEST_OWNER_URL이 없음")
CONTRACT_SQL = (
    Path(__file__).resolve().parents[2] / "web/refdata/sql/queries/latest_export_forecast.sql"
)

Connection = psycopg.Connection[Any]


@pytest.fixture
def client(monkeypatch: pytest.MonkeyPatch) -> TestClient:
    monkeypatch.setenv("INTERNAL_API_KEY", KEY)
    return TestClient(create_app())


def test_forecast_sql_is_the_contract_sql() -> None:
    contract = CONTRACT_SQL.read_text(encoding="utf-8")
    assert FORECAST_SQL.strip() == contract[contract.index("WITH latest") :].strip()


def test_needs_internal_key(client: TestClient) -> None:
    assert client.get("/internal/market/exports/US").status_code == 401


@pytest.mark.parametrize("code", ["us", "USA", "1A"])
def test_rejects_malformed_country(client: TestClient, code: str) -> None:
    assert client.get(f"/internal/market/exports/{code}", headers=HEADERS).status_code == 422


def test_database_failure_is_503_without_secrets(
    client: TestClient, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    @contextmanager
    def broken() -> Iterator[Connection]:
        raise psycopg.OperationalError("password=secret-pw")
        yield

    monkeypatch.setattr(market, "reference_db", broken)
    response = client.get("/internal/market/exports/US", headers=HEADERS)
    assert response.status_code == 503
    assert response.json()["detail"]["code"] == "data_unavailable"
    assert "secret-pw" not in response.text + caplog.text


def test_missing_database_url_is_503(client: TestClient, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv(database.URL_NAME, raising=False)
    database.close_reference_db()
    assert client.get("/internal/market/exports/US", headers=HEADERS).status_code == 503


@pytest.fixture
def conn() -> Iterator[Connection]:
    """3개월 실적이 든 DB. 읽는 권한은 서버와 같은 fitch_reader다."""
    assert urlsplit(OWNER_URL).hostname in ("127.0.0.1", "localhost"), "로컬 DB에서만 돕니다."
    with psycopg.connect(OWNER_URL, row_factory=dict_row) as connection:
        try:
            # 포트 전달로 연결된 공용 DB도 localhost로 보이므로 자료가 있으면 멈춘다.
            filled = connection.execute("SELECT EXISTS (SELECT 1 FROM trade_monthly) AS x")
            assert not filled.fetchone()["x"], "자료가 든 DB에서는 돌지 않습니다."
            add_actuals(connection, [date(2026, 9, 1), date(2026, 10, 1), date(2026, 11, 1)])
            yield connection
        finally:
            connection.rollback()


def one(conn: Connection, sql: str, *params: object) -> Any:
    row = conn.execute(sql, params).fetchone()
    return next(iter(row.values()))


def add_run(conn: Connection, dataset: str, status: str = "success") -> int:
    return one(
        conn,
        "INSERT INTO pipeline_run (batch_id, dataset_code, stage, status, finished_at) "
        "VALUES (%s, %s, 'load', %s, now()) RETURNING pipeline_run_id",
        uuid4(),
        dataset,
        status,
    )


def add_actuals(conn: Connection, months: list[date]) -> None:
    """모든 판매 국가에 같은 값을 넣는다. 금액은 월 × 1,000,000달러다."""
    source = one(
        conn,
        "INSERT INTO data_source (source_code, name, provider, source_kind) "
        "VALUES ('customs_test', '수출입 실적', '관세청', 'file') "
        "ON CONFLICT (source_code) DO UPDATE SET name = excluded.name RETURNING data_source_id",
    )
    file = one(
        conn,
        "INSERT INTO source_file (data_source_id, source_key, storage_uri) "
        "VALUES (%s, %s, 'test') RETURNING source_file_id",
        source,
        str(uuid4()),
    )
    run = add_run(conn, "customs")
    for month in months:
        conn.execute(
            "INSERT INTO trade_monthly (reporter_country_code, partner_country_code, hs_code, "
            "trade_month, export_usd, export_kg, import_usd, import_kg, source_unit, "
            "source_file_id, source_locator, load_run_id) "
            "SELECT 'KR', country_code, %s, %s, %s, 1, 0, 0, 'usd_kg', %s, 'test', %s "
            "FROM country WHERE is_sales_market",
            (HS_CODE, month, month.month * 1_000_000, file, run),
        )


def add_forecast(
    conn: Connection,
    *,
    value: int = 10_000_000,
    base: date = date(2026, 11, 1),
    status: str = "success",
    skip: str = "",
    model: str = MODEL_VERSION,
) -> int:
    """skip에 적은 국가는 빼고 넣는다."""
    customs = one(conn, "SELECT max(pipeline_run_id) FROM pipeline_run")
    run = add_run(conn, "export_forecast", status)
    conn.execute(
        "INSERT INTO market_indicators (forecast_run_id, country_code, hs_code, base_period, "
        "horizon, period, value, unit, model_version, input_load_run_id, input_sha256, created_at) "
        "SELECT %s, country_code, %s, %s, h, (%s + make_interval(months => h))::date, %s, 'USD', "
        "%s, %s, repeat('a', 64), %s "
        "FROM country, generate_series(1, 3) h WHERE is_sales_market AND country_code <> %s",
        (run, HS_CODE, base, base, value, model, customs, datetime(2026, 12, 31, tzinfo=UTC), skip),
    )
    return run


def read(conn: Connection, country: str = "US") -> dict[str, Any]:
    conn.execute("SET LOCAL ROLE fitch_reader")
    series = read_exports(conn, country)
    conn.execute("RESET ROLE")
    assert series is not None
    return series.model_dump(mode="json")


@needs_db
def test_returns_actuals_and_forecast_separately(conn: Connection) -> None:
    run = add_forecast(conn)
    series = read(conn)
    assert (series["country_name"], series["unit"]) == ("미국", "USD")
    assert series["actual"] == {
        "status": "available",
        "rows": [
            {"month": "2026-09", "export_usd": 9_000_000},
            {"month": "2026-10", "export_usd": 10_000_000},
            {"month": "2026-11", "export_usd": 11_000_000},
        ],
        "sources": [
            {
                "source_code": "customs_test",
                "name": "수출입 실적",
                "provider": "관세청",
                "reference_url": None,
            }
        ],
    }
    forecast = series["forecast"]
    assert (forecast["status"], forecast["reason"]) == ("available", None)
    assert (forecast["forecast_run_id"], forecast["model_version"]) == (run, MODEL_VERSION)
    assert forecast["base_period"] == "2026-11"
    assert [(row["month"], row["horizon"]) for row in forecast["rows"]] == [
        ("2026-12", 1),
        ("2027-01", 2),
        ("2027-02", 3),
    ]
    assert {(r["export_usd"], r["lower_usd"], r["upper_usd"]) for r in forecast["rows"]} == {
        (10_000_000, None, None)
    }


@needs_db
@pytest.mark.parametrize(
    "prepare",
    [
        lambda conn: None,
        lambda conn: add_forecast(conn, skip="JP"),
        lambda conn: add_forecast(conn, status="failed"),
        lambda conn: add_forecast(conn, model="other_model"),
    ],
    ids=["없음", "한 나라 빠짐", "실패한 실행", "다른 모델"],
)
def test_unusable_forecast_is_not_filled(
    conn: Connection, prepare: Callable[[Connection], object]
) -> None:
    prepare(conn)
    series = read(conn)
    assert series["actual"]["status"] == "available"
    assert (series["forecast"]["status"], series["forecast"]["reason"]) == (
        "unavailable",
        "not_saved",
    )
    assert series["forecast"]["rows"] == []


@needs_db
def test_forecast_is_hidden_after_newer_actuals(conn: Connection) -> None:
    add_forecast(conn)
    add_actuals(conn, [date(2026, 12, 1)])
    forecast = read(conn)["forecast"]
    assert (forecast["status"], forecast["reason"]) == ("unavailable", "outdated")
    assert (forecast["rows"], forecast["base_period"]) == ([], None)
    add_forecast(conn, base=date(2026, 12, 1), value=5)
    assert {row["export_usd"] for row in read(conn)["forecast"]["rows"]} == {5}


@needs_db
def test_korea_and_unknown_country(conn: Connection) -> None:
    add_forecast(conn)
    korea = read(conn, "KR")
    assert korea["actual"] == {"status": "unavailable", "rows": [], "sources": []}
    assert korea["forecast"]["reason"] == "not_sales_market"
    assert read_exports(conn, "ZZ") is None


@needs_db
def test_api_response(
    conn: Connection, client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    @contextmanager
    def same_connection() -> Iterator[Connection]:
        yield conn

    add_forecast(conn)
    monkeypatch.setattr(market, "reference_db", same_connection)
    response = client.get("/internal/market/exports/JP", headers=HEADERS)
    assert (response.status_code, response.json()) == (200, read(conn, "JP"))
    response = client.get("/internal/market/exports/ZZ", headers=HEADERS)
    assert response.status_code == 404
    assert response.json()["detail"]["code"] == "unknown_country"
