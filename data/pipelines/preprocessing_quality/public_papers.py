"""Prepare identity-checked, externally licensed copies; keep holds out of default blocks."""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import shutil
from pathlib import Path

from ._io import QualityError, contained_file, file_sha256, read_csv
from .public_sources import public_url
from .review_views import new_output, write_rows

CC_BY = re.compile(r"https?://creativecommons\.org/licenses/by/[234]\.0/?$")


def normalized(text: str) -> str:
    return "".join(c for c in text.casefold() if c.isalnum())


def html_text(node) -> str:
    return re.sub(r"\s+", " ", node.get_text(" ", strip=True)).strip()


def html_blocks(path: Path, row: dict) -> list[dict]:
    from bs4 import BeautifulSoup

    soup = BeautifulSoup(path.read_bytes(), "html.parser")
    article = soup.find("article")
    body = article.select_one("section.main-article-body") if article else None
    title = article.find("h1") if article else None
    if body is None or title is None:
        raise QualityError("PMC 논문 본문이 아닙니다. 홈페이지·접근 안내를 원문으로 세지 않습니다.")
    if normalized(row["title"]) != normalized(html_text(title)):
        raise QualityError("원문 제목이 목록과 다릅니다.")
    if row.get("paper_id", "").startswith("PMC") and row["paper_id"] not in html_text(article):
        raise QualityError("원문 PMCID가 다릅니다.")
    if row.get("doi") and row["doi"].casefold() not in html_text(article).casefold():
        raise QualityError("원문 DOI가 다릅니다.")
    blocks = []
    excluded = re.compile(
        r"^(References|Acknowledg|Funding|Author Disclosure|About the Authors|Footnotes|"
        r"Abbreviations|Conflict)",
        re.I,
    )
    for i, node in enumerate(body.find_all("p"), 1):
        sections = [p for p in reversed(list(node.parents)) if p.name == "section" and p.get("id")]
        headings = [
            html_text(s.find(["h2", "h3", "h4", "h5"], recursive=False))
            for s in sections
            if s.find(["h2", "h3", "h4", "h5"], recursive=False)
        ]
        if node.find_parent(["table", "figure", "figcaption"]) or any(
            excluded.search(h) for h in headings
        ):
            continue
        if html_text(node):
            blocks.append(
                {
                    "block_type": "paragraph",
                    "text": html_text(node),
                    "source_locator": f"HTML/main-article-body/p[{i}]",
                    "section": " > ".join(headings),
                    "scientific_inline_markup": str(node)
                    if node.find(["sup", "sub", "math"])
                    else "",
                }
            )
    for i, table in enumerate(body.find_all("table"), 1):
        cells = [
            {
                "row_1based": j,
                "cell_1based": k,
                "text": html_text(cell),
                "rowspan": cell.get("rowspan", "1"),
                "colspan": cell.get("colspan", "1"),
            }
            for j, tr in enumerate(table.find_all("tr"), 1)
            for k, cell in enumerate(tr.find_all(["th", "td"], recursive=False), 1)
        ]
        blocks.append(
            {
                "block_type": "equation_image_reference"
                if "disp-formula" in table.get("class", [])
                else "table",
                "text": html_text(table),
                "source_locator": f"HTML/main-article-body/table[{i}]",
                "cells": cells,
                "image_references": [
                    {"src": n.get("src", ""), "alt": n.get("alt", "")}
                    for n in table.find_all("img")
                ],
                "image_content_transcribed": False,
            }
        )
    for i, figure in enumerate(body.find_all("figure"), 1):
        caption = figure.find("figcaption")
        if caption:
            blocks.append(
                {
                    "block_type": "figure_caption",
                    "text": html_text(caption),
                    "source_locator": f"HTML/main-article-body/figure[{i}]/figcaption",
                    "image_content_transcribed": False,
                }
            )
    if not any(b["block_type"] == "paragraph" and b["section"] != "Abstract" for b in blocks):
        raise QualityError("초록 외 본문을 확인하지 못했습니다.")
    return blocks


def pdf_blocks(path: Path, row: dict) -> tuple[list[dict], list[dict]]:
    import pymupdf

    blocks, tables = [], []
    with pymupdf.open(path) as doc:
        first = doc[0].get_text()
        if normalized(row["title"]) not in normalized(first):
            raise QualityError("PDF 제목이 목록과 다릅니다.")
        if row.get("doi") and row["doi"].casefold() not in first.casefold():
            if not row.get("explicit_hold"):
                raise QualityError("PDF DOI를 확인하지 못했습니다. 식별자 보류를 먼저 기록하세요.")
        for i, page in enumerate(doc, 1):
            for j, block in enumerate(page.get_text("blocks", sort=True), 1):
                if len(block) > 6 and block[6] != 0:
                    continue
                text = re.sub(r"\s+", " ", block[4]).strip()
                if text:
                    blocks.append(
                        {
                            "block_type": "pdf_layout_text",
                            "text": text,
                            "source_locator": f"PDF/page[{i}]/layout_block[{j}]",
                            "page_1based": i,
                            "bbox": list(block[:4]),
                            "layout_review_pending": True,
                        }
                    )
            for j, table in enumerate(page.find_tables().tables, 1):
                tables.append(
                    {
                        "page_1based": i,
                        "table_1based": j,
                        "bbox": list(table.bbox),
                        "cells_grid": table.extract(),
                        "view_note": "본문과 중복될 수 있는 별도 구조 뷰; 두 뷰를 이어 붙이지 않음",
                    }
                )
    return blocks, tables


def write_jsonl(path: Path, rows: list[dict]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        "".join(json.dumps(row, ensure_ascii=False) + "\n" for row in rows), encoding="utf8"
    )


def prepare(manifest: Path, source_dir: Path, existing: list[Path], output: Path) -> dict:
    records = json.loads(manifest.read_text(encoding="utf8"))
    ids = [r["record_id"] for r in records]
    if len(ids) != len(set(ids)):
        raise QualityError("동일 수집 기록이 중복됐습니다.")
    known_ids, known_hashes = set(), set()
    for source in existing:
        for row in read_csv(source):
            known_ids.add(row.get("record_id") or row.get("paper_id"))
            known_hashes.add(row["sha256"])
    before = {str(p): file_sha256(p) for p in [manifest, *existing]}
    # Complete input checks before creating an output directory.
    staged, status = [], []
    for source in records:
        row = dict(source)
        held = row.get("explicit_hold", False)
        if not isinstance(held, bool):
            raise QualityError("explicit_hold는 JSON boolean이어야 합니다.")
        if not row.get("file"):
            state = "not_retrieved"
        elif not CC_BY.fullmatch(row.get("license_url", "")) or not (
            row.get("license_evidence_url") and row.get("license_evidence_section")
        ):
            state = "reuse_permission_hold"
        else:
            public_url(row["license_evidence_url"])
            public_url(row["source_url"])
            path = contained_file(source_dir, row["file"])
            fingerprint = file_sha256(path)
            if fingerprint != row["sha256"]:
                raise QualityError("원문 해시가 다릅니다.")
            if row["record_id"] in known_ids or fingerprint in known_hashes:
                state = "existing_fulltext_duplicate"
            else:
                if not row.get("paper_id") and not held:
                    raise QualityError("식별자 미확정 기록은 보류로만 처리하세요.")
                if path.suffix.lower() == ".html":
                    blocks, tables = html_blocks(path, row), []
                elif path.suffix.lower() == ".pdf":
                    blocks, tables = pdf_blocks(path, row)
                else:
                    raise QualityError("이 명령은 PMC HTML 또는 PDF 원문을 처리합니다.")
                staged.append((row, path, blocks, tables))
                state = (
                    "licensed_original_explicit_hold"
                    if held
                    else "licensed_original_review_candidate"
                )
                known_ids.add(row["record_id"])
                known_hashes.add(fingerprint)
        status.append(
            {
                "record_id": row["record_id"],
                "state": state,
                "training_ready": False,
                "effect_or_grade_added": False,
            }
        )
    target = new_output(output, [source_dir, manifest, *existing])
    active, held_blocks, table_views = [], [], []
    for row, path, blocks, tables in staged:
        held = row.get("explicit_hold", False)
        # Keep Windows paths short; the manifest still stores and verifies the full SHA-256.
        relative = ("held/raw/" if held else "raw/") + row["sha256"][:20] + path.suffix.lower()
        dest = target / relative
        dest.parent.mkdir(parents=True, exist_ok=True)
        if dest.exists() and file_sha256(dest) != row["sha256"]:
            raise QualityError("짧은 파일 이름이 다른 원문과 충돌합니다.")
        shutil.copy2(path, dest)
        if file_sha256(dest) != row["sha256"] or file_sha256(path) != row["sha256"]:
            raise QualityError("원문 복사 중 파일이 변경됐습니다.")
        common = {
            "record_id": row["record_id"],
            "paper_id": row.get("paper_id", ""),
            "source_file": relative,
            "source_sha256": row["sha256"],
            "source_url": row["source_url"],
            "license_url": row["license_url"],
            "license_evidence_url": row["license_evidence_url"],
            "explicit_hold": held,
            "hold_reason": row.get("hold_reason", ""),
            "human_reviewed": False,
            "production_ready": False,
            "training_ready": False,
        }
        seen = {}
        for block in blocks:
            key = block["block_type"], block["text"]
            if block["block_type"] != "pdf_layout_text" and block["text"] and key in seen:
                seen[key]["duplicate_source_locators"].append(block["source_locator"])
                continue
            record = {
                **block,
                **common,
                "block_id": hashlib.sha256(
                    (row["record_id"] + "|" + block["source_locator"]).encode()
                ).hexdigest(),
                "duplicate_source_locators": [],
            }
            seen[key] = record
            (held_blocks if held else active).append(record)
        table_views.extend({**table, **common} for table in tables)
    write_rows(target / "status.csv", status, ["record_id", "state"])
    write_jsonl(target / "clean_blocks_REVIEW_ONLY.jsonl", active)
    write_jsonl(target / "held/clean_blocks.jsonl", held_blocks)
    write_jsonl(target / "table_sidecar.jsonl", table_views)
    if before != {str(p): file_sha256(p) for p in [manifest, *existing]}:
        raise QualityError("처리 중 입력 목록이 변경됐습니다.")
    summary = {
        "records": len(records),
        "raw_copies_added": len(staged),
        "active_blocks": len(active),
        "held_blocks": len(held_blocks),
        "new_bibliography_records": 0,
        "effect_or_grade_changes": 0,
    }
    (target / "summary.json").write_text(json.dumps(summary), encoding="utf8")
    return summary


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--manifest", type=Path, required=True)
    parser.add_argument("--source-dir", type=Path, required=True)
    parser.add_argument("--existing-manifest", type=Path, action="append", default=[])
    parser.add_argument("--output-dir", type=Path, required=True)
    args = parser.parse_args()
    print(
        json.dumps(
            prepare(args.manifest, args.source_dir, args.existing_manifest, args.output_dir),
            ensure_ascii=False,
        )
    )


if __name__ == "__main__":
    main()
