"""시장 인텔리전스: 자료가 없어도 화면 틀이 열리고, 없는 수치를 지어내지 않는다."""

import re

from django.template.loader import render_to_string
from django.test import SimpleTestCase
from market.analysis import MAP_POSITIONS, chart, money, nice_top, percent, points
from market.catalog import COUNTRIES, PRODUCTS


class FormatTests(SimpleTestCase):
    def test_formatting(self):
        self.assertEqual(money(79014), "7,901만 달러")
        self.assertEqual(percent(-2.2), "−2.2%")
        self.assertEqual(points(0.8), "1점 미만")

    def test_chart_draws_given_values(self):
        values = [10, 20, 30]
        drawn = chart(["1월", "2월", "3월"], values, [], nice_top(values), str, ["a", "b", "c"])
        html = render_to_string("market/_chart.html", {"chart": drawn, "id": "x", "label": "시험"})
        self.assertIn("시험: 1월 a, 2월 b, 3월 c", html)

    def test_every_country_is_on_the_map(self):
        self.assertEqual(set(MAP_POSITIONS), set(COUNTRIES))


class PageTests(SimpleTestCase):
    def test_every_market_page_opens_without_numbers(self):
        for country in COUNTRIES:
            for product in PRODUCTS:
                response = self.client.get(f"/market/{country.lower()}/{product}/")
                self.assertContains(
                    response, f"<h1>{COUNTRIES[country]} · {PRODUCTS[product]}</h1>"
                )
                self.assertContains(response, "연동 준비 중")
                text = re.sub(r"<[^>]*>", " ", response.content.decode())
                text = text.replace("100점", "")  # 점수 척도를 설명하는 문구
                self.assertIsNone(re.search(r"\d[\d,.]*\s*(억|만 달러|%|점\b)", text))

    def test_empty_result_is_not_indexed(self):
        self.assertContains(self.client.get("/market/us/serum/"), 'content="noindex"')
        self.assertNotContains(self.client.get("/"), "noindex")

    def test_unknown_market_is_404(self):
        for path in ["zz/serum", "JP/serum", "jp/none", "jp/cleanser"]:
            self.assertEqual(self.client.get(f"/market/{path}/").status_code, 404)

    def test_canonical_uses_https_behind_cloudfront(self):
        headers = {"Host": "testserver", "X-Forwarded-Proto": "https"}
        response = self.client.get("/market/us/serum/", headers=headers)
        self.assertContains(response, "https://testserver/market/us/serum/")

    def test_form_opens_result(self):
        response = self.client.get("/", {"country": "US", "product": "serum"})
        self.assertRedirects(response, "/market/us/serum/#result", fetch_redirect_response=False)
