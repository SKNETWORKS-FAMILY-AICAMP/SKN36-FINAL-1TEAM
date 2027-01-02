"""실험 노트 · 폴더 · A/B 비교 API. DB를 켰을 때만 실행한다 (web/README.md의 테스트)."""

import uuid
from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
from unittest import mock, skipIf, skipUnless

from django.conf import settings
from django.contrib.auth import get_user_model
from django.db import IntegrityError, connection, transaction
from django.test import Client, SimpleTestCase, TestCase, TransactionTestCase
from django.utils import timezone
from workspace.models import LabAbTest, LabNote, NoteFolder, Project, ProjectVersion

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


def folders_url(project_id):
    return f"/api/projects/{project_id}/note-folders/"


def experiment_url(project_id, experiment_id):
    return f"/api/projects/{project_id}/experiments/{experiment_id}/"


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
        response = self.client.get(f"/api/projects/{self.project_id}/documents/")
        self.assertEqual(response.status_code, 503)


@skipIf(settings.DATABASE_ENABLED, "DB 없이 실행할 때의 테스트")
class NoteListWithoutDatabaseTests(SimpleTestCase):
    def test_guest_is_401(self):
        self.assertEqual(self.client.get(notes_url(uuid.uuid4())).status_code, 401)


EMPTY_MEMO = {"strength": "", "limit": "", "todo": ""}
EMPTY_BENCH = {"bench": ["실험대에 성분을 먼저 담아 주세요."]}
SAVE_FAILED = {"detail": "문제가 생겨 저장하지 못했어요. 잠시 뒤 다시 시도해 주세요."}
STALE = {
    "detail": "다른 곳에서 먼저 고친 노트예요. 최신 내용을 다시 불러와 주세요.",
    "code": "note_changed",
}
CONDITION_CHANGED = {
    "detail": "개발 조건이 바뀌었어요. 최신 조건을 확인한 뒤 다시 저장해 주세요.",
    "code": "condition_changed",
}


def screen_message(data):
    """frontend/src/shared/api/client.js의 errorMessage와 같은 규칙: 처음 나오는 글자 값."""
    if isinstance(data, str):
        return data
    if isinstance(data, dict):
        data = list(data.values())
    if isinstance(data, list):
        for value in data:
            message = screen_message(value)
            if message:
                return message
    return ""


class ConflictBodyMixin:
    def assert_conflict(self, response, expected):
        """409 본문은 detail이 먼저, code가 다음. 화면은 code 없이도 detail 문구를 보여 준다."""
        self.assertEqual(response.status_code, 409)
        self.assertEqual(response.json(), expected)
        self.assertEqual(list(response.json()), ["detail", "code"])
        self.assertTrue(response.content.startswith(b'{"detail":'), response.content)
        self.assertEqual(screen_message(response.json()), expected["detail"])


CONDITION_MISSING = {"condition_version": ["보고 있던 개발 조건의 버전을 함께 보내 주세요."]}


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
        """새 노트(experiment_id 칸 없음)는 화면이 보던 조건 버전 1을 함께 보낸다고 본다."""
        if "experiment_id" not in body:
            body = {"condition_version": 1, **body}
        return self.post(body, client, project_id)

    def post(self, body, client=None, project_id=None):
        return self.send("post", notes_url(project_id or self.project_id), body, client)

    def change_conditions(self, version=1, country="JP", client=None, project_id=None):
        body = {
            "condition_version": version,
            "conditions": {**CONDITIONS, "market_country": country},
        }
        url = f"/api/projects/{project_id or self.project_id}/conditions/"
        return self.send("put", url, body, client)


@skipUnless(settings.DATABASE_ENABLED, "DB를 켰을 때의 테스트")
class NoteCreateTests(ConflictBodyMixin, SaveMixin, TestCase):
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

        note = self.save({"title": "A", "content": {}, "condition_version": 2}).json()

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

    def test_memo_errors_use_the_screen_names(self):
        for key, name in [("strength", "장점은"), ("limit", "한계는"), ("todo", "검토 사항은")]:
            response = self.save({"title": "A", "content": {key: "가" * 501}})
            self.assertEqual(response.json(), {"content": [f"{name} 500자까지 쓸 수 있어요."]})
            response = self.save({"title": "A", "content": {key: 3}})
            self.assertEqual(response.json(), {"content": [f"{name} 글자여야 해요."]})

    def test_title_is_a_string_up_to_60(self):
        self.assertEqual(self.save({"title": "가" * 60, "content": {}}).status_code, 201)
        for title in ["가" * 61, "", 3, None]:
            response = self.save({"title": title, "content": {}})
            self.assertEqual(response.status_code, 400, title)
            self.assertIn("title", response.json())
        self.assertEqual(self.save({"content": {}}).status_code, 400)
        response = self.save({"title": "가" * 61, "content": {}})
        self.assertEqual(response.json(), {"title": ["실험 이름은 60자까지 쓸 수 있어요."]})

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
            response = self.save({"title": "A", "content": {}, "condition_version": 5})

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

    def test_condition_version_seen_on_screen_must_be_current(self):
        self.assertEqual(self.change_conditions().status_code, 200)  # 조건 1 → 2

        response = self.save({"title": "조건 1을 보며 씀", "content": {}, "condition_version": 1})
        self.assert_conflict(response, CONDITION_CHANGED)
        self.assertFalse(LabNote.objects.exists())

        note = self.save({"title": "A", "content": {}, "condition_version": 2}).json()
        self.assertEqual(note["condition_version"], 2)
        self.assertEqual(note["snapshot"]["conditions"]["market_country"], "JP")

    def test_condition_version_is_required_and_a_positive_integer(self):
        response = self.post({"title": "A", "content": {}})
        self.assertEqual(response.status_code, 400)
        self.assertEqual(response.json(), CONDITION_MISSING)

        for value in [None, 0, -1, "1", 1.0, 1.5, True, [1]]:
            response = self.post({"title": "A", "content": {}, "condition_version": value})
            self.assertEqual(response.status_code, 400, value)
            self.assertIn("condition_version", response.json())
        self.assertFalse(LabNote.objects.exists())

    def test_guest_is_401_and_other_members_project_is_404(self):
        body = {"title": "A", "content": {}}
        self.assertEqual(self.save(body, client=Client()).status_code, 401)
        response = self.save(body, client=self.other_client())
        self.assertEqual(response.status_code, 404)
        self.assertEqual(list(response.json()), ["detail"])  # 409 밖에는 code를 붙이지 않는다
        self.assertFalse(LabNote.objects.exists())

    def other_client(self):
        client = Client()
        client.force_login(self.other)
        return client


@skipUnless(settings.DATABASE_ENABLED, "DB를 켰을 때의 테스트")
class NoteEditTests(ConflictBodyMixin, SaveMixin, TestCase):
    def setUp(self):
        super().setUp()
        self.folder = NoteFolder.objects.create(project_id=self.project_id, name="보습")
        self.v1 = self.save(
            {
                "title": "세럼 1차",
                "content": {"strength": "발림성"},
                "folder_id": self.folder.pk,
                "source_ids": ["PMC1"],
                "used_fact_ids": ["F1"],
            }
        ).json()

    def edit(self, version=1, **body):
        body = {"title": "고침", "content": {}, **body}
        return self.save(
            {"experiment_id": self.v1["experiment_id"], "experiment_version": version, **body}
        )

    def test_edit_is_a_new_version_that_keeps_the_frozen_snapshot(self):
        # 조건 · 실험대가 바뀌고 실험대가 비어도 고치기는 예전 snapshot으로 저장된다
        conditions = {**CONDITIONS, "market_country": "JP"}
        body = {"condition_version": 1, "conditions": conditions}
        self.send("put", f"/api/projects/{self.project_id}/conditions/", body)
        self.send("put", f"/api/projects/{self.project_id}/bench/", {"bench": []})

        response = self.edit(content={"limit": "끈적임"})

        self.assertEqual(response.status_code, 201)
        v2 = response.json()
        self.assertNotEqual(v2["note_id"], self.v1["note_id"])
        same = ["experiment_id", "experiment_no", "condition_version", "snapshot", "note_kind"]
        self.assertEqual({k: v2[k] for k in same}, {k: self.v1[k] for k in same})
        self.assertEqual(v2["experiment_version"], 2)
        self.assertEqual(v2["title"], "고침")
        self.assertEqual(v2["content"], {"strength": "", "limit": "끈적임", "todo": ""})
        kept = ["folder_id", "source_ids", "used_fact_ids", "run_id"]
        self.assertEqual({k: v2[k] for k in kept}, {k: self.v1[k] for k in kept})
        self.assertEqual(self.client.get(notes_url(self.project_id)).json(), [v2])

    def test_edit_skips_the_condition_check_and_keeps_its_condition_version(self):
        self.change_conditions()  # 조건 1 → 2
        self.change_conditions(version=2, country="GB")  # 2 → 3

        sent_values = [{}, {"condition_version": 1}, {"condition_version": 3}]
        sent_values += [{"condition_version": v} for v in [None, "abc", True, 1.5]]
        for version, sent in enumerate(sent_values, start=1):
            response = self.edit(version=version, **sent)
            self.assertEqual(response.status_code, 201, sent)
            note = response.json()
            self.assertEqual(note["condition_version"], 1)
            self.assertEqual(note["snapshot"], self.v1["snapshot"])

    def test_edit_does_not_need_the_current_condition_row(self):
        Project.objects.filter(pk=self.project_id).update(current_version=5)

        self.assertEqual(self.edit().status_code, 201)

    def test_sent_lists_replace_and_an_empty_list_clears(self):
        v2 = self.edit(source_ids=[], used_fact_ids=["F2"]).json()
        self.assertEqual([v2["source_ids"], v2["used_fact_ids"]], [[], ["F2"]])

        v3 = self.edit(version=2).json()
        self.assertEqual([v3["source_ids"], v3["used_fact_ids"]], [[], ["F2"]])
        self.assertEqual(self.edit(version=3, source_ids=None).status_code, 400)

    def test_folder_null_means_unfiled_and_only_this_projects_folders(self):
        self.assertIsNone(self.edit(folder_id=None).json()["folder_id"])

        theirs = NoteFolder.objects.create(
            project_id=self.make_project(self.other_client()), name="남의 폴더"
        )
        for folder_id in [theirs.pk, 999999]:
            response = self.edit(version=2, folder_id=folder_id)
            self.assertEqual(response.status_code, 400)
            self.assertIn("folder_id", response.json())
        self.assertEqual(LabNote.objects.count(), 2)

    def test_c_note_stays_c_when_edited(self):
        LabNote.objects.filter(note_id=self.v1["note_id"]).update(note_kind="c_applied")

        self.assertEqual(self.edit(note_kind="note").json()["note_kind"], "c_applied")

    def test_stale_version_is_409_and_saves_nothing(self):
        self.assertEqual(self.edit().status_code, 201)

        response = self.edit(version=1, title="늦은 저장")

        self.assert_conflict(response, STALE)
        self.assertEqual(LabNote.objects.count(), 2)

    def test_experiment_id_and_version_come_together(self):
        body = {"title": "A", "content": {}}
        response = self.save({**body, "experiment_version": 1})
        self.assertEqual(response.status_code, 400)
        self.assertEqual(response.json(), {"experiment_id": ["고칠 실험을 함께 알려 주세요."]})

        response = self.save({**body, "experiment_id": self.v1["experiment_id"]})
        self.assertEqual(response.status_code, 400)
        self.assertEqual(
            response.json(), {"experiment_version": ["고친 노트의 실험 버전을 함께 보내 주세요."]}
        )
        self.assertEqual(self.edit(version=0).status_code, 400)
        self.assertEqual(LabNote.objects.count(), 1)

        # 둘 다 null이면 새 실험으로 본다
        new = self.save(
            {**body, "experiment_id": None, "experiment_version": None, "condition_version": 1}
        ).json()
        self.assertEqual([new["experiment_no"], new["experiment_version"]], [2, 1])

    def test_experiment_of_another_project_is_400(self):
        other = self.other_client()
        other_project = self.make_project(other)
        self.send(
            "put",
            f"/api/projects/{other_project}/bench/",
            {"bench": [{"ingredient_id": self.ingredients[0]}]},
            other,
        )
        theirs = self.save({"title": "A", "content": {}}, client=other, project_id=other_project)

        for experiment_id in [theirs.json()["experiment_id"], str(uuid.uuid4())]:
            response = self.save(
                {
                    "title": "A",
                    "content": {},
                    "experiment_id": experiment_id,
                    "experiment_version": 1,
                }
            )
            self.assertEqual(response.status_code, 400)
            self.assertEqual(response.json(), {"experiment_id": ["이 프로젝트에 없는 실험이에요."]})

    def test_title_and_content_are_still_required(self):
        base = {"experiment_id": self.v1["experiment_id"], "experiment_version": 1}
        self.assertIn("title", self.save({**base, "content": {}}).json())
        self.assertIn("content", self.save({**base, "title": "A"}).json())
        self.assertEqual(LabNote.objects.count(), 1)

    def test_edit_ignores_server_managed_fields(self):
        v2 = self.edit(
            snapshot={"bench": []},
            condition_version=9,
            experiment_no=99,
            run_id=str(uuid.uuid4()),
        ).json()

        self.assertEqual(
            [v2["snapshot"], v2["condition_version"], v2["experiment_no"], v2["run_id"]],
            [self.v1["snapshot"], 1, 1, None],
        )

    def version_clash(self):
        """lab_notes_version_uq를 어겨 진짜 IntegrityError를 얻는다."""
        v1 = LabNote.objects.get(note_id=self.v1["note_id"])
        try:
            with transaction.atomic():
                LabNote.objects.create(
                    project_id=self.project_id,
                    title="겹침",
                    experiment_id=v1.experiment_id,
                    experiment_no=1,
                    experiment_version=1,
                    condition_version=1,
                    snapshot={},
                )
        except IntegrityError as exc:
            return exc
        self.fail("IntegrityError가 나지 않았다")

    def test_only_a_version_clash_in_the_db_becomes_409(self):
        clash = self.version_clash()
        with mock.patch("experiments.services._save_note", side_effect=clash):
            response = self.edit()
        self.assert_conflict(response, STALE)

        other = IntegrityError("다른 제약 위반")
        with mock.patch("experiments.services._save_note", side_effect=other):
            with self.assertRaises(IntegrityError):
                self.edit()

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

    def test_condition_change_and_new_notes_at_once_stay_consistent(self):
        """조건 1 → 2 변경과 조건 1 · 2를 보며 쓴 새 노트가 겹쳐도 버전과 snapshot이 맞는다."""
        calls = [("conditions", 1)] + [("note", 1)] * 3 + [("note", 2)] * 3

        def call(item):
            kind, version = item
            client = Client()
            client.force_login(self.user)
            try:
                if kind == "conditions":
                    return kind, self.change_conditions(client=client).status_code
                body = {"title": "A", "content": {}, "condition_version": version}
                return kind, self.save(body, client=client).status_code
            finally:
                connection.close()

        with ThreadPoolExecutor(len(calls)) as pool:
            results = list(pool.map(call, calls))

        self.assertIn(("conditions", 200), results)
        self.assertTrue({code for kind, code in results if kind == "note"} <= {201, 409})
        countries = {1: "US", 2: "JP"}
        notes = list(LabNote.objects.all())
        self.assertEqual(len(notes), results.count(("note", 201)))
        for note in notes:
            self.assertEqual(note.snapshot["condition_version"], note.condition_version)
            self.assertEqual(
                note.snapshot["conditions"]["market_country"], countries[note.condition_version]
            )
        # 잠금 덕분에 조건 1로 저장된 노트는 조건 2가 생기기 전에 저장된다
        changed_at = ProjectVersion.objects.get(project_id=self.project_id, version=2).created_at
        for note in notes:
            if note.condition_version == 1:
                self.assertLess(note.created_at, changed_at)

    def test_same_version_edits_at_once_succeed_once(self):
        v1 = self.save({"title": "A", "content": {}}).json()
        body = {
            "title": "고침",
            "content": {},
            "experiment_id": v1["experiment_id"],
            "experiment_version": 1,
        }

        self.assertEqual(self.run_together(body), [201, 409, 409, 409])
        self.assertEqual(LabNote.objects.filter(experiment_id=v1["experiment_id"]).count(), 2)


DUPLICATE_FOLDER = {"name": ["다른 폴더 이름을 입력해 주세요."]}


@skipUnless(settings.DATABASE_ENABLED, "DB를 켰을 때의 테스트")
class NoteFolderTests(SaveMixin, TestCase):
    def folders(self, client=None, project_id=None):
        client = client or self.client
        return client.get(folders_url(project_id or self.project_id))

    def make_folder(self, body, client=None, project_id=None):
        return self.send("post", folders_url(project_id or self.project_id), body, client)

    def other_client(self):
        client = Client()
        client.force_login(self.other)
        return client

    def test_empty_list(self):
        response = self.folders()
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json(), [])

    def test_created_folders_are_listed_in_creation_order(self):
        first = self.make_folder({"name": "보습", "color": "#A8D5BA"})
        self.assertEqual(first.status_code, 201)
        second = self.make_folder({"name": "  미백  "}).json()
        folder = first.json()

        self.assertEqual(set(folder), {"folder_id", "name", "color", "created_at"})
        self.assertEqual([folder["name"], folder["color"]], ["보습", "#A8D5BA"])
        self.assertEqual([second["name"], second["color"]], ["미백", ""])
        listed = self.folders().json()
        self.assertEqual(listed, [folder, second])
        # 만든 시각이 같아도 만든 순서를 지킨다
        NoteFolder.objects.update(created_at=timezone.now())
        self.assertEqual([f["name"] for f in self.folders().json()], ["보습", "미백"])

    def test_name_is_1_to_30_characters_after_trimming(self):
        self.assertEqual(self.make_folder({"name": "가" * 30}).status_code, 201)
        self.assertEqual(self.make_folder({"name": f" {'나' * 30} "}).status_code, 201)
        for name in ["", "   ", "가" * 31, 3, None, True]:
            response = self.make_folder({"name": name})
            self.assertEqual(response.status_code, 400, name)
            self.assertIn("name", response.json())
        self.assertEqual(self.make_folder({}).status_code, 400)
        self.assertEqual(NoteFolder.objects.count(), 2)

    def test_same_name_in_the_project_is_400(self):
        self.make_folder({"name": "보습"})

        for name in ["보습", " 보습 "]:
            response = self.make_folder({"name": name})
            self.assertEqual(response.status_code, 400)
            self.assertEqual(response.json(), DUPLICATE_FOLDER)
        # 대소문자가 다르면 다른 이름이다
        self.make_folder({"name": "Folder"})
        self.assertEqual(self.make_folder({"name": "folder"}).status_code, 201)
        self.assertEqual(NoteFolder.objects.count(), 3)

    def test_same_name_is_allowed_in_another_project(self):
        self.make_folder({"name": "보습"})
        other = self.other_client()
        other_project = self.make_project(other)

        response = self.make_folder({"name": "보습"}, client=other, project_id=other_project)

        self.assertEqual(response.status_code, 201)
        self.assertEqual([f["name"] for f in self.folders().json()], ["보습"])

    def test_color_is_an_optional_string_up_to_20(self):
        self.assertEqual(self.make_folder({"name": "A", "color": "x" * 20}).status_code, 201)
        for color in ["x" * 21, None, 3]:
            response = self.make_folder({"name": f"B{color}", "color": color})
            self.assertEqual(response.status_code, 400, color)
            self.assertIn("color", response.json())

    def test_guest_is_401_and_other_members_project_is_404(self):
        self.assertEqual(self.folders(client=Client()).status_code, 401)
        self.assertEqual(self.make_folder({"name": "A"}, client=Client()).status_code, 401)
        other = self.other_client()
        self.assertEqual(self.folders(client=other).status_code, 404)
        self.assertEqual(self.make_folder({"name": "A"}, client=other).status_code, 404)
        self.assertFalse(NoteFolder.objects.exists())


@skipUnless(
    settings.DATABASE_ENABLED and connection.vendor == "postgresql",
    "동시 실행은 PostgreSQL에서만 확인한다(SQLite는 select_for_update가 효과 없음)",
)
class NoteFolderConcurrencyTests(SaveMixin, TransactionTestCase):
    def test_same_name_at_once_creates_one_folder(self):
        def call(_):
            client = Client()
            client.force_login(self.user)
            try:
                return self.send("post", folders_url(self.project_id), {"name": "보습"}, client)
            finally:
                connection.close()

        with ThreadPoolExecutor(4) as pool:
            codes = sorted(r.status_code for r in pool.map(call, range(4)))

        self.assertEqual(codes, [201, 400, 400, 400])
        self.assertEqual(NoteFolder.objects.filter(name="보습").count(), 1)


USED_IN_AB = {
    "detail": "A/B 비교에 쓰인 실험은 지울 수 없어요. 비교 기록을 먼저 지워 주세요.",
    "code": "used_in_ab_test",
}
FINALIZED = {"detail": "확정한 실험은 지울 수 없어요.", "code": "final_note"}


class DeleteMixin(SaveMixin):
    """실험 1(버전 1 · 2)과 실험 2(버전 1)."""

    def setUp(self):
        super().setUp()
        self.first = self.save({"title": "A", "content": {}}).json()
        self.save(
            {
                "title": "A 고침",
                "content": {},
                "experiment_id": self.first["experiment_id"],
                "experiment_version": 1,
            }
        )
        self.second = self.save({"title": "B", "content": {}}).json()

    def delete(self, experiment_id, client=None, project_id=None):
        client = client or self.client
        return client.delete(experiment_url(project_id or self.project_id, experiment_id))

    def versions(self, experiment_id):
        return LabNote.objects.filter(experiment_id=experiment_id).count()


@skipUnless(settings.DATABASE_ENABLED, "DB를 켰을 때의 테스트")
class ExperimentDeleteTests(ConflictBodyMixin, DeleteMixin, TestCase):
    def other_client(self):
        client = Client()
        client.force_login(self.other)
        return client

    def ab_test(self, note_a, note_b, c_note=None, project_id=None):
        return LabAbTest.objects.create(
            project_id=project_id or self.project_id,
            note_a_id=note_a,
            note_b_id=note_b,
            c_note_id=c_note,
            snapshot={},
            eval_total_a=10,
            positive_a=5,
            eval_total_b=10,
            positive_b=4,
            result={},
        )

    def test_deletes_every_version_and_keeps_other_experiments(self):
        response = self.delete(self.first["experiment_id"])

        self.assertEqual(response.status_code, 204)
        self.assertEqual(response.content, b"")
        self.assertEqual(self.versions(self.first["experiment_id"]), 0)
        self.assertEqual(self.versions(self.second["experiment_id"]), 1)
        listed = self.client.get(notes_url(self.project_id)).json()
        self.assertEqual([n["experiment_id"] for n in listed], [self.second["experiment_id"]])

    def test_unknown_experiment_or_another_projects_experiment_is_404(self):
        other = self.other_client()
        other_project = self.make_project(other)
        self.send(
            "put",
            f"/api/projects/{other_project}/bench/",
            {"bench": [{"ingredient_id": self.ingredients[0]}]},
            other,
        )
        theirs = self.save({"title": "남의 실험", "content": {}}, other, other_project).json()

        for experiment_id in [uuid.uuid4(), theirs["experiment_id"]]:
            response = self.delete(experiment_id)
            self.assertEqual(response.status_code, 404)
            self.assertEqual(list(response.json()), ["detail"])  # 409 밖에는 code가 없다
        # 남의 프로젝트 주소로 지우려 해도 404
        response = self.delete(self.first["experiment_id"], client=other)
        self.assertEqual(response.status_code, 404)
        self.assertEqual(LabNote.objects.count(), 4)

    def test_guest_is_401(self):
        self.assertEqual(self.delete(self.first["experiment_id"], client=Client()).status_code, 401)
        self.assertEqual(self.versions(self.first["experiment_id"]), 2)

    def test_experiment_used_in_an_ab_test_is_409_for_any_role_and_any_version(self):
        old = self.first["note_id"]  # 최신이 아닌 버전 1
        other = self.second["note_id"]
        for note_a, note_b, c_note in [(old, other, None), (other, old, None), (other, other, old)]:
            ab = self.ab_test(note_a, note_b, c_note)

            response = self.delete(self.first["experiment_id"])

            self.assert_conflict(response, USED_IN_AB)
            self.assertEqual(self.versions(self.first["experiment_id"]), 2)
            ab.delete()
        self.assertEqual(self.delete(self.first["experiment_id"]).status_code, 204)

    def test_final_note_is_409(self):
        Project.objects.filter(pk=self.project_id).update(final_note_id=self.first["note_id"])

        response = self.delete(self.first["experiment_id"])

        self.assert_conflict(response, FINALIZED)
        self.assertEqual(self.versions(self.first["experiment_id"]), 2)
        self.assertEqual(
            str(Project.objects.get(pk=self.project_id).final_note_id), self.first["note_id"]
        )

    def test_ab_message_comes_first_when_both_apply(self):
        self.ab_test(self.second["note_id"], self.second["note_id"], self.first["note_id"])
        Project.objects.filter(pk=self.project_id).update(final_note_id=self.first["note_id"])

        self.assert_conflict(self.delete(self.first["experiment_id"]), USED_IN_AB)

    def test_reference_from_another_project_also_blocks(self):
        other_project = self.make_project(self.other_client())
        self.ab_test(
            self.second["note_id"], self.second["note_id"], self.first["note_id"], other_project
        )

        self.assertEqual(self.delete(self.first["experiment_id"]).json(), USED_IN_AB)

        LabAbTest.objects.all().delete()
        Project.objects.filter(pk=other_project).update(final_note_id=self.first["note_id"])
        self.assertEqual(self.delete(self.first["experiment_id"]).json(), FINALIZED)
        self.assertEqual(self.versions(self.first["experiment_id"]), 2)

    def test_experiment_numbers_after_delete_record_current_behavior(self):
        """번호 정책은 미정. 지금은 남은 실험의 가장 큰 번호 + 1이라 마지막 번호를 다시 쓴다."""

        def new_no(title):
            return self.save({"title": title, "content": {}}).json()["experiment_no"]

        # 마지막 번호(2)를 지우면 다음 새 노트가 2를 다시 받는다
        self.delete(self.second["experiment_id"])
        self.assertEqual(new_no("C"), 2)

        # 중간 번호를 지우면 다시 쓰지 않는다: 1 · 2 · 3에서 2를 지우면 다음은 4
        third = self.save({"title": "E", "content": {}}).json()
        self.assertEqual(third["experiment_no"], 3)
        second = LabNote.objects.get(project_id=self.project_id, experiment_no=2)
        self.delete(second.experiment_id)
        self.assertEqual(new_no("F"), 4)

        # 첫 번호를 지워도 다시 쓰지 않는다
        self.delete(self.first["experiment_id"])
        self.assertEqual(new_no("G"), 5)
        remaining = LabNote.objects.filter(project_id=self.project_id)
        self.assertEqual(sorted(remaining.values_list("experiment_no", flat=True)), [3, 4, 5])


@skipUnless(
    settings.DATABASE_ENABLED and connection.vendor == "postgresql",
    "동시 실행은 PostgreSQL에서만 확인한다(SQLite는 select_for_update가 효과 없음)",
)
class ExperimentDeleteConcurrencyTests(DeleteMixin, TransactionTestCase):
    def test_edits_and_delete_at_once_leave_no_versions_behind(self):
        experiment_id = self.first["experiment_id"]
        edit = {"title": "늦은 고침", "content": {}, "experiment_id": experiment_id}

        def call(kind):
            client = Client()
            client.force_login(self.user)
            try:
                if kind == "delete":
                    return kind, self.delete(experiment_id, client=client).status_code
                body = {**edit, "experiment_version": 2}
                return kind, self.save(body, client=client).status_code
            finally:
                connection.close()

        with ThreadPoolExecutor(4) as pool:
            results = list(pool.map(call, ["edit", "delete", "edit", "edit"]))

        self.assertIn(("delete", 204), results)
        self.assertTrue({code for kind, code in results if kind == "edit"} <= {201, 400, 409})
        self.assertEqual(self.versions(experiment_id), 0)
        self.assertEqual(self.versions(self.second["experiment_id"]), 1)


def ab_tests_url(project_id):
    return f"/api/projects/{project_id}/ab-tests/"


def ab_test_url(project_id, ab_id):
    return f"/api/projects/{project_id}/ab-tests/{ab_id}/"


class AbTestMixin(DeleteMixin):
    """DeleteMixin의 실험 두 개에, 표에 직접 넣은 A/B 기록. 만드는 API는 다음 커밋에서 붙는다."""

    def ab_test(self, note_a=None, note_b=None, c_note=None, project_id=None, **fields):
        values = {
            "snapshot": {"a": {}, "b": {}},
            "eval_total_a": 10,
            "positive_a": 5,
            "eval_total_b": 8,
            "positive_b": 6,
            "is_demo": True,
            "result": {"rate_a": 50.0, "rate_b": 75.0, "diff_pp": 25.0},
            **fields,
        }
        return LabAbTest.objects.create(
            project_id=project_id or self.project_id,
            note_a_id=note_a or self.first["note_id"],
            note_b_id=note_b or self.second["note_id"],
            c_note_id=c_note,
            **values,
        )

    def other_client(self):
        client = Client()
        client.force_login(self.other)
        return client

    def delete_ab(self, ab_id, client=None, project_id=None):
        client = client or self.client
        return client.delete(ab_test_url(project_id or self.project_id, ab_id))


@skipUnless(settings.DATABASE_ENABLED, "DB를 켰을 때의 테스트")
class AbTestListTests(AbTestMixin, TestCase):
    def test_empty_list(self):
        response = self.client.get(ab_tests_url(self.project_id))

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json(), [])

    def test_lists_this_projects_records_newest_first(self):
        older = self.ab_test()
        newer = self.ab_test(c_note=self.second["note_id"], is_demo=False)
        LabAbTest.objects.filter(pk=older.pk).update(created_at=timezone.now() - timedelta(days=1))
        other = self.other_client()
        other_project = self.make_project(other)
        self.send(
            "put",
            f"/api/projects/{other_project}/bench/",
            {"bench": [{"ingredient_id": self.ingredients[0]}]},
            other,
        )
        theirs = self.save({"title": "남의 실험", "content": {}}, other, other_project).json()
        self.ab_test(theirs["note_id"], theirs["note_id"], project_id=other_project)

        listed = self.client.get(ab_tests_url(self.project_id)).json()

        self.assertEqual([item["ab_id"] for item in listed], [newer.ab_id, older.ab_id])
        self.assertEqual(
            list(listed[0]),
            [
                "ab_id",
                "note_a_id",
                "note_b_id",
                "eval_total_a",
                "positive_a",
                "eval_total_b",
                "positive_b",
                "is_demo",
                "result",
                "c_note_id",
                "created_at",
            ],
        )
        self.assertEqual(listed[0]["note_a_id"], self.first["note_id"])
        self.assertEqual(listed[0]["note_b_id"], self.second["note_id"])
        self.assertEqual(listed[0]["c_note_id"], self.second["note_id"])
        self.assertIs(listed[0]["is_demo"], False)
        self.assertEqual(listed[1]["c_note_id"], None)
        self.assertEqual(listed[1]["result"], {"rate_a": 50.0, "rate_b": 75.0, "diff_pp": 25.0})
        self.assertEqual(
            [listed[1][k] for k in ["eval_total_a", "positive_a", "eval_total_b", "positive_b"]],
            [10, 5, 8, 6],
        )

    def test_same_time_records_keep_a_fixed_order(self):
        first, second = self.ab_test(), self.ab_test()
        moment = timezone.now()
        LabAbTest.objects.update(created_at=moment)

        listed = self.client.get(ab_tests_url(self.project_id)).json()

        self.assertEqual([item["ab_id"] for item in listed], [second.ab_id, first.ab_id])

    def test_another_users_project_is_404_and_guest_is_401(self):
        response = self.other_client().get(ab_tests_url(self.project_id))
        self.assertEqual(response.status_code, 404)
        self.assertEqual(Client().get(ab_tests_url(self.project_id)).status_code, 401)


@skipUnless(settings.DATABASE_ENABLED, "DB를 켰을 때의 테스트")
class AbTestDeleteTests(ConflictBodyMixin, AbTestMixin, TestCase):
    def test_deletes_only_the_record_and_keeps_a_b_and_c_notes(self):
        c_note = self.save({"title": "C", "content": {}}).json()
        ab = self.ab_test(c_note=c_note["note_id"])
        notes_before = LabNote.objects.count()

        response = self.delete_ab(ab.ab_id)

        self.assertEqual(response.status_code, 204)
        self.assertEqual(response.content, b"")
        self.assertFalse(LabAbTest.objects.filter(pk=ab.pk).exists())
        self.assertEqual(LabNote.objects.count(), notes_before)
        for note in [self.first, self.second, c_note]:
            self.assertTrue(LabNote.objects.filter(pk=note["note_id"]).exists())

    def test_experiment_can_be_deleted_after_its_comparison_is_deleted(self):
        ab = self.ab_test()
        self.assert_conflict(self.delete(self.first["experiment_id"]), USED_IN_AB)

        self.assertEqual(self.delete_ab(ab.ab_id).status_code, 204)

        self.assertEqual(self.delete(self.first["experiment_id"]).status_code, 204)
        self.assertEqual(self.versions(self.first["experiment_id"]), 0)

    def test_unknown_or_another_projects_record_is_404(self):
        other = self.other_client()
        other_project = self.make_project(other)
        self.send(
            "put",
            f"/api/projects/{other_project}/bench/",
            {"bench": [{"ingredient_id": self.ingredients[0]}]},
            other,
        )
        theirs = self.save({"title": "남의 실험", "content": {}}, other, other_project).json()
        their_ab = self.ab_test(theirs["note_id"], theirs["note_id"], project_id=other_project)
        mine = self.ab_test()

        for ab_id in [999999, their_ab.ab_id]:
            response = self.delete_ab(ab_id)
            self.assertEqual(response.status_code, 404)
            self.assertEqual(list(response.json()), ["detail"])
        # 남의 프로젝트 주소로 내 기록을 지우려 해도 404
        self.assertEqual(self.delete_ab(mine.ab_id, client=other).status_code, 404)
        self.assertEqual(LabAbTest.objects.count(), 2)

    def test_guest_is_401(self):
        ab = self.ab_test()
        self.assertEqual(self.delete_ab(ab.ab_id, client=Client()).status_code, 401)
        self.assertTrue(LabAbTest.objects.filter(pk=ab.pk).exists())


@skipUnless(
    settings.DATABASE_ENABLED and connection.vendor == "postgresql",
    "동시 실행은 PostgreSQL에서만 확인한다(SQLite는 select_for_update가 효과 없음)",
)
class AbTestDeleteConcurrencyTests(AbTestMixin, TransactionTestCase):
    def test_same_record_deleted_at_once_succeeds_once(self):
        ab = self.ab_test()

        def call(_):
            client = Client()
            client.force_login(self.user)
            try:
                return self.delete_ab(ab.ab_id, client=client).status_code
            finally:
                connection.close()

        with ThreadPoolExecutor(3) as pool:
            codes = sorted(pool.map(call, range(3)))

        self.assertEqual(codes, [204, 404, 404])
        self.assertEqual(LabAbTest.objects.count(), 0)
        self.assertEqual(LabNote.objects.count(), 3)
