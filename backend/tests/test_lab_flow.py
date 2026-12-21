from pathlib import Path

from fastapi.testclient import TestClient

from backend.app.main import create_app

PROJECT = {
    "product_name": "시연용 보습 세럼",
    "conditions": {"market_country": "kr", "product_type": "세럼"},
}
FIRST = {"request_id": "first", "condition_version": 1, "message": "보습 성분을 추천해줘"}
FOLLOW_UP = {"request_id": "next", "condition_version": 1, "message": "첫 번째 성분의 근거는?"}


def create_project(client: TestClient) -> str:
    response = client.post("/projects", json=PROJECT)
    assert response.status_code == 201
    project = response.json()
    assert project["condition_version"] == 1
    assert project["conditions"]["market_country"] == "KR"
    return f"/projects/{project['project_id']}"


def test_follow_up_and_idempotent_retry_after_restart(tmp_path: Path) -> None:
    database = tmp_path / "lab.sqlite3"
    with TestClient(create_app(database)) as client:
        project = create_project(client)
        turns = f"{project}/lab/turns"
        response = client.post(turns, json=FIRST)
        assert response.status_code == 201
        first = response.json()
        assert first["parent_execution_id"] is None
        assert [item["name"] for item in first["result"]["ingredients"]] == ["판테놀", "글리세린"]

    with TestClient(create_app(database)) as client:
        response = client.post(turns, json=FIRST)
        assert response.status_code == 200
        assert response.json() == first
        assert client.post(turns, json={**FIRST, "message": "진정"}).status_code == 409

        response = client.post(turns, json=FOLLOW_UP)
        assert response.status_code == 201
        follow_up = response.json()
        assert follow_up["project_id"] == first["project_id"]
        assert follow_up["condition_version"] == first["condition_version"]
        assert follow_up["parent_execution_id"] == first["execution_id"]
        assert follow_up["execution_id"] != first["execution_id"]
        assert follow_up["result"]["data_mode"] == "sample"
        assert follow_up["result"]["regulatory_status"] == "needs_verification"
        assert [item["source_id"] for item in follow_up["result"]["ingredients"]] == ["DEMO-01"]

        saved = client.get(turns).json()["turns"]
        assert [turn["execution_id"] for turn in saved] == [
            first["execution_id"],
            follow_up["execution_id"],
        ]


def test_context_stays_with_its_project_and_conditions(tmp_path: Path) -> None:
    with TestClient(create_app(tmp_path / "lab.sqlite3")) as client:
        project = create_project(client)
        other_project = create_project(client)
        turns = f"{project}/lab/turns"
        assert client.post(turns, json=FIRST).status_code == 201

        response = client.post(f"{other_project}/lab/turns", json=FOLLOW_UP)
        assert response.status_code == 201
        assert response.json()["parent_execution_id"] is None
        assert response.json()["result"]["ingredients"] == []

        conditions = {"market_country": "US", "product_type": "세럼"}
        response = client.put(
            f"{project}/conditions", json={"condition_version": 1, "conditions": conditions}
        )
        assert response.status_code == 200
        assert response.json()["condition_version"] == 2
        current = client.get(project).json()
        assert current["conditions"]["market_country"] == "US"
        unchanged = client.put(
            f"{project}/conditions", json={"condition_version": 2, "conditions": conditions}
        )
        assert unchanged.json()["condition_version"] == 2
        assert client.post(turns, json=FOLLOW_UP).status_code == 409

        response = client.post(turns, json={**FOLLOW_UP, "condition_version": 2})
        assert response.status_code == 201
        assert response.json()["parent_execution_id"] is None
        assert response.json()["result"]["ingredients"] == []

        history = client.get(turns).json()["turns"]
        assert [turn["needs_review"] for turn in history] == [True, False]
        assert [turn["conditions"]["market_country"] for turn in history] == ["KR", "US"]


def test_japan_cica_lookup_clarification_and_tool_routing(tmp_path: Path) -> None:
    with TestClient(create_app(tmp_path / "lab.sqlite3")) as client:
        project = client.post(
            "/projects",
            json={**PROJECT, "conditions": {"market_country": "JP", "product_type": "세럼"}},
        ).json()
        turns = f"/projects/{project['project_id']}/lab/turns"
        response = client.post(turns, json={**FIRST, "message": "시카를 넣고 싶어요"})
        assert response.status_code == 201
        first = response.json()
        clarification = first["result"]["consultation"]
        assert clarification["candidate_ids"] == ["sample-centella-asiatica"]
        assert clarification["tool_ids"] == ["TL-02"]
        assert clarification["source_ids"] == []
        assert "목표 효능" in clarification["clarification"]

        follow_up = client.post(turns, json={**FOLLOW_UP, "message": "진정 목적이에요"}).json()
        assert follow_up["parent_execution_id"] == first["execution_id"]
        assert follow_up["condition_version"] == 1
        answer = follow_up["result"]["consultation"]
        assert answer["candidate_ids"] == ["sample-centella-asiatica"]
        assert answer["tool_ids"] == ["TL-02", "TL-03"]
        assert answer["source_ids"] == ["DEMO-04"]

        regulation = client.post(
            turns, json={**FOLLOW_UP, "request_id": "regulation", "message": "그 성분 규제는?"}
        ).json()
        assert regulation["result"]["consultation"]["tool_ids"] == ["TL-02", "TL-04"]
        assert regulation["result"]["regulatory_status"] == "needs_verification"
