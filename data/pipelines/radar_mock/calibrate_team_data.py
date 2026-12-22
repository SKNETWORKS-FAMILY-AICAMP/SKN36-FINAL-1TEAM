# 피치 레이더 목업 보정값 계산 (관련 이슈: #25, 담당: 강민지)
# 팀 수집 자료(2023~2026, 저장소 밖 공유 폴더 '데이터 수집')에서 목업 설정값에 쓸 가공 지표만 뽑아
# ../../fixtures/radar/radar_calibration.json에 저장한다.
# 원본 행은 저장하지 않는다(data/README 이용 범위).
#
# 쓰는 자료 (팀 이용 범위 문서 data_usage_policy.csv 등급):
#   - Google Trends 14개국 × 제품 유형 4가지 주간 지수 (🟡, 지수·출처 표기 가능)
#     → 시장(나라 × 제품 유형)마다 연말 8주 흐름, 주간 흔들림, 행사 주 증가
#   - 팀 마케팅 캘린더 2023~2027 (🟢) → 나라별 쇼핑 행사 날짜
#   - Kaggle asaniczka Amazon Products 2023 (🟡, 가공 지표만)
#     → 미국·영국 × 제품 유형 4가지의 평점·리뷰 수 분포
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
# 결과를 보기 전에 정한 규칙:
#   - 검색어: 나라·제품 유형마다 영어·현지어 검색어 중 중앙값(2023-01~2026-10)이 큰 쪽.
#     중앙값이 MIN_TRENDS_MEDIAN 미만이면 지수가 0~몇 단위 정수라 흔들림이 부풀려지므로
#     그 시장의 흔들림·연말 흐름은 쓰지 않는다(목업에서 '가정'으로 대체).
#   - 행사: 그 나라만의 쇼핑 행사가 시연 기간 안에, 행사 뒤 주가 보이게
#     (LOCAL_EVENT_LAST_WEEK주차까지)
#     시작하면 그 행사(가장 이른 것). 없으면 블랙프라이데이~사이버먼데이.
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

TRENDS_GLOB = "원본데이터/trends/multiTimeline*.csv"
TRENDS_HEADER_ROWS = 2  # '카테고리: 모든 카테고리'와 빈 줄
TRENDS_BELOW_ONE = "<1"  # Trends가 1 미만을 이렇게 적는다 → 0으로 둔다
CALENDAR_FILE = "가공데이터_수집단계초안/캘린더/marketing_calendar_2023-2027.csv"
CALENDAR_SHOPPING = "쇼핑 행사"
AMAZON_FILE = "원본데이터/Amazon/amz_prices.csv"
FASTMOSS_FILE = "원본데이터/fastmoss_tiktok/fastmoss_2026-11_skincare_products.csv"
CUSTOMS_FILE = "원본데이터/관세청/customs_3304991000_2023-2026_14countries.csv"

# 시연 기간과 같은 8주를 해마다 맞춘다: 블랙프라이데이가 든 주를 4번째 주로 둔다.
WEEKS = 8
BF_WEEK_INDEX = 3  # 0부터 센 위치(4주차)
TRAIN_YEARS = (2023, 2024)
CHECK_YEAR = 2025
ALL_YEARS = (*TRAIN_YEARS, CHECK_YEAR)
PRE_EVENT_WEEKS = 4  # 행사 주 증가를 볼 때 비교하는 직전 주 수(행사 직전 1주는 빼고 그 앞 4주)
POST_EVENT_WEEKS = 4
NEIGHBOR_WEEKS = 2  # 주간 흔들림: 앞뒤 2주씩 평균과 비교
DAYS_PER_WEEK = 7
DEMO_START = date(2026, 11, 1)  # 이 날 이후 자료는 쓰지 않는다(Trends 주는 일요일 시작)
DEMO_FIRST_MONDAY = DEMO_START + timedelta(days=1)  # 목업 1주차 시작(월)
MIN_TRENDS_MEDIAN = 10  # 이 미만이면 지수 단위가 거칠어 흔들림을 재지 않는다
# 뜻이 섞이는 검색어: 영어 'toner'는 프린터 토너 검색이 섞인다.
# 결과(싱가포르 흔들림 0.741 등)를 본 뒤 추가한 규칙이라 문서에 그 사실을 적는다.
AMBIGUOUS_TERMS = {"toner": "영어 'toner'는 프린터 토너 검색이 섞여 화장품 관심도로 보기 어려움"}
LOCAL_EVENT_LAST_WEEK = 6  # 그 나라만의 행사는 이 주차까지 시작해야 행사 뒤 주가 보인다
BF_NAME, CM_NAME = "Black Friday", "Cyber Monday"  # 캘린더의 행사 이름
BFCM_LABEL = "블랙프라이데이~사이버먼데이"
BFCM_DAY_COUNT = 4  # 블랙프라이데이(금)~사이버먼데이(월)
HOME_COUNTRY = "KOR"  # 국내 시장이라 해외 시장 목록에서 뺀다

# 제품 유형 → Trends 파일의 열 위치
# (모든 파일이 toner, serum, sunscreen, face wash, moisturizer 순서)
PRODUCT_TYPES = {
    "serum": {"name": "세럼", "trends_position": 1},
    "toner": {"name": "토너", "trends_position": 0},
    "cream": {"name": "크림", "trends_position": 4},
    "cleanser": {"name": "클렌저", "trends_position": 3},
}
REFERENCE_MARKET = ("USA", "serum")  # 근거 자료(평점·판매 증가율·운송일)가 있는 기준 시장

# Amazon 자료의 마켓 → 시장 나라(캐나다 'ca'는 14개국 밖이라 쓰지 않는다)
AMAZON_MARKETS = {"us": "USA", "uk": "GBR"}
MIN_REVIEWS = 50  # 리뷰가 적은 상품은 평균 별점이 흔들려서 뺀다
# 상품이 이보다 적으면 그 시장 별점을 쓰지 않는다: 하위·상위 10%가 상품 2개 이상에 걸치게.
# (상품 수를 본 뒤 정했다. 지금은 가장 적은 미국 토너 22개도 넘어 빠지는 시장이 없다)
MIN_RATING_PRODUCTS = 20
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


def market_id(iso3: str, product: str) -> str:
    return f"{iso3}_{product}"


def load_trends_columns(data_dir: Path) -> dict[tuple[str, int], list[dict]]:
    """(나라 한글 이름, 열 위치) → 후보 열 목록. 후보마다 파일·검색어·주별 지수(시연 기간 전)·
    중앙값(검색어 고르기와 믿을 만한지 판단에 함께 쓴다)."""
    columns: dict[tuple[str, int], list[dict]] = {}
    for path in sorted(data_dir.glob(TRENDS_GLOB)):
        rows = read_csv(path, skip=TRENDS_HEADER_ROWS)
        week_key, *headers = rows[0]
        # 주 날짜는 행마다 한 번만 읽고, 시연 기간 행은 여기서 뺀다
        dated = [(date.fromisoformat(row[week_key]), row) for row in rows]
        dated = [(week, row) for week, row in dated if week < DEMO_START]
        for position, header in enumerate(headers):
            term, country = header.rsplit(": (", 1)
            series = {
                week: 0 if row[header].strip() == TRENDS_BELOW_ONE else int(row[header])
                for week, row in dated
            }
            columns.setdefault((country.rstrip(")"), position), []).append(
                {
                    "file": path.relative_to(data_dir).as_posix(),
                    "term": term,
                    "series": series,
                    "median": statistics.median(series.values()),
                }
            )
    return columns


def load_calendar(data_dir: Path) -> tuple[dict[str, str], dict[str, list[dict]]]:
    """(iso3 → 나라 한글 이름, iso3 → 쇼핑 행사 목록)"""
    names, events = {}, {}
    for row in read_csv(data_dir / CALENDAR_FILE):
        names[row["iso3"]] = row["country"]
        if row["category"] == CALENDAR_SHOPPING:
            events.setdefault(row["iso3"], []).append(
                {
                    "event": row["event"],
                    "start": date.fromisoformat(row["start"]),
                    "end": date.fromisoformat(row["end"]),
                    "tier": row["tier"],
                }
            )
    return names, events


def days_between(start: date, end: date) -> list[date]:
    return [start + timedelta(days=k) for k in range((end - start).days + 1)]


def bfcm_days(year: int) -> list[date]:
    return days_between(black_friday(year), black_friday(year) + timedelta(days=BFCM_DAY_COUNT - 1))


def demo_week_of(day: date) -> int:
    return (day - DEMO_FIRST_MONDAY).days // DAYS_PER_WEEK + 1


def choose_event(events: list[dict]) -> dict:
    """그 나라 행사 규칙(머리 주석): 시연 기간 안 그 나라만의 행사 중 가장 이른 것, 없으면 BF~CM.
    반환: 이름과 해마다 행사일 목록."""
    demo_year = DEMO_FIRST_MONDAY.year
    local = sorted(
        (
            e
            for e in events
            if e["event"] not in (BF_NAME, CM_NAME)
            and e["start"].year == demo_year
            and 1 <= demo_week_of(e["start"]) <= LOCAL_EVENT_LAST_WEEK
        ),
        key=lambda e: e["start"],
    )
    if not local:
        return {
            "name": BFCM_LABEL,
            "local": False,
            "days": {y: bfcm_days(y) for y in (*ALL_YEARS, demo_year)},
            "tier": "시즌 규칙(추수감사절 다음 날)",
        }
    name = local[0]["event"]
    same = {e["start"].year: e for e in events if e["event"] == name}
    return {
        "name": name,
        "local": True,
        "days": {y: days_between(same[y]["start"], same[y]["end"]) for y in same},
        "tier": "; ".join(f"{y} {same[y]['tier']}" for y in sorted(same)),
    }


WINDOW_RULE = f"해마다 블랙프라이데이가 든 주를 {BF_WEEK_INDEX + 1}번째로 하는 {WEEKS}주"


def year_window(weeks: list[date], year: int) -> list[date]:
    """그해 블랙프라이데이가 든 주를 4번째로 하는 8주(시연 기간과 같은 달력 위치)"""
    bf = black_friday(year)
    bf_index = next(i for i, w in enumerate(weeks) if w <= bf < w + timedelta(days=DAYS_PER_WEEK))
    return weeks[bf_index - BF_WEEK_INDEX : bf_index - BF_WEEK_INDEX + WEEKS]


def weeks_with(days: list[date], window: list[date]) -> list[int]:
    """창 안에서 날짜 목록이 든 주의 위치"""
    span = timedelta(days=DAYS_PER_WEEK)
    return sorted({i for i, w in enumerate(window) for d in days if w <= d < w + span})


def event_free_shape(values: list[int], event_idx: list[int]) -> list[float]:
    """행사 주를 앞뒤(행사 아닌) 주 사이 직선으로 바꾼 뒤 8주 평균이 1이 되게 나눈 흐름.
    행사 효과는 목업의 행사 시나리오에서 따로 넣으므로 여기서 빼야 두 번 계산되지 않는다.
    창 끝의 행사 주는 가장 가까운 행사 아닌 주 값으로 둔다."""
    v = [float(x) for x in values]
    keep = [i for i in range(len(v)) if i not in event_idx]
    for i in event_idx:
        before = max((k for k in keep if k < i), default=None)
        after = min((k for k in keep if k > i), default=None)
        if before is None or after is None:
            v[i] = v[after if before is None else before]
        else:
            v[i] = v[before] + (v[after] - v[before]) * (i - before) / (after - before)
    mean = sum(v) / len(v)
    return [x / mean for x in v]


def mean_shape(shapes: list[list[float]]) -> list[float]:
    return [sum(col) / len(col) for col in zip(*shapes, strict=True)]


def mape_vs_actual(actual: list[float], pred: list[float]) -> float:
    """주마다 |실제 - 예측| ÷ 실제의 평균(%). 목업 화면의 MAPE(예측으로 나눔)와 정의가 다르다."""
    return sum(abs(a - p) / a for a, p in zip(actual, pred, strict=True)) / len(actual) * 100


def pick_column(candidates: list[dict]) -> dict:
    """영어·현지어 검색어 중 중앙값이 큰 쪽(같으면 앞 파일)"""
    return max(candidates, key=lambda c: c["median"])


def trends_metrics(column: dict, chosen: dict, local_event_days: list[date]) -> dict:
    """local_event_days: 그 나라 캘린더의 모든 쇼핑 행사일(연말 흐름·흔들림에서 뺄 주)"""
    series = column["series"]
    weeks = sorted(series)
    median = column["median"]
    if column["term"] in AMBIGUOUS_TERMS:
        unreliable_reason = AMBIGUOUS_TERMS[column["term"]]
    elif median < MIN_TRENDS_MEDIAN:
        unreliable_reason = (
            f"중앙값 {r(median)} < {MIN_TRENDS_MEDIAN}: 지수 단위가 거칠어 흔들림이 부풀려짐"
        )
    else:
        unreliable_reason = None
    reliable = unreliable_reason is None
    windows = {y: year_window(weeks, y) for y in ALL_YEARS}
    # 연말 창 안의 모든 쇼핑 행사 주(흐름·흔들림에서 뺌)와 목업에 쓰는 행사 주(증가 측정)
    window_events = {
        y: weeks_with([*local_event_days, *bfcm_days(y)], windows[y]) for y in ALL_YEARS
    }
    chosen_weeks = {y: weeks_with(chosen["days"][y], windows[y]) for y in ALL_YEARS}

    out = {
        "source": f"{column['file']} ('{column['term']}')",
        "term": column["term"],
        "median_index": r(median),
        "reliable": reliable,
        "unreliable_reason": unreliable_reason,
        "windows": {
            str(y): {
                "week_starts": [w.isoformat() for w in windows[y]],
                "index": [series[w] for w in windows[y]],
                "event_positions": window_events[y],
                "chosen_event_positions": chosen_weeks[y],
            }
            for y in ALL_YEARS
        },
    }

    # 행사 주 증가: 행사 첫 주 ÷ 그 앞 4주 평균(행사 직전 1주 제외), 행사 뒤 4주도 같은 기준
    uplift = {}
    for y in ALL_YEARS:
        first = weeks.index(windows[y][chosen_weeks[y][0]])
        last = weeks.index(windows[y][chosen_weeks[y][-1]])
        pre = statistics.mean(
            series[weeks[j]] for j in range(first - 1 - PRE_EVENT_WEEKS, first - 1)
        )
        uplift[str(y)] = {
            "event_week_start": weeks[first].isoformat(),
            "event_week_vs_pre": r(series[weeks[first]] / pre) if pre else None,
            "post_weeks_vs_pre": (
                [r(series[weeks[last + k]] / pre) for k in range(1, POST_EVENT_WEEKS + 1)]
                if pre
                else None
            ),
        }
    out["event_uplift"] = uplift
    if not reliable:
        return out

    shapes = {
        y: event_free_shape(out["windows"][str(y)]["index"], window_events[y]) for y in ALL_YEARS
    }
    train = mean_shape([shapes[y] for y in TRAIN_YEARS])
    out["seasonal_shape_train"] = [r(x) for x in train]
    out["seasonal_shape"] = [r(x) for x in mean_shape(list(shapes.values()))]
    out["holdout_check"] = {
        "shape_mape_pct": r(mape_vs_actual(shapes[CHECK_YEAR], train)),
        "flat_mape_pct": r(mape_vs_actual(shapes[CHECK_YEAR], [1.0] * WEEKS)),
    }

    # 주간 흔들림: 각 주 ÷ 앞뒤 2주 평균 - 1 의 표준편차. 연말 창의 행사 주와 그 앞뒤 주는 뺀다.
    excluded = {
        windows[y][i + k]
        for y in ALL_YEARS
        for i in window_events[y]
        for k in (-1, 0, 1)
        if 0 <= i + k < WEEKS
    }
    residuals = []
    for i in range(NEIGHBOR_WEEKS, len(weeks) - NEIGHBOR_WEEKS):
        if weeks[i] in excluded:
            continue
        around = [series[weeks[j]] for j in range(i - NEIGHBOR_WEEKS, i + NEIGHBOR_WEEKS + 1)]
        around.pop(NEIGHBOR_WEEKS)
        residuals.append(series[weeks[i]] / statistics.mean(around) - 1)
    out["weekly_noise_sd"] = r(statistics.pstdev(residuals))
    out["weekly_noise_n"] = len(residuals)
    return out


def markets_metrics(data_dir: Path, names: dict[str, str], events: dict[str, list[dict]]) -> dict:
    columns = load_trends_columns(data_dir)
    markets = {}
    for iso3, country in sorted(names.items()):
        if iso3 == HOME_COUNTRY:
            continue
        country_events = events.get(iso3, [])
        chosen = choose_event(country_events)
        # 나라마다 한 번만 만든다(제품 유형 4가지가 같은 행사일을 쓴다)
        event_days = [d for e in country_events for d in days_between(e["start"], e["end"])]
        for product, info in PRODUCT_TYPES.items():
            column = pick_column(columns[(country, info["trends_position"])])
            markets[market_id(iso3, product)] = {
                "country_iso3": iso3,
                "country_name": country,
                "product_type": product,
                "product_type_name": info["name"],
                "event": {
                    "name": chosen["name"],
                    "local": chosen["local"],
                    "demo_days": [d.isoformat() for d in chosen["days"][DEMO_FIRST_MONDAY.year]],
                    "calendar_tier": chosen["tier"],
                },
                "trends": trends_metrics(column, chosen, event_days),
            }
    all_weeks = {w for cs in columns.values() for c in cs for w in c["series"]}
    reliable_sd = [
        m["trends"]["weekly_noise_sd"] for m in markets.values() if m["trends"]["reliable"]
    ]
    return {
        "attribution": "Source: Google Trends",
        "period_used": (
            f"{min(all_weeks).isoformat()}~{max(all_weeks).isoformat()} 주간(일요일 시작)"
        ),
        "rules": {
            "term": (
                f"영어·현지어 검색어 중 중앙값이 큰 쪽. 중앙값 {MIN_TRENDS_MEDIAN} 미만이거나 "
                "뜻이 섞이는 검색어(결과를 본 뒤 추가)는 흔들림·흐름 미사용"
            ),
            "event": (
                f"그 나라만의 쇼핑 행사가 시연 기간 {LOCAL_EVENT_LAST_WEEK}주차까지 시작하면 "
                "그 행사, "
                "없으면 블랙프라이데이~사이버먼데이 (팀 마케팅 캘린더)"
            ),
            "window": WINDOW_RULE,
            "shape": (
                f"연말 창의 쇼핑 행사 주를 앞뒤 주 사이 직선으로 바꾸고 {WEEKS}주 평균을 1로 나눔"
            ),
            "noise": (
                f"각 주 ÷ 앞뒤 {NEIGHBOR_WEEKS}주씩 평균 - 1 의 표준편차"
                "(연말 창 행사 주와 앞뒤 주 제외). "
                "검색 관심도 전체의 흔들림이라 한 상품 판매의 흔들림보다 작을 수 있음"
            ),
            "holdout": (
                f"{TRAIN_YEARS[0]}·{TRAIN_YEARS[1]}년 평균 흐름으로 {CHECK_YEAR}년 흐름을 "
                f"맞혀 본 {WEEKS}주 "
                "MAPE(주마다 |실제 - 예측| ÷ 실제의 평균). 비교 기준은 평평한 흐름"
            ),
        },
        "pooled_noise_sd": r(statistics.median(reliable_sd)),
        "pooled_noise_rule": (
            "검색량이 충분한 시장들의 주간 흔들림 중앙값(흔들림을 쓰지 않는 시장에 대신 씀)"
        ),
        "markets": markets,
    }


# ── Amazon 평점 ──


def rating_summary(rows: list[dict], filter_text: str) -> dict:
    stars = [float(row["stars"]) for row in rows]
    reviews = [float(row["reviews_field"]) for row in rows]
    return {
        "filter": filter_text,
        "products": len(rows),
        "stars_median": r(statistics.median(stars)),
        "stars_p10": r(quantile(stars, 0.1)),
        "stars_p90": r(quantile(stars, 0.9)),
        "reviews_median": r(statistics.median(reviews)),
        "reviews_p25": r(quantile(reviews, 0.25)),
    }


def amazon_metrics(data_dir: Path, country_names: dict[str, str]) -> dict:
    """시장(나라 × 제품 유형)마다 평균 별점 분포. 상품이 적은 시장은 뺀다."""
    groups: dict[str, list[dict]] = {}
    for row in read_csv(data_dir / AMAZON_FILE):
        iso3 = AMAZON_MARKETS.get(row["market"])
        if iso3 is None or float(row["reviews_field"] or 0) < MIN_REVIEWS:
            continue
        for product, info in PRODUCT_TYPES.items():
            if row["category_candidate"] == info["name"]:
                groups.setdefault(market_id(iso3, product), []).append(row)
    markets = {}
    for mid, rows in sorted(groups.items()):
        if len(rows) < MIN_RATING_PRODUCTS:
            continue
        iso3, product = mid.split("_")
        filter_text = (
            f"{country_names[iso3]}, {PRODUCT_TYPES[product]['name']} 후보, "
            f"리뷰 {MIN_REVIEWS}개 이상"
        )
        markets[mid] = rating_summary(rows, filter_text)
    return {
        "source": f"{AMAZON_FILE} — Kaggle asaniczka Amazon Products 2023 (ODC-By 1.0)",
        "license_note": (
            "미국판·영국판(asaniczka/amazon-uk-products-dataset-2023) 모두 Kaggle 데이터셋 "
            "정보에서 ODC-By 확인(2026-12-21). 상품 정보·별점 자체의 권리는 별도라 가공 지표만 씀"
        ),
        "rule": (
            f"시장(나라 × 제품 유형)마다 리뷰 {MIN_REVIEWS}개 이상 상품의 평균 별점 분포. "
            f"상품 {MIN_RATING_PRODUCTS}개 미만이거나 자료가 없는 시장은 기준 시장 값을 씀"
        ),
        "markets": markets,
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
    names, events = load_calendar(data_dir)  # 나라 이름은 Trends·Amazon 시장이 함께 쓴다
    return {
        "dataset": "radar_calibration",
        "notice": "팀 수집 자료(2023~2026)에서 뽑은 가공 지표. 원본 행은 포함하지 않음",
        "data_dir_hint": "공유 폴더 '데이터 수집' (저장소 밖)",
        "reference_market": market_id(*REFERENCE_MARKET),
        "trends": markets_metrics(data_dir, names, events),
        "amazon_rating": amazon_metrics(data_dir, names),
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
