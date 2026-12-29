# ruff: noqa: E501  (긴 검색 조건)
"""성분 조합·상충을 다룬 논문을 성분별로 Europe PMC에서 받아 원본 JSON 그대로 저장한다.

조건: 공개 본문, CC BY·CC0, 발행 연도 제한 없음, 제목·초록에 성분명·피부 관련어가 있고 초록에 조합·안정성 단어가 있음.

  python -m data.pipelines.ingredient_preprocessing.collectors.papers_combo   수집 (중단하면 다시 실행해 이어받는다)
"""

import datetime
import re

from ..common.files import record
from ..common.paths import ROOT
from .papers_broad import API, fetch
from .papers_by_ingredient import SKIN, ingredients, terms

WORDS = [
    "synergistic",
    "synergy",
    "incompatibility",
    "incompatible",
    "photostability",
    "photodegradation",
    "chemical stability",
    "antagonistic",
    "drug interaction",
]
# 성분표 이름과 논문에서 쓰는 이름이 다른 것
EXTRA = {
    "BUTYL METHOXYDIBENZOYLMETHANE": ["avobenzone"],
    "ETHYLHEXYL METHOXYCINNAMATE": ["octinoxate", "octyl methoxycinnamate"],
    "BENZOPHENONE-3": ["oxybenzone"],
    "EPIGALLOCATECHIN GALLATE": ["EGCG"],
    "UBIQUINONE": ["coenzyme Q10"],
    "RETINAL": ["retinaldehyde"],
}


def words(name):
    return terms(name) + EXTRA.get(name, [])


def query(name):
    def both(found):
        return "(" + " OR ".join(f'TITLE:"{w}" OR ABSTRACT:"{w}"' for w in found) + ")"

    return (
        f"{both(words(name))} AND {both(SKIN)} AND ("
        + " OR ".join(f'ABSTRACT:"{w}"' for w in WORDS)
        + ') AND OPEN_ACCESS:y AND IN_EPMC:y AND (LICENSE:"cc by" OR LICENSE:"cc0")'
    )


def main():
    base = ROOT / "조합충돌근거"
    runs = [p for p in base.glob("????-??-??") if not (p / "완료").exists()]
    folder = max(runs) if runs else base / datetime.date.today().isoformat()
    if (folder / "완료").exists():
        print(f"이미 받았습니다: 조합충돌근거/{folder.name}")
        return
    folder.mkdir(parents=True, exist_ok=True)
    names = ingredients()
    for index, name in enumerate(names, 1):
        slug = f"{index:03d}_" + re.sub(r"[^A-Za-z0-9]+", "-", name).strip("-")[:60]
        done = folder / f"{slug}.done"
        if done.exists():
            continue
        cursor, page, got = "*", 1, 0
        while True:
            raw, data = fetch(
                {
                    "query": query(name),
                    "format": "json",
                    "resultType": "core",
                    "pageSize": 1000,
                    "cursorMark": cursor,
                }
            )
            hits, results = data["hitCount"], data["resultList"]["result"]
            (folder / f"{slug}_p{page:02d}.json").write_bytes(raw)
            got += len(results)
            following = data.get("nextCursorMark")
            if not results or got >= hits or not following or following == cursor:
                break
            cursor, page = following, page + 1
        record(
            [
                "Europe PMC (조합·상충)",
                "해당 없음",
                f"조합충돌근거/{folder.name}/{slug}_p*.json",
                API,
                query(name),
                datetime.datetime.now().isoformat(timespec="seconds"),
                "발행 연도 제한 없음",
                got,
                hits,
                "CC BY·CC0",
                f"성분={name}" + ("" if got == hits else " | 건수 불일치"),
            ]
        )
        done.write_text(f"{got}/{hits}\n", encoding="utf-8")
        print(f"[{index}/{len(names)}] {name}: {got:,}/{hits:,}편", flush=True)
    (folder / "완료").write_text(datetime.date.today().isoformat(), encoding="utf-8")
    print("끝.")


if __name__ == "__main__":
    main()
