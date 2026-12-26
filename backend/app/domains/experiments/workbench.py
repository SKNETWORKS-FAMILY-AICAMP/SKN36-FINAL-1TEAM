"""실험대에 담은 성분과 농도의 저장·조회.

담은 성분은 프로젝트 단위로 보관해 판매 국가 같은 조건이 바뀌어도 남는다.
변경 요청은 현재 조건 버전을 함께 받아, 바뀌기 전 화면에서 보낸 요청을 막는다.
"""

import sqlite3
from datetime import UTC, datetime
from typing import Annotated
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, StringConstraints

from backend.app.core.database import Database
from backend.app.domains.projects.models import PositiveInteger
from backend.app.domains.projects.service import current_project, require_current_version

IngredientId = Annotated[
    str, StringConstraints(strip_whitespace=True, min_length=1, max_length=120)
]
IngredientName = Annotated[
    str, StringConstraints(strip_whitespace=True, min_length=1, max_length=200)
]
# 단위는 %. 아직 정하지 않은 농도는 None이다.
Percent = Annotated[float, Field(strict=True, ge=0, le=100)]


class WorkbenchIngredient(BaseModel):
    ingredient_id: str
    name: str
    concentration_percent: float | None
    added_at: datetime


class AddIngredient(BaseModel):
    model_config = ConfigDict(extra="forbid")

    condition_version: PositiveInteger
    ingredient_id: IngredientId
    name: IngredientName
    concentration_percent: Percent | None = None


class SetConcentration(BaseModel):
    model_config = ConfigDict(extra="forbid")

    condition_version: PositiveInteger
    # 빠뜨린 요청이 저장된 농도를 지우지 않도록 필수로 받는다. null을 보내면 비운다.
    concentration_percent: Percent | None


class DuplicateIngredient(ValueError):
    pass


class WorkbenchIngredientNotFound(LookupError):
    pass


def list_ingredients(connection: sqlite3.Connection, project_id: UUID) -> list[WorkbenchIngredient]:
    rows = connection.execute(
        """
        SELECT ingredient_id, name, conc_pct AS concentration_percent, added_at
        FROM bench_items WHERE project_id = ? ORDER BY rowid
        """,
        (str(project_id),),
    ).fetchall()
    return [WorkbenchIngredient(**dict(row)) for row in rows]


def add_ingredient(database: Database, project_id: UUID, data: AddIngredient) -> None:
    with database.transaction(write=True) as connection:
        require_current_version(current_project(connection, project_id), data.condition_version)
        inserted = connection.execute(
            """
            INSERT INTO bench_items (project_id, ingredient_id, name, conc_pct, added_at)
            VALUES (?, ?, ?, ?, ?)
            ON CONFLICT (project_id, ingredient_id) DO NOTHING
            """,
            (
                str(project_id),
                data.ingredient_id,
                data.name,
                data.concentration_percent,
                datetime.now(UTC).isoformat(),
            ),
        )
        if inserted.rowcount == 0:
            raise DuplicateIngredient("이미 실험대에 담은 성분입니다.")


def set_concentration(
    database: Database, project_id: UUID, ingredient_id: str, data: SetConcentration
) -> None:
    with database.transaction(write=True) as connection:
        require_current_version(current_project(connection, project_id), data.condition_version)
        updated = connection.execute(
            """
            UPDATE bench_items SET conc_pct = ?
            WHERE project_id = ? AND ingredient_id = ?
            """,
            (data.concentration_percent, str(project_id), ingredient_id),
        )
        if updated.rowcount == 0:
            raise WorkbenchIngredientNotFound("실험대에 없는 성분입니다.")


def remove_ingredient(
    database: Database, project_id: UUID, ingredient_id: str, condition_version: int
) -> None:
    with database.transaction(write=True) as connection:
        require_current_version(current_project(connection, project_id), condition_version)
        deleted = connection.execute(
            "DELETE FROM bench_items WHERE project_id = ? AND ingredient_id = ?",
            (str(project_id), ingredient_id),
        )
        if deleted.rowcount == 0:
            raise WorkbenchIngredientNotFound("실험대에 없는 성분입니다.")
