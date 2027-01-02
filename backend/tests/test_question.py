"""질문에서 효능·성분 찾기. DB 대신 조회 결과를 흉내 낸 값을 쓴다."""

from uuid import uuid4

import pytest

from backend.app.ai.schemas import RunRequest
from backend.app.ai.workflows import orchestrator, question
from backend.app.ai.workflows.question import Mention, find_effects, find_mentions


class FakeConn:
    """SQL의 결과(질문에 글자가 들어 있는 이름)를 돌려준다."""

    def __init__(self, *names: tuple[str, str]) -> None:
        self.rows = [
            {"key": key, "ingredient_id": ingredient_id, "name_ko": key}
            for key, ingredient_id in names
        ]

    def execute(self, sql: str, params: dict) -> "FakeConn":
        if "names" in params:
            self.found = [row for row in self.rows if row["name_ko"] in params["names"]]
        else:
            self.found = [row for row in self.rows if row["key"] in params["text"]]
        return self

    def fetchall(self) -> list[dict]:
        return self.found


def mentions(message: str, *names: tuple[str, str]) -> list[tuple[str, list[str]]]:
    found = find_mentions(FakeConn(*names), message)  # type: ignore[arg-type]
    return [(m.text, [ingredient_id for ingredient_id, _ in m.matches]) for m in found]


@pytest.mark.parametrize(
    ("message", "effects"),
    [
        ("주름이랑 보습에 좋은 거", ("보습", "주름")),
        ("피부 톤이 칙칙해", ("미백",)),
        ("번들거림이 심해", ("피지",)),
        ("토너 만들고 싶어", ()),
    ],
)
def test_find_effects(message: str, effects: tuple[str, ...]) -> None:
    assert find_effects(message) == effects


def test_keeps_the_longest_name_in_question_order() -> None:
    names = (("히알루론산", "B"), ("가수분해히알루론산", "C"), ("레티놀", "A"))
    assert mentions("레티놀이랑 가수분해 히알루론산 비교", *names) == [
        ("레티놀", ["A"]),
        ("가수분해 히알루론산", ["C"]),
    ]


def test_same_name_keeps_every_ingredient() -> None:
    assert mentions("세라마이드 어때", ("세라마이드", "A"), ("세라마이드", "B")) == [
        ("세라마이드", ["A", "B"])
    ]


def test_common_name_offers_the_official_ones() -> None:
    names = (("세라마이드엔피", "A"), ("세라마이드에이피", "B"))
    assert mentions("세라마이드 장벽 어때", *names) == [("세라마이드", ["A", "B"])]


def test_ignores_effect_words_and_parts_of_english_words() -> None:
    assert mentions("보습 serum이 좋아?", ("보습", "A"), ("rum", "B")) == []


def plan(message: str, monkeypatch: pytest.MonkeyPatch, found: list | None, **fields: object):
    monkeypatch.setattr(question, "lookup_mentions", lambda text: found)
    body = {"run_id": uuid4(), "feature": "ingredient", "message": message} | fields
    return orchestrator.make_plan(RunRequest.model_validate(body))


RETINOL = Mention("레티놀", (("FC-ING-000001", "레티놀"),))


def test_effect_without_name_goes_the_button_way(monkeypatch: pytest.MonkeyPatch) -> None:
    result = plan("주름에 좋은 거 뭐야?", monkeypatch, [])
    assert (result.steps, result.action) == (("ingredient", "regulation"), "add")
    assert result.effects == ("주름",)


US_SERUM = {"market_country": "US", "product_type": "serum"}


def test_named_ingredient_keeps_id_and_effect(monkeypatch: pytest.MonkeyPatch) -> None:
    result = plan("레티놀은 주름에 효과 있어?", monkeypatch, [RETINOL], project=US_SERUM)
    assert (result.ingredient_ids, result.effects) == (("FC-ING-000001",), ("주름",))
    assert result.steps == ("consult",)


def test_named_ingredient_needs_country_and_type(monkeypatch: pytest.MonkeyPatch) -> None:
    result = plan("레티놀은 주름에 효과 있어?", monkeypatch, [RETINOL])
    assert result.answer_status == "needs_clarification"


def test_asks_back_for_a_shared_name(monkeypatch: pytest.MonkeyPatch) -> None:
    shared = Mention("세라마이드", (("A", "세라마이드엔피"), ("B", "세라마이드에이피")))
    result = plan("세라마이드 어때", monkeypatch, [shared])
    assert result.answer_status == "needs_clarification"
    assert "세라마이드엔피" in result.answer


def test_without_db_does_not_assume_there_is_no_name(monkeypatch: pytest.MonkeyPatch) -> None:
    assert plan("레티놀은 주름에 효과 있어?", monkeypatch, None).answer_status == "out_of_scope"


def test_button_does_not_look_up_names(monkeypatch: pytest.MonkeyPatch) -> None:
    result = plan(
        "더할 성분 찾기",
        monkeypatch,
        [RETINOL],
        action="add",
        project={"target_effects": ["보습"]},
    )
    assert result.steps == ("ingredient", "regulation")


PANTHENOL = Mention("판테놀", (("B", "판테놀"),))


def referred(monkeypatch: pytest.MonkeyPatch, *history: str) -> orchestrator.Plan:
    names = {"레티놀": RETINOL, "판테놀": PANTHENOL}
    monkeypatch.setattr(
        question,
        "lookup_mentions",
        lambda text: [mention for name, mention in names.items() if name in text],
    )
    run = RunRequest.model_validate(
        {
            "run_id": uuid4(),
            "feature": "ingredient",
            "message": "그 성분은 피지에도 좋아?",
            "project": {"market_country": "US", "product_type": "serum"},
            "history": [{"role": "user", "content": content} for content in history],
        }
    )
    return orchestrator.make_plan(run)


def test_that_ingredient_is_the_last_one_named(monkeypatch: pytest.MonkeyPatch) -> None:
    plan = referred(monkeypatch, "판테놀 어때?", "레티놀은 주름에 좋아?", "고마워")
    assert (plan.steps, plan.ingredient_ids, plan.effects) == (
        ("consult",),
        ("FC-ING-000001",),
        ("피지",),
    )


@pytest.mark.parametrize("history", [(), ("안녕",), ("레티놀이랑 판테놀 알려줘",)])
def test_unclear_that_ingredient_asks_back(
    monkeypatch: pytest.MonkeyPatch, history: tuple[str, ...]
) -> None:
    plan = referred(monkeypatch, *history)
    assert (plan.steps, plan.answer_status) == ((), "needs_clarification")
