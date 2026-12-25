"""기획 조건과 제조사 공개 정보를 규칙으로 비교한다. 모르는 값은 추측하지 않는다."""

import re
from collections.abc import Iterable

from backend.app.domains.ingredients.catalog import PRODUCT_TYPES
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
# 직접 만들지 않을 수 있어 제조사 목록에 섞지 않고 따로 보여 주는 곳
PARTNER_VENDOR_TYPE = "중개·협업"
FORMULATION_SEPARATOR = "·"
# 전처리(09_manufacturers)가 MOQ 숫자 없이 소량 생산 안내만 있는 곳에 붙이는 머리말
SMALL_BATCH_PREFIX = "소량 안내 있음"
# 공식 페이지 안에서 MOQ 숫자가 서로 다른 곳에 붙이는 머리말
CONFLICTING_MOQ_PREFIX = "MOQ 확인 필요"
# 모든 용량의 MOQ를 적은 곳에 붙이는 머리말. 이때 public_moq는 그중 가장 작은 수량이다.
ALL_VOLUMES_PREFIX = "용량별"
# 표를 대조하며 남긴 내부 메모. 화면에 내보내지 않는다.
INTERNAL_NOTE = re.compile(r"^\[[^\]]*false는 모름\]\s*")
# 전처리가 제조사로 확인되지 않은 곳의 MOQ 앞에 붙이는 표시. 수집한 뒤 확인하지 않은 값이다.
UNCHECKED_MOQ_NOTE = "[MOQ는 확인 전 공개값]"
# '1,000개부터'처럼 수량만 적은 문구. 그 밖의 문구는 용기·처방 등 적용 조건이 붙은 것으로 본다.
PLAIN_MOQ = re.compile(r"[\d,]+개부터")
# '토너·앰플·세럼 기준'처럼 MOQ가 어느 제형의 수량인지 맨 앞에 적은 문구
FORMULATION_BASIS = re.compile(r"(\S+) 기준(?: · |$)")
VOLUME = re.compile(r"\d\s*(?:ml|㎖)", re.IGNORECASE)


def recommend(
    manufacturers: Iterable[Manufacturer], conditions: MatchConditions, vendor_type: str
) -> list[ManufacturerCandidate]:
    """그 구분의 업체만 비교한다. MOQ를 못 맞추는 곳도 빼지 않고 '미충족'으로 뒤에 둔다."""
    candidates = [
        _compare(manufacturer, conditions)
        for manufacturer in manufacturers
        if manufacturer.vendor_type == vendor_type
    ]
    return sorted(candidates, key=lambda candidate: _order(candidate, conditions.quantity))


def _order(
    candidate: ManufacturerCandidate, quantity: int | None
) -> tuple[bool, bool, bool, bool, bool, bool, int, str]:
    return (
        # 미충족인 곳과, 일부 용량의 MOQ만 공개해 미충족으로 단정하지 못하는 곳
        _is_below_moq(quantity, candidate.public_moq),
        # 그 제품을 만드는지가 먼저다. MOQ만 맞는 곳을 앞에 두지 않는다.
        candidate.product_type_status != CONFIRMED,
        candidate.moq_status != "충족",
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


def _depends_on_volume(public_moq: int | None, moq_condition: str | None) -> bool:
    return public_moq is not None and bool(VOLUME.search(moq_condition or ""))


def _has_extra_condition(public_moq: int | None, moq_condition: str | None) -> bool:
    return bool(public_moq and moq_condition and not PLAIN_MOQ.fullmatch(moq_condition))


def _is_below_moq(quantity: int | None, public_moq: int | None) -> bool:
    return quantity is not None and public_moq is not None and quantity < public_moq


def _covers_all_volumes(moq_condition: str | None) -> bool:
    return (moq_condition or "").startswith(ALL_VOLUMES_PREFIX)


def _other_formulation_basis(
    public_moq: int | None, moq_condition: str | None, product_type: str
) -> str | None:
    """공개 MOQ가 다른 제형의 수량이면 그 제형 문구를, 아니면 None을 돌려준다."""
    basis = FORMULATION_BASIS.match(moq_condition or "")
    if public_moq is None or basis is None:
        return None
    names = set(basis[1].split(FORMULATION_SEPARATOR))
    # '용기 기준'처럼 제형이 아닌 문구는 서비스 제품 유형이 하나도 없으므로 걸리지 않는다.
    if names.isdisjoint(PRODUCT_TYPES) or product_type in names:
        return None
    return basis[1]


def _moq_status(
    quantity: int | None, public_moq: int | None, moq_condition: str | None
) -> MoqStatus:
    if quantity is None or public_moq is None:
        return NEEDS_CHECK
    below_moq = _is_below_moq(quantity, public_moq)
    if _depends_on_volume(public_moq, moq_condition):
        # 용량별 MOQ는 문구로만 있어 충족은 단정하지 않는다. 미충족은 모든 용량을 공개한 곳만이다.
        return "미충족" if below_moq and _covers_all_volumes(moq_condition) else NEEDS_CHECK
    return "미충족" if below_moq else "충족"


def _confirmed(value: bool) -> ConfirmedStatus:
    # 표의 false에는 '아님'과 '대조하지 못함'이 섞여 있어 '없음'으로 단정하지 않는다.
    return CONFIRMED if value else NEEDS_CHECK


def _makes(manufacturer: Manufacturer, product_type: str) -> bool:
    # 낱말 전체를 비교한다. '토너패드'만 만드는 곳을 토너 제조사로 보지 않기 위해서다.
    names = (manufacturer.formulations or "").split(FORMULATION_SEPARATOR)
    return product_type in {name.strip() for name in names}


def _product_type_reason(formulations: str | None, product_type: str, makes: bool) -> str:
    if makes and product_type == "세럼":
        # 전처리가 에센스·앰플만 적은 곳에도 세럼을 더하므로, 세럼이라고 적힌 것처럼 쓰지 않는다.
        return "공개된 가능 제형: 세럼(에센스·앰플 포함)"
    if makes:
        return f"공개된 가능 제형: {product_type} 포함"
    if formulations is None:
        return "가능 제형이 공개되지 않았습니다."
    # '기초'처럼 넓게 적은 곳도 있어 못 만든다고 단정하지 않는다.
    return f"공개된 가능 제형에 {product_type} 표기가 없습니다."


def _volume_reason(
    quantity: int | None, public_moq: int, moq_condition: str | None, volume_ml: int | None
) -> str:
    volume = "희망 용량이 미정이라" if volume_ml is None else f"희망 용량 {volume_ml:,}ml에"
    if _is_below_moq(quantity, public_moq):
        below = f"희망 생산 수량 {quantity:,}개가 공개된 가장 작은 수량 {public_moq:,}개보다 적"
        if _covers_all_volumes(moq_condition):
            return f"{below}습니다."
        return f"{below}지만, 일부 용량의 수량이라 {volume} 맞는 수량을 확인해야 합니다."
    return f"공개 MOQ {public_moq:,}개는 용량 조건이 있어 {volume} 맞는 수량을 확인해야 합니다."


def _moq_reason(
    quantity: int | None,
    public_moq: int | None,
    moq_condition: str | None,
    small_batch_notice: bool,
) -> str:
    if small_batch_notice:
        return "소량 생산 안내가 있지만 최소 주문 수량(MOQ)은 공개되지 않았습니다."
    if public_moq is None and (moq_condition or "").startswith(CONFLICTING_MOQ_PREFIX):
        return "공개된 MOQ가 서로 달라 확인이 필요합니다."
    if public_moq is None:
        return "공개된 최소 주문 수량(MOQ)이 없습니다."
    if quantity is None:
        return f"공개 MOQ는 {public_moq:,}개이고 희망 생산 수량은 미정입니다."
    compared = "이상입니다" if quantity >= public_moq else "보다 적습니다"
    return f"희망 생산 수량 {quantity:,}개가 공개 MOQ {public_moq:,}개 {compared}."


def _compare(manufacturer: Manufacturer, conditions: MatchConditions) -> ManufacturerCandidate:
    makes = _makes(manufacturer, conditions.product_type)
    product_type_status = _confirmed(makes)
    registration_status = _confirmed(manufacturer.mfds_registered)
    cgmp_status = _confirmed(manufacturer.cgmp)

    public_moq = manufacturer.public_moq
    moq_condition = _public_condition(manufacturer.moq_condition)
    moq_unchecked = (moq_condition or "").startswith(UNCHECKED_MOQ_NOTE)
    if moq_unchecked:
        moq_condition = moq_condition.removeprefix(UNCHECKED_MOQ_NOTE).strip() or None
    small_batch_notice = _has_small_batch_notice(public_moq, moq_condition)
    depends_on_volume = _depends_on_volume(public_moq, moq_condition)
    other_basis = _other_formulation_basis(public_moq, moq_condition, conditions.product_type)
    has_extra_condition = _has_extra_condition(public_moq, moq_condition)
    moq_status = (
        NEEDS_CHECK
        if moq_unchecked or other_basis
        else _moq_status(conditions.quantity, public_moq, moq_condition)
    )

    if depends_on_volume:
        reasons = [
            _volume_reason(conditions.quantity, public_moq, moq_condition, conditions.volume_ml)
        ]
    elif other_basis:
        reasons = [
            f"공개 MOQ {public_moq:,}개는 {other_basis} 기준이라 {conditions.product_type}에 맞는 "
            "수량을 확인해야 합니다."
        ]
    else:
        reasons = [_moq_reason(conditions.quantity, public_moq, moq_condition, small_batch_notice)]
        if has_extra_condition:
            reasons.append("공개 MOQ에 적용 조건이 있어 실제 수량은 달라질 수 있습니다.")
    if moq_unchecked:
        reasons.append("공개 MOQ는 아직 확인하지 않은 값입니다.")
    formulations = manufacturer.formulations or None
    reasons.append(_product_type_reason(formulations, conditions.product_type, makes))
    if registration_status == CONFIRMED:
        reasons.append("식약처 화장품 제조업 등록이 확인됐습니다.")
    if cgmp_status == CONFIRMED:
        reasons.append("식약처 CGMP 적합 업체입니다.")

    statuses = {
        # 희망 수량만 미정이면 제조사에 물어볼 일이 아니므로 공개 MOQ가 있는지로 정한다.
        "MOQ": _confirmed(public_moq is not None and not moq_unchecked),
        "MOQ 적용 조건": _confirmed(not has_extra_condition),
        f"{conditions.product_type} 생산 가능 여부": product_type_status,
        "제조업 등록": registration_status,
        "CGMP": cgmp_status,
    }
    items_to_confirm = [item for item, status in statuses.items() if status == NEEDS_CHECK]
    items_to_confirm += ["단가(예산 안에서 가능한지)", "납기(출시일에 맞출 수 있는지)"]
    if manufacturer.vendor_type == PARTNER_VENDOR_TYPE:
        reasons.insert(0, "제조사를 연결하거나 함께 개발하는 곳으로, 직접 만들지 않을 수 있습니다.")
        items_to_confirm.insert(0, "실제로 생산하는 제조사")

    return ManufacturerCandidate(
        manufacturer_id=manufacturer.manufacturer_id,
        name=manufacturer.name,
        moq_status=moq_status,
        public_moq=public_moq,
        moq_condition=moq_condition,
        small_batch_notice=small_batch_notice,
        formulations=formulations,
        product_type_status=product_type_status,
        registration_status=registration_status,
        cgmp_status=cgmp_status,
        reasons=reasons,
        items_to_confirm=items_to_confirm,
        official_inquiry_url=manufacturer.official_inquiry_url,
        checked_at=manufacturer.checked_at,
    )
