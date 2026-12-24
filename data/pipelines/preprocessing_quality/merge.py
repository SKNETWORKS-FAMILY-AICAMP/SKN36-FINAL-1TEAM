"""Merge the reviewed external packages, preserving uncertainty, identities and original facts."""

from __future__ import annotations

import argparse
import csv
import hashlib
import html
import json
import re
import shutil
import sys
import unicodedata
import xml.etree.ElementTree as ET
from collections import defaultdict
from datetime import UTC, datetime
from decimal import Decimal
from pathlib import Path

from . import QualityConfig
from ._io import BuildContext
from .evidence import article_blocks
from .verify_integrated import verify as verify_integrated

VERSION = "non-fastmoss-integrated-v4"


def require(ok, message):
    if not ok:
        raise ValueError(message)


def rd(path):
    with path.open(encoding="utf-8-sig", newline="") as stream:
        rows = list(csv.DictReader(stream))
    require(
        all(None not in row and all(v is not None for v in row.values()) for row in rows),
        "CSV width mismatch: " + path.name,
    )
    return rows


def jl(path):
    return [json.loads(s) for s in path.read_text(encoding="utf-8-sig").splitlines() if s.strip()]


def digest(path):
    h = hashlib.sha256()
    with path.open("rb") as stream:
        for part in iter(lambda: stream.read(1024 * 1024), b""):
            h.update(part)
    return h.hexdigest()


def sid(prefix, *parts):
    return prefix + hashlib.sha256("\x1f".join(map(str, parts)).encode()).hexdigest()[:20]


def doi(value):
    return re.sub(r"^(?:https?://(?:dx\.)?doi\.org/|doi:\s*)", "", value.strip().casefold())


def title(value):
    value = html.unescape(re.sub(r"<[^>]*>", "", value))
    return re.sub(r"[^\w]", "", unicodedata.normalize("NFKC", value).casefold())


def wt(root, name, rows, fields=None):
    path = root / name
    path.parent.mkdir(parents=True, exist_ok=True)
    fields = fields or list(dict.fromkeys(k for row in rows for k in row))
    require(bool(fields), "Missing output schema: " + name)
    with path.open("w", encoding="utf-8-sig", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=fields)
        writer.writeheader()
        writer.writerows(rows)


def wj(root, name, value):
    path = root / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2), encoding="utf8")


def wjl(root, name, rows):
    path = root / name
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf8") as stream:
        for row in rows:
            stream.write(json.dumps(row, ensure_ascii=False) + "\n")


def within(root, relative):
    path = (root / relative).resolve()
    require(
        path.is_relative_to(root.resolve()) and path.is_file(),
        "Invalid source path: " + str(relative),
    )
    return path


def index_papers(rows):
    index = defaultdict(set)
    for row in rows:
        for kind, value in [
            ("id", row["paper_id"]),
            ("doi", doi(row["doi"])),
            ("title", title(row["title"])),
        ]:
            if value:
                index[kind, value].add(row["paper_id"])
    require(all(len(v) == 1 for v in index.values()), "Existing bibliography identity collision")
    return index


def identity(row, index):
    matches = set()
    for kind, value in [
        ("id", row["paper_id"]),
        ("id", "PMID" + row["pmid"] if row["pmid"] else ""),
        ("doi", doi(row["doi"])),
        ("title", title(row["title"])),
    ]:
        if value:
            matches.update(index.get((kind, value), set()))
    require(len(matches) <= 1, "PMCID/DOI/title identify different papers: " + row["collection_id"])
    return next(iter(matches), "")


def contract_id(value):
    return bool(re.fullmatch(r"(?:PMC|PMID)\d+", value)) and len(value) <= 20


def preview_chunks(blocks, statuses, cap, overlap):
    require(0 <= overlap < cap, "Invalid preview settings")
    chunks = []
    for block in blocks:
        if block["block_type"] != "paragraph" or statuses[block["paper_id"]]["explicit_hold"]:
            continue
        start, text = 0, block["text"]
        while start < len(text):
            end = min(start + cap, len(text))
            if end < len(text):
                boundary = text.rfind(" ", start + cap // 2, end)
                if boundary > start:
                    end = boundary
            require(end > start, "Preview cursor did not advance")
            chunks.append(
                {
                    "chunk_id": sid("PREVIEW-", block["block_id"], start, end),
                    "paper_id": block["paper_id"],
                    "block_id": block["block_id"],
                    "text": text[start:end],
                    "char_start": start,
                    "char_end": end,
                    **{
                        k: block[k]
                        for k in [
                            "source_locator",
                            "source_file",
                            "source_sha256",
                            "source_url",
                            "section",
                            "study_scope",
                            "use_limit",
                            "license",
                            "license_url",
                            "authors",
                            "doi",
                        ]
                    },
                    "candidate_ingredient_ids": block["candidate_ingredient_ids"].split(";"),
                    "config_version": VERSION + "-char-preview",
                    "retrieval_evaluated": False,
                    "human_review_complete": False,
                    "production_ready": False,
                }
            )
            if end == len(text):
                break
            start = max(start + 1, end - overlap)
    return chunks


def run(args):
    quality, followup, collection, supplement, output = [
        getattr(args, name).resolve()
        for name in ("quality", "followup", "collection", "supplement", "output")
    ]
    baseline = args.baseline.resolve()
    inputs = [quality, followup, collection, supplement, baseline]
    for root in inputs:
        require(root.is_dir(), "Input directory missing: " + str(root))
        require(
            not output.is_relative_to(root) and not root.is_relative_to(output),
            "Output overlaps input",
        )
    require(
        not any((p / ".git").exists() for p in (output, *output.parents)),
        "Keep outputs outside Git",
    )
    require(
        not output.exists() or (output.is_dir() and not any(output.iterdir())),
        "Use a new empty output directory",
    )
    require(
        json.loads((quality / "validation_result.json").read_text(encoding="utf8"))["passed"]
        is True,
        "Quality package validation failed",
    )
    require(
        json.loads((followup / "followup_summary.json").read_text(encoding="utf8"))[
            "machine_checks_passed"
        ]
        is True,
        "Follow-up validation failed",
    )
    require(
        json.loads((collection / "수집검증결과.json").read_text(encoding="utf8"))["passed"] is True,
        "Collection validation failed",
    )
    # The supplied packages carry content fingerprints; a stale pass alone is insufficient.
    for row in rd(collection / "파일목록_SHA256.csv"):
        require(digest(within(collection, row["file"])) == row["sha256"], "Collection file changed")
    for name, sha in json.loads(
        (followup / "output_fingerprints.json").read_text(encoding="utf8")
    ).items():
        require(digest(within(followup, name)) == sha, "Follow-up output changed")
    recorded_locations = json.loads((quality / "input_locations.json").read_text(encoding="utf8"))
    relocated_roots = [
        (Path(recorded_locations[key]).resolve(), actual)
        for key, actual in [("baseline", baseline), ("supplement", supplement)]
    ]
    for row in rd(quality / "07_출처검증/input_fingerprints.csv"):
        recorded = Path(row["path"]).resolve()
        target = next(
            (
                (actual / recorded.relative_to(old_root))
                for old_root, actual in relocated_roots
                if recorded.is_relative_to(old_root)
            ),
            None,
        )
        require(target is not None, "Prior input path outside recorded roots")
        path = target.resolve()
        require(
            any(path.is_relative_to(root) for root in [baseline, supplement]),
            "Prior input path outside configured roots",
        )
        require(path.is_file() and digest(path) == row["sha256"], "Prior quality input changed")
    paths = []
    for root in (quality, followup, collection):
        for path in root.rglob("*"):
            if path.is_file():
                require(path.resolve().is_relative_to(root), "Input symlink points outside package")
                paths.append(path)
    before = {p.resolve(): digest(p) for p in paths}
    for path in (baseline / "1_DB표/ingredients.csv", baseline / "1_DB표/countries.csv"):
        before[path] = digest(path)
    old_papers = rd(quality / "01_성분논문/papers.csv")
    require(
        all(contract_id(r["paper_id"]) for r in old_papers),
        "Existing paper IDs violate PMCID/PMID contract",
    )
    paper_fields = list(old_papers[0])
    papers = [dict(r) for r in old_papers]
    index = index_papers(papers)
    prior = rd(quality / "01_성분논문/new_paper_provenance.csv")
    prior_by = {r["paper_id"]: r for r in prior}
    old_manifest = next(supplement.glob("논문_신규*_검토정리.csv"))
    prior_fullmeta = {r["paper_id"]: r for r in rd(old_manifest)}
    before[old_manifest.resolve()] = digest(old_manifest)
    incoming = rd(collection / "논문_신규수집_검토목록.csv")
    statuses, links, duplicates, source_map = {}, [], [], {}
    for paper in papers:
        pid = paper["paper_id"]
        meta = prior_by.get(pid)
        held = bool(meta and "보류" in meta["disposition"])
        statuses[pid] = {
            "paper_id": pid,
            "title": paper["title"],
            "origin": "prior_supplement" if meta else "original_catalog",
            "disposition": meta["disposition"] if meta else "기존 목록; 근거 문장별 상태 참조",
            "explicit_hold": held,
            "hold_reason": meta["review_note"] if held else "",
            "study_scope": meta["study_scope"] if meta else "원문 미인계; 기존 문장 라벨 참조",
            "review_note": meta["review_note"] if meta else "기존 효능·근거 검수 상태를 승계",
            "candidate_ingredient_ids": meta["candidate_ingredient_ids"] if meta else "",
            "raw_fulltext_in_package": bool(meta),
            "source_file": "",
            "source_sha256": "",
            "source_declares_has_fulltext": paper["has_fulltext"],
            "doi_verification": "as_supplied",
            "human_review_complete": False,
            "rag_document_candidate": bool(meta and not held),
            "production_ready": False,
        }
        if meta:
            source = within(supplement, meta["source_file"])
            require(digest(source) == meta["source_sha256"], "Prior XML changed")
            before[source] = digest(source)
            source_map[pid] = source
    for row in incoming:
        match = identity(row, index)
        if match:
            duplicates.append(
                {
                    "collection_id": row["collection_id"],
                    "matched_paper_id": match,
                    "stage": "merge",
                    "reason": "existing ID/DOI/normalized title",
                }
            )
            continue
        pid = (
            row["paper_id"]
            if contract_id(row["paper_id"])
            else ("PMID" + row["pmid"] if row["pmid"].isdigit() else row["collection_id"])
        )
        require(pid not in statuses, "New identity collision")
        paper = {
            "paper_id": pid,
            "title": row["title"],
            "year": row["year"],
            "doi": row["doi"],
            "authors": row["authors"],
            "license": row["licence_as_metadata"],
            "has_fulltext": "true" if row["fulltext_file"] else "false",
            "url": row["source_url"],
        }
        papers.append(paper)
        for kind, value in [("id", pid), ("doi", doi(row["doi"])), ("title", title(row["title"]))]:
            if value:
                index[kind, value].add(pid)
        held = "보류" in row["disposition"] or not contract_id(pid)
        statuses[pid] = {
            "paper_id": pid,
            "title": row["title"],
            "origin": "latest_collection",
            "disposition": row["disposition"] if contract_id(pid) else "식별자 확인 보류",
            "explicit_hold": held,
            "hold_reason": (
                row["review_note"] + ("; PMCID/PMID 확인 필요" if not contract_id(pid) else "")
            )
            if held
            else "",
            "study_scope": row["study_scope"],
            "review_note": row["review_note"],
            "candidate_ingredient_ids": row["ingredient_id"],
            "raw_fulltext_in_package": bool(row["fulltext_file"]),
            "source_file": "",
            "source_sha256": "",
            "source_declares_has_fulltext": paper["has_fulltext"],
            "doi_verification": "publisher_page_pdf_conflict"
            if "서지" in row["disposition"]
            else "as_supplied",
            "human_review_complete": False,
            "rag_document_candidate": bool(row["fulltext_file"] and not held),
            "production_ready": False,
            "pmid": row["pmid"],
            "collection_id": row["collection_id"],
            "test_material": row["test_material"],
            "participants": row["participants"],
            "duration": row["duration"],
            "effect_candidates": row["effect_candidates"],
            "screening_source_locator": row["screening_source_locator"],
        }
        if row["fulltext_file"]:
            source = within(collection, row["fulltext_file"])
            manifest = next(
                r
                for r in rd(collection / "논문_원문출처_manifest.csv")
                if r["file"] == row["fulltext_file"]
            )
            require(digest(source) == manifest["sha256"], "New XML changed")
            source_map[pid] = source
            before[source] = digest(source)
    # Preserve the duplicate already excluded during collection, not as another paper row.
    for row in rd(collection / "논문_기존중복_제외기록.csv"):
        require(row["existing_paper_id"] in statuses, "Excluded duplicate absent from master")
        duplicates.append(
            {
                "collection_id": row["collection_id"],
                "matched_paper_id": row["existing_paper_id"],
                "stage": "collection",
                "reason": row["existing_match_basis"],
            }
        )
    index_papers(papers)
    for pid, state in statuses.items():
        for iid in filter(None, state["candidate_ingredient_ids"].split(";")):
            links.append(
                {
                    "paper_id": pid,
                    "ingredient_id": iid,
                    "origin": state["origin"],
                    "disposition": state["disposition"],
                    "explicit_hold": state["explicit_hold"],
                    "study_scope": state["study_scope"],
                    "review_note": state["review_note"],
                    "ingredient_identity_confirmed": False,
                    "effect_or_grade_added": False,
                }
            )
    output.mkdir(parents=True, exist_ok=True)
    skip = {"processing_summary.json", "validation_result.json", "input_locations.json"}
    for path in quality.rglob("*"):
        if not path.is_file() or (path.parent == quality and path.name in skip):
            continue
        relative = path.relative_to(quality)
        target = output / relative
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(path, target)
    # Include the existing structured tables needed to use the integrated package.
    # FastMoss-dependent ingredient_market/price_bands are deliberately outside this package.
    canonical_map = {
        "ingredients": "01_성분논문/ingredients.csv",
        "ingredient_aliases": "01_성분논문/ingredient_aliases.csv",
        "product_type_ingredients": "01_성분논문/product_type_ingredients.csv",
        "evidence": "02_기존근거/evidence.csv",
        "ingredient_co_use": "02_기존근거/ingredient_co_use.csv",
        "ingredient_related": "02_기존근거/ingredient_related.csv",
        "regulations": "03_규제/regulations.csv",
        "rules": "03_규제/rules.csv",
        "manufacturers": "04_제조사/manufacturers.csv",
        "countries": "05_시장통계/countries.csv",
        "market_entry_checks": "05_시장통계/market_entry_checks.csv",
    }
    for table, relative in canonical_map.items():
        path = baseline / "1_DB표" / (table + ".csv")
        before[path] = digest(path)
        target = output / relative
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(path, target)
    source_path = baseline / "1_DB표/sources.csv"
    before[source_path] = digest(source_path)
    source_rows = [r for r in rd(source_path) if r["source_id"] != "2"]
    wt(output, "07_출처검증/sources.csv", source_rows)
    # Historical validation files are explicitly archived, never presented as the new result.
    for name in ("processing_summary.json", "validation_result.json"):
        target = output / "07_출처검증/이전검증_보관" / ("quality_" + name)
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(quality / name, target)
    for path in followup.rglob("*"):
        if path.is_file():
            target = output / "11_후속검수" / path.relative_to(followup)
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(path, target)
    for pid, source in source_map.items():
        name = sid("XML-", pid) + ".xml"
        relative_root = (
            "10_보류자료/raw/licensed_papers"
            if statuses[pid]["explicit_hold"]
            else "raw/licensed_papers"
        )
        target = output / relative_root / name
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(source, target)
        statuses[pid]["source_file"] = target.relative_to(output).as_posix()
        statuses[pid]["source_sha256"] = digest(target)

    def public_record(row):
        result = dict(row)
        result["record_id"] = row["paper_id"]
        if not contract_id(row["paper_id"]):
            result["paper_id"] = ""
        return result

    contract_papers = [r for r in papers if contract_id(r["paper_id"])]
    wt(output, "01_성분논문/papers.csv", contract_papers, paper_fields)
    wt(output, "01_성분논문/paper_inventory_all_records.csv", [public_record(r) for r in papers])
    wt(
        output,
        "01_성분논문/papers_excluding_explicit_holds.csv",
        [r for r in papers if not statuses[r["paper_id"]]["explicit_hold"]],
        paper_fields,
    )
    wt(output, "01_성분논문/paper_readiness.csv", [public_record(r) for r in statuses.values()])
    wt(
        output,
        "01_성분논문/paper_identifier_crosswalk.csv",
        [
            {
                "paper_id": row["paper_id"] if contract_id(row["paper_id"]) else "",
                "record_id": row["paper_id"],
                "pmcid": row["paper_id"] if row["paper_id"].startswith("PMC") else "",
                "pmid": statuses[row["paper_id"]].get("pmid")
                or prior_fullmeta.get(row["paper_id"], {}).get("pmid", ""),
                "doi_as_supplied": row["doi"],
                "id_namespace": "PMCID"
                if row["paper_id"].startswith("PMC")
                else "PMID"
                if row["paper_id"].startswith("PMID")
                else "collection_record_pending_bibliography",
                "doi_verification": statuses[row["paper_id"]]["doi_verification"],
                "explicit_hold": statuses[row["paper_id"]]["explicit_hold"],
            }
            for row in papers
        ],
    )
    availability = [
        {
            "paper_id": pid,
            "source_declares_has_fulltext": s["source_declares_has_fulltext"],
            "raw_fulltext_in_this_package": s["raw_fulltext_in_package"],
            "source_file": s["source_file"],
            "state": "실제 원문 동봉"
            if s["raw_fulltext_in_package"]
            else "이번 통합본에 원문 미동봉; 부재/이용불가를 의미하지 않음",
        }
        for pid, s in statuses.items()
    ]
    wt(output, "01_성분논문/paper_text_availability.csv", availability)
    wt(output, "01_성분논문/ingredient_paper_review_links.csv", [public_record(r) for r in links])
    held_papers = [r for r in statuses.values() if r["explicit_hold"]]
    wt(
        output,
        "10_보류자료/papers_held.csv",
        [public_record(r) for r in held_papers],
        None if held_papers else list(next(iter(statuses.values()))),
    )
    wt(
        output,
        "08_검수대기/latest_papers_missing_fulltext.csv",
        [
            public_record(r)
            for r in statuses.values()
            if r["origin"] == "latest_collection" and not r["raw_fulltext_in_package"]
        ],
        None
        if any(
            r["origin"] == "latest_collection" and not r["raw_fulltext_in_package"]
            for r in statuses.values()
        )
        else ["record_id", "paper_id", "source_file"],
    )
    unresolved = [public_record(r) for r in statuses.values() if not contract_id(r["paper_id"])]
    wt(
        output,
        "10_보류자료/paper_identifiers_unresolved.csv",
        unresolved,
        None if unresolved else ["record_id", "paper_id", "hold_reason"],
    )
    wt(
        output,
        "07_출처검증/paper_duplicate_exclusions.csv",
        duplicates,
        ["collection_id", "matched_paper_id", "stage", "reason"],
    )
    # Carry all source-level screening records, rather than retaining an old 21-paper-only manifest.
    wt(
        output,
        "01_성분논문/new_paper_provenance.csv",
        [public_record(r) for r in statuses.values() if r["origin"] != "original_catalog"],
    )

    # Reuse the existing audited paragraph/table parser for the two newly available XMLs.
    parser_source = Path(__file__).with_name("evidence.py").resolve()
    before[parser_source] = digest(parser_source)
    old_blocks = jl(quality / "06_문헌정제/clean_blocks.jsonl")
    blocks = [dict(r) for r in old_blocks]
    removals = rd(quality / "06_문헌정제/removed_or_separate_blocks.csv")
    for pid in source_map:
        if statuses[pid]["origin"] != "latest_collection":
            continue
        state = statuses[pid]
        paper = next(r for r in papers if r["paper_id"] == pid)
        original_row = next(r for r in incoming if r["paper_id"] == pid)
        config = QualityConfig(baseline=baseline, supplement=collection, output=output)
        ctx = BuildContext(config)
        parser_row = {
            **paper,
            "fulltext_file": original_row["fulltext_file"],
            "license_url": original_row["licence_url"],
            "study_scope": state["study_scope"],
            "disposition": "보류" if state["explicit_hold"] else "검토 후보",
            "candidate_ingredient_ids": state["candidate_ingredient_ids"],
            "review_note": state["review_note"],
        }
        addition, removed = article_blocks(ctx, parser_row)
        blocks.extend(addition)
        removals.extend(removed)
    for block in blocks:
        state = statuses[block["paper_id"]]
        require(state["raw_fulltext_in_package"], "Block has no packaged source")
        block["source_file"] = state["source_file"]
        require(block["source_sha256"] == state["source_sha256"], "Block raw digest mismatch")
        block["explicit_hold"] = state["explicit_hold"]
    groups = defaultdict(list)
    for block in blocks:
        groups[block["paper_id"]].append(block)
    documents = []
    by_id = {r["paper_id"]: r for r in papers}
    for pid, paperblocks in groups.items():
        state = statuses[pid]
        if state["explicit_hold"]:
            continue
        paper = by_id[pid]
        documents.append(
            {
                "document_id": "paper:" + pid,
                **paper,
                "block_ids": [b["block_id"] for b in paperblocks if b["block_type"] == "paragraph"],
                "table_block_ids": [
                    b["block_id"] for b in paperblocks if b["block_type"] == "table"
                ],
                "table_note_block_ids": [
                    b["block_id"] for b in paperblocks if b["block_type"] == "table_note"
                ],
                "candidate_ingredient_ids": state["candidate_ingredient_ids"].split(";"),
                "study_scope": state["study_scope"],
                "use_limit": state["review_note"],
                "source_file": state["source_file"],
                "human_review_complete": False,
                "production_ready": False,
            }
        )
    settings = json.loads((quality / "preview_settings.json").read_text(encoding="utf8"))
    chunks = preview_chunks(blocks, statuses, settings["chunk_chars"], settings["overlap_chars"])
    active_blocks = [b for b in blocks if not statuses[b["paper_id"]]["explicit_hold"]]
    held_blocks = [b for b in blocks if statuses[b["paper_id"]]["explicit_hold"]]
    wjl(output, "06_문헌정제/clean_blocks.jsonl", active_blocks)
    wjl(output, "10_보류자료/held_clean_blocks.jsonl", held_blocks)
    wjl(output, "06_문헌정제/rag_document_candidates.jsonl", documents)
    wjl(output, "06_문헌정제/chunk_preview_NOT_PRODUCTION.jsonl", chunks)
    wt(output, "06_문헌정제/removed_or_separate_blocks.csv", removals)
    wj(
        output,
        "06_문헌정제/chunk_preview_config.json",
        {
            **settings,
            "version": VERSION,
            "production_ready": False,
            "note": (
                "문자 단위 미리보기. 검색 설정 선택·임베딩·성능 평가 전. "
                "보류/원문 없는 자료 제외."
            ),
        },
    )
    wj(output, "preview_settings.json", settings)
    # Preserve core effect fields. Newly found papers add only review coverage.
    core = rd(quality / "08_검수대기/core_ingredient_coverage.csv")
    for row in core:
        linked = [r for r in links if r["ingredient_id"] == row["ingredient_id"]]
        row["supplement_candidate_papers"] = len(
            {r["paper_id"] for r in linked if not r["explicit_hold"]}
        )
        row["supplement_held_papers"] = len({r["paper_id"] for r in linked if r["explicit_hold"]})
        row["candidate_fulltexts_in_package"] = len(
            {
                r["paper_id"]
                for r in linked
                if not r["explicit_hold"] and r["paper_id"] in source_map
            }
        )
        row["new_papers_applied"] = "False"
    wt(output, "08_검수대기/core_ingredient_coverage.csv", core)

    # Keep original observations/versions. Normalize only explicitly verified currency scales.
    market = rd(quality / "05_시장통계/market_size_all_versions.csv")
    original_market = [dict(r) for r in market]
    new_market = rd(collection / "4개국_시장규모_신규수집.csv")
    for row in market:
        verified = row["unit_verification"] == "verified_in_report_table"
        row.update(
            {
                "currency": "USD" if verified and row["unit"] == "bn_usd" else "",
                "original_scale": "1000000000" if verified and row["unit"] == "bn_usd" else "",
                "value_in_base_currency": format(Decimal(row["value"]) * 10**9, "f")
                if verified and row["unit"] == "bn_usd"
                else "",
                "normalization_state": "verified_scale_only"
                if verified
                else "withheld_unit_unverified",
                "origin": "previous_package",
                "cross_country_usd_comparable": "requires_scope_vintage_forecast_alignment"
                if verified
                else "False",
            }
        )
    new_market_ids = []
    for row in new_market:
        key = (
            row["country_code"],
            row["period"],
            row["dimension"],
            row["currency"],
            row["source_url"],
            row["report_vintage"],
            row["value_type"],
        )
        mid = sid("MK-SUPP-", *key)
        require(mid not in {r["record_id"] for r in market}, "New market observation duplicated")
        amount = Decimal(row["original_value"]) * Decimal(row["original_scale"])
        require(amount == Decimal(row["value_local_currency"]), "Currency scale mismatch")
        forecast = "forecast" in row["value_type"]
        market.append(
            {
                "record_id": mid,
                "country_code": row["country_code"],
                "metric": row["metric"],
                "dimension": row["dimension"],
                "period": row["period"],
                "value": row["original_value"],
                "unit": row["currency"].lower() + "_x" + row["original_scale"],
                "unit_verification": "verified_public_source_scale",
                "value_type": row["value_type"],
                "report_vintage": row["report_vintage"],
                "source_as_of": row["report_vintage"],
                "source_ref": row["source_url"],
                "source_file": "external_public_source_not_redistributed",
                "comparison_group": row["comparison_group"],
                "is_market_target": "true",
                "is_publisher_forecast": "true"
                if forecast
                else "unknown"
                if "unspecified" in row["value_type"]
                else "not_marked_forecast_in_summary",
                "original_row": "latest_collection",
                "default_use": "country_reference_only_keep_currency_scope_vintage",
                "pdf_page": "12" if row["country_code"] == "PHL" else "",
                "training_permission": row["reuse_status"],
                "currency": row["currency"],
                "original_scale": row["original_scale"],
                "value_in_base_currency": format(amount, "f"),
                "normalization_state": "verified_scale_only_no_FX",
                "origin": "latest_collection",
                "cross_country_usd_comparable": "False",
                "source_type": row["source_type"],
                "source_sha256": row["source_sha256"],
                "source_locator": row["source_locator"],
                "notes": row["notes"],
                "original_provider": row["original_provider"],
            }
        )
        new_market_ids.append(mid)
    require(len({r["record_id"] for r in market}) == len(market), "Market ID collision")
    wt(output, "05_시장통계/market_size_all_versions.csv", market)
    source_checked_market = [
        r for r in market if r["normalization_state"] != "withheld_unit_unverified"
    ]
    wt(output, "05_시장통계/market_size_country_reference_view.csv", source_checked_market)
    wt(
        output,
        "05_시장통계/market_size_publisher_forecasts.csv",
        [r for r in market if r["is_publisher_forecast"] == "true"],
        list(dict.fromkeys(k for r in market for k in r)),
    )
    market_holds = []
    for row in market:
        if (
            row["normalization_state"] == "withheld_unit_unverified"
            or row["origin"] == "latest_collection"
        ):
            market_holds.append(
                {
                    **row,
                    "hold_scope": "cross_country_comparison_and_automatic_default_merge",
                    "hold_reason": "기존 단위·범위·버전 미확인"
                    if row["origin"] == "previous_package"
                    else "현지 통화/가격 기준/보고서 빈티지/재인용·추정 구분 확인 필요",
                    "country_reference_allowed_as_recorded": row["origin"] == "latest_collection",
                }
            )
    wt(output, "10_보류자료/market_comparison_holds.csv", market_holds)
    countries = rd(baseline / "1_DB표/countries.csv")
    coverage = []
    for country in countries:
        if country["is_market_target"].casefold() != "true":
            continue
        cid = country["country_code"]
        found = [r for r in source_checked_market if r["country_code"] == cid]
        coverage.append(
            {
                "country_code": cid,
                "coverage": "source_transcribed_reference_available" if found else "not_collected",
                "source_transcribed_rows": len(found),
                "currencies": ";".join(sorted({r["currency"] for r in found})),
                "report_vintages": ";".join(sorted({r["report_vintage"] for r in found})),
                "previous_verified_USD_view_preserved": any(
                    r["origin"] == "previous_package" for r in found
                ),
                "latest_local_currency_requires_alignment": any(
                    r["origin"] == "latest_collection" for r in found
                ),
                "zero_filled": False,
            }
        )
    wt(output, "05_시장통계/market_size_target_coverage.csv", coverage)

    # Apply the already completed follow-up preparation to the same candidate records.
    old_train = jl(quality / "09_학습검수/existing_candidates_checked_NOT_TRAIN_READY.jsonl")
    prepared = jl(followup / "04_학습전처리/prepared_candidates_NOT_TRAIN_READY.jsonl")
    prepared_by = {r["fact"]["fact_id"]: r for r in prepared}
    require(
        len(prepared_by) == len(prepared) == len(old_train), "Training candidate identity mismatch"
    )
    train = []
    for row in old_train:
        addition = prepared_by[row["fact"]["fact_id"]]
        require(
            all(row[k] == v for k, v in addition.items() if k != "followup_preprocessing"),
            "Original training fact changed",
        )
        train.append({**row, "followup_preprocessing": addition["followup_preprocessing"]})
    wjl(output, "09_학습검수/existing_candidates_checked_NOT_TRAIN_READY.jsonl", train)
    queue = rd(quality / "09_학습검수/human_review_queue.csv")
    hold_queue = []
    for row in queue:
        meta = prepared_by[row["fact_id"]]["followup_preprocessing"]
        row.update(
            {
                "prepared_fact_text": meta["prepared_fact_text"],
                "scope_flags": ";".join(meta["scope_flags"]),
                "scope_reg_ids": ";".join(meta["scope_reg_ids"]),
                "duplicate_of_fact_id": meta["duplicate_of_fact_id"],
                "training_ready": False,
            }
        )
        if row["flags"] or meta["scope_flags"]:
            row["preprocessing_state"] = "보류 사유·국가·목적 검수 필요"
            hold_queue.append(row)
    wt(output, "09_학습검수/human_review_queue.csv", queue)
    wt(output, "08_검수대기/training_contract_or_integrity_holds.csv", hold_queue, list(queue[0]))
    wt(output, "10_보류자료/training_usage_holds.csv", hold_queue, list(queue[0]))
    hold_ids = {r["fact_id"] for r in hold_queue}
    wjl(
        output,
        "10_보류자료/training_usage_held_candidates_NOT_TRAIN_READY.jsonl",
        [r for r in train if r["fact"]["fact_id"] in hold_ids],
    )
    wjl(
        output,
        "09_학습검수/candidates_excluding_usage_holds_NOT_TRAIN_READY.jsonl",
        [r for r in train if r["fact"]["fact_id"] not in hold_ids],
    )
    for filename in (
        "시장_출처와_검증기록.csv",
        "논문_원문출처_manifest.csv",
        "논문_검색범위와_응답지문.csv",
    ):
        shutil.copy2(collection / filename, output / "07_출처검증" / ("latest_" + filename))
    catalogs = rd(quality / "07_출처검증/supplement_document_catalog.csv")
    for row in catalogs:
        row["original_file_reference"] = row["file"]
        pid = row["paper_id"]
        row["raw_in_integrated_package"] = pid in source_map
        row["file"] = statuses[pid]["source_file"] if pid in source_map else ""
    for pid, state in statuses.items():
        if state["origin"] != "latest_collection":
            continue
        paper = by_id[pid]
        catalogs.append(
            {
                "url": paper["url"],
                "file": state["source_file"],
                "bytes": source_map[pid].stat().st_size if pid in source_map else "",
                "sha256": state["source_sha256"],
                "retrieved_at_utc": "see latest collection manifest",
                "content_type": "application/xml" if pid in source_map else "metadata_only",
                "source_key": pid,
                "paper_id": pid if contract_id(pid) else "",
                "license": paper["license"],
                "document_id": sid("DOC-", pid),
                "existing_provider_source_id": "",
                "document_role": "held_paper"
                if state["explicit_hold"]
                else "paper_screening_candidate",
                "train_permission": "최종 학습 준비 전; 자료별 라이선스·내용 검수 필요",
                "rag_permission": "검토 후보·평가 전"
                if state["rag_document_candidate"]
                else "보류/원문 미인계",
                "baseline_path_unchanged": "True",
                "original_file_reference": "latest_collection",
                "raw_in_integrated_package": pid in source_map,
            }
        )
    for row in rd(collection / "시장_출처와_검증기록.csv"):
        catalogs.append(
            {
                "url": row["url"],
                "file": "",
                "bytes": "",
                "sha256": row["source_sha256"],
                "retrieved_at_utc": "see latest collection manifest",
                "content_type": row["source_type"],
                "source_key": row["source_key"],
                "paper_id": "",
                "license": "",
                "document_id": sid("DOC-", row["url"], row["report_vintage"]),
                "existing_provider_source_id": "",
                "document_role": "market_public_source_reference",
                "train_permission": "미확인",
                "rag_permission": "미확인",
                "baseline_path_unchanged": "True",
                "original_file_reference": row["source_locator"],
                "raw_in_integrated_package": False,
            }
        )
    require(
        len({r["document_id"] for r in catalogs}) == len(catalogs), "Source document ID collision"
    )
    wt(output, "07_출처검증/supplement_document_catalog.csv", catalogs)
    # Unified file locations make the retained XMLs portable; old absolute inputs are audit-only.
    wt(
        output,
        "07_출처검증/retained_fulltext_manifest.csv",
        [
            {
                "paper_id": pid,
                "file": statuses[pid]["source_file"],
                "sha256": statuses[pid]["source_sha256"],
                "original_source_file": str(source),
                "explicit_hold": statuses[pid]["explicit_hold"],
                "origin": statuses[pid]["origin"],
            }
            for pid, source in source_map.items()
        ],
    )
    wj(
        output,
        "input_locations.json",
        {
            "baseline": str(baseline),
            "previous_quality": str(quality),
            "previous_followup": str(followup),
            "latest_collection": str(collection),
            "previous_supplement": str(supplement),
        },
    )
    wt(
        output,
        "07_출처검증/input_fingerprints.csv",
        [{"path": str(p), "sha256": h} for p, h in before.items()],
    )

    checks = {}
    checks["input_files_unchanged"] = all(digest(p) == h for p, h in before.items())
    checks["old_bibliography_rows_unchanged"] = papers[: len(old_papers)] == old_papers
    checks["existing_structured_tables_byte_preserved"] = all(
        digest(baseline / "1_DB표" / (name + ".csv")) == digest(output / relative)
        for name, relative in canonical_map.items()
    )
    checks["FastMoss_source_2_not_reintroduced"] = (
        all(r["source_id"] != "2" for r in rd(output / "07_출처검증/sources.csv"))
        and not (output / "ingredient_market.csv").exists()
        and not (output / "price_bands.csv").exists()
    )
    ingredient_ids = {r["ingredient_id"] for r in rd(output / "01_성분논문/ingredients.csv")}
    checks["existing_ingredient_relation_FKs_preserved"] = all(
        not r.get(col) or r[col] in ingredient_ids
        for table, columns in [
            ("ingredient_aliases", ["ingredient_id"]),
            ("product_type_ingredients", ["ingredient_id"]),
            ("ingredient_co_use", ["ingredient_a", "ingredient_b"]),
            ("ingredient_related", ["ingredient_id", "related_id"]),
            ("evidence", ["ingredient_id", "ingredient_b"]),
        ]
        for r in rd(output / canonical_map[table])
        for col in columns
    )
    checks["paper_IDs_unique"] = len(by_id) == len(papers)
    checks["canonical_paper_IDs_follow_repository_PMCID_PMID_contract"] = all(
        contract_id(r["paper_id"]) for r in contract_papers
    )
    checks["unresolved_identifiers_quarantined_not_assigned_paper_IDs"] = all(
        not r["paper_id"] for r in rd(output / "10_보류자료/paper_identifiers_unresolved.csv")
    ) and len(contract_papers) + len(
        rd(output / "10_보류자료/paper_identifiers_unresolved.csv")
    ) == len(papers)
    checks["bibliography_new_rows_accounted"] = len(papers) == len(old_papers) + len(
        incoming
    ) - sum(r["stage"] == "merge" for r in duplicates)
    checks["explicit_holds_partition_all_papers"] = len(papers) == len(held_papers) + len(
        rd(output / "01_성분논문/papers_excluding_explicit_holds.csv")
    )
    checks["readiness_matches_master"] = set(statuses) == set(by_id)
    checks["candidate_ingredient_FKs"] = {r["ingredient_id"] for r in links} <= {
        r["ingredient_id"] for r in rd(baseline / "1_DB표/ingredients.csv")
    }
    checks["retained_raw_SHA_matches"] = all(
        digest(within(output, statuses[pid]["source_file"])) == statuses[pid]["source_sha256"]
        for pid in source_map
    )
    checks["raw_fulltext_count_not_inferred_from_legacy_flags"] = sum(
        s["raw_fulltext_in_package"] for s in statuses.values()
    ) == len(source_map)
    checks["no_metadata_only_or_held_papers_in_RAG_documents"] = all(
        d["paper_id"] in source_map and not statuses[d["paper_id"]]["explicit_hold"]
        for d in documents
    )
    checks["active_and_held_blocks_partition_without_overlap"] = len(active_blocks) + len(
        held_blocks
    ) == len(blocks) and not (
        {b["block_id"] for b in active_blocks} & {b["block_id"] for b in held_blocks}
    )
    checks["default_clean_blocks_exclude_explicit_holds"] = all(
        not statuses[b["paper_id"]]["explicit_hold"]
        for b in jl(output / "06_문헌정제/clean_blocks.jsonl")
    )
    checks["held_raw_files_physically_separated"] = all(
        s["source_file"].startswith("10_보류자료/")
        for s in statuses.values()
        if s["explicit_hold"] and s["raw_fulltext_in_package"]
    )
    checks["block_IDs_unique"] = len({b["block_id"] for b in blocks}) == len(blocks)
    checks["block_exact_duplicates_absent_within_paper"] = len(
        {(b["paper_id"], b["block_type"], b["text"]) for b in blocks}
    ) == len(blocks)
    checks["old_clean_text_and_IDs_preserved"] = all(
        {k: v for k, v in old.items() if k != "source_file"}
        == {k: current[k] for k in old if k != "source_file"}
        for old, current in zip(old_blocks, blocks[: len(old_blocks)], strict=True)
    )
    block_by = {b["block_id"]: b for b in blocks}
    checks["chunk_IDs_unique"] = len({r["chunk_id"] for r in chunks}) == len(chunks)
    checks["chunks_exact_source_slices_and_char_cap"] = all(
        c["text"] == block_by[c["block_id"]]["text"][c["char_start"] : c["char_end"]]
        and len(c["text"]) <= settings["chunk_chars"]
        for c in chunks
    )
    checks["chunks_exclude_holds_and_tables"] = all(
        not statuses[c["paper_id"]]["explicit_hold"]
        and block_by[c["block_id"]]["block_type"] == "paragraph"
        for c in chunks
    )
    checks["RAG_not_production_ready"] = all(not r["production_ready"] for r in chunks + documents)
    chunk_groups = defaultdict(list)
    for row in chunks:
        chunk_groups[row["block_id"]].append((row["char_start"], row["char_end"]))
    covered = True
    for block in blocks:
        if block["block_type"] != "paragraph" or statuses[block["paper_id"]]["explicit_hold"]:
            continue
        ranges = sorted(chunk_groups[block["block_id"]])
        if not ranges or ranges[0][0] != 0 or ranges[-1][1] != len(block["text"]):
            covered = False
        if any(left[1] < right[0] for left, right in zip(ranges, ranges[1:], strict=False)):
            covered = False
    checks["all_candidate_paragraphs_previewed_without_gaps"] = covered
    checks["original_market_fields_preserved"] = all(
        all(row[k] == v for k, v in old.items())
        for old, row in zip(original_market, market[: len(original_market)], strict=True)
    )
    checks["market_new_rows_accounted"] = len(market) == len(original_market) + len(new_market)
    checks["market_scale_conversion_exact_without_FX"] = all(
        Decimal(row["value_in_base_currency"])
        == Decimal(row["value"]) * Decimal(row["original_scale"])
        for row in market
        if row["value_in_base_currency"]
    )
    checks["unverified_original_market_not_normalized"] = all(
        not r["value_in_base_currency"]
        for r in market
        if r["normalization_state"] == "withheld_unit_unverified"
    )
    checks["new_market_not_marked_USD_comparable"] = all(
        r["cross_country_usd_comparable"] == "False" and r["currency"] != "USD"
        for r in market
        if r["origin"] == "latest_collection"
    )
    checks["previous_USD_preferred_view_unchanged"] = digest(
        quality / "05_시장통계/market_size_verified_preferred_view.csv"
    ) == digest(output / "05_시장통계/market_size_verified_preferred_view.csv")
    checks["training_original_fact_service_fact_and_folds_preserved"] = all(
        all(current[k] == v for k, v in old.items())
        for old, current in zip(old_train, train, strict=True)
    )
    checks["training_preparation_and_all_holds_carried"] = len(hold_queue) == len(
        rd(followup / "04_학습전처리/contract_and_jurisdiction_holds.csv")
    ) and all(not r["followup_preprocessing"]["training_ready"] for r in train)
    checks["no_new_training_questions_answers_or_candidates"] = len(train) == len(old_train)
    checks["training_usage_holds_partition_without_fact_loss"] = len(
        jl(output / "09_학습검수/candidates_excluding_usage_holds_NOT_TRAIN_READY.jsonl")
    ) + len(jl(output / "10_보류자료/training_usage_held_candidates_NOT_TRAIN_READY.jsonl")) == len(
        train
    )
    checks["effect_codes_and_grade_trace_unchanged"] = digest(
        quality / "01_성분논문/effect_evidence_status.csv"
    ) == digest(output / "01_성분논문/effect_evidence_status.csv") and digest(
        followup / "01_효능등급/effect_grade_trace.csv"
    ) == digest(output / "11_후속검수/01_효능등급/effect_grade_trace.csv")
    # Serialized read-back catches output/header loss, not just in-memory assertions.
    checks["serialized_master_and_training_roundtrip"] = (
        rd(output / "01_성분논문/papers.csv") == contract_papers
        and jl(output / "09_학습검수/existing_candidates_checked_NOT_TRAIN_READY.jsonl") == train
    )
    independent = verify_integrated(output, check_manifest=False)
    checks.update({"readback_" + key: value for key, value in independent.items()})
    require(
        all(checks.values()),
        "Integrated validation failed: " + str([k for k, v in checks.items() if not v]),
    )
    summary = {
        "version": VERSION,
        "created_at_utc": datetime.now(UTC).isoformat(),
        "papers": {
            "previous": len(old_papers),
            "new_added": len(papers) - len(old_papers),
            "total": len(papers),
            "contract_compatible_master": len(contract_papers),
            "unresolved_identifier_records": len(papers) - len(contract_papers),
            "explicit_holds": len(held_papers),
            "excluding_explicit_holds": len(papers) - len(held_papers),
            "retained_fulltexts": len(source_map),
            "latest_metadata_only": sum(
                s["origin"] == "latest_collection" and not s["raw_fulltext_in_package"]
                for s in statuses.values()
            ),
            "duplicate_exclusions_recorded": len(duplicates),
        },
        "rag": {
            "raw_papers": len(source_map),
            "clean_blocks_total": len(blocks),
            "active_clean_blocks": len(active_blocks),
            "held_clean_blocks": len(held_blocks),
            "document_candidates": len(documents),
            "preview_chunks": len(chunks),
            "production_ready": False,
        },
        "market": {
            "all_version_rows": len(market),
            "source_checked_reference_rows": len(source_checked_market),
            "cross_country_comparison_holds": len(market_holds),
            "target_countries_with_reference": sum(
                bool(r["source_transcribed_rows"]) for r in coverage
            ),
            "common_USD_comparison_completed": False,
        },
        "training": {
            "existing_candidates_preserved": len(train),
            "usage_holds": len(hold_queue),
            "new_answers": 0,
            "training_ready": 0,
        },
        "effect_grade_updated": False,
        "regulation_IDs_assigned": 0,
        "fastmoss_processed": False,
        "database_loaded": False,
        "input_files_unchanged": True,
        "human_review_complete": False,
    }
    wj(output, "processing_summary.json", summary)
    wj(
        output,
        "validation_result.json",
        {
            "passed": True,
            "checks": len(checks),
            "results": checks,
            "note": (
                "통합·정제 정합성 검사. 내용 검수·규제 현행성·RAG 평가·" "최종 학습셋 완료가 아님."
            ),
        },
    )
    wt(
        output,
        "파일목록_SHA256.csv",
        [
            {
                "file": path.relative_to(output).as_posix(),
                "bytes": path.stat().st_size,
                "sha256": digest(path),
            }
            for path in sorted(output.rglob("*"))
            if path.is_file() and path.name != "파일목록_SHA256.csv"
        ],
    )
    verify_integrated(output)
    print(json.dumps(summary, ensure_ascii=False))
    return summary


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("baseline", "quality", "followup", "collection", "supplement", "output"):
        parser.add_argument("--" + name + "-dir", dest=name, type=Path, required=True)
    try:
        run(parser.parse_args(argv))
    except (ValueError, OSError, KeyError, ET.ParseError) as error:
        print(f"통합 전처리 오류: {error}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
