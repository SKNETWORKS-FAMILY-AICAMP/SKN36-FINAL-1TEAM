"""지난 실행 뒤에 나온 새 논문을 찾아 승인할 후보 문장 목록까지 만든다. DB에는 접속하지 않는다.

  python -X utf8 find_new_papers.py --data-dir <데이터 폴더> [--since YYYY-MM-DD]

읽는 것: paper_search_terms.csv 등 이 폴더의 판단 표, 정리 폴더의 papers.csv·ingredients.csv
만드는 것: 원본데이터/논문/새논문_자동/<실행일>/ 의 본문과 아래 목록
  승인할_후보.csv  직접 얻은 결과라 읽어 볼 문장. '승인' 칸은 사람이 채운다
  나머지_문장.csv  규칙으로 뒤로 뺀 문장과 이유
  새논문_목록.csv  찾은 논문과 쓸 수 없는 이유
  철회확인.csv     이미 쓰는 논문 가운데 철회됐거나 확인하지 못한 것
  후보_원문.json   후보의 원문 문장과 성분 번호. add_approved_papers.py가 읽는다
정리 폴더(전처리데이터)와 DB는 고치지 않는다. 승인한 문장은 add_approved_papers.py가 붙인다.
"""

import argparse
import html
import json
import os
from collections.abc import Iterable
from concurrent.futures import ThreadPoolExecutor
from datetime import date, timedelta
from itertools import batched

from _common import PAPER_YEARS, PAPERS_DIR, paths, rd, require, today, write
from _matching import doi_key
from _new_papers import (
    BODIES,
    COMBO,
    EFFICACY,
    JUDGED,
    REVIEW_FILE,
    RUNS,
    SOURCE_FILE,
    approved_papers,
    guess,
    paper_runs,
    read_json,
    run_approvals,
)
from _paper_api import SEARCH_HOST, SEARCH_INTERVAL_SECONDS, ApiClient, search
from _paper_extract import (
    DIRECT,
    HARMFUL,
    RELEVANT,
    SYNERGY,
    SYNERGY_UNSURE,
    TESTED_TOGETHER,
    UNKNOWN,
    IngredientRules,
)
from _paper_library import (
    ALLOWED_LICENSES,
    COLLECTION,
    FAILED_FILE,
    SEARCH_FILE,
    Library,
    allow_long_fields,
    rules_table,
)
from _paper_text import clean, sentence_key
from _snapshots import RECORD_FILE
from collect_papers import OPEN_PAPERS, SEARCH_WORKERS, download, queries, save_text, search_all
from extract_papers import NOT_READ, Report, excluded_reason, extract_all

REST_FILE, NEW_PAPERS_FILE, RETRACTION_FILE = (
    "나머지_문장.csv",
    "새논문_목록.csv",
    "철회확인.csv",
)
FIRST_SINCE = COLLECTION.rpartition("_")[2]  # 전체 수집을 한 날
# 논문이 먼저 등록되고 본문은 몇 주 뒤에 공개되기도 한다. 이만큼 겹쳐 찾고 이미 본 논문은 뺀다
OVERLAP_DAYS = 60
CHECK_BATCH_SIZE = 50
RETRACTED_TYPE = "retracted publication"
RETRACTED, NOT_FOUND = "철회됨", "확인 못 함(Europe PMC에서 찾지 못함)"

READ_TOPICS = (RELEVANT, UNKNOWN)
READ_RELATIONS = (SYNERGY, SYNERGY_UNSURE, HARMFUL, TESTED_TOGETHER)
FIRST, CHECK_FIRST = "1 먼저 볼 것", "2 주의할 점 있음"
FORMULA_START = ("=", "+", "-", "@")
COLUMNS = (
    "승인 메모 후보번호 순서 종류 INCI 한글명 INCI_B 한글명_B 문장 "
    f"{' '.join(JUDGED)} 참고 조합_구분 농도 문장_위치 배합 제목 연도 논문_기간 주제 링크 "
    "paper_id sentence_key ingredient_id ingredient_id_B"
).split()
REST_COLUMNS = ["뺀_이유", *COLUMNS[4:]]
SOURCE_COLUMNS = (
    "종류 INCI INCI_B 조합_구분 문장_위치 paper_id ingredient_id ingredient_id_B".split()
)


def is_new_target(license_name: str, year: str) -> bool:
    """수집 기준에서 끝 연도만 뺀다. 해가 바뀌어도 새 논문을 놓치지 않게"""
    return (
        license_name.upper() in ALLOWED_LICENSES and year.isdigit() and int(year) >= PAPER_YEARS[0]
    )


def date_condition(since: date, until: date) -> str:
    start = since - timedelta(days=OVERLAP_DAYS)
    return f"FIRST_IDATE:[{start} TO {until}] AND {OPEN_PAPERS}"


def last_until(runs: list[str]) -> date:
    ends = [read_json(os.path.join(folder, RECORD_FILE))["until"] for folder in runs]
    return date.fromisoformat(max(ends, default=FIRST_SINCE))


def known_papers(papers_dir: str, accepted: list[dict], runs: list[str]) -> tuple[set, set]:
    """이미 본 논문의 (번호, DOI). 지난 실행에서 본문을 못 받은 논문은 넣지 않아 다시 찾는다"""
    seen = [*accepted, *read_json(os.path.join(papers_dir, COLLECTION, SEARCH_FILE))]
    for folder in runs:
        bodies = set(os.listdir(os.path.join(folder, BODIES)))
        found = read_json(os.path.join(folder, SEARCH_FILE))
        seen += [paper for paper in found if f"{paper['paper_id']}.xml" in bodies]
    return {p["paper_id"] for p in seen}, {doi_key(p["doi"]) for p in seen if p["doi"]}


def only_new(papers: Iterable[dict], ids: set[str], dois: set[str]) -> list[dict]:
    return [p for p in papers if p["paper_id"] not in ids and doi_key(p["doi"]) not in dois]


def paper_query(paper: dict) -> str:
    """논문 한 편을 찾는 검색식"""
    pid, doi = paper["paper_id"], f'DOI:"{paper["doi"]}"'
    if pid.startswith("PMC"):  # PMC 번호 없이 등록된 논문이 있어 DOI로도 찾는다
        return f"PMCID:{pid} OR {doi}" if paper["doi"] else f"PMCID:{pid}"
    if pid.startswith("PMID"):
        return f"(EXT_ID:{pid.removeprefix('PMID')} AND SRC:MED)"
    return doi


def check_retractions(papers: list[dict]) -> list[dict]:
    """이미 쓰는 논문 가운데 철회된 것과 확인하지 못한 것"""
    batches = [" OR ".join(map(paper_query, batch)) for batch in batched(papers, CHECK_BATCH_SIZE)]
    with (
        ApiClient(SEARCH_HOST, SEARCH_INTERVAL_SECONDS) as client,
        ThreadPoolExecutor(SEARCH_WORKERS) as pool,
    ):
        answers = pool.map(lambda query: list(search(client, query)), batches)
        found = [paper for answer in answers for paper in answer]
    retracted: dict[str, bool] = {}
    for paper in found:
        is_retracted = RETRACTED_TYPE in paper["pub_types"].lower()
        names = (paper["paper_id"], f"PMID{paper['pmid']}", doi_key(paper["doi"]))
        for name in filter(None, names):
            retracted[name] = retracted.get(name, False) or is_retracted
    rows = []
    for paper in papers:
        names = [n for n in (paper["paper_id"], doi_key(paper["doi"])) if n in retracted]
        if names and not any(retracted[name] for name in names):
            continue
        row = {column: paper[column] for column in ("paper_id", "title", "doi", "url")}
        rows.append({"상태": RETRACTED if names else NOT_FOUND, **row})
    return sorted(rows, key=lambda row: row["상태"] != RETRACTED)


def rest_reason(row: dict, status: str, topic: str, excluded: str) -> str:
    """승인 목록에서 뺀 이유. 지난 수집에서 고른 효능 근거는 95%가 '직접 결과'였다"""
    if excluded:
        return excluded
    if status != NOT_READ:
        return status
    if topic not in READ_TOPICS:
        return f"주제: {topic}"
    if row["origin"] != DIRECT:
        return f"문장 성격: {row['origin']}"
    if "relation" in row and row["relation"] not in READ_RELATIONS:
        return f"조합 구분: {row['relation']}"
    return ""


def excel_text(text: str) -> str:
    """외부 글이 엑셀에서 수식으로 실행되지 않게 한다. sentence_key는 기호를 빼고 만들어 그대로다"""
    return f"'{text}" if text.startswith(FORMULA_START) else text


def title_text(title: str) -> str:
    """제목의 꾸밈 태그를 뗀다. 검색 결과에는 '&lt;i&gt;'처럼 바뀐 태그로 온다"""
    return excel_text(clean(html.unescape(title)))


def candidate(row: dict, listed: dict, topic: str) -> dict:
    """추출한 문장 한 줄 → 승인 목록의 열. listed는 성분 번호와 출처를 붙인 행(extract_papers)"""
    is_combo = "relation" in row
    names = {
        "INCI": listed["INCI A" if is_combo else "INCI"],
        "한글명": listed["한글명 A" if is_combo else "한글명"],
        "INCI_B": listed.get("INCI B", ""),
        "한글명_B": listed.get("한글명 B", ""),
        "ingredient_id": listed["id A" if is_combo else "ingredient_id"],
        "ingredient_id_B": listed.get("id B", ""),
    }
    note = row.get("note", "")
    in_period = int(listed["연도"]) <= PAPER_YEARS[1]
    return {
        **{"승인": "", "메모": "", "순서": CHECK_FIRST if note else FIRST},
        **{"종류": COMBO if is_combo else EFFICACY, **names, **guess(row)},
        **{"조합_구분": row.get("relation", ""), "농도": row["conc"], "참고": note},
        **{"문장_위치": row["section"], "문장": excel_text(row["sentence"])},
        **{"배합": excel_text(row.get("formula", "")), "제목": title_text(listed["제목"])},
        **{
            "연도": listed["연도"],
            "논문_기간": "안" if in_period else f"밖({PAPER_YEARS[1]}년 뒤)",
        },
        **{"주제": topic, "링크": listed["링크"], "paper_id": row["paper_id"]},
        **{"sentence_key": sentence_key(row["sentence"]), "원문": row["sentence"]},
    }


def split_candidates(results: list[dict], report: Report) -> tuple[list[dict], list[dict]]:
    """(승인할 후보, 나머지와 이유)"""
    review, rest = [], []
    for result in results:
        excluded = excluded_reason(result)
        pairs = [(row, report.efficacy_row(row, bool(excluded))) for row in result["efficacy"]]
        pairs += [(row, report.combo_row(row, bool(excluded))) for row in result["combos"]]
        for row, listed in pairs:
            made = candidate(row, listed, result["topic"])
            why = rest_reason(row, listed["사용 여부"], result["topic"], excluded)
            if why:
                rest.append({"뺀_이유": why, **{c: made[c] for c in REST_COLUMNS[1:]}})
            else:
                review.append(made)
    review.sort(key=lambda r: (r["순서"], r["종류"] != EFFICACY, r["INCI"], r["paper_id"]))
    for number, row in enumerate(review, 1):
        row["후보번호"] = f"C{number:03d}"
    return review, rest


def sources_of(review: list[dict]) -> dict[str, dict]:
    """{후보번호: 엑셀이 바꾸면 안 되는 값}"""
    return {
        row["후보번호"]: {**{c: row[c] for c in SOURCE_COLUMNS}, "문장": row["원문"]}
        for row in review
    }


def papers_in_use(runs: list[str], accepted: list[dict]) -> list[dict]:
    """정리 폴더의 논문과 지난 배치에서 승인한 논문. 승인한 뒤에 철회된 것도 알 수 있게 함께 본다

    승인 칸에 고칠 곳이 있어도 찾기는 멈추지 않는다. 고칠 곳은 add_approved_papers.py가 알린다"""
    listed = {paper["paper_id"] for paper in accepted}
    approvals = [approval for folder in runs for approval in run_approvals(folder)[0]]
    added = approved_papers(approvals).values()
    return [*accepted, *(paper for paper in added if paper["paper_id"] not in listed)]


def paper_rows(papers: list[dict], results: list[dict], failed: dict, report: Report) -> list[dict]:
    """찾은 논문 전부. 본문을 못 받은 논문도 이유와 함께 적는다"""
    by_id = {result["paper_id"]: result for result in results}
    rows = []
    for paper in papers:
        pid = paper["paper_id"]
        result = by_id.get(pid)
        why = excluded_reason(result) if result else f"본문 없음, 다음에 다시 찾음({failed[pid]})"
        rows.append(
            {
                **{"paper_id": pid, "제목": title_text(paper["title"]), "연도": paper["year"]},
                **{"학술지": paper["journal"], "주제": result["topic"] if result else ""},
                **{"종설": "예" if result and result["is_review"] else "", "제외_이유": why},
                "링크": report.source(pid)["링크"],
            }
        )
    return rows


def start_folder(runs_dir: str) -> str:
    """오늘 폴더. 마친 실행이면 멈춘다(사람이 채운 승인 칸을 덮어쓰지 않게)"""
    folder = os.path.join(runs_dir, today)
    done = os.path.exists(os.path.join(folder, RECORD_FILE))
    require(not done, f"오늘 실행을 이미 마쳤습니다: {folder}")
    os.makedirs(os.path.join(folder, BODIES), exist_ok=True)
    return folder


def run(papers_dir: str, accepted: list[dict], ingredients: list[dict], since: str | None) -> dict:
    runs_dir = os.path.join(papers_dir, RUNS)
    runs = paper_runs(papers_dir)
    in_use = papers_in_use(runs, accepted)
    folder = start_folder(runs_dir)
    library = Library(papers_dir, os.path.join(RUNS, today))
    start = date.fromisoformat(since) if since else last_until(runs)
    until = date.fromisoformat(today)
    require(start <= until, f"시작일이 오늘보다 뒤입니다: {start}")

    print(f"새 논문 찾기: {start} 뒤에 등록된 것({OVERLAP_DAYS}일 겹쳐 찾음)", flush=True)
    targets = queries(rules_table("paper_search_terms.csv"), date_condition(start, until))
    found = search_all(targets, is_new_target)
    papers = only_new(found, *known_papers(papers_dir, accepted, runs))
    print(f"찾은 논문 {len(found)} · 처음 보는 논문 {len(papers)}", flush=True)
    save_text(library.path(SEARCH_FILE), json.dumps(papers, ensure_ascii=False))
    _, failed = download(library, [p["paper_id"] for p in papers])
    save_text(library.path(FAILED_FILE), "".join(f"{pid}\t{why}\n" for pid, why in failed.items()))

    rules = IngredientRules.from_rows(rules_table("paper_ingredient_rules.csv"))
    fresh = Library(papers_dir, os.path.join(RUNS, today))  # 방금 받은 본문까지 다시 모은다
    with_body = [p for p in papers if p["paper_id"] not in failed]
    results = extract_all(fresh, with_body, rules) if with_body else []
    report = Report({p["paper_id"]: {**p, "earlier": False} for p in papers}, rules, ingredients)
    review, rest = split_candidates(results, report)
    listed = paper_rows(papers, results, failed, report)
    print(f"이미 쓰는 논문 {len(in_use)}편의 철회 여부 확인", flush=True)
    retractions = check_retractions(in_use)

    paper_columns = "paper_id 제목 연도 학술지 주제 종설 제외_이유 링크".split()
    write(library.path(REVIEW_FILE), review, COLUMNS, bom=True, extrasaction="ignore")
    save_text(
        library.path(SOURCE_FILE), json.dumps(sources_of(review), ensure_ascii=False, indent=1)
    )
    write(library.path(REST_FILE), rest, REST_COLUMNS, bom=True)
    write(library.path(NEW_PAPERS_FILE), listed, paper_columns, bom=True)
    write(
        library.path(RETRACTION_FILE), retractions, "상태 paper_id title doi url".split(), bom=True
    )
    record = {
        **{"since": str(start), "until": str(until), "찾은 논문": len(found)},
        **{"처음 보는 논문": len(papers), "본문 못 받음": len(failed)},
        **{"승인할 후보": len(review), "나머지 문장": len(rest)},
        "철회된 논문": sum(row["상태"] == RETRACTED for row in retractions),
        "철회 확인 못 함": sum(row["상태"] == NOT_FOUND for row in retractions),
    }
    # 맨 마지막에 쓴다. 이 파일이 없으면 다음 실행이 이 논문들을 다시 찾는다
    save_text(library.path(RECORD_FILE), json.dumps(record, ensure_ascii=False, indent=1))
    print(f"저장: {folder}")
    return record


def main() -> None:
    parser = argparse.ArgumentParser(description="새 논문 찾기 → 승인할 후보 목록(DB 사용 안 함)")
    parser.add_argument("--data-dir", help="원본데이터가 들어 있는 폴더(또는 FITCH_DATA_DIR)")
    parser.add_argument("--out-dir", help="정리 폴더(또는 FITCH_OUT_DIR). 읽기만 한다")
    parser.add_argument("--since", help="이날 뒤의 논문부터(없으면 지난 실행일)")
    args = parser.parse_args()
    allow_long_fields()
    folders = paths()
    accepted = rd(os.path.join(folders["OUT"], "papers.csv"))
    ingredients = rd(os.path.join(folders["OUT"], "ingredients.csv"))
    record = run(os.path.join(folders["RAW"], PAPERS_DIR), accepted, ingredients, args.since)
    print(" · ".join(f"{name} {value}" for name, value in record.items()))


if __name__ == "__main__":
    main()
