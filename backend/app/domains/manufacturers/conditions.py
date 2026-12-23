"""조건을 사람이 읽는 말로 바꾸고, 추천을 만든 조건과 지금 조건을 비교한다."""

from backend.app.domains.manufacturers.models import (
    ChangedItem,
    MatchConditions,
    ReviewRequest,
    ReviewResult,
)

UNDECIDED = "미정"
CONDITION_LABELS = {
    "market_country": "판매 국가",
    "product_type": "제품 유형",
    "quantity": "희망 생산 수량",
    "budget": "예상 총예산",
    "volume_ml": "용량",
    "launch_date": "예상 출시일",
}
CONDITION_UNITS = {"quantity": "개", "budget": "만원", "volume_ml": "ml"}
COUNTRY_NAMES = {
    "DE": "독일",
    "ES": "스페인",
    "FR": "프랑스",
    "GB": "영국",
    "ID": "인도네시아",
    "IT": "이탈리아",
    "JP": "일본",
    "KR": "한국",
    "MX": "멕시코",
    "MY": "말레이시아",
    "PH": "필리핀",
    "SG": "싱가포르",
    "TH": "태국",
    "US": "미국",
    "VN": "베트남",
}


def condition_text(conditions: MatchConditions, field: str) -> str:
    value = getattr(conditions, field)
    if value is None:
        return UNDECIDED
    if field == "market_country":
        return COUNTRY_NAMES.get(value, value)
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
