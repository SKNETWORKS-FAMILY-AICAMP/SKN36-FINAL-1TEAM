"""시장 API(TL-06 · TL-07)의 응답을 화면 계산에 쓰는 모양으로 묶는다.

API가 준 값을 고치거나 채우지 않는다. 비교에 필요한 달이나 순위가 비어 있으면 일부만
보여 주지 않고 MarketUnavailable로 알린다.
"""

import logging
from dataclasses import dataclass
from functools import cached_property

from ai_gateway.client import AiServerError, read_reference
from django.core.cache import cache

from .catalog import COUNTRIES, PRODUCTS

logger = logging.getLogger(__name__)

# 연산 서버는 켤 때 DB를 한 번 읽으므로 값이 자주 바뀌지 않는다.
CACHE_KEY = "market:data"
CACHE_SECONDS = 600
SHOWN_MONTHS = 6
RECENT_MONTHS = 3
EXPORT_UNIT = "usd_k"  # 천 달러
LANGUAGES = {"local": "현지어", "en": "영어"}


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
        return self.by_size[:5]

    @cached_property
    def top5_by_growth(self) -> list[str]:
        return sorted(self.top5, key=lambda code: self.markets[code].growth, reverse=True)


def load_market() -> MarketData:
    data = cache.get(CACHE_KEY)
    if data is None:
        data = _fetch()
        cache.set(CACHE_KEY, data, CACHE_SECONDS)
    return data


def _fetch() -> MarketData:
    codes = list(COUNTRIES)
    paths = [f"/api/market/{kind}/{code}" for kind in ("indicators", "exports") for code in codes]
    try:
        comparison, *found = read_reference(["/api/market/indicators", *paths])
        indicators = dict(zip(codes, found[: len(codes)], strict=True))
        series = dict(zip(codes, found[len(codes) :], strict=True))
        return build_market(comparison, indicators, series)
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


def _last_months(rows: list[dict], label: str) -> list[dict]:
    if len(rows) < SHOWN_MONTHS:
        raise ValueError(f"{label}이 {SHOWN_MONTHS}개월보다 짧습니다")
    return rows[-SHOWN_MONTHS:]


def _needs(section: dict) -> dict[str, float]:
    items = section["items"] if section["status"] == "available" else []
    return {
        item["need"]: item["ratio_to_average"]
        for item in items
        if item["ratio_to_average"] is not None
    }


def build_market(
    comparison: dict, indicators: dict[str, dict], series: dict[str, dict]
) -> MarketData:
    """comparison은 여러 나라 비교, indicators와 series는 국가별 지표와 수출 예측 응답이다."""
    exports = comparison["exports"]
    if exports["unit"] != EXPORT_UNIT:
        raise ValueError(f"수출액 단위가 {EXPORT_UNIT}가 아닙니다")
    compared = {item["country"]: item for item in exports["countries"]}
    markets, export_months, interest_months, sources = {}, [], [], exports["sources"]
    for code, indicator in indicators.items():
        amounts = growth = None
        # 응답의 국가 코드는 3글자라, 같은 응답에 든 코드로 비교 자료와 잇는다.
        if export := compared.get(indicator["country"]):
            months = _last_months(export["months"], f"{code} 수출액")
            export_months.append([item["month"] for item in months])
            amounts, growth = [item["value"] for item in months], export["recent_3m_yoy_pct"]
            if growth is None:
                raise ValueError(f"{code} 수출 증감률이 비었습니다")

        search = indicator["search_interest"]
        groups = {group["keyword_language"]: group for group in search["groups"]}
        # 현지어 검색어를 조사한 나라는 현지어를 쓴다. 두 묶음은 기준이 달라 섞지 않는다.
        language = "local" if "local" in groups else "en"
        interest = {}
        for product in groups[language]["products"]:
            months = _last_months(product["months"], f"{code} 검색 관심도")
            interest_months.append([item["month"] for item in months])
            if product["rank"] is None:
                raise ValueError(f"{code} 검색 관심도 순위가 비었습니다")
            interest[product["product_type"]] = Interest(
                keyword=product["keyword"],
                scores=[item["value"] for item in months],
                average=product["recent_3m_avg"],
                rank=product["rank"],
            )
        if set(interest) != set(PRODUCTS):
            raise ValueError(f"{code} 검색 관심도에 없는 제품 유형이 있습니다")

        sources = [*sources, *search["sources"]]
        markets[code] = Market(
            exports=amounts,
            growth=growth,
            forecast=[
                Forecast(row["month"], row["pred"], row["pred_low"], row["pred_high"])
                for row in series[code]["rows"]
                if row["pred"] is not None
            ],
            keyword_language=LANGUAGES[language],
            interest=interest,
            needs=_needs(indicator["needs"]),
        )
    total_growth = exports["total"]["recent_3m_yoy_pct"]
    if total_growth is None:
        raise ValueError("전체 수출 증감률이 비었습니다")
    needs = comparison["needs"]
    return MarketData(
        markets=markets,
        total_growth=total_growth,
        export_months=_same(export_months, "수출 기간"),
        interest_months=_same(interest_months, "검색 관심도 기간"),
        needs_period=(
            f"{needs['period_start']}~{needs['period_end']}년"
            if needs["status"] == "available"
            else ""
        ),
        excluded_products=exports["excluded_product_types"],
        # 나라마다 같은 출처가 반복되므로 한 번씩만 남긴다.
        sources=list(dict.fromkeys(source["attribution"] for source in sources)),
    )
