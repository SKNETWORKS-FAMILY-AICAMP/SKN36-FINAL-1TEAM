"""성분 후보(TL-02)·문헌 근거(TL-03)·원료 선반(S07) 조회 API.

TL-02·TL-03의 연결 형식은 docs/api/first-integration.md의 `FITCH_TL02_URL`, `FITCH_TL03_URL`과 같다.
공통 앱에 붙어 있고 따로 켤 수도 있다. 랩실 도구는 두 주소에 이 API 주소를 넣어 부른다.
"""

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from typing import Annotated, cast

from fastapi import APIRouter, FastAPI, HTTPException, Query, Request
from fastapi.concurrency import run_in_threadpool

from backend.app.ai.retrieval.connect import paper_search_from_env
from backend.app.ai.retrieval.paper_search import PaperSearch
from backend.app.ai.tools.lab_tools import (
    CandidateQuery,
    CandidateResponse,
    EvidenceQuery,
    EvidenceResponse,
)
from backend.app.core.reference_db import database_url_from_env, read_only_connection
from backend.app.core.tool_threads import run_tool
from backend.app.domains.ingredients.candidates import find_candidates
from backend.app.domains.ingredients.catalog import IngredientCatalog, build_catalog
from backend.app.domains.ingredients.evidence import (
    EvidenceIndex,
    build_evidence,
    find_evidence,
    require_searchable,
)
from backend.app.domains.ingredients.shelf import (
    DEFAULT_PAGE_SIZE,
    MAX_PAGE_SIZE,
    EffectCode,
    IngredientDetail,
    Shelf,
    ShelfPage,
    UnknownMarketCountry,
    build_shelf,
    get_detail,
    search_shelf,
)
from backend.app.domains.ingredients.shelf_source import ShelfRows, read_shelf_rows
from backend.app.domains.ingredients.source import IngredientRows, read_ingredient_rows

# 주소 형식은 팀 규칙(`/api/<도메인>/...`, docs/CODING_STYLE.md)을 따른다.
router = APIRouter(prefix="/api/ingredients")
LAB_TAGS = ["성분 조회 (TL-02·TL-03)"]
SHELF_TAGS = ["원료 선반 (S07)"]
MAX_QUERY_LENGTH = 100

SearchText = Annotated[
    str,
    Query(max_length=MAX_QUERY_LENGTH, description="한글명·영문명·별칭의 일부 또는 효능 이름"),
]
Effects = Annotated[
    list[EffectCode] | None,
    Query(description="효능 필터. 여러 번 쓸 수 있고 하나라도 맞으면 나온다"),
]
Page = Annotated[int, Query(ge=1)]
PageSize = Annotated[int, Query(ge=1, le=MAX_PAGE_SIZE)]
MarketCountry = Annotated[str, Query(description="판매 국가 코드 2글자(JP) 또는 3글자(JPN)")]


def get_catalog(request: Request) -> IngredientCatalog:
    return cast(IngredientCatalog, request.app.state.ingredient_catalog)


def get_shelf(request: Request) -> Shelf:
    return cast(Shelf, request.app.state.shelf)


@router.post("/candidates", response_model=CandidateResponse, tags=LAB_TAGS)
async def candidates(query: CandidateQuery, request: Request) -> CandidateResponse:
    found = await run_tool(find_candidates, get_catalog(request), query)
    return CandidateResponse(candidates=found)


@router.post("/evidence", response_model=EvidenceResponse, tags=LAB_TAGS)
async def evidence(query: EvidenceQuery, request: Request) -> EvidenceResponse:
    index = cast(EvidenceIndex, request.app.state.evidence_index)
    search = cast(PaperSearch | None, request.app.state.paper_search)
    facts = await run_tool(find_evidence, get_catalog(request), index, query, search)
    return EvidenceResponse(facts=facts)


@router.get("/shelf", response_model=ShelfPage, tags=SHELF_TAGS)
def shelf_search(
    request: Request,
    query: SearchText = "",
    effects: Effects = None,
    page: Page = 1,
    page_size: PageSize = DEFAULT_PAGE_SIZE,
) -> ShelfPage:
    return search_shelf(get_shelf(request), query, effects or (), page, page_size)


@router.get("/shelf/{ingredient_id}", response_model=IngredientDetail, tags=SHELF_TAGS)
def shelf_detail(
    ingredient_id: str, market_country: MarketCountry, request: Request
) -> IngredientDetail:
    try:
        detail = get_detail(get_shelf(request), ingredient_id, market_country)
    except UnknownMarketCountry as error:
        raise HTTPException(status_code=422, detail=str(error)) from error
    if detail is None:
        raise HTTPException(status_code=404, detail="성분을 찾을 수 없습니다.")
    return detail


def attach_data(app: FastAPI, rows: IngredientRows, shelf_rows: ShelfRows | None) -> None:
    """사전은 서버를 켤 때 한 번 만들고 요청마다 다시 읽지 않는다."""
    catalog, index = build_catalog(rows), build_evidence(rows)
    app.state.ingredient_catalog = catalog
    app.state.evidence_index = index
    app.state.shelf = build_shelf(catalog, index, shelf_rows) if shelf_rows else None
    app.state.paper_search = None


def attach_search(app: FastAPI, search: PaperSearch) -> None:
    require_searchable(app.state.evidence_index, search)
    app.state.paper_search = search


def create_app(
    rows: IngredientRows | None = None,
    search: PaperSearch | None = None,
    shelf_rows: ShelfRows | None = None,
) -> FastAPI:
    """rows를 주지 않으면 DB와 논문 검색을 환경 변수로 연결한다.

    테스트는 합성 자료를 넣는다. shelf_rows 없이 rows만 넣으면 TL-02·TL-03만 확인할 수 있다.
    """
    connect_search = rows is None and search is None
    if rows is None:
        # 한 연결로 읽어 근거 문장과 논문 정보가 같은 시점의 자료가 되게 한다.
        with read_only_connection(database_url_from_env()) as conn:
            rows, shelf_rows = read_ingredient_rows(conn), read_shelf_rows(conn)

    @asynccontextmanager
    async def lifespan(_: FastAPI) -> AsyncIterator[None]:
        try:
            yield
        finally:
            if search is not None:
                await run_in_threadpool(search.close)

    app = FastAPI(title="FIT:CH 성분 조회 API (TL-02·TL-03·원료 선반)", lifespan=lifespan)
    attach_data(app, rows, shelf_rows)
    # 자료 준비가 실패해도 열린 연결이 남지 않게 Neo4j는 마지막에 연결한다.
    if connect_search:
        search = paper_search_from_env()
    if search is not None:
        try:
            attach_search(app, search)
        except Exception:
            search.close()  # 서버가 켜지지 않으면 lifespan이 돌지 않는다
            raise
    app.include_router(router)
    return app
