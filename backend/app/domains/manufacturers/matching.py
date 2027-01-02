"""제조사 비교 규칙(TL-09). 모르는 값은 추측하지 않고 '확인 필요'로 둔다.

규칙은 예전 저장소의 제조사 추천(강민지)을 따른다. 단가와 납기는 공개 자료가 없어 비교하지 않는다.
"""

import re
from collections.abc import Iterable
from datetime import date
from typing import Literal

from pydantic import BaseModel

CONFIRMED = "확인"
NEEDS_CHECK = "확인 필요"
ProductType = Literal["serum", "toner", "cream"]
PRODUCT_NAMES: dict[ProductType, str] = {"serum": "세럼", "toner": "토너", "cream": "크림"}
# 에센스와 앰플은 세럼으로 본다(2027-01-02 결정).
PRODUCT_WORDS: dict[ProductType, frozenset[str]] = {
    "serum": frozenset({"세럼", "에센스", "앰플"}),
    "toner": frozenset({"토너"}),
    "cream": frozenset({"크림"}),
}
ALL_WORDS = frozenset().union(*PRODUCT_WORDS.values())

# 조사 자료의 moq_condition이 시작하는 문구
SMALL_BATCH_PREFIX = "소량 안내 있음"
CONFLICTING_MOQ_PREFIX = "MOQ 확인 필요"
ALL_VOLUMES_PREFIX = "용량별"  # 모든 용량의 수량을 적은 곳. moq_min은 그중 가장 작은 수량이다.
# '1,000개부터'처럼 수량만 적은 문구. 그 밖의 문구는 용기·처방 등 조건이 붙은 것으로 본다.
PLAIN_MOQ = re.compile(r"[\d,]+개부터")
# '토너·앰플·세럼 기준'처럼 어느 제형의 수량인지 맨 앞에 적은 문구
FORMULATION_BASIS = re.compile(r"(\S+) 기준(?: · |$)")
VOLUME = re.compile(r"\d\s*(?:ml|㎖)", re.IGNORECASE)


class Offer(BaseModel):
    """v_manufacturer_candidate 한 행. 이 View에는 제조업 등록이 확인된 곳만 있다."""

    manufacturer_id: int
    company_name: str
    moq_min: int | None
    moq_condition: str | None
    supported_forms_text: str | None
    contact_url: str | None
    checked_on: date
    is_cgmp_listed: bool


class Candidate(BaseModel):
    manufacturer_id: int
    name: str
    moq_status: Literal["충족", "미충족", "확인 필요"]
    public_moq: int | None
    moq_condition: str | None
    # MOQ 숫자는 없고 소량 생산 안내만 있는 곳
    small_batch_notice: bool
    product_type_status: Literal["확인", "확인 필요"]
    formulations: str | None
    registration_status: Literal["확인"] = CONFIRMED
    # 명단에 없다는 것이 인증이 없다는 뜻은 아니다.
    cgmp_status: Literal["확인", "확인 필요"]
    unit_price_status: Literal["확인 필요"] = NEEDS_CHECK
    lead_time_status: Literal["확인 필요"] = NEEDS_CHECK
    reasons: list[str]
    items_to_confirm: list[str]
    inquiry_url: str | None
    checked_on: date


def rank(
    offers: Iterable[Offer], product_type: ProductType, quantity: int | None
) -> list[Candidate]:
    """수량이 모자라는 곳도 빼지 않고 맨 뒤에 둔다."""
    candidates = [_compare(offer, product_type, quantity) for offer in offers]
    return sorted(
        candidates,
        key=lambda c: (
            _is_below(quantity, c.public_moq),
            c.product_type_status != CONFIRMED,
            c.moq_status != "충족",
            c.public_moq is None and not c.small_batch_notice,
            c.cgmp_status != CONFIRMED,
            c.public_moq is None,
            c.public_moq or 0,
            c.name,
            c.manufacturer_id,
        ),
    )


def _is_below(quantity: int | None, moq: int | None) -> bool:
    return quantity is not None and moq is not None and quantity < moq


def _words(text: str | None) -> set[str]:
    # 낱말 전체를 비교한다. '토너패드'만 만드는 곳은 토너 제조사가 아니다.
    return {word.strip() for word in (text or "").split("·")}


def _other_basis(condition: str, product_type: ProductType) -> str | None:
    """MOQ가 다른 제형의 수량이면 그 제형 문구를 돌려준다."""
    basis = FORMULATION_BASIS.match(condition)
    if basis is None:
        return None
    words = _words(basis[1])
    # '용기 기준'처럼 제형이 아닌 문구는 제품 유형 낱말이 하나도 없다.
    if words.isdisjoint(ALL_WORDS) or words & PRODUCT_WORDS[product_type]:
        return None
    return basis[1]


def _moq(
    offer: Offer, product_type: ProductType, quantity: int | None
) -> tuple[Literal["충족", "미충족", "확인 필요"], list[str]]:
    moq, condition = offer.moq_min, offer.moq_condition or ""
    if moq is None:
        if condition.startswith(SMALL_BATCH_PREFIX):
            reason = "소량 생산 안내가 있지만 최소 주문 수량(MOQ)은 공개되지 않았습니다."
        elif condition.startswith(CONFLICTING_MOQ_PREFIX):
            reason = "공개된 MOQ가 서로 달라 확인이 필요합니다."
        else:
            reason = "공개된 최소 주문 수량(MOQ)이 없습니다."
        return NEEDS_CHECK, [reason]
    below = _is_below(quantity, moq)
    if VOLUME.search(condition):
        if below and condition.startswith(ALL_VOLUMES_PREFIX):
            return "미충족", [
                f"희망 수량 {quantity:,}개가 공개된 가장 작은 수량 {moq:,}개보다 적습니다."
            ]
        return NEEDS_CHECK, [
            f"공개 MOQ {moq:,}개는 용량 조건이 있어 희망 용량에 맞는 수량을 확인해야 합니다."
        ]
    if basis := _other_basis(condition, product_type):
        return NEEDS_CHECK, [
            f"공개 MOQ {moq:,}개는 {basis} 기준이라 {PRODUCT_NAMES[product_type]}에 맞는 "
            "수량을 확인해야 합니다."
        ]
    extra = (
        ["공개 MOQ에 적용 조건이 있어 실제 수량은 달라질 수 있습니다."]
        if _has_extra_condition(offer)
        else []
    )
    if quantity is None:
        return NEEDS_CHECK, [f"공개 MOQ는 {moq:,}개이고 희망 수량은 미정입니다.", *extra]
    compared = "보다 적습니다" if below else " 이상입니다"
    return (
        "미충족" if below else "충족",
        [f"희망 수량 {quantity:,}개가 공개 MOQ {moq:,}개{compared}.", *extra],
    )


def _has_extra_condition(offer: Offer) -> bool:
    return bool(offer.moq_min and offer.moq_condition) and not PLAIN_MOQ.fullmatch(
        offer.moq_condition or ""
    )


def _product_type(offer: Offer, product_type: ProductType) -> tuple[bool, str]:
    name = PRODUCT_NAMES[product_type]
    found = _words(offer.supported_forms_text) & PRODUCT_WORDS[product_type]
    if found:
        # 에센스나 앰플만 적은 곳을 세럼이라고 적은 것처럼 쓰지 않는다.
        return True, f"공개된 가능 제형: {'·'.join(sorted(found))}"
    if not offer.supported_forms_text:
        return False, "가능 제형이 공개되지 않았습니다."
    # '기초'처럼 넓게 적은 곳도 있어 못 만든다고 단정하지 않는다.
    return False, f"공개된 가능 제형에 {name} 표기가 없습니다."


def _compare(offer: Offer, product_type: ProductType, quantity: int | None) -> Candidate:
    moq_status, reasons = _moq(offer, product_type, quantity)
    makes, product_reason = _product_type(offer, product_type)
    reasons = [*reasons, product_reason, "식약처 화장품 제조업 등록이 확인됐습니다."]
    if offer.is_cgmp_listed:
        reasons.append("식약처 CGMP 적합 업체 명단에 있습니다.")
    to_confirm = {
        "MOQ": offer.moq_min is None,
        "MOQ 적용 조건": _has_extra_condition(offer),
        f"{PRODUCT_NAMES[product_type]} 생산 가능 여부": not makes,
        "CGMP": not offer.is_cgmp_listed,
        "단가": True,
        "납기": True,
    }
    return Candidate(
        manufacturer_id=offer.manufacturer_id,
        name=offer.company_name,
        moq_status=moq_status,
        public_moq=offer.moq_min,
        moq_condition=offer.moq_condition,
        small_batch_notice=offer.moq_min is None
        and (offer.moq_condition or "").startswith(SMALL_BATCH_PREFIX),
        product_type_status=CONFIRMED if makes else NEEDS_CHECK,
        formulations=offer.supported_forms_text,
        cgmp_status=CONFIRMED if offer.is_cgmp_listed else NEEDS_CHECK,
        reasons=reasons,
        items_to_confirm=[item for item, needed in to_confirm.items() if needed],
        inquiry_url=offer.contact_url,
        checked_on=offer.checked_on,
    )
