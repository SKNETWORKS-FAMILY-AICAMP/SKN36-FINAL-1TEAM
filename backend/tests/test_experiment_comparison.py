from pathlib import Path
from uuid import UUID, uuid4

import pytest
from fastapi.testclient import TestClient
from pydantic import ValidationError

from backend.app.domains.experiments.records import (
    ExperimentSnapshot,
    SampleExperimentRecords,
    SensoryEvaluation,
)
from backend.app.main import create_app


def create_project(client: TestClient) -> str:
    response = client.post(
        "/projects",
        json={
            "product_name": "A/B 시연 세럼",
            "conditions": {"market_country": "KR", "product_type": "세럼"},
        },
    )
    assert response.status_code == 201
    return f"/projects/{response.json()['project_id']}"


def select_pair(records: list[dict], *, request_id: str = "compare") -> dict:
    left, right = records
    return {
        "request_id": request_id,
        "condition_version": left["condition_version"],
        "message": "이 두 실험 비교해줘",
        "experiment_selection": {
            "a": {"experiment_id": left["experiment_id"], "version": left["version"]},
            "b": {"experiment_id": right["experiment_id"], "version": right["version"]},
        },
    }


class RecordingExperimentRecords:
    def __init__(self, snapshots: list[ExperimentSnapshot]) -> None:
        self.snapshots = snapshots
        self.calls: list[tuple[UUID, int]] = []

    def list_snapshots(self, project_id: UUID, condition_version: int) -> list[ExperimentSnapshot]:
        self.calls.append((project_id, condition_version))
        return self.snapshots


def test_load_compare_and_follow_up_after_restart(tmp_path: Path) -> None:
    database = tmp_path / "lab.sqlite3"
    with TestClient(create_app(database)) as client:
        project = create_project(client)
        turns = f"{project}/lab/turns"
        response = client.get(f"{project}/lab/experiments")
        assert response.status_code == 200
        records = response.json()
        assert [item["experiment_id"] for item in records] == ["sample-ab-a", "sample-ab-b"]
        selected = select_pair(records)
        response = client.post(turns, json=selected)
        assert response.status_code == 201
        first = response.json()
        comparison = first["comparison"]
        assert comparison["a"] == records[0] and comparison["b"] == records[1]
        assert [
            comparison["a_rate_pct"],
            comparison["b_rate_pct"],
            comparison["difference_pp"],
        ] == [
            75.0,
            91.7,
            16.7,
        ]
        assert comparison["only_a"] == ["글리세린"]
        assert comparison["only_b"] == ["베타인"]
        assert first["result"]["data_mode"] == "sample"
        assert client.get(f"{project}/lab/experiments").json() == records

    provider = RecordingExperimentRecords([])
    with TestClient(create_app(database, experiment_records=provider)) as client:
        retry = client.post(turns, json=selected)
        assert retry.status_code == 200
        assert retry.json() == first
        swapped = {
            **selected,
            "experiment_selection": {
                "a": selected["experiment_selection"]["b"],
                "b": selected["experiment_selection"]["a"],
            },
        }
        assert client.post(turns, json=swapped).status_code == 409
        response = client.post(
            turns,
            json={
                "request_id": "why",
                "condition_version": 1,
                "message": "그 차이는 왜 나?",
            },
        )
        assert response.status_code == 201
        follow_up = response.json()
        assert follow_up["parent_execution_id"] == first["execution_id"]
        assert follow_up["comparison"] == comparison
        assert "+16.7%p" in follow_up["result"]["answer"]
        assert "평가 인원으로 나눠" in follow_up["result"]["answer"]
        assert follow_up["result"]["answer"] != first["result"]["answer"]
        assert len(client.get(turns).json()["turns"]) == 2
        assert provider.calls == []


def test_selection_and_follow_up_are_scoped_to_current_conditions(tmp_path: Path) -> None:
    with TestClient(create_app(tmp_path / "lab.sqlite3")) as client:
        project = create_project(client)
        other_project = create_project(client)
        turns = f"{project}/lab/turns"
        records = client.get(f"{project}/lab/experiments").json()
        selected = select_pair(records)
        assert client.post(turns, json=selected).status_code == 201

        invalid = select_pair(records, request_id="invalid")
        invalid["experiment_selection"]["b"]["version"] = 99
        assert client.post(turns, json=invalid).status_code == 404
        invalid["experiment_selection"]["b"] = invalid["experiment_selection"]["a"]
        assert client.post(turns, json=invalid).status_code == 422

        follow_up = {"request_id": "followup", "condition_version": 1, "message": "응답률 차이는?"}
        response = client.post(f"{other_project}/lab/turns", json=follow_up)
        assert response.status_code == 201
        assert response.json()["comparison"] is None
        update = client.put(
            f"{project}/conditions",
            json={
                "condition_version": 1,
                "conditions": {"market_country": "US", "product_type": "세럼"},
            },
        )
        assert update.status_code == 200
        assert client.post(turns, json=follow_up).status_code == 409
        response = client.post(turns, json={**follow_up, "condition_version": 2})
        assert response.status_code == 201
        assert response.json()["comparison"] is None
        history = client.get(turns).json()["turns"]
        assert [turn["needs_review"] for turn in history] == [True, False]


def test_replaceable_provider_filters_scope_and_handles_missing_evaluation(tmp_path: Path) -> None:
    provider = RecordingExperimentRecords([])
    with TestClient(create_app(tmp_path / "lab.sqlite3", experiment_records=provider)) as client:
        project = create_project(client)
        project_id = UUID(project.rsplit("/", 1)[1])
        a, b = SampleExperimentRecords().list_snapshots(project_id, 1)
        provider.snapshots = [
            a.model_copy(
                update={"experiment_id": "saved-a", "version": 3, "data_mode": "recorded"}
            ),
            b.model_copy(
                update={"experiment_id": "saved-b", "evaluation": None, "data_mode": "recorded"}
            ),
            b.model_copy(update={"project_id": uuid4()}),
            b.model_copy(update={"condition_version": 2}),
        ]
        response = client.get(f"{project}/lab/experiments")
        assert response.status_code == 200
        assert len(response.json()) == 2
        response = client.post(f"{project}/lab/turns", json=select_pair(response.json()))
        assert response.status_code == 201
        turn = response.json()
        assert turn["comparison"]["a"]["version"] == 3
        assert turn["comparison"]["status"] == "needs_evaluation"
        assert turn["comparison"]["difference_pp"] is None
        assert turn["result"]["data_mode"] == "recorded"
        assert "평가 인원과 긍정 응답 수" in turn["result"]["answer"]
        assert provider.calls == [(project_id, 1), (project_id, 1)]


def request_c_draft(client: TestClient, project: str, request_id: str = "draft-c") -> dict:
    response = client.post(
        f"{project}/lab/turns",
        json={
            "request_id": request_id,
            "condition_version": 1,
            "message": "비교 결과로 실험 C 초안을 제안해줘",
        },
    )
    assert response.status_code == 201
    return response.json()


def test_experiment_c_is_applied_only_after_confirmation_and_preserves_ab(tmp_path: Path) -> None:
    database = tmp_path / "lab.sqlite3"
    with TestClient(create_app(database)) as client:
        project = create_project(client)
        experiments = f"{project}/lab/experiments"
        records = client.get(experiments).json()
        compare = client.post(f"{project}/lab/turns", json=select_pair(records)).json()
        workbench = f"{project}/lab/workbench"
        apply_path = f"{project}/lab/experiments-c/apply"
        assert (
            client.post(
                apply_path,
                json={
                    "condition_version": 1,
                    "proposal_execution_id": compare["execution_id"],
                },
            ).status_code
            == 404
        )

        proposal = request_c_draft(client, project)
        assert proposal["parent_execution_id"] == compare["execution_id"]
        assert proposal["comparison"] == compare["comparison"]
        assert proposal["experiment_c_draft"]["base"] == {
            "experiment_id": "sample-ab-b",
            "version": 1,
        }
        assert proposal["experiment_c_draft"]["ingredients"] == ["판테놀", "베타인"]
        assert "16.7%p" in proposal["result"]["answer"]
        assert client.get(workbench).json()["active_experiment_c"] is None

    with TestClient(create_app(database)) as client:
        confirmation = {"condition_version": 1, "proposal_execution_id": proposal["execution_id"]}
        response = client.post(apply_path, json=confirmation)
        assert response.status_code == 201
        applied = response.json()
        assert applied["draft"] == proposal["experiment_c_draft"]
        assert applied["comparison"] == compare["comparison"]
        assert applied["experiment_c_id"] not in {item["experiment_id"] for item in records}
        saved_path = f"{project}/lab/experiments-c/{applied['experiment_c_id']}"
        assert client.get(saved_path).json() == applied
        assert client.get(workbench).json()["active_experiment_c"] == applied
        replay = client.post(apply_path, json=confirmation)
        assert replay.status_code == 200
        assert replay.json() == applied
        assert client.get(experiments).json() == records

    with TestClient(create_app(database)) as client:
        assert client.get(workbench).json()["active_experiment_c"] == applied


def test_experiment_c_confirmation_rejects_other_project_and_stale_condition(
    tmp_path: Path,
) -> None:
    with TestClient(create_app(tmp_path / "lab.sqlite3")) as client:
        project = create_project(client)
        other_project = create_project(client)
        earlier = request_c_draft(client, project, "no-comparison")
        assert earlier["experiment_c_draft"] is None
        records = client.get(f"{project}/lab/experiments").json()
        assert client.post(f"{project}/lab/turns", json=select_pair(records)).status_code == 201
        proposal = request_c_draft(client, project)
        confirmation = {"condition_version": 1, "proposal_execution_id": proposal["execution_id"]}
        other_response = client.post(f"{other_project}/lab/experiments-c/apply", json=confirmation)
        assert other_response.status_code == 404

        update = client.put(
            f"{project}/conditions",
            json={
                "condition_version": 1,
                "conditions": {"market_country": "US", "product_type": "세럼"},
            },
        )
        assert update.status_code == 200
        apply_path = f"{project}/lab/experiments-c/apply"
        assert client.post(apply_path, json=confirmation).status_code == 409
        assert (
            client.post(apply_path, json={**confirmation, "condition_version": 2}).status_code
            == 409
        )
        assert client.get(f"{project}/lab/workbench").json()["active_experiment_c"] is None


@pytest.mark.parametrize(
    "invalid_evaluation",
    [
        {"participants": 0, "positive_responses": 0},
        {"participants": 12, "positive_responses": None},
        {"participants": "", "positive_responses": 0},
        {"participants": 12},
        {"participants": 12, "positive_responses": 13},
    ],
)
def test_ab_rejects_invalid_sensory_counts(invalid_evaluation: dict) -> None:
    with pytest.raises(ValidationError):
        SensoryEvaluation.model_validate(invalid_evaluation)
