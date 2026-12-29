"""규제 표를 원문과 다시 맞춘다 (독립 검토 2차, 2026-12-24).

apply_regulation_additions.py 다음, 13_paper_effects.py 앞에 돌린다. 원문에 있는데 표에 없던 행은
regulation_added.csv·regulation_added_sources.csv에 두고 apply_regulation_additions.py로 먼저
붙인다. 규칙은 _regulation_fixes.py, 값은 regulation_*.csv에 있다. 여러 번 돌려도 결과가 같다.
"""

import argparse
import os
import re
from collections import Counter

from _common import paths, rd, require, write
from _regulation_fixes import Row, fix_rows
from apply_regulation_additions import KIND_NAMES

HERE = os.path.dirname(os.path.abspath(__file__))
TABLES = ("regulation_fixes", "regulation_ingredient_rules", "regulation_groups")
MFDS_SOURCE = "3"  # 식약처 공공데이터(국가별 규제 정보)


def counts(rows: list[Row], country: str) -> Counter[str]:
    """국가표 문구에 나오는 이름별 건수"""
    own = [r for r in rows if r["jurisdiction_code"] == country]
    mfds = sum(r["source_id"] == MFDS_SOURCE for r in own)
    kinds = Counter(KIND_NAMES[r["list_type"]] for r in own)
    return Counter({"규제": len(own), "원문": len(own) - mfds, "식약처 보충": mfds, **kinds})


def recounted(text: str, before: Counter[str], after: Counter[str]) -> str:
    """'규제 N행(원문 N·… | 금지 N·…)'의 숫자를 다시 센 값으로 바꾼다.

    지금 숫자가 고치기 전 건수와 다르면 멈춘다
    """
    head, mark, rest = text.partition(") · ")
    require(bool(mark), ("국가표 문구 형식이 다름", text[:40]))
    for name in before | after:
        found = re.search(rf"(?<={name} )[\d,]+", head)
        require(
            found is not None and int(found[0].replace(",", "")) == before[name],
            ("국가표 건수가 다름", name, head),
        )
        head = head[: found.start()] + f"{after[name]:,}" + head[found.end() :]
    return head + mark + rest


def main() -> None:
    parser = argparse.ArgumentParser(description="규제 표를 원문과 다시 맞추기")
    parser.add_argument("--data-dir", help="원본데이터가 들어 있는 폴더(또는 FITCH_DATA_DIR)")
    parser.add_argument("--out-dir", help="고칠 정리 폴더(또는 FITCH_OUT_DIR)")
    parser.parse_args()
    out = paths()["OUT"]
    names = ("regulations", "ingredients", "countries")
    files = {n: os.path.join(out, f"{n}.csv") for n in names}
    old = rd(files["regulations"])
    edits, ingredient_rules, groups = (rd(os.path.join(HERE, f"{name}.csv")) for name in TABLES)
    new = fix_rows(old, edits, ingredient_rules, groups, rd(files["ingredients"]))

    countries = rd(files["countries"])
    recount(countries, old, new)
    write(files["regulations"], new, list(old[0]))
    write(files["countries"], countries, list(countries[0]))
    print(f"규제 {len(old)} → {len(new)}행 · 성분 연결 {linked(old)} → {linked(new)}행")


def recount(countries: list[Row], old: list[Row], new: list[Row]) -> bool:
    """국가표 문구에 적힌 규제 건수를 새 표에 맞춘다. 바뀐 나라가 있었는지 돌려준다"""
    changed = False
    for country in countries:
        code = country["jurisdiction_code"]
        before, after = counts(old, code), counts(new, code)
        if before != after:
            country["reg_data_status"] = recounted(country["reg_data_status"], before, after)
            changed = True
    return changed


def linked(rows: list[Row]) -> int:
    return sum(bool(r["ingredient_id"]) for r in rows)


if __name__ == "__main__":
    main()
