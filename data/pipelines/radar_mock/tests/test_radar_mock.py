# 피치 레이더 목업 검사 — 커밋된 JSON이 식·근거·요청 조건과 맞는지 본다 (원본 데이터 없이 돈다)
import json
import math
from decimal import ROUND_HALF_UP, Decimal

import pytest

import build_radar_mock as m

with open(m.OUT_PATH, encoding="utf-8") as f:
    TEXT = f.read()
DATA = json.loads(TEXT)
SCENARIOS = {s["scenario_id"]: s for s in DATA["scenarios"]}
ASSUMPTIONS = DATA["assumptions"]
LEAD = DATA["reorder"]["lead_time_days"]


def dec_round(numerator, denominator, digits):
    """스크립트 함수와 따로, 정수·문자열 십진수로만 사사오입해 비교한다"""
    q = Decimal(str(numerator)) / Decimal(str(denominator))
    return float(q.quantize(Decimal(1).scaleb(-digits), rounding=ROUND_HALF_UP))


def test_json_is_up_to_date():
    """스크립트 설정값을 바꾸고 JSON을 다시 만들지 않으면 실패"""
    assert TEXT == m.to_json(m.build())


def test_three_scenarios_with_ids():
    assert list(SCENARIOS) == [
        "radar_normal",
        "radar_competitor_launch",
        "radar_promo_season",
    ]
    assert [s["scenario_name"] for s in DATA["scenarios"]] == [
        "정상",
        "경쟁 제품 출시",
        "행사 시즌",
    ]


# ── 근거 ──


@pytest.mark.parametrize("key", list(ASSUMPTIONS))
def test_every_assumption_has_basis(key):
    item = ASSUMPTIONS[key]
    assert item["kind"] in {"팀자료", "공개자료", "가정", "요청값"}
    assert item["evidence"].strip()
    if item["kind"] == "공개자료" and key != "bfcm_days":
        assert item["url"].startswith("https://")
    if item["kind"] == "팀자료":
        assert "원본데이터" in item["source"]


def test_lead_time_and_base_demand_come_from_assumptions():
    breakdown = DATA["reorder"]["lead_time_breakdown"]
    assert breakdown == {
        "production_days": ASSUMPTIONS["production_days"]["value"],
        "ocean_days": ASSUMPTIONS["ocean_days"]["value"],
        "customs_inbound_days": ASSUMPTIONS["customs_inbound_days"]["value"],
    }
    assert LEAD == sum(breakdown.values())
    moq = ASSUMPTIONS["moq_units"]["value"]
    assert DATA["reorder"]["moq_units"] == moq
    assert DATA["derived"]["base_weekly_demand"] == round(moq / (LEAD / 7) / 10) * 10


def test_normal_forecast_follows_trends_shape():
    index = ASSUMPTIONS["trends_weekly_index"]["value"]
    base = DATA["derived"]["base_weekly_demand"]
    forecast = [w["forecast_sales"] for w in SCENARIOS["radar_normal"]["weeks"]]
    mean = sum(index) / len(index)
    assert forecast == [m.round_half_up(base * v / mean) for v in index]


def test_promo_forecast_uses_bfcm_uplift_on_event_days():
    """행사일(4주차 3일, 5주차 1일)만 하루 판매 +82%를 넣은 예측"""
    uplift = ASSUMPTIONS["bfcm_daily_uplift"]["value"]
    normal = SCENARIOS["radar_normal"]["weeks"]
    promo = SCENARIOS["radar_promo_season"]["weeks"]
    days = [0, 0, 0, 3, 1, 0, 0, 0]
    for n, w_normal, w_promo in zip(days, normal, promo, strict=True):
        factor = (7 - n + n * (1 + uplift)) / 7
        assert abs(w_promo["forecast_sales"] - w_normal["forecast_sales"] * factor) <= 1


# ── 주별 값 ──


@pytest.mark.parametrize("scenario", DATA["scenarios"], ids=list(SCENARIOS))
def test_eight_weeks_all_mock(scenario):
    assert (
        DATA["is_mock"] is True
        and scenario["is_mock"] is True
        and DATA["reorder"]["is_mock"] is True
    )
    assert [w["week"] for w in scenario["weeks"]] == list(range(1, 9))
    for w in scenario["weeks"]:
        assert w["is_mock"] is True
        assert {"sales", "forecast_sales", "stock", "rating"} <= w.keys()


@pytest.mark.parametrize("scenario", DATA["scenarios"], ids=list(SCENARIOS))
def test_stock_and_stock_days_match_formula(scenario):
    stock = scenario["initial_stock"]
    for w in scenario["weeks"]:
        stock = stock + w["inbound"] - w["sales"]
        assert w["stock"] == stock >= 0
        # 화면 값 = 남은 재고 ÷ 주간 예측 판매 × 7
        assert w["stock_days"] == dec_round(w["stock"] * 7, w["forecast_sales"], 1)
        assert w["vs_forecast_pct"] == dec_round(
            (w["sales"] - w["forecast_sales"]) * 100, w["forecast_sales"], 1
        )


@pytest.mark.parametrize("scenario", DATA["scenarios"], ids=list(SCENARIOS))
def test_orders_follow_reorder_point_and_arrive_after_lead_time(scenario):
    moq = DATA["reorder"]["moq_units"]
    reorder_point = scenario["summary"]["reorder_point"]
    arrivals = {ASSUMPTIONS["pending_order_arrival_week"]["value"]: moq}
    for w in scenario["weeks"]:
        assert w["inbound"] == arrivals.pop(w["week"], 0)
        before_order = w["on_order"] - w["ordered"]
        assert w["ordered"] == (
            moq if w["stock"] + before_order <= reorder_point else 0
        )
        if w["ordered"]:
            arrivals[w["week"] + math.ceil(LEAD / 7)] = moq
        assert w["on_order"] == sum(arrivals.values())


@pytest.mark.parametrize("scenario", DATA["scenarios"], ids=list(SCENARIOS))
def test_summary_matches_last_week(scenario):
    last, summary = scenario["weeks"][-1], scenario["summary"]
    for key in (
        "sales",
        "forecast_sales",
        "vs_forecast_pct",
        "stock",
        "on_order",
        "stock_days",
    ):
        assert summary[key] == last[key]
    assert summary["lead_time_days"] == LEAD
    ratings = [Decimal(str(w["rating"])) for w in scenario["weeks"]]
    assert summary["rating_recent_avg"] == dec_round(sum(ratings[4:]), 4, 2)
    assert summary["rating_previous_avg"] == dec_round(sum(ratings[:4]), 4, 2)
    assert all(0 <= v <= 100 and isinstance(v, int) for v in summary["radar"].values())
    assert set(summary["radar"]) == set(DATA["formulas"]["radar"]["items"])


@pytest.mark.parametrize("scenario", DATA["scenarios"], ids=list(SCENARIOS))
def test_ratings_stay_in_observed_range(scenario):
    """Amazon 미국 세럼 평균 별점 하위 10%~상위 10%(4.1~4.6) 안"""
    assert all(4.1 <= w["rating"] <= 4.6 for w in scenario["weeks"])


def test_normal_errors_within_two_sd():
    limit = 2 * ASSUMPTIONS["forecast_error_sd"]["value"] * 100
    assert all(
        abs(w["vs_forecast_pct"]) <= limit + 0.5
        for w in SCENARIOS["radar_normal"]["weeks"]
    )


# ── 요청 조건 ──


def test_competitor_launch_last_week_about_minus_35():
    s = SCENARIOS["radar_competitor_launch"]
    assert -36 <= s["summary"]["vs_forecast_pct"] <= -34
    (event,) = s["events"]
    launch = event["start_week"]
    normal = SCENARIOS["radar_normal"]["weeks"]
    # 출시 전에는 정상 상황과 같고, 출시 뒤엔 정상보다 적게 팔림
    assert s["weeks"][: launch - 1] == normal[: launch - 1]
    assert all(
        c["sales"] < n["sales"]
        for c, n in zip(s["weeks"][launch - 1 :], normal[launch - 1 :], strict=True)
    )


def test_promo_season_drop_after_event():
    s = SCENARIOS["radar_promo_season"]
    (event,) = s["events"]
    assert event["event_type"] == "promotion"
    assert (event["start_week"], event["end_week"]) == (4, 5)
    weeks = {w["week"]: w for w in s["weeks"]}
    peak = weeks[event["start_week"]]["sales"]
    after = weeks[event["end_week"] + 1]["sales"]
    # 행사가 끝나면 판매가 크게 떨어져 보임 (이상 감지가 '행사 종료 영향'으로 뺄 하락)
    assert after < peak * 0.6
    # 행사 뒤 3주는 정상 상황보다 적음 (행사 증가분의 25%가 빠짐)
    normal = {w["week"]: w for w in SCENARIOS["radar_normal"]["weeks"]}
    assert all(weeks[i]["sales"] < normal[i]["sales"] for i in range(6, 9))


# ── 계산 함수 ──


@pytest.mark.parametrize(
    "days, want", [(49.5, 50), (99, 100), (198, 100), (247.5, 75), (500, 0)]
)
def test_stock_health_score(days, want):
    assert m.stock_health_score(days, 99) == want


@pytest.mark.parametrize(
    "value, digits, want",
    [(4.275, 2, 4.28), (17.1 / 4, 2, 4.28), (2.5, 0, 3), (-34.95, 1, -35.0)],
)
def test_round_half_up(value, digits, want):
    assert m.round_half_up(value, digits) == want


def test_zero_forecast_rejected():
    with pytest.raises(ValueError):
        m.stock_days(100, 0)
