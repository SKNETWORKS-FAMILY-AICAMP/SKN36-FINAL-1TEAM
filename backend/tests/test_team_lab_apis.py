import json
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from threading import Thread
from urllib.parse import parse_qs, urlsplit

from fastapi.testclient import TestClient

from backend.app.main import create_app

SETTINGS = {
    "FITCH_TL02_URL": "/candidates",
    "FITCH_TL03_URL": "/literature",
    "FITCH_TL16_URL": "/graph",
    "FITCH_TL04_URL": "/regulation",
    "FITCH_TL13_URL": "/combination",
    "FITCH_NOTE_SAVE_URL": "/notes",
    "FITCH_NOTE_READ_URL": "/notes",
}
RULE_FACT = {
    "fact_id": "rule:1",
    "kind": "rule",
    "value": "통합 검사용 관계",
    "source_ids": ["RULE-1"],
}
GRAPH_RELATION = {
    "relation_id": "relation-1",
    "kind": "efficacy",
    "path": ["test-centella", "진정"],
    "rule_ids": ["R-1"],
    "source_ids": ["GRAPH-1"],
}
FAKE_RESPONSES = {
    "/candidates": {"candidates": [{"ingredient_id": "test-centella", "name": "병풀추출물"}]},
    "/literature": {
        "facts": [
            {
                "fact_id": "literature:1",
                "kind": "article",
                "value": "검증용 문헌",
                "source_ids": ["PAPER-1"],
            }
        ]
    },
    "/graph": {"relations": [GRAPH_RELATION]},
    "/regulation": {"status": "confirmed", "decision": "restricted", "facts": [RULE_FACT]},
    "/combination": {"status": "confirmed", "facts": [RULE_FACT]},
}


def test_configured_team_tools_and_note_retry_use_the_remote_apis(
    tmp_path: Path, monkeypatch
) -> None:
    calls: list[tuple[str, dict]] = []
    note_attempts: list[tuple[str, dict]] = []
    remote_notes: dict[str, dict] = {}

    class Handler(BaseHTTPRequestHandler):
        def reply(self, status: int, output: dict) -> None:
            data = json.dumps(output).encode("utf-8")
            self.send_response(status)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        def do_POST(self) -> None:
            payload = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            calls.append((self.path, payload))
            if self.path != "/notes":
                self.reply(200, FAKE_RESPONSES[self.path])
                return
            note_attempts.append((self.headers["Idempotency-Key"], payload))
            remote_notes.setdefault(payload["note_id"], payload)
            if len(note_attempts) == 1:
                self.reply(503, {"error": "saved but response lost"})
            else:
                self.reply(200, remote_notes[payload["note_id"]])

        def do_GET(self) -> None:
            query = parse_qs(urlsplit(self.path).query)
            note = remote_notes[query["note_id"][0]]
            calls.append(("read-note", query))
            self.reply(200, note)

    monkeypatch.delenv("SLLM_GENERATE_URL", raising=False)
    with ThreadingHTTPServer(("127.0.0.1", 0), Handler) as server:
        thread = Thread(target=server.serve_forever)
        thread.start()
        try:
            for setting, resource in SETTINGS.items():
                monkeypatch.setenv(setting, f"http://127.0.0.1:{server.server_port}{resource}")
            verify_team_flow(tmp_path, calls, note_attempts)
        finally:
            server.shutdown()
            thread.join(timeout=5)


def verify_team_flow(tmp_path: Path, calls: list, note_attempts: list) -> None:
    database = tmp_path / "lab.sqlite3"
    with TestClient(create_app(database)) as client:
        project = client.post(
            "/projects",
            json={
                "product_name": "팀 API 검증 세럼",
                "conditions": {"market_country": "JP", "product_type": "세럼"},
            },
        ).json()
        lab = f"/projects/{project['project_id']}/lab"

        def ask(request_id: str, message: str):
            return client.post(
                f"{lab}/turns",
                json={
                    "request_id": request_id,
                    "condition_version": 1,
                    "message": message,
                },
            )

        first = ask("first", "시카를 넣고 싶어요").json()["result"]["consultation"]
        assert first["candidate_ids"] == ["test-centella"]
        assert first["tool_modes"] == {"TL-02": "api"}
        consult = ask("consult", "진정 목적이에요").json()["result"]["consultation"]
        assert consult["tool_modes"] == {"TL-02": "api", "TL-03": "api"}
        assert consult["source_ids"] == ["PAPER-1"]

        response = ask("note", "실험 노트 초안을 만들어줘")
        assert response.status_code == 502
        assert response.json()["error"]["service"] == "note_save"
        note_id = note_attempts[0][0]
        assert client.get(f"{lab}/notes/{note_id}").status_code == 409
        replay = ask("note", "실험 노트 초안을 만들어줘")
        assert replay.status_code == 200
        note = replay.json()["experiment_note"]
        assert note["source_ids"] == ["PAPER-1"]
        assert note["note_id"] == note_id
        assert note_attempts == [(note_id, note), (note_id, note)]

        regulation = ask("regulation", "그 성분 규제는?").json()["result"]
        assert regulation["regulatory_status"] == "restricted"
        assert regulation["consultation"]["source_ids"] == ["RULE-1"]
        combination = ask("combination", "그 성분 조합 충돌은?").json()["result"]
        assert combination["model_calls"][-1]["task"] == "combination_explain"
        assert combination["consultation"]["tool_modes"]["TL-13"] == "api"

    with TestClient(create_app(database)) as client:
        assert client.get(f"{lab}/notes/{note_id}").json() == note
    rule_calls = [payload for path, payload in calls if path in {"/regulation", "/combination"}]
    assert len(rule_calls) == 2
    # 일반 상담에서는 그래프를 부르지 않고 규제·조합 질문에서만 부른다.
    assert [path for path, _ in calls].count("/graph") == 2
    assert all(payload["relations"] == [GRAPH_RELATION] for payload in rule_calls)
    assert all(payload["market_country"] == "JP" for payload in rule_calls)
    assert ("read-note", {"project_id": [project["project_id"]], "note_id": [note_id]}) in calls
