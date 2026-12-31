"""6단계 실행: 추세를 뺀 계절 지수 후보 3개(A·B·C) vs 3개월 평균(MA3). WORKLOG [13].

실행 (ml 폴더에서):
    uv run python -m export_forecast.run_seasonal_v2 --data <2018~2026 합본 CSV>

- A seas_cma: 중심 2x12 이동평균 대비 계절 지수로 계절 보정 3개월 평균
- B seas_half: (MA3 + A) / 2
- C seas_shape: MA3 × 지수[o+h] ÷ 평균(지수[o+1..o+3])
- 기존 seas_ma3([12])는 비교표에 참고로만 둔다(고르는 후보가 아니다).

순서와 보호 장치는 [12](run_seasonal)와 같다: 설정 먼저(open('x')) → 개발 구간 선택 →
구간 → 기준월 예측·제안 파일 → 2026-06~11 참고 채점. 선택 결과는 "잠정 선택"이고,
기존 MA3 전달 파일과 서비스는 바꾸지 않는다.
"""

import argparse
import json
from datetime import UTC, datetime
from pathlib import Path

import pandas as pd

from export_forecast import horizon as hz
from export_forecast import run_seasonal as rs
from export_forecast.data import COUNTRIES, DEFAULT_COLUMNS, load_checked
from export_forecast.run import DATA_COLLECTED_ON, file_sha256
from export_forecast.run_final import TEST_MONTHS, VALID_MONTHS, scores_by
from export_forecast.seasonal import add_cma_baselines, add_seasonal_baselines

REFERENCE = rs.REFERENCE
CHALLENGERS = ["seas_shape", "seas_half", "seas_cma"]  # 사전에 정한 동률 우선순위 C > B > A
CHOICES = {REFERENCE: "ma_3", "seas_cma": "seas_cma", "seas_half": "seas_half",
           "seas_shape": "seas_shape"}  # fmt: skip
METHODS = {**CHOICES, "seas_ma3": "seas_ma3"}  # seas_ma3는 참고
RULE = (
    "기간별로, 개발 구간(2025-06~2026-05) 14개국 WAPE와 미국 제외 13개국 WAPE가 모두 MA3보다 "
    "1%p 넘게 나쁘지 않은 후보(seas_cma·seas_half·seas_shape)를 통과로 본다(차이 <= 0.01). "
    "여럿이면 14개국 WAPE가 낮은 쪽, 같으면 사전에 정한 순서 seas_shape > seas_half > seas_cma. "
    "하나도 없으면 MA3. 168쌍 중 빈 값·무한대·0 이하 예측이 있는 후보는 통과하지 못한다. "
    "seas_ma3는 참고로만 채점한다."
)


def extend(series: pd.DataFrame, table: pd.DataFrame) -> pd.DataFrame:
    return add_cma_baselines(series, add_seasonal_baselines(series, table))


def index_records(series: pd.DataFrame, origins) -> pd.DataFrame:
    """기준월별 계절 지수의 달별 최소 표본 수와 마지막 중심월 (h=1 표 기준, 지수는 h와 무관)."""
    table = extend(series, hz.build_horizon_table(series, 1))
    part = table[table["origin_month"].isin(origins)]
    return part[["country", "origin_month", "cma_min_count", "cma_last_center"]].astype(str)


def january_ratio(series: pd.DataFrame, forecasts: pd.DataFrame) -> dict:
    """설명용: 14개국 합계 '이듬해 1월 ÷ 그해 9~11월 평균'. 고르는 데 쓰지 않는다."""
    total = series.groupby("month")["value"].sum()
    last = series["month"].max()

    def autumn(year: int) -> float:
        return float(total[[pd.Period(f"{year}-{m:02d}", freq="M") for m in (9, 10, 11)]].mean())

    past = {}
    for year in range(series["month"].min().year, last.year):
        january = pd.Period(f"{year + 1}-01", freq="M")
        if january in total.index:
            past[f"{year}가을→{year + 1}-01"] = round(float(total[january]) / autumn(year), 3)
    january = pd.Period(f"{last.year + 1}-01", freq="M")
    future = forecasts[forecasts["month"] == january].groupby("model")["pred"].sum()
    return {
        "기준": "이듬해 1월 합계 ÷ 그해 9~11월 평균 합계 (가을 연도로 표시)",
        "과거_실적": past,
        f"예측_{january}": {m: round(float(v) / autumn(last.year), 3) for m, v in future.items()},
    }


def mean_check(forecasts: pd.DataFrame) -> dict:
    """고른 방식의 1~3개월 예측 평균이 MA3와 같은지(같은 기준월에서 세 기간 모두 C일 때만 같다)."""
    chosen = forecasts[forecasts["chosen"]].groupby("country")["pred"].mean()
    ma3 = forecasts[forecasts["model"] == REFERENCE].groupby("country")["pred"].mean()
    gap = chosen / ma3 - 1
    return {
        "chosen_by_horizon": forecasts[forecasts["chosen"]]
        .groupby("horizon")["model"].first().to_dict(),
        "max_abs_relative_gap": float(gap.abs().max()),
        "total_relative_gap": float(chosen.sum() / ma3.sum() - 1),
    }  # fmt: skip


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--data", type=Path, required=True)
    parser.add_argument("--out", type=Path, default=Path("outputs/seasonal_v2"))
    parser.add_argument("--first-month", default="2018-01")
    args = parser.parse_args(argv)
    args.out.mkdir(parents=True, exist_ok=True)
    first_month = pd.Period(args.first_month, freq="M")
    series = load_checked(args.data, DEFAULT_COLUMNS, first_month)
    created_at = datetime.now(UTC).isoformat()

    settings = {
        "step": "seasonal_cma_candidates",
        "written_at": created_at,
        "data_file": args.data.name,
        "data_sha256": file_sha256(args.data),
        "data_collected_on": DATA_COLLECTED_ON,
        "first_month": str(first_month),
        "choices": CHOICES,
        "reference_only": {"seas_ma3": "[12]의 그해 평균 지수 방식, 참고 비교"},
        "cma_index": "그 달 ÷ 중심 2x12 이동평균(양 끝 1/24, 가운데 11개월 1/12), 중심월 <= o-6, "
        "2018-01부터 전체 사용, 달별 평균 후 평균 1. 자료로 추정한 값이다.",
        "seas_cma": "최근 3개월 ÷ 각 달 지수의 평균 × 맞힐 달 지수",
        "seas_half": "(MA3 + seas_cma) / 2",
        "seas_shape": "MA3 × 지수[o+h] ÷ 평균(지수[o+1..o+3]). "
        "세 기간 모두 C일 때만 3개월 평균 = MA3",
        "valid_months": [str(VALID_MONTHS[0]), str(VALID_MONTHS[-1])],
        "margin": rs.MARGIN,
        "rule": RULE,
        "tie_rule": "사전에 정한 동률 우선순위 seas_shape > seas_half > seas_cma",
        "rule_meaning": "관측 WAPE가 최대 1%p 나빠지는 것을 허용하는 선택 규칙. "
        "통계 검정이 아니다. "
        "개발 구간을 여러 번 썼고 후보 3개를 함께 보므로 결과는 '잠정 선택'이다.",
        "interval": "고른 방식의 개발 구간 상대오차 10·90% 분위수, 기간별 14개국 합침. "
        "경험적 참고 범위, 미래 포함률 미검증. 나라별 범위의 합은 합계 구간이 아니다.",
        "reference_months": [str(TEST_MONTHS[0]), str(TEST_MONTHS[-1])],
        "reference_use": "고르는 데 쓰지 않는다. 결정·예측 파일을 저장한 뒤 참고로만 채점한다.",
        "january_ratio": "설명용. 예측을 이 비율에 맞추거나 탈락 기준으로 쓰지 않는다.",
        "service": "제안 파일만 만든다. 기존 MA3 전달 파일과 서비스 교체는 사용자에게 설명한 뒤 "
        "결정하고, 새 실적으로 독립 확인한다.",
    }
    try:
        with (args.out / "settings.json").open("x", encoding="utf-8") as file:
            json.dump(settings, file, ensure_ascii=False, indent=2)
    except FileExistsError as error:
        raise SystemExit(f"이미 실행했습니다: {args.out / 'settings.json'}") from error

    # 2) 개발 구간 비교·선택
    dev = rs.predict(series, VALID_MONTHS, METHODS, extend)
    dev.to_csv(args.out / "dev_predictions.csv", index=False)
    problems = rs.invalid(dev, len(COUNTRIES) * len(VALID_MONTHS))
    if any(name == REFERENCE for _, name in problems):
        raise SystemExit(f"MA3 예측에 문제가 있습니다: {problems}")
    dev_scores = rs.score_table(dev)
    by_country = scores_by(dev, ["horizon", "model", "country"])["wape"].unstack("model")
    decisions = rs.choose(dev_scores, problems, CHALLENGERS)

    # 3) 구간
    bands = rs.intervals(dev, decisions)
    dev_coverage = rs.coverage(dev, bands)
    widths = {h: float(b["q90"] - b["q10"]) for h, b in bands.items()}

    # 4) 기준월 예측 (선택 후보 4개 + 참고 seas_ma3)
    forecasts = rs.future(series, decisions, bands, METHODS, extend)
    checks = {
        "three_month_mean_vs_ma3": mean_check(forecasts),
        "january_ratio": january_ratio(series, forecasts),
    }
    (args.out / "decisions.json").write_text(
        json.dumps(
            {f"h{h}": d | {"interval": bands[h], "relative_width": widths[h]}
             for h, d in decisions.items()}
            | {"widening_h1_to_h3": bool(widths[1] < widths[2] < widths[3])} | checks,
            ensure_ascii=False, indent=2,
        ),
        encoding="utf-8",
    )  # fmt: skip
    dev_scores.to_csv(args.out / "dev_scores.csv")
    by_country.to_csv(args.out / "dev_wape_by_country.csv")
    dev_coverage.to_csv(args.out / "dev_interval_coverage.csv", index=False)
    dev_origins = pd.period_range(VALID_MONTHS[0] - 3, VALID_MONTHS[-1] - 1, freq="M")
    index_records(series, [*dev_origins, series["month"].max()]).to_csv(
        args.out / "index_records.csv", index=False
    )
    forecasts.assign(month=forecasts["month"].astype(str)).to_csv(
        args.out / "future_all_methods.csv", index=False
    )
    rs.tl07(series, forecasts, created_at).to_csv(
        args.out / "forecast_tl07_extended.csv", index=False, encoding="utf-8-sig"
    )
    rs.plot(series, forecasts, args.out / "forecast_4countries.png")

    # 5) 참고: 이미 본 2026-06~11
    ref = rs.predict(series, TEST_MONTHS, METHODS, extend)
    ref.to_csv(args.out / "reference_predictions.csv", index=False)
    ref_scores = rs.score_table(ref)
    ref_scores.to_csv(args.out / "reference_scores.csv")
    comparison = pd.concat(
        {"dev": dev_scores, "reference_2026_06_11": ref_scores[["wape", "wape_ex_usa", "mae"]]},
        axis=1,
    )
    comparison.to_csv(args.out / "comparison.csv")

    fmt = {"float_format": lambda v: f"{v:.4f}"}
    print("[비교표: 개발 구간(선택용) | 2026-06~11(참고), seas_ma3는 참고]")
    print(comparison.to_string(**fmt))
    print("\n[판정 (잠정 선택)]")
    for h, d in decisions.items():
        gaps = ", ".join(
            f"{n} {c['wape_gap_vs_ma3']:+.4f}/{c['wape_ex_usa_gap_vs_ma3']:+.4f}"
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
    print("\n[기준월 예측 합계 (천 달러)]")
    total = forecasts.assign(month=forecasts["month"].astype(str))
    print(total.pivot_table(index="model", columns="month", values="pred", aggfunc="sum").round(0))
    print("\n[점검]")
    print(json.dumps(checks, ensure_ascii=False, indent=2))
    print("\n[개발 구간 국가별 WAPE]")
    print(by_country.to_string(**fmt))
    print(f"\n결과 저장: {args.out.resolve()}")


if __name__ == "__main__":
    main()
