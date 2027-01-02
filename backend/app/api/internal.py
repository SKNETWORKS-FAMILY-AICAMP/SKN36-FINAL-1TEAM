"""Django(web/)만 부르는 내부 API. 계산 결과만 돌려주고 아무것도 저장하지 않는다."""

import logging
import os
import secrets
from enum import StrEnum
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Header, HTTPException, status
from pydantic import BaseModel, Field

from backend.app.core.database import data_ready

logger = logging.getLogger(__name__)


def require_internal_key(x_internal_key: Annotated[str, Header()] = "") -> None:
    """회원 권한은 Django가 이미 확인했으므로 여기서는 Django의 요청인지만 확인한다."""
    expected = os.environ.get("INTERNAL_API_KEY", "")
    if not expected or not secrets.compare_digest(x_internal_key.encode(), expected.encode()):
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "내부 인증 키가 맞지 않습니다.")


router = APIRouter(
    prefix="/internal", tags=["내부 연산"], dependencies=[Depends(require_internal_key)]
)


class ServiceStatus(BaseModel):
    status: str
    # 참조 DB에 접속되고 자료가 들어 있는지. AI 기능의 준비 여부는 아니다.
    data_ready: bool


@router.get("/status")
def read_status() -> ServiceStatus:
    return ServiceStatus(status="ok", data_ready=data_ready())


class Feature(StrEnum):
    INGREDIENT = "ingredient"
    PLANNING = "planning"
    MARKETING = "marketing"


class RunRequest(BaseModel):
    """실행 요청의 공통 부분. 프로젝트 조건과 실험대 형식은 새 ERD가 정해지면 추가한다."""

    run_id: UUID
    feature: Feature
    message: str = Field(min_length=1, max_length=2000)


@router.post("/runs", status_code=status.HTTP_503_SERVICE_UNAVAILABLE)
def create_run(request: RunRequest) -> None:
    """Agent를 연결하기 전에는 답을 지어내지 않고 준비 중이라고 알린다."""
    logger.warning("준비되지 않은 실행 요청 run_id=%s feature=%s", request.run_id, request.feature)
    raise HTTPException(
        status.HTTP_503_SERVICE_UNAVAILABLE,
        {"code": "not_ready", "message": "AI 분석 기능은 아직 준비 중입니다."},
    )
