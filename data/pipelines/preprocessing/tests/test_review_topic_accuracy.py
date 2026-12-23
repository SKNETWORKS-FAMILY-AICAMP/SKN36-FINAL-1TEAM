"""사람 검수표로 정확도를 계산하는 규칙"""

import importlib

import pytest

accuracy = importlib.import_module("28_review_topic_accuracy")
COLUMNS = accuracy.SIDES["만족"]


def row(ai, verdict, fixed=""):
    return {"번호": 1, **dict(zip(COLUMNS, (ai, verdict, fixed), strict=True))}


def test_counts_hits_extras_and_misses():
    rows = [row("보습;향", "맞음"), row("보습", "틀림", "흡수"), row("없음", "틀림", "향")]
    hit, extra, missed, used = accuracy.score(rows, COLUMNS)
    assert (hit["보습"], hit["향"], extra["보습"], missed["흡수"], missed["향"]) == (1, 1, 1, 1, 1)
    assert used == 3


def test_unjudged_and_unknown_are_not_counted():
    assert accuracy.score([row("보습", None), row("향", "모름")], COLUMNS)[3] == 0


def test_wrong_without_answer_stops():
    with pytest.raises(ValueError, match="고칠 주제"):
        accuracy.truth(row("보습", "틀림"), COLUMNS)


def test_small_support_is_marked():
    assert accuracy.summary("만족", "향", 3, 1, 0)["비고"] == "표본 적음"
    assert accuracy.summary("만족", "향", 30, 0, 0)["F1"] == 1
