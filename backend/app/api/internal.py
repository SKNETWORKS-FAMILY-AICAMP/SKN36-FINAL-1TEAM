"""Django(web/)만 부르는 내부 API. 계산 결과만 돌려주고 아무것도 저장하지 않는다.

주고받는 형식을 바꿀 때는 web/ai_gateway/views.py도 함께 바꾼다.
"""

import os
import secrets
from enum import StrEnum
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Header, HTTPException, status
from pydantic import BaseModel, Field

from backend.app.domains.projects.models import Conditions, PositiveInteger


def require_internal_key(x_internal_key: Annotated[str, Header()] = "") -> None:
    """회원 권한은 Django가 이미 확인했으므로 여기서는 Django의 요청인지만 확인한다."""
    expected = os.environ.get("INTERNAL_API_KEY", "")
    if not expected or not secrets.compare_digest(x_internal_key.encode(), expected.encode()):
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "내부 인증 키가 맞지 않습니다.")


router = APIRouter(
    prefix="/internal", tags=["내부 연산"], dependencies=[Depends(require_internal_key)]
)


class Feature(StrEnum):
    INGREDIENT = "ingredient"
    PLANNING = "planning"
    MARKETING = "marketing"


class RunRequest(BaseModel):
    run_id: UUID
    project_id: UUID
    condition_version: PositiveInteger
    feature: Feature
    message: str = Field(min_length=1, max_length=2000)
    conditions: Conditions


class RunResponse(BaseModel):
    run_id: UUID
    answer: str
    is_mock: bool


@router.post("/runs")
def create_run(request: RunRequest) -> RunResponse:
    """연결 확인용 가짜 응답. 담당자가 실제 Agent 실행으로 바꾼다."""
    return RunResponse(
        run_id=request.run_id,
        answer=f"[연결 확인용 가짜 응답] {request.feature} 요청을 받았어요.",
        is_mock=True,
    )
