"""Django(web/)만 부르는 내부 API. 계산 결과만 돌려주고 아무것도 저장하지 않는다.

주고받는 형식을 바꿀 때는 web/ai_gateway/views.py도 함께 바꾼다.
"""

import os
import secrets
from enum import StrEnum
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Header, HTTPException, Request, status
from pydantic import BaseModel, Field

from backend.app.ai.agents.ingredient_design import (
    BenchIngredient,
    Proposal,
    recommend_ingredients,
)
from backend.app.ai.agents.regulation import RegulationCheck
from backend.app.ai.sllm_contract import Fact
from backend.app.ai.tools.lab_tools import LabScope
from backend.app.domains.ingredients.catalog import question_effects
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


class WorkbenchItem(BaseModel):
    ingredient_id: str
    name: str = ""  # Django는 번호만 저장하므로 보통 비어 있다
    concentration_percent: float | None = None


class RunRequest(BaseModel):
    run_id: UUID
    project_id: UUID
    condition_version: PositiveInteger
    feature: Feature
    message: str = Field(min_length=1, max_length=2000)
    conditions: Conditions
    workbench: list[WorkbenchItem] = []


class RunResponse(BaseModel):
    run_id: UUID
    answer: str
    is_mock: bool
    # 아래는 Agent가 답한 요청에만 채운다 (docs/api/django-internal-runs.md)
    status: str | None = None
    agent: str | None = None
    proposal: Proposal | None = None
    regulation: list[RegulationCheck] = []
    facts: list[Fact] = []


def wants_recommendation(request: RunRequest) -> bool:
    return request.feature == Feature.INGREDIENT and bool(
        "추천" in request.message or question_effects(request.message)
    )


@router.post("/runs")
def create_run(request: RunRequest, http: Request) -> RunResponse:
    """성분 추천 요청은 ② 성분 설계가 답하고, 나머지는 아직 연결 확인용 가짜 응답이다."""
    if wants_recommendation(request):
        conditions = request.conditions
        result = recommend_ingredients(
            LabScope(
                project_id=request.project_id,
                condition_version=request.condition_version,
                market_country=conditions.market_country,
                product_type=conditions.product_type,
            ),
            request.message,
            [BenchIngredient(**item.model_dump()) for item in request.workbench],
            http.app.state.lab_tools,
        )
        return RunResponse(
            run_id=request.run_id,
            agent="ingredient",
            **result.model_dump(exclude={"tool_modes"}),
        )
    return RunResponse(
        run_id=request.run_id,
        answer=f"[연결 확인용 가짜 응답] {request.feature} 요청을 받았어요.",
        is_mock=True,
    )
