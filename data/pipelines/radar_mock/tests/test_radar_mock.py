# 피치 레이더 목업 검사 — 커밋된 JSON이 식·근거·요청 조건과 맞는지 본다 (원본 데이터 없이 돈다)
# 계산은 스크립트 함수를 쓰지 않고 십진수·분수로 따로 해서 비교한다(같은 함수로 검사하면 식이 틀려도 통과).
# 기간·소수 자리·점수 기준 같은 상수와 설정값은 스크립트·JSON에서 가져와, 테스트에 같은 숫자를 다시 적지 않는다.
import json
import math
from datetime import date, timedelta
from decimal import ROUND_HALF_UP, Decimal
from fractions import Fraction

import pytest

import build_radar_mock as m

TEXT = m.OUT_PATH.read_text(encoding="utf-8")
DATA = json.loads(TEXT)
SCENARIOS = {s["scenario_id"]: s for s in DATA["scenarios"]}
ASSUMPTIONS = DATA["assumptions"]
LEAD = DATA["reorder"]["lead_time_days"]
MOQ = DATA["reorder"]["moq_units"]

# 요청받은 상황 3개 (요청: 정상 / 경쟁 제품 출시 / 행사 시즌)
NORMAL_ID = "radar_normal"
COMPETITOR_ID = "radar_competitor_launch"
PROMO_ID = "radar_promo_season"
REQUIRED_SCENARIOS = {NORMAL_ID: "정상", COMPETITOR_ID: "경쟁 제품 출시", PROMO_ID: "행사 시즌"}
EVIDENCE_KINDS = {"팀자료", "공개자료", "가정", "요청값"}

# 검사 기준
COMPETITOR_TOLERANCE_PCT = 1  # 요청이 '-35% 정도'라 ±1%p까지 허용
POST_PROMO_DROP_MAX_RATIO = Fraction(
    6, 10
)  # 행사 직후 주 판매가 행사 첫 주의 60% 미만이면 '눈에 띄는 하락'
# 판매·예측이 정수로 반올림돼 예측 대비 %가 오차 한도보다 조금 넘을 수 있는 폭(1개 ÷ 약 330개 ≈ 0.3%p)
ROUNDING_TOLERANCE_PCT = Fraction(1, 2)

SCENARIO_PARAMS = pytest.mark.parametrize("scenario", DATA["scenarios"], ids=list(SCENARIOS))


def dec_round(numerator, denominator, digits: int) -> float:
    """정수·문자열 십진수로만 나누고 사사오입한다"""
    q = Decimal(str(numerator)) / Decimal(str(denominator))
    return float(q.quantize(Decimal(1).scaleb(-digits), rounding=ROUND_HALF_UP))


def score_half_up(x: Fraction) -> int:
    """분수(정확한 값)를 점수 범위로 자른 뒤 정수로 사사오입"""
    x = min(max(x, Fraction(m.SCORE_MIN)), Fraction(m.SCORE_MAX))
    return math.floor(x + Fraction(1, 2))


def promo_days_per_week() -> list[int]:
    """JSON의 행사일·주 시작일로 주마다 행사일 수를 센다"""
    days = [date.fromisoformat(d) for d in ASSUMPTIONS["bfcm_days"]["value"]]
    starts = [date.fromisoformat(w["week_start"]) for w in SCENARIOS[NORMAL_ID]["weeks"]]
    span = timedelta(days=m.DAYS_PER_WEEK)
    return [sum(start <= d < start + span for d in days) for start in starts]


def test_json_is_up_to_date():
    """스크립트 설정값을 바꾸고 JSON을 다시 만들지 않으면 실패"""
    assert TEXT == m.to_json(m.build())


def test_required_scenarios():
    assert {s["scenario_id"]: s["scenario_name"] for s in DATA["scenarios"]} == REQUIRED_SCENARIOS


# ── 근거 ──


@pytest.mark.parametrize("key", list(ASSUMPTIONS))
def test_every_assumption_has_basis(key):
    item = ASSUMPTIONS[key]
    assert item["kind"] in EVIDENCE_KINDS
    assert item["evidence"].strip()
    if item["kind"] == "공개자료" and "source" in item:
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
    per_week = Fraction(MOQ * m.DAYS_PER_WEEK, LEAD) / unit
    assert DATA["derived"]["base_weekly_demand"] == score_half_up(per_week) * unit


def test_normal_forecast_follows_trends_shape():
    index = ASSUMPTIONS["trends_weekly_index"]["value"]
    base = DATA["derived"]["base_weekly_demand"]
    forecast = [w["forecast_sales"] for w in SCENARIOS[NORMAL_ID]["weeks"]]
    assert forecast == [dec_round(base * v * len(index), sum(index), 0) for v in index]


def test_promo_forecast_uses_bfcm_uplift_on_event_days():
    """행사일만 하루 판매를 올린 예측: 주 배수 = (7 + 행사일 수 × 상승률) ÷ 7"""
    uplift = Fraction(str(ASSUMPTIONS["bfcm_daily_uplift"]["value"]))
    normal = SCENARIOS[NORMAL_ID]["weeks"]
    promo = SCENARIOS[PROMO_ID]["weeks"]
    for n, w_normal, w_promo in zip(promo_days_per_week(), normal, promo, strict=True):
        factor = (m.DAYS_PER_WEEK + n * uplift) / m.DAYS_PER_WEEK
        assert abs(w_promo["forecast_sales"] - w_normal["forecast_sales"] * factor) <= 1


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


@SCENARIO_PARAMS
def test_stock_and_stock_days_match_formula(scenario):
    stock = scenario["initial_stock"]
    for w in scenario["weeks"]:
        stock = stock + w["inbound"] - w["sales"]
        assert w["stock"] == stock >= 0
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
    arrivals = {ASSUMPTIONS["pending_order_arrival_week"]["value"]: MOQ}
    for w in scenario["weeks"]:
        assert w["inbound"] == arrivals.pop(w["week"], 0)
        before_order = w["on_order"] - w["ordered"]
        assert w["ordered"] == (MOQ if w["stock"] + before_order <= reorder_point else 0)
        if w["ordered"]:
            arrivals[w["week"] + lead_weeks] = MOQ
        assert w["on_order"] == sum(arrivals.values())


@SCENARIO_PARAMS
def test_summary_matches_last_week(scenario):
    last, summary = scenario["weeks"][-1], scenario["summary"]
    for key in ("sales", "forecast_sales", "vs_forecast_pct", "stock", "on_order", "stock_days"):
        assert summary[key] == last[key]
    assert summary["lead_time_days"] == LEAD
    n = m.RECENT_WEEKS
    ratings = [Decimal(str(w["rating"])) for w in scenario["weeks"]]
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
    d, lead = Fraction(str(position_days)), Fraction(LEAD)
    overstock_from = m.OVERSTOCK_LEAD_MULTIPLE * lead
    if d < lead:
        stock_health = d / lead * m.SCORE_MAX
    elif d <= overstock_from:
        stock_health = Fraction(m.SCORE_MAX)
    else:
        stock_health = m.SCORE_MAX - (d - overstock_from) / lead * m.OVERSTOCK_PENALTY_PER_LEAD

    recent_rating = Fraction(str(summary["rating_recent_avg"]))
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


@SCENARIO_PARAMS
def test_ratings_stay_in_observed_range(scenario):
    """Amazon 미국 세럼 평균 별점 하위 10%~상위 10% 안"""
    low, high = ASSUMPTIONS["rating_base"]["observed_range"]
    assert all(low <= w["rating"] <= high for w in scenario["weeks"])


def test_normal_errors_within_noise_limit():
    sd_pct = Fraction(str(ASSUMPTIONS["forecast_error_sd"]["value"])) * 100
    limit = m.MAX_NOISE_SD * sd_pct + ROUNDING_TOLERANCE_PCT
    weeks = SCENARIOS[NORMAL_ID]["weeks"]
    assert all(abs(Fraction(str(w["vs_forecast_pct"]))) <= limit for w in weeks)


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
    peak = weeks[event["start_week"]]["sales"]
    first_after = event["end_week"] + 1
    # 행사가 끝나면 판매가 크게 떨어져 보임 (이상 감지가 '행사 종료 영향'으로 뺄 하락)
    assert weeks[first_after]["sales"] < peak * POST_PROMO_DROP_MAX_RATIO
    # 행사 뒤 하락 기간에는 정상 상황보다 적음 (행사 증가분의 일부가 빠짐)
    normal = {w["week"]: w for w in SCENARIOS[NORMAL_ID]["weeks"]}
    dip_end = min(first_after + ASSUMPTIONS["post_promo_dip_weeks"]["value"], m.WEEKS + 1)
    assert all(weeks[i]["sales"] < normal[i]["sales"] for i in range(first_after, dip_end))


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


def test_zero_forecast_rejected():
    with pytest.raises(ValueError):
        m.stock_days(100, 0)
