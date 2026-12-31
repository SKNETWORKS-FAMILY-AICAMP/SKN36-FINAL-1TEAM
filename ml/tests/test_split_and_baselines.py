import numpy as np
import pandas as pd

from export_forecast import baselines
from export_forecast.features import build_table
from export_forecast.metrics import mape, wape
from export_forecast.split import rolling_folds, split_test


def test_test_split_is_last_six_months(series):
    dev, test = split_test(build_table(series))

    assert sorted(test["month"].unique()) == list(pd.period_range("2026-06", "2026-11", freq="M"))
    assert dev["month"].max() == pd.Period("2026-05", "M")
    assert len(test) == 14 * 6


def test_folds_train_only_on_earlier_months(series):
    dev, _ = split_test(build_table(series))

    folds = rolling_folds(dev)

    assert len(folds) == 12
    assert folds[0].valid_month == pd.Period("2025-06", "M")
    for fold in folds:
        assert dev.loc[fold.train_index, "month"].max() < fold.valid_month
        assert set(dev.loc[fold.valid_index, "month"]) == {fold.valid_month}


def test_metrics():
    assert wape([100, 100], [90, 120]) == 0.15
    assert np.isclose(mape([100, 200], [90, 220]), 0.1)


def test_baselines_use_past_values(series):
    table = build_table(series)
    dev, _ = split_test(table)
    folds = rolling_folds(dev)

    predictions = baselines.evaluate_on_folds(table, folds)

    assert set(predictions["model"]) == set(baselines.BASELINES)
    assert len(predictions) == 3 * 14 * 12
    naive = predictions[predictions["model"] == "naive"].reset_index(drop=True)
    valid = table.loc[pd.Index([]).append([f.valid_index for f in folds])].reset_index(drop=True)
    assert np.allclose(naive["pred"], valid["lag_1"])


def test_scores_tables(series):
    table = build_table(series)
    dev, _ = split_test(table)
    predictions = baselines.evaluate_on_folds(table, rolling_folds(dev))

    overall = baselines.overall_scores(predictions)
    by_country = baselines.country_scores(predictions)

    assert list(overall.columns) == ["wape", "mae", "mape", "n"]
    assert overall["wape"].is_monotonic_increasing
    assert by_country.shape == (14, 3)
