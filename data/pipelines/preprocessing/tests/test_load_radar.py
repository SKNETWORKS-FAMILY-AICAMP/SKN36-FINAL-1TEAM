# load_radar.py 테스트 — DB 없이 저장소의 목업과 SQL 글자만 본다
import copy
import json

import load_radar as lr
import pytest
from _common import _TABLES, CheckError


@pytest.fixture(scope="module")
def mock():
    with open(lr.MOCK, encoding="utf-8") as f:
        return json.load(f)


def test_row_counts_and_columns_follow_design(mock):
    data = lr.rows(mock)
    markets = len(mock["market_index"])
    assert [len(data[t]) for t in lr.TABLES] == [markets * 3, markets * 3 * 8]
    for table in lr.TABLES:
        assert all(list(r) == [c[0] for c in _TABLES[table]] for r in data[table])


def test_required_columns_are_filled(mock):
    data = lr.rows(mock)
    for table in lr.TABLES:
        required = [c[0] for c in _TABLES[table] if c[4]]
        assert all(r[c] not in (None, "") for r in data[table] for c in required)


def test_values_match_mock(mock):
    data = lr.rows(mock)
    market = mock["markets"][mock["market_index"][0]["market_id"]]
    scenario = market["scenarios"][2]
    status = data["radar_status"][2]
    assert status["event_name"] == scenario["events"][0]["label"]
    assert json.loads(status["signals"]) == scenario["summary"]["radar"]
    assert data["radar_status"][0]["event_name"] is None  # 정상 상황은 행사가 없음
    names = [
        (s["scenario_id"], s["scenario_name"], k) for k, s in enumerate(market["scenarios"], 1)
    ]
    got = [
        (r["scenario_id"], r["scenario_name"], r["scenario_order"]) for r in data["radar_status"]
    ]
    assert got[:3] == names
    week = [r for r in data["radar_weekly"] if r["radar_id"] == 3][-1]
    assert (week["week"], week["stock"]) == (8, scenario["weeks"][-1]["stock"])


@pytest.mark.parametrize(
    "change",
    [
        lambda s: s.update(is_mock=False),
        lambda s: s.update(events=[{}, {}]),
        lambda s: s.update(scenario_name="다른 이름"),
    ],
)
def test_unexpected_mock_stops(mock, change):
    bad = copy.deepcopy(mock)
    change(bad["markets"][bad["market_index"][1]["market_id"]]["scenarios"][1])
    with pytest.raises(CheckError):
        lr.rows(bad)


def test_script_deletes_children_first_and_loads_parents_first(mock):
    lines = lr.script(lr.rows(mock)).splitlines()
    deletes = [x for x in lines if x.startswith("DELETE")]
    copies = [x.split()[1] for x in lines if x.startswith("COPY")]
    assert deletes == [f"DELETE FROM {t};" for t in reversed(lr.TABLES)]
    assert copies == list(lr.TABLES) and lines.count("\\.") == 2
