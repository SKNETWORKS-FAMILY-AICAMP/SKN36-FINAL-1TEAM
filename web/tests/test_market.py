"""시장 인텔리전스: 시장 API가 준 값이 화면에 그대로 나오고, 못 받으면 안내가 나오는지 확인한다."""

import threading
import time
from unittest.mock import patch

import httpx
from ai_gateway.client import AiServerError, read_reference
from django.core.cache import cache
from django.test import SimpleTestCase, TestCase, override_settings
from market.analysis import (
    MAP_POSITIONS,
    PRODUCT_COLORS,
    RANK_COLORS,
    analyze,
    dashboard,
    money,
    money_full,
    percent,
    points,
    span_text,
)
from market.catalog import COUNTRIES, COUNTRY_ISO3, PRODUCTS
from market.source import FAILED_KEY, TOP_COUNTRIES, MarketUnavailable, load_market

from .market_api import EXPORTS, MarketApiMixin, overview


class AnalysisTests(MarketApiMixin, SimpleTestCase):
    def test_numbers_come_from_the_api(self):
        result = analyze(load_market(), "US", "serum")
        self.assertEqual(result["interest_points"], "26점")
        self.assertEqual(result["export_total"], "6.82억 달러")
        self.assertEqual(result["export_forecast"], "1.26억 달러")
        self.assertIn("26년 11월 26점 · 10월보다 2점 상승", result["interest_caption"])
        self.assertIn("약 9,869만 달러 → 약 1억 3,525만 달러 (+37.0%)", result["export_caption"])
        labels = [point["label"] for point in result["export_chart"]["points"]]
        self.assertEqual(labels[0], "6월")
        self.assertEqual(labels[-3:], ["12월", "1월", "2월"])

    def test_forecast_range_is_shown_with_its_notice(self):
        text = analyze(load_market(), "JP", "serum")["export_range"]
        self.assertIn("12월 2,913만~5,099만 달러, 1월", text)
        self.assertIn("확률은 확인되지 않았습니다", text)

    def test_local_keywords_are_preferred(self):
        self.assertEqual(load_market().markets["JP"].keyword_language, "현지어")
        us = load_market().markets["US"]
        self.assertEqual((us.keyword_language, us.interest["serum"].keyword), ("영어", "serum-en"))

    def test_recommends_fastest_growing_large_market(self):
        data = load_market()
        choice = analyze(data, "US", "serum")["recommendation"]
        self.assertEqual(choice["alternative"]["name"], "영국 · 세럼")
        self.assertTrue(analyze(data, "GB", "serum")["recommendation"]["same"])

    def test_all_growth_negative_draws_no_bars(self):
        for item in self.found["comparison"]["exports"]["countries"]:
            item["recent_3m_yoy_pct"] = -5.0
        rows = analyze(load_market(), "US", "serum")["growth"]
        self.assertEqual({row["width"] for row in rows}, {"0.0"})

    def test_first_month_without_exports_has_no_percent(self):
        months = self.found["comparison"]["exports"]["countries"][0]["months"]
        months[0]["value"] = 0
        caption = analyze(load_market(), "US", "serum")["export_caption"]
        self.assertIn("약 0만 달러 → 약 1억 3,525만 달러 · 앞으로", caption)

    def test_forecast_above_actuals_stays_inside_the_chart(self):
        for row in self.found["countries"]["US"]["exports"]["rows"][-3:]:
            row.update(pred=900000, pred_high=900000)
        chart = analyze(load_market(), "US", "serum")["export_chart"]
        self.assertGreaterEqual(min(float(point["y"]) for point in chart["points"]), 40)

    def test_dashboard_totals(self):
        market = dashboard(load_market())
        self.assertEqual(
            [item["code"] for item in market["top_exports"]], ["US", "JP", "GB", "VN", "TH"]
        )
        self.assertEqual(market["total"]["growth"], "+47.3%")
        self.assertEqual(market["periods"]["interest_recent"], "26년 9~11월")
        self.assertEqual(market["sources"], ["출처: 관세청", "출처: Google Trends"])
        self.assertEqual({item["code"] for item in market["countries"]}, set(COUNTRIES))

    def test_every_country_and_product_has_its_display_values(self):
        """나라나 제품을 더할 때 지도 위치, 색, 코드 하나를 빠뜨리지 않게 한다."""
        self.assertEqual(set(MAP_POSITIONS), set(COUNTRIES))
        self.assertEqual(set(COUNTRY_ISO3), set(COUNTRIES))
        self.assertEqual(set(PRODUCT_COLORS), set(PRODUCTS))
        self.assertEqual(len(RANK_COLORS), TOP_COUNTRIES)

    def test_formatting(self):
        self.assertEqual(money(79014), "7,901만 달러")
        self.assertEqual(money_full(0), "0만 달러")
        self.assertEqual(money_full(1000000), "10억 달러")
        self.assertEqual(percent(-2.2), "−2.2%")
        self.assertEqual(points(0.8), "1점 미만")
        self.assertEqual(span_text(["2025-12", "2026-05"]), "25년 12월~26년 5월")


class SourceTests(MarketApiMixin, SimpleTestCase):
    def test_api_is_read_once_while_cached(self):
        load_market()
        load_market()
        self.assertEqual(self.read.call_count, 1)

    def test_visitors_together_read_the_api_once(self):
        def slow(path):
            time.sleep(0.2)
            return self.found

        self.read.side_effect = slow
        found = []
        visitors = [
            threading.Thread(target=lambda: found.append(load_market().total_growth))
            for _ in range(8)
        ]
        for visitor in visitors:
            visitor.start()
        for visitor in visitors:
            visitor.join()
        self.assertEqual(found, [47.3] * 8)
        self.assertEqual(self.read.call_count, 1)

    def test_failure_is_remembered_only_briefly(self):
        self.read.side_effect = AiServerError
        for _ in range(3):
            with self.assertRaises(MarketUnavailable):
                load_market()
        self.assertEqual(self.read.call_count, 1)
        self.read.side_effect = lambda path: self.found
        cache.delete(FAILED_KEY)  # 시간이 지난 것과 같다.
        self.assertAlmostEqual(load_market().export_totals["US"], sum(EXPORTS["US"][0]))

    def test_forecast_not_following_actuals_is_left_out(self):
        def skipped_month(rows):
            rows[-3]["month"] = "2027-03"

        broken = {
            "이어지지 않는 달": skipped_month,
            "두 달뿐": lambda rows: rows.pop(),
            "달마다 다른 예측": lambda rows: rows[-1].update(pred=rows[-1]["pred"] + 1),
        }
        for name, change in broken.items():
            with self.subTest(name), self.assertLogs("market.source", "WARNING"):
                cache.clear()
                self.found = overview()
                change(self.found["countries"]["US"]["exports"]["rows"])
                market = load_market().markets["US"]
                self.assertEqual(market.forecast, [])
                self.assertEqual(market.exports, EXPORTS["US"][0])

    def test_incomplete_data_is_not_filled(self):
        def no_rank(found):
            search = found["countries"]["JP"]["indicators"]["search_interest"]
            search["groups"][1]["products"][0]["rank"] = None

        def missing_product(found):
            found["countries"]["JP"]["indicators"]["search_interest"]["groups"][1]["products"].pop()

        def different_months(found):
            months = found["comparison"]["exports"]["countries"][0]["months"]
            months[-1]["month"] = "2026-12"

        def skipped_month(found):
            for country in found["comparison"]["exports"]["countries"]:
                country["months"][0]["month"] = "2026-05"

        def exports(found):
            return found["comparison"]["exports"]

        def serum(found):
            return found["countries"]["US"]["indicators"]["search_interest"]["groups"][0][
                "products"
            ][0]

        def forecast(found):
            return found["countries"]["US"]["exports"]

        broken = {
            "검색 순위 없음": no_rank,
            "모든 나라에서 빠진 달": skipped_month,
            "비교에서 빠진 나라": lambda f: exports(f)["countries"].pop(0),
            "빈 수출액": lambda f: exports(f)["countries"][0]["months"][-1].update(value=None),
            "글자로 온 수출액": lambda f: exports(f)["countries"][0]["months"][-1].update(
                value="1"
            ),
            "모르는 제외 유형": lambda f: exports(f).update(excluded_product_types=["mask"]),
            "빈 검색 관심도": lambda f: serum(f)["months"][-1].update(value=None),
            "빈 검색 관심도 평균": lambda f: serum(f).update(recent_3m_avg=None),
            "예측의 다른 단위": lambda f: forecast(f).update(unit="usd"),
            "글자로 온 예측": lambda f: forecast(f)["rows"][-1].update(pred="1"),
            "음수 수출액": lambda f: exports(f)["countries"][0]["months"][-1].update(value=-1),
            "100점을 넘는 검색 관심도": lambda f: serum(f)["months"][-1].update(value=101),
            "네 제품에 없는 5위": lambda f: serum(f).update(rank=5),
            "예측보다 높은 하한": lambda f: forecast(f)["rows"][-1].update(pred_low=10**9),
            "예측보다 낮은 상한": lambda f: forecast(f)["rows"][-1].update(pred_high=0),
            "다른 나라의 지표": lambda f: f["countries"]["JP"]["indicators"].update(country="USA"),
            "다른 나라의 예측": lambda f: f["countries"]["JP"]["exports"].update(country="USA"),
            "제품 유형 없음": missing_product,
            "나라마다 다른 기간": different_months,
            "빈 달": lambda f: f["comparison"]["exports"]["countries"][0]["months"].pop(),
            "증감률 없음": lambda f: f["comparison"]["exports"]["countries"][0].update(
                recent_3m_yoy_pct=None
            ),
            "전체 증감률 없음": lambda f: f["comparison"]["exports"]["total"].update(
                recent_3m_yoy_pct=None
            ),
            "다른 단위": lambda f: f["comparison"]["exports"].update(unit="usd"),
            "없는 칸": lambda f: f["countries"]["JP"]["indicators"].pop("needs"),
        }
        for name, change in broken.items():
            with self.subTest(name), self.assertLogs("market.source", "ERROR"):
                cache.clear()
                self.found = overview()
                change(self.found)
                with self.assertRaises(MarketUnavailable):
                    load_market()


class PageTests(MarketApiMixin, TestCase):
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

    def test_missing_forecast_keeps_actuals(self):
        self.found["countries"]["US"]["exports"]["rows"] = []
        response = self.client.get("/market/us/serum/")
        self.assertContains(response, "6.82억 달러")
        self.assertContains(response, "수출 예측은 준비 중이에요.")
        self.assertNotContains(response, "예상 범위")

    def test_cleanser_is_not_in_the_export_amount(self):
        notice = "이 금액에 클렌저 수출은 들어 있지 않아요."
        self.assertContains(self.client.get("/market/us/cleanser/"), notice)
        self.assertNotContains(self.client.get("/market/us/serum/"), notice)

    def test_skin_needs_are_shown(self):
        response = self.client.get("/market/jp/serum/")
        self.assertContains(response, "주름 2.2배 · 미백 1.5배 · 여드름 1.4배 (2023~2026년")
        self.assertNotContains(response, "미연동")

    def test_unavailable_market_shows_notice_without_numbers(self):
        self.read.side_effect = AiServerError
        for url, status in (("/", 200), ("/market/us/serum/", 503)):
            response = self.client.get(url)
            self.assertContains(response, "시장 자료를 불러오지 못했어요", status_code=status)
            self.assertNotContains(response, "달러</strong>", status_code=status)

    def test_form_opens_result(self):
        response = self.client.get("/", {"country": "US", "product": "serum"})
        self.assertRedirects(response, "/market/us/serum/#result", fetch_redirect_response=False)


@override_settings(AI_SERVER_URL="http://ai", INTERNAL_API_KEY="test-key")
class ClientTests(SimpleTestCase):
    def read(self, answer):
        with patch("httpx.HTTPTransport.handle_request", side_effect=answer) as send:
            return read_reference("/a"), send

    def test_sends_the_internal_key(self):
        found, send = self.read(lambda request: httpx.Response(200, json={"at": request.url.path}))
        self.assertEqual(found, {"at": "/a"})
        self.assertEqual(send.call_args.args[0].headers["X-Internal-Key"], "test-key")

    def test_any_failure_stops(self):
        def refuse(request):
            raise httpx.ConnectError("x", request=request)

        answers = {
            "연결 실패": refuse,
            "DB 없는 서버": lambda request: httpx.Response(503),
            "JSON이 아님": lambda request: httpx.Response(200, text="<html>"),
        }
        for name, answer in answers.items():
            with self.subTest(name), self.assertLogs("ai_gateway.client", "ERROR"):
                with self.assertRaises(AiServerError):
                    self.read(answer)
