"""과거 관세청 연도별 파일(2018~2022)을 기존 14개국 파일(2023~2026)에 붙여 합본을 만든다.

실행 (ml 폴더에서):
    uv run python -m export_forecast.merge_history \\
        --base data/fitch_ml_data/원본데이터/관세청/customs_3304991000_2023-2026_14countries.csv \\
        --yearly-dir data/fitch_ml_data/원본데이터/관세청 --years 2018 2019 2020 2021 2022 \\
        --out data/fitch_ml_data/가공데이터/관세청/customs_3304991000_2018-2026_14countries.csv

- 원본 파일은 고치지 않는다. 합본은 가공데이터 폴더에 새로 쓴다.
- 국가 이름 → iso3는 기존 14개국 파일의 짝을 그대로 쓴다. 이름이 하나라도 없으면 멈춘다.
- 연도별 파일은 이미 천 달러·톤 단위다(수집 스크립트가 API 원값을 반올림 변환).
"""

import argparse
from pathlib import Path

import pandas as pd

YEARLY_TO_BASE = {
    "수출 중량": "수출중량_톤",
    "수출 금액": "수출금액_천달러",
    "수입 중량": "수입중량_톤",
    "수입 금액": "수입금액_천달러",
    "무역수지": "무역수지_천달러",
}


def merge(base_path: Path, yearly_dir: Path, years: list[int]) -> pd.DataFrame:
    base = pd.read_csv(base_path, encoding="utf-8-sig", dtype={"HS코드": str})
    name_to_iso = dict(zip(base["국가"], base["iso3"], strict=True))
    if len(name_to_iso) != base["iso3"].nunique():
        raise ValueError("기존 파일의 국가 이름과 iso3 짝이 하나로 정해지지 않습니다.")

    frames = []
    for year in years:
        yearly = pd.read_csv(
            yearly_dir / f"customs_3304991000_{year}.csv",
            encoding="utf-8-sig",
            dtype={"HS코드": str},
        )
        yearly = yearly[yearly["기간"] != "총계"]
        picked = yearly[yearly["국가"].isin(name_to_iso)].rename(columns=YEARLY_TO_BASE)
        missing = set(name_to_iso) - set(picked["국가"])
        if missing:
            raise ValueError(f"{year}년 파일에 없는 나라: {sorted(missing)}")
        picked.insert(1, "iso3", picked["국가"].map(name_to_iso))
        frames.append(picked[base.columns])

    merged = pd.concat([*frames, base], ignore_index=True)
    if merged.duplicated(["기간", "iso3"]).any():
        raise ValueError("합친 뒤 (기간, iso3) 중복이 있습니다.")
    return merged.sort_values(["기간", "iso3"]).reset_index(drop=True)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--base", type=Path, required=True)
    parser.add_argument("--yearly-dir", type=Path, required=True)
    parser.add_argument("--years", type=int, nargs="+", required=True)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    merged = merge(args.base, args.yearly_dir, args.years)
    args.out.parent.mkdir(parents=True, exist_ok=True)
    merged.to_csv(args.out, index=False, encoding="utf-8-sig")
    print(f"{len(merged)}행 ({merged['기간'].min()}~{merged['기간'].max()}) → {args.out}")


if __name__ == "__main__":
    main()
