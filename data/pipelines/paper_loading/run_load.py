"""CLI: python -m data.pipelines.paper_loading.run_load --data-root <전달받은 폴더>.

DB 주소는 DATABASE_URL 환경변수로 받는다. 마이그레이션(논문은 refdata.0006, 정리 카드는
refdata.0008 까지)이 먼저 적용돼 있어야 한다.
"""

import argparse
import os
import sys
import uuid
from pathlib import Path

import psycopg

from data.pipelines.ingredient_loading.db import run_dataset

from .datasets import DATASETS, DEFAULT, Context


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--data-root", type=Path, required=True, help="논문 전달 파일이 있는 폴더")
    parser.add_argument("--only", nargs="+", choices=DATASETS, help="고른 데이터만 적재")
    parser.add_argument("--force", action="store_true", help="같은 파일이어도 다시 적재")
    args = parser.parse_args(argv)
    chosen = args.only or DEFAULT

    url = os.environ.get("DATABASE_URL")
    if not url:
        sys.exit("DATABASE_URL 이 필요합니다")
    context = Context(args.data_root.resolve())
    missing = [
        name for code in chosen for name in DATASETS[code][1] if not (context.root / name).is_file()
    ]
    if missing:
        sys.exit(f"--data-root 에 파일이 없습니다: {', '.join(missing)}")

    batch_id = uuid.uuid4()
    with psycopg.connect(url, autocommit=True) as conn:
        for code, (load, inputs) in DATASETS.items():
            if code not in chosen:
                continue
            result = run_dataset(
                conn,
                code,
                None if args.force else context.version(*inputs),
                lambda cur, run_id, load=load: load(context, cur, run_id),
                batch_id=batch_id,
            )
            if result is None:
                print(f"{code}: 같은 버전이 이미 적재돼 건너뜀", flush=True)
            else:
                print(f"{code}: 읽음 {result[0]:,} / 넣거나 고침 {result[1]:,}", flush=True)


if __name__ == "__main__":
    main()
