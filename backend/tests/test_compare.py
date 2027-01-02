"""A/B 비교 계산. 기대값은 손으로 계산한 값이다."""

import pytest
from fastapi.testclient import TestClient

from backend.app.main import create_app

KEY = "test-internal-key-test-internal-key-0000"
URL = "/internal/experiments/compare"


@pytest.fixture
def client(monkeypatch):
    monkeypatch.setenv("INTERNAL_API_KEY", KEY)
    return TestClient(create_app(), headers={"X-Internal-Key": KEY})


def snapshot(*items, ph=None, **extra):
    bench = [{"ingredient_id": key, "concentration_percent": pct} for key, pct in items]
    return {"bench": bench, "bench_ph": ph, **extra}


def body(total_a=1000, positive_a=30, total_b=1000, positive_b=45, **changes):
    return {
        "snapshot_a": snapshot(("A1", 1.0), ("A2", None), ("A3", 2.0), ph=5.5),
        "snapshot_b": snapshot(("A1", 1.5), ("A2", None), ("B1", 0.5), ph=6.0),
        "eval_total_a": total_a,
        "positive_a": positive_a,
        "eval_total_b": total_b,
        "positive_b": positive_b,
        **changes,
    }


def test_rates_and_ingredient_differences(client):
    result = client.post(URL, json=body()).json()

    assert (result["a_rate_pct"], result["b_rate_pct"], result["difference_pp"]) == (3.0, 4.5, 1.5)
    assert result["higher"] == "b" and result["comparable"] and result["reason"] is None
    assert result["only_a"] == ["A3"] and result["only_b"] == ["B1"]
    assert result["changed"] == [{"ingredient_id": "A1", "a_percent": 1.0, "b_percent": 1.5}]
    assert (result["ph_a"], result["ph_b"], result["warnings"]) == (5.5, 6.0, [])


@pytest.mark.parametrize(
    ("counts", "expected"),
    [
        ((3, 1, 3, 2), (33.33, 66.67, 33.34, "b")),
        ((8, 1, 100, 1), (12.5, 1.0, -11.5, "a")),
        ((10, 5, 200, 100), (50.0, 50.0, 0.0, "tie")),
    ],
)
def test_rounding_direction_and_tie(client, counts, expected):
    result = client.post(URL, json=body(*counts)).json()

    keys = ("a_rate_pct", "b_rate_pct", "difference_pp", "higher")
    assert tuple(result[key] for key in keys) == expected


def test_no_evaluation_leaves_rate_and_difference_empty(client):
    result = client.post(URL, json=body(total_a=0, positive_a=0)).json()

    assert (result["a_rate_pct"], result["b_rate_pct"]) == (None, 4.5)
    assert result["difference_pp"] is None and result["higher"] is None
    assert result["comparable"] is False and result["reason"] == "no_evaluation"


def test_different_conditions_are_warned(client):
    request = body(
        snapshot_a=snapshot(("A1", 1.0), conditions={"market_country": "US"}, condition_version=1),
        snapshot_b=snapshot(("A1", 1.0), conditions={"market_country": "JP"}, condition_version=2),
    )

    assert len(client.post(URL, json=request).json()["warnings"]) == 1


@pytest.mark.parametrize(
    "changes",
    [
        {"positive_a": 1001},
        {"positive_b": -1},
        {"eval_total_a": "1000"},
        {"eval_total_b": 10.0},
        {"snapshot_a": snapshot(("A1", 1.0), ("A1", 2.0))},
    ],
)
def test_wrong_input_is_rejected(client, changes):
    assert client.post(URL, json=body() | changes).status_code == 422


def test_internal_key_is_required(client):
    assert client.post(URL, json=body(), headers={"X-Internal-Key": "x"}).status_code == 401
