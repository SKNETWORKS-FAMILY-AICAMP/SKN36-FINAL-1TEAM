"""시장 API(TL-06 · TL-07) 응답을 흉내 낸 시험 자료. 모양은 backend/app/domains/market과 같다."""

from unittest.mock import patch

from django.core.cache import cache
from market.catalog import COUNTRIES, PRODUCTS

MONTHS = ["2026-06", "2026-07", "2026-08", "2026-09", "2026-10", "2026-11"]
FORECAST_MONTHS = ["2026-12", "2027-01", "2027-02"]
# 나라별 (최근 6개월 수출액, 최근 3개월 증감률). 없는 나라는 작은 값을 쓴다.
EXPORTS = {
    "US": ([98686, 111223, 95768, 119231, 122321, 135245], 52.9),
    "JP": ([29490, 29737, 37133, 38641, 33160, 37454], 50.3),
    "GB": ([16295, 24088, 22630, 20455, 20902, 20866], 173.8),
    "VN": ([13954, 14145, 12607, 13420, 12718, 12170], -2.2),
    "TH": ([6381, 5238, 6459, 8891, 6812, 6556], 39.2),
}
SMALL = ([1000] * 6, 10.0)
KOREA = "KR"


def _iso3(code):
    return f"{code}X"


def _months(values):
    return [{"month": month, "value": value} for month, value in zip(MONTHS, values, strict=True)]


def _search(language):
    scores = {"serum": 24, "toner": 8, "cream": 10, "cleanser": 0.8}
    products = [
        {
            "product_type": product,
            "keyword": f"{product}-{language}",
            "rank": rank,
            "recent_3m_avg": scores[product],
            # 앞선 달은 화면에 나오지 않아야 한다.
            "months": [{"month": "2026-05", "value": 99.0}]
            + _months([scores[product]] * 5 + [scores[product] + 2]),
        }
        for rank, product in enumerate(sorted(PRODUCTS, key=scores.get, reverse=True), 1)
    ]
    return {"keyword_language": language, "products": products}


def comparison():
    return {
        "exports": {
            "status": "available",
            "unit": "usd_k",
            "sources": [{"attribution": "출처: 관세청"}],
            "excluded_product_types": ["cleanser"],
            "total": {"recent_3m_yoy_pct": 47.3},
            "countries": [
                {
                    "country": _iso3(code),
                    "recent_3m_yoy_pct": EXPORTS.get(code, SMALL)[1],
                    "months": _months(EXPORTS.get(code, SMALL)[0]),
                }
                for code in COUNTRIES
                if code != KOREA
            ],
        },
        "needs": {"status": "available", "period_start": "2023", "period_end": "2026"},
    }


def indicators(code):
    groups = [_search("en")] + ([] if code == "US" else [_search("local")])
    needs = [("주름", 2.18), ("미백", 1.52), ("여드름", 1.38), ("보습", 0.34)]
    return {
        "country": _iso3(code),
        "search_interest": {"sources": [{"attribution": "출처: Google Trends"}], "groups": groups},
        "needs": {
            "status": "available",
            "items": [{"need": need, "ratio_to_average": ratio} for need, ratio in needs],
        },
    }


def series(code):
    amounts = EXPORTS.get(code, SMALL)[0]
    rows = [{"month": item["month"], "pred": None} for item in _months(amounts)]
    average = sum(amounts[-3:]) / 3
    rows += [
        {"month": month, "pred": average, "pred_low": average * 0.8, "pred_high": average * 1.4}
        for month in FORECAST_MONTHS
    ]
    return {"rows": [] if code == KOREA else rows}


def responses():
    """주소별 응답. 시험에서 일부를 바꿔 쓴다."""
    found = {"/api/market/indicators": comparison()}
    for code in COUNTRIES:
        found[f"/api/market/indicators/{code}"] = indicators(code)
        found[f"/api/market/exports/{code}"] = series(code)
    return found


class MarketApiMixin:
    """시장 API 대신 self.found의 응답을 준다. 시험마다 고쳐 쓸 수 있다."""

    def setUp(self):
        super().setUp()
        cache.clear()
        self.addCleanup(cache.clear)
        self.found = responses()
        patcher = patch(
            "market.source.read_reference",
            side_effect=lambda paths: [self.found[path] for path in paths],
        )
        self.read = patcher.start()
        self.addCleanup(patcher.stop)
