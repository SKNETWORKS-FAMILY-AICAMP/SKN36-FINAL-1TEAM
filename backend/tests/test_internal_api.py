from uuid import uuid4

import pytest
from fastapi.testclient import TestClient

from backend.app.main import create_app

KEY = "test-internal-key"


@pytest.fixture
def client(monkeypatch: pytest.MonkeyPatch) -> TestClient:
    monkeypatch.setenv("INTERNAL_API_KEY", KEY)
    return TestClient(create_app())


def payload() -> dict[str, object]:
    return {"run_id": str(uuid4()), "feature": "ingredient", "message": "나이아신아마이드 알려줘"}


def test_health_is_open_and_reports_only_the_process(client: TestClient) -> None:
    response = client.get("/health")
    assert (response.status_code, response.json()) == (200, {"status": "ok"})


@pytest.mark.parametrize(("method", "path"), [("GET", "status"), ("POST", "runs")])
@pytest.mark.parametrize("headers", [{}, {"X-Internal-Key": "wrong"}])
def test_rejects_missing_or_wrong_key(
    client: TestClient, method: str, path: str, headers: dict[str, str]
) -> None:
    body = payload() if method == "POST" else None
    response = client.request(method, f"/internal/{path}", json=body, headers=headers)
    assert response.status_code == 401


def test_rejects_every_request_when_server_key_is_missing(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.delenv("INTERNAL_API_KEY")
    assert client.get("/internal/status", headers={"X-Internal-Key": ""}).status_code == 401


def test_status_says_data_is_not_ready(client: TestClient, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("REFERENCE_DATABASE_URL", raising=False)
    response = client.get("/internal/status", headers={"X-Internal-Key": KEY})
    assert response.json() == {"status": "ok", "data_ready": False}


def test_run_says_result_is_mock(client: TestClient) -> None:
    # 시장 진입은 아직 모의 값이다.
    project = {"market_country": "US"}
    body = payload() | {"feature": "planning", "message": "시장 알려줘", "project": project}
    response = client.post("/internal/runs", json=body, headers={"X-Internal-Key": KEY})
    assert response.status_code == 200
    body = response.json()
    assert (body["status"], body["mock"]) == ("success", True)


def test_invalid_run_is_422(client: TestClient) -> None:
    body = payload() | {"message": ""}
    response = client.post("/internal/runs", json=body, headers={"X-Internal-Key": KEY})
    assert response.status_code == 422
