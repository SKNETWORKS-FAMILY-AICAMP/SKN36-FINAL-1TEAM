"""시장 자료 조회. Django(web/)만 부르는 내부 API다."""

import logging
from typing import Annotated

import psycopg
from fastapi import APIRouter, Depends, HTTPException, Path, status

from backend.app.api.internal import require_internal_key
from backend.app.core.database import reference_db
from backend.app.domains.market.exports import ExportSeries, read_exports

logger = logging.getLogger(__name__)

router = APIRouter(
    prefix="/internal/market",
    tags=["시장 자료"],
    dependencies=[Depends(require_internal_key)],
)


@router.get("/exports/{country_code}")
def get_exports(
    country_code: Annotated[str, Path(pattern="^[A-Z]{2}$", description="두 글자 국가 코드")],
) -> ExportSeries:
    """한국에서 그 나라로 수출한 기초화장품의 월별 실적과 1~3개월 뒤 예측(TL-07)."""
    try:
        with reference_db() as conn:
            series = read_exports(conn, country_code)
    except psycopg.Error as exc:
        # 오류 글에는 접속 정보가 섞일 수 있어 종류만 남긴다.
        logger.error("수출 자료를 읽지 못했습니다: %s", type(exc).__name__)
        raise HTTPException(
            status.HTTP_503_SERVICE_UNAVAILABLE,
            {"code": "data_unavailable", "message": "수출 자료를 읽지 못했습니다."},
        ) from None
    if series is None:
        raise HTTPException(
            status.HTTP_404_NOT_FOUND,
            {"code": "unknown_country", "message": "서비스 대상 국가가 아닙니다."},
        )
    return series
