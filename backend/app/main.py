import os
from pathlib import Path

from fastapi import FastAPI, Request, status
from fastapi.responses import JSONResponse

from backend.app.ai.sllm_client import InferenceError, configured_sllm
from backend.app.ai.tools.lab_tools import LabTools
from backend.app.ai.workflows.experiment_c import ExperimentCNotFound
from backend.app.ai.workflows.lab_chat import RequestConflict
from backend.app.api.internal import router as internal_router
from backend.app.api.reference import add_reference_routes, reference_lifespan
from backend.app.api.router import router
from backend.app.core.database import Database
from backend.app.core.team_api import TeamApiError
from backend.app.domains.experiments.comparison import ExperimentSnapshotNotFound
from backend.app.domains.experiments.notes import ExperimentNoteNotFound, ExperimentNotes
from backend.app.domains.experiments.records import ExperimentRecords, SampleExperimentRecords
from backend.app.domains.experiments.workbench import (
    DuplicateIngredient,
    WorkbenchIngredientNotFound,
)
from backend.app.domains.projects.service import ConditionVersionConflict, ProjectNotFound


def create_app(
    db_path: Path | None = None, *, experiment_records: ExperimentRecords | None = None
) -> FastAPI:
    app = FastAPI(title="FIT:CH 공통 API", lifespan=reference_lifespan)
    path = db_path or Path(os.environ.get("FITCH_LAB_DB", "data/processed/fitch_lab.sqlite3"))
    database = Database(path)
    app.state.database = database
    app.state.experiment_records = (
        experiment_records if experiment_records is not None else SampleExperimentRecords()
    )
    app.state.sllm = configured_sllm()
    app.state.lab_tools = LabTools()
    app.state.notes = ExperimentNotes(database)
    app.include_router(router)
    app.include_router(internal_router)
    add_reference_routes(app)

    @app.exception_handler(ProjectNotFound)
    @app.exception_handler(ExperimentSnapshotNotFound)
    @app.exception_handler(ExperimentCNotFound)
    @app.exception_handler(ExperimentNoteNotFound)
    @app.exception_handler(WorkbenchIngredientNotFound)
    async def not_found(
        _request: Request,
        error: ProjectNotFound
        | ExperimentSnapshotNotFound
        | ExperimentCNotFound
        | ExperimentNoteNotFound
        | WorkbenchIngredientNotFound,
    ) -> JSONResponse:
        return JSONResponse(status_code=status.HTTP_404_NOT_FOUND, content={"detail": str(error)})

    @app.exception_handler(ConditionVersionConflict)
    @app.exception_handler(RequestConflict)
    @app.exception_handler(DuplicateIngredient)
    async def conflict(
        _request: Request,
        error: ConditionVersionConflict | RequestConflict | DuplicateIngredient,
    ) -> JSONResponse:
        return JSONResponse(status_code=status.HTTP_409_CONFLICT, content={"detail": str(error)})

    @app.exception_handler(InferenceError)
    async def inference_failed(_request: Request, error: InferenceError) -> JSONResponse:
        return JSONResponse(
            status_code=error.status_code,
            content={"error": {"code": error.code, "message": str(error)}},
        )

    @app.exception_handler(TeamApiError)
    async def team_api_failed(_request: Request, error: TeamApiError) -> JSONResponse:
        return JSONResponse(
            status_code=error.status_code,
            content={
                "error": {"service": error.service, "code": error.code, "message": str(error)}
            },
        )

    return app
