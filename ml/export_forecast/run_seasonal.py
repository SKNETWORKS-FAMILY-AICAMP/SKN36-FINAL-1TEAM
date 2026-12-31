"""5단계 실행: 계절·성장 기준선 2개(seas_ma3, yoy_growth) vs 3개월 평균(MA3).

실행 (ml 폴더에서):
    uv run python -m export_forecast.run_seasonal --data <2018~2026 합본 CSV>

순서 (뒤 단계 결과를 보고 앞 단계를 바꾸지 않는다)
1. settings.json에 규칙을 먼저 적는다(open('x'), 다시 실행하면 거부).
2. 개발 구간 2025-06~2026-05로 기간별 방식을 고른다 → decisions.json.
3. 고른 방식의 개발 구간 상대오차로 예측 구간(10·90% 분위수)을 만든다.
4. 기준월 2026-11의 1~3개월 예측을 확장 TL-07 제안 파일로 저장한다.
5. 마지막에 2026-06~11(이미 본 최종 테스트 구간)을 참고로만 채점한다.

이번 선택은 "새 파일에 쓸 방식"을 고르는 것이다. 기존 MA3 전달 파일
(outputs/final/forecast_tl07.csv)은 덮어쓰지 않는다. 서비스 교체는 팀이 정한다.
"""

import argparse
import json
from datetime import UTC, datetime
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
import numpy as np  # noqa: E402
import pandas as pd  # noqa: E402

from export_forecast import horizon as hz  # noqa: E402
from export_forecast.data import COUNTRIES, DEFAULT_COLUMNS, load_checked  # noqa: E402
from export_forecast.run import DATA_COLLECTED_ON, file_sha256  # noqa: E402
from export_forecast.run_final import TEST_MONTHS, VALID_MONTHS, scores_by  # noqa: E402
from export_forecast.seasonal import add_seasonal_baselines  # noqa: E402

REFERENCE = "moving_average_3"
CHALLENGERS = ["seas_ma3", "yoy_growth"]  # 동률이면 이 순서
METHODS = {REFERENCE: "ma_3", "seas_ma3": "seas_ma3", "yoy_growth": "yoy_growth"}
MARGIN = 0.01
QUANTILES = (0.10, 0.90)
PLOT_COUNTRIES = ["USA", "JPN", "VNM", "ESP"]
DISPLAY_FROM = "2023-01"
RULE = (
    "기간별로, 개발 구간(2025-06~2026-05) 14개국 합산 WAPE가 MA3보다 1%p 넘게 나쁘지 않고 "
    "미국 제외 13개국 WAPE도 MA3보다 1%p 넘게 나쁘지 않은 기준선을 통과로 본다(차이 <= 0.01). "
    "둘 다 통과하면 14개국 WAPE가 낮은 쪽, 같으면 seas_ma3. 하나도 통과하지 못하면 MA3. "
    "168쌍 중 빈 값·무한대·0 이하 예측이 있는 기준선은 통과하지 못한다."
)


def predict(
    series: pd.DataFrame, months, methods: dict[str, str] = METHODS, extend=add_seasonal_baselines
) -> pd.DataFrame:
    """extend: horizon 표에 기준선 열을 더하는 함수."""
    frames = []
    for h in hz.HORIZONS:
        table = extend(series, hz.build_horizon_table(series, h))
        frames.append(hz.evaluate_months(table, months, {}, baselines=methods))
    return pd.concat(frames, ignore_index=True)


def invalid(predictions: pd.DataFrame, expected: int) -> dict[tuple[int, str], str]:
    """(기간, 방식)별 문제. 행 수가 다르거나 예측이 유한한 양수가 아니면 무효."""
    problems = {}
    for (h, name), group in predictions.groupby(["horizon", "model"]):
        pred = group["pred"].to_numpy(float)
        if len(group) != expected or group[["country", "month"]].duplicated().any():
            problems[(h, name)] = f"행 {len(group)}개(기대 {expected})"
        elif not (np.isfinite(pred) & (pred > 0)).all():
            problems[(h, name)] = "빈 값·무한대·0 이하 예측"
    return problems


def score_table(predictions: pd.DataFrame) -> pd.DataFrame:
    """기간 × 방식: 14개국 WAPE·MAE·bias, 미국 제외 WAPE, 국가별 WAPE 평균."""
    keys = ["horizon", "model"]
    every = scores_by(predictions, keys)
    ex_usa = scores_by(predictions[predictions["country"] != "USA"], keys)["wape"]
    by_country = scores_by(predictions, [*keys, "country"])["wape"]
    return pd.DataFrame(
        {
            "wape": every["wape"],
            "wape_ex_usa": ex_usa,
            "wape_country_mean": by_country.groupby(level=[0, 1]).mean(),
            "mae": every["mae"],
            "bias": every["bias"],
        }
    )


def choose(scores: pd.DataFrame, problems: dict, challengers: list[str] = CHALLENGERS) -> dict:
    """challengers 순서가 동률 우선순위다."""
    decisions = {}
    for h in hz.HORIZONS:
        base = scores.loc[(h, REFERENCE)]
        checks = {}
        for name in challengers:
            row = scores.loc[(h, name)]
            gap = round(float(row["wape"] - base["wape"]), 10)
            gap_ex = round(float(row["wape_ex_usa"] - base["wape_ex_usa"]), 10)
            checks[name] = {
                "wape_gap_vs_ma3": gap,
                "wape_ex_usa_gap_vs_ma3": gap_ex,
                "invalid": problems.get((h, name)),
                "passed": bool((h, name) not in problems and gap <= MARGIN and gap_ex <= MARGIN),
            }
        passed = [n for n in challengers if checks[n]["passed"]]
        rank = {n: (scores.loc[(h, n), "wape"], challengers.index(n)) for n in passed}
        decisions[h] = {"chosen": min(passed, key=rank.get) if passed else REFERENCE,
                        "checks": checks}  # fmt: skip
    return decisions


def intervals(predictions: pd.DataFrame, decisions: dict) -> dict:
    """고른 방식의 개발 구간 상대오차 r = 실제/예측 - 1의 10·90% 분위수(기간별, 14개국 합침)."""
    out = {}
    for h, d in decisions.items():
        part = predictions[(predictions["horizon"] == h) & (predictions["model"] == d["chosen"])]
        r = part["actual"] / part["pred"] - 1
        q_low, q_high = np.quantile(r, QUANTILES)
        out[h] = {"method": d["chosen"], "q10": float(q_low), "q90": float(q_high), "n": len(r)}
    return out


def coverage(predictions: pd.DataFrame, bands: dict) -> pd.DataFrame:
    """구간을 만든 같은 표본의 포함률(자체 점검용, 미래 포함률 검증이 아니다)."""
    rows = []
    for h, band in bands.items():
        part = predictions[(predictions["horizon"] == h) & (predictions["model"] == band["method"])]
        inside = (part["actual"] >= part["pred"] * (1 + band["q10"])) & (
            part["actual"] <= part["pred"] * (1 + band["q90"])
        )
        for country, flags in [("ALL", inside), *inside.groupby(part["country"])]:
            rows.append(
                {"horizon": h, "method": band["method"], "country": country,
                 "n": len(flags), "coverage": float(flags.mean())}
            )  # fmt: skip
    return pd.DataFrame(rows)


def future(
    series: pd.DataFrame,
    decisions: dict,
    bands: dict,
    methods: dict[str, str] = METHODS,
    extend=add_seasonal_baselines,
) -> pd.DataFrame:
    last = series["month"].max()
    rows = []
    for h in hz.HORIZONS:
        table = extend(series, hz.build_horizon_table(series, h))
        part = table[table["origin_month"] == last]
        for name, column in methods.items():
            rows.append(
                pd.DataFrame(
                    {"horizon": h, "origin_month": last, "month": part["month"].to_numpy(),
                     "country": part["country"].to_numpy(), "model": name,
                     "pred": part[column].to_numpy(),
                     "chosen": name == decisions[h]["chosen"]}
                )
            )  # fmt: skip
    out = pd.concat(rows, ignore_index=True)
    if not (np.isfinite(out["pred"]) & (out["pred"] > 0)).all():
        raise SystemExit("기준월 예측에 빈 값·0 이하 값이 있습니다.")
    band = out["horizon"].map(lambda h: bands[h])
    chosen = out["chosen"]
    out["pred_low"] = np.where(chosen, out["pred"] * (1 + band.map(lambda b: b["q10"])), np.nan)
    out["pred_high"] = np.where(chosen, out["pred"] * (1 + band.map(lambda b: b["q90"])), np.nan)
    return out


def tl07(series: pd.DataFrame, forecasts: pd.DataFrame, created_at: str) -> pd.DataFrame:
    last = series["month"].max()
    shown = series[series["month"] >= pd.Period(DISPLAY_FROM, freq="M")]
    actual = pd.DataFrame(
        {"country": shown["country"], "month": shown["month"], "horizon": 0,
         "actual": shown["value"], "pred": np.nan, "pred_low": np.nan, "pred_high": np.nan,
         "model_version": "actual"}
    )  # fmt: skip
    chosen = forecasts[forecasts["chosen"]]
    predicted = pd.DataFrame(
        {"country": chosen["country"], "month": chosen["month"], "horizon": chosen["horizon"],
         "actual": np.nan, "pred": chosen["pred"].round(1),
         "pred_low": chosen["pred_low"].round(1), "pred_high": chosen["pred_high"].round(1),
         "model_version": chosen["model"] + "_h" + chosen["horizon"].astype(str) + f"_o{last}"}
    )  # fmt: skip
    out = pd.concat([actual, predicted], ignore_index=True)
    out["unit"] = "천달러"
    out["base_period"] = str(last)
    out["created_at"] = created_at
    out["month"] = out["month"].astype(str)
    columns = ["country", "month", "horizon", "actual", "pred", "pred_low", "pred_high",
               "unit", "model_version", "base_period", "created_at"]  # fmt: skip
    return out.sort_values(["country", "month", "horizon"])[columns]


def plot(series: pd.DataFrame, forecasts: pd.DataFrame, path: Path) -> None:
    fig, axes = plt.subplots(2, 2, figsize=(13, 8))
    shown = series[series["month"] >= pd.Period(DISPLAY_FROM, freq="M")]
    last = series["month"].max()
    for ax, country in zip(axes.flat, PLOT_COUNTRIES, strict=True):
        hist = shown[shown["country"] == country].sort_values("month")
        ax.plot(hist["month"].dt.to_timestamp(), hist["value"], color="black", label="actual")
        anchor_x = last.to_timestamp()
        anchor_y = float(hist.loc[hist["month"] == last, "value"].iloc[0])
        part = forecasts[forecasts["country"] == country].sort_values("horizon")
        ma3 = part[part["model"] == REFERENCE]
        chosen = part[part["chosen"]]
        x_ma3 = [anchor_x, *ma3["month"].dt.to_timestamp()]
        ax.plot(x_ma3, [anchor_y, *ma3["pred"]], "--o", color="tab:gray", label="MA3")
        x = [anchor_x, *chosen["month"].dt.to_timestamp()]
        ax.plot(x, [anchor_y, *chosen["pred"]], "-o", color="tab:blue",
                label="chosen: " + "/".join(dict.fromkeys(chosen["model"])))  # fmt: skip
        ax.fill_between(
            x, [anchor_y, *chosen["pred_low"]], [anchor_y, *chosen["pred_high"]],
            color="tab:blue", alpha=0.2,
            label="empirical 10-90% range (future coverage not validated)",
        )  # fmt: skip
        ax.set_title(f"{country} (USD thousand, origin {last})")
        ax.legend(fontsize=8, loc="upper left")
        ax.grid(alpha=0.3)
    fig.tight_layout()
    fig.savefig(path, dpi=120)
    plt.close(fig)


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--data", type=Path, required=True)
    parser.add_argument("--out", type=Path, default=Path("outputs/seasonal"))
    parser.add_argument("--first-month", default="2018-01")
    args = parser.parse_args(argv)
    args.out.mkdir(parents=True, exist_ok=True)
    first_month = pd.Period(args.first_month, freq="M")
    series = load_checked(args.data, DEFAULT_COLUMNS, first_month)
    created_at = datetime.now(UTC).isoformat()

    settings = {
        "step": "seasonal_baselines",
        "written_at": created_at,
        "data_file": args.data.name,
        "data_sha256": file_sha256(args.data),
        "data_collected_on": DATA_COLLECTED_ON,
        "first_month": str(first_month),
        "methods": METHODS,
        "seas_ma3": "기준월까지 완결된 연도만으로 월 지수(그 달 ÷ 그해 월평균, 달별 평균, 평균 1로 "
        "정규화). 최근 3개월을 각 달 지수로 나눈 평균 × 맞힐 달 지수",
        "yoy_growth": "y[o+h-12] × (y[o-2..o] 합 ÷ y[o-14..o-12] 합)",
        "valid_months": [str(VALID_MONTHS[0]), str(VALID_MONTHS[-1])],
        "margin": MARGIN,
        "rule": RULE,
        "rule_meaning": "관측 WAPE가 최대 1%p 나빠지는 것을 허용하는 선택 규칙이다. "
        "통계적 비열등성 검정이 아니다.",
        "interval": "고른 방식의 개발 구간 상대오차(실제/예측-1) 10·90% 분위수, "
        "기간별 14개국 합침. "
        "pred_low = pred×(1+q10), pred_high = pred×(1+q90). 경험적 80% 구간",
        "interval_coverage": "구간 생성 표본의 포함률은 자체 점검용이다. "
        "미래 포함률은 아직 검증하지 않았다. "
        "참고 구간(2026-06~11)의 포함률은 미래 오차가 섞이므로 계산하지 않는다.",
        "reference_months": [str(TEST_MONTHS[0]), str(TEST_MONTHS[-1])],
        "reference_use": "고르는 데 쓰지 않는다. 결정·예측 파일을 저장한 뒤 참고로만 채점한다.",
        "service": "고른 방식은 새 제안 파일에만 쓴다. 기존 MA3 전달 파일은 그대로 두고, "
        "서비스 교체는 팀이 정한다.",
        "limits": "2018년부터의 계절 패턴이 지금과 다를 수 있다. "
        "연도가 많다고 더 정확하다는 보장은 없다.",
        "tl07_extended": "제안 형식(강민지 확인 전). horizon 0 = 실측(2023-01~), 1~3 = 예측. "
        "base_period = 예측 기준월(마지막 실측 달). 계절 지수 계산에는 2018년부터 사용",
    }
    try:
        with (args.out / "settings.json").open("x", encoding="utf-8") as file:
            json.dump(settings, file, ensure_ascii=False, indent=2)
    except FileExistsError as error:
        raise SystemExit(f"이미 실행했습니다: {args.out / 'settings.json'}") from error

    # 2) 개발 구간 비교·선택
    dev = predict(series, VALID_MONTHS)
    dev.to_csv(args.out / "dev_predictions.csv", index=False)
    expected = len(COUNTRIES) * len(VALID_MONTHS)
    problems = invalid(dev, expected)
    if any(name == REFERENCE for _, name in problems):
        raise SystemExit(f"MA3 예측에 문제가 있습니다: {problems}")
    dev_scores = score_table(dev)
    by_country = scores_by(dev, ["horizon", "model", "country"])["wape"].unstack("model")
    decisions = choose(dev_scores, problems)

    # 3) 구간
    bands = intervals(dev, decisions)
    dev_coverage = coverage(dev, bands)
    widths = {h: float(b["q90"] - b["q10"]) for h, b in bands.items()}
    (args.out / "decisions.json").write_text(
        json.dumps(
            {
                f"h{h}": d | {"interval": bands[h], "relative_width": widths[h]}
                for h, d in decisions.items()
            }
            | {"widening_h1_to_h3": bool(widths[1] < widths[2] < widths[3])},
            ensure_ascii=False,
            indent=2,
        ),  # fmt: skip
        encoding="utf-8",
    )
    dev_scores.to_csv(args.out / "dev_scores.csv")
    by_country.to_csv(args.out / "dev_wape_by_country.csv")
    dev_coverage.to_csv(args.out / "dev_interval_coverage.csv", index=False)

    # 4) 기준월 예측
    forecasts = future(series, decisions, bands)
    forecasts.assign(month=forecasts["month"].astype(str)).to_csv(
        args.out / "future_all_methods.csv", index=False
    )
    tl07(series, forecasts, created_at).to_csv(
        args.out / "forecast_tl07_extended.csv", index=False, encoding="utf-8-sig"
    )
    plot(series, forecasts, args.out / "forecast_4countries.png")

    # 5) 참고: 이미 본 2026-06~11
    ref = predict(series, TEST_MONTHS)
    ref.to_csv(args.out / "reference_predictions.csv", index=False)
    ref_scores = score_table(ref)
    ref_scores.to_csv(args.out / "reference_scores.csv")
    comparison = pd.concat(
        {"dev": dev_scores, "reference_2026_06_11": ref_scores[["wape", "wape_ex_usa", "mae"]]},
        axis=1,
    )
    comparison.to_csv(args.out / "comparison.csv")

    fmt = {"float_format": lambda v: f"{v:.4f}"}
    print("[비교표: 개발 구간(선택용) | 2026-06~11(참고)]")
    print(comparison.to_string(**fmt))
    print("\n[판정]")
    for h, d in decisions.items():
        gaps = ", ".join(
            f"{n} 차이 {c['wape_gap_vs_ma3']:+.4f}/{c['wape_ex_usa_gap_vs_ma3']:+.4f}"
            f"{' 통과' if c['passed'] else ' 탈락'}"
            for n, c in d["checks"].items()
        )
        print(f"  {h}개월: {d['chosen']} ({gaps})")
    print("\n[구간 (상대오차 분위수)]")
    for h, b in bands.items():
        print(f"  {h}개월 {b['method']}: q10 {b['q10']:+.4f}, q90 {b['q90']:+.4f}, "
              f"폭 {widths[h]:.4f}, n {b['n']}")  # fmt: skip
    print(f"  h1<h2<h3로 넓어짐: {widths[1] < widths[2] < widths[3]}")
    print("\n[개발 구간 포함률 (구간 생성 표본, 자체 점검용)]")
    print(
        dev_coverage.pivot(index="country", columns="horizon", values="coverage").to_string(**fmt)
    )
    print("\n[개발 구간 국가별 WAPE]")
    print(by_country.to_string(**fmt))
    print(f"\n결과 저장: {args.out.resolve()}")


if __name__ == "__main__":
    main()
