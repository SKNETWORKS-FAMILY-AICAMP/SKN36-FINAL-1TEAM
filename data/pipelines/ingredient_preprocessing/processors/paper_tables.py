# ruff: noqa: E501  (긴 한국어 안내 문구)
"""'사용' 논문을 전달용 표로 만든다. paper_filter.py 를 먼저 실행해야 한다.

  python -m data.pipelines.ingredient_preprocessing.processors.paper_tables --check   건수만 확인
  python -m data.pipelines.ingredient_preprocessing.processors.paper_tables           전처리/전달/<날짜>/ 에 paper.csv, paper_ingredient.csv 저장

paper_ingredient 는 "그 성분명으로 검색된 논문"이라는 뜻일 뿐, 효능·조합 근거가 아니다.
"""

import collections
import re
import sys

from ..common.artifacts import artifact_path, resolve_read_path
from ..common.files import read_csv, write_csv
from ..common.paper_ingredients import index, resolve
from ..common.paper_ingredients import slug as slug
from ..common.paper_metadata import verified_metadata
from ..common.paper_sources import combo_records
from ..common.paths import delivery_folder, relative
from . import paper_filter as filter_papers


def attribution(item, supplement=None):
    """수집 응답에 있는 저자·이용 조건만 내보낸다. 누락 조건을 추정하지 않는다."""
    authors = (item.get("authorString") or "").strip()
    if not authors:
        authors = "; ".join(
            author.get("fullName", "").strip()
            for author in (item.get("authorList") or {}).get("author", [])
            if author.get("fullName", "").strip()
        )
    if not authors and supplement:
        authors = supplement.get("authors_xml", "")
    return authors, (item.get("license") or "").strip()


def main(*, check=False):
    selected = {
        r["paper_id"]: r
        for r in read_csv(artifact_path("paper_screening.csv"))
        if r["status"] == "사용"
    }
    raw = filter_papers.load()[0]
    # 조합 후보가 참조하지만 기본 선별표에는 없는 논문도 전달한다.
    combo_path = artifact_path("combo_evidence_candidates.csv")
    combos = read_csv(combo_path) if resolve_read_path(combo_path).exists() else []
    extras = {r["paper_id"] for r in combos} - selected.keys()
    blocked = extras & {
        r["paper_id"]
        for r in read_csv(artifact_path("paper_screening.csv"))
        if r["status"] != "사용"
    }
    if blocked:
        raise ValueError(f"제외·보류 논문을 참조하는 조합 후보: {sorted(blocked)}")
    extra_raw, extra_queries = combo_records(extras) if extras else ({}, {})
    for key, item in sorted(extra_raw.items()):
        abstract = item.get("abstractText") or ""
        selected[key] = {
            "pmid": item.get("pmid", ""),
            "pmcid": item.get("pmcid", ""),
            "doi": item.get("doi", ""),
            "year": item.get("pubYear", ""),
            "title": " ".join((item.get("title") or "").split()),
            "is_review": "Y" if "review" in str(item.get("pubTypeList", "")).lower() else "",
            **{
                k: "Y" if re.search(pattern, abstract) else ""
                for k, pattern in filter_papers.STUDY.items()
            },
        }
        raw[key] = item
    supplements = verified_metadata({key: raw[key] for key in selected})
    main_names, aliases = index()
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
            *attribution(raw[key], supplements.get(key)),
        ]
        for key, r in selected.items()
    ]
    links, unmatched = [], collections.Counter()
    search_rows = read_csv(artifact_path("paper_search_ingredients.csv"))
    search_rows += [
        {
            "paper_id": key,
            "query_name": name,
            "ambiguous_name": "Y" if name in filter_papers.AMBIGUOUS else "",
        }
        for key, names in sorted(extra_queries.items())
        for name in sorted(names)
    ]
    for row in search_rows:
        if row["paper_id"] not in selected:
            continue
        found = resolve(row["query_name"], main_names, aliases)
        if not found:  # 없거나 여러 개면 잇지 않는다
            unmatched[row["query_name"]] += 1
            continue
        links.append([row["paper_id"], found, row["query_name"], row["ambiguous_name"], "auto"])
    print(
        f"논문 {len(papers):,}편 / 성분 연결 {len(links):,}건 / 성분을 못 이은 검색어 {len(unmatched)}개"
    )
    if unmatched:
        print("  " + ", ".join(sorted(unmatched)[:15]))
    if check:
        return
    audit = [
        [
            r["evidence_id"],
            r["paper_id"],
            "added_from_combo" if r["paper_id"] in extras else "existing",
            "auto",
        ]
        for r in combos
    ]
    write_csv(
        artifact_path("paper_reference_audit.csv"),
        ["evidence_id", "paper_id", "reference_status", "review_status"],
        audit,
    )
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
            "authors",
            "license",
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
    main(check="--check" in sys.argv)
