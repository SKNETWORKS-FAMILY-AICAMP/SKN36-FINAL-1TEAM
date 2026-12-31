"""평가 지표. 모두 수출액(천 달러) 기준으로 잰다(증가율 기준이 아님).

- WAPE(메인) = Σ|실제 - 예측| / Σ|실제|.
  큰 나라(미국 약 48%)의 영향이 크므로 국가별 WAPE도 함께 본다.
- MAE: 천 달러
- MAPE: 작은 나라의 출렁임에 민감하다.
- bias: 예측 치우침(음수 = 과소예측). 최종 테스트 보고에 쓴다.
"""

import numpy as np
import pandas as pd


def wape(actual, predicted) -> float:
    actual, predicted = np.asarray(actual, float), np.asarray(predicted, float)
    return float(np.abs(actual - predicted).sum() / np.abs(actual).sum())


def mae(actual, predicted) -> float:
    actual, predicted = np.asarray(actual, float), np.asarray(predicted, float)
    return float(np.abs(actual - predicted).mean())


def mape(actual, predicted) -> float:
    actual, predicted = np.asarray(actual, float), np.asarray(predicted, float)
    return float((np.abs(actual - predicted) / np.abs(actual)).mean())


def bias(actual, predicted) -> float:
    """치우침 = Σ(예측 - 실제) / Σ실제. 음수면 낮게(과소), 양수면 높게(과대) 예측한 것."""
    actual, predicted = np.asarray(actual, float), np.asarray(predicted, float)
    return float((predicted - actual).sum() / actual.sum())


def summarize(frame: pd.DataFrame, by: str | None = None) -> pd.DataFrame:
    """actual / pred 열이 있는 표에서 지표를 계산한다. by를 주면 그 열(예: country)별로."""

    def _row(group: pd.DataFrame) -> pd.Series:
        return pd.Series(
            {
                "wape": wape(group["actual"], group["pred"]),
                "mae": mae(group["actual"], group["pred"]),
                "mape": mape(group["actual"], group["pred"]),
                "n": len(group),
            }
        )

    if by is None:
        return _row(frame).to_frame().T
    return frame.groupby(by)[["actual", "pred"]].apply(_row)
