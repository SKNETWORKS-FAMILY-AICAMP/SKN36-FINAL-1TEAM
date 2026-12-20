import pandas as pd
import pytest

from export_forecast.data import DataCheckError, find_problems, load_checked, load_raw


def test_load_checked_reads_csv_and_drops_total_row(csv_path):
    table = load_checked(csv_path)

    assert len(table) == 658
    assert "총계" not in set(table["country"])
    assert table["value"].dtype.kind == "f"


def test_missing_column_names_actual_columns(csv_path):
    with pytest.raises(DataCheckError, match="실제 열"):
        load_raw(csv_path, {"value": "export_usd"})


@pytest.mark.parametrize("raw", ["2023-01", "2023.01", "2023/01", "202301"])
def test_month_formats_are_parsed(tmp_path, raw):
    path = tmp_path / "one.csv"
    pd.DataFrame([{"country": "USA", "month": raw, "value": "1,000"}]).to_csv(path, index=False)

    table = load_raw(path, {"country": "country", "month": "month", "value": "value"})

    assert table.loc[0, "month"] == pd.Period("2023-01", freq="M")
    assert table.loc[0, "value"] == 1000.0


def test_clean_series_has_no_problems(series):
    assert find_problems(series) == []


def test_detects_missing_month(series):
    broken = series.drop(index=series.index[5])

    problems = find_problems(broken)

    assert any("빠진 달" in p for p in problems)
    assert any("행 수" in p for p in problems)


def test_detects_duplicate_zero_and_unknown_country(series):
    broken = pd.concat([series, series.iloc[[0]]], ignore_index=True)
    broken.loc[1, "value"] = 0
    broken.loc[2, "country"] = "KOR"

    problems = " / ".join(find_problems(broken))

    assert "중복" in problems
    assert "0 이하" in problems
    assert "KOR" in problems
