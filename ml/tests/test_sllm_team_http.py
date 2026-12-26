"""팀 클라이언트로 우리 추론 서버를 실제 HTTP로 부른다 (WORKLOG [22]).

팀 SllmClient(HttpInference) → 실제 HTTP → 우리 서버(sllm.server) → 팀 검증기.
백엔드 앱·화면 없이 sLLM 쪽 끝이 팀 호출 코드와 통하는지 본다.

- 모델은 부르지 않는다(mock·가짜 백엔드). 실제 Qwen 호출은 수동 기록이다(WORKLOG [22]).
- mock은 프로젝트 국가만 돌려주고 질문 속 나라는 읽지 않는다. 그래서 여기서는 통신·형식만 보고
  "질문 속 나라 우선" 규칙은 보지 않는다.
- 시간 초과는 세 가지를 나눈다: 서버가 보낸 504 / 클라이언트가 기다리다 끊음 / 서버 연결 실패.

팀 코드(backend 패키지)와 pydantic이 없으면 건너뛴다. 통합 완료 판정에서는
FITCH_REQUIRE_TEAM_CONTRACT=1로 실행해 건너뛰지 않고 반드시 통과해야 한다.
"""

from __future__ import annotations

import os
import socket
import threading
import urllib.error
import urllib.request
from contextlib import contextmanager

import pytest

if os.environ.get("FITCH_REQUIRE_TEAM_CONTRACT") == "1":
    from backend.app.ai.sllm_client import HttpInference, InferenceError, SllmClient
    from backend.app.ai.sllm_contract import GenerateRequest
else:
    client = pytest.importorskip("backend.app.ai.sllm_client")
    contract = pytest.importorskip("backend.app.ai.sllm_contract")
    HttpInference, InferenceError = client.HttpInference, client.InferenceError
    SllmClient, GenerateRequest = client.SllmClient, contract.GenerateRequest

from sllm.backends import TIMEOUT, BackendError, Generation  # noqa: E402
from sllm.base_set import BASE_SET  # noqa: E402
from sllm.server import make_server  # noqa: E402

CONTEXT = {
    "project": {"market_country": "JP", "product_type": "세럼"},
    "ingredient_candidates": [{"ingredient_id": "sample-centella-asiatica", "name": "병풀추출물"}],
    "recent_ingredients": [],
}
FACTS = {
    "items": [
        {
            "fact_id": "DEMO-04",
            "kind": "efficacy",
            "value": "병풀추출물은 진정 효능 근거가 있다",
            "source_ids": ["SRC-1"],
        }
    ]
}
CASES = [
    ("understand_question", "시카 넣고 싶어요", CONTEXT, None),
    ("understand_question", "시카 넣고 싶어요", None, None),
    ("ingredient_consult", "진정 목적이에요", CONTEXT, FACTS),
    ("combination_explain", "조합 괜찮아?", CONTEXT, FACTS),
    ("experiment_note", "노트 만들어줘", CONTEXT, FACTS),
    ("ingredient_consult", "근거 없음", CONTEXT, None),  # 근거 부족 안내(모델 미호출)
]
CLIENT_TIMEOUT = 5.0


class FakeBackend:
    """서버 오류 경로를 만들기 위한 가짜 백엔드. 실제 모델을 부르지 않는다."""

    name = "fake"
    mode = "mock"

    def __init__(self, behavior):
        self.behavior = behavior

    def generate(self, task, messages, ctx, items, **kwargs):
        return self.behavior()


@contextmanager
def live_server(backend):
    """빈 포트에 서버를 띄우고, 끝나면 반드시 종료·join 한다."""
    server = make_server("127.0.0.1", 0, backend, api_key=None)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        yield f"http://127.0.0.1:{server.server_address[1]}"
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=5)
        assert not thread.is_alive(), "서버 스레드가 끝나지 않음"


def team_client(base_url, timeout=CLIENT_TIMEOUT):
    return SllmClient(HttpInference(f"{base_url}/generate", timeout))


def call(sllm, task, question, context=None, facts=None):
    request = GenerateRequest(task=task, question=question, context=context, facts=facts)
    return sllm.generate(task, question, context=request.context, facts=request.facts)


def test_health_over_http():
    with live_server("mock") as base:
        with urllib.request.urlopen(base + "/health", timeout=CLIENT_TIMEOUT) as resp:
            assert resp.status == 200


@pytest.mark.parametrize(("task", "question", "context", "facts"), CASES)
def test_team_client_over_http_passes_team_validator(task, question, context, facts):
    # SllmClient.generate 안에서 팀 response_adapter·validate_output을 통과해야 반환된다
    with live_server("mock") as base:
        response = call(team_client(base), task, question, context, facts)
    assert response.task == task


def test_insufficient_evidence_over_http():
    with live_server("mock") as base:
        response = call(team_client(base), "ingredient_consult", "근거 없음", CONTEXT, None)
    assert response.data.status == "insufficient_evidence"
    assert response.data.used_fact_ids == []


def test_project_country_over_http_without_reasking():
    with live_server("mock") as base:
        data = call(team_client(base), "understand_question", "시카 넣고 싶어요", CONTEXT).data
    assert data.country == "JP"
    assert data.needs_clarification is False and data.clarifying_question is None


def test_base_set_v2_over_http():
    with live_server("mock") as base:
        sllm = team_client(base)
        for _qid, task, question, context, facts in BASE_SET:
            assert call(sllm, task, question, context, facts).task == task


def test_server_422_reaches_team_client_as_invalid_request():
    # 팀 GenerateRequest는 빈 질문을 허용하지만 우리 서버는 거부한다 → 실제 HTTP 422
    with live_server("mock") as base:
        with pytest.raises(InferenceError) as err:
            team_client(base).generate("ingredient_consult", "", context=None, facts=None)
    assert (err.value.code, err.value.status_code) == ("invalid_request", 422)


def test_raw_invalid_json_gets_422():
    with live_server("mock") as base:
        req = urllib.request.Request(
            base + "/generate",
            data=b"{not json",
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        with pytest.raises(urllib.error.HTTPError) as err:
            urllib.request.urlopen(req, timeout=CLIENT_TIMEOUT)
        err.value.close()
    assert err.value.code == 422


def test_server_sent_504_reaches_team_client_as_timeout():
    def raise_timeout():
        raise BackendError(TIMEOUT)

    with live_server(FakeBackend(raise_timeout)) as base:
        with pytest.raises(InferenceError) as err:
            call(team_client(base), "ingredient_consult", "진정 목적이에요", CONTEXT, FACTS)
    assert (err.value.code, err.value.status_code) == ("timeout", 504)


def test_client_wait_timeout_is_team_timeout_not_server_504():
    # 서버는 504를 보내지 않는다. 팀 클라이언트가 기다리다 끊어서 timeout(504)으로 바꾼다
    release = threading.Event()

    def wait_then_fail():
        release.wait(timeout=10)
        raise BackendError(TIMEOUT)

    try:
        with live_server(FakeBackend(wait_then_fail)) as base:
            with pytest.raises(InferenceError) as err:
                call(
                    team_client(base, timeout=0.5),
                    "ingredient_consult",
                    "진정 목적이에요",
                    CONTEXT,
                    FACTS,
                )
            release.set()  # 서버 종료 전에 처리 중인 요청을 풀어 준다
    finally:
        release.set()
    assert (err.value.code, err.value.status_code) == ("timeout", 504)


def test_server_format_failure_reaches_team_client_as_upstream_failure():
    # 모델 답이 JSON이 아니면 우리 서버가 502(json_parse)를 보낸다
    def not_json():
        return Generation(text="JSON 아님", finish_reason="stop", model="fake", revision=None)

    with live_server(FakeBackend(not_json)) as base:
        with pytest.raises(InferenceError) as err:
            call(team_client(base), "understand_question", "시카 넣고 싶어요", CONTEXT)
    assert (err.value.code, err.value.status_code) == ("upstream_failure", 502)


def test_server_down_is_upstream_failure():
    with socket.socket() as sock:  # 빈 포트를 잡았다가 닫아서 아무도 듣지 않는 주소를 만든다
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
    with pytest.raises(InferenceError) as err:
        call(
            team_client(f"http://127.0.0.1:{port}"),
            "ingredient_consult",
            "진정 목적이에요",
            CONTEXT,
            FACTS,
        )
    assert (err.value.code, err.value.status_code) == ("upstream_failure", 502)
