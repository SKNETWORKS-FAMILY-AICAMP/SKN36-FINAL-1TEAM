"""기준선 3개. 학습이 필요 없고, 모델이 넘어야 할 기준이 된다.

- seasonal_naive (전년 동월): y[T-12]
- naive (직전 달): y[T-1]
- moving_average_3 (최근 3개월 평균): mean(y[T-3..T-1])

모델은 같은 롤링 검증 구간에서 기준선보다 WAPE가 낮을 때만 쓴다.
"""

import pandas as pd

from export_forecast.metrics import summarize
from export_forecast.split import Fold

BASELINES = {
    "seasonal_naive": "lag_12",
    "naive": "lag_1",
    "moving_average_3": "ma_3",
}


def predict(table: pd.DataFrame, name: str) -> pd.Series:
    """기준선 예측 수출액(천 달러)."""
    return table[BASELINES[name]]


def collect_predictions(table: pd.DataFrame, rows: pd.Index) -> pd.DataFrame:
    """주어진 행들에 대해 기준선 3개의 예측을 모은 긴 표 (model, country, month, actual, pred)."""
    subset = table.loc[rows]
    frames = [
        pd.DataFrame(
            {
                "model": name,
                "country": subset["country"],
                "month": subset["month"],
                "actual": subset["actual"],
                "pred": predict(subset, name),
            }
        )
        for name in BASELINES
    ]
    return pd.concat(frames, ignore_index=True)


def evaluate_on_folds(table: pd.DataFrame, folds: list[Fold]) -> pd.DataFrame:
    """롤링 검증 월 전체에 대한 기준선 예측. 기준선은 학습이 없어 검증 월만 모으면 된다."""
    valid_rows = pd.Index([]).append([fold.valid_index for fold in folds])
    return collect_predictions(table, valid_rows)


def overall_scores(predictions: pd.DataFrame) -> pd.DataFrame:
    """모델(기준선)별 전체 지표. WAPE가 낮은 순."""
    return summarize(predictions, by="model").sort_values("wape")


def country_scores(predictions: pd.DataFrame) -> pd.DataFrame:
    """모델(기준선) × 국가별 WAPE 표."""
    scores = predictions.groupby(["model", "country"])[["actual", "pred"]].apply(
        lambda group: summarize(group).iloc[0]
    )
    return scores["wape"].unstack("model")
