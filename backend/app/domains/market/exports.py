"""국가별 월별 수출 실적·예측 묶음(TL-07)을 만든다."""

import logging
from datetime import UTC, datetime
from typing import Literal

from pydantic import BaseModel

from backend.app.domains.market.source import ExportRows

logger = logging.getLogger(__name__)

# 공식 예측 MA3 = 기준월까지 최근 3개월 실적의 평균
MA3_MONTHS = 3
# 예측 파일은 소수 첫째 자리 반올림이라 평균과 0.05까지 다를 수 있다. 0.001은 계산 오차 몫이다.
MA3_TOLERANCE = 0.051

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
    """팀이 합의한 TL-07 7열과 예측 구간. 실적 행은 actual만, 예측 행은 pred와 모델 정보가 있다."""

    country: str
    month: str
    actual: float | None = None
    pred: float | None = None
    model_version: str | None = None
    base_period: str | None = None
    created_at: datetime | None = None
    # 과거 예측 오차의 10~90% 범위. 구간 없이 적재한 옛 예측이면 None이다.
    pred_low: float | None = None
    pred_high: float | None = None


class Source(BaseModel):
    source_id: str
    name: str
    # 화면에 그대로 보여 줄 출처 표시 문구
    attribution: str


class ExportSeries(BaseModel):
    country: str
    country_name: str
    unit: str | None = None
    # 그 나라에 쓸 수 있는 실적·예측이 없으면 unavailable. 화면은 다른 값으로 채우지 않는다.
    # 요청한 기간과는 상관없다. 과거만 골라 rows에 예측이 없어도 예측이 있는 나라면 available이다.
    actual_status: Literal["available", "unavailable"]
    forecast_status: Literal["available", "unavailable"]
    rows: list[ExportMonth]
    sources: list[Source]


def add_months(month: str, count: int) -> str:
    year, number = map(int, month.split("-"))
    year, number = divmod(year * 12 + number - 1 + count, 12)
    return f"{year:04}-{number + 1:02}"


def sources_by_id(rows: list[tuple[str, str, str]]) -> dict[str, Source]:
    return {
        key: Source(source_id=key, name=name, attribution=attribution)
        for key, name, attribution in rows
    }


def matches_actuals(pred: float, base: str, actuals: dict[str, float]) -> bool:
    """MA3 예측이 지금 실적의 평균과 같은지. 기준월은 같고 실적만 정정된 경우를 거른다."""
    recent = [actuals.get(add_months(base, -offset)) for offset in range(MA3_MONTHS)]
    if None in recent:
        return False
    return abs(pred - sum(recent) / MA3_MONTHS) <= MA3_TOLERANCE


def build_exports(rows: ExportRows) -> dict[str, ExportSeries]:
    units = {row[3] for row in [*rows.actuals, *rows.forecasts]}
    if len(units) > 1:
        raise RuntimeError(f"수출 실적·예측의 단위가 섞여 있습니다: {', '.join(sorted(units))}")
    months: dict[str, list[ExportMonth]] = {code: [] for code, _ in rows.countries}
    sources: dict[str, set[str]] = {code: set() for code, _ in rows.countries}
    actuals: dict[str, dict[str, float]] = {code: {} for code, _ in rows.countries}
    for code, month, value, _, source_id in rows.actuals:
        months[code].append(ExportMonth(country=code, month=month, actual=value))
        sources[code].add(source_id)
        actuals[code][month] = value
    # 새 실적이 들어왔는데 예측이 예전 기준월이면 지난 예측을 최신처럼 보이지 않는다.
    latest = [row for row in rows.forecasts if row[6] == max(actuals[row[0]], default=None)]
    # 한 달이라도 지금 실적과 맞지 않으면 그 나라의 예측을 모두 뺀다.
    outdated = {row[0] for row in latest if not matches_actuals(row[2], row[6], actuals[row[0]])}
    with_forecast = {row[0] for row in latest} - outdated
    unusable = {row[0] for row in rows.forecasts} - with_forecast
    if unusable:
        logger.warning(
            "수출 예측이 지금 실적과 맞지 않아 뺀 국가: %s. 예측을 다시 적재해주세요.",
            ", ".join(sorted(unusable)),
        )
    for code, month, value, _, source_id, model, base, created_at, low, high in latest:
        if code not in with_forecast:
            continue
        months[code].append(
            ExportMonth(
                country=code,
                month=month,
                pred=value,
                model_version=model,
                base_period=base,
                created_at=created_at.replace(tzinfo=UTC),
                pred_low=low,
                pred_high=high,
            )
        )
        sources[code].add(source_id)
    source_info = sources_by_id(rows.sources)
    return {
        code: ExportSeries(
            country=code,
            country_name=name,
            unit=next(iter(units)) if months[code] else None,
            actual_status="available" if actuals[code] else "unavailable",
            forecast_status="available" if code in with_forecast else "unavailable",
            rows=sorted(months[code], key=lambda row: row.month),
            sources=[source_info[key] for key in sorted(sources[code])],
        )
        for code, name in rows.countries
    }


def to_iso3(country: str) -> str:
    """2글자·3글자, 대소문자를 모두 받아 DB의 3글자 코드로 바꾼다. 모르는 코드는 그대로 둔다."""
    code = country.upper()
    return ISO2_TO_ISO3.get(code, code)


def find_exports(exports: dict[str, ExportSeries], country: str) -> ExportSeries | None:
    return exports.get(to_iso3(country))


def in_period(series: ExportSeries, start: str | None, end: str | None) -> ExportSeries:
    """기간 안의 월별 행만 남긴 사본. 서버가 들고 있는 원본은 바꾸지 않는다."""
    rows = [
        row
        for row in series.rows
        if (start is None or row.month >= start) and (end is None or row.month <= end)
    ]
    return series.model_copy(update={"rows": rows})
