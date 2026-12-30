"""검수용 외부 파일의 호스트·경로·해시를 확인한다. 네트워크 요청은 하지 않는다."""

import hashlib
import json
from urllib.parse import urlparse

from .paths import ROOT, relative


def verified_assets(folder, allowed_hosts):
    result = {}
    for manifest in sorted((ROOT / folder).glob("*/inventory.json")):
        for row in json.loads(manifest.read_text(encoding="utf-8")):
            if row["status"] != "FETCHED":
                continue
            if urlparse(row["url"]).hostname not in allowed_hosts:
                raise ValueError("확인하지 않은 검수 원문 호스트")
            path = (manifest.parent / row["file"]).resolve()
            if not path.is_relative_to(manifest.parent.resolve()):
                raise ValueError("수집 폴더 밖 원문 경로")
            if hashlib.sha256(path.read_bytes()).hexdigest() != row["sha256"]:
                raise ValueError("검수 원문 해시 불일치")
            result[row.get("name") or row["query_name"]] = {
                **row,
                "source_file": relative(path),
                "path": path,
            }
    return result
