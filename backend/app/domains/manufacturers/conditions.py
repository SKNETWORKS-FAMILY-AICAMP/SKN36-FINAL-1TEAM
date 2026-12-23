"""조건을 사람이 읽는 말로 바꾸고, 추천을 만든 조건과 지금 조건을 비교한다."""

from backend.app.domains.manufacturers.models import (
    COUNTRY_NAMES,
    ChangedItem,
    MatchConditions,
    ReviewRequest,
    ReviewResult,
)

UNDECIDED = "미정"
# 문의 초안과 재검토에 쓰는 조건. 용량(volume_ml)은 쓰지 않기로 했다.
CONDITION_LABELS = {
    "market_country": "판매 국가",
    "product_type": "제품 유형",
    "quantity": "희망 생산 수량",
    "budget": "예상 총예산",
    "launch_date": "예상 출시일",
}
CONDITION_UNITS = {"quantity": "개", "budget": "만원"}


def condition_text(conditions: MatchConditions, field: str) -> str:
    value = getattr(conditions, field)
    if value is None:
        return UNDECIDED
    if field == "market_country":
        return COUNTRY_NAMES[value]
    if field in CONDITION_UNITS:
        return f"{value:,}{CONDITION_UNITS[field]}"
    return str(value)


def review(request: ReviewRequest) -> ReviewResult:
    before, after = request.recommended.conditions, request.current.conditions
    changed = [
        ChangedItem(
            field=field,
            label=label,
            before=condition_text(before, field),
            after=condition_text(after, field),
        )
        for field, label in CONDITION_LABELS.items()
        if getattr(before, field) != getattr(after, field)
    ]
    return ReviewResult(
        recommended_version=request.recommended.condition_version,
        current_version=request.current.condition_version,
        needs_review=bool(changed),
        changed_items=changed,
    )
