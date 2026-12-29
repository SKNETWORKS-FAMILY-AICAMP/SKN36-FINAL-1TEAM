import json
from collections import defaultdict
from decimal import Decimal
from pathlib import Path

from .manifest import json_write
from .normalization import number
from .provenance import sha256, stable_id


def load_rows(run_path, name):
    path = run_path / "datasets" / (name + ".jsonl")
    if not path.exists():
        path = run_path / "mock_datasets" / (name + ".jsonl")
        if not path.exists():
            return []
    with path.open(encoding="utf-8") as handle:
        return [json.loads(line) for line in handle if line.strip()]


def column_type_valid(value, datatype):
    if value is None:
        return True
    if datatype == "boolean":
        return isinstance(value, bool)
    if datatype in {"numeric", "bigint"}:
        if isinstance(value, bool):
            return False
        try:
            parsed = number(value)
            return parsed is not None and (
                datatype != "bigint" or parsed == parsed.to_integral_value()
            )
        except ValueError:
            return False
    if datatype == "jsonb":
        return isinstance(value, (list, dict))
    return isinstance(value, str)


def quality_report(run):
    checks = []
    sources = {r["source_id"] for r in run.inventory}
    for table, meta in run.tables.items():
        rows = load_rows(run.output, table)
        keys = meta["primary_key_candidate"]
        observed = [tuple(str(r.get(k)) for k in keys) for r in rows]
        checks.append({"check": f"{table}:row_count", "pass": len(rows) == meta["rows"]})
        checks.append({"check": f"{table}:unique_pk", "pass": len(set(observed)) == len(rows)})
        checks.append(
            {
                "check": f"{table}:pk_not_null",
                "pass": all(all(r.get(k) is not None for k in keys) for r in rows),
            }
        )
        checks.append(
            {
                "check": f"{table}:source_fk",
                "pass": all("source_id" not in r or r["source_id"] in sources for r in rows),
            }
        )
        checks.append(
            {
                "check": f"{table}:declared_types",
                "pass": all(
                    column_type_valid(r.get(c["column"]), c["type"])
                    for r in rows
                    for c in meta["columns"]
                ),
            }
        )
        checks.append(
            {
                "check": f"{table}:no_review_text_or_author",
                "pass": all(
                    not (set(r) & {"review_text", "review_id", "username", "author", "email"})
                    for r in rows
                ),
            }
        )
    trade = load_rows(run.output, "trade_monthly_staging")
    before = run.evidence.get("customs", {}).get("before_country_month", [])
    after = {(r["country"], r["month"]): number(r["export_amount_native"]) for r in trade}
    difference = sum(number(r["value"]) != after.get((r["country"], r["month"])) for r in before)
    checks.append({"check": "country_month_export_totals_reconcile", "pass": difference == 0})
    grouped = defaultdict(lambda: [Decimal(0), Decimal(0)])
    for row in before:
        for key in [
            ("country", row["country"]),
            ("month", row["month"]),
            ("year", row["month"][:4]),
        ]:
            grouped[key][0] += number(row["value"])
    for row in trade:
        for key in [
            ("country", row["country"]),
            ("month", row["month"]),
            ("year", row["month"][:4]),
        ]:
            grouped[key][1] += number(row["export_amount_native"])
    reconciliation = [
        {"dimension": k[0], "key": k[1], "before": v[0], "after": v[1], "difference": v[1] - v[0]}
        for k, v in sorted(grouped.items())
    ]
    checks.append(
        {
            "check": "country_month_year_export_totals",
            "pass": all(r["difference"] == 0 for r in reconciliation),
        }
    )
    json_write(run.output / "trade_reconciliation.json", reconciliation)
    checks.append(
        {
            "check": "source_hashes_unchanged",
            "pass": not run.evidence["source_integrity"]["changed"],
        }
    )
    run.evidence["quality"] = {
        "checks": checks,
        "passed": sum(c["pass"] for c in checks),
        "total": len(checks),
    }
    # Data version tracks inputs/config/code, not the wall-clock run time.
    package = Path(__file__).resolve().parents[1]
    run.evidence["data_version"] = stable_id(
        sorted((s["source_id"], s.get("sha256")) for s in run.inventory),
        [
            (p.relative_to(package).as_posix(), sha256(p))
            for p in sorted(package.rglob("*"), key=lambda p: p.relative_to(package).as_posix())
            if p.suffix in {".py", ".json"} and "tests" not in p.parts
        ],
        run.evidence.get("external_evidence_hashes", {}),
    )
