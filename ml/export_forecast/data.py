"""관세청 수출 데이터를 읽고, 학습에 쓰기 전에 점검한다.

결과는 country / month / value 세 열의 긴 표다.
- country: ISO3 국가 코드 (예: USA)
- month: 월 (pandas Period, 'M')
- value: 수출금액, 천 달러
"""

from pathlib import Path

import pandas as pd

# 시장 분석 대상 14개국 (요구사항 정의서 v1.9)
COUNTRIES = (
    "IDN", "USA", "THA", "PHL", "MYS", "GBR", "VNM",
    "MEX", "SGP", "JPN", "DEU", "FRA", "ITA", "ESP",
)  # fmt: skip
FIRST_MONTH = pd.Period("2023-01", freq="M")
LAST_MONTH = pd.Period("2026-11", freq="M")

# 연도별 원본 파일 첫 행의 합계 행. 국가가 아니므로 뺀다.
TOTAL_LABELS = ("총계", "합계", "TOTAL", "Total")

# CSV 열 이름 기본값 = 관세청 14개국 파일(customs_3304991000_2023-2026_14countries.csv).
# 다른 파일이면 run.py의 --country-col 등으로 넘긴다.
DEFAULT_COLUMNS = {"country": "iso3", "month": "기간", "value": "수출금액_천달러"}


class DataCheckError(ValueError):
    """데이터 점검에 실패했다. 문제 목록을 메시지로 갖는다."""


def _parse_month(raw: pd.Series) -> pd.Series:
    """'2023-01', '2023.01', '2023/01', '202301' 형식의 월을 Period로 바꾼다."""
    text = raw.astype(str).str.strip().str.replace(r"[./]", "-", regex=True)
    six_digits = text.str.fullmatch(r"\d{6}")
    text = text.where(~six_digits, text.str[:4] + "-" + text.str[4:])
    return pd.PeriodIndex(text, freq="M").to_series(index=raw.index)


def load_raw(path: Path, columns: dict[str, str] | None = None) -> pd.DataFrame:
    """CSV를 읽어 country / month / value 표로 바꾼다. 합계 행은 뺀다."""
    names = {**DEFAULT_COLUMNS, **(columns or {})}
    raw = pd.read_csv(path, dtype=str, encoding="utf-8-sig")

    missing = [col for col in names.values() if col not in raw.columns]
    if missing:
        raise DataCheckError(
            f"CSV에 열 {missing}이 없습니다. 실제 열: {list(raw.columns)}. "
            "run.py에 --country-col / --month-col / --value-col 로 열 이름을 넘겨 주세요."
        )

    table = pd.DataFrame(
        {
            "country": raw[names["country"]].str.strip(),
            "month": raw[names["month"]],
            "value": raw[names["value"]].str.replace(",", "", regex=False).str.strip(),
        }
    )
    table = table[~table["country"].isin(TOTAL_LABELS)].copy()
    table["month"] = _parse_month(table["month"])
    table["value"] = pd.to_numeric(table["value"], errors="coerce")
    return table.sort_values(["country", "month"]).reset_index(drop=True)


def find_problems(
    table: pd.DataFrame,
    first_month: pd.Period = FIRST_MONTH,
    last_month: pd.Period = LAST_MONTH,
) -> list[str]:
    """점검 기준(12/19 점검과 같음)에 어긋나는 점을 모두 찾아 돌려준다. 문제가 없으면 빈 목록.

    first_month: 데이터 시작 월. 기본은 2023-01, 과거 확장 데이터는 2018-01.
    last_month: 데이터 마지막 월. 기본은 2026-11(12/17 수집본).
    """
    problems = []

    countries = set(table["country"])
    if countries != set(COUNTRIES):
        problems.append(
            f"국가가 다릅니다. 빠짐: {sorted(set(COUNTRIES) - countries)}, "
            f"추가: {sorted(countries - set(COUNTRIES))}"
        )

    if table["value"].isna().any():
        problems.append(f"빈 값(또는 숫자가 아닌 값) {int(table['value'].isna().sum())}개")
    if (table["value"] <= 0).any():
        problems.append(
            f"0 이하 값 {int((table['value'] <= 0).sum())}개 (로그 증가율을 쓸 수 없음)"
        )

    duplicated = table.duplicated(["country", "month"])
    if duplicated.any():
        problems.append(f"국가·월 중복 {int(duplicated.sum())}개")

    expected_months = pd.period_range(first_month, last_month, freq="M")
    for country, group in table.groupby("country"):
        months = set(group["month"])
        lacking = [str(m) for m in expected_months if m not in months]
        extra = [str(m) for m in sorted(months) if m not in set(expected_months)]
        if lacking:
            problems.append(f"{country}: 빠진 달 {lacking}")
        if extra:
            problems.append(f"{country}: 기간 밖의 달 {extra}")

    expected_rows = len(COUNTRIES) * len(expected_months)
    if len(table) != expected_rows:
        problems.append(f"행 수 {len(table)} (기대 {expected_rows})")

    return problems


def complete_last_month(table: pd.DataFrame) -> pd.Period:
    """14개국 값이 모두 있는 마지막 달. 일부 나라만 나온 달은 아직 집계 중으로 본다."""
    known = table[table["value"].notna() & table["country"].isin(COUNTRIES)]
    counts = known.groupby("month")["country"].nunique()
    full = counts[counts == len(COUNTRIES)]
    if full.empty:
        raise DataCheckError("14개국 값이 모두 있는 달이 없습니다.")
    return full.index.max()


def load_checked(
    path: Path,
    columns: dict[str, str] | None = None,
    first_month: pd.Period = FIRST_MONTH,
    last_month: pd.Period | None = LAST_MONTH,
) -> pd.DataFrame:
    """CSV를 읽고 점검까지 통과한 표만 돌려준다. 문제가 있으면 DataCheckError.

    last_month=None이면 14개국이 모두 있는 마지막 달(complete_last_month)까지만 쓴다.
    그 뒤의 일부 나라만 있는 달은 버린다(새 실적 확인 도구용).
    """
    table = load_raw(path, columns)
    if last_month is None:
        last_month = complete_last_month(table)
        table = table[table["month"] <= last_month].reset_index(drop=True)
    problems = find_problems(table, first_month, last_month)
    if problems:
        raise DataCheckError("데이터 점검 실패:\n- " + "\n- ".join(problems))
    return table
