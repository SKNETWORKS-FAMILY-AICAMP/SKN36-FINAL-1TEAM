# 피치 레이더 목업 보정값 계산 (관련 이슈: #25, 담당: 강민지)
# 팀 수집 자료(2023~2026, 저장소 밖 공유 폴더 '데이터 수집')에서 목업 설정값에 쓸 가공 지표만 뽑아
# ../../fixtures/radar/radar_calibration.json에 저장한다.
# 원본 행은 저장하지 않는다(data/README 이용 범위).
#
# 쓰는 자료 (팀 이용 범위 문서 data_usage_policy.csv 등급):
#   - Google Trends 미국 'serum' 주간 지수 (🟡, 지수·출처 표기 가능)
#     → 연말 8주 흐름, 주간 흔들림, 행사 주 증가
#   - Kaggle asaniczka Amazon Products 2023 (🟡, 가공 지표만)          → 세럼 평점·리뷰 수 분포
#   - FastMoss 2026-11 스킨케어 상위 상품 (🟡, 가공 지표만)            → 월간 판매 감소 상품 비율
#   - 관세청 HS 3304991000 미국 월별 수출 (🟢)
#     → 수출 월별 흐름(소비자 주간 흐름과 비교용)
# ASINSIGHT 월간 추정(amz_monthly_us.csv)은 🔴(발표·화면 사용 불가)라 쓰지 않는다.
#
# 시간순 분할: 연말 흐름은 2023·2024년으로 만들고 2025년으로 확인한 뒤(검증), 시연용 값은
# 2023~2025년 모두로 다시 만든다.
# 값을 계산하는 Trends 창에는 시연 기간(2026-11~12) 자료를 쓰지 않는다.
# FastMoss 2026-11 비율은 경쟁 하락 폭(요청값)의 참고로만 기록하고 설정값 계산에는 쓰지 않는다.
#
# 실행: python -X utf8 calibrate_team_data.py "<공유 폴더>/데이터 수집"
#       (인자가 없으면 환경변수 FITCH_DATA_DIR)
import argparse
import csv
import json
import os
import statistics
from datetime import date, timedelta
from decimal import ROUND_HALF_UP, Decimal
from pathlib import Path

OUT_PATH = Path(__file__).resolve().parents[2] / "fixtures" / "radar" / "radar_calibration.json"
DATA_DIR_ENV = "FITCH_DATA_DIR"

TRENDS_FILE = "원본데이터/trends/multiTimeline (2).csv"
TRENDS_COLUMN = "serum: (미국)"
TRENDS_HEADER_ROWS = 2  # '카테고리: 모든 카테고리'와 빈 줄
AMAZON_FILE = "원본데이터/Amazon/amz_prices.csv"
FASTMOSS_FILE = "원본데이터/fastmoss_tiktok/fastmoss_2026-11_skincare_products.csv"
CUSTOMS_FILE = "원본데이터/관세청/customs_3304991000_2023-2026_14countries.csv"

# 시연 기간과 같은 8주를 해마다 맞춘다: 블랙프라이데이가 든 주를 4번째 주로 둔다.
WEEKS = 8
BF_WEEK_INDEX = 3  # 0부터 센 위치(4주차)
EVENT_WEEK_COUNT = 2  # 블랙프라이데이 주와 사이버먼데이가 든 다음 주(Trends 주는 일요일 시작)
TRAIN_YEARS = (2023, 2024)
CHECK_YEAR = 2025
ALL_YEARS = (*TRAIN_YEARS, CHECK_YEAR)
PRE_EVENT_WEEKS = 4  # 행사 주 증가를 볼 때 비교하는 직전 주 수(행사 직전 1주는 빼고 그 앞 4주)
POST_EVENT_WEEKS = 4
NEIGHBOR_WEEKS = 2  # 주간 흔들림: 앞뒤 2주씩 평균과 비교
DEMO_START = date(2026, 11, 1)  # 이 날 이후 자료는 쓰지 않는다

AMAZON_MARKET = "us"
AMAZON_CATEGORY = "세럼"
MIN_REVIEWS = 50  # 리뷰가 적은 상품은 평균 별점이 흔들려서 뺀다
FASTMOSS_DROP_LEVEL_PCT = -35  # 요청값 -35%가 실제로 얼마나 드문지 보는 기준
CUSTOMS_COUNTRY = "USA"
CUSTOMS_MONTHS = ("10", "11", "12")

RATIO_DIGITS = 3


def read_csv(path: Path, skip: int = 0) -> list[dict]:
    with path.open(encoding="utf-8-sig", newline="") as f:
        for _ in range(skip):
            next(f)
        return list(csv.DictReader(f))


def black_friday(year: int) -> date:
    """미국 추수감사절(11월 넷째 목요일) 다음 날"""
    first = date(year, 11, 1)
    first_thursday = first + timedelta(days=(3 - first.weekday()) % 7)
    return first_thursday + timedelta(weeks=3, days=1)


def quantile(values: list[float], q: float) -> float:
    """정렬 값 사이를 선형으로 잇는 분위수(statistics.quantiles inclusive와 같은 방식)"""
    s = sorted(values)
    pos = (len(s) - 1) * q
    low = int(pos)
    high = min(low + 1, len(s) - 1)
    return s[low] + (s[high] - s[low]) * (pos - low)


def r(x: float) -> float:
    """소수 RATIO_DIGITS자리 사사오입(파이썬 round()의 짝수 반올림을 쓰지 않음)"""
    quantum = Decimal(1).scaleb(-RATIO_DIGITS)
    return float(Decimal(repr(x)).quantize(quantum, rounding=ROUND_HALF_UP))


# ── Google Trends ──


def load_trends(data_dir: Path) -> dict[date, int]:
    rows = read_csv(data_dir / TRENDS_FILE, skip=TRENDS_HEADER_ROWS)
    series = {date.fromisoformat(row["주"]): int(row[TRENDS_COLUMN]) for row in rows}
    return {d: v for d, v in series.items() if d < DEMO_START}


def year_window(series: dict[date, int], year: int) -> tuple[list[date], list[int]]:
    """그해 블랙프라이데이가 든 주를 4번째로 하는 8주"""
    weeks = sorted(series)
    bf = black_friday(year)
    bf_index = next(i for i, w in enumerate(weeks) if w <= bf < w + timedelta(days=7))
    start = bf_index - BF_WEEK_INDEX
    picked = weeks[start : start + WEEKS]
    return picked, [series[w] for w in picked]


def event_free_shape(values: list[int]) -> list[float]:
    """행사 2주를 앞뒤 주 사이 직선으로 바꾼 뒤 8주 평균이 1이 되게 나눈 흐름.
    행사 효과는 목업의 행사 시나리오에서 따로 넣으므로 여기서 빼야 두 번 계산되지 않는다."""
    v = [float(x) for x in values]
    before, after = BF_WEEK_INDEX - 1, BF_WEEK_INDEX + EVENT_WEEK_COUNT
    step = (v[after] - v[before]) / (after - before)
    for k in range(1, after - before):
        v[before + k] = v[before] + step * k
    mean = sum(v) / len(v)
    return [x / mean for x in v]


def mean_shape(shapes: list[list[float]]) -> list[float]:
    return [sum(col) / len(col) for col in zip(*shapes, strict=True)]


def mape_vs_actual(actual: list[float], pred: list[float]) -> float:
    """주마다 |실제 - 예측| ÷ 실제의 평균(%). 목업 화면의 MAPE(예측으로 나눔)와 정의가 다르다."""
    return sum(abs(a - p) / a for a, p in zip(actual, pred, strict=True)) / len(actual) * 100


def trends_metrics(series: dict[date, int]) -> dict:
    windows = {y: year_window(series, y) for y in ALL_YEARS}
    shapes = {y: event_free_shape(vals) for y, (_, vals) in windows.items()}

    train = mean_shape([shapes[y] for y in TRAIN_YEARS])
    flat = [1.0] * WEEKS
    check = {
        "method": (
            f"{TRAIN_YEARS[0]}·{TRAIN_YEARS[1]}년 평균 흐름으로 {CHECK_YEAR}년 흐름을 맞혀 본 8주 "
            "MAPE. "
            "비교 기준은 '8주가 모두 같다'(평평한 흐름)"
        ),
        "mape_definition": "주마다 |실제 - 예측| ÷ 실제의 평균(%)",
        "shape_mape_pct": r(mape_vs_actual(shapes[CHECK_YEAR], train)),
        "flat_mape_pct": r(mape_vs_actual(shapes[CHECK_YEAR], flat)),
    }

    # 행사 주 증가: 행사 주 ÷ 그 앞 4주 평균(행사 직전 1주 제외), 행사 뒤 4주도 같은 기준으로 나눈다
    weeks = sorted(series)
    uplift = {}
    for y in ALL_YEARS:
        bf_week = windows[y][0][BF_WEEK_INDEX]
        i = weeks.index(bf_week)
        pre = statistics.mean(series[weeks[j]] for j in range(i - 1 - PRE_EVENT_WEEKS, i - 1))
        uplift[str(y)] = {
            "bf_week_start": bf_week.isoformat(),
            "bf_week_vs_pre": r(series[bf_week] / pre),
            "post_weeks_vs_pre": [
                r(series[weeks[i + k]] / pre)
                for k in range(EVENT_WEEK_COUNT, EVENT_WEEK_COUNT + POST_EVENT_WEEKS)
            ],
        }

    # 주간 흔들림: 각 주 ÷ 앞뒤 2주 평균 - 1 의 표준편차. 연말 행사 주 앞뒤는 뺀다.
    event_weeks = {windows[y][0][BF_WEEK_INDEX + k] for y in ALL_YEARS for k in range(-1, 3)}
    residuals = []
    for i in range(NEIGHBOR_WEEKS, len(weeks) - NEIGHBOR_WEEKS):
        if weeks[i] in event_weeks:
            continue
        around = [series[weeks[j]] for j in range(i - NEIGHBOR_WEEKS, i + NEIGHBOR_WEEKS + 1)]
        around.pop(NEIGHBOR_WEEKS)
        residuals.append(series[weeks[i]] / statistics.mean(around) - 1)

    return {
        "source": f"{TRENDS_FILE} ('{TRENDS_COLUMN}')",
        "attribution": "Source: Google Trends",
        "period_used": f"{min(series).isoformat()}~{max(series).isoformat()} 주간(일요일 시작)",
        "window_rule": "해마다 블랙프라이데이가 든 주를 4번째로 하는 8주",
        "windows": {
            str(y): {"week_starts": [w.isoformat() for w in ws], "index": vals}
            for y, (ws, vals) in windows.items()
        },
        "event_free_shape_rule": (
            "행사 2주(블랙프라이데이 주·사이버먼데이 주)를 앞뒤 주 사이 직선으로 바꾸고 8주 "
            "평균을 1로 나눔"
        ),
        "seasonal_shape_train": [r(x) for x in train],
        "seasonal_shape": [r(x) for x in mean_shape(list(shapes.values()))],
        "holdout_check": check,
        "event_uplift": uplift,
        "weekly_noise_sd": r(statistics.pstdev(residuals)),
        "weekly_noise_rule": (
            f"각 주 ÷ 앞뒤 {NEIGHBOR_WEEKS}주씩 평균 - 1 의 표준편차(연말 행사 앞뒤 주 제외). "
            "검색 관심도 전체의 흔들림이라 한 상품 판매의 흔들림보다 작을 수 있음"
        ),
        "weekly_noise_n": len(residuals),
    }


# ── Amazon 평점 ──


def amazon_metrics(data_dir: Path) -> dict:
    rows = [
        row
        for row in read_csv(data_dir / AMAZON_FILE)
        if row["market"] == AMAZON_MARKET
        and row["category_candidate"] == AMAZON_CATEGORY
        and float(row["reviews_field"] or 0) >= MIN_REVIEWS
    ]
    stars = [float(row["stars"]) for row in rows]
    reviews = [float(row["reviews_field"]) for row in rows]
    return {
        "source": f"{AMAZON_FILE} — Kaggle asaniczka Amazon Products 2023 (ODC-By 1.0)",
        "filter": f"미국, 세럼 후보, 리뷰 {MIN_REVIEWS}개 이상",
        "products": len(rows),
        "stars_median": r(statistics.median(stars)),
        "stars_p10": r(quantile(stars, 0.1)),
        "stars_p90": r(quantile(stars, 0.9)),
        "reviews_median": r(statistics.median(reviews)),
        "reviews_p25": r(quantile(reviews, 0.25)),
    }


# ── FastMoss ──


def fastmoss_metrics(data_dir: Path) -> dict:
    growth = [
        float(row["units_growth_pct"])
        for row in read_csv(data_dir / FASTMOSS_FILE)
        if row["units_growth_pct"]
    ]
    declined = sum(g < 0 for g in growth)
    deep = sum(g <= FASTMOSS_DROP_LEVEL_PCT for g in growth)
    return {
        "source": f"{FASTMOSS_FILE} (가공 지표만)",
        "scope": "2026-11, 14개국 TikTok Shop 스킨케어 판매 상위 상품(국가별 50개)",
        "products": len(growth),
        "declined_share_pct": r(declined / len(growth) * 100),
        "drop_level_pct": FASTMOSS_DROP_LEVEL_PCT,
        "at_or_below_drop_share_pct": r(deep / len(growth) * 100),
        "note": "상위 상품만 있어 감소 상품이 적게 잡힘(살아남은 상품 편향)",
    }


# ── 관세청 ──


def customs_metrics(data_dir: Path) -> dict:
    rows = [r_ for r_ in read_csv(data_dir / CUSTOMS_FILE) if r_["iso3"] == CUSTOMS_COUNTRY]
    value = {row["기간"]: float(row["수출금액_천달러"]) for row in rows}
    oct_, nov, dec = CUSTOMS_MONTHS
    ratios = {
        str(y): {
            "nov_vs_oct": r(value[f"{y}-{nov}"] / value[f"{y}-{oct_}"]),
            "dec_vs_nov": r(value[f"{y}-{dec}"] / value[f"{y}-{nov}"]),
        }
        for y in ALL_YEARS
    }
    return {
        "source": f"{CUSTOMS_FILE} (미국, 수출금액 천 달러)",
        "monthly_ratios": ratios,
        "note": "기업 간 선적이라 해마다 방향이 달라 소비자 주간 흐름 근거로 쓰지 않음(비교용)",
    }


def build(data_dir: Path) -> dict:
    return {
        "dataset": "radar_calibration",
        "notice": "팀 수집 자료(2023~2026)에서 뽑은 가공 지표. 원본 행은 포함하지 않음",
        "data_dir_hint": "공유 폴더 '데이터 수집' (저장소 밖)",
        "trends": trends_metrics(load_trends(data_dir)),
        "amazon_rating": amazon_metrics(data_dir),
        "fastmoss": fastmoss_metrics(data_dir),
        "customs": customs_metrics(data_dir),
    }


def to_json(data: dict) -> str:
    return json.dumps(data, ensure_ascii=False, indent=2) + "\n"


def main() -> None:
    parser = argparse.ArgumentParser(description="피치 레이더 목업 보정값 계산")
    parser.add_argument("data_dir", nargs="?", default=os.environ.get(DATA_DIR_ENV))
    args = parser.parse_args()
    if not args.data_dir:
        parser.error(f"공유 폴더 경로를 인자나 환경변수 {DATA_DIR_ENV}로 주세요")
    OUT_PATH.parent.mkdir(parents=True, exist_ok=True)
    OUT_PATH.write_text(to_json(build(Path(args.data_dir))), encoding="utf-8", newline="\n")
    print(f"저장: {OUT_PATH}")


if __name__ == "__main__":
    main()
