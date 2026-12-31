"""탐색 분석. 그림(PNG)과 요약표(CSV)를 outputs/eda/에 저장한다.

이상값은 지우지 않고 표시만 한다(팀 방침).
"""

from pathlib import Path

import matplotlib

matplotlib.use("Agg")  # 화면 없이 파일로만 그린다
import matplotlib.pyplot as plt  # noqa: E402
import numpy as np  # noqa: E402
import pandas as pd  # noqa: E402

# 12/19 점검에서 확인한 이상값 예시. 지우지 않고 그림에 표시만 한다.
KNOWN_OUTLIERS = {
    "ESP": ("2024-01",),
    "IDN": ("2024-01", "2024-02", "2024-03"),
    "ITA": ("2024-08",),
}


def country_share(series: pd.DataFrame) -> pd.DataFrame:
    """국가별 전체 기간 수출액 합계와 비중."""
    totals = series.groupby("country")["value"].sum().sort_values(ascending=False)
    return pd.DataFrame({"total": totals, "share": totals / totals.sum()})


def growth_summary(series: pd.DataFrame) -> pd.DataFrame:
    """국가별 월 로그 증가율의 평균·표준편차. 표준편차가 크면 출렁임이 큰 나라다."""
    data = series.sort_values(["country", "month"]).copy()
    data["log_growth"] = data.groupby("country")["value"].transform(lambda s: np.log(s).diff())
    return (
        data.groupby("country")["log_growth"]
        .agg(["mean", "std"])
        .sort_values("std", ascending=False)
    )


def seasonality(series: pd.DataFrame) -> pd.DataFrame:
    """달(1~12)별 평균 로그 증가율. 14개국 평균."""
    data = series.sort_values(["country", "month"]).copy()
    data["log_growth"] = data.groupby("country")["value"].transform(lambda s: np.log(s).diff())
    data["month_of_year"] = data["month"].dt.month
    return data.groupby("month_of_year")["log_growth"].agg(["mean", "std", "count"])


def plot_countries(series: pd.DataFrame, path: Path) -> None:
    """국가별 월 수출액 그래프 14개. 알려진 이상값은 빨간 점으로 표시."""
    countries = country_share(series).index
    fig, axes = plt.subplots(4, 4, figsize=(18, 13), sharex=True)
    for ax, country in zip(axes.flat, countries, strict=False):
        data = series[series["country"] == country]
        x = data["month"].dt.to_timestamp()
        ax.plot(x, data["value"], linewidth=1.4)
        for month in KNOWN_OUTLIERS.get(country, ()):
            point = data[data["month"] == pd.Period(month, freq="M")]
            ax.scatter(point["month"].dt.to_timestamp(), point["value"], color="red", zorder=3)
        ax.set_title(country)
        ax.tick_params(axis="x", labelrotation=45)
    for ax in axes.flat[len(countries) :]:
        ax.axis("off")
    fig.suptitle("Monthly exports by country (HS 3304991000, USD thousand). Red = known outliers")
    fig.tight_layout()
    fig.savefig(path, dpi=110)
    plt.close(fig)


def plot_share(share: pd.DataFrame, path: Path) -> None:
    fig, ax = plt.subplots(figsize=(9, 5))
    ax.bar(share.index, share["share"] * 100)
    ax.set_ylabel("Share of 14-country total (%)")
    ax.set_title("Country share of exports, whole period")
    fig.tight_layout()
    fig.savefig(path, dpi=110)
    plt.close(fig)


def plot_seasonality(season: pd.DataFrame, path: Path) -> None:
    fig, ax = plt.subplots(figsize=(9, 5))
    ax.bar(season.index, season["mean"])
    ax.axhline(0, color="black", linewidth=0.8)
    ax.set_xticks(range(1, 13))
    ax.set_xlabel("Month of year")
    ax.set_ylabel("Mean monthly log growth")
    ax.set_title("Seasonality: average month-over-month log growth (14 countries)")
    fig.tight_layout()
    fig.savefig(path, dpi=110)
    plt.close(fig)


def run(series: pd.DataFrame, out_dir: Path) -> dict[str, pd.DataFrame]:
    """그림과 요약표를 저장하고, 요약표를 돌려준다."""
    out_dir.mkdir(parents=True, exist_ok=True)
    share = country_share(series)
    growth = growth_summary(series)
    season = seasonality(series)

    share.to_csv(out_dir / "country_share.csv")
    growth.to_csv(out_dir / "growth_by_country.csv")
    season.to_csv(out_dir / "seasonality.csv")
    plot_countries(series, out_dir / "exports_by_country.png")
    plot_share(share, out_dir / "country_share.png")
    plot_seasonality(season, out_dir / "seasonality.png")
    return {"share": share, "growth": growth, "seasonality": season}
