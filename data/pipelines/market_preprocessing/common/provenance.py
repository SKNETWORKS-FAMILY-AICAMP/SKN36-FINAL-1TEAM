import hashlib
import json
from pathlib import Path
from urllib.parse import urlsplit, urlunsplit


def sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as handle:
        for block in iter(lambda: handle.read(1024 * 1024), b""):
            h.update(block)
    return h.hexdigest()


def stable_id(*values) -> str:
    content = json.dumps(values, ensure_ascii=False, sort_keys=True, default=str)
    return hashlib.sha256(content.encode()).hexdigest()[:24]


def safe_url(value) -> str | None:
    value = str(value or "")
    if not value.startswith(("https://", "http://")):
        return None
    parts = urlsplit(value)
    # Query values may include credentials; preserve only the document URL path.
    return urlunsplit((parts.scheme, parts.netloc.split("@")[-1], parts.path, "", ""))
