"""build_ingredient_additions.py가 만든 추가분을 정리 파일에 붙인다.

12번 다음, 27번과 13번 앞에 돌린다. 효능은 여기서 넣지 않고
13이 새 근거까지 함께 세어 등급을 매긴다. 11·12를 다시 돌리면 붙인 내용이 빠지므로 다시 돌린다.
여러 번 돌려도 결과가 같다. 추천 제외, 후보 묶음, 연결 수정은 사용자 결정 전이라 붙이지 않는다.
"""

import argparse
import os
from collections.abc import Callable

from _common import paths, rd, require, table_cols, write
from _ingredient_additions import Row, evidence_key
from _paper_library import allow_long_fields


def read_arguments() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="성분 추가분을 정리 파일에 붙이기")
    parser.add_argument("--data-dir", help="원본데이터가 들어 있는 폴더(또는 FITCH_DATA_DIR)")
    parser.add_argument("--out-dir", help="고칠 정리 폴더(또는 FITCH_OUT_DIR)")
    parser.add_argument("--result-dir", required=True, help="추가분이 있는 폴더")
    return parser.parse_args()


def append_new(rows: list[Row], added: list[Row], key: Callable[[Row], object]) -> list[Row]:
    have = {key(r) for r in rows}
    return rows + [r for r in added if key(r) not in have]


def main() -> None:
    args = read_arguments()
    allow_long_fields()
    out = paths()["OUT"]

    def table(name: str) -> list[Row]:
        return rd(os.path.join(out, f"{name}.csv"))

    def addition(name: str) -> list[Row]:
        return rd(os.path.join(args.result_dir, name))

    before = {n: table(n) for n in ("papers", "evidence", "ingredient_aliases")}
    after = {
        # 근거가 없는 논문을 가리키지 않게 논문을 먼저 쓴다
        "papers": append_new(
            before["papers"], addition("papers_추가분.csv"), lambda r: r["paper_id"]
        ),
        "evidence": append_new(before["evidence"], addition("evidence_추가분.csv"), evidence_key),
        "ingredient_aliases": append_new(
            before["ingredient_aliases"],
            addition("별칭_추가분.csv"),
            lambda r: (r["ingredient_id"], r["alias_key"]),
        ),
    }
    missing = {r["paper_id"] for r in after["evidence"]} - {r["paper_id"] for r in after["papers"]}
    require(not missing, ("논문 목록에 없는 근거", missing))

    for name, rows in after.items():
        write(os.path.join(out, f"{name}.csv"), rows, table_cols(name))
        print(f"{name} {len(before[name])} → {len(rows)}행")


if __name__ == "__main__":
    main()
