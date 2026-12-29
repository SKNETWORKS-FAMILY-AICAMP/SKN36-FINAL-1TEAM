"""CLI entry point: python -m data.pipelines.ingredient_preprocessing.run_pipeline."""

import argparse
import importlib
import os
import sys
import time
from pathlib import Path

# 순서가 있다: 성분 표를 먼저 만들고, 논문 전달표는 논문 선별 뒤에 만든다
PROCESSORS = [
    "ingredients",
    "paper_filter",
    "paper_tables",
    "combo_evidence",
    "regulations",
    "mx_candidates",
    "trends_products",
    "ad_rules",
]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--data-root", type=Path, help="원본과 결과가 있는 저장소 밖 폴더")
    parser.add_argument("--only", nargs="+", choices=PROCESSORS, help="고른 처리기만 실행")
    parser.add_argument("--check", action="store_true", help="건수만 확인하고 저장하지 않음")
    args = parser.parse_args()
    if args.data_root:
        os.environ["FITCH_INGREDIENT_ROOT"] = str(args.data_root)
    selected = [name for name in PROCESSORS if name in (args.only or PROCESSORS)]
    sys.argv = [sys.argv[0], *(["--check"] if args.check else [])]  # 처리기가 읽는 옵션
    for number, name in enumerate(selected, 1):
        print(f"\n[{number}/{len(selected)}] {name}", flush=True)
        started = time.time()
        importlib.import_module(f".processors.{name}", __package__).main()
        print(f"  완료 ({time.time() - started:.0f}초)", flush=True)
    print("\n전처리 끝. 결과는 데이터 폴더의 전처리/전달/ 에 있습니다.")


if __name__ == "__main__":
    main()
