"""팀 계약 #114(temp-3) 반영 시험: out_of_scope · as_of_date · 응답 선택 키.

가짜 모델로만 돈다(모델 다운로드 · 네트워크 없음). 팀 검증기 시험은 #114가 들어간 팀 계약
(backend/app/ai/sllm_contract.py)이 있을 때만 돈다. FITCH_REQUIRE_TEAM_CONTRACT=1이면
#114 전 계약이나 팀 코드가 없을 때 건너뛰지 않고 실패한다.
"""

from __future__ import annotations

import contextlib
import json
import os
import threading
import urllib.error
import urllib.request

import pytest

import sllm.server as srv
from sllm.backends import Generation
from sllm.generate import run
from sllm.prompts import (
    INTENT_GUIDE,
    PROMPT_V3,
    PROMPT_V4,
    PROMPT_VERSION,
    build_messages,
    messages_digest,
    system_prompt,
)
from sllm.schema import (
    INTENTS,
    OPTIONAL_RESPONSE_KEYS,
    RESPONSE_KEYS,
    UNDERSTAND,
    SllmError,
    adapt_facts,
    check_as_of_date,
    response,
    understanding_problems,
)

CANDIDATES = [{"ingredient_id": "ING-1", "name": "성분A"}]
CONTEXT = {
    "project": {"market_country": "US", "product_type": "세럼"},
    "ingredient_candidates": CANDIDATES,
    "recent_ingredients": [],
}
FACTS = {
    "items": [{"fact_id": "F-1", "kind": "regulation", "value": "허용", "source_ids": ["S-1"]}]
}
GOOD = {
    "intent": "ingredient_info",
    "ingredient_ids": ["ING-1"],
    "country": "US",
    "concentrations": [],
    "needs_clarification": False,
    "clarifying_question": None,
}
OUT = {**GOOD, "intent": "out_of_scope", "ingredient_ids": [], "country": None}
DATE = "2026-12-26"
GEN_TASKS = ("ingredient_consult", "combination_explain", "experiment_note")


class Scripted:
    """정해진 답을 차례로 돌려주는 가짜 모델. 받은 messages를 기록한다."""

    def __init__(self, answers, name="scripted", mode="base", adapter_version=None):
        self.answers = list(answers)
        self.name, self.mode = name, mode
        if adapter_version is not None:
            self.adapter_version = adapter_version
        self.calls: list[list[dict]] = []

    def generate(self, task, messages, ctx, items, *, deadline=None):
        self.calls.append(messages)
        return Generation(
            text=self.answers.pop(0), finish_reason="stop", model="scripted", revision=None
        )


def cite():
    return Scripted(["판정은 허용입니다 [F-1]"])


def error_of(fn) -> SllmError:
    with pytest.raises(SllmError) as info:
        fn()
    return info.value


# --- ① out_of_scope ----------------------------------------------------------


def test_intents_follow_team_contract_order():
    assert INTENTS == (
        "ingredient_info",
        "combination_check",
        "regulation_check",
        "experiment_note",
        "other",
        "out_of_scope",
    )


def test_v4_lists_out_of_scope_and_separates_other_from_it():
    system = system_prompt(UNDERSTAND, PROMPT_V4)
    assert f"  - out_of_scope: {INTENT_GUIDE['out_of_scope']}" in system
    assert "화장품 제품 기획과 관련 있지만" in INTENT_GUIDE["other"]


def test_v3_understanding_prompt_still_has_five_intents():
    system = system_prompt(UNDERSTAND, PROMPT_V3)
    assert "out_of_scope" not in system and "other" in system


def test_out_of_scope_answer_passes():
    assert understanding_problems(OUT, ["ING-1"]) == []
    rec = run(UNDERSTAND, "오늘 날씨 어때?", context=CONTEXT, backend=Scripted([json.dumps(OUT)]))
    assert rec.response["data"]["intent"] == "out_of_scope"


def test_out_of_scope_has_no_extra_content_rule():
    # 백엔드가 out_of_scope를 되묻기보다 먼저 처리한다. 우리는 기존 계약 검사만 한다.
    asking = {**OUT, "needs_clarification": True, "clarifying_question": "무엇을 도와드릴까요?"}
    assert understanding_problems(asking, ["ING-1"]) == []


# --- ② as_of_date 형식 ---------------------------------------------------------


@pytest.mark.parametrize("value", ["2026-12-26", "2028-02-29", "2027-01-05"])
def test_valid_dates_pass(value):
    assert check_as_of_date(value) == value


def test_missing_and_null_date_are_the_same():
    assert check_as_of_date(None) is None
    a = run("ingredient_consult", "질문", facts=FACTS, backend=cite(), prompt_version=PROMPT_V4)
    b = run(
        "ingredient_consult",
        "질문",
        facts=FACTS,
        backend=cite(),
        prompt_version=PROMPT_V4,
        as_of_date=None,
    )
    assert a.messages_sha == b.messages_sha and b.as_of_date is None and not b.as_of_date_used


@pytest.mark.parametrize(
    "value",
    [
        "",
        "2027-02-29",  # 윤년 아님
        "2026-13-01",
        "2026-1-5",
        "2026/12/26",
        "2026-12-26T00:00:00",
        " 2026-12-26",
        "２０２６-１２-２６",  # 전각 숫자
        20261226,
        True,
        ["2026-12-26"],
    ],
)
def test_bad_dates_are_rejected(value):
    err = error_of(lambda: check_as_of_date(value))
    assert err.code == "invalid_request" and err.http_status == 422


def test_bad_date_is_rejected_before_calling_model():
    backend = cite()
    err = error_of(
        lambda: run("ingredient_consult", "질문", facts=FACTS, backend=backend, as_of_date="x")
    )
    assert err.http_status == 422 and backend.calls == []


# --- ② as_of_date 입력 ---------------------------------------------------------


@pytest.mark.parametrize("task", GEN_TASKS)
def test_v4_generation_input_carries_date(task):
    backend = cite()
    rec = run(task, "질문", facts=FACTS, backend=backend, prompt_version=PROMPT_V4, as_of_date=DATE)
    sent = backend.calls[0]
    assert f'"as_of_date": "{DATE}"' in sent[1]["content"]
    assert sent == build_messages(
        task, "질문", facts=adapt_facts(FACTS), prompt_version=PROMPT_V4, as_of_date=DATE
    )
    assert rec.as_of_date == DATE and rec.as_of_date_used
    assert rec.messages_sha == messages_digest(sent)


def test_v4_rule_says_date_is_not_evidence():
    system = system_prompt("combination_explain", PROMPT_V4)
    assert "as_of_date가 있으면 그 날짜 기준 사전 검토" in system
    assert "날짜를 근거로 판정을 새로 만들거나 바꾸지 않는다" in system


def test_v4_input_without_date_is_unchanged():
    items = adapt_facts(FACTS)
    before = build_messages("ingredient_consult", "질문", facts=items, prompt_version=PROMPT_V4)
    after = build_messages(
        "ingredient_consult", "질문", facts=items, prompt_version=PROMPT_V4, as_of_date=None
    )
    assert before == after and 'as_of_date":' not in before[1]["content"]


def test_v3_receives_date_but_does_not_use_it():
    backend = cite()
    rec = run("ingredient_consult", "질문", facts=FACTS, backend=backend, as_of_date=DATE)
    plain = build_messages("ingredient_consult", "질문", facts=adapt_facts(FACTS))
    assert backend.calls[0] == plain  # v3 메시지는 날짜가 와도 바이트가 같다
    assert rec.prompt_version == PROMPT_V3 and rec.as_of_date == DATE
    assert rec.as_of_date_used is False


def test_understanding_never_gets_date():
    backend = Scripted([json.dumps(GOOD)])
    rec = run(
        UNDERSTAND,
        "질문",
        context=CONTEXT,
        backend=backend,
        prompt_version=PROMPT_V4,
        as_of_date=DATE,
    )
    assert DATE not in json.dumps(backend.calls[0], ensure_ascii=False)
    assert rec.as_of_date == DATE and rec.as_of_date_used is False


def test_repair_keeps_date_record_and_first_prompt_version():
    backend = Scripted(["{틀린 JSON", json.dumps(GOOD)])
    rec = run(
        UNDERSTAND,
        "질문",
        context=CONTEXT,
        backend=backend,
        prompt_version=PROMPT_V4,
        as_of_date=DATE,
        repair=True,
    )
    assert rec.repair_result == "ok" and len(backend.calls) == 2
    assert DATE not in json.dumps(backend.calls[1], ensure_ascii=False)
    assert rec.as_of_date == DATE and rec.response["prompt_version"] == PROMPT_V4


# --- ③ 응답 선택 키 -----------------------------------------------------------


def test_response_omits_empty_optional_keys():
    body = response("ingredient_consult", "t", {}, "m", "base", 1)
    assert tuple(body) == RESPONSE_KEYS
    body = response(
        "ingredient_consult", "t", {}, "m", "base", 1, adapter_version="", prompt_version=None
    )
    assert tuple(body) == RESPONSE_KEYS  # 빈 값도 null로 보내지 않고 뺀다
    body = response(
        "ingredient_consult", "t", {}, "m", "finetuned", 1, adapter_version="a1", prompt_version="p"
    )
    assert tuple(body) == (*RESPONSE_KEYS, *OPTIONAL_RESPONSE_KEYS)


def test_generated_answer_has_prompt_version():
    rec = run("ingredient_consult", "질문", facts=FACTS, backend=cite(), prompt_version=PROMPT_V4)
    assert rec.outcome == "generated" and rec.response["prompt_version"] == PROMPT_V4
    assert "adapter_version" not in rec.response  # base 모델


def test_mock_and_code_insufficient_have_no_version_keys():
    mock = run("ingredient_consult", "질문", facts=FACTS, backend="mock")
    empty = run("ingredient_consult", "질문", facts=None, backend=cite())
    for rec in (mock, empty):
        assert tuple(rec.response) == RESPONSE_KEYS
    assert mock.outcome == "mock" and empty.outcome == "code_insufficient"


def test_adapter_version_only_from_finetuned_backend_setting():
    tuned = Scripted(["답 [F-1]"], mode="finetuned", adapter_version="qlora-4b-r1")
    rec = run("ingredient_consult", "질문", facts=FACTS, backend=tuned)
    assert rec.response["adapter_version"] == "qlora-4b-r1" == rec.adapter_version
    bare = Scripted(["답 [F-1]"], mode="finetuned")  # 설정값이 없으면 주장하지 않는다
    base = Scripted(["답 [F-1]"], adapter_version="qlora-4b-r1")  # base는 속성이 있어도 넣지 않음
    for backend in (bare, base):
        rec = run("ingredient_consult", "질문", facts=FACTS, backend=backend)
        assert "adapter_version" not in rec.response and rec.adapter_version is None


# --- 서버 ----------------------------------------------------------------------


@contextlib.contextmanager
def live(backend, **kwargs):
    server = srv.make_server("127.0.0.1", 0, backend, api_key=None, **kwargs)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        yield f"http://127.0.0.1:{server.server_address[1]}"
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=5)


def post(url, body):
    req = urllib.request.Request(
        url, data=json.dumps(body).encode(), headers={"Content-Type": "application/json"}
    )
    try:
        with urllib.request.urlopen(req, timeout=10) as resp:
            return resp.status, json.loads(resp.read())
    except urllib.error.HTTPError as exc:
        return exc.code, json.loads(exc.read())


GEN_BODY = {"task": "combination_explain", "question": "같이 써도 돼?", "facts": FACTS}


def test_http_v4_server_puts_date_in_messages_and_reports_v4():
    backend = cite()
    with live(backend, prompt_version=PROMPT_V4) as base:
        status, body = post(base + "/generate", {**GEN_BODY, "as_of_date": DATE})
    assert status == 200 and body["prompt_version"] == PROMPT_V4
    assert f'"as_of_date": "{DATE}"' in backend.calls[0][1]["content"]
    assert set(RESPONSE_KEYS) <= set(body) <= set(RESPONSE_KEYS) | set(OPTIONAL_RESPONSE_KEYS)


def test_http_default_server_uses_default_version_and_accepts_date():
    backend = cite()
    with live(backend) as base:
        status, body = post(base + "/generate", {**GEN_BODY, "as_of_date": DATE})
    assert status == 200 and body["prompt_version"] == PROMPT_VERSION == PROMPT_V3
    assert DATE not in backend.calls[0][1]["content"]


def test_http_null_date_is_accepted():
    with live(cite(), prompt_version=PROMPT_V4) as base:
        status, _ = post(base + "/generate", {**GEN_BODY, "as_of_date": None})
    assert status == 200


@pytest.mark.parametrize("value", ["", "2027-02-29", 20261226])
def test_http_bad_date_is_422(value):
    backend = cite()
    with live(backend, prompt_version=PROMPT_V4) as base:
        status, body = post(base + "/generate", {**GEN_BODY, "as_of_date": value})
    assert status == 422 and body["error"]["code"] == "invalid_request" and backend.calls == []


def test_http_unknown_key_is_still_422():
    with live(cite()) as base:
        status, body = post(base + "/generate", {**GEN_BODY, "asof": DATE})
    assert status == 422 and "asof" in body["error"]["message"]


def test_make_server_rejects_unknown_prompt_version():
    with pytest.raises(ValueError, match="prompt-v9"):
        srv.make_server("127.0.0.1", 0, "mock", api_key=None, prompt_version="prompt-v9")


def test_main_passes_prompt_version_to_server(monkeypatch):
    seen = {}

    class Fake:
        def serve_forever(self):
            raise KeyboardInterrupt

        def server_close(self):
            pass

    def fake_make_server(*args, **kwargs):
        seen.update(kwargs)
        return Fake()

    monkeypatch.delenv(srv.KEY_ENV, raising=False)
    monkeypatch.setattr(srv, "make_server", fake_make_server)
    srv.main(["--backend", "mock", "--allow-no-auth", "--prompt-version", PROMPT_V4])
    assert seen["prompt_version"] == PROMPT_V4


# --- 팀 검증기(#114 계약) -------------------------------------------------------

REQUIRE = os.environ.get("FITCH_REQUIRE_TEAM_CONTRACT") == "1"


def team():
    """#114가 들어간 팀 계약 모듈. 없으면 건너뛴다(REQUIRE면 실패)."""
    try:
        from backend.app.ai import sllm_client, sllm_contract
    except ImportError:
        if REQUIRE:
            raise
        pytest.skip("팀 코드(backend)가 없습니다")
    if "adapter_version" not in sllm_contract.ModelCall.model_fields:
        if REQUIRE:
            pytest.fail("팀 계약이 #114 전입니다")
        pytest.skip("팀 계약이 #114 전입니다")
    return sllm_client, sllm_contract


def team_roundtrip(task, backend, *, prompt_version=PROMPT_V4, **request):
    client, contract = team()
    req = contract.GenerateRequest(task=task, **request)
    payload = json.loads(req.model_dump_json())
    status, body = srv.handle_generate(payload, backend, prompt_version=prompt_version)
    assert status == 200, body
    parsed = client.response_adapter.validate_json(json.dumps(body))
    client.validate_output(req, parsed)
    return payload, body, parsed


def test_team_request_with_date_passes_team_validator():
    payload, body, parsed = team_roundtrip(
        "combination_explain", cite(), question="같이 써도 돼?", facts=FACTS, as_of_date=DATE
    )
    assert payload["as_of_date"] == DATE and parsed.prompt_version == PROMPT_V4
    assert parsed.adapter_version is None and "adapter_version" not in body


def test_team_request_without_date_omits_the_key():
    payload, body, parsed = team_roundtrip(
        "ingredient_consult", "mock", question="효과 알려줘", facts=FACTS
    )
    assert "as_of_date" not in payload and parsed.prompt_version is None
    assert tuple(body) == RESPONSE_KEYS  # 선택 키 없음도 통과


def test_team_validator_accepts_both_optional_keys():
    tuned = Scripted(["판정은 허용입니다 [F-1]"], mode="finetuned", adapter_version="qlora-4b-r1")
    _, _, parsed = team_roundtrip("ingredient_consult", tuned, question="질문", facts=FACTS)
    assert parsed.adapter_version == "qlora-4b-r1" and parsed.prompt_version == PROMPT_V4


def test_team_validator_accepts_out_of_scope():
    _, _, parsed = team_roundtrip(
        UNDERSTAND, Scripted([json.dumps(OUT)]), question="오늘 날씨 어때?", context=CONTEXT
    )
    assert parsed.data.intent == "out_of_scope"
