"""PostgreSQL에서 수출 실적·예측(TL-07)에 쓰는 행을 읽는다.

실적은 data/pipelines/preprocessing/load_postgres.py, 예측은 load_forecast.py가 넣는다.
서버를 켤 때 한 번 읽으므로 DB를 다시 적재하면 서버도 다시 켠다.
"""

from dataclasses import dataclass
from datetime import datetime

import psycopg

from backend.app.domains.ingredients.source import CONNECT_TIMEOUT_SECONDS, STATEMENT_TIMEOUT

# 공식 예측은 MA3 하나다. 실험안이 DB에 들어와도 섞이지 않게 모델을 정해 읽는다.
# 모델을 바꾸면 exports.py의 matches_actuals(예측이 지금 실적과 맞는지 확인)도 함께 고친다.
OFFICIAL_MODEL = "moving_average_3"

COUNTRIES_SQL = "SELECT country_code, name_ko FROM countries ORDER BY country_code"
ACTUALS_SQL = """
    SELECT country_code, period, value::float8, unit, source_id::text
    FROM market_indicators
    WHERE metric = 'export_value' AND model_version IS NULL
    ORDER BY country_code, period
"""
FORECASTS_SQL = """
    SELECT country_code, period, value::float8, unit, source_id::text,
           model_version, base_period, created_at,
           lower_value::float8, upper_value::float8
    FROM market_indicators
    WHERE metric = 'export_value' AND starts_with(model_version, %s)
    ORDER BY country_code, period
"""


SOURCES_SQL = """
    SELECT source_id::text, name, attribution FROM sources
    WHERE source_id IN (SELECT source_id FROM market_indicators WHERE metric = 'export_value')
"""


@dataclass(frozen=True)
class ExportRows:
    # (국가 코드, 국가 이름)
    countries: list[tuple[str, str]]
    # (국가 코드, 월, 수출액, 단위, 출처 ID)
    actuals: list[tuple[str, str, float, str, str]]
    # (국가 코드, 월, 예측 수출액, 단위, 출처 ID, 모델 버전, 기준월, 예측을 만든 시각(UTC),
    #  예측 하한, 예측 상한). 구간 없이 적재한 옛 예측은 하한·상한이 None이다.
    forecasts: list[
        tuple[str, str, float, str, str, str, str, datetime, float | None, float | None]
    ]
    # (출처 ID, 이름, 출처 표시 문구)
    sources: list[tuple[str, str, str]]


def read_export_rows(url: str) -> ExportRows:
    with psycopg.connect(url, connect_timeout=CONNECT_TIMEOUT_SECONDS) as conn:
        # 읽는 도중 다시 적재되어도 실적과 예측이 같은 시점의 자료가 되게 한다.
        conn.isolation_level = psycopg.IsolationLevel.REPEATABLE_READ
        conn.read_only = True
        conn.execute("SELECT set_config('statement_timeout', %s, true)", (STATEMENT_TIMEOUT,))
        rows = ExportRows(
            countries=conn.execute(COUNTRIES_SQL).fetchall(),
            actuals=conn.execute(ACTUALS_SQL).fetchall(),
            forecasts=conn.execute(FORECASTS_SQL, (f"{OFFICIAL_MODEL}_h",)).fetchall(),
            sources=conn.execute(SOURCES_SQL).fetchall(),
        )
    # 예측이 없는 것은 응답의 forecast_status로 알리지만, 실적까지 없으면 적재가 안 된 DB다.
    if not rows.countries or not rows.actuals:
        raise RuntimeError("국가 또는 수출 실적이 비어 있습니다. 적재를 확인해주세요.")
    return rows
