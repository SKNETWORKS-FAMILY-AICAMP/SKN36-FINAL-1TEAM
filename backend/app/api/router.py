from typing import Annotated, cast
from uuid import UUID

from fastapi import APIRouter, Depends, Request, Response
from fastapi import status as http

from backend.app.ai.sllm_client import SllmClient
from backend.app.ai.tools.lab_tools import LabTools
from backend.app.ai.workflows.experiment_c import (
    apply_experiment_c,
    get_saved_experiment_c,
    get_workbench,
)
from backend.app.ai.workflows.lab_chat import LabHistory, LabQuestion, LabTurn, ask_lab, get_history
from backend.app.core.database import Database
from backend.app.domains.experiments.comparison import list_project_snapshots
from backend.app.domains.experiments.experiment_c import (
    AppliedExperimentC,
    ApplyExperimentC,
    LabWorkbench,
)
from backend.app.domains.experiments.notes import ExperimentNote, ExperimentNotes
from backend.app.domains.experiments.records import ExperimentRecords, ExperimentSnapshot
from backend.app.domains.experiments.workbench import (
    AddIngredient,
    SetConcentration,
    add_ingredient,
    remove_ingredient,
    set_concentration,
)
from backend.app.domains.projects.models import ConditionUpdate, Project, ProjectCreate
from backend.app.domains.projects.service import create_project, get_project, update_conditions

router = APIRouter(prefix="/projects", tags=["성분 랩실"])


def get_database(request: Request) -> Database:
    return cast(Database, request.app.state.database)


def get_experiment_records(request: Request) -> ExperimentRecords:
    return cast(ExperimentRecords, request.app.state.experiment_records)


def get_sllm(request: Request) -> SllmClient:
    return cast(SllmClient, request.app.state.sllm)


def get_lab_tools(request: Request) -> LabTools:
    return cast(LabTools, request.app.state.lab_tools)


def get_notes(request: Request) -> ExperimentNotes:
    return cast(ExperimentNotes, request.app.state.notes)


ProjectDatabase = Annotated[Database, Depends(get_database)]
ProjectExperimentRecords = Annotated[ExperimentRecords, Depends(get_experiment_records)]
LabSllm = Annotated[SllmClient, Depends(get_sllm)]
TeamLabTools = Annotated[LabTools, Depends(get_lab_tools)]
ProjectNotes = Annotated[ExperimentNotes, Depends(get_notes)]


@router.post("", status_code=http.HTTP_201_CREATED)
def create(data: ProjectCreate, database: ProjectDatabase) -> Project:
    return create_project(database, data)


@router.get("/{project_id}")
def get(project_id: UUID, database: ProjectDatabase) -> Project:
    return get_project(database, project_id)


@router.put("/{project_id}/conditions")
def set_conditions(project_id: UUID, data: ConditionUpdate, database: ProjectDatabase) -> Project:
    return update_conditions(database, project_id, data)


@router.get("/{project_id}/lab/experiments")
def get_experiments(
    project_id: UUID, database: ProjectDatabase, records: ProjectExperimentRecords
) -> list[ExperimentSnapshot]:
    project = get_project(database, project_id)
    return list_project_snapshots(records, project_id, project.condition_version)


@router.post(
    "/{project_id}/lab/turns",
    status_code=http.HTTP_201_CREATED,
    responses={http.HTTP_200_OK: {"model": LabTurn, "description": "이미 저장된 같은 요청"}},
)
def create_turn(
    project_id: UUID,
    question: LabQuestion,
    database: ProjectDatabase,
    records: ProjectExperimentRecords,
    sllm: LabSllm,
    tools: TeamLabTools,
    notes: ProjectNotes,
    response: Response,
) -> LabTurn:
    turn, created = ask_lab(database, project_id, question, records, sllm, tools, notes)
    if turn.experiment_note is not None:
        notes.publish(turn.experiment_note)
    if not created:
        response.status_code = http.HTTP_200_OK
    return turn


@router.get("/{project_id}/lab/turns")
def get_turns(project_id: UUID, database: ProjectDatabase) -> LabHistory:
    return get_history(database, project_id)


@router.get("/{project_id}/lab/notes/{note_id}")
def read_experiment_note(project_id: UUID, note_id: UUID, notes: ProjectNotes) -> ExperimentNote:
    return notes.get(project_id, note_id)


@router.post(
    "/{project_id}/lab/experiments-c/apply",
    status_code=http.HTTP_201_CREATED,
    responses={
        http.HTTP_200_OK: {"model": AppliedExperimentC, "description": "이미 적용된 실험 C"}
    },
)
def confirm_experiment_c(
    project_id: UUID, confirmation: ApplyExperimentC, database: ProjectDatabase, response: Response
) -> AppliedExperimentC:
    experiment, created = apply_experiment_c(database, project_id, confirmation)
    if not created:
        response.status_code = http.HTTP_200_OK
    return experiment


@router.get("/{project_id}/lab/experiments-c/{experiment_c_id}")
def get_experiment_c(
    project_id: UUID, experiment_c_id: UUID, database: ProjectDatabase
) -> AppliedExperimentC:
    return get_saved_experiment_c(database, project_id, experiment_c_id)


@router.get("/{project_id}/lab/workbench")
def read_workbench(project_id: UUID, database: ProjectDatabase) -> LabWorkbench:
    return get_workbench(database, project_id)


@router.post("/{project_id}/lab/workbench/ingredients", status_code=http.HTTP_201_CREATED)
def add_workbench_ingredient(
    project_id: UUID, data: AddIngredient, database: ProjectDatabase
) -> LabWorkbench:
    add_ingredient(database, project_id, data)
    return get_workbench(database, project_id)


# 성분 ID에 '/'가 들어 있어도 지정할 수 있게 path 형식으로 받는다.
@router.put("/{project_id}/lab/workbench/ingredients/{ingredient_id:path}")
def set_workbench_concentration(
    project_id: UUID, ingredient_id: str, data: SetConcentration, database: ProjectDatabase
) -> LabWorkbench:
    set_concentration(database, project_id, ingredient_id, data)
    return get_workbench(database, project_id)


@router.delete("/{project_id}/lab/workbench/ingredients/{ingredient_id:path}")
def remove_workbench_ingredient(
    project_id: UUID, ingredient_id: str, condition_version: int, database: ProjectDatabase
) -> LabWorkbench:
    remove_ingredient(database, project_id, ingredient_id, condition_version)
    return get_workbench(database, project_id)
