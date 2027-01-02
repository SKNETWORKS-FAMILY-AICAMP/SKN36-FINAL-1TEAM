import asyncio

import pytest

from backend.app.ai.models import sllm_client


def ok(text: str, *facts: str) -> dict:
    return {"text": text, "data": {"status": "ok", "used_fact_ids": list(facts)}}


HELD = {"text": "보류 안내", "data": {"status": "held", "used_fact_ids": []}}
EMPTY = {"text": "근거 없음 안내", "data": {"status": "insufficient_evidence"}}


class Timeout(Exception):
    code = "timeout"


def explain(*outcomes: object):
    async def call(req: dict, deadline_sec: float) -> dict:
        assert deadline_sec == 20.0
        outcome = outcomes[req["n"]]
        if isinstance(outcome, Exception):
            raise outcome
        return outcome

    requests = [{"n": n} for n in range(len(outcomes))]
    return asyncio.run(sllm_client.explain(requests, 20.0, call))


def test_joins_answers_in_request_order() -> None:
    result = explain(ok("첫째", "F1"), ok("둘째", "F2", "F1"))
    assert (result.answer_status, result.answer) == ("answered", "첫째\n\n둘째")
    assert result.used_fact_ids == ["F1", "F2"]
    assert result.warnings == []


@pytest.mark.parametrize("other", [HELD, EMPTY, Timeout()])
def test_keeps_the_good_answer_and_warns(other: object) -> None:
    result = explain(ok("첫째", "F1"), other)
    assert (result.answer_status, result.answer) == ("answered", "첫째")
    assert result.warnings == [sllm_client.PARTIAL_WARNING]


@pytest.mark.parametrize(("body", "status"), [(HELD, "held"), (EMPTY, "insufficient_evidence")])
def test_held_and_no_evidence_stay_apart(body: dict, status: str) -> None:
    result = explain(body, body)
    assert (result.answer_status, result.answer) == (status, body["text"])
    assert result.used_fact_ids == []


def test_fails_when_nothing_answers() -> None:
    with pytest.raises(sllm_client.SllmFailed) as failed:
        explain(Timeout(), Timeout())
    assert failed.value.code == "timeout"


def test_no_request_is_no_evidence() -> None:
    assert explain().answer_status == "insufficient_evidence"
