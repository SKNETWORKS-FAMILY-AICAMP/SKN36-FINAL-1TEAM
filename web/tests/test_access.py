"""화면 권한: 비회원은 시장 인텔리전스만, 회원은 전체."""

from django.contrib.auth import get_user_model
from django.test import Client, TestCase

from .market_api import MarketApiMixin

User = get_user_model()
PASSWORD = "peach-lab-2026!"
MEMBER_PAGES = ["workspace", "lab", "report", "manage", "account"]
MEMBER_MENU = ["성분 랩실", "기획서 작성", "워크스페이스", "결과물 관리"]


class GuestTests(MarketApiMixin, TestCase):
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


class SignupTests(TestCase):
    data = {
        "name": "복숭아",
        "email": "New@Example.com",
        "business_stage": "제품 개발 중",
        "password1": PASSWORD,
        "password2": PASSWORD,
    }

    def test_form_shows_korean_choices(self):
        page = self.client.get("/accounts/signup/")
        self.assertContains(page, '<option value="제품 개발 중">제품 개발 중</option>', html=True)
        self.assertContains(page, '<option value="JPN">일본</option>', html=True)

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

    def test_profile_api_keeps_names_and_db_uses_erd_values(self):
        user = User.objects.create_user("me@example.com", PASSWORD, name="나")
        self.client.force_login(user)
        change = {"brand": "피치", "export_country": "JP", "stage": "operating"}
        response = self.client.patch("/api/me/", change, "application/json")
        self.assertEqual(
            response.json(),
            {"id": str(user.pk), "email": "me@example.com", "name": "나", **change},
        )
        user.refresh_from_db()
        self.assertEqual(
            (user.brand_name, user.interest_countries, user.business_stage),
            ("피치", "JPN", "브랜드 운영 중"),
        )
        for bad in [{"export_country": "JPN"}, {"stage": "예비 창업"}]:
            response = self.client.patch("/api/me/", bad, "application/json")
            self.assertEqual(response.status_code, 400)
        response = self.client.patch("/api/me/", {"export_country": ""}, "application/json")
        self.assertEqual(response.json()["export_country"], "")
