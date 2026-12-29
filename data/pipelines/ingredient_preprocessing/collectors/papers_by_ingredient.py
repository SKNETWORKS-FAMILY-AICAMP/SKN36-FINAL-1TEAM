# ruff: noqa: E501  (긴 한국어 안내 문구)
"""성분별로 Europe PMC 논문 정보와 초록을 받아 원본 JSON 그대로 저장한다. 넓은 범위 수집의 보충용.

성분 목록: config/paper_search_ingredients.csv
조건: 2023~2026년, 공개 본문, CC BY·CC0, 제목·초록에 성분명과 피부 관련어가 함께 있음.

  python -m data.pipelines.ingredient_preprocessing.collectors.papers_by_ingredient --check   성분 수와 예시 건수만 확인
  python -m data.pipelines.ingredient_preprocessing.collectors.papers_by_ingredient           수집 (중단하면 다시 실행해 이어받는다)
"""

import csv
import datetime
import re
import sys

from ..common.files import record
from ..common.paths import CONFIG, ROOT
from .papers_broad import API, fetch

# 검색할 성분 목록
LIST = CONFIG / "paper_search_ingredients.csv"
SKIN = [
    "skin",
    "cosmetic",
    "cosmetics",
    "topical",
    "dermal",
    "epidermal",
    "keratinocyte",
    "keratinocytes",
    "fibroblast",
    "fibroblasts",
    "melanocyte",
    "melanocytes",
    "melanin",
    "melanogenesis",
    "acne",
]
# 논문에서 흔히 쓰는 다른 이름
SYNONYMS = {
    "NIACINAMIDE": ["nicotinamide"],
    "ASCORBIC ACID": ["vitamin C"],
    "TOCOPHEROL": ["vitamin E"],
    "PANTHENOL": ["dexpanthenol"],
    "SODIUM DNA": ["polydeoxyribonucleotide", "PDRN"],
    "BIS-ETHYLHEXYLOXYPHENOL METHOXYPHENYL TRIAZINE": ["bemotrizinol"],
}
DONE_FILTER = (
    'PUB_YEAR:[2023 TO 2026] AND OPEN_ACCESS:y AND IN_EPMC:y AND (LICENSE:"cc by" OR LICENSE:"cc0")'
)


def ingredients():
    with LIST.open(encoding="utf-8-sig", newline="") as file:
        return [row["영문명"] for row in csv.DictReader(file)]


def terms(name):
    """성분표 이름을 논문에서 쓰는 검색어로 바꾼다."""
    lower = re.sub(r"\s*\([^)]*\)", "", name.lower()).strip()
    plant = re.match(
        r"([a-z]+ [a-z\-]+) (?:.* )?(?:leaf|root|fruit|seed|flower|extract|bark|oil|juice|water|butter|"
        r"peel|stem|bran|kernel)\b",
        lower,
    )
    return [plant[1] if plant else lower] + SYNONYMS.get(name, [])


def query(name):
    def field(words):
        return "(" + " OR ".join(f'TITLE:"{w}" OR ABSTRACT:"{w}"' for w in words) + ")"

    return f"{field(terms(name))} AND {field(SKIN)} AND {DONE_FILTER}"


def main():
    names = ingredients()
    if "--check" in sys.argv:
        print(f"성분 {len(names)}개")
        for name in ("BAKUCHIOL", "GLABRIDIN", "NIACINAMIDE"):
            _, data = fetch(
                {"query": query(name), "format": "json", "resultType": "idlist", "pageSize": 1}
            )
            print(f"  {name}: {data['hitCount']:,}편")
        return
    base = ROOT / "EuropePMC"
    runs = [p for p in base.glob("*_성분별") if not (p / "완료").exists()]
    folder = max(runs) if runs else base / f"{datetime.date.today().isoformat()}_성분별"
    if (folder / "완료").exists():
        print(f"이미 받았습니다: EuropePMC/{folder.name}")
        return
    folder.mkdir(parents=True, exist_ok=True)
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
        now = datetime.datetime.now().isoformat(timespec="seconds")
        record(
            [
                "Europe PMC",
                "해당 없음",
                f"EuropePMC/{folder.name}/{slug}_p*.json",
                API,
                query(name),
                now,
                "발행 2023~2026",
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
