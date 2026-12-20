"""[17] 캘린더 특징 실험: 같은 모델에서 캘린더 있음 vs 없음 (개발 구간).

실행 (ml 폴더에서):
    uv run python -m export_forecast.run_calendar --data <2018~2026 합본 CSV>

- 후보 · 특징 · 판정 규칙은 실행 전에 settings.json에 적는다. 있으면 다시 실행하지 않는다.
- 캘린더 없음 예측은 [11] 확장 실험(outputs/expA_2018start)과 행 전체가 같아야 한다.
  행 키 · 개수 완전 일치, 예측 금액과 예측 로그 증가율 절대 오차 1e-9. 아니면 멈춘다.
- 판정은 개발 구간(2025-06~2026-05)만으로 하고 저장한다. 그 뒤 2026-06~11은 참고로만 계산한다.
- 결과와 상관없이 서비스는 3개월 평균(MA3) 그대로다.
"""

import argparse
import importlib.metadata
import json
from datetime import UTC, datetime
from pathlib import Path

import numpy as np
import pandas as pd

from export_forecast import calendar_features as cf
from export_forecast import candidates as cand
from export_forecast import horizon as hz
from export_forecast.data import COUNTRIES, DEFAULT_COLUMNS, load_checked
from export_forecast.features import NUMERIC_FEATURES
from export_forecast.models import LGBM_PARAMS, lgbm_trainer, ridge_trainer
from export_forecast.run import file_sha256
from export_forecast.run_final import TEST_MONTHS, VALID_MONTHS
from export_forecast.run_seasonal import score_table

DEFAULT_CALENDAR = Path("data/fitch_ml_data/가공데이터/캘린더/marketing_calendar_2023-2027.csv")
REFERENCE_DIR = Path("outputs/expA_2018start")
MODELS = ("ridge_a1", "lgbm_l15", "catboost_d4")
BASELINES = list(hz.BASELINE_COLUMNS)
SERVICE = "moving_average_3"
WITH_CALENDAR = tuple(NUMERIC_FEATURES) + cf.CALENDAR_FEATURES
HALVES = (VALID_MONTHS[:6], VALID_MONTHS[6:])
MARGIN = 0.01
TOLERANCE = 1e-9
PASS = "이번 개발 검증에서 사전 개선 조건 충족"
FAIL = "조건 미충족"
RULE = (
    "모델 · 기간별로, 같은 모델의 캘린더 없음 대비 (1) 14개국 WAPE가 1%p 이상 낮고 "
    "(2) 앞 6개월(2025-06~11) · 뒤 6개월(2025-12~2026-05) 각각에서도 낮고 "
    "(3) 미국 제외 WAPE가 같은 모델 캘린더 없음보다 1%p 넘게 나빠지지 않으면 "
    f"'{PASS}'. 판정은 반올림 전 값으로 한다. 세 특징 묶음의 결과이며 개별 특징의 기여는 모른다. "
    "캘린더 모델 대 MA3 비교는 따로 보고한다. 결과와 상관없이 서비스는 MA3."
)


def trainers(h: int, rounds_log: dict) -> dict:
    out = {}
    for suffix, features in (("", NUMERIC_FEATURES), ("_cal", WITH_CALENDAR)):
        features = tuple(features)
        out[f"ridge_a1{suffix}"] = ridge_trainer(1.0, features)
        out[f"lgbm_l15{suffix}"] = lgbm_trainer(
            15, rounds_log.setdefault(f"lgbm_l15{suffix}_h{h}", []), h=h, features=features
        )
        out[f"catboost_d4{suffix}"] = cand.catboost_trainer(
            h, rounds_log.setdefault(f"catboost_d4{suffix}_h{h}", []), features=features
        )
    return out


def predict(series: pd.DataFrame, monthly: pd.DataFrame, months, rounds_log: dict) -> pd.DataFrame:
    frames = []
    for h in hz.HORIZONS:
        table = cf.add_calendar(hz.build_horizon_table(series, h), monthly)
        frames.append(hz.evaluate_months(table, months, trainers(h, rounds_log)))
        print(f"  {h}개월 완료")
    return pd.concat(frames, ignore_index=True)


def all_names() -> list[str]:
    return [*MODELS, *(f"{m}_cal" for m in MODELS), *BASELINES]


def check_values(frame: pd.DataFrame, label: str) -> None:
    """pred · actual이 빈 값 없는 유한한 양수인지. 빈 표도 거부한다."""
    if frame.empty:
        raise SystemExit(f"{label}: 표가 비어 있습니다")
    for column in ("pred", "actual"):
        values = pd.to_numeric(frame[column], errors="coerce").to_numpy(dtype=float)
        if not (np.isfinite(values) & (values > 0)).all():
            raise SystemExit(f"{label}: {column}에 빈 값 · 무한대 · 0 이하가 있습니다")


def check_grid(predictions: pd.DataFrame, months, label: str) -> None:
    """모델 × 기간 조합이 모두 있고, 조합마다 (국가, 맞힐 달) 키가 정확히 14 × 달 수인지."""
    check_values(predictions, label)
    expected_keys = {(c, str(m)) for c in COUNTRIES for m in months}
    for h in hz.HORIZONS:
        for name in all_names():
            part = predictions[(predictions["horizon"] == h) & (predictions["model"] == name)]
            keys = list(zip(part["country"], part["month"].astype(str), strict=True))
            if len(keys) != len(set(keys)) or set(keys) != expected_keys:
                raise SystemExit(f"{label}: {h}개월 {name}의 행 키가 맞지 않습니다")
    extra = set(predictions["model"]) - set(all_names())
    if extra:
        raise SystemExit(f"{label}: 예상하지 않은 모델 {sorted(extra)}")


def check_reproduction(predictions: pd.DataFrame, reference: pd.DataFrame) -> dict:
    """캘린더 없음 모델 · 기준선이 [11]과 행 전체가 같은지 본다. 다르면 예외.

    같은 데이터(해시 일치)라 같은 키의 기준월 금액(lag_1)이 같다. 그래서 log(pred) 차이는
    예측 로그 증가율(log(pred / lag_1)) 차이와 같다.
    """
    names = list(MODELS) + BASELINES
    keys = ["horizon", "month", "country", "model"]
    mine = predictions[predictions["model"].isin(names)].copy()
    ref = reference[reference["model"].isin(names)].copy()
    check_values(mine, "[11] 재현(이번 예측)")
    check_values(ref, "[11] 재현([11] 예측)")
    for frame in (mine, ref):
        frame["month"] = frame["month"].astype(str)
    if len(mine) != len(ref) or mine.duplicated(keys).any() or ref.duplicated(keys).any():
        raise SystemExit(f"[11] 재현 실패: 행 수 {len(mine)} vs {len(ref)} 또는 키 중복")
    merged = mine.merge(ref, on=keys, how="outer", suffixes=("", "_ref"), indicator=True)
    if (merged["_merge"] != "both").any():
        raise SystemExit("[11] 재현 실패: 행 키가 다릅니다")
    gap_pred = (merged["pred"] - merged["pred_ref"]).abs().max()
    gap_log = (np.log(merged["pred"]) - np.log(merged["pred_ref"])).abs().max()
    gap_actual = (merged["actual"] - merged["actual_ref"]).abs().max()
    result = {
        "rows": len(merged),
        "max_abs_gap_pred": float(gap_pred),
        "max_abs_gap_log_pred": float(gap_log),
        "max_abs_gap_actual": float(gap_actual),
        "tolerance_abs": TOLERANCE,
    }
    if max(gap_pred, gap_log, gap_actual) > TOLERANCE:
        raise SystemExit(f"[11] 재현 실패: {result}")
    return result


def halves_table(predictions: pd.DataFrame) -> pd.DataFrame:
    return pd.concat(
        {
            f"{m[0]}~{m[-1]}": score_table(predictions[predictions["month"].isin(m)])["wape"]
            for m in HALVES
        },
        axis=1,
    )


def decide(scores: pd.DataFrame, halves: pd.DataFrame) -> dict:
    decisions = {}
    for h in hz.HORIZONS:
        service = scores.loc[(h, SERVICE)]
        for model in MODELS:
            base, cal = scores.loc[(h, model)], scores.loc[(h, f"{model}_cal")]
            half_gaps = [
                float(halves.loc[(h, f"{model}_cal"), c] - halves.loc[(h, model), c])
                for c in halves.columns
            ]
            gap = float(cal["wape"] - base["wape"])
            gap_ex = float(cal["wape_ex_usa"] - base["wape_ex_usa"])
            ok = gap <= -MARGIN and all(g < 0 for g in half_gaps) and gap_ex <= MARGIN
            decisions[f"h{h}_{model}"] = {
                "verdict": PASS if ok else FAIL,
                "wape_without": float(base["wape"]),
                "wape_with": float(cal["wape"]),
                "wape_gap": round(gap, 10),
                "half_gaps": [round(g, 10) for g in half_gaps],
                "wape_ex_usa_gap": round(gap_ex, 10),
                "wape_country_mean_gap": round(
                    float(cal["wape_country_mean"] - base["wape_country_mean"]), 10
                ),
                "with_vs_ma3_wape_gap": round(float(cal["wape"] - service["wape"]), 10),
                "with_vs_ma3_wape_ex_usa_gap": round(
                    float(cal["wape_ex_usa"] - service["wape_ex_usa"]), 10
                ),
            }
    return decisions


def write_new(path: Path, payload: dict) -> None:
    with path.open("x", encoding="utf-8") as file:
        json.dump(payload, file, ensure_ascii=False, indent=2)


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--data", type=Path, required=True)
    parser.add_argument("--calendar", type=Path, default=DEFAULT_CALENDAR)
    parser.add_argument("--reference", type=Path, default=REFERENCE_DIR)
    parser.add_argument("--out", type=Path, default=Path("outputs/calendar"))
    parser.add_argument("--first-month", default="2018-01")
    args = parser.parse_args(argv)
    if (args.out / "settings.json").exists():
        raise SystemExit(f"이 실험은 이미 실행됐습니다: {args.out / 'settings.json'}")

    first_month = pd.Period(args.first_month, freq="M")
    series = load_checked(args.data, DEFAULT_COLUMNS, first_month)
    holiday_rows = cf.generate_holidays()
    events = cf.generate_events()
    original = pd.read_csv(args.calendar)
    reconciliation = cf.reconcile(original, holiday_rows, events)  # 설명 안 되는 차이면 여기서 멈춤
    monthly = cf.monthly_calendar(holiday_rows, events)

    reference_settings = json.loads((args.reference / "settings.json").read_text(encoding="utf-8"))
    data_sha = file_sha256(args.data)
    if reference_settings["data_sha256"] != data_sha:
        raise SystemExit("[11]과 데이터 파일이 다릅니다. 재현 비교를 할 수 없습니다.")

    excluded = holiday_rows[holiday_rows["status"] == "excluded"]
    settings = {
        "step": "[17] calendar_features",
        "written_at": datetime.now(UTC).isoformat(),
        "data_file": args.data.name,
        "data_sha256": data_sha,
        "first_month": str(first_month),
        "calendar_original_file": args.calendar.name,
        "calendar_original_sha256": file_sha256(args.calendar),
        "holidays_version": cf.check_holidays_version(),
        "holiday_options": cf.HOLIDAY_OPTIONS,
        "iso2": cf.ISO2,
        "calendar_years": [min(cf.YEARS), max(cf.YEARS)],
        "allowed_holidays": {
            iso3: {hid: basis for hid, (basis, _) in entries.items()}
            for iso3, entries in cf.ALLOWED_HOLIDAYS.items()
        },
        "allowed_holiday_names": {
            iso3: {hid: list(names) for hid, (_, names) in entries.items()}
            for iso3, entries in cf.ALLOWED_HOLIDAYS.items()
        },
        "excluded_holiday_patterns": cf.EXCLUDED_HOLIDAYS,
        "excluded_holiday_counts_2018_2027": {
            f"{iso3} {name}": int(n)
            for (iso3, name), n in excluded.groupby(["iso3", "name"]).size().items()
        },
        "allowed_holiday_rows_2018_2027": int((holiday_rows["status"] == "allowed").sum()),
        "event_rules": {name: [list(c), text] for name, (c, _, text) in cf.EVENT_RULES.items()},
        "excluded_events": cf.EXCLUDED_EVENTS,
        "excluded_tiers": cf.EXCLUDED_TIERS,
        "reconciliation_2023_2027": reconciliation,
        "limitation": (
            "정기 규칙으로 재구성한 일정이며, 과거 각 시점에 공표된 정보만 썼다는 뜻은 아니다"
            "(holidays 0.86은 2025-12 배포본, 이슬람력 날짜는 추정값)."
        ),
        "features": {
            "cal_holidays_m": "맞힐 달의 허용 공휴일 고유 날짜 수",
            "cal_events_m": "맞힐 달과 기간이 겹치는 허용 행사 수(같은 행사 1번)",
            "cal_events_next": "맞힐 달 다음 달(m+1)의 허용 행사 수",
        },
        "features_without": list(NUMERIC_FEATURES) + ["month_of_year", "country"],
        "features_with": list(WITH_CALENDAR) + ["month_of_year", "country"],
        "models": list(MODELS),
        "lgbm_params": {**LGBM_PARAMS, "num_leaves": 15},
        "catboost_params": cand.CATBOOST_PARAMS,
        "reference_run": str(args.reference),
        "reproduction_rule": (
            "캘린더 없음 모델 · 기준선 예측이 [11]과 행 키 · 개수 완전 일치, 빈 값 · 0 이하 없음, "
            f"예측 금액 · log(예측 금액) · 실적 절대 오차 {TOLERANCE}(같은 데이터라 lag_1이 같아 "
            "log(예측) 차이 = 예측 로그 증가율 차이). 아니면 멈춤"
        ),
        "valid_months": [str(VALID_MONTHS[0]), str(VALID_MONTHS[-1])],
        "halves": [[str(m[0]), str(m[-1])] for m in HALVES],
        "margin": MARGIN,
        "rule": RULE,
        "reference_period": f"{TEST_MONTHS[0]}~{TEST_MONTHS[-1]}은 판정 저장 뒤 참고로만 계산",
        "service": "결과와 상관없이 moving_average_3",
        "versions": {
            name: importlib.metadata.version(name)
            for name in ("holidays", "catboost", "lightgbm", "scikit-learn", "pandas", "numpy")
        },
    }
    args.out.mkdir(parents=True, exist_ok=True)
    try:
        write_new(args.out / "settings.json", settings)
    except FileExistsError as error:
        raise SystemExit("이 실험은 이미 실행됐습니다.") from error

    holiday_rows.to_csv(args.out / "calendar_holidays_generated.csv", index=False)
    events.to_csv(args.out / "calendar_events_generated.csv", index=False)
    monthly.reset_index().astype({"month": str}).to_csv(
        args.out / "calendar_monthly.csv", index=False
    )

    print("[개발 구간 2025-06~2026-05: 캘린더 있음 vs 없음]")
    rounds_log: dict = {}
    predictions = predict(series, monthly, VALID_MONTHS, rounds_log)
    predictions.to_csv(args.out / "dev_predictions.csv", index=False)
    check_grid(predictions, VALID_MONTHS, "개발 구간 예측")

    reference = pd.read_csv(args.reference / "dev_predictions.csv")
    reproduction = check_reproduction(predictions, reference)
    print(f"[11] 재현 확인: {reproduction}")

    scores = score_table(predictions)
    halves = halves_table(predictions)
    decisions = decide(scores, halves)
    scores.to_csv(args.out / "dev_scores.csv")
    halves.to_csv(args.out / "dev_wape_by_half.csv")
    write_new(
        args.out / "decisions.json",
        {"rule": RULE, "reproduction": reproduction, "decisions": decisions,
         "rounds": rounds_log},
    )  # fmt: skip

    print("\n[개발 구간 점수]")
    print(scores[["wape", "wape_ex_usa", "wape_country_mean", "bias"]].to_string(
        float_format=lambda v: f"{v:.4f}"))  # fmt: skip
    print("\n[판정]")
    for key, d in decisions.items():
        print(
            f"  {key}: {d['verdict']} (WAPE {d['wape_without']:.4f} → {d['wape_with']:.4f}, "
            f"앞·뒤 {d['half_gaps']}, 미국 제외 {d['wape_ex_usa_gap']:+.4f}, "
            f"MA3 대비 {d['with_vs_ma3_wape_gap']:+.4f})"
        )

    print("\n[참고 2026-06~11, 판정 저장 뒤 계산, 선택에 쓰지 않음]")
    reference_predictions = predict(series, monthly, TEST_MONTHS, {})
    reference_predictions.to_csv(args.out / "reference_predictions.csv", index=False)
    check_grid(reference_predictions, TEST_MONTHS, "참고 구간 예측")
    reference_scores = score_table(reference_predictions)
    reference_scores.to_csv(args.out / "reference_scores.csv")
    print(reference_scores[["wape", "wape_ex_usa", "bias"]].to_string(
        float_format=lambda v: f"{v:.4f}"))  # fmt: skip
    print(f"\n결과 저장: {args.out.resolve()}")


if __name__ == "__main__":
    main()
