"""CLI entry point: python -m data.pipelines.ingredient_preprocessing.run_pipeline."""

import argparse
import importlib
import os
import time
from pathlib import Path

# 순서가 있다: 성분 표를 먼저 만들고, 논문 전달표는 논문 선별 뒤에 만든다
PROCESSORS = [
    "ingredients",
    "sources",
    "paper_filter",
    "combo_evidence",
    "paper_tables",
    "paper_originals",
    "combo_originals",
    "paper_efficacy",
    "regulation_documents",
    "regulation_jp",
    "jp_match_candidates",
    "jp_name_review",
    "regulations",
    "mx_candidates",
    "mx_source_review",
    "trends_products",
    "ad_rules",
    "ad_review",
    "ad_source_current",
    "erd_review",
    "identity_sources",
]
# 서비스 논문은 논문 담당의 전달 파일을 쓴다. 아래는 --only 로 고를 때만 돌린다
PAPER_PROCESSORS = {
    "paper_filter",
    "combo_evidence",
    "paper_tables",
    "paper_originals",
    "combo_originals",
    "paper_efficacy",
}


def select(only=None):
    """실행할 처리기를 PROCESSORS 의 순서로 돌려준다."""
    wanted = only or [name for name in PROCESSORS if name not in PAPER_PROCESSORS]
    return [name for name in PROCESSORS if name in wanted]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--data-root", type=Path, help="원본과 결과가 있는 저장소 밖 폴더")
    parser.add_argument("--only", nargs="+", choices=PROCESSORS, help="고른 처리기만 실행")
    parser.add_argument("--check", action="store_true", help="건수만 확인하고 저장하지 않음")
    parser.add_argument("--ocr", action="store_true", help="규제 스캔 PDF를 로컬 OCR로 처리")
    args = parser.parse_args()
    if args.data_root:
        os.environ["FITCH_INGREDIENT_ROOT"] = str(args.data_root)
    selected = select(args.only)
    for number, name in enumerate(selected, 1):
        print(f"\n[{number}/{len(selected)}] {name}", flush=True)
        started = time.time()
        options = {"check": args.check}
        if name in {"regulation_documents", "ad_review"}:
            options["ocr"] = args.ocr
        importlib.import_module(f".processors.{name}", __package__).main(**options)
        print(f"  완료 ({time.time() - started:.0f}초)", flush=True)
    print(
        "\n검사 완료. 저장하지 않았습니다."
        if args.check
        else "\n전처리 끝. 결과는 전처리/에 있습니다. 기존 날짜별 배치도 지원합니다."
    )


if __name__ == "__main__":
    main()
