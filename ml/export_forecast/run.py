"""1단계 실행: 데이터 점검 → 탐색 분석 → 학습 표 → 분할 → 기준선 3개.

실행 (ml 폴더에서):
    uv run python -m export_forecast.run --data data/customs_3304991000_2023-2026_14countries.csv

결과는 outputs/에 저장한다. 최종 테스트 구간은 여기서 따로 떼어 두기만 하고 평가하지 않는다.
"""

import argparse
import hashlib
import json
from datetime import UTC, datetime
from pathlib import Path

import pandas as pd

from export_forecast import baselines, eda
from export_forecast.data import DEFAULT_COLUMNS, load_checked
from export_forecast.features import build_table
from export_forecast.split import (
    MIN_TRAIN_MONTHS,
    TEST_MONTHS,
    VALIDATION_FOLDS,
    rolling_folds,
    split_test,
)

DATA_COLLECTED_ON = "2026-12-17"  # 수집 데이터 통합본 기준일


def file_sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--data", type=Path, required=True, help="관세청 CSV 경로")
    parser.add_argument("--out", type=Path, default=Path("outputs"))
    parser.add_argument("--country-col", default=DEFAULT_COLUMNS["country"])
    parser.add_argument("--month-col", default=DEFAULT_COLUMNS["month"])
    parser.add_argument("--value-col", default=DEFAULT_COLUMNS["value"])
    args = parser.parse_args()

    columns = {"country": args.country_col, "month": args.month_col, "value": args.value_col}
    series = load_checked(args.data, columns)
    print(
        f"[점검 통과] {len(series)}행, {series['country'].nunique()}개국, "
        f"{series['month'].min()}~{series['month'].max()}"
    )

    summaries = eda.run(series, args.out / "eda")
    print("\n[국가별 비중 상위 5]")
    print(summaries["share"].head().to_string(float_format=lambda v: f"{v:,.3f}"))

    table = build_table(series)
    table.to_csv(args.out / "training_table.csv", index=False)
    dev, test = split_test(table)
    folds = rolling_folds(dev)
    print(f"\n[학습 표] {len(table)}행 = 개발 {len(dev)}행 + 최종 테스트 {len(test)}행")
    print(f"  최종 테스트 월: {test['month'].min()}~{test['month'].max()} (평가하지 않고 보관)")
    print(f"  롤링 검증 월: {folds[0].valid_month}~{folds[-1].valid_month} ({len(folds)}개 폴드)")

    predictions = baselines.evaluate_on_folds(table, folds)
    overall = baselines.overall_scores(predictions)
    by_country = baselines.country_scores(predictions)
    predictions.to_csv(args.out / "baseline_predictions.csv", index=False)
    overall.to_csv(args.out / "baseline_scores.csv")
    by_country.to_csv(args.out / "baseline_wape_by_country.csv")
    print("\n[기준선, 롤링 검증 구간]")
    print(overall.to_string(float_format=lambda v: f"{v:,.4f}"))
    print("\n[국가별 WAPE]")
    print(by_country.to_string(float_format=lambda v: f"{v:.3f}"))

    record = {
        "step": "eda_table_baselines",
        "created_at": datetime.now(UTC).isoformat(),
        "data_file": args.data.name,
        "data_sha256": file_sha256(args.data),
        "data_collected_on": DATA_COLLECTED_ON,
        "rows": len(series),
        "table_rows": len(table),
        "dev_rows": len(dev),
        "test_rows": len(test),
        "test_months": TEST_MONTHS,
        "test_period": [str(test["month"].min()), str(test["month"].max())],
        "validation_folds": VALIDATION_FOLDS,
        "min_train_months": MIN_TRAIN_MONTHS,
        "validation_period": [str(folds[0].valid_month), str(folds[-1].valid_month)],
        "baseline_wape": overall["wape"].round(4).to_dict(),
    }
    (args.out / "run_record.json").write_text(
        json.dumps(record, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    print(f"\n결과 저장: {args.out.resolve()}")


if __name__ == "__main__":
    pd.set_option("display.width", 140)
    main()
