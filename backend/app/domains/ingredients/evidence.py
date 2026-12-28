"""TL-03 문헌 근거 찾기.

성분마다 기본 정보(식약처 공공데이터), 식약처 기능성화장품 고시 함량, 논문 근거 문장을
출처와 함께 돌려준다. 고시 함량은 사실 전달만 하고 허용 여부 판정은 TL-04가 한다.
논문 문장은 DB의 evidence 표(2023~2026, CC BY 논문)에서 읽는다. 자동으로 뽑은 문장이라
사람 검수 전이다.
논문 검색(PaperSearch)을 넘기면 키워드 + 의미 검색 순위로 논문 문장을 고른다.
"""

import hashlib
import math
import re
from collections import defaultdict
from dataclasses import dataclass, replace
from functools import cached_property

from backend.app.ai.retrieval.paper_search import CANDIDATES, PaperSearch
from backend.app.ai.retrieval.query_terms import keyword_query
from backend.app.ai.tools.lab_tools import EvidenceQuery, SourcedFact
from backend.app.domains.ingredients.catalog import (
    Ingredient,
    IngredientCatalog,
    question_effects,
)
from backend.app.domains.ingredients.evidence_filters import (
    METHOD_ONLY,
    UV_CARE,
    is_about_sunscreen,
    is_usable,
)
from backend.app.domains.ingredients.source import IngredientRows

# 기본 정보 근거의 ID·종류·값 형식은 랩실 샘플 근거(lab_tools.catalog_facts)와 같게 둔다.
PROFILE_KIND = "ingredient_profile"
PAPER_KIND = "literature"
FUNCTIONAL_KIND = "functional_notice"
# sources 표 8번: 식약처 기능성화장품 고시(법령·고시, 이용 제한 없음)
FUNCTIONAL_SOURCE_ID = "8"
# 문장 번호(fact_id 끝자리)의 글자 수. 바꾸면 저장한 답변·학습 후보의 번호와 어긋난다.
SENTENCE_KEY_LENGTH = 12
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
# 이름 속 대괄호. 답변의 [근거 ID] 표시와 헷갈리지 않게 소괄호로 바꾼다.
ROUND_BRACKETS = str.maketrans("[]", "()")
# 본문 뒤에 딸려 온 PMC 화면 설정 값("status released display-pdf yes is-olf no …")
PAGE_SETTINGS = re.compile(r"\s*\b(?:status released\s+)?display-pdf\b.*", re.DOTALL)
# 같은 문장인지 비교할 때 남기는 글자. 따옴표·콜론·하이픈 모양은 무시하고,
# 뜻이 달라지는 소수점(1.5/15)·부등호(p<0.05/p>0.05)·수 앞의 부호(-5%/+5%)는 남긴다.
SAME_TEXT_PART = re.compile(
    r"\w|(?<=\d)\.(?=\d)|[<>≤≥]|(?<![^\s(])(?<!\d\s)(?:(?P<minus>[-‐‑–−])|\+)(?=\d)"
)
# 자외선 손상을 줄이는 기능. 성분의 효능 코드에는 없어 TL-02 후보 찾기에는 쓰지 않는다.
UV_EFFECT = "자외선"
# 성분마다 넣을 논문 문장 수. 상담 답변(sLLM 입력)을 짧게 두려고 적게 둔다.
MAX_PAPER_FACTS = 2
# 근거 문장을 찾으려고 읽는 조각 수. 검색이 뽑는 후보 전체(키워드 50 + 의미 50)다.
# 앞 10개만 보면 그 성분의 근거 문장이 하나도 없는 질문이 많았다(2026-12-27: 42개 중 19개).
SEARCH_CHUNKS = 2 * CANDIDATES
# 근거로 쓰는 문장의 순서 값(evidence_rank): 1 사람, 2 동물·세포에서 직접 확인한 결과.
# 섞은 제품(3)·인용과 종설(4)은 쓰지 않는다. sLLM 학습 근거도 같은 기준이다.
USABLE_RANKS = frozenset({1, 2})


@dataclass(frozen=True)
class PaperSentence:
    effects: frozenset[str]
    year: int
    # 바르는 화장품 연구가 아니거나 선크림·제조 방법을 설명하는 문장(맨 뒤로 미룬다)
    weak: bool
    # 성분 이름과 연도를 붙이기 전의 문장(sLLM 학습 후보가 같은 문장을 찾을 때 쓴다)
    text: str
    # 응답에 그대로 쓰도록 서버를 켤 때 한 번 만들어 둔다
    fact: SourcedFact

    @cached_property
    def match_key(self) -> str:
        """검색 결과의 문장과 맞춰 볼 값. 요청마다 다시 만들지 않는다."""
        return same_text_key(self.text)


@dataclass(frozen=True)
class EvidenceIndex:
    # 성분 ID → 논문 문장(바르는 화장품 연구 먼저, 그 안에서 최근 연도 순서)
    sentences: dict[str, tuple[PaperSentence, ...]]


def clean_sentence(raw: str) -> str:
    """논문 문장은 외부 텍스트라 태그·줄바꿈·연속 공백을 없애 한 줄 글자로만 넘긴다."""
    text = PAGE_SETTINGS.sub("", HTML_TAG.sub("", raw))
    return " ".join(text.split()).rstrip(".")


def sentence_key(sentence: str) -> str:
    """DB에 있는 문장 그대로로 만든 번호. 문장이 늘거나 순서·거르는 규칙이 바뀌어도 그대로다.

    data/pipelines/preprocessing/_evidence_reading.py의 sentence_key와 같은 값이다.
    """
    return hashlib.sha1(sentence.encode("utf-8")).hexdigest()[:SENTENCE_KEY_LENGTH]


def same_text_key(text: str) -> str:
    """기호 모양만 다른 같은 문장이면 같은 값이 나온다."""
    parts = SAME_TEXT_PART.finditer(text.casefold())
    return "".join("-" if part["minus"] else part[0] for part in parts)


def paper_label(name: str, inci: str) -> str:
    """'판테놀(PANTHENOL) 관련 논문'. 문장에 약어만 있어도 어느 성분의 근거인지 알 수 있게 한다."""
    names = f"{name}({inci})" if inci and inci != name else name
    return f"{names.translate(ROUND_BRACKETS)} 관련 논문"


def build_evidence(rows: IngredientRows) -> EvidenceIndex:
    # DB에는 효능마다 한 행이므로 같은 성분·논문·문장을 하나로 모은다(순서는 적재 순서 그대로).
    effects: dict[tuple[str, str, int, str], set[str]] = {}
    # 표시(이름 확인 필요·본문 아님·논문 제목·오탐 제외)가 있는 행은 효능을 넣지 않아 아래에서 뺀다.
    # 순서가 1·2가 아닌 효능도 같다. 한 문장에서 순서가 1·2인 효능만 남는다.
    for ingredient_id, effect, paper_id, year, sentence, mark, rank in rows.evidence:
        codes = effects.setdefault((ingredient_id, paper_id, year, sentence), set())
        if not mark and rank in USABLE_RANKS:
            codes.add(effect)
    not_topical_papers = {
        paper_id
        for _, paper_id, _, sentence in effects
        if NOT_TOPICAL_PAPER.search(sentence) is not None
    }
    sentences: dict[str, list[PaperSentence]] = defaultdict(list)
    # (성분 ID, 글자만 남긴 문장) → 그 성분 목록에서의 위치
    seen: dict[tuple[str, str], int] = {}
    names = {row[0]: (row[1], row[2]) for row in rows.ingredients}
    for (ingredient_id, paper_id, year, sentence), codes in effects.items():
        text = clean_sentence(sentence)
        name, inci = names.get(ingredient_id, ("", ""))
        if not codes or not is_usable(inci, text):
            continue
        sunscreen = is_about_sunscreen(text)
        uv_care = not sunscreen and UV_CARE.search(text) is not None
        codes = codes - {UV_EFFECT} | ({UV_EFFECT} if uv_care else set())
        # 따옴표·콜론만 다른 같은 문장(초록과 본문에 두 번 실린 것)은 하나만 두고 효능 분류는 합친다
        same = (ingredient_id, same_text_key(text))
        if same in seen:
            first = sentences[ingredient_id][seen[same]]
            sentences[ingredient_id][seen[same]] = replace(first, effects=first.effects | codes)
            continue
        seen[same] = len(sentences[ingredient_id])
        sentences[ingredient_id].append(
            PaperSentence(
                effects=frozenset(codes),
                year=year,
                weak=paper_id in not_topical_papers
                or NOT_TOPICAL_SENTENCE.search(text) is not None
                or METHOD_ONLY.search(text) is not None
                or sunscreen,
                text=text,
                fact=SourcedFact(
                    fact_id=f"paper:{ingredient_id}:{paper_id}:{sentence_key(sentence)}",
                    kind=PAPER_KIND,
                    # 거르기와 중복 확인은 위에서 끝났다. 이름은 넘기는 글자에만 붙인다
                    value=f"{paper_label(name, inci)}: {text}. ({year})",
                    source_ids=[paper_id],
                ),
            )
        )
    return EvidenceIndex(
        sentences={
            key: tuple(sorted(items, key=lambda item: (item.weak, -item.year)))
            for key, items in sentences.items()
        }
    )


def require_searchable(index: EvidenceIndex, search: PaperSearch) -> None:
    """근거로 쓰는 논문의 조각이 Neo4j에 없으면 멈춘다.

    적재가 덜 된 채 켜지면 검색에 걸리지 않은 성분이 오류 없이 '논문 근거 없음'으로 나간다.
    """
    papers = {
        paper_id
        for sentences in index.sentences.values()
        for sentence in sentences
        for paper_id in sentence.fact.source_ids
    }
    missing = search.papers_without_chunks(papers)
    if missing:
        raise RuntimeError(
            f"근거로 쓰는 논문 {len(papers)}편 중 {len(missing)}편의 조각이 Neo4j에 없습니다"
            f"(예: {', '.join(missing[:3])}). load_neo4j_chunks.py 적재를 확인해주세요."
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


def search_positions(search: PaperSearch, item: Ingredient, question: str) -> dict[str, int] | None:
    """검색에 걸린 근거 문장 → 순위. 질문에 맞는 근거가 없으면 None.

    성분마다 따로 찾는다. 함께 찾으면 두 성분을 모두 다룬 논문이 없을 때 둘 다 근거가 없다고 나온다.
    조각 전체는 검수하지 않은 글이라 넘기지 않고, 조각에 든 근거 문장의 순위만 쓴다.
    """
    english = keyword_query(question, [item.inci] if item.inci else [])
    chunks = search.evidence_sentences(english, [[item.ingredient_id]], SEARCH_CHUNKS)
    if chunks is None:
        return None
    positions: dict[str, int] = {}
    for position, sentences in enumerate(chunks):
        for sentence in sentences:
            positions.setdefault(same_text_key(clean_sentence(sentence)), position)
    return positions


def pick_sentences(
    sentences: tuple[PaperSentence, ...], wanted: set[str], positions: dict[str, int]
) -> list[PaperSentence]:
    """질문의 효능에 맞는 문장 → 바르는 화장품 연구 → 검색 순위 → 최근 연도 순서로 고른다."""

    def order(sentence: PaperSentence) -> tuple[bool, bool, float]:
        # 검색에 걸리지 않은 문장은 걸린 문장 뒤에 둔다
        position = positions.get(sentence.match_key, math.inf)
        return not wanted & sentence.effects, sentence.weak, position

    # 정렬이 안정적이라 값이 같으면 미리 정한 순서(최근 연도)가 남는다
    return sorted(sentences, key=order)[:MAX_PAPER_FACTS]


def find_evidence(
    catalog: IngredientCatalog,
    index: EvidenceIndex,
    query: EvidenceQuery,
    search: PaperSearch | None = None,
) -> list[SourcedFact]:
    """search가 없으면 검색 순위 없이 정해진 순서로만 고른다."""
    wanted = question_effects(query.question)
    if UV_EFFECT in query.question:
        wanted.add(UV_EFFECT)
    facts: list[SourcedFact] = []
    for ingredient_id in dict.fromkeys(query.ingredient_ids):
        item = catalog.ingredients.get(ingredient_id)
        if item is None:
            continue
        facts.extend(
            fact for fact in (profile_fact(item), functional_fact(item)) if fact is not None
        )
        sentences = index.sentences.get(ingredient_id, ())
        if not sentences:
            continue
        positions = search_positions(search, item, query.question) if search else {}
        if positions is None:
            continue
        facts.extend(picked.fact for picked in pick_sentences(sentences, wanted, positions))
    return facts
