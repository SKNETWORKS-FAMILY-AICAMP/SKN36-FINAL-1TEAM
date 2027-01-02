"""프로젝트 · 실험대 · 대화 API. DB를 켰을 때만 실행한다 (web/README.md의 테스트)."""

from unittest import skipUnless
from unittest.mock import patch

from ai_gateway.client import AiServerError
from django.conf import settings
from django.contrib.auth import get_user_model
from django.db import connection
from django.test import TestCase
from workspace.models import ChatMessage, Project

User = get_user_model()
REQUEST_ID = "11111111-1111-4111-8111-111111111111"
ANSWER = {
    "status": "success",
    "mock": False,
    "result": {
        "answer_status": "answered",
        "answer": "설명",
        "sources": [{"fact_id": "F1"}],
        "used_fact_ids": ["F1"],
    },
    "error": None,
}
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

    def test_held_answer_is_saved_and_returned(self):
        project_id = self.create().json()["project_id"]
        message = ChatMessage(
            project_id=project_id,
            condition_version=1,
            channel="lab",
            role="assistant",
            content="안내 문장",
            answer_status="held",
        )
        message.full_clean()
        message.save()
        rows = self.client.get(self.url(project_id, "chat-messages/?channel=lab")).json()
        self.assertEqual([r["answer_status"] for r in rows], ["held"])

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

    def ask(self, project_id, reply, **body):
        """연산 서버 답을 바꿔 끼우고 (응답, 보낸 값)을 돌려준다."""
        payload = {"request_id": REQUEST_ID, "feature": "ingredient", "message": "레티놀 어때?"}
        with patch("ai_gateway.execution.run_ai") as run_ai:
            if isinstance(reply, Exception):
                run_ai.side_effect = reply
            else:
                run_ai.return_value = reply
            response = self.send("post", self.url(project_id, "ai-runs/"), {**payload, **body})
        return response, run_ai.call_args.args[0] if run_ai.called else None

    def test_ai_run_sends_context_and_saves_the_chat_once(self):
        project_id = self.create().json()["project_id"]
        response, sent = self.ask(project_id, ANSWER)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["result"]["answer"], "설명")
        self.assertEqual(sent["action"], None)
        self.assertEqual(sent["project"]["market_country"], "US")
        self.assertEqual(sent["project"]["product_type"], "serum")
        self.assertEqual(sent["history"], [])
        _, again = self.ask(project_id, ANSWER)
        self.assertEqual(ChatMessage.objects.count(), 2)
        self.assertEqual([m["role"] for m in again["history"]], ["user", "assistant"])
        self.assertEqual(again["previous_fact_ids"], ["F1"])

    def test_ai_run_does_not_save_mock_or_failed_answers(self):
        project_id = self.create().json()["project_id"]
        self.assertEqual(self.ask(project_id, {**ANSWER, "mock": True})[0].status_code, 200)
        failed = {**ANSWER, "status": "failed", "result": None, "error": {"message": "늦었어요"}}
        self.assertEqual(self.ask(project_id, failed)[0].json()["error"]["message"], "늦었어요")
        response, _ = self.ask(project_id, AiServerError("down"))
        self.assertEqual(response.status_code, 502)
        self.assertEqual(ChatMessage.objects.count(), 0)

    def test_ai_run_checks_owner_and_input(self):
        project_id = self.create().json()["project_id"]
        response, sent = self.ask(project_id, ANSWER, message="")
        self.assertEqual((response.status_code, sent), (400, None))
        self.client.force_login(self.other)
        response, sent = self.ask(project_id, ANSWER)
        self.assertEqual((response.status_code, sent), (404, None))
        self.assertEqual(response.json(), {"detail": "프로젝트를 찾을 수 없어요."})

    def regulations(self, project_id, ids, reply):
        query = "&".join(f"ingredient_id={one}" for one in ids)
        with patch("workspace.regulations.check_regulations", side_effect=[reply]) as check:
            response = self.client.get(self.url(project_id, f"regulations/?{query}"))
        return response, check.call_args

    def test_regulations_use_the_saved_country(self):
        project_id = self.create().json()["project_id"]
        ids = ["FC-ING-000001", "FC-ING-000002"]
        reply = {"country_code": "US", "items": [], "sources": []}
        response, called = self.regulations(project_id, ids, reply)
        self.assertEqual((response.status_code, response.json()), (200, reply))
        self.assertEqual(called.args, ("US", ids))

    def test_regulations_check_owner_input_and_failure(self):
        project_id = self.create().json()["project_id"]
        for ids in ([], ["retinol"], ["FC-ING-000001"] * 101):
            response, called = self.regulations(project_id, ids, {})
            self.assertEqual((response.status_code, called), (400, None))
        response, _ = self.regulations(project_id, ["FC-ING-000001"], AiServerError("down"))
        self.assertEqual(response.status_code, 502)
        self.assertIn("규제 자료", response.json()["detail"])
        self.client.force_login(self.other)
        response, called = self.regulations(project_id, ["FC-ING-000001"], {})
        self.assertEqual((response.status_code, called), (404, None))
