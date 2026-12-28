"""논문 조각을 원문 XML과 다시 견준다: 무작위 조각, 빠진 문단, 중복, 못 찾은 근거 문장의 위치

  python -X utf8 check_rag_chunks.py --data-dir <데이터 폴더> [--max-chars 1000]

읽는 것: 30번이 만든 rag_chunks.csv·evidence_chunk_link.csv, 원본 XML
만드는 것: 같은 폴더의 unlinked.csv. 빠진 문단과 다른 조각은 화면에 모두 적는다.
"""

import argparse
import os
import random
import sys
import xml.etree.ElementTree as ET
from collections import Counter, defaultdict
from dataclasses import dataclass, field

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from _common import paths, rd, require, write
from _rag_labels import NOT_FOUND
from _rag_settings import (
    CHUNKS_FILE,
    DEFAULT_MAX_CHARS,
    LINKS_FILE,
    NO_TEXT_PAPERS,
    SAMPLE_SEED,
    SAMPLE_SIZE,
    UNLINKED_FILE,
    rag_folder,
)
from _rag_sources import find_xml, read_abstracts
from _rag_text import (
    BACK_SECTION,
    MIN_BLOCK_KEY,
    SKIPPED_TAGS,
    is_boilerplate,
    local_name,
    paragraph_text,
    parse_xml,
    read_abstract,
    section_kind,
    section_title,
    split_sentences,
    squeeze,
    text_key,
)

EDGE_KEY = 60  # 문단 안 표·수식 때문에 통째로는 다를 수 있어 앞뒤 글자만 본다
PREVIEW = 120
# 표 안의 설명글은 표로 본다(위에 있는 자리가 먼저)
ZONES = (
    ("표", frozenset({"table-wrap", "table", "td", "th"})),
    ("그림 설명", frozenset({"fig", "fig-group", "caption"})),
)
ZONE_TAGS = frozenset({"td", "th", "caption", "fn"})
NOTE_ZONE, BACK_ZONE = "각주·약어·부록", "뒷부분 구역"
OTHER_WORDING, NOT_IN_SOURCE = "본문 안(다른 표기)", "원문에 없음"


@dataclass
class SourceText:
    """원문에서 조각 코드와 다른 방법으로 다시 모은 글자"""

    whole: str
    paragraphs: list[tuple[str, ET.Element]] = field(default_factory=list)
    zones: dict[str, str] = field(default_factory=dict)


def section_titles(ancestors: list[ET.Element]) -> list[str]:
    return [section_title(node) for node in ancestors if local_name(node) == "sec"]


def zone_of(ancestors: list[ET.Element]) -> str:
    """본문이 아닌 자리의 이름. 본문이면 빈 글자"""
    names = {local_name(node) for node in ancestors}
    for zone, tags in ZONES:
        if names & tags:
            return zone
    if names & SKIPPED_TAGS:
        return NOTE_ZONE
    in_back = any(BACK_SECTION.match(title) for title in section_titles(ancestors))
    return BACK_ZONE if in_back else ""


def read_source(root: ET.Element, listed_abstract: str = "") -> SourceText:
    listed = " ".join(block.text for block in read_abstract(listed_abstract).blocks)
    source = SourceText(whole=text_key("".join(root.itertext())) + text_key(listed))
    zones: dict[str, list[str]] = defaultdict(list)

    def visit(node: ET.Element, ancestors: list[ET.Element]) -> None:
        name = local_name(node)
        if name == "p":
            zone = zone_of(ancestors)
            if zone:
                zones[zone].append(text_key("".join(node.itertext())))
            elif len(text_key("".join(node.itertext()))) >= MIN_BLOCK_KEY:
                source.paragraphs.append((section_kind(section_titles(ancestors)), node))
            return  # 문단 안의 문단은 바깥 문단에 들어 있다
        for child in node:
            visit(child, [*ancestors, node])

    body = root.find(".//body")
    if body is not None:
        visit(body, [])
    for node in root.iter():
        if local_name(node) in ZONE_TAGS:
            zones[zone_of([node])].append(text_key("".join(node.itertext())))
    source.zones = {name: "".join(parts) for name, parts in zones.items()}
    return source


def missing_paragraphs(source: SourceText, chunk_text: str) -> tuple[list[str], list[str]]:
    """조각에 없는 문단을 (일부러 뺀 상투 문단, 놓친 문단)으로 나눈다."""
    removed, missed = [], []
    for section, node in source.paragraphs:
        text = squeeze(paragraph_text(node))
        key = text_key(text)
        if key[:EDGE_KEY] in chunk_text and key[-EDGE_KEY:] in chunk_text:
            continue
        (removed if is_boilerplate(text, section) else missed).append(text[:PREVIEW])
    return removed, missed


def locate_sentence(sentence: str, source: SourceText) -> str:
    """조각에 없는 근거 문장이 원문 어디에 있는지"""
    key = text_key(sentence)
    middle = key[len(key) // 3 : 2 * len(key) // 3]
    for zone, text in source.zones.items():
        if key in text or middle in text:
            return zone
    return OTHER_WORDING if middle in source.whole else NOT_IN_SOURCE


def changed_sentences(content: str, source: SourceText) -> list[str]:
    """조각의 문장 중 원문에서 찾을 수 없는 것"""
    sentences = [s for paragraph in content.split("\n") for s in split_sentences(paragraph)]
    return [sentence for sentence in sentences if text_key(sentence) not in source.whole]


def find_duplicates(chunks: list[dict]) -> tuple[int, int]:
    """(같은 논문 안의 같은 내용, 여러 논문에 있는 같은 내용)의 종류 수"""
    papers_of: dict[str, list[str]] = defaultdict(list)
    for chunk in chunks:
        papers_of[text_key(chunk["content"])].append(chunk["paper_id"])
    same_paper = sum(len(ids) > len(set(ids)) for ids in papers_of.values())
    return same_paper, sum(len(set(ids)) > 1 for ids in papers_of.values())


def check_searchable(paper_ids: set[str], with_chunks: set[str]) -> None:
    """조각이 없어 검색되지 않는 논문은 NO_TEXT_PAPERS에 이유가 있어야 한다"""
    missing = paper_ids - with_chunks
    known = paper_ids & NO_TEXT_PAPERS.keys()
    require(missing <= known, ("이유 없이 검색되지 않는 논문", sorted(missing - known)))
    require(
        known <= missing, ("이제 검색되므로 NO_TEXT_PAPERS에서 뺄 논문", sorted(known - missing))
    )


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--max-chars", type=int, default=DEFAULT_MAX_CHARS)
    args, _ = parser.parse_known_args()
    folders = paths()
    out = rag_folder(folders["OUT"], args.max_chars)
    chunks = rd(os.path.join(out, CHUNKS_FILE))
    evidence = rd(os.path.join(folders["OUT"], "Neo4j용", "evidence_neo4j.csv"))
    sentence_of = {row["evidence_key"]: row["sentence"] for row in evidence}
    lost_links: dict[str, list[str]] = defaultdict(list)
    for link in rd(os.path.join(out, LINKS_FILE)):
        if link["link_type"] == NOT_FOUND:
            lost_links[link["paper_id"]].append(link["evidence_key"])
    ids = [chunk["chunk_id"] for chunk in chunks]
    require(len(set(ids)) == len(ids), "조각 번호가 겹침")
    require(all(chunk["content"].strip() for chunk in chunks), "빈 조각이 있음")
    sample = {c["chunk_id"] for c in random.Random(SAMPLE_SEED).sample(chunks, SAMPLE_SIZE)}
    by_paper: dict[str, list[dict]] = defaultdict(list)
    for chunk in chunks:
        by_paper[chunk["paper_id"]].append(chunk)

    papers_folder = os.path.join(folders["RAW"], "논문")
    papers = rd(os.path.join(folders["OUT"], "papers.csv"))
    check_searchable({paper["paper_id"] for paper in papers}, set(by_paper))
    xml_paths = find_xml(papers_folder)
    abstracts = read_abstracts(papers, papers_folder)
    paragraph_count = 0
    changed, removed, missed, unlinked = [], [], [], []
    no_source = 0
    for paper in papers:
        paper_id = paper["paper_id"]
        sampled = [chunk for chunk in by_paper[paper_id] if chunk["chunk_id"] in sample]
        if paper_id not in xml_paths:
            no_source += len(sampled)
            continue
        source = read_source(parse_xml(xml_paths[paper_id]), abstracts.get(paper_id, ""))
        chunk_text = "".join(text_key(chunk["content"]) for chunk in by_paper[paper_id])
        paragraph_count += len(source.paragraphs)
        paper_removed, paper_missed = missing_paragraphs(source, chunk_text)
        removed += paper_removed
        missed += [(paper_id, text) for text in paper_missed]
        changed += [
            (chunk["chunk_id"], sentence[:PREVIEW])
            for chunk in sampled
            for sentence in changed_sentences(chunk["content"], source)
        ]
        for key in lost_links[paper_id]:
            place = locate_sentence(sentence_of[key], source)
            unlinked.append(
                {
                    "evidence_key": key,
                    "paper_id": paper_id,
                    "원문_위치": place,
                    "sentence": sentence_of[key],
                }
            )
    write(
        os.path.join(out, UNLINKED_FILE),
        unlinked,
        ["evidence_key", "paper_id", "원문_위치", "sentence"],
        bom=True,
    )
    same_paper, other_paper = find_duplicates(chunks)
    print(
        f"무작위 {SAMPLE_SIZE}개 중 원문과 다른 조각 {len({c for c, _ in changed})}",
        changed,
    )
    print(f"원문 XML이 없어 견주지 못한 조각 {no_source}")
    print(f"본문 문단 {paragraph_count} · 일부러 뺀 상투 문단 {len(removed)}")
    print(f"놓친 문단 {len(missed)}", missed)
    print(f"같은 논문 안 같은 내용 {same_paper} · 다른 논문과 같은 내용 {other_paper}")
    print(
        "못 찾은 근거 문장",
        dict(Counter(row["원문_위치"] for row in unlinked).most_common()),
    )


if __name__ == "__main__":
    main()
