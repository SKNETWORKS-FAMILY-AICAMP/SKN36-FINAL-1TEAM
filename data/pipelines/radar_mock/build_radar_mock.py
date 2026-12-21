# 피치 레이더 시연용 목업 생성 (UI-38~40, UI-43, TL-10) — 관련 이슈: #25, 담당: 강민지
# 판매·재고·평점은 실데이터가 아니라 중간발표 시연용 목업이다. 모든 값에 is_mock=True를 붙인다.
#
# 숫자를 손으로 정하지 않는다. 아래 ASSUMPTIONS의 설정값(팀 수집 자료·공개 자료·가정·요청값)과
# 팀 자료 보정값(radar_calibration.json, calibrate_team_data.py가 2023~2026 팀 자료에서 계산)만으로
# 주간 예측 → 실제 판매 → 재고·발주 → 화면 계산 값을 차례로 만든다. 설정값마다 출처·원래 숫자·
# 계산 방법을 JSON의 assumptions에 함께 넣어, "이 숫자는 이 자료에서 나왔다"고 설명할 수 있게 한다.
# 근거를 찾지 못한 값은 kind='가정'으로 표시하고 이유를 적으며, 민감도 표로 값이 바뀌면 결과가
# 어떻게 달라지는지 함께 보인다. 식 중 '제안' 표시가 붙은 것은 팀 확정 전이다(D-15).
# 시연 화면에 나오는 이름(제품·제조사)에는 실제 브랜드명을 쓰지 않는다(CODING_STYLE §11).
#
# 실행: python -X utf8 build_radar_mock.py  → ../../fixtures/radar/pitch_radar_mock.json
import json
import math
import random
from bisect import bisect_left, bisect_right
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from datetime import date, timedelta
from decimal import ROUND_HALF_UP, Decimal
from functools import cache
from pathlib import Path

from calibrate_team_data import black_friday, quantile, to_json

POWERREVIEWS_URL = (
    "https://www.powerreviews.com/wp-content/uploads/2023/10/"
    "2023-Ratings-Reviews-Report_-Amazon-Edition-1.pdf"
)
FIXTURE_DIR = Path(__file__).resolve().parents[2] / "fixtures" / "radar"
OUT_PATH = FIXTURE_DIR / "pitch_radar_mock.json"
CALIBRATION_PATH = FIXTURE_DIR / "radar_calibration.json"
CALIBRATION = json.loads(CALIBRATION_PATH.read_text(encoding="utf-8"))
TRENDS = CALIBRATION["trends"]
AMAZON = CALIBRATION["amazon_rating"]
FASTMOSS = CALIBRATION["fastmoss"]

# ── 기간·단위 ──
# 시연 기간: 2026-11-02(월)부터 8주.
# 미국 블랙프라이데이 2026-11-27(4주차)·사이버먼데이 11-30(5주차).
FIRST_WEEK_START = date(2026, 11, 2)
BFCM_DAY_COUNT = 4  # 블랙프라이데이(금)~사이버먼데이(월)
WEEKS = 8
RECENT_WEEKS = 4  # 평점 '지난달 대비'와 판매 추세에서 비교하는 묶음 길이
DAYS_PER_WEEK = 7
WEEKS_PER_YEAR = 52
BFCM_DAYS = [black_friday(FIRST_WEEK_START.year) + timedelta(days=k) for k in range(BFCM_DAY_COUNT)]
COMPETITOR_LAUNCH_WEEK = 6  # 8주 안에 출시 전·후가 모두 보이게 둔 시연용 배치
COMPETITOR_RAMP_WEEKS = 3


def week_of(day: date) -> int:
    """시연 기간의 몇 주차인지 (1부터)"""
    return (day - FIRST_WEEK_START).days // DAYS_PER_WEEK + 1


def days_per_week_text(days: list[date]) -> str:
    """예: '4주차 3일, 5주차 1일'"""
    weeks = [week_of(d) for d in days]
    return ", ".join(f"{w}주차 {weeks.count(w)}일" for w in sorted(set(weeks)))


def week_range_text(days: list[date]) -> str:
    """예: '4~5주차'"""
    first, last = week_of(min(days)), week_of(max(days))
    return f"{first}주차" if first == last else f"{first}~{last}주차"


BASE_DEMAND_ROUND_UNIT = 10  # 기본 주간 판매를 10개 단위로 맞춰 '계산된 값'임이 드러나게 한다
RATING_MIN, RATING_MAX = 1, 5

# ── 화면 값 소수 자리 ──
STOCK_DAYS_DIGITS = 1
PCT_DIGITS = 1
RATING_DIGITS = 1
RATING_AVG_DIGITS = 2
FACTOR_DIGITS = 3

# ── 레이더 점수 ──
SCORE_MIN, SCORE_MAX = 0, 100
TREND_NEUTRAL_SCORE = 50  # 최근 4주와 그 전 4주 판매가 같으면 50점
OVERSTOCK_LEAD_MULTIPLE = 2  # 보유 일수가 납기의 2배를 넘으면 과잉 재고로 본다
OVERSTOCK_PENALTY_PER_LEAD = 50  # 과잉 구간에서 납기 1배만큼 더 쌓일 때마다 깎는 점수

# ── 난수: 여러 번 돌린 결과 중 대표 시드 하나를 시연에 쓴다 ──
BASE_SEED = 20261102
N_RUNS = 1000
SEEDS = range(BASE_SEED, BASE_SEED + N_RUNS)
# 대표 시드 규칙: 요청 조건(행사 시즌에서 행사 다음 주 판매가 행사 첫 주보다 적음)을 만족하는 시드
# 중, 세 상황 모두에서 SEED_METRICS 값의 순위(1,000회 중 몇 % 위치)를 구하고,
# 중앙(50%)에서 가장 멀리 떨어진 지표의 거리가 가장 작은 시드(같으면 작은 시드).
# 한 지표만 맞추면 다른 지표가 극단값일 수 있어서(예: MAPE는 중앙인데 판매가 한쪽으로 쏠림) 함께
# 본다. 보기 좋은 시드를 손으로 고르지 않고, 결과 분포(SUMMARY_PERCENTILES)를 함께 낸다.
SEED_METRICS = ("mape_pct", "sales_vs_forecast_8w_pct", "stock_days")
MEDIAN_RANK = 0.5
SUMMARY_PERCENTILES = (5, 50, 95)

TEAM_DATA = "팀 수집 자료(저장소 밖 공유 폴더 '데이터 수집/원본데이터')"
VENDOR_FILE = f"{TEAM_DATA} 제조사/small_batch_candidates_new22.csv"
TRENDS_PERIOD = TRENDS["period_used"]
POST_EVENT = [v for year in TRENDS["event_uplift"].values() for v in year["post_weeks_vs_pre"]]
BF_WEEK = [year["bf_week_vs_pre"] for year in TRENDS["event_uplift"].values()]


@cache
def quantum(digits: int) -> Decimal:
    """반올림 자릿수 단위(예: 1 → 0.1). 같은 값을 수십만 번 만들지 않게 한 번만 만든다."""
    return Decimal(1).scaleb(-digits)


def round_half_up(x: float, digits: int = 0) -> int | float:
    """사사오입. 파이썬 round()는 4.275 같은 값을 계산 순서에 따라 4.27/4.28로 다르게 내므로
    소수 10자리에서 한 번 정리한 뒤 십진수로 반올림한다. 음수 .5는 0에서 먼 쪽으로 간다
    (-34.95 → -35.0). JS Math.round는 +∞ 쪽(-34.9)이라 다르므로, 화면은 다시 반올림하지 말고
    이 JSON 값을 그대로 쓴다."""
    rounded = Decimal(repr(round(x, 10))).quantize(quantum(digits), rounding=ROUND_HALF_UP)
    return int(rounded) if digits == 0 else float(rounded)


def pct_range(ratios: list[float]) -> str:
    """[1.0, 1.194] → '0~19%' (기준 대비 증가율 범위)"""
    low, high = (round_half_up((x - 1) * 100) for x in (min(ratios), max(ratios)))
    return f"{low}~{high}%"


# kind: 팀자료 / 공개자료 / 가정 / 요청값.
# 팀자료의 file_date는 공유 폴더 파일 저장일(CODING_STYLE §9).
ASSUMPTIONS = {
    "moq_units": {
        "value": 1000,
        "unit": "개",
        "kind": "팀자료",
        "source": f"{VENDOR_FILE} — 소량 생산 업체 공개 조건",
        "evidence": (
            "세럼 소량 생산 업체 3곳의 공개 MOQ 1,000개: 업체 A '1,000부터, 리드타임 45일 이상', "
            "업체 B '신규 브랜드 1,000, 45일 런칭', 업체 C '1,000부터, 리드타임 6주부터'. "
            "소규모 창업자 대상 서비스라 소량 업체 조건을 기본으로 두고, "
            "일반 업체(업체 D: MOQ 5,000·8~12주)는 민감도 표에서 비교. "
            "업체명은 팀 자료 파일에만 있고 목업에는 쓰지 않음"
        ),
        "checked": "2026-12-17",
    },
    "production_days": {
        "value": 45,
        "unit": "일",
        "kind": "팀자료",
        "source": f"{VENDOR_FILE} — 소량 생산 업체 공개 조건",
        "evidence": (
            "위 업체들이 공개한 최소 기간 45일('이상'·'부터'). 실제는 더 길 수 있어 "
            "민감도 표에서 70일(업체 D '8~12주' 가운데)과 비교"
        ),
        "checked": "2026-12-17",
    },
    "ocean_days": {
        "value": 22,
        "unit": "일",
        "kind": "공개자료",
        "source": "Ship4wd, Shipping from Korea to the US (2026-05-21)",
        "url": "https://ship4wd.com/logistics-shipping/shipping-from-korea-to-us",
        "evidence": "한국→미국 서부 해상 소량 혼적(LCL) 평균 22일, 범위 18~25일(항구~항구)",
    },
    "customs_inbound_days": {
        "value": 7,
        "unit": "일",
        "kind": "가정",
        "url": "https://sell.amazon.com/blog/fba-shipment-tracking",
        "evidence": (
            "미국 통관·창고 입고. Amazon 공식 블로그(2025-01-07)는 입고 확인까지 '도착 후 "
            "며칠'이라고만 "
            "적고, FDA 수입 심사도 공식 평균이 없어 1주로 둠"
        ),
    },
    "demand_weekly_sd": {
        "value": TRENDS["weekly_noise_sd"],
        "unit": "비율(표준편차)",
        "kind": "팀자료",
        "source": f"{TEAM_DATA} trends/multiTimeline (2).csv — Google Trends 미국 'serum' 주간",
        "evidence": (
            f"{TRENDS['weekly_noise_rule']}. {TRENDS['weekly_noise_n']}주에서 "
            "계산(radar_calibration.json). "
            "여기에 판매 개수 자체의 흔들림(포아송, 주간 판매가 λ개면 표준편차 √λ)을 더해 주간 "
            "판매 오차로 씀"
        ),
        "period": TRENDS_PERIOD,
        "file_date": "2026-12-17",
        "attribution": TRENDS["attribution"],
    },
    "bfcm_daily_uplift": {
        "value": 0.82,
        "unit": "비율",
        "kind": "공개자료",
        "source": "YipitData, Amazon Black Friday/Cyber Monday (2024-12-18)",
        "url": "https://www.yipitdata.com/resources/amazon-blackfridaycybermonday-2024",
        "evidence": (
            "Amazon BFCM 기간 스킨케어 +82%(원문 앞 문장 맥락상 2023년으로 봄). 비교 기준은 같은 "
            "문단 향수 수치에 밝힌 "
            "'이벤트 기간 하루 평균 vs 직전 90일'과 같다고 봄. 대조: 팀 자료 Google Trends 미국 "
            "'serum'도 "
            f"2023~2025년 행사 주 검색이 그 앞 4주보다 {pct_range(BF_WEEK)} 높았음(검색은 "
            "판매보다 덜 오름)"
        ),
    },
    "bfcm_days": {
        "value": [d.isoformat() for d in BFCM_DAYS],
        "unit": "날짜",
        "kind": "공개자료",
        "source": "미국 블랙프라이데이: 추수감사절(11월 넷째 목요일) 다음 날",
        "url": "https://www.timeanddate.com/holidays/us/black-friday",
        "evidence": (
            f"블랙프라이데이(금)~사이버먼데이(월) {BFCM_DAY_COUNT}일. "
            f"{days_per_week_text(BFCM_DAYS)}이 들어감"
        ),
    },
    "post_promo_dip_share": {
        "value": 0,
        "unit": "행사 증가분 대비 비율",
        "kind": "가정",
        "evidence": (
            "행사 뒤 평소보다 더 빠지는 효과는 넣지 않음. 팀 자료 Google Trends 2023~2025년 행사 "
            "뒤 4주 "
            f"검색이 행사 전보다 {pct_range(POST_EVENT)} 높아 하락이 보이지 않음. 참고: "
            "McCann(1995)도 "
            "소비자 판매(POS)에는 하락이 없고 출하 자료에서만 보인다고 함. "
            "van Heerde 외(1999) 매장 자료의 4~25%는 기간 밖 자료라 민감도 표에서만 씀"
        ),
        "url": "https://people.duke.edu/~mccann/cpg/thedip.htm",
    },
    "post_promo_dip_weeks": {
        "value": 3,
        "unit": "주",
        "kind": "가정",
        "evidence": "민감도 표에서 행사 뒤 하락을 넣을 때 나누는 주 수. 시연 기간에 남은 "
        "주(6~8주차)에 맞춤",
    },
    "competitor_drop": {
        "value": -0.35,
        "unit": "비율(예측 대비)",
        "kind": "요청값",
        "evidence": (
            "요청값(후속 이상 감지·제품 개선 분석용). 경쟁 제품 출시 뒤 하락폭의 실증 수치는 "
            "찾지 못함. "
            f"참고: FastMoss {FASTMOSS['scope']} {FASTMOSS['products']}개 중 "
            f"{FASTMOSS['declined_share_pct']:.0f}%가 전월보다 판매 감소, "
            f"{FASTMOSS['at_or_below_drop_share_pct']:.0f}%가 {FASTMOSS['drop_level_pct']}% 이하 "
            "→ 드물지만 실제로 일어나는 폭(상위 상품만 있어 실제보다 적게 잡힘)"
        ),
        "source": (
            f"{TEAM_DATA} fastmoss_tiktok/fastmoss_2026-11_skincare_products.csv (가공 지표만 사용)"
        ),
        "file_date": "2026-12-16",
    },
    "competitor_launch_week": {
        "value": COMPETITOR_LAUNCH_WEEK,
        "unit": "주차",
        "kind": "가정",
        "evidence": (
            f"{COMPETITOR_LAUNCH_WEEK}주차 출시로 두어 {WEEKS}주 안에 출시 전·후가 모두 보이게 함"
            "(시연용 배치)"
        ),
    },
    "competitor_ramp_weeks": {
        "value": COMPETITOR_RAMP_WEEKS,
        "unit": "주",
        "kind": "가정",
        "evidence": (
            f"출시 주부터 {COMPETITOR_RAMP_WEEKS}주에 걸쳐 같은 폭씩 줄어 요청 폭에 이르도록 "
            "둠(첫 주에 바로 다 빠지지 않는다고 봄). "
            "주간 하락 모양의 실증 자료는 찾지 못해 민감도 표에서 출시 주 급락(1주)과 비교"
        ),
    },
    "rating_base": {
        "value": AMAZON["stars_median"],
        "unit": "5점 만점",
        "kind": "팀자료",
        "source": f"{TEAM_DATA} Amazon/amz_prices.csv — Kaggle asaniczka Amazon Products 2023 "
        "(ODC-By 1.0)",
        "evidence": (
            f"{AMAZON['filter']} {AMAZON['products']}개 상품의 평균 별점 중앙값 "
            f"{AMAZON['stars_median']}"
            f"(하위 10% {AMAZON['stars_p10']}, 상위 10% {AMAZON['stars_p90']}). "
            "참고: PowerReviews 2023 Amazon 뷰티·바디 평균 4.18"
        ),
        "observed_range": [AMAZON["stars_p10"], AMAZON["stars_p90"]],
        "file_date": "2026-12-16",
        "url": POWERREVIEWS_URL,
    },
    "reviews_per_year": {
        "value": 41,
        "unit": "개/년",
        "kind": "공개자료",
        "source": "PowerReviews, 2023 Ratings & Reviews Report: Amazon Edition (2023-10)",
        "url": POWERREVIEWS_URL,
        "evidence": (
            "Amazon.com 2022-09-01~2023-08-30(앞 4개월은 팀 기준 기간 밖, 기간 안 대체 자료 없음), "
            "뷰티·목욕·바디 상품당 리뷰 41개. "
            "주당 약 0.8개라 화면 평점(누적 평균)은 8주 동안 거의 움직이지 않음"
        ),
    },
    "initial_review_years": {
        "value": 1,
        "unit": "년",
        "kind": "가정",
        "evidence": "출시 1년 된 상품으로 둠 → 시작 리뷰 수 = 연간 리뷰 수",
    },
    "noise_autocorrelation": {
        "value": 0,
        "unit": "상관계수(지난주 오차와)",
        "kind": "가정",
        "evidence": (
            "주마다 판매 오차가 서로 독립이라고 둠. 상품 단위 주간 판매가 없어 주 사이 연결 "
            "정도를 잴 수 "
            "없음. 민감도 표에서 0.5(좋은 주·나쁜 주가 이어지는 경우)와 비교"
        ),
    },
    "unplanned_delay_weeks": {
        "value": 0,
        "unit": "주",
        "kind": "가정",
        "evidence": (
            "입고가 계획 납기대로 온다고 둠(안전재고는 판매 변동만 반영). 납기 변동폭 자료가 없어 "
            "민감도 표에서 생산이 공개 최소 45일이 아니라 일반 업체 70일만큼 걸리는 경우(25일)와 "
            "비교. "
            "목업은 주 단위라 25일을 3주·4주 두 경우로 나눠 보임"
        ),
    },
    "service_level_z": {
        "value": 1.65,
        "unit": "z",
        "kind": "가정",
        "evidence": (
            "안전재고 = z × 주간 판매 표준편차 × √(납기 주 수). "
            "품절 없이 넘길 확률 95%에 해당하는 교과서 기본값"
        ),
    },
    "initial_on_hand_weeks": {
        "value": 7,
        "unit": "주",
        "kind": "가정",
        "evidence": (
            "1주차 시작 재고 = 기본 판매 7주분. 직전 발주분(MOQ)이 3주차에 들어오도록 둬서 "
            "8주 안에 입고가 한 번 보이게 함(시연용 배치)"
        ),
    },
    "pending_order_arrival_week": {
        "value": 3,
        "unit": "주차",
        "kind": "가정",
        "evidence": "위와 같음",
    },
}

# 민감도 표 전용 값 — 설정값 하나만 바꿔 결과가 어떻게 달라지는지 본다.
DEMAND_MULTIPLIER = "demand_multiplier"  # 기본 주간 판매에 곱하는 배수(설정값 아님, 민감도 전용)
HALF, DOUBLE = 0.5, 2  # 민감도에서 판매량·흔들림·행사 증가를 줄이고 늘리는 배수
GENERAL_MAKER_CONDITION = {"moq_units": 5000, "production_days": 70}  # 팀 자료 일반 업체 D 조건
VAN_HEERDE_DIP_MAX = 0.25  # van Heerde 외(1999) 매장 자료 4~25%의 상한(기간 밖 참고 자료)
LINKED_NOISE = 0.5  # 주 사이 오차 연결: 근거 없음, 0(독립)~1(완전 연결)의 가운데
SUDDEN_RAMP_WEEKS = 1  # 출시 주에 바로 -35%
# 계획(소량 업체 최소 45일)보다 일반 업체 생산 기간(70일)만큼 늦어지는 경우. 목업은 주 단위라
# 지연 일수를 내림·올림한 두 주 수로 나눠, 결론이 주 단위 반올림에 달렸는지 함께 보인다.
LONG_PRODUCTION_DAYS = GENERAL_MAKER_CONDITION["production_days"]
LATE_PRODUCTION_DAYS = LONG_PRODUCTION_DAYS - ASSUMPTIONS["production_days"]["value"]
LATE_WEEKS = sorted(
    {LATE_PRODUCTION_DAYS // DAYS_PER_WEEK, math.ceil(LATE_PRODUCTION_DAYS / DAYS_PER_WEEK)}
)
GENERAL_MAKER_MOQ = GENERAL_MAKER_CONDITION["moq_units"]
SENSITIVITY = [
    {"name": "기본", "overrides": {}},
    {"name": "판매량 절반", "overrides": {DEMAND_MULTIPLIER: HALF}},
    {"name": "판매량 2배", "overrides": {DEMAND_MULTIPLIER: DOUBLE}},
    {
        "name": f"생산 {LONG_PRODUCTION_DAYS}일(일반 업체 납기)",
        "overrides": {"production_days": LONG_PRODUCTION_DAYS},
    },
    {
        "name": f"일반 업체 조건(MOQ {GENERAL_MAKER_MOQ:,}·생산 {LONG_PRODUCTION_DAYS}일)",
        "overrides": GENERAL_MAKER_CONDITION,
    },
    {
        "name": "수요 흔들림 성분 2배(전체 주간 오차는 약 1.5배)",
        "overrides": {"demand_weekly_sd": DOUBLE * ASSUMPTIONS["demand_weekly_sd"]["value"]},
    },
    {
        "name": "행사 증가 절반",
        "overrides": {"bfcm_daily_uplift": HALF * ASSUMPTIONS["bfcm_daily_uplift"]["value"]},
    },
    {"name": "행사 뒤 하락 25%", "overrides": {"post_promo_dip_share": VAN_HEERDE_DIP_MAX}},
    {
        "name": f"판매 오차 주 사이 연결({LINKED_NOISE})",
        "overrides": {"noise_autocorrelation": LINKED_NOISE},
    },
    {"name": "경쟁 제품 출시 주 급락", "overrides": {"competitor_ramp_weeks": SUDDEN_RAMP_WEEKS}},
    *(
        {
            "name": f"입고 {weeks}주 지연(생산 {LATE_PRODUCTION_DAYS}일 지연을 주 단위로)",
            "overrides": {"unplanned_delay_weeks": weeks},
            "all_seeds": True,
        }
        for weeks in LATE_WEEKS
    ),
]

PRODUCT = {
    "product_name": "시연용 세럼 A",
    "product_type": "세럼",
    "country_code": "US",
    "channel": "미국 온라인(아마존·TikTok Shop 등 가정)",
}
MANUFACTURER_NAME = "시연용 제조사 A"  # 조건은 ASSUMPTIONS의 제조사 공개 조건을 따른다

# 시나리오 효과 종류. 분기는 시나리오 ID가 아니라 효과 종류로 한다.
EFFECT_NONE = "none"
EFFECT_COMPETITOR = "competitor_launch"
EFFECT_PROMOTION = "promotion"

SCENARIOS = [
    {
        "scenario_id": "radar_normal",
        "scenario_name": "정상",
        "description": "행사에 참여하지 않고, 판매가 평소 흔들림 안에서 움직이는 기본 상황",
        "effect": EFFECT_NONE,
    },
    {
        "scenario_id": "radar_competitor_launch",
        "scenario_name": "경쟁 제품 출시",
        "description": (
            f"{ASSUMPTIONS['competitor_launch_week']['value']}주차에 경쟁 제품이 나온 뒤 "
            f"{ASSUMPTIONS['competitor_ramp_weeks']['value']}주에 걸쳐 판매가 줄어 "
            f"{WEEKS}주차에 예측 대비 {ASSUMPTIONS['competitor_drop']['value']:.0%}. "
            "예측은 이를 모르므로 재고가 쌓임"
        ),
        "effect": EFFECT_COMPETITOR,
        "event_label": "경쟁 제품 출시",
    },
    {
        "scenario_id": "radar_promo_season",
        "scenario_name": "행사 시즌",
        "description": (
            f"블랙프라이데이~사이버먼데이({week_range_text(BFCM_DAYS)}) 행사에 참여. "
            "예측에 행사 증가분을 넣었고, "
            "행사가 끝나면 판매가 평소 수준으로 돌아옴(행사 종료 영향)"
        ),
        "effect": EFFECT_PROMOTION,
        "event_label": "블랙프라이데이·사이버먼데이",
    },
]

FORMULAS = {
    "forecast": {
        "status": "제안",
        "text": (
            "주간 예측 = 기본 주간 판매 × 연말 흐름(검증에서 평평한 예측보다 나을 때만, 아니면 1) "
            "× 행사 배수(행사 시나리오만, (7 + 행사일 수 × 상승률) ÷ 7)"
        ),
    },
    "sales": {
        "status": "제안",
        "text": (
            "수요 = 예측 × 시나리오 효과 × (1 + z × √(주간 흔들림² + 1/λ)), λ = 예측 × 효과, "
            "z는 표준정규 난수. 판매 = min(수요, 그 주 쓸 수 있는 재고), 못 판 수요는 lost_sales. "
            "경쟁 제품 출시 상황의 마지막 주는 요청 폭이 그대로 보이게 z = 0"
        ),
    },
    "stock": {"status": "확정", "text": "주말 재고 = 지난주 재고 + 이번 주 입고 - 이번 주 판매"},
    "stock_days": {
        "status": "확정",
        "text": "재고 일수 = 남은 재고 ÷ 주간 예측 판매 × 7 (소수 첫째 자리 사사오입)",
    },
    "vs_forecast_pct": {
        "status": "제안",
        "text": "예측 대비 % = (실제 - 예측) ÷ 예측 × 100 (소수 첫째 자리 사사오입)",
    },
    "rating": {
        "status": "제안",
        "text": (
            "주간 평점 = 그 주 말 누적 평균 별점(상품 화면에 보이는 값). 새 리뷰도 같은 "
            "평균이라고 두어 "
            "변하지 않음. 리뷰 수 = 시작 리뷰 수 + 연간 리뷰 수 ÷ 52 × 주차(사사오입)"
        ),
    },
    "rating_change": {
        "status": "제안",
        "text": (
            "평점 지난달 대비 = 최근 4주 주간 평점 평균 - 그 전 4주 평균 "
            "(평균·차이 모두 소수 둘째 자리 사사오입)"
        ),
    },
    "reorder": {
        "status": "제안",
        "text": (
            "발주 기준(재주문점) = 기본 주간 판매 × 납기 주 수 + 안전재고. 주말에 "
            "(남은 재고 + 발주해 둔 물량)이 재주문점 이하가 되면 MOQ만큼 발주하고 납기 뒤 입고"
        ),
    },
    "radar": {
        "status": "제안",
        "text": "레이더 5개 지표(0~100, 정수 사사오입). 기준은 마지막 주(8주차)",
        "items": {
            "sales_achievement": "판매 달성: 8주차 판매 ÷ 예측 × 100, 100 초과는 100",
            "sales_trend": (
                "판매 추세: 50 + (최근 4주 판매 합 ÷ 그 전 4주 합 - 1) × 100, "
                "0~100으로 자름 (변화 없음 50)"
            ),
            "stock_health": (
                "재고 건전성: 보유 일수 D = (남은 재고 + 발주해 둔 물량) ÷ 주간 예측 × 7, 납기 "
                "L일 때 "
                "D<L이면 D÷L×100(품절 위험), L≤D≤2L이면 100, D>2L이면 100-(D-2L)÷L×50(과잉 재고), "
                "0 미만은 0"
            ),
            "customer_rating": "고객 평점: (최근 4주 평균 평점 - 1) ÷ 4 × 100",
            "forecast_reliability": "예측 신뢰도: 100 - 8주 MAPE(|실제-예측|÷예측 평균 × 100), 0 "
            "미만은 0",
        },
    },
}


# ── 계산 함수 (화면과 테스트가 같은 식을 쓰도록 한곳에 둔다) ──


def clamp(x: float, low: float = SCORE_MIN, high: float = SCORE_MAX) -> float:
    return max(low, min(high, x))


def stock_days(stock: int, forecast: int) -> float:
    """재고 일수 = 남은 재고 ÷ 주간 예측 판매 × 7"""
    if forecast <= 0:
        raise ValueError("주간 예측 판매가 0 이하라 재고 일수를 계산할 수 없음")
    return round_half_up(stock / forecast * DAYS_PER_WEEK, STOCK_DAYS_DIGITS)


def vs_forecast_pct(actual: int, forecast: int) -> float:
    """예측 대비 % = (실제 - 예측) ÷ 예측 × 100"""
    if forecast <= 0:
        raise ValueError("예측 판매가 0 이하라 예측 대비 %를 계산할 수 없음")
    return round_half_up((actual - forecast) / forecast * 100, PCT_DIGITS)


def mape_pct(actual: list[int], forecast: list[int]) -> float:
    """화면의 예측 신뢰도용 MAPE: 주마다 |실제 - 예측| ÷ 예측의 평균(%).
    예측으로 나눠 0 나눗셈을 막는다. 보정 파일의 holdout MAPE(실제로 나눔)와 정의가 다르다."""
    errors = [abs(a - f) / f for a, f in zip(actual, forecast, strict=True)]
    return sum(errors) / len(errors) * 100


def weekly_sales_sd(demand_sd: float, expected: float) -> float:
    """주간 판매 오차 비율 = √(수요 흔들림² + 개수 흔들림²), 개수 흔들림 = 1/√λ (포아송)"""
    if expected <= 0:
        raise ValueError("기대 판매가 0 이하라 개수 흔들림을 계산할 수 없음")
    return math.sqrt(demand_sd**2 + 1 / expected)


def rating_change(ratings: list[float]) -> tuple[float, float, float]:
    """최근 4주 평균 vs 그 전 4주 평균. (최근 평균, 그 전 평균, 차이)"""
    recent = round_half_up(sum(ratings[-RECENT_WEEKS:]) / RECENT_WEEKS, RATING_AVG_DIGITS)
    previous_weeks = ratings[-2 * RECENT_WEEKS : -RECENT_WEEKS]
    previous = round_half_up(sum(previous_weeks) / RECENT_WEEKS, RATING_AVG_DIGITS)
    return recent, previous, round_half_up(recent - previous, RATING_AVG_DIGITS)


def stock_health_score(days: float, lead_time_days: int) -> int:
    overstock_from = OVERSTOCK_LEAD_MULTIPLE * lead_time_days
    if days < lead_time_days:
        score = days / lead_time_days * SCORE_MAX
    elif days <= overstock_from:
        score = SCORE_MAX
    else:
        score = SCORE_MAX - (days - overstock_from) / lead_time_days * OVERSTOCK_PENALTY_PER_LEAD
    return round_half_up(clamp(score))


def radar_scores(
    sales: list[int],
    forecast: list[int],
    position_days: float,
    recent_rating: float,
    lead_time_days: int,
) -> dict[str, int]:
    recent_sales = sum(sales[-RECENT_WEEKS:])
    previous_sales = sum(sales[-2 * RECENT_WEEKS : -RECENT_WEEKS])
    if previous_sales <= 0:
        raise ValueError("그 전 4주 판매가 0이라 판매 추세를 계산할 수 없음")
    rating_span = RATING_MAX - RATING_MIN
    return {
        "sales_achievement": round_half_up(clamp(sales[-1] / forecast[-1] * SCORE_MAX)),
        "sales_trend": round_half_up(
            clamp(TREND_NEUTRAL_SCORE + (recent_sales / previous_sales - 1) * 100)
        ),
        "stock_health": stock_health_score(position_days, lead_time_days),
        "customer_rating": round_half_up(
            clamp((recent_rating - RATING_MIN) / rating_span * SCORE_MAX)
        ),
        "forecast_reliability": round_half_up(clamp(SCORE_MAX - mape_pct(sales, forecast))),
    }


# ── 설정값에서 끌어낸 공통 값 (한 번만 계산해 모든 시나리오에 넘긴다) ──


def settings(overrides: dict | None = None) -> dict:
    """설정값(ASSUMPTIONS의 value)에 민감도용 바꿀 값을 덮어쓴 묶음"""
    cfg = {key: item["value"] for key, item in ASSUMPTIONS.items()}
    cfg[DEMAND_MULTIPLIER] = 1
    cfg.update(overrides or {})
    check_settings(cfg)
    return cfg


# 설정값이 계산 가능한 범위인지: (키, 허용 조건, 설명)
def is_count(v) -> bool:
    """주차·주 수·개수처럼 정수여야 하는 값 (True/False는 제외)"""
    return isinstance(v, int) and not isinstance(v, bool)


# 설정값이 계산 가능한 범위인지: (키, 허용 조건, 설명).
# 주차·주 수는 정수여야 입고·효과 주가 어긋나지 않는다.
SETTING_RULES = [
    (DEMAND_MULTIPLIER, lambda v: v > 0, "0보다 커야 함"),
    ("moq_units", lambda v: is_count(v) and v > 0, "1 이상 정수"),
    ("production_days", lambda v: v > 0, "0보다 커야 함"),
    ("ocean_days", lambda v: v > 0, "0보다 커야 함"),
    ("customs_inbound_days", lambda v: v >= 0, "0 이상"),
    ("demand_weekly_sd", lambda v: v >= 0, "0 이상"),
    ("bfcm_daily_uplift", lambda v: v > -1, "-1보다 커야 함"),
    ("post_promo_dip_share", lambda v: 0 <= v <= 1, "0~1"),
    ("post_promo_dip_weeks", lambda v: is_count(v) and v >= 1, "1 이상 정수"),
    ("competitor_drop", lambda v: -1 < v <= 0, "-1보다 크고 0 이하"),
    ("competitor_launch_week", lambda v: is_count(v) and 1 <= v <= WEEKS, f"1~{WEEKS} 정수"),
    ("competitor_ramp_weeks", lambda v: is_count(v) and v >= 1, "1 이상 정수"),
    ("noise_autocorrelation", lambda v: 0 <= v < 1, "0 이상 1 미만"),
    ("unplanned_delay_weeks", lambda v: is_count(v) and v >= 0, "0 이상 정수"),
    ("rating_base", lambda v: RATING_MIN <= v <= RATING_MAX, f"{RATING_MIN}~{RATING_MAX}"),
    ("reviews_per_year", lambda v: v >= 0, "0 이상"),
    ("initial_review_years", lambda v: v >= 0, "0 이상"),
    ("service_level_z", lambda v: v >= 0, "0 이상"),
    ("initial_on_hand_weeks", lambda v: v >= 0, "0 이상"),
    ("pending_order_arrival_week", lambda v: is_count(v) and 1 <= v <= WEEKS, f"1~{WEEKS} 정수"),
]


def check_settings(cfg: dict) -> None:
    for key, ok, rule in SETTING_RULES:
        if not ok(cfg[key]):
            raise ValueError(f"설정값 {key}={cfg[key]}: {rule}")


def use_seasonal_shape() -> bool:
    """연말 흐름은 시간순 검증에서 평평한 예측보다 나을 때만 쓴다"""
    check = TRENDS["holdout_check"]
    return check["shape_mape_pct"] < check["flat_mape_pct"]


USE_SEASONAL_SHAPE = use_seasonal_shape()


@dataclass(frozen=True)
class Plan:
    cfg: dict
    lead_time_days: int
    lead_time_weeks: int  # 발주 뒤 입고까지 걸리는 주 수(올림)
    delay_weeks: int  # 계획에 없던 입고 지연(정수 주). 재주문점 계산에는 넣지 않는다
    base_demand: int
    reorder_point: int
    week_starts: list[date]
    seasonal_factors: list[float]
    promo_days: list[int]
    promo_factors: list[float]


def lead_time_days(cfg: dict) -> int:
    """재발주 납기 = 생산 + 해상 LCL + 통관·입고"""
    return cfg["production_days"] + cfg["ocean_days"] + cfg["customs_inbound_days"]


@cache
def base_weekly_demand() -> int:
    """기본 주간 판매 = (기본 설정의) MOQ 1회분을 납기 동안 파는 속도, 10개 단위 사사오입.
    소규모 브랜드 판매량 공개 자료가 없어(FastMoss는 상위 상품만 있음) 발주 단위와 맞는 속도를
    기준으로 둔다. 민감도 표에서 MOQ·납기를 바꿔도 판매량은 그대로 두어 바꾼 값 하나의 효과만
    보이게 한다."""
    cfg = settings()
    units_per_week = cfg["moq_units"] / (lead_time_days(cfg) / DAYS_PER_WEEK)
    return round_half_up(units_per_week / BASE_DEMAND_ROUND_UNIT) * BASE_DEMAND_ROUND_UNIT


def make_plan(cfg: dict) -> Plan:
    lead = lead_time_days(cfg)
    lead_weeks = lead / DAYS_PER_WEEK
    base = round_half_up(base_weekly_demand() * cfg[DEMAND_MULTIPLIER])
    if base <= 0:
        raise ValueError("주간 기본 판매가 0 이하라 계산할 수 없음")
    sd = weekly_sales_sd(cfg["demand_weekly_sd"], base)
    safety = cfg["service_level_z"] * sd * base * math.sqrt(lead_weeks)

    starts = [FIRST_WEEK_START + timedelta(weeks=i) for i in range(WEEKS)]
    event_days = [date.fromisoformat(d) for d in cfg["bfcm_days"]]
    week_span = timedelta(days=DAYS_PER_WEEK)
    promo_days = [sum(start <= d < start + week_span for d in event_days) for start in starts]
    # 행사일 하루 판매가 +82%일 때 그 주 판매 배수 = (평일 수 + 행사일 수 × 1.82) ÷ 7
    uplift = cfg["bfcm_daily_uplift"]
    promo_factors = [(DAYS_PER_WEEK + n * uplift) / DAYS_PER_WEEK for n in promo_days]
    if not any(promo_days):
        raise ValueError("행사일이 시연 기간 밖에 있음")
    seasonal = TRENDS["seasonal_shape"] if USE_SEASONAL_SHAPE else [1.0] * WEEKS
    return Plan(
        cfg=cfg,
        lead_time_days=lead,
        lead_time_weeks=math.ceil(lead_weeks),
        delay_weeks=cfg["unplanned_delay_weeks"],
        base_demand=base,
        reorder_point=round_half_up(base * lead_weeks + safety),
        week_starts=starts,
        seasonal_factors=list(seasonal),
        promo_days=promo_days,
        promo_factors=promo_factors,
    )


@cache
def draw_z(seed: int) -> tuple[float, ...]:
    """주마다 표준정규 난수 하나. 세 시나리오가 같은 난수를 써서 차이가 시나리오 효과만으로 나게
    한다."""
    rng = random.Random(seed)
    return tuple(rng.gauss(0, 1) for _ in range(WEEKS))


def linked_noise(z: Sequence[float], rho: float) -> list[float]:
    """주 사이 오차 연결: e_t = ρ·e_(t-1) + √(1-ρ²)·z_t (흔들림 크기는 그대로, ρ=0이면 z 그대로)"""
    out = []
    for i, zi in enumerate(z):
        out.append(zi if i == 0 else rho * out[-1] + math.sqrt(1 - rho**2) * zi)
    return out


# ── 시나리오 ──


def scenario_series(
    spec: dict, plan: Plan, z: Sequence[float]
) -> tuple[list[float], list[float], list[dict]]:
    """(예측, 수요 실수값, 행사 정보) — 시나리오 효과와 오차를 예측에 적용. z는 주 사이 연결을
    적용한 난수"""
    cfg = plan.cfg
    base = [plan.base_demand * f for f in plan.seasonal_factors]
    forecast = list(base)
    effect = [1.0] * WEEKS
    z = list(z)  # 경쟁 상황에서 마지막 주를 바꾸므로 복사
    events = []

    if spec["effect"] == EFFECT_COMPETITOR:
        launch = cfg["competitor_launch_week"]
        ramp_weeks = cfg["competitor_ramp_weeks"]
        for i in range(launch - 1, WEEKS):
            effect[i] = 1 + cfg["competitor_drop"] * min(1, (i - launch + 2) / ramp_weeks)
        z[-1] = 0.0  # 8주차는 요청값(-35%)이 그대로 보이게 오차를 빼 둔다
        events.append(
            {
                "event_type": EFFECT_COMPETITOR,
                "label": spec["event_label"],
                "start_week": launch,
                "end_week": launch,
            }
        )

    if spec["effect"] == EFFECT_PROMOTION:
        promo_weeks = [i for i, n in enumerate(plan.promo_days) if n > 0]
        forecast = [b * f for b, f in zip(base, plan.promo_factors, strict=True)]
        # 행사 뒤 하락(기본 0): 행사 증가분 합계의 일정 비율을 행사 뒤 몇 주에 나눠 뺀다(예측에는
        # 넣지 않음)
        increment = sum(base[i] * (plan.promo_factors[i] - 1) for i in promo_weeks)
        dip_weeks = cfg["post_promo_dip_weeks"]
        dip_per_week = increment * cfg["post_promo_dip_share"] / dip_weeks
        first_after = promo_weeks[-1] + 1
        for i in range(first_after, min(first_after + dip_weeks, WEEKS)):
            effect[i] = 1 - dip_per_week / base[i]
        events.append(
            {
                "event_type": EFFECT_PROMOTION,
                "label": spec["event_label"],
                "start_week": promo_weeks[0] + 1,
                "end_week": promo_weeks[-1] + 1,
                "dates": cfg["bfcm_days"],
            }
        )

    demand = []
    for f, e, zi in zip(forecast, effect, z, strict=True):
        expected = f * e
        sd = weekly_sales_sd(cfg["demand_weekly_sd"], expected)
        demand.append(max(0.0, expected * (1 + zi * sd)))
    return forecast, demand, events


def build_scenario(spec: dict, plan: Plan, z: Sequence[float]) -> dict:
    cfg = plan.cfg
    forecast_raw, demand_raw, events = scenario_series(spec, plan, z)
    forecast = [round_half_up(v) for v in forecast_raw]
    demand = [round_half_up(v) for v in demand_raw]
    rating = round_half_up(cfg["rating_base"], RATING_DIGITS)
    initial_reviews = round_half_up(cfg["reviews_per_year"] * cfg["initial_review_years"])
    reviews_per_week = cfg["reviews_per_year"] / WEEKS_PER_YEAR
    moq = cfg["moq_units"]

    stock = plan.base_demand * cfg["initial_on_hand_weeks"]
    initial_stock = stock
    # 입고 예정: {입고 주차: 수량}. 1주차 전에 발주해 둔 1건이 정해진 주차에 들어온다.
    arrivals = {cfg["pending_order_arrival_week"] + plan.delay_weeks: moq}
    weeks, sales, ratings = [], [], []
    for i, week_start in enumerate(plan.week_starts):
        week_no = i + 1
        inbound = arrivals.pop(week_no, 0)
        available = stock + inbound
        sold = min(demand[i], available)
        stock = available - sold
        ordered = 0
        # 같은 주차에 이미 입고 예정이 있으면 수량을 더한다(판매량 2배 민감도처럼 연달아 발주할 때)
        on_order = sum(arrivals.values())
        if stock + on_order <= plan.reorder_point:
            ordered = moq
            on_order += moq
            due = week_no + plan.lead_time_weeks + plan.delay_weeks
            arrivals[due] = arrivals.get(due, 0) + moq
        sales.append(sold)
        ratings.append(rating)
        weeks.append(
            {
                "week": week_no,
                "week_start": week_start.isoformat(),
                "sales": sold,
                "forecast_sales": forecast[i],
                "lost_sales": demand[i] - sold,
                "inbound": inbound,
                "ordered": ordered,
                "stock": stock,
                "on_order": on_order,
                "stock_days": stock_days(stock, forecast[i]),
                "vs_forecast_pct": vs_forecast_pct(sold, forecast[i]),
                "rating": rating,
                "review_count": initial_reviews + round_half_up(reviews_per_week * week_no),
                "is_mock": True,
            }
        )

    last = weeks[-1]
    recent, previous, change = rating_change(ratings)
    position = last["stock"] + last["on_order"]
    position_days = stock_days(position, last["forecast_sales"])
    return {
        "scenario_id": spec["scenario_id"],
        "scenario_name": spec["scenario_name"],
        "description": spec["description"],
        "is_mock": True,
        "events": events,
        "initial_stock": initial_stock,
        "initial_review_count": initial_reviews,
        "weeks": weeks,
        "summary": {
            "week": last["week"],
            "sales": last["sales"],
            "forecast_sales": last["forecast_sales"],
            "vs_forecast_pct": last["vs_forecast_pct"],
            "stock": last["stock"],
            "on_order": last["on_order"],
            "stock_days": last["stock_days"],
            "position_days": position_days,
            "lead_time_days": plan.lead_time_days,
            "reorder_point": plan.reorder_point,
            "reorder_needed": position <= plan.reorder_point,
            "stockout_weeks": sum(w["lost_sales"] > 0 for w in weeks),
            "mape_pct": round_half_up(mape_pct(sales, forecast), PCT_DIGITS),
            "sales_vs_forecast_8w_pct": vs_forecast_pct(sum(sales), sum(forecast)),
            "rating_recent_avg": recent,
            "rating_previous_avg": previous,
            "rating_change": change,
            "radar": radar_scores(sales, forecast, position_days, recent, plan.lead_time_days),
        },
    }


def build_all(plan: Plan, z: Sequence[float]) -> list[dict]:
    """세 상황을 같은 난수로 만든다. 주 사이 오차 연결은 여기서 한 번만 계산한다."""
    linked = linked_noise(z, plan.cfg["noise_autocorrelation"])
    return [build_scenario(spec, plan, linked) for spec in SCENARIOS]


# ── 여러 번 돌리기 · 민감도 ──

MC_METRICS = (
    "vs_forecast_pct",
    "mape_pct",
    "sales_vs_forecast_8w_pct",
    "stock_days",
    "position_days",
    "stockout_weeks",
)


def rank_share(sorted_values: list[float], v: float) -> float:
    """정렬된 목록에서 v 이하인 값의 비율 (0~1). 이분 탐색이라 1,000개를 매번 훑지 않는다."""
    return bisect_right(sorted_values, v) / len(sorted_values)


def below_share(sorted_values: list[float], v: float) -> float:
    """정렬된 목록에서 v보다 작은 값의 비율 (0~1)"""
    return bisect_left(sorted_values, v) / len(sorted_values)


def stockout_shares(runs: Iterable[list[dict]]) -> list[float]:
    """상황마다 품절이 한 주라도 난 회차 비율(%). runs는 시드마다 build_all 결과"""
    counts = [0] * len(SCENARIOS)
    for run in runs:
        for idx, scenario in enumerate(run):
            counts[idx] += scenario["summary"]["stockout_weeks"] > 0
    return [round_half_up(c / N_RUNS * 100, PCT_DIGITS) for c in counts]


NORMAL_INDEX = next(i for i, spec in enumerate(SCENARIOS) if spec["effect"] == EFFECT_NONE)
PROMO_INDEX = next(i for i, spec in enumerate(SCENARIOS) if spec["effect"] == EFFECT_PROMOTION)
REQUESTED_CONDITION = (
    "행사 시즌에서 행사가 끝난 다음 주 판매가 행사 첫 주 판매보다 적음(행사 후 감소가 보임)"
)


def shows_post_event_drop(promo: dict) -> bool:
    (event,) = promo["events"]
    sales = {w["week"]: w["sales"] for w in promo["weeks"]}
    return sales[event["end_week"] + 1] < sales[event["start_week"]]


DISPLAY_METRICS = ("vs_forecast_pct", "radar.sales_trend", "radar.sales_achievement")


def summary_value(summary: dict, key: str) -> float:
    """'radar.x'는 summary['radar']['x']"""
    if key.startswith("radar."):
        return summary["radar"][key.removeprefix("radar.")]
    return summary[key]


def display_ranks(runs: dict, chosen: int) -> dict:
    """선택에 쓰지 않은 화면 값의 분포 위치: [작은 값 비율, 같거나 작은 값 비율] (%)"""
    out = {}
    for idx, spec in enumerate(SCENARIOS):
        ranks = {}
        for key in DISPLAY_METRICS:
            values = sorted(summary_value(run[idx]["summary"], key) for run in runs.values())
            v = summary_value(runs[chosen][idx]["summary"], key)
            ranks[key] = [
                round_half_up(below_share(values, v) * 100, PCT_DIGITS),
                round_half_up(rank_share(values, v) * 100, PCT_DIGITS),
            ]
        out[spec["scenario_id"]] = ranks
    return out


def monte_carlo(plan: Plan) -> tuple[int, list[dict], dict]:
    """N_RUNS개 시드로 돌려 (대표 시드, 그 시드의 결과, 결과 분포)를 낸다.
    대표 시드 결과를 함께 돌려줘 같은 계산을 다시 하지 않는다."""
    runs = {seed: build_all(plan, draw_z(seed)) for seed in SEEDS}
    candidates = [seed for seed in SEEDS if shows_post_event_drop(runs[seed][PROMO_INDEX])]
    # (상황, 지표)마다 1,000회 값을 정렬해 둔다(순위를 이분 탐색으로 구함)
    pools = {
        (idx, key): sorted(run[idx]["summary"][key] for run in runs.values())
        for idx in range(len(SCENARIOS))
        for key in SEED_METRICS
    }
    # 시드마다 '중앙에서 가장 멀리 떨어진 지표의 거리'를 한 번만 계산
    worst_distance = {
        seed: max(
            abs(rank_share(pool, run[idx]["summary"][key]) - MEDIAN_RANK)
            for (idx, key), pool in pools.items()
        )
        for seed, run in runs.items()
    }
    chosen = min(candidates, key=lambda s: (worst_distance[s], s))
    # 공개용: 요청 조건 없이 같은 규칙만 적용했을 때 뽑히는 시드
    unfiltered = min(SEEDS, key=lambda s: (worst_distance[s], s))
    chosen_ranks = {SCENARIOS[idx]["scenario_id"]: {} for idx in range(len(SCENARIOS))}
    for (idx, key), pool in pools.items():
        rank = rank_share(pool, runs[chosen][idx]["summary"][key]) * 100
        chosen_ranks[SCENARIOS[idx]["scenario_id"]][key] = round_half_up(rank, PCT_DIGITS)

    distribution = {}
    shares = stockout_shares(runs.values())
    for idx, spec in enumerate(SCENARIOS):
        summaries = [run[idx]["summary"] for run in runs.values()]
        values = {key: [s[key] for s in summaries] for key in MC_METRICS}
        values.update(
            {f"radar.{k}": [s["radar"][k] for s in summaries] for k in summaries[0]["radar"]}
        )
        distribution[spec["scenario_id"]] = {
            key: {
                f"p{p}": round_half_up(quantile(v, p / 100), PCT_DIGITS)
                for p in SUMMARY_PERCENTILES
            }
            for key, v in values.items()
        }
        distribution[spec["scenario_id"]]["stockout_run_share_pct"] = shares[idx]
    return (
        chosen,
        runs[chosen],
        {
            "runs": N_RUNS,
            "seeds": f"{BASE_SEED}~{BASE_SEED + N_RUNS - 1}",
            "chosen_seed": chosen,
            "chosen_rule": (
                f"세 상황의 {', '.join(SEED_METRICS)} 순위(1,000회 중 위치)가 중앙에서 가장 멀리 "
                "떨어진 지표의 거리가 가장 작은 시드, 같으면 작은 시드"
            ),
            "chosen_ranks_pct": chosen_ranks,
            "chosen_worst_distance": round_half_up(worst_distance[chosen], FACTOR_DIGITS),
            "unfiltered_best_seed": unfiltered,
            "unfiltered_best_worst_distance": round_half_up(
                worst_distance[unfiltered], FACTOR_DIGITS
            ),
            "display_ranks_pct": display_ranks(runs, chosen),
            "rule_note": (
                "규칙은 이전 시드(MAPE만 중앙값)가 판매 쏠림 극단값임을 검토에서 본 뒤 정했다. "
                "요청 조건이 없으면 unfiltered_best_seed가 뽑히며, 그 시드는 행사 뒤 감소가 보이지 "
                "않아 후보에서 빠졌다. 선택에 쓰지 않은 화면 값은 가운데가 아닐 수 있다"
                "(display_ranks_pct: 그 값보다 작은 회차 ~ 같거나 작은 회차 비율)"
            ),
            "requested_condition": REQUESTED_CONDITION,
            "requested_condition_share_pct": round_half_up(
                len(candidates) / N_RUNS * 100, PCT_DIGITS
            ),
            "distribution": distribution,
        },
    )


def stockout_run_share(plan: Plan) -> list[float]:
    """상황마다 N_RUNS개 시드 중 품절이 한 주라도 난 회차 비율(%). 시드 하나로 품절 여부를
    말하지 않기 위해 쓴다."""
    return stockout_shares(build_all(plan, draw_z(seed)) for seed in SEEDS)


def sensitivity(z: Sequence[float], base_plan: Plan, base_scenarios: list[dict]) -> list[dict]:
    """설정값 하나씩 바꿔 대표 시드로 다시 계산한 8주차 결과. 바꾼 값이 없으면 기본 결과를
    그대로 쓴다."""
    rows = []
    for variant in SENSITIVITY:
        if variant["overrides"]:
            plan = make_plan(settings(variant["overrides"]))
            scenarios = build_all(plan, z)
        else:
            plan, scenarios = base_plan, base_scenarios
        stockout_share = stockout_run_share(plan) if variant.get("all_seeds") else None
        results = {}
        for idx, scenario in enumerate(scenarios):
            s = scenario["summary"]
            order_weeks = [w["week"] for w in scenario["weeks"] if w["ordered"]]
            results[scenario["scenario_id"]] = {
                "vs_forecast_pct": s["vs_forecast_pct"],
                "stock_days": s["stock_days"],
                "position_days": s["position_days"],
                "stock_health": s["radar"]["stock_health"],
                "stockout_weeks": s["stockout_weeks"],
                "lost_sales": sum(w["lost_sales"] for w in scenario["weeks"]),
                "order_weeks": order_weeks,
                "mape_pct": s["mape_pct"],
                "sales_trend": s["radar"]["sales_trend"],
            }
            if stockout_share is not None:
                results[scenario["scenario_id"]]["stockout_run_share_pct"] = stockout_share[idx]
        rows.append(
            {
                "name": variant["name"],
                "overrides": variant["overrides"],
                "base_weekly_demand": plan.base_demand,
                "lead_time_days": plan.lead_time_days,
                "reorder_point": plan.reorder_point,
                "results": results,
            }
        )
    return rows


def validation(plan: Plan) -> dict:
    check = TRENDS["holdout_check"]
    return {
        "seasonal_holdout": {
            **check,
            "decision": "연말 흐름 사용" if USE_SEASONAL_SHAPE else "평평한 예측 사용",
            "caution": (
                "'평평한 예측보다 나을 때만 연말 흐름을 쓴다'는 규칙은 이 결과를 본 뒤 정했다. "
                "선택에 쓴 비교라 독립 검증이 아니다"
            ),
        },
        "promo_cross_check": {
            "trends_bf_week_vs_pre": BF_WEEK,
            "mock_peak_week_factor": round_half_up(max(plan.promo_factors), FACTOR_DIGITS),
            "reading": (
                f"검색 증가({pct_range(BF_WEEK)})보다 판매 배수가 큼. "
                "할인 행사는 검색보다 구매 전환을 더 올린다고 봄"
            ),
        },
        "post_event_cross_check": {
            "trends_post_weeks_vs_pre": POST_EVENT,
            "reading": "행사 뒤 4주 검색이 행사 전 이상 → 행사 뒤 추가 하락을 기본값에 넣지 않음",
        },
        "noise": {
            "demand_weekly_sd": plan.cfg["demand_weekly_sd"],
            "weekly_sales_sd_at_base": round_half_up(
                weekly_sales_sd(plan.cfg["demand_weekly_sd"], plan.base_demand), FACTOR_DIGITS
            ),
        },
        "not_validated": [
            "상품 단위 주간 판매 실측 비교: 2023~2026년 공개·팀 자료에 없음",
            "소규모 브랜드 판매량 수준: 공개 자료 없음(민감도 표로 대신 보임)",
            "경쟁 제품 출시 뒤 주간 하락 모양: 실증 자료 없음",
            "구매 대비 리뷰 작성 비율: 출처 확인한 수치 없음",
        ],
    }


def build() -> dict:
    plan = make_plan(settings())
    seed, scenarios, mc = monte_carlo(plan)
    return {
        "dataset": "pitch_radar_mock",
        "is_mock": True,
        "notice": (
            "시연용 목업 데이터입니다. 실제 판매·재고·평점이 아니며, "
            "설정값은 assumptions의 자료·가정에서 계산했습니다."
        ),
        "requirements": ["UI-38", "UI-39", "UI-40", "UI-43", "TL-10"],
        "units": {
            "sales": "개/주",
            "forecast_sales": "개/주",
            "lost_sales": "개/주(재고가 없어 못 판 수요)",
            "stock": "개(주말 기준)",
            "on_order": "개(발주했으나 아직 입고 전)",
            "stock_days": "일",
            "rating": "5점 만점, 그 주 말 누적 평균(상품 화면 표시 값)",
            "review_count": "개(누적)",
        },
        "product": PRODUCT,
        "reorder": {
            "manufacturer_name": MANUFACTURER_NAME,
            "moq_units": plan.cfg["moq_units"],
            "lead_time_days": plan.lead_time_days,
            "lead_time_breakdown": {
                "production_days": plan.cfg["production_days"],
                "ocean_days": plan.cfg["ocean_days"],
                "customs_inbound_days": plan.cfg["customs_inbound_days"],
            },
            "is_mock": True,
        },
        "derived": {
            "base_weekly_demand": plan.base_demand,
            "base_weekly_demand_text": "기본 설정의 MOQ ÷ (납기 일수 ÷ 7), 10개 단위 사사오입",
            "seasonal_factors": [round_half_up(f, FACTOR_DIGITS) for f in plan.seasonal_factors],
            "promo_week_factors": [round_half_up(f, FACTOR_DIGITS) for f in plan.promo_factors],
            "random_seed": seed,
        },
        "assumptions": ASSUMPTIONS,
        "formulas": FORMULAS,
        "validation": validation(plan),
        "monte_carlo": mc,
        "sensitivity": sensitivity(draw_z(seed), plan, scenarios),
        "scenarios": scenarios,
    }


if __name__ == "__main__":
    OUT_PATH.parent.mkdir(parents=True, exist_ok=True)
    OUT_PATH.write_text(to_json(build()), encoding="utf-8", newline="\n")
    print(f"저장: {OUT_PATH}")
