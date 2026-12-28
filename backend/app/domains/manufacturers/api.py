"""제조사 추천·문의 초안 API(TL-09). 공통 앱에 붙어 있고 따로 켤 수도 있다."""

from fastapi import APIRouter, FastAPI, HTTPException, Request

from backend.app.core.reference_db import database_url_from_env, read_only_connection
from backend.app.domains.manufacturers.conditions import review
from backend.app.domains.manufacturers.inquiry import find_inquiry_target, write_inquiry
from backend.app.domains.manufacturers.matching import (
    PARTNER_VENDOR_TYPE,
    RECOMMENDED_VENDOR_TYPE,
    recommend,
)
from backend.app.domains.manufacturers.models import (
    ConditionSnapshot,
    DataMode,
    InquiryDraft,
    InquiryRequest,
    Manufacturer,
    Recommendation,
    ReviewRequest,
    ReviewResult,
)
from backend.app.domains.manufacturers.source import load_sample, read_manufacturers

router = APIRouter(prefix="/api/manufacturers", tags=["제조사 추천 (TL-09)"])


@router.post("/recommendations")
def recommendations(query: ConditionSnapshot, request: Request) -> Recommendation:
    manufacturers = request.app.state.manufacturers.values()
    return Recommendation(
        condition_version=query.condition_version,
        conditions=query.conditions,
        data_mode=request.app.state.data_mode,
        candidates=recommend(manufacturers, query.conditions, RECOMMENDED_VENDOR_TYPE),
        partners=recommend(manufacturers, query.conditions, PARTNER_VENDOR_TYPE),
    )


@router.post("/recommendations/review")
def review_recommendation(query: ReviewRequest) -> ReviewResult:
    return review(query)


@router.post("/inquiry-drafts")
def inquiry_draft(query: InquiryRequest, request: Request) -> InquiryDraft:
    found = find_inquiry_target(request.app.state.manufacturers, query.manufacturer_id)
    if found is None:
        raise HTTPException(status_code=404, detail="문의할 수 있는 업체를 찾을 수 없습니다.")
    return write_inquiry(found, query, request.app.state.data_mode)


def attach_data(app: FastAPI, manufacturers: list[Manufacturer], data_mode: DataMode) -> None:
    """자료와 그 구분을 함께 받는다. 가상 업체에 `recorded`가 저절로 붙지 않게 하기 위해서다."""
    app.state.data_mode = data_mode
    app.state.manufacturers = {row.manufacturer_id: row for row in manufacturers}


def create_app() -> FastAPI:
    """FITCH_DATABASE_URL의 DB에서 제조사를 읽어 켠다."""
    with read_only_connection(database_url_from_env()) as conn:
        manufacturers = read_manufacturers(conn)
    return build_app(manufacturers, "recorded")


def create_sample_app() -> FastAPI:
    """DB 없이 가상 제조사로 켠다. 실제 자료로 오해하지 않게 응답에 `sample`로 표시한다."""
    return build_app(load_sample(), "sample")


def build_app(manufacturers: list[Manufacturer], data_mode: DataMode) -> FastAPI:
    app = FastAPI(title="FIT:CH 제조사 추천 API (TL-09)")
    attach_data(app, manufacturers, data_mode)
    app.include_router(router)
    return app
