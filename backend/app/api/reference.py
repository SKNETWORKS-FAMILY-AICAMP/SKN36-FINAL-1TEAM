"""참조 자료 조회 API(TL-02·03·06·07·09·10·16, 원료 선반)를 공통 앱에 붙인다.

주소를 지정한 자료만 읽는다. 지정하지 않은 자료의 API는 503으로 답하고 나머지는 그대로 켜진다.
지정했는데 읽지 못하면 빈 답이 정상처럼 나가지 않게 서버를 켜지 않는다.
피치 레이더(TL-10)는 저장소의 시연용 목업 파일을 읽으므로 설정이 없어도 켜진다.
"""

import logging
import os
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from typing import Annotated, Any

from fastapi import Depends, FastAPI, Header, HTTPException, Request, status
from fastapi.concurrency import run_in_threadpool

from backend.app.ai.ontology import api as graph_api
from backend.app.ai.ontology.ingredient_graph import IngredientGraph
from backend.app.ai.retrieval.connect import (
    NEO4J_URI_ENV,
    neo4j_driver_from_env,
    paper_search_from_env,
    query_time_limit,
)
from backend.app.api.internal import require_internal_key
from backend.app.core.reference_db import (
    DATABASE_URL_ENV,
    database_url_from_env,
    read_only_connection,
)
from backend.app.domains.ingredients import api as ingredients_api
from backend.app.domains.ingredients.shelf_source import read_shelf_rows
from backend.app.domains.ingredients.source import read_ingredient_rows
from backend.app.domains.manufacturers import api as manufacturers_api
from backend.app.domains.manufacturers.source import read_manufacturers
from backend.app.domains.market import api as market_api
from backend.app.domains.market.source import read_market_rows
from backend.app.domains.radar import api as radar_api
from backend.app.domains.radar.mock_data import load_radar_mock

logger = logging.getLogger(__name__)

LOOPBACK_HOSTS = {"127.0.0.1", "::1"}


# 아래 세 확인은 기다릴 일이 없어 async로 둔다. def로 두면 요청마다 작업 자리를 차지한다
async def require_internal_caller(
    request: Request, x_internal_key: Annotated[str, Header()] = ""
) -> None:
    """Django는 내부 키로 부른다. 랩실 도구(FITCH_TL03_URL 등)는 같은 서버에서 키 없이 부른다."""
    if request.client is None or request.client.host not in LOOPBACK_HOSTS:
        require_internal_key(x_internal_key)


async def require_database(request: Request) -> None:
    if not request.app.state.reference_database_ready:
        raise HTTPException(
            status.HTTP_503_SERVICE_UNAVAILABLE, "참조 DB가 연결되지 않은 서버입니다."
        )


async def require_graph(request: Request) -> None:
    if request.app.state.ingredient_graph is None:
        raise HTTPException(
            status.HTTP_503_SERVICE_UNAVAILABLE, "Neo4j가 연결되지 않은 서버입니다."
        )


def add_reference_routes(app: FastAPI) -> None:
    app.state.reference_database_ready = False
    app.state.ingredient_graph = None
    for router, ready in (
        (ingredients_api.router, require_database),
        (market_api.router, require_database),
        (manufacturers_api.router, require_database),
        (graph_api.router, require_graph),
    ):
        app.include_router(router, dependencies=[Depends(require_internal_caller), Depends(ready)])
    app.include_router(radar_api.router, dependencies=[Depends(require_internal_caller)])


def is_set(name: str) -> bool:
    return bool(os.environ.get(name, "").strip())


def load_database(app: FastAPI) -> None:
    if not is_set(DATABASE_URL_ENV):
        logger.warning("%s가 비어 있어 성분·시장·제조사 API를 켜지 않습니다.", DATABASE_URL_ENV)
        return
    # 한 연결로 읽어 모든 API가 같은 시점의 자료를 쓰게 한다.
    with read_only_connection(database_url_from_env()) as conn:
        ingredient_rows, shelf_rows = read_ingredient_rows(conn), read_shelf_rows(conn)
        export_rows, indicator_rows = read_market_rows(conn)
        manufacturers = read_manufacturers(conn)
    ingredients_api.attach_data(app, ingredient_rows, shelf_rows)
    market_api.attach_data(app, export_rows, indicator_rows)
    manufacturers_api.attach_data(app, manufacturers, "recorded")
    app.state.reference_database_ready = True


def connect_neo4j() -> Any | None:
    if not is_set(NEO4J_URI_ENV):
        logger.warning("%s가 비어 있어 성분 관계 조회(TL-16)를 켜지 않습니다.", NEO4J_URI_ENV)
        return None
    return neo4j_driver_from_env()


def attach_neo4j(app: FastAPI, driver: Any | None) -> None:
    """TL-03 논문 검색과 TL-16이 연결 하나를 함께 쓴다."""
    if driver is not None:
        graph = IngredientGraph(driver, query_time_limit())
        graph.require_loaded()
        app.state.ingredient_graph = graph
    if app.state.reference_database_ready:
        search = paper_search_from_env(driver)
        if search is not None:
            ingredients_api.attach_search(app, search)


@asynccontextmanager
async def reference_lifespan(app: FastAPI) -> AsyncIterator[None]:
    radar_api.attach_data(app, await run_in_threadpool(load_radar_mock))
    await run_in_threadpool(load_database, app)
    driver = await run_in_threadpool(connect_neo4j)
    try:
        await run_in_threadpool(attach_neo4j, app, driver)
        yield
    finally:
        if driver is not None:
            await run_in_threadpool(driver.close)
