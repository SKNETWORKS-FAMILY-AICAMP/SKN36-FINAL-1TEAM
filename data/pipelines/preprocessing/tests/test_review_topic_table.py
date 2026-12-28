"""31_review_topic_table.py: 합성 집계로 확인한다."""

import importlib

import pytest
from _common import CheckError, table_cols

table = importlib.import_module("31_review_topic_table")


def topic(**change):
    return {
        "country": "JPN",
        "product_type": "세럼",
        "topic": "보습",
        "praise_n": "14",
        "complaint_n": "1",
        "texts": "188",
        "products": "8",
        "top_product_pct": "37.2",
        "data_status": "사용 가능",
        "first_date": "2025-04-07",
        "last_date": "2026-03-15",
    } | change


def test_country_total_is_left_out():
    rows = table.build([topic(), topic(product_type="전체")], 2)
    assert [r["product_type"] for r in rows] == ["serum"]
    assert set(rows[0]) == set(table_cols("review_topics"))
    assert (rows[0]["praise_count"], rows[0]["text_count"]) == ("14", "188")


@pytest.mark.parametrize(
    "rows",
    [
        [],
        [topic(), topic()],
        [topic(product_type="앰플")],
        [topic(data_status="분류 전")],
    ],
)
def test_wrong_input_stops(rows):
    with pytest.raises(CheckError):
        table.build(rows, 2)
