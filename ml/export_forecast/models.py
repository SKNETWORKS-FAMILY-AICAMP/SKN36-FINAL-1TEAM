"""Ridge와 LightGBM. 롤링 폴드마다 그 폴드의 학습 구간으로만 학습한다.

- 목표는 다음 달 로그 증가율이고, 예측은 lag_1 × exp(예측)으로 금액으로 되돌려 채점한다.
- Ridge: 숫자 특징은 표준화, 국가·달은 원-핫. 표준화는 파이프라인 안에서 학습 구간으로만 맞춘다.
- LightGBM: 조기 종료용 검증에 폴드의 검증 달을 쓰면 누수다. 그래서 학습 구간의 마지막
  EARLY_STOPPING_MONTHS개월로 학습 횟수를 정하고, 그 횟수로 학습 구간 전체를 다시 학습한다.
"""

from collections.abc import Callable

import lightgbm as lgb
import numpy as np
import pandas as pd
from sklearn.compose import ColumnTransformer
from sklearn.linear_model import Ridge
from sklearn.pipeline import Pipeline
from sklearn.preprocessing import OneHotEncoder, StandardScaler

from export_forecast.data import COUNTRIES
from export_forecast.features import CATEGORICAL_FEATURES, NUMERIC_FEATURES, TARGET, to_level
from export_forecast.split import Fold

SEED = 42
RIDGE_ALPHAS = (0.1, 1.0, 10.0, 100.0)
LGBM_NUM_LEAVES = (7, 15)
LGBM_PARAMS = {
    "objective": "regression",
    "learning_rate": 0.05,
    "min_child_samples": 20,
    "n_estimators": 1000,  # 상한. 실제 횟수는 조기 종료로 정한다
    "random_state": SEED,
    "n_jobs": 1,
    "deterministic": True,
    "force_row_wise": True,
    "verbose": -1,
}
EARLY_STOPPING_MONTHS = 3
EARLY_STOPPING_ROUNDS = 50

# 학습 표(train)를 받아 예측 함수(valid → 로그 증가율)를 돌려주는 함수
Trainer = Callable[[pd.DataFrame], Callable[[pd.DataFrame], np.ndarray]]


def ridge_trainer(alpha: float, features: tuple[str, ...] = NUMERIC_FEATURES) -> Trainer:
    """features: 표준화할 숫자 특징. 기본은 기존 목록 그대로."""

    def train(rows: pd.DataFrame):
        model = Pipeline(
            [
                (
                    "prep",
                    ColumnTransformer(
                        [
                            ("num", StandardScaler(), list(features)),
                            (
                                "cat",
                                OneHotEncoder(handle_unknown="ignore"),
                                list(CATEGORICAL_FEATURES),
                            ),
                        ]
                    ),
                ),
                ("ridge", Ridge(alpha=alpha)),
            ]
        )
        model.fit(rows, rows[TARGET])
        return model.predict

    return train


def lgbm_matrix(rows: pd.DataFrame, features: tuple[str, ...] = NUMERIC_FEATURES) -> pd.DataFrame:
    """LightGBM 입력. 국가는 범주형, 달(1~12)은 숫자 그대로 둔다."""
    matrix = rows[list(features) + ["month_of_year"]].copy()
    matrix["country"] = pd.Categorical(rows["country"], categories=list(COUNTRIES))
    return matrix


def early_stopping_split(rows: pd.DataFrame, months: int = EARLY_STOPPING_MONTHS, h: int = 1):
    """학습 구간을 (내부 학습, 마지막 months개 맞힐 달)로 나눈다. 조기 종료 판단용.

    내부 검증의 첫 맞힐 달을 S라 하면 내부 학습은 맞힐 달이 S-h 이하인 행만 쓴다.
    h개월 뒤 예측과 같은 정보 조건을 지키기 위해서다. h=1이면 기존(맞힐 달 < S)과 같다.
    """
    ordered = sorted(rows["month"].unique())
    cut = ordered[-months]
    return rows[rows["month"] <= cut - h], rows[rows["month"] >= cut]


def lgbm_trainer(
    num_leaves: int,
    rounds_log: list[int] | None = None,
    h: int = 1,
    features: tuple[str, ...] = NUMERIC_FEATURES,
) -> Trainer:
    """rounds_log를 주면 폴드마다 정한 학습 횟수를 기록한다. h: 예측 기간(조기 종료 간격).

    features: 숫자 특징 목록. 조기 종료 · 학습 · 예측에 같은 목록을 쓴다.
    """

    def train(rows: pd.DataFrame):
        inner, stop = early_stopping_split(rows, h=h)
        probe = lgb.LGBMRegressor(**LGBM_PARAMS, num_leaves=num_leaves)
        probe.fit(
            lgbm_matrix(inner, features),
            inner[TARGET],
            eval_X=lgbm_matrix(stop, features),
            eval_y=stop[TARGET],
            callbacks=[lgb.early_stopping(EARLY_STOPPING_ROUNDS, verbose=False)],
        )
        rounds = max(int(probe.best_iteration_ or 1), 1)
        if rounds_log is not None:
            rounds_log.append(rounds)

        params = {**LGBM_PARAMS, "n_estimators": rounds}
        model = lgb.LGBMRegressor(**params, num_leaves=num_leaves)
        model.fit(lgbm_matrix(rows, features), rows[TARGET])
        train.last_model = model  # 특징 중요도를 보기 위해 남긴다
        return lambda valid: model.predict(lgbm_matrix(valid, features))

    return train


def predict_on_folds(
    table: pd.DataFrame, folds: list[Fold], name: str, trainer: Trainer
) -> pd.DataFrame:
    """폴드마다 학습 → 검증 달 예측. 결과는 baselines와 같은 긴 표에 pred_log_growth를 더한 것."""
    frames = []
    for fold in folds:
        train_rows = table.loc[fold.train_index]
        valid_rows = table.loc[fold.valid_index]
        predict = trainer(train_rows)
        log_growth = predict(valid_rows)
        frames.append(
            pd.DataFrame(
                {
                    "model": name,
                    "country": valid_rows["country"].to_numpy(),
                    "month": valid_rows["month"].to_numpy(),
                    "actual": valid_rows["actual"].to_numpy(),
                    "pred": to_level(log_growth, valid_rows["lag_1"]),
                    "pred_log_growth": log_growth,
                }
            )
        )
    return pd.concat(frames, ignore_index=True)


def lgbm_importance(table: pd.DataFrame, folds: list[Fold], num_leaves: int) -> pd.Series:
    """폴드별 LightGBM의 gain 중요도 평균(비율). 어떤 특징을 주로 썼는지 설명용."""
    trainer = lgbm_trainer(num_leaves)
    gains = []
    for fold in folds:
        trainer(table.loc[fold.train_index])
        model = trainer.last_model
        gain = pd.Series(
            model.booster_.feature_importance(importance_type="gain"),
            index=model.booster_.feature_name(),
        )
        gains.append(gain / gain.sum() if gain.sum() else gain)
    return pd.concat(gains, axis=1).mean(axis=1).sort_values(ascending=False)
