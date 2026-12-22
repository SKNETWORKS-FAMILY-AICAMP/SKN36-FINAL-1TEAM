"""수출 실적·예측(TL-07) 조회: 합성 자료로 확인하고, 실데이터는 DB 주소가 있을 때만 본다."""

import os
from datetime import datetime

import psycopg
import pytest
from fastapi.testclient import TestClient

from backend.app.domains.ingredients.source import DATABASE_URL_ENV
from backend.app.domains.market.api import create_app
from backend.app.domains.market.exports import ISO2_TO_ISO3
from backend.app.domains.market.source import ExportRows

CREATED_AT = datetime(2026, 12, 19, 11, 42, 10)
COLUMNS = ["country", "month", "actual", "pred", "model_version", "base_period", "created_at"]


def forecast(country: str, month: str, base: str, unit: str = "usd_k") -> tuple:
    return (country, month, 15.0, unit, "1", f"moving_average_3_h1_o{base}", base, CREATED_AT)


def make_rows(forecasts: list[tuple]) -> ExportRows:
    return ExportRows(
        countries=[("JPN", "일본"), ("KOR", "한국"), ("USA", "미국")],
        actuals=[
            ("JPN", "2026-10", 10.0, "usd_k", "1"),
            ("JPN", "2026-11", 20.0, "usd_k", "1"),
            ("USA", "2026-11", 30.0, "usd_k", "1"),
        ],
        forecasts=forecasts,
    )


@pytest.fixture
def client() -> TestClient:
    return TestClient(create_app(make_rows([forecast("JPN", "2026-12", "2026-11")])))


def test_actual_and_forecast_rows_keep_agreed_columns(client: TestClient) -> None:
    body = client.get("/api/market/exports/JPN").json()
    assert [list(row) for row in body["rows"]] == [COLUMNS] * 3
    assert [(row["month"], row["actual"], row["pred"]) for row in body["rows"]] == [
        ("2026-10", 10.0, None),
        ("2026-11", 20.0, None),
        ("2026-12", None, 15.0),
    ]
    assert body["rows"][0]["base_period"] is None
    assert body["rows"][2]["base_period"] == "2026-11"
    assert body["rows"][2]["created_at"] == "2026-12-19T11:42:10Z"
    assert (body["unit"], body["source_ids"]) == ("usd_k", ["1"])
    assert (body["actual_status"], body["forecast_status"]) == ("available", "available")


@pytest.mark.parametrize("code", ["JP", "jp", "jpn"])
def test_two_or_three_letter_code(client: TestClient, code: str) -> None:
    assert client.get(f"/api/market/exports/{code}").json()["country"] == "JPN"


def test_missing_forecast_is_reported_not_filled(client: TestClient) -> None:
    body = client.get("/api/market/exports/US").json()
    assert (body["actual_status"], body["forecast_status"]) == ("available", "unavailable")
    assert all(row["pred"] is None for row in body["rows"])


def test_country_without_exports(client: TestClient) -> None:
    body = client.get("/api/market/exports/KR").json()
    assert (body["actual_status"], body["forecast_status"]) == ("unavailable", "unavailable")
    assert (body["rows"], body["unit"], body["source_ids"]) == ([], None, [])


def test_old_base_period_is_not_shown_as_latest() -> None:
    client = TestClient(create_app(make_rows([forecast("JPN", "2026-11", "2026-10")])))
    body = client.get("/api/market/exports/JPN").json()
    assert body["forecast_status"] == "unavailable"
    assert [row["month"] for row in body["rows"]] == ["2026-10", "2026-11"]


@pytest.mark.parametrize(("code", "status"), [("CHN", 404), ("CN", 404), ("J", 422), ("J1", 422)])
def test_wrong_country(client: TestClient, code: str, status: int) -> None:
    assert client.get(f"/api/market/exports/{code}").status_code == status


def test_mixed_units_stop() -> None:
    with pytest.raises(RuntimeError, match="단위"):
        create_app(make_rows([forecast("JPN", "2026-12", "2026-11", unit="usd")]))


def test_database_url_is_required(monkeypatch) -> None:
    monkeypatch.delenv(DATABASE_URL_ENV, raising=False)
    with pytest.raises(RuntimeError, match=DATABASE_URL_ENV):
        create_app()


def test_real_data_every_country() -> None:
    if not os.environ.get(DATABASE_URL_ENV):
        pytest.skip(f"{DATABASE_URL_ENV}가 있을 때만")
    client = TestClient(create_app())
    with psycopg.connect(os.environ[DATABASE_URL_ENV], connect_timeout=5) as conn:
        codes = {code for (code,) in conn.execute("SELECT country_code FROM countries")}
    assert codes == set(ISO2_TO_ISO3.values())
    for iso2, code in ISO2_TO_ISO3.items():
        body = client.get(f"/api/market/exports/{iso2}").json()
        actuals = [row["actual"] for row in body["rows"] if row["actual"] is not None]
        preds = [row["pred"] for row in body["rows"] if row["pred"] is not None]
        if code == "KOR":
            assert body["rows"] == []
            continue
        assert len(preds) == 3
        # MA3 = 마지막 실적 3개월 평균(예측 파일은 소수 첫째 자리까지)
        assert preds == pytest.approx([sum(actuals[-3:]) / 3] * 3, abs=0.06)
