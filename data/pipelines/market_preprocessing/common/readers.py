"""No collector or legacy preprocessing code is imported or executed."""

import csv
import io
import json
import re
from pathlib import Path


def text(path: Path) -> str:
    data = path.read_bytes()
    encodings = ["utf-8-sig", "cp949"]
    if data.startswith((b"\xff\xfe", b"\xfe\xff")):
        encodings.insert(0, "utf-16")
    hint = re.search(rb"charset[=\"' :]+([\w-]+)", data[:5000], re.I)
    if hint:
        encodings.append(hint[1].decode("ascii"))
    for encoding in encodings:
        try:
            return data.decode(encoding)
        except (UnicodeError, LookupError):
            continue
    raise ValueError("Unsupported text encoding")


def matrix(path: Path) -> list[list[str]]:
    csv.field_size_limit(20_000_000)
    return list(
        csv.reader(io.StringIO(text(path)), delimiter="\t" if path.suffix == ".tsv" else ",")
    )


def records(path: Path) -> list[dict]:
    arr = matrix(path)
    if not arr:
        return []
    if len(set(arr[0])) != len(arr[0]):
        raise ValueError("Duplicate header: requires dataset-specific multi-header parser")
    if any(len(row) != len(arr[0]) for row in arr[1:]):
        raise ValueError("Ragged CSV rows")
    return [dict(zip(arr[0], row, strict=True)) for row in arr[1:]]


def json_data(path: Path):
    return json.loads(text(path))


def product_records(path: Path) -> list[dict]:
    data = json_data(path)
    return data if isinstance(data, list) else data.get("list", [])
