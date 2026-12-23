"""국가별 월별 수출 실적·예측 묶음(TL-07)을 만든다."""

from datetime import UTC, datetime
from typing import Literal

from pydantic import BaseModel

from backend.app.domains.market.source import ExportRows

# 프로젝트 조건은 2글자(JP), DB와 예측 파일은 3글자(JPN) 국가 코드를 쓴다.
ISO2_TO_ISO3 = {
    "DE": "DEU",
    "ES": "ESP",
    "FR": "FRA",
    "GB": "GBR",
    "ID": "IDN",
    "IT": "ITA",
    "JP": "JPN",
    "KR": "KOR",
    "MX": "MEX",
    "MY": "MYS",
    "PH": "PHL",
    "SG": "SGP",
    "TH": "THA",
    "US": "USA",
    "VN": "VNM",
}


class ExportMonth(BaseModel):
    """팀이 합의한 TL-07 7열. 실적 행은 actual만, 예측 행은 pred와 모델 정보가 있다."""

    country: str
    month: str
    actual: float | None = None
    pred: float | None = None
    model_version: str | None = None
    base_period: str | None = None
    created_at: datetime | None = None


class ExportSeries(BaseModel):
    country: str
    country_name: str
    unit: str | None = None
    # 실적·예측이 없으면 unavailable. 화면은 다른 값으로 채우지 않는다.
    actual_status: Literal["available", "unavailable"]
    forecast_status: Literal["available", "unavailable"]
    rows: list[ExportMonth]
    source_ids: list[str]


def build_exports(rows: ExportRows) -> dict[str, ExportSeries]:
    units = {row[3] for row in [*rows.actuals, *rows.forecasts]}
    if len(units) > 1:
        raise RuntimeError(f"수출 실적·예측의 단위가 섞여 있습니다: {', '.join(sorted(units))}")
    months: dict[str, list[ExportMonth]] = {code: [] for code, _ in rows.countries}
    sources: dict[str, set[str]] = {code: set() for code, _ in rows.countries}
    last_actual: dict[str, str] = {}
    for code, month, value, _, source_id in rows.actuals:
        months[code].append(ExportMonth(country=code, month=month, actual=value))
        sources[code].add(source_id)
        last_actual[code] = max(month, last_actual.get(code, month))
    with_forecast = set()
    for code, month, value, _, source_id, model, base, created_at in rows.forecasts:
        # 새 실적이 들어왔는데 예측이 예전 기준월이면 지난 예측을 최신처럼 보이지 않는다.
        if base != last_actual.get(code):
            continue
        months[code].append(
            ExportMonth(
                country=code,
                month=month,
                pred=value,
                model_version=model,
                base_period=base,
                created_at=created_at.replace(tzinfo=UTC),
            )
        )
        sources[code].add(source_id)
        with_forecast.add(code)
    return {
        code: ExportSeries(
            country=code,
            country_name=name,
            unit=next(iter(units)) if months[code] else None,
            actual_status="available" if code in last_actual else "unavailable",
            forecast_status="available" if code in with_forecast else "unavailable",
            rows=sorted(months[code], key=lambda row: row.month),
            source_ids=sorted(sources[code]),
        )
        for code, name in rows.countries
    }


def to_iso3(country: str) -> str:
    """2글자·3글자, 대소문자를 모두 받아 DB의 3글자 코드로 바꾼다. 모르는 코드는 그대로 둔다."""
    code = country.upper()
    return ISO2_TO_ISO3.get(code, code)


def find_exports(exports: dict[str, ExportSeries], country: str) -> ExportSeries | None:
    return exports.get(to_iso3(country))
