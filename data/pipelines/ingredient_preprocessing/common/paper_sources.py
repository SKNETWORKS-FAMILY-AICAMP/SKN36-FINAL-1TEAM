"""조합 후보가 참조하는 논문의 원본과 검색어를 찾는다."""

import collections
import json
import re

from .paths import ROOT


def combo_records(wanted):
    records, queries = {}, collections.defaultdict(set)
    for path in sorted((ROOT / "조합충돌근거").glob("*/*.json")):
        match = re.match(r"\d+_(.+)_p\d+$", path.stem)
        for item in json.loads(path.read_bytes())["resultList"]["result"]:
            key = item["id"]
            if key not in wanted:
                continue
            records.setdefault(key, item)
            if match:
                queries[key].add(match[1])
    missing = wanted - records.keys()
    if missing:
        raise ValueError(f"조합 논문 원본 없음: {', '.join(sorted(missing))}")
    return records, queries
