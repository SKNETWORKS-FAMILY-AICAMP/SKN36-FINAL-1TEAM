"""일본 규제명과 성분 사전의 연결 후보. 번역 후보를 확정 연결에 사용하지 않는다."""

import collections
import hashlib
import re
import sys
import unicodedata

from ..common.artifacts import artifact_path, resolve_read_path
from ..common.files import read_csv, write_csv
from ..common.ingredient_index import find, names_index
from ..common.paths import CONFIG

HEADER = [
    "match_candidate_id",
    "substance_name_original",
    "referencing_rows",
    "name_en_candidate",
    "candidate_ingredient_id",
    "name_match_method",
    "match_basis",
    "review_status",
    "approve",
]


def name_key(value):
    value = unicodedata.normalize("NFKC", value)
    value = re.sub(r"\(注\d+\)", "", value)
    return re.sub(r"\s", "", value).casefold()


def main(*, check=False):
    main_names, aliases = names_index()
    translations = {name_key(r["name_ja"]): r for r in read_csv(CONFIG / "jp_name_candidates.csv")}
    names = collections.Counter(
        r["substance_name_original"]
        for r in read_csv(artifact_path("jp_regulation_candidates.csv"))
    )
    for row in read_csv(artifact_path("regulation_extraction_candidates.csv")):
        if row["country_code"] == "JP":
            names[row["substance_name_original"]] += 1
    path = artifact_path("jp_ingredient_match_candidates.csv")
    previous = {}
    if resolve_read_path(path).exists():
        previous = {r["match_candidate_id"]: r["approve"] for r in read_csv(path)}
    rows = []
    for name, count in sorted(names.items()):
        translation = translations.get(name_key(name))
        english = translation["name_en_candidate"] if translation else ""
        ident, method = find([english], main_names, aliases) if english else ("", "not_translated")
        basis = "translated_name_candidate" if translation else "needs_name_review"
        key = hashlib.sha256(f"{name}|{english}|{ident}".encode()).hexdigest()[:20]
        rows.append(
            [key, name, count, english, ident, method, basis, "auto", previous.get(key, "")]
        )
    print(f"일본 이름 {len(rows)}개 / ID 후보 {sum(bool(r[4]) for r in rows)}개 (검수 전)")
    if not check:
        write_csv(path, HEADER, rows)


if __name__ == "__main__":
    main(check="--check" in sys.argv)
