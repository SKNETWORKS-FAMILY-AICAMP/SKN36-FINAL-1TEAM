# ruff: noqa: E501  (긴 한국어 안내 문구)
"""화장품·피부 논문의 정보와 초록을 Europe PMC에서 한 번에 받아 원본 JSON 그대로 저장한다.

조건: 2023~2026년, 공개 본문, CC BY·CC0, 제목·초록에 아래 검색어 중 하나가 있음.
성분 연결(식약처 영문명 매핑)은 하지 않는다. 전처리에서 한다.

  python -m data.pipelines.ingredient_preprocessing.collectors.papers_broad --check   건수만 확인
  python -m data.pipelines.ingredient_preprocessing.collectors.papers_broad           수집 (중단하면 다시 실행해 이어받는다)
"""

import datetime
import json
import re
import sys
import time
import urllib.parse
import urllib.request

from ..common.files import record
from ..common.paths import ROOT

API = "https://www.ebi.ac.uk/europepmc/webservices/rest/search?"
WORDS = [
    "cosmetic",
    "cosmetics",
    "cosmeceutical",
    "skincare",
    "skin care",
    "topical",
    "skin aging",
    "skin barrier",
    "skin whitening",
    "hyperpigmentation",
    "acne",
    "moisturizing",
]
QUERY = (
    "("
    + " OR ".join(f'TITLE:"{w}" OR ABSTRACT:"{w}"' for w in WORDS)
    + ")"
    + " AND PUB_YEAR:[2023 TO 2026] AND OPEN_ACCESS:y AND IN_EPMC:y"
    + ' AND (LICENSE:"cc by" OR LICENSE:"cc0")'
)


def fetch(params):
    url = API + urllib.parse.urlencode(params)
    for attempt in range(1, 5):
        try:
            request = urllib.request.Request(url, headers={"User-Agent": "research-collector"})
            with urllib.request.urlopen(request, timeout=180) as response:
                raw = response.read()
            data = json.loads(raw)
            data["hitCount"], data["resultList"]["result"]  # 형식이 다르면 다시 받는다
            return raw, data
        except (OSError, ValueError, KeyError) as error:
            last = f"{type(error).__name__} {getattr(error, 'code', '')}"
            time.sleep(5 * attempt)
    sys.exit(f"요청 실패: {last}. 잠시 뒤 다시 실행하면 이어받습니다.")


def main():
    if "--check" in sys.argv:
        _, data = fetch({"query": QUERY, "format": "json", "resultType": "idlist", "pageSize": 1})
        print(f"검색 건수: {data['hitCount']:,}편")
        return
    base = ROOT / "EuropePMC"
    base.mkdir(exist_ok=True)
    runs = [
        p
        for p in base.iterdir()
        if p.is_dir() and re.fullmatch(r"\d{4}-\d{2}-\d{2}", p.name) and not (p / "완료").exists()
    ]
    folder = max(runs) if runs else base / datetime.date.today().isoformat()
    if (folder / "완료").exists():
        print(f"이미 받았습니다: EuropePMC/{folder.name}")
        return
    folder.mkdir(exist_ok=True)

    cursor, page, got, hits, ids = "*", 0, 0, None, set()
    for path in sorted(folder.glob("page_*.json")):  # 받아 둔 페이지부터 이어받는다
        data = json.loads(path.read_bytes())
        results = data["resultList"]["result"]
        page, got, hits = page + 1, got + len(results), data["hitCount"]
        ids.update(x["id"] for x in results)
        cursor = data.get("nextCursorMark") if results else None

    while cursor and (hits is None or got < hits):
        raw, data = fetch(
            {
                "query": QUERY,
                "format": "json",
                "resultType": "core",
                "pageSize": 1000,
                "cursorMark": cursor,
            }
        )
        results, hits = data["resultList"]["result"], data["hitCount"]
        if not results:
            break
        page, got = page + 1, got + len(results)
        ids.update(x["id"] for x in results)
        temp = folder / "받는중.tmp"
        temp.write_bytes(raw)
        temp.replace(folder / f"page_{page:04d}.json")
        print(f"{page}쪽: {got:,}/{hits:,}편", flush=True)
        following = data.get("nextCursorMark")
        cursor = following if following != cursor else None

    ok = hits is not None and got == hits == len(ids)
    now = datetime.datetime.now().isoformat(timespec="seconds")
    record(
        [
            "Europe PMC",
            "해당 없음",
            f"EuropePMC/{folder.name}/page_*.json",
            API,
            QUERY,
            now,
            "발행 2023~2026",
            got,
            hits,
            "CC BY·CC0",
            "" if ok else f"건수 불일치 | 중복 제외 {len(ids)}편",
        ]
    )
    (folder / "완료").write_text(now, encoding="utf-8")
    print(
        f"끝. 받은 {got:,}편 / 검색 {hits:,}편 / 중복 제외 {len(ids):,}편"
        + ("" if ok else "  ← 불일치")
    )


if __name__ == "__main__":
    main()
