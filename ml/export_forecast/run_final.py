"""3단계 실행: 예측 기간 1~3개월 최종 테스트 → 전체 기간 재학습 → 미래 예측.

실행 (ml 폴더에서):
    # 1) 개발 구간 재현 확인만 (최종 테스트 구간은 보지 않는다)
    uv run python -m export_forecast.run_final --data <CSV> --dev-only
    # 2) 최종 테스트 1회 + 재학습 + 예측
    uv run python -m export_forecast.run_final --data <CSV>
    # 3) 테스트 뒤 단계(재학습·출력)에서 실패했을 때만: 저장된 테스트 예측으로 이어서
    uv run python -m export_forecast.run_final --data <CSV> --resume

평가 가정: 현재 확보한 자료로, 기준월까지의 실적이 알려졌다고 가정한 과거 평가다.
최종 테스트는 "최종 평가 및 서비스 채택 판단"용이다. 채택 규칙은 실행 전에 settings.json에 적는다.
테스트 결과를 본 뒤 모델·설정을 바꾸지 않는다. 그래서 최종 테스트는 한 번만 돈다.
- 테스트 시작 전에 settings.json을 '없을 때만 만들기'로 쓴다. 이미 있으면 멈춘다.
- 테스트 예측은 끝나자마자 test_predictions.csv로 저장한다.
- --resume은 저장된 테스트 예측을 다시 읽어 그 뒤 단계만 한다. 테스트는 다시 돌리지 않는다.
- 출력 폴더를 바꿔 다시 돌리는 것도 금지한다(운영 규칙, WORKLOG에 기록).
"""

import argparse
import json
from datetime import UTC, datetime
from pathlib import Path

import joblib
import pandas as pd

from export_forecast import horizon as hz
from export_forecast.data import DEFAULT_COLUMNS, FIRST_MONTH, load_checked
from export_forecast.features import to_level
from export_forecast.metrics import bias, summarize
from export_forecast.models import ridge_trainer
from export_forecast.run import DATA_COLLECTED_ON, file_sha256

RIDGE_ALPHA = 1.0  # [7] 롤링 검증으로 고른 값
MODEL = "ridge_a1"
DECISION_BASELINE = "moving_average_3"  # [6]~[8] 검증에서 1~3개월 모두 가장 좋은 기준선
VALID_MONTHS = pd.period_range("2025-06", "2026-05", freq="M")
TEST_MONTHS = pd.period_range("2026-06", "2026-11", freq="M")
RULE = (
    f"기간마다 최종 테스트 WAPE(84개 예측을 합쳐 잼)가 {MODEL} < {DECISION_BASELINE}이면 "
    f"{MODEL}, 같거나 나쁘면 {DECISION_BASELINE}로 서비스한다."
)


def scores_by(predictions: pd.DataFrame, keys: list[str]) -> pd.DataFrame:
    """지표 표. WAPE는 그룹 안의 예측을 모두 합쳐서 잰다. bias 음수 = 과소예측."""

    def _row(group: pd.DataFrame) -> pd.Series:
        row = summarize(group).iloc[0]
        row["bias"] = bias(group["actual"], group["pred"])
        return row

    return predictions.groupby(keys)[["actual", "pred"]].apply(_row)


def evaluate(series: pd.DataFrame, months) -> pd.DataFrame:
    frames = []
    for h in hz.HORIZONS:
        table = hz.build_horizon_table(series, h)
        frames.append(hz.evaluate_months(table, months, {MODEL: ridge_trainer(RIDGE_ALPHA)}))
        print(f"  {h}개월 완료")
    return pd.concat(frames, ignore_index=True)


def print_scores(title: str, scores: pd.DataFrame) -> None:
    for metric in ("wape", "bias"):
        print(f"\n[{title}] {metric.upper()}")
        print(scores[metric].unstack("model").to_string(float_format=lambda v: f"{v:.4f}"))


def run_test_once(series: pd.DataFrame, out: Path, settings: dict) -> pd.DataFrame:
    """설정을 먼저 기록하고(이미 있으면 멈춤) 최종 테스트를 한 번 돌린 뒤 예측을 바로 저장한다."""
    try:
        with (out / "settings.json").open("x", encoding="utf-8") as file:
            json.dump(settings, file, ensure_ascii=False, indent=2)
    except FileExistsError as error:
        raise SystemExit(
            f"최종 테스트가 이미 시작된 기록이 있습니다: {out / 'settings.json'}\n"
            "테스트는 다시 돌리지 않습니다. 원인을 확인하고, 테스트 예측이 저장돼 있으면 "
            "--resume으로 이어서 하세요."
        ) from error
    print("\n[최종 테스트 2026-06~2026-11]")
    test = evaluate(series, TEST_MONTHS)
    test.to_csv(out / "test_predictions.csv", index=False)
    return test


def load_saved_test(out: Path, data_sha256: str) -> tuple[pd.DataFrame, dict]:
    """--resume: 저장된 설정과 테스트 예측을 읽는다. 데이터가 바뀌었거나 예측이 없으면 멈춘다."""
    settings_path, predictions_path = out / "settings.json", out / "test_predictions.csv"
    if not settings_path.exists() or not predictions_path.exists():
        raise SystemExit(
            "이어서 할 테스트 예측이 없습니다. 테스트 도중 실패한 것이므로 다시 돌리지 말고 "
            "원인을 확인하세요."
        )
    settings = json.loads(settings_path.read_text(encoding="utf-8"))
    if settings["data_sha256"] != data_sha256:
        raise SystemExit("settings.json의 데이터 해시와 지금 데이터가 다릅니다. 멈춥니다.")
    test = pd.read_csv(predictions_path)
    for column in ("month", "origin_month"):
        test[column] = pd.PeriodIndex(test[column], freq="M")
    print(f"\n[이어서] 저장된 테스트 예측 {len(test)}행을 씁니다. 테스트는 다시 돌리지 않습니다.")
    return test, settings


def forecast_future(series: pd.DataFrame, decisions: dict, out: Path, data_sha256: str):
    """전체 기간으로 다시 학습하고, 마지막 달을 기준월로 1~3개월 뒤를 예측한다."""
    last_month = series["month"].max()
    created_at = datetime.now(UTC).isoformat()
    base_period = f"{FIRST_MONTH}~{last_month}"
    rows = []
    for h in hz.HORIZONS:
        table = hz.build_horizon_table(series, h)
        future = table[table["origin_month"] == last_month]
        method = decisions[h]
        if method == MODEL:
            train = hz.labeled(table)
            predict = ridge_trainer(RIDGE_ALPHA)(train)
            pred = to_level(predict(future), future["lag_1"])
            joblib.dump(
                {
                    "pipeline": predict.__self__,
                    "horizon": h,
                    "origin_month": str(last_month),
                    "train_target_months": [str(train["month"].min()), str(train["month"].max())],
                    "data_sha256": data_sha256,
                },
                out / f"model_h{h}.joblib",
            )
        else:
            pred = future[hz.BASELINE_COLUMNS[method]].to_numpy()
        rows.append(
            pd.DataFrame(
                {
                    "country": future["country"].to_numpy(),
                    "month": future["month"].astype(str).to_numpy(),
                    "actual": None,
                    "pred": pred.round(1),
                    "model_version": f"{method}_h{h}_o{last_month}",
                    "base_period": base_period,
                    "created_at": created_at,
                    "horizon": h,
                    "origin_month": str(last_month),
                }
            )
        )
    forecast = pd.concat(rows, ignore_index=True)
    tl07 = ["country", "month", "actual", "pred", "model_version", "base_period", "created_at"]
    forecast[tl07].to_csv(out / "forecast_tl07.csv", index=False)
    forecast.to_csv(out / "forecast_detail.csv", index=False)
    return forecast, created_at


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--data", type=Path, required=True)
    parser.add_argument("--out", type=Path, default=Path("outputs/final"))
    parser.add_argument("--dev-only", action="store_true")
    parser.add_argument("--resume", action="store_true")
    args = parser.parse_args(argv)
    args.out.mkdir(parents=True, exist_ok=True)

    series = load_checked(args.data, DEFAULT_COLUMNS)
    data_sha256 = file_sha256(args.data)

    if args.resume:
        test, settings = load_saved_test(args.out, data_sha256)
    else:
        # 1) 개발 구간: [7]·[8] 숫자를 같은 코드로 재현하는지 확인
        print("[개발 구간 검증 2025-06~2026-05]")
        dev = evaluate(series, VALID_MONTHS)
        dev_scores = scores_by(dev, ["horizon", "model"])
        dev.to_csv(args.out / "dev_predictions.csv", index=False)
        dev_scores.to_csv(args.out / "dev_scores.csv")
        print_scores("개발 구간", dev_scores)
        if args.dev_only:
            return

        # 2) 설정·규칙 기록 → 3) 최종 테스트 1회
        settings = {
            "step": "final_test_horizons",
            "written_at": datetime.now(UTC).isoformat(),
            "assumption": "현재 확보한 자료로, 기준월까지 실적이 알려졌다고 가정한 과거 평가",
            "purpose": "최종 평가 및 서비스 채택 판단 (채택된 쪽 점수는 독립 평가가 아님)",
            "operation_rule": "최종 테스트는 1회. 출력 폴더를 바꿔 다시 돌리지 않는다.",
            "data_file": args.data.name,
            "data_sha256": data_sha256,
            "data_collected_on": DATA_COLLECTED_ON,
            "horizons": list(hz.HORIZONS),
            "model": MODEL,
            "ridge_alpha": RIDGE_ALPHA,
            "decision_baseline": DECISION_BASELINE,
            "rule": RULE,
            "test_months": [str(TEST_MONTHS[0]), str(TEST_MONTHS[-1])],
            "refit": "맞힐 달마다, 맞힐 달이 기준월 이하인 행으로 다시 학습",
            "dev_wape": {
                f"h{h}_{m}": round(v, 4) for (h, m), v in dev_scores["wape"].to_dict().items()
            },
        }
        test = run_test_once(series, args.out, settings)

    test_scores = scores_by(test, ["horizon", "model"])
    by_country = scores_by(test, ["horizon", "model", "country"])["wape"].unstack("model")
    by_month = scores_by(test, ["horizon", "model", "month"])["wape"].unstack("model")
    test_scores.to_csv(args.out / "test_scores.csv")
    by_country.to_csv(args.out / "test_wape_by_country.csv")
    by_month.to_csv(args.out / "test_wape_by_month.csv")
    print_scores("최종 테스트", test_scores)

    decisions = {h: hz.adopt(test_scores.loc[h], MODEL, DECISION_BASELINE) for h in hz.HORIZONS}
    for h, method in decisions.items():
        print(f"  {h}개월: {method}")

    # 4) 전체 기간 재학습 → 미래 예측
    _, created_at = forecast_future(series, decisions, args.out, data_sha256)

    record = {
        **settings,
        "test_scores": {
            f"h{h}_{m}": {k: round(float(v), 4) for k, v in row.items()}
            for (h, m), row in test_scores[["wape", "mae", "mape", "bias"]].iterrows()
        },
        "decisions": {f"h{h}": m for h, m in decisions.items()},
        "forecast_origin": str(series["month"].max()),
        "forecast_created_at": created_at,
        "resumed": args.resume,
    }
    (args.out / "run_record.json").write_text(
        json.dumps(record, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    print(f"\n결과 저장: {args.out.resolve()}")


if __name__ == "__main__":
    main()
