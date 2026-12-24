"""제조사 추천·문의 초안 API(TL-09). 랩실 서버와 따로 실행한다."""

import json
from pathlib import Path

from fastapi import APIRouter, FastAPI, HTTPException, Request

from backend.app.domains.ingredients.source import database_url_from_env
from backend.app.domains.manufacturers.conditions import review
from backend.app.domains.manufacturers.inquiry import write_inquiry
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
from backend.app.domains.manufacturers.source import read_manufacturers

SAMPLE_PATH = Path(__file__).parents[4] / "data/fixtures/manufacturers/sample_manufacturers.json"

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
    found = request.app.state.manufacturers.get(query.manufacturer_id)
    if found is None or found.vendor_type not in (
        RECOMMENDED_VENDOR_TYPE,
        PARTNER_VENDOR_TYPE,
    ):
        raise HTTPException(status_code=404, detail="문의할 수 있는 업체를 찾을 수 없습니다.")
    return write_inquiry(found, query, request.app.state.data_mode)


def load_sample(path: Path = SAMPLE_PATH) -> list[Manufacturer]:
    rows = json.loads(path.read_text(encoding="utf-8"))["manufacturers"]
    return [Manufacturer.model_validate(row) for row in rows]


def create_app(manufacturers: list[Manufacturer] | None = None) -> FastAPI:
    """manufacturers를 주지 않으면 FITCH_DATABASE_URL의 DB에서 읽는다."""
    if manufacturers is None:
        manufacturers = read_manufacturers(database_url_from_env())
    return _build_app(manufacturers, "recorded")


def create_sample_app() -> FastAPI:
    """DB 없이 가상 제조사로 켠다. 실제 자료로 오해하지 않게 응답에 `sample`로 표시한다."""
    return _build_app(load_sample(), "sample")


def _build_app(manufacturers: list[Manufacturer], data_mode: DataMode) -> FastAPI:
    app = FastAPI(title="FIT:CH 제조사 추천 API (TL-09)")
    app.state.data_mode = data_mode
    app.state.manufacturers = {row.manufacturer_id: row for row in manufacturers}
    app.include_router(router)
    return app
