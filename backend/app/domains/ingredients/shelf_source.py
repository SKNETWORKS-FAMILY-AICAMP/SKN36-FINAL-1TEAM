"""원료 선반(S07) 상세에 쓰는 규제·논문·출처·국가 행을 읽는다.

성분·별칭·논문 문장은 source.read_ingredient_rows가 읽으므로 여기서 다시 읽지 않는다.
연결은 부르는 쪽이 공용 읽기 전용 연결로 열어서 넘긴다.
"""

from dataclasses import dataclass, fields
from typing import Any, LiteralString

import psycopg
from psycopg.rows import dict_row

# 성분에 연결되지 않은 규제 행(ingredient_id가 빈 행)은 어느 성분의 규제인지 모르므로 읽지 않는다.
REGULATIONS_SQL = """
    SELECT ingredient_id, reg_id, jurisdiction_code, raw_name, list_type, status, ref_no,
           max_conc_pct::float8, leave_on_max_pct::float8, rinse_off_max_pct::float8,
           limit_scope, conc_basis, basis_factor::float8, limit_note, product_scope, conditions,
           source_id::text
    FROM regulations WHERE ingredient_id IS NOT NULL
    ORDER BY ingredient_id, jurisdiction_code, list_type, reg_id
"""
PAPERS_SQL = "SELECT paper_id, title, authors, year, url, license FROM papers"
SOURCES_SQL = """
    SELECT source_id::text, name, url, attribution, display_scope, effective_date, checked_at
    FROM sources
"""
COUNTRIES_SQL = """
    SELECT country_code, name_ko, jurisdiction_code FROM countries ORDER BY country_code
"""


@dataclass(frozen=True)
class ShelfRows:
    """각 행은 SELECT의 열 이름을 키로 갖는다."""

    regulations: list[dict[str, Any]]
    papers: list[dict[str, Any]]
    sources: list[dict[str, Any]]
    countries: list[dict[str, Any]]


def read_shelf_rows(conn: psycopg.Connection) -> ShelfRows:
    def read(sql: LiteralString) -> list[dict[str, Any]]:
        with conn.cursor(row_factory=dict_row) as cursor:
            return cursor.execute(sql).fetchall()

    rows = ShelfRows(
        regulations=read(REGULATIONS_SQL),
        papers=read(PAPERS_SQL),
        sources=read(SOURCES_SQL),
        countries=read(COUNTRIES_SQL),
    )
    # 규제 표가 빈 채로 켜지면 모든 성분이 '규제 자료 없음'으로 보이므로 멈춘다.
    empty = [field.name for field in fields(rows) if not getattr(rows, field.name)]
    if empty:
        raise RuntimeError(f"참조 데이터가 비어 있습니다: {', '.join(empty)}. 적재를 확인해주세요.")
    return rows
