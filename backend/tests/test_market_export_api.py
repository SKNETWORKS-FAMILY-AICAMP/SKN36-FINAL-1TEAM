"""수출 실적·예측(TL-07) 조회: 합성 자료로 확인하고, 실데이터는 DB 주소가 있을 때만 본다."""

import os
from datetime import datetime
from pathlib import Path

import psycopg
import pytest
from fastapi.testclient import TestClient

from backend.app.domains.ingredients.source import DATABASE_URL_ENV
from backend.app.domains.market.api import create_app
from backend.app.domains.market.exports import ISO2_TO_ISO3, add_months
from backend.app.domains.market.source import OFFICIAL_MODEL, ExportRows

CREATED_AT = datetime(2026, 12, 19, 11, 42, 10)
COLUMNS = [
    "country",
    "month",
    "actual",
    "pred",
    "model_version",
    "base_period",
    "created_at",
    "pred_low",
    "pred_high",
]


SOURCE = {"source_id": "1", "name": "관세청 수출입무역통계", "attribution": "출처: 관세청"}


def forecast(
    country: str,
    month: str,
    base: str,
    unit: str = "usd_k",
    value: float = 15.0,
    low: float | None = 11.0,
    high: float | None = 22.0,
) -> tuple:
    model = f"moving_average_3_h1_o{base}"
    return (country, month, value, unit, "1", model, base, CREATED_AT, low, high)


def make_rows(forecasts: list[tuple]) -> ExportRows:
    """일본의 최근 3개월 평균은 15, 미국은 30이다."""
    return ExportRows(
        countries=[("JPN", "일본"), ("KOR", "한국"), ("USA", "미국")],
        actuals=[
            ("JPN", "2026-09", 15.0, "usd_k", "1"),
            ("JPN", "2026-10", 10.0, "usd_k", "1"),
            ("JPN", "2026-11", 20.0, "usd_k", "1"),
            ("USA", "2026-09", 30.0, "usd_k", "1"),
            ("USA", "2026-10", 30.0, "usd_k", "1"),
            ("USA", "2026-11", 30.0, "usd_k", "1"),
        ],
        forecasts=forecasts,
        sources=[tuple(SOURCE.values())],
    )


@pytest.fixture
def client() -> TestClient:
    return TestClient(create_app(make_rows([forecast("JPN", "2026-12", "2026-11")])))


def test_actual_and_forecast_rows_keep_agreed_columns(client: TestClient) -> None:
    body = client.get("/api/market/exports/JPN").json()
    assert [list(row) for row in body["rows"]] == [COLUMNS] * 4
    assert [(row["month"], row["actual"], row["pred"]) for row in body["rows"]] == [
        ("2026-09", 15.0, None),
        ("2026-10", 10.0, None),
        ("2026-11", 20.0, None),
        ("2026-12", None, 15.0),
    ]
    assert body["rows"][0]["base_period"] is None
    assert body["rows"][3]["base_period"] == "2026-11"
    assert body["rows"][3]["created_at"] == "2026-12-19T11:42:10Z"
    assert [(row["pred_low"], row["pred_high"]) for row in body["rows"]] == [
        (None, None),
        (None, None),
        (None, None),
        (11.0, 22.0),
    ]
    assert (body["unit"], body["sources"]) == ("usd_k", [SOURCE])
    assert (body["actual_status"], body["forecast_status"]) == ("available", "available")


def test_forecast_loaded_without_range_gives_null() -> None:
    # 구간을 저장하기 전에 적재한 예측
    rows = make_rows([forecast("JPN", "2026-12", "2026-11", low=None, high=None)])
    body = TestClient(create_app(rows)).get("/api/market/exports/JPN").json()
    last = body["rows"][-1]
    assert body["forecast_status"] == "available"
    assert (last["pred"], last["pred_low"], last["pred_high"]) == (15.0, None, None)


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
    assert (body["rows"], body["unit"], body["sources"]) == ([], None, [])


def test_old_base_period_is_not_shown_as_latest() -> None:
    client = TestClient(create_app(make_rows([forecast("JPN", "2026-11", "2026-10")])))
    body = client.get("/api/market/exports/JPN").json()
    assert body["forecast_status"] == "unavailable"
    assert [row["month"] for row in body["rows"]] == ["2026-09", "2026-10", "2026-11"]


def test_revised_actual_hides_only_that_country(caplog: pytest.LogCaptureFixture) -> None:
    # 기준월은 그대로인데 일본의 2026-10 실적만 정정됐다.
    rows = make_rows(
        [
            forecast("JPN", "2026-12", "2026-11"),
            forecast("USA", "2026-12", "2026-11", value=30.0),
        ]
    )
    rows.actuals[1] = ("JPN", "2026-10", 40.0, "usd_k", "1")
    client = TestClient(create_app(rows))
    japan = client.get("/api/market/exports/JPN").json()
    assert (japan["actual_status"], japan["forecast_status"]) == ("available", "unavailable")
    for column in ("pred", "pred_low", "pred_high"):
        assert all(row[column] is None for row in japan["rows"])
    assert client.get("/api/market/exports/USA").json()["forecast_status"] == "available"
    assert "JPN" in caplog.text and "USA" not in caplog.text


def test_one_wrong_month_hides_all_forecasts_of_country() -> None:
    rows = make_rows(
        [
            forecast("JPN", "2026-12", "2026-11"),
            forecast("JPN", "2027-01", "2026-11", value=99.0),
        ]
    )
    body = TestClient(create_app(rows)).get("/api/market/exports/JPN").json()
    assert body["forecast_status"] == "unavailable"
    assert all(row["pred"] is None for row in body["rows"])


@pytest.mark.parametrize(
    ("value", "status"),
    [(15.0, "available"), (15.05, "available"), (14.95, "available"), (15.1, "unavailable")],
)
def test_only_rounding_difference_is_allowed(value: float, status: str) -> None:
    rows = make_rows([forecast("JPN", "2026-12", "2026-11", value=value)])
    body = TestClient(create_app(rows)).get("/api/market/exports/JPN").json()
    assert body["forecast_status"] == status


def test_missing_recent_month_hides_forecast() -> None:
    rows = make_rows([forecast("JPN", "2026-12", "2026-11")])
    del rows.actuals[1]  # 일본 2026-10
    body = TestClient(create_app(rows)).get("/api/market/exports/JPN").json()
    assert (body["actual_status"], body["forecast_status"]) == ("available", "unavailable")


def test_recent_months_cross_the_year() -> None:
    assert [add_months("2027-01", -n) for n in range(3)] == ["2027-01", "2026-12", "2026-11"]


@pytest.mark.parametrize(
    ("query", "months"),
    [
        ("start_month=2026-11", ["2026-11", "2026-12"]),
        ("end_month=2026-10", ["2026-09", "2026-10"]),
        ("start_month=2026-10&end_month=2026-11", ["2026-10", "2026-11"]),
        ("start_month=2026-12&end_month=2026-12", ["2026-12"]),
        ("end_month=2020-01", []),
    ],
)
def test_period_filters_rows_only(client: TestClient, query: str, months: list[str]) -> None:
    body = client.get(f"/api/market/exports/JPN?{query}").json()
    assert [row["month"] for row in body["rows"]] == months
    # 기간에 예측이 없어도 '예측 없음'으로 보이지 않는다.
    assert (body["actual_status"], body["forecast_status"]) == ("available", "available")
    assert body["sources"] == [SOURCE]
    # 기간 요청이 서버의 원본을 바꾸지 않는다.
    assert len(client.get("/api/market/exports/JPN").json()["rows"]) == 4


@pytest.mark.parametrize(
    "query",
    [
        "start_month=2026-13",
        "end_month=2026-1",
        "start_month=202611",
        "start_month=",
        "start_month=2026-11&end_month=2026-10",
    ],
)
def test_wrong_period(client: TestClient, query: str) -> None:
    assert client.get(f"/api/market/exports/JPN?{query}").status_code == 422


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
        assert all(source["name"] and source["attribution"] for source in body["sources"])
        assert body["sources"]
        assert len(preds) == 3
        # MA3 = 마지막 실적 3개월 평균(예측 파일은 소수 첫째 자리까지)
        assert preds == pytest.approx([sum(actuals[-3:]) / 3] * 3, abs=0.06)


def test_loader_and_api_use_the_same_official_model() -> None:
    # 적재 스크립트는 단독 실행이라 서버 코드를 가져다 쓰지 않는다. 두 값이 어긋나면 예측이 빈다.
    path = Path(__file__).parents[2] / "data/pipelines/preprocessing/load_forecast.py"
    assert f'OFFICIAL_MODEL = "{OFFICIAL_MODEL}"' in path.read_text(encoding="utf-8")
