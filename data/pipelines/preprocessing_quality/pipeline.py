"""Validate external packages, then write a separate offline quality supplement."""

from __future__ import annotations

import csv
import re
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from ._io import (
    BuildContext,
    QualityConfig,
    QualityError,
    contained_file,
    file_sha256,
    normalize_doi,
    normalize_name,
    read_csv,
    read_jsonl,
)
from .catalogs import bibliography, ingredient_indexes, source_catalog
from .evidence import evidence_gates, rag_cleaning, training_checks
from .schemas import BASELINE_HEADERS, NEO_HEADERS, NEW_PAPER_HEADERS, SUPPLEMENT_HEADERS
from .tables import manufacturer_tables, market_versions, regulation_queues


def _load_table(path: Path, expected: tuple[str, ...]) -> list[dict[str, str]]:
    if not path.is_file():
        raise QualityError(f"입력 CSV가 없습니다: {path.name}")
    with path.open(encoding="utf-8-sig", newline="") as stream:
        header = csv.DictReader(stream).fieldnames or []
    missing = set(expected) - set(header)
    if missing:
        raise QualityError(f"{path.name}: 필요한 열이 없습니다: {', '.join(sorted(missing))}")
    return read_csv(path)


def _require_unique(rows: list[dict], column: str, label: str) -> None:
    values = [row[column] for row in rows]
    if not all(values) or len(values) != len(set(values)):
        raise QualityError(f"{label}: {column} 공백 또는 중복이 있습니다.")


def load_inputs(ctx: BuildContext) -> dict[str, list[dict]]:
    """Fail before output creation for missing schema, foreign IDs or invalid source files."""
    data = {}
    for name, header in BASELINE_HEADERS.items():
        path = ctx.baseline / "1_DB표" / f"{name}.csv"
        data[name] = _load_table(path, header)
        ctx.input_paths.append(path)
    for table in ("ingredients", "papers", "sources", "countries"):
        if not data[table]:
            raise QualityError(f"기준표가 비어 있습니다: {table}")
    neo = ctx.baseline / "2_Neo4j용/evidence_neo4j.csv"
    data["neo"] = _load_table(neo, NEO_HEADERS)
    ctx.input_paths.append(neo)
    manifest = ctx.config.manifest_path()
    data["newpapers"] = _load_table(manifest, NEW_PAPER_HEADERS)
    ctx.input_paths.append(manifest)
    for filename, header in SUPPLEMENT_HEADERS.items():
        path = ctx.supplement / filename
        _load_table(path, header)
        ctx.input_paths.append(path)

    for table, key in [
        ("ingredients", "ingredient_id"),
        ("papers", "paper_id"),
        ("sources", "source_id"),
        ("countries", "country_code"),
        ("regulations", "reg_id"),
        ("neo", "evidence_key"),
        ("newpapers", "paper_id"),
    ]:
        _require_unique(data[table], key, table)
    ingredient_ids = {r["ingredient_id"] for r in data["ingredients"]}
    paper_ids = {r["paper_id"] for r in data["papers"]}
    for table, columns in [
        ("ingredient_aliases", ("ingredient_id",)),
        ("regulations", ("ingredient_id",)),
        ("neo", ("ingredient_id", "ingredient_b")),
    ]:
        if any(r[c] and r[c] not in ingredient_ids for r in data[table] for c in columns):
            raise QualityError(f"{table}: 기준표에 없는 성분 ID가 있습니다.")
    if any(r["paper_id"] not in paper_ids for r in data["neo"]):
        raise QualityError("기존 근거에 기준표에 없는 논문 ID가 있습니다.")

    raw_manifest = read_csv(ctx.supplement / "원문출처_manifest.csv")
    source_hashes = {}
    source_paper_ids = {}
    for row in raw_manifest:
        path = contained_file(ctx.supplement, row["file"])
        if not re.fullmatch(r"[0-9a-fA-F]{64}", row["sha256"]):
            raise QualityError(f"원문 SHA256 형식이 다릅니다: {path.name}")
        if file_sha256(path).lower() != row["sha256"].lower():
            raise QualityError(f"원문 해시가 수집 manifest와 다릅니다: {path.name}")
        if path in source_hashes:
            raise QualityError(f"원문 manifest 파일이 중복됩니다: {path.name}")
        source_hashes[path] = row["sha256"]
        source_paper_ids[path] = row.get("paper_id", "")
        ctx.input_paths.append(path)
    known_dois = {normalize_doi(r["doi"]) for r in data["papers"] if r["doi"]}
    known_titles = {normalize_name(r["title"]) for r in data["papers"]}
    known_papers = set(paper_ids)
    for row in data["newpapers"]:
        key = normalize_doi(row["doi"])
        title_key = normalize_name(row["title"])
        if (
            row["paper_id"] in known_papers
            or (key and key in known_dois)
            or title_key in known_titles
        ):
            raise QualityError("추가 논문 ID·DOI·제목이 기존 또는 추가 목록과 중복됩니다.")
        known_papers.add(row["paper_id"])
        if key:
            known_dois.add(key)
        known_titles.add(title_key)
        if row["license"].strip().casefold() != "cc by":
            raise QualityError("추가 논문의 라이선스가 수집 계약 CC BY와 다릅니다.")
        if row["disposition"] not in ("검토 후보", "보류"):
            raise QualityError("추가 논문 검토 상태는 검토 후보 또는 보류여야 합니다.")
        ids = row["candidate_ingredient_ids"].split(";")
        if not set(ids) <= ingredient_ids:
            raise QualityError("신규 논문의 검토 대상 성분 ID가 기준표에 없습니다.")
        path = contained_file(ctx.supplement, row["fulltext_file"])
        if path.suffix.lower() != ".xml" or path not in source_hashes:
            raise QualityError("추가 논문 XML이 원문 manifest에 없습니다.")
        if source_paper_ids[path] != row["paper_id"]:
            raise QualityError("추가 논문과 원문 manifest의 논문 ID가 다릅니다.")

    train_path = ctx.baseline / "4_sLLM학습후보/evidence_candidates.jsonl"
    if not train_path.is_file():
        raise QualityError("기존 학습 후보 JSONL이 없습니다.")
    rows = read_jsonl(train_path)
    for row in rows:
        if not isinstance(row.get("fact", {}).get("source_ids"), list):
            raise QualityError("학습 후보의 fact.source_ids는 목록이어야 합니다.")
        if not isinstance(row.get("fold"), int) or not isinstance(
            row.get("service_deferred"), bool
        ):
            raise QualityError("학습 후보의 fold 또는 service_deferred 형식이 다릅니다.")
    ctx.input_paths.append(train_path)
    ctx.input_paths = list(dict.fromkeys(ctx.input_paths))
    return data


def build(config: QualityConfig) -> dict[str, Any]:
    """Create review artifacts. No call performs loading, grading or network collection."""
    config.validate_output(building=True)
    ctx = BuildContext(config)
    data = load_inputs(ctx)
    before = {path: file_sha256(path) for path in ctx.input_paths}
    config.output.mkdir(parents=True, exist_ok=True)
    bibliography(ctx, data)
    lookup, strict = ingredient_indexes(ctx, data)
    evidence_gates(ctx, data)
    regulation_queues(ctx, data, lookup, strict)
    manufacturer_tables(ctx, data)
    market_versions(ctx, data)
    rag_cleaning(ctx, data)
    source_catalog(ctx, data)
    training_checks(ctx, data)
    for path, expected in before.items():
        if file_sha256(path) != expected:
            raise QualityError(f"처리 중 입력 파일이 바뀌었습니다: {path.name}")
    ctx.write_csv(
        "07_출처검증/input_fingerprints.csv",
        [{"path": str(path), "sha256": digest} for path, digest in before.items()],
    )
    ctx.write_json(
        "input_locations.json",
        {"baseline": str(config.baseline), "supplement": str(config.supplement)},
    )
    ctx.write_json(
        "preview_settings.json",
        {"chunk_chars": config.chunk_chars, "overlap_chars": config.overlap_chars},
    )
    summary = {
        "version": config.version,
        "created_at_utc": datetime.now(UTC).isoformat(),
        "counts": ctx.counts,
        "input_files_unchanged": True,
        "fastmoss_processed": False,
        "database_loaded": False,
        "api_changed": False,
        "human_review_completed": False,
    }
    ctx.write_json("processing_summary.json", summary)
    return summary
