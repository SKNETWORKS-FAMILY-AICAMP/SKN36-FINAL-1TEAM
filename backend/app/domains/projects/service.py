import sqlite3
from datetime import UTC, datetime
from uuid import UUID, uuid4

from backend.app.core.database import Database
from backend.app.domains.projects.models import Conditions, ConditionUpdate, Project, ProjectCreate


class ProjectNotFound(LookupError):
    pass


class ConditionVersionConflict(ValueError):
    pass


def current_project(connection: sqlite3.Connection, project_id: UUID) -> Project:
    row = connection.execute(
        """
        SELECT p.project_id, p.product_name, p.created_at, c.version, c.conditions
        FROM projects AS p JOIN condition_versions AS c USING (project_id)
        WHERE p.project_id = ? ORDER BY c.version DESC LIMIT 1
        """,
        (str(project_id),),
    ).fetchone()
    if row is None:
        raise ProjectNotFound("프로젝트를 찾을 수 없습니다.")
    return Project(
        project_id=project_id,
        product_name=row["product_name"],
        created_at=datetime.fromisoformat(row["created_at"]),
        condition_version=row["version"],
        conditions=Conditions.model_validate_json(row["conditions"]),
    )


def require_current_version(project: Project, expected: int) -> None:
    if expected != project.condition_version:
        raise ConditionVersionConflict("조건이 변경되었습니다. 최신 프로젝트를 조회하세요.")


def create_project(database: Database, data: ProjectCreate) -> Project:
    project_id = uuid4()
    with database.transaction(write=True) as connection:
        connection.execute(
            "INSERT INTO projects (project_id, product_name, created_at) VALUES (?, ?, ?)",
            (str(project_id), data.product_name, datetime.now(UTC).isoformat()),
        )
        connection.execute(
            "INSERT INTO condition_versions VALUES (?, 1, ?)",
            (str(project_id), data.conditions.model_dump_json()),
        )
        return current_project(connection, project_id)


def get_project(database: Database, project_id: UUID) -> Project:
    with database.transaction() as connection:
        return current_project(connection, project_id)


def update_conditions(database: Database, project_id: UUID, data: ConditionUpdate) -> Project:
    with database.transaction(write=True) as connection:
        project = current_project(connection, project_id)
        require_current_version(project, data.condition_version)
        if data.conditions == project.conditions:
            return project
        connection.execute(
            "INSERT INTO condition_versions VALUES (?, ?, ?)",
            (str(project_id), project.condition_version + 1, data.conditions.model_dump_json()),
        )
        return current_project(connection, project_id)
