import sqlite3
from datetime import datetime
from uuid import UUID

from pydantic import BaseModel

from backend.app.core.database import Database
from backend.app.core.team_api import TeamApiError, TeamEndpoint
from backend.app.domains.projects.models import PositiveInteger


class ExperimentNoteNotFound(LookupError):
    pass


class ExperimentNote(BaseModel):
    note_id: UUID
    project_id: UUID
    condition_version: PositiveInteger
    execution_id: UUID
    created_at: datetime
    draft: str
    source_ids: list[str]
    used_fact_ids: list[str]


class ExperimentNotes:
    def __init__(self, database: Database) -> None:
        self.database = database
        self.save_endpoint = TeamEndpoint.from_env("FITCH_NOTE_SAVE_URL", "note_save")
        self.read_endpoint = TeamEndpoint.from_env("FITCH_NOTE_READ_URL", "note_read")

    def stage(self, connection: sqlite3.Connection, note: ExperimentNote, request_id: str) -> None:
        note_id = str(note.note_id)
        connection.execute(
            "INSERT INTO experiment_notes (note_id, project_id, request_id, record) "
            "VALUES (?, ?, ?, ?)",
            (note_id, str(note.project_id), request_id, note.model_dump_json()),
        )
        if self.save_endpoint is not None:
            connection.execute(
                "INSERT INTO experiment_note_publications (note_id) VALUES (?)", (note_id,)
            )

    def publish(self, note: ExperimentNote) -> None:
        endpoint = self.save_endpoint
        if endpoint is None:
            return
        note_id = str(note.note_id)
        with self.database.transaction() as connection:
            publication = connection.execute(
                "SELECT published FROM experiment_note_publications WHERE note_id = ?", (note_id,)
            ).fetchone()
        if publication is None or publication["published"]:
            return
        saved = endpoint.request(ExperimentNote, payload=note, idempotency_key=note_id)
        if saved != note:
            raise endpoint.invalid_output()
        with self.database.transaction(write=True) as connection:
            connection.execute(
                "UPDATE experiment_note_publications SET published = 1 WHERE note_id = ?",
                (note_id,),
            )

    def get(self, project_id: UUID, note_id: UUID) -> ExperimentNote:
        with self.database.transaction() as connection:
            row = connection.execute(
                """
                SELECT n.record, p.published FROM experiment_notes AS n
                LEFT JOIN experiment_note_publications AS p USING (note_id)
                WHERE n.project_id = ? AND n.note_id = ?
                """,
                (str(project_id), str(note_id)),
            ).fetchone()
        if row is None:
            raise ExperimentNoteNotFound("실험 노트를 찾을 수 없습니다.")
        note = ExperimentNote.model_validate_json(row["record"])
        if not row["published"]:
            if row["published"] == 0 and self.save_endpoint is not None:
                raise TeamApiError(
                    "note_save", "pending_save", "같은 요청으로 노트 저장을 다시 시도해주세요.", 409
                )
            return note
        endpoint = self.read_endpoint
        if endpoint is None:
            return note
        remote = endpoint.request(
            ExperimentNote,
            query={"project_id": str(project_id), "note_id": str(note_id)},
        )
        if remote != note:
            raise endpoint.invalid_output()
        return remote
