"""PostgreSQL 참조 표에서 성분 조회(TL-02·TL-03)에 쓰는 행을 읽는다.

표 정의는 data/pipelines/db_design/schema_spec.py, 적재는
data/pipelines/preprocessing/load_postgres.py가 맡는다. 여기서는 읽기만 한다.
서버를 켤 때 한 번 읽으므로 DB를 다시 적재하면 서버도 다시 켠다.
"""

import os
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass, fields
from typing import Any

import psycopg

DATABASE_URL_ENV = "FITCH_DATABASE_URL"
CONNECT_TIMEOUT_SECONDS = 5
STATEMENT_TIMEOUT = "30s"

INGREDIENTS_SQL = """
    SELECT ingredient_id, name_ko, coalesce(inci_name, ''), coalesce(effect_codes, '{}'),
           coalesce(is_core, false), coalesce(source_id::text, ''), coalesce(kr_functional, ''),
           effect_basis
    FROM ingredients ORDER BY ingredient_id
"""
ALIASES_SQL = (
    "SELECT alias, ingredient_id FROM ingredient_aliases ORDER BY ingredient_id, alias_key"
)
TYPE_SHARE_SQL = """
    SELECT product_type, ingredient_id, share_pct::float8 FROM product_type_ingredients
"""
# 효능마다 한 행이다. 사람이 '오탐 제외'로 바꾼 문장과 relation 표시가 있는 문장은 쓰지 않는다.
# 필러·주사 논문인지는 표시된 문장까지 보고 정하므로, 여기서 거르지 않고 build_evidence가 뺀다.
EVIDENCE_SQL = """
    SELECT e.ingredient_id, e.effect_code, e.paper_id, p.year, e.sentence,
           CASE WHEN e.review_status = '오탐 제외' THEN e.review_status
                ELSE coalesce(e.relation, '') END,
           e.evidence_rank
    FROM evidence e JOIN papers p USING (paper_id)
    WHERE e.evidence_type = 'efficacy'
    ORDER BY e.evidence_id
"""


@dataclass(frozen=True)
class IngredientRows:
    # (성분 ID, 한글명, INCI, 효능 코드, 핵심 성분, 출처 ID, 기능성 고시 함량, 효능별 근거 JSON)
    ingredients: list[tuple[str, str, str, list[str], bool, str, str, dict[str, Any] | None]]
    # (이름, 성분 ID)
    aliases: list[tuple[str, str]]
    # (제품 유형 코드, 성분 ID, 사용 비율 %)
    type_share: list[tuple[str, str, float]]
    # (성분 ID, 효능 코드, 논문 ID, 연도, 문장, 표시, 쓰는 순서). 표시가 있거나 순서가 1·2가 아니면
    # 근거로 쓰지 않는 문장이다
    evidence: list[tuple[str, str, str, int, str, str, int | None]]


def database_url_from_env() -> str:
    url = os.environ.get(DATABASE_URL_ENV, "").strip()
    if not url:
        raise RuntimeError(f"{DATABASE_URL_ENV}에 참조 데이터 PostgreSQL 주소를 지정해주세요.")
    return url


@contextmanager
def read_only_connection(url: str) -> Iterator[psycopg.Connection]:
    """참조 표를 읽는 연결. 읽는 도중 다시 적재되어도 모든 표가 같은 시점의 자료가 되게 한다."""
    with psycopg.connect(url, connect_timeout=CONNECT_TIMEOUT_SECONDS) as conn:
        conn.isolation_level = psycopg.IsolationLevel.REPEATABLE_READ
        conn.read_only = True
        conn.execute("SELECT set_config('statement_timeout', %s, true)", (STATEMENT_TIMEOUT,))
        yield conn


def read_ingredient_rows(url: str) -> IngredientRows:
    with read_only_connection(url) as conn:
        rows = IngredientRows(
            ingredients=conn.execute(INGREDIENTS_SQL).fetchall(),
            aliases=conn.execute(ALIASES_SQL).fetchall(),
            type_share=conn.execute(TYPE_SHARE_SQL).fetchall(),
            evidence=conn.execute(EVIDENCE_SQL).fetchall(),
        )
    # 빈 표로 켜지면 근거 없는 답이 정상처럼 나가므로 서버를 켜지 않는다.
    empty = [field.name for field in fields(rows) if not getattr(rows, field.name)]
    if empty:
        raise RuntimeError(f"참조 데이터가 비어 있습니다: {', '.join(empty)}. 적재를 확인해주세요.")
    return rows
