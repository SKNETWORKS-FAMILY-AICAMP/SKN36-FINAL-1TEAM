# ruff: noqa: E501  (긴 한국어 안내 문구)
"""논문에 사용·보류·제외 표시를 한다. 원본은 읽기만 하고 결과는 전처리/ 폴더에 쓴다.

  python -m data.pipelines.ingredient_preprocessing.processors.paper_filter --check   건수만 확인
  python -m data.pipelines.ingredient_preprocessing.processors.paper_filter           전처리/ 에 저장

단어로 거르는 1차 선별이라 정확하지 않다. 보류는 버리지 않으며 표본을 사람이 확인한다.
"""

import collections
import json
import random
import re
import sys

from ..common.artifacts import artifact_path, resolve_read_path
from ..common.files import read_csv, write_csv
from ..common.paths import ROOT

# "topical" 은 안약·마취 연구에도 쓰여 피부 단어에 넣지 않는다
SKIN = re.compile(
    r"(?i)\b(skin|cutaneous|cosme\w*|derm\w*|epiderm\w*|transderm\w*|keratinocytes?|"
    r"fibroblasts?|melan(?:in|ocytes?|ogenesis)|acne|wrinkl\w*|psoria\w*|eczema)\b"
)
TOPICAL = re.compile(
    r"(?i)\b(topical\w*|cosme\w*|skin[- ]?care|applied to the skin|creams?|emulsions?|lotions?)\b"
)
# 몸속 물질이거나 다른 뜻으로도 쓰이는 검색 이름 (예: retinal = 망막의)
AMBIGUOUS = {
    "ADENOSINE",
    "ARGININE",
    "ASCORBIC-ACID",
    "CHOLESTEROL",
    "GLUCOSE",
    "GLUTATHIONE",
    "GLYCINE",
    "LACTIC-ACID",
    "PROLINE",
    "RETINAL",
    "SERINE",
    "UREA",
}
CORRECTED = re.compile(r"(?i)^\s*(retract|correction|corrigendum|erratum|expression of concern)")
STUDY = {
    "study_human": r"(?i)\b(participants|volunteers|subjects|patients|randomi[sz]ed|clinical trial)\b",
    "study_animal": r"(?i)\b(mice|mouse|rats?|murine|rabbits?)\b",
    "study_cell": r"(?i)\b(in vitro|cell line|keratinocytes?|fibroblasts?|melanocytes?|HaCaT|B16)\b",
}


def load():
    papers, broad, queries = {}, set(), collections.defaultdict(set)
    for path in sorted((ROOT / "EuropePMC").glob("*/*.json")):
        ingredient = re.match(r"\d+_(.+)_p\d+$", path.stem)
        for item in json.loads(path.read_bytes())["resultList"]["result"]:
            papers[item["id"]] = item
            if ingredient:
                queries[item["id"]].add(ingredient[1])
            else:
                broad.add(item["id"])
    return papers, broad, queries


def judge(item, broad, names, seen_doi):
    title, abstract = item.get("title") or "", item.get("abstractText") or ""
    kinds = str(item.get("pubTypeList", "")).lower()
    doi = (item.get("doi") or "").lower()
    if doi and doi in seen_doi:
        return "제외", "DOI 중복"
    seen_doi.add(doi)
    if not abstract:
        return "제외", "초록 없음"
    if CORRECTED.match(title) or re.search(
        "retracted publication|retraction of publication|published erratum", kinds
    ):
        return "제외", "철회·정정"
    both = title + " " + abstract
    if not SKIN.search(both):
        return "보류", "피부·화장품 단어 없음"
    if not broad and names and names <= AMBIGUOUS and not TOPICAL.search(both):
        return "보류", "뜻이 여럿인 성분명으로만 검색됨"
    return "사용", ""


def main(*, check=False):
    papers, broad, queries = load()
    rows, seen_doi = [], set()
    for key in sorted(papers):
        item = papers[key]
        abstract = item.get("abstractText") or ""
        status, reason = judge(item, key in broad, queries.get(key, set()), seen_doi)
        rows.append(
            [
                key,
                item.get("pmid", ""),
                item.get("pmcid", ""),
                item.get("doi", ""),
                item.get("pubYear", ""),
                " ".join((item.get("title") or "").split()),
                status,
                reason,
                "Y" if "review" in str(item.get("pubTypeList", "")).lower() else "",
                *["Y" if re.search(p, abstract) else "" for p in STUDY.values()],
                "auto",
            ]
        )
    header = [
        "paper_id",
        "pmid",
        "pmcid",
        "doi",
        "year",
        "title",
        "status",
        "reason",
        "is_review",
        *STUDY,
        "review_status",
    ]
    status = collections.Counter(r[6] for r in rows)
    print(f"논문 {len(rows):,}편: " + " / ".join(f"{k} {v:,}" for k, v in status.most_common()))
    for reason, count in collections.Counter((r[6], r[7]) for r in rows if r[7]).most_common():
        print(f"  {reason[0]} - {reason[1]}: {count:,}")
    print(f"사용 중 종설 {sum(r[6] == '사용' and r[8] == 'Y' for r in rows):,}")
    if check:
        return
    write_csv(artifact_path("paper_screening.csv"), header, rows)
    write_csv(artifact_path("paper_exclusions.csv"), header, [r for r in rows if r[6] == "제외"])
    held = [r for r in rows if r[6] == "보류"]
    sample = artifact_path("paper_review_sample.csv")
    checked = {}  # 사람이 적은 값은 다시 만들어도 남긴다
    if resolve_read_path(sample).exists():
        checked = {r["paper_id"]: r["실제로_무관"] for r in read_csv(sample)}
    write_csv(
        artifact_path("paper_review_sample.csv"),
        header + ["실제로_무관"],
        [r + [checked.get(r[0], "")] for r in random.Random(0).sample(held, min(50, len(held)))],
    )
    write_csv(
        artifact_path("paper_search_ingredients.csv"),
        ["paper_id", "query_name", "ambiguous_name"],
        [
            [key, name, "Y" if name in AMBIGUOUS else ""]
            for key in sorted(queries)
            for name in sorted(queries[key])
        ],
    )
    print(
        "저장: 전처리/paper_screening.csv, paper_exclusions.csv, paper_review_sample.csv, paper_search_ingredients.csv"
    )


if __name__ == "__main__":
    main(check="--check" in sys.argv)
