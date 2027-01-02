"""성분 질문에서 sLLM 설명까지. 카드·성분 조회·모델은 가짜 값을 쓴다."""

from uuid import uuid4

import pytest

from backend.app.ai.retrieval.cards import CardsUnavailable
from backend.app.ai.schemas import RunRequest
from backend.app.ai.workflows import consult, graph, question
from backend.app.ai.workflows.question import Mention
from backend.app.core import database

RETINOL = Mention("레티놀", (("A", "레티놀"),))
PANTHENOL = Mention("판테놀", (("B", "판테놀"),))


def card(no: int, ingredient: str, name: str) -> dict:
    return {
        "card_no": f"1000{no}-1",
        "ingredient_id": ingredient,
        "ingredient_name": name,
        "paper_id": f"1000{no}",
        "chunk_no": no,
        "subject": "사람(20명)",
        "dose": "0.1% 크림",
        "duration": "8주",
        "result": "주름이 감소함",
        "direction": "좋아짐",
        "effects": ["주름"],
    }


def run(monkeypatch: pytest.MonkeyPatch, found: list, cards: list, call=None):
    calls: list[dict] = []

    async def answer(req: dict, deadline_sec: float) -> dict:
        assert 0 < deadline_sec <= graph.RUN_LIMIT_SEC
        calls.append(req)
        ids = [item["fact_id"] for item in req["facts"]["items"]]
        if not ids:
            return {"text": "근거 없음", "data": {"status": "insufficient_evidence"}}
        return {"text": f"설명 {ids[0]}", "data": {"status": "ok", "used_fact_ids": ids}}

    # 성분 조회가 없는 곳에서도 돌도록 결과를 바꿔 끼운다.
    monkeypatch.delenv(database.URL_NAME, raising=False)
    monkeypatch.setattr(question, "lookup_mentions", lambda text: found)
    monkeypatch.setattr(consult, "load_cards", lambda ids: cards)
    monkeypatch.setattr(consult, "CALL", call or answer)
    body = {
        "run_id": uuid4(),
        "feature": "ingredient",
        "message": "주름에 효과 있어?",
        "project": {"market_country": "US", "product_type": "serum"},
    }
    return graph.execute(RunRequest.model_validate(body)), calls


def test_answers_with_the_sources_it_used(monkeypatch: pytest.MonkeyPatch) -> None:
    response, calls = run(monkeypatch, [RETINOL], [card(1, "A", "레티놀")])
    assert (response.status, response.mock) == ("success", False)
    assert response.result.answer_status == "answered"
    assert response.result.sources == [
        {"fact_id": "F1", "paper_id": "10001", "chunk_no": 1, "ingredient_id": "A",
         "card_no": "10001-1"}
    ]  # fmt: skip
    assert len(calls) == 1
    assert [step.actor for step in response.trace] == ["orchestrator", "ingredient"]


def test_sources_carry_the_paper_to_show(monkeypatch: pytest.MonkeyPatch) -> None:
    paper = {"title": "Retinol study", "year": 2020, "url": "https://doi.org/10.1/x"}
    response, calls = run(monkeypatch, [RETINOL], [card(1, "A", "레티놀") | paper])
    assert paper.items() <= response.result.sources[0].items()
    assert "Retinol study" not in str(calls)  # 모델에는 카드 글만 보낸다


def test_unreadable_cards_are_not_reported_as_no_evidence(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def broken(ids: list) -> list:
        raise CardsUnavailable

    response, calls = run(monkeypatch, [RETINOL], [])
    monkeypatch.setattr(consult, "load_cards", broken)
    response = graph.execute(
        RunRequest.model_validate(
            {
                "run_id": uuid4(),
                "feature": "ingredient",
                "message": "주름에 효과 있어?",
                "project": {"market_country": "US", "product_type": "serum"},
            }
        )
    )
    assert (response.status, response.error.code) == ("failed", "data_unavailable")
    assert response.error.message == graph.CARDS_ERROR
    assert calls == []


def test_asking_back_is_not_mock(monkeypatch: pytest.MonkeyPatch) -> None:
    shared = Mention("세라마이드", (("A", "세라마이드엔피"), ("B", "세라마이드에이피")))
    response, _ = run(monkeypatch, [shared], [])
    assert (response.mock, response.result.answer_status) == (False, "needs_clarification")


def test_without_cards_the_model_is_not_called(monkeypatch: pytest.MonkeyPatch) -> None:
    response, calls = run(monkeypatch, [RETINOL], [])
    assert response.result.answer_status == "insufficient_evidence"
    assert (response.result.answer, calls) == (consult.NO_EVIDENCE, [])


def test_two_ingredients_keep_both_answers(monkeypatch: pytest.MonkeyPatch) -> None:
    cards = [card(1, "A", "레티놀"), card(2, "B", "판테놀")]
    response, calls = run(monkeypatch, [RETINOL, PANTHENOL], cards)
    assert response.result.answer == "설명 F1\n\n설명 F2"
    assert [source["ingredient_id"] for source in response.result.sources] == ["A", "B"]
    assert len(calls) == 2


@pytest.mark.parametrize(
    ("code", "message"),
    [("timeout", "응답 시간이 초과"), ("remote_error", "만들지 못했어요")],
)
def test_model_failure_is_a_failed_run(
    monkeypatch: pytest.MonkeyPatch, code: str, message: str
) -> None:
    class Failed(Exception):
        pass

    async def fail(req: dict, deadline_sec: float) -> dict:
        error = Failed()
        error.code = code
        raise error

    response, _ = run(monkeypatch, [RETINOL], [card(1, "A", "레티놀")], fail)
    assert (response.status, response.result, response.error.code) == ("failed", None, code)
    assert message in response.error.message
