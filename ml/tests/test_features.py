import numpy as np
import pandas as pd

from export_forecast.features import TARGET, build_table, to_level


def test_table_size_drops_first_13_months(series):
    table = build_table(series)

    # 47개월 중 앞 13개월은 yoy_log(13개월 전 값) 때문에 빠진다 → 국가당 34행
    assert len(table) == 14 * 34
    assert table["month"].min() == pd.Period("2024-02", freq="M")
    assert table.notna().all().all()


def test_lags_and_target_match_raw_values(series):
    table = build_table(series)
    usa = series[series["country"] == "USA"].set_index("month")["value"]
    row = table[(table["country"] == "USA") & (table["month"] == pd.Period("2025-06", "M"))].iloc[0]

    assert row["lag_1"] == usa[pd.Period("2025-05", "M")]
    assert row["lag_12"] == usa[pd.Period("2024-06", "M")]
    assert np.isclose(
        row["ma_3"], usa[pd.Period("2025-03", "M") : pd.Period("2025-05", "M")].mean()
    )
    assert np.isclose(row[TARGET], np.log(usa[pd.Period("2025-06", "M")] / row["lag_1"]))


def test_features_do_not_use_the_target_month(series):
    """대상 월의 값을 바꿔도 그 행의 특징은 그대로여야 한다(미래 정보 누수 없음)."""
    target = (series["country"] == "USA") & (series["month"] == pd.Period("2025-06", "M"))
    changed = series.copy()
    changed.loc[target, "value"] *= 10

    before = build_table(series)
    after = build_table(changed)
    feature_cols = [c for c in before.columns if c not in ("actual", TARGET)]
    row = (before["country"] == "USA") & (before["month"] == pd.Period("2025-06", "M"))

    pd.testing.assert_frame_equal(before.loc[row, feature_cols], after.loc[row, feature_cols])
    assert not np.isclose(before.loc[row, TARGET].iloc[0], after.loc[row, TARGET].iloc[0])


def test_to_level_inverts_target(series):
    table = build_table(series)

    restored = to_level(table[TARGET], table["lag_1"])

    assert np.allclose(restored, table["actual"])
