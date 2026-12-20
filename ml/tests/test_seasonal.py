import numpy as np
import pandas as pd
import pytest

from export_forecast import horizon as hz
from export_forecast.data import COUNTRIES
from export_forecast.seasonal import add_seasonal_baselines, month_index

SEASON = np.array([0.8, 0.9, 1.0, 1.1, 1.2, 1.0, 0.9, 1.0, 1.1, 1.0, 0.95, 1.05])


def _series(level_growth: float = 0.0) -> pd.DataFrame:
    """계절 패턴(SEASON) × 성장. 나라마다 규모만 다르다."""
    months = pd.period_range("2018-01", "2026-11", freq="M")
    rows = []
    for i, country in enumerate(COUNTRIES):
        for t, m in enumerate(months):
            value = 100 * (i + 1) * SEASON[m.month - 1] * np.exp(level_growth * t)
            rows.append((country, m, value))
    return pd.DataFrame(rows, columns=["country", "month", "value"])


def test_month_index_uses_only_complete_years_and_averages_to_one():
    series = _series()
    usa = series[series["country"] == "USA"].set_index("month")["value"]
    index = month_index(usa, pd.Period("2020-11", "M"))  # 2018·2019만 완결
    np.testing.assert_allclose(index, SEASON / SEASON.mean())
    assert index.mean() == pytest.approx(1.0)
    assert month_index(usa, pd.Period("2018-11", "M")) is None  # 완결된 해가 없음


@pytest.mark.parametrize("h", hz.HORIZONS)
def test_seas_ma3_is_exact_on_pure_seasonal_series(h):
    series = _series()
    table = add_seasonal_baselines(series, hz.build_horizon_table(series, h))
    rows = table[table["month"].isin(pd.period_range("2025-06", "2026-05", freq="M"))]
    np.testing.assert_allclose(rows["seas_ma3"], rows["actual"])


@pytest.mark.parametrize("h", hz.HORIZONS)
def test_yoy_growth_is_exact_on_steady_growth_with_season(h):
    series = _series(level_growth=0.02)
    table = add_seasonal_baselines(series, hz.build_horizon_table(series, h))
    rows = table[table["month"].isin(pd.period_range("2025-06", "2026-05", freq="M"))]
    # y[o+h-12] × (y[o-2..o] / y[o-14..o-12]) = 계절 같고 성장률 일정이면 정확히 맞는다
    np.testing.assert_allclose(rows["yoy_growth"], rows["actual"])


@pytest.mark.parametrize("h", hz.HORIZONS)
def test_baselines_use_only_values_up_to_origin(series, h):
    target = pd.Period("2026-06", "M")
    origin = target - h
    changed = series.copy()
    changed.loc[changed["month"] > origin, "value"] *= 3.0

    def at_origin(data):
        table = add_seasonal_baselines(data, hz.build_horizon_table(data, h))
        return table[table["origin_month"] == origin][["seas_ma3", "yoy_growth"]].to_numpy()

    np.testing.assert_allclose(at_origin(series), at_origin(changed))
    assert np.isfinite(at_origin(series)).all()


def test_evaluate_months_scores_extra_baselines(series):
    table = add_seasonal_baselines(series, hz.build_horizon_table(series, 2))
    columns = {"moving_average_3": "ma_3", "seas_ma3": "seas_ma3", "yoy_growth": "yoy_growth"}
    out = hz.evaluate_months(table, [pd.Period("2026-06", "M")], {}, baselines=columns)
    assert set(out["model"]) == set(columns) and len(out) == 14 * 3


def test_run_seasonal_end_to_end_on_synthetic_data(tmp_path, monkeypatch):
    from export_forecast import run_seasonal

    rng = np.random.default_rng(0)
    series = _series(level_growth=0.01)
    series["value"] *= rng.lognormal(0, 0.1, len(series))
    monkeypatch.setattr(run_seasonal, "load_checked", lambda *a, **k: series)
    monkeypatch.setattr(run_seasonal, "file_sha256", lambda p: "x")
    data = tmp_path / "data.csv"
    out = tmp_path / "out"
    run_seasonal.main(["--data", str(data), "--out", str(out)])

    tl07 = pd.read_csv(out / "forecast_tl07_extended.csv")
    future = tl07[tl07["horizon"] > 0]
    assert len(future) == 14 * 3 and (future["base_period"] == "2026-11").all()
    assert (future["pred_low"] <= future["pred"]).all() and (
        future["pred"] <= future["pred_high"]
    ).all()
    assert tl07.loc[tl07["horizon"] == 0, "pred"].isna().all()
    assert (out / "forecast_4countries.png").exists()
    with pytest.raises(SystemExit):  # 두 번째 실행은 거부
        run_seasonal.main(["--data", str(data), "--out", str(out)])


# ---- [13] 추세를 뺀 계절 지수 (cma_index) 후보 A·B·C ----
from export_forecast.seasonal import add_cma_baselines, cma_index  # noqa: E402


def _one(series, country="USA"):
    return series[series["country"] == country].set_index("month")["value"]


def test_cma_index_is_aligned_on_pure_seasonal_series():
    usa = _one(_series())
    index, counts, last_center = cma_index(usa, pd.Period("2020-11", "M"))
    np.testing.assert_allclose(index, SEASON / SEASON.mean())  # 한 달 밀리면 실패한다
    assert last_center == pd.Period("2020-05", "M")  # 중심월 <= 기준월 - 6
    assert counts.sum() == len(pd.period_range("2018-07", "2020-05", freq="M"))


def test_cma_index_is_one_on_trend_without_season():
    months = pd.period_range("2018-01", "2024-12", freq="M")
    trend = pd.Series(100 + 5.0 * np.arange(len(months)), index=months)  # 계절 없이 오르기만
    index, _, _ = cma_index(trend, pd.Period("2024-12", "M"))
    np.testing.assert_allclose(index, 1.0, atol=1e-3)
    old = month_index(trend, pd.Period("2024-12", "M"))  # 그해 평균 방식은 성장을 계절로 잡는다
    assert old[0] < 0.9 and old[11] > 1.1


@pytest.mark.parametrize("h", hz.HORIZONS)
def test_cma_candidates_exact_on_pure_seasonal_series(h):
    series = _series()
    table = add_cma_baselines(series, hz.build_horizon_table(series, h))
    rows = table[table["month"].isin(pd.period_range("2025-06", "2026-05", freq="M"))]
    np.testing.assert_allclose(rows["seas_cma"], rows["actual"])
    np.testing.assert_allclose(rows["seas_half"], (rows["actual"] + rows["ma_3"]) / 2)


def test_seas_shape_keeps_three_month_mean_of_ma3(series):
    origin = pd.Period("2025-11", "M")
    preds = []
    for h in hz.HORIZONS:
        table = add_cma_baselines(series, hz.build_horizon_table(series, h))
        preds.append(table[table["origin_month"] == origin].set_index("country"))
    mean_shape = sum(p["seas_shape"] for p in preds) / 3
    np.testing.assert_allclose(mean_shape, preds[0]["ma_3"])


@pytest.mark.parametrize("h", hz.HORIZONS)
def test_cma_candidates_use_only_values_up_to_origin(series, h):
    origin = pd.Period("2026-06", "M") - h
    changed = series.copy()
    changed.loc[changed["month"] > origin, "value"] *= 3.0
    columns = ["seas_cma", "seas_half", "seas_shape", "cma_min_count"]

    def at_origin(data):
        table = add_cma_baselines(data, hz.build_horizon_table(data, h))
        return table[table["origin_month"] == origin][columns].to_numpy(float)

    np.testing.assert_allclose(at_origin(series), at_origin(changed))
    assert np.isfinite(at_origin(series)).all()


def test_run_seasonal_v2_end_to_end_on_synthetic_data(tmp_path, monkeypatch):
    import json

    from export_forecast import run_seasonal_v2 as v2

    rng = np.random.default_rng(1)
    series = _series(level_growth=0.01)
    series["value"] *= rng.lognormal(0, 0.1, len(series))
    monkeypatch.setattr(v2, "load_checked", lambda *a, **k: series)
    monkeypatch.setattr(v2, "file_sha256", lambda p: "x")
    out = tmp_path / "out"
    v2.main(["--data", str(tmp_path / "d.csv"), "--out", str(out)])

    decisions = json.loads((out / "decisions.json").read_text(encoding="utf-8"))
    assert {decisions[f"h{h}"]["chosen"] for h in hz.HORIZONS} <= set(v2.CHOICES)
    assert "seas_ma3" not in decisions["h1"]["checks"]  # 참고용은 고르는 후보가 아니다
    records = pd.read_csv(out / "index_records.csv")
    assert len(records) == 14 * 15 and (records["cma_min_count"] >= 1).all()
    tl07 = pd.read_csv(out / "forecast_tl07_extended.csv")
    assert len(tl07[tl07["horizon"] > 0]) == 14 * 3
    with pytest.raises(SystemExit):
        v2.main(["--data", str(tmp_path / "d.csv"), "--out", str(out)])
