# 피치 레이더 시연용 목업 생성 (UI-38~40, UI-43, TL-10) — 관련 이슈: #25, 담당: 강민지
# 판매·재고·평점은 실데이터가 아니라 중간발표 시연용 목업이다. 모든 값에 is_mock=True를 붙인다.
#
# 숫자를 손으로 정하지 않는다. 아래 ASSUMPTIONS의 설정값(팀 수집 자료·공개 자료·가정·요청값)만으로
# 주간 예측 → 실제 판매 → 재고·발주 → 화면 계산 값을 차례로 만든다. 설정값마다 출처·원래 숫자·
# 계산 방법을 JSON의 assumptions에 함께 넣어, 발표 때 "이 숫자는 이 자료에서 나왔다"고 설명할 수 있게 한다.
# 근거를 찾지 못한 값은 kind='가정'으로 표시하고 이유를 적는다.
# 식 중 '제안' 표시가 붙은 것(예측 대비 %, 평점 변화, 레이더 5개 지표)은 팀 확정 전이다(D-15).
#
# 실행: python -X utf8 build_radar_mock.py  → ../../fixtures/radar/pitch_radar_mock.json
import json
import math
import os
import random
from datetime import date, timedelta
from decimal import ROUND_HALF_UP, Decimal

OUT_PATH = os.path.join(
    os.path.dirname(os.path.abspath(__file__)),
    "..",
    "..",
    "fixtures",
    "radar",
    "pitch_radar_mock.json",
)

# 시연 기간: 2026-11-02(월)부터 8주. 미국 블랙프라이데이 2026-11-27(4주차)·사이버먼데이 11-30(5주차).
FIRST_WEEK_START = date(2026, 11, 2)
WEEKS = 8
RECENT_WEEKS = 4  # 평점 '지난달 대비'와 판매 추세에서 비교하는 묶음 길이
BASE_SEED = (
    20261102  # 주간 오차를 고정 시드로 만들어 다시 실행해도 같은 값이 나오게 한다
)
# 시드 고르는 규칙: BASE_SEED부터 1씩 올려 8주 판매 오차가 모두 ±2표준편차 안인 첫 시드를 쓴다.
# '정상' 상황에 드문 큰 오차(2표준편차 밖, 약 5% 확률)가 섞여 시연 의미가 흐려지지 않게 하되, 보기 좋은 시드를 손으로 고르지 않는다.
MAX_NOISE_SD = 2

TEAM_DATA = "팀 수집 자료(저장소 밖 공유 폴더 '데이터 수집/원본데이터')"

# kind: 팀자료 / 공개자료 / 가정 / 요청값
ASSUMPTIONS = {
    "moq_units": {
        "value": 5000,
        "unit": "개",
        "kind": "팀자료",
        "source": f"{TEAM_DATA} 제조사/vendors.csv — 이든팜 공개 조건",
        "evidence": "이든팜 MOQ 5,000개(일반 제품 기준). 발주~납품 기간까지 공개한 곳이 이든팜뿐이라 같은 업체 조건으로 맞춤",
        "checked": "2026-12-14",
    },
    "production_days": {
        "value": 70,
        "unit": "일",
        "kind": "팀자료",
        "source": f"{TEAM_DATA} 제조사/vendors.csv — 이든팜 공개 조건",
        "evidence": "'발주 후 납품 8~12주' → 가운데 10주",
        "checked": "2026-12-14",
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
        "evidence": "미국 통관·FDA 수입 심사·창고 입고. FDA는 법정 심사 기한이 없고(수 분~수 일) 공식 평균 수치를 찾지 못해 1주로 둠",
    },
    "trends_weekly_index": {
        "value": [27, 26, 25, 30, 27, 25, 24, 26],
        "unit": "검색 관심도 지수(0~100)",
        "kind": "팀자료",
        "source": f"{TEAM_DATA} trends/multiTimeline (2).csv — Google Trends 미국 'serum' 주간",
        "evidence": "작년 같은 8주(2025-11-02~12-21 시작 주) 값. 주간 예측의 계절 흐름으로만 쓰고 판매량 자체로 쓰지 않음",
        "attribution": "Source: Google Trends",
    },
    "forecast_error_sd": {
        "value": 0.10,
        "unit": "비율(표준편차)",
        "kind": "가정",
        "evidence": (
            "상품 단위 주간 % 오차의 공식 기준치를 찾지 못함. 참고: M5 대회(Walmart) 상품×매장 단위에서 1위 모델도 "
            "단순 기준 모델보다 크게 낫지 않음(WRMSSE 약 0.88~0.91 vs ES_bu 0.917). 매장별이 아닌 채널 전체 판매라 "
            "변동이 더 작다고 보고 10%로 둠"
        ),
        "url": "https://statmodeling.stat.columbia.edu/wp-content/uploads/2021/10/M5_accuracy_competition.pdf",
    },
    "bfcm_daily_uplift": {
        "value": 0.82,
        "unit": "비율",
        "kind": "공개자료",
        "source": "YipitData, Amazon Black Friday/Cyber Monday (2024-12-18)",
        "url": "https://www.yipitdata.com/resources/amazon-blackfridaycybermonday-2024",
        "evidence": (
            "Amazon 2023 BFCM 기간 스킨케어 +82%. 페이지가 쓴 비교 기준은 '이벤트 기간 하루 평균 vs 직전 90일'"
            "(82% 문장 바로 옆에 기준이 명시되진 않음). 전년 대비 수치로 인용하지 않음"
        ),
    },
    "bfcm_days": {
        "value": ["2026-11-27", "2026-11-28", "2026-11-29", "2026-11-30"],
        "unit": "날짜",
        "kind": "공개자료",
        "evidence": "블랙프라이데이(금)~사이버먼데이(월) 4일. 4주차에 3일, 5주차에 1일이 들어감",
    },
    "post_promo_dip_share": {
        "value": 0.25,
        "unit": "행사 증가분 대비 비율",
        "kind": "공개자료",
        "source": "van Heerde, Leeflang & Wittink (1999), Research Report 99B36, Univ. of Groningen (JMR 2000)",
        "url": "https://ideas.repec.org/p/gro/rugsom/99b36.html",
        "evidence": "행사 뒤 하락 = 행사 판매 증가분의 4~25%(참치·화장지 매장 POS). 시연에서 보이도록 상한 25%를 씀",
    },
    "post_promo_dip_weeks": {
        "value": 3,
        "unit": "주",
        "kind": "공개자료",
        "source": "McCann, The Dip (Duke Univ. 강의자료, 1995)",
        "url": "https://people.duke.edu/~mccann/cpg/thedip.htm",
        "evidence": "2주 행사 뒤 3주간 하락(출하 데이터). 이커머스 수치는 찾지 못함",
    },
    "competitor_drop": {
        "value": -0.35,
        "unit": "비율(예측 대비)",
        "kind": "요청값",
        "evidence": (
            "요청값(후속 이상 감지·제품 개선 분석용). 경쟁 제품 출시 뒤 하락폭의 실증 수치는 찾지 못함. "
            "참고: FastMoss 2026-11 14개국 스킨케어 상위 700개 상품 중 177개(25%)가 전월보다 판매 감소, "
            "35개(5%)가 -35% 이하 → 드물지만 실제로 일어나는 폭"
        ),
        "source": f"{TEAM_DATA} fastmoss_tiktok/fastmoss_2026-11_skincare_products.csv (가공 지표만 사용)",
    },
    "competitor_launch_week": {
        "value": 6,
        "unit": "주차",
        "kind": "가정",
        "evidence": "출시 주부터 3주에 걸쳐 -35%에 이르도록 둠(첫 주에 바로 다 빠지지 않는다고 봄)",
    },
    "rating_base": {
        "value": 4.4,
        "unit": "5점 만점",
        "kind": "팀자료",
        "source": f"{TEAM_DATA} Amazon/amz_prices.csv — Kaggle asaniczka Amazon Products 2023 (ODC-By 1.0)",
        "evidence": "미국 세럼 중 리뷰 50개 이상 65개 상품의 평균 별점 중앙값 4.4(하위 10% 4.1, 상위 10% 4.6). 참고: PowerReviews 2023 Amazon 뷰티·바디 평균 4.18",
        "url": "https://www.powerreviews.com/wp-content/uploads/2023/10/2023-Ratings-Reviews-Report_-Amazon-Edition-1.pdf",
    },
    "rating_weekly_sd": {
        "value": 0.08,
        "unit": "점(표준편차)",
        "kind": "가정",
        "evidence": "주간 새 리뷰 평균 평점의 변동폭 근거를 찾지 못함. 위 상품 분포(4.1~4.6) 안에서 움직이도록 작게 둠",
    },
    "service_level_z": {
        "value": 1.65,
        "unit": "z",
        "kind": "가정",
        "evidence": "안전재고 = z × 주간 판매 표준편차 × √(납기 주 수). 품절 없이 넘길 확률 95%에 해당하는 교과서 기본값",
    },
    "initial_on_hand_weeks": {
        "value": 7,
        "unit": "주",
        "kind": "가정",
        "evidence": "1주차 시작 재고 = 기본 판매 7주분. 직전 발주분(5,000개)이 3주차에 들어오도록 둬서 8주 안에 입고가 한 번 보이게 함",
    },
    "pending_order_arrival_week": {
        "value": 3,
        "unit": "주차",
        "kind": "가정",
        "evidence": "위와 같음",
    },
}

PRODUCT = {
    "product_name": "시연용 세럼 A",
    "product_type": "세럼",
    "country_code": "US",
    "channel": "미국 온라인(아마존·TikTok Shop 등 가정)",
}

SCENARIO_INFO = {
    "radar_normal": (
        "정상",
        "행사에 참여하지 않고, 판매가 예측 오차(±10%) 안에서 움직이는 기본 상황",
    ),
    "radar_competitor_launch": (
        "경쟁 제품 출시",
        "6주차에 경쟁 제품이 나온 뒤 3주에 걸쳐 판매가 줄어 8주차에 예측 대비 -35%. 예측은 이를 모르므로 재고가 쌓임",
    ),
    "radar_promo_season": (
        "행사 시즌",
        "블랙프라이데이~사이버먼데이(4~5주차) 행사에 참여. 예측에 행사 증가분을 넣었고, 행사 뒤엔 평소 수준으로 돌아오며 약간 더 빠짐(행사 종료 영향)",
    ),
}

FORMULAS = {
    "stock": {
        "status": "확정",
        "text": "주말 재고 = 지난주 재고 + 이번 주 입고 - 이번 주 판매",
    },
    "stock_days": {
        "status": "확정",
        "text": "재고 일수 = 남은 재고 ÷ 주간 예측 판매 × 7 (소수 첫째 자리 사사오입)",
    },
    "vs_forecast_pct": {
        "status": "제안",
        "text": "예측 대비 % = (실제 - 예측) ÷ 예측 × 100 (소수 첫째 자리 사사오입)",
    },
    "rating_change": {
        "status": "제안",
        "text": "평점 지난달 대비 = 최근 4주 주간 평점 평균 - 그 전 4주 평균 (평균·차이 모두 소수 둘째 자리 사사오입)",
    },
    "reorder": {
        "status": "제안",
        "text": (
            "발주 기준(재주문점) = 기본 주간 판매 × 납기 주 수 + 안전재고. 주말에 (남은 재고 + 발주해 둔 물량)이 "
            "재주문점 이하가 되면 MOQ만큼 발주하고 납기 뒤 입고"
        ),
    },
    "radar": {
        "status": "제안",
        "text": "레이더 5개 지표(0~100, 정수 사사오입). 기준은 마지막 주(8주차)",
        "items": {
            "sales_achievement": "판매 달성: 8주차 판매 ÷ 예측 × 100, 100 초과는 100",
            "sales_trend": "판매 추세: 50 + (최근 4주 판매 합 ÷ 그 전 4주 합 - 1) × 100, 0~100으로 자름 (변화 없음 50)",
            "stock_health": (
                "재고 건전성: 보유 일수 D = (남은 재고 + 발주해 둔 물량) ÷ 주간 예측 × 7, 납기 L일 때 "
                "D<L이면 D÷L×100(품절 위험), L≤D≤2L이면 100, D>2L이면 100-(D-2L)÷L×50(과잉 재고), 0 미만은 0"
            ),
            "customer_rating": "고객 평점: (최근 4주 평균 평점 - 1) ÷ 4 × 100",
            "forecast_reliability": "예측 신뢰도: 100 - 8주 MAPE(|실제-예측|÷예측 평균 × 100), 0 미만은 0",
        },
    },
}


def a(key):
    return ASSUMPTIONS[key]["value"]


def clamp(value, low=0.0, high=100.0):
    return max(low, min(high, value))


def round_half_up(value, digits=0):
    """사사오입. 파이썬 round()는 4.275 같은 값을 계산 순서에 따라 4.27/4.28로 다르게 내므로
    소수 10자리에서 한 번 정리한 뒤 십진수로 반올림한다 (화면 JS 계산과 같은 결과를 내기 위해)."""
    quant = Decimal(1).scaleb(-digits)
    rounded = Decimal(repr(round(value, 10))).quantize(quant, rounding=ROUND_HALF_UP)
    return int(rounded) if digits == 0 else float(rounded)


def stock_days(stock, forecast):
    """재고 일수 = 남은 재고 ÷ 주간 예측 판매 × 7"""
    if forecast <= 0:
        raise ValueError("주간 예측 판매가 0 이하라 재고 일수를 계산할 수 없음")
    return round_half_up(stock / forecast * 7, 1)


def vs_forecast_pct(actual, forecast):
    """예측 대비 % = (실제 - 예측) ÷ 예측 × 100"""
    if forecast <= 0:
        raise ValueError("예측 판매가 0 이하라 예측 대비 %를 계산할 수 없음")
    return round_half_up((actual - forecast) / forecast * 100, 1)


def rating_change(ratings):
    """최근 4주 평균 vs 그 전 4주 평균. (최근 평균, 그 전 평균, 차이)"""
    recent = round_half_up(sum(ratings[-RECENT_WEEKS:]) / RECENT_WEEKS, 2)
    previous = round_half_up(
        sum(ratings[-2 * RECENT_WEEKS : -RECENT_WEEKS]) / RECENT_WEEKS, 2
    )
    return recent, previous, round_half_up(recent - previous, 2)


def stock_health_score(days, lead_time_days):
    if days < lead_time_days:
        score = days / lead_time_days * 100
    elif days <= 2 * lead_time_days:
        score = 100.0
    else:
        score = 100 - (days - 2 * lead_time_days) / lead_time_days * 50
    return round_half_up(clamp(score))


def radar_scores(sales, forecast, position_days, recent_rating, lead_time_days):
    recent_sales = sum(sales[-RECENT_WEEKS:])
    previous_sales = sum(sales[-2 * RECENT_WEEKS : -RECENT_WEEKS])
    mape = (
        sum(abs(s - f) / f for s, f in zip(sales, forecast, strict=True))
        / len(sales)
        * 100
    )
    return {
        "sales_achievement": round_half_up(clamp(sales[-1] / forecast[-1] * 100)),
        "sales_trend": round_half_up(
            clamp(50 + (recent_sales / previous_sales - 1) * 100)
        ),
        "stock_health": stock_health_score(position_days, lead_time_days),
        "customer_rating": round_half_up(clamp((recent_rating - 1) / 4 * 100)),
        "forecast_reliability": round_half_up(clamp(100 - mape)),
    }


# ── 설정값에서 끌어낸 값 ──


def lead_time_days():
    """재발주 납기 = 생산(이든팜 8~12주 가운데) + 해상 LCL + 통관·입고"""
    return a("production_days") + a("ocean_days") + a("customs_inbound_days")


def base_weekly_demand():
    """기본 주간 판매 = MOQ 1회분을 납기 동안 파는 속도.
    소규모 브랜드 판매량은 공개 자료가 없다(FastMoss는 상위 상품만 있음: 미국 스킨케어 50위도 월 1.9만 개).
    MOQ보다 훨씬 적게 팔리면 재고가 남고, 훨씬 많이 팔리면 납기 동안 품절되므로 이 속도를 기준으로 둔다."""
    return round_half_up(a("moq_units") / (lead_time_days() / 7) / 10) * 10


def week_starts():
    return [FIRST_WEEK_START + timedelta(weeks=i) for i in range(WEEKS)]


def promo_days_per_week():
    days = [date.fromisoformat(d) for d in a("bfcm_days")]
    return [
        sum(start <= d < start + timedelta(days=7) for d in days)
        for start in week_starts()
    ]


def promo_week_factors():
    """행사일 하루 판매가 +82%일 때 그 주 판매 배수 = (평일 수 + 행사일 수 × 1.82) ÷ 7"""
    uplift = a("bfcm_daily_uplift")
    return [(7 - n + n * (1 + uplift)) / 7 for n in promo_days_per_week()]


def seasonal_factors():
    index = a("trends_weekly_index")
    mean = sum(index) / len(index)
    return [v / mean for v in index]


def base_forecast():
    base = base_weekly_demand()
    return [base * f for f in seasonal_factors()]


def draw_noise(seed):
    rng = random.Random(seed)
    sales = [rng.gauss(0, a("forecast_error_sd")) for _ in range(WEEKS)]
    rating = [rng.gauss(0, a("rating_weekly_sd")) for _ in range(WEEKS)]
    return sales, rating


def chosen_seed():
    limit = MAX_NOISE_SD * a("forecast_error_sd")
    seed = BASE_SEED
    while any(abs(n) > limit for n in draw_noise(seed)[0]):
        seed += 1
    return seed


def noise_series():
    """주간 예측 오차(정규분포, 고정 시드). 시나리오끼리 같은 오차를 써서 차이가 시나리오 효과만으로 나게 한다."""
    return draw_noise(chosen_seed())


def scenario_series(scenario_id):
    """(예측, 실제 판매 실수값, 행사 정보) — 시나리오 효과를 예측·판매에 적용"""
    base = base_forecast()
    sales_noise, _ = noise_series()
    forecast = list(base)
    effect = [1.0] * WEEKS
    events = []

    if scenario_id == "radar_competitor_launch":
        launch = a("competitor_launch_week")
        ramp_weeks = WEEKS - launch + 1
        for i in range(launch - 1, WEEKS):
            effect[i] = 1 + a("competitor_drop") * (i - launch + 2) / ramp_weeks
        sales_noise[-1] = 0.0  # 8주차는 요청값(-35%)이 그대로 보이게 오차를 빼 둔다
        events.append(
            {
                "event_type": "competitor_launch",
                "label": "경쟁 제품 출시",
                "start_week": launch,
                "end_week": launch,
            }
        )

    if scenario_id == "radar_promo_season":
        factors = promo_week_factors()
        promo_weeks = [i for i, n in enumerate(promo_days_per_week()) if n > 0]
        forecast = [b * f for b, f in zip(base, factors, strict=True)]
        # 행사 뒤 하락: 행사 증가분 합계의 25%를 행사 뒤 3주에 나눠 뺀다 (예측에는 넣지 않음)
        increment = sum(base[i] * (factors[i] - 1) for i in promo_weeks)
        dip_weeks = a("post_promo_dip_weeks")
        dip_total = increment * a("post_promo_dip_share")
        for k in range(dip_weeks):
            i = promo_weeks[-1] + 1 + k
            if i < WEEKS:
                effect[i] = 1 - dip_total / dip_weeks / base[i]
        events.append(
            {
                "event_type": "promotion",
                "label": "블랙프라이데이·사이버먼데이",
                "start_week": promo_weeks[0] + 1,
                "end_week": promo_weeks[-1] + 1,
                "dates": a("bfcm_days"),
            }
        )

    sales = [
        f * e * (1 + n) for f, e, n in zip(forecast, effect, sales_noise, strict=True)
    ]
    return forecast, sales, events


def build_scenario(scenario_id):
    name, description = SCENARIO_INFO[scenario_id]
    forecast_raw, sales_raw, events = scenario_series(scenario_id)
    forecast = [round_half_up(v) for v in forecast_raw]
    sales = [round_half_up(v) for v in sales_raw]
    _, rating_noise = noise_series()
    ratings = [
        round_half_up(clamp(a("rating_base") + n, 1, 5), 1) for n in rating_noise
    ]

    lead = lead_time_days()
    base = base_weekly_demand()
    moq = a("moq_units")
    safety = a("service_level_z") * a("forecast_error_sd") * base * math.sqrt(lead / 7)
    reorder_point = round_half_up(base * lead / 7 + safety)

    stock = base * a("initial_on_hand_weeks")
    initial_stock = stock
    # 진행 중인 발주: (입고 주차, 수량). 1주차 전에 발주해 둔 1건이 3주차에 들어온다.
    pipeline = [(a("pending_order_arrival_week"), moq)]
    weeks = []
    for i in range(WEEKS):
        week_no = i + 1
        inbound = sum(q for w, q in pipeline if w == week_no)
        pipeline = [(w, q) for w, q in pipeline if w != week_no]
        stock = stock + inbound - sales[i]
        if stock < 0:
            raise ValueError(f"{scenario_id}: {week_no}주차 재고가 음수")
        on_order = sum(q for _, q in pipeline)
        ordered = 0
        if stock + on_order <= reorder_point:
            ordered = moq
            arrival = week_no + math.ceil(lead / 7)
            pipeline.append((arrival, moq))
            on_order += moq
        weeks.append(
            {
                "week": week_no,
                "week_start": week_starts()[i].isoformat(),
                "sales": sales[i],
                "forecast_sales": forecast[i],
                "inbound": inbound,
                "ordered": ordered,
                "stock": stock,
                "on_order": on_order,
                "stock_days": stock_days(stock, forecast[i]),
                "vs_forecast_pct": vs_forecast_pct(sales[i], forecast[i]),
                "rating": ratings[i],
                "is_mock": True,
            }
        )

    last = weeks[-1]
    recent, previous, change = rating_change(ratings)
    position_days = stock_days(last["stock"] + last["on_order"], last["forecast_sales"])
    return {
        "scenario_id": scenario_id,
        "scenario_name": name,
        "description": description,
        "is_mock": True,
        "events": events,
        "initial_stock": initial_stock,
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
            "lead_time_days": lead,
            "reorder_point": reorder_point,
            "reorder_needed": last["stock"] + last["on_order"] <= reorder_point,
            "rating_recent_avg": recent,
            "rating_previous_avg": previous,
            "rating_change": change,
            "radar": radar_scores(sales, forecast, position_days, recent, lead),
        },
    }


def build():
    lead = lead_time_days()
    return {
        "dataset": "pitch_radar_mock",
        "is_mock": True,
        "notice": "시연용 목업 데이터입니다. 실제 판매·재고·평점이 아니며, 설정값은 assumptions의 자료·가정에서 계산했습니다.",
        "requirements": ["UI-38", "UI-39", "UI-40", "UI-43", "TL-10"],
        "units": {
            "sales": "개/주",
            "forecast_sales": "개/주",
            "stock": "개(주말 기준)",
            "on_order": "개(발주했으나 아직 입고 전)",
            "stock_days": "일",
            "rating": "5점 만점, 그 주 새 리뷰 평균",
        },
        "product": PRODUCT,
        "reorder": {
            "manufacturer_name": "시연용 제조사 A (이든팜 공개 조건 적용)",
            "moq_units": a("moq_units"),
            "lead_time_days": lead,
            "lead_time_breakdown": {
                "production_days": a("production_days"),
                "ocean_days": a("ocean_days"),
                "customs_inbound_days": a("customs_inbound_days"),
            },
            "is_mock": True,
        },
        "derived": {
            "base_weekly_demand": base_weekly_demand(),
            "base_weekly_demand_text": "MOQ ÷ (납기 일수 ÷ 7), 10개 단위 사사오입",
            "seasonal_factors": [round_half_up(f, 3) for f in seasonal_factors()],
            "promo_week_factors": [round_half_up(f, 3) for f in promo_week_factors()],
            "random_seed": chosen_seed(),
            "random_seed_rule": f"{BASE_SEED}부터 1씩 올려 8주 판매 오차가 모두 ±{MAX_NOISE_SD}표준편차 안인 첫 시드",
        },
        "assumptions": ASSUMPTIONS,
        "formulas": FORMULAS,
        "scenarios": [build_scenario(s) for s in SCENARIO_INFO],
    }


def to_json(data):
    return json.dumps(data, ensure_ascii=False, indent=2) + "\n"


if __name__ == "__main__":
    os.makedirs(os.path.dirname(OUT_PATH), exist_ok=True)
    with open(OUT_PATH, "w", encoding="utf-8", newline="\n") as f:
        f.write(to_json(build()))
    print(f"저장: {os.path.normpath(OUT_PATH)}")
