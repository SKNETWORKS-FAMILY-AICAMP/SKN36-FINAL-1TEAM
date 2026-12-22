from decimal import ROUND_HALF_UP, Decimal
from typing import Literal, Self
from uuid import UUID

from pydantic import BaseModel, ConfigDict, model_validator

from backend.app.domains.experiments.records import (
    ExperimentRecords,
    ExperimentRef,
    ExperimentSnapshot,
    SensoryEvaluation,
)


class ExperimentSnapshotNotFound(LookupError):
    pass


class ExperimentSelection(BaseModel):
    model_config = ConfigDict(extra="forbid")

    a: ExperimentRef
    b: ExperimentRef

    @model_validator(mode="after")
    def check_distinct_snapshots(self) -> Self:
        if self.a == self.b:
            raise ValueError("서로 다른 실험 스냅샷을 선택해주세요.")
        return self


class ExperimentComparison(BaseModel):
    a: ExperimentSnapshot
    b: ExperimentSnapshot
    only_a: list[str]
    only_b: list[str]
    a_rate_pct: float | None
    b_rate_pct: float | None
    difference_pp: float | None
    status: Literal["complete", "needs_evaluation"]


def list_project_snapshots(
    records: ExperimentRecords, project_id: UUID, condition_version: int
) -> list[ExperimentSnapshot]:
    return [
        item
        for item in records.list_snapshots(project_id, condition_version)
        if item.project_id == project_id and item.condition_version == condition_version
    ]


def rate(evaluation: SensoryEvaluation | None) -> Decimal | None:
    if evaluation is None:
        return None
    return Decimal(evaluation.positive_responses) * 100 / evaluation.participants


def display_number(value: Decimal | None) -> float | None:
    if value is None:
        return None
    return float(value.quantize(Decimal("0.1"), rounding=ROUND_HALF_UP) or 0)


def compare_experiments(
    records: ExperimentRecords,
    project_id: UUID,
    condition_version: int,
    selection: ExperimentSelection,
) -> ExperimentComparison:
    snapshots = {
        (item.experiment_id, item.version): item
        for item in list_project_snapshots(records, project_id, condition_version)
    }
    a = snapshots.get((selection.a.experiment_id, selection.a.version))
    b = snapshots.get((selection.b.experiment_id, selection.b.version))
    if a is None or b is None:
        raise ExperimentSnapshotNotFound(
            "현재 프로젝트와 조건 버전에서 선택한 실험을 찾을 수 없습니다."
        )

    a_rate = rate(a.evaluation)
    b_rate = rate(b.evaluation)
    difference = b_rate - a_rate if a_rate is not None and b_rate is not None else None
    return ExperimentComparison(
        a=a,
        b=b,
        only_a=sorted(set(a.ingredients) - set(b.ingredients)),
        only_b=sorted(set(b.ingredients) - set(a.ingredients)),
        a_rate_pct=display_number(a_rate),
        b_rate_pct=display_number(b_rate),
        difference_pp=display_number(difference),
        status="complete" if difference is not None else "needs_evaluation",
    )
