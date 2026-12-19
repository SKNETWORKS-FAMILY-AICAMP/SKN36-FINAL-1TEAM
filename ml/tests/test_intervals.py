import json

import numpy as np
import pandas as pd
import pytest

from export_forecast import run_intervals as ri
from export_forecast.data import COUNTRIES


def _series():
    rng = np.random.default_rng(5)
    months = pd.period_range("2018-01", "2026-11", freq="M")
    rows = []
    for i, country in enumerate(COUNTRIES):
        noise = 0.05 + 0.02 * i  # 나라마다 출렁임이 다르다
        for t, m in enumerate(months):
            season = 0.1 * np.sin(2 * np.pi * m.month / 12)
            rows.append(
                (country, m, 100 * (i + 1) * np.exp(0.01 * t + season + rng.normal(0, noise)))
            )
    return pd.DataFrame(rows, columns=["country", "month", "value"])


def test_pinball_loss():
    y = np.array([10.0, 10.0])
    q = np.array([8.0, 12.0])
    np.testing.assert_allclose(ri.pinball(y, q, 0.1), [0.2, 1.8])
    np.testing.assert_allclose(ri.pinball(y, q, 0.9), [1.8, 0.2])


def test_intervals_use_only_errors_known_at_origin():
    bt = ri.backtest(_series())
    month = pd.Period("2025-06", "M")
    base = ri.intervals_for(bt, [month])
    changed = bt.copy()
    changed.loc[changed["month"] > month - 3, "r"] *= 10  # 기준월 뒤 오차를 바꿔도
    later = ri.intervals_for(changed, [month])
    h3 = (base["horizon"] == 3) & (later["horizon"] == 3)
    np.testing.assert_allclose(base.loc[h3, "country_low"], later.loc[h3, "country_low"])
    assert (
        base.groupby("horizon")["n_errors"].first().diff().dropna() < 0
    ).all()  # h가 클수록 적다


def test_country_quantiles_differ_and_shrink_is_between():
    bt = ri.backtest(_series())
    qs = ri.quantile_set(bt[(bt["model"] == "moving_average_3") & (bt["horizon"] == 1)])
    widths = [q["country"][1] - q["country"][0] for q in qs.values()]
    assert max(widths) > min(widths) * 1.5
    for q in qs.values():
        assert (
            min(q["pooled"][0], q["country"][0])
            <= q["shrink50"][0]
            <= max(q["pooled"][0], q["country"][0])
        )


def test_run_intervals_end_to_end(tmp_path, monkeypatch):
    monkeypatch.setattr(ri, "load_checked", lambda *a, **k: _series())
    monkeypatch.setattr(ri, "file_sha256", lambda p: "x")
    out = tmp_path / "out"
    ri.main(["--data", str(tmp_path / "d.csv"), "--out", str(out)])
    chosen = json.loads((out / "decisions.json").read_text(encoding="utf-8"))["chosen"]
    assert set(chosen) == set(ri.POINTS)
    final = pd.read_csv(out / "forecast_intervals_v2.csv")
    assert len(final) == 14 * 3 * 2
    assert (final["pred_low"] <= final["pred"]).all() and (
        final["pred"] <= final["pred_high"]
    ).all()
    with pytest.raises(SystemExit):
        ri.main(["--data", str(tmp_path / "d.csv"), "--out", str(out)])
