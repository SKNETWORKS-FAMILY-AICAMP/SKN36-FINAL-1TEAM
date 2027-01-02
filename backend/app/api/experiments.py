"""실험 비교 계산. Django(web/)만 부르는 내부 API이고 아무것도 저장하지 않는다."""

from fastapi import APIRouter, Depends

from backend.app.api.internal import require_internal_key
from backend.app.domains.experiments.compare import CompareRequest, Comparison, compare

router = APIRouter(
    prefix="/internal/experiments",
    tags=["실험 비교"],
    dependencies=[Depends(require_internal_key)],
)


@router.post("/compare")
def compare_experiments(request: CompareRequest) -> Comparison:
    return compare(request)
