# 피치 레이더 목업 검사 — 커밋된 JSON이 식·근거·요청 조건과 맞는지 본다 (원본 데이터 없이 돈다)
# 계산은 스크립트 함수를 쓰지 않고 십진수·분수로 따로 해서 비교한다
# (같은 함수로 검사하면 식이 틀려도 통과).
# 기간·소수 자리·점수 기준 같은 상수와 설정값은 스크립트·JSON에서 가져와,
# 테스트에 같은 숫자를 다시 적지 않는다.
# 보정값 재계산(calibrate_team_data.py)은 공유 폴더가 있을 때만 돈다(환경변수 FITCH_DATA_DIR).
import csv
import json
import math
import os
import random
from datetime import date, timedelta
from decimal import ROUND_HALF_UP, Decimal
from fractions import Fraction
from pathlib import Path

import pytest

import build_radar_mock as m
import calibrate_team_data as cal

TEXT = m.OUT_PATH.read_text(encoding="utf-8")
DATA = json.loads(TEXT)
CAL_TEXT = m.CALIBRATION_PATH.read_text(encoding="utf-8")
CAL = json.loads(CAL_TEXT)
TRENDS = CAL["trends"]
SCENARIOS = {s["scenario_id"]: s for s in DATA["scenarios"]}
ASSUMPTIONS = DATA["assumptions"]
LEAD = DATA["reorder"]["lead_time_days"]
MOQ = DATA["reorder"]["moq_units"]
BASE = DATA["derived"]["base_weekly_demand"]

# 요청받은 상황 3개 (요청: 정상 / 경쟁 제품 출시 / 행사 시즌)
NORMAL_ID = "radar_normal"
COMPETITOR_ID = "radar_competitor_launch"
PROMO_ID = "radar_promo_season"
REQUIRED_SCENARIOS = {NORMAL_ID: "정상", COMPETITOR_ID: "경쟁 제품 출시", PROMO_ID: "행사 시즌"}
EVIDENCE_KINDS = {"팀자료", "공개자료", "가정", "요청값"}

# 검사 기준
COMPETITOR_TOLERANCE_PCT = 1  # 요청이 '-35% 정도'라 ±1%p까지 허용(주 90개 기준 반올림 1개 ≈ 1.1%p)
MEDIAN_RANK_PCT = 50  # 중앙값의 순위 위치
MEDIAN_RANK_TOLERANCE_PCT = 10  # 대표 시드의 지표 순위는 모두 40~60% 안(한 지표만 극단이면 실패)
STOCKOUT_ON_HAND_WEEKS = 1  # 시작 재고가 1주분이면 첫 입고(3주차) 전에 바닥난다
LINKED_RHO = 0.5  # 함수 검사용 연결 계수
DATA_DIR = os.environ.get(cal.DATA_DIR_ENV)

SCENARIO_PARAMS = pytest.mark.parametrize("scenario", DATA["scenarios"], ids=list(SCENARIOS))


def dec_round(numerator, denominator, digits: int) -> float:
    """정수·문자열 십진수로만 나누고 사사오입한다"""
    q = Decimal(str(numerator)) / Decimal(str(denominator))
    return float(q.quantize(Decimal(1).scaleb(-digits), rounding=ROUND_HALF_UP))


def half_up(x: Fraction | float) -> int:
    return math.floor(Fraction(x) + Fraction(1, 2))


def score_half_up(x: Fraction) -> int:
    """분수(정확한 값)를 점수 범위로 자른 뒤 정수로 사사오입"""
    return half_up(min(max(x, Fraction(m.SCORE_MIN)), Fraction(m.SCORE_MAX)))


def promo_days_per_week() -> list[int]:
    """JSON의 행사일·주 시작일로 주마다 행사일 수를 센다"""
    days = [date.fromisoformat(d) for d in ASSUMPTIONS["bfcm_days"]["value"]]
    starts = [date.fromisoformat(w["week_start"]) for w in SCENARIOS[NORMAL_ID]["weeks"]]
    span = timedelta(days=m.DAYS_PER_WEEK)
    return [sum(start <= d < start + span for d in days) for start in starts]


def frac(x) -> Fraction:
    return Fraction(str(x))


def linked(z: list[float], rho: float) -> list[float]:
    """주 사이 오차 연결 e_t = ρ·e_(t-1) + √(1-ρ²)·z_t 를 따로 계산"""
    e = [z[0]]
    for zi in z[1:]:
        e.append(rho * e[-1] + math.sqrt(1 - rho * rho) * zi)
    return e


def sensitivity_row(overrides: dict) -> dict:
    return next(row for row in DATA["sensitivity"] if row["overrides"] == overrides)


# ── 파일이 최신인지 ──


def test_json_is_up_to_date():
    """스크립트 설정값·보정값을 바꾸고 JSON을 다시 만들지 않으면 실패"""
    assert TEXT == m.to_json(m.build())


@pytest.mark.skipif(not DATA_DIR, reason=f"공유 폴더 경로({cal.DATA_DIR_ENV})가 없어 건너뜀")
def test_calibration_is_up_to_date():
    assert CAL_TEXT == cal.to_json(cal.build(Path(DATA_DIR)))


def test_required_scenarios():
    assert {s["scenario_id"]: s["scenario_name"] for s in DATA["scenarios"]} == REQUIRED_SCENARIOS


# ── 보정값 (팀 자료 2023~2026) ──


def test_trend_windows_use_no_demo_period():
    """값을 계산하는 Trends 창에는 시연 기간(2026-11~) 자료가 없다.
    FastMoss(2026-11)는 참고 비율로만 기록하고 설정값 계산에는 쓰지 않는다(아래 검사)."""
    for window in TRENDS["windows"].values():
        assert all(date.fromisoformat(d) < cal.DEMO_START for d in window["week_starts"])


def test_trend_windows_put_black_friday_in_week_four():
    for year, window in TRENDS["windows"].items():
        start = date.fromisoformat(window["week_starts"][cal.BF_WEEK_INDEX])
        assert start <= cal.black_friday(int(year)) < start + timedelta(days=m.DAYS_PER_WEEK)
    # 시연 기간 행사 첫날도 같은 규칙의 블랙프라이데이
    assert (
        ASSUMPTIONS["bfcm_days"]["value"][0]
        == cal.black_friday(m.FIRST_WEEK_START.year).isoformat()
    )


def event_free(index: list[int]) -> list[Fraction]:
    """행사 2주를 앞뒤 주 사이 직선으로 바꾸고 평균 1로 나눔 (분수로 따로 계산)"""
    v = [Fraction(x) for x in index]
    before, after = cal.BF_WEEK_INDEX - 1, cal.BF_WEEK_INDEX + cal.EVENT_WEEK_COUNT
    for k in range(1, after - before):
        v[before + k] = v[before] + (v[after] - v[before]) * k / (after - before)
    mean = sum(v) / len(v)
    return [x / mean for x in v]


def test_seasonal_shape_and_holdout_check():
    """연말 흐름: 학습(2023·2024)과 전체(2023~2025) 평균, 2025년 확인 MAPE를 다시 계산"""
    shapes = {int(y): event_free(w["index"]) for y, w in TRENDS["windows"].items()}

    def mean_of(years):
        return [sum(col) / len(col) for col in zip(*(shapes[y] for y in years), strict=True)]

    def mape(actual, pred):
        return sum(abs(a - p) / a for a, p in zip(actual, pred, strict=True)) / len(actual) * 100

    def r3(xs):
        return [dec_round(x.numerator, x.denominator, cal.RATIO_DIGITS) for x in xs]

    train = mean_of(cal.TRAIN_YEARS)
    assert TRENDS["seasonal_shape_train"] == r3(train)
    assert TRENDS["seasonal_shape"] == r3(mean_of(cal.ALL_YEARS))
    check = TRENDS["holdout_check"]
    assert check["shape_mape_pct"] == r3([mape(shapes[cal.CHECK_YEAR], train)])[0]
    assert check["flat_mape_pct"] == r3([mape(shapes[cal.CHECK_YEAR], [1] * m.WEEKS)])[0]


def test_calibrated_values_feed_assumptions():
    amazon = CAL["amazon_rating"]
    assert ASSUMPTIONS["demand_weekly_sd"]["value"] == TRENDS["weekly_noise_sd"]
    assert ASSUMPTIONS["rating_base"]["value"] == amazon["stars_median"]
    assert ASSUMPTIONS["rating_base"]["observed_range"] == [
        amazon["stars_p10"],
        amazon["stars_p90"],
    ]


# ── 근거 ──


@pytest.mark.parametrize("key", list(ASSUMPTIONS))
def test_every_assumption_has_basis(key):
    item = ASSUMPTIONS[key]
    assert item["kind"] in EVIDENCE_KINDS
    assert item["evidence"].strip()
    if item["kind"] == "공개자료":
        assert item["source"].strip()
        assert item["url"].startswith("https://")
    if item["kind"] == "팀자료":
        assert "원본데이터" in item["source"]


def test_display_names_are_not_real_brands():
    """시연 화면 이름에 실제 업체명을 쓰지 않음 (CODING_STYLE §11)"""
    assert DATA["reorder"]["manufacturer_name"].startswith("시연용")
    assert DATA["product"]["product_name"].startswith("시연용")


def test_lead_time_and_base_demand_come_from_assumptions():
    breakdown = DATA["reorder"]["lead_time_breakdown"]
    assert breakdown == {key: ASSUMPTIONS[key]["value"] for key in breakdown}
    assert LEAD == sum(breakdown.values())
    assert MOQ == ASSUMPTIONS["moq_units"]["value"]
    unit = m.BASE_DEMAND_ROUND_UNIT
    assert BASE == half_up(Fraction(MOQ * m.DAYS_PER_WEEK, LEAD) / unit) * unit


def test_normal_forecast_follows_holdout_decision():
    """연말 흐름이 확인 연도에서 평평한 예측보다 나을 때만 흐름을 쓰고, 아니면 매주 같다"""
    check = TRENDS["holdout_check"]
    forecast = [w["forecast_sales"] for w in SCENARIOS[NORMAL_ID]["weeks"]]
    if check["shape_mape_pct"] < check["flat_mape_pct"]:
        assert forecast == [half_up(BASE * frac(f)) for f in TRENDS["seasonal_shape"]]
    else:
        assert forecast == [BASE] * m.WEEKS


def test_promo_forecast_uses_bfcm_uplift_on_event_days():
    """행사일만 하루 판매를 올린 예측: 주 배수 = (7 + 행사일 수 × 상승률) ÷ 7"""
    uplift = frac(ASSUMPTIONS["bfcm_daily_uplift"]["value"])
    normal = SCENARIOS[NORMAL_ID]["weeks"]
    promo = SCENARIOS[PROMO_ID]["weeks"]
    for n, w_normal, w_promo in zip(promo_days_per_week(), normal, promo, strict=True):
        factor = (m.DAYS_PER_WEEK + n * uplift) / m.DAYS_PER_WEEK
        assert w_promo["forecast_sales"] == half_up(w_normal["forecast_sales"] * factor)


def test_reorder_point_formula():
    """재주문점 = 기본 판매 × 납기 주 + z × √(흔들림² + 1/기본 판매) × 기본 판매 × √납기 주"""
    lead_weeks = LEAD / m.DAYS_PER_WEEK
    sd = math.sqrt(ASSUMPTIONS["demand_weekly_sd"]["value"] ** 2 + 1 / BASE)
    safety = ASSUMPTIONS["service_level_z"]["value"] * sd * BASE * math.sqrt(lead_weeks)
    for scenario in DATA["scenarios"]:
        assert scenario["summary"]["reorder_point"] == half_up(BASE * lead_weeks + safety)


# ── 주별 값 ──


@SCENARIO_PARAMS
def test_weeks_all_mock(scenario):
    assert DATA["is_mock"] is True
    assert scenario["is_mock"] is True
    assert DATA["reorder"]["is_mock"] is True
    assert [w["week"] for w in scenario["weeks"]] == list(range(1, m.WEEKS + 1))
    for w in scenario["weeks"]:
        assert w["is_mock"] is True
        assert {"sales", "forecast_sales", "stock", "rating"} <= w.keys()


def test_normal_sales_follow_noise_formula():
    """정상 판매 = 예측 × (1 + z × √(흔들림² + 1/예측)), z는 대표 시드 난수 (품절 없을 때)"""
    rng = random.Random(DATA["derived"]["random_seed"])
    z = linked(
        [rng.gauss(0, 1) for _ in range(m.WEEKS)], ASSUMPTIONS["noise_autocorrelation"]["value"]
    )
    demand_sd = ASSUMPTIONS["demand_weekly_sd"]["value"]
    for w, zi in zip(SCENARIOS[NORMAL_ID]["weeks"], z, strict=True):
        f = w["forecast_sales"]
        demand = f * (1 + zi * math.sqrt(demand_sd**2 + 1 / f))
        assert w["sales"] + w["lost_sales"] == half_up(max(demand, 0))


@SCENARIO_PARAMS
def test_all_scenario_sales_follow_effect_and_noise(scenario):
    """판매+못 판 수요 = 예측 × 상황 효과 × (1 + z × √(흔들림² + 1/기대값)).
    경쟁 효과는 출시 주부터 램프 주 수에 걸쳐 같은 폭씩, 8주차는 오차를 빼 요청 폭을 그대로 보인다.
    행사 뒤 하락은 기본 0이라 효과 1이다."""
    rng = random.Random(DATA["derived"]["random_seed"])
    z = linked(
        [rng.gauss(0, 1) for _ in range(m.WEEKS)], ASSUMPTIONS["noise_autocorrelation"]["value"]
    )
    demand_sd = frac(ASSUMPTIONS["demand_weekly_sd"]["value"])
    launch = ASSUMPTIONS["competitor_launch_week"]["value"]
    ramp = ASSUMPTIONS["competitor_ramp_weeks"]["value"]
    drop = frac(ASSUMPTIONS["competitor_drop"]["value"])
    assert ASSUMPTIONS["post_promo_dip_share"]["value"] == 0
    promo_days = promo_days_per_week()
    is_competitor = scenario["scenario_id"] == COMPETITOR_ID
    if is_competitor:
        z[-1] = 0.0
    for i, (w, zi) in enumerate(zip(scenario["weeks"], z, strict=True)):
        week = i + 1
        effect = Fraction(1)
        if is_competitor and week >= launch:
            effect = 1 + drop * min(Fraction(1), Fraction(week - launch + 1, ramp))
        forecast = frac(BASE)
        if scenario["scenario_id"] == PROMO_ID:  # 행사일 n일인 주: (7 + n × 하루 증가율) / 7
            uplift = frac(ASSUMPTIONS["bfcm_daily_uplift"]["value"])
            forecast *= (m.DAYS_PER_WEEK + promo_days[i] * uplift) / m.DAYS_PER_WEEK
        assert w["forecast_sales"] == half_up(forecast)
        expected = forecast * effect
        demand = float(expected) * (1 + zi * math.sqrt(float(demand_sd**2 + 1 / expected)))
        assert w["sales"] + w["lost_sales"] == half_up(max(demand, 0)), week


def test_rating_change_matches_weeks():
    for scenario in DATA["scenarios"]:
        s = scenario["summary"]
        want = Decimal(str(s["rating_recent_avg"])) - Decimal(str(s["rating_previous_avg"]))
        assert Decimal(str(s["rating_change"])) == want


@SCENARIO_PARAMS
def test_stock_and_stock_days_match_formula(scenario):
    stock = scenario["initial_stock"]
    for w in scenario["weeks"]:
        stock = stock + w["inbound"] - w["sales"]
        assert w["stock"] == stock >= 0
        # 못 판 수요는 재고를 다 판 주에만 생긴다
        assert w["lost_sales"] >= 0
        assert w["lost_sales"] == 0 or w["stock"] == 0
        # 화면 값 = 남은 재고 ÷ 주간 예측 판매 × 7
        stock_days = dec_round(
            w["stock"] * m.DAYS_PER_WEEK, w["forecast_sales"], m.STOCK_DAYS_DIGITS
        )
        assert w["stock_days"] == stock_days
        gap = (w["sales"] - w["forecast_sales"]) * 100
        assert w["vs_forecast_pct"] == dec_round(gap, w["forecast_sales"], m.PCT_DIGITS)


@SCENARIO_PARAMS
def test_orders_follow_reorder_point_and_arrive_after_lead_time(scenario):
    reorder_point = scenario["summary"]["reorder_point"]
    lead_weeks = math.ceil(Fraction(LEAD, m.DAYS_PER_WEEK))
    delay = ASSUMPTIONS["unplanned_delay_weeks"]["value"]
    arrivals = {ASSUMPTIONS["pending_order_arrival_week"]["value"] + delay: MOQ}
    for w in scenario["weeks"]:
        assert w["inbound"] == arrivals.pop(w["week"], 0)
        before_order = w["on_order"] - w["ordered"]
        assert w["ordered"] == (MOQ if w["stock"] + before_order <= reorder_point else 0)
        if w["ordered"]:
            due = w["week"] + lead_weeks + delay
            arrivals[due] = arrivals.get(due, 0) + MOQ
        assert w["on_order"] == sum(arrivals.values())


@SCENARIO_PARAMS
def test_ratings_and_review_counts(scenario):
    """평점 = 누적 평균(새 리뷰도 같은 평균) → 변하지 않음. 리뷰 수 = 시작 + 연간 ÷ 52 × 주차"""
    per_year = ASSUMPTIONS["reviews_per_year"]["value"]
    initial = half_up(per_year * frac(ASSUMPTIONS["initial_review_years"]["value"]))
    assert scenario["initial_review_count"] == initial
    rating = dec_round(ASSUMPTIONS["rating_base"]["value"], 1, m.RATING_DIGITS)
    low, high = ASSUMPTIONS["rating_base"]["observed_range"]
    for w in scenario["weeks"]:
        assert w["rating"] == rating
        assert low <= w["rating"] <= high
        assert w["review_count"] == initial + half_up(
            Fraction(per_year, m.WEEKS_PER_YEAR) * w["week"]
        )


@SCENARIO_PARAMS
def test_summary_matches_last_week(scenario):
    weeks, summary = scenario["weeks"], scenario["summary"]
    last = weeks[-1]
    for key in ("sales", "forecast_sales", "vs_forecast_pct", "stock", "on_order", "stock_days"):
        assert summary[key] == last[key]
    assert summary["lead_time_days"] == LEAD
    assert summary["stockout_weeks"] == sum(w["lost_sales"] > 0 for w in weeks)
    errors = [Fraction(abs(w["sales"] - w["forecast_sales"]), w["forecast_sales"]) for w in weeks]
    mape = sum(errors) / len(errors) * 100
    assert summary["mape_pct"] == dec_round(mape.numerator, mape.denominator, m.PCT_DIGITS)
    n = m.RECENT_WEEKS
    ratings = [Decimal(str(w["rating"])) for w in weeks]
    assert summary["rating_recent_avg"] == dec_round(sum(ratings[-n:]), n, m.RATING_AVG_DIGITS)
    previous = sum(ratings[-2 * n : -n])
    assert summary["rating_previous_avg"] == dec_round(previous, n, m.RATING_AVG_DIGITS)
    assert set(summary["radar"]) == set(DATA["formulas"]["radar"]["items"])


@SCENARIO_PARAMS
def test_radar_scores_match_formula(scenario):
    """레이더 5개 지표를 스크립트 함수 없이 분수로 다시 계산해 비교 (README 식 그대로)"""
    weeks, summary = scenario["weeks"], scenario["summary"]
    sales = [w["sales"] for w in weeks]
    forecast = [w["forecast_sales"] for w in weeks]
    last = weeks[-1]
    n = m.RECENT_WEEKS

    # 보유 일수 D = (남은 재고 + 입고 전 발주) ÷ 주간 예측 × 7
    position = (last["stock"] + last["on_order"]) * m.DAYS_PER_WEEK
    position_days = dec_round(position, last["forecast_sales"], m.STOCK_DAYS_DIGITS)
    assert summary["position_days"] == position_days
    d, lead = frac(position_days), Fraction(LEAD)
    overstock_from = m.OVERSTOCK_LEAD_MULTIPLE * lead
    if d < lead:
        stock_health = d / lead * m.SCORE_MAX
    elif d <= overstock_from:
        stock_health = Fraction(m.SCORE_MAX)
    else:
        stock_health = m.SCORE_MAX - (d - overstock_from) / lead * m.OVERSTOCK_PENALTY_PER_LEAD

    recent_rating = frac(summary["rating_recent_avg"])
    rating_span = m.RATING_MAX - m.RATING_MIN
    errors = [Fraction(abs(s - f), f) for s, f in zip(sales, forecast, strict=True)]
    mape = sum(errors) / len(errors) * 100
    trend = Fraction(sum(sales[-n:]), sum(sales[-2 * n : -n]))

    want = {
        "sales_achievement": score_half_up(Fraction(sales[-1], forecast[-1]) * m.SCORE_MAX),
        "sales_trend": score_half_up(m.TREND_NEUTRAL_SCORE + (trend - 1) * 100),
        "stock_health": score_half_up(stock_health),
        "customer_rating": score_half_up(
            (recent_rating - m.RATING_MIN) / rating_span * m.SCORE_MAX
        ),
        "forecast_reliability": score_half_up(m.SCORE_MAX - mape),
    }
    assert summary["radar"] == want


# ── 여러 번 돌리기 · 민감도 · 검증 기록 ──


def test_representative_seed_sits_in_middle_of_runs():
    """대표 시드는 MAPE·8주 합계 쏠림·재고 일수가 세 상황 모두 분포 가운데 근처다(한 지표만 맞춘
    시드 방지)"""
    mc = DATA["monte_carlo"]
    assert mc["runs"] == m.N_RUNS
    assert DATA["derived"]["random_seed"] == mc["chosen_seed"]
    assert m.BASE_SEED <= mc["chosen_seed"] < m.BASE_SEED + m.N_RUNS
    assert set(mc["chosen_ranks_pct"]) == set(SCENARIOS)
    for ranks in mc["chosen_ranks_pct"].values():
        assert set(ranks) == set(m.SEED_METRICS)
        for rank in ranks.values():
            assert abs(rank - MEDIAN_RANK_PCT) <= MEDIAN_RANK_TOLERANCE_PCT
    # 분포 값과 따로 대조: 시연 값이 모든 상황·지표에서 분포의 5~95% 안에 든다
    for scenario_id, dist in mc["distribution"].items():
        summary = SCENARIOS[scenario_id]["summary"]
        for key in m.MC_METRICS:
            assert dist[key]["p5"] <= summary[key] <= dist[key]["p95"], (scenario_id, key)


def test_sales_vs_forecast_8w_matches_weeks():
    for scenario in DATA["scenarios"]:
        weeks = scenario["weeks"]
        total = Fraction(sum(w["sales"] for w in weeks), sum(w["forecast_sales"] for w in weeks))
        want = (total - 1) * 100
        got = scenario["summary"]["sales_vs_forecast_8w_pct"]
        assert got == dec_round(want.numerator, want.denominator, m.PCT_DIGITS)


def test_representative_seed_shows_requested_post_event_drop():
    """요청 조건: 행사 시즌에서 행사 다음 주 판매가 행사 첫 주보다 적다"""
    promo = SCENARIOS[PROMO_ID]
    (event,) = promo["events"]
    sales = {w["week"]: w["sales"] for w in promo["weeks"]}
    assert sales[event["end_week"] + 1] < sales[event["start_week"]]
    assert 0 < DATA["monte_carlo"]["requested_condition_share_pct"] <= 100


def test_sensitivity_changes_one_thing_at_a_time():
    rows = DATA["sensitivity"]
    assert rows[0]["overrides"] == {}
    for scenario_id, result in rows[0]["results"].items():
        summary = SCENARIOS[scenario_id]["summary"]
        assert result["stock_days"] == summary["stock_days"]
        assert result["stock_health"] == summary["radar"]["stock_health"]
    for row in rows:
        multiplier = row["overrides"].get(m.DEMAND_MULTIPLIER, 1)
        assert row["base_weekly_demand"] == half_up(BASE * frac(multiplier))
        lead = sum(
            row["overrides"].get(k, v) for k, v in DATA["reorder"]["lead_time_breakdown"].items()
        )
        assert row["lead_time_days"] == lead


def test_every_sensitivity_row_changes_a_value():
    """기본 행을 빼면 모든 행이 바꿀 값을 갖고, 그 값은 기본값과 다르다(바꿀 값을 빼먹은 행 방지)"""
    for row in DATA["sensitivity"][1:]:
        assert row["overrides"], row["name"]
        for key, value in row["overrides"].items():
            default = 1 if key == m.DEMAND_MULTIPLIER else ASSUMPTIONS[key]["value"]
            assert value != default, (row["name"], key)


def test_post_promo_dip_row_lowers_promo_sales_only():
    base = DATA["sensitivity"][0]["results"]
    dip = sensitivity_row({"post_promo_dip_share": m.VAN_HEERDE_DIP_MAX})["results"]
    assert dip[PROMO_ID]["vs_forecast_pct"] < base[PROMO_ID]["vs_forecast_pct"]
    assert dip[NORMAL_ID] == base[NORMAL_ID]
    assert dip[COMPETITOR_ID] == base[COMPETITOR_ID]


def test_large_moq_shows_overstock():
    """일반 업체 MOQ(5,000개)면 같은 판매량에서 과잉 재고로 재고 건전성이 떨어진다"""
    base = sensitivity_row({})["results"][NORMAL_ID]
    big = next(r for r in DATA["sensitivity"] if r["overrides"] == m.GENERAL_MAKER_CONDITION)
    assert big["results"][NORMAL_ID]["stock_health"] < base["stock_health"]


def test_stockout_caps_sales_at_available_stock():
    """재고가 모자라면 판매는 재고까지만, 나머지는 못 판 수요로 남는다"""
    plan = m.make_plan(m.settings({"initial_on_hand_weeks": STOCKOUT_ON_HAND_WEEKS}))
    normal_spec = next(spec for spec in m.SCENARIOS if spec["scenario_id"] == NORMAL_ID)
    scenario = m.build_scenario(normal_spec, plan, m.draw_z(DATA["derived"]["random_seed"]))
    assert scenario["summary"]["stockout_weeks"] > 0
    for w in scenario["weeks"]:
        assert w["stock"] >= 0
        assert w["lost_sales"] == 0 or w["stock"] == 0


def test_competitor_drop_follows_ramp():
    """출시 주부터 램프 주 수에 걸쳐 같은 폭씩 줄어 마지막 주에 요청 폭(오차 제외)"""
    launch = ASSUMPTIONS["competitor_launch_week"]["value"]
    ramp = ASSUMPTIONS["competitor_ramp_weeks"]["value"]
    drop = frac(ASSUMPTIONS["competitor_drop"]["value"])
    weeks = SCENARIOS[COMPETITOR_ID]["weeks"]
    last = weeks[-1]
    effect = 1 + drop * min(Fraction(1), Fraction(m.WEEKS - launch + 1, ramp))
    assert last["sales"] == half_up(last["forecast_sales"] * effect)


def test_linked_noise_keeps_scale_and_identity():
    z = [0.5, -1.0, 2.0]
    assert m.linked_noise(z, 0) == z
    assert m.linked_noise(z, LINKED_RHO) == pytest.approx(linked(z, LINKED_RHO))


def test_added_sensitivity_rows_show_expected_direction():
    """#13 오차 연결·#21 급락·#29 입고 지연 비교가 표에 있고, 바뀐 상황에서만 결과가 달라진다"""
    base = DATA["sensitivity"][0]["results"]
    sudden = sensitivity_row({"competitor_ramp_weeks": m.SUDDEN_RAMP_WEEKS})["results"]
    # 급락이어도 8주차 값은 같고, 추세 점수는 더 낮다(앞 주부터 빠졌으므로)
    assert sudden[COMPETITOR_ID]["vs_forecast_pct"] == base[COMPETITOR_ID]["vs_forecast_pct"]
    assert sudden[COMPETITOR_ID]["sales_trend"] < base[COMPETITOR_ID]["sales_trend"]
    assert sudden[NORMAL_ID] == base[NORMAL_ID]
    # 입고 지연은 주 단위 내림·올림 두 행으로 보이고, 품절은 1,000회 비율로 본다
    late_weeks = list(m.LATE_WEEKS)
    assert late_weeks == sorted(
        {m.LATE_PRODUCTION_DAYS // m.DAYS_PER_WEEK, -(-m.LATE_PRODUCTION_DAYS // m.DAYS_PER_WEEK)}
    )
    shares = [
        sensitivity_row({"unplanned_delay_weeks": w})["results"][PROMO_ID]["stockout_run_share_pct"]
        for w in late_weeks
    ]
    assert shares == sorted(shares)  # 늦을수록 품절 회차가 줄지 않는다
    assert all(r["stockout_weeks"] == 0 for r in base.values())
    linked_row = sensitivity_row({"noise_autocorrelation": m.LINKED_NOISE})["results"]
    assert linked_row[NORMAL_ID]["mape_pct"] != base[NORMAL_ID]["mape_pct"]


def test_validation_records_decision_and_limits():
    v = DATA["validation"]
    check = v["seasonal_holdout"]
    uses_shape = check["shape_mape_pct"] < check["flat_mape_pct"]
    assert check["decision"] == ("연말 흐름 사용" if uses_shape else "평평한 예측 사용")
    assert "독립 검증이 아니다" in check["caution"]
    assert v["not_validated"]


# ── 요청 조건 ──


def test_competitor_launch_last_week_about_requested_drop():
    s = SCENARIOS[COMPETITOR_ID]
    requested = ASSUMPTIONS["competitor_drop"]["value"] * 100
    assert abs(s["summary"]["vs_forecast_pct"] - requested) <= COMPETITOR_TOLERANCE_PCT
    (event,) = s["events"]
    assert event["start_week"] == ASSUMPTIONS["competitor_launch_week"]["value"]
    before = event["start_week"] - 1
    normal = SCENARIOS[NORMAL_ID]["weeks"]
    # 출시 전에는 정상 상황과 같고, 출시 뒤엔 정상보다 적게 팔림
    assert s["weeks"][:before] == normal[:before]
    after = zip(s["weeks"][before:], normal[before:], strict=True)
    assert all(c["sales"] < n["sales"] for c, n in after)


def test_promo_season_drop_after_event():
    s = SCENARIOS[PROMO_ID]
    (event,) = s["events"]
    assert event["event_type"] == m.EFFECT_PROMOTION
    promo_weeks = [i + 1 for i, n in enumerate(promo_days_per_week()) if n > 0]
    assert (event["start_week"], event["end_week"]) == (promo_weeks[0], promo_weeks[-1])

    weeks = {w["week"]: w for w in s["weeks"]}
    normal = {w["week"]: w for w in SCENARIOS[NORMAL_ID]["weeks"]}
    first_after = event["end_week"] + 1
    # 행사가 끝나면 예측과 판매가 행사 주보다 떨어진다 (이상 감지가 '행사 종료 영향'으로 뺄 하락)
    assert weeks[first_after]["forecast_sales"] == normal[first_after]["forecast_sales"]
    assert weeks[first_after]["sales"] < weeks[event["start_week"]]["sales"]
    # 행사 뒤 추가 하락이 0이면 행사 뒤 판매는 정상 상황과 같고, 있으면 정상보다 적다
    after = range(first_after, m.WEEKS + 1)
    if ASSUMPTIONS["post_promo_dip_share"]["value"] == 0:
        assert all(weeks[i]["sales"] == normal[i]["sales"] for i in after)
    else:
        assert all(weeks[i]["sales"] < normal[i]["sales"] for i in after)


# ── 계산 함수 ──


@pytest.mark.parametrize(
    "lead_multiple, want",
    [
        (Fraction(1, 2), 50),  # 납기의 절반: 품절 위험 구간
        (1, 100),  # 납기와 같음
        (2, 100),  # 과잉 재고 시작점
        (Fraction(5, 2), 75),  # 과잉 구간에서 납기 0.5배 더 → 25점 감점
        (4, 0),  # 0점 아래로 내려가지 않음
    ],
)
def test_stock_health_score(lead_multiple, want):
    assert m.stock_health_score(float(LEAD * lead_multiple), LEAD) == want


@pytest.mark.parametrize(
    "x, digits, want",
    [(4.275, 2, 4.28), (17.1 / 4, 2, 4.28), (2.5, 0, 3), (-34.95, 1, -35.0)],
)
def test_round_half_up(x, digits, want):
    assert m.round_half_up(x, digits) == want


@pytest.mark.parametrize("expected, want", [(100, 0.1), (25, 0.2)])
def test_weekly_sales_sd_adds_count_noise(expected, want):
    """흔들림 0이면 포아송 개수 흔들림 1/√λ만 남는다"""
    assert math.isclose(m.weekly_sales_sd(0, expected), want)


@pytest.mark.parametrize(
    "year, want",
    [(2023, date(2023, 11, 24)), (2024, date(2024, 11, 29)), (2025, date(2025, 11, 28))],
)
def test_black_friday(year, want):
    assert cal.black_friday(year) == want


def test_zero_forecast_rejected():
    with pytest.raises(ValueError):
        m.stock_days(100, 0)


@pytest.mark.parametrize(
    "overrides",
    [
        {"competitor_drop": -1.0},
        {"post_promo_dip_weeks": 0},
        {"competitor_ramp_weeks": 0},
        {"noise_autocorrelation": 1.0},
        {m.DEMAND_MULTIPLIER: 0},
        {"unplanned_delay_weeks": -1},
        {"unplanned_delay_weeks": 0.5},
        {"pending_order_arrival_week": 0},
        {"pending_order_arrival_week": 2.5},
        {"competitor_launch_week": 2.5},
        {"service_level_z": -5},
        {"rating_base": 7},
        {"production_days": -100},
    ],
)
def test_out_of_range_settings_rejected(overrides):
    with pytest.raises(ValueError, match="설정값"):
        m.settings(overrides)


def test_tiny_demand_and_outside_promo_rejected():
    with pytest.raises(ValueError, match="기본 판매"):
        m.make_plan(m.settings({m.DEMAND_MULTIPLIER: 0.001}))
    with pytest.raises(ValueError, match="행사일"):
        m.make_plan(m.settings({"bfcm_days": ["2027-03-01"]}))


def test_zero_expected_sales_rejected():
    with pytest.raises(ValueError):
        m.weekly_sales_sd(0.1, 0)


def test_scenario_text_follows_settings():
    """시나리오 설명의 주차·폭이 설정값과 같다(설정이 바뀌면 문구도 바뀜)"""
    competitor = SCENARIOS[COMPETITOR_ID]["description"]
    assert f"{ASSUMPTIONS['competitor_launch_week']['value']}주차" in competitor
    assert f"{ASSUMPTIONS['competitor_ramp_weeks']['value']}주에 걸쳐" in competitor
    drop_pct = round(ASSUMPTIONS["competitor_drop"]["value"] * 100)
    assert f"{drop_pct}%" in competitor
    weeks = [i + 1 for i, n in enumerate(promo_days_per_week()) if n]
    assert f"{weeks[0]}~{weeks[-1]}주차" in SCENARIOS[PROMO_ID]["description"]


def test_delay_rows_move_pending_inbound_by_whole_weeks():
    """지연 행마다 직전 발주분이 (입고 예정 주차 + 지연 주 수)에 MOQ만큼 들어온다"""
    arrival = ASSUMPTIONS["pending_order_arrival_week"]["value"]
    seed = DATA["derived"]["random_seed"]
    for weeks in m.LATE_WEEKS:
        plan = m.make_plan(m.settings({"unplanned_delay_weeks": weeks}))
        normal = m.build_all(plan, m.draw_z(seed))[m.NORMAL_INDEX]
        inbound = {w["week"]: w["inbound"] for w in normal["weeks"] if w["inbound"]}
        assert inbound.get(arrival + weeks) == MOQ, weeks


def test_delay_row_stockout_share_recounted_from_weeks():
    """지연 행의 1,000회 품절 비율을 주별 못 판 수요에서 따로 세어 비교한다"""
    for weeks in m.LATE_WEEKS:
        row = sensitivity_row({"unplanned_delay_weeks": weeks})
        plan = m.make_plan(m.settings(row["overrides"]))
        counts = dict.fromkeys(SCENARIOS, 0)
        for seed in range(m.BASE_SEED, m.BASE_SEED + m.N_RUNS):
            for scenario in m.build_all(plan, m.draw_z(seed)):
                counts[scenario["scenario_id"]] += any(w["lost_sales"] for w in scenario["weeks"])
        for scenario_id, count in counts.items():
            want = Fraction(count * 100, m.N_RUNS)
            got = row["results"][scenario_id]["stockout_run_share_pct"]
            assert got == dec_round(want.numerator, want.denominator, m.PCT_DIGITS)
    # 4주(올림) 지연이면 행사 시즌에서 품절 회차가 생긴다
    ceil_row = sensitivity_row({"unplanned_delay_weeks": m.LATE_WEEKS[-1]})["results"]
    assert ceil_row[PROMO_ID]["stockout_run_share_pct"] > 0


def test_docs_quote_current_numbers():
    """README·REBUTTALS가 JSON의 핵심 숫자(대표 시드, 지연 품절 비율)를 그대로 인용한다"""
    docs = (m.OUT_PATH.parents[2] / "pipelines" / "radar_mock").glob("*.md")
    text = "\n".join(d.read_text(encoding="utf-8") for d in docs)
    assert str(DATA["monte_carlo"]["chosen_seed"]) in text
    ceil_row = sensitivity_row({"unplanned_delay_weeks": m.LATE_WEEKS[-1]})["results"]
    assert f"{ceil_row[PROMO_ID]['stockout_run_share_pct']}%" in text
    assert f"{ceil_row[NORMAL_ID]['stockout_run_share_pct']}%" in text


def test_seed_rule_discloses_filter_effect():
    """요청 조건 없이 뽑힐 시드와 그 거리를 함께 기록한다(조건이 시드를 바꿨는지 공개)"""
    mc = DATA["monte_carlo"]
    assert mc["unfiltered_best_worst_distance"] <= mc["chosen_worst_distance"]
    if mc["unfiltered_best_seed"] != mc["chosen_seed"]:
        assert mc["unfiltered_best_worst_distance"] < mc["chosen_worst_distance"]
    assert set(mc["display_ranks_pct"]) == set(SCENARIOS)
    for ranks in mc["display_ranks_pct"].values():
        for below, at_or_below in ranks.values():
            assert 0 <= below <= at_or_below <= 100


MAKER_FILES = {  # 팀 공유 폴더의 제조사 파일과 업체명 열
    "manufacturers.csv": ("업체",),
    "small_batch_candidates_new22.csv": ("업체명", "영문명"),
    "vendors.csv": ("company",),
}


@pytest.mark.skipif(not DATA_DIR, reason=f"공유 폴더 경로({cal.DATA_DIR_ENV})가 없어 건너뜀")
def test_no_real_maker_names_in_outputs():
    """팀 자료의 실제 제조사 이름이 목업 JSON·코드·문서 어디에도 없다(업체 A~D로만 표기)"""
    folder = Path(DATA_DIR) / "원본데이터" / "제조사"
    names = set()
    for file, columns in MAKER_FILES.items():
        with (folder / file).open(encoding="utf-8-sig") as f:
            for row in csv.DictReader(f):
                names.update(row[c].strip() for c in columns if row.get(c, "").strip())
    here = Path(m.__file__).parent
    texts = [TEXT, CAL_TEXT] + [
        p.read_text(encoding="utf-8")
        for p in [*here.glob("*.py"), *here.glob("*.md"), *here.glob("tests/*.py")]
    ]
    found = sorted(n for n in names if any(n in t for t in texts))
    assert not found, found
