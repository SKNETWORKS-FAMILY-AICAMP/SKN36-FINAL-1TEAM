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

NEO4J_URI_ENV = "NEO4J_URI"
NEO4J_ENV = (NEO4J_URI_ENV, "NEO4J_USER", "NEO4J_PASSWORD")
MODEL_DIR_ENV = "FITCH_EMBED_MODEL_DIR"


def neo4j_driver_from_env() -> Any:
    """연결을 확인한 driver. 부른 쪽이 close()로 닫는다."""
    values = {name: os.environ.get(name, "").strip() for name in NEO4J_ENV}
    missing = [name for name, value in values.items() if not value]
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


def paper_search_from_env(driver: Any | None = None) -> PaperSearch | None:
    """임베딩 모델 폴더를 지정하지 않으면 None(검색 없이 켬). 지정했는데 Neo4j 설정이 없으면 멈춘다.

    Neo4j 설정은 TL-16도 쓰므로 그것만 있는 것은 설정 실수가 아니다.
    driver를 주면 그 연결을 함께 쓰고, 없으면 새로 연결한다.
    돌려준 PaperSearch는 부른 쪽이 close()로 닫는다.
    """
    model_dir = os.environ.get(MODEL_DIR_ENV, "").strip()
    if not model_dir:
        logger.warning(
            "%s가 비어 있어 TL-03이 검색 없이 정해진 순서로만 근거를 고릅니다.", MODEL_DIR_ENV
        )
        return None

    # 검색을 쓰지 않는 곳에서는 이 패키지들이 없어도 된다
    from backend.app.ai.retrieval.embedding import Embedder

    embedder = Embedder(Path(model_dir))
    return PaperSearch(driver or neo4j_driver_from_env(), embedder.query, query_time_limit())
