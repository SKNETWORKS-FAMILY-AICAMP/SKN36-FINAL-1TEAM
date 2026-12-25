"""논문 본문·초록 → 검색용 조각(rag_chunks)과 근거 문장 연결

  python -X utf8 30_rag_chunks.py --data-dir <데이터 폴더> --out-dir <결과 폴더> [--max-chars 1000]

읽는 것: 원본데이터/논문/, <결과 폴더>의 papers·ingredients·ingredient_aliases와
        Neo4j용/evidence_neo4j
만드는 것: <결과 폴더>/RAG/<최대 글자 수>/ 의 CSV 3개. 벡터는 embed_chunks.py가 만든다.
"""

import argparse
import json
import os
import sys
import xml.etree.ElementTree as ET
from collections import Counter, defaultdict

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from _common import paths, rd, require, write
from _rag_labels import (
    CONCENTRATION,
    MAX_OTHER_CHUNKS,
    UNKNOWN,
    ChunkKey,
    IngredientMatcher,
    PaperTraits,
    chunk_subject,
    link_sentence,
    paper_traits,
)
from _rag_settings import (
    ABSTRACT_LISTS,
    ABSTRACT_RECORDS,
    CHUNKS_FILE,
    DEFAULT_MAX_CHARS,
    INGREDIENT_NAMES,
    LINKS_FILE,
    PAPERS_FILE,
    XML_FOLDERS,
    rag_folder,
)
from _rag_split import pack_blocks
from _rag_text import (
    FROM_XML,
    PaperText,
    index_xml,
    read_abstract,
    read_xml,
    text_key,
)

OFF_TOPIC = "피부·화장품 낱말 없음(확인 필요)"
# 벡터는 여기 넣지 않는다(embed_chunks.py가 따로 저장하고 Neo4j에 넣을 때 합친다)
CHUNK_COLUMNS = (
    "chunk_id paper_id title year license url chunk_order section section_title content "
    "char_count content_basis ingredient_ids ingredient_ids_broad test_subject subject_basis "
    "has_concentration evidence_keys topic_check"
).split()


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


def read_papers(papers: list[dict], folder: str) -> dict[str, PaperText]:
    """{논문 번호: 문단}. 본문 XML이 있으면 본문을, 없으면 초록을 쓴다."""
    xml_paths = index_xml([os.path.join(folder, name) for name in XML_FOLDERS])
    abstracts = read_abstracts(papers, folder)
    texts = {}
    for paper in papers:
        paper_id = paper["paper_id"]
        if paper_id in xml_paths:
            texts[paper_id] = read_xml(ET.parse(xml_paths[paper_id]).getroot())
        else:
            texts[paper_id] = read_abstract(abstracts.get(paper_id, ""))
    return texts


def make_chunks(papers: list[dict], texts: dict[str, PaperText], max_chars: int) -> list[dict]:
    chunks = []
    for paper in papers:
        text = texts[paper["paper_id"]]
        for order, block in enumerate(pack_blocks(text.blocks, max_chars), 1):
            chunks.append(
                {
                    "chunk_id": f"{paper['paper_id']}-{order:03d}",
                    "paper_id": paper["paper_id"],
                    "content": block.text,
                    "title": paper["title"],
                    "chunk_order": order,
                    "section": block.section,
                    "section_title": block.title,
                    "content_basis": text.source,
                    "license": paper["license"],
                    "url": paper["url"],
                    "year": paper["year"],
                    "char_count": len(block.text),
                }
            )
    return chunks


def link_evidence(
    evidence: list[dict], papers: list[dict], by_paper: dict[str, list[dict]]
) -> list[dict]:
    keys = {
        paper_id: [ChunkKey(c["chunk_id"], c["section"], text_key(c["content"])) for c in chunks]
        for paper_id, chunks in by_paper.items()
    }
    title_keys = {paper["paper_id"]: text_key(paper["title"]) for paper in papers}
    links = []
    for row in evidence:
        paper_id = row["paper_id"]
        link_type, found = link_sentence(
            row["sentence"], keys.get(paper_id, []), title_keys.get(paper_id, "")
        )
        others = found[1 : 1 + MAX_OTHER_CHUNKS]
        links.append(
            {
                "evidence_key": row["evidence_key"],
                "paper_id": paper_id,
                "chunk_id": found[0].chunk_id if found else "",
                "other_chunk_ids": ";".join(chunk.chunk_id for chunk in others),
                "link_type": link_type,
                "chunk_section": found[0].section if found else "",
            }
        )
    return links


def read_traits(papers: list[dict], by_paper: dict[str, list[dict]]) -> dict[str, PaperTraits]:
    traits = {}
    for paper in papers:
        text_by_section: dict[str, list[str]] = defaultdict(list)
        for chunk in by_paper.get(paper["paper_id"], []):
            text_by_section[chunk["section"]].append(chunk["content"])
        traits[paper["paper_id"]] = paper_traits(
            paper["title"],
            " ".join(text_by_section["초록"]),
            " ".join(text_by_section["방법"]),
        )
    return traits


def add_labels(
    chunks: list[dict],
    links: list[dict],
    evidence: list[dict],
    traits: dict[str, PaperTraits],
    matcher: IngredientMatcher,
) -> None:
    """조각마다 성분·시험 대상·농도·근거 번호를 채운다."""
    subject_of = {row["evidence_key"]: row["test_subject"] for row in evidence}
    evidence_of: dict[str, list[str]] = defaultdict(list)
    for link in links:
        if link["chunk_id"]:
            evidence_of[link["chunk_id"]].append(link["evidence_key"])
    for chunk in chunks:
        trait = traits[chunk["paper_id"]]
        evidence_keys = evidence_of.get(chunk["chunk_id"], [])
        subjects = {subject_of[key] for key in evidence_keys} - {UNKNOWN, ""}
        exact, broad = matcher.find(chunk["content"])
        subject, basis = chunk_subject(chunk["content"], chunk["section"], trait, subjects)
        chunk.update(
            {
                "ingredient_ids": ";".join(exact),
                "ingredient_ids_broad": ";".join(broad),
                "test_subject": subject,
                "subject_basis": basis,
                "has_concentration": str(bool(CONCENTRATION.search(chunk["content"]))).lower(),
                "evidence_keys": ";".join(evidence_keys),
                "topic_check": "" if trait.skin_words else OFF_TOPIC,
            }
        )


def check_papers(
    papers: list[dict],
    texts: dict[str, PaperText],
    by_paper: dict[str, list[dict]],
    traits: dict[str, PaperTraits],
    evidence: list[dict],
) -> list[dict]:
    """논문별 조각 수와 뺀 것. 본문이 실제로 있는지도 papers.csv와 견준다."""
    evidence_count = Counter(row["paper_id"] for row in evidence)
    rows = []
    for paper in papers:
        paper_id = paper["paper_id"]
        text = texts[paper_id]
        has_body = text.source == FROM_XML and bool(text.blocks)
        rows.append(
            {
                "paper_id": paper_id,
                "title": paper["title"],
                "바탕": text.source,
                "조각수": len(by_paper.get(paper_id, [])),
                "근거문장수": evidence_count[paper_id],
                "종설": traits[paper_id].is_review,
                "시험대상": "+".join(traits[paper_id].subjects) or UNKNOWN,
                "피부낱말수": traits[paper_id].skin_words,
                "뺀_중복문단": text.duplicates,
                "뺀_짧은조각": text.too_short,
                "뺀_상투문단": text.boilerplate,
                "뺀_뒷부분구역": "; ".join(text.dropped_sections),
                "has_fulltext_지금값": paper["has_fulltext"],
                "has_fulltext_실제": str(has_body).lower(),
            }
        )
    return rows


def known_ingredients(ingredients: list[dict], evidence: list[dict]) -> set[str]:
    """근거·효능이 있거나 핵심인 성분"""
    known = {r["ingredient_id"] for r in ingredients if r["is_core"] == "true" or r["effect_codes"]}
    for row in evidence:
        known |= {row["ingredient_id"], row["ingredient_b"]} - {""}
    return known


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--max-chars", type=int, default=DEFAULT_MAX_CHARS)
    args, _ = parser.parse_known_args()  # --data-dir·--out-dir은 _common.paths()가 읽는다
    folders = paths()
    papers = rd(os.path.join(folders["OUT"], "papers.csv"))
    ingredients = rd(os.path.join(folders["OUT"], "ingredients.csv"))
    aliases = rd(os.path.join(folders["OUT"], "ingredient_aliases.csv"))
    evidence = rd(os.path.join(folders["OUT"], "Neo4j용", "evidence_neo4j.csv"))
    name_rules = rd(INGREDIENT_NAMES)
    ingredient_ids = {row["ingredient_id"] for row in ingredients}
    unknown = {r["ingredient_id"] for r in name_rules if r["ingredient_id"]} - ingredient_ids
    require(not unknown, ("rag_ingredient_names.csv에 없는 성분 번호", unknown))

    texts = read_papers(papers, os.path.join(folders["RAW"], "논문"))
    chunks = make_chunks(papers, texts, args.max_chars)
    by_paper: dict[str, list[dict]] = defaultdict(list)
    for chunk in chunks:
        by_paper[chunk["paper_id"]].append(chunk)
    links = link_evidence(evidence, papers, by_paper)
    traits = read_traits(papers, by_paper)
    matcher = IngredientMatcher(aliases, name_rules, known_ingredients(ingredients, evidence))
    add_labels(chunks, links, evidence, traits, matcher)

    out = rag_folder(folders["OUT"], args.max_chars)
    os.makedirs(out, exist_ok=True)
    write(os.path.join(out, CHUNKS_FILE), chunks, CHUNK_COLUMNS, bom=True)
    write(os.path.join(out, LINKS_FILE), links, list(links[0]), bom=True)
    paper_rows = check_papers(papers, texts, by_paper, traits, evidence)
    write(os.path.join(out, PAPERS_FILE), paper_rows, list(paper_rows[0]), bom=True)
    print(f"조각 {len(chunks)} · 논문 {len(by_paper)}/{len(papers)} · 최대 {args.max_chars}자")
    print("바탕", dict(Counter(row["바탕"] for row in paper_rows)))
    print(
        "시험 대상",
        dict(Counter(chunk["test_subject"] for chunk in chunks).most_common()),
    )
    print("근거 문장", dict(Counter(link["link_type"] for link in links).most_common()))


if __name__ == "__main__":
    main()
