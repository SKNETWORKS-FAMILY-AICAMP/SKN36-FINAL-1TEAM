"""국가별 월별 수출 실적과 1~3개월 뒤 예측(TL-07)을 읽는다.

화면 API와 Agent가 함께 쓴다. 금액은 모두 달러 정수다.
예측 규칙: docs/architecture/integrated-erd/23-export-forecast-contract.md
"""

import logging
from datetime import date, datetime
from typing import Any, Literal

import psycopg
from pydantic import BaseModel

logger = logging.getLogger(__name__)

HS_CODE = "3304991000"
# 공식 모델. 바꿀 때는 23번 계약 문서도 함께 고친다.
MODEL_VERSION = "moving_average_3"

COUNTRY_SQL = "SELECT name_ko, is_sales_market FROM country WHERE country_code = %(country_code)s"
ACTUAL_SQL = """
SELECT t.trade_month, t.export_usd, s.source_code, s.name, s.provider, s.reference_url
FROM trade_monthly t
JOIN source_file f USING (source_file_id)
JOIN data_source s USING (data_source_id)
WHERE t.reporter_country_code = 'KR' AND t.partner_country_code = %(country_code)s
  AND t.hs_code = %(hs_code)s
ORDER BY t.trade_month
"""
# web/refdata/sql/queries/latest_export_forecast.sql과 같아야 한다. 이 서버 이미지에는 web/이 없다.
FORECAST_SQL = """
WITH latest AS (
  SELECT m.forecast_run_id
  FROM market_indicators m
  JOIN pipeline_run r ON r.pipeline_run_id = m.forecast_run_id
  LEFT JOIN country c ON c.country_code = m.country_code AND c.is_sales_market
  WHERE r.dataset_code = 'export_forecast' AND r.stage = 'load' AND r.status = 'success'
  GROUP BY m.forecast_run_id
  HAVING bool_and(m.model_version = %(model_version)s AND m.hs_code = %(hs_code)s)
    -- 판매 대상 국가마다 1~3개월이 모두 있다(같은 국가·개월은 UNIQUE가 막는다)
    AND count(*) = 3 * (SELECT count(*) FROM country WHERE is_sales_market)
    AND count(*) = count(c.country_code)
    AND count(DISTINCT (m.base_period, m.created_at, m.input_load_run_id, m.input_sha256)) = 1
  ORDER BY max(m.base_period) DESC, max(m.created_at) DESC, m.forecast_run_id DESC
  LIMIT 1
)
SELECT m.forecast_run_id, m.country_code, m.period, m.base_period, m.horizon, m.value,
       m.lower_value, m.upper_value, m.unit, m.model_version, m.created_at,
       m.input_load_run_id, m.input_sha256
FROM market_indicators m
JOIN latest USING (forecast_run_id)
WHERE %(country_code)s::text IS NULL OR m.country_code = %(country_code)s::text
ORDER BY m.country_code, m.horizon;
"""


class Source(BaseModel):
    source_code: str
    name: str
    provider: str
    reference_url: str | None


class ActualMonth(BaseModel):
    month: str  # YYYY-MM
    export_usd: int


class Actuals(BaseModel):
    status: Literal["available", "unavailable"]
    rows: list[ActualMonth]
    sources: list[Source]


class ForecastMonth(BaseModel):
    month: str
    horizon: int  # 기준월에서 몇 개월 뒤인지
    export_usd: int
    # 미래 포함률을 검증하기 전까지 비어 있다.
    lower_usd: int | None
    upper_usd: int | None


class Forecast(BaseModel):
    status: Literal["available", "unavailable"]
    # not_sales_market: 예측 대상 국가가 아님, not_saved: 쓸 수 있는 예측 묶음이 없음,
    # outdated: 예측의 기준월이 마지막 실적 월과 다름
    reason: Literal["not_sales_market", "not_saved", "outdated"] | None = None
    forecast_run_id: int | None = None
    model_version: str | None = None
    base_period: str | None = None
    created_at: datetime | None = None
    rows: list[ForecastMonth] = []


class ExportSeries(BaseModel):
    country_code: str
    country_name: str
    hs_code: str
    unit: Literal["USD"] = "USD"
    actual: Actuals
    forecast: Forecast


def read_exports(conn: psycopg.Connection[Any], country_code: str) -> ExportSeries | None:
    """`country` 표에 없는 국가면 None이다. 없는 값을 0이나 예전 예측으로 채우지 않는다."""
    params = {"country_code": country_code, "hs_code": HS_CODE, "model_version": MODEL_VERSION}
    country = conn.execute(COUNTRY_SQL, params).fetchone()
    if country is None:
        return None
    actuals = conn.execute(ACTUAL_SQL, params).fetchall()
    forecasts = conn.execute(FORECAST_SQL, params).fetchall() if country["is_sales_market"] else []
    return ExportSeries(
        country_code=country_code,
        country_name=country["name_ko"],
        hs_code=HS_CODE,
        actual=_actuals(actuals),
        forecast=_forecast(
            forecasts,
            is_sales_market=country["is_sales_market"],
            last_actual=actuals[-1]["trade_month"] if actuals else None,
        ),
    )


def _month(day: date) -> str:
    return f"{day:%Y-%m}"


def _actuals(rows: list[dict[str, Any]]) -> Actuals:
    sources = {row["source_code"]: Source.model_validate(row) for row in rows}
    return Actuals(
        status="available" if rows else "unavailable",
        rows=[
            ActualMonth(month=_month(row["trade_month"]), export_usd=row["export_usd"])
            for row in rows
        ],
        sources=[sources[code] for code in sorted(sources)],
    )


def _forecast(
    rows: list[dict[str, Any]], *, is_sales_market: bool, last_actual: date | None
) -> Forecast:
    if not is_sales_market:
        return Forecast(status="unavailable", reason="not_sales_market")
    if not rows:
        return Forecast(status="unavailable", reason="not_saved")
    first = rows[0]
    # 새 실적이 들어온 뒤 다시 예측하기 전이면 지난 예측을 최신처럼 보이지 않는다.
    if first["base_period"] != last_actual:
        logger.warning(
            "수출 예측의 기준월(%s)이 마지막 실적 월(%s)과 달라 뺐습니다: %s",
            first["base_period"],
            last_actual,
            first["country_code"],
        )
        return Forecast(status="unavailable", reason="outdated")
    return Forecast(
        status="available",
        forecast_run_id=first["forecast_run_id"],
        model_version=first["model_version"],
        base_period=_month(first["base_period"]),
        created_at=first["created_at"],
        rows=[
            ForecastMonth(
                month=_month(row["period"]),
                horizon=row["horizon"],
                export_usd=row["value"],
                lower_usd=row["lower_value"],
                upper_usd=row["upper_value"],
            )
            for row in rows
        ],
    )
