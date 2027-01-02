"""조회 결과에 함께 넘기는 자료 출처."""

from collections.abc import Iterable
from typing import Any

import psycopg
from pydantic import BaseModel


class Source(BaseModel):
    source_code: str
    name: str
    provider: str
    reference_url: str | None
    # 화면에 공개해도 되는지. None은 이용 조건을 아직 확인하지 않았다는 뜻이다.
    allow_display: bool | None


def read_sources(conn: psycopg.Connection[Any], file_ids: Iterable[int]) -> list[Source]:
    rows = conn.execute(
        "SELECT DISTINCT s.source_code, s.name, s.provider, s.reference_url, s.allow_display "
        "FROM source_file f JOIN data_source s USING (data_source_id) "
        "WHERE f.source_file_id = ANY(%s) ORDER BY s.source_code",
        (list(file_ids),),
    ).fetchall()
    return [Source.model_validate(row) for row in rows]
