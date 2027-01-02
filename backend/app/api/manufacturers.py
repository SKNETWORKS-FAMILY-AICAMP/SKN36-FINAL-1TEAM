"""제조사 후보 조회(TL-09). Django(web/)만 부르는 내부 API다."""

import logging
from typing import Annotated

import psycopg
from fastapi import APIRouter, Depends, HTTPException, Query, status

from backend.app.api.internal import require_internal_key
from backend.app.core.database import reference_db
from backend.app.domains.manufacturers.candidates import ManufacturerSearch, find_manufacturers
from backend.app.domains.manufacturers.matching import ProductType

logger = logging.getLogger(__name__)

router = APIRouter(
    prefix="/internal/manufacturers",
    tags=["제조사"],
    dependencies=[Depends(require_internal_key)],
)


@router.get("")
def get_manufacturers(
    product_type: ProductType,
    quantity: Annotated[int | None, Query(ge=1, description="희망 수량(개)")] = None,
) -> ManufacturerSearch:
    """제조사 후보 전체를 추천 순서로 준다."""
    try:
        with reference_db() as conn:
            return find_manufacturers(conn, product_type, quantity)
    except psycopg.Error as exc:
        # 오류 글에는 접속 정보가 섞일 수 있어 종류만 남긴다.
        logger.error("제조사 자료를 읽지 못했습니다: %s", type(exc).__name__)
        raise HTTPException(
            status.HTTP_503_SERVICE_UNAVAILABLE,
            {"code": "data_unavailable", "message": "제조사 자료를 읽지 못했습니다."},
        ) from None
