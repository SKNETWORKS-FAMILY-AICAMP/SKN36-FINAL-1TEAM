import sqlite3
from datetime import UTC, datetime
from typing import Annotated
from uuid import UUID, uuid4

from pydantic import BaseModel, ConfigDict, StringConstraints

from backend.app.ai.agents.experiment_comparison import (
    asks_about_comparison,
    asks_for_c_draft,
    explain_c_draft,
    explain_comparison,
)
from backend.app.ai.agents.lab import LabResult
from backend.app.ai.sllm_client import SllmClient
from backend.app.ai.sllm_contract import FactBundle
from backend.app.ai.tools.lab_tools import LabScope, LabTools
from backend.app.ai.workflows.ingredient_consult import run_ingredient_consultation
from backend.app.core.database import Database
from backend.app.domains.experiments.comparison import (
    ExperimentComparison,
    ExperimentSelection,
    compare_experiments,
)
from backend.app.domains.experiments.experiment_c import ExperimentCDraft, suggest_experiment_c
from backend.app.domains.experiments.notes import ExperimentNote, ExperimentNotes
from backend.app.domains.experiments.records import ExperimentRecords
from backend.app.domains.projects.models import PositiveInteger, Project
from backend.app.domains.projects.service import current_project, require_current_version

RequestId = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=120)]
Message = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=4000)]


class RequestConflict(ValueError):
    pass


class LabQuestion(BaseModel):
    model_config = ConfigDict(extra="forbid")

    request_id: RequestId
    condition_version: PositiveInteger
    message: Message
    experiment_selection: ExperimentSelection | None = None


class LabTurn(Project):
    request_id: str
    execution_id: UUID
    parent_execution_id: UUID | None
    message: str
    result: LabResult
    experiment_selection: ExperimentSelection | None = None
    comparison: ExperimentComparison | None = None
    experiment_c_draft: ExperimentCDraft | None = None
    experiment_note: ExperimentNote | None = None


class HistoryTurn(LabTurn):
    needs_review: bool


class LabHistory(BaseModel):
    project_id: UUID
    condition_version: PositiveInteger
    turns: list[HistoryTurn]


def get_replayed_turn(
    connection: sqlite3.Connection, project_key: str, question: LabQuestion
) -> LabTurn | None:
    saved = connection.execute(
        "SELECT response FROM lab_turns WHERE project_id = ? AND request_id = ?",
        (project_key, question.request_id),
    ).fetchone()
    if saved is None:
        return None
    turn = LabTurn.model_validate_json(saved["response"])
    if (
        turn.message != question.message
        or turn.condition_version != question.condition_version
        or turn.experiment_selection != question.experiment_selection
    ):
        raise RequestConflict("이미 사용된 request_id입니다.")
    return turn


def latest_turn(connection: sqlite3.Connection, project: Project) -> LabTurn | None:
    row = connection.execute(
        """
        SELECT response FROM lab_turns WHERE project_id = ? AND condition_version = ?
        ORDER BY turn_id DESC LIMIT 1
        """,
        (str(project.project_id), project.condition_version),
    ).fetchone()
    return LabTurn.model_validate_json(row["response"]) if row is not None else None


def ask_lab(
    database: Database,
    project_id: UUID,
    question: LabQuestion,
    records: ExperimentRecords,
    sllm: SllmClient,
    tools: LabTools,
    notes: ExperimentNotes,
) -> tuple[LabTurn, bool]:
    project_key = str(project_id)
    with database.transaction() as connection:
        project = current_project(connection, project_id)
        saved = get_replayed_turn(connection, project_key, question)
        if saved is not None:
            return saved, False
        require_current_version(project, question.condition_version)
        previous = latest_turn(connection, project)
        previous_facts = None
        if previous is not None:
            row = connection.execute(
                "SELECT facts FROM lab_turn_facts WHERE project_id = ? AND request_id = ?",
                (project_key, previous.request_id),
            ).fetchone()
            if row is not None:
                previous_facts = FactBundle.model_validate_json(row["facts"])

    wants_draft = asks_for_c_draft(question.message)
    comparison = None
    if question.experiment_selection is not None:
        comparison = compare_experiments(
            records, project_id, question.condition_version, question.experiment_selection
        )
    elif previous is not None and (wants_draft or asks_about_comparison(question.message)):
        comparison = previous.comparison
    draft = None
    facts = FactBundle(items=[])
    if wants_draft:
        draft = suggest_experiment_c(comparison)
        result = explain_c_draft(comparison, draft)
    elif comparison is not None:
        result = explain_comparison(comparison, question.message)
    else:
        result, facts = run_ingredient_consultation(
            LabScope(
                project_id=project_id,
                condition_version=project.condition_version,
                market_country=project.conditions.market_country,
                product_type=project.conditions.product_type,
            ),
            question.message,
            previous.result if previous else None,
            previous_facts,
            sllm,
            tools,
        )

    turn = LabTurn(
        **project.model_dump(),
        request_id=question.request_id,
        execution_id=uuid4(),
        parent_execution_id=previous.execution_id if previous else None,
        message=question.message,
        result=result,
        experiment_selection=question.experiment_selection,
        comparison=comparison,
        experiment_c_draft=draft,
    )
    details = result.consultation
    if details and details.intent == "experiment_note" and details.status == "ok":
        turn.experiment_note = ExperimentNote(
            note_id=uuid4(),
            project_id=project_id,
            condition_version=project.condition_version,
            execution_id=turn.execution_id,
            created_at=datetime.now(UTC),
            draft=result.answer,
            source_ids=details.source_ids,
            used_fact_ids=details.used_fact_ids,
        )

    with database.transaction(write=True) as connection:
        current = current_project(connection, project_id)
        saved = get_replayed_turn(connection, project_key, question)
        if saved is not None:
            return saved, False
        require_current_version(current, question.condition_version)
        latest = latest_turn(connection, current)
        if (latest.execution_id if latest else None) != turn.parent_execution_id:
            raise RequestConflict(
                "새 대화가 저장되었습니다. 최신 이력을 확인하고 다시 질문해주세요."
            )
        connection.execute(
            """
            INSERT INTO lab_turns (project_id, condition_version, request_id, response)
            VALUES (?, ?, ?, ?)
            """,
            (project_key, project.condition_version, question.request_id, turn.model_dump_json()),
        )
        if facts.items:
            connection.execute(
                "INSERT INTO lab_turn_facts (project_id, request_id, facts) VALUES (?, ?, ?)",
                (project_key, question.request_id, facts.model_dump_json()),
            )
        if turn.experiment_note is not None:
            notes.stage(connection, turn.experiment_note, question.request_id)
        return turn, True


def get_history(database: Database, project_id: UUID) -> LabHistory:
    with database.transaction() as connection:
        project = current_project(connection, project_id)
        rows = connection.execute(
            "SELECT condition_version, response FROM lab_turns "
            "WHERE project_id = ? ORDER BY turn_id",
            (str(project_id),),
        )
        turns = [
            HistoryTurn(
                **LabTurn.model_validate_json(row["response"]).model_dump(),
                needs_review=row["condition_version"] != project.condition_version,
            )
            for row in rows
        ]
        return LabHistory(
            project_id=project_id, condition_version=project.condition_version, turns=turns
        )
