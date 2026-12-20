import json

import numpy as np
import pandas as pd
import pytest

from export_forecast import run_hybrid
from export_forecast.data import COUNTRIES


def _series():
    rng = np.random.default_rng(3)
    months = pd.period_range("2018-01", "2026-11", freq="M")
    rows = []
    for i, country in enumerate(COUNTRIES):
        for t, m in enumerate(months):
            season = 0.1 * np.sin(2 * np.pi * m.month / 12)
            rows.append(
                (country, m, 100 * (i + 1) * np.exp(0.01 * t + season + rng.normal(0, 0.1)))
            )
    return pd.DataFrame(rows, columns=["country", "month", "value"])


def test_hybrid_uses_seas_cma_only_for_usa():
    preds = run_hybrid.predict(_series(), pd.period_range("2026-01", "2026-03", freq="M"))
    assert run_hybrid.same_outside_usa(preds)
    usa = preds[preds["country"] == "USA"].pivot_table(
        index=["horizon", "month"], columns="model", values="pred"
    )
    np.testing.assert_allclose(usa[run_hybrid.HYBRID], usa["seas_cma"])
    broken = preds.copy()
    broken.loc[(broken["model"] == run_hybrid.HYBRID) & (broken["country"] == "JPN"), "pred"] += 1
    assert not run_hybrid.same_outside_usa(broken)


def test_run_hybrid_end_to_end(tmp_path, monkeypatch):
    monkeypatch.setattr(run_hybrid, "load_checked", lambda *a, **k: _series())
    monkeypatch.setattr(run_hybrid, "file_sha256", lambda p: "x")
    out = tmp_path / "out"
    run_hybrid.main(["--data", str(tmp_path / "d.csv"), "--out", str(out)])
    decisions = json.loads((out / "decisions.json").read_text(encoding="utf-8"))
    assert set(decisions) == {"h1", "h2", "h3"}
    assert len(decisions["h1"]["half_gaps_vs_ma3"]) == 2
    with pytest.raises(SystemExit):
        run_hybrid.main(["--data", str(tmp_path / "d.csv"), "--out", str(out)])
