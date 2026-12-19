"""시간순 분할. 무작위 분할은 쓰지 않는다.

- 최종 테스트: 마지막 TEST_MONTHS개 예측 대상 월. 모델을 다 고른 뒤 한 번만 쓴다.
- 개발 구간: 나머지. 확장 롤링 검증으로 모델과 설정을 고른다.
  폴드마다 검증 월 1개, 학습은 그보다 앞선 모든 월.
"""

from dataclasses import dataclass

import pandas as pd

TEST_MONTHS = 6  # 제안값. 팀 확정 필요 (AGENTS.md 12번)
VALIDATION_FOLDS = 12  # 개발 구간의 마지막 12개월을 하나씩 검증
MIN_TRAIN_MONTHS = 12


@dataclass(frozen=True)
class Fold:
    valid_month: pd.Period
    train_index: pd.Index
    valid_index: pd.Index


def split_test(table: pd.DataFrame, test_months: int = TEST_MONTHS):
    """(개발 구간, 최종 테스트) 두 표로 나눈다."""
    months = sorted(table["month"].unique())
    test_start = months[-test_months]
    is_test = table["month"] >= test_start
    return table[~is_test], table[is_test]


def rolling_folds(
    dev: pd.DataFrame,
    n_folds: int = VALIDATION_FOLDS,
    min_train_months: int = MIN_TRAIN_MONTHS,
) -> list[Fold]:
    """확장 롤링 폴드. 각 폴드의 학습 월은 모두 검증 월보다 앞선다."""
    months = sorted(dev["month"].unique())
    if len(months) - n_folds < min_train_months:
        raise ValueError(
            f"개발 구간 {len(months)}개월로는 폴드 {n_folds}개와 "
            f"최소 학습 {min_train_months}개월을 둘 다 만들 수 없습니다."
        )
    folds = []
    for valid_month in months[-n_folds:]:
        folds.append(
            Fold(
                valid_month=valid_month,
                train_index=dev.index[dev["month"] < valid_month],
                valid_index=dev.index[dev["month"] == valid_month],
            )
        )
    return folds
