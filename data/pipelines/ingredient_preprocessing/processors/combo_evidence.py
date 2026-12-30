# ruff: noqa: E501  (긴 정규식과 안내 문구)
"""'사용' 논문 초록에서 두 성분의 관계를 말하는 문장을 후보로 뽑는다. paper_filter 를 먼저 실행해야 한다.

  python -m data.pipelines.ingredient_preprocessing.run_pipeline --only combo_evidence --check   건수만 확인
  python -m data.pipelines.ingredient_preprocessing.run_pipeline --only combo_evidence           전처리/combo_evidence_candidates.csv 저장

조건: 한 문장에 대상 성분이 2~3개 있고, 관계를 말하는 단어가 함께 있어야 한다.
두 성분이 함께 언급된 것만으로는 뽑지 않는다. 4개 이상 나열한 문장은 어느 조합의 말인지 알 수 없어 뺀다.
relation 은 단어로 붙인 표시일 뿐 판정이 아니다. 사람이 approve 에 Y/N 을 적는다.
ai_check 는 전처리/combo_evidence_ai_review.csv 에 적힌 AI 1차 검토다. 새로 생긴 문장은 빈칸이다.
  직접 = 그 두 성분(또는 두 성분 조합)의 결과를 말함 / 제품 = 여러 성분을 함께 넣은 제품·요법의 말이라 쌍의 효과로 볼 수 없음
  목적만 = 연구 목적만 있고 결과가 없음 / 무관 = 조합 근거가 아님
"""

import collections
import hashlib
import html
import itertools
import json
import re
import sys

from ..collectors.papers_by_ingredient import ingredients
from ..collectors.papers_combo import words
from ..common.artifacts import artifact_path, resolve_read_path
from ..common.files import read_csv, write_csv
from ..common.paper_ingredients import index, resolve, slug
from ..common.paper_metadata import verified_metadata
from ..common.paths import CONFIG, ROOT
from . import paper_filter as filter_papers

# 위에서부터 먼저 맞는 것을 쓴다. 나쁜 쪽을 먼저 본다.
RELATIONS = [
    (
        "상충 후보",
        r"incompatib\w*|antagonistic (?:effect|interaction)s?|antagoni[sz]ed? the|photodegrad\w+ of|inactivat\w*|destabili[sz]\w*|degrad\w+ (?:of|by|in the presence)|"
        r"oxidi[sz]\w+ by|precipitat\w+ (?:with|of)|reduc\w+ the (?:stability|efficacy|activity|penetration)",
    ),
    (
        "자극·안전",
        r"irritat\w*|sensiti[sz]ation|tolerab\w*|adverse (?:effects?|reactions?|events?)",
    ),
    ("안정성", r"(?:photo)?stabili[sz]\w*|(?:photo)?stability"),
    (
        "흡수",
        r"(?:skin )?(?:permeation|penetration) (?:enhanc\w*|of)|enhanc\w+ (?:the )?(?:skin )?(?:permeation|penetration)",
    ),
    ("상승 후보", r"synerg\w*|potentiat\w*"),
    (
        "병용 효과",
        r"combin(?:ation|ed|ing)|co-?(?:administ|appli|treat|deliver|formulat|encapsulat|load)\w*|"
        r"together with|in conjunction with",
    ),
]
NEGATION = re.compile(r"(?i)\b(no|not|without|neither|nor|lack\w*|fail\w*)\b")


def patterns():
    """검색어 → 성분 영문명. 긴 이름부터 맞춰 '3-o-ethyl ascorbic acid' 가 'ascorbic acid' 로 잡히지 않게 한다."""
    names = {}
    for name in ingredients():
        for term in words(name):
            names.setdefault(term.lower(), name)
    ordered = sorted(names, key=len, reverse=True)
    return re.compile(r"(?i)(?<![\w-])(" + "|".join(map(re.escape, ordered)) + r")(?![\w-])"), names


def sentences(abstract):
    text = re.sub(r"(?i)<h4>.*?</h4>", " ", abstract)
    text = " ".join(html.unescape(re.sub(r"<[^>]+>", "", text)).split())
    return re.split(r"(?<=[.?!])(?<!e\.g\.)(?<!i\.e\.)(?<!vs\.)(?<!al\.)\s*(?=[A-Z(])", text)


def papers():
    """기존 '사용' 논문 + 조합·상충 검색으로 받은 논문(같은 기준으로 거른다)."""
    status = {r["paper_id"]: r for r in read_csv(artifact_path("paper_screening.csv"))}
    raw, _, queries = filter_papers.load()
    used = {key: raw[key] for key, r in status.items() if r["status"] == "사용"}
    seen = {(item.get("doi") or "").lower() for item in used.values()} - {""}
    for path in sorted((ROOT / "조합충돌근거").glob("*/*.json")):
        for item in json.loads(path.read_bytes())["resultList"]["result"]:
            key = item["id"]
            if key in used or key in status:  # 이미 받은 논문은 앞의 선별 결과를 따른다
                continue
            if filter_papers.judge(item, True, queries.get(key, set()), seen)[0] == "사용":
                used[key] = item
    return used


def main(*, check=False):
    find, names = patterns()
    main_names, aliases = index()

    def ingredient_id(name):
        return resolve(name, main_names, aliases)

    checked = {}  # 사람이 적은 값은 다시 만들어도 남긴다
    path = artifact_path("combo_evidence_candidates.csv")
    if resolve_read_path(path).exists():
        checked = {r["evidence_id"]: r["approve"] for r in read_csv(path)}

    review_file = artifact_path("combo_evidence_ai_review.csv")
    ai = (
        {r["evidence_id"]: r["ai_check"] for r in read_csv(review_file)}
        if resolve_read_path(review_file).exists()
        else {}
    )
    # 원문 초록 재검수에서 수정한 라벨. ID가 인용문까지 해시하므로 다른 문장에는 적용되지 않는다.
    overrides = json.loads((CONFIG / "combo_review.json").read_text(encoding="utf-8"))
    ai.update({key: decision["corrected_ai_check"] for key, decision in overrides.items()})

    raw_papers = papers()
    fulltexts = verified_metadata(raw_papers)
    fulltext_decisions = json.loads(
        (CONFIG / "combo_fulltext_review.json").read_text(encoding="utf-8")
    )
    for evidence_id, decision in fulltext_decisions.items():
        source = fulltexts.get(decision["paper_id"], {})
        if source.get("source_sha256") == decision["source_sha256"]:
            ai[evidence_id] = decision["corrected_ai_check"]
    rows = []
    for key, item in sorted(raw_papers.items()):
        abstract = item.get("abstractText") or ""
        study = {k: "Y" if re.search(p, abstract) else "" for k, p in filter_papers.STUDY.items()}
        review = "Y" if "review" in str(item.get("pubTypeList", "")).lower() else ""
        # 눈·몸속 연구에도 쓰이는 이름은 바르는 연구 단어가 있을 때만 인정한다
        topical = filter_papers.TOPICAL.search((item.get("title") or "") + " " + abstract)
        for sentence in sentences(abstract):
            found = sorted({names[m.lower()] for m in find.findall(sentence)})
            if not topical:
                found = [n for n in found if slug(n) not in filter_papers.AMBIGUOUS]
            if not 2 <= len(found) <= 3:
                continue
            relation = next(
                (label for label, p in RELATIONS if re.search(rf"(?i)\b(?:{p})\b", sentence)), ""
            )
            if not relation:
                continue
            for a, b in itertools.combinations(found, 2):
                evidence = hashlib.sha1(f"{key}|{a}|{b}|{sentence}".encode()).hexdigest()[:12]
                rows.append(
                    [
                        evidence,
                        a,
                        b,
                        ingredient_id(a),
                        ingredient_id(b),
                        relation,
                        "Y" if NEGATION.search(sentence) else "",
                        len(found),
                        sentence,
                        study["study_human"],
                        study["study_animal"],
                        study["study_cell"],
                        review,
                        key,
                        item.get("pubYear", ""),
                        item.get("doi", ""),
                        " ".join((item.get("title") or "").split()),
                        f"https://europepmc.org/article/{item.get('source', 'MED')}/{key}",
                        "EUROPEPMC",
                        "auto",
                        ai.get(evidence, ""),
                        checked.get(evidence, ""),
                    ]
                )

    # AI 검토 직접 → 상충 → 원저 → 사람 시험 순으로 위에 둔다
    order = {label: i for i, (label, _) in enumerate(RELATIONS)}
    rank = {"직접": 0, "": 1, "목적만": 2, "제품": 3, "무관": 4}
    rows.sort(
        key=lambda r: (
            rank.get(r[-2], 1),
            order[r[5]],
            r[12] == "Y",
            r[9] != "Y",
            r[1],
            r[2],
            r[13],
        )
    )
    pairs = collections.defaultdict(set)
    for row in rows:
        pairs[row[5]].add((row[1], row[2]))
    print(
        f"후보 {len(rows):,}건 / 논문 {len({r[13] for r in rows}):,}편 / 성분 쌍 {len({(r[1], r[2]) for r in rows}):,}개"
    )
    for label, _ in RELATIONS:
        print(f"  {label}: {sum(r[5] == label for r in rows):,}건, 쌍 {len(pairs[label]):,}개")
    print(
        "  AI 검토: "
        + " / ".join(
            f"{k or '미검토'} {v}" for k, v in collections.Counter(r[-2] for r in rows).items()
        )
    )
    if check:
        return
    write_csv(
        path,
        [
            "evidence_id",
            "ingredient_a",
            "ingredient_b",
            "ingredient_id_a",
            "ingredient_id_b",
            "relation",
            "has_negation",
            "ingredient_count",
            "sentence_en",
            "study_human",
            "study_animal",
            "study_cell",
            "is_review",
            "paper_id",
            "year",
            "doi",
            "title",
            "url",
            "source_id",
            "review_status",
            "ai_check",
            "approve",
        ],
        rows,
    )
    print("저장: 전처리/combo_evidence_candidates.csv")


if __name__ == "__main__":
    main(check="--check" in sys.argv)
