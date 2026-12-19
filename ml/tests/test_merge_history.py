import pandas as pd
import pytest

from export_forecast.data import COUNTRIES, DEFAULT_COLUMNS, LAST_MONTH, load_checked
from export_forecast.merge_history import merge

NAMES = {iso: f"나라{i}" for i, iso in enumerate(COUNTRIES)}
BASE_COLUMNS = [
    "기간", "iso3", "국가", "HS코드", "품목명", "수출중량_톤",
    "수출금액_천달러", "수입중량_톤", "수입금액_천달러", "무역수지_천달러",
]  # fmt: skip


def _write_base(path, months):
    rows = [
        [str(m), iso, NAMES[iso], "3304991000", "기초화장용 제품류", 1.0, 100 + i, 0.0, 0, 100 + i]
        for m in months
        for i, iso in enumerate(COUNTRIES)
    ]
    pd.DataFrame(rows, columns=BASE_COLUMNS).to_csv(path, index=False, encoding="utf-8-sig")


def _write_year(directory, year, drop=None):
    header = ["기간", "국가", "HS코드", "품목명", "수출 중량", "수출 금액"]
    header += ["수입 중량", "수입 금액", "무역수지"]
    rows = [["총계", "-", "-", "-", 0, 0, 0, 0, 0]]
    for month in pd.period_range(f"{year}-01", f"{year}-12", freq="M"):
        for i, iso in enumerate(COUNTRIES):
            if NAMES[iso] != drop:
                item = [str(month), NAMES[iso], "3304991000", "기초화장용 제품류"]
                rows.append([*item, 1, 50 + i, 0, 0, 50])
        rows.append([str(month), "다른나라", "3304991000", "기초화장용 제품류", 1, 9, 0, 0, 9])
    pd.DataFrame(rows, columns=header).to_csv(
        directory / f"customs_3304991000_{year}.csv", index=False, encoding="utf-8-sig"
    )


def test_merge_adds_history_and_passes_check(tmp_path):
    base = tmp_path / "base.csv"
    _write_base(base, pd.period_range("2023-01", LAST_MONTH, freq="M"))
    for year in (2021, 2022):
        _write_year(tmp_path, year)
    merged = merge(base, tmp_path, [2021, 2022])
    assert merged["기간"].min() == "2021-01" and "다른나라" not in set(merged["국가"])
    out = tmp_path / "merged.csv"
    merged.to_csv(out, index=False, encoding="utf-8-sig")
    series = load_checked(out, DEFAULT_COLUMNS, pd.Period("2021-01", "M"))
    assert len(series) == 14 * len(pd.period_range("2021-01", LAST_MONTH, freq="M"))
    # 과거 값은 연도별 파일의 '수출 금액', 기존 기간 값은 기존 파일 그대로
    usa = series[series["country"] == "USA"].set_index("month")["value"]
    i = list(COUNTRIES).index("USA")
    assert usa[pd.Period("2022-12", "M")] == 50 + i
    assert usa[pd.Period("2023-01", "M")] == 100 + i


def test_merge_stops_when_country_name_missing(tmp_path):
    base = tmp_path / "base.csv"
    _write_base(base, pd.period_range("2023-01", LAST_MONTH, freq="M"))
    _write_year(tmp_path, 2022, drop=NAMES["USA"])
    with pytest.raises(ValueError, match="없는 나라"):
        merge(base, tmp_path, [2022])


def test_default_check_still_expects_2023_start(tmp_path):
    base = tmp_path / "base.csv"
    _write_base(base, pd.period_range("2023-01", LAST_MONTH, freq="M"))
    _write_year(tmp_path, 2022)
    out = tmp_path / "merged.csv"
    merge(base, tmp_path, [2022]).to_csv(out, index=False, encoding="utf-8-sig")
    with pytest.raises(Exception, match="기간 밖의 달"):
        load_checked(out, DEFAULT_COLUMNS)  # 시작 월을 안 주면 2023-01 기준으로 점검
