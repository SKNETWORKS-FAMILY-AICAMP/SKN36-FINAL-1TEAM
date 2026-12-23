"""논문 수집·추출 단계가 함께 쓰는 파일 위치와 논문 목록 읽기"""

import argparse
import csv
import json
import os
from collections.abc import Iterable
from functools import cached_property

from _common import YEARS, paths, rd
from _matching import paper_id

HERE = os.path.dirname(os.path.abspath(__file__))
COLLECTION = (
    "전체수집_2026-12-24"  # 원본데이터/논문/ 아래. 다시 수집하면 --collection으로 새 폴더를 준다
)
SEARCH_FILE = "검색결과.json"
FAILED_FILE = "본문_실패목록.tsv"
PAPER_LIST, EFFICACY_LIST, COMBO_LIST, EXCLUDED_LIST = (
    "1_논문목록.csv",
    "2_효능근거_전체.csv",
    "3_조합근거_전체.csv",
    "5_제외_실패목록.csv",
)
ADDED = "조합논문_추가_2026-12-23"
# 전체 수집 전에 모은 논문 목록(원본데이터/논문/ 기준). 앞 파일의 값을 먼저 쓴다
EARLIER_LISTS = (
    "combo_papers_pmc.csv",
    "epmc_exfoliation_papers.csv",
    "epmc_papers.csv",
    "pmc_ingredient_supplement_caffeine_cholesterol.csv",
    f"{ADDED}/combo_papers_added.csv",
    f"{ADDED}/ingredient_papers_added.csv",
)
TEAM_ADDED = "팀_추가"  # 팀이 본문만 넣은 논문. 위 목록 파일에는 없다
EARLIER_XML = ("fulltext_xml", f"{ADDED}/fulltext_xml", TEAM_ADDED)
ALLOWED_LICENSES = ("CC BY", "CC0")
AI_CHECKED = "AI 확인"  # 사람이 검수한 것과 구분한다


class Library:
    """원본데이터/논문 폴더. 논문마다 폴더를 다시 뒤지지 않게 본문 위치를 한 번만 모은다"""

    def __init__(self, papers_dir: str, collection: str = COLLECTION) -> None:
        self.papers_dir = papers_dir
        self.folder = os.path.join(papers_dir, collection)
        self.xml_dir = os.path.join(self.folder, "본문")

    def path(self, name: str) -> str:
        return os.path.join(self.folder, name)

    @cached_property
    def xml_paths(self) -> dict[str, str]:
        found: dict[str, str] = {}
        for folder in (self.xml_dir, *(os.path.join(self.papers_dir, d) for d in EARLIER_XML)):
            if not os.path.isdir(folder):
                continue
            for name in os.listdir(folder):
                if name.endswith(".xml"):
                    found.setdefault(name.removesuffix(".xml"), os.path.join(folder, name))
        return found

    def read_xml(self, pid: str) -> str:
        path = self.xml_paths.get(pid)
        if not path:
            return ""
        with open(path, encoding="utf-8", errors="ignore") as f:
            return f.read()

    def papers(self, accepted: Iterable[dict]) -> dict[str, dict]:
        """검색된 논문 + 정리 파일(papers.csv)의 논문. earlier=True는 전체 수집 전부터 쓰던 것"""
        with open(self.path(SEARCH_FILE), encoding="utf-8") as f:
            papers = {p["paper_id"]: {**p, "earlier": False} for p in json.load(f)}
        details: dict[str, dict] = {}
        for name in EARLIER_LISTS:
            for row in rd(os.path.join(self.papers_dir, name)):
                details.setdefault(paper_id(row["pmcid"], row["pmid"]), row)
        team_added = set(os.listdir(os.path.join(self.papers_dir, TEAM_ADDED)))
        for row in accepted:
            pid = row["paper_id"]
            if pid in papers:
                papers[pid]["earlier"] = pid in details or f"{pid}.xml" in team_added
                continue
            detail = details.get(pid, {})
            papers[pid] = {
                **{c: detail.get(c, "") for c in ("pmid", "journal", "pub_types", "abstract")},
                **{c: row[c] for c in ("paper_id", "doi", "year", "title", "authors")},
                "license": row["license"].lower(),
                "earlier": True,
            }
        return papers


def rules_table(name: str) -> list[dict]:
    """이 폴더에 함께 커밋하는 판단·검색어 표"""
    return rd(os.path.join(HERE, name))


def allow_long_fields() -> None:
    """초록이 csv 기본 한도(131,072자)를 넘는 행이 있다"""
    csv.field_size_limit(10**9)


def is_target(license_name: str, year: str) -> bool:
    """수집 기준: CC BY·CC0, 분석 기간 안"""
    in_period = year.isdigit() and YEARS[0] <= int(year) <= YEARS[1]
    return license_name.upper() in ALLOWED_LICENSES and in_period


def library_from_args(description: str) -> Library:
    """--data-dir·--out-dir는 _common이 읽는다. 여기서는 수집 폴더 이름만 더 받는다"""
    parser = argparse.ArgumentParser(description=description)
    parser.add_argument("--data-dir", help="원본데이터가 들어 있는 폴더(또는 FITCH_DATA_DIR)")
    parser.add_argument("--out-dir", help="정리 폴더(또는 FITCH_OUT_DIR)")
    parser.add_argument("--collection", default=COLLECTION, help="원본데이터/논문 아래 폴더 이름")
    args = parser.parse_args()
    allow_long_fields()
    return Library(os.path.join(paths()["RAW"], "논문"), args.collection)
