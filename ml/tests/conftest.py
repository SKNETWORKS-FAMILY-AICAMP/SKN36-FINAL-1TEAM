"""테스트용 가짜 수출 데이터. 실제 관세청 CSV 없이 돌아가게 한다."""

import numpy as np
import pandas as pd
import pytest

from export_forecast.data import COUNTRIES, FIRST_MONTH, LAST_MONTH


def make_series(seed: int = 42) -> pd.DataFrame:
    """14개국 × 47개월. 추세 + 계절성 + 잡음, 값은 모두 양수."""
    rng = np.random.default_rng(seed)
    months = pd.period_range(FIRST_MONTH, LAST_MONTH, freq="M")
    rows = []
    for i, country in enumerate(COUNTRIES):
        base = 1_000 * (i + 1)
        trend = 0.02 + 0.002 * i
        for t, month in enumerate(months):
            season = 0.1 * np.sin(2 * np.pi * month.month / 12)
            noise = rng.normal(0, 0.05)
            rows.append((country, month, base * np.exp(trend * t + season + noise)))
    return pd.DataFrame(rows, columns=["country", "month", "value"])


@pytest.fixture
def series() -> pd.DataFrame:
    return make_series()


@pytest.fixture
def csv_path(tmp_path, series):
    """관세청 CSV처럼 문자열 월·쉼표 숫자를 가진 파일. 첫 행에 '총계'를 넣는다."""
    frame = series.copy()
    frame["month"] = frame["month"].astype(str)
    frame["value"] = frame["value"].map(lambda v: f"{v:,.1f}")
    total = pd.DataFrame([{"country": "총계", "month": "2023-01", "value": "999,999"}])
    frame = pd.concat([total, frame]).rename(
        columns={"country": "iso3", "month": "기간", "value": "수출금액_천달러"}
    )
    path = tmp_path / "customs.csv"
    frame.to_csv(path, index=False, encoding="utf-8-sig")
    return path
