"""노트 요청 정답 규칙(ingredient_ids 비움)이 팀 상담 흐름에서 직전 상담을 이어받는지 본다.

학습 데이터 정답 규칙(gold-rules-v0): "노트 만들어 줘"처럼 성분을 가리키지 않는 노트 요청은
ingredient_ids를 비운다. 팀 workflow는 의도가 experiment_note이고 고른 성분이 비면 직전 상담의
성분을 쓴다. 이 테스트는 팀 공개 API(POST /projects, /lab/turns)와 우리 추론 서버(가짜 모델)를
실제 HTTP로 이어, 그 동작이 유지되는지 확인한다. 실제 모델은 부르지 않고 팀 코드는 고치지 않는다.

팀 코드(backend · fastapi)가 없으면 건너뛴다. 통합 판정에서는 FITCH_REQUIRE_TEAM_CONTRACT=1로
건너뛰지 않고 통과해야 한다.
"""

from __future__ import annotations

import json
import os
import threading
from contextlib import contextmanager

import pytest

if os.environ.get("FITCH_REQUIRE_TEAM_CONTRACT") == "1":
    from fastapi.testclient import TestClient

    from backend.app.main import create_app
else:
    TestClient = pytest.importorskip("fastapi.testclient").TestClient
    create_app = pytest.importorskip("backend.app.main").create_app

from sllm import gold_rules as gold  # noqa: E402
from sllm.backends import Generation  # noqa: E402
from sllm.schema import UNDERSTAND  # noqa: E402
from sllm.server import make_server  # noqa: E402

NOTE_QUESTION = "이 내용으로 노트 만들어 줘."  # 학습 데이터 uq_note 템플릿과 같은 모양


class ScriptedBackend:
    """정해진 규칙으로 답하는 가짜 모델. 질문 이해 결과를 기록한다."""

    name = "scripted"
    mode = "mock"

    def __init__(self):
        self.understood: list[dict] = []

    def generate(self, task, messages, ctx, items, **kwargs):
        if task == UNDERSTAND:
            country = ctx["project"]["market_country"]
            question = messages[1]["content"]
            if NOTE_QUESTION in question:
                text = gold.understanding("experiment_note", [], country)  # 정답 규칙 그대로
            else:
                first = ctx["ingredient_candidates"][0]["ingredient_id"]
                text = gold.understanding("ingredient_info", [first], country)
            self.understood.append(json.loads(text))
        else:  # 받은 근거를 모두 인용
            text = "\n".join(f"- {f['value']} [{f['fact_id']}]" for f in items)
        return Generation(text=text, finish_reason="stop", model="scripted", revision=None)


@contextmanager
def live_server(backend):
    server = make_server("127.0.0.1", 0, backend, api_key=None)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        yield f"http://127.0.0.1:{server.server_address[1]}"
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=5)
        assert not thread.is_alive()


def _turn(client, project, request_id, message):
    response = client.post(
        f"{project}/lab/turns",
        json={"request_id": request_id, "condition_version": 1, "message": message},
    )
    assert response.status_code == 201, response.text
    return response.json()


def test_note_request_with_empty_ids_keeps_previous_consultation(tmp_path, monkeypatch):
    for name in list(os.environ):
        if name.startswith("FITCH_") and name.endswith("_URL"):
            monkeypatch.delenv(name)  # 팀 도구는 내장 목업(샘플 근거)
    backend = ScriptedBackend()
    with live_server(backend) as base:
        monkeypatch.setenv("SLLM_GENERATE_URL", f"{base}/generate")
        monkeypatch.setenv("SLLM_TIMEOUT_SECONDS", "10")
        with TestClient(create_app(tmp_path / "lab.sqlite3")) as client:
            created = client.post(
                "/projects",
                json={
                    "product_name": "JP 세럼",
                    "conditions": {"market_country": "JP", "product_type": "세럼"},
                },
            )
            assert created.status_code == 201
            project = f"/projects/{created.json()['project_id']}"

            # 1. 근거가 있는 상담
            consult = _turn(client, project, "consult", "시카 성분이 궁금해요")
            details = consult["result"]["consultation"]
            assert [c["task"] for c in consult["result"]["model_calls"]] == [
                UNDERSTAND,
                "ingredient_consult",
            ]
            assert details["used_fact_ids"] and details["source_ids"]
            picked = backend.understood[-1]["ingredient_ids"]
            assert picked

            # 2. 노트 요청: 질문 이해는 experiment_note + ingredient_ids [] (정답 규칙)
            note_turn = _turn(client, project, "note", NOTE_QUESTION)
            assert backend.understood[-1]["intent"] == "experiment_note"
            assert backend.understood[-1]["ingredient_ids"] == []
            assert [c["task"] for c in note_turn["result"]["model_calls"]] == [
                UNDERSTAND,
                "experiment_note",
            ]

    # 3. 노트가 직전 상담의 성분 · 근거 ID · 출처 ID를 이어받았다
    note = note_turn["experiment_note"]
    assert note is not None
    assert note_turn["parent_execution_id"] == consult["execution_id"]
    assert note["used_fact_ids"] == details["used_fact_ids"]
    assert note["source_ids"] == details["source_ids"]
    assert note_turn["result"]["consultation"]["candidate_ids"] == picked
