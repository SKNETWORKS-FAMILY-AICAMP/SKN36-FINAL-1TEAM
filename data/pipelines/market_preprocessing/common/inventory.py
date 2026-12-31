"""Four-root inventory. Excluded domains are hash-inventoried, never processed."""

import ast
import csv
import json
import struct
import xml.etree.ElementTree as ET
import zlib
from collections import Counter, defaultdict
from pathlib import Path

from .documents import hwp_body_text
from .manifest import json_write
from .provenance import sha256, stable_id
from .readers import json_data, matrix, text

EXCLUDED_PARTS = {"논문", "규제원문", "규제표", "성분효능", "trends"}
PRIOR_FILES = [
    "00_검수결과_먼저읽기.md",
    "01_inventory.csv",
    "02_profiles.json",
    "03_deep_evidence.json",
    "02_품질검수.md",
    "03_화면매핑.csv",
    "04_자동화설계.csv",
    "05_작업체크리스트.csv",
]
CSV_FIELDS = [
    "input_index",
    "relative_path",
    "bytes",
    "format",
    "source_id",
    "sha256",
    "rows",
    "columns",
    "scope",
    "classification",
    "read_status",
    "reason",
    "copy_of_original_root",
]


def classify(path: Path, header) -> str:
    names = set(header)
    if "iso3" in names and "수출금액_천달러" in names:
        return "existing_preprocessing_output_reference_only"
    if "HS코드" in names and "수출 금액(달러)" in names:
        return "official_customs_api_extract"
    if "HS코드" in names and "수출 금액" in names:
        return "official_download_candidate"
    if {"INDUTY", "ENTP_SEQ"} <= names or "MAKE_MATERIAL_FLAG" in names:
        return "official_api_extract_candidate"
    if "처리" in names or "MOQ조건" in names or "MOQ 조건" in names:
        return "manual_evidence_review_required"
    if "담당" in names or "예상크레딧" in names or "사용(O)" in names:
        return "internal_collection_plan_not_observations"
    if "month" in names and "rank" in names:
        return "flattened_analysis_reference_only"
    if path.suffix == ".py":
        return "legacy_code_reference_only_never_execute"
    if path.suffix == ".json":
        return "structured_response_candidate_needs_provenance"
    if path.suffix in {".pdf", ".hwp", ".doc", ".html"}:
        return "document_evidence_candidate"
    return "origin_or_transformation_unknown"


def read_prior_audit(run, prior):
    """Earlier audit results by path. Used to compare hashes and explain old failures only."""
    if not prior:
        return {}
    candidates = sorted(prior.rglob("01_inventory.json"))
    inspected = []
    for filename in PRIOR_FILES:
        paths = sorted(prior.rglob(filename))
        if paths:
            inspected.append(
                {
                    "file": filename,
                    "sha256": sha256(paths[0]),
                    "characters_read": len(text(paths[0])),
                    "usage": "audit_reference_only",
                }
            )
    run.evidence["previous_audit_read"] = inspected
    return {x["path"]: x for x in json_data(candidates[0])} if candidates else {}


def inspect_excluded(path, row, old):
    """Another team's domain: hash only. Recheck an old XML failure, never the content."""
    if old.get("read_status") == "WARNING":
        row["read_status"] = "WARNING"
        row["reason"] = "Prior document body remains unverified; excluded domain"
    if old.get("read_status") == "FAIL" and path.suffix == ".xml":
        ET.parse(path)
    row["rows"] = old.get("rows_or_documents") if row["matches_previous_audit_hash"] else None


def inspect_document(path, row):
    if path.suffix == ".pdf":
        try:
            from pypdf import PdfReader

            row["rows"] = len(PdfReader(path).pages)
            row["reason"] = "page tree checked; full body not parsed"
        except ImportError:
            row["read_status"] = "WARNING"
            row["reason"] = "PDF bytes readable; optional pypdf unavailable"
        return
    try:
        row["text_characters"] = len(hwp_body_text(path))
        row["reason"] = "HWP5 body records parsed; domain claims not verified"
    except (ValueError, IndexError, StopIteration, UnicodeError, struct.error, zlib.error):
        row["read_status"] = "WARNING"
        row["reason"] = "Unsupported compound body; manual document review required"


def inspect_content(path, row):
    if path.suffix in {".csv", ".tsv"}:
        data = matrix(path)
        row["rows"] = max(0, len(data) - 1)
        row["columns"] = data[0] if data else []
        row["classification"] = classify(path, row["columns"])
    elif path.suffix == ".json":
        data = json_data(path)
        row["rows"] = len(data) if isinstance(data, list) else None
        row["columns"] = list(data)[:100] if isinstance(data, dict) else []
        row["classification"] = classify(path, row["columns"])
    elif path.suffix in {".html", ".txt", ".md", ".py"}:
        content = text(path)
        if path.suffix == ".py":
            ast.parse(content)
        row["classification"] = classify(path, [])
    elif path.suffix in {".hwp", ".doc", ".pdf"}:
        inspect_document(path, row)
        row["classification"] = classify(path, [])


def inspect_file(index, path, relative, old):
    row = {
        "input_index": index,
        "relative_path": relative.as_posix(),
        "path": str(path),
        "bytes": path.stat().st_size,
        "format": path.suffix,
        "source_id": stable_id(index, relative.as_posix()),
        "rows": None,
        "columns": [],
        "read_status": "PASS",
        "classification": "inventory_only",
    }
    try:
        row["sha256"] = sha256(path)
        if old.get("read_status") in {"FAIL", "WARNING"}:
            row["previous_status"] = old["read_status"]
        row["matches_previous_audit_hash"] = old.get("sha256") == row["sha256"]
        excluded = bool(set(relative.parts) & EXCLUDED_PARTS)
        row["scope"] = "excluded_inventory_only" if excluded else "candidate"
        if excluded:
            inspect_excluded(path, row, old)
        else:
            inspect_content(path, row)
    except (ValueError, OSError, ET.ParseError, csv.Error, SyntaxError) as exc:
        row["read_status"] = "FAIL"
        row["reason"] = type(exc).__name__  # no potentially sensitive payload.
    return row


def mark_copies(rows):
    hashes = defaultdict(list)
    for row in rows:
        hashes[row.get("sha256", row["source_id"])].append(row["source_id"])
    first_root = {row["source_id"] for row in rows if row["input_index"] == 0}
    for row in rows:
        row["same_hash_sources"] = hashes.get(row.get("sha256"), [])
        row["classification_basis"] = "content schema/AST/container plus source context"
        if first_root & (set(row["same_hash_sources"]) - {row["source_id"]}):
            row["copy_of_original_root"] = True
    return sum(len(v) > 1 for v in hashes.values())


def write_inventory(run):
    json_write(run.output / "inventory.json", run.inventory)
    with (run.output / "inventory.csv").open("w", encoding="utf-8-sig", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=CSV_FIELDS, extrasaction="ignore")
        writer.writeheader()
        for row in run.inventory:
            writer.writerow({**row, "columns": json.dumps(row["columns"], ensure_ascii=False)})


def inventory(run, prior: Path | None = None):
    previous = read_prior_audit(run, prior)
    for index, root in enumerate(run.roots):
        if not root.exists():
            run.statuses[f"input_{index}"] = {"status": "BLOCKED", "reason": "missing input root"}
            continue
        files = [root] if root.is_file() else [p for p in root.rglob("*") if p.is_file()]
        base = root.parent if root.is_file() else root
        # POSIX order: Windows and Linux must pick the same first copy of a repeated file.
        for path in sorted(files, key=lambda p: p.relative_to(base).as_posix()):
            old = previous.get(str(path), {})
            run.inventory.append(inspect_file(index, path, path.relative_to(base), old))
        print(f"inventory input {index}: done", flush=True)
    duplicate_groups = mark_copies(run.inventory)
    write_inventory(run)
    by_root = defaultdict(list)
    for row in run.inventory:
        by_root[row["input_index"]].append(row)
    run.evidence["inventory"] = {
        "roots": {
            str(i): {
                "files": len(by_root[i]),
                "duplicates_of_original": sum(
                    r.get("copy_of_original_root", False) for r in by_root[i]
                ),
            }
            for i in range(len(run.roots))
        },
        "read_status": dict(Counter(r["read_status"] for r in run.inventory)),
        "duplicate_hash_groups": duplicate_groups,
        "prior_issues": [r for r in run.inventory if r.get("previous_status")],
    }


def unique_sources(run, predicate):
    seen = set()
    for row in run.inventory:
        if row["read_status"] != "PASS" or not predicate(row):
            continue
        if row["sha256"] in seen:
            continue
        seen.add(row["sha256"])
        yield row, Path(row["path"])
