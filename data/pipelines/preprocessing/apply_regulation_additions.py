"""공식 원문에서 새로 찾은 규제와 출처를 정리 파일에 붙인다.

05_regulations.py 다음에 돌린다. 01·02·05를 다시 돌리면 붙인 내용이 빠지므로 그때마다 다시 돌린다.
여러 번 돌려도 결과가 같다. 추가분이 여러 폴더면 --addition을 여러 번 적고, 적은 순서대로 붙인다.
"""

import argparse
import os
import re
from collections import Counter

from _common import paths, rd, require, write

Row = dict[str, str]
KIND_NAMES = {
    "prohibited": "금지",
    "restricted": "제한",
    "colorant": "색소",
    "preservative": "보존제",
    "uv_filter": "자외선",
}
# 추가분을 붙이면 사실과 달라지는 국가표 문구
OUTDATED = {
    "US": (", Part 82 레이크 색소는 없음", ", Part 82 레이크 색소 묶음 포함"),
    "KR": (
        "식약처 국가별 제한 보충(색소 고시 목록 구간). 색소 고시 원문 미수집",
        "식약처 국가별 제한 보충 + 색소 고시 별표 1 대조",
    ),
}


def read_arguments() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="규제 추가분을 정리 파일에 붙이기")
    parser.add_argument("--data-dir", help="원본데이터가 들어 있는 폴더(또는 FITCH_DATA_DIR)")
    parser.add_argument("--out-dir", help="고칠 정리 폴더(또는 FITCH_OUT_DIR)")
    parser.add_argument(
        "--addition",
        action="append",
        nargs=2,
        required=True,
        metavar=("출처_CSV", "규제_CSV"),
        help="함께 붙일 출처 파일과 규제 파일",
    )
    return parser.parse_args()


def append_new(rows: list[Row], added: list[Row], key: str) -> list[Row]:
    """번호가 없는 행만 붙인다. 같은 번호인데 내용이 다르면 멈춘다."""
    have = {r[key]: r for r in rows}
    new = []
    for row in added:
        require(row.keys() == rows[0].keys(), ("열이 다름", key, row.keys() ^ rows[0].keys()))
        old = have.get(row[key])
        require(old is None or old == row, ("같은 번호의 내용이 다름", key, row[key]))
        if old is None:
            have[row[key]] = row
            new.append(row)
    return rows + new


def updated_status(text: str, jurisdiction: str, added: list[Row]) -> str:
    """국가표의 '규제 N행(원문 N·… | 금지 N·…)' 숫자에 새로 붙인 행을 더한다"""
    kinds = Counter(KIND_NAMES[r["list_type"]] for r in added)
    head, mark, rest = text.partition(") · ")
    require(bool(mark), ("국가표 문구 형식이 다름", jurisdiction))
    for name, count in {"규제": len(added), "원문": len(added), **kinds}.items():
        pattern = rf"(?<={name} )[\d,]+"
        require(re.search(pattern, head) is not None, ("국가표에 건수가 없음", jurisdiction, name))
        head = re.sub(pattern, lambda m, n=count: f"{int(m[0].replace(',', '')) + n:,}", head)
    if jurisdiction in OUTDATED:
        rest = rest.replace(*OUTDATED[jurisdiction])
    return head + mark + rest


def main() -> None:
    args = read_arguments()
    out = paths()["OUT"]
    names = ("sources", "regulations", "ingredients", "countries")
    files = {n: os.path.join(out, f"{n}.csv") for n in names}
    sources, regulations = rd(files["sources"]), rd(files["regulations"])
    before = len(sources), len(regulations)
    for source_file, regulation_file in args.addition:
        sources = append_new(sources, rd(source_file), "source_id")
        regulations = append_new(regulations, rd(regulation_file), "reg_id")
    sources.sort(key=lambda r: int(r["source_id"]))

    source_ids = {r["source_id"] for r in sources}
    ingredient_ids = {r["ingredient_id"] for r in rd(files["ingredients"])} | {""}
    lost = [
        r["reg_id"]
        for r in regulations
        if r["source_id"] not in source_ids or r["ingredient_id"] not in ingredient_ids
    ]
    require(not lost, ("출처나 성분 번호가 없는 규제", lost[:5]))

    countries = rd(files["countries"])
    new_rows = regulations[before[1] :]
    for country in countries:
        code = country["jurisdiction_code"]
        added = [r for r in new_rows if r["jurisdiction_code"] == code]
        if added:
            country["reg_data_status"] = updated_status(country["reg_data_status"], code, added)

    # 규제가 출처를 가리키므로 출처를 먼저 쓴다
    write(files["sources"], sources, list(sources[0]))
    write(files["regulations"], regulations, list(regulations[0]))
    write(files["countries"], countries, list(countries[0]))
    print(f"출처 {before[0]} → {len(sources)}행 · 규제 {before[1]} → {len(regulations)}행")


if __name__ == "__main__":
    main()
