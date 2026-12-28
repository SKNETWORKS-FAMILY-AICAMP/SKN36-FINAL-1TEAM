"""Portable read-only checks for the integrated handover (Python standard library only)."""

import argparse
import csv
import hashlib
import html
import json
import re
import unicodedata
import xml.etree.ElementTree as ET
from pathlib import Path

from data.pipelines.preprocessing._matching import PAPER_ID

PAPER_ID_MAX = 20  # papers.paper_id 열의 길이(VARCHAR(20))


def contract_id(value):
    """전처리와 같은 논문 번호 형식(PMC·PMID·DOI)인지"""
    return bool(PAPER_ID.fullmatch(value)) and len(value) <= PAPER_ID_MAX


def csv_rows(path):
    with path.open(encoding="utf-8-sig", newline="") as stream:
        return list(csv.DictReader(stream))


def jsonl(path):
    return [json.loads(s) for s in path.read_text(encoding="utf8").splitlines() if s.strip()]


def sha(path):
    h = hashlib.sha256()
    with path.open("rb") as stream:
        for part in iter(lambda: stream.read(1024 * 1024), b""):
            h.update(part)
    return h.hexdigest()


def norm(text):
    return re.sub(r"\s+", " ", html.unescape(unicodedata.normalize("NFC", text))).strip()


def verify(root, check_manifest=True):
    root = Path(root).resolve()
    checks = {}
    inventory = csv_rows(root / "01_성분논문/paper_inventory_all_records.csv")
    master = csv_rows(root / "01_성분논문/papers.csv")
    readiness = csv_rows(root / "01_성분논문/paper_readiness.csv")
    held = csv_rows(root / "10_보류자료/papers_held.csv")
    excluding = csv_rows(root / "01_성분논문/papers_excluding_explicit_holds.csv")
    held_ids = {r["record_id"] for r in held}
    checks["inventory_unique_record_IDs"] = len({r["record_id"] for r in inventory}) == len(
        inventory
    )
    checks["master_ID_contract"] = all(contract_id(r["paper_id"]) for r in master)
    checks["paper_inventory_matches_readiness"] = {r["record_id"] for r in inventory} == {
        r["record_id"] for r in readiness
    }
    checks["held_and_excluded_inventory_partition"] = not held_ids & {
        r["paper_id"] for r in excluding
    } and held_ids | {r["paper_id"] for r in excluding} == {r["record_id"] for r in inventory}
    raw_manifest = csv_rows(root / "07_출처검증/retained_fulltext_manifest.csv")
    trees = {}
    for row in raw_manifest:
        path = (root / row["file"]).resolve()
        if not path.is_relative_to(root) or not path.is_file() or sha(path) != row["sha256"]:
            raise ValueError("Raw source hash/path mismatch: " + row["paper_id"])
        trees[row["paper_id"]] = ET.parse(path).getroot()
    checks["raw_manifest_paths_and_hashes"] = True
    active = jsonl(root / "06_문헌정제/clean_blocks.jsonl")
    held_blocks = jsonl(root / "10_보류자료/held_clean_blocks.jsonl")
    blocks = active + held_blocks
    checks["serialized_active_held_block_partition"] = (
        not {r["block_id"] for r in active} & {r["block_id"] for r in held_blocks}
        and all(b["paper_id"] not in held_ids for b in active)
        and all(b["paper_id"] in held_ids for b in held_blocks)
    )
    checks["blocks_reference_packaged_raw_sources"] = all(b["paper_id"] in trees for b in blocks)
    table_checks = 0
    for block in blocks:
        tree, loc = trees[block["paper_id"]], block["source_locator"]
        text = None
        if loc.startswith("BioC/"):
            index = int(re.search(r"passage\[(\d+)\]", loc).group(1)) - 1
            text = norm(tree.findall(".//passage")[index].findtext("text", ""))
        elif block["block_type"] in ("paragraph", "table_note"):
            index = int(re.search(r"\[(\d+)\]", loc).group(1)) - 1
            elements = (
                tree.findall(".//front/article-meta/abstract//p")
                if "/front/" in loc
                else tree.findall(".//body//p")
            )
            text = norm(" ".join(elements[index].itertext()))
        elif block["block_type"] == "table":
            match = re.search(r'@id="([^"]+)"', loc)
            table = (
                tree.find('.//table-wrap[@id="' + match.group(1) + '"]')
                if match
                else tree.findall(".//body//table-wrap")[
                    int(re.search(r"\[(\d+)\]", loc).group(1)) - 1
                ]
            )
            if table is None:
                raise ValueError("Table locator missing")
            for element in table.iter():
                if element.tag.rsplit("}", 1)[-1] in ("td", "th", "table-wrap-foot"):
                    cell = norm(" ".join(element.itertext()))
                    if cell and cell not in norm(block["text"]):
                        raise ValueError("Table cell/footnote lost: " + block["block_id"])
            table_checks += 1
        actual = norm(block["text"]) if block["block_type"] == "table" else block["text"]
        if text is not None and text != actual:
            raise ValueError("Source paragraph mismatch: " + block["block_id"])
    checks["paragraph_table_note_text_matches_XML_locator"] = True
    checks["JATS_table_cells_and_footnotes_retained_if_present"] = True
    docs = jsonl(root / "06_문헌정제/rag_document_candidates.jsonl")
    chunks = jsonl(root / "06_문헌정제/chunk_preview_NOT_PRODUCTION.jsonl")
    active_map = {r["block_id"]: r for r in active}
    checks["serialized_chunks_exclude_held_and_missing_text"] = all(
        c["paper_id"] not in held_ids
        and c["block_id"] in active_map
        and c["text"] == active_map[c["block_id"]]["text"][c["char_start"] : c["char_end"]]
        for c in chunks
    )
    checks["serialized_RAG_not_production_ready"] = all(
        not r["production_ready"] for r in chunks + docs
    )
    full_train = jsonl(root / "09_학습검수/existing_candidates_checked_NOT_TRAIN_READY.jsonl")
    train = jsonl(root / "09_학습검수/candidates_excluding_usage_holds_NOT_TRAIN_READY.jsonl")
    train_held = jsonl(root / "10_보류자료/training_usage_held_candidates_NOT_TRAIN_READY.jsonl")

    def ids(rows):
        return {r["fact"]["fact_id"] for r in rows}

    checks["serialized_training_partition_and_unique_fact_IDs"] = (
        len(ids(full_train)) == len(full_train)
        and not ids(train) & ids(train_held)
        and ids(train) | ids(train_held) == ids(full_train)
    )
    checks["serialized_training_not_ready"] = all(
        not r["followup_preprocessing"]["training_ready"] for r in full_train
    )
    source_ids = {r["source_id"] for r in csv_rows(root / "07_출처검증/sources.csv")}
    checks["no_FastMoss_source_in_shared_catalog"] = "2" not in source_ids
    if check_manifest:
        manifest = csv_rows(root / "파일목록_SHA256.csv")
        for row in manifest:
            path = (root / row["file"]).resolve()
            if not path.is_relative_to(root) or not path.is_file() or sha(path) != row["sha256"]:
                raise ValueError("Output manifest mismatch: " + row["file"])
        checks["all_output_hashes_match"] = True
        checks["output_manifest_complete"] = {r["file"] for r in manifest} == {
            p.relative_to(root).as_posix()
            for p in root.rglob("*")
            if p.is_file() and p.name != "파일목록_SHA256.csv"
        }
    failed = [k for k, v in checks.items() if not v]
    if failed:
        raise ValueError("Integrated checks failed: " + "; ".join(failed))
    return checks


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("package", type=Path)
    args = parser.parse_args()
    result = verify(args.package)
    print(
        json.dumps({"passed": True, "checks": len(result), "results": result}, ensure_ascii=False)
    )
