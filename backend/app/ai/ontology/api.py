"""성분 관계 조회(TL-16) API. 공통 앱에 붙어 있고 따로 켤 수도 있다.

연결 형식은 docs/api/first-integration.md의 `FITCH_TL16_URL`과 같다.
"""

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from typing import cast

from fastapi import APIRouter, FastAPI, HTTPException, Request
from fastapi.concurrency import run_in_threadpool

from backend.app.ai.ontology.ingredient_graph import GraphDataMissing, IngredientGraph
from backend.app.ai.retrieval.connect import neo4j_driver_from_env, query_time_limit
from backend.app.ai.tools.lab_tools import EvidenceQuery, GraphResponse
from backend.app.core.tool_threads import run_tool

router = APIRouter(prefix="/api/ingredients", tags=["성분 관계 조회 (TL-16)"])


@router.post("/relations", response_model=GraphResponse)
async def relations(query: EvidenceQuery, request: Request) -> GraphResponse:
    graph = cast(IngredientGraph, request.app.state.ingredient_graph)
    try:
        return GraphResponse(relations=await run_tool(graph.find, query))
    except GraphDataMissing as error:
        # 빈 목록으로 답하면 부르는 쪽이 "충돌·규제 없음"으로 읽는다
        raise HTTPException(status_code=404, detail=str(error)) from error


def create_app(graph: IngredientGraph | None = None) -> FastAPI:
    """graph를 주지 않으면 환경 변수로 Neo4j에 연결한다(테스트는 가짜 연결을 넣는다)."""
    if graph is None:
        graph = IngredientGraph(neo4j_driver_from_env(), query_time_limit())
    try:
        graph.require_loaded()
    except Exception:
        graph.close()  # 서버가 켜지지 않으면 lifespan이 돌지 않는다
        raise

    @asynccontextmanager
    async def lifespan(_: FastAPI) -> AsyncIterator[None]:
        try:
            yield
        finally:
            await run_in_threadpool(graph.close)

    app = FastAPI(title="FIT:CH 성분 관계 조회 API (TL-16)", lifespan=lifespan)
    app.state.ingredient_graph = graph
    app.include_router(router)
    return app
