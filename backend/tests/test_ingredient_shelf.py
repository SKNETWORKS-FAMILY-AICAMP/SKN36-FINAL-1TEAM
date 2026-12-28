"""원료 선반(S07) 검색·상세: 합성 자료로 확인한다.

실데이터 확인만 `FITCH_DATABASE_URL`이 있을 때 PostgreSQL에서 돈다.
"""

import os
from dataclasses import replace
from datetime import date

import pytest
from fastapi.testclient import TestClient

from backend.app.ai.tools.lab_tools import SourcedFact
from backend.app.core.reference_db import read_only_connection
from backend.app.domains.ingredients import api
from backend.app.domains.ingredients.api import create_app
from backend.app.domains.ingredients.catalog import build_catalog
from backend.app.domains.ingredients.evidence import (
    MAX_PAPER_FACTS,
    EvidenceIndex,
    PaperSentence,
    build_evidence,
)
from backend.app.domains.ingredients.shelf import (
    EFFECT_CODES,
    MAX_PAGE_SIZE,
    Shelf,
    build_shelf,
    get_detail,
    search_shelf,
)
from backend.app.domains.ingredients.shelf_source import ShelfRows, read_shelf_rows
from backend.app.domains.ingredients.source import IngredientRows, read_ingredient_rows

DATABASE_URL = os.environ.get("FITCH_DATABASE_URL")
NIACINAMIDE = "ING01623"

# (ID, 한글명, INCI, 효능, 핵심 성분, 출처, 기능성 고시 함량, 효능별 근거)
INGREDIENTS = [
    ("ING01", "나이아신", "NIACIN", [], False, "3", "", None),
    ("ING02", "나이아신아마이드", "NIACINAMIDE", ["미백", "장벽"], True, "3", "미백 2~5%", None),
    ("ING03", "판테놀", "PANTHENOL", ["보습", "진정"], True, "3", "", None),
    ("ING04", "가수분해판테인", "HYDROLYZED PANTEIN", ["보습"], False, "3", "", None),
    ("ING05", "금", "GOLD", [], False, "3", "", None),
    ("ING06", "보습인자", "", [], False, "3", "", None),
]
ALIASES = [
    *((row[1], row[0]) for row in INGREDIENTS),
    *((row[2], row[0]) for row in INGREDIENTS if row[2]),
    ("니코틴산아미드", "ING02"),
    ("Pro-Vitamin B5", "ING03"),
]


def sentence(paper_id: str, year: int, text: str) -> PaperSentence:
    fact = SourcedFact(
        fact_id=f"paper:{paper_id}:{text.replace(' ', '-')}",
        kind="literature",
        value=f"나이아신아마이드(NIACINAMIDE) 관련 논문: {text}. ({year})",
        source_ids=[paper_id],
    )
    return PaperSentence(effects=frozenset({"미백"}), year=year, weak=False, text=text, fact=fact)


def regulation(ingredient_id: str, reg_id: str, jurisdiction: str, **values: object) -> dict:
    empty = dict.fromkeys(
        (
            "ref_no",
            "max_conc_pct",
            "leave_on_max_pct",
            "rinse_off_max_pct",
            "limit_scope",
            "conc_basis",
            "basis_factor",
            "limit_note",
            "product_scope",
            "conditions",
        )
    )
    return {
        **empty,
        "ingredient_id": ingredient_id,
        "reg_id": reg_id,
        "jurisdiction_code": jurisdiction,
        "raw_name": "Panthenol",
        "list_type": "restricted",
        "status": "restricted",
        "source_id": "23",
        **values,
    }


def source(source_id: str, name: str, display_scope: str = "가능") -> dict:
    return {
        "source_id": source_id,
        "name": name,
        "url": "https://example.com",
        "attribution": f"출처: {name}",
        "display_scope": display_scope,
        "effective_date": None,
        "checked_at": date(2026, 12, 18),
    }


def paper(paper_id: str, year: int) -> dict:
    return {
        "paper_id": paper_id,
        "title": f"제목 {paper_id}",
        "authors": f"저자 {paper_id}",
        "year": year,
        "url": f"https://example.com/{paper_id}",
        "license": "CC BY",
    }


SHELF_ROWS = ShelfRows(
    regulations=[
        regulation(
            "ING03",
            "REG-JP-1",
            "JP",
            max_conc_pct=1.0,
            leave_on_max_pct=0.5,
            rinse_off_max_pct=1.0,
            limit_scope="얼굴 제품",
            conc_basis="acid",
            limit_note="수동 확인",
            conditions="점막 제품 금지",
        ),
        regulation("ING03", "REG-EU-1", "EU", status="prohibited", list_type="prohibited"),
    ],
    papers=[paper("PMC1", 2026), paper("PMC2", 2025), paper("PMC3", 2024)],
    sources=[
        source("3", "식약처"),
        source("8", "기능성 고시"),
        source("23", "일본 기준", "가공 지표만"),
    ],
    countries=[
        {"country_code": "DEU", "name_ko": "독일", "jurisdiction_code": "EU"},
        {"country_code": "FRA", "name_ko": "프랑스", "jurisdiction_code": "EU"},
        {"country_code": "JPN", "name_ko": "일본", "jurisdiction_code": "JP"},
        {"country_code": "USA", "name_ko": "미국", "jurisdiction_code": "US"},
    ],
)
EVIDENCE = EvidenceIndex(
    sentences={
        "ING02": (
            sentence("PMC1", 2026, "First result"),
            sentence("PMC1", 2026, "Second result of the same paper"),
            sentence("PMC2", 2025, "Another paper"),
            sentence("PMC3", 2024, "Third paper"),
        )
    }
)


INGREDIENT_ROWS = IngredientRows(
    ingredients=INGREDIENTS, aliases=ALIASES, type_share=[], evidence=[]
)


@pytest.fixture(scope="module")
def shelf() -> Shelf:
    return build_shelf(build_catalog(INGREDIENT_ROWS), EVIDENCE, SHELF_ROWS)


@pytest.fixture(scope="module")
def client() -> TestClient:
    return TestClient(create_app(INGREDIENT_ROWS, shelf_rows=SHELF_ROWS))


@pytest.fixture(scope="module")
def real_shelf() -> Shelf:
    if not DATABASE_URL:
        pytest.skip("FITCH_DATABASE_URL이 있을 때만")
    with read_only_connection(DATABASE_URL) as conn:
        rows = read_ingredient_rows(conn)
        return build_shelf(build_catalog(rows), build_evidence(rows), read_shelf_rows(conn))


def ids(shelf: Shelf, query: str = "", **options: object) -> list[str]:
    return [item.ingredient_id for item in search_shelf(shelf, query, **options).items]


@pytest.mark.parametrize(
    "query, want",
    [
        ("판테", ["ING03", "ING04"]),  # 앞부분이 맞는 이름이 중간만 맞는 이름보다 먼저
        ("나이아신", ["ING01", "ING02"]),  # 똑같은 이름이 먼저, 더 긴 이름도 함께
        ("niacinam", ["ING02"]),  # 영문명 일부, 대소문자 무관
        ("코틴산", ["ING02"]),  # 별칭 일부
        ("provitamin", ["ING03"]),  # 별칭의 기호 차이
        ("비타민B3", ["ING02"]),  # 팀 통칭 사전
        ("금", ["ING05"]),  # 상담에서 쓰지 않는 한 글자 이름도 선반에서는 찾는다
        ("보습", ["ING06", "ING03", "ING04"]),  # 이름이 맞는 성분 다음에 효능이 맞는 성분
        ("없는성분", []),
        ("%", []),
        ("()", []),  # 기호뿐인 검색어는 전체 목록이 아니다
    ],
)
def test_search_by_part_of_name(shelf: Shelf, query: str, want: list[str]) -> None:
    assert ids(shelf, query) == want


def test_effect_filter(shelf: Shelf) -> None:
    assert ids(shelf, effects=["보습"]) == ["ING03", "ING04"]
    assert ids(shelf, "판테", effects=["진정"]) == ["ING03"]  # 검색어와 함께 적용
    assert ids(shelf, effects=["미백", "진정"]) == ["ING02", "ING03"]  # 하나라도 맞으면
    assert ids(shelf, "나이아신", effects=["보습"]) == []
    for effect in EFFECT_CODES:
        search_shelf(shelf, effects=[effect])
    with pytest.raises(ValueError, match="모르는 효능"):
        search_shelf(shelf, effects=["탈모"])


def test_list_item_and_pages(shelf: Shelf) -> None:
    first = search_shelf(shelf, page_size=4)
    last = search_shelf(shelf, page=2, page_size=4)
    assert (first.total, first.has_next, last.has_next) == (6, True, False)
    assert len({item.ingredient_id for item in first.items + last.items}) == 6
    assert search_shelf(shelf, page=3, page_size=4).items == []
    assert search_shelf(shelf, "판테놀").items[0].model_dump() == {
        "ingredient_id": "ING03",
        "name": "판테놀",
        "inci": "PANTHENOL",
        "effects": ("보습", "진정"),
    }


@pytest.mark.parametrize("options", [{"page": 0}, {"page_size": 0}, {"page_size": 51}])
def test_page_limits(shelf: Shelf, options: dict) -> None:
    assert MAX_PAGE_SIZE == 50
    with pytest.raises(ValueError, match="쪽 번호"):
        search_shelf(shelf, **options)


def test_detail_puts_sale_country_first(shelf: Shelf) -> None:
    detail = get_detail(shelf, "ING03", "JP")
    assert detail == get_detail(shelf, "ING03", "JPN")
    market = detail.market_regulations
    assert (market.jurisdiction_code, market.countries) == ("JP", ["일본"])
    (row,) = market.rows
    assert (row.max_conc_pct, row.leave_on_max_pct, row.rinse_off_max_pct) == (1.0, 0.5, 1.0)
    assert (row.limit_scope, row.conc_basis) == ("얼굴 제품", "acid")
    assert (row.limit_note, row.conditions) == ("수동 확인", "점막 제품 금지")
    assert (row.source.name, row.source.display_scope) == ("일본 기준", "가공 지표만")
    others = {group.jurisdiction_code: group for group in detail.other_regulations}
    assert list(others) == ["EU", "US"]
    assert others["EU"].countries == ["독일", "프랑스"]
    assert others["EU"].rows[0].status == "prohibited"
    assert others["US"].data_status == "확인 필요"
    assert detail.papers == []  # 논문 없는 성분


def test_detail_without_regulation_is_not_allowed(shelf: Shelf) -> None:
    detail = get_detail(shelf, "ING02", "JP")
    for group in [detail.market_regulations, *detail.other_regulations]:
        assert (group.data_status, group.rows) == ("확인 필요", [])
    assert detail.functional_notice == "미백 2~5%"
    assert detail.functional_source.source_id == "8"
    assert get_detail(shelf, "ING03", "JP").functional_source is None


def test_detail_papers_are_two_different_papers(shelf: Shelf) -> None:
    papers = get_detail(shelf, "ING02", "US").papers
    assert [item.paper_id for item in papers] == ["PMC1", "PMC2"]
    assert papers[0].model_dump() == {
        "paper_id": "PMC1",
        "sentence": "First result.",
        "title": "제목 PMC1",
        "authors": "저자 PMC1",
        "year": 2026,
        "url": "https://example.com/PMC1",
        "license": "CC BY",
    }


def test_unknown_ingredient_and_country(shelf: Shelf) -> None:
    assert get_detail(shelf, "ING99", "JP") is None
    with pytest.raises(ValueError, match="판매 국가"):
        get_detail(shelf, "ING03", "CN")


def test_evidence_without_paper_stops(shelf: Shelf) -> None:
    rows = replace(SHELF_ROWS, papers=[paper("PMC1", 2026)])
    with pytest.raises(RuntimeError, match="PMC2, PMC3"):
        build_shelf(shelf.catalog, EVIDENCE, rows)


def test_search_api(client: TestClient) -> None:
    body = client.get("/api/ingredients/shelf", params={"query": "판테", "page_size": 1}).json()
    assert body == {
        "items": [
            {
                "ingredient_id": "ING03",
                "name": "판테놀",
                "inci": "PANTHENOL",
                "effects": ["보습", "진정"],
            }
        ],
        "total": 2,
        "page": 1,
        "page_size": 1,
        "has_next": True,
    }
    found = client.get("/api/ingredients/shelf", params={"effects": ["미백", "진정"]}).json()
    assert [item["ingredient_id"] for item in found["items"]] == ["ING02", "ING03"]
    everything = client.get("/api/ingredients/shelf").json()
    assert (everything["total"], everything["page_size"]) == (6, 20)


@pytest.mark.parametrize(
    "params",
    [{"effects": "탈모"}, {"page": 0}, {"page_size": 51}, {"page": "a"}, {"query": "가" * 101}],
)
def test_search_api_rejects_wrong_input(client: TestClient, params: dict) -> None:
    assert client.get("/api/ingredients/shelf", params=params).status_code == 422


def test_detail_api(client: TestClient) -> None:
    response = client.get("/api/ingredients/shelf/ING03", params={"market_country": "JP"})
    assert response.status_code == 200
    body = response.json()
    assert body["market_regulations"]["countries"] == ["일본"]
    (row,) = body["market_regulations"]["rows"]
    assert (row["leave_on_max_pct"], row["source"]["checked_at"]) == (0.5, "2026-12-18")
    others = {group["jurisdiction_code"]: group for group in body["other_regulations"]}
    assert others["US"]["data_status"] == "확인 필요"


@pytest.mark.parametrize(
    "ingredient_id, params, status",
    [
        ("ING99", {"market_country": "JP"}, 404),
        ("ING03", {"market_country": "CN"}, 422),
        ("ING03", {}, 422),  # 판매 국가는 꼭 있어야 한다
    ],
)
def test_detail_api_errors(
    client: TestClient, ingredient_id: str, params: dict, status: int
) -> None:
    response = client.get(f"/api/ingredients/shelf/{ingredient_id}", params=params)
    assert response.status_code == status
    assert response.json()["detail"]


def test_broken_data_is_not_reported_as_wrong_input(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    def broken(*_: object) -> None:
        raise ValueError("자료 오류")

    monkeypatch.setattr(api, "get_detail", broken)
    with pytest.raises(ValueError, match="자료 오류"):
        client.get("/api/ingredients/shelf/ING03", params={"market_country": "JP"})


def test_real_data_search(real_shelf: Shelf) -> None:
    assert {"판테놀"} <= {item.name for item in search_shelf(real_shelf, "판테").items}
    first = search_shelf(real_shelf, "나이아신").items[:2]
    assert [item.name for item in first] == ["나이아신", "나이아신아마이드"]
    assert ids(real_shelf, "niacinamide")[0] == NIACINAMIDE
    assert all(search_shelf(real_shelf, effects=[effect]).total for effect in EFFECT_CODES)


def test_real_data_api(monkeypatch: pytest.MonkeyPatch) -> None:
    if not DATABASE_URL:
        pytest.skip("FITCH_DATABASE_URL이 있을 때만")
    monkeypatch.setattr(api, "paper_search_from_env", lambda: None)
    client = TestClient(create_app())
    found = client.get("/api/ingredients/shelf", params={"query": "niacinamide"}).json()
    assert found["items"][0]["ingredient_id"] == NIACINAMIDE
    detail = client.get(
        f"/api/ingredients/shelf/{NIACINAMIDE}", params={"market_country": "FR"}
    ).json()
    assert "프랑스" in detail["market_regulations"]["countries"]
    assert len(detail["papers"]) == MAX_PAPER_FACTS


def test_real_data_detail(real_shelf: Shelf) -> None:
    detail = get_detail(real_shelf, NIACINAMIDE, "JP")
    assert detail.name == "나이아신아마이드"
    assert len(detail.other_regulations) == 6
    assert len({item.paper_id for item in detail.papers}) == MAX_PAPER_FACTS
    assert all(item.authors and item.url for item in detail.papers)
    assert not any("관련 논문:" in item.sentence for item in detail.papers)
