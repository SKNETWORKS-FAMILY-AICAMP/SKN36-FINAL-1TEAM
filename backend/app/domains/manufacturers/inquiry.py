"""제조사 문의 초안. 정해진 양식에 조건을 채우기만 하고 발송하지 않는다."""

from collections.abc import Mapping

from backend.app.domains.manufacturers.conditions import CONDITION_LABELS, condition_text
from backend.app.domains.manufacturers.matching import (
    PARTNER_VENDOR_TYPE,
    RECOMMENDED_VENDOR_TYPE,
)
from backend.app.domains.manufacturers.models import (
    DataMode,
    InquiryDraft,
    InquiryRequest,
    Manufacturer,
)

# 추천 결과에 나오는 구분만 문의할 수 있다. 제조업이 아니거나 확인되지 않은 곳은 뺀다.
INQUIRY_VENDOR_TYPES = (RECOMMENDED_VENDOR_TYPE, PARTNER_VENDOR_TYPE)
QUESTIONS = (
    "위 제품 유형과 수량으로 생산할 수 있는지, 최소 주문 수량(MOQ)은 몇 개인지",
    "예상 단가와 견적에 포함되는 항목(내용물·용기·포장·시험 비용)",
    "샘플 제작부터 납품까지 걸리는 기간",
    "화장품 제조업 등록과 CGMP 적합 여부",
    "판매 국가 수출에 필요한 서류를 받을 수 있는지",
)
PARTNER_QUESTION = "실제로 생산하는 제조사가 어디인지"


def find_inquiry_target(
    manufacturers: Mapping[int, Manufacturer], manufacturer_id: int
) -> Manufacturer | None:
    found = manufacturers.get(manufacturer_id)
    return found if found and found.vendor_type in INQUIRY_VENDOR_TYPES else None


def write_inquiry(
    manufacturer: Manufacturer, request: InquiryRequest, data_mode: DataMode
) -> InquiryDraft:
    conditions = request.conditions
    is_partner = manufacturer.vendor_type == PARTNER_VENDOR_TYPE
    questions = (PARTNER_QUESTION, *QUESTIONS) if is_partner else QUESTIONS
    lines = [
        "안녕하세요.",
        f"{conditions.product_type} 제품 '{request.product_name}'의 생산을 준비하고 있어 "
        "문의드립니다.",
        "",
        "[기획 조건]",
        *(
            f"- {label}: {condition_text(conditions, field)}"
            for field, label in CONDITION_LABELS.items()
        ),
        "",
        "[확인하고 싶은 내용]",
        *(f"{number}. {question}" for number, question in enumerate(questions, start=1)),
        "",
        "검토 후 회신 부탁드립니다. 감사합니다.",
    ]
    return InquiryDraft(
        data_mode=data_mode,
        manufacturer_id=manufacturer.manufacturer_id,
        condition_version=request.condition_version,
        subject=f"[생산 문의] {request.product_name} ({conditions.product_type})",
        body="\n".join(lines),
        official_inquiry_url=manufacturer.official_inquiry_url,
    )
