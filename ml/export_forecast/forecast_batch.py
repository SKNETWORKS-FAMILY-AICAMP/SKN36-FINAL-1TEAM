"""MA3 예측 42행(market_indicators)과 예측 실행 1행(pipeline_run)의 저장 예정 값을 만든다.

계약: docs/architecture/integrated-erd/23-export-forecast-contract.md (#219, #223)
- 천 달러 MA3를 소수 1자리로 반올림(기존 pandas .round(1)과 같은 짝수 반올림) → × 1000 → 달러 정수.
- 정수가 아니거나 numeric(18,0) 범위를 넘으면 저장하지 않고 멈춘다. 계산은 Decimal로만 한다.
- 이 모듈은 DB에 쓰지 않는다. 실제 저장(실행 번호, success, finished_at)은 저장 단계에서 정한다.
"""

import re
import uuid
from datetime import date, datetime
from decimal import ROUND_HALF_EVEN, Decimal

import pandas as pd

from export_forecast.db_input import HS_CODE, ISO2_RE, WINDOW

MODEL_VERSION = "moving_average_3"
UNIT = "USD"
HORIZONS = (1, 2, 3)
DATASET_CODE = "export_forecast"
STAGE = "load"
RUN_REASONS = ("scheduled", "manual", "retry", "correction")
NUMERIC_18_MAX = Decimal(10) ** 18 - 1
ONE_DECIMAL = Decimal("0.1")
SHA256_RE = re.compile(r"[0-9a-f]{64}")
ROW_KEYS = (
    "country_code", "hs_code", "base_period", "horizon", "period", "value", "lower_value",
    "upper_value", "unit", "model_version", "input_load_run_id", "input_sha256", "created_at",
)  # fmt: skip
BATCH_META = (
    "base_period", "model_version", "hs_code", "unit", "input_load_run_id", "input_sha256",
    "created_at",
)  # fmt: skip


class BatchError(ValueError):
    """예측 묶음이 계약과 맞지 않는다. 저장하지 않는다."""


def ma3_thousand(values: dict[tuple[str, str], Decimal], base: str, countries) -> dict:
    """국가별 기준월까지 3개월 평균(천 달러), 소수 1자리 짝수 반올림."""
    end = pd.Period(base, freq="M")
    months = [str(end - k) for k in range(WINDOW - 1, -1, -1)]
    out = {}
    for c in countries:
        total = sum((values[(c, m)] for m in months), Decimal(0))
        out[c] = (total / Decimal(WINDOW)).quantize(ONE_DECIMAL, rounding=ROUND_HALF_EVEN)
    return out


def to_usd(thousand: Decimal) -> Decimal:
    """천 달러 → 달러 정수. 정수가 아니거나 범위를 넘으면 멈춘다(DB가 몰래 반올림하지 않게)."""
    usd = thousand * Decimal(1000)
    if not usd.is_finite() or usd != usd.to_integral_value():
        raise BatchError(f"달러 정수가 아닙니다: {thousand} 천 달러 → {usd}")
    if usd < 0 or usd > NUMERIC_18_MAX:
        raise BatchError(f"numeric(18,0) 범위 밖입니다: {usd}")
    return usd.quantize(Decimal(1))


def period_of(base: str, horizon: int) -> str:
    """기준월 + 개월 → 대상월의 1일(YYYY-MM-01)."""
    return f"{pd.Period(base, freq='M') + horizon}-01"


def build_rows(
    ma: dict[str, Decimal],
    base: str,
    iso2_of: dict[str, str],
    input_load_run_id: int,
    input_sha256: str,
    created_at: datetime,
) -> list[dict]:
    """market_indicators 42행. forecast_run_id는 저장 단계에서 정하므로 넣지 않는다."""
    stamp = created_at.isoformat()
    rows = []
    for iso3, thousand in ma.items():
        usd = to_usd(thousand)
        for h in HORIZONS:
            rows.append(
                {
                    "country_code": iso2_of[iso3],
                    "hs_code": HS_CODE,
                    "base_period": f"{base}-01",
                    "horizon": h,
                    "period": period_of(base, h),
                    "value": usd,
                    "lower_value": None,
                    "upper_value": None,
                    "unit": UNIT,
                    "model_version": MODEL_VERSION,
                    "input_load_run_id": input_load_run_id,
                    "input_sha256": input_sha256,
                    "created_at": stamp,
                }
            )
    rows.sort(key=lambda r: (r["country_code"], r["horizon"]))
    return rows


def _is_month_start(text) -> bool:
    """'YYYY-MM-01' 형식의 실제 날짜인지."""
    if not isinstance(text, str) or not re.fullmatch(r"[0-9]{4}-[0-9]{2}-01", text):
        return False
    try:
        date.fromisoformat(text)
    except ValueError:
        return False
    return True


def _is_pos_int(value) -> bool:
    return isinstance(value, int) and not isinstance(value, bool) and value > 0


def _is_aware_time(text) -> bool:
    """시간대가 있는 ISO 시각 문자열인지."""
    if not isinstance(text, str):
        return False
    try:
        return datetime.fromisoformat(text).tzinfo is not None
    except ValueError:
        return False


def _is_usd(value) -> bool:
    """유한한 0 이상 달러 정수이고 numeric(18,0) 범위 안인지."""
    return (
        isinstance(value, Decimal)
        and value.is_finite()
        and value == value.to_integral_value()
        and Decimal(0) <= value <= NUMERIC_18_MAX
    )


def _row_problems(r: dict, markets: set[str]) -> list[str]:
    """행 하나를 생성 경로와 별개로 다시 검사한다."""
    who = f"{r.get('country_code')!r} h{r.get('horizon')!r}"
    if set(r) != set(ROW_KEYS):
        return [f"열이 계약과 다릅니다: {who} {sorted(set(r) ^ set(ROW_KEYS))}"]
    p = []
    if not isinstance(r["country_code"], str) or not ISO2_RE.fullmatch(r["country_code"]):
        p.append(f"국가 코드 형식: {who}")
    elif r["country_code"] not in markets:
        p.append(f"판매 대상 국가가 아닙니다: {who}")
    horizon_ok = r["horizon"] in HORIZONS and type(r["horizon"]) is int
    base_ok = _is_month_start(r["base_period"])
    if not horizon_ok:
        p.append(f"horizon은 정수 1·2·3이어야 합니다: {who}")
    if not base_ok:
        p.append(f"base_period가 실제 날짜의 1일이 아닙니다: {who} {r['base_period']!r}")
    if not _is_month_start(r["period"]):
        p.append(f"period가 실제 날짜의 1일이 아닙니다: {who} {r['period']!r}")
    elif horizon_ok and base_ok and r["period"] != period_of(r["base_period"][:7], r["horizon"]):
        p.append(f"대상월 ≠ 기준월 + 개월: {who}")
    if not _is_usd(r["value"]):
        p.append(f"value가 numeric(18,0) 범위의 0 이상 달러 정수가 아닙니다: {who} {r['value']!r}")
    if r["unit"] != UNIT or r["model_version"] != MODEL_VERSION or r["hs_code"] != HS_CODE:
        p.append(f"단위·모델·HS 코드가 계약과 다릅니다: {who}")
    if r["lower_value"] is not None or r["upper_value"] is not None:
        p.append(f"상하한은 지금 비워야 합니다: {who}")
    if not _is_pos_int(r["input_load_run_id"]):
        p.append(f"input_load_run_id가 양의 정수가 아닙니다: {who} {r['input_load_run_id']!r}")
    if not isinstance(r["input_sha256"], str) or not SHA256_RE.fullmatch(r["input_sha256"]):
        p.append(f"input_sha256이 소문자 16진수 64자가 아닙니다: {who}")
    if not _is_aware_time(r["created_at"]):
        p.append(f"created_at이 시간대가 있는 ISO 시각이 아닙니다: {who} {r['created_at']!r}")
    return p


def check_batch(rows: list[dict], markets: set[str]) -> None:
    """저장 전 최종 검사. 만든 방법을 믿지 않고 행마다 계약을 다시 확인한다.

    국가 × 1·2·3 전부, 메타 7칸 동일, 대상월 규칙, 값 범위, 해시·시각·적재 번호 형식.
    """
    problems = []
    for r in rows:
        problems += _row_problems(r, markets)
    keys = [(r.get("country_code"), r.get("horizon")) for r in rows]
    expected = {(c, h) for c in markets for h in HORIZONS}
    if len(rows) != len(expected) or set(keys) != expected or len(set(keys)) != len(keys):
        problems.append(f"국가 × 1·2·3개월이 정확히 {len(expected)}행이 아닙니다 ({len(rows)}행)")
    for col in BATCH_META:
        if len({r.get(col) for r in rows}) > 1:
            problems.append(f"묶음 안에서 {col} 값이 여러 개입니다")
    if problems:
        raise BatchError("예측 묶음 검사 실패:\n  " + "\n  ".join(problems[:20]))


def check_batch_id(batch_id) -> str:
    """batch_id는 소문자 표준 UUID 문자열만 받는다."""
    try:
        ok = isinstance(batch_id, str) and str(uuid.UUID(batch_id)) == batch_id
    except ValueError:
        ok = False
    if not ok:
        raise BatchError(f"batch_id가 소문자 표준 UUID가 아닙니다: {batch_id!r}")
    return batch_id


def planned_run(
    *,
    batch_id: str,
    attempt: int,
    run_reason: str,
    input_count: int,
    planned_output_count: int,
    input_sha256: str,
    code_version: str | None,
    log_uri: str,
) -> dict:
    """pipeline_run 저장 예정 값. status·finished_at·pipeline_run_id는 실제 저장 때 정한다."""
    check_batch_id(batch_id)
    if run_reason not in RUN_REASONS:
        raise BatchError(f"run_reason은 {RUN_REASONS} 중 하나여야 합니다: {run_reason}")
    for name, value in (
        ("attempt", attempt), ("input_count", input_count),
        ("planned_output_count", planned_output_count),
    ):  # fmt: skip
        if not _is_pos_int(value):
            raise BatchError(f"{name}는 양의 정수여야 합니다: {value!r}")
    if not isinstance(input_sha256, str) or not SHA256_RE.fullmatch(input_sha256):
        raise BatchError("input_sha256이 소문자 16진수 64자가 아닙니다")
    return {
        "dataset_code": DATASET_CODE,
        "stage": STAGE,
        "batch_id": batch_id,
        "attempt": attempt,
        "run_reason": run_reason,
        "input_count": input_count,
        "planned_loaded_count": planned_output_count,
        "input_version": input_sha256,
        "code_version": code_version,
        "log_uri": log_uri,
    }
