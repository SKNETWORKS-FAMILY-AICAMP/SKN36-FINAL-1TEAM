"""읽고 고른 근거(evidence_collected.csv)로 07·12·27이 읽는 추가분 파일을 만든다.

출력(논문 수집 폴더의 정리파일_추가분): evidence_추가분, papers_추가분, evidence_neo4j_추가분(csv)
정리 파일은 고치지 않는다. 합치고 바로잡는 일은 12_evidence.py가 한다. evidence_collected.csv가
바뀔 때만 07 앞에서 돌린다. 결과가 나쁘거나 차이가 없던 효능 문장은 효능 근거로 보이지 않게
evidence_추가분.csv에 넣지 않고 evidence_neo4j_추가분.csv에만 남긴다.
"""

import os
from collections.abc import Iterable

from _common import paths, rd, require, table_cols, write
from _evidence_reading import evidence_key
from _paper_library import (
    AI_CHECKED,
    COMBO_LIST,
    EFFICACY_LIST,
    PAPER_LIST,
    Library,
    library_from_args,
    rules_table,
)
from _paper_text import sentence_key

FOLDER = "정리파일_추가분"
NEW_PAPER = "새 논문"
NOT_EFFECTIVE = ("나쁨", "차이 없음")
FINDING_COLS = [
    "finding_type",
    "result_direction",
    "test_subject",
    "test_condition",
    "sentence_section",
]


def find_sentences(library: Library, wanted: set[tuple[str, str]]) -> dict[tuple[str, str], str]:
    """{(논문, 문장 키): 원문 문장}. 고른 문장이 추출 목록에 없으면 멈춘다"""
    found: dict[tuple[str, str], str] = {}
    papers = {pid for pid, _ in wanted}
    for name in (EFFICACY_LIST, COMBO_LIST):
        for row in rd(library.path(name)):
            if row["paper_id"] in papers:
                key = (row["paper_id"], sentence_key(row["문장"]))
                if key in wanted:
                    found.setdefault(key, row["문장"])
    require(found.keys() == wanted, ("추출 목록에 없는 문장", wanted - found.keys()))
    return found


def ingredient_ids(ingredients: list[dict], names: Iterable[str]) -> dict[str, str]:
    ids = {r["inci_name"]: r["ingredient_id"] for r in ingredients if r["inci_name"]}
    missing = set(names) - ids.keys()
    require(not missing, ("성분 목록에 없는 INCI", missing))
    return ids


def evidence_rows(
    choices: list[dict], sentences: dict[tuple[str, str], str], ids: dict[str, str]
) -> list[dict]:
    """evidence 열 + 시험 정보 열"""
    rows = []
    for choice in choices:
        names = [n for n in (choice["inci_name"], choice["inci_name_b"]) if n]
        first, *second = sorted(ids[n] for n in names)  # DB CHECK: ingredient_id < ingredient_b
        rows.append(
            {
                **{c: choice[c] for c in ("evidence_type", "effect_code", "conc_pct", "relation")},
                "ingredient_id": first,
                "ingredient_b": second[0] if second else "",
                "paper_id": choice["paper_id"],
                "sentence": sentences[choice["paper_id"], choice["sentence_key"]],
                "review_status": AI_CHECKED,
                **{c: choice[c] for c in FINDING_COLS},
            }
        )
    keys = {row_key(r) for r in rows}
    require(len(keys) == len(rows), "evidence_collected.csv에 같은 근거가 두 번 있음")
    return rows


def evidence_cols() -> list[str]:
    """쓰는 순서(evidence_rank)는 27이 매기므로 추가분 파일에는 넣지 않는다"""
    return [c for c in table_cols("evidence") if c != "evidence_rank"]


def row_key(row: dict) -> tuple[str, ...]:
    return tuple(row[c] for c in evidence_cols())


def is_effective(row: dict) -> bool:
    return row["evidence_type"] != "efficacy" or row["result_direction"] not in NOT_EFFECTIVE


def collected_rows(library: Library, ingredients: list[dict]) -> list[dict]:
    choices = rules_table("evidence_collected.csv")
    names = {c[column] for c in choices for column in ("inci_name", "inci_name_b") if c[column]}
    wanted = {(c["paper_id"], c["sentence_key"]) for c in choices}
    sentences = find_sentences(library, wanted)
    return evidence_rows(choices, sentences, ingredient_ids(ingredients, names))


def new_papers(paper_list: list[dict], needed: set[str]) -> list[dict]:
    """새 논문의 papers.csv 행. 기준에 맞지 않는 논문이 섞이면 멈춘다"""
    rows = []
    for paper in sorted(paper_list, key=lambda p: p["paper_id"]):
        if paper["paper_id"] not in needed:
            continue
        require(not paper["제외 이유"], ("쓸 수 없는 논문", paper["paper_id"], paper["제외 이유"]))
        rows.append(
            {
                **{c: paper[c] for c in ("paper_id", "doi")},
                **{"title": paper["제목"], "year": paper["연도"], "authors": paper["저자"]},
                "license": paper["라이선스(검색)"],
                "has_fulltext": "true" if paper["본문"] == "예" else "false",
                "url": paper["링크"],
            }
        )
    require({r["paper_id"] for r in rows} == needed, "논문 목록에 없는 논문의 근거가 있음")
    return rows


def main() -> None:
    library = library_from_args("고른 논문 근거로 추가분 파일 만들기")
    rows = collected_rows(library, rd(os.path.join(paths()["OUT"], "ingredients.csv")))
    effective = [r for r in rows if is_effective(r)]
    neo4j = [
        {
            **row,
            "evidence_key": evidence_key(row),
            "label_method": AI_CHECKED,
            "in_evidence_csv": "true" if is_effective(row) else "false",
        }
        for row in rows
    ]
    paper_list = rd(library.path(PAPER_LIST))
    listed = {p["paper_id"]: p["기존/새"] for p in paper_list}
    used = {r["paper_id"] for r in rows}
    require(used <= listed.keys(), ("논문 목록에 없는 논문의 근거가 있음", used - listed.keys()))
    papers = new_papers(paper_list, {pid for pid in used if listed[pid] == NEW_PAPER})

    folder = library.path(FOLDER)
    os.makedirs(folder, exist_ok=True)
    cols = evidence_cols()
    neo4j_cols = ["evidence_key", *cols, *FINDING_COLS, "label_method", "in_evidence_csv"]
    for name, data, columns in (
        ("papers_추가분.csv", papers, table_cols("papers")),
        ("evidence_추가분.csv", effective, cols),
        ("evidence_neo4j_추가분.csv", neo4j, neo4j_cols),
    ):
        write(os.path.join(folder, name), data, columns, extrasaction="ignore")
    print(f"논문 {len(papers)}편 · 근거 {len(effective)}행 · Neo4j용 {len(neo4j)}행")


if __name__ == "__main__":
    main()
