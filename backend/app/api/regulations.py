"""규제 판정 조회(TL-04). Django(web/)만 부르는 내부 API다."""

import logging
from typing import Annotated

import psycopg
from fastapi import APIRouter, Depends, HTTPException, Query, status
from pydantic import StringConstraints

from backend.app.api.internal import require_internal_key
from backend.app.core.database import reference_db
from backend.app.domains.regulations.check import RegulationReport, check_regulations

logger = logging.getLogger(__name__)

router = APIRouter(
    prefix="/internal/regulations",
    tags=["규제"],
    dependencies=[Depends(require_internal_key)],
)

IngredientId = Annotated[str, StringConstraints(pattern=r"^FC-ING-\d{6}$")]


@router.get("")
def get_regulations(
    country: Annotated[str, Query(pattern="^[A-Z]{2}$", description="판매 국가")],
    ingredient_id: Annotated[list[IngredientId], Query(min_length=1, max_length=100)],
) -> RegulationReport:
    """성분마다 판정 하나를 준다. "확인 필요"도 실패가 아니라 200이다."""
    try:
        with reference_db() as conn:
            return check_regulations(conn, country, ingredient_id)
    except psycopg.Error as exc:
        # 오류 글에는 접속 정보가 섞일 수 있어 종류만 남긴다.
        logger.error("규제 자료를 읽지 못했습니다: %s", type(exc).__name__)
        raise HTTPException(
            status.HTTP_503_SERVICE_UNAVAILABLE,
            {"code": "data_unavailable", "message": "규제 자료를 읽지 못했습니다."},
        ) from None
