"""프로젝트 소유권, 조건 버전, AI 실행, 탈퇴."""

from unittest.mock import patch

import httpx
from ai_gateway.models import AiRun
from django.contrib.auth import get_user_model
from django.test import TestCase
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
        self.assertEqual(Project.objects.get().product_name, "진정 세럼")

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

    @patch("ai_gateway.client.httpx.post")
    def test_ai_run_is_saved_without_member_info(self, post):
        post.return_value = httpx.Response(
            200, json={"answer": "ok"}, request=httpx.Request("POST", "http://ai")
        )
        body = {"feature": "ingredient", "message": "질문"}
        response = self.client.post(f"{self.url}ai-runs/", body, "application/json")
        self.assertEqual(response.status_code, 201)
        self.assertEqual(response.json()["result"], {"answer": "ok"})
        self.assertEqual(response.json()["condition_version"], 1)
        self.assertNotIn("a@example.com", str(post.call_args))

    @patch("ai_gateway.client.httpx.post", side_effect=httpx.ConnectTimeout("x"))
    def test_ai_failure_is_recorded(self, post):
        body = {"feature": "ingredient", "message": "질문"}
        response = self.client.post(f"{self.url}ai-runs/", body, "application/json")
        self.assertEqual(response.status_code, 502)
        self.assertEqual(AiRun.objects.get().status, "failed")

    def test_withdraw_deletes_everything(self):
        def withdraw(password):
            return self.client.delete("/api/me/", {"password": password}, "application/json")

        self.assertEqual(withdraw("wrong").status_code, 400)
        self.assertEqual(withdraw(PASSWORD).status_code, 204)
        self.assertFalse(User.objects.filter(email="a@example.com").exists())
        self.assertFalse(Project.objects.exists())
        self.assertEqual(self.client.get("/api/me/").status_code, 401)
