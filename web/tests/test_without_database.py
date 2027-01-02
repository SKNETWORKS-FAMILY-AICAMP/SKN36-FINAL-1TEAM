"""DB 없이 켠 서비스: 화면은 열리고, 저장이 필요한 기능은 성공한 척하지 않는다."""

from io import StringIO
from unittest import skipIf
from unittest.mock import patch

import httpx
from accounts.models import User
from ai_gateway.client import AiServerError, read_status, run_ai
from config.views import NotReadyView
from django.conf import settings
from django.core.management import CommandError, call_command
from django.test import Client, RequestFactory, SimpleTestCase
from rest_framework.test import force_authenticate

SIGNUP = {
    "name": "복숭아",
    "email": "new@example.com",
    "stage": "planning",
    "password1": "peach-lab-2026!",
    "password2": "peach-lab-2026!",
}
SUBMITS = [
    ("/accounts/login/", {"username": "new@example.com", "password": "peach-lab-2026!"}),
    ("/accounts/signup/", SIGNUP),
]


@skipIf(settings.DATABASE_ENABLED, "DB 없이 실행할 때의 테스트")
class WithoutDatabaseTests(SimpleTestCase):
    def visitors(self):
        """처음 온 사람, 예전 서비스의 로그인 쿠키가 남은 사람"""
        old = Client()
        old.cookies["sessionid"] = "a" * 32
        return [Client(), old]

    def test_no_database_is_configured(self):
        self.assertEqual(settings.DATABASES["default"]["ENGINE"], "django.db.backends.dummy")

    def test_public_pages_open(self):
        for client in self.visitors():
            for url in ["/health/", "/", "/market/us/serum/", "/accounts/login/"]:
                self.assertEqual(client.get(url).status_code, 200, url)
            self.assertContains(client.get("/accounts/signup/"), "회원 기능은 새 데이터베이스를")

    def test_member_pages_and_api_stay_closed(self):
        for client in self.visitors():
            for page in ["workspace", "lab", "report", "manage", "account"]:
                self.assertRedirects(client.get(f"/app/{page}"), "/accounts/login/")
            for url in ["/api/me/", "/api/projects/", "/api/projects/x/ai-runs/"]:
                self.assertEqual(client.get(url).status_code, 401, url)
                self.assertEqual(client.post(url, {}).status_code, 401, url)

    def test_submitting_never_logs_in(self):
        for url, data in SUBMITS:
            client = Client()
            response = client.post(url, data)
            self.assertContains(response, "회원 기능은", status_code=503)
            self.assertNotIn("sessionid", client.cookies)
            self.assertNotContains(response, data.get("email", "new@"), status_code=503)
            self.assertEqual(client.get("/api/me/").status_code, 401)

    def test_csrf_is_still_checked(self):
        for url, data in SUBMITS:
            self.assertEqual(Client(enforce_csrf_checks=True).post(url, data).status_code, 403)

    def test_check_database_fails(self):
        with self.assertRaises(CommandError):
            call_command("check_database")

    def test_admin_is_off(self):
        self.assertEqual(self.client.get("/admin/").status_code, 404)


class NotReadyApiTests(SimpleTestCase):
    def test_member_gets_503(self):
        for method in ["get", "post", "put", "patch", "delete"]:
            request = getattr(RequestFactory(), method)("/api/projects/")
            force_authenticate(request, user=User(email="a@example.com"))
            response = NotReadyView.as_view()(request)
            self.assertEqual(response.status_code, 503)
            self.assertIn("준비 중", str(response.data["detail"]))


class ComputeServerTests(SimpleTestCase):
    def reply(self, status, body):
        request = httpx.Request("GET", "http://backend")
        return patch(
            "ai_gateway.client.httpx.request",
            return_value=httpx.Response(status, json=body, request=request),
        )

    def test_sends_the_internal_key(self):
        with self.reply(200, {"status": "ok", "data_ready": False}) as call:
            self.assertFalse(read_status()["data_ready"])
            call_command("check_backend", verbosity=0, stdout=StringIO())
        self.assertEqual(
            call.call_args.kwargs["headers"], {"X-Internal-Key": settings.INTERNAL_API_KEY}
        )

    def test_check_backend_can_require_data(self):
        with self.reply(200, {"status": "ok", "data_ready": False}):
            with self.assertRaises(CommandError):
                call_command("check_backend", "--require-data")
        with self.reply(200, {"status": "ok", "data_ready": True}):
            call_command("check_backend", "--require-data", stdout=StringIO())

    def test_not_ready_is_an_error_and_the_question_is_not_logged(self):
        with (
            self.reply(503, {"detail": {"code": "not_ready"}}),
            self.assertLogs("ai_gateway.client", "ERROR") as logs,
            self.assertRaises(AiServerError),
        ):
            run_ai({"run_id": "1", "message": "비밀 질문"})
        self.assertNotIn("비밀 질문", "".join(logs.output))

    def test_check_backend_fails_when_disconnected(self):
        with (
            patch("ai_gateway.client.httpx.request", side_effect=httpx.ConnectError("x")),
            self.assertLogs("ai_gateway.client", "ERROR"),
            self.assertRaises(CommandError),
        ):
            call_command("check_backend")
