"""4단계 실행: 후보 모델 비교 (Ridge · CatBoost · Theta vs 기준선 3개).

실행 (ml 폴더에서):
    uv run python -m export_forecast.run_compare --data <CSV>

- 후보와 채택 규칙은 실행 전에 settings.json에 적는다. 결과를 본 뒤 후보를 더하지 않는다.
- 고르는 데는 개발 구간(2025-06~2026-05)만 쓴다. 2026-06~11은 쓰지 않는다.
- 후보가 규칙을 통과해도 바로 서비스를 바꾸지 않는다. 후보를 동결하고 기준월 2026-11의 예측을
  저장한 뒤, 새 실적(2026-12 이후)으로 확인하고 바꾼다. 지금 서비스는 3개월 평균 그대로다.
"""

import argparse
import importlib.metadata
import json
from datetime import UTC, datetime
from pathlib import Path

import pandas as pd

from export_forecast import candidates as cand
from export_forecast import horizon as hz
from export_forecast.data import DEFAULT_COLUMNS, load_checked
from export_forecast.features import NUMERIC_FEATURES, to_level
from export_forecast.models import (
    EARLY_STOPPING_MONTHS,
    EARLY_STOPPING_ROUNDS,
    LGBM_PARAMS,
    lgbm_trainer,
    ridge_trainer,
)
from export_forecast.run import DATA_COLLECTED_ON, file_sha256
from export_forecast.run_final import VALID_MONTHS, scores_by

CANDIDATES = ["ridge_a1", "catboost_d4", "theta"]
OPTIONAL = ["lgbm_l15"]  # 기간 확장 실험(A)에서 함께 비교하기로 미리 기록한 후보
BASELINES = list(hz.BASELINE_COLUMNS)
HALVES = (VALID_MONTHS[:6], VALID_MONTHS[6:])
MARGIN = 0.01  # 팀 승인 전 제안값. 통계적 유의성 기준이 아니다
RULE = (
    "기간별로, 개발 구간 합산 WAPE가 가장 낮은 기준선 B보다 1%p 이상 낮고, "
    "앞 6개월(2025-06~11)과 뒤 6개월(2025-12~2026-05) 각각에서도 B보다 낮은 후보만 통과. "
    "여럿이면 합산 WAPE가 가장 낮은 후보, 없으면 B 유지. "
    "통과해도 새 실적으로 확인하기 전에는 서비스를 바꾸지 않는다."
)


def trainers(h: int, rounds_log: dict, names: list[str] | None = None) -> dict:
    every = {
        "ridge_a1": lambda: ridge_trainer(1.0),
        "catboost_d4": lambda: cand.catboost_trainer(
            h, rounds_log.setdefault(f"catboost_d4_h{h}", [])
        ),
        "lgbm_l15": lambda: lgbm_trainer(15, rounds_log.setdefault(f"lgbm_l15_h{h}", []), h=h),
    }
    names = names or list(every)
    return {name: every[name]() for name in names if name in every}


def predict_all(series: pd.DataFrame, months, rounds_log: dict, names: list[str]) -> pd.DataFrame:
    frames = []
    for h in hz.HORIZONS:
        table = hz.build_horizon_table(series, h)
        frames.append(hz.evaluate_months(table, months, trainers(h, rounds_log, names)))
        if "theta" in names:
            frames.append(cand.theta_predictions(series, table, months))
        print(f"  {h}개월 완료")
    return pd.concat(frames, ignore_index=True)


def win_rate(predictions: pd.DataFrame, baseline_by_h: dict, names: list[str]) -> pd.DataFrame:
    """월별로 후보가 그 기간의 가장 좋은 기준선보다 WAPE가 낮았던 달의 비율 (공개용)."""
    monthly = scores_by(predictions, ["horizon", "model", "month"])["wape"].unstack("model")
    rows = []
    for h, base in baseline_by_h.items():
        part = monthly.loc[h]
        for name in names:
            rows.append(
                {"horizon": h, "model": name, "baseline": base,
                 "months_won": int((part[name] < part[base]).sum()), "months": len(part)}
            )  # fmt: skip
    return pd.DataFrame(rows)


def forecast_frozen(series: pd.DataFrame, chosen: dict) -> pd.DataFrame:
    """규칙을 통과한 후보와 3개월 평균의 기준월 예측을 함께 저장한다(새 실적 확인용)."""
    last = series["month"].max()
    rows = []
    for h, name in chosen.items():
        table = hz.build_horizon_table(series, h)
        future = table[table["origin_month"] == last]
        methods = {"moving_average_3": future["ma_3"].to_numpy()}
        if name in ("ridge_a1", "catboost_d4", "lgbm_l15"):
            predict = trainers(h, {}, [name])[name](hz.labeled(table))
            methods[name] = to_level(predict(future), future["lag_1"])
        elif name == "theta":
            by_country = {c: g.sort_values("month")["value"] for c, g in series.groupby("country")}
            methods[name] = [cand.theta_forecast(by_country[c], h) for c in future["country"]]
        for method, pred in methods.items():
            rows.append(
                pd.DataFrame(
                    {"horizon": h, "origin_month": str(last),
                     "month": future["month"].astype(str).to_numpy(),
                     "country": future["country"].to_numpy(), "model": method, "pred": pred}
                )
            )  # fmt: skip
    return pd.concat(rows, ignore_index=True) if rows else pd.DataFrame()


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--data", type=Path, required=True)
    parser.add_argument("--out", type=Path, default=Path("outputs/compare"))
    parser.add_argument("--first-month", default="2023-01", help="데이터 시작 월")
    parser.add_argument(
        "--candidates", nargs="+", default=CANDIDATES, choices=CANDIDATES + OPTIONAL
    )
    parser.add_argument("--experiment", default="candidate_comparison", help="실험 이름")
    args = parser.parse_args(argv)
    args.out.mkdir(parents=True, exist_ok=True)
    names = list(args.candidates)
    first_month = pd.Period(args.first_month, freq="M")

    series = load_checked(args.data, DEFAULT_COLUMNS, first_month)
    settings = {
        "step": args.experiment,
        "first_month": str(first_month),
        "written_at": datetime.now(UTC).isoformat(),
        "data_file": args.data.name,
        "data_sha256": file_sha256(args.data),
        "data_collected_on": DATA_COLLECTED_ON,
        "horizons": list(hz.HORIZONS),
        "candidates": names,
        "catboost_params": cand.CATBOOST_PARAMS,
        "lgbm_params": {**LGBM_PARAMS, "num_leaves": 15} if "lgbm_l15" in names else None,
        "catboost_early_stopping": (
            f"학습 창의 마지막 {EARLY_STOPPING_MONTHS}개 맞힐 달로 조기 종료"
            f"({EARLY_STOPPING_ROUNDS}회), 내부 학습은 맞힐 달 <= 내부 검증 첫 달 - h. "
            "정한 나무 수로 학습 창 전체를 다시 학습"
        ),
        "theta": {**cand.THETA_PARAMS, **cand.THETA_FIT, **cand.THETA_FORECAST},
        "features": list(NUMERIC_FEATURES) + ["month_of_year", "country"],
        "invalid_rule": "168쌍 중 빠짐·중복·빈 값·무한대·0 이하 예측이 있으면 그 기간의 후보 무효",
        "tie_rule": f"합산 WAPE가 같으면 candidates 순서({', '.join(names)})",
        "service": "잠정 후보가 없어도 있어도 지금 서비스는 moving_average_3 그대로",
        "versions": {
            name: importlib.metadata.version(name)
            for name in ("catboost", "lightgbm", "statsmodels", "scikit-learn", "pandas", "numpy")
        },
        "baselines": BASELINES,
        "valid_months": [str(VALID_MONTHS[0]), str(VALID_MONTHS[-1])],
        "halves": [[str(m[0]), str(m[-1])] for m in HALVES],
        "margin": MARGIN,
        "rule": RULE,
        "not_used": "2026-06~11(이미 본 최종 테스트 구간)은 고르는 데 쓰지 않는다",
        "later": "과거 데이터 확장 실험(A)에는 lgbm_l15도 포함한다",
    }
    try:
        with (args.out / "settings.json").open("x", encoding="utf-8") as file:
            json.dump(settings, file, ensure_ascii=False, indent=2)
    except FileExistsError as error:
        raise SystemExit(
            f"이 비교는 이미 실행됐습니다: {args.out / 'settings.json'}. "
            "후보·규칙을 바꾸려면 새 실험으로 기록하세요."
        ) from error

    print("[개발 구간 2025-06~2026-05 후보 비교]")
    rounds_log: dict = {}
    predictions = predict_all(series, VALID_MONTHS, rounds_log, names)
    predictions.to_csv(args.out / "dev_predictions.csv", index=False)

    scores = scores_by(predictions, ["horizon", "model"])
    by_country = scores_by(predictions, ["horizon", "model", "country"])["wape"].unstack("model")
    halves = pd.concat(
        {
            f"{m[0]}~{m[-1]}": scores_by(
                predictions[predictions["month"].isin(m)], ["horizon", "model"]
            )["wape"]
            for m in HALVES
        },
        axis=1,
    )
    expected_rows = 14 * len(VALID_MONTHS)
    decisions = {}
    for h in hz.HORIZONS:
        part = predictions[predictions["horizon"] == h]
        invalid = cand.invalid_models(part, expected_rows)
        bad_baselines = {k: v for k, v in invalid.items() if k in BASELINES}
        if bad_baselines:
            raise SystemExit(f"기준선 예측에 문제가 있습니다: {bad_baselines}")
        decisions[h] = cand.select(part, names, BASELINES, HALVES, MARGIN, invalid)
    wins = win_rate(predictions, {h: d["best_baseline"] for h, d in decisions.items()}, names)

    train_rows = pd.DataFrame(
        [
            {
                "horizon": h,
                "month": str(m),
                "train_rows": len(hz.train_rows_for(hz.build_horizon_table(series, h), m)),
            }
            for h in hz.HORIZONS
            for m in VALID_MONTHS
        ]
    )
    train_rows.to_csv(args.out / "dev_train_rows.csv", index=False)
    scores.to_csv(args.out / "dev_scores.csv")
    by_country.to_csv(args.out / "dev_wape_by_country.csv")
    halves.to_csv(args.out / "dev_wape_by_half.csv")
    wins.to_csv(args.out / "dev_months_won.csv", index=False)
    (args.out / "decisions.json").write_text(
        json.dumps(
            {f"h{h}": d for h, d in decisions.items()} | {"catboost_rounds": rounds_log},
            ensure_ascii=False,
            indent=2,
        ),
        encoding="utf-8",
    )

    for metric in ("wape", "bias"):
        print(f"\n[{metric.upper()}]")
        print(scores[metric].unstack("model").to_string(float_format=lambda v: f"{v:.4f}"))
    print("\n[앞·뒤 6개월 WAPE]")
    print(halves.unstack("model").to_string(float_format=lambda v: f"{v:.4f}"))
    print("\n[월별 승리 (가장 좋은 기준선 대비, 공개용)]")
    print(wins.to_string(index=False))
    rows_range = train_rows.groupby("horizon")["train_rows"].agg(["min", "max"])
    print("\n[학습 행 수 (검증 달별 최소~최대)]")
    print(rows_range.to_string())
    print("\n[판정]")
    for h, d in decisions.items():
        base = f"{d['best_baseline']} {d['best_baseline_wape']:.4f}"
        found = d["provisional_candidate"] or "잠정 후보 없음"
        print(f"  {h}개월: {found} (가장 좋은 기준선 {base}). 서비스는 3개월 평균 유지")

    chosen = {h: d["provisional_candidate"] for h, d in decisions.items()}
    chosen = {h: name for h, name in chosen.items() if name}
    if chosen:
        frozen = forecast_frozen(series, chosen)
        frozen.to_csv(args.out / "frozen_forecasts.csv", index=False)
        print(f"\n동결한 후보 예측 저장: {args.out / 'frozen_forecasts.csv'} (새 실적으로 확인용)")
    print(f"\n결과 저장: {args.out.resolve()}")


if __name__ == "__main__":
    main()
