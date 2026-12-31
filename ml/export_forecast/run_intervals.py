"""8단계 실행: 나라별 예측 범위 (WORKLOG [16]).

지금 범위(개발 구간 168개 오차의 풀링 분위수)를 고친다.

실행 (ml 폴더에서):
    uv run python -m export_forecast.run_intervals --data <2018~2026 합본 CSV>

방법
- 점예측 2개(MA3, seas_half B)의 과거 롤링 오차 r = 실제/예측 - 1을 기준월 2019-12부터 만든다
  (B의 계절 지수에 12개 달이 모두 필요한 첫 기준월). 2020년 코로나 오차도 지우지 않는다.
- 목표월 m(기간 h)의 범위는 기준월 m-h 이하에 정답이 알려진 오차(목표월 <= m-h)만으로 만든다.
- 범위 방식 3개: pooled(14개국 합침), country(나라별, 오차 24개 미만이면 pooled로 대체),
  shrink50(두 분위수의 50:50 평균. 포함률을 보장하지 않는다).
- 주지표: 나라 규모로 나눈 pinball loss(하한 alpha 0.1, 상한 0.9)를 나라·기간마다 평균한 뒤
  14개국·3기간을 같은 비중으로 평균. 규모 = 그 나라의 2024-04~2025-03 평균(첫 검증 기준월까지).
  보조: 금액 기준 pinball loss 합, 포함률(전체·나라별), 평균 상대 폭.
- 점예측 방법별로 주지표가 가장 낮은 범위 방식을 고른다. 같으면 pooled > shrink50 > country.
- 검증 구간 2025-06~2026-05는 B 설계에도 쓴 구간이므로 "시간 순서를 지킨 개발 구간 검증"이다.
- 결정 저장 뒤: 2026-06~11 참고 포함률, 기준월 2026-11 범위(목표월 <= 2026-11 오차 전부)를 새 제안
  파일로 저장한다. 기존 동결 범위(track.py, seasonal_v2)는 덮어쓰지 않는다.
"""

import argparse
import json
from datetime import UTC, datetime
from pathlib import Path

import numpy as np
import pandas as pd

from export_forecast import horizon as hz
from export_forecast import run_seasonal_v2 as v2
from export_forecast.data import COUNTRIES, DEFAULT_COLUMNS, load_checked
from export_forecast.run import DATA_COLLECTED_ON, file_sha256
from export_forecast.run_final import TEST_MONTHS, VALID_MONTHS

POINTS = {"moving_average_3": "ma_3", "seas_half": "seas_half"}
INTERVAL_METHODS = ["pooled", "shrink50", "country"]  # 이 순서가 동률 우선순위
QUANTILES = (0.10, 0.90)
FIRST_ORIGIN = pd.Period("2019-12", freq="M")
MIN_COUNTRY_ERRORS = 24
SCALE_MONTHS = pd.period_range("2024-04", "2025-03", freq="M")


def backtest(series: pd.DataFrame) -> pd.DataFrame:
    """기간별로 기준월 FIRST_ORIGIN 이후 모든 목표월의 점예측과 상대오차."""
    last = series["month"].max()
    frames = []
    for h in hz.HORIZONS:
        table = v2.extend(series, hz.build_horizon_table(series, h))
        months = pd.period_range(FIRST_ORIGIN + h, last, freq="M")
        frames.append(hz.evaluate_months(table, months, {}, baselines=POINTS))
    out = pd.concat(frames, ignore_index=True)
    if not (np.isfinite(out["pred"]) & (out["pred"] > 0)).all():
        raise SystemExit("백테스트 예측에 빈 값·0 이하 값이 있습니다.")
    out["r"] = out["actual"] / out["pred"] - 1
    return out


def quantile_set(errors: pd.DataFrame) -> dict:
    """한 기준월에 알려진 오차로 나라별 (방식 → (q10, q90), 표본 수)."""
    pooled = tuple(np.quantile(errors["r"], QUANTILES))
    out = {}
    for country in COUNTRIES:
        mine = errors.loc[errors["country"] == country, "r"]
        enough = len(mine) >= MIN_COUNTRY_ERRORS
        own = tuple(np.quantile(mine, QUANTILES)) if enough else pooled
        shrink = tuple((a + b) / 2 for a, b in zip(pooled, own, strict=True))
        out[country] = {"pooled": pooled, "country": own, "shrink50": shrink,
                        "n_country": len(mine), "fallback": not enough}  # fmt: skip
    return out


def intervals_for(bt: pd.DataFrame, months) -> pd.DataFrame:
    """bt에서 months를 목표월로 하는 행에, 그 기준월까지 알려진 오차로 만든 범위를 붙인다."""
    rows = []
    for (model, h), part in bt.groupby(["model", "horizon"]):
        for month in months:
            origin = month - h
            known = part[part["month"] <= origin]
            qs = quantile_set(known)
            target = part[part["month"] == month]
            for _, row in target.iterrows():
                q = qs[row["country"]]
                entry = {"model": model, "horizon": h, "month": month, "country": row["country"],
                         "actual": row["actual"], "pred": row["pred"],
                         "n_errors": len(known), "n_country": q["n_country"],
                         "fallback": q["fallback"]}  # fmt: skip
                for method in INTERVAL_METHODS:
                    low, high = q[method]
                    entry[f"{method}_low"] = row["pred"] * (1 + low)
                    entry[f"{method}_high"] = row["pred"] * (1 + high)
                rows.append(entry)
    return pd.DataFrame(rows)


def pinball(y: np.ndarray, q: np.ndarray, alpha: float) -> np.ndarray:
    diff = y - q
    return np.maximum(alpha * diff, (alpha - 1) * diff)


def evaluate(frame: pd.DataFrame, scale: pd.Series) -> pd.DataFrame:
    """점예측 × 범위 방식: 주지표(규모 정규화·국가 동일 비중), 금액 합, 포함률, 상대 폭."""
    rows = []
    y = frame["actual"].to_numpy(float)
    for model in POINTS:
        mine = frame["model"] == model
        for method in INTERVAL_METHODS:
            low, high = frame[f"{method}_low"].to_numpy(), frame[f"{method}_high"].to_numpy()
            loss = pinball(y, low, QUANTILES[0]) + pinball(y, high, QUANTILES[1])
            part = frame[mine].assign(
                loss=loss[mine],
                norm=loss[mine] / frame.loc[mine, "country"].map(scale).to_numpy(),
                inside=(y >= low)[mine] & (y <= high)[mine],
                width=((high - low) / frame["pred"].to_numpy())[mine],
            )
            per_country = part.groupby(["horizon", "country"])["norm"].mean()
            coverage = part.groupby("country")["inside"].mean()
            rows.append(
                {"model": model, "interval": method,
                 "primary_norm_pinball": float(per_country.mean()),
                 "amount_pinball_sum": float(part["loss"].sum()),
                 "coverage": float(part["inside"].mean()),
                 "coverage_min_country": float(coverage.min()),
                 "coverage_max_country": float(coverage.max()),
                 "coverage_abs_gap_mean": float((coverage - 0.8).abs().mean()),
                 "mean_relative_width": float(part["width"].mean()), "n": len(part)}
            )  # fmt: skip
    return pd.DataFrame(rows)


def choose(scores: pd.DataFrame) -> dict:
    out = {}
    for model, part in scores.groupby("model"):
        part = part.assign(order=part["interval"].map(INTERVAL_METHODS.index))
        best = part.sort_values(["primary_norm_pinball", "order"]).iloc[0]
        out[model] = {"interval": best["interval"], "primary": float(best["primary_norm_pinball"])}
    return out


def final_intervals(series: pd.DataFrame, bt: pd.DataFrame, chosen: dict) -> pd.DataFrame:
    """기준월(마지막 달) 예측에 목표월 <= 기준월 오차 전부로 만든 범위를 붙인다."""
    last = series["month"].max()
    rows = []
    for h in hz.HORIZONS:
        table = v2.extend(series, hz.build_horizon_table(series, h))
        part = table[table["origin_month"] == last]
        for model, column in POINTS.items():
            known = bt[(bt["model"] == model) & (bt["horizon"] == h) & (bt["month"] <= last)]
            qs = quantile_set(known)
            method = chosen[model]["interval"]
            for country, month, pred in zip(
                part["country"], part["month"], part[column], strict=True
            ):
                low, high = qs[country][method]
                rows.append(
                    {"country": country, "month": str(month), "horizon": h, "model": model,
                     "pred": round(pred, 1), "pred_low": round(pred * (1 + low), 1),
                     "pred_high": round(pred * (1 + high), 1), "interval_method": method,
                     "n_errors": len(known), "n_country": qs[country]["n_country"],
                     "base_period": str(last), "unit": "천달러"}
                )  # fmt: skip
    return pd.DataFrame(rows)


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--data", type=Path, required=True)
    parser.add_argument("--out", type=Path, default=Path("outputs/intervals"))
    parser.add_argument("--first-month", default="2018-01")
    args = parser.parse_args(argv)
    args.out.mkdir(parents=True, exist_ok=True)
    first_month = pd.Period(args.first_month, freq="M")
    series = load_checked(args.data, DEFAULT_COLUMNS, first_month)
    scale = series[series["month"].isin(SCALE_MONTHS)].groupby("country")["value"].mean()

    settings = {
        "step": "country_intervals",
        "written_at": datetime.now(UTC).isoformat(),
        "data_file": args.data.name,
        "data_sha256": file_sha256(args.data),
        "data_collected_on": DATA_COLLECTED_ON,
        "first_month": str(first_month),
        "points": POINTS,
        "interval_methods": INTERVAL_METHODS,
        "first_origin": str(FIRST_ORIGIN),
        "min_country_errors": MIN_COUNTRY_ERRORS,
        "quantiles": QUANTILES,
        "time_rule": "목표월 m(기간 h)의 범위는 목표월 <= m-h인 오차만 사용(확장 창)",
        "primary": "나라 규모(2024-04~2025-03 평균)로 나눈 pinball loss(0.1·0.9 합)의 "
        "나라·기간별 평균을 14개국·3기간 같은 비중으로 평균",
        "secondary": "금액 pinball loss 합, 포함률(전체·나라별), 평균 상대 폭",
        "choose": "점예측 방법별로 주지표 최소, 같으면 pooled > shrink50 > country",
        "valid_months": [str(VALID_MONTHS[0]), str(VALID_MONTHS[-1])],
        "meaning": "B 설계에도 쓴 개발 구간이라 독립 평가가 아니라 "
        "시간 순서를 지킨 개발 구간 검증. "
        "shrink50은 포함률을 보장하지 않는다. 기간별 폭을 억지로 넓히지 않는다.",
        "covid": "2020년 오차를 지우지 않는다",
        "reference_use": "2026-06~11 포함률은 결정 저장 뒤 참고로만",
        "output": "기준월 2026-11 범위는 새 제안 파일. 기존 동결 범위는 덮어쓰지 않는다.",
    }
    try:
        with (args.out / "settings.json").open("x", encoding="utf-8") as file:
            json.dump(settings, file, ensure_ascii=False, indent=2)
    except FileExistsError as error:
        raise SystemExit(f"이미 실행했습니다: {args.out / 'settings.json'}") from error

    bt = backtest(series)
    bt.to_csv(args.out / "backtest_errors.csv", index=False)
    dev = intervals_for(bt, VALID_MONTHS)
    dev.to_csv(args.out / "dev_intervals.csv", index=False)
    dev_scores = evaluate(dev, scale)
    dev_scores.to_csv(args.out / "dev_scores.csv", index=False)
    chosen = choose(dev_scores)
    by_country = []
    for model, d in chosen.items():
        part = dev[dev["model"] == model]
        method = d["interval"]
        inside = (part["actual"] >= part[f"{method}_low"]) & (
            part["actual"] <= part[f"{method}_high"]
        )
        by_country.append(
            inside.groupby([part["country"], part["horizon"]]).mean().unstack("horizon")
            .assign(model=model, interval=method)
        )  # fmt: skip
    pd.concat(by_country).to_csv(args.out / "dev_coverage_by_country.csv")
    (args.out / "decisions.json").write_text(
        json.dumps({"chosen": chosen, "min_errors_at_first_dev_origin": int(dev["n_errors"].min()),
                    "min_country_errors_at_first_dev_origin": int(dev["n_country"].min()),
                    "fallback_rows": int(dev["fallback"].sum())},
                   ensure_ascii=False, indent=2),
        encoding="utf-8",
    )  # fmt: skip

    final = final_intervals(series, bt, chosen)
    final.to_csv(args.out / "forecast_intervals_v2.csv", index=False, encoding="utf-8-sig")

    ref = intervals_for(bt, TEST_MONTHS)
    ref_scores = evaluate(ref, scale)
    ref_scores.to_csv(args.out / "reference_scores.csv", index=False)

    fmt = {"float_format": lambda v: f"{v:.4f}"}
    print("[개발 구간 2025-06~2026-05 (시간 순서를 지킨 검증, 선택용)]")
    print(dev_scores.to_string(index=False, **fmt))
    print(f"\n[선택] {chosen}")
    counts = (int(dev["n_errors"].min()), int(dev["n_country"].min()), int(dev["fallback"].sum()))
    print(
        f"  첫 검증 기준월 오차 수: 전체 최소 {counts[0]}, "
        f"나라별 최소 {counts[1]}, 대체 {counts[2]}행"
    )
    print("\n[나라별 포함률 (선택된 방식)]")
    print(pd.concat(by_country).to_string(**fmt))
    print("\n[참고 2026-06~11 (선택에 쓰지 않음)]")
    print(ref_scores.to_string(index=False, **fmt))
    print("\n[기준월 2026-11 범위 합계 (나라별 범위의 합, 합계 구간 아님)]")
    print(final.groupby(["model", "horizon"])[["pred", "pred_low", "pred_high"]].sum().round(0))
    print(f"\n결과 저장: {args.out.resolve()}")


if __name__ == "__main__":
    main()
