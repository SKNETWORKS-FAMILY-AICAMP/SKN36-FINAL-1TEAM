import numpy as np
import pandas as pd
import pytest

from export_forecast import candidates as cand
from export_forecast import horizon as hz

TARGET_MONTH = pd.Period("2026-06", "M")


def test_catboost_predicts_finite_growth(series):
    table = hz.build_horizon_table(series, 1)
    train = hz.train_rows_for(table, TARGET_MONTH)
    rounds: list[int] = []
    predict = cand.catboost_trainer(1, rounds)(train)
    out = predict(table[table["month"] == TARGET_MONTH])
    assert out.shape == (14,) and np.isfinite(out).all()
    assert len(rounds) == 1 and rounds[0] >= 1


def test_catboost_is_deterministic(series):
    table = hz.build_horizon_table(series, 2)
    train = hz.train_rows_for(table, TARGET_MONTH)
    rows = table[table["month"] == TARGET_MONTH]
    a = cand.catboost_trainer(2)(train)(rows)
    b = cand.catboost_trainer(2)(train)(rows)
    np.testing.assert_allclose(a, b)


@pytest.mark.parametrize("h", hz.HORIZONS)
def test_theta_uses_only_values_up_to_origin(series, h):
    """기준월 뒤의 값을 바꿔도 Theta 예측은 같아야 한다."""
    origin = TARGET_MONTH - h
    changed = series.copy()
    changed.loc[changed["month"] > origin, "value"] *= 5.0

    def run(data):
        table = hz.build_horizon_table(data, h)
        return cand.theta_predictions(data, table, [TARGET_MONTH])["pred"].to_numpy()

    before, after = run(series), run(changed)
    np.testing.assert_allclose(before, after)
    assert len(before) == 14 and np.isfinite(before).all() and (before > 0).all()


def _frame(scores_by_month: dict[str, list[float]]) -> pd.DataFrame:
    """모델별 월 오차를 actual=100, pred=100+오차인 행으로 만든다(국가 1개)."""
    months = pd.period_range("2025-06", periods=12, freq="M")
    rows = []
    for model, errors in scores_by_month.items():
        for month, err in zip(months, errors, strict=True):
            rows.append({"model": model, "month": month, "actual": 100.0, "pred": 100.0 + err})
    return pd.DataFrame(rows)


HALVES = (
    pd.period_range("2025-06", periods=6, freq="M"),
    pd.period_range("2025-12", periods=6, freq="M"),
)


def test_select_needs_margin_and_both_halves():
    base = [10.0] * 12
    frame = _frame(
        {
            "ma3": base,
            "naive": [12.0] * 12,
            "good": [8.0] * 12,  # 2%p 낮음, 두 절반 모두 우세 → 통과
            "front_only": [2.0] * 6 + [11.0] * 6,  # 평균은 낮지만 뒤 절반에서 짐 → 탈락
            "tiny": [9.5] * 12,  # 0.5%p만 낮음 → 탈락
        }
    )
    result = cand.select(frame, ["good", "front_only", "tiny"], ["ma3", "naive"], HALVES)
    assert result["best_baseline"] == "ma3"
    assert result["provisional_candidate"] == "good"
    assert result["checks"]["front_only"]["halves_ok"] == [True, False]
    assert not result["checks"]["tiny"]["margin_ok"]


def test_select_keeps_baseline_when_nothing_passes():
    frame = _frame({"ma3": [10.0] * 12, "naive": [11.0] * 12, "m": [9.8] * 12})
    result = cand.select(frame, ["m"], ["ma3", "naive"], HALVES)
    assert result["provisional_candidate"] is None


def test_compare_refuses_second_run(csv_path, tmp_path, monkeypatch):
    from export_forecast import run_compare

    out = tmp_path / "compare"
    out.mkdir()
    (out / "settings.json").write_text("{}", encoding="utf-8")
    with pytest.raises(SystemExit):
        run_compare.main(["--data", str(csv_path), "--out", str(out)])
    assert (out / "settings.json").read_text(encoding="utf-8") == "{}"


def test_invalid_candidate_is_excluded_not_partially_scored():
    frame = _frame({"ma3": [10.0] * 12, "naive": [11.0] * 12, "bad": [0.0] * 12})
    frame["country"] = "USA"
    frame.loc[(frame["model"] == "bad") & (frame["month"] == frame["month"].min()), "pred"] = -5.0
    invalid = cand.invalid_models(frame, expected_rows=12)
    assert set(invalid) == {"bad"}
    result = cand.select(frame, ["bad"], ["ma3", "naive"], HALVES, invalid=invalid)
    assert result["provisional_candidate"] is None and "invalid" in result["checks"]["bad"]


def test_tie_prefers_earlier_candidate():
    frame = _frame({"ma3": [10.0] * 12, "naive": [11.0] * 12, "a": [7.0] * 12, "b": [7.0] * 12})
    assert cand.select(frame, ["b", "a"], ["ma3", "naive"], HALVES)["provisional_candidate"] == "b"


def test_early_stopping_split_keeps_horizon_gap(series):
    from export_forecast.models import early_stopping_split

    table = hz.labeled(hz.build_horizon_table(series, 3))
    train = hz.train_rows_for(table, TARGET_MONTH)
    inner, stop = early_stopping_split(train, h=3)
    first_stop = stop["month"].min()
    assert inner["month"].max() <= first_stop - 3
    assert stop["month"].nunique() == 3
