"""추가 후보 모델: CatBoost, Theta. 그리고 개발 구간 채택 규칙.

- CatBoost: Ridge·LightGBM과 같은 학습 표(기준월 o까지의 특징 → 로그 증가율)를 쓴다.
  조기 종료는 학습 창의 마지막 3개월로 횟수를 정하고, 그 횟수로 학습 창 전체를 다시 학습한다.
  평가하는 달의 정답은 조기 종료에도 쓰지 않는다.
- Theta: 국가별 수출액 시계열 하나만 보고 추세를 이어 가는 통계 모델이다.
  기준월 o까지의 값으로만 적합하고 h스텝 뒤를 예측한다. 기준월마다 국가별로 다시 적합한다.
"""

import numpy as np
import pandas as pd
from catboost import CatBoostRegressor
from statsmodels.tsa.forecasting.theta import ThetaModel

from export_forecast.data import COUNTRIES
from export_forecast.features import NUMERIC_FEATURES, TARGET
from export_forecast.metrics import wape
from export_forecast.models import (
    EARLY_STOPPING_ROUNDS,
    SEED,
    Trainer,
    early_stopping_split,
)

CATBOOST_PARAMS = {
    "depth": 4,
    "learning_rate": 0.05,
    "iterations": 1000,  # 상한. 실제 횟수는 조기 종료로 정한다
    "loss_function": "RMSE",
    "eval_metric": "RMSE",  # 로그 증가율의 RMSE로 조기 종료
    "use_best_model": True,  # 조기 종료 모델에서는 가장 좋은 반복 번호만 읽는다
    "task_type": "CPU",
    "boosting_type": "Ordered",
    "random_seed": SEED,
    "thread_count": 1,
    "verbose": False,
    "allow_writing_files": False,
}
THETA_PERIOD = 12
THETA_PARAMS = {
    "period": THETA_PERIOD,
    "deseasonalize": True,
    "use_test": True,  # 계절성을 뺄지는 각 나라·기준월까지의 값으로 검정해서 정한다
    "method": "auto",  # 계절성을 뺄 때 곱셈/덧셈 방식(값이 모두 양수면 곱셈)
    "difference": False,
}
THETA_FIT = {"use_mle": False}
THETA_FORECAST = {"theta": 2}


def catboost_matrix(
    rows: pd.DataFrame, features: tuple[str, ...] = NUMERIC_FEATURES
) -> pd.DataFrame:
    matrix = rows[list(features) + ["month_of_year"]].copy()
    matrix["country"] = pd.Categorical(rows["country"], categories=list(COUNTRIES)).astype(str)
    return matrix


def catboost_trainer(
    h: int,
    rounds_log: list[int] | None = None,
    features: tuple[str, ...] = NUMERIC_FEATURES,
) -> Trainer:
    """h: 예측 기간. 조기 종료의 내부 학습도 h만큼 간격을 둔다.

    features: 숫자 특징 목록. 조기 종료 · 학습 · 예측에 같은 목록을 쓴다.
    """

    def train(rows: pd.DataFrame):
        inner, stop = early_stopping_split(rows, h=h)
        probe = CatBoostRegressor(**CATBOOST_PARAMS, cat_features=["country"])
        probe.fit(
            catboost_matrix(inner, features),
            inner[TARGET],
            eval_set=(catboost_matrix(stop, features), stop[TARGET]),
            early_stopping_rounds=EARLY_STOPPING_ROUNDS,
        )
        # get_best_iteration()은 0부터 센 번호라 실제 나무 수는 +1이다
        rounds = int(probe.get_best_iteration()) + 1
        if rounds_log is not None:
            rounds_log.append(rounds)
        final = {**CATBOOST_PARAMS, "iterations": rounds, "use_best_model": False}
        model = CatBoostRegressor(**final, cat_features=["country"])
        model.fit(catboost_matrix(rows, features), rows[TARGET])
        return lambda valid: model.predict(catboost_matrix(valid, features))

    return train


def theta_forecast(history: np.ndarray, h: int) -> float:
    """기준월까지의 한 나라 수출액(시간순)으로 h스텝 뒤 수출액을 예측한다."""
    model = ThetaModel(np.asarray(history, float), **THETA_PARAMS)
    path = np.asarray(model.fit(**THETA_FIT).forecast(h, **THETA_FORECAST))
    return float(path[h - 1])  # h번째 스텝을 채점한다


def theta_predictions(series: pd.DataFrame, table: pd.DataFrame, target_months) -> pd.DataFrame:
    """evaluate_months와 같은 긴 표 형식으로 Theta 예측을 만든다."""
    h = int(table["horizon"].iloc[0])
    rows = table[table["actual"].notna() & table["month"].isin(target_months)]
    by_country = {c: g.sort_values("month") for c, g in series.groupby("country")}
    preds = []
    for _, row in rows.iterrows():
        history = by_country[row["country"]]
        history = history[history["month"] <= row["origin_month"]]
        expected = pd.period_range(history["month"].min(), row["origin_month"], freq="M")
        if not history["month"].reset_index(drop=True).equals(pd.Series(expected)):
            raise ValueError(f"{row['country']} 시계열에 빠진 달이 있습니다.")
        preds.append(theta_forecast(history["value"].to_numpy(), h))
    return pd.DataFrame(
        {
            "horizon": rows["horizon"].to_numpy(),
            "origin_month": rows["origin_month"].to_numpy(),
            "month": rows["month"].to_numpy(),
            "country": rows["country"].to_numpy(),
            "model": "theta",
            "actual": rows["actual"].to_numpy(),
            "pred": preds,
        }
    )


def invalid_models(predictions: pd.DataFrame, expected_rows: int) -> dict[str, str]:
    """채점 전에 무효인 방법을 찾는다. 행을 빼고 채점하지 않고, 방법 전체를 무효로 한다."""
    problems = {}
    for name, group in predictions.groupby("model"):
        pred = group["pred"].to_numpy(float)
        if len(group) != expected_rows or group.duplicated(["country", "month"]).any():
            problems[name] = f"행 수 {len(group)} (기대 {expected_rows}) 또는 중복"
        elif not np.isfinite(pred).all():
            problems[name] = "빈 값 또는 무한대 예측"
        elif (pred <= 0).any():
            problems[name] = "0 이하 예측"
    return problems


def select(
    predictions: pd.DataFrame,
    candidates: list[str],
    baselines: list[str],
    halves: tuple,
    margin: float = 0.01,
    invalid: dict[str, str] | None = None,
) -> dict:
    """한 기간의 개발 구간 예측으로 미리 정한 규칙을 적용해 **잠정 후보**를 고른다.

    가장 좋은 기준선 B보다 합산 WAPE가 margin 이상 낮고, 앞·뒤 절반 각각에서도 B보다 낮은
    후보만 통과한다. 여럿이면 합산 WAPE가 가장 낮은 후보, 같으면 candidates 목록 순서가 앞선
    후보. 무효 후보는 제외한다. 통과한 후보가 없으면 잠정 후보는 없다(서비스는 바꾸지 않는다).
    """
    invalid = invalid or {}

    def score(frame: pd.DataFrame) -> pd.Series:
        return frame.groupby("model")[["actual", "pred"]].apply(
            lambda g: wape(g["actual"], g["pred"])
        )

    overall = score(predictions)
    best_baseline = overall[baselines].idxmin()
    half_scores = [score(predictions[predictions["month"].isin(months)]) for months in halves]
    checks = {}
    for name in candidates:
        if name in invalid:
            checks[name] = {"invalid": invalid[name]}
            continue
        checks[name] = {
            "wape": float(overall[name]),
            "margin_ok": bool(overall[name] <= overall[best_baseline] - margin),
            "halves_ok": [bool(s[name] < s[best_baseline]) for s in half_scores],
        }
    passed = [
        n
        for n, c in checks.items()
        if "invalid" not in c and c["margin_ok"] and all(c["halves_ok"])
    ]
    provisional = min(passed, key=lambda n: (overall[n], candidates.index(n))) if passed else None
    return {
        "best_baseline": best_baseline,
        "best_baseline_wape": float(overall[best_baseline]),
        "checks": checks,
        "provisional_candidate": provisional,
    }
