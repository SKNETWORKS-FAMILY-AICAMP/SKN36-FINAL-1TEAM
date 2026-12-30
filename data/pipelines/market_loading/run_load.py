"""CLI: python -m data.pipelines.market_loading.run_load --data-root <전처리 결과 폴더>.

DB 주소는 DATABASE_URL 환경변수로 받는다. 마이그레이션이 먼저 적용돼 있어야 한다.
"""

import argparse
import os
import sys
import uuid
from pathlib import Path

import psycopg

from data.pipelines.ingredient_loading.db import run_dataset

from .datasets import DATASETS, Context


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--data-root", type=Path, required=True, help="inventory.json 이 있는 전처리 결과 폴더"
    )
    parser.add_argument("--only", nargs="+", choices=DATASETS, help="고른 데이터만 적재")
    args = parser.parse_args(argv)

    url = os.environ.get("DATABASE_URL")
    if not url:
        sys.exit("DATABASE_URL 이 필요합니다")
    if not (args.data_root / "inventory.json").is_file():
        sys.exit("--data-root 에 inventory.json 이 없습니다. 전처리 결과 폴더인지 확인하세요")

    context = Context(args.data_root.resolve())
    batch_id = uuid.uuid4()
    with psycopg.connect(url, autocommit=True) as conn:
        for code, (load, inputs) in DATASETS.items():
            if args.only and code not in args.only:
                continue
            result = run_dataset(
                conn,
                code,
                context.version(*inputs),
                lambda cur, run_id, load=load: load(context, cur, run_id),
                batch_id=batch_id,
            )
            if result is None:
                print(f"{code}: 같은 버전이 이미 적재돼 건너뜀", flush=True)
            else:
                print(f"{code}: 읽음 {result[0]:,} / 넣거나 고침 {result[1]:,}", flush=True)


if __name__ == "__main__":
    main()
