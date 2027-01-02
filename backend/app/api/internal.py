"""Django(web/)만 부르는 내부 API. 계산 결과만 돌려주고 아무것도 저장하지 않는다."""

import logging
import os
import secrets
from typing import Annotated

from fastapi import APIRouter, Depends, Header, HTTPException, status
from pydantic import BaseModel

from backend.app.ai.schemas import RunError, RunRequest, RunResponse
from backend.app.ai.workflows.graph import execute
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


@router.post("/runs")
def create_run(request: RunRequest) -> RunResponse:
    """Agent 뼈대를 실행한다. 값은 모두 모의 데이터이며 응답의 mock이 True다."""
    try:
        return execute(request)
    except Exception:
        # 질문 내용은 로그에 남기지 않는다.
        logger.exception("Agent 실행 실패 run_id=%s feature=%s", request.run_id, request.feature)
        return RunResponse(
            run_id=request.run_id,
            status="failed",
            mock=True,
            error=RunError(code="internal_error", message="AI 분석 중 문제가 생겼어요."),
        )
