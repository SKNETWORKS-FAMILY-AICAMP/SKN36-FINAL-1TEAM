"""피치 레이더 시연용 목업 JSON을 읽어 시장별 응답으로 만든다.

목업은 data/pipelines/radar_mock/build_radar_mock.py가 만든다. 여기서는 읽기만 하고
값을 다시 계산하지 않는다. 형식이 다르면 잘못된 값을 보내지 않도록 서버를 켜지 않는다.
"""

import json
from dataclasses import dataclass
from datetime import date, timedelta
from itertools import pairwise
from pathlib import Path
from typing import Annotated, Any, Literal

from pydantic import BaseModel, Field

RADAR_MOCK_PATH = Path(__file__).parents[4] / "data/fixtures/radar/pitch_radar_mock.json"

Count = Annotated[int, Field(ge=0)]
Days = Annotated[float, Field(ge=0)]
Rating = Annotated[float, Field(ge=0, le=5)]  # 5점 만점
Score = Annotated[int, Field(ge=0, le=100)]


class MarketRef(BaseModel):
    market_id: str
    country_iso3: str
    country_name: str
    product_type: str
    product_type_name: str


class RadarMarketList(BaseModel):
    is_mock: Literal[True]
    notice: str
    markets: list[MarketRef]


class ShoppingEvent(BaseModel):
    name: str
    demo_days: list[date]


class LeadTimeBreakdown(BaseModel):
    production_days: Count
    ocean_days: Count
    customs_inbound_days: Count


class Reorder(BaseModel):
    manufacturer_name: str
    moq_units: Count
    lead_time_days: Count
    lead_time_breakdown: LeadTimeBreakdown


class ScenarioEvent(BaseModel):
    event_type: str
    label: str
    start_week: int
    end_week: int
    # 날짜는 쇼핑 행사에만 있다. 경쟁 제품 출시는 주차만 정했다.
    dates: list[date] = Field(default_factory=list)


class RadarWeek(BaseModel):
    week: int
    week_start: date
    sales: Count
    forecast_sales: Count
    lost_sales: Count
    inbound: Count
    ordered: Count
    stock: Count
    on_order: Count
    stock_days: Days
    vs_forecast_pct: float
    rating: Rating
    review_count: Count
    is_mock: Literal[True]


class RadarScores(BaseModel):
    sales_achievement: Score
    sales_trend: Score
    stock_health: Score
    customer_rating: Score
    forecast_reliability: Score


class RadarSummary(BaseModel):
    week: int
    sales: Count
    forecast_sales: Count
    vs_forecast_pct: float
    stock: Count
    on_order: Count
    stock_days: Days
    position_days: Days
    lead_time_days: Count
    reorder_point: Count
    reorder_needed: bool
    stockout_weeks: Count
    mape_pct: float
    sales_vs_forecast_8w_pct: float
    rating_recent_avg: Rating
    rating_previous_avg: Rating
    rating_change: float
    radar: RadarScores


class RadarScenario(BaseModel):
    scenario_id: str
    scenario_name: str
    description: str
    is_mock: Literal[True]
    events: list[ScenarioEvent]
    initial_stock: Count
    initial_review_count: Count
    weeks: list[RadarWeek]
    summary: RadarSummary


class ScoreGuide(BaseModel):
    status: str
    text: str
    items: dict[str, str]


class RadarMarket(MarketRef):
    is_mock: Literal[True]
    notice: str
    product_name: str
    channel: str
    event: ShoppingEvent
    units: dict[str, str]
    reorder: Reorder
    # 이 시장의 근거가 없어 기준 시장 값을 그대로 쓴 설정 이름
    borrowed_assumptions: list[str]
    score_guide: ScoreGuide
    scenarios: list[RadarScenario]


@dataclass(frozen=True)
class RadarMock:
    index: RadarMarketList
    # (3글자 국가 코드, 제품 유형 코드) → 응답
    markets: dict[tuple[str, str], RadarMarket]


def load_radar_mock(path: Path = RADAR_MOCK_PATH) -> RadarMock:
    try:
        return build_radar_mock(json.loads(path.read_text(encoding="utf-8")))
    except (KeyError, TypeError, ValueError) as error:
        raise ValueError(f"피치 레이더 목업의 형식이 다릅니다: {path}") from error


def build_radar_mock(data: dict[str, Any]) -> RadarMock:
    index = RadarMarketList(
        is_mock=data["is_mock"], notice=data["notice"], markets=data["market_index"]
    )
    listed = {market.market_id for market in index.markets}
    if not listed or len(listed) != len(index.markets) or listed != data["markets"].keys():
        raise ValueError("피치 레이더 목업의 시장 목록과 시장별 자료가 다릅니다.")
    markets = {ref.market_id: _build_market(data, ref) for ref in index.markets}
    timeline = _timeline(markets[data["reference_market"]])
    for market in markets.values():
        if _timeline(market) != timeline:
            raise ValueError(
                f"피치 레이더 목업의 상황이나 주차가 기준 시장과 다릅니다: {market.market_id}"
            )
    by_place = {(m.country_iso3, m.product_type): m for m in markets.values()}
    if len(by_place) != len(markets):
        raise ValueError("피치 레이더 목업에 국가와 제품 유형이 같은 시장이 있습니다.")
    return RadarMock(index, by_place)


def _timeline(market: RadarMarket) -> dict[str, list[date]]:
    """상황별 주 시작일. 주차가 1부터 이어지고 7일 간격인지도 확인한다."""
    timeline = {}
    for scenario in market.scenarios:
        numbers = [week.week for week in scenario.weeks]
        starts = [week.week_start for week in scenario.weeks]
        weekly = all(after - before == timedelta(weeks=1) for before, after in pairwise(starts))
        if not numbers or numbers != list(range(1, len(numbers) + 1)) or not weekly:
            raise ValueError(f"피치 레이더 목업의 주차가 이어지지 않습니다: {market.market_id}")
        if scenario.summary.week != len(starts):
            raise ValueError(f"피치 레이더 목업의 요약이 마지막 주가 아닙니다: {market.market_id}")
        timeline[scenario.scenario_id] = starts
    if not timeline or len(timeline) != len(market.scenarios):
        raise ValueError(f"피치 레이더 목업의 상황이 없거나 겹칩니다: {market.market_id}")
    return timeline


def _build_market(data: dict[str, Any], ref: MarketRef) -> RadarMarket:
    block = data["markets"][ref.market_id]
    market = RadarMarket.model_validate(
        {
            **block,
            "notice": data["notice"],
            "units": data["units"],
            "reorder": _market_reorder(data["reorder"], block),
            "score_guide": data["formulas"]["radar"],
        }
    )
    if any(getattr(market, name) != value for name, value in ref):
        raise ValueError(f"피치 레이더 목업의 시장 목록과 내용이 다릅니다: {ref.market_id}")
    lead_times = {scenario.summary.lead_time_days for scenario in market.scenarios}
    if lead_times != {market.reorder.lead_time_days}:
        raise ValueError(f"피치 레이더 목업의 납기가 서로 다릅니다: {market.market_id}")
    return market


def _market_reorder(reference: dict[str, Any], block: dict[str, Any]) -> dict[str, Any]:
    """공통 `reorder`는 기준 시장(미국) 값이라 해상 운송일을 그 시장 값으로 바꾼다."""
    breakdown = {
        **reference["lead_time_breakdown"],
        "ocean_days": block["market_settings"]["ocean_days"]["value"],
    }
    return {
        **reference,
        "lead_time_breakdown": breakdown,
        "lead_time_days": sum(breakdown.values()),
    }
