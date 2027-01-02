from uuid import uuid4

import pytest

from backend.app.ai.agents import ingredient, regulation
from backend.app.ai.models import openai_client
from backend.app.ai.schemas import Regulation, RunRequest, RunResponse
from backend.app.ai.workflows import graph

PROJECT = {"market_country": "US", "target_effects": ["보습"]}
BENCH = {"items": [{"ingredient_id": "MOCK-BENCH", "conc_pct": 2.0}]}
# 번호가 작을수록 근거 논문이 많다.
IDS = [f"I{n}" for n in range(1, 13)]


def card(ingredient_id: str, paper: int, direction: str = "좋아짐", subject: str = "사람") -> dict:
    return {
        "card_no": f"{paper}-1",
        "paper_id": str(paper),
        "ingredient_id": ingredient_id,
        "ingredient_name": f"성분{ingredient_id}",
        "direction": direction,
        "subject": subject,
        "title": "Study",
        "year": 2020,
        "url": "https://doi.org/10.1/x",
    }


CARDS = [
    card(key, n * 100 + k) for n, key in enumerate(IDS, start=1) for k in range(len(IDS) + 1 - n)
]


@pytest.fixture(autouse=True)
def cards(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(graph, "load_effect_cards", lambda effects: CARDS)
    reply = openai_client.Reply("글", "test-model", 1, 1, 1)
    monkeypatch.setattr(openai_client, "generate", lambda *args: reply)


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


def added(response: RunResponse) -> list[str]:
    return [change.ingredient_id for change in response.result.proposed_changes]


def test_recommends_from_cards_without_the_bench() -> None:
    bench = {"items": [{"ingredient_id": "I1"}]}
    response = run(action="add", project=PROJECT, bench=bench)
    assert (response.mock, added(response)) == (False, ["I2", "I3", "I4"])
    assert "1. 성분I2: 좋아졌다는 논문 11편(사람 대상 11편)" in response.result.answer
    assert response.result.warnings == graph.ADD_WARNINGS
    assert {source["ingredient_id"] for source in response.result.sources} == {"I2", "I3", "I4"}
    assert all(change.requires_approval for change in response.result.proposed_changes)


def test_only_positive_results_make_a_candidate() -> None:
    found = ingredient.pick_additions(
        [
            card("A", 1, "차이 없음"),
            card("B", 2, "일부 좋아짐", "쥐"),
            card("B", 3, "나빠짐"),
        ],
        set(),
    )
    (only,) = found
    assert (only.ingredient_id, only.papers, only.human_papers, only.other_papers) == ("B", 1, 0, 1)


@pytest.mark.parametrize("blocked", [1, 4])
def test_blocked_candidate_is_replaced(monkeypatch: pytest.MonkeyPatch, blocked: int) -> None:
    block(monkeypatch, *IDS[:blocked])
    response = run(action="add", project=PROJECT)
    assert added(response) == IDS[blocked : blocked + 3]
    assert actors(response).count("ingredient") >= 2


def test_holds_after_two_replacements(monkeypatch: pytest.MonkeyPatch) -> None:
    block(monkeypatch, *IDS)
    response = run(action="add", project=PROJECT)
    assert added(response) == []
    assert response.result.answer == graph.ALL_REJECTED
    assert actors(response).count("ingredient") == 1 + graph.MAX_REPLACEMENTS


def test_no_candidate_is_insufficient_evidence(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(graph, "load_effect_cards", lambda effects: [])
    response = run(action="add", project=PROJECT)
    assert response.result.answer_status == "insufficient_evidence"
    assert response.result.answer == graph.NO_CANDIDATE
    assert actors(response) == ["orchestrator", "ingredient"]
