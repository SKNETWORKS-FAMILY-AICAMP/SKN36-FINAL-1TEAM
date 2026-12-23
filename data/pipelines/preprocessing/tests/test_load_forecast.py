# load_forecast.py 테스트 — DB 없이 합성 파일로 검사 규칙과 SQL 글자만 본다
import csv

import load_forecast as lf
import pytest
from _common import CheckError

BASE = "2026-11"
AT = "2026-12-19T20:42:10+09:00"


def row(country, period, horizon, actual="", value="", **change):
    model = f"moving_average_3_h{horizon}_o{BASE}" if horizon else "actual"
    return {
        "country_code": country,
        "period": period,
        "horizon": str(horizon),
        "actual": actual,
        "value": value,
        "lower_value": "11.5" if horizon else "",
        "upper_value": "22.5" if horizon else "",
        "unit": "usd_k",
        "model_version": model,
        "base_period": BASE,
        "created_at": AT,
    } | change


@pytest.fixture
def rows():
    return [
        r
        for c in ("JPN", "USA")
        for r in (
            row(c, "2026-10", 0, "10.0"),
            row(c, "2026-11", 0, "20.0"),
            row(c, "2026-12", 1, value="15.5"),
            row(c, "2027-01", 2, value="15.5"),
            row(c, "2027-02", 3, value="15.5"),
        )
    ]


def save(tmp_path, rows, cols=lf.COLS):
    path = tmp_path / "forecast.csv"
    with open(path, "w", encoding="utf-8", newline="") as f:
        w = csv.DictWriter(f, cols, extrasaction="ignore")
        w.writeheader()
        w.writerows(rows)
    return str(path)


def test_reads_only_forecast_rows_with_range(tmp_path, rows):
    actual, forecast, base = lf.read_forecast(save(tmp_path, rows))
    assert (len(actual), len(forecast), base) == (4, 6, BASE)
    assert forecast[0]["created_at"] == "2026-12-19 11:42:10"  # 한국 시각 → UTC
    assert {(r["lower_value"], r["upper_value"]) for r in forecast} == {("11.5", "22.5")}
    sql = lf.script(actual, forecast, base)
    insert = sql[sql.index("INSERT INTO market_indicators") :]
    assert "'11.5', '22.5'" in insert
    assert "f.lower_value::numeric, f.upper_value::numeric" in insert


@pytest.mark.parametrize(
    "change",
    [
        {"lower_value": ""},
        {"upper_value": ""},
        {"lower_value": "x"},
        {"upper_value": "NaN"},
        {"lower_value": "-1"},
        {"lower_value": "22.5", "upper_value": "11.5"},  # 뒤집힘
        {"lower_value": "15.6"},  # 예측(15.5)이 하한보다 작음
        {"upper_value": "15.4"},  # 예측이 상한보다 큼
    ],
)
def test_wrong_range_stops_with_line_number(tmp_path, rows, change):
    rows[2] |= change  # 머리글이 1번째 줄이라 파일의 4번째 줄
    with pytest.raises(CheckError, match="4번째 줄 JPN 2026-12"):
        lf.read_forecast(save(tmp_path, rows))


def test_range_may_touch_forecast(tmp_path, rows):
    rows[2] |= {"lower_value": "15.5", "upper_value": "15.5"}
    assert len(lf.read_forecast(save(tmp_path, rows))[1]) == 6


def test_replaces_only_same_model_and_base(tmp_path, rows):
    sql = lf.script(*lf.read_forecast(save(tmp_path, rows)))
    delete = sql[sql.index("DELETE") : sql.index("INSERT INTO market_indicators")]
    assert (
        f"base_period = '{BASE}'" in delete
        and "starts_with(model_version, 'moving_average_3_h')" in delete
    )


@pytest.mark.parametrize(
    "index, change",
    [
        (2, {"model_version": f"seas_half_h1_o{BASE}"}),  # 실험안
        (2, {"period": "2027-03"}),  # 기준월과 안 맞는 월
        (2, {"unit": "usd"}),
        (2, {"value": ""}),
        (2, {"value": "NaN"}),
        (2, {"value": "-1"}),
        (2, {"horizon": "4"}),
        (2, {"base_period": "2026-10"}),
        (2, {"created_at": "2026-12-19T11:42:10"}),  # 시간대 없음
        (0, {"actual": "1); DROP TABLE x; --"}),
        (0, {"country_code": "J'P"}),
        (0, {"period": "2026-11"}),  # 중복
    ],
)
def test_wrong_file_stops(tmp_path, rows, index, change):
    rows[index] |= change
    with pytest.raises(CheckError):
        lf.read_forecast(save(tmp_path, rows))


def test_missing_month_or_column_stops(tmp_path, rows):
    with pytest.raises(CheckError):
        lf.read_forecast(save(tmp_path, rows[:-1]))
    with pytest.raises(CheckError):
        lf.read_forecast(save(tmp_path, rows, lf.COLS[:-1]))


def test_add_months_over_year():
    assert [lf.add_months("2026-11", n) for n in (0, 1, 2, 3)] == [
        "2026-11",
        "2026-12",
        "2027-01",
        "2027-02",
    ]
