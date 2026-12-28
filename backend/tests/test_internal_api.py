from pathlib import Path
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient

from backend.app.main import create_app

KEY = "test-internal-key"


@pytest.fixture
def client(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> TestClient:
    monkeypatch.setenv("INTERNAL_API_KEY", KEY)
    return TestClient(create_app(tmp_path / "lab.sqlite3"))


def payload() -> dict[str, object]:
    return {
        "run_id": str(uuid4()),
        "project_id": str(uuid4()),
        "condition_version": 1,
        "feature": "ingredient",
        "message": "나이아신아마이드 알려줘",
        "conditions": {"market_country": "JP", "product_type": "세럼"},
    }


@pytest.mark.parametrize("headers", [{}, {"X-Internal-Key": "wrong"}])
def test_rejects_missing_or_wrong_key(client: TestClient, headers: dict[str, str]) -> None:
    assert client.post("/internal/runs", json=payload(), headers=headers).status_code == 401


def test_rejects_every_request_when_server_key_is_missing(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.delenv("INTERNAL_API_KEY")
    response = client.post("/internal/runs", json=payload(), headers={"X-Internal-Key": ""})
    assert response.status_code == 401


def test_returns_mock_result(client: TestClient) -> None:
    body = payload()
    response = client.post("/internal/runs", json=body, headers={"X-Internal-Key": KEY})
    assert response.status_code == 200
    assert response.json()["run_id"] == body["run_id"]
    assert response.json()["is_mock"] is True
