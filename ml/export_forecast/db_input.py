"""dev2 DB(trade_monthly)에서 읽은 MA3 입력 42행을 계약대로 검사하고 해시·출처·천 달러 값을 만든다.

계약: docs/architecture/integrated-erd/23-export-forecast-contract.md (#219, #223)
- 입력은 예측 계산에 실제로 쓰는 행만: 14개국 × 최근 3개월 = 42행. 마지막 달이 기준월이다.
- 하나라도 어긋나면 예측하지 않는다. 최신 달이 일부 국가에만 있어도 이전 달로 물러나지 않고 멈춘다.
- 금액은 끝까지 Decimal로 다룬다. 달러 → 천 달러 변환(÷1000, 반올림 없음)은 이 모듈에서만 한다.
"""

import hashlib
import re
from dataclasses import dataclass
from datetime import date, datetime
from decimal import Decimal, InvalidOperation

import pandas as pd

from export_forecast.data import COUNTRIES

REPORTER = "KR"
HS_CODE = "3304991000"
WINDOW = 3  # MA3가 쓰는 달 수
HASH_HEADER = "reporter_country_code,partner_country_code,hs_code,trade_month,export_usd"
REQUIRED = (
    "reporter_country_code", "partner_country_code", "iso3", "hs_code", "trade_month",
    "export_usd", "load_run_id", "source_file_id",
)  # fmt: skip


ISO2_RE = re.compile(r"[A-Z]{2}")
ISO3_RE = re.compile(r"[A-Z]{3}")
HS_RE = re.compile(r"[0-9]{10}")
DIGITS_RE = re.compile(r"[0-9]+")


class DbInputError(ValueError):
    """DB 입력이 계약과 맞지 않는다. 예측하지 않고 멈춘다."""


def positive_int(value, name: str) -> int:
    """양의 정수만 받는다. 변환 전에 검사한다(Decimal('1.9')·1.0·True를 1로 바꾸지 않게)."""
    if isinstance(value, bool) or isinstance(value, float):
        raise DbInputError(f"{name}가 양의 정수가 아닙니다: {value!r}")
    if isinstance(value, int):
        number = value
    elif isinstance(value, Decimal):
        if not value.is_finite() or value != value.to_integral_value():
            raise DbInputError(f"{name}가 양의 정수가 아닙니다: {value!r}")
        number = int(value)
    elif isinstance(value, str) and DIGITS_RE.fullmatch(value.strip()):
        number = int(value.strip())
    else:
        raise DbInputError(f"{name}가 양의 정수가 아닙니다: {value!r}")
    if number <= 0:
        raise DbInputError(f"{name}가 양의 정수가 아닙니다: {value!r}")
    return number


def _code(value, pattern: re.Pattern, name: str) -> str:
    text = str(value).strip()
    if not pattern.fullmatch(text):
        raise DbInputError(f"{name} 형식이 다릅니다: {value!r}")
    return text


@dataclass(frozen=True)
class InputRow:
    reporter_country_code: str
    partner_country_code: str
    iso3: str
    hs_code: str
    trade_month: str  # YYYY-MM
    export_usd: Decimal  # 달러 정수
    load_run_id: int
    source_file_id: int


def _month(value) -> str:
    """date 또는 'YYYY-MM-01' 문자열을 'YYYY-MM'으로. 1일이 아니거나 없는 날짜면 멈춘다."""
    if isinstance(value, datetime):
        raise DbInputError(f"trade_month는 날짜(date)여야 합니다(시각 포함): {value!r}")
    if not isinstance(value, date):
        text = str(value).strip()
        if not re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}", text):
            raise DbInputError(f"trade_month 형식이 'YYYY-MM-01'이 아닙니다: {value!r}")
        try:
            value = date.fromisoformat(text)
        except ValueError as e:
            raise DbInputError(f"trade_month가 없는 날짜입니다: {value!r}") from e
    if value.day != 1:
        raise DbInputError(f"trade_month가 1일이 아닙니다: {value}")
    return f"{value.year:04d}-{value.month:02d}"


def _usd(value) -> Decimal:
    """달러 금액을 Decimal 정수로. float·소수·0 이하·NaN은 멈춘다."""
    if isinstance(value, float):
        raise DbInputError("export_usd를 float로 받았습니다. Decimal·정수·문자열만 받습니다")
    try:
        amount = Decimal(str(value).strip())
    except InvalidOperation as e:
        raise DbInputError(f"export_usd가 숫자가 아닙니다: {value!r}") from e
    if not amount.is_finite() or amount != amount.to_integral_value():
        raise DbInputError(f"export_usd가 달러 정수가 아닙니다: {value!r}")
    if amount <= 0:
        raise DbInputError(f"export_usd가 0 이하입니다: {value!r}")
    return amount.quantize(Decimal(1))


def parse_rows(raw: list[dict]) -> list[InputRow]:
    """조회 결과(딕셔너리 목록)를 InputRow로 바꾼다. 빈 값이 있으면 멈춘다."""
    rows = []
    for i, r in enumerate(raw):
        empty = [k for k in REQUIRED if r.get(k) is None or str(r.get(k)).strip() == ""]
        if empty:
            raise DbInputError(f"{i}번째 행에 빈 값: {empty}")
        rows.append(
            InputRow(
                reporter_country_code=_code(r["reporter_country_code"], ISO2_RE, "작성국"),
                partner_country_code=_code(r["partner_country_code"], ISO2_RE, "상대국"),
                iso3=_code(r["iso3"], ISO3_RE, "iso3"),
                hs_code=_code(r["hs_code"], HS_RE, "hs_code"),
                trade_month=_month(r["trade_month"]),
                export_usd=_usd(r["export_usd"]),
                load_run_id=positive_int(r["load_run_id"], "load_run_id"),
                source_file_id=positive_int(r["source_file_id"], "source_file_id"),
            )
        )
    return rows


def _window(base: str) -> list[str]:
    end = pd.Period(base, freq="M")
    return [str(end - k) for k in range(WINDOW - 1, -1, -1)]


def validate(rows: list[InputRow], markets: dict[str, str]) -> str:
    """계약 검사. 통과하면 기준월(YYYY-MM)을 돌려준다.

    markets = 판매 대상 국가 {두 글자: 세 글자}.
    """
    problems = []
    if len(markets) != len(set(markets.values())):
        problems.append("판매 대상 국가의 세 글자 코드가 겹칩니다")
    if set(markets.values()) != set(COUNTRIES):
        diff = sorted(set(markets.values()) ^ set(COUNTRIES))
        problems.append(f"판매 대상 국가가 ML 14개국과 다릅니다: {diff}")
    expected_rows = len(markets) * WINDOW
    if len(rows) != expected_rows:
        problems.append(f"입력 행 수 {len(rows)} (기대 {expected_rows})")
    keys = set()
    for r in rows:
        if r.reporter_country_code != REPORTER or r.hs_code != HS_CODE:
            problems.append(f"작성국·HS 코드가 다릅니다: {r.reporter_country_code} {r.hs_code}")
        if markets.get(r.partner_country_code) != r.iso3:
            problems.append(f"국가 코드 대응이 다릅니다: {r.partner_country_code} → {r.iso3}")
        key = (r.partner_country_code, r.trade_month)
        if key in keys:
            problems.append(f"중복 키: {key}")
        keys.add(key)
    if rows:
        base = max(r.trade_month for r in rows)
        expected = {(c, m) for c in markets for m in _window(base)}
        if keys != expected:
            missing = sorted(expected - keys)[:5]
            extra = sorted(keys - expected)[:5]
            problems.append(f"14개국 × 같은 3개월이 아닙니다. 빠짐 {missing} / 남음 {extra}")
    if problems:
        raise DbInputError("DB 입력 검사 실패:\n  " + "\n  ".join(problems[:20]))
    return base


def check_load_runs(rows: list[InputRow], latest: int | None, successful: set[int]) -> None:
    """최신 성공 적재 번호가 있고, 행마다 적재 번호가 성공한 관세청 적재인지. 섞이는 것은 정상."""
    if latest is None:
        raise DbInputError("성공한 관세청 적재(customs/load/success)가 없습니다")
    latest = positive_int(latest, "최신 성공 적재 번호")
    unknown = sorted({r.load_run_id for r in rows} - successful)
    if unknown:
        raise DbInputError(f"성공한 관세청 적재가 아닌 load_run_id: {unknown}")
    if any(r.load_run_id > latest for r in rows):
        raise DbInputError("행의 load_run_id가 최신 성공 적재 번호보다 큽니다")


def _sorted(rows: list[InputRow]) -> list[InputRow]:
    return sorted(
        rows,
        key=lambda r: (r.reporter_country_code, r.partner_country_code, r.hs_code, r.trade_month),
    )


def input_text(rows: list[InputRow]) -> str:
    """계약의 input_sha256 원문. 머리줄, 정렬, 쉼표, 따옴표 없음, LF, 마지막 줄 끝 LF."""
    lines = [HASH_HEADER]
    for r in _sorted(rows):
        lines.append(
            ",".join(
                [
                    r.reporter_country_code,
                    r.partner_country_code,
                    r.hs_code,
                    r.trade_month,
                    str(int(r.export_usd)),
                ]
            )  # fmt: skip
        )
    return "\n".join(lines) + "\n"


def input_sha256(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def sources_rows(rows: list[InputRow]) -> list[dict]:
    """행별 출처. 해시에는 넣지 않는다."""
    return [
        {
            "reporter_country_code": r.reporter_country_code,
            "partner_country_code": r.partner_country_code,
            "hs_code": r.hs_code,
            "trade_month": r.trade_month,
            "load_run_id": r.load_run_id,
            "source_file_id": r.source_file_id,
        }
        for r in _sorted(rows)
    ]


def to_thousand_usd(rows: list[InputRow]) -> dict[tuple[str, str], Decimal]:
    """(ISO3, YYYY-MM) → 천 달러 Decimal. ÷1000만 하고 반올림하지 않는다."""
    return {(r.iso3, r.trade_month): r.export_usd / Decimal(1000) for r in rows}
