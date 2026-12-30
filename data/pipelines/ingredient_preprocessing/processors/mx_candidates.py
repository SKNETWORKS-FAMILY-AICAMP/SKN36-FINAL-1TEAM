# ruff: noqa: E501  (긴 한국어 안내 문구)
"""연결 안 된 멕시코 조항에 영어 이름 후보를 붙여 전처리/mx_match_candidates.csv 를 만든다.

  python -m data.pipelines.ingredient_preprocessing.processors.mx_candidates

후보는 config/mx_names_en.csv (번역한 이름. 원문과 대조해 쓴다)에서 온다. approve 칸에 Y 를 쓴 것만 regulations.py 가 반영한다.
다시 실행해도 approve 칸은 유지된다. 색소 목록은 넣지 않는다.
"""

import collections
import contextlib
import io
import re
import sys

from ..common.artifacts import artifact_path, resolve_read_path
from ..common.files import read_csv, write_csv
from ..common.ingredient_index import find, names_index
from ..common.paths import CONFIG, latest_delivery
from . import regulation_gb_mx

SHORT = {"banned": "B", "restricted": "R", "preservative": "P", "uv": "uv"}
HEADER = [
    "substance_name",
    "reference",
    "chemical_name_original",
    "english_guess",
    "candidate_id",
    "candidate_name_ko",
    "candidate_name_en",
    "candidate_cas",
    "note",
    "approve",
]


def translations():
    rows = read_csv(CONFIG / "mx_names_en.csv")
    return {r["reference"]: [n.strip() for n in r["name_en"].split(";")] for r in rows}


def chemical_names():
    """원문의 화학명 칸. 승인할 때 대조하는 데 쓴다."""
    found = {}
    for name in ("DOF_2010_acuerdo.html", "DOF_2014_modificacion.html"):
        for kind, value in regulation_gb_mx.load_page(regulation_gb_mx.folder("MX") / name):
            if kind == "table":
                for row in value:
                    if len(row) > 2 and row[0]:
                        key = re.sub(r"(?i)^\d+(\s*bis(\s*\d+)?)?\s*\.?\s*", "", row[0])
                        found.setdefault(key, row[1])
    return found


def main(*, check=False):
    main_names, aliases = names_index()
    finder = lambda names: find(names, main_names, aliases)  # noqa: E731
    with contextlib.redirect_stdout(io.StringIO()):
        rows, _ = regulation_gb_mx.mexico(finder)
    delivery = latest_delivery()
    ingredients = {r["ingredient_id"]: r for r in read_csv(delivery / "ingredient.csv")}
    path = artifact_path("mx_match_candidates.csv")
    approved = set()
    if resolve_read_path(path).exists():
        approved = {
            (r["substance_name"], r["candidate_id"])
            for r in read_csv(path)
            if r["approve"].strip().upper() == "Y"
        }

    names_en, chemicals = translations(), chemical_names()
    result, done = [], set()
    count = collections.Counter()
    for row in rows:
        ident, name, where = row[0], row[2], row[9]
        match = re.match(r"MX (\w+) #([^(]+)", where)
        section, number = match[1], match[2].strip()
        if ident or section not in SHORT or name in done:
            continue
        done.add(name)
        guesses = names_en.get(f"{SHORT[section]} #{number}", [])
        note = (
            "염·에스터·화합물 묶음: 적힌 물질만 연결"
            if re.search(r"(?i)\bsales\b|[eé]steres|compuestos|derivados", name)
            else ""
        )
        found_any = False
        for guess in guesses:
            candidate, _ = finder([guess])
            if candidate:
                found_any = True
                item = ingredients[candidate]
                result.append(
                    [
                        name,
                        where,
                        chemicals.get(name, ""),
                        guess,
                        candidate,
                        item["name_ko"],
                        item["name_en"],
                        item["cas_no"],
                        note,
                        "Y" if (name, candidate) in approved else "",
                    ]
                )
        if not found_any:
            result.append(
                [name, where, chemicals.get(name, ""), "; ".join(guesses), "", "", "", "", note, ""]
            )
        count[
            "후보 있음"
            if found_any
            else "영어 이름은 있으나 성분표에 없음"
            if guesses
            else "옮기지 않음"
        ] += 1
    if check:
        print(f"멕시코 연결 후보 {len(result):,}행 (저장하지 않음)")
        return
    write_csv(path, HEADER, result)
    print(
        f"연결 안 된 조항 이름 {len(done)}개: "
        + " / ".join(f"{k} {v}" for k, v in count.most_common())
    )
    print(
        f"후보 행 {sum(bool(r[4]) for r in result)}개, 승인됨 {sum(r[9] == 'Y' for r in result)}개"
    )
    print("저장: 전처리/mx_match_candidates.csv")


if __name__ == "__main__":
    main(check="--check" in sys.argv)
