import json
from datetime import date
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from io import BytesIO
from pathlib import Path
from threading import Thread

import pytest
from fastapi.testclient import TestClient

from backend.app.ai import sllm_client
from backend.app.ai.sllm_client import HttpInference
from backend.app.ai.sllm_contract import GenerateRequest
from backend.app.ai.sllm_mock import mock_inference
from backend.app.main import create_app


def create_project(client: TestClient) -> str:
    response = client.post(
        "/projects",
        json={
            "product_name": "JP 시카 세럼",
            "conditions": {"market_country": "JP", "product_type": "세럼"},
        },
    )
    assert response.status_code == 201
    return f"/projects/{response.json()['project_id']}"


def submit(client: TestClient, project: str, request_id: str, message: str):
    return client.post(
        f"{project}/lab/turns",
        json={
            "request_id": request_id,
            "condition_version": 1,
            "message": message,
        },
    )


def test_mock_consultation_and_note_are_grounded_and_persisted(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.delenv("SLLM_GENERATE_URL", raising=False)
    database = tmp_path / "lab.sqlite3"
    note_question = "지금 내용으로 실험 노트 초안 만들어줘"
    with TestClient(create_app(database)) as client:
        project = create_project(client)
        first = submit(client, project, "first", "시카를 넣고 싶어요").json()
        assert [call["task"] for call in first["result"]["model_calls"]] == ["understand_question"]
        assert first["result"]["consultation"]["clarification"]

        consultation = submit(client, project, "consult", "진정 목적이에요").json()
        result = consultation["result"]
        assert [call["task"] for call in result["model_calls"]] == [
            "understand_question",
            "ingredient_consult",
        ]
        assert result["consultation"]["source_ids"] == ["DEMO-04"]
        assert result["consultation"]["used_fact_ids"] == ["ingredient:sample-centella-asiatica"]
        assert "[ingredient:" not in result["answer"]

        response = submit(client, project, "note", note_question)
        assert response.status_code == 201
        note_turn = response.json()
        assert note_turn["parent_execution_id"] == consultation["execution_id"]
        assert [call["task"] for call in note_turn["result"]["model_calls"]] == [
            "understand_question",
            "experiment_note",
        ]
        assert all(call["mode"] == "mock" for call in note_turn["result"]["model_calls"])
        note = note_turn["experiment_note"]
        assert note["execution_id"] == note_turn["execution_id"]
        assert note["source_ids"] == ["DEMO-04"]
        assert "병풀추출물" in note["draft"]

    with TestClient(create_app(database)) as client:
        assert client.get(f"{project}/lab/notes/{note['note_id']}").json() == note
        replay = submit(client, project, "note", note_question)
        assert replay.status_code == 200
        assert replay.json()["experiment_note"] == note
        other = create_project(client)
        assert client.get(f"{other}/lab/notes/{note['note_id']}").status_code == 404
        empty = submit(client, other, "note", note_question).json()
        assert empty["result"]["answer"] == "확인된 근거가 부족해 답변을 보류했어요."
        assert empty["experiment_note"] is None


@pytest.mark.parametrize("invalid_citation", [False, True])
def test_configured_generate_endpoint_and_output_check(
    tmp_path: Path, monkeypatch, invalid_citation: bool
) -> None:
    calls: list[tuple[str, dict]] = []

    class GenerateHandler(BaseHTTPRequestHandler):
        def do_POST(self) -> None:
            body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            calls.append((self.path, body))
            result = json.loads(mock_inference(GenerateRequest.model_validate(body)))
            result.update(model="test-base-qwen", mode="base")
            if invalid_citation and body["task"] == "ingredient_consult":
                result["text"] += " [unknown-fact]"
            response = json.dumps(result).encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(response)))
            self.end_headers()
            self.wfile.write(response)

    with ThreadingHTTPServer(("127.0.0.1", 0), GenerateHandler) as server:
        thread = Thread(target=server.serve_forever)
        thread.start()
        try:
            monkeypatch.setenv(
                "SLLM_GENERATE_URL", f"http://127.0.0.1:{server.server_port}/generate"
            )
            with TestClient(create_app(tmp_path / "lab.sqlite3")) as client:
                project = create_project(client)
                response = submit(client, project, "consult", "병풀추출물 진정 근거는?")
                if invalid_citation:
                    assert response.status_code == 502
                    assert response.json()["error"]["code"] == "invalid_output"
                    assert client.get(f"{project}/lab/turns").json()["turns"] == []
                else:
                    assert response.status_code == 201
                    result = response.json()["result"]
                    assert [call["mode"] for call in result["model_calls"]] == ["base", "base"]
                    assert result["consultation"]["source_ids"] == ["DEMO-04"]
        finally:
            server.shutdown()
            thread.join(timeout=5)

    assert [path for path, _ in calls] == ["/generate", "/generate"]
    assert [body["task"] for _, body in calls] == ["understand_question", "ingredient_consult"]
    assert calls[0][1]["facts"] is None
    assert calls[0][1]["context"]["project"] == {"market_country": "JP", "product_type": "세럼"}
    assert calls[1][1]["facts"]["items"][0]["source_ids"] == ["DEMO-04"]


def serve_inference(monkeypatch, tmp_path: Path, reply):
    """내장 목업 대신 reply(body)가 만든 응답을 쓰는 앱 클라이언트와 요청 기록."""
    calls: list[dict] = []

    def request(self, generate_request: GenerateRequest) -> bytes:
        calls.append(generate_request.model_dump(mode="json"))
        return json.dumps(reply(generate_request)).encode("utf-8")

    monkeypatch.setenv("SLLM_GENERATE_URL", "http://127.0.0.1:1/generate")
    monkeypatch.setattr(HttpInference, "__call__", request)
    return TestClient(create_app(tmp_path / "lab.sqlite3")), calls


def test_out_of_scope_skips_evidence_and_keeps_context(tmp_path: Path, monkeypatch) -> None:
    def reply(request: GenerateRequest) -> dict:
        return json.loads(mock_inference(request))

    client, calls = serve_inference(monkeypatch, tmp_path, reply)
    with client:
        project = create_project(client)
        consulted = submit(client, project, "consult", "병풀추출물 진정 근거는?").json()["result"]
        calls.clear()

        outside = submit(client, project, "outside", "오늘 날씨 어때?").json()["result"]
        assert [call["task"] for call in calls] == ["understand_question"]
        assert outside["consultation"]["intent"] == "out_of_scope"
        assert outside["consultation"]["tool_ids"] == ["TL-02"]
        assert outside["ingredients"] == consulted["ingredients"]

        note = submit(client, project, "note", "지금 내용으로 실험 노트 초안 만들어줘").json()
        assert note["experiment_note"]["source_ids"] == ["DEMO-04"]


@pytest.mark.parametrize(
    ("question", "intent"),
    [
        ("점심 맛집 추천해줘", "out_of_scope"),
        ("날씨가 건조할 때 쓸 보습 성분 추천해줘", "ingredient_info"),
        ("날씨에 따라 성분이 변할까?", "ingredient_info"),
    ],
)
def test_mock_marks_only_unrelated_questions_out_of_scope(question: str, intent: str) -> None:
    request = GenerateRequest(task="understand_question", question=question)

    assert json.loads(mock_inference(request))["data"]["intent"] == intent


@pytest.mark.parametrize("versions", [{}, {"adapter_version": "a1", "prompt_version": "prompt-v4"}])
def test_model_calls_keep_optional_versions(tmp_path: Path, monkeypatch, versions: dict) -> None:
    def reply(request: GenerateRequest) -> dict:
        result = json.loads(mock_inference(request))
        del result["adapter_version"], result["prompt_version"]
        return result | versions

    client, _ = serve_inference(monkeypatch, tmp_path, reply)
    with client:
        project = create_project(client)
        result = submit(client, project, "consult", "병풀추출물 진정 근거는?").json()["result"]
        assert len(result["model_calls"]) == 2
        for call in result["model_calls"]:
            assert call["adapter_version"] == versions.get("adapter_version")
            assert call["prompt_version"] == versions.get("prompt_version")


@pytest.mark.parametrize("as_of_date", [None, date(2026, 12, 25)])
def test_as_of_date_is_sent_only_when_present(monkeypatch, as_of_date: date | None) -> None:
    bodies: list[dict] = []

    def fake_urlopen(request, timeout):
        bodies.append(json.loads(request.data))
        return BytesIO(b"{}")

    monkeypatch.setattr(sllm_client, "urlopen", fake_urlopen)
    HttpInference("http://127.0.0.1:1/generate", 1)(
        GenerateRequest(task="combination_explain", question="조합?", as_of_date=as_of_date)
    )

    assert bodies[0].get("as_of_date") == (as_of_date and "2026-12-25")
    assert ("as_of_date" in bodies[0]) is (as_of_date is not None)


@pytest.mark.parametrize("key", ["", "test-sllm-key"])
def test_api_key_is_sent_as_bearer_header(monkeypatch, key: str) -> None:
    headers: list[str | None] = []

    def fake_urlopen(request, timeout):
        headers.append(request.get_header("Authorization"))
        return BytesIO(b"{}")

    monkeypatch.setattr(sllm_client, "urlopen", fake_urlopen)
    monkeypatch.setenv("SLLM_GENERATE_URL", "http://127.0.0.1:1/generate")
    monkeypatch.setenv("SLLM_SERVER_API_KEY", key)
    sllm_client.configured_sllm().request(
        GenerateRequest(task="combination_explain", question="조합?")
    )

    assert headers == [f"Bearer {key}" if key else None]
