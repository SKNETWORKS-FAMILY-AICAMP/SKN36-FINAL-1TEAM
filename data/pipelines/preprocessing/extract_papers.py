"""모은 논문 전체에서 후보 문장을 뽑아 목록 4개로 저장한다. 네트워크를 쓰지 않는다.

입력: 수집 폴더의 검색결과.json·본문, 정리 폴더의 ingredients.csv·papers.csv, 이 폴더의 판단 표
출력: 1_논문목록 · 2_효능근거_전체 · 3_조합근거_전체 · 5_제외_실패목록 (수집 폴더)
"""

import os
from collections import Counter
from multiprocessing import Pool

from _common import paths, rd, require, write
from _paper_extract import IngredientMatcher, IngredientRules, extract, relation_counts
from _paper_library import (
    ALLOWED_LICENSES,
    COMBO_LIST,
    EFFICACY_LIST,
    EXCLUDED_LIST,
    PAPER_LIST,
    Library,
    library_from_args,
    rules_table,
)
from _paper_text import NO_LICENSE, sentence_key

SPARE_CPUS = 2  # 컴퓨터를 함께 쓸 수 있게 남겨 둔다
CHUNK_SIZE = 20
RETRACTED = "철회·정정"
USED, READ, WRONG_LINK, NOT_READ, NOT_ALLOWED = (
    "채택(AI 확인)",
    "읽고 제외",
    "성분 연결 오류",
    "규칙 분류만(안 읽음)",
    "제외(논문 기준 미달)",
)
_worker: dict = {}


def term_table(rows: list[dict]) -> dict[str, str]:
    """{검색어: 문장에서 가리키는 INCI}. 성분군 이름(예: retinoids)은 match_inci가 비어 있어 뺀다"""
    terms: dict[str, str] = {}
    for row in rows:
        term, inci = row["term"], row["match_inci"]
        if inci:
            require(terms.setdefault(term, inci) == inci, ("한 이름이 두 성분을 가리킴", term))
    return terms


def _start_worker(library: Library, terms: dict[str, str], rules: IngredientRules) -> None:
    _worker.update(library=library, matcher=IngredientMatcher(terms, rules))


def _extract_one(paper: dict) -> dict:
    return extract(paper, _worker["library"].read_xml(paper["paper_id"]), _worker["matcher"])


def extract_all(library: Library, papers: list[dict], rules: IngredientRules) -> list[dict]:
    terms = term_table(rules_table("paper_search_terms.csv"))
    _ = library.xml_paths  # 작업 프로세스마다 폴더를 다시 훑지 않게 미리 모은다
    workers = max(1, (os.cpu_count() or 1) - SPARE_CPUS)
    with Pool(workers, _start_worker, (library, terms, rules)) as pool:
        return pool.map(_extract_one, papers, chunksize=CHUNK_SIZE)


def excluded_reason(result: dict) -> str:
    if result["topic"] == RETRACTED:
        return RETRACTED
    if not result["has_body"] or result["body_license"] in ALLOWED_LICENSES:
        return ""
    if result["body_license"] == NO_LICENSE:
        return "본문 라이선스 표기 없음"
    return "본문 라이선스가 CC BY·CC0 아님"


def paper_url(paper_id: str) -> str:
    if paper_id.startswith("PMC"):
        return f"https://pmc.ncbi.nlm.nih.gov/articles/{paper_id}/"
    return f"https://pubmed.ncbi.nlm.nih.gov/{paper_id.removeprefix('PMID')}/"


class Report:
    """추출 결과에 성분 번호·사용 여부·출처를 붙여 표로 만든다"""

    def __init__(self, papers: dict[str, dict], rules: IngredientRules, ingredients: list[dict]):
        self.papers = papers
        self.rules = rules
        self.ingredients = {r["inci_name"]: r for r in ingredients if r["inci_name"]}
        collected = rules_table("evidence_collected.csv")
        self.used = {(r["paper_id"], r["sentence_key"]) for r in collected}
        self.used_rows = Counter(r["paper_id"] for r in collected)
        rejected = rules_table("paper_sentences_rejected.csv")
        self.read = {(r["paper_id"], r["sentence_key"]) for r in rejected}

    def status(self, row: dict, incis: tuple[str, ...], excluded: bool) -> str:
        key = (row["paper_id"], sentence_key(row["sentence"]))
        if excluded:
            return NOT_ALLOWED
        if key in self.used:
            return USED
        if key in self.read:
            return READ
        if any(self.rules.is_wrong_link(inci, row["sentence"]) for inci in incis):
            return WRONG_LINK
        return NOT_READ

    def source(self, paper_id: str) -> dict:
        paper = self.papers[paper_id]
        return {
            "paper_id": paper_id,
            "제목": paper["title"],
            "연도": paper["year"],
            "라이선스": paper["license"].upper(),
            "링크": paper_url(paper_id),
        }

    def paper_row(self, result: dict, reason: str) -> dict:
        pid = result["paper_id"]
        paper = self.papers[pid]
        return {
            **{c: paper[c] for c in ("paper_id", "pmid", "doi")},
            **{"연도": paper["year"], "제목": paper["title"], "학술지": paper["journal"]},
            "저자": paper["authors"],
            "라이선스(검색)": paper["license"].upper(),
            "라이선스(본문)": result["body_license"],
            "주제": result["topic"],
            "종설": "예" if result["is_review"] else "",
            "본문": "예" if result["has_body"] else "아니오",
            "기존/새": "기존" if paper["earlier"] else "새 논문",
            "채택 근거 행 수": self.used_rows[pid],
            "제외 이유": reason,
            "링크": paper_url(pid),
        }

    def efficacy_row(self, row: dict, excluded: bool) -> dict:
        ingredient = self.ingredients[row["inci"]]
        return {
            "INCI": row["inci"],
            "한글명": ingredient["name_ko"],
            "ingredient_id": ingredient["ingredient_id"],
            **{"효능": row["effects"], "농도": row["conc"], "시험 종류": row["test"]},
            **{"시험 종류 근거": row["test_from"], "결과 방향(규칙)": row["direction"]},
            **{"문장 성격": row["origin"], "참고": row["note"], "문장 위치": row["section"]},
            "문장": row["sentence"],
            "사용 여부": self.status(row, (row["inci"],), excluded),
            **self.source(row["paper_id"]),
        }

    def combo_row(self, row: dict, excluded: bool) -> dict:
        a, b = self.ingredients[row["inci_a"]], self.ingredients[row["inci_b"]]
        return {
            **{"INCI A": row["inci_a"], "한글명 A": a["name_ko"]},
            **{"INCI B": row["inci_b"], "한글명 B": b["name_ko"]},
            **{"id A": a["ingredient_id"], "id B": b["ingredient_id"]},
            **{"조합 구분(규칙)": row["relation"], "배합": row["formula"], "효능": row["effects"]},
            **{"결과 방향(규칙)": row["direction"], "시험 종류": row["test"]},
            **{"문장 성격": row["origin"], "문장 위치": row["section"], "문장": row["sentence"]},
            "사용 여부": self.status(row, (row["inci_a"], row["inci_b"]), excluded),
            **self.source(row["paper_id"]),
        }


def save(library: Library, name: str, rows: list[dict]) -> None:
    require(rows, ("저장할 행이 없음", name))
    write(library.path(name), rows, list(rows[0]), bom=True)


def main() -> None:
    library = library_from_args("모은 논문에서 후보 문장 추출")
    out = paths()["OUT"]
    papers = library.papers(rd(os.path.join(out, "papers.csv")))
    rules = IngredientRules.from_rows(rules_table("paper_ingredient_rules.csv"))
    results = extract_all(library, list(papers.values()), rules)

    report = Report(papers, rules, rd(os.path.join(out, "ingredients.csv")))
    paper_rows, efficacy, combos, excluded = [], [], [], []
    for result in results:
        reason = excluded_reason(result)
        paper_row = report.paper_row(result, reason)
        paper_rows.append(paper_row)
        efficacy += [report.efficacy_row(r, bool(reason)) for r in result["efficacy"]]
        combos += [report.combo_row(r, bool(reason)) for r in result["combos"]]
        if reason or not result["has_body"]:
            excluded.append(
                {
                    **{"paper_id": paper_row["paper_id"], "제목": paper_row["제목"]},
                    "이유": reason or "본문 XML 없음(초록만 확인)",
                    **{"본문 라이선스": result["body_license"], "링크": paper_row["링크"]},
                }
            )
    save(library, PAPER_LIST, paper_rows)
    save(library, EFFICACY_LIST, efficacy)
    save(library, COMBO_LIST, combos)
    save(library, EXCLUDED_LIST, excluded)
    print(f"논문 {len(paper_rows)} · 효능 문장 행 {len(efficacy)} · 조합 문장 행 {len(combos)}")
    print("조합 구분", dict(relation_counts(results)))


if __name__ == "__main__":
    main()
