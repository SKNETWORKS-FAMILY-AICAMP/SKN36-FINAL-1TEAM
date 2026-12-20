"""2단계 실행: Ridge · LightGBM을 기준선과 같은 롤링 검증으로 비교한다.

실행 (ml 폴더에서):
    uv run python -m export_forecast.run_models --data <관세청 14개국 CSV>

최종 테스트 구간은 여기서도 쓰지 않는다. 결과는 outputs/models/에 저장한다.
"""

import argparse
import json
from datetime import UTC, datetime
from pathlib import Path

import pandas as pd

from export_forecast import baselines, models
from export_forecast.data import DEFAULT_COLUMNS, load_checked
from export_forecast.features import build_table
from export_forecast.metrics import summarize
from export_forecast.run import DATA_COLLECTED_ON, file_sha256
from export_forecast.split import rolling_folds, split_test


def country_wape(predictions: pd.DataFrame) -> pd.DataFrame:
    scores = predictions.groupby(["model", "country"])[["actual", "pred"]].apply(
        lambda group: summarize(group).iloc[0]
    )
    return scores["wape"].unstack("model")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--data", type=Path, required=True)
    parser.add_argument("--out", type=Path, default=Path("outputs/models"))
    args = parser.parse_args()
    args.out.mkdir(parents=True, exist_ok=True)

    series = load_checked(args.data, DEFAULT_COLUMNS)
    table = build_table(series)
    dev, _ = split_test(table)  # 최종 테스트는 보지 않는다
    folds = rolling_folds(dev)

    results = [baselines.evaluate_on_folds(table, folds)]
    for alpha in models.RIDGE_ALPHAS:
        name = f"ridge_a{alpha:g}"
        results.append(models.predict_on_folds(dev, folds, name, models.ridge_trainer(alpha)))
        print(f"  {name} 완료")
    rounds_by_model = {}
    for leaves in models.LGBM_NUM_LEAVES:
        name = f"lgbm_l{leaves}"
        rounds: list[int] = []
        trainer = models.lgbm_trainer(leaves, rounds_log=rounds)
        results.append(models.predict_on_folds(dev, folds, name, trainer))
        rounds_by_model[name] = rounds
        print(f"  {name} 완료 (폴드별 학습 횟수 {rounds})")

    predictions = pd.concat(results, ignore_index=True)
    overall = summarize(predictions, by="model").sort_values("wape")
    by_country = country_wape(predictions)

    best_baseline = overall.loc[list(baselines.BASELINES)].sort_values("wape").iloc[0]
    candidates = overall.drop(index=list(baselines.BASELINES))
    best_model_name = candidates.index[0]
    best_model = candidates.iloc[0]
    best_baseline_name = overall.loc[list(baselines.BASELINES)]["wape"].idxmin()
    use_model = best_model["wape"] < best_baseline["wape"]

    importance = models.lgbm_importance(dev, folds, models.LGBM_NUM_LEAVES[0])

    predictions.to_csv(args.out / "predictions.csv", index=False)
    overall.to_csv(args.out / "scores.csv")
    by_country.to_csv(args.out / "wape_by_country.csv")
    importance.to_csv(args.out / "lgbm_importance.csv", header=["gain_share"])

    print("\n[전체, 롤링 검증 2025-06~2026-05]")
    print(overall.to_string(float_format=lambda v: f"{v:,.4f}"))
    print("\n[국가별 WAPE]")
    print(by_country.to_string(float_format=lambda v: f"{v:.3f}"))
    print("\n[LightGBM 특징 중요도 (gain 비율)]")
    print(importance.to_string(float_format=lambda v: f"{v:.3f}"))
    verdict = "모델 사용" if use_model else "기준선으로 서비스"
    print(
        f"\n[판정] 최고 모델 {best_model_name} {best_model['wape']:.4f} vs "
        f"최고 기준선 {best_baseline_name} {best_baseline['wape']:.4f} → {verdict}"
    )

    record = {
        "step": "ridge_lightgbm_vs_baselines",
        "created_at": datetime.now(UTC).isoformat(),
        "data_file": args.data.name,
        "data_sha256": file_sha256(args.data),
        "data_collected_on": DATA_COLLECTED_ON,
        "validation_period": [str(folds[0].valid_month), str(folds[-1].valid_month)],
        "folds": len(folds),
        "ridge_alphas": list(models.RIDGE_ALPHAS),
        "lgbm_params": {**models.LGBM_PARAMS, "num_leaves": list(models.LGBM_NUM_LEAVES)},
        "lgbm_early_stopping": {
            "months": models.EARLY_STOPPING_MONTHS,
            "rounds": models.EARLY_STOPPING_ROUNDS,
            "chosen_rounds_by_fold": rounds_by_model,
        },
        "wape": overall["wape"].round(4).to_dict(),
        "best_model": best_model_name,
        "best_baseline": best_baseline_name,
        "verdict": verdict,
    }
    (args.out / "run_record.json").write_text(
        json.dumps(record, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    print(f"\n결과 저장: {args.out.resolve()}")


if __name__ == "__main__":
    main()
