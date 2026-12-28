"""시장 지표(TL-06)의 국가 비교: 합성 자료로 확인하고, 실데이터는 DB 주소가 있을 때만 본다."""

import os

import psycopg
import pytest
from fastapi.testclient import TestClient

from backend.app.core.reference_db import DATABASE_URL_ENV
from backend.app.domains.market.api import create_app
from backend.app.domains.market.exports import ISO2_TO_ISO3
from backend.app.domains.market.indicators import MARKET_COUNTRIES, add_months
from backend.app.domains.market.source import ExportRows, IndicatorRows

URL = "/api/market/indicators"
MONTHS = [add_months("2025-09", n) for n in range(15)]


def make_client(actuals: dict[str, dict[str, float]]) -> TestClient:
    """actuals: 국가 → 월 → 수출액. 피부 고민은 일본만 27, 나머지는 9다."""
    sources = [("1", "관세청", "출처: 관세청"), ("20", "Google Trends", "출처: Google Trends")]
    exports = ExportRows(
        countries=[(code, f"{code} 이름") for code in sorted(ISO2_TO_ISO3.values())],
        actuals=[
            (code, month, value, "usd_k", "1")
            for code, values in actuals.items()
            for month, value in values.items()
        ],
        forecasts=[],
        sources=sources,
    )
    needs = [
        (code, "주름", "2023~2026", 27.0 if code == "JPN" else 9.0, "index", "20")
        for code in sorted(ISO2_TO_ISO3.values())
    ]
    return TestClient(create_app(exports, IndicatorRows(needs=needs, sources=sources)))


def yearly(before: float, now: float) -> dict[str, float]:
    return {month: now if month >= "2026" else before for month in MONTHS}


def get(client: TestClient, *countries: str) -> dict:
    response = client.get(URL, params={"countries": countries})
    assert response.status_code == 200, response.text
    return response.json()


def test_default_is_14_market_countries() -> None:
    client = make_client({code: yearly(100, 150) for code in MARKET_COUNTRIES})
    body = client.get(URL).json()
    assert {item["country"] for item in body["exports"]["countries"]} == MARKET_COUNTRIES
    total = body["exports"]["total"]
    assert set(total["countries"]) == MARKET_COUNTRIES
    assert total["recent_12m_total"] == (100 + 150 * 11) * 14
    assert (body["exports"]["unit"], body["exports"]["excluded_product_types"]) == (
        "usd_k",
        ["cleanser"],
    )
    assert body["exports"]["sources"][0]["attribution"] == "출처: 관세청"


def test_total_growth_is_weighted_by_exports() -> None:
    # 일본 100→200(+100%), 미국 900→900(0%). 단순 평균은 50%지만 금액으로는 10%다.
    body = get(make_client({"JPN": yearly(100, 200), "USA": yearly(900, 900)}), "JP", "US")
    by_country = {item["country"]: item for item in body["exports"]["countries"]}
    assert by_country["JPN"]["recent_3m_yoy_pct"] == 100.0
    assert by_country["USA"]["recent_3m_yoy_pct"] == 0.0
    assert body["exports"]["total"]["recent_3m_yoy_pct"] == 10.0
    assert [item["month"] for item in by_country["JPN"]["months"]] == MONTHS[-6:]


def test_same_country_is_counted_once() -> None:
    body = get(make_client({"JPN": yearly(100, 150)}), "JP", "jpn", "JPN")
    assert [item["country"] for item in body["exports"]["countries"]] == ["JPN"]
    assert body["exports"]["total"]["recent_12m_total"] == 100 + 150 * 11


@pytest.mark.parametrize("code", ["CN", "UK", ""])
def test_unknown_country_is_not_dropped(code: str) -> None:
    client = make_client({"JPN": yearly(100, 150)})
    assert client.get(URL, params={"countries": ["JP", code]}).status_code == 404


def test_country_without_exports_is_not_added_as_zero() -> None:
    body = get(make_client({"JPN": yearly(100, 150)}), "JP", "KR")
    korea = next(item for item in body["exports"]["countries"] if item["country"] == "KOR")
    assert (korea["status"], korea["recent_12m_total"], korea["months"]) == (
        "unavailable",
        None,
        [],
    )
    assert body["exports"]["total"]["countries"] == ["JPN"]


def test_only_korea_is_unavailable() -> None:
    exports = get(make_client({"JPN": yearly(100, 150)}), "KR")["exports"]
    assert (exports["status"], exports["period_end"]) == ("unavailable", None)
    assert exports["total"] == {
        "countries": [],
        "recent_12m_total": None,
        "recent_3m_yoy_pct": None,
    }


def test_countries_share_the_same_last_month() -> None:
    late = yearly(100, 150)
    del late["2026-11"]
    body = get(make_client({"JPN": late, "USA": yearly(100, 150)}), "JP", "US")
    assert body["exports"]["period_end"] == "2026-10"
    assert {item["months"][-1]["month"] for item in body["exports"]["countries"]} == {"2026-10"}


def test_total_is_empty_when_a_month_is_missing() -> None:
    gap = yearly(100, 150)
    del gap["2026-10"]
    body = get(make_client({"JPN": gap, "USA": yearly(100, 150)}), "JP", "US")
    total = body["exports"]["total"]
    assert (total["recent_12m_total"], total["recent_3m_yoy_pct"]) == (None, None)
    usa = next(item for item in body["exports"]["countries"] if item["country"] == "USA")
    assert usa["recent_12m_total"] == 100 + 150 * 11


def test_zero_last_year_has_no_growth() -> None:
    total = get(make_client({"JPN": yearly(0, 150)}), "JP")["exports"]["total"]
    assert total["recent_3m_yoy_pct"] is None


def test_needs_are_compared_within_the_same_need() -> None:
    needs = get(make_client({"JPN": yearly(100, 150)}), "US", "JP")["needs"]
    average = (27 + 9 * 13) / 14
    assert needs["items"] == [
        {
            "need": "주름",
            "countries": [
                {"country": "JPN", "value": 27.0, "ratio_to_average": round(27 / average, 2)},
                {"country": "USA", "value": 9.0, "ratio_to_average": round(9 / average, 2)},
            ],
        }
    ]
    assert (needs["unit"], needs["period_start"], needs["period_end"]) == ("index", "2023", "2026")


def test_data_that_cannot_be_compared_is_left_out() -> None:
    body = get(make_client({"JPN": yearly(100, 150)}), "JP")
    assert set(body) == {"exports", "needs"}


COMPARE_SQL = """
    WITH e AS (SELECT to_date(max(period), 'YYYY-MM') AS last FROM market_indicators
               WHERE metric = 'export_value' AND model_version IS NULL),
         v AS (SELECT value, (extract(year FROM age(last, to_date(period, 'YYYY-MM'))) * 12
                      + extract(month FROM age(last, to_date(period, 'YYYY-MM'))))::int AS ago
               FROM market_indicators, e WHERE metric = 'export_value' AND model_version IS NULL)
    SELECT (sum(value) FILTER (WHERE ago < 12))::float8,
           ((sum(value) FILTER (WHERE ago < 3)
             / sum(value) FILTER (WHERE ago BETWEEN 12 AND 14) - 1) * 100)::float8
    FROM v
"""


def test_real_total_matches_direct_sql() -> None:
    if not os.environ.get(DATABASE_URL_ENV):
        pytest.skip(f"{DATABASE_URL_ENV}가 있을 때만")
    with psycopg.connect(os.environ[DATABASE_URL_ENV], connect_timeout=5) as conn:
        amount, growth = conn.execute(COMPARE_SQL).fetchone()
    client = TestClient(create_app())
    body = client.get(URL).json()
    assert body["exports"]["total"]["recent_12m_total"] == pytest.approx(amount, abs=0.01)
    assert body["exports"]["total"]["recent_3m_yoy_pct"] == pytest.approx(growth, abs=0.051)
    # 나라별 값은 국가 하나를 조회했을 때와 같아야 한다.
    for item in body["exports"]["countries"]:
        single = client.get(f"{URL}/{item['country']}").json()["exports"]
        assert item["recent_12m_total"] == single["recent_12m_total"]
        assert item["recent_3m_yoy_pct"] == single["recent_3m_yoy_pct"]


def test_overview_is_the_same_as_separate_addresses() -> None:
    client = make_client({"JPN": yearly(100, 150)})
    found = client.get("/api/market/overview").json()
    assert found["comparison"] == client.get("/api/market/indicators").json()
    assert set(found["countries"]) == set(ISO2_TO_ISO3)
    for code, country in found["countries"].items():
        assert country["indicators"] == client.get(f"/api/market/indicators/{code}").json()
        assert country["exports"] == client.get(f"/api/market/exports/{code}").json()
