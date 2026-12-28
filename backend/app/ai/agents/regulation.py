"""③ 규제 대응: TL-04의 판정을 받아 다음 행동을 고른다.

판정은 만들지 않는다. TL-04 주소가 없으면 목업이며 모두 '확인 필요'가 된다.
"""

from collections.abc import Sequence
from datetime import date
from typing import Literal

from pydantic import BaseModel

from backend.app.ai.agents.lab import RegulatoryDecision
from backend.app.ai.sllm_contract import Concentration, Fact, IngredientReference
from backend.app.ai.tools.lab_tools import EvidenceQuery, LabScope, LabTools, ToolMode

# pass: 제안 가능, ask_concentration: 농도 되묻기, reject: 제외, hold: 판정 보류
NextStep = Literal["pass", "ask_concentration", "reject", "hold"]


class RegulationTarget(IngredientReference):
    concentration_percent: float | None = None


class RegulationCheck(BaseModel):
    ingredient_id: str
    name: str
    decision: RegulatoryDecision
    next_step: NextStep
    note: str
    reasons: list[str]
    source_ids: list[str]
    as_of_date: date | None = None


class RegulationReview(BaseModel):
    checks: list[RegulationCheck]
    facts: list[Fact]
    tool_modes: dict[str, ToolMode]


def next_step(decision: RegulatoryDecision, concentration: float | None) -> tuple[NextStep, str]:
    match decision:
        case "allowed":
            return "pass", "허용"
        case "restricted" if concentration is None:
            return "ask_concentration", "제한 성분이라 농도 확인 필요"
        case "restricted":
            return "pass", "제한 조건 확인 필요"
        case "prohibited":
            return "reject", "사용 금지"
        case "not_listed":
            # 목록에 없다는 것은 허용 근거가 아니다.
            return "pass", "규제 목록에 없음(허용을 뜻하지 않음)"
        case _:
            return "hold", "확인 필요(판정 보류)"


def review_regulation(
    scope: LabScope, question: str, targets: Sequence[RegulationTarget], tools: LabTools
) -> RegulationReview:
    """성분마다 따로 판정을 받는다. TL-04는 한 번에 판정 하나를 돌려준다."""
    checks: list[RegulationCheck] = []
    facts: dict[str, Fact] = {}
    modes: dict[str, ToolMode] = {}
    for target in targets:
        concentrations = []
        if target.concentration_percent is not None:
            concentrations.append(
                Concentration(
                    ingredient_id=target.ingredient_id,
                    value=target.concentration_percent,
                    unit="%",
                )
            )
        evidence = tools.evidence(
            "regulation",
            EvidenceQuery(
                **scope.model_dump(),
                question=question,
                ingredient_ids=[target.ingredient_id],
                concentrations=concentrations,
            ),
        )
        modes.update(evidence.tool_modes)
        facts.update({fact.fact_id: fact for fact in evidence.facts})
        step, note = next_step(evidence.regulatory_status, target.concentration_percent)
        checks.append(
            RegulationCheck(
                ingredient_id=target.ingredient_id,
                name=target.name,
                decision=evidence.regulatory_status,
                next_step=step,
                note=note,
                reasons=[fact.value for fact in evidence.facts],
                source_ids=list(
                    dict.fromkeys(source for fact in evidence.facts for source in fact.source_ids)
                ),
                as_of_date=evidence.as_of_date,
            )
        )
    return RegulationReview(checks=checks, facts=list(facts.values()), tool_modes=modes)
