"""실험 노트 · 폴더 · A/B 비교 API. DB를 켰을 때만 실행한다 (web/README.md의 테스트)."""

import uuid
from datetime import timedelta
from unittest import skipIf, skipUnless

from django.conf import settings
from django.contrib.auth import get_user_model
from django.test import Client, SimpleTestCase, TestCase
from django.utils import timezone
from workspace.models import LabNote, Project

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
