from typing import Annotated, Literal, Protocol, Self
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, StringConstraints, model_validator

from backend.app.domains.projects.models import PositiveInteger

ExperimentId = Annotated[
    str, StringConstraints(strip_whitespace=True, min_length=1, max_length=120)
]


class SensoryEvaluation(BaseModel):
    participants: PositiveInteger
    positive_responses: Annotated[int, Field(strict=True, ge=0)]

    @model_validator(mode="after")
    def check_response_count(self) -> Self:
        if self.positive_responses > self.participants:
            raise ValueError("긍정 응답 수는 평가 인원 이하여야 합니다.")
        return self


class ExperimentRef(BaseModel):
    model_config = ConfigDict(extra="forbid")

    experiment_id: ExperimentId
    version: PositiveInteger


class ExperimentSnapshot(ExperimentRef):
    project_id: UUID
    condition_version: PositiveInteger
    name: str
    ingredients: tuple[str, ...]
    evaluation: SensoryEvaluation | None = None
    data_mode: Literal["sample", "recorded"]


class ExperimentRecords(Protocol):
    def list_snapshots(
        self, project_id: UUID, condition_version: int
    ) -> list[ExperimentSnapshot]: ...


class SampleExperimentRecords:
    def list_snapshots(self, project_id: UUID, condition_version: int) -> list[ExperimentSnapshot]:
        return [
            ExperimentSnapshot(
                experiment_id="sample-ab-a",
                version=1,
                project_id=project_id,
                condition_version=condition_version,
                name="샘플 실험 A",
                ingredients=("판테놀", "글리세린"),
                evaluation=SensoryEvaluation(participants=12, positive_responses=9),
                data_mode="sample",
            ),
            ExperimentSnapshot(
                experiment_id="sample-ab-b",
                version=1,
                project_id=project_id,
                condition_version=condition_version,
                name="샘플 실험 B",
                ingredients=("판테놀", "베타인"),
                evaluation=SensoryEvaluation(participants=12, positive_responses=11),
                data_mode="sample",
            ),
        ]
