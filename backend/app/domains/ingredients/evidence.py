"""TL-03 문헌 근거 찾기.

성분마다 기본 정보(식약처 공공데이터), 식약처 기능성화장품 고시 함량, 논문 근거 문장을
출처와 함께 돌려준다. 고시 함량은 사실 전달만 하고 허용 여부 판정은 TL-04가 한다.
논문 문장은 팀 수집 단계 자료(2023~2026, CC BY)에서, 전처리 논문 목록(`papers.csv`)에 남은
논문만 쓴다. 기준: 2026-12-17 수집 단계 자료, 2026-12-21 전처리 논문 목록.
전처리 근거 표(evidence)가 만들어지면 그 표를 읽도록 바꾼다.
"""

import re
from collections import defaultdict
from dataclasses import dataclass
from pathlib import Path

from backend.app.ai.tools.lab_tools import EvidenceQuery, SourcedFact
from backend.app.domains.ingredients.catalog import (
    PREPROCESSED_DIR,
    Ingredient,
    IngredientCatalog,
    question_effects,
    read_rows,
)

EVIDENCE_FILE = Path("가공데이터_수집단계초안") / "성분효능" / "ingredient_efficacy_evidence.csv"
PAPERS_FILE = "papers.csv"
# 기본 정보 근거의 ID·종류·값 형식은 랩실 샘플 근거(lab_tools.catalog_facts)와 같게 둔다.
PROFILE_KIND = "ingredient_profile"
PAPER_KIND = "literature"
FUNCTIONAL_KIND = "functional_notice"
# 전처리데이터/sources.csv 8번: 식약처 기능성화장품 고시(법령·고시, 이용 제한 없음)
FUNCTIONAL_SOURCE_ID = "8"
# 바르는 화장품과 상황이 다른 연구 문장은 뒤로 미룬다(논문 문장은 모두 영문).
# 필러·주사는 논문 전체가 그런 연구라 그 논문의 모든 문장을, 먹는 보충제·식품·동물실험은
# 그 말이 나온 문장만 미룬다. 상처·수술 연구는 진정 효능 근거로 쓰일 수 있어 넣지 않았다.
NOT_TOPICAL_PAPER = re.compile(r"\b(fillers?|inject(?:ion|ions|able|ed))\b", re.IGNORECASE)
NOT_TOPICAL_SENTENCE = re.compile(
    r"\b(oral(?:ly)?|dietary|supplement(?:s|ation)?|ingest\w*|foods?"
    r"|mice|mouse|rats?|murine|zebrafish)\b",
    re.IGNORECASE,
)
# 논문 문장의 글자 모양 태그(<i>, <sup> 등). 외부 텍스트는 HTML로 넘기지 않고 글자만 남긴다.
HTML_TAG = re.compile(r"</?[a-zA-Z][^>]*>")
# 성분마다 넣을 논문 문장 수. 상담 답변(sLLM 입력)을 짧게 두려고 적게 둔다.
MAX_PAPER_FACTS = 2
# 자료의 효능 표기('보습 | 주름·탄력')를 효능 코드('보습', '주름')로 바꿀 때 쓰는 구분자
EFFECT_SEPARATOR = "|"
EFFECT_DETAIL = "·"


@dataclass(frozen=True)
class PaperSentence:
    effects: frozenset[str]
    year: int
    not_topical: bool
    # 응답에 그대로 쓰도록 서버를 켤 때 한 번 만들어 둔다
    fact: SourcedFact


@dataclass(frozen=True)
class EvidenceIndex:
    # 성분 ID → 논문 문장(바르는 화장품 연구 먼저, 그 안에서 최근 연도 순서)
    sentences: dict[str, tuple[PaperSentence, ...]]


def effect_codes(raw: str) -> frozenset[str]:
    return frozenset(
        part.split(EFFECT_DETAIL)[0].strip() for part in raw.split(EFFECT_SEPARATOR) if part.strip()
    )


def clean_sentence(raw: str) -> str:
    """논문 문장은 외부 텍스트라 태그·줄바꿈·연속 공백을 없애 한 줄 글자로만 넘긴다."""
    return " ".join(HTML_TAG.sub("", raw).split()).rstrip(".")


def load_evidence(data_dir: Path, catalog: IngredientCatalog) -> EvidenceIndex:
    papers = {row["paper_id"] for row in read_rows(data_dir / PREPROCESSED_DIR / PAPERS_FILE)}
    rows = list(read_rows(data_dir / EVIDENCE_FILE))
    not_topical_papers = {
        row["pmcid"] for row in rows if NOT_TOPICAL_PAPER.search(row["sentence"]) is not None
    }
    sentences: dict[str, list[PaperSentence]] = defaultdict(list)
    per_paper: dict[tuple[str, str], int] = defaultdict(int)
    for row in rows:
        ingredient_id = catalog.by_inci.get(row["inci"].upper())
        paper_id = row["pmcid"]
        # 전처리에서 빠진 논문(기간·라이선스 등)과 성분 자료에 없는 INCI는 쓰지 않는다.
        if ingredient_id is None or paper_id not in papers:
            continue
        per_paper[ingredient_id, paper_id] += 1
        order = per_paper[ingredient_id, paper_id]
        year = int(row["year"])
        text = clean_sentence(row["sentence"])
        sentences[ingredient_id].append(
            PaperSentence(
                effects=effect_codes(row["효능"]),
                year=year,
                not_topical=paper_id in not_topical_papers
                or NOT_TOPICAL_SENTENCE.search(text) is not None,
                fact=SourcedFact(
                    fact_id=f"paper:{ingredient_id}:{paper_id}:{order}",
                    kind=PAPER_KIND,
                    value=f"{text}. ({year})",
                    source_ids=[paper_id],
                ),
            )
        )
    return EvidenceIndex(
        sentences={
            key: tuple(sorted(items, key=lambda item: (item.not_topical, -item.year)))
            for key, items in sentences.items()
        }
    )


def profile_fact(item: Ingredient) -> SourcedFact | None:
    """'글리세린(보습·장벽)'. 효능 분류가 없는 성분(대부분)은 빈 괄호 없이 이름만 쓴다."""
    if not item.source_id:
        return None
    effects = f"({'·'.join(item.effects)})" if item.effects else ""
    return SourcedFact(
        fact_id=f"ingredient:{item.ingredient_id}",
        kind=PROFILE_KIND,
        value=item.name + effects,
        source_ids=[item.source_id],
    )


def functional_fact(item: Ingredient) -> SourcedFact | None:
    if not item.functional:
        return None
    return SourcedFact(
        fact_id=f"functional:{item.ingredient_id}",
        kind=FUNCTIONAL_KIND,
        value=f"{item.name} 식약처 기능성화장품 고시 함량: {item.functional}",
        source_ids=[FUNCTIONAL_SOURCE_ID],
    )


def find_evidence(
    catalog: IngredientCatalog, index: EvidenceIndex, query: EvidenceQuery
) -> list[SourcedFact]:
    wanted = question_effects(query.question)
    facts: list[SourcedFact] = []
    for ingredient_id in dict.fromkeys(query.ingredient_ids):
        item = catalog.ingredients.get(ingredient_id)
        if item is None:
            continue
        facts.extend(
            fact for fact in (profile_fact(item), functional_fact(item)) if fact is not None
        )
        # 질문의 효능에 맞는 문장을 앞으로. 정렬이 안정적이라 그 안에서는 미리 정한 순서
        # (바르는 화장품 연구 → 최근 연도)가 남는다.
        ranked = sorted(
            index.sentences.get(ingredient_id, ()),
            key=lambda sentence: not wanted & sentence.effects,
        )
        facts.extend(sentence.fact for sentence in ranked[:MAX_PAPER_FACTS])
    return facts
