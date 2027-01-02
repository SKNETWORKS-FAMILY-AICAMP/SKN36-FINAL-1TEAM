"""공용 PostgreSQL의 참조 자료(시장, 제조사, 성분, 규제, 논문)를 읽는 유일한 통로.

읽기 전용 계정(reader_app)으로 접속한다. 저장은 모두 Django가 한다.
"""

import logging
import os
from collections.abc import Iterator
from contextlib import contextmanager
from functools import lru_cache
from typing import Any

import psycopg
from psycopg.rows import DictRow, dict_row
from psycopg_pool import ConnectionPool

logger = logging.getLogger(__name__)

URL_NAME = "REFERENCE_DATABASE_URL"
# reader_app의 연결 15개를 팀원 조회와 나눠 쓴다.
MAX_CONNECTIONS = 5
# Django가 상태를 5초까지 기다리므로 그 안에 실패를 알린다.
WAIT_SECONDS = 3
READY_SQL = """
SELECT EXISTS (SELECT 1 FROM trade_monthly)
   AND EXISTS (SELECT 1 FROM manufacturer)
   AND EXISTS (SELECT 1 FROM ingredient) AS ready
"""


@lru_cache(maxsize=1)
def _pool() -> ConnectionPool[psycopg.Connection[DictRow]]:
    """처음 조회할 때 만든다. DB가 꺼져 있어도 서버는 켜진다."""
    url = os.environ.get(URL_NAME, "")
    if not url:
        raise psycopg.OperationalError(f"{URL_NAME} 값이 없습니다.")
    return ConnectionPool(
        url,
        min_size=0,
        max_size=MAX_CONNECTIONS,
        timeout=WAIT_SECONDS,
        open=True,
        check=ConnectionPool.check_connection,  # DB를 다시 켠 뒤 끊긴 연결을 쓰지 않는다
        kwargs={
            "row_factory": dict_row,
            "connect_timeout": WAIT_SECONDS,
            "application_name": "fitch-backend",
            "options": "-c default_transaction_read_only=on -c statement_timeout=10000",
        },
    )


@contextmanager
def reference_db() -> Iterator[psycopg.Connection[Any]]:
    """`with reference_db() as conn:`으로 쓴다. 행은 dict다. 연결하지 못하면 OperationalError다."""
    with _pool().connection() as conn:
        yield conn


def close_reference_db() -> None:
    if _pool.cache_info().currsize:
        _pool().close()
        _pool.cache_clear()


def data_ready() -> bool:
    """접속되고 시장, 제조사, 성분 자료가 들어 있으면 True."""
    if not os.environ.get(URL_NAME):
        return False  # DB 없이 켠 로컬 환경
    try:
        with reference_db() as conn:
            row = conn.execute(READY_SQL).fetchone()
    except psycopg.Error as exc:
        # 오류 글에는 접속 정보가 섞일 수 있어 종류만 남긴다.
        logger.error("참조 DB를 읽지 못했습니다: %s", type(exc).__name__)
        return False
    return bool(row and row["ready"])
