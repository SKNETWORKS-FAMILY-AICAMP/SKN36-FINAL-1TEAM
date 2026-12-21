"""성분 후보(TL-02)·문헌 근거(TL-03) 조회 API.

연결 형식은 docs/api/first-integration.md의 `FITCH_TL02_URL`, `FITCH_TL03_URL`과 같다.
랩실 서버와 따로 실행하고, 랩실 서버의 두 주소에 이 API 주소를 넣는다.
"""

from pathlib import Path
from typing import cast

from fastapi import APIRouter, FastAPI, Request

from backend.app.ai.tools.lab_tools import (
    CandidateQuery,
    CandidateResponse,
    EvidenceQuery,
    EvidenceResponse,
)
from backend.app.domains.ingredients.candidates import find_candidates
from backend.app.domains.ingredients.catalog import (
    IngredientCatalog,
    data_dir_from_env,
    load_catalog,
)
from backend.app.domains.ingredients.evidence import EvidenceIndex, find_evidence, load_evidence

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
    return EvidenceResponse(facts=find_evidence(get_catalog(request), index, query))


def create_app(data_dir: Path | None = None) -> FastAPI:
    folder = data_dir if data_dir is not None else data_dir_from_env()
    app = FastAPI(title="FIT:CH 성분 조회 API (TL-02·TL-03)")
    # 사전은 서버를 켤 때 한 번 만들고 요청마다 다시 읽지 않는다.
    catalog = load_catalog(folder)
    app.state.ingredient_catalog = catalog
    app.state.evidence_index = load_evidence(folder, catalog)
    app.include_router(router)
    return app
