from uuid import uuid4

import pytest

from backend.app.ai.agents import ingredient, regulation
from backend.app.ai.schemas import Regulation, RunRequest, RunResponse
from backend.app.ai.workflows import graph

PROJECT = {"market_country": "US", "target_effects": ["보습"]}
BENCH = {"items": [{"ingredient_id": "MOCK-BENCH", "conc_pct": 2.0}]}


def run(message: str = "질문", **fields: object) -> RunResponse:
    body = {"run_id": uuid4(), "feature": "ingredient", "message": message} | fields
    return graph.execute(RunRequest.model_validate(body))


def actors(response: RunResponse) -> list[str]:
    return [step.actor for step in response.trace]


def block(monkeypatch: pytest.MonkeyPatch, *blocked: str) -> None:
    def check(ingredient_id: str, country: str | None) -> Regulation:
        return Regulation(decision="금지" if ingredient_id in blocked else "가능")

    monkeypatch.setattr(regulation, "check", check)


@pytest.mark.parametrize(
    ("fields", "expected"),
    [
        ({"action": "add"}, ["ingredient", "regulation"]),
        ({"action": "remove"}, ["ingredient"]),
        ({"action": "review"}, ["regulation", "experiment"]),
        ({"message": "보습에 좋은 성분 추천해줘"}, ["ingredient", "regulation"]),
        ({"message": "이 성분 빼줘"}, ["ingredient"]),
        ({"message": "미국 규제 한도 알려줘"}, ["regulation"]),
        ({"message": "같이 써도 되는지 조합 봐줘"}, ["regulation", "experiment"]),
        ({"feature": "planning", "message": "미국 시장 알려줘"}, ["market"]),
        ({"feature": "planning", "message": "제조사 찾아줘"}, ["request"]),
        ({"feature": "marketing", "message": "제품 컨셉 잡아줘"}, ["strategy"]),
        ({"feature": "marketing", "message": "마케팅 도와줘"}, ["strategy"]),
        ({"feature": "marketing", "message": "마케팅 문구 써줘"}, ["content", "regulation"]),
        ({"feature": "marketing", "message": "홍보 문구 써줘"}, ["content", "regulation"]),
    ],
)
def test_action_and_message_choose_agents(fields: dict, expected: list[str]) -> None:
    response = run(project=PROJECT, bench=BENCH, **fields)
    assert actors(response) == ["orchestrator", *expected]
    assert response.result.answer_status == "answered"
    assert response.result.answer


def test_button_wins_over_message() -> None:
    response = run("규제 알려줘", action="add", project=PROJECT)
    assert actors(response) == ["orchestrator", "ingredient", "regulation"]


@pytest.mark.parametrize(
    ("fields", "status"),
    [
        ({"message": "오늘 날씨 어때"}, "out_of_scope"),
        ({"feature": "marketing", "message": "점심 뭐 먹지"}, "out_of_scope"),
        ({"action": "add"}, "needs_clarification"),
        ({"action": "review", "project": PROJECT}, "needs_clarification"),
        ({"feature": "planning", "message": "시장 알려줘"}, "needs_clarification"),
    ],
)
def test_out_of_scope_and_missing_values_differ(fields: dict, status: str) -> None:
    response = run(**fields)
    assert response.result.answer_status == status
    assert actors(response) == ["orchestrator"]


@pytest.mark.parametrize("blocked", [1, 2])
def test_blocked_candidate_is_replaced(monkeypatch: pytest.MonkeyPatch, blocked: int) -> None:
    block(monkeypatch, *ingredient.MOCK_CANDIDATES[:blocked])
    response = run(action="add", project=PROJECT)
    (change,) = response.result.proposed_changes
    assert change.ingredient_id == ingredient.MOCK_CANDIDATES[blocked]
    assert change.requires_approval
    assert actors(response).count("ingredient") == blocked + 1


def test_holds_after_two_replacements(monkeypatch: pytest.MonkeyPatch) -> None:
    block(monkeypatch, *ingredient.MOCK_CANDIDATES)
    response = run(action="add", project=PROJECT)
    assert response.result.proposed_changes == []
    assert "보류" in response.result.answer
    assert actors(response).count("ingredient") == 1 + graph.MAX_REPLACEMENTS


def test_no_candidate_is_insufficient_evidence(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(ingredient, "pick_addition", lambda excluded: None)
    response = run(action="add", project=PROJECT)
    assert response.result.answer_status == "insufficient_evidence"
    assert actors(response) == ["orchestrator", "ingredient"]
