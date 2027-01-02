"""제조사 비교 규칙(TL-09). DB 없이 돈다. 문구는 실제 조사 자료에서 가져왔다."""

from datetime import date
from typing import Any

import pytest

from backend.app.domains.manufacturers.matching import Candidate, Offer, rank


def offer(**values: Any) -> Offer:
    base = {
        "manufacturer_id": 1,
        "company_name": "시험 제조사",
        "moq_min": 1000,
        "moq_condition": "1,000개부터",
        "supported_forms_text": "토너·세럼·크림",
        "contact_url": "https://example.com/contact",
        "checked_on": date(2026, 12, 23),
        "is_cgmp_listed": True,
    }
    return Offer.model_validate(base | values)


def compare(product_type: Any = "serum", quantity: int | None = 1000, **values: Any) -> Candidate:
    return rank([offer(**values)], product_type, quantity)[0]


@pytest.mark.parametrize(
    ("quantity", "moq", "condition", "product_type", "expected"),
    [
        (1000, 1000, "1,000개부터", "serum", "충족"),
        (999, 1000, "1,000개부터", "serum", "미충족"),
        (None, 1000, "1,000개부터", "serum", "확인 필요"),
        (1000, None, "MOQ 비공개 · 문의 필요", "serum", "확인 필요"),
        (100, 100, "프리몰드 용기 기준 · 디자인 용기 5,000개", "serum", "충족"),
        # 일부 용량의 수량만 알면 많아도 적어도 단정하지 않는다
        (9000, 5000, "300~500ml 기준만 해당 · 다른 용량 상담 필요", "toner", "확인 필요"),
        (100, 5000, "300~500ml 기준만 해당 · 다른 용량 상담 필요", "toner", "확인 필요"),
        (9000, 1000, "용량별: 100mL 이상 1,000개 · 15mL 이하 5,000개", "toner", "확인 필요"),
        (100, 1000, "용량별: 100mL 이상 1,000개 · 15mL 이하 5,000개", "toner", "미충족"),
        # 다른 제형의 수량
        (1000, 1000, "토너·앰플·세럼 기준", "serum", "충족"),
        (1000, 1000, "토너·앰플·세럼 기준", "cream", "확인 필요"),
        (1000, 1000, "에센스 기준", "serum", "충족"),
    ],
)
def test_moq_status(
    quantity: int | None, moq: int | None, condition: str, product_type: str, expected: str
) -> None:
    found = compare(product_type, quantity, moq_min=moq, moq_condition=condition)
    assert found.moq_status == expected


@pytest.mark.parametrize(
    ("text", "product_type", "expected"),
    [
        ("토너·에센스", "serum", "확인"),
        ("앰플·크림", "serum", "확인"),
        ("토너패드·세럼", "toner", "확인 필요"),
        ("아이크림·선크림", "cream", "확인 필요"),
        ("스킨케어", "cream", "확인 필요"),
        (None, "cream", "확인 필요"),
    ],
)
def test_product_type_matches_whole_words(
    text: str | None, product_type: str, expected: str
) -> None:
    found = compare(product_type, supported_forms_text=text)
    assert found.product_type_status == expected
    assert any("생산 가능 여부" in item for item in found.items_to_confirm) == (
        expected == "확인 필요"
    )


def test_essence_is_not_reported_as_serum() -> None:
    reasons = compare(supported_forms_text="토너·에센스").reasons
    assert "공개된 가능 제형: 에센스" in reasons


def test_unknown_values_are_listed_to_confirm() -> None:
    found = compare(moq_min=None, moq_condition="소량 안내 있음: 문의", is_cgmp_listed=False)
    assert found.small_batch_notice
    assert found.cgmp_status == "확인 필요"
    assert found.items_to_confirm == ["MOQ", "CGMP", "단가", "납기"]


def test_order() -> None:
    def named(name: str, **values: Any) -> Offer:
        return offer(company_name=name, **values)

    hidden = {"moq_min": None, "moq_condition": "MOQ 비공개 · 문의 필요"}
    small = {"moq_min": None, "moq_condition": "소량 안내 있음: 문의"}
    offers = [
        named("수량 부족", moq_min=5000, moq_condition="5,000개부터"),
        named("유형 모름", supported_forms_text="스킨케어"),
        named("비공개", **hidden),
        named("비공개, CGMP 모름", **hidden, is_cgmp_listed=False),
        named("소량 안내", **small, is_cgmp_listed=False),
        named("충족 1000"),
        named("충족 300", moq_min=300, moq_condition="300개부터"),
        named("충족, CGMP 모름", moq_min=100, is_cgmp_listed=False),
    ]
    assert [c.name for c in rank(offers, "serum", 1000)] == [
        "충족 300",
        "충족 1000",
        "충족, CGMP 모름",
        "소량 안내",
        "비공개",
        "비공개, CGMP 모름",
        "유형 모름",
        "수량 부족",
    ]
