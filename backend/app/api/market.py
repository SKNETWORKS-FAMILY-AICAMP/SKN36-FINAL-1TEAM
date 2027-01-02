"""시장 자료 조회. Django(web/)만 부르는 내부 API다."""

import logging
from collections.abc import Iterator
from contextlib import contextmanager
from typing import Annotated, Any

import psycopg
from fastapi import APIRouter, Depends, HTTPException, Path, status

from backend.app.api.internal import require_internal_key
from backend.app.core.database import reference_db
from backend.app.domains.market.exports import ExportSeries, read_exports
from backend.app.domains.market.indicators import (
    ExportComparison,
    SalesShare,
    read_export_comparison,
    read_sales_share,
)

logger = logging.getLogger(__name__)

router = APIRouter(
    prefix="/internal/market",
    tags=["시장 자료"],
    dependencies=[Depends(require_internal_key)],
)


@contextmanager
def _reading() -> Iterator[psycopg.Connection[Any]]:
    try:
        with reference_db() as conn:
            yield conn
    except psycopg.Error as exc:
        # 오류 글에는 접속 정보가 섞일 수 있어 종류만 남긴다.
        logger.error("시장 자료를 읽지 못했습니다: %s", type(exc).__name__)
        raise HTTPException(
            status.HTTP_503_SERVICE_UNAVAILABLE,
            {"code": "data_unavailable", "message": "시장 자료를 읽지 못했습니다."},
        ) from None


@router.get("/exports/{country_code}")
def get_exports(
    country_code: Annotated[str, Path(pattern="^[A-Z]{2}$", description="두 글자 국가 코드")],
) -> ExportSeries:
    """한국에서 그 나라로 수출한 기초화장품의 월별 실적과 1~3개월 뒤 예측(TL-07)."""
    with _reading() as conn:
        series = read_exports(conn, country_code)
    if series is None:
        raise HTTPException(
            status.HTTP_404_NOT_FOUND,
            {"code": "unknown_country", "message": "서비스 대상 국가가 아닙니다."},
        )
    return series


@router.get("/export-comparison")
def get_export_comparison() -> ExportComparison:
    """14개국의 최근 6개월 수출액, 순위, 최근 3개월 증감률."""
    with _reading() as conn:
        return read_export_comparison(conn)


@router.get("/sales-share/{country_code}")
def get_sales_share(
    country_code: Annotated[str, Path(pattern="^[A-Z]{2}$", description="두 글자 국가 코드")],
) -> SalesShare:
    """한 나라에서 수집한 TikTok Shop 상품의 제품 유형별 판매량 비중."""
    with _reading() as conn:
        share = read_sales_share(conn, country_code)
    if share is None:
        raise HTTPException(
            status.HTTP_404_NOT_FOUND,
            {"code": "unknown_country", "message": "판매 대상 국가가 아닙니다."},
        )
    return share
