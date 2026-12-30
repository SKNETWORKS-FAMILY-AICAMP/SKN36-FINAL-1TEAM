"""CLI: python -m data.pipelines.ingredient_loading.run_load --data-root <폴더>.

DB 주소는 DATABASE_URL 환경변수로 받는다. 국가·제품 유형·규제 관할(공통 표)이
먼저 들어 있어야 한다.
"""

import argparse
import os
import sys
import uuid
from pathlib import Path

import psycopg

from .datasets import DATASETS, Context
from .db import run_dataset


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--data-root", type=Path, help="원본과 전처리 결과가 있는 저장소 밖 폴더")
    parser.add_argument("--only", nargs="+", choices=DATASETS, help="고른 데이터만 적재")
    args = parser.parse_args(argv)

    root = args.data_root or os.environ.get("FITCH_INGREDIENT_ROOT")
    url = os.environ.get("DATABASE_URL")
    if not root or not url:
        sys.exit("--data-root(또는 FITCH_INGREDIENT_ROOT)와 DATABASE_URL 이 필요합니다")

    context = Context(Path(root).resolve())
    batch_id = uuid.uuid4()
    with psycopg.connect(url, autocommit=True) as conn:
        for code, (load, inputs) in DATASETS.items():
            if args.only and code not in args.only:
                continue
            context.forget_files()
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
