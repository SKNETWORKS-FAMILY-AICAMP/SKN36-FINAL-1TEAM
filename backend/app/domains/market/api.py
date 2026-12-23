"""수출 실적·예측(TL-07) 조회 API. 랩실 서버와 따로 실행한다."""

from typing import Annotated

from fastapi import APIRouter, FastAPI, HTTPException, Path, Query, Request

from backend.app.domains.ingredients.source import database_url_from_env
from backend.app.domains.market.exports import (
    ExportSeries,
    build_exports,
    find_exports,
    in_period,
)
from backend.app.domains.market.source import ExportRows, read_export_rows

router = APIRouter(prefix="/api/market", tags=["수출 실적·예측 (TL-07)"])

CountryCode = Annotated[
    str, Path(pattern=r"^[A-Za-z]{2,3}$", description="국가 코드 2글자(JP) 또는 3글자(JPN)")
]
MONTH_PATTERN = r"^[0-9]{4}-(0[1-9]|1[0-2])$"
StartMonth = Annotated[
    str | None,
    Query(pattern=MONTH_PATTERN, description="시작 월(YYYY-MM, 포함). 없으면 처음부터"),
]
EndMonth = Annotated[
    str | None, Query(pattern=MONTH_PATTERN, description="끝 월(YYYY-MM, 포함). 없으면 끝까지")
]


@router.get("/exports/{country}", response_model=ExportSeries)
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


def create_app(rows: ExportRows | None = None) -> FastAPI:
    """rows를 주지 않으면 FITCH_DATABASE_URL의 DB에서 읽는다(테스트는 합성 자료를 넣는다)."""
    if rows is None:
        rows = read_export_rows(database_url_from_env())
    app = FastAPI(title="FIT:CH 수출 실적·예측 조회 API (TL-07)")
    app.state.exports = build_exports(rows)
    app.include_router(router)
    return app
