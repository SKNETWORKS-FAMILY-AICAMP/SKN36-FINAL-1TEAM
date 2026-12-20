"""예측 기간(1~3개월)을 일반화한다. 한 행 = (국가, 기준월 o, 예측 기간 h).

기준월 o는 "실적을 마지막으로 아는 달"이다. o+h월을 맞힌다(기간마다 모델을 따로 두는 직접 예측).

특징은 모두 o까지의 값만 쓴다.
- lag_1 = y[o], lag_k = y[o-k+1] (k = 2, 3, 6, 12)
- ma_3, ma_6: o까지 최근 3·6개월 평균
- yoy_log = log(y[o]) - log(y[o-12])
- month_of_year: 맞힐 달(o+h)의 달, country: 국가
목표는 log(y[o+h]) - log(y[o]). 예측 금액은 lag_1 × exp(예측)으로 되돌린다.

h=1이면 features.build_table과 같은 표가 된다(테스트로 확인).
전년 동월 기준선은 맞힐 달의 1년 전 값 y[o+h-12]다. h>1이면 특징 lag_12와 다르다.

분할 규칙: 맞힐 달 m(기준월 m-h)을 평가할 때 학습에는 맞힐 달이 m-h 이하인 행만 쓴다.
즉 기준월에 이미 답이 알려진 행만 쓴다. 검증과 최종 테스트 모두 같은 규칙이다.
"""

import numpy as np
import pandas as pd

from export_forecast.features import LAGS, MA_WINDOWS, TARGET, to_level
from export_forecast.metrics import wape
from export_forecast.models import Trainer

HORIZONS = (1, 2, 3)
ORIGIN_HISTORY = 12  # yoy_log에 y[o-12]가 필요하다


def origin_features(series: pd.DataFrame) -> pd.DataFrame:
    """국가 × 기준월마다 o까지의 값으로 만든 특징. 미래 실적이 없어도 만들 수 있다."""
    data = series.sort_values(["country", "month"]).reset_index(drop=True)
    by_country = data.groupby("country")["value"]

    table = pd.DataFrame({"country": data["country"], "origin_month": data["month"]})
    for k in LAGS:
        table[f"lag_{k}"] = by_country.shift(k - 1)
    for window in MA_WINDOWS:
        table[f"ma_{window}"] = by_country.transform(lambda s, w=window: s.rolling(w).mean())
    year_ago = by_country.shift(ORIGIN_HISTORY)

    table["log_lag_1"] = np.log(table["lag_1"])
    for k in LAGS[1:]:
        table[f"log_ratio_lag_{k}"] = np.log(table[f"lag_{k}"] / table["lag_1"])
    for window in MA_WINDOWS:
        table[f"log_ratio_ma_{window}"] = np.log(table[f"ma_{window}"] / table["lag_1"])
    table["yoy_log"] = np.log(table["lag_1"] / year_ago)

    return table[year_ago.notna()].reset_index(drop=True)


def build_horizon_table(series: pd.DataFrame, h: int) -> pd.DataFrame:
    """기간 h의 표. 맞힐 달의 실적이 아직 없는 행은 actual·목표가 비어 있다(미래 예측용)."""
    table = origin_features(series)
    table.insert(2, "horizon", h)
    table.insert(3, "month", table["origin_month"] + h)  # 맞힐 달

    value = series.set_index(["country", "month"])["value"]
    target_key = pd.MultiIndex.from_arrays([table["country"], table["month"]])
    season_key = pd.MultiIndex.from_arrays([table["country"], table["month"] - 12])
    table["actual"] = value.reindex(target_key).to_numpy()
    table["seasonal_h"] = value.reindex(season_key).to_numpy()

    table["month_of_year"] = table["month"].dt.month
    table[TARGET] = np.log(table["actual"] / table["lag_1"])
    return table


def labeled(table: pd.DataFrame) -> pd.DataFrame:
    """실적이 있는(채점·학습할 수 있는) 행만."""
    return table[table["actual"].notna()]


def train_rows_for(table: pd.DataFrame, target_month: pd.Period) -> pd.DataFrame:
    """target_month를 맞힐 때 쓸 학습 행: 맞힐 달이 기준월(target_month - h) 이하인 행."""
    h = int(table["horizon"].iloc[0])
    rows = labeled(table)
    return rows[rows["month"] <= target_month - h]


BASELINE_COLUMNS = {
    "seasonal_naive": "seasonal_h",
    "naive": "lag_1",
    "moving_average_3": "ma_3",
}


def evaluate_months(
    table: pd.DataFrame,
    target_months,
    models: dict[str, Trainer],
    baselines: dict[str, str] | None = None,
) -> pd.DataFrame:
    """맞힐 달마다 그 기준월까지의 행으로 다시 학습하고 예측한다. 기준선도 같은 행을 채점한다.

    baselines: 기준선 이름 → 표의 열 이름. 주지 않으면 기본 기준선 3개.

    결과는 긴 표 (horizon, origin_month, month, country, model, actual, pred).
    """
    rows = labeled(table)
    frames = []
    for target_month in target_months:
        evaluate = rows[rows["month"] == target_month]
        if evaluate.empty:
            raise ValueError(f"{target_month}에 채점할 행이 없습니다.")
        columns = BASELINE_COLUMNS if baselines is None else baselines
        preds = {name: evaluate[col].to_numpy() for name, col in columns.items()}
        train = train_rows_for(table, target_month)
        for name, trainer in models.items():
            preds[name] = to_level(trainer(train)(evaluate), evaluate["lag_1"])
        for name, pred in preds.items():
            frames.append(
                pd.DataFrame(
                    {
                        "horizon": evaluate["horizon"].to_numpy(),
                        "origin_month": evaluate["origin_month"].to_numpy(),
                        "month": evaluate["month"].to_numpy(),
                        "country": evaluate["country"].to_numpy(),
                        "model": name,
                        "actual": evaluate["actual"].to_numpy(),
                        "pred": pred,
                    }
                )
            )
    return pd.concat(frames, ignore_index=True)


def adopt(scores: pd.DataFrame, model: str, baseline: str) -> str:
    """미리 정한 규칙: 모델 WAPE가 기준선보다 낮을 때만 모델. 같거나 나쁘면 기준선."""
    return model if scores.loc[model, "wape"] < scores.loc[baseline, "wape"] else baseline


def pooled_wape(predictions: pd.DataFrame) -> pd.Series:
    """모델별 전체 WAPE. 국가별 WAPE의 평균이 아니라 모든 예측을 합쳐서 잰다."""
    return predictions.groupby("model")[["actual", "pred"]].apply(
        lambda g: wape(g["actual"], g["pred"])
    )
