"""다른 제품에는 금지인 규제 행의 설명 (_regulation_scope.py)"""

import pytest
from _regulation_scope import (
    NOT_OURS,
    OTHER_LIMIT,
    missing_scope_notes,
    scope_note,
    with_scope_notes,
)

HAIR = "사용한도: 두발용제품류에 5% | 비고: 기타제품에는사용금지"


def row(**changes):
    base = {
        "reg_id": "R1", "ingredient_id": "I1", "jurisdiction_code": "KR", "list_type": "restricted",
        "status": "restricted", "limit_note": "", "leave_on_max_pct": "", "rinse_off_max_pct": "",
        "conditions": HAIR,
    }  # fmt: skip
    return base | changes


@pytest.mark.parametrize(
    ("code", "conditions", "expected"),
    [
        ("KR", HAIR, "두발용"),
        ("KR", "구분: 염모제 | 비고: 기타 제품에는사용금지", "염모제"),
        ("JP", "[범위: 두부에만 쓰는 제품 이외] 상한_100g당: 금지", "머리에만"),
    ],
)
def test_other_products_banned(code, conditions, expected):
    note = scope_note(row(jurisdiction_code=code, conditions=conditions))
    assert expected in note and NOT_OURS in note


def test_soap_only_is_not_called_out_of_scope():
    """고체 비누는 클렌저로 볼 수 있어 '우리 제품 해당 없음'이라고 적지 않음"""
    note = scope_note(row(conditions="배합한도 : 화장 비누에만 사용"))
    assert "토너·세럼·크림" in note and NOT_OURS not in note


def test_only_blank_notes_change():
    rows = [
        row(),
        row(limit_note="수동 확인"),
        row(status="prohibited"),
        row(conditions="한도: 1%"),
    ]
    new = with_scope_notes(rows)
    assert [r["limit_note"] for r in new[1:]] == ["수동 확인", "", ""]
    assert {k: v for k, v in new[0].items() if k != "limit_note"} == {
        k: v for k, v in rows[0].items() if k != "limit_note"
    }
    assert with_scope_notes(new) == new


def test_preservative_limit_is_mentioned():
    other = row(reg_id="R2", list_type="preservative", rinse_off_max_pct="0.5", conditions="0.5%")
    assert with_scope_notes([row(), other])[0]["limit_note"].endswith(OTHER_LIMIT)
    foreign = other | {"jurisdiction_code": "EU"}
    assert OTHER_LIMIT not in with_scope_notes([row(), foreign])[0]["limit_note"]


def test_missing_note_is_found_even_for_unknown_use():
    unknown = row(conditions="사용한도: 새로운용도에 1% | 비고: 기타 제품에는 사용금지")
    assert missing_scope_notes([row(), unknown]) == ["R1", "R1"]
    assert missing_scope_notes(with_scope_notes([row()])) == []
