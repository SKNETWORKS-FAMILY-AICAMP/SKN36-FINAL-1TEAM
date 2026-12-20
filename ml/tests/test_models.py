import numpy as np
import pandas as pd

from export_forecast import models
from export_forecast.features import TARGET, build_table
from export_forecast.split import rolling_folds, split_test


def _dev_and_folds(series, n_folds=3):
    dev, _ = split_test(build_table(series))
    return dev, rolling_folds(dev, n_folds=n_folds)


def test_early_stopping_uses_only_the_end_of_training_window(series):
    dev, folds = _dev_and_folds(series)
    train = dev.loc[folds[0].train_index]

    inner, stop = models.early_stopping_split(train)

    assert inner["month"].max() < stop["month"].min()
    assert stop["month"].nunique() == models.EARLY_STOPPING_MONTHS
    # 조기 종료용 달도 검증 달보다 앞선다(검증 달을 쓰지 않음)
    assert stop["month"].max() < folds[0].valid_month


def test_ridge_predictions_cover_each_validation_month(series):
    dev, folds = _dev_and_folds(series)

    result = models.predict_on_folds(dev, folds, "ridge", models.ridge_trainer(1.0))

    assert len(result) == 14 * len(folds)
    assert np.isfinite(result["pred"]).all()
    assert (result["pred"] > 0).all()


def test_ridge_ignores_validation_rows_when_training(series):
    """검증 달의 목표값을 바꿔도 그 달의 예측은 같아야 한다(검증 달로 학습하지 않음)."""
    dev, folds = _dev_and_folds(series)
    changed = dev.copy()
    changed.loc[folds[-1].valid_index, TARGET] += 5.0

    before = models.predict_on_folds(dev, folds, "r", models.ridge_trainer(1.0))
    after = models.predict_on_folds(changed, folds, "r", models.ridge_trainer(1.0))

    last = before["month"] == folds[-1].valid_month
    assert np.allclose(before.loc[last, "pred"], after.loc[last, "pred"])


def test_lgbm_runs_and_logs_rounds(series):
    dev, folds = _dev_and_folds(series)
    rounds: list[int] = []

    result = models.predict_on_folds(dev, folds, "lgbm", models.lgbm_trainer(7, rounds))

    assert len(result) == 14 * len(folds)
    assert np.isfinite(result["pred"]).all()
    assert len(rounds) == len(folds) and all(r >= 1 for r in rounds)


def test_lgbm_is_reproducible(series):
    dev, folds = _dev_and_folds(series, n_folds=2)

    first = models.predict_on_folds(dev, folds, "a", models.lgbm_trainer(7))
    second = models.predict_on_folds(dev, folds, "a", models.lgbm_trainer(7))

    pd.testing.assert_series_equal(first["pred"], second["pred"])
