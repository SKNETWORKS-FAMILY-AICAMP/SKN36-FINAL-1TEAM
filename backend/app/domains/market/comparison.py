"""여러 나라의 시장 지표를 한 번에 비교한다(TL-06).

나라끼리 비교할 수 있는 관세청 수출액과 피부 고민만 준다. 검색 관심도는 나라마다 최고점이
100인 지수이고, TikTok 판매 비중은 나라마다 분모가, 가격대는 통화와 용량이 달라 넣지 않는다.
"""

from pydantic import BaseModel

from backend.app.domains.market.indicators import (
    EXPORT_EXCLUDED_TYPES,
    ExportValue,
    MarketIndicators,
    ProductType,
    Section,
    Source,
    Status,
    add_months,
    export_sums,
    growth_pct,
    single_unit,
)

# UI-08의 "최근 6개월 국가별 수출액 비교"
COMPARISON_MONTHS = 6


class CountryExports(BaseModel):
    country: str
    country_name: str
    status: Status = "unavailable"
    recent_12m_total: float | None = None
    recent_3m_yoy_pct: float | None = None
    # 최근 6개월. 빠진 달은 채우지 않아 6개보다 적을 수 있다.
    months: list[ExportValue] = []


class ExportTotal(BaseModel):
    """고른 나라의 합계. countries의 한 나라라도 필요한 달이 비면 None이다."""

    # 합계에 들어간 나라. 수출 자료가 없는 나라는 0으로 더하지 않고 뺀다.
    countries: list[str] = []
    recent_12m_total: float | None = None
    # 합계끼리 비교한 증감률. 전년 수출액을 가중치로 쓴 나라별 증감률의 평균과 같다.
    recent_3m_yoy_pct: float | None = None


class ExportComparison(Section):
    excluded_product_types: list[ProductType] = []
    total: ExportTotal
    countries: list[CountryExports]


class CountryNeed(BaseModel):
    country: str
    value: float
    ratio_to_average: float | None = None


class NeedComparison(BaseModel):
    need: str
    countries: list[CountryNeed]


class NeedComparisonSection(Section):
    items: list[NeedComparison] = []


class MarketComparison(BaseModel):
    exports: ExportComparison
    needs: NeedComparisonSection


def _sources(sections: list[Section]) -> list[Source]:
    found = {source.source_id: source for section in sections for source in section.sources}
    return [found[key] for key in sorted(found)]


def _add(values: list[float | None]) -> float | None:
    return sum(values) if values and None not in values else None


def _compare_exports(selected: list[MarketIndicators]) -> ExportComparison:
    available = [item for item in selected if item.exports.status == "available"]
    if not available:
        return ExportComparison(
            total=ExportTotal(),
            countries=[
                CountryExports(country=item.country, country_name=item.country_name)
                for item in selected
            ],
        )
    # 나라마다 마지막 달이 다르면 기간이 어긋나므로 모두 있는 마지막 달을 기준으로 한다.
    end = min(item.exports.period_end for item in available)
    start = add_months(end, 1 - COMPARISON_MONTHS)
    countries, sums = [], []
    for item in selected:
        country = CountryExports(country=item.country, country_name=item.country_name)
        if item.exports.status == "available":
            months = item.exports.months
            year, recent, before = export_sums({m.month: m.value for m in months}, end)
            sums.append((year, recent, before))
            country.status = "available"
            country.recent_12m_total = round(year, 2) if year is not None else None
            country.recent_3m_yoy_pct = growth_pct(recent, before)
            country.months = [month for month in months if start <= month.month <= end]
        countries.append(country)
    year, recent, before = (_add(list(values)) for values in zip(*sums, strict=True))
    sections = [item.exports for item in available]
    return ExportComparison(
        status="available",
        unit=single_unit({section.unit for section in sections}, "수출 실적"),
        period_start=start,
        period_end=end,
        sources=_sources(sections),
        excluded_product_types=list(EXPORT_EXCLUDED_TYPES),
        total=ExportTotal(
            countries=[item.country for item in available],
            recent_12m_total=round(year, 2) if year is not None else None,
            recent_3m_yoy_pct=growth_pct(recent, before),
        ),
        countries=countries,
    )


def _compare_needs(selected: list[MarketIndicators]) -> NeedComparisonSection:
    sections = [item.needs for item in selected if item.needs.status == "available"]
    if not sections:
        return NeedComparisonSection()
    by_need: dict[str, list[CountryNeed]] = {}
    for item in selected:
        for need in item.needs.items:
            by_need.setdefault(need.need, []).append(
                CountryNeed(
                    country=item.country, value=need.value, ratio_to_average=need.ratio_to_average
                )
            )
    return NeedComparisonSection(
        status="available",
        unit=single_unit({section.unit for section in sections}, "피부 고민 관심도"),
        period_start=min(section.period_start for section in sections),
        period_end=max(section.period_end for section in sections),
        sources=_sources(sections),
        items=[
            NeedComparison(
                need=need,
                countries=sorted(countries, key=lambda item: (-item.value, item.country)),
            )
            for need, countries in sorted(by_need.items())
        ],
    )


def compare_countries(selected: list[MarketIndicators]) -> MarketComparison:
    return MarketComparison(exports=_compare_exports(selected), needs=_compare_needs(selected))
