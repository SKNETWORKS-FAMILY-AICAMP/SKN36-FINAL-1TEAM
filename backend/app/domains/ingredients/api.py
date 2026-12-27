"""성분 후보(TL-02)·문헌 근거(TL-03) 조회 API.

연결 형식은 docs/api/first-integration.md의 `FITCH_TL02_URL`, `FITCH_TL03_URL`과 같다.
랩실 서버와 따로 실행하고, 랩실 서버의 두 주소에 이 API 주소를 넣는다.
"""

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from typing import cast

from fastapi import APIRouter, FastAPI, Request
from fastapi.concurrency import run_in_threadpool

from backend.app.ai.retrieval.connect import paper_search_from_env
from backend.app.ai.retrieval.paper_search import PaperSearch
from backend.app.ai.tools.lab_tools import (
    CandidateQuery,
    CandidateResponse,
    EvidenceQuery,
    EvidenceResponse,
)
from backend.app.core.reference_db import database_url_from_env
from backend.app.domains.ingredients.candidates import find_candidates
from backend.app.domains.ingredients.catalog import IngredientCatalog, build_catalog
from backend.app.domains.ingredients.evidence import (
    EvidenceIndex,
    build_evidence,
    find_evidence,
    require_searchable,
)
from backend.app.domains.ingredients.source import IngredientRows, read_ingredient_rows

# 주소 형식은 팀 규칙(`/api/<도메인>/...`, docs/CODING_STYLE.md)을 따른다.
router = APIRouter(prefix="/api/ingredients", tags=["성분 조회 (TL-02·TL-03)"])


def get_catalog(request: Request) -> IngredientCatalog:
    return cast(IngredientCatalog, request.app.state.ingredient_catalog)


@router.post("/candidates", response_model=CandidateResponse)
def candidates(query: CandidateQuery, request: Request) -> CandidateResponse:
    return CandidateResponse(candidates=find_candidates(get_catalog(request), query))


@router.post("/evidence", response_model=EvidenceResponse)
def evidence(query: EvidenceQuery, request: Request) -> EvidenceResponse:
    index = cast(EvidenceIndex, request.app.state.evidence_index)
    search = cast(PaperSearch | None, request.app.state.paper_search)
    return EvidenceResponse(facts=find_evidence(get_catalog(request), index, query, search))


def create_app(rows: IngredientRows | None = None, search: PaperSearch | None = None) -> FastAPI:
    """rows를 주지 않으면 DB와 논문 검색을 환경 변수로 연결한다(테스트는 합성 자료를 넣는다)."""
    connect_search = rows is None and search is None
    if rows is None:
        rows = read_ingredient_rows(database_url_from_env())
    # 사전은 서버를 켤 때 한 번 만들고 요청마다 다시 읽지 않는다.
    catalog, index = build_catalog(rows), build_evidence(rows)
    # 자료 준비가 실패해도 열린 연결이 남지 않게 Neo4j는 마지막에 연결한다.
    if connect_search:
        search = paper_search_from_env()
    if search is not None:
        try:
            require_searchable(index, search)
        except Exception:
            search.close()  # 서버가 켜지지 않으면 lifespan이 돌지 않는다
            raise

    @asynccontextmanager
    async def lifespan(_: FastAPI) -> AsyncIterator[None]:
        try:
            yield
        finally:
            if search is not None:
                await run_in_threadpool(search.close)

    app = FastAPI(title="FIT:CH 성분 조회 API (TL-02·TL-03)", lifespan=lifespan)
    app.state.ingredient_catalog = catalog
    app.state.evidence_index = index
    app.state.paper_search = search
    app.include_router(router)
    return app
