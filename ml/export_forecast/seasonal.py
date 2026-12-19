"""계절·성장을 반영하는 단순 기준선 2개. 학습이 없고, 기준월 o까지의 값만 쓴다.

- seas_ma3 (계절 보정 3개월 평균)
  월 지수: 기준월까지 **완결된 연도**(그해 12월이 o 이하)마다 "그 달 값 ÷ 그해 월평균"을 구해
  달별로 평균하고, 12개 평균이 1이 되게 맞춘다. 연도 중간까지만 있는 해는 연평균이 계절에
  치우치므로 쓰지 않는다.
  예측 = 최근 3개월(o-2..o) 값을 각 달 지수로 나눈 평균 × 맞힐 달(o+h)의 지수.
- yoy_growth (전년 동월 × 최근 성장률)
  예측 = y[o+h-12] × (y[o-2..o] 합 ÷ y[o-14..o-12] 합).

필요한 과거가 없으면 빈 값(NaN)으로 두고, 채점 전에 무효 처리한다.

[13] 추세를 뺀 계절 지수로 만든 후보 3개 (cma_index)
- 계절 지수 = 그 달 값 ÷ 중심 2x12 이동평균(앞뒤 6개월, 양 끝 1/24, 가운데 11개월 1/12).
  중심 이동평균에 6개월 뒤 값이 필요하므로 비율은 중심월 <= o-6까지만 쓴다. 달별 평균 후 평균 1.
  "그해 평균" 대신 이동평균으로 나누므로 해 안의 성장이 계절로 섞이지 않는다.
  계절 지수는 학습은 아니지만 자료로 추정한 값이다.
- seas_cma (A): seas_ma3와 같은 식, 지수만 cma_index.
- seas_half (B): (MA3 + A) / 2.
- seas_shape (C): MA3 × 지수[o+h] ÷ 평균(지수[o+1..o+3]). 같은 기준월에서 1~3개월 모두 C를 쓰면
  세 달 평균이 MA3와 같다. 기준월에 정해진 지수만 쓰므로 미래 값은 쓰지 않는다.
"""

import numpy as np
import pandas as pd

SEASONAL_COLUMNS = {"seas_ma3": "seas_ma3", "yoy_growth": "yoy_growth"}
CMA_COLUMNS = {"seas_cma": "seas_cma", "seas_half": "seas_half", "seas_shape": "seas_shape"}
CMA_WEIGHTS = np.r_[0.5, np.ones(11), 0.5] / 12  # 중심 2x12 이동평균, 13개월


def cma_index(
    values: pd.Series, origin: pd.Period
) -> tuple[np.ndarray, np.ndarray, pd.Period] | None:
    """기준월까지의 값으로 추세를 뺀 월 지수 12개, 달별 표본 수, 마지막 중심월.

    values는 빠진 달 없이 이어진 월별 값(Period 인덱스)이어야 한다. 표본이 없는 달이 있으면 None.
    """
    known = values[values.index <= origin].sort_index()
    v = known.to_numpy(float)
    if len(v) < len(CMA_WEIGHTS) or (known.index[-1] - known.index[0]).n != len(v) - 1:
        return None
    cma = np.convolve(v, CMA_WEIGHTS, mode="valid")  # cma[i]의 중심 = i + 6
    centers = known.index[6 : len(v) - 6]
    ratios = v[6 : len(v) - 6] / cma
    month_of = np.array([m.month for m in centers])
    counts = np.array([(month_of == m).sum() for m in range(1, 13)])
    if (counts == 0).any():
        return None
    index = np.array([ratios[month_of == m].mean() for m in range(1, 13)])
    return index / index.mean(), counts, centers[-1]


def month_index(values: pd.Series, origin: pd.Period) -> np.ndarray | None:
    """한 나라의 월별 값(Period 인덱스)으로 기준월까지 완결된 연도의 월 지수 12개를 만든다."""
    known = values[values.index <= origin]
    ratios = []
    for year in sorted({m.year for m in known.index}):
        months = pd.period_range(f"{year}-01", f"{year}-12", freq="M")
        if months[-1] > origin or not all(m in known.index for m in months):
            continue
        year_values = known.loc[months].to_numpy(float)
        ratios.append(year_values / year_values.mean())
    if not ratios:
        return None
    index = np.mean(ratios, axis=0)
    return index / index.mean()


def add_seasonal_baselines(series: pd.DataFrame, table: pd.DataFrame) -> pd.DataFrame:
    """horizon 표에 seas_ma3, yoy_growth 열을 더한다(기준월까지의 값만 사용)."""
    h = int(table["horizon"].iloc[0])
    by_country = {
        c: g.set_index("month")["value"].sort_index() for c, g in series.groupby("country")
    }
    cache: dict[tuple[str, int], np.ndarray | None] = {}
    seas, yoy = [], []
    for country, origin in zip(table["country"], table["origin_month"], strict=True):
        values = by_country[country]
        last_full_year = origin.year if origin.month == 12 else origin.year - 1
        key = (country, last_full_year)
        if key not in cache:
            cache[key] = month_index(values, origin)
        index = cache[key]

        recent = [origin - k for k in range(3)]
        year_ago = [m - 12 for m in recent]
        have_recent = all(m in values.index for m in recent)

        if index is None or not have_recent:
            seas.append(np.nan)
        else:
            level = np.mean([values[m] / index[m.month - 1] for m in recent])
            seas.append(level * index[(origin + h).month - 1])

        same_month = origin + h - 12
        if have_recent and all(m in values.index for m in [*year_ago, same_month]):
            growth = sum(values[m] for m in recent) / sum(values[m] for m in year_ago)
            yoy.append(values[same_month] * growth)
        else:
            yoy.append(np.nan)

    out = table.copy()
    out["seas_ma3"] = seas
    out["yoy_growth"] = yoy
    return out


def add_cma_baselines(series: pd.DataFrame, table: pd.DataFrame) -> pd.DataFrame:
    """horizon 표에 seas_cma(A), seas_half(B), seas_shape(C)와 지수 기록 열을 더한다."""
    h = int(table["horizon"].iloc[0])
    by_country = {
        c: g.set_index("month")["value"].sort_index() for c, g in series.groupby("country")
    }
    cache: dict[tuple[str, pd.Period], tuple | None] = {}
    rows = []
    for country, origin in zip(table["country"], table["origin_month"], strict=True):
        values = by_country[country]
        key = (country, origin)
        if key not in cache:
            cache[key] = cma_index(values, origin)
        found = cache[key]
        recent = [origin - k for k in range(3)]
        if found is None or not all(m in values.index for m in recent):
            rows.append((np.nan, np.nan, np.nan, np.nan, None))
            continue
        index, counts, last_center = found
        ma3 = np.mean([values[m] for m in recent])
        level = np.mean([values[m] / index[m.month - 1] for m in recent])
        target = index[(origin + h).month - 1]
        a = level * target
        ahead = np.mean([index[(origin + k).month - 1] for k in (1, 2, 3)])
        rows.append((a, (ma3 + a) / 2, ma3 * target / ahead, int(counts.min()), last_center))
    out = table.copy()
    columns = ["seas_cma", "seas_half", "seas_shape", "cma_min_count", "cma_last_center"]
    for i, column in enumerate(columns):
        out[column] = [row[i] for row in rows]
    return out
