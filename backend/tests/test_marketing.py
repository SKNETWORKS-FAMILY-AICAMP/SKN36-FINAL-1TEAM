"""⑥⑦ 마케팅 글. OpenAI와 수출 자료는 가짜 값을 쓴다."""

import io
import json
import urllib.error
from datetime import date
from uuid import uuid4

import pytest

from backend.app.ai.agents import marketing
from backend.app.ai.models import openai_client
from backend.app.ai.schemas import RunRequest
from backend.app.ai.workflows import graph
from backend.app.core import database
from backend.app.domains.market.exports import ExportSeries, _actuals, _forecast

PROJECT = {
    "market_country": "US",
    "product_type": "serum",
    "target_effects": ["보습"],
    "quantity": 3000,
}


def series() -> ExportSeries:
    rows = [
        {
            "trade_month": date(year, month, 1),
            "export_usd": usd,
            "source_code": "kcs",
            "name": "수출입 통계",
            "provider": "관세청",
            "reference_url": "https://example.test",
        }
        for year, usd in ((2025, 100), (2026, 150))
        for month in (9, 10, 11)
    ]
    return ExportSeries(
        country_code="US",
        country_name="미국",
        hs_code="3304991000",
        actual=_actuals(rows),
        forecast=_forecast([], is_sales_market=True, last_actual=date(2026, 11, 1)),
    )


def run(message: str) -> object:
    body = {
        "run_id": uuid4(),
        "feature": "marketing",
        "message": message,
        "project": PROJECT,
    }
    return graph.execute(RunRequest.model_validate(body))


@pytest.fixture
def prompts(monkeypatch: pytest.MonkeyPatch) -> list[str]:
    seen: list[str] = []

    def generate(system: str, user: str, timeout_sec: float) -> openai_client.Reply:
        assert 0 < timeout_sec <= graph.RUN_LIMIT_SEC
        seen.append(user)
        return openai_client.Reply("가짜 글", "test-model", 10, 5, 7)

    monkeypatch.setattr(openai_client, "generate", generate)
    monkeypatch.setattr(marketing, "load_exports", lambda country: series())
    return seen


def test_strategy_gets_conditions_and_computed_numbers(prompts: list[str]) -> None:
    response = run("마케팅 초안 써줘")
    assert (response.status, response.mock) == ("success", False)
    assert response.result.answer == "[마케팅 초안]\n가짜 글"
    assert response.result.warnings == [marketing.EXPORT_SCOPE, marketing.NOT_CHECKED]
    assert response.result.sources[0]["source_code"] == "kcs"
    assert "희망 수량(개): 3000" in prompts[0] and "총 예산(만 원): 미정" in prompts[0]
    assert "450달러" in prompts[0] and "+50.0%" in prompts[0]
    assert response.usage == {
        "model": "test-model",
        "input_tokens": 10,
        "output_tokens": 5,
        "latency_ms": 7,
    }


def test_content_says_it_is_not_checked(prompts: list[str]) -> None:
    response = run("홍보 문구 써줘")
    assert response.result.answer == "[홍보 문구]\n가짜 글"
    assert response.result.warnings == [marketing.NOT_CHECKED]
    assert "[시장 자료]" not in prompts[0]
    assert [step.actor for step in response.trace] == ["orchestrator", "content", "regulation"]


def test_without_export_data_no_numbers_are_made_up(
    monkeypatch: pytest.MonkeyPatch, prompts: list[str]
) -> None:
    monkeypatch.setattr(marketing, "load_exports", lambda country: None)
    response = run("마케팅 전략 알려줘")
    assert "수출 자료: 없음" in prompts[0]
    assert response.result.warnings == [marketing.NO_EXPORTS, marketing.NOT_CHECKED]
    assert response.result.sources == []


def test_missing_key_is_a_failed_run(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    monkeypatch.delenv(database.URL_NAME, raising=False)
    response = run("홍보 문구 써줘")
    assert (response.status, response.error.code) == ("failed", "not_configured")
    assert response.error.message == graph.OPENAI_ERRORS["not_configured"]


def call(monkeypatch: pytest.MonkeyPatch, answer: object) -> openai_client.Reply:
    monkeypatch.setenv("OPENAI_API_KEY", "test-key")
    monkeypatch.setenv("OPENAI_MODEL", "test-model")

    def urlopen(request: object, timeout: float) -> io.BytesIO:
        if isinstance(answer, Exception):
            raise answer
        return io.BytesIO(json.dumps(answer).encode())

    monkeypatch.setattr(openai_client.urllib.request, "urlopen", urlopen)
    return openai_client.generate("s", "u", 5)


def test_reads_the_reply_and_token_counts(monkeypatch: pytest.MonkeyPatch) -> None:
    reply = call(
        monkeypatch,
        {
            "choices": [{"message": {"content": " 글 "}}],
            "usage": {"prompt_tokens": 3, "completion_tokens": 4},
        },
    )
    assert (reply.text, reply.input_tokens, reply.output_tokens) == ("글", 3, 4)


@pytest.mark.parametrize(
    ("answer", "code"),
    [
        (urllib.error.HTTPError("u", 401, "no", {}, None), "remote_error"),
        (urllib.error.URLError(TimeoutError()), "timeout"),
        (TimeoutError(), "timeout"),
        ({"choices": []}, "bad_response"),
        ({"choices": [{"message": {"content": ""}}]}, "bad_response"),
    ],
)
def test_call_failures_have_a_code(
    monkeypatch: pytest.MonkeyPatch, answer: object, code: str
) -> None:
    with pytest.raises(openai_client.OpenAiFailed) as failed:
        call(monkeypatch, answer)
    assert failed.value.code == code
