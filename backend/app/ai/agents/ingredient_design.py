"""② 성분 설계의 자동 추천: 후보 찾기(TL-02) → 규제 점검(③) → 제안.

제안만 돌려주고 실험대는 바꾸지 않는다. 대체안과 재판정은 아직 없다.
"""

from collections.abc import Sequence
from typing import Literal

from pydantic import BaseModel

from backend.app.ai.agents.lab import SampleIngredient
from backend.app.ai.agents.regulation import RegulationCheck, RegulationTarget, review_regulation
from backend.app.ai.sllm_contract import Fact
from backend.app.ai.tools.lab_tools import LabScope, LabTools, ToolMode
from backend.app.domains.ingredients.catalog import name_key, question_effects

ASK_GOAL = "어떤 효능을 원하시나요? 예: 보습, 진정, 미백"
NO_CANDIDATE = "조건에 맞는 추가 후보를 찾지 못했어요. 목표 효능을 바꿔 볼까요?"


class BenchIngredient(BaseModel):
    ingredient_id: str
    name: str
    concentration_percent: float | None = None


class Change(BaseModel):
    op: Literal["add"] = "add"
    ingredient_id: str
    name: str
    replaces: str | None = None
    concentration_percent: float | None = None
    reason: str


class Rejected(BaseModel):
    ingredient_id: str
    name: str
    reason: str


class Proposal(BaseModel):
    changes: list[Change]
    rejected: list[Rejected]


class Recommendation(BaseModel):
    status: Literal["needs_approval", "needs_clarification", "insufficient_evidence"]
    answer: str
    is_mock: bool
    proposal: Proposal | None = None
    regulation: list[RegulationCheck] = []
    facts: list[Fact] = []
    tool_modes: dict[str, ToolMode] = {}


def exclude_workbench(
    candidates: Sequence[SampleIngredient], workbench: Sequence[BenchIngredient]
) -> list[SampleIngredient]:
    """이미 담은 성분을 뺀다. 목업과 실제 자료의 ID가 달라 이름도 비교한다."""
    ids = {item.ingredient_id for item in workbench}
    names = {name_key(item.name) for item in workbench}
    return [
        item
        for item in candidates
        if item.ingredient_id not in ids and name_key(item.name) not in names
    ]


def reason_for(candidate: SampleIngredient, effects: set[str]) -> str:
    matched = [tag for tag in candidate.tags if tag in effects]
    return f"{'·'.join(matched)} 목적 후보" if matched else "요청에 맞춰 찾은 후보"


def recommend_ingredients(
    scope: LabScope,
    message: str,
    workbench: Sequence[BenchIngredient],
    tools: LabTools,
) -> Recommendation:
    effects = question_effects(message)
    if not effects:
        return Recommendation(status="needs_clarification", answer=ASK_GOAL, is_mock=False)

    found, lookup_mode = tools.lookup(scope, message, [])
    candidates = exclude_workbench(found, workbench)
    review = review_regulation(
        scope,
        message,
        [RegulationTarget(ingredient_id=item.ingredient_id, name=item.name) for item in candidates],
        tools,
    )
    modes: dict[str, ToolMode] = {"TL-02": lookup_mode, **review.tool_modes}
    is_mock = "mock" in modes.values()

    changes: list[Change] = []
    rejected: list[Rejected] = []
    lines: list[str] = []
    questions: list[str] = []
    for candidate, check in zip(candidates, review.checks, strict=True):
        if check.next_step == "reject":
            rejected.append(
                Rejected(
                    ingredient_id=candidate.ingredient_id, name=candidate.name, reason=check.note
                )
            )
        elif check.next_step == "ask_concentration":
            questions.append(candidate.name)
        else:
            # 판정 보류 후보는 '확인 필요'를 붙여 보여 주고, 적용은 사용자가 정한다.
            reason = f"{reason_for(candidate, effects)} · {check.note}"
            if check.decision == "allowed" and check.as_of_date:
                reason += f"({check.as_of_date} 기준)"
            changes.append(
                Change(ingredient_id=candidate.ingredient_id, name=candidate.name, reason=reason)
            )
            lines.append(f"- {candidate.name}: {reason}")

    if changes:
        status = "needs_approval"
        lines.insert(0, "추가 후보를 찾았어요. 적용하기 전에 확인해 주세요.")
    elif questions:
        status = "needs_clarification"
    else:
        status = "insufficient_evidence"
        lines.append(NO_CANDIDATE)
    if questions:
        lines.append(f"{', '.join(questions)}: 제한 성분이에요. 몇 %로 넣을지 알려주세요.")
    if rejected:
        lines.append(f"제외: {', '.join(f'{item.name}({item.reason})' for item in rejected)}")
    if changes or questions:
        lines.append("기획 단계의 사전 검토예요. 출시 전에 규제를 따로 확인해 주세요.")

    answer = "\n".join(lines)
    return Recommendation(
        status=status,
        answer=f"[시연용 샘플] {answer}" if is_mock else answer,
        is_mock=is_mock,
        proposal=Proposal(changes=changes, rejected=rejected),
        regulation=review.checks,
        facts=review.facts,
        tool_modes=modes,
    )
