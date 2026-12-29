"""시장 API(TL-06 · TL-07)의 응답을 화면 계산에 쓰는 모양으로 묶는다.

API가 준 값을 고치거나 채우지 않는다. 비교에 필요한 달이나 순위가 비어 있으면 일부만
보여 주지 않고 MarketUnavailable로 알린다.
"""

import logging
import math
import threading
from dataclasses import dataclass
from datetime import datetime
from functools import cached_property

from ai_gateway.client import AiServerError, read_reference
from django.core.cache import cache

from .catalog import COUNTRIES, COUNTRY_ISO3, HOME_COUNTRY, PRODUCTS

logger = logging.getLogger(__name__)

OVERVIEW_PATH = "/api/market/overview"
# 연산 서버는 켤 때 DB를 한 번 읽으므로 값이 자주 바뀌지 않는다.
CACHE_KEY = "market:data"
CACHE_SECONDS = 600
# 서버가 멈췄을 때 방문자마다 다시 부르며 기다리지 않게, 실패도 잠깐 기억한다.
FAILED_KEY = "market:failed"
FAILED_SECONDS = 10
SHOWN_MONTHS = 6
RECENT_MONTHS = 3
FORECAST_MONTHS = 3
TOP_COUNTRIES = 5
EXPORT_UNIT = "usd_k"  # 천 달러
MAX_INTEREST = 100  # 가장 많이 검색된 주가 100점
LANGUAGES = {"local": "현지어", "en": "영어"}

_lock = threading.Lock()


class MarketUnavailable(Exception):
    pass


@dataclass(frozen=True)
class Interest:
    keyword: str
    scores: list[float]
    average: float
    rank: int


@dataclass(frozen=True)
class Forecast:
    month: str
    value: float
    low: float | None
    high: float | None


@dataclass(frozen=True)
class Market:
    # 수출 비교 대상이 아닌 나라(한국)는 None이다.
    exports: list[float] | None
    growth: float | None
    forecast: list[Forecast]
    keyword_language: str
    # 검색 관심도가 높은 제품부터
    interest: dict[str, Interest]
    # 피부 고민별로 14개국 평균의 몇 배인지. 큰 값부터
    needs: dict[str, float]


@dataclass(frozen=True)
class MarketData:
    markets: dict[str, Market]
    total_growth: float
    export_months: list[str]
    interest_months: list[str]
    needs_period: str
    # 수출액에 들어 있지 않은 제품 유형
    excluded_products: list[str]
    sources: list[str]

    @cached_property
    def export_totals(self) -> dict[str, float]:
        return {code: sum(m.exports) for code, m in self.markets.items() if m.exports}

    @cached_property
    def by_size(self) -> list[str]:
        return sorted(self.export_totals, key=self.export_totals.get, reverse=True)

    @property
    def top5(self) -> list[str]:
        return self.by_size[:TOP_COUNTRIES]

    @cached_property
    def top5_by_growth(self) -> list[str]:
        return sorted(self.top5, key=lambda code: self.markets[code].growth, reverse=True)


def load_market() -> MarketData:
    if data := cache.get(CACHE_KEY):
        return data
    # 여러 명이 함께 열어도 한 명만 부르고 나머지는 그 결과를 쓴다.
    with _lock:
        if data := cache.get(CACHE_KEY):
            return data
        if cache.get(FAILED_KEY):
            raise MarketUnavailable
        try:
            data = _fetch()
        except MarketUnavailable:
            cache.set(FAILED_KEY, True, FAILED_SECONDS)
            raise
        cache.set(CACHE_KEY, data, CACHE_SECONDS)
        return data


def _fetch() -> MarketData:
    try:
        return build_market(read_reference(OVERVIEW_PATH))
    except AiServerError as exc:
        raise MarketUnavailable from exc
    except (KeyError, TypeError, ValueError) as exc:
        logger.error("시장 자료를 화면에 쓸 수 없습니다: %r", exc)
        raise MarketUnavailable from exc


def _same(values: list, label: str):
    """나라끼리 나란히 보여 주므로 기간이 모두 같아야 한다."""
    if not values or any(value != values[0] for value in values):
        raise ValueError(f"{label}이 비었거나 나라마다 다릅니다")
    return values[0]


def _number(value, label: str, low: float = -math.inf, high: float = math.inf) -> float:
    if not isinstance(value, int | float) or not math.isfinite(value):
        raise ValueError(f"{label}이 비었거나 숫자가 아닙니다")
    if not low <= value <= high:
        raise ValueError(f"{label}이 나올 수 없는 값입니다: {value}")
    return value


def _in_a_row(months: list[str]) -> bool:
    """2026-11, 2026-12, 2027-01처럼 빠진 달 없이 이어지는지."""
    dates = [datetime.strptime(month, "%Y-%m") for month in months]
    numbers = [date.year * 12 + date.month for date in dates]
    return numbers == list(range(numbers[0], numbers[0] + len(numbers)))


def _last_months(
    rows: list[dict], label: str, high: float = math.inf
) -> tuple[list[str], list[float]]:
    rows = rows[-SHOWN_MONTHS:]
    months = [row["month"] for row in rows]
    if len(rows) < SHOWN_MONTHS or not _in_a_row(months):
        raise ValueError(f"{label}이 {SHOWN_MONTHS}개월보다 짧거나 빠진 달이 있습니다")
    return months, [_number(row["value"], label, 0, high) for row in rows]


def _forecast(section: dict, last_month: str, label: str) -> list[Forecast]:
    """실적 다음 달부터 이어지는 예측. 화면 설명과 맞지 않으면 예측만 빼고 실적은 보여 준다."""
    rows = [row for row in section["rows"] if row["pred"] is not None]
    if not rows:
        return []
    if section["unit"] != EXPORT_UNIT:
        raise ValueError(f"{label} 단위가 {EXPORT_UNIT}가 아닙니다")
    months = [row["month"] for row in rows]
    if len(rows) != FORECAST_MONTHS or not _in_a_row([last_month, *months]):
        logger.warning("%s의 달이 실적과 이어지지 않아 뺍니다", label)
        return []
    forecast = []
    for row in rows:
        value, low, high = _number(row["pred"], label, 0), row["pred_low"], row["pred_high"]
        forecast.append(
            Forecast(
                month=row["month"],
                value=value,
                # 구간 없이 적재한 예측은 비어 있을 수 있다.
                low=None if low is None else _number(low, f"{label} 하한", 0, value),
                high=None if high is None else _number(high, f"{label} 상한", value),
            )
        )
    # 화면은 "매달 약 얼마"라고 하나만 보여 준다. 예측 방식이 바뀌면 문구도 고쳐야 한다.
    if len({item.value for item in forecast}) > 1:
        logger.warning("%s이 달마다 달라 뺍니다", label)
        return []
    return forecast


def _needs(section: dict) -> dict[str, float]:
    items = section["items"] if section["status"] == "available" else []
    return {
        item["need"]: _number(item["ratio_to_average"], "피부 고민 배수", 0)
        for item in items
        if item["ratio_to_average"] is not None
    }


def build_market(overview: dict) -> MarketData:
    comparison = overview["comparison"]
    exports = comparison["exports"]
    if exports["unit"] != EXPORT_UNIT:
        raise ValueError(f"수출액 단위가 {EXPORT_UNIT}가 아닙니다")
    compared = {item["country"]: item for item in exports["countries"]}
    markets, export_months, interest_months, sources = {}, [], [], exports["sources"]
    for code in COUNTRIES:
        iso3, country = COUNTRY_ISO3[code], overview["countries"][code]
        indicator = country["indicators"]
        if {indicator["country"], country["exports"]["country"]} != {iso3}:
            raise ValueError(f"{code} 자리에 다른 나라 자료가 있습니다")
        amounts = growth = None
        forecast = []
        if code != HOME_COUNTRY:
            export = compared[iso3]
            months, amounts = _last_months(export["months"], f"{code} 수출액")
            export_months.append(months)
            growth = _number(export["recent_3m_yoy_pct"], f"{code} 수출 증감률")
            forecast = _forecast(country["exports"], months[-1], f"{code} 수출 예측")

        search = indicator["search_interest"]
        groups = {group["keyword_language"]: group for group in search["groups"]}
        # 현지어 검색어를 조사한 나라는 현지어를 쓴다. 두 묶음은 기준이 달라 섞지 않는다.
        language = "local" if "local" in groups else "en"
        interest = {}
        for product in groups[language]["products"]:
            months, scores = _last_months(product["months"], f"{code} 검색 관심도", MAX_INTEREST)
            interest_months.append(months)
            interest[product["product_type"]] = Interest(
                keyword=product["keyword"],
                scores=scores,
                average=_number(
                    product["recent_3m_avg"], f"{code} 검색 관심도 평균", 0, MAX_INTEREST
                ),
                rank=_number(product["rank"], f"{code} 검색 관심도 순위", 1, len(PRODUCTS)),
            )
        if set(interest) != set(PRODUCTS):
            raise ValueError(f"{code} 검색 관심도에 없는 제품 유형이 있습니다")

        sources = [*sources, *search["sources"]]
        markets[code] = Market(
            exports=amounts,
            growth=growth,
            forecast=forecast,
            keyword_language=LANGUAGES[language],
            interest=interest,
            needs=_needs(indicator["needs"]),
        )
    excluded = exports["excluded_product_types"]
    if not set(excluded) <= set(PRODUCTS):
        raise ValueError("수출액에서 뺀 제품 유형을 알 수 없습니다")
    needs = comparison["needs"]
    return MarketData(
        markets=markets,
        total_growth=_number(exports["total"]["recent_3m_yoy_pct"], "전체 수출 증감률"),
        export_months=_same(export_months, "수출 기간"),
        interest_months=_same(interest_months, "검색 관심도 기간"),
        needs_period=(
            f"{needs['period_start']}~{needs['period_end']}년"
            if needs["status"] == "available"
            else ""
        ),
        excluded_products=excluded,
        # 나라마다 같은 출처가 반복되므로 한 번씩만 남긴다.
        sources=list(dict.fromkeys(source["attribution"] for source in sources)),
    )
