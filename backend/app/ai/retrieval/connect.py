"""환경 변수로 Neo4j 연결과 논문 검색을 준비한다. 서버를 켤 때 한 번만 부른다."""

import logging
import os
from pathlib import Path
from typing import Any

from backend.app.ai.retrieval.paper_search import PaperSearch
from backend.app.ai.retrieval.settings import (
    NEO4J_CONNECT_TIMEOUT_SECONDS,
    NEO4J_QUERY_TIMEOUT_SECONDS,
    NEO4J_RETRY_SECONDS,
)

logger = logging.getLogger(__name__)

NEO4J_ENV = ("NEO4J_URI", "NEO4J_USER", "NEO4J_PASSWORD")
MODEL_DIR_ENV = "FITCH_EMBED_MODEL_DIR"


def read_env(names: tuple[str, ...]) -> tuple[dict[str, str], list[str]]:
    """(값, 비어 있는 이름)"""
    values = {name: os.environ.get(name, "").strip() for name in names}
    return values, [name for name, value in values.items() if not value]


def neo4j_driver_from_env() -> Any:
    """연결을 확인한 driver. 부른 쪽이 close()로 닫는다."""
    values, missing = read_env(NEO4J_ENV)
    if missing:
        raise RuntimeError(f"Neo4j 연결에 필요한 환경 변수를 지정해주세요: {', '.join(missing)}")

    # Neo4j를 쓰지 않는 곳에서는 이 패키지가 없어도 된다
    from neo4j import GraphDatabase

    uri, user, password = (values[name] for name in NEO4J_ENV)
    driver = GraphDatabase.driver(
        uri,
        auth=(user, password),
        connection_timeout=NEO4J_CONNECT_TIMEOUT_SECONDS,
        max_transaction_retry_time=NEO4J_RETRY_SECONDS,
    )
    try:
        driver.verify_connectivity()
    except Exception:
        driver.close()
        raise
    return driver


def query_time_limit() -> Any:
    """읽기 작업에 시간 제한을 거는 함수"""
    from neo4j import unit_of_work

    return unit_of_work(timeout=NEO4J_QUERY_TIMEOUT_SECONDS)


def paper_search_from_env() -> PaperSearch | None:
    """네 값이 모두 없으면 None(검색 없이 켬). 일부만 있으면 설정 실수이므로 멈춘다.

    돌려준 PaperSearch는 부른 쪽이 close()로 닫는다.
    """
    names = (*NEO4J_ENV, MODEL_DIR_ENV)
    values, missing = read_env(names)
    if len(missing) == len(names):
        logger.warning("논문 검색 설정이 없어 TL-03이 정해진 순서로만 근거를 고릅니다.")
        return None
    if missing:
        raise RuntimeError(f"논문 검색에 필요한 환경 변수를 지정해주세요: {', '.join(missing)}")

    # 검색을 쓰지 않는 곳에서는 이 패키지들이 없어도 된다
    from backend.app.ai.retrieval.embedding import Embedder

    embedder = Embedder(Path(values[MODEL_DIR_ENV]))
    return PaperSearch(neo4j_driver_from_env(), embedder.query, query_time_limit())
