"""효능별 연구 근거 등급: 자료 변환과 TL-02 응답 → 랩실 결과 → 대화 이력 전달을 확인한다.

DB와 외부 서버는 쓰지 않는다. 랩실의 팀 API 호출은 같은 프로세스의 성분 조회 API로 보낸다.
"""

import json
import sqlite3
from pathlib import Path
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient

from backend.app.core.team_api import TeamEndpoint
from backend.app.domains.ingredients.api import create_app as create_ingredient_app
from backend.app.domains.ingredients.effect_evidence import build_effect_evidence
from backend.app.domains.ingredients.source import IngredientRows
from backend.app.main import create_app as create_lab_app

PAPER_TEXT = "논문 문장 자동 추출"
AUTO_READ = "자동 추출·검수 전"
AUTO_MAPPED = "자동 매핑"


def graded(
    grade: str,
    papers: int,
    direct: int,
    human: int,
    no_effect: int = 0,
    sources: tuple[str, ...] = (PAPER_TEXT,),
    review: str = AUTO_READ,
) -> dict:
    """13_paper_effects.py가 만드는 모양."""
    return {
        "근거": list(sources),
        "논문 수": papers,
        "검수": review,
        "등급": grade,
        "표시": "근거가 적음",
        "사람 논문 수": human,
        "직접 논문 수": direct,
        "효과 없음 논문 수": no_effect,
    }


def convert(item: dict | None) -> dict:
    basis = None if item is None else {"보습": item}
    (evidence,) = build_effect_evidence(["보습"], basis)
    return evidence.model_dump(mode="json")


@pytest.mark.parametrize(
    "item, counts, has_human",
    [
        # counts: 전체, 인체, 인체 외 직접, 그 밖, 효과 없음
        (graded("A", 5, 3, 2, 1), (5, 2, 1, 2, 1), True),
        (graded("B", 4, 3, 1), (4, 1, 2, 1, 0), True),
        (graded("B", 3, 3, 0), (3, 0, 3, 0, 0), False),  # 같은 B라도 인체 연구가 없음
        (graded("C", 3, 1, 0), (3, 0, 1, 2, 0), False),
        (graded("D", 1, 0, 0), (1, 0, 0, 1, 0), False),
    ],
)
def test_grade_and_paper_counts(item: dict, counts: tuple[int, ...], has_human: bool) -> None:
    assert convert(item) == {
        "effect": "보습",
        "grade": item["등급"],
        "paper_count": counts[0],
        "human_paper_count": counts[1],
        "nonhuman_paper_count": counts[2],
        "other_paper_count": counts[3],
        "no_effect_paper_count": counts[4],
        "official_sources": [],
        "review_status": "unreviewed",
        "has_human_study": has_human,
    }


NO_COUNTS = {
    "grade": None,
    "paper_count": None,
    "human_paper_count": None,
    "nonhuman_paper_count": None,
    "other_paper_count": None,
    "no_effect_paper_count": None,
    "has_human_study": False,
}


def test_official_only_is_not_shown_as_zero_papers() -> None:
    item = {"근거": ["CosIng HUMECTANT"], "논문 수": None, "검수": AUTO_MAPPED}
    assert convert(item) == {
        "effect": "보습",
        **NO_COUNTS,
        "official_sources": ["CosIng"],
        "review_status": "unreviewed",
    }


@pytest.mark.parametrize("item", [None, {}])
def test_effect_without_basis_differs_from_official_only(item: dict | None) -> None:
    assert convert(item) == {
        "effect": "보습",
        **NO_COUNTS,
        "official_sources": [],
        "review_status": "unknown",
    }


def test_basis_from_before_grades() -> None:
    old = {"근거": [PAPER_TEXT], "논문 수": 4, "검수": AUTO_READ}
    assert convert(old) == {
        "effect": "보습",
        **NO_COUNTS,
        "paper_count": 4,
        "official_sources": [],
        "review_status": "unreviewed",
    }


def test_official_names_are_merged() -> None:
    sources = ("CosIng HUMECTANT", "CosIng MOISTURISING", "식약처 기능성 고시(미백)", "팀 분류")
    item = graded("A", 2, 2, 2, sources=sources, review=AUTO_MAPPED)
    assert convert(item)["official_sources"] == ["CosIng", "식약처 고시"]


@pytest.mark.parametrize(
    "review, want",
    [
        (AUTO_MAPPED, "unreviewed"),
        (AUTO_READ, "unreviewed"),
        ("처음 보는 값", "unknown"),
        (None, "unknown"),
    ],
)
def test_review_status_is_never_guessed(review: str | None, want: str) -> None:
    assert convert(graded("B", 2, 2, 0, review=review))["review_status"] == want


def test_unknown_grade_and_impossible_counts_are_left_empty() -> None:
    evidence = convert(graded("E", 1, 2, 3))
    assert evidence["grade"] is None
    assert evidence["nonhuman_paper_count"] is None
    assert evidence["other_paper_count"] is None


def test_reference_effects_are_left_out() -> None:
    basis = {"보습": graded("B", 2, 2, 0), "_참고": {"미백": graded("D", 1, 0, 0)}, "_note": "고시"}
    assert [item.effect for item in build_effect_evidence(["보습"], basis)] == ["보습"]


# ── TL-02 응답부터 대화 이력까지 ──

BASIS = {
    # 많이 쓰는 성분일수록 등급이 낮다. 등급으로 정렬하면 순서가 뒤집힌다.
    "T1": {"보습": graded("C", 3, 0, 0), "_참고": {"미백": graded("D", 1, 0, 0)}},
    "T2": {"보습": graded("B", 4, 3, 1)},
    "T3": {"보습": graded("A", 5, 3, 2)},
}
INGREDIENTS = [("T1", "글리세린", "GLYCERIN"), ("T2", "판테놀", "PANTHENOL"), ("T3", "꿀", "HONEY")]


def make_rows(with_basis: bool = True) -> IngredientRows:
    return IngredientRows(
        ingredients=[
            (item_id, name, inci, ["보습"], True, "3", "", BASIS[item_id] if with_basis else None)
            for item_id, name, inci in INGREDIENTS
        ],
        aliases=[(name, item_id) for item_id, name, _ in INGREDIENTS],
        type_share=[("serum", "T1", 80.0), ("serum", "T2", 50.0), ("serum", "T3", 10.0)],
        evidence=[],  # 논문 문장은 test_ingredient_api.py에서 확인한다
    )


def recommend(rows: IngredientRows) -> list[dict]:
    response = TestClient(create_ingredient_app(rows)).post(
        "/api/ingredients/candidates",
        json={
            "project_id": str(uuid4()),
            "condition_version": 1,
            "market_country": "JP",
            "product_type": "세럼",
            "question": "보습 성분을 추천해줘",
            "recent_ingredients": [],
        },
    )
    assert response.status_code == 200
    return response.json()["candidates"]


def test_grade_does_not_change_recommendation() -> None:
    graded_items, plain_items = recommend(make_rows()), recommend(make_rows(with_basis=False))
    assert [item["ingredient_id"] for item in graded_items] == ["T1", "T2", "T3"]
    assert [item["effect_evidence"][0]["grade"] for item in graded_items] == ["C", "B", "A"]
    for item in graded_items + plain_items:
        del item["effect_evidence"]
    assert graded_items == plain_items


@pytest.fixture
def lab_database(tmp_path: Path, monkeypatch) -> Path:
    """랩실의 TL-02·TL-03 호출이 위 합성 자료의 성분 조회 API로 가게 한다."""
    ingredient_api = TestClient(create_ingredient_app(make_rows()))

    def request(self, response_model, *, payload, **_):
        response = ingredient_api.post(self.address.path, json=payload.model_dump(mode="json"))
        assert response.status_code == 200
        return response_model.model_validate_json(response.content)

    monkeypatch.setattr(TeamEndpoint, "request", request)
    for name in ("SLLM_GENERATE_URL", "FITCH_TL16_URL", "FITCH_TL04_URL", "FITCH_TL13_URL"):
        monkeypatch.delenv(name, raising=False)
    for name, path in (("FITCH_TL02_URL", "candidates"), ("FITCH_TL03_URL", "evidence")):
        monkeypatch.setenv(name, f"http://127.0.0.1/api/ingredients/{path}")
    return tmp_path / "lab.sqlite3"


def start_project(client: TestClient) -> str:
    conditions = {"market_country": "JP", "product_type": "세럼"}
    project = client.post(
        "/projects", json={"product_name": "근거 등급 검증 세럼", "conditions": conditions}
    ).json()
    return f"/projects/{project['project_id']}/lab/turns"


def ask_lab(client: TestClient, turns: str, message: str) -> dict:
    response = client.post(
        turns, json={"request_id": message, "condition_version": 1, "message": message}
    )
    assert response.status_code == 201, response.text
    return response.json()["result"]


def grades(result: dict) -> list[tuple[str, str, bool]]:
    return [
        (item["ingredient_id"], entry["grade"], entry["has_human_study"])
        for item in result["ingredients"]
        for entry in item["effect_evidence"]
    ]


def test_evidence_reaches_lab_result_follow_up_and_history(lab_database: Path) -> None:
    with TestClient(create_lab_app(lab_database)) as client:
        turns = start_project(client)
        first = ask_lab(client, turns, "보습 성분을 추천해줘")
        assert grades(first) == [("T1", "C", False), ("T2", "B", True), ("T3", "A", True)]
        follow_up = ask_lab(client, turns, "두 번째 성분의 근거는?")
        assert follow_up["ingredients"] == first["ingredients"][1:2]
        # 노트는 새로 찾지 않고 직전 성분을 그대로 이어 쓴다
        note = ask_lab(client, turns, "지금 내용으로 실험 노트 초안 만들어줘")
        assert note["ingredients"] == follow_up["ingredients"]

    with TestClient(create_lab_app(lab_database)) as client:
        saved = client.get(turns).json()["turns"]
        assert [turn["result"] for turn in saved] == [first, follow_up, note]


def test_history_saved_before_this_field_still_opens(lab_database: Path) -> None:
    with TestClient(create_lab_app(lab_database)) as client:
        turns = start_project(client)
        ask_lab(client, turns, "보습 성분을 추천해줘")

    connection = sqlite3.connect(lab_database)
    ((response,),) = connection.execute("SELECT response FROM lab_turns").fetchall()
    old = json.loads(response)
    for item in old["result"]["ingredients"]:
        del item["effect_evidence"]
    connection.execute("UPDATE lab_turns SET response = ?", (json.dumps(old),))
    connection.commit()
    connection.close()

    with TestClient(create_lab_app(lab_database)) as client:
        (saved,) = client.get(turns).json()["turns"]
        assert [item["effect_evidence"] for item in saved["result"]["ingredients"]] == [[], [], []]
        # 예전 대화에 이어 물으면 성분 조회 API의 값으로 채워진다
        assert grades(ask_lab(client, turns, "첫 번째 성분의 근거는?")) == [("T1", "C", False)]
