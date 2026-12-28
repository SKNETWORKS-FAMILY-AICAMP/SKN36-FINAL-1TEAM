from datetime import datetime
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict

from backend.app.domains.experiments.comparison import ExperimentComparison
from backend.app.domains.experiments.records import ExperimentRef
from backend.app.domains.experiments.workbench import WorkbenchIngredient
from backend.app.domains.projects.models import PositiveInteger


class ExperimentCDraft(BaseModel):
    name: str = "실험 C"
    base: ExperimentRef
    ingredients: tuple[str, ...]
    reason: str
    data_mode: Literal["sample", "recorded"]


class ApplyExperimentC(BaseModel):
    model_config = ConfigDict(extra="forbid")

    proposal_execution_id: UUID
    condition_version: PositiveInteger


class AppliedExperimentC(BaseModel):
    experiment_c_id: UUID
    project_id: UUID
    condition_version: PositiveInteger
    proposal_execution_id: UUID
    applied_at: datetime
    draft: ExperimentCDraft
    comparison: ExperimentComparison


class LabWorkbench(BaseModel):
    project_id: UUID
    condition_version: PositiveInteger
    ingredients: list[WorkbenchIngredient]
    active_experiment_c: AppliedExperimentC | None


def suggest_experiment_c(comparison: ExperimentComparison | None) -> ExperimentCDraft | None:
    if comparison is None or not comparison.difference_pp:
        return None

    base = comparison.b if comparison.difference_pp > 0 else comparison.a
    mode = "sample" if "sample" in (comparison.a.data_mode, comparison.b.data_mode) else "recorded"
    reason = (
        f"{base.name}의 팀 사용감 긍정 응답률이 {abs(comparison.difference_pp):.1f}%p 높았어요. "
        "후속 검토의 출발점으로 해당 성분 목록을 사용해요."
    )
    return ExperimentCDraft(
        base=ExperimentRef(experiment_id=base.experiment_id, version=base.version),
        ingredients=base.ingredients,
        reason=reason,
        data_mode=mode,
    )
