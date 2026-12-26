from datetime import UTC, datetime
from uuid import UUID, uuid4

from backend.app.ai.workflows.lab_chat import LabTurn
from backend.app.core.database import Database
from backend.app.domains.experiments.experiment_c import (
    AppliedExperimentC,
    ApplyExperimentC,
    LabWorkbench,
)
from backend.app.domains.experiments.workbench import list_ingredients
from backend.app.domains.projects.service import current_project, require_current_version


class ExperimentCNotFound(LookupError):
    pass


def apply_experiment_c(
    database: Database, project_id: UUID, confirmation: ApplyExperimentC
) -> tuple[AppliedExperimentC, bool]:
    project_key = str(project_id)
    proposal_key = str(confirmation.proposal_execution_id)
    with database.transaction(write=True) as connection:
        project = current_project(connection, project_id)
        require_current_version(project, confirmation.condition_version)
        row = connection.execute(
            """
            SELECT response FROM lab_turns
            WHERE project_id = ? AND json_extract(response, '$.execution_id') = ?
            """,
            (project_key, proposal_key),
        ).fetchone()
        if row is None:
            raise ExperimentCNotFound("이 프로젝트에서 실험 C 초안을 찾을 수 없습니다.")
        proposal = LabTurn.model_validate_json(row["response"])
        if proposal.experiment_c_draft is None or proposal.comparison is None:
            raise ExperimentCNotFound("이 대화에는 적용할 실험 C 초안이 없습니다.")
        require_current_version(project, proposal.condition_version)

        saved = connection.execute(
            "SELECT record FROM applied_experiments_c "
            "WHERE project_id = ? AND proposal_execution_id = ?",
            (project_key, proposal_key),
        ).fetchone()
        if saved is not None:
            return AppliedExperimentC.model_validate_json(saved["record"]), False

        experiment = AppliedExperimentC(
            experiment_c_id=uuid4(),
            project_id=project_id,
            condition_version=project.condition_version,
            proposal_execution_id=proposal.execution_id,
            applied_at=datetime.now(UTC),
            draft=proposal.experiment_c_draft,
            comparison=proposal.comparison,
        )
        connection.execute(
            """
            INSERT INTO applied_experiments_c
                (experiment_c_id, project_id, condition_version, proposal_execution_id, record)
            VALUES (?, ?, ?, ?, ?)
            """,
            (
                str(experiment.experiment_c_id),
                project_key,
                experiment.condition_version,
                proposal_key,
                experiment.model_dump_json(),
            ),
        )
        return experiment, True


def get_saved_experiment_c(
    database: Database, project_id: UUID, experiment_c_id: UUID
) -> AppliedExperimentC:
    with database.transaction() as connection:
        row = connection.execute(
            "SELECT record FROM applied_experiments_c WHERE project_id = ? AND experiment_c_id = ?",
            (str(project_id), str(experiment_c_id)),
        ).fetchone()
        if row is None:
            raise ExperimentCNotFound("저장된 실험 C를 찾을 수 없습니다.")
        return AppliedExperimentC.model_validate_json(row["record"])


def get_workbench(database: Database, project_id: UUID) -> LabWorkbench:
    with database.transaction() as connection:
        project = current_project(connection, project_id)
        row = connection.execute(
            """
            SELECT record FROM applied_experiments_c
            WHERE project_id = ? AND condition_version = ?
            ORDER BY application_id DESC LIMIT 1
            """,
            (str(project_id), project.condition_version),
        ).fetchone()
        return LabWorkbench(
            project_id=project_id,
            condition_version=project.condition_version,
            ingredients=list_ingredients(connection, project_id),
            active_experiment_c=AppliedExperimentC.model_validate_json(row["record"])
            if row
            else None,
        )
