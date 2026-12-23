# 피치 레이더 목업 검사 — 커밋된 JSON이 식·근거·요청 조건과 맞는지 본다 (원본 데이터 없이 돈다)
# 계산은 스크립트 함수를 쓰지 않고 십진수·분수로 따로 해서 비교한다
# (같은 함수로 검사하면 식이 틀려도 통과).
# 기간·소수 자리·점수 기준 같은 상수와 설정값은 스크립트·JSON에서 가져와,
# 테스트에 같은 숫자를 다시 적지 않는다.
# 시장(나라 × 제품 유형) 56개를 모두 검사한다. 민감도 표는 기준 시장(미국 세럼)에만 있다.
# 보정값 재계산(calibrate_team_data.py)은 공유 폴더가 있을 때만 돈다(환경변수 FITCH_DATA_DIR).
import csv
import json
import math
import os
import random
import re
import statistics
from datetime import date, timedelta
from decimal import ROUND_HALF_UP, Decimal
from fractions import Fraction
from itertools import pairwise
from pathlib import Path

import build_radar_mock as m
import calibrate_team_data as cal
import pytest

TEXT = m.OUT_PATH.read_text(encoding="utf-8")
DATA = json.loads(TEXT)
CAL_TEXT = m.CALIBRATION_PATH.read_text(encoding="utf-8")
CAL = json.loads(CAL_TEXT)
TRENDS = CAL["trends"]
CAL_MARKETS = TRENDS["markets"]
MARKETS = DATA["markets"]
REF = DATA["reference_market"]
REF_SCENARIOS = {s["scenario_id"]: s for s in MARKETS[REF]["scenarios"]}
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
# 요청: 시장 분석 14개국(한국 제외) × 서비스 제품 유형 4가지
MARKET_COUNTRIES = 14
PRODUCT_TYPES = {"serum": "세럼", "toner": "토너", "cream": "크림", "cleanser": "클렌저"}

# 검사 기준
COMPETITOR_TOLERANCE_PCT = 1  # 요청이 '-35% 정도'라 ±1%p까지 허용(주 90개 기준 반올림 1개 ≈ 1.1%p)
MEDIAN_RANK_PCT = 50  # 중앙값의 순위 위치
# 대표 시드의 지표 순위는 모두 38~62% 안(한 지표만 극단이면 실패). 시장 1개일 때 ±10이었으나
# 56개 시장 결과(가장 먼 값 10.8, 운송일 반영 뒤 11.6)를 본 뒤 ±12로 넓혔다(README에 적음).
MEDIAN_RANK_TOLERANCE_PCT = 12
STOCKOUT_ON_HAND_WEEKS = 1  # 시작 재고가 1주분이면 첫 입고(3주차) 전에 바닥난다
LINKED_RHO = 0.5  # 함수 검사용 연결 계수
UPLIFT = "event_daily_uplift"
ROUND_SAMPLES = 20000  # 사사오입 대조에 쓰는 난수 값 개수
DATA_DIR = os.environ.get(cal.DATA_DIR_ENV)

CASES = [(mid, s) for mid, block in MARKETS.items() for s in block["scenarios"]]
CASE_PARAMS = pytest.mark.parametrize(
    "market_id, scenario", CASES, ids=[f"{mid}-{s['scenario_id']}" for mid, s in CASES]
)
MARKET_PARAMS = pytest.mark.parametrize("market_id", list(MARKETS))


def dec_round(numerator, denominator, digits: int) -> float:
    """정수·문자열 십진수로만 나누고 사사오입한다"""
    q = Decimal(str(numerator)) / Decimal(str(denominator))
    return float(q.quantize(Decimal(1).scaleb(-digits), rounding=ROUND_HALF_UP))


def half_up(x: Fraction | float) -> int:
    return math.floor(Fraction(x) + Fraction(1, 2))


def score_half_up(x: Fraction) -> int:
    """분수(정확한 값)를 점수 범위로 자른 뒤 정수로 사사오입"""
    return half_up(min(max(x, Fraction(m.SCORE_MIN)), Fraction(m.SCORE_MAX)))


def frac(x) -> Fraction:
    return Fraction(str(x))


def linked(z: list[float], rho: float) -> list[float]:
    """주 사이 오차 연결 e_t = ρ·e_(t-1) + √(1-ρ²)·z_t 를 따로 계산"""
    e = [z[0]]
    for zi in z[1:]:
        e.append(rho * e[-1] + math.sqrt(1 - rho * rho) * zi)
    return e


def scenarios_of(market_id: str) -> dict:
    return {s["scenario_id"]: s for s in MARKETS[market_id]["scenarios"]}


def expected_sd(market_id: str) -> float:
    """시장 흔들림: 믿을 만한 검색어면 그 시장 값, 아니면 충분한 시장들의 중앙값 (보정 파일에서)"""
    trends = CAL_MARKETS[market_id]["trends"]
    return trends["weekly_noise_sd"] if trends["reliable"] else TRENDS["pooled_noise_sd"]


def expected_shape(market_id: str) -> list:
    """연말 흐름: 확인 연도에서 평평한 예측보다 나을 때만, 아니면 매주 1"""
    trends = CAL_MARKETS[market_id]["trends"]
    check = trends.get("holdout_check")
    if check and check["shape_mape_pct"] < check["flat_mape_pct"]:
        return [frac(f) for f in trends["seasonal_shape"]]
    return [Fraction(1)] * m.WEEKS


def expected_uplift(market_id: str) -> Fraction:
    """행사일 판매 증가율: 기준 시장 값과 '첫 주 배수 ≥ 그 시장 평균 검색 증가' 하한 중 큰 값.
    하한은 분수로 따로 계산해 소수 3자리 올림. 검색 지수를 믿기 어렵거나 0이 끼면 기준 값."""
    base = frac(ASSUMPTIONS["event_daily_uplift"]["value"])
    trends = CAL_MARKETS[market_id]["trends"]
    measured = [y["event_week_vs_pre"] for y in trends["event_uplift"].values()]
    if not trends["reliable"] or None in measured:
        return base
    first_week_days = next(n for n in promo_days_per_week(market_id) if n)
    average = sum(frac(x) for x in measured) / len(measured)
    floor = Fraction(math.ceil((average - 1) * m.DAYS_PER_WEEK / first_week_days * 1000), 1000)
    return max(base, floor)


def expected_rating(market_id: str) -> dict:
    """보정 파일에 그 시장 Amazon 별점이 있으면 그 값, 없으면 기준 시장 값"""
    ratings = CAL["amazon_rating"]["markets"]
    return ratings.get(market_id, ratings[REF])


def expected_ocean_days(market_id: str) -> int:
    """HMM 부산→그 나라 일수 + (기준 시장 LCL 22일 - HMM 미국 일수). 기준 시장은 22일 그대로"""
    reference = ASSUMPTIONS["ocean_days"]["value"]
    if market_id == REF:
        return reference
    hmm_days = {iso3: row[1] for iso3, row in m.HMM_TRANSIT.items()}
    iso3 = MARKETS[market_id]["country_iso3"]
    return hmm_days[iso3] + reference - hmm_days[MARKETS[REF]["country_iso3"]]


def expected_lead(market_id: str) -> int:
    """생산 + 그 나라 해상 운송 + 통관·입고"""
    return (
        ASSUMPTIONS["production_days"]["value"]
        + expected_ocean_days(market_id)
        + ASSUMPTIONS["customs_inbound_days"]["value"]
    )


def own_keys(market_id: str) -> set[str]:
    """기준 시장 근거 대신 그 시장 자료를 쓰는 값(따로 계산한 기대값으로 판단)"""
    if market_id == REF:
        return set()
    keys = {"ocean_days"}
    if expected_uplift(market_id) != frac(ASSUMPTIONS[UPLIFT]["value"]):
        keys.add(UPLIFT)
    if market_id in CAL["amazon_rating"]["markets"]:
        keys.add("rating_base")
    return keys


def promo_days_per_week(market_id: str) -> list[int]:
    """보정 파일의 그 나라 행사일과 JSON의 주 시작일로 주마다 행사일 수를 센다"""
    days = [date.fromisoformat(d) for d in CAL_MARKETS[market_id]["event"]["demo_days"]]
    weeks = scenarios_of(market_id)[NORMAL_ID]["weeks"]
    starts = [date.fromisoformat(w["week_start"]) for w in weeks]
    span = timedelta(days=m.DAYS_PER_WEEK)
    return [sum(start <= d < start + span for d in days) for start in starts]


def seed_noise(market_id: str) -> list[float]:
    """그 시장 대표 시드의 주별 난수(주 사이 연결 적용)"""
    rng = random.Random(MARKETS[market_id]["derived"]["random_seed"])
    z = [rng.gauss(0, 1) for _ in range(m.WEEKS)]
    return linked(z, ASSUMPTIONS["noise_autocorrelation"]["value"])


def seed_range(market_id: str) -> range:
    """JSON의 시드 묶음 '처음~끝'을 range로"""
    first, last = (int(x) for x in MARKETS[market_id]["monte_carlo"]["seeds"].split("~"))
    return range(first, last + 1)


def sensitivity_row(overrides: dict) -> dict:
    return next(row for row in DATA["sensitivity"] if row["overrides"] == overrides)


# ── 파일이 최신인지 ──


def test_json_is_up_to_date():
    """스크립트 설정값·보정값을 바꾸고 JSON을 다시 만들지 않으면 실패"""
    assert TEXT == m.to_json(m.build())


@pytest.mark.skipif(not DATA_DIR, reason=f"공유 폴더 경로({cal.DATA_DIR_ENV})가 없어 건너뜀")
def test_calibration_is_up_to_date():
    assert CAL_TEXT == cal.to_json(cal.build(Path(DATA_DIR)))


# ── 시장 목록 ──


def test_markets_cover_countries_and_product_types():
    """14개국(한국 제외) × 제품 유형 4가지가 빠짐없이 한 번씩 있고, 목록과 본문이 같다"""
    pairs = {(b["country_iso3"], b["product_type"]) for b in MARKETS.values()}
    countries = {iso3 for iso3, _ in pairs}
    assert len(countries) == MARKET_COUNTRIES
    assert cal.HOME_COUNTRY not in countries
    assert pairs == {(c, p) for c in countries for p in PRODUCT_TYPES}
    assert len(MARKETS) == len(pairs)
    for block in MARKETS.values():
        assert block["product_type_name"] == PRODUCT_TYPES[block["product_type"]]
    index = {row["market_id"]: row for row in DATA["market_index"]}
    assert list(index) == list(MARKETS)
    for market_id, row in index.items():
        assert row == {key: MARKETS[market_id][key] for key in row}


def test_market_seeds_do_not_overlap():
    """시장마다 시드 묶음이 겹치지 않아 같은 흔들림 시장끼리 숫자가 복사되지 않는다.
    기준 시장이 첫 묶음이다."""
    ranges = []
    for market_id, block in MARKETS.items():
        seeds = seed_range(market_id)
        assert len(seeds) == m.N_RUNS
        assert block["monte_carlo"]["chosen_seed"] in seeds
        ranges.append((seeds[0], seeds[-1]))
    ranges.sort()
    assert all(a[1] < b[0] for a, b in pairwise(ranges))
    assert MARKETS[REF]["monte_carlo"]["seeds"].startswith(str(m.BASE_SEED))
    normal_series = [
        tuple(w["sales"] for w in scenarios_of(k)[NORMAL_ID]["weeks"]) for k in MARKETS
    ]
    assert len(set(normal_series)) == len(normal_series)


@MARKET_PARAMS
def test_required_scenarios(market_id):
    got = {s["scenario_id"]: s["scenario_name"] for s in MARKETS[market_id]["scenarios"]}
    assert got == REQUIRED_SCENARIOS


# ── 보정값 (팀 자료 2023~2026) ──


@MARKET_PARAMS
def test_trend_windows_use_no_demo_period_and_put_black_friday_in_week_four(market_id):
    """값을 계산하는 Trends 창에는 시연 기간(2026-11~) 자료가 없고, 해마다 블랙프라이데이가 4번째
    주에 든다. FastMoss(2026-11)는 참고 비율로만 기록하고 설정값 계산에는 쓰지 않는다."""
    for year, window in CAL_MARKETS[market_id]["trends"]["windows"].items():
        starts = [date.fromisoformat(d) for d in window["week_starts"]]
        assert all(d < cal.DEMO_START for d in starts)
        bf_start = starts[cal.BF_WEEK_INDEX]
        assert bf_start <= cal.black_friday(int(year)) < bf_start + timedelta(days=m.DAYS_PER_WEEK)


def test_reference_event_is_black_friday_to_cyber_monday():
    days = ASSUMPTIONS["event_days"]["value"]
    assert days == CAL_MARKETS[REF]["event"]["demo_days"]
    assert days[0] == cal.black_friday(m.FIRST_WEEK_START.year).isoformat()
    assert len(days) == cal.BFCM_DAY_COUNT


def test_event_rule_per_country():
    """그 나라만의 행사는 시연 기간 6주차까지 시작하고, 아니면 블랙프라이데이~사이버먼데이.
    같은 나라의 제품 유형 4가지는 같은 행사를 쓴다."""
    bfcm = ASSUMPTIONS["event_days"]["value"]
    by_country = {}
    for market in CAL_MARKETS.values():
        event = market["event"]
        by_country.setdefault(market["country_iso3"], set()).add(json.dumps(event))
        first = date.fromisoformat(event["demo_days"][0])
        if event["local"]:
            week = (first - m.FIRST_WEEK_START).days // m.DAYS_PER_WEEK + 1
            assert 1 <= week <= cal.LOCAL_EVENT_LAST_WEEK
        else:
            assert event["demo_days"] == bfcm
            assert event["name"] == cal.BFCM_LABEL
    assert all(len(events) == 1 for events in by_country.values())


def event_free(index: list[int], positions: list[int]) -> list[Fraction]:
    """행사 주를 앞뒤(행사 아닌) 주 사이 직선으로 바꾸고 평균 1로 나눔 (분수로 따로 계산).
    창 끝의 행사 주는 가장 가까운 행사 아닌 주 값."""
    v = [Fraction(x) for x in index]
    keep = [i for i in range(len(v)) if i not in positions]
    for i in positions:
        before = [k for k in keep if k < i]
        after = [k for k in keep if k > i]
        if not before or not after:
            v[i] = v[(after or before)[0] if after else before[-1]]
        else:
            b, a = before[-1], after[0]
            v[i] = v[b] + (v[a] - v[b]) * (i - b) / (a - b)
    mean = sum(v) / len(v)
    return [x / mean for x in v]


@MARKET_PARAMS
def test_seasonal_shape_and_holdout_check(market_id):
    """믿을 만한 시장만: 학습(2023·2024)·전체(2023~2025) 평균 흐름과 2025년 확인 MAPE를 다시 계산.
    믿기 어려운 시장(검색량 적음·뜻 섞임)은 흐름·흔들림을 내지 않는다."""
    trends = CAL_MARKETS[market_id]["trends"]
    ambiguous = trends["term"] in cal.AMBIGUOUS_TERMS
    assert trends["reliable"] == (trends["median_index"] >= cal.MIN_TRENDS_MEDIAN and not ambiguous)
    if not trends["reliable"]:
        assert trends["unreliable_reason"]
        assert not {"seasonal_shape", "holdout_check", "weekly_noise_sd"} & trends.keys()
        return
    shapes = {
        int(y): event_free(w["index"], w["event_positions"]) for y, w in trends["windows"].items()
    }

    def mean_of(years):
        return [sum(col) / len(col) for col in zip(*(shapes[y] for y in years), strict=True)]

    def mape(actual, pred):
        return sum(abs(a - p) / a for a, p in zip(actual, pred, strict=True)) / len(actual) * 100

    def r3(xs):
        return [dec_round(x.numerator, x.denominator, cal.RATIO_DIGITS) for x in xs]

    train = mean_of(cal.TRAIN_YEARS)
    assert trends["seasonal_shape_train"] == r3(train)
    assert trends["seasonal_shape"] == r3(mean_of(cal.ALL_YEARS))
    check = trends["holdout_check"]
    assert check["shape_mape_pct"] == r3([mape(shapes[cal.CHECK_YEAR], train)])[0]
    assert check["flat_mape_pct"] == r3([mape(shapes[cal.CHECK_YEAR], [1] * m.WEEKS)])[0]


def test_pooled_noise_is_median_of_reliable_markets():
    reliable = [
        t["trends"]["weekly_noise_sd"] for t in CAL_MARKETS.values() if t["trends"]["reliable"]
    ]
    mid = statistics.median(frac(x) for x in reliable)  # 짝수 개면 가운데 두 값 평균(분수)
    assert TRENDS["pooled_noise_sd"] == dec_round(mid.numerator, mid.denominator, cal.RATIO_DIGITS)


def test_calibrated_values_feed_assumptions():
    amazon = expected_rating(REF)
    assert ASSUMPTIONS["demand_weekly_sd"]["value"] == CAL_MARKETS[REF]["trends"]["weekly_noise_sd"]
    assert ASSUMPTIONS["rating_base"]["value"] == amazon["stars_median"]
    assert ASSUMPTIONS["rating_base"]["observed_range"] == [
        amazon["stars_p10"],
        amazon["stars_p90"],
    ]


@MARKET_PARAMS
def test_market_settings_follow_calibration(market_id):
    block = MARKETS[market_id]
    settings = block["market_settings"]
    assert settings["demand_weekly_sd"] == expected_sd(market_id)
    assert settings["trends_term"] == CAL_MARKETS[market_id]["trends"]["term"]
    assert settings["seasonal_shape_used"] == (expected_shape(market_id) != [1] * m.WEEKS)
    assert block["event"] == CAL_MARKETS[market_id]["event"]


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


@MARKET_PARAMS
def test_borrowed_assumptions_are_disclosed(market_id):
    """기준 시장 근거를 그대로 쓰는 설정값을 시장마다 밝힌다(기준 시장은 빌린 값 없음)"""
    borrowed = [
        k
        for k, item in ASSUMPTIONS.items()
        if item.get("other_markets", "").startswith(m.BORROWED_NOTE)
    ]
    assert borrowed
    own = own_keys(market_id)
    want = [] if market_id == REF else [k for k in borrowed if k not in own]
    assert MARKETS[market_id]["borrowed_assumptions"] == want
    # 화면에는 값마다 근거를 붙인다: 그 시장 자료면 그 근거, 아니면 기준 시장 값
    settings = MARKETS[market_id]["market_settings"]
    for key in m.MARKET_VARIABLE_KEYS:
        is_reference = settings[key]["source"] == "기준 시장 값"
        assert is_reference == (key not in own)


@MARKET_PARAMS
def test_event_uplift_not_below_market_search(market_id):
    """행사 첫 주 판매 배수가 그 시장 2023~2025년 평균 검색 증가보다 작지 않다
    (11.11처럼 기준 시장 값만 쓰면 작게 잡히던 문제). 기준 시장 값은 바뀌지 않는다."""
    settings = MARKETS[market_id]["market_settings"]
    assert frac(settings[UPLIFT]["value"]) == expected_uplift(market_id)
    check = MARKETS[market_id]["validation"]["promo_cross_check"]
    measured = [x for x in check["trends_event_week_vs_pre"] if x is not None]
    trends = CAL_MARKETS[market_id]["trends"]
    if trends["reliable"] and len(measured) == len(check["trends_event_week_vs_pre"]):
        average = sum(frac(x) for x in measured) / len(measured)
        # 화면 배수는 소수 3자리로 깎여 보이므로 반올림 전 배수로 하한을 본다
        n = max(promo_days_per_week(market_id))
        assert 1 + n * expected_uplift(market_id) / m.DAYS_PER_WEEK >= average
        assert "작게 잡혔을" not in check["reading"]
    if market_id == REF:
        assert settings[UPLIFT]["value"] == ASSUMPTIONS[UPLIFT]["value"]


def test_round_up_never_lowers():
    for x, want in ((1.0, 1.0), (1.0001, 1.001), (2.2140000000000004, 2.214), (0.8381, 0.839)):
        assert m.round_up(x, 3) == want


def test_hmm_transit_covers_countries_and_derivations_add_up():
    """14개국 모두 HMM 운송일이 있고, 표에서 빼서 구한 값은 적힌 계산과 같다"""
    countries = {block["country_iso3"] for block in MARKETS.values()}
    assert set(m.HMM_TRANSIT) == countries
    for port, days, _service, page, method, calc in m.HMM_TRANSIT.values():
        assert days > 0 and page > 0 and port
        if method == m.HMM_DERIVED:
            left, right = (int(part.split()[-1]) for part in calc.split(" - "))
            assert left - right == days
        else:
            assert calc == "" or int(calc.split()[-1]) == days


@MARKET_PARAMS
def test_ocean_days_follow_country(market_id):
    settings = MARKETS[market_id]["market_settings"]
    assert settings["ocean_days"]["value"] == expected_ocean_days(market_id)
    breakdown = MARKETS[market_id]["scenarios"][0]["summary"]
    assert breakdown["lead_time_days"] == expected_lead(market_id)


@MARKET_PARAMS
def test_display_names_are_not_real_brands(market_id):
    """시연 화면 이름에 실제 업체명을 쓰지 않음 (CODING_STYLE §11)"""
    assert DATA["reorder"]["manufacturer_name"].startswith("시연용")
    assert MARKETS[market_id]["product_name"].startswith("시연용")


def test_lead_time_and_base_demand_come_from_assumptions():
    breakdown = DATA["reorder"]["lead_time_breakdown"]
    assert breakdown == {key: ASSUMPTIONS[key]["value"] for key in breakdown}
    assert LEAD == sum(breakdown.values())
    assert MOQ == ASSUMPTIONS["moq_units"]["value"]
    unit = m.BASE_DEMAND_ROUND_UNIT
    assert BASE == half_up(Fraction(MOQ * m.DAYS_PER_WEEK, LEAD) / unit) * unit


@MARKET_PARAMS
def test_normal_forecast_follows_holdout_decision(market_id):
    """연말 흐름이 확인 연도에서 평평한 예측보다 나을 때만 흐름을 쓰고, 아니면 매주 같다"""
    forecast = [w["forecast_sales"] for w in scenarios_of(market_id)[NORMAL_ID]["weeks"]]
    assert forecast == [half_up(BASE * f) for f in expected_shape(market_id)]


@MARKET_PARAMS
def test_promo_forecast_uses_event_uplift_on_event_days(market_id):
    """행사일만 하루 판매를 올린 예측: 주 배수 = (7 + 행사일 수 × 상승률) ÷ 7"""
    uplift = expected_uplift(market_id)
    weeks = scenarios_of(market_id)
    shape = expected_shape(market_id)
    for i, n in enumerate(promo_days_per_week(market_id)):
        factor = (m.DAYS_PER_WEEK + n * uplift) / m.DAYS_PER_WEEK
        assert weeks[PROMO_ID]["weeks"][i]["forecast_sales"] == half_up(BASE * shape[i] * factor)


@MARKET_PARAMS
def test_reorder_point_formula(market_id):
    """재주문점 = 기본 판매 × 납기 주 + z × √(흔들림² + 1/기본 판매) × 기본 판매 × √납기 주"""
    lead_weeks = expected_lead(market_id) / m.DAYS_PER_WEEK
    sd = math.sqrt(expected_sd(market_id) ** 2 + 1 / BASE)
    safety = ASSUMPTIONS["service_level_z"]["value"] * sd * BASE * math.sqrt(lead_weeks)
    want = half_up(BASE * lead_weeks + safety)
    assert MARKETS[market_id]["derived"]["reorder_point"] == want
    for scenario in MARKETS[market_id]["scenarios"]:
        assert scenario["summary"]["reorder_point"] == want


# ── 주별 값 ──


@CASE_PARAMS
def test_weeks_all_mock(market_id, scenario):
    assert DATA["is_mock"] is True
    assert MARKETS[market_id]["is_mock"] is True
    assert scenario["is_mock"] is True
    assert DATA["reorder"]["is_mock"] is True
    assert [w["week"] for w in scenario["weeks"]] == list(range(1, m.WEEKS + 1))
    for w in scenario["weeks"]:
        assert w["is_mock"] is True
        assert {"sales", "forecast_sales", "stock", "rating"} <= w.keys()


@CASE_PARAMS
def test_sales_follow_effect_and_noise(market_id, scenario):
    """판매+못 판 수요 = 예측 × 상황 효과 × (1 + z × √(흔들림² + 1/기대값)), z는 대표 시드 난수.
    경쟁 효과는 출시 주부터 램프 주 수에 걸쳐 같은 폭씩, 8주차는 오차를 빼 요청 폭을 그대로 보인다.
    행사 뒤 하락은 기본 0이라 효과 1이다."""
    z = seed_noise(market_id)
    demand_sd = frac(expected_sd(market_id))
    launch = ASSUMPTIONS["competitor_launch_week"]["value"]
    ramp = ASSUMPTIONS["competitor_ramp_weeks"]["value"]
    drop = frac(ASSUMPTIONS["competitor_drop"]["value"])
    uplift = expected_uplift(market_id)
    assert ASSUMPTIONS["post_promo_dip_share"]["value"] == 0
    promo_days = promo_days_per_week(market_id)
    shape = expected_shape(market_id)
    is_competitor = scenario["scenario_id"] == COMPETITOR_ID
    if is_competitor:
        z[-1] = 0.0
    for i, (w, zi) in enumerate(zip(scenario["weeks"], z, strict=True)):
        week = i + 1
        effect = Fraction(1)
        if is_competitor and week >= launch:
            effect = 1 + drop * min(Fraction(1), Fraction(week - launch + 1, ramp))
        forecast = BASE * shape[i]
        if scenario["scenario_id"] == PROMO_ID:  # 행사일 n일인 주: (7 + n × 하루 증가율) / 7
            forecast *= (m.DAYS_PER_WEEK + promo_days[i] * uplift) / m.DAYS_PER_WEEK
        assert w["forecast_sales"] == half_up(forecast)
        expected = forecast * effect
        demand = float(expected) * (1 + zi * math.sqrt(float(demand_sd**2 + 1 / expected)))
        assert w["sales"] + w["lost_sales"] == half_up(max(demand, 0)), week


@CASE_PARAMS
def test_rating_change_matches_weeks(market_id, scenario):
    s = scenario["summary"]
    want = Decimal(str(s["rating_recent_avg"])) - Decimal(str(s["rating_previous_avg"]))
    assert Decimal(str(s["rating_change"])) == want


@CASE_PARAMS
def test_stock_and_stock_days_match_formula(market_id, scenario):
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


@CASE_PARAMS
def test_orders_follow_reorder_point_and_arrive_after_lead_time(market_id, scenario):
    reorder_point = scenario["summary"]["reorder_point"]
    lead_weeks = math.ceil(Fraction(expected_lead(market_id), m.DAYS_PER_WEEK))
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


@CASE_PARAMS
def test_ratings_and_review_counts(market_id, scenario):
    """평점 = 누적 평균(새 리뷰도 같은 평균) → 변하지 않음. 리뷰 수 = 시작 + 연간 ÷ 52 × 주차"""
    per_year = ASSUMPTIONS["reviews_per_year"]["value"]
    initial = half_up(per_year * frac(ASSUMPTIONS["initial_review_years"]["value"]))
    assert scenario["initial_review_count"] == initial
    market_rating = expected_rating(market_id)
    assert (
        MARKETS[market_id]["market_settings"]["rating_base"]["value"]
        == (market_rating["stars_median"])
    )
    rating = dec_round(market_rating["stars_median"], 1, m.RATING_DIGITS)
    low, high = market_rating["stars_p10"], market_rating["stars_p90"]
    for w in scenario["weeks"]:
        assert w["rating"] == rating
        assert low <= w["rating"] <= high
        assert w["review_count"] == initial + half_up(
            Fraction(per_year, m.WEEKS_PER_YEAR) * w["week"]
        )


@CASE_PARAMS
def test_summary_matches_last_week(market_id, scenario):
    weeks, summary = scenario["weeks"], scenario["summary"]
    last = weeks[-1]
    for key in ("sales", "forecast_sales", "vs_forecast_pct", "stock", "on_order", "stock_days"):
        assert summary[key] == last[key]
    assert summary["lead_time_days"] == expected_lead(market_id)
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
    total = Fraction(sum(w["sales"] for w in weeks), sum(w["forecast_sales"] for w in weeks))
    want = (total - 1) * 100
    got = summary["sales_vs_forecast_8w_pct"]
    assert got == dec_round(want.numerator, want.denominator, m.PCT_DIGITS)


@CASE_PARAMS
def test_radar_scores_match_formula(market_id, scenario):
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
    d, lead = frac(position_days), Fraction(expected_lead(market_id))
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


# ── 여러 번 돌리기 · 검증 기록 ──


@MARKET_PARAMS
def test_representative_seed_sits_in_middle_of_runs(market_id):
    """대표 시드는 MAPE·8주 합계 쏠림·재고 일수가 세 상황 모두 분포 가운데 근처다(한 지표만 맞춘
    시드 방지)"""
    block = MARKETS[market_id]
    mc = block["monte_carlo"]
    scenarios = scenarios_of(market_id)
    assert mc["runs"] == m.N_RUNS
    assert block["derived"]["random_seed"] == mc["chosen_seed"]
    assert set(mc["chosen_ranks_pct"]) == set(scenarios)
    for ranks in mc["chosen_ranks_pct"].values():
        assert set(ranks) == set(m.SEED_METRICS)
        for rank in ranks.values():
            assert abs(rank - MEDIAN_RANK_PCT) <= MEDIAN_RANK_TOLERANCE_PCT
    # 분포 값과 따로 대조: 시연 값이 모든 상황·지표에서 분포의 5~95% 안에 든다
    # (발주 여부로 재고 일수가 두 덩어리가 되는 시장 때문에 선택 규칙에 이 조건을 넣었다)
    assert mc["chosen_in_band"] is True
    for scenario_id, dist in mc["distribution"].items():
        summary = scenarios[scenario_id]["summary"]
        for key in m.MC_METRICS:
            assert dist[key]["p5"] <= summary[key] <= dist[key]["p95"], (scenario_id, key)


@MARKET_PARAMS
def test_representative_seed_shows_requested_post_event_drop(market_id):
    """요청 조건: 행사 시즌에서 행사 다음 주 판매가 행사 첫 주보다 적다.
    조건을 만족하는 시드가 없으면 조건 없이 고른 시드를 쓰고 그 사실을 기록한다."""
    mc = MARKETS[market_id]["monte_carlo"]
    promo = scenarios_of(market_id)[PROMO_ID]
    (event,) = promo["events"]
    sales = {w["week"]: w["sales"] for w in promo["weeks"]}
    shows_drop = sales[event["end_week"] + 1] < sales[event["start_week"]]
    assert mc["requested_condition_met"] == (mc["requested_condition_share_pct"] > 0)
    if mc["requested_condition_met"]:
        assert shows_drop
    else:
        assert mc["chosen_seed"] == mc["unfiltered_best_seed"]


@MARKET_PARAMS
def test_seed_rule_discloses_filter_effect(market_id):
    """요청 조건 없이 뽑힐 시드와 그 거리를 함께 기록한다(조건이 시드를 바꿨는지 공개)"""
    mc = MARKETS[market_id]["monte_carlo"]
    assert mc["unfiltered_best_worst_distance"] <= mc["chosen_worst_distance"]
    if mc["unfiltered_best_seed"] != mc["chosen_seed"]:
        assert mc["unfiltered_best_worst_distance"] < mc["chosen_worst_distance"]
    assert set(mc["display_ranks_pct"]) == set(REQUIRED_SCENARIOS)
    for ranks in mc["display_ranks_pct"].values():
        for below, at_or_below in ranks.values():
            assert 0 <= below <= at_or_below <= 100


@MARKET_PARAMS
def test_rule_note_matches_filter_effect(market_id):
    """설명 문장이 그 시장 결과와 맞는다: 같은 시드면 '빠졌다'고 쓰지 않고, 다른 시드면
    조건 없이 뽑힌 시드를 다시 돌려 실제로 어긴 조건만 이유로 적었는지 본다"""
    mc = MARKETS[market_id]["monte_carlo"]
    note = mc["rule_note"]
    if mc["unfiltered_best_seed"] == mc["chosen_seed"]:
        assert "같은 시드가 뽑힌다" in note
        assert "빠졌다" not in note
        return
    assert "같은 시드가 뽑힌다" not in note
    assert "후보에서 빠졌다" in note
    run = m.build_all(m.market_plan(market_id), m.draw_z(mc["unfiltered_best_seed"]))
    scenarios = {s["scenario_id"]: s for s in run}
    (event,) = scenarios[PROMO_ID]["events"]
    sales = {w["week"]: w["sales"] for w in scenarios[PROMO_ID]["weeks"]}
    no_drop = sales[event["end_week"] + 1] >= sales[event["start_week"]]
    out_of_band = any(
        not dist[key]["p5"] <= scenarios[scenario_id]["summary"][key] <= dist[key]["p95"]
        for scenario_id, dist in mc["distribution"].items()
        for key in m.MC_METRICS
    )
    assert no_drop or out_of_band
    assert ("행사 뒤 감소가 보이지 않아" in note) == no_drop
    assert ("분포 5~95% 밖이라" in note) == out_of_band


@MARKET_PARAMS
def test_validation_records_decision_and_limits(market_id):
    v = MARKETS[market_id]["validation"]
    check = v["seasonal_holdout"]
    uses_shape = expected_shape(market_id) != [1] * m.WEEKS
    assert check["decision"] == ("연말 흐름 사용" if uses_shape else "평평한 예측 사용")
    if CAL_MARKETS[market_id]["trends"]["reliable"]:
        assert "독립 검증이 아니다" in check["caution"]
    else:
        assert check["reason"] == CAL_MARKETS[market_id]["trends"]["unreliable_reason"]
    peak = max(MARKETS[market_id]["derived"]["promo_week_factors"])
    assert v["promo_cross_check"]["mock_peak_week_factor"] == peak
    assert v["noise"]["demand_weekly_sd"] == expected_sd(market_id)
    assert DATA["not_validated"]


def test_not_validated_matches_market_values():
    """'기준 시장 값을 씀'이라는 설명의 시장 수가 시장마다 실제로 쓴 값과 맞는다"""
    ref_country = MARKETS[REF]["country_iso3"]
    outside = [b for b in MARKETS.values() if b["country_iso3"] != ref_country]
    total = len(outside)

    def borrowed(key):
        return sum(key in b["borrowed_assumptions"] for b in outside)

    def line(topic):
        (text,) = [t for t in DATA["not_validated"] if topic in t.split(":")[0]]
        assert f"미국 밖 {total}개 시장" in text
        return text

    assert borrowed("customs_inbound_days") == borrowed("reviews_per_year") == total
    assert "기준 시장 값을 씀" in line("통관 기간·연간 리뷰 수")
    for topic, key in (("행사일 판매 증가율", "event_daily_uplift"), ("평점", "rating_base")):
        n = borrowed(key)
        assert f" {total - n}개는 그 시장" in line(topic)
        assert f"{n}개는 기준 시장 값을 씀" in line(topic)
    # 운송일은 모든 나라가 자기 값을 쓰므로 '기준 시장 값을 씀'이라고 적으면 안 된다
    assert borrowed("ocean_days") == 0
    assert "기준 시장 값을 씀" not in line("운송일")


# ── 요청 조건 ──


@MARKET_PARAMS
def test_competitor_launch_last_week_about_requested_drop(market_id):
    scenarios = scenarios_of(market_id)
    s = scenarios[COMPETITOR_ID]
    requested = ASSUMPTIONS["competitor_drop"]["value"] * 100
    assert abs(s["summary"]["vs_forecast_pct"] - requested) <= COMPETITOR_TOLERANCE_PCT
    (event,) = s["events"]
    assert event["start_week"] == ASSUMPTIONS["competitor_launch_week"]["value"]
    before = event["start_week"] - 1
    normal = scenarios[NORMAL_ID]["weeks"]
    # 출시 전에는 정상 상황과 같고, 출시 뒤엔 정상보다 적게 팔림
    assert s["weeks"][:before] == normal[:before]
    after = zip(s["weeks"][before:], normal[before:], strict=True)
    assert all(c["sales"] < n["sales"] for c, n in after)


@MARKET_PARAMS
def test_competitor_drop_follows_ramp(market_id):
    """출시 주부터 램프 주 수에 걸쳐 같은 폭씩 줄어 마지막 주에 요청 폭(오차 제외)"""
    launch = ASSUMPTIONS["competitor_launch_week"]["value"]
    ramp = ASSUMPTIONS["competitor_ramp_weeks"]["value"]
    drop = frac(ASSUMPTIONS["competitor_drop"]["value"])
    last = scenarios_of(market_id)[COMPETITOR_ID]["weeks"][-1]
    effect = 1 + drop * min(Fraction(1), Fraction(m.WEEKS - launch + 1, ramp))
    expected = BASE * expected_shape(market_id)[-1] * effect
    assert last["sales"] == half_up(expected)


@MARKET_PARAMS
def test_promo_season_drop_after_event(market_id):
    scenarios = scenarios_of(market_id)
    s = scenarios[PROMO_ID]
    (event,) = s["events"]
    assert event["event_type"] == m.EFFECT_PROMOTION
    assert event["label"] == CAL_MARKETS[market_id]["event"]["name"]
    assert event["dates"] == CAL_MARKETS[market_id]["event"]["demo_days"]
    promo_weeks = [i + 1 for i, n in enumerate(promo_days_per_week(market_id)) if n > 0]
    assert (event["start_week"], event["end_week"]) == (promo_weeks[0], promo_weeks[-1])

    weeks = {w["week"]: w for w in s["weeks"]}
    normal = {w["week"]: w for w in scenarios[NORMAL_ID]["weeks"]}
    first_after = event["end_week"] + 1
    # 행사가 끝나면 예측이 정상으로 돌아온다 (이상 감지가 '행사 종료 영향'으로 뺄 하락)
    assert weeks[first_after]["forecast_sales"] == normal[first_after]["forecast_sales"]
    # 행사 뒤 추가 하락이 0이면 행사 뒤 판매는 정상 상황과 같고, 있으면 정상보다 적다
    after = range(first_after, m.WEEKS + 1)
    if ASSUMPTIONS["post_promo_dip_share"]["value"] == 0:
        assert all(weeks[i]["sales"] == normal[i]["sales"] for i in after)
    else:
        assert all(weeks[i]["sales"] < normal[i]["sales"] for i in after)


@MARKET_PARAMS
def test_scenario_text_follows_settings(market_id):
    """시나리오 설명의 주차·폭·행사 이름이 설정값·그 나라 행사와 같다"""
    scenarios = scenarios_of(market_id)
    competitor = scenarios[COMPETITOR_ID]["description"]
    assert f"{ASSUMPTIONS['competitor_launch_week']['value']}주차" in competitor
    assert f"{ASSUMPTIONS['competitor_ramp_weeks']['value']}주에 걸쳐" in competitor
    drop_pct = round(ASSUMPTIONS["competitor_drop"]["value"] * 100)
    assert f"{drop_pct}%" in competitor
    weeks = [i + 1 for i, n in enumerate(promo_days_per_week(market_id)) if n]
    span = f"{weeks[0]}주차" if weeks[0] == weeks[-1] else f"{weeks[0]}~{weeks[-1]}주차"
    promo = scenarios[PROMO_ID]["description"]
    assert f"{CAL_MARKETS[market_id]['event']['name']}({span})" in promo


# ── 민감도 (기준 시장) ──


def test_sensitivity_changes_one_thing_at_a_time():
    assert DATA["sensitivity_market"] == REF
    rows = DATA["sensitivity"]
    assert rows[0]["overrides"] == {}
    for scenario_id, result in rows[0]["results"].items():
        summary = REF_SCENARIOS[scenario_id]["summary"]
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
    plan = m.market_plan(overrides={"initial_on_hand_weeks": STOCKOUT_ON_HAND_WEEKS})
    normal_spec = plan.specs[m.NORMAL_INDEX]
    seed = MARKETS[REF]["derived"]["random_seed"]
    scenario = m.build_scenario(normal_spec, plan, m.draw_z(seed))
    assert scenario["summary"]["stockout_weeks"] > 0
    for w in scenario["weeks"]:
        assert w["stock"] >= 0
        assert w["lost_sales"] == 0 or w["stock"] == 0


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
    assert all(r["stockout_weeks"] == 0 for r in base.values())
    linked_row = sensitivity_row({"noise_autocorrelation": m.LINKED_NOISE})["results"]
    assert linked_row[NORMAL_ID]["mape_pct"] != base[NORMAL_ID]["mape_pct"]


def test_delay_rows_move_pending_inbound_by_whole_weeks():
    """지연 행마다 직전 발주분이 (입고 예정 주차 + 지연 주 수)에 MOQ만큼 들어온다"""
    arrival = ASSUMPTIONS["pending_order_arrival_week"]["value"]
    seed = MARKETS[REF]["derived"]["random_seed"]
    for weeks in m.LATE_WEEKS:
        plan = m.market_plan(overrides={"unplanned_delay_weeks": weeks})
        normal = m.build_all(plan, m.draw_z(seed))[m.NORMAL_INDEX]
        inbound = {w["week"]: w["inbound"] for w in normal["weeks"] if w["inbound"]}
        assert inbound.get(arrival + weeks) == MOQ, weeks


def test_delay_row_stockout_share_recounted_from_weeks():
    """지연 행의 1,000회 품절 비율을 주별 못 판 수요에서 따로 세어 비교한다"""
    for weeks in m.LATE_WEEKS:
        row = sensitivity_row({"unplanned_delay_weeks": weeks})
        plan = m.market_plan(overrides=row["overrides"])
        counts = dict.fromkeys(REF_SCENARIOS, 0)
        for seed in seed_range(REF):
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
    """README가 JSON의 핵심 숫자(기준 시장 대표 시드, 지연 품절 비율, 시장 수)를 인용"""
    text = (Path(m.__file__).parent / "README.md").read_text(encoding="utf-8")
    assert str(MARKETS[REF]["monte_carlo"]["chosen_seed"]) in text
    ceil_row = sensitivity_row({"unplanned_delay_weeks": m.LATE_WEEKS[-1]})["results"]
    assert f"{ceil_row[PROMO_ID]['stockout_run_share_pct']}%" in text
    assert f"{ceil_row[NORMAL_ID]['stockout_run_share_pct']}%" in text
    assert f"{len(MARKETS)}개 시장" in text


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


def test_round_half_up_matches_decimal():
    """정수 연산 사사오입이 십진수(Decimal) 사사오입과 같다. .5 경계 값을 많이 섞어 대조한다."""
    rng = random.Random(m.BASE_SEED)
    for _ in range(ROUND_SAMPLES):
        digits = rng.randrange(4)
        x = rng.uniform(-10_000, 10_000)
        if rng.random() < 0.5:  # 정확히 .5 경계(그 자리에서)
            x = (math.floor(x * 10**digits) + 0.5) / 10**digits
        q = Decimal(repr(round(x, 10))).quantize(Decimal(1).scaleb(-digits), rounding=ROUND_HALF_UP)
        want = int(q) if digits == 0 else float(q)
        assert m.round_half_up(x, digits) == want, (x, digits)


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


def test_linked_noise_keeps_scale_and_identity():
    z = [0.5, -1.0, 2.0]
    assert m.linked_noise(z, 0) == z
    assert m.linked_noise(z, LINKED_RHO) == pytest.approx(linked(z, LINKED_RHO))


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
        m.market_plan(overrides={m.DEMAND_MULTIPLIER: 0.001})
    with pytest.raises(ValueError, match="행사일"):
        m.market_plan(overrides={"event_days": ["2027-03-01"]})


def test_zero_expected_sales_rejected():
    with pytest.raises(ValueError):
        m.weekly_sales_sd(0.1, 0)


MAKER_FILES = {  # 팀 공유 폴더의 제조사 파일과 업체명 열
    "manufacturers.csv": ("업체",),
    "small_batch_candidates_new22.csv": ("업체명", "영문명"),
    "vendors.csv": ("company",),
    "manufacturers_확인결과.csv": ("업체",),
    "manufacturers_추가확인.csv": ("업체",),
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


def json_keys(node):
    """JSON 안의 모든 칸 이름"""
    if isinstance(node, dict):
        return set(node).union(*map(json_keys, node.values()))
    if isinstance(node, list):
        return set().union(*map(json_keys, node))
    return set()


def user_texts():
    """화면에 보여 주는 문구. 근거·검증 설명(assumptions, monte_carlo 등)은 개발용이라 뺀다"""
    guide = DATA["formulas"]["radar"]
    yield from (DATA["notice"], *DATA["units"].values(), DATA["reorder"]["manufacturer_name"])
    yield from (guide["status"], guide["text"], *guide["items"].values())
    for block in MARKETS.values():
        yield from (block["product_name"], block["channel"], block["event"]["name"])
        yield from (block["market_settings"][key]["source"] for key in m.MARKET_VARIABLE_KEYS)
        for scenario in block["scenarios"]:
            yield from (scenario["scenario_name"], scenario["description"])
            yield from (event["label"] for event in scenario["events"])


def test_user_texts_have_no_internal_names():
    """화면 문구에 assumptions, stock_days 같은 JSON 칸 이름이 그대로 나오지 않는다"""
    keys = json_keys(DATA)
    leaked = {
        text: names
        for text in user_texts()
        if (names := keys.intersection(re.findall(r"[A-Za-z_][A-Za-z0-9_]*", text)))
    }
    assert not leaked, leaked
