# ruff: noqa: E501  (긴 한국어 안내 문구)
"""'사용' 논문을 전달용 표로 만든다. paper_filter.py 를 먼저 실행해야 한다.

  python -m data.pipelines.ingredient_preprocessing.processors.paper_tables --check   건수만 확인
  python -m data.pipelines.ingredient_preprocessing.processors.paper_tables           전처리/전달/<날짜>/ 에 paper.csv, paper_ingredient.csv 저장

paper_ingredient 는 "그 성분명으로 검색된 논문"이라는 뜻일 뿐, 효능·조합 근거가 아니다.
"""

import collections
import re
import sys

from ..common.files import read_csv, write_csv
from ..common.paths import OUT, delivery_folder, latest, relative
from . import paper_filter as filter_papers


def slug(name):
    return re.sub(r"[^A-Za-z0-9]+", "-", name).strip("-")[:60].upper()


def main():
    selected = {r["paper_id"]: r for r in read_csv(OUT / "논문_선별.csv") if r["status"] == "사용"}
    raw = filter_papers.load()[0]
    ids = collections.defaultdict(set)
    for row in read_csv(latest(OUT / "전달") / "ingredient.csv"):
        if row["name_en"]:
            ids[slug(row["name_en"])].add(row["ingredient_id"])
    papers = [
        [
            key,
            r["pmid"],
            r["pmcid"],
            r["doi"],
            r["year"],
            r["title"],
            " ".join((raw[key].get("abstractText") or "").split()),
            r["is_review"],
            r["study_human"],
            r["study_animal"],
            r["study_cell"],
            f"https://europepmc.org/article/{raw[key].get('source', 'MED')}/{key}",
            "EUROPEPMC",
            "auto",
        ]
        for key, r in selected.items()
    ]
    links, unmatched = [], collections.Counter()
    for row in read_csv(OUT / "논문_검색성분.csv"):
        if row["paper_id"] not in selected:
            continue
        found = ids.get(row["query_name"].upper(), set())
        if len(found) != 1:  # 없거나 여러 개면 잇지 않는다
            unmatched[row["query_name"]] += 1
            continue
        links.append(
            [row["paper_id"], next(iter(found)), row["query_name"], row["ambiguous_name"], "auto"]
        )
    print(
        f"논문 {len(papers):,}편 / 성분 연결 {len(links):,}건 / 성분을 못 이은 검색어 {len(unmatched)}개"
    )
    if unmatched:
        print("  " + ", ".join(sorted(unmatched)[:15]))
    if "--check" in sys.argv:
        return
    delivery = delivery_folder()
    write_csv(
        delivery / "paper.csv",
        [
            "paper_id",
            "pmid",
            "pmcid",
            "doi",
            "year",
            "title",
            "abstract",
            "is_review",
            "study_human",
            "study_animal",
            "study_cell",
            "url",
            "source_id",
            "review_status",
        ],
        papers,
    )
    write_csv(
        delivery / "paper_ingredient.csv",
        ["paper_id", "ingredient_id", "query_name", "ambiguous_name", "review_status"],
        links,
    )
    print(f"저장: {relative(delivery)}/paper.csv, paper_ingredient.csv")


if __name__ == "__main__":
    main()
