"""시장 인텔리전스: 화면설계서의 수치와 문구가 그대로 나오는지 확인한다."""

from django.test import SimpleTestCase, TestCase
from market.analysis import analyze, money, percent, points
from market.catalog import COUNTRIES, PRODUCTS
from market.data import MARKETS


class AnalysisTests(SimpleTestCase):
    def test_numbers_match_the_design(self):
        result = analyze("US", "serum")
        self.assertEqual(result["interest_points"], "26점")
        self.assertEqual(result["export_total"], "6.82억 달러")
        self.assertEqual(result["export_forecast"], "1.26억 달러")
        self.assertIn("10월보다 2점 상승", result["interest_caption"])
        self.assertIn("약 9,869만 달러 → 약 1억 3,525만 달러 (+37.0%)", result["export_caption"])

    def test_recommends_fastest_growing_large_market(self):
        choice = analyze("US", "serum")["recommendation"]
        self.assertEqual(choice["alternative"]["name"], "영국 · 세럼")
        self.assertTrue(analyze("GB", "serum")["recommendation"]["same"])

    def test_formatting(self):
        self.assertEqual(money(79014), "7,901만 달러")
        self.assertEqual(percent(-2.2), "−2.2%")
        self.assertEqual(points(0.8), "1점 미만")

    def test_catalog_and_data_match(self):
        self.assertEqual(set(MARKETS), set(COUNTRIES))
        for market in MARKETS.values():
            self.assertEqual(set(market["interest"]), set(PRODUCTS))


class PageTests(TestCase):
    def test_canonical_uses_https_behind_cloudfront(self):
        headers = {"Host": "testserver", "X-Forwarded-Proto": "https"}
        response = self.client.get("/market/us/serum/", headers=headers)
        self.assertContains(response, "https://testserver/market/us/serum/")

    def test_every_market_page_opens(self):
        for country in COUNTRIES:
            for product in PRODUCTS:
                response = self.client.get(f"/market/{country.lower()}/{product}/")
                self.assertContains(
                    response, f"<h1>{COUNTRIES[country]} · {PRODUCTS[product]}</h1>"
                )

    def test_korea_has_no_export_forecast(self):
        response = self.client.get("/market/kr/serum/")
        self.assertContains(response, "예측 없음")
        self.assertNotContains(response, "월별 수출금액")

    def test_form_opens_result(self):
        response = self.client.get("/", {"country": "US", "product": "serum"})
        self.assertRedirects(response, "/market/us/serum/#result", fetch_redirect_response=False)
