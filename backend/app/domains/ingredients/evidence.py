"""TL-03 문헌 근거 찾기.

성분마다 기본 정보(식약처 공공데이터)와 논문 근거 문장을 출처와 함께 돌려준다.
논문 문장은 팀 수집 단계 자료(2023~2026, CC BY)에서, 전처리 논문 목록(`papers.csv`)에 남은
논문만 쓴다. 기준: 2026-12-17 수집 단계 자료, 2026-12-21 전처리 논문 목록.
전처리 근거 표(evidence)가 만들어지면 그 표를 읽도록 바꾼다.
"""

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
# 성분마다 넣을 논문 문장 수. 상담 답변(sLLM 입력)을 짧게 두려고 적게 둔다.
MAX_PAPER_FACTS = 2
# 자료의 효능 표기('보습 | 주름·탄력')를 효능 코드('보습', '주름')로 바꿀 때 쓰는 구분자
EFFECT_SEPARATOR = "|"
EFFECT_DETAIL = "·"


@dataclass(frozen=True)
class PaperSentence:
    effects: frozenset[str]
    year: int
    # 응답에 그대로 쓰도록 서버를 켤 때 한 번 만들어 둔다
    fact: SourcedFact


@dataclass(frozen=True)
class EvidenceIndex:
    # 성분 ID → 논문 문장(최근 연도 순서, 같은 연도는 자료 순서)
    sentences: dict[str, tuple[PaperSentence, ...]]


def effect_codes(raw: str) -> frozenset[str]:
    return frozenset(
        part.split(EFFECT_DETAIL)[0].strip() for part in raw.split(EFFECT_SEPARATOR) if part.strip()
    )


def load_evidence(data_dir: Path, catalog: IngredientCatalog) -> EvidenceIndex:
    papers = {row["paper_id"] for row in read_rows(data_dir / PREPROCESSED_DIR / PAPERS_FILE)}
    sentences: dict[str, list[PaperSentence]] = defaultdict(list)
    per_paper: dict[tuple[str, str], int] = defaultdict(int)
    for row in read_rows(data_dir / EVIDENCE_FILE):
        ingredient_id = catalog.by_inci.get(row["inci"].upper())
        paper_id = row["pmcid"]
        # 전처리에서 빠진 논문(기간·라이선스 등)과 성분 자료에 없는 INCI는 쓰지 않는다.
        if ingredient_id is None or paper_id not in papers:
            continue
        per_paper[ingredient_id, paper_id] += 1
        order = per_paper[ingredient_id, paper_id]
        year = int(row["year"])
        # 논문 문장은 외부 텍스트라 줄바꿈·연속 공백을 정리해 한 줄 값으로만 넘긴다.
        text = " ".join(row["sentence"].split()).rstrip(".")
        sentences[ingredient_id].append(
            PaperSentence(
                effects=effect_codes(row["효능"]),
                year=year,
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
            key: tuple(sorted(items, key=lambda sentence: -sentence.year))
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


def find_evidence(
    catalog: IngredientCatalog, index: EvidenceIndex, query: EvidenceQuery
) -> list[SourcedFact]:
    wanted = question_effects(query.question)
    facts: list[SourcedFact] = []
    for ingredient_id in dict.fromkeys(query.ingredient_ids):
        item = catalog.ingredients.get(ingredient_id)
        if item is None:
            continue
        profile = profile_fact(item)
        if profile is not None:
            facts.append(profile)
        # 질문의 효능에 맞는 문장을 앞으로. 정렬이 안정적이라 그 안에서는 최근 연도 순서가 남는다.
        ranked = sorted(
            index.sentences.get(ingredient_id, ()),
            key=lambda sentence: not wanted & sentence.effects,
        )
        facts.extend(sentence.fact for sentence in ranked[:MAX_PAPER_FACTS])
    return facts
