"""논문 본문 XML과 목록에 적힌 초록을 찾는다. 조각을 만드는 30번과 원문 검사가 함께 쓴다."""

import json
import os

from _common import rd
from _new_papers import body_folders
from _rag_settings import ABSTRACT_LISTS, ABSTRACT_RECORDS, XML_FOLDERS
from _rag_text import index_xml, text_key


def find_xml(folder: str) -> dict[str, str]:
    """{논문 번호: 본문 XML 경로}. folder는 원본데이터/논문"""
    return index_xml([*(os.path.join(folder, n) for n in XML_FOLDERS), *body_folders(folder)])


def record_key(row: dict) -> list[tuple[str, str]]:
    """논문을 찾을 이름표: 번호와 DOI가 먼저이고, 제목은 마지막"""
    pmid = (row.get("pmid") or "").strip()
    pairs = (
        ("id", (row.get("pmcid") or "").strip()),
        ("id", f"PMID{pmid}" if pmid else ""),
        ("doi", (row.get("doi") or "").strip().lower()),
        ("title", text_key(row.get("title"))),
    )
    return [pair for pair in pairs if pair[1]]


def read_abstracts(papers: list[dict], folder: str) -> dict[str, str]:
    """{논문 번호: 초록}. 이름표 하나가 논문 여러 편을 가리키면 그 이름표는 쓰지 않는다"""
    paper_of: dict[tuple[str, str], str] = {}
    shared = set()
    for paper in papers:
        names = (
            ("id", paper["paper_id"]),
            ("doi", paper.get("doi", "").lower()),
            ("title", text_key(paper["title"])),
        )
        for name in names:
            if name[1] and paper_of.setdefault(name, paper["paper_id"]) != paper["paper_id"]:
                shared.add(name)
    records = [row for name in ABSTRACT_LISTS for row in rd(os.path.join(folder, name))]
    for name in ABSTRACT_RECORDS:
        with open(os.path.join(folder, name), encoding="utf-8") as file:
            records += [json.loads(line) for line in file if line.strip()]
    abstracts: dict[str, str] = {}
    for row in records:
        found = [paper_of[k] for k in record_key(row) if k in paper_of and k not in shared]
        if row.get("abstract") and found:
            abstracts.setdefault(found[0], row["abstract"])
    return abstracts
