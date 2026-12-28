"""프로젝트 소유권, 조건 버전, AI 실행, 탈퇴."""

from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
from unittest.mock import patch
from uuid import uuid4

import httpx
from ai_gateway.models import AiRun, AiUsage
from django.contrib.auth import get_user_model
from django.db import connection
from django.test import Client, TestCase, TransactionTestCase, override_settings
from django.utils import timezone
from projects.models import Project

User = get_user_model()
PASSWORD = "peach-lab-2026!"


class ProjectTests(TestCase):
    def setUp(self):
        self.owner = User.objects.create_user("a@example.com", PASSWORD, name="가")
        self.other = User.objects.create_user("b@example.com", PASSWORD, name="나")
        self.client.force_login(self.owner)
        self.project = self.create().json()
        self.url = f"/api/projects/{self.project['project_id']}/"

    def create(self, **conditions):
        body = {
            "product_name": "진정 세럼",
            "conditions": {"market_country": "JP", "product_type": "세럼", **conditions},
        }
        return self.client.post("/api/projects/", body, "application/json")

    def put_conditions(self, version, **conditions):
        body = {
            "condition_version": version,
            "conditions": {"market_country": "JP", "product_type": "세럼", **conditions},
        }
        return self.client.put(f"{self.url}conditions/", body, "application/json")

    def test_response_matches_fastapi_contract(self):
        self.assertEqual(
            set(self.project),
            {"project_id", "product_name", "created_at", "condition_version", "conditions"},
        )
        self.assertEqual(self.project["condition_version"], 1)

    def test_db_uses_erd_names_and_values(self):
        self.put_conditions(1, market_country="US", quantity=500, budget=300)
        with connection.cursor() as cursor:
            cursor.execute(
                "SELECT p.title, v.target_country, v.product_type, v.target_qty, v.budget_10k_krw "
                "FROM projects p JOIN users u USING (user_id) "
                "JOIN project_versions v USING (project_id) ORDER BY v.version"
            )
            rows = cursor.fetchall()
        self.assertEqual(
            rows,
            [
                ("진정 세럼", "JPN", "serum", None, None),
                ("진정 세럼", "USA", "serum", 500, 300),
            ],
        )

    def test_other_member_cannot_access(self):
        self.client.force_login(self.other)
        self.assertEqual(self.client.get("/api/projects/").json(), [])
        rename = {"product_name": "x"}
        for response in [
            self.client.get(self.url),
            self.client.patch(self.url, rename, "application/json"),
            self.client.delete(self.url),
            self.client.get(f"{self.url}conditions/"),
            self.put_conditions(1, quantity=5),
            self.client.get(f"{self.url}ai-runs/"),
            self.client.post(f"{self.url}ai-runs/", {}),
        ]:
            self.assertEqual(response.status_code, 404)
        self.assertEqual(Project.objects.get().title, "진정 세럼")

    def test_rename_keeps_condition_version(self):
        response = self.client.patch(self.url, {"product_name": "새 이름"}, "application/json")
        self.assertEqual(response.json()["product_name"], "새 이름")
        self.assertEqual(response.json()["condition_version"], 1)

    def test_condition_change_keeps_old_version(self):
        self.assertEqual(self.put_conditions(1).json()["condition_version"], 1)
        changed = self.put_conditions(1, market_country="US", quantity=500).json()
        self.assertEqual(changed["condition_version"], 2)
        self.assertEqual(changed["conditions"]["market_country"], "US")
        history = self.client.get(f"{self.url}conditions/").json()
        self.assertEqual(
            [(h["condition_version"], h["conditions"]["market_country"]) for h in history],
            [(2, "US"), (1, "JP")],
        )

    def test_old_condition_version_is_rejected(self):
        self.put_conditions(1, quantity=500)
        self.assertEqual(self.put_conditions(1, quantity=700).status_code, 409)
        self.assertEqual(self.client.get(self.url).json()["conditions"]["quantity"], 500)

    def test_rejects_invalid_conditions(self):
        bad_values = [
            {"quantity": 0},
            {"budget": 0},
            {"market_country": "ZZ"},
            {"product_type": "향수"},
        ]
        for bad in bad_values:
            self.assertEqual(self.create(**bad).status_code, 400, bad)

    def ask(self, request_id=None):
        body = {
            "request_id": str(request_id or uuid4()),
            "feature": "ingredient",
            "message": "질문",
        }
        return self.client.post(f"{self.url}ai-runs/", body, "application/json")

    @patch("ai_gateway.client.httpx.post")
    def test_ai_run_is_saved_without_member_info(self, post):
        post.return_value = httpx.Response(
            200, json={"answer": "ok"}, request=httpx.Request("POST", "http://ai")
        )
        response = self.ask()
        self.assertEqual(response.status_code, 201)
        self.assertEqual(response.json()["status"], "success")
        self.assertEqual(response.json()["result"], {"answer": "ok"})
        self.assertEqual(response.json()["condition_version"], 1)
        self.assertNotIn("a@example.com", str(post.call_args))
        # DB는 ERD 값(JPN, serum)이지만 FastAPI에는 지금까지와 같은 값으로 보낸다.
        sent = post.call_args.kwargs["json"]
        self.assertEqual(sent["run_id"], response.json()["id"])
        self.assertEqual(
            sent["conditions"],
            {
                "market_country": "JP",
                "product_type": "세럼",
                "quantity": None,
                "budget": None,
                "volume_ml": None,
                "launch_date": None,
            },
        )

    @patch("ai_gateway.client.httpx.post", side_effect=httpx.ConnectTimeout("x"))
    def test_ai_failure_is_recorded(self, post):
        request_id = uuid4()
        self.assertEqual(self.ask(request_id).status_code, 502)
        self.assertEqual(AiRun.objects.get().status, "failed")
        # 실패한 번호는 다시 실행하지 않고, 새 번호만 실행한다.
        self.assertEqual(self.ask(request_id).status_code, 502)
        self.assertEqual(post.call_count, 1)
        self.ask()
        self.assertEqual(post.call_count, 2)

    @patch("ai_gateway.client.httpx.post")
    def test_same_request_runs_once(self, post):
        post.return_value = httpx.Response(
            200, json={"answer": "ok"}, request=httpx.Request("POST", "http://ai")
        )
        request_id = uuid4()
        first, second = self.ask(request_id), self.ask(request_id)
        self.assertEqual((first.status_code, second.status_code), (201, 200))
        self.assertEqual(first.json(), second.json())
        self.assertEqual(post.call_count, 1)

    @patch("ai_gateway.client.httpx.post")
    def test_running_request_waits_then_fails_when_abandoned(self, post):
        request_id = uuid4()
        run = AiRun.objects.create(
            project=Project.objects.get(),
            request_id=request_id,
            condition_version=1,
            feature="ingredient",
            message="질문",
            status="running",
        )
        self.assertEqual(self.ask(request_id).status_code, 202)
        AiRun.objects.filter(pk=run.pk).update(created_at=timezone.now() - timedelta(minutes=2))
        self.assertEqual(self.ask(request_id).status_code, 502)
        post.assert_not_called()

    @override_settings(AI_DAILY_LIMIT=1)
    @patch("ai_gateway.client.httpx.post", side_effect=httpx.ConnectTimeout("x"))
    def test_daily_limit_counts_first_runs(self, post):
        request_id = uuid4()
        self.ask(request_id)
        self.assertEqual(self.ask().status_code, 429)
        self.assertEqual(self.ask(request_id).status_code, 502)  # 같은 번호는 세지 않는다
        # 프로젝트를 지우고 다시 만들어도 횟수는 돌아오지 않는다.
        self.client.delete(self.url)
        self.url = f"/api/projects/{self.create().json()['project_id']}/"
        self.assertEqual(self.ask().status_code, 429)
        AiUsage.objects.update(day=timezone.localdate() - timedelta(days=1))
        self.assertEqual(self.ask().status_code, 502)
        self.assertEqual(post.call_count, 2)

    @patch("ai_gateway.client.httpx.post")
    def test_broken_answer_is_failure(self, post):
        post.return_value = httpx.Response(
            200, content=b"{", request=httpx.Request("POST", "http://ai")
        )
        self.assertEqual(self.ask().status_code, 502)
        self.assertEqual(AiRun.objects.get().status, "failed")

    @patch("ai_gateway.client.httpx.post")
    def test_late_answer_does_not_undo_failure(self, post):
        def answer_late(*args, **kwargs):
            AiRun.objects.update(created_at=timezone.now() - timedelta(minutes=2))
            self.client.get(f"{self.url}ai-runs/")  # 다른 화면이 조회하면서 실패로 바꾼다
            return httpx.Response(
                200, json={"answer": "ok"}, request=httpx.Request("POST", "http://ai")
            )

        post.side_effect = answer_late
        self.assertEqual(self.ask().status_code, 502)
        self.assertEqual(AiRun.objects.get().status, "failed")

    def test_withdraw_deletes_everything(self):
        def withdraw(password):
            return self.client.delete("/api/me/", {"password": password}, "application/json")

        self.assertEqual(withdraw("wrong").status_code, 400)
        self.assertEqual(withdraw(PASSWORD).status_code, 204)
        self.assertFalse(User.objects.filter(email="a@example.com").exists())
        self.assertFalse(Project.objects.exists())
        self.assertEqual(self.client.get("/api/me/").status_code, 401)


class ConcurrentAiRunTests(TransactionTestCase):
    """버튼을 연달아 누른 경우. 실제 DB 잠금이 필요해 따로 둔다."""

    def ask_together(self, request_ids):
        user = User.objects.create_user("a@example.com", PASSWORD, name="가")
        project = self.make_project(user)

        def ask(request_id):
            try:
                client = Client()
                client.force_login(user)
                body = {"request_id": str(request_id), "feature": "ingredient", "message": "질문"}
                url = f"/api/projects/{project}/ai-runs/"
                return client.post(url, body, "application/json").status_code
            finally:
                connection.close()

        with ThreadPoolExecutor(len(request_ids)) as pool:
            return sorted(pool.map(ask, request_ids))

    def make_project(self, user):
        self.client.force_login(user)
        body = {
            "product_name": "진정 세럼",
            "conditions": {"market_country": "JP", "product_type": "세럼"},
        }
        response = self.client.post("/api/projects/", body, "application/json")
        return response.json()["project_id"]

    @patch("ai_gateway.views.run_ai", return_value={"answer": "ok"})
    def test_same_request_together_runs_once(self, run_ai):
        codes = self.ask_together([uuid4()] * 4)
        self.assertEqual(codes.count(201), 1)
        self.assertLessEqual(set(codes), {200, 201, 202})
        self.assertEqual(run_ai.call_count, 1)

    @override_settings(AI_DAILY_LIMIT=1)
    @patch("ai_gateway.views.run_ai", return_value={"answer": "ok"})
    def test_limit_holds_for_requests_together(self, run_ai):
        codes = self.ask_together([uuid4() for _ in range(4)])
        self.assertEqual(codes, [201, 429, 429, 429])
        self.assertEqual(run_ai.call_count, 1)
