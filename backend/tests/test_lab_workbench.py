from pathlib import Path
from uuid import uuid4

from fastapi.testclient import TestClient

from backend.app.main import create_app

PROJECT = {
    "product_name": "시연용 보습 세럼",
    "conditions": {"market_country": "KR", "product_type": "세럼"},
}
PANTHENOL = {"condition_version": 1, "ingredient_id": "sample-panthenol", "name": "판테놀"}


def create_project(client: TestClient) -> str:
    response = client.post("/projects", json=PROJECT)
    assert response.status_code == 201
    return f"/projects/{response.json()['project_id']}/lab/workbench"


def test_saved_ingredients_survive_restart(tmp_path: Path) -> None:
    database = tmp_path / "lab.sqlite3"
    with TestClient(create_app(database)) as client:
        workbench = create_project(client)
        items = f"{workbench}/ingredients"
        response = client.post(items, json=PANTHENOL)
        assert response.status_code == 201
        assert response.json()["ingredients"][0]["concentration_percent"] is None
        glycerin = {
            "condition_version": 1,
            "ingredient_id": "sample-glycerin",
            "name": "글리세린",
            "concentration_percent": 5,
        }
        assert client.post(items, json=glycerin).status_code == 201
        response = client.put(
            f"{items}/sample-panthenol",
            json={"condition_version": 1, "concentration_percent": 2.5},
        )
        assert response.status_code == 200

    with TestClient(create_app(database)) as client:
        saved = client.get(workbench).json()["ingredients"]
        assert [(item["name"], item["concentration_percent"]) for item in saved] == [
            ("판테놀", 2.5),
            ("글리세린", 5.0),
        ]

        response = client.put(
            f"{items}/sample-panthenol",
            json={"condition_version": 1, "concentration_percent": None},
        )
        assert response.json()["ingredients"][0]["concentration_percent"] is None
        response = client.delete(f"{items}/sample-panthenol?condition_version=1")
        assert response.status_code == 200
        assert [item["name"] for item in response.json()["ingredients"]] == ["글리세린"]


def test_duplicate_missing_and_invalid_requests(tmp_path: Path) -> None:
    with TestClient(create_app(tmp_path / "lab.sqlite3")) as client:
        workbench = create_project(client)
        items = f"{workbench}/ingredients"
        assert client.post(items, json={**PANTHENOL, "concentration_percent": 1}).status_code == 201
        assert client.post(items, json=PANTHENOL).status_code == 409

        for value in (-1, 100.1, "2"):
            body = {"condition_version": 1, "concentration_percent": value}
            assert client.put(f"{items}/sample-panthenol", json=body).status_code == 422
        # 농도 칸을 빠뜨리면 저장된 값을 지우지 않고 거절한다.
        omitted = {"condition_version": 1}
        assert client.put(f"{items}/sample-panthenol", json=omitted).status_code == 422
        assert client.get(workbench).json()["ingredients"][0]["concentration_percent"] == 1

        # 0%는 저장되며 '아직 안 정함'(null)과 구분한다. 담은 시각은 농도를 바꿔도 그대로다.
        added_at = client.get(workbench).json()["ingredients"][0]["added_at"]
        zero = {"condition_version": 1, "concentration_percent": 0}
        saved = client.put(f"{items}/sample-panthenol", json=zero).json()["ingredients"][0]
        assert (saved["concentration_percent"], saved["added_at"]) == (0, added_at)

        body = {"condition_version": 1, "concentration_percent": 1}
        assert client.put(f"{items}/none", json=body).status_code == 404
        assert client.delete(f"{items}/none?condition_version=1").status_code == 404
        unknown = f"/projects/{uuid4()}/lab/workbench/ingredients"
        assert client.post(unknown, json=PANTHENOL).status_code == 404


def test_ingredient_id_with_slash_can_be_changed(tmp_path: Path) -> None:
    with TestClient(create_app(tmp_path / "lab.sqlite3")) as client:
        items = f"{create_project(client)}/ingredients"
        body = {"condition_version": 1, "ingredient_id": "INCI:A/B", "name": "공중합체"}
        assert client.post(items, json=body).status_code == 201
        response = client.delete(f"{items}/INCI:A/B?condition_version=1")
        assert response.status_code == 200
        assert response.json()["ingredients"] == []


def test_projects_stay_apart_and_stale_conditions_are_rejected(tmp_path: Path) -> None:
    with TestClient(create_app(tmp_path / "lab.sqlite3")) as client:
        workbench = create_project(client)
        other = create_project(client)
        items = f"{workbench}/ingredients"
        assert client.post(items, json=PANTHENOL).status_code == 201
        assert client.get(other).json()["ingredients"] == []
        assert client.post(f"{other}/ingredients", json=PANTHENOL).status_code == 201

        project = workbench.removesuffix("/lab/workbench")
        conditions = {"market_country": "US", "product_type": "세럼"}
        response = client.put(
            f"{project}/conditions", json={"condition_version": 1, "conditions": conditions}
        )
        assert response.status_code == 200

        # 조건이 바뀌어도 담은 성분은 남고, 이전 버전으로 보낸 변경은 거절한다.
        current = client.get(workbench).json()
        assert current["condition_version"] == 2
        assert [item["ingredient_id"] for item in current["ingredients"]] == ["sample-panthenol"]
        assert client.delete(f"{items}/sample-panthenol?condition_version=1").status_code == 409
        body = {"condition_version": 1, "concentration_percent": 3}
        assert client.put(f"{items}/sample-panthenol", json=body).status_code == 409
        assert client.post(items, json=PANTHENOL).status_code == 409
        assert client.get(workbench).json() == current
