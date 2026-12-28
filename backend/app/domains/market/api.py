"""시장 지표(TL-06)와 수출 실적·예측(TL-07) 조회 API. 공통 앱에 붙어 있고 따로 켤 수도 있다."""

from typing import Annotated

from fastapi import APIRouter, FastAPI, HTTPException, Path, Query, Request
from pydantic import BaseModel

from backend.app.core.reference_db import database_url_from_env, read_only_connection
from backend.app.domains.ingredients.catalog import PRODUCT_TYPE_ERROR, product_type_code
from backend.app.domains.market.comparison import MarketComparison, compare_countries
from backend.app.domains.market.exports import (
    ISO2_TO_ISO3,
    ExportSeries,
    build_exports,
    find_exports,
    in_period,
    to_iso3,
)
from backend.app.domains.market.indicators import (
    MARKET_COUNTRIES,
    MarketIndicators,
    build_indicators,
    for_product,
)
from backend.app.domains.market.source import ExportRows, IndicatorRows, read_market_rows

router = APIRouter(prefix="/api/market")

CountryCode = Annotated[
    str, Path(pattern=r"^[A-Za-z]{2,3}$", description="국가 코드 2글자(JP) 또는 3글자(JPN)")
]
ProductTypeName = Annotated[
    str | None, Query(description="세럼·토너·크림·클렌저 또는 serum·toner·cream·cleanser")
]

CountryCodes = Annotated[
    list[str] | None,
    Query(description="비교할 국가 코드. 여러 번 쓸 수 있고, 생략하면 시장 분석 14개국"),
]

MONTH_PATTERN = r"^[0-9]{4}-(0[1-9]|1[0-2])$"
StartMonth = Annotated[
    str | None,
    Query(pattern=MONTH_PATTERN, description="시작 월(YYYY-MM, 포함). 없으면 처음부터"),
]
EndMonth = Annotated[
    str | None, Query(pattern=MONTH_PATTERN, description="끝 월(YYYY-MM, 포함). 없으면 끝까지")
]


class CountryOverview(BaseModel):
    indicators: MarketIndicators
    exports: ExportSeries


class MarketOverview(BaseModel):
    """시장 화면이 쓰는 자료 전체. 값은 아래 주소들이 따로 주는 것과 같다."""

    comparison: MarketComparison
    # 2글자 국가 코드(JP)별 자료
    countries: dict[str, CountryOverview]


@router.get("/overview", response_model=MarketOverview, tags=["시장 화면 묶음 (TL-06·TL-07)"])
def overview(request: Request) -> MarketOverview:
    """나라마다 두 주소를 따로 부르지 않게 한 번에 준다."""
    found, series = request.app.state.indicators, request.app.state.exports
    return MarketOverview(
        comparison=compare(request),
        countries={
            code: CountryOverview(indicators=found[iso3], exports=series[iso3])
            for code, iso3 in ISO2_TO_ISO3.items()
            if iso3 in found
        },
    )


@router.get("/exports/{country}", response_model=ExportSeries, tags=["수출 실적·예측 (TL-07)"])
def exports(
    country: CountryCode,
    request: Request,
    start_month: StartMonth = None,
    end_month: EndMonth = None,
) -> ExportSeries:
    if start_month and end_month and start_month > end_month:
        raise HTTPException(status_code=422, detail="시작 월은 끝 월보다 늦을 수 없습니다.")
    series = find_exports(request.app.state.exports, country)
    if series is None:
        raise HTTPException(status_code=404, detail="서비스 대상 국가가 아닙니다.")
    return in_period(series, start_month, end_month)


@router.get("/indicators", response_model=MarketComparison, tags=["시장 지표 (TL-06)"])
def compare(request: Request, countries: CountryCodes = None) -> MarketComparison:
    found = request.app.state.indicators
    # JP와 JPN을 함께 보내도 합계에 한 번만 들어가게 한다.
    codes = sorted({to_iso3(code) for code in countries} if countries else MARKET_COUNTRIES)
    if any(code not in found for code in codes):
        raise HTTPException(status_code=404, detail="서비스 대상이 아닌 국가가 있습니다.")
    return compare_countries([found[code] for code in codes])


@router.get("/indicators/{country}", response_model=MarketIndicators, tags=["시장 지표 (TL-06)"])
def indicators(
    country: CountryCode, request: Request, product_type: ProductTypeName = None
) -> MarketIndicators:
    found = request.app.state.indicators.get(to_iso3(country))
    if found is None:
        raise HTTPException(status_code=404, detail="서비스 대상 국가가 아닙니다.")
    if product_type is None:
        return found
    product = product_type_code(product_type)
    if product is None:
        raise HTTPException(status_code=422, detail=PRODUCT_TYPE_ERROR)
    return for_product(found, product)


def attach_data(app: FastAPI, rows: ExportRows, indicator_rows: IndicatorRows | None) -> None:
    app.state.exports = build_exports(rows)
    app.state.indicators = build_indicators(rows, indicator_rows) if indicator_rows else {}


def create_app(
    rows: ExportRows | None = None, indicator_rows: IndicatorRows | None = None
) -> FastAPI:
    """rows를 주지 않으면 FITCH_DATABASE_URL의 DB에서 읽는다.

    테스트는 합성 자료를 넣는다. rows만 넣으면 TL-07만 확인할 수 있다.
    """
    if rows is None:
        with read_only_connection(database_url_from_env()) as conn:
            rows, indicator_rows = read_market_rows(conn)
    app = FastAPI(title="FIT:CH 시장 조회 API (TL-06·TL-07)")
    attach_data(app, rows, indicator_rows)
    app.include_router(router)
    return app
