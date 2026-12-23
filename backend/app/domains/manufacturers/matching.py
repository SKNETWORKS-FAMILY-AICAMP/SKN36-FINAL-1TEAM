"""기획 조건과 제조사 공개 정보를 규칙으로 비교한다. 모르는 값은 추측하지 않는다."""

from collections.abc import Iterable

from backend.app.domains.manufacturers.models import (
    NEEDS_CHECK,
    ConfirmedStatus,
    Manufacturer,
    ManufacturerCandidate,
    MatchConditions,
    MoqStatus,
)

CONFIRMED = "확인"
RECOMMENDED_VENDOR_TYPE = "제조사"
FORMULATION_SEPARATOR = "·"
MOQ_ORDER: dict[MoqStatus, int] = {"충족": 0, "확인 필요": 1, "미충족": 2}


def recommend(
    manufacturers: Iterable[Manufacturer], conditions: MatchConditions
) -> list[ManufacturerCandidate]:
    """MOQ를 못 맞추는 곳도 빼지 않고 뒤에 둔다(화면에 '미충족'으로 보여 준다)."""
    candidates = [
        _compare(manufacturer, conditions)
        for manufacturer in manufacturers
        if manufacturer.vendor_type == RECOMMENDED_VENDOR_TYPE
    ]
    return sorted(candidates, key=_order)


def _order(candidate: ManufacturerCandidate) -> tuple[int, bool, bool, bool, int, str]:
    return (
        MOQ_ORDER[candidate.moq_status],
        candidate.product_type_status != CONFIRMED,
        candidate.cgmp_status != CONFIRMED,
        candidate.public_moq is None,
        candidate.public_moq or 0,
        candidate.name,
    )


def _moq_status(quantity: int | None, public_moq: int | None) -> MoqStatus:
    if quantity is None or public_moq is None:
        return NEEDS_CHECK
    return "충족" if quantity >= public_moq else "미충족"


def _confirmed(value: bool) -> ConfirmedStatus:
    # 표의 false에는 '아님'과 '대조하지 못함'이 섞여 있어 '없음'으로 단정하지 않는다.
    return CONFIRMED if value else NEEDS_CHECK


def _makes(manufacturer: Manufacturer, product_type: str) -> bool:
    # 낱말 전체를 비교한다. '토너패드'만 만드는 곳을 토너 제조사로 보지 않기 위해서다.
    names = (manufacturer.formulations or "").split(FORMULATION_SEPARATOR)
    return product_type in {name.strip() for name in names}


def _moq_reason(quantity: int | None, public_moq: int | None) -> str:
    if public_moq is None:
        return "공개된 최소 주문 수량(MOQ)이 없습니다."
    if quantity is None:
        return f"공개 MOQ는 {public_moq:,}개이고 희망 생산 수량은 미정입니다."
    compared = "이상입니다" if quantity >= public_moq else "보다 적습니다"
    return f"희망 생산 수량 {quantity:,}개가 공개 MOQ {public_moq:,}개 {compared}."


def _compare(manufacturer: Manufacturer, conditions: MatchConditions) -> ManufacturerCandidate:
    moq_status = _moq_status(conditions.quantity, manufacturer.public_moq)
    product_type_status = _confirmed(_makes(manufacturer, conditions.product_type))
    registration_status = _confirmed(manufacturer.mfds_registered)
    cgmp_status = _confirmed(manufacturer.cgmp)

    reasons = [_moq_reason(conditions.quantity, manufacturer.public_moq)]
    if product_type_status == CONFIRMED:
        reasons.append(f"공개된 가능 제형: {conditions.product_type} 포함")
    if registration_status == CONFIRMED:
        reasons.append("식약처 화장품 제조업 등록이 확인됐습니다.")
    if cgmp_status == CONFIRMED:
        reasons.append("식약처 CGMP 적합 업체입니다.")

    statuses = {
        # 희망 수량만 미정이면 제조사에 물어볼 일이 아니므로 공개 MOQ가 있는지로 정한다.
        "MOQ": _confirmed(manufacturer.public_moq is not None),
        f"{conditions.product_type} 생산 가능 여부": product_type_status,
        "제조업 등록": registration_status,
        "CGMP": cgmp_status,
    }
    items_to_confirm = [item for item, status in statuses.items() if status == NEEDS_CHECK]
    items_to_confirm += ["단가(예산 안에서 가능한지)", "납기(출시일에 맞출 수 있는지)"]

    return ManufacturerCandidate(
        manufacturer_id=manufacturer.manufacturer_id,
        name=manufacturer.name,
        moq_status=moq_status,
        public_moq=manufacturer.public_moq,
        moq_condition=manufacturer.moq_condition,
        product_type_status=product_type_status,
        registration_status=registration_status,
        cgmp_status=cgmp_status,
        reasons=reasons,
        items_to_confirm=items_to_confirm,
        official_inquiry_url=manufacturer.official_inquiry_url,
        checked_at=manufacturer.checked_at,
    )
