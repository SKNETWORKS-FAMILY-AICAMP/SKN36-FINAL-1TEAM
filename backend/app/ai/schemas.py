"""Agent 실행 요청·응답 형식. docs/api/agent-run-v1.md 초안을 따른다(팀 합의 전)."""

from enum import StrEnum
from typing import Any, Literal
from uuid import UUID

from pydantic import BaseModel, Field


class Feature(StrEnum):
    INGREDIENT = "ingredient"
    PLANNING = "planning"
    MARKETING = "marketing"


class Action(StrEnum):
    ADD = "add"
    REMOVE = "remove"
    REVIEW = "review"


class AnswerStatus(StrEnum):
    ANSWERED = "answered"
    NEEDS_CLARIFICATION = "needs_clarification"
    INSUFFICIENT_EVIDENCE = "insufficient_evidence"
    OUT_OF_SCOPE = "out_of_scope"
    # 모델 답이 검사에 걸려 보여 주지 않은 경우. Django 선택값 추가는 합의 전이다.
    HELD = "held"


class Project(BaseModel):
    """값이 없으면 None이다. 추정해서 채우지 않는다."""

    condition_version: int | None = None
    market_country: str | None = None
    product_type: str | None = None
    skin_concerns: list[str] | None = None
    target_effects: list[str] | None = None
    quantity: int | None = None
    budget_10k_krw: int | None = None
    volume_ml: int | None = None
    launch_date: str | None = None


class BenchItem(BaseModel):
    ingredient_id: str
    conc_pct: float | None = Field(default=None, ge=0, le=100)


class Bench(BaseModel):
    ph: float | None = Field(default=None, ge=0, le=14)
    items: list[BenchItem] = []


class Message(BaseModel):
    role: Literal["user", "assistant"]
    content: str


class RunRequest(BaseModel):
    run_id: UUID
    feature: Feature
    # 버튼이면 값이 있고, 직접 입력한 질문이면 None이다.
    action: Action | None = None
    message: str = Field(min_length=1, max_length=2000)
    project: Project | None = None
    bench: Bench | None = None
    history: list[Message] = []
    previous_fact_ids: list[str] = []


class Regulation(BaseModel):
    # TL-04·05의 값 형식(#172)이 정해지기 전의 임시 값이다.
    decision: Literal["가능", "확인 필요", "금지"]
    reasons: list[str] = []


class ProposedChange(BaseModel):
    op: Literal["add", "remove"]
    ingredient_id: str
    reason: str
    requires_approval: bool = True
    regulation: Regulation | None = None


class RunResult(BaseModel):
    answer_status: AnswerStatus
    answer: str
    # 칸 구성이 정해지지 않아 형식을 아직 고정하지 않는다.
    sources: list[dict[str, Any]] = []
    used_fact_ids: list[str] = []
    proposed_changes: list[ProposedChange] = []
    warnings: list[str] = []


class TraceStep(BaseModel):
    actor: str
    status: Literal["success", "failed"] = "success"
    latency_ms: int


class RunError(BaseModel):
    code: str
    message: str


class RunResponse(BaseModel):
    run_id: UUID
    status: Literal["success", "failed"]
    # 뼈대 단계라 모든 값이 모의 데이터다. 실제 조회·모델을 연결하면 False가 된다.
    mock: bool
    result: RunResult | None = None
    trace: list[TraceStep] = []
    usage: dict[str, Any] | None = None
    error: RunError | None = None
