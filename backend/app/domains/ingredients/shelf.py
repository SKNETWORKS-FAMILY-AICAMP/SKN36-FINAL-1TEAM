"""원료 선반(S07)의 성분 검색·효능 필터와 성분 상세.

상담용 TL-02(candidates.py)는 질문 문장에서 성분 이름 전체를 찾고, 여기서는 이름의 일부만
입력해도 찾는다. 규제는 원본 표의 값만 전달하고 허용·금지 판정은 TL-04가 한다.
"""

from collections import defaultdict
from collections.abc import Collection
from dataclasses import dataclass
from datetime import date
from typing import Literal, get_args

from pydantic import BaseModel

from backend.app.domains.ingredients.catalog import Ingredient, IngredientCatalog, name_key
from backend.app.domains.ingredients.evidence import (
    FUNCTIONAL_SOURCE_ID,
    MAX_PAPER_FACTS,
    EvidenceIndex,
    PaperSentence,
)
from backend.app.domains.ingredients.shelf_source import ShelfRows
from backend.app.domains.market.exports import ISO2_TO_ISO3

# 자료의 효능 코드 전체. 화면 필터는 이 중 일부만 쓴다.
EffectCode = Literal["항산화", "주름", "보습", "진정", "장벽", "미백", "각질", "자외선", "피지"]
EFFECT_CODES: tuple[EffectCode, ...] = get_args(EffectCode)
DEFAULT_PAGE_SIZE = 20
MAX_PAGE_SIZE = 50
NEEDS_CHECK = "확인 필요"
HAS_ROWS = "자료 있음"

# 검색 결과 순서: 이름이 같음 → 이름의 앞부분 → 이름의 중간 → 효능 이름으로 찾음
EXACT, PREFIX, CONTAINS, EFFECT_WORD = range(4)


class UnknownMarketCountry(ValueError):
    """서비스 대상이 아닌 판매 국가. 자료 오류(pydantic 오류도 ValueError)와 구분한다."""


class ShelfItem(BaseModel):
    ingredient_id: str
    name: str
    inci: str
    effects: tuple[str, ...]


class ShelfPage(BaseModel):
    items: list[ShelfItem]
    # 쪽을 나누기 전의 전체 개수
    total: int
    page: int
    page_size: int
    has_next: bool


class SourceInfo(BaseModel):
    source_id: str
    name: str
    url: str
    # 화면에 그대로 보여 줄 출처 표시 문구
    attribution: str
    # 이용 조건상 화면에 보여 줄 수 있는 범위(예: 가능, 가공 지표만)
    display_scope: str
    # 자료의 시행일·기준일. 원문에 날짜가 없으면 None이고 checked_at(확인한 날)만 있다
    effective_date: date | None
    checked_at: date


class RegulationRow(BaseModel):
    """regulations 표 한 행. 한도가 None이면 '한도 없음'이 아니라 원문 확인이 필요하다는 뜻이다."""

    reg_id: str
    raw_name: str
    list_type: str
    status: str
    ref_no: str | None
    max_conc_pct: float | None
    leave_on_max_pct: float | None
    rinse_off_max_pct: float | None
    # 두 한도가 일부 제품에만 적용될 때의 범위와, 한도가 가리키는 기준 물질·환산 계수.
    # 이 값 없이 숫자만 보여 주면 뜻이 달라진다.
    limit_scope: str | None
    conc_basis: str | None
    basis_factor: float | None
    limit_note: str | None
    product_scope: str | None
    conditions: str | None
    source: SourceInfo


class JurisdictionRegulations(BaseModel):
    jurisdiction_code: str
    # 같은 규제를 쓰는 나라 이름(EU·ASEAN은 여러 나라)
    countries: list[str]
    # 자료가 있는지만 알린다. '자료 있음'은 허용이라는 뜻이 아니다
    data_status: Literal["자료 있음", "확인 필요"]
    rows: list[RegulationRow]


class PaperCard(BaseModel):
    paper_id: str
    # 자동으로 뽑은 문장이며 사람 검수 전이다
    sentence: str
    title: str
    authors: str
    year: int
    url: str
    license: str


class IngredientDetail(ShelfItem):
    source: SourceInfo | None
    # 식약처 기능성화장품 고시 함량. 고시 성분이 아니면 둘 다 None
    functional_notice: str | None
    functional_source: SourceInfo | None
    market_regulations: JurisdictionRegulations
    other_regulations: list[JurisdictionRegulations]
    papers: list[PaperCard]


@dataclass(frozen=True)
class Shelf:
    catalog: IngredientCatalog
    evidence: EvidenceIndex
    # 성분 ID → 비교용 이름(한글명·INCI·별칭·팀 통칭)
    search_keys: dict[str, tuple[str, ...]]
    # (성분 ID, 관할) → 규제 행
    regulations: dict[tuple[str, str], list[RegulationRow]]
    # 논문 ID → papers 표의 행
    papers: dict[str, dict]
    sources: dict[str, SourceInfo]
    # 3글자 국가 코드 → 관할
    jurisdictions: dict[str, str]
    # 관할 → 나라 이름
    country_names: dict[str, list[str]]


def build_shelf(catalog: IngredientCatalog, evidence: EvidenceIndex, rows: ShelfRows) -> Shelf:
    """catalog·evidence는 TL-02·TL-03이 쓰는 것을 그대로 받는다."""
    keys: dict[str, set[str]] = {
        # catalog.names에는 한 글자 이름(금)과 제품 유형 이름(크림)이 없어 여기서 더한다
        item.ingredient_id: {name_key(item.name), name_key(item.inci)} - {""}
        for item in catalog.ingredients.values()
    }
    for key, ingredient_ids in catalog.names.items():
        for ingredient_id in ingredient_ids:
            keys[ingredient_id].add(key)

    sources = {row["source_id"]: SourceInfo.model_validate(row) for row in rows.sources}
    regulations: dict[tuple[str, str], list[RegulationRow]] = defaultdict(list)
    for row in rows.regulations:
        regulations[row["ingredient_id"], row["jurisdiction_code"]].append(
            RegulationRow.model_validate({**row, "source": sources[row["source_id"]]})
        )
    country_names: dict[str, list[str]] = defaultdict(list)
    for row in rows.countries:
        country_names[row["jurisdiction_code"]].append(row["name_ko"])

    papers = {row["paper_id"]: row for row in rows.papers}
    used = {paper_id_of(item) for items in evidence.sentences.values() for item in items}
    if missing := used - papers.keys():
        raise RuntimeError(f"논문 정보가 없는 근거 문장이 있습니다: {', '.join(sorted(missing))}")
    return Shelf(
        catalog=catalog,
        evidence=evidence,
        search_keys={ingredient_id: tuple(names) for ingredient_id, names in keys.items()},
        regulations=dict(regulations),
        papers=papers,
        sources=sources,
        jurisdictions={row["country_code"]: row["jurisdiction_code"] for row in rows.countries},
        country_names=dict(country_names),
    )


def match_rank(query: str, names: Collection[str], effects: Collection[str]) -> int | None:
    """비교용으로 바꾼 검색어가 이름·효능과 얼마나 맞는지. 맞지 않으면 None."""
    if query in names:
        return EXACT
    if any(name.startswith(query) for name in names):
        return PREFIX
    if any(query in name for name in names):
        return CONTAINS
    return EFFECT_WORD if query in effects else None


def search_shelf(
    shelf: Shelf,
    query: str = "",
    effects: Collection[str] = (),
    page: int = 1,
    page_size: int = DEFAULT_PAGE_SIZE,
) -> ShelfPage:
    """검색어와 효능 필터에 모두 맞는 성분. 효능을 여러 개 고르면 하나라도 있는 성분이다.

    검색어가 비면 전체(효능을 골랐으면 그 효능)를 보여 준다. 같은 순위에서는 핵심 성분을
    먼저 두고 그 안에서 이름순이다.
    """
    if unknown := set(effects) - set(EFFECT_CODES):
        raise ValueError(f"모르는 효능입니다: {', '.join(sorted(unknown))}")
    if page < 1 or not 1 <= page_size <= MAX_PAGE_SIZE:
        raise ValueError(f"쪽 번호는 1 이상, 한 쪽 개수는 1~{MAX_PAGE_SIZE}개여야 합니다.")
    key = name_key(query)
    found: list[tuple[int, Ingredient]] = []
    # '()'처럼 기호만 넣은 검색어는 전체 목록이 아니라 결과 없음이다
    if key or not query.strip():
        for ingredient_id, item in shelf.catalog.ingredients.items():
            if effects and not set(effects) & set(item.effects):
                continue
            rank = match_rank(key, shelf.search_keys[ingredient_id], item.effects) if key else EXACT
            if rank is not None:
                found.append((rank, item))
    found.sort(key=lambda pair: (pair[0], not pair[1].is_core, pair[1].name))
    start = (page - 1) * page_size
    end = start + page_size
    return ShelfPage(
        items=[ShelfItem(**item_fields(item)) for _, item in found[start:end]],
        total=len(found),
        page=page,
        page_size=page_size,
        has_next=end < len(found),
    )


def item_fields(item: Ingredient) -> dict:
    return {
        "ingredient_id": item.ingredient_id,
        "name": item.name,
        "inci": item.inci,
        "effects": item.effects,
    }


def paper_id_of(sentence: PaperSentence) -> str:
    (paper_id,) = sentence.fact.source_ids
    return paper_id


def paper_cards(shelf: Shelf, ingredient_id: str) -> list[PaperCard]:
    """TL-03이 정한 순서에서 서로 다른 논문만 고른다. 논문마다 가장 앞선 문장 하나를 쓴다."""
    chosen: dict[str, PaperSentence] = {}
    for sentence in shelf.evidence.sentences.get(ingredient_id, ()):
        chosen.setdefault(paper_id_of(sentence), sentence)
        if len(chosen) == MAX_PAPER_FACTS:
            break
    return [
        PaperCard.model_validate(
            {
                **shelf.papers[paper_id],
                # 성분 이름과 연도는 따로 주므로 TL-03이 그것을 붙이기 전의 문장을 쓴다
                "sentence": f"{sentence.text}.",
            }
        )
        for paper_id, sentence in chosen.items()
    ]


def get_detail(shelf: Shelf, ingredient_id: str, market_country: str) -> IngredientDetail | None:
    """성분 상세. 없는 성분이면 None이다.

    market_country는 프로젝트 조건의 2글자(JP)와 DB의 3글자(JPN) 코드를 모두 받는다.
    """
    code = market_country.strip().upper()
    market = shelf.jurisdictions.get(ISO2_TO_ISO3.get(code, code))
    if market is None:
        raise UnknownMarketCountry(f"서비스 대상이 아닌 판매 국가입니다: {market_country}")
    item = shelf.catalog.ingredients.get(ingredient_id)
    if item is None:
        return None

    def regulations_in(jurisdiction: str) -> JurisdictionRegulations:
        rows = shelf.regulations.get((ingredient_id, jurisdiction), [])
        return JurisdictionRegulations(
            jurisdiction_code=jurisdiction,
            countries=shelf.country_names[jurisdiction],
            data_status=HAS_ROWS if rows else NEEDS_CHECK,
            rows=rows,
        )

    return IngredientDetail(
        **item_fields(item),
        source=shelf.sources.get(item.source_id),
        functional_notice=item.functional or None,
        functional_source=shelf.sources.get(FUNCTIONAL_SOURCE_ID) if item.functional else None,
        market_regulations=regulations_in(market),
        other_regulations=[
            regulations_in(jurisdiction)
            for jurisdiction in sorted(shelf.country_names)
            if jurisdiction != market
        ],
        papers=paper_cards(shelf, ingredient_id),
    )
