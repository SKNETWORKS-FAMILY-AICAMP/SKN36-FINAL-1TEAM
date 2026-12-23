"""기획 조건과 제조사 공개 정보를 규칙으로 비교한다. 모르는 값은 추측하지 않는다."""

import re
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
# 전처리(09_manufacturers)가 MOQ 숫자 없이 소량 생산 안내만 있는 곳에 붙이는 머리말
SMALL_BATCH_PREFIX = "소량 안내 있음"
# 표를 대조하며 남긴 내부 메모. 화면에 내보내지 않는다.
INTERNAL_NOTE = re.compile(r"^\[[^\]]*false는 모름\]\s*")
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


def _order(candidate: ManufacturerCandidate) -> tuple[int, bool, bool, bool, bool, int, str]:
    return (
        MOQ_ORDER[candidate.moq_status],
        candidate.product_type_status != CONFIRMED,
        # MOQ를 모르는 곳이 많아, 소량 생산 안내가 있는 곳을 먼저 문의하게 한다.
        candidate.public_moq is None and not candidate.small_batch_notice,
        candidate.cgmp_status != CONFIRMED,
        candidate.public_moq is None,
        candidate.public_moq or 0,
        candidate.name,
    )


def _has_small_batch_notice(public_moq: int | None, moq_condition: str | None) -> bool:
    return public_moq is None and (moq_condition or "").startswith(SMALL_BATCH_PREFIX)


def _public_condition(moq_condition: str | None) -> str | None:
    return INTERNAL_NOTE.sub("", moq_condition or "") or None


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


def _moq_reason(quantity: int | None, public_moq: int | None, small_batch_notice: bool) -> str:
    if small_batch_notice:
        return "소량 생산 안내가 있지만 최소 주문 수량(MOQ)은 공개되지 않았습니다."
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

    moq_condition = _public_condition(manufacturer.moq_condition)
    small_batch_notice = _has_small_batch_notice(manufacturer.public_moq, moq_condition)

    reasons = [_moq_reason(conditions.quantity, manufacturer.public_moq, small_batch_notice)]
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
        moq_condition=moq_condition,
        small_batch_notice=small_batch_notice,
        product_type_status=product_type_status,
        registration_status=registration_status,
        cgmp_status=cgmp_status,
        reasons=reasons,
        items_to_confirm=items_to_confirm,
        official_inquiry_url=manufacturer.official_inquiry_url,
        checked_at=manufacturer.checked_at,
    )
