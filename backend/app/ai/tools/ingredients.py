"""TL-02 성분 조회. 성분 번호·이름·다른 이름·합쳐진 옛 번호로 찾는다.

같은 이름이 여러 성분이면 하나를 고르지 않고 모두 돌려준다. 효능으로 찾기와 규제에 따른
제외는 여기서 하지 않는다.
"""

import re
from typing import Any, Literal

import psycopg
from pydantic import BaseModel

from backend.app.core.database import reference_db

_ID = re.compile(r"FC-ING-\d{6}", re.IGNORECASE)

_BY_ID_SQL = """
SELECT i.ingredient_id, i.name_ko, i.name_en, i.is_restricted_only,
       CASE WHEN i.ingredient_id = %(id)s THEN 'id' ELSE 'merged_id' END AS matched_by
FROM ingredient i
WHERE i.ingredient_id = COALESCE(
    (SELECT m.ingredient_id FROM ingredient_merge m WHERE m.old_ingredient_id = %(id)s), %(id)s)
"""

# 대표 이름이 맞은 성분이 먼저, 다른 이름만 맞은 성분이 뒤에 온다.
_BY_NAME_SQL = r"""
WITH found AS (
    SELECT ingredient_id, 0 AS rank FROM ingredient
    WHERE lower(regexp_replace(name_ko, '\s', '', 'g')) = ANY(%(keys)s)
       OR lower(regexp_replace(name_en, '\s', '', 'g')) = ANY(%(keys)s)
    UNION ALL
    SELECT ingredient_id, 1 FROM ingredient_alias WHERE alias_key = ANY(%(keys)s)
    UNION ALL
    -- 한·영이 섞인 다른 이름은 별칭 표가 아니라 synonym_text에 한 줄씩 있다.
    SELECT ingredient_id, 1
    FROM ingredient, unnest(string_to_array(synonym_text, E'\n')) AS synonym
    WHERE lower(regexp_replace(synonym, '\s', '', 'g')) = ANY(%(keys)s)
)
SELECT i.ingredient_id, i.name_ko, i.name_en, i.is_restricted_only,
       CASE WHEN min(f.rank) = 0 THEN 'name' ELSE 'alias' END AS matched_by
FROM found f JOIN ingredient i USING (ingredient_id)
GROUP BY i.ingredient_id
ORDER BY min(f.rank), i.ingredient_id
"""


class IngredientMatch(BaseModel):
    ingredient_id: str
    name_ko: str
    name_en: str | None
    # 규제 목록에만 있는 성분이다. 추천 후보로 쓰기 전에 확인해야 한다.
    is_restricted_only: bool
    matched_by: Literal["id", "merged_id", "name", "alias"]


def name_key(value: str) -> str:
    """적재 때 alias_key를 만든 규칙(공백 제거, casefold)과 같아야 한다."""
    return re.sub(r"\s", "", value).casefold()


def find(conn: psycopg.Connection[Any], query: str) -> list[IngredientMatch]:
    """못 찾으면 빈 목록이다. 행을 dict로 돌려주는 연결이 필요하다."""
    query = query.strip()
    if not query:
        return []
    if _ID.fullmatch(query):
        rows = conn.execute(_BY_ID_SQL, {"id": query.upper()}).fetchall()
    else:
        # DB의 lower()는 casefold와 다른 글자가 있어 두 모양을 모두 비교한다.
        keys = list({name_key(query), name_key(query).lower(), re.sub(r"\s", "", query).lower()})
        rows = conn.execute(_BY_NAME_SQL, {"keys": keys}).fetchall()
    return [IngredientMatch(**row) for row in rows]


def search_ingredient(query: str) -> list[IngredientMatch]:
    """참조 DB에서 찾는다. DB에 연결하지 못하면 psycopg 오류가 난다."""
    with reference_db() as conn:
        return find(conn, query)
