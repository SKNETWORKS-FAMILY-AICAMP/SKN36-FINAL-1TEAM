"""시장 수치를 화면에 보여 줄 문구와 그래프 좌표로 바꾼다. 저장하지 않는다."""

from .catalog import COUNTRIES, PRODUCTS
from .source import MAX_INTEREST, RECENT_MONTHS, MarketData

PRODUCT_COLORS = {
    "serum": "#b6b2d5",
    "toner": "#e2a6c1",
    "cream": "#b2d0de",
    "cleanser": "#b5d4c5",
}
RANK_COLORS = ["#b6b2d5", "#e2a6c1", "#b2d0de", "#b5d4c5", "#d7c6e2"]
# 지도 표시 위치: 경도, 위도, 깃발을 옮길 거리(x, y)
MAP_POSITIONS = {
    "US": (-98, 38, 0, 0),
    "MX": (-102, 23, 0, 4),
    "GB": (-2, 54, -20, -18),
    "FR": (2, 46, -22, 6),
    "ES": (-4, 40, -27, 28),
    "DE": (10, 51, 20, -12),
    "IT": (12, 42, 24, 17),
    "KR": (128, 36, -14, -18),
    "JP": (138, 37, 15, -1),
    "TH": (101, 15, -24, -9),
    "VN": (108, 16, 8, -24),
    "PH": (122, 12, 27, 3),
    "MY": (102, 4, -27, 12),
    "SG": (104, 1, 0, 36),
    "ID": (116, -3, 23, 19),
}


def _round(value):
    return int(value + 0.5)


def money(thousand_usd, unit=" 달러"):
    man = _round(thousand_usd / 10)
    if man < 10000:
        return f"{man:,}만{unit}"
    return f"{man / 10000:.2f}".rstrip("0").rstrip(".") + f"억{unit}"


def money_full(thousand_usd):
    eok, man = divmod(_round(thousand_usd / 10), 10000)
    parts = [f"{eok}억" if eok else "", f"{man:,}만" if man or not eok else ""]
    return " ".join(part for part in parts if part) + " 달러"


def percent(value):
    return f"{'+' if value >= 0 else '−'}{abs(value):.1f}%"


def points(value):
    return "1점 미만" if value < 1 else f"{_round(value)}점"


def month_label(month):
    """2026-11 → 11월"""
    return f"{int(month[5:])}월"


def month_text(month):
    """2026-11 → 26년 11월"""
    return f"{month[2:4]}년 {month_label(month)}"


def span_text(months):
    """26년 6~11월. 해가 바뀌면 25년 12월~26년 5월."""
    first, last = months[0], months[-1]
    if first[:4] == last[:4]:
        return f"{first[2:4]}년 {int(first[5:])}~{month_label(last)}"
    return f"{month_text(first)}~{month_text(last)}"


def periods(data: MarketData):
    """화면 곳곳에 적는 자료 기간."""
    return {
        "exports": span_text(data.export_months),
        "interest": span_text(data.interest_months),
        "interest_last": month_text(data.interest_months[-1]),
        "interest_recent": span_text(data.interest_months[-RECENT_MONTHS:]),
        "needs": data.needs_period,
    }


def flag(code):
    return f"img/flags/{code.lower() or 'all'}.svg"


def product_ranking(market):
    """한 나라 안에서 최근 3개월 평균 검색 관심도가 높은 제품 순서. 순서는 시장 API가 정한다."""
    return [
        {
            "code": product,
            "name": PRODUCTS[product],
            "average": interest.average,
            "points": points(interest.average),
            "color": PRODUCT_COLORS[product],
        }
        for product, interest in market.interest.items()
    ]


def _needs(market, widest):
    return [
        {"name": need, "width": f"{ratio / widest * 100:.1f}", "value": f"{ratio:.1f}배"}
        for need, ratio in market.needs.items()
    ]


def _country(data, code):
    market = data.markets[code]
    ranking = product_ranking(market)
    return {
        "code": code,
        "name": COUNTRIES[code],
        "flag": flag(code),
        "note": "한국에서 해당 국가로의 수출"
        if market.exports
        else "수출 비교 대상이 아니에요. 검색 관심도는 볼 수 있어요.",
        "amount": money(data.export_totals[code]) if market.exports else None,
        "growth": percent(market.growth) if market.exports else None,
        "falling": (market.growth or 0) < 0,
        "ranking": ranking,
        "top": ranking[0],
    }


def _marker(code):
    lon, lat, dx, dy = MAP_POSITIONS[code]
    x, y = (lon + 180) * 1000 / 360, (84 - lat) * 415 / 143
    px, py = x + dx, y + dy
    names = ("x", "y", "px", "py", "left", "top")
    values = (x, y, px, py, px - 15.5, py - 15.5)
    # 숫자를 문자열로 바꿔 두면 언어 설정과 상관없이 SVG 좌표로 쓸 수 있다.
    position = {name: f"{value:.1f}" for name, value in zip(names, values, strict=True)}
    return position | {"code": code, "name": COUNTRIES[code], "flag": flag(code)}


def dashboard(data: MarketData):
    """국가를 고르기 전에도 보이는 시장 비교 자료."""
    totals = data.export_totals
    largest = totals[data.top5[0]] or 1
    # 막대 길이를 나라끼리 비교할 수 있게 모든 나라에서 가장 큰 배수를 기준으로 한다.
    widest = max((r for m in data.markets.values() for r in m.needs.values()), default=1)
    without_exports = [code for code in data.markets if code not in totals]
    countries = {code: _country(data, code) for code in [*data.by_size, *without_exports]}
    return {
        "periods": periods(data),
        "sources": data.sources,
        "compared_count": len(totals),
        "countries": [
            country | {"needs": _needs(data.markets[code], widest)}
            for code, country in countries.items()
        ],
        "total": {
            "code": "",
            "name": "전체 국가",
            "note": f"분석 대상 {len(totals)}개국 합계",
            "amount": money(sum(totals.values())),
            "growth": percent(data.total_growth),
            "falling": data.total_growth < 0,
        },
        "markers": [_marker(code) for code in MAP_POSITIONS],
        "top_exports": [
            countries[code] | {"width": f"{totals[code] / largest * 100:.1f}", "color": color}
            for code, color in zip(data.top5, RANK_COLORS, strict=True)
        ],
    }


def _chart(labels, values, forecast, top, tick_label, tips):
    """꺾은선 그래프의 SVG 좌표. 가로 1000, 세로 300 안에 그린다."""
    left, right, high, low = 46, 982, 40, 254
    step = (right - left) / (len(labels) - 1)
    dots = [
        (left + i * step, low - value / top * (low - high))
        for i, value in enumerate([*values, *forecast])
    ]

    def curve(start, end):
        parts = [f"M{dots[start][0]:.1f} {dots[start][1]:.1f}"]
        for i in range(start, end):
            before, a, b, after = (
                dots[max(i - 1, start)],
                dots[i],
                dots[i + 1],
                dots[min(i + 2, end)],
            )
            control = [
                a[0] + (b[0] - before[0]) / 6,
                a[1] + (b[1] - before[1]) / 6,
                b[0] - (after[0] - a[0]) / 6,
                b[1] - (after[1] - a[1]) / 6,
                *b,
            ]
            parts.append("C" + " ".join(f"{n:.1f}" for n in control))
        return " ".join(parts)

    last = len(values) - 1
    line = curve(0, last)
    return {
        "line": line,
        "area": f"{line} L{dots[last][0]:.1f} {low} L{left} {low}Z",
        "forecast": curve(last, len(dots) - 1) if forecast else "",
        "ticks": [
            {
                "y": f"{low - i / 4 * (low - high):.1f}",
                "text_y": f"{low - i / 4 * (low - high) + 4:.1f}",
                "label": tick_label(top * i / 4),
            }
            for i in range(5)
        ],
        "points": [
            {"x": f"{x:.1f}", "y": f"{y:.1f}", "label": label, "tip": tip, "current": i == last}
            for i, ((x, y), label, tip) in enumerate(zip(dots, labels, tips, strict=True))
        ],
    }


def _nice_top(values):
    """눈금 네 칸이 읽기 쉬운 숫자가 되도록 그래프의 최댓값을 정한다."""
    unit = 1
    while True:
        for base in (1, 2, 2.5, 5):
            if base * unit * 4 >= max(values):
                return base * unit * 4
        unit *= 10


def _evidence(data, code, product):
    market = data.markets[code]
    interest = market.interest[product]
    exports = market.exports
    flow = "수출 흐름 확인 필요"
    if exports:
        flow = (
            f"최근 6개월 {money(exports[0])} → {money(exports[-1])}"
            f" · 최근 3개월 전년 동기 대비 {percent(market.growth)}"
        )
        if product in data.excluded_products:
            flow += f" · 이 금액에 {PRODUCTS[product]} 수출은 들어 있지 않아요"
    return {
        "name": f"{COUNTRIES[code]} · {PRODUCTS[product]}",
        "flow": flow,
        "interest": f"{PRODUCTS[product]} 검색 관심도 {points(interest.average)}"
        f" · 해당 국가 내 {interest.rank}위",
    }


def _recommendation(data, country, product):
    """정해진 규칙으로 고른 검토 후보. 성공 가능성을 예측한 값이 아니다."""
    best = data.top5_by_growth[0]
    top_product = next(iter(data.markets[best].interest))
    same = (country, product) == (best, top_product)
    if same:
        reason = (
            "현재 선택과 추천 조합이 동일해요. 수출과 현지 검색 관심도 근거를 확인한 뒤 "
            "제품화 검토를 진행하세요."
        )
    elif country == best:
        reason = "같은 국가 내 검색 관심도 1위 제품을 대안으로 제안해요."
    else:
        reason = (
            "대안 국가는 수출 규모 상위 5개국 중 최근 3개월 성장률이 가장 높은 국가로, "
            "해당 국가 내 검색 관심도 상위 제품을 함께 검토하는 후보예요."
        )
    return {
        "same": same,
        "summary": "선택한 조합에 대해 수출과 현지 관심도 근거를 모두 검토할 수 있어요."
        if data.markets[country].exports
        else "현재 선택을 우선 검토하되, 부족한 수출 자료는 추가 확인이 필요해요.",
        "current": _evidence(data, country, product),
        "alternative": None if same else _evidence(data, best, top_product),
        "reason": reason,
        "best_country": COUNTRIES[best],
    }


def _forecast_range(forecast):
    """예측 구간과 함께 보여 주기로 한 안내. 구간 없이 적재한 예측이면 비운다."""
    if any(item.low is None or item.high is None for item in forecast):
        return ""
    ranges = ", ".join(
        f"{month_label(item.month)} {money(item.low, '')}~{money(item.high)}" for item in forecast
    )
    return (
        f"예상 범위: {ranges} · 과거 예측 오차의 10~90% 범위이며, "
        "앞으로의 실적이 이 안에 들 확률은 확인되지 않았습니다."
    )


def analyze(data: MarketData, country, product):
    """국가 · 제품 하나를 골랐을 때의 분석 결과."""
    market = data.markets[country]
    name = COUNTRIES[country]
    keyword, scores = market.interest[product].keyword, market.interest[product].scores
    before, last = data.interest_months[-2:]
    change = _round(abs(scores[-1] - scores[-2]))
    direction = "상승" if scores[-1] > scores[-2] else "하락"
    result = {
        "interest_points": points(scores[-1]),
        "interest_chart": _chart(
            [month_label(month) for month in data.interest_months],
            scores,
            [],
            MAX_INTEREST,
            lambda v: f"{v:.0f}",
            [points(v) for v in scores],
        ),
        "interest_caption": f"{month_text(last)} {points(scores[-1])} · "
        + (
            f"{month_label(before)}보다 {change}점 {direction}"
            if change
            else f"{month_label(before)}과 비슷"
        )
        + f' · 검색어 "{keyword}" ({market.keyword_language})'
        " · 같은 나라 안에서만 비교 (가장 많이 검색된 주 = 100점)",
        "ranking": product_ranking(market),
        "recommendation": _recommendation(data, country, product),
        "needs": " · ".join(
            f"{need} {ratio:.1f}배" for need, ratio in list(market.needs.items())[:3]
        ),
    }

    top5 = data.top5
    compared = data.top5_by_growth + ([country] if market.exports and country not in top5 else [])
    growth = {code: data.markets[code].growth for code in compared}
    # 모두 줄었으면 막대를 그리지 않는다.
    widest = max(*growth.values(), 0) or 1
    result["growth"] = [
        {
            "name": COUNTRIES[code] + ("" if code in top5 else " *"),
            "width": f"{max(growth[code], 0) / widest * 100:.1f}",
            "value": percent(growth[code]),
            "selected": code == country,
        }
        for code in compared
    ]
    result["growth_extra"] = len(compared) > len(top5)

    exports = market.exports
    forecast = [item.value for item in market.forecast]
    forecast_months = [item.month for item in market.forecast]
    if exports:
        outlook = ""
        # 첫 달이 0이면 몇 % 바뀌었는지 계산할 수 없다.
        change = f" ({percent((exports[-1] / exports[0] - 1) * 100)})" if exports[0] else ""
        if forecast:
            # 공식 예측은 최근 3개월 평균이라 세 달의 값이 같다.
            outlook = f" · 앞으로 {len(forecast)}개월 매달 약 {money_full(forecast[0])} 예상"
        result |= {
            "export_total": money(data.export_totals[country]),
            "export_forecast": money(forecast[0]) if forecast else None,
            "export_range": _forecast_range(market.forecast) if forecast else "",
            "export_excluded": PRODUCTS[product] if product in data.excluded_products else "",
            "export_chart": _chart(
                [month_label(month) for month in [*data.export_months, *forecast_months]],
                exports,
                forecast,
                _nice_top([*exports, *forecast]),
                lambda v: money(v, "") if v else "0",
                [money(v, "") for v in exports] + [f"예상 {money(v, '')}" for v in forecast],
            ),
            "export_caption": f"최근 6개월 약 {money_full(exports[0])} → 약 "
            f"{money_full(exports[-1])}{change}{outlook}"
            f" · {name} 전체 수출금액이며 특정 제품의 판매량이 아니에요",
        }
    return result
