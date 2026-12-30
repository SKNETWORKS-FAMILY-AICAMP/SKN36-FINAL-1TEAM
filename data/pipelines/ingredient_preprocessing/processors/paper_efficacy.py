"""논문 초록에서 성분명·결과·피부 관련 표현이 함께 있는 문장을 검토 후보로 저장한다.

효능 판정이 아니다. 원문 문장과 출처를 유지하며 사람 승인은 자동으로 하지 않는다.
"""

import collections
import hashlib
import html
import re
import sys

from ..common.artifacts import artifact_path, resolve_read_path
from ..common.files import read_csv, write_csv
from ..common.paths import latest_delivery

OUTCOMES = {
    "hydration": r"\bhydrat\w*|\bmoisturi\w*|\bwater loss\b|\bTEWL\b",
    "wrinkles": r"\bwrinkl\w*|\bphotoag\w*|\bskin elasticity\b",
    "pigmentation": r"\bmelan\w*|\bpigment\w*|\btyrosinase\b",
    "acne": r"\bacne\b|\bsebum\b|\bcomed\w*",
    "barrier": r"\bskin barrier\b|\bbarrier function\b",
    "inflammation": r"\binflamm\w*|\berythema\b|\bredness\b",
    "antioxidant": r"\bantioxid\w*|\boxidative stress\b|\bfree radical\w*",
}
RESULT = re.compile(
    r"\b(improv\w*|reduc\w*|decreas\w*|increas\w*|inhibit\w*|enhanc\w*|"
    r"suppress\w*|attenuat\w*|prevent\w*|demonstrat\w*|showed|shown)\b",
    re.I,
)
NEGATION = re.compile(r"\b(no|not|without|neither|nor|fail\w*)\b", re.I)
EYE_CONTEXT = re.compile(
    r"\b(vision|ocular|ophthalm\w*|cornea\w*|macular|retinal detachment\w*)\b", re.I
)
COMPARATOR = re.compile(
    r"\b(reference compound|positive control|standards?|compared (?:to|with))\b", re.I
)
HEADER = [
    "evidence_id",
    "paper_id",
    "ingredient_id",
    "ingredient_name",
    "outcome_candidate",
    "sentence_original",
    "negation_present",
    "is_review",
    "study_human",
    "study_animal",
    "study_cell",
    "context_flags",
    "source_url",
    "source_id",
    "review_status",
    "approve",
]


def sentences(text):
    text = html.unescape(re.sub(r"<[^>]+>", " ", text))
    return re.split(r"(?<=[.!?])\s+(?=[A-Z(])", " ".join(text.split()))


def extract(papers, links, ingredients, aliases):
    names = collections.defaultdict(set)
    canonical = {}
    for row in ingredients:
        ident = row["ingredient_id"]
        canonical[ident] = row["name_en"]
        if row["name_en"]:
            names[ident].add(row["name_en"])
    for row in aliases:
        if row["lang"] == "en" and row["alias"]:
            names[row["ingredient_id"]].add(row["alias"])
    by_paper = collections.defaultdict(set)
    for row in links:
        by_paper[row["paper_id"]].add(row["ingredient_id"])
    patterns = {
        ident: re.compile(
            r"(?<![\w-])(?:"
            + "|".join(re.escape(name) for name in sorted(values, key=lambda s: (-len(s), s)))
            + r")(?![\w-])",
            re.I,
        )
        for ident, values in names.items()
        if values
    }
    result = []
    for paper in papers:
        for sentence in sentences(paper["abstract"]):
            if EYE_CONTEXT.search(sentence) or not RESULT.search(sentence):
                continue
            outcomes = [
                name for name, pattern in OUTCOMES.items() if re.search(pattern, sentence, re.I)
            ]
            if not outcomes:
                continue
            for ident in sorted(by_paper[paper["paper_id"]]):
                if ident not in patterns or not patterns[ident].search(sentence):
                    continue
                key = f"{paper['paper_id']}|{ident}|{sentence}"
                result.append(
                    [
                        hashlib.sha256(key.encode()).hexdigest()[:20],
                        paper["paper_id"],
                        ident,
                        canonical[ident],
                        "|".join(outcomes),
                        sentence,
                        "Y" if NEGATION.search(sentence) else "",
                        paper["is_review"],
                        paper["study_human"],
                        paper["study_animal"],
                        paper["study_cell"],
                        "comparator_or_standard_mentioned" if COMPARATOR.search(sentence) else "",
                        paper["url"],
                        "EUROPEPMC",
                        "auto",
                        "",
                    ]
                )
    return sorted(result, key=lambda row: (row[1], row[2], row[0]))


def main(*, check=False):
    delivery = latest_delivery()
    rows = extract(
        read_csv(delivery / "paper.csv"),
        read_csv(delivery / "paper_ingredient.csv"),
        read_csv(delivery / "ingredient.csv"),
        read_csv(delivery / "ingredient_alias.csv"),
    )
    path = artifact_path("paper_efficacy_candidates.csv")
    approved = {}
    if resolve_read_path(path).exists():
        approved = {r["evidence_id"]: r["approve"] for r in read_csv(path)}
    for row in rows:
        row[-1] = approved.get(row[0], "")
    print(f"효능 문장 후보 {len(rows):,}건 / 논문 {len({r[1] for r in rows}):,}편 (판정 전)")
    if not check:
        write_csv(path, HEADER, rows)


if __name__ == "__main__":
    main(check="--check" in sys.argv)
