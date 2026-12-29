"""논문 검색 → 목록 저장 → 본문 XML 받기. 이미 받은 본문은 다시 받지 않는다.

입력: paper_search_terms.csv(대상 성분과 검색어)
출력: 원본데이터/논문/<수집 폴더>/검색결과.json · 본문/<PMCID>.xml · 본문_실패목록.tsv
기준: 논문 기간(_common.PAPER_YEARS), 공개 논문, CC BY·CC0, 프리프린트 제외
"""

import json
import os
from collections import defaultdict
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from itertools import batched

from _common import PAPER_YEARS, require
from _paper_api import (
    BODY_BATCH_SIZE,
    BODY_HOST,
    BODY_INTERVAL_SECONDS,
    SEARCH_HOST,
    SEARCH_INTERVAL_SECONDS,
    ApiClient,
    fetch_bodies,
    search,
)
from _paper_library import (
    FAILED_FILE,
    SEARCH_FILE,
    Library,
    is_target,
    library_from_args,
    rules_table,
)

SEARCH_WORKERS = 4
BODY_WORKERS = 3
SKIN = (
    "skin cosmetic cosmetics cosmeceutical topical dermal keratinocytes fibroblasts melanocytes "
    "acne melasma"
).split()
EFFECT = [
    *("hydration", "moisturizing", "moisturizer", "skin barrier", "soothing", "anti-inflammatory"),
    *("antioxidant", "oxidative stress", "hyperpigmentation", "melanogenesis", "melanin"),
    *("tyrosinase", "whitening", "brightening", "wrinkle", "wrinkles", "elasticity", "photoaging"),
    *("anti-aging", "collagen", "sebum", "acne", "erythema", "exfoliation", "peeling"),
    *("irritation", "penetration"),
]
PRODUCT = [
    *("cosmetic", "cosmetics", "cosmeceutical", "topical", "skincare", "skin care"),
    *("moisturizer", "cream", "serum formulation", "dermocosmetic"),
]
OPEN_PAPERS = 'OPEN_ACCESS:y AND IN_EPMC:y AND NOT SRC:PPR AND (LICENSE:"cc by" OR LICENSE:"cc0")'
CONDITIONS = f"PUB_YEAR:[{PAPER_YEARS[0]} TO {PAPER_YEARS[1]}] AND {OPEN_PAPERS}"


def in_title_or_abstract(words: list[str]) -> str:
    return "(" + " OR ".join(f'TITLE:"{w}" OR ABSTRACT:"{w}"' for w in words) + ")"


def anywhere(words: list[str]) -> str:
    return "(" + " OR ".join(f'"{w}"' for w in words) + ")"


def build_query(terms: dict[str, list[str]], conditions: str = CONDITIONS) -> str:
    """성분 하나의 검색식. 조건을 OR로 묶어 같은 논문을 두 번 받지 않는다

    전용: 제목·초록에 성분과 피부, 또는 본문에 성분이 있고 제목·초록에 피부와 효능
    일반(글리세린·당류처럼 어디에나 나오는 이름): 제목·초록에 성분·화장품·피부가 모두 있을 때만
    본문까지: 이름이 드물어 본문에 나온 것까지 넓게
    """
    skin = in_title_or_abstract(SKIN)
    parts = []
    if names := terms.get("전용"):
        parts.append(
            f"({in_title_or_abstract(names)} AND ({skin} OR (skin AND (cosmetic OR topical))))"
        )
        parts.append(f"({anywhere(names)} AND {skin} AND {in_title_or_abstract(EFFECT)})")
    if names := terms.get("일반"):
        product = in_title_or_abstract(PRODUCT)
        parts.append(
            f"({in_title_or_abstract(names)} AND {product} AND {in_title_or_abstract(['skin'])})"
        )
    if names := terms.get("본문까지"):
        parts.append(f"({anywhere(names)} AND {skin})")
    require(parts, ("검색어가 없는 성분", terms))
    return f"({' OR '.join(parts)}) AND {conditions}"


def queries(rows: list[dict], conditions: str = CONDITIONS) -> dict[str, str]:
    """{대상 성분: 검색식}"""
    terms: dict[str, dict[str, list[str]]] = defaultdict(lambda: defaultdict(list))
    for row in rows:
        terms[row["target_inci"]][row["search_scope"]].append(row["term"])
    return {inci: build_query(by_scope, conditions) for inci, by_scope in terms.items()}


def search_all(
    targets: dict[str, str], is_wanted: Callable[[str, str], bool] = is_target
) -> list[dict]:
    """성분별 결과를 합치고 같은 논문은 하나로. 하나라도 실패하면 멈춘다(빠진 채 저장하지 않게)"""
    papers: dict[str, dict] = {}
    with (
        ApiClient(SEARCH_HOST, SEARCH_INTERVAL_SECONDS) as client,
        ThreadPoolExecutor(SEARCH_WORKERS) as pool,
    ):
        for found in pool.map(lambda query: list(search(client, query)), targets.values()):
            for paper in found:
                if paper["paper_id"] and is_wanted(paper["license"], paper["year"]):
                    papers.setdefault(paper["paper_id"], paper)
    return list(papers.values())


def download(library: Library, paper_ids: list[str]) -> tuple[int, dict[str, str]]:
    """없는 본문만 받아 저장한다. (받은 수, {못 받은 논문: 이유})"""
    os.makedirs(library.xml_dir, exist_ok=True)
    missing = [pid for pid in paper_ids if pid not in library.xml_paths]
    batches = [list(batch) for batch in batched(missing, BODY_BATCH_SIZE)]
    saved, failed = 0, {}
    with (
        ApiClient(BODY_HOST, BODY_INTERVAL_SECONDS) as client,
        ThreadPoolExecutor(BODY_WORKERS) as pool,
    ):
        for bodies, errors in pool.map(lambda ids: fetch_bodies(client, ids), batches):
            for pid, xml in bodies.items():
                save_text(os.path.join(library.xml_dir, f"{pid}.xml"), xml)
            saved += len(bodies)
            failed.update(errors)
            print(f"본문 {saved}편 받음 · 실패 {len(failed)}", flush=True)
    return saved, failed


def save_text(path: str, text: str) -> None:
    """쓰다가 멈춰도 반쪽 파일이 남지 않게 임시 이름으로 쓴 뒤 바꾼다"""
    with open(path + ".tmp", "w", encoding="utf-8") as f:
        f.write(text)
    os.replace(path + ".tmp", path)


def main() -> None:
    library = library_from_args("논문 검색과 본문 수집")
    os.makedirs(library.folder, exist_ok=True)
    papers = search_all(queries(rules_table("paper_search_terms.csv")))
    save_text(library.path(SEARCH_FILE), json.dumps(papers, ensure_ascii=False))
    saved, failed = download(library, [p["paper_id"] for p in papers])
    save_text(library.path(FAILED_FILE), "".join(f"{pid}\t{why}\n" for pid, why in failed.items()))
    print(f"논문 {len(papers)} · 새 본문 {saved} · 본문 실패 {len(failed)}")


if __name__ == "__main__":
    main()
