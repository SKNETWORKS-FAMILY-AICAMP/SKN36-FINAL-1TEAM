"""학습 표를 만든다. 한 행 = (국가, 예측 대상 월 T).

특징은 모두 T보다 앞선 달의 값만 쓴다(미래 정보 누수 방지).
- lag_k: T-k월 수출액 (k = 1, 2, 3, 6, 12). lag_12 = 전년 동월
- ma_3, ma_6: T-1월까지 최근 3·6개월 평균
- yoy_log: 직전 달의 전년 대비 = log(y[T-1]) - log(y[T-13])
- month_of_year: T의 달(1~12), country: 국가

목표(target)는 다음 달 로그 증가율 = log(y[T]) - log(y[T-1]).
트리 모델은 학습 범위 밖의 값을 못 내므로 금액 대신 증가율을 예측한다.
예측 금액은 lag_1 * exp(예측 증가율)로 되돌린다.

전년 대비에 13개월 전 값이 필요해서 국가마다 앞 13개월은 학습 표에서 빠진다.
"""

import numpy as np
import pandas as pd

LAGS = (1, 2, 3, 6, 12)
MA_WINDOWS = (3, 6)
HISTORY_MONTHS = 13  # yoy_log에 필요한 가장 먼 과거

TARGET = "y_log_growth"

# 모델에 넣을 특징. 금액 크기가 나라마다 크게 달라서(미국이 약 48%)
# lag_1 대비 비율(로그)로 바꿔 넣는다.
NUMERIC_FEATURES = (
    "log_lag_1",
    "log_ratio_lag_2",
    "log_ratio_lag_3",
    "log_ratio_lag_6",
    "log_ratio_lag_12",
    "log_ratio_ma_3",
    "log_ratio_ma_6",
    "yoy_log",
)
CATEGORICAL_FEATURES = ("country", "month_of_year")


def build_table(series: pd.DataFrame) -> pd.DataFrame:
    """country / month / value 표에서 학습 표를 만든다."""
    data = series.sort_values(["country", "month"]).reset_index(drop=True)
    by_country = data.groupby("country")["value"]

    table = pd.DataFrame(
        {"country": data["country"], "month": data["month"], "actual": data["value"]}
    )
    for k in LAGS:
        table[f"lag_{k}"] = by_country.shift(k)
    for window in MA_WINDOWS:
        # shift(1) 후 평균이라 T-1월까지만 쓴다.
        table[f"ma_{window}"] = by_country.transform(
            lambda s, w=window: s.shift(1).rolling(w).mean()
        )
    lag_13 = by_country.shift(HISTORY_MONTHS)

    table["log_lag_1"] = np.log(table["lag_1"])
    for k in LAGS[1:]:
        table[f"log_ratio_lag_{k}"] = np.log(table[f"lag_{k}"] / table["lag_1"])
    for window in MA_WINDOWS:
        table[f"log_ratio_ma_{window}"] = np.log(table[f"ma_{window}"] / table["lag_1"])
    table["yoy_log"] = np.log(table["lag_1"] / lag_13)
    table["month_of_year"] = table["month"].dt.month
    table[TARGET] = np.log(table["actual"] / table["lag_1"])

    table = table[lag_13.notna()].reset_index(drop=True)
    return table


def to_level(log_growth: np.ndarray | pd.Series, lag_1: np.ndarray | pd.Series) -> np.ndarray:
    """예측한 로그 증가율을 수출액(천 달러)으로 되돌린다."""
    return np.asarray(lag_1) * np.exp(np.asarray(log_growth))
