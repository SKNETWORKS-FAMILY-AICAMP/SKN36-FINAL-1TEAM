"""논문 정리 카드를 성분이나 효능으로 읽는다."""

import logging
from collections.abc import Callable, Collection
from typing import Any

import psycopg

from backend.app.core.database import reference_db

logger = logging.getLogger(__name__)

# 철회된 논문의 카드는 뺀다. 제목·연도·DOI는 화면에 출처를 보여 줄 때 쓴다.
_SELECT = """
SELECT c.card_no, c.paper_id, c.chunk_no, c.ingredient_id, c.ingredient_name,
       c.subject, c.dose, c.duration, c.result, c.direction, c.effects,
       c.reviewed_by, c.reviewed_on,
       p.title, p.pub_year, p.doi, p.epmc_source
FROM paper_card c
JOIN paper p USING (paper_id)
WHERE p.review_status <> 'retracted' AND {where}
ORDER BY c.card_no
"""
CARDS_SQL = _SELECT.format(where="c.ingredient_id = ANY(%(ids)s)")
EFFECT_SQL = _SELECT.format(where="c.effects && %(effects)s::varchar[]")


class CardsUnavailable(Exception):
    """카드를 읽지 못했다. "근거 없음"과 구분한다."""


def _card(row: dict[str, Any]) -> dict[str, Any]:
    doi, source, year = row.pop("doi"), row.pop("epmc_source"), row.pop("pub_year")
    url = (
        f"https://doi.org/{doi}"
        if doi
        else f"https://europepmc.org/article/{source}/{row['paper_id']}"
    )
    return {**row, "year": year, "url": url}


def _read(conn: psycopg.Connection[Any], sql: str, params: dict[str, Any]) -> list[dict]:
    return [_card(dict(row)) for row in conn.execute(sql, params).fetchall()]


def read_cards(conn: psycopg.Connection[Any], ingredient_ids: Collection[str]) -> list[dict]:
    return _read(conn, CARDS_SQL, {"ids": list(ingredient_ids)})


def read_effect_cards(conn: psycopg.Connection[Any], effects: Collection[str]) -> list[dict]:
    return _read(conn, EFFECT_SQL, {"effects": list(effects)})


def _load(
    read: Callable[[psycopg.Connection[Any], Collection[str]], list[dict]],
    keys: Collection[str],
) -> list[dict[str, Any]]:
    if not keys:
        return []
    try:
        with reference_db() as conn:
            return read(conn, keys)
    except psycopg.Error as exc:
        # 오류 글에는 접속 정보가 섞일 수 있어 종류만 남긴다.
        logger.error("논문 카드를 읽지 못했습니다: %s", type(exc).__name__)
        raise CardsUnavailable from None


def load_cards(ingredient_ids: Collection[str]) -> list[dict[str, Any]]:
    """paper_card 칸 이름 그대로에 title, year, url을 더한 목록."""
    return _load(read_cards, ingredient_ids)


def load_effect_cards(effects: Collection[str]) -> list[dict[str, Any]]:
    """효능 중 하나라도 다룬 카드. 나쁜 결과의 카드도 함께 준다."""
    return _load(read_effect_cards, effects)
