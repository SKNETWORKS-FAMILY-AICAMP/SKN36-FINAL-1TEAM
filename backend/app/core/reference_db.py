"""참조 데이터 PostgreSQL의 주소와 읽기 전용 연결. 성분·시장·제조사 조회가 함께 쓴다."""

import os
from collections.abc import Iterator
from contextlib import contextmanager

import psycopg

DATABASE_URL_ENV = "FITCH_DATABASE_URL"
CONNECT_TIMEOUT_SECONDS = 5
STATEMENT_TIMEOUT = "30s"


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
