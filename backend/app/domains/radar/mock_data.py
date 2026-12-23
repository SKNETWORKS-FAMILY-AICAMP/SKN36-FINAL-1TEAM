"""피치 레이더 시연용 목업 JSON을 읽어 시장별 응답으로 만든다.

목업은 data/pipelines/radar_mock/build_radar_mock.py가 만든다. 여기서는 읽기만 하고
값을 다시 계산하지 않는다. 형식이 다르면 잘못된 값을 보내지 않도록 서버를 켜지 않는다.
"""

import json
from dataclasses import dataclass
from datetime import date
from pathlib import Path
from typing import Any, Literal

from pydantic import BaseModel, Field

RADAR_MOCK_PATH = Path(__file__).parents[4] / "data/fixtures/radar/pitch_radar_mock.json"

# 프로젝트 조건은 2글자, 목업은 3글자 국가 코드를 쓴다.
ISO2_TO_ISO3 = {
    "DE": "DEU",
    "ES": "ESP",
    "FR": "FRA",
    "GB": "GBR",
    "ID": "IDN",
    "IT": "ITA",
    "JP": "JPN",
    "MX": "MEX",
    "MY": "MYS",
    "PH": "PHL",
    "SG": "SGP",
    "TH": "THA",
    "US": "USA",
    "VN": "VNM",
}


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
    production_days: int
    ocean_days: int
    customs_inbound_days: int


class Reorder(BaseModel):
    manufacturer_name: str
    moq_units: int
    lead_time_days: int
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
    sales: int
    forecast_sales: int
    lost_sales: int
    inbound: int
    ordered: int
    stock: int
    on_order: int
    stock_days: float
    vs_forecast_pct: float
    rating: float
    review_count: int
    is_mock: Literal[True]


class RadarScores(BaseModel):
    sales_achievement: int
    sales_trend: int
    stock_health: int
    customer_rating: int
    forecast_reliability: int


class RadarSummary(BaseModel):
    week: int
    sales: int
    forecast_sales: int
    vs_forecast_pct: float
    stock: int
    on_order: int
    stock_days: float
    position_days: float
    lead_time_days: int
    reorder_point: int
    reorder_needed: bool
    stockout_weeks: int
    mape_pct: float
    sales_vs_forecast_8w_pct: float
    rating_recent_avg: float
    rating_previous_avg: float
    rating_change: float
    radar: RadarScores


class RadarScenario(BaseModel):
    scenario_id: str
    scenario_name: str
    description: str
    is_mock: Literal[True]
    events: list[ScenarioEvent]
    initial_stock: int
    initial_review_count: int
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
    return build_radar_mock(json.loads(path.read_text(encoding="utf-8")))


def build_radar_mock(data: dict[str, Any]) -> RadarMock:
    index = RadarMarketList(
        is_mock=data["is_mock"], notice=data["notice"], markets=data["market_index"]
    )
    listed = {market.market_id for market in index.markets}
    if not listed or listed != data["markets"].keys():
        raise ValueError("피치 레이더 목업의 시장 목록과 시장별 자료가 다릅니다.")
    markets = [_build_market(data, data["markets"][ref.market_id]) for ref in index.markets]
    return RadarMock(index, {(m.country_iso3, m.product_type): m for m in markets})


def _build_market(data: dict[str, Any], block: dict[str, Any]) -> RadarMarket:
    market = RadarMarket.model_validate(
        {
            **block,
            "notice": data["notice"],
            "units": data["units"],
            "reorder": _market_reorder(data["reorder"], block),
            "score_guide": data["formulas"]["radar"],
        }
    )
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
