# 피치 레이더 시연용 목업 생성 (UI-38~40, UI-43, TL-10) — 관련 이슈: 확인 필요, 담당: 강민지
# 판매·재고·평점은 실데이터가 아니라 중간발표 시연용 목업이다. 모든 값에 is_mock=True를 붙인다.
# 입력(주간 판매·예측·입고·평점)만 손으로 정하고, 화면에 나오는 계산 값(재고·재고 일수·예측 대비 %·
# 평점 변화·레이더 점수)은 아래 함수로 계산해 JSON에 같이 넣는다. 그래야 화면 값과 식이 어긋나지 않는다.
# 식 중 '제안' 표시가 붙은 것(예측 대비 %, 평점 변화, 레이더 5개 지표)은 팀 확정 전이다(D-15).
#
# 실행: python -X utf8 build_radar_mock.py  → ../../fixtures/radar/pitch_radar_mock.json
import json
import os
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

# 시연 기간: 2026-11-02(월)부터 8주. 4·5주차가 미국 블랙프라이데이(11/27)·사이버먼데이(11/30) 주간이다.
FIRST_WEEK_START = date(2026, 11, 2)
WEEKS = 8
RECENT_WEEKS = 4  # 평점 '지난달 대비'와 판매 추세에서 비교하는 묶음 길이

PRODUCT = {
    "product_name": "시연용 세럼 A",
    "product_type": "세럼",
    "country_code": "US",
}
# 제조사 재발주 납기(일). 실제 제조사 데이터가 아니라 시연용 값이다.
REORDER = {"manufacturer_name": "시연용 제조사 A", "lead_time_days": 21}

# 시나리오 입력. initial_stock은 1주차 시작 전 재고, inbound는 그 주에 들어온 재발주 물량.
SCENARIOS = [
    {
        "scenario_id": "radar_normal",
        "scenario_name": "정상",
        "description": "판매가 예측 범위(±3%) 안에서 움직이고 재발주가 제때 들어오는 기본 상황",
        "events": [],
        "initial_stock": 2600,
        "forecast": [480, 490, 500, 505, 510, 520, 525, 530],
        "sales": [472, 498, 491, 515, 503, 529, 518, 536],
        "inbound": [0, 0, 0, 2000, 0, 0, 2000, 0],
        "rating": [4.5, 4.6, 4.5, 4.6, 4.6, 4.5, 4.6, 4.6],
    },
    {
        "scenario_id": "radar_competitor_launch",
        "scenario_name": "경쟁 제품 출시",
        "description": "6주차에 경쟁 제품이 나온 뒤 판매가 줄어 8주차에 예측 대비 약 -35%. 재발주 물량이 쌓여 재고가 늘어남",
        "events": [
            {
                "event_type": "competitor_launch",
                "label": "경쟁 제품 출시",
                "start_week": 6,
                "end_week": 6,
            }
        ],
        "initial_stock": 2600,
        "forecast": [500, 505, 510, 515, 520, 525, 530, 535],
        "sales": [495, 512, 503, 521, 514, 430, 395, 348],
        "inbound": [0, 0, 0, 2000, 0, 0, 2500, 0],
        "rating": [4.5, 4.5, 4.4, 4.5, 4.4, 4.3, 4.2, 4.2],
    },
    {
        "scenario_id": "radar_promo_season",
        "scenario_name": "행사 시즌",
        "description": "4~5주차 행사(블랙프라이데이·사이버먼데이) 동안 예측대로 늘었다가, 행사 뒤 6~8주차에 예측보다 줄어듦(행사 종료 영향)",
        "events": [
            {
                "event_type": "promotion",
                "label": "블랙프라이데이·사이버먼데이",
                "start_week": 4,
                "end_week": 5,
            }
        ],
        "initial_stock": 2600,
        # 예측에는 행사 증가분이 들어 있다. 행사 뒤 하락은 예측이 반영하지 못한 '당겨 사기' 효과로 둔다.
        "forecast": [500, 505, 510, 900, 850, 520, 525, 530],
        "sales": [507, 498, 515, 932, 871, 405, 428, 477],
        "inbound": [0, 0, 2500, 0, 0, 0, 2000, 0],
        "rating": [4.5, 4.5, 4.6, 4.4, 4.3, 4.4, 4.5, 4.5],
    },
]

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
    "radar": {
        "status": "제안",
        "text": "레이더 5개 지표(0~100, 정수 사사오입). 기준은 마지막 주(8주차)",
        "items": {
            "sales_achievement": "판매 달성: 8주차 판매 ÷ 예측 × 100, 100 초과는 100",
            "sales_trend": "판매 추세: 50 + (최근 4주 판매 합 ÷ 그 전 4주 합 - 1) × 100, 0~100으로 자름 (변화 없음 50, +50% 이상 100)",
            "stock_health": "재고 건전성: 재고 일수 D, 납기 L일 때 D<L이면 D÷L×100(품절 위험), L≤D≤2L이면 100, D>2L이면 100-(D-2L)÷L×50(과잉 재고), 0 미만은 0",
            "customer_rating": "고객 평점: (최근 4주 평균 평점 - 1) ÷ 4 × 100",
            "forecast_reliability": "예측 신뢰도: 100 - 8주 MAPE(|실제-예측|÷예측 평균 × 100), 0 미만은 0",
        },
    },
}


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


def radar_scores(sales, forecast, last_stock_days, recent_rating, lead_time_days):
    recent_sales = sum(sales[-RECENT_WEEKS:])
    previous_sales = sum(sales[-2 * RECENT_WEEKS : -RECENT_WEEKS])
    mape = (
        sum(abs(a - f) / f for a, f in zip(sales, forecast, strict=True))
        / len(sales)
        * 100
    )
    return {
        "sales_achievement": round_half_up(clamp(sales[-1] / forecast[-1] * 100)),
        "sales_trend": round_half_up(
            clamp(50 + (recent_sales / previous_sales - 1) * 100)
        ),
        "stock_health": stock_health_score(last_stock_days, lead_time_days),
        "customer_rating": round_half_up(clamp((recent_rating - 1) / 4 * 100)),
        "forecast_reliability": round_half_up(clamp(100 - mape)),
    }


def build_scenario(spec):
    for key in ("forecast", "sales", "inbound", "rating"):
        if len(spec[key]) != WEEKS:
            raise ValueError(f"{spec['scenario_id']}: {key} 값이 {WEEKS}주가 아님")

    weeks = []
    stock = spec["initial_stock"]
    for i in range(WEEKS):
        stock = stock + spec["inbound"][i] - spec["sales"][i]
        if stock < 0:
            raise ValueError(f"{spec['scenario_id']}: {i + 1}주차 재고가 음수")
        weeks.append(
            {
                "week": i + 1,
                "week_start": (FIRST_WEEK_START + timedelta(weeks=i)).isoformat(),
                "sales": spec["sales"][i],
                "forecast_sales": spec["forecast"][i],
                "inbound": spec["inbound"][i],
                "stock": stock,
                "stock_days": stock_days(stock, spec["forecast"][i]),
                "vs_forecast_pct": vs_forecast_pct(
                    spec["sales"][i], spec["forecast"][i]
                ),
                "rating": spec["rating"][i],
                "is_mock": True,
            }
        )

    last = weeks[-1]
    recent, previous, change = rating_change(spec["rating"])
    lead = REORDER["lead_time_days"]
    return {
        "scenario_id": spec["scenario_id"],
        "scenario_name": spec["scenario_name"],
        "description": spec["description"],
        "is_mock": True,
        "events": spec["events"],
        "initial_stock": spec["initial_stock"],
        "weeks": weeks,
        "summary": {
            "week": last["week"],
            "sales": last["sales"],
            "forecast_sales": last["forecast_sales"],
            "vs_forecast_pct": last["vs_forecast_pct"],
            "stock": last["stock"],
            "stock_days": last["stock_days"],
            "lead_time_days": lead,
            # 남은 재고로 버티는 날보다 납기가 길면 지금 재발주해도 품절 구간이 생긴다
            "reorder_needed": last["stock_days"] < lead,
            "rating_recent_avg": recent,
            "rating_previous_avg": previous,
            "rating_change": change,
            "radar": radar_scores(
                spec["sales"], spec["forecast"], last["stock_days"], recent, lead
            ),
        },
    }


def build():
    return {
        "dataset": "pitch_radar_mock",
        "is_mock": True,
        "notice": "시연용 목업 데이터입니다. 실제 판매·재고·평점이 아닙니다.",
        "requirements": ["UI-38", "UI-39", "UI-40", "UI-43", "TL-10"],
        "units": {
            "sales": "개/주",
            "forecast_sales": "개/주",
            "stock": "개(주말 기준)",
            "stock_days": "일",
            "rating": "5점 만점 주간 평균",
        },
        "product": PRODUCT,
        "reorder": {**REORDER, "is_mock": True},
        "formulas": FORMULAS,
        "scenarios": [build_scenario(s) for s in SCENARIOS],
    }


def to_json(data):
    return json.dumps(data, ensure_ascii=False, indent=2) + "\n"


if __name__ == "__main__":
    os.makedirs(os.path.dirname(OUT_PATH), exist_ok=True)
    with open(OUT_PATH, "w", encoding="utf-8", newline="\n") as f:
        f.write(to_json(build()))
    print(f"저장: {os.path.normpath(OUT_PATH)}")
