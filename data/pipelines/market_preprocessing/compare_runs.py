"""Compare deterministic dataset bytes from two completed runs, excluding run timestamps."""

import argparse
import json
from pathlib import Path

from .common.provenance import sha256


def compare(first: Path, second: Path):
    manifests = [
        json.loads((p / "manifest.json").read_text(encoding="utf-8")) for p in [first, second]
    ]
    first_tables, second_tables = manifests[0]["tables"], manifests[1]["tables"]
    names = sorted(set(first_tables) | set(second_tables))
    checks = []
    for name in names:
        paths = [
            root / tables.get(name, {}).get("relative_file", "datasets/" + name + ".jsonl")
            for root, tables in [(first, first_tables), (second, second_tables)]
        ]
        checks.append(
            {
                "dataset": name,
                "equal": all(p.exists() for p in paths) and sha256(paths[0]) == sha256(paths[1]),
            }
        )
    restricted = [p / "restricted" / "reviews_cleaned.jsonl" for p in [first, second]]
    if any(p.exists() for p in restricted):
        equal = all(p.exists() for p in restricted) and sha256(restricted[0]) == sha256(
            restricted[1]
        )
        checks.append({"dataset": "restricted/reviews_cleaned", "equal": equal})
    same_inputs = manifests[0]["data_version"] == manifests[1]["data_version"]
    return {
        "data_version_equal": same_inputs,
        "dataset_checks": checks,
        "pass": same_inputs and all(c["equal"] for c in checks),
        "excluded_from_byte_comparison": "processed_at/start/end log times and run_id",
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("first", type=Path)
    parser.add_argument("second", type=Path)
    args = parser.parse_args()
    result = compare(args.first, args.second)
    destination = args.second / "reproducibility.json"
    with destination.open("x", encoding="utf-8") as handle:
        json.dump(result, handle, ensure_ascii=False, indent=2)
    print(json.dumps(result, ensure_ascii=False))
    if not result["pass"]:
        raise SystemExit(1)


if __name__ == "__main__":
    main()
