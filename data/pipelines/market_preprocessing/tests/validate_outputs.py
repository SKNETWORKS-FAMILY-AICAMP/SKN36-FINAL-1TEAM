"""Independent post-run validation/profiling CLI; never changes input datasets."""

import argparse
import json
from decimal import Decimal, InvalidOperation
from pathlib import Path

from data.pipelines.market_preprocessing.common.quality import load_rows


def validate(path: Path):
    manifest = json.loads((path / "manifest.json").read_text(encoding="utf-8"))
    tables = {}
    for name, schema in manifest["tables"].items():
        rows = load_rows(path, name)
        columns = {}
        for spec in schema["columns"]:
            key = spec["column"]
            values = [r.get(key) for r in rows]
            missing = sum(v is None or v == "" for v in values)
            entry = {"null_or_empty": missing, "observed_rows": len(rows)}
            if spec["type"] in {"numeric", "bigint"}:
                numeric = []
                invalid = 0
                for value in values:
                    if value is None:
                        continue
                    try:
                        parsed = Decimal(str(value))
                        if not parsed.is_finite():
                            raise InvalidOperation
                        numeric.append(parsed)
                    except InvalidOperation:
                        invalid += 1
                entry.update(
                    {
                        "invalid_numeric": invalid,
                        "minimum": str(min(numeric)) if numeric else None,
                        "maximum": str(max(numeric)) if numeric else None,
                        "actual_zero_count": sum(v == 0 for v in numeric),
                        "negative_count": sum(v < 0 for v in numeric),
                    }
                )
            if key in {
                "country",
                "country_context",
                "product_type",
                "product_type_candidate",
                "currency",
                "validation_status",
                "comparability",
            }:
                entry["distribution"] = {str(v): values.count(v) for v in set(values)}
            columns[key] = entry
        tables[name] = {"rows": len(rows), "columns": columns}
    invalid_count = sum(
        c.get("invalid_numeric", 0) for t in tables.values() for c in t["columns"].values()
    )
    return {
        "tables": tables,
        "invalid_numeric_count": invalid_count,
        "note": "NULL is not zero. Numeric validity does not approve scope/unit/rights.",
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("run", type=Path)
    args = parser.parse_args()
    result = validate(args.run)
    with (args.run / "quality_validation.json").open("x", encoding="utf-8") as handle:
        json.dump(result, handle, ensure_ascii=False, indent=2)
    print(
        json.dumps(
            {
                "tables": len(result["tables"]),
                "invalid_numeric_count": result["invalid_numeric_count"],
            }
        )
    )
    if result["invalid_numeric_count"]:
        raise SystemExit(1)


if __name__ == "__main__":
    main()
