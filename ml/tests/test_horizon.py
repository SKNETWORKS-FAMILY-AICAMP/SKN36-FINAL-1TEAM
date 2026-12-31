import numpy as np
import pandas as pd
import pytest

from export_forecast import horizon as hz
from export_forecast.features import NUMERIC_FEATURES, TARGET, build_table
from export_forecast.metrics import wape
from export_forecast.models import ridge_trainer

TEST_MONTHS = pd.period_range("2026-06", "2026-11", freq="M")
FEATURES = [*NUMERIC_FEATURES, "lag_1", "ma_3", "month_of_year"]


def test_h1_matches_existing_table(series):
    """h=1이면 기존 1개월 학습 표와 같아야 한다(기존 결과 재현)."""
    old = build_table(series).set_index(["country", "month"])
    new = hz.labeled(hz.build_horizon_table(series, 1)).set_index(["country", "month"])
    assert new.index.equals(old.index)
    for column in [*FEATURES, "actual", TARGET]:
        np.testing.assert_allclose(new[column], old[column], err_msg=column)
    np.testing.assert_allclose(new["seasonal_h"], old["lag_12"])


@pytest.mark.parametrize("h", hz.HORIZONS)
def test_month_feature_and_seasonal_follow_target_month(series, h):
    table = hz.build_horizon_table(series, h)
    assert (table["month"] == table["origin_month"] + h).all()
    assert (table["month_of_year"] == table["month"].dt.month).all()
    value = series.set_index(["country", "month"])["value"]
    row = hz.labeled(table).iloc[-1]
    assert row["seasonal_h"] == pytest.approx(value[(row["country"], row["month"] - 12)])
    assert row["lag_1"] == pytest.approx(value[(row["country"], row["origin_month"])])


@pytest.mark.parametrize("h", hz.HORIZONS)
def test_values_after_origin_do_not_change_inputs_or_training(series, h):
    """기준월 뒤의 값을 모두 바꿔도 그 기준월의 특징과 학습 행은 그대로여야 한다(누수 없음)."""
    target_month = pd.Period("2026-06", "M")
    origin = target_month - h
    changed = series.copy()
    changed.loc[changed["month"] > origin, "value"] *= 7.0

    def snapshot(data):
        table = hz.build_horizon_table(data, h)
        inputs = table[table["origin_month"] == origin][["country", *FEATURES]]
        train = hz.train_rows_for(table, target_month)
        return inputs.reset_index(drop=True), train.reset_index(drop=True)

    (inputs_a, train_a), (inputs_b, train_b) = snapshot(series), snapshot(changed)
    pd.testing.assert_frame_equal(inputs_a, inputs_b)
    pd.testing.assert_frame_equal(train_a, train_b)
    assert train_a["month"].max() <= origin


@pytest.mark.parametrize("h", hz.HORIZONS)
def test_each_horizon_has_same_84_test_pairs(series, h):
    table = hz.build_horizon_table(series, h)
    predictions = hz.evaluate_months(table, TEST_MONTHS, {"ridge": ridge_trainer(1.0)})
    for _, group in predictions.groupby("model"):
        assert len(group) == 84
        assert not group.duplicated(["country", "month"]).any()
        assert np.isfinite(group[["actual", "pred"]].to_numpy(float)).all()
        assert set(group["month"]) == set(TEST_MONTHS)


def test_scaler_is_fit_on_training_rows_only(series):
    table = hz.build_horizon_table(series, 2)
    train = hz.train_rows_for(table, pd.Period("2026-06", "M"))
    pipeline = ridge_trainer(1.0)(train).__self__
    scaler = pipeline.named_steps["prep"].named_transformers_["num"]
    np.testing.assert_allclose(scaler.mean_, train[list(NUMERIC_FEATURES)].mean())


def test_future_rows_have_inputs_without_actuals(series):
    last = series["month"].max()
    for h in hz.HORIZONS:
        table = hz.build_horizon_table(series, h)
        future = table[table["origin_month"] == last]
        assert len(future) == 14
        assert future["actual"].isna().all()
        assert future[FEATURES].notna().all().all()
        assert (future["month"] == last + h).all()


def test_adopt_prefers_baseline_on_tie():
    scores = pd.DataFrame({"wape": [0.15, 0.15]}, index=["ridge", "ma3"])
    assert hz.adopt(scores, "ridge", "ma3") == "ma3"
    scores.loc["ridge", "wape"] = 0.149
    assert hz.adopt(scores, "ridge", "ma3") == "ridge"


def test_pooled_wape_is_not_mean_of_country_wapes():
    frame = pd.DataFrame(
        {
            "model": "m",
            "country": ["USA", "ESP"],
            "actual": [1000.0, 10.0],
            "pred": [900.0, 20.0],
        }
    )
    assert hz.pooled_wape(frame)["m"] == pytest.approx(wape(frame["actual"], frame["pred"]))
    assert hz.pooled_wape(frame)["m"] != pytest.approx((0.1 + 1.0) / 2)
