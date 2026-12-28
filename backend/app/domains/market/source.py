"""PostgreSQL에서 시장 지표(TL-06)와 수출 실적·예측(TL-07)에 쓰는 행을 읽는다.

실적은 data/pipelines/preprocessing/load_postgres.py, 예측은 load_forecast.py가 넣는다.
서버를 켤 때 한 번 읽으므로 DB를 다시 적재하면 서버도 다시 켠다.
"""

import logging
from dataclasses import dataclass, field
from datetime import datetime

import psycopg

logger = logging.getLogger(__name__)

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
SEARCH_SQL = """
    SELECT country_code, dimension, keyword, period, value::float8, unit, compare_group,
           source_id::text
    FROM market_indicators WHERE metric = 'search_interest'
    ORDER BY country_code, compare_group, dimension, period
"""
NEEDS_SQL = """
    SELECT country_code, dimension, period, value::float8, unit, source_id::text
    FROM market_indicators WHERE metric = 'need_interest'
    ORDER BY country_code, dimension
"""
SHARES_SQL = """
    SELECT country_code, dimension, period, value::float8, unit, compare_group, source_id::text
    FROM market_indicators WHERE metric = 'category_share'
    ORDER BY country_code, compare_group, dimension
"""
PRICES_SQL = """
    SELECT country_code, product_type, currency, price_low::float8, price_mid::float8,
           price_high::float8, product_count, shop_count, status, period, source_id::text
    FROM price_bands
    ORDER BY country_code, product_type
"""
# 리뷰 표(#165)를 넣기 전에 만든 DB나 조회 권한이 없는 계정에서도 서버가 켜지게,
# 읽을 수 있을 때만 읽는다. 표가 없으면 권한 함수가 NULL을 준다.
HAS_REVIEWS_SQL = """
    SELECT COALESCE(has_table_privilege(to_regclass('review_topics'), 'SELECT'), FALSE)
"""
REVIEWS_SQL = """
    SELECT country_code, product_type, topic, praise_count, complaint_count, text_count,
           product_count, top_product_pct::float8, status, first_date::text, last_date::text,
           source_id::text
    FROM review_topics
    ORDER BY country_code, product_type, topic
"""
SOURCES_SQL = """
    SELECT source_id::text, name, attribution FROM sources
    WHERE source_id IN (SELECT source_id FROM market_indicators
                        UNION SELECT source_id FROM price_bands)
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


@dataclass(frozen=True)
class IndicatorRows:
    # (국가 코드, 제품 유형, 검색어, 주 시작일, 지수, 단위, 비교 묶음, 출처 ID)
    search_interest: list[tuple[str, str, str, str, float, str, str, str]] = field(
        default_factory=list
    )
    # (국가 코드, 피부 고민, 기간, 지수, 단위, 출처 ID)
    needs: list[tuple[str, str, str, float, str, str]] = field(default_factory=list)
    # (국가 코드, 카테고리·제품 유형, 월, 비중 %, 단위, 비교 묶음, 출처 ID)
    shares: list[tuple[str, str, str, float, str, str, str]] = field(default_factory=list)
    # (국가 코드, 제품 유형, 통화, 아래쪽·가운데·위쪽 가격, 상품 수, 상점 수, 상태, 월, 출처 ID)
    # 자료가 부족하면 세 가격이 모두 None이다.
    prices: list[
        tuple[str, str, str, float | None, float | None, float | None, int, int, str, str, str]
    ] = field(default_factory=list)
    # (국가 코드, 제품 유형, 주제, 만족 글 수, 불만 글 수, 전체 글 수, 상품 수,
    #  글이 가장 많은 상품의 비중 %, 상태, 첫 날짜, 마지막 날짜, 출처 ID)
    reviews: list[tuple[str, str, str, int, int, int, int, float, str, str, str, str]] = field(
        default_factory=list
    )
    # (출처 ID, 이름, 출처 표시 문구)
    sources: list[tuple[str, str, str]] = field(default_factory=list)


def read_market_rows(conn: psycopg.Connection) -> tuple[ExportRows, IndicatorRows]:
    """연결은 부르는 쪽이 공용 읽기 전용 연결로 열어서 넘긴다."""
    sources = conn.execute(SOURCES_SQL).fetchall()
    has_reviews = conn.execute(HAS_REVIEWS_SQL).fetchone()[0]
    if not has_reviews:
        logger.warning("DB의 review_topics 표를 읽을 수 없어 소비자 리뷰를 주지 않습니다.")
    exports = ExportRows(
        countries=conn.execute(COUNTRIES_SQL).fetchall(),
        actuals=conn.execute(ACTUALS_SQL).fetchall(),
        forecasts=conn.execute(FORECASTS_SQL, (f"{OFFICIAL_MODEL}_h",)).fetchall(),
        sources=sources,
    )
    indicators = IndicatorRows(
        search_interest=conn.execute(SEARCH_SQL).fetchall(),
        needs=conn.execute(NEEDS_SQL).fetchall(),
        shares=conn.execute(SHARES_SQL).fetchall(),
        prices=conn.execute(PRICES_SQL).fetchall(),
        reviews=conn.execute(REVIEWS_SQL).fetchall() if has_reviews else [],
        sources=sources,
    )
    # 예측이 없는 것은 응답의 forecast_status로 알리지만, 나머지가 없으면 적재가 안 된 DB다.
    required = {
        "국가": exports.countries,
        "수출 실적": exports.actuals,
        "검색 관심도": indicators.search_interest,
        "피부 고민 관심도": indicators.needs,
        "판매 비중": indicators.shares,
        "가격대": indicators.prices,
    }
    empty = [name for name, rows in required.items() if not rows]
    if empty:
        raise RuntimeError(f"시장 자료가 비어 있습니다: {', '.join(empty)}. 적재를 확인해주세요.")
    return exports, indicators
