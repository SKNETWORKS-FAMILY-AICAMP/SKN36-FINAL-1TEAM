"""apply_regulation_additions.py: 붙이는 규칙(데이터 없이)"""

import pytest

from _common import CheckError
from apply_regulation_additions import append_new, updated_status

ROWS = [{"reg_id": "A", "name": "가"}]


def test_append_is_repeatable():
    added = [{"reg_id": "B", "name": "나"}]
    once = append_new(ROWS, added, "reg_id")
    assert [r["reg_id"] for r in once] == ["A", "B"]
    assert append_new(once, added, "reg_id") == once


@pytest.mark.parametrize("row", [{"reg_id": "A", "name": "다"}, {"reg_id": "B"}])
def test_changed_row_or_missing_column_stops(row):
    with pytest.raises(CheckError):
        append_new(ROWS, [row], "reg_id")


def test_country_counts_follow_added_rows():
    text = "규제 1,999행(원문 1,900·식약처 보충 99 | 금지 10·색소 5) · 원문 변환"
    added = [{"list_type": "colorant"}, {"list_type": "prohibited"}]
    assert updated_status(text, "UK", added) == (
        "규제 2,001행(원문 1,902·식약처 보충 99 | 금지 11·색소 6) · 원문 변환"
    )
