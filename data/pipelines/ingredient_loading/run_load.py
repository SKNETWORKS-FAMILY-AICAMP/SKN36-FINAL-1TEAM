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

from .checks import run_checks
from .datasets import DATASETS, Context
from .db import run_dataset


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--data-root", type=Path, help="원본과 전처리 결과가 있는 저장소 밖 폴더")
    parser.add_argument("--only", nargs="+", choices=DATASETS, help="고른 데이터만 적재")
    parser.add_argument("--check", action="store_true", help="적재하지 않고 검사만 한다")
    parser.add_argument(
        "--accept-decrease", action="store_true", help="건수 감소를 확인했으니 적재한다"
    )
    args = parser.parse_args(argv)

    root = args.data_root or os.environ.get("FITCH_INGREDIENT_ROOT")
    url = os.environ.get("DATABASE_URL")
    if not root or not url:
        sys.exit("--data-root(또는 FITCH_INGREDIENT_ROOT)와 DATABASE_URL 이 필요합니다")

    context = Context(Path(root).resolve())
    batch_id = uuid.uuid4()
    selected = {c: v for c, v in DATASETS.items() if not args.only or c in args.only}
    with psycopg.connect(url, autocommit=True) as conn:
        # 하나라도 걸리면 아무것도 넣지 않는다
        with conn.cursor() as cur:
            inputs_by_code = {code: inputs for code, (_, inputs) in selected.items()}
            blocking, decreases = run_checks(context, cur, inputs_by_code)
        for problem in blocking + decreases:
            print(f"[검사] {problem}", flush=True)
        if blocking or (decreases and not args.accept_decrease):
            print("적재하지 않았습니다. 파일을 확인하세요.", flush=True)
            sys.exit(2)
        if args.check:
            print("검사를 통과했습니다.", flush=True)
            return
        for code, (load, inputs) in selected.items():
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
