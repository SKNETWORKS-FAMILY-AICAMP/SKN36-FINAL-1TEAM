"""판단 표(이 폴더의 CSV)와 저장해 둔 논문으로 성분 추가분 파일을 만든다. 정리 파일은 읽기만 한다.

네트워크를 쓰지 않는다. 논문 검색과 본문 받기는 collect_papers.py가 맡는다.
"""

import argparse
import os
from collections import Counter, defaultdict

from _common import paths, rd, require, table_cols, write
from _ingredient_additions import (
    PaperSentence,
    Row,
    alias_ids,
    alias_rows,
    effect_rows,
    evidence_rows,
    group_ids,
    group_rows,
    link_rows,
    match_sentences,
    new_evidence,
    not_found_row,
    official_functions,
    paper_row,
    prohibited_countries,
    recommendation_rows,
    search_rows,
)
from _paper_library import Library, allow_long_fields, is_target, rules_table
from _paper_text import article_sentences
from export_collected_evidence import ingredient_ids

BODY_FOLDER, PAPER_INFO = "본문", "논문정보.csv"  # 보관자료 폴더 안
COSING_FILES = ("cosing_core_functions.csv", "cosing_keratolytic_candidates_2026.csv")
OWN_QUERIES, INDEPENDENT_QUERIES = "작업 목록", "독립 목록"


def read_arguments() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="성분 효능·근거·별칭 추가분 만들기")
    parser.add_argument("--data-dir", help="원본데이터가 들어 있는 폴더(또는 FITCH_DATA_DIR)")
    parser.add_argument("--out-dir", help="읽을 정리 폴더(또는 FITCH_OUT_DIR)")
    parser.add_argument("--archive-dir", required=True, help="보관자료 폴더(본문, 논문정보.csv)")
    parser.add_argument("--result-dir", required=True, help="추가분을 쓸 폴더")
    return parser.parse_args()


def body_paths(library: Library, archive_dir: str) -> dict[str, str]:
    """전체 수집에 있는 본문을 먼저 쓰고, 없는 논문만 보관자료에서 찾는다"""
    folder = os.path.join(archive_dir, BODY_FOLDER)
    archived = {
        name.removesuffix(".xml"): os.path.join(folder, name) for name in os.listdir(folder)
    }
    return {**archived, **library.xml_paths}


def find_sentences(
    reviews: list[Row], evidence: list[Row], bodies: dict[str, str], titles: dict[str, str]
) -> dict[PaperSentence, str]:
    """고른 문장의 원문. 논문마다 본문을 한 번만 읽고, 본문이 없는 논문은 근거표의 문장을 쓴다"""
    wanted = defaultdict(set)
    for review in reviews:
        wanted[review["paper_id"]].add(review["sentence_key"])
    texts = defaultdict(list)
    for row in evidence:
        if row["paper_id"] in wanted and row["paper_id"] not in bodies:
            texts[row["paper_id"]].append(row["sentence"])
    found = {}
    for paper_id, keys in wanted.items():
        if paper_id in bodies:
            with open(bodies[paper_id], encoding="utf-8") as f:
                sentences = article_sentences(titles[paper_id], "", f.read())
            texts[paper_id] = [s.text for s in sentences]
        matched = match_sentences(texts[paper_id], keys)
        require(matched.keys() == keys, ("찾지 못한 문장", paper_id, keys - matched.keys()))
        found.update({(paper_id, key): text for key, text in matched.items()})
    return found


def paper_rows(info: dict[str, Row], needed: set[str], bodies: dict[str, str]) -> list[Row]:
    for paper_id in needed:
        paper = info[paper_id]
        require(is_target(paper["license"], paper["year"]), ("쓸 수 없는 논문", paper))
    return [paper_row(info[paper_id], paper_id in bodies) for paper_id in sorted(needed)]


def main() -> None:
    args = read_arguments()
    allow_long_fields()
    raw, out = paths()["RAW"], paths()["OUT"]

    def table(name: str) -> list[Row]:
        return rd(os.path.join(out, f"{name}.csv"))

    evidence, regulations = table("evidence"), table("regulations")
    papers = {r["paper_id"] for r in table("papers")}
    ingredients = {r["inci_name"]: r for r in table("ingredients") if r["inci_name"]}
    ids = ingredient_ids(list(ingredients.values()), ())
    names = {ingredient_id: inci for inci, ingredient_id in ids.items()}

    reviews = rules_table("effect_review.csv")
    info = {r["paper_id"]: r for r in rd(os.path.join(args.archive_dir, PAPER_INFO))}
    bodies = body_paths(Library(os.path.join(raw, "논문")), args.archive_dir)
    titles = {paper_id: row["title"] for paper_id, row in info.items()}
    sentences = find_sentences(reviews, evidence, bodies, titles)
    effects = effect_rows(reviews, sentences, ingredients, prohibited_countries(regulations))
    added_evidence = new_evidence(evidence_rows(reviews, sentences, ids), evidence)
    added_papers = paper_rows(info, {r["paper_id"] for r in reviews} - papers, bodies)

    taken = alias_ids(table("ingredient_aliases"))
    groups = rules_table("alias_groups.csv")
    aliases = alias_rows(rules_table("aliases_added.csv"), ids, taken)
    grouped = group_ids(groups, ids)
    overlap = grouped.keys() & {r["alias_key"] for r in aliases}
    require(not overlap, ("후보 묶음과 한 성분 이름에 같은 이름이 있음", overlap))
    searches = defaultdict(list)
    for query in rules_table("alias_search_queries.csv"):
        searches[query["written_by"]].append(query)
    checks = {
        who: search_rows(queries, taken, alias_ids(aliases), grouped, names)
        for who, queries in searches.items()
    }

    decisions = recommendation_rows(
        rules_table("recommendation_review.csv"), ingredients, regulations
    )
    functions = official_functions(
        row for name in COSING_FILES for row in rd(os.path.join(raw, "성분효능", name))
    )
    not_found = [
        not_found_row(search, ingredients[search["inci_name"]], functions)
        for search in rules_table("effect_not_found.csv")
    ]
    links, marked, unmatched = link_rows(
        rules_table("evidence_link_review.csv"), evidence, ingredients, ids
    )

    os.makedirs(args.result_dir, exist_ok=True)
    for name, rows, table_name in (
        ("evidence_추가분.csv", added_evidence, "evidence"),
        ("papers_추가분.csv", added_papers, "papers"),
        ("별칭_추가분.csv", aliases, "ingredient_aliases"),
    ):
        write(os.path.join(args.result_dir, name), rows, table_cols(table_name))
    for name, rows in (
        ("효능_추가분.csv", effects),
        ("이름_후보묶음.csv", group_rows(groups, ingredients, names, taken)),
        ("추천제외_성분.csv", decisions),
        ("근거없음_확정.csv", not_found),
        ("성분연결_수정제안.csv", links),
        ("검색어100_전후비교.csv", checks[OWN_QUERIES]),
        ("검색어100_독립목록_비교.csv", checks[INDEPENDENT_QUERIES]),
    ):
        require(rows, ("만들어진 행이 없음", name))
        write(os.path.join(args.result_dir, name), rows, list(rows[0]), bom=True)

    print("효능", len(effects), dict(Counter(r["단계"] for r in effects)))
    print(f"근거 {len(added_evidence)}행(이미 있던 문장 {len(reviews) - len(added_evidence)})")
    print(f"논문 {len(added_papers)}편 · 별칭 {len(aliases)} · 후보 묶음 {len(grouped)}개 이름")
    print(f"연결 수정제안 {len(links)}행 · 이미 표시됨 {marked} · 찾지 못한 판단 {unmatched}")


if __name__ == "__main__":
    main()
