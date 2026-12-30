"""CLI entry point: python -m data.pipelines.market_preprocessing.run_pipeline."""

import argparse
import json
from datetime import UTC, datetime
from pathlib import Path

from .common.cross_checks import cross_checks
from .common.database import audit_database
from .common.inventory import inventory
from .common.manifest import Run, json_write
from .common.provenance import sha256
from .common.quality import quality_report
from .common.source_reports import write_reports
from .processors import (
    customs,
    fastmoss_products,
    fastmoss_reviews,
    manufacturers,
    market_size,
    marketing_calendar,
    price_bands,
    product_master,
    radar_mock,
    review_corpus,
    unit_confirmations,
)

PROCESSORS = [
    "customs",
    "fastmoss_products",
    "fastmoss_reviews",
    "market_size",
    "price_bands",
    "manufacturers",
    "review_corpus",
    "product_master",
    "marketing_calendar",
    "radar_mock",
]
# These read the product rows that fastmoss_products returns.
NEEDS_PRODUCTS = {"fastmoss_reviews", "price_bands", "product_master"}
STOPPABLE = (ValueError, KeyError, OSError, TypeError, AssertionError)


def extension_roots(extensions):
    found = [extensions.get("review_root"), *extensions.get("calendar_inputs", [])]
    return [p for p in [*found, extensions.get("radar_input")] if p]


def processing_steps(run, extensions, only):
    """Name and call of every selected dataset. Delivered sources run only when supplied."""
    shared = {"products": [], "prices": [], "links": {}}
    review_root = extensions.get("review_root")

    def products():
        shared["products"], shared["prices"], shared["links"] = fastmoss_products.process(
            run, review_root
        )

    def reviews():
        text = extensions.get("internal_review_text", False)
        shared["reviews"] = review_corpus.process(run, review_root, text)

    def master():
        if review_root and "reviews" not in shared:
            raise ValueError("reviews stopped, so products seen only there would be missing")
        listings, reviewed = shared.get("reviews") or (
            review_corpus.product_index(run, None),
            set(),
        )
        product_master.process(run, shared["products"], listings, reviewed)

    steps = {
        "customs": lambda: customs.process(run),
        "fastmoss_products": products,
        "fastmoss_reviews": lambda: fastmoss_reviews.process(run, shared["links"]),
        "market_size": lambda: market_size.process(run),
        "price_bands": lambda: price_bands.process(run, shared["prices"]),
        "manufacturers": lambda: manufacturers.process(run),
        "product_master": master,
    }
    if review_root:
        steps["review_corpus"] = reviews
    if paths := extensions.get("calendar_inputs"):
        ledger = extensions.get("calendar_evidence")
        steps["marketing_calendar"] = lambda: marketing_calendar.process(run, paths, ledger)
    if mock := extensions.get("radar_input"):
        steps["radar_mock"] = lambda: radar_mock.process(run, mock)
    selected = set(only or PROCESSORS)
    if missing := set(only or []) - steps.keys():
        raise ValueError(f"Input option missing for: {', '.join(sorted(missing))}")
    if selected & NEEDS_PRODUCTS:
        selected.add("fastmoss_products")
    if "product_master" in selected and review_root:
        selected.add("review_corpus")
    return [(name, steps[name]) for name in PROCESSORS if name in steps and name in selected]


def source_integrity(run):
    changed = [
        r["source_id"]
        for r in run.inventory
        if r.get("sha256") and sha256(Path(r["path"])) != r["sha256"]
    ]
    return {
        "checked": len(run.inventory),
        "changed": changed,
        "status": "FAIL" if changed else "PASS",
    }


def execute(
    roots, output, prior=None, only=None, extensions=None, baseline=None, expected_changes=()
):
    extensions = extensions or {}
    run = Run(output, roots)
    inventory(run, prior)
    steps = processing_steps(run, extensions, only)
    run.extension_files = {
        Path(r["path"])
        for r in run.inventory
        for root in extension_roots(extensions)
        if Path(r["path"]).is_relative_to(root)
    }
    run.evidence["external_evidence_hashes"] = {
        name: sha256(extensions[option])
        for name, option in [("calendar", "calendar_evidence"), ("units", "unit_evidence")]
        if extensions.get(option)
    }
    run.evidence["database"] = run.statuses["existing_fastmoss_database"] = audit_database()
    for name, step in steps:
        try:
            step()
        except STOPPABLE as exc:
            run.stopped(name, exc)  # Independent datasets continue.
        print(f"{name}: {run.statuses[name]['status']}", flush=True)
    if extensions:
        try:
            unit_confirmations.process(run, extensions.get("unit_evidence"))
        except STOPPABLE as exc:
            unit_confirmations.blocked(run, type(exc).__name__)
            run.stopped("unit_confirmations", exc)
    run.evidence["source_integrity"] = source_integrity(run)
    quality_report(run)
    cross_checks(run, baseline, expected_changes)
    run.finish()
    write_reports(run)
    json_write(
        output / "execution_log.json",
        {
            "started_at": run.started,
            "finished_at": datetime.now(UTC).isoformat(),
            "statuses": run.statuses,
            "stopped_processors": run.failures,
            "row_accounting": run.accounting,
            "raw_changed_count": len(run.evidence["source_integrity"]["changed"]),
        },
    )
    return run


def succeeded(run):
    """False makes a scheduler stop before loading. BLOCKED evidence alone is not a failure."""
    checks = run.evidence["quality"]["checks"] + run.evidence["extended_quality"]["checks"]
    missing = any(v.get("reason") == "missing input root" for v in run.statuses.values())
    return not run.failures and not missing and all(c["pass"] for c in checks)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--input",
        action="append",
        type=Path,
        required=True,
        help="Repeat for original and additional raw folders; original root first",
    )
    parser.add_argument("--output-base", required=True, type=Path)
    parser.add_argument("--run-id", default=None)
    parser.add_argument("--prior-audit", type=Path)
    parser.add_argument("--only", nargs="+", choices=PROCESSORS)
    parser.add_argument("--review-root", type=Path)
    parser.add_argument("--calendar-input", action="append", type=Path, default=[])
    parser.add_argument("--calendar-evidence", type=Path)
    parser.add_argument("--radar-input", type=Path)
    parser.add_argument("--unit-evidence", type=Path)
    parser.add_argument("--internal-review-text", action="store_true")
    parser.add_argument("--baseline-results", type=Path)
    parser.add_argument(
        "--expected-change",
        nargs="+",
        default=[],
        help="Datasets allowed to differ from --baseline-results; any other difference fails",
    )
    args = parser.parse_args()
    run_id = args.run_id or datetime.now(UTC).strftime("%Y%m%dT%H%M%S%fZ")
    if Path(run_id).name != run_id or run_id in {".", ".."}:
        parser.error("run-id must be a directory name")
    extensions = {
        k: v
        for k, v in {
            "review_root": args.review_root,
            "calendar_inputs": args.calendar_input,
            "calendar_evidence": args.calendar_evidence,
            "radar_input": args.radar_input,
            "unit_evidence": args.unit_evidence,
            "internal_review_text": args.internal_review_text,
        }.items()
        if v
    }
    roots = list(args.input)
    for path in extension_roots(extensions):
        if path not in roots:
            roots.append(path)
    if missing := [
        str(p) for p in [args.calendar_evidence, args.unit_evidence] if p and not p.is_file()
    ]:
        parser.error("evidence file not found: " + ", ".join(missing))
    run = execute(
        roots,
        args.output_base / run_id,
        args.prior_audit,
        args.only,
        extensions,
        args.baseline_results,
        args.expected_change,
    )
    print(json.dumps({"output": str(run.output), "statuses": run.statuses}, ensure_ascii=False))
    if not succeeded(run):
        raise SystemExit(1)


if __name__ == "__main__":
    main()
