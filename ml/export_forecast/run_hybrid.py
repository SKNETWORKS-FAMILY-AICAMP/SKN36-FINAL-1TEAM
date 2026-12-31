"""7단계 실행: 미국 혼합 후보 H (미국 = seas_cma, 나머지 13개국 = MA3) vs MA3. WORKLOG [15].

실행 (ml 폴더에서):
    uv run python -m export_forecast.run_hybrid --data <2018~2026 합본 CSV>

- 후보는 H 하나다. [13]에서 이미 본 미국 성적(seas_cma가 MA3보다 낮음)에서 나온 후속 가설이므로
  개발 구간 결과는 낙관적이다. 통과해도 잠정 후보이고, 새 실적(track.py)으로만 결정한다.
- 미국 제외 13개국 예측은 구조상 MA3와 같다. 값이 정확히 같은지 검사한다.
- 규칙([10] 방식): 기간별로 개발 구간 합산 WAPE가 MA3보다 1%p 이상 낮고, 앞 6개월(2025-06~11)과
  뒤 6개월(2025-12~2026-05) 각각에서도 MA3보다 낮으면 잠정 후보.
- 2026-06~11은 결정을 저장한 뒤 참고로만 채점한다.
"""

import argparse
import json
from datetime import UTC, datetime
from pathlib import Path

import numpy as np
import pandas as pd

from export_forecast import horizon as hz
from export_forecast import run_seasonal as rs
from export_forecast import run_seasonal_v2 as v2
from export_forecast.data import COUNTRIES, DEFAULT_COLUMNS, load_checked
from export_forecast.metrics import bias, wape
from export_forecast.run import DATA_COLLECTED_ON, file_sha256
from export_forecast.run_final import TEST_MONTHS, VALID_MONTHS, scores_by

BASELINE = "moving_average_3"
HYBRID = "hybrid_usa_cma"
USA_METHOD = "seas_cma"
HALVES = (VALID_MONTHS[:6], VALID_MONTHS[6:])
MARGIN = 0.01
RULE = (
    "기간별로 개발 구간(2025-06~2026-05) 14개국 합산 WAPE가 MA3보다 1%p 이상 낮고, "
    "앞 6개월(2025-06~11)과 뒤 6개월(2025-12~2026-05) 각각에서도 MA3보다 낮으면 잠정 후보. "
    "아니면 후보 아님. 통과해도 서비스는 바꾸지 않고 새 실적으로 확인한다."
)


def with_hybrid(predictions: pd.DataFrame) -> pd.DataFrame:
    """MA3·seas_cma 예측에서 H를 만든다: 미국은 seas_cma, 나머지는 MA3."""
    usa = predictions[(predictions["model"] == USA_METHOD) & (predictions["country"] == "USA")]
    rest = predictions[(predictions["model"] == BASELINE) & (predictions["country"] != "USA")]
    hybrid = pd.concat([usa, rest], ignore_index=True).assign(model=HYBRID)
    return pd.concat([predictions, hybrid], ignore_index=True)


def same_outside_usa(predictions: pd.DataFrame) -> bool:
    keys = ["horizon", "month", "country"]
    rest = predictions[predictions["country"] != "USA"]
    h = rest[rest["model"] == HYBRID].set_index(keys)["pred"].sort_index()
    base = rest[rest["model"] == BASELINE].set_index(keys)["pred"].sort_index()
    return bool(h.index.equals(base.index) and np.array_equal(h.to_numpy(), base.to_numpy()))


def predict(series: pd.DataFrame, months) -> pd.DataFrame:
    methods = {BASELINE: "ma_3", USA_METHOD: "seas_cma"}
    return with_hybrid(rs.predict(series, months, methods, v2.extend))


def decide(predictions: pd.DataFrame) -> dict:
    scores = scores_by(predictions, ["horizon", "model"])["wape"]
    halves = {
        i: scores_by(predictions[predictions["month"].isin(m)], ["horizon", "model"])["wape"]
        for i, m in enumerate(HALVES)
    }
    out = {}
    for h in hz.HORIZONS:
        gap = float(scores[(h, HYBRID)] - scores[(h, BASELINE)])
        half_gaps = [float(halves[i][(h, HYBRID)] - halves[i][(h, BASELINE)]) for i in halves]
        passed = gap <= -MARGIN and all(g < 0 for g in half_gaps)
        out[h] = {"wape_gap_vs_ma3": gap, "half_gaps_vs_ma3": half_gaps,
                  "provisional_candidate": bool(passed)}  # fmt: skip
    return out


def usa_scores(predictions: pd.DataFrame) -> pd.DataFrame:
    usa = predictions[predictions["country"] == "USA"]
    return usa.groupby(["horizon", "model"])[["actual", "pred"]].apply(
        lambda g: pd.Series(
            {"wape": wape(g["actual"], g["pred"]), "bias": bias(g["actual"], g["pred"])}
        )
    )


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--data", type=Path, required=True)
    parser.add_argument("--out", type=Path, default=Path("outputs/hybrid"))
    parser.add_argument("--first-month", default="2018-01")
    args = parser.parse_args(argv)
    args.out.mkdir(parents=True, exist_ok=True)
    first_month = pd.Period(args.first_month, freq="M")
    series = load_checked(args.data, DEFAULT_COLUMNS, first_month)

    settings = {
        "step": "usa_hybrid",
        "written_at": datetime.now(UTC).isoformat(),
        "data_file": args.data.name,
        "data_sha256": file_sha256(args.data),
        "data_collected_on": DATA_COLLECTED_ON,
        "first_month": str(first_month),
        "candidate": f"{HYBRID}: 미국 = {USA_METHOD}(WORKLOG [13] A), 나머지 13개국 = MA3",
        "origin": "[13]에서 이미 본 미국 성적에서 나온 후속 가설. 개발 구간 결과는 낙관적이다.",
        "valid_months": [str(VALID_MONTHS[0]), str(VALID_MONTHS[-1])],
        "halves": [[str(m[0]), str(m[-1])] for m in HALVES],
        "margin": MARGIN,
        "rule": RULE,
        "checks": "미국 제외 13개국 예측이 MA3와 정확히 같은지 검사. 미국 WAPE·bias 따로 보고",
        "reference_use": "2026-06~11은 결정 저장 뒤 참고로만",
        "service": "서비스는 MA3 그대로. "
        "통과하면 track.py 동결 목록 새 버전에 추가하고 새 실적으로 결정",
    }
    try:
        with (args.out / "settings.json").open("x", encoding="utf-8") as file:
            json.dump(settings, file, ensure_ascii=False, indent=2)
    except FileExistsError as error:
        raise SystemExit(f"이미 실행했습니다: {args.out / 'settings.json'}") from error

    dev = predict(series, VALID_MONTHS)
    problems = rs.invalid(dev, len(COUNTRIES) * len(VALID_MONTHS))
    if problems:
        raise SystemExit(f"예측에 문제가 있습니다: {problems}")
    if not same_outside_usa(dev):
        raise SystemExit("미국 제외 13개국 예측이 MA3와 다릅니다.")
    dev.to_csv(args.out / "dev_predictions.csv", index=False)
    decisions = decide(dev)
    (args.out / "decisions.json").write_text(
        json.dumps({f"h{h}": d for h, d in decisions.items()}, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    dev_scores = rs.score_table(dev)
    dev_usa = usa_scores(dev)
    dev_scores.to_csv(args.out / "dev_scores.csv")
    dev_usa.to_csv(args.out / "dev_usa_scores.csv")

    ref = predict(series, TEST_MONTHS)
    ref.to_csv(args.out / "reference_predictions.csv", index=False)
    ref_scores = rs.score_table(ref)
    ref_usa = usa_scores(ref)
    ref_scores.to_csv(args.out / "reference_scores.csv")
    ref_usa.to_csv(args.out / "reference_usa_scores.csv")

    fmt = {"float_format": lambda v: f"{v:.4f}"}
    print("[개발 구간 (선택용)]")
    print(dev_scores.to_string(**fmt))
    print("\n[미국만 — 개발 구간 | 참고 2026-06~11]")
    print(pd.concat({"dev": dev_usa, "reference": ref_usa}, axis=1).to_string(**fmt))
    print("\n[판정]")
    for h, d in decisions.items():
        state = "잠정 후보" if d["provisional_candidate"] else "후보 아님"
        halves = ", ".join(f"{g:+.4f}" for g in d["half_gaps_vs_ma3"])
        print(f"  {h}개월: {state} (합산 {d['wape_gap_vs_ma3']:+.4f}, 앞·뒤 6개월 {halves})")
    print("\n[참고 2026-06~11 (선택에 쓰지 않음)]")
    print(ref_scores.to_string(**fmt))
    print(f"\n결과 저장: {args.out.resolve()}")


if __name__ == "__main__":
    main()
