"""실험 노트 · 폴더 · A/B 비교 API. DB를 켰을 때만 실행한다 (web/README.md의 테스트)."""

import uuid
from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
from unittest import skipIf, skipUnless

from django.conf import settings
from django.contrib.auth import get_user_model
from django.db import connection
from django.test import Client, SimpleTestCase, TestCase, TransactionTestCase
from django.utils import timezone
from workspace.models import LabNote, NoteFolder, Project

from tests.test_workspace_api import ingredient_ids

User = get_user_model()
PASSWORD = "peach-lab-2026!"
CONDITIONS = {
    "market_country": "US",
    "product_type": "세럼",
    "quantity": 500,
    "budget": 1000,
    "volume_ml": None,
    "launch_date": "2027-03-01",
}


def notes_url(project_id):
    return f"/api/projects/{project_id}/notes/"


@skipUnless(settings.DATABASE_ENABLED, "DB를 켰을 때의 테스트")
class NoteListTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user("a@example.com", PASSWORD, name="가")
        self.other = User.objects.create_user("b@example.com", PASSWORD, name="나")
        self.client.force_login(self.user)
        self.project_id = self.create_project(self.client)

    def create_project(self, client):
        body = {"product_name": "Daily Serum", "conditions": CONDITIONS}
        response = client.post("/api/projects/", body, content_type="application/json")
        self.assertEqual(response.status_code, 201)
        return response.json()["project_id"]

    def add_note(self, experiment_id, experiment_no, version, project_id=None, minutes=0):
        """저장 순서를 분명히 하려고 저장 시각을 minutes분 뒤로 맞춘다."""
        note = LabNote.objects.create(
            project=Project.objects.get(pk=project_id or self.project_id),
            title=f"실험 {experiment_no}",
            experiment_id=experiment_id,
            experiment_no=experiment_no,
            experiment_version=version,
            condition_version=1,
            snapshot={"condition_version": 1, "bench": []},
        )
        saved_at = timezone.now() + timedelta(minutes=minutes)
        LabNote.objects.filter(pk=note.pk).update(created_at=saved_at)
        return note

    def listed(self):
        notes = self.client.get(notes_url(self.project_id)).json()
        return [(n["experiment_no"], n["experiment_version"]) for n in notes]

    def test_owner_sees_an_empty_list(self):
        response = self.client.get(notes_url(self.project_id))
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json(), [])

    def test_guest_is_401(self):
        self.assertEqual(Client().get(notes_url(self.project_id)).status_code, 401)

    def test_other_members_project_is_404(self):
        other = Client()
        other.force_login(self.other)
        self.assertEqual(other.get(notes_url(self.project_id)).status_code, 404)
        self.assertEqual(self.client.get(notes_url(uuid.uuid4())).status_code, 404)

    def test_lists_the_latest_version_of_each_experiment_newest_first(self):
        first = uuid.uuid4()
        self.add_note(first, 1, 1, minutes=1)
        self.add_note(first, 1, 2, minutes=2)
        second = self.add_note(uuid.uuid4(), 2, 1, minutes=3)

        self.assertEqual(self.listed(), [(2, 1), (1, 2)])
        notes = self.client.get(notes_url(self.project_id)).json()
        self.assertEqual(notes[0]["note_id"], str(second.note_id))
        self.assertEqual(notes[0]["snapshot"], {"condition_version": 1, "bench": []})
        self.assertEqual(notes[0]["folder_id"], None)
        self.assertEqual(notes[0]["source_ids"], [])

    def test_editing_an_older_experiment_moves_it_to_the_top(self):
        first = uuid.uuid4()
        self.add_note(first, 1, 1, minutes=1)
        self.add_note(uuid.uuid4(), 2, 1, minutes=2)
        self.add_note(first, 1, 2, minutes=3)

        self.assertEqual(self.listed(), [(1, 2), (2, 1)])

    def test_another_projects_higher_version_does_not_hide_mine(self):
        other = Client()
        other.force_login(self.other)
        experiment = uuid.uuid4()
        self.add_note(experiment, 1, 1)
        self.add_note(experiment, 1, 5, project_id=self.create_project(other))

        self.assertEqual(self.listed(), [(1, 1)])

    def test_unbuilt_project_paths_still_answer_503(self):
        response = self.client.get(f"/api/projects/{self.project_id}/ai-runs/")
        self.assertEqual(response.status_code, 503)


@skipIf(settings.DATABASE_ENABLED, "DB 없이 실행할 때의 테스트")
class NoteListWithoutDatabaseTests(SimpleTestCase):
    def test_guest_is_401(self):
        self.assertEqual(self.client.get(notes_url(uuid.uuid4())).status_code, 401)


EMPTY_MEMO = {"strength": "", "limit": "", "todo": ""}
EMPTY_BENCH = {"bench": ["실험대에 성분을 먼저 담아 주세요."]}
SAVE_FAILED = {"detail": "문제가 생겨 저장하지 못했어요. 잠시 뒤 다시 시도해 주세요."}


class SaveMixin:
    """회원 한 명, 프로젝트 하나, 성분 두 개(하나는 농도 없음)를 담은 실험대."""

    def setUp(self):
        self.user = User.objects.create_user("a@example.com", PASSWORD, name="가")
        self.other = User.objects.create_user("b@example.com", PASSWORD, name="나")
        self.client.force_login(self.user)
        self.project_id = self.make_project(self.client)
        self.ingredients = ingredient_ids(2)
        bench = [
            {"ingredient_id": self.ingredients[0], "concentration_percent": "2.5"},
            {"ingredient_id": self.ingredients[1]},
        ]
        self.send("put", f"/api/projects/{self.project_id}/bench/", {"bench": bench})

    def send(self, method, url, body, client=None):
        client = client or self.client
        return getattr(client, method)(url, body, content_type="application/json")

    def make_project(self, client):
        body = {"product_name": "Daily Serum", "conditions": CONDITIONS}
        response = self.send("post", "/api/projects/", body, client)
        self.assertEqual(response.status_code, 201)
        return response.json()["project_id"]

    def save(self, body, client=None, project_id=None):
        return self.send("post", notes_url(project_id or self.project_id), body, client)


@skipUnless(settings.DATABASE_ENABLED, "DB를 켰을 때의 테스트")
class NoteCreateTests(SaveMixin, TestCase):
    def test_new_note_gets_a_server_snapshot_of_the_bench_and_conditions(self):
        response = self.save(
            {"title": "세럼 1차", "content": {"strength": "발림성"}, "source_ids": ["PMC1"]}
        )

        self.assertEqual(response.status_code, 201)
        note = response.json()
        expected_snapshot = {
            "condition_version": 1,
            "conditions": {
                "market_country": "US",
                "product_type": "세럼",
                "quantity": 500,
                "budget": 1000,
                "volume_ml": None,
                "launch_date": "2027-03-01",
            },
            "bench": [
                {"ingredient_id": self.ingredients[0], "concentration_percent": 2.5},
                {"ingredient_id": self.ingredients[1], "concentration_percent": None},
            ],
            "bench_ph": None,
        }
        self.assertEqual(note["snapshot"], expected_snapshot)
        self.assertEqual(note["content"], {"strength": "발림성", "limit": "", "todo": ""})
        self.assertEqual(
            [note[k] for k in ["experiment_no", "experiment_version", "condition_version"]],
            [1, 1, 1],
        )
        self.assertEqual(note["note_kind"], "note")
        self.assertEqual(
            [note["folder_id"], note["source_ids"], note["used_fact_ids"], note["run_id"]],
            [None, ["PMC1"], [], None],
        )
        # 다시 읽어도 같다: 출시일은 문자열로 저장된다
        self.assertEqual(LabNote.objects.get().snapshot, expected_snapshot)
        self.assertEqual(self.client.get(notes_url(self.project_id)).json(), [note])

    def test_experiment_numbers_are_issued_by_the_server_in_order(self):
        first = self.save({"title": "A", "content": {}}).json()
        second = self.save({"title": "B", "content": {}}).json()

        self.assertEqual([first["experiment_no"], second["experiment_no"]], [1, 2])
        self.assertNotEqual(first["experiment_id"], second["experiment_id"])

    def test_snapshot_uses_the_latest_conditions_and_bench(self):
        conditions = {**CONDITIONS, "market_country": "JP", "product_type": "크림"}
        body = {"condition_version": 1, "conditions": conditions}
        self.send("put", f"/api/projects/{self.project_id}/conditions/", body)
        self.send("put", f"/api/projects/{self.project_id}/bench/", {"bench_ph": "5.5"})

        note = self.save({"title": "A", "content": {}}).json()

        self.assertEqual(note["condition_version"], 2)
        self.assertEqual(note["snapshot"]["condition_version"], 2)
        self.assertEqual(note["snapshot"]["conditions"]["market_country"], "JP")
        self.assertEqual(note["snapshot"]["conditions"]["product_type"], "크림")
        self.assertEqual(note["snapshot"]["bench_ph"], 5.5)

    def test_empty_bench_is_400(self):
        self.send("put", f"/api/projects/{self.project_id}/bench/", {"bench": []})

        response = self.save({"title": "A", "content": {}})

        self.assertEqual(response.status_code, 400)
        self.assertEqual(response.json(), EMPTY_BENCH)
        self.assertFalse(LabNote.objects.exists())

    def test_content_takes_only_three_memo_strings_up_to_500(self):
        self.assertEqual(self.save({"title": "A", "content": {}}).json()["content"], EMPTY_MEMO)
        ok = {"strength": "가" * 500, "limit": "", "todo": "x"}
        self.assertEqual(self.save({"title": "A", "content": ok}).status_code, 201)
        for content in [
            {"strength": "가" * 501},
            {"other": "x"},
            {"strength": 3},
            {"todo": True},
            {"limit": None},
            ["strength"],
            "메모",
            None,
        ]:
            response = self.save({"title": "A", "content": content})
            self.assertEqual(response.status_code, 400, content)
            self.assertIn("content", response.json())
        self.assertEqual(self.save({"title": "A"}).status_code, 400)
        self.assertEqual(LabNote.objects.count(), 2)

    def test_title_is_a_string_up_to_60(self):
        self.assertEqual(self.save({"title": "가" * 60, "content": {}}).status_code, 201)
        for title in ["가" * 61, "", 3, None]:
            response = self.save({"title": title, "content": {}})
            self.assertEqual(response.status_code, 400, title)
            self.assertIn("title", response.json())
        self.assertEqual(self.save({"content": {}}).status_code, 400)

    def test_source_lists_take_only_strings(self):
        for field in ["source_ids", "used_fact_ids"]:
            for value in [None, [1], [True], "F1", [None]]:
                response = self.save({"title": "A", "content": {}, field: value})
                self.assertEqual(response.status_code, 400, (field, value))
                self.assertIn(field, response.json())
        self.assertFalse(LabNote.objects.exists())

    def test_server_managed_fields_in_the_request_are_ignored(self):
        body = {
            "title": "A",
            "content": {},
            "note_id": str(uuid.uuid4()),
            "note_kind": "c_applied",
            "experiment_no": 99,
            "condition_version": 9,
            "snapshot": {"bench": ["가짜"]},
            "run_id": str(uuid.uuid4()),
            "created_at": "2020-01-01T00:00:00Z",
        }

        note = self.save(body).json()
        saved = LabNote.objects.get()

        self.assertEqual(str(saved.note_id), note["note_id"])
        self.assertNotEqual(note["note_id"], body["note_id"])
        self.assertEqual(
            [saved.note_kind, saved.experiment_no, saved.condition_version, saved.run_id],
            ["note", 1, 1, None],
        )
        self.assertEqual(saved.snapshot["bench"][0]["ingredient_id"], self.ingredients[0])
        self.assertGreater(saved.created_at.year, 2020)

    def test_folder_must_belong_to_the_project(self):
        mine = NoteFolder.objects.create(project_id=self.project_id, name="보습")
        other_project = self.make_project(self.other_client())
        theirs = NoteFolder.objects.create(project_id=other_project, name="남의 폴더")

        self.assertEqual(
            self.save({"title": "A", "content": {}, "folder_id": mine.pk}).json()["folder_id"],
            mine.pk,
        )
        for folder_id in [theirs.pk, 999999]:
            response = self.save({"title": "A", "content": {}, "folder_id": folder_id})
            self.assertEqual(response.status_code, 400)
            self.assertIn("folder_id", response.json())
        self.assertEqual(LabNote.objects.count(), 1)

    def test_missing_current_condition_is_500_logged_and_not_saved(self):
        Project.objects.filter(pk=self.project_id).update(current_version=5)

        with self.assertLogs("experiments.services", "ERROR") as logs:
            response = self.save({"title": "A", "content": {}})

        self.assertEqual(response.status_code, 500)
        self.assertEqual(response.json(), SAVE_FAILED)
        self.assertIn(str(self.project_id), "".join(logs.output))
        self.assertFalse(LabNote.objects.exists())

    def test_country_that_disagrees_with_the_condition_row_is_500(self):
        Project.objects.filter(pk=self.project_id).update(target_country="JP")

        with self.assertLogs("experiments.services", "ERROR"):
            response = self.save({"title": "A", "content": {}})

        self.assertEqual(response.status_code, 500)
        self.assertEqual(response.json(), SAVE_FAILED)

    def test_guest_is_401_and_other_members_project_is_404(self):
        body = {"title": "A", "content": {}}
        self.assertEqual(self.save(body, client=Client()).status_code, 401)
        self.assertEqual(self.save(body, client=self.other_client()).status_code, 404)
        self.assertFalse(LabNote.objects.exists())

    def other_client(self):
        client = Client()
        client.force_login(self.other)
        return client


@skipUnless(
    settings.DATABASE_ENABLED and connection.vendor == "postgresql",
    "동시 실행은 PostgreSQL에서만 확인한다(SQLite는 select_for_update가 효과 없음)",
)
class NoteSaveConcurrencyTests(SaveMixin, TransactionTestCase):
    def run_together(self, body, times=4):
        def call(_):
            client = Client()
            client.force_login(self.user)
            try:
                return self.save(body, client=client).status_code
            finally:
                connection.close()

        with ThreadPoolExecutor(times) as pool:
            return sorted(pool.map(call, range(times)))

    def test_new_notes_at_once_get_distinct_experiment_numbers(self):
        codes = self.run_together({"title": "A", "content": {}})

        self.assertEqual(codes, [201, 201, 201, 201])
        numbers = sorted(LabNote.objects.values_list("experiment_no", flat=True))
        self.assertEqual(numbers, [1, 2, 3, 4])
