"""국가별 시장 지표 묶음(TL-06)을 만든다: 수출 증감률, 검색 관심도, 피부 고민, 판매 비중, 가격대."""

from collections import defaultdict
from datetime import date, timedelta
from typing import Literal

from pydantic import BaseModel

from backend.app.domains.market.exports import ISO2_TO_ISO3, Source, add_months, sources_by_id
from backend.app.domains.market.source import ExportRows, IndicatorRows

ProductType = Literal["serum", "toner", "cream", "cleanser"]
Status = Literal["available", "unavailable"]
PriceReliability = Literal["usable", "few_products", "one_shop", "insufficient"]
ReviewReliability = Literal["usable", "insufficient"]

# 피부 고민의 평균은 시장 분석 14개국으로 낸다(한국은 수출 대상국이 아니어서 뺀다).
MARKET_COUNTRIES = frozenset(ISO2_TO_ISO3.values()) - {"KOR"}
# 응답의 recent_3m_*, recent_12m_*가 뜻하는 달 수
RECENT_MONTHS = 3
YEAR_MONTHS = 12
LANGUAGES = {"trends/영어/": "en", "trends/현지어/": "local"}
BEAUTY_GROUP = "FastMoss 뷰티 상위10 카테고리 판매량 비중"
SKINCARE_GROUP = "FastMoss 스킨케어 상위50 제품 판매량 비중"
# price_bands.status → 응답 값
PRICE_RELIABILITY: dict[str, PriceReliability] = {
    "사용 가능": "usable",
    "참고(상품 적음)": "few_products",
    "참고(상점 치우침)": "one_shop",
    "자료 부족": "insufficient",
}
REVIEW_RELIABILITY: dict[str, ReviewReliability] = {
    "사용 가능": "usable",
    "데이터 부족": "insufficient",
}
# 한두 사람의 말이 대표처럼 보이지 않게, 언급이 이보다 적은 주제는 주지 않는다.
# 집계 코드(20_review_topics.py)의 기준과 같다.
MIN_MENTIONS = 5
# 제품이 아니라 판매 과정의 평가라 제품 주제와 섞지 않는다.
DELIVERY_TOPIC = "배송·포장·판매자"
# 수출액은 HS 3304991000(기초화장품)이다. 클렌저는 HS 3401300000이라 들어 있지 않다.
EXPORT_EXCLUDED_TYPES: tuple[ProductType, ...] = ("cleanser",)


class Section(BaseModel):
    """지표마다 기간·단위·출처를 함께 준다. 자료가 없으면 unavailable이고 값은 비운다."""

    status: Status = "unavailable"
    unit: str | None = None
    period_start: str | None = None
    period_end: str | None = None
    sources: list[Source] = []


class ExportValue(BaseModel):
    month: str
    value: float
    # 전년 같은 달 대비 증감률(%). 전년 값이 없거나 0이면 None
    yoy_pct: float | None = None


class ExportSection(Section):
    # 이 수출액에 들어 있지 않은 제품 유형. 그 유형의 시장 근거로 쓰지 않는다.
    excluded_product_types: list[ProductType] = []
    recent_12m_total: float | None = None
    # 최근 3개월 합계 ÷ 전년 같은 3개월 합계 - 1 (%)
    recent_3m_yoy_pct: float | None = None
    months: list[ExportValue] = []


class InterestValue(BaseModel):
    month: str
    value: float


class ProductInterest(BaseModel):
    product_type: ProductType
    keyword: str
    # 같은 검색어 묶음의 4개 제품 유형 안에서 최근 3개월 평균 순위.
    # 한 유형이라도 최근 3개월이 비면 순위가 틀릴 수 있어 묶음 전체가 None
    rank: int | None = None
    # 최근 3개월 중 빈 달이 있으면 None
    recent_3m_avg: float | None = None
    # 전년 같은 3개월과의 차이(점). 지수라서 %로 나타내지 않는다.
    yoy_change_points: float | None = None
    months: list[InterestValue]


class InterestGroup(BaseModel):
    """0~100 기준이 같은 묶음. 묶음이나 나라가 다르면 값을 비교하지 않는다."""

    keyword_language: Literal["en", "local"]
    products: list[ProductInterest]


class InterestSection(Section):
    groups: list[InterestGroup] = []


class Need(BaseModel):
    need: str
    # 같은 피부 고민 안에서만 나라끼리 비교할 수 있는 지수
    value: float
    # 14개국 평균을 1로 본 배수
    ratio_to_average: float | None = None


class NeedSection(Section):
    items: list[Need] = []


class Share(BaseModel):
    name: str
    share_pct: float


class ShareSection(Section):
    # 매출이 아니라 판매량 기준이다. 두 비중은 분모가 달라 서로 비교하거나 더하지 않는다.
    beauty_top10_categories: list[Share] = []
    skincare_top50_product_types: list[Share] = []


class PriceBand(BaseModel):
    """TikTok Shop 인기 상품의 실제 판매 가격대. 그 나라 전체 시장 가격이 아니다."""

    product_type: ProductType
    # usable만 가격대 근거로 쓴다. few_products·one_shop은 참고용, insufficient는 가격이 없다.
    reliability: PriceReliability
    price_low: float | None = None
    price_mid: float | None = None
    price_high: float | None = None
    product_count: int
    shop_count: int


class PriceSection(Section):
    # unit은 현지 통화다. 용량을 맞추지 않아 나라끼리 비교하지 않는다.
    items: list[PriceBand] = []


class ReviewTopic(BaseModel):
    topic: str
    text_count: int
    share_pct: float


class ProductReviews(BaseModel):
    """TikTok Shop 리뷰를 주제로 나눠 센 값. 원문은 주지 않는다."""

    product_type: ProductType
    # insufficient면 주제를 비운다.
    reliability: ReviewReliability
    # 비율의 분모
    text_count: int
    product_count: int
    # 높으면 시장 전체보다 그 상품 하나의 평가에 가깝다.
    top_product_pct: float
    # 많이 언급된 순서. 한 글이 여러 주제에 들어가므로 더해도 100이 아니다.
    praise: list[ReviewTopic] = []
    complaint: list[ReviewTopic] = []


class ReviewSection(Section):
    # 기간은 그 나라에서 센 리뷰의 첫 날짜와 마지막 날짜(YYYY-MM-DD)다.
    items: list[ProductReviews] = []


class NotProvided(BaseModel):
    """이 API가 아직 주지 않는 항목. 그 나라에 자료가 없다는 뜻(unavailable)이 아니다."""

    item: Literal["tiktok_top_products", "overseas_prices"]
    reason: str


NOT_PROVIDED = [
    NotProvided(
        item="tiktok_top_products", reason="상품 원자료는 보여주지 않고 가공한 지표만 제공합니다."
    ),
    NotProvided(item="overseas_prices", reason="해외 판매가 자료가 아직 DB에 없습니다."),
]


class MarketIndicators(BaseModel):
    country: str
    country_name: str
    product_type: ProductType | None = None
    exports: ExportSection
    search_interest: InterestSection
    needs: NeedSection
    tiktok_share: ShareSection
    tiktok_price: PriceSection
    reviews: ReviewSection
    not_provided: list[NotProvided] = NOT_PROVIDED


def _recent(values: dict[str, float], end: str, count: int) -> list[float] | None:
    """end까지 이어지는 count개월 값. 한 달이라도 없으면 None(빠진 달을 채우지 않는다)."""
    months = [add_months(end, -offset) for offset in range(count)]
    return [values[month] for month in months] if all(m in values for m in months) else None


def growth_pct(now: float | None, before: float | None) -> float | None:
    return round((now / before - 1) * 100, 1) if now is not None and before else None


def export_sums(values: dict[str, float], end: str) -> tuple[float | None, ...]:
    """end 기준 최근 12개월, 최근 3개월, 전년 같은 3개월 합계. 빈 달이 있으면 None."""
    periods = [
        (end, YEAR_MONTHS),
        (end, RECENT_MONTHS),
        (add_months(end, -YEAR_MONTHS), RECENT_MONTHS),
    ]
    found = [_recent(values, last, count) for last, count in periods]
    return tuple(sum(months) if months else None for months in found)


def single_unit(units: set[str], label: str) -> str:
    if len(units) != 1:
        raise RuntimeError(f"{label}의 단위가 섞여 있습니다: {', '.join(sorted(units))}")
    return next(iter(units))


def _exports(rows: list[tuple], sources: dict[str, Source]) -> ExportSection:
    if not rows:
        return ExportSection()
    values = {month: value for _, month, value, _, _ in rows}
    end = max(values)
    year, recent, before = export_sums(values, end)
    return ExportSection(
        status="available",
        unit=single_unit({row[3] for row in rows}, "수출 실적"),
        period_start=min(values),
        period_end=end,
        sources=[sources[key] for key in sorted({row[4] for row in rows})],
        excluded_product_types=list(EXPORT_EXCLUDED_TYPES),
        recent_12m_total=round(year, 2) if year is not None else None,
        recent_3m_yoy_pct=growth_pct(recent, before),
        months=[
            ExportValue(
                month=month,
                value=value,
                yoy_pct=growth_pct(value, values.get(add_months(month, -YEAR_MONTHS))),
            )
            for month, value in sorted(values.items())
        ],
    )


def _monthly(weeks: dict[str, float]) -> dict[str, float]:
    """주 값 → 월 평균(주 시작일 기준). 아직 끝나지 않은 마지막 달은 뺀다."""
    last_week = max(weeks)
    next_week = (date.fromisoformat(last_week) + timedelta(days=7)).isoformat()
    by_month: dict[str, list[float]] = defaultdict(list)
    for week, value in weeks.items():
        by_month[week[:7]].append(value)
    if next_week[:7] == last_week[:7]:
        del by_month[last_week[:7]]
    return {month: sum(values) / len(values) for month, values in sorted(by_month.items())}


def _language(compare_group: str) -> str:
    for prefix, language in LANGUAGES.items():
        if compare_group.startswith(prefix):
            return language
    raise RuntimeError(f"알 수 없는 검색 관심도 묶음입니다: {compare_group}")


def _interest_group(
    language: str, weekly: dict[tuple[str, str], dict[str, float]]
) -> InterestGroup | None:
    monthly = {key: _monthly(weeks) for key, weeks in weekly.items()}
    # 유형마다 기간이 다르면 순위가 어긋나므로 모두 있는 마지막 달을 기준으로 한다.
    end = min((max(values) for values in monthly.values() if values), default=None)
    if end is None:
        return None
    averages = {}
    for key, values in monthly.items():
        recent = _recent(values, end, RECENT_MONTHS)
        averages[key] = sum(recent) / RECENT_MONTHS if recent else None
    can_rank = None not in averages.values()
    products = []
    # 평균이 없는 유형은 뒤에 둔다.
    for (product, keyword), average in sorted(
        averages.items(), key=lambda item: (item[1] is None, -(item[1] or 0))
    ):
        values = monthly[product, keyword]
        before = _recent(values, add_months(end, -YEAR_MONTHS), RECENT_MONTHS)
        has_change = average is not None and before
        products.append(
            ProductInterest(
                product_type=product,
                keyword=keyword,
                rank=1 + sum(other > average for other in averages.values()) if can_rank else None,
                recent_3m_avg=round(average, 1) if average is not None else None,
                yoy_change_points=(
                    round(average - sum(before) / RECENT_MONTHS, 1) if has_change else None
                ),
                months=[
                    InterestValue(month=month, value=round(value, 1))
                    for month, value in values.items()
                    if month <= end
                ],
            )
        )
    return InterestGroup(keyword_language=language, products=products)


def _search_interest(rows: list[tuple], sources: dict[str, Source]) -> InterestSection:
    if not rows:
        return InterestSection()
    files: dict[str, str] = {}
    weekly: dict[str, dict[tuple[str, str], dict[str, float]]] = {}
    for _, product, keyword, week, value, _, group, _ in rows:
        language = _language(group)
        # 파일이 다르면 0~100 기준도 다르므로 한 언어에 두 파일이 오면 섞지 않고 멈춘다.
        if files.setdefault(language, group) != group:
            raise RuntimeError(f"검색 관심도 묶음이 둘입니다: {files[language]}, {group}")
        weekly.setdefault(language, defaultdict(dict))[product, keyword][week] = value
    built = [_interest_group(language, weekly[language]) for language in sorted(weekly)]
    groups = [group for group in built if group]
    months = [month.month for g in groups for p in g.products for month in p.months]
    if not months:
        return InterestSection()
    return InterestSection(
        status="available",
        unit=single_unit({row[5] for row in rows}, "검색 관심도"),
        period_start=min(months),
        period_end=max(months),
        sources=[sources[key] for key in sorted({row[7] for row in rows})],
        groups=groups,
    )


def _need_averages(rows: list[tuple]) -> dict[str, float]:
    values: dict[str, dict[str, float]] = defaultdict(dict)
    for country, need, _, value, _, _ in rows:
        if country in MARKET_COUNTRIES:
            values[need][country] = value
    # 14개국이 다 있을 때만 평균을 낸다. 일부만으로 낸 평균은 기준이 달라진다.
    return {
        need: sum(by_country.values()) / len(by_country)
        for need, by_country in values.items()
        if set(by_country) == MARKET_COUNTRIES
    }


def _needs(
    rows: list[tuple], averages: dict[str, float], sources: dict[str, Source]
) -> NeedSection:
    if not rows:
        return NeedSection()
    # 기간은 '2023~2026'처럼 전체 기간 하나다.
    start, _, end = single_unit({row[2] for row in rows}, "피부 고민 관심도 기간").partition("~")
    items = [
        Need(
            need=need,
            value=value,
            ratio_to_average=round(value / averages[need], 2) if averages.get(need) else None,
        )
        for _, need, _, value, _, _ in rows
    ]
    return NeedSection(
        status="available",
        unit=single_unit({row[4] for row in rows}, "피부 고민 관심도"),
        period_start=start,
        period_end=end or start,
        sources=[sources[key] for key in sorted({row[5] for row in rows})],
        items=sorted(items, key=lambda item: (-(item.ratio_to_average or 0), item.need)),
    )


def _shares(rows: list[tuple], sources: dict[str, Source]) -> ShareSection:
    if not rows:
        return ShareSection()
    groups: dict[str, list[Share]] = {BEAUTY_GROUP: [], SKINCARE_GROUP: []}
    for _, name, _, value, _, group, _ in rows:
        if group not in groups:
            raise RuntimeError(f"알 수 없는 판매 비중 묶음입니다: {group}")
        groups[group].append(Share(name=name, share_pct=value))
    for shares in groups.values():
        shares.sort(key=lambda share: (-share.share_pct, share.name))
    periods = {row[2] for row in rows}
    return ShareSection(
        status="available",
        unit=single_unit({row[4] for row in rows}, "판매 비중"),
        period_start=min(periods),
        period_end=max(periods),
        sources=[sources[key] for key in sorted({row[6] for row in rows})],
        beauty_top10_categories=groups[BEAUTY_GROUP],
        skincare_top50_product_types=groups[SKINCARE_GROUP],
    )


def _prices(rows: list[tuple], sources: dict[str, Source]) -> PriceSection:
    items = []
    for _, product, _, low, mid, high, products, shops, status, _, _ in rows:
        if status not in PRICE_RELIABILITY:
            raise RuntimeError(f"알 수 없는 가격대 상태입니다: {status}")
        items.append(
            PriceBand(
                product_type=product,
                reliability=PRICE_RELIABILITY[status],
                price_low=low,
                price_mid=mid,
                price_high=high,
                product_count=products,
                shop_count=shops,
            )
        )
    if all(item.price_mid is None for item in items):
        return PriceSection()
    periods = {row[9] for row in rows}
    return PriceSection(
        status="available",
        unit=single_unit({row[2] for row in rows}, "가격대"),
        period_start=min(periods),
        period_end=max(periods),
        sources=[sources[key] for key in sorted({row[10] for row in rows})],
        items=items,
    )


def _share_pct(count: int, total: int) -> float:
    """집계 파일과 같은 반올림(11.25 → 11.3). round()는 11.2로 만든다."""
    return (2000 * count + total) // (2 * total) / 10


def _review_topics(counts: dict[str, int], total: int) -> list[ReviewTopic]:
    found = [
        ReviewTopic(topic=topic, text_count=count, share_pct=_share_pct(count, total))
        for topic, count in counts.items()
        if count >= MIN_MENTIONS and topic != DELIVERY_TOPIC
    ]
    return sorted(found, key=lambda item: (-item.text_count, item.topic))


def _reviews(rows: list[tuple], sources: dict[str, Source]) -> ReviewSection:
    if not rows:
        return ReviewSection()
    by_product: dict[tuple, dict[str, tuple[int, int]]] = defaultdict(dict)
    for _, product, topic, praise, complaint, texts, products, top_pct, status, *_ in rows:
        if status not in REVIEW_RELIABILITY:
            raise RuntimeError(f"알 수 없는 리뷰 상태입니다: {status}")
        by_product[product, texts, products, top_pct, status][topic] = praise, complaint
    items = []
    for (product, texts, products, top_pct, status), topics in by_product.items():
        usable = REVIEW_RELIABILITY[status] == "usable"
        praise = {topic: counts[0] for topic, counts in topics.items() if usable}
        complaint = {topic: counts[1] for topic, counts in topics.items() if usable}
        items.append(
            ProductReviews(
                product_type=product,
                reliability=REVIEW_RELIABILITY[status],
                text_count=texts,
                product_count=products,
                top_product_pct=top_pct,
                praise=_review_topics(praise, texts),
                complaint=_review_topics(complaint, texts),
            )
        )
    if len({item.product_type for item in items}) != len(items):
        raise RuntimeError("한 제품 유형의 리뷰 글 수가 주제마다 다릅니다.")
    return ReviewSection(
        status="available",
        unit="건",
        period_start=min(row[9] for row in rows),
        period_end=max(row[10] for row in rows),
        sources=[sources[key] for key in sorted({row[11] for row in rows})],
        items=items,
    )


def _by_country(rows: list[tuple]) -> dict[str, list[tuple]]:
    grouped: dict[str, list[tuple]] = defaultdict(list)
    for row in rows:
        grouped[row[0]].append(row)
    return grouped


def build_indicators(exports: ExportRows, rows: IndicatorRows) -> dict[str, MarketIndicators]:
    sources = sources_by_id(rows.sources)
    actuals = _by_country(exports.actuals)
    interest = _by_country(rows.search_interest)
    needs, averages = _by_country(rows.needs), _need_averages(rows.needs)
    shares, prices = _by_country(rows.shares), _by_country(rows.prices)
    reviews = _by_country(rows.reviews)
    return {
        code: MarketIndicators(
            country=code,
            country_name=name,
            exports=_exports(actuals.get(code, []), sources),
            search_interest=_search_interest(interest.get(code, []), sources),
            needs=_needs(needs.get(code, []), averages, sources),
            tiktok_share=_shares(shares.get(code, []), sources),
            tiktok_price=_prices(prices.get(code, []), sources),
            reviews=_reviews(reviews.get(code, []), sources),
        )
        for code, name in exports.countries
    }


def for_product(indicators: MarketIndicators, product: ProductType) -> MarketIndicators:
    """제품 유형을 고르면 유형이 있는 지표만 좁힌다. 순위는 4개 유형 기준 그대로다."""
    interest, shares = indicators.search_interest, indicators.tiktok_share
    groups = [
        group.model_copy(
            update={"products": [p for p in group.products if p.product_type == product]}
        )
        for group in interest.groups
    ]
    types = [share for share in shares.skincare_top50_product_types if share.name == product]
    bands = [band for band in indicators.tiktok_price.items if band.product_type == product]
    reviews = [item for item in indicators.reviews.items if item.product_type == product]
    return indicators.model_copy(
        update={
            "product_type": product,
            "search_interest": interest.model_copy(update={"groups": groups}),
            "tiktok_share": shares.model_copy(update={"skincare_top50_product_types": types}),
            "tiktok_price": indicators.tiktok_price.model_copy(update={"items": bands}),
            "reviews": indicators.reviews.model_copy(update={"items": reviews}),
        }
    )
