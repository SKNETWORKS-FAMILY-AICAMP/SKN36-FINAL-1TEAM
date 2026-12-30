"""화면 권한: 비회원은 시장 인텔리전스만, 회원은 전체.

DB를 켰을 때의 로그인 규칙이다. 메모리 SQLite로만 실행한다 (web/README.md의 테스트).
"""

from unittest import skipUnless

from django.conf import settings
from django.contrib.auth import get_user_model
from django.test import Client, TestCase

User = get_user_model()
PASSWORD = "peach-lab-2026!"
MEMBER_PAGES = ["workspace", "lab", "report", "manage", "account"]
MEMBER_MENU = ["성분 랩실", "기획서 작성", "워크스페이스", "결과물 관리"]

needs_database = skipUnless(settings.DATABASE_ENABLED, "DB를 켰을 때의 테스트")


@needs_database
class GuestTests(TestCase):
    def test_sees_only_market(self):
        for url in ["/", "/market/jp/serum/"]:
            response = self.client.get(url)
            self.assertContains(response, "시장 인텔리전스")
            for menu in MEMBER_MENU:
                self.assertNotContains(response, f">{menu}</a>")

    def test_member_pages_go_to_login(self):
        for page in MEMBER_PAGES:
            self.assertRedirects(self.client.get(f"/app/{page}"), "/accounts/login/")

    def test_api_returns_401(self):
        for url in ["/api/me/", "/api/projects/"]:
            self.assertEqual(self.client.get(url).status_code, 401)

    def test_unknown_market_is_404(self):
        for url in ["/market/zz/serum/", "/market/JP/serum/", "/market/jp/none/"]:
            self.assertEqual(self.client.get(url).status_code, 404)


@needs_database
class LoginTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user("Peach@Example.com", PASSWORD, name="복숭아")

    def login(self, email="peach@example.com", password=PASSWORD, query=""):
        return self.client.post(
            f"/accounts/login/{query}", {"username": email, "password": password}
        )

    def assertWorkspace(self, response):
        self.assertRedirects(response, "/app/workspace", fetch_redirect_response=False)

    def test_first_screen_is_always_workspace(self):
        self.assertWorkspace(self.login())
        self.client.logout()
        self.assertWorkspace(self.login(query="?next=/app/lab"))
        self.assertWorkspace(self.client.get("/accounts/login/"))
        self.assertWorkspace(self.client.get("/accounts/signup/"))

    def test_email_ignores_case(self):
        self.assertWorkspace(self.login(email="PEACH@example.COM"))

    def test_wrong_password_fails(self):
        self.assertEqual(self.login(password="wrong").status_code, 200)
        self.assertNotIn("_auth_user_id", self.client.session)

    def test_member_sees_everything(self):
        self.client.force_login(self.user)
        home = self.client.get("/")
        for menu in MEMBER_MENU:
            self.assertContains(home, f">{menu}</a>")
        for page in MEMBER_PAGES:
            self.assertEqual(self.client.get(f"/app/{page}").status_code, 200)

    def test_logout_ends_session(self):
        self.client.force_login(self.user)
        self.assertEqual(self.client.get("/accounts/logout/").status_code, 405)
        self.assertRedirects(self.client.post("/accounts/logout/"), "/")
        self.assertEqual(self.client.get("/api/me/").status_code, 401)

    def test_csrf_is_required(self):
        client = Client(enforce_csrf_checks=True)
        client.force_login(self.user)
        self.assertEqual(client.post("/api/projects/", {}).status_code, 403)


@needs_database
class SignupTests(TestCase):
    data = {
        "name": "복숭아",
        "email": "New@Example.com",
        "stage": "planning",
        "password1": PASSWORD,
        "password2": PASSWORD,
    }

    def test_signup_logs_in_and_hashes_password(self):
        response = self.client.post("/accounts/signup/", self.data)
        self.assertRedirects(response, "/app/workspace", fetch_redirect_response=False)
        user = User.objects.get(email="new@example.com")
        self.assertNotEqual(user.password, PASSWORD)
        self.assertTrue(user.check_password(PASSWORD))
        self.assertEqual(self.client.get("/api/me/").json()["name"], "복숭아")

    def test_duplicate_email_is_rejected(self):
        User.objects.create_user("new@example.com", PASSWORD, name="기존")
        self.assertContains(self.client.post("/accounts/signup/", self.data), "이미 가입한 이메일")
        self.assertEqual(User.objects.count(), 1)
