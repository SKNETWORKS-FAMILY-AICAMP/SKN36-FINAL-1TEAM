"""프로젝트 · 실험대 · 대화 API. DB를 켰을 때만 실행한다 (web/README.md의 테스트)."""

from unittest import skipUnless

from django.conf import settings
from django.contrib.auth import get_user_model
from django.db import connection
from django.test import TestCase
from workspace.models import ChatMessage, Project

User = get_user_model()
CONDITIONS = {
    "market_country": "US",
    "product_type": "세럼",
    "quantity": 500,
    "budget": 1000,
    "volume_ml": None,
    "launch_date": "2027-03-01",
}


def ingredient_ids(count):
    """참조 표까지 만든 DB(config.settings_schema)는 성분 표에 있는 번호만 저장한다."""
    ids = [f"FC-ING-9{n:05d}" for n in range(count)]
    if "ingredient" not in connection.introspection.table_names():
        return ids
    with connection.cursor() as cursor:
        cursor.execute(
            "INSERT INTO data_source (source_code, name, provider, source_kind)"
            " VALUES ('test', 'test', 'test', 'mock') RETURNING data_source_id"
        )
        cursor.execute(
            "INSERT INTO source_file (data_source_id, source_key, storage_uri)"
            " VALUES (%s, 'test', 'test') RETURNING source_file_id",
            cursor.fetchone(),
        )
        (file_id,) = cursor.fetchone()
        cursor.execute(
            "INSERT INTO pipeline_run (batch_id, dataset_code, stage)"
            " VALUES (gen_random_uuid(), 'test', 'load') RETURNING pipeline_run_id"
        )
        (run_id,) = cursor.fetchone()
        for ingredient_id in ids:
            cursor.execute(
                "INSERT INTO ingredient (ingredient_id, name_ko, source_file_id, load_run_id)"
                " VALUES (%s, %s, %s, %s)",
                [ingredient_id, ingredient_id, file_id, run_id],
            )
    return ids


@skipUnless(settings.DATABASE_ENABLED, "DB를 켰을 때의 테스트")
class ProjectApiTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user("a@example.com", "peach-lab-2026!", name="가")
        self.other = User.objects.create_user("b@example.com", "peach-lab-2026!", name="나")
        self.client.force_login(self.user)

    def send(self, method, url, body):
        return getattr(self.client, method)(url, body, content_type="application/json")

    def create(self, **conditions):
        body = {"product_name": "Daily Serum", "conditions": {**CONDITIONS, **conditions}}
        return self.send("post", "/api/projects/", body)

    def url(self, project_id, tail=""):
        return f"/api/projects/{project_id}/{tail}"

    def test_create_and_read_with_screen_names(self):
        response = self.create()
        self.assertEqual(response.status_code, 201)
        created = response.json()
        self.assertEqual(created["product_name"], "Daily Serum")
        self.assertEqual(created["conditions"], CONDITIONS)
        self.assertEqual(created["condition_version"], 1)
        self.assertEqual(created["bench"], [])
        self.assertEqual(Project.objects.get().product_type, "serum")
        self.assertEqual(self.client.get("/api/projects/").json(), [created])
        self.assertEqual(self.client.get(self.url(created["project_id"])).json(), created)

    def test_bad_input_is_rejected(self):
        for change in [{"market_country": "ZZ"}, {"product_type": "serum"}, {"quantity": 0}]:
            self.assertEqual(self.create(**change).status_code, 400, change)
        self.assertFalse(Project.objects.exists())

    def test_conditions_make_a_new_version_and_reject_a_stale_one(self):
        project_id = self.create().json()["project_id"]
        url = self.url(project_id, "conditions/")
        body = {"condition_version": 1, "conditions": {**CONDITIONS, "market_country": "JP"}}
        self.assertEqual(self.send("put", url, body).json()["condition_version"], 2)
        self.assertEqual(self.send("put", url, body).status_code, 409)
        versions = Project.objects.get().versions.order_by("version")
        self.assertEqual([v.target_country for v in versions], ["US", "JP"])

    def test_bench_is_saved_and_replaced(self):
        first, second = ingredient_ids(2)
        url = self.url(self.create().json()["project_id"], "bench/")
        items = [
            {"ingredient_id": first, "concentration_percent": 2.5},
            {"ingredient_id": second, "concentration_percent": None},
        ]
        self.assertEqual(self.send("put", url, {"bench": items}).status_code, 200)
        self.send("put", url, {"bench_ph": 5.5})
        self.assertEqual(self.client.get(url).json(), {"bench": items, "bench_ph": 5.5})
        # 농도를 보내지 않으면 저장한 값을 둔다.
        self.send("put", url, {"bench": [{"ingredient_id": first}]})
        self.assertEqual(self.client.get(url).json(), {"bench": items[:1], "bench_ph": 5.5})

    def test_bad_bench_is_rejected(self):
        (first,) = ingredient_ids(1)
        url = self.url(self.create().json()["project_id"], "bench/")
        item = {"ingredient_id": first}
        for body in [
            {"bench": [item, item]},
            {"bench": [{**item, "concentration_percent": 101}]},
            {"bench": [{"ingredient_id": "niacinamide"}]},
            {"bench_ph": 15},
        ]:
            self.assertEqual(self.send("put", url, body).status_code, 400, body)
        self.assertEqual(self.client.get(url).json(), {"bench": [], "bench_ph": None})

    def test_unknown_ingredient_is_rejected(self):
        if "ingredient" not in connection.introspection.table_names():
            self.skipTest("성분 표가 있는 DB에서만 확인한다")
        url = self.url(self.create().json()["project_id"], "bench/")
        response = self.send("put", url, {"bench": [{"ingredient_id": "FC-ING-999999"}]})
        self.assertEqual(response.status_code, 400)

    def test_chat_messages_by_channel(self):
        project_id = self.create().json()["project_id"]
        for channel in ["lab", "document"]:
            ChatMessage.objects.create(
                project_id=project_id,
                condition_version=1,
                channel=channel,
                role="user",
                content=channel,
            )
        rows = self.client.get(self.url(project_id, "chat-messages/?channel=lab")).json()
        self.assertEqual([(r["role"], r["content"]) for r in rows], [("user", "lab")])
        bad = self.client.get(self.url(project_id, "chat-messages/?channel=x"))
        self.assertEqual(bad.status_code, 400)

    def test_other_members_get_404(self):
        project_id = self.create().json()["project_id"]
        self.client.force_login(self.other)
        self.assertEqual(self.client.get("/api/projects/").json(), [])
        for tail in ["", "bench/", "chat-messages/"]:
            self.assertEqual(self.client.get(self.url(project_id, tail)).status_code, 404, tail)
        body = {"condition_version": 1, "conditions": CONDITIONS}
        self.assertEqual(
            self.send("put", self.url(project_id, "conditions/"), body).status_code, 404
        )
        self.assertEqual(
            self.send("put", self.url(project_id, "bench/"), {"bench": []}).status_code, 404
        )

    def test_ai_runs_is_still_not_ready(self):
        project_id = self.create().json()["project_id"]
        response = self.send("post", self.url(project_id, "ai-runs/"), {})
        self.assertEqual(response.status_code, 503)
