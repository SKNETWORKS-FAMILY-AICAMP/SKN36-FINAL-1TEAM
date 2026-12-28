"""시장 지표(TL-06) 조회: 합성 자료로 확인하고, 실데이터는 DB 주소가 있을 때만 본다."""

import os
from datetime import date, timedelta

import psycopg
import pytest
from fastapi.testclient import TestClient

from backend.app.core.reference_db import DATABASE_URL_ENV
from backend.app.domains.market.api import create_app
from backend.app.domains.market.indicators import (
    BEAUTY_GROUP,
    MARKET_COUNTRIES,
    PRICE_RELIABILITY,
    SKINCARE_GROUP,
    add_months,
)
from backend.app.domains.market.source import ExportRows, IndicatorRows

URL = "/api/market/indicators"
EN, LOCAL = "trends/영어/a.csv", "trends/현지어/b.csv"
# 2025-09-07부터 2026-12-06까지. 마지막 주만 있는 12월은 끝나지 않은 달이다.
WEEKS = [(date(2025, 9, 7) + timedelta(days=7 * n)).isoformat() for n in range(66)]


def weekly(product: str, group: str, before: float, now: float) -> list[tuple]:
    return [
        ("JPN", product, f"{product} word", week, now if week >= "2026" else before, "index", group)
        + ("20",)
        for week in WEEKS
    ]


def make_exports() -> ExportRows:
    # 2025-09~2026-11. 2025년은 달마다 100, 2026년은 150
    months = [add_months("2025-09", n) for n in range(15)]
    return ExportRows(
        countries=[("JPN", "일본"), ("KOR", "한국"), ("USA", "미국")],
        actuals=[
            ("JPN", month, 150.0 if month >= "2026" else 100.0, "usd_k", "1") for month in months
        ]
        + [("USA", "2026-11", 30.0, "usd_k", "1")],
        forecasts=[],
        sources=[("1", "관세청", "출처: 관세청")],
    )


def review(product: str, topic: str, praise: int, complaint: int, status="사용 가능") -> tuple:
    dates = ("2025-04-07", "2026-03-15")
    return ("JPN", product, topic, praise, complaint, 188, 8, 37.2, status, *dates, "2")


def make_indicators(**change: list[tuple]) -> IndicatorRows:
    needs = [
        (code, "주름", "2023~2026", 27.0 if code == "JPN" else 9.0, "index", "20")
        for code in sorted(MARKET_COUNTRIES)
    ]
    rows = {
        "search_interest": weekly("serum", EN, 40, 60)
        + weekly("toner", EN, 50, 30)
        + weekly("serum", LOCAL, 10, 20),
        # 한국 값은 14개국 평균에 들어가지 않아야 한다.
        "needs": [*needs, ("KOR", "주름", "2023~2026", 100.0, "index", "20")],
        "shares": [
            ("JPN", "Makeup", "2026-11", 40.0, "%", BEAUTY_GROUP, "2"),
            ("JPN", "Skincare", "2026-11", 60.0, "%", BEAUTY_GROUP, "2"),
            ("JPN", "serum", "2026-11", 25.0, "%", SKINCARE_GROUP, "2"),
            ("JPN", "toner", "2026-11", 5.0, "%", SKINCARE_GROUP, "2"),
        ],
        "prices": [
            ("JPN", "cream", "JPY", None, None, None, 2, 2, "자료 부족", "2026-11", "2"),
            ("JPN", "serum", "JPY", 900.0, 1500.5, 2000.0, 8, 6, "사용 가능", "2026-11", "2"),
            ("JPN", "toner", "JPY", 700.0, 800.0, 900.0, 4, 1, "참고(상점 치우침)", "2026-11", "2"),
            ("USA", "serum", "USD", None, None, None, 0, 0, "자료 부족", "2026-11", "2"),
        ],
        "reviews": [
            review("serum", "배송·포장·판매자", 50, 9),
            review("serum", "보습", 14, 4),
            review("serum", "자극·트러블", 0, 6),
            review("serum", "흡수", 20, 5),
            review("toner", "보습", 10, 0, status="데이터 부족"),
        ],
        "sources": [
            ("1", "관세청", "출처: 관세청"),
            ("2", "FastMoss", "출처: FastMoss"),
            ("20", "Google Trends", "출처: Google Trends"),
        ],
    }
    return IndicatorRows(**(rows | change))


@pytest.fixture
def client() -> TestClient:
    return TestClient(create_app(make_exports(), make_indicators()))


def test_every_section_has_period_unit_and_source(client: TestClient) -> None:
    body = client.get(f"{URL}/JP").json()
    assert (body["country"], body["country_name"], body["product_type"]) == ("JPN", "일본", None)
    got = {
        name: (
            body[name]["status"],
            body[name]["unit"],
            body[name]["period_start"],
            body[name]["period_end"],
            [source["source_id"] for source in body[name]["sources"]],
        )
        for name in ("exports", "search_interest", "needs", "tiktok_share", "tiktok_price")
    }
    assert got == {
        "exports": ("available", "usd_k", "2025-09", "2026-11", ["1"]),
        "search_interest": ("available", "index", "2025-09", "2026-11", ["20"]),
        "needs": ("available", "index", "2023", "2026", ["20"]),
        "tiktok_share": ("available", "%", "2026-11", "2026-11", ["2"]),
        "tiktok_price": ("available", "JPY", "2026-11", "2026-11", ["2"]),
    }
    assert body["exports"]["sources"][0]["attribution"] == "출처: 관세청"


def test_export_growth(client: TestClient) -> None:
    exports = client.get(f"{URL}/JPN").json()["exports"]
    assert exports["recent_12m_total"] == 100 + 150 * 11
    assert exports["recent_3m_yoy_pct"] == 50.0
    assert exports["months"][0] == {"month": "2025-09", "value": 100.0, "yoy_pct": None}
    assert exports["months"][-1] == {"month": "2026-11", "value": 150.0, "yoy_pct": 50.0}


def test_short_export_history_is_not_filled(client: TestClient) -> None:
    exports = client.get(f"{URL}/US").json()["exports"]
    assert exports["status"] == "available"
    assert (exports["recent_12m_total"], exports["recent_3m_yoy_pct"]) == (None, None)


def test_zero_last_year_has_no_growth() -> None:
    rows = make_exports()
    zero = [(c, m, 0.0 if m < "2026" else v, u, s) for c, m, v, u, s in rows.actuals]
    app = create_app(ExportRows(rows.countries, zero, [], rows.sources), make_indicators())
    exports = TestClient(app).get(f"{URL}/JPN").json()["exports"]
    assert (exports["recent_3m_yoy_pct"], exports["months"][-1]["yoy_pct"]) == (None, None)


def test_search_interest_keeps_languages_apart(client: TestClient) -> None:
    groups = client.get(f"{URL}/JPN").json()["search_interest"]["groups"]
    got = [
        (g["keyword_language"], p["product_type"], p["rank"], p["recent_3m_avg"])
        + (p["yoy_change_points"],)
        for g in groups
        for p in g["products"]
    ]
    assert got == [
        ("en", "serum", 1, 60.0, 20.0),
        ("en", "toner", 2, 30.0, -20.0),
        ("local", "serum", 1, 20.0, 10.0),
    ]


def test_unfinished_month_is_left_out(client: TestClient) -> None:
    product = client.get(f"{URL}/JPN").json()["search_interest"]["groups"][0]["products"][0]
    assert WEEKS[-1] == "2026-12-06"
    assert product["months"][-1]["month"] == "2026-11"


def test_two_files_for_one_language_stop() -> None:
    rows = weekly("serum", EN, 1, 1) + weekly("toner", "trends/영어/c.csv", 1, 1)
    with pytest.raises(RuntimeError, match="묶음이 둘"):
        create_app(make_exports(), make_indicators(search_interest=rows))


def test_missing_month_empties_only_that_group() -> None:
    # 일본 토너의 2026-10만 비었다. 서버는 켜지고, 확인된 값만 남는다.
    toner = [row for row in weekly("toner", EN, 50, 30) if row[3][:7] != "2026-10"]
    rows = weekly("serum", EN, 40, 60) + toner + weekly("serum", LOCAL, 10, 20)
    usa = [("USA", *row[1:]) for row in weekly("serum", EN, 40, 60)]
    client = TestClient(create_app(make_exports(), make_indicators(search_interest=rows + usa)))
    interest = client.get(f"{URL}/JPN").json()["search_interest"]
    got = [
        (g["keyword_language"], p["product_type"], p["rank"], p["recent_3m_avg"])
        for g in interest["groups"]
        for p in g["products"]
    ]
    # 토너를 빼고 매긴 순위는 틀릴 수 있어 같은 묶음의 세럼 순위도 비운다.
    assert got == [
        ("en", "serum", None, 60.0),
        ("en", "toner", None, None),
        ("local", "serum", 1, 20.0),
    ]
    months = [month["month"] for month in interest["groups"][0]["products"][1]["months"]]
    assert "2026-10" not in months and months[-1] == "2026-11"
    other = client.get(f"{URL}/USA").json()["search_interest"]["groups"][0]["products"][0]
    assert other["rank"] == 1
    assert client.get("/api/market/exports/JPN").status_code == 200


def test_no_finished_month_is_unavailable() -> None:
    rows = [row for row in weekly("serum", EN, 40, 60) if row[3] == WEEKS[-1]]
    client = TestClient(create_app(make_exports(), make_indicators(search_interest=rows)))
    body = client.get(f"{URL}/JPN").json()
    assert (body["search_interest"]["status"], body["search_interest"]["groups"]) == (
        "unavailable",
        [],
    )
    assert body["exports"]["status"] == "available"


def test_product_without_finished_month_has_no_rank() -> None:
    toner = [row for row in weekly("toner", EN, 50, 30) if row[3] == WEEKS[-1]]
    rows = weekly("serum", EN, 40, 60) + toner
    client = TestClient(create_app(make_exports(), make_indicators(search_interest=rows)))
    interest = client.get(f"{URL}/JPN").json()["search_interest"]
    serum, empty = interest["groups"][0]["products"]
    assert (serum["rank"], serum["recent_3m_avg"], interest["period_end"]) == (
        None,
        60.0,
        "2026-11",
    )
    assert (empty["rank"], empty["recent_3m_avg"], empty["months"]) == (None, None, [])


def test_exports_say_cleanser_is_not_included(client: TestClient) -> None:
    whole = client.get(f"{URL}/JPN").json()["exports"]
    body = client.get(f"{URL}/JPN", params={"product_type": "클렌저"}).json()
    assert body["exports"] == whole
    assert whole["excluded_product_types"] == ["cleanser"]
    assert client.get(f"{URL}/KR").json()["exports"]["excluded_product_types"] == []


@pytest.mark.parametrize("params", [{}, {"product_type": "세럼"}])
def test_items_not_provided_are_listed(client: TestClient, params: dict[str, str]) -> None:
    items = client.get(f"{URL}/JPN", params=params).json()["not_provided"]
    assert [item["item"] for item in items] == [
        "tiktok_top_products",
        "overseas_prices",
    ]
    assert all(item["reason"] for item in items)


def test_price_bands_keep_reliability(client: TestClient) -> None:
    items = client.get(f"{URL}/JPN").json()["tiktok_price"]["items"]
    assert [(i["product_type"], i["reliability"], i["price_mid"]) for i in items] == [
        ("cream", "insufficient", None),
        ("serum", "usable", 1500.5),
        ("toner", "one_shop", 800.0),
    ]
    assert (items[1]["price_low"], items[1]["price_high"]) == (900.0, 2000.0)
    assert (items[1]["product_count"], items[1]["shop_count"]) == (8, 6)


def test_product_type_narrows_price_bands(client: TestClient) -> None:
    body = client.get(f"{URL}/JPN", params={"product_type": "크림"}).json()
    # 자료가 부족한 유형도 0이 아니라 빈 가격으로 남는다.
    assert [(i["product_type"], i["price_mid"]) for i in body["tiktok_price"]["items"]] == [
        ("cream", None)
    ]


@pytest.mark.parametrize("country", ["US", "KR"])
def test_country_without_any_price_is_unavailable(client: TestClient, country: str) -> None:
    price = client.get(f"{URL}/{country}").json()["tiktok_price"]
    assert (price["status"], price["unit"], price["items"]) == ("unavailable", None, [])


@pytest.mark.parametrize(
    ("column", "value", "message"), [(8, "새 상태", "가격대 상태"), (2, "USD", "단위가 섞여")]
)
def test_wrong_price_rows_stop(column: int, value: str, message: str) -> None:
    rows = make_indicators().prices
    wrong = [*rows[1][:column], value, *rows[1][column + 1 :]]
    with pytest.raises(RuntimeError, match=message):
        create_app(make_exports(), make_indicators(prices=[rows[0], tuple(wrong), *rows[2:]]))


def test_reviews_give_product_topics_in_order(client: TestClient) -> None:
    reviews = client.get(f"{URL}/JPN").json()["reviews"]
    assert (reviews["period_start"], reviews["period_end"]) == ("2025-04-07", "2026-03-15")
    serum, toner = reviews["items"]
    # 배송 주제와 언급이 5건보다 적은 주제는 나오지 않는다.
    assert [(t["topic"], t["share_pct"]) for t in serum["praise"]] == [
        ("흡수", 10.6),
        ("보습", 7.4),
    ]
    assert [(t["topic"], t["text_count"]) for t in serum["complaint"]] == [
        ("자극·트러블", 6),
        ("흡수", 5),
    ]
    assert (toner["reliability"], toner["praise"]) == ("insufficient", [])


def test_review_share_is_rounded_like_the_summary_file() -> None:
    row = (*review("serum", "보습", 9, 0)[:5], 80, *review("serum", "보습", 9, 0)[6:])
    client = TestClient(create_app(make_exports(), make_indicators(reviews=[row])))
    item = client.get(f"{URL}/JPN").json()["reviews"]["items"][0]
    assert item["praise"][0]["share_pct"] == 11.3


def test_product_type_narrows_reviews(client: TestClient) -> None:
    body = client.get(f"{URL}/JPN", params={"product_type": "토너"}).json()
    assert [item["product_type"] for item in body["reviews"]["items"]] == ["toner"]


def test_missing_reviews_are_reported_not_filled(client: TestClient) -> None:
    reviews = client.get(f"{URL}/US").json()["reviews"]
    assert (reviews["status"], reviews["items"]) == ("unavailable", [])


@pytest.mark.parametrize(
    ("column", "value", "message"), [(8, "새 상태", "리뷰 상태"), (5, 100, "글 수가 주제마다")]
)
def test_wrong_review_rows_stop(column: int, value: object, message: str) -> None:
    rows = make_indicators().reviews
    wrong = (*rows[1][:column], value, *rows[1][column + 1 :])
    with pytest.raises(RuntimeError, match=message):
        create_app(make_exports(), make_indicators(reviews=[rows[0], wrong, *rows[2:]]))


def test_need_ratio_uses_14_countries_without_korea(client: TestClient) -> None:
    average = (27 + 9 * 13) / 14
    need = client.get(f"{URL}/JPN").json()["needs"]["items"][0]
    assert need == {"need": "주름", "value": 27.0, "ratio_to_average": round(27 / average, 2)}
    korea = client.get(f"{URL}/KR").json()["needs"]["items"][0]
    assert korea["ratio_to_average"] == round(100 / average, 2)


def test_need_ratio_is_empty_when_a_country_is_missing() -> None:
    needs = [row for row in make_indicators().needs if row[0] != "USA"]
    client = TestClient(create_app(make_exports(), make_indicators(needs=needs)))
    assert client.get(f"{URL}/JPN").json()["needs"]["items"][0]["ratio_to_average"] is None


@pytest.mark.parametrize("name", ["세럼", "serum", "Serum"])
def test_product_type_narrows_only_product_data(client: TestClient, name: str) -> None:
    whole = client.get(f"{URL}/JPN").json()
    body = client.get(f"{URL}/JPN", params={"product_type": name}).json()
    assert body["product_type"] == "serum"
    assert [
        [p["product_type"] for p in g["products"]] for g in body["search_interest"]["groups"]
    ] == [["serum"], ["serum"]]
    share = body["tiktok_share"]
    assert share["skincare_top50_product_types"] == [{"name": "serum", "share_pct": 25.0}]
    assert share["beauty_top10_categories"] == whole["tiktok_share"]["beauty_top10_categories"]
    assert (body["exports"], body["needs"]) == (whole["exports"], whole["needs"])
    # 좁힌 뒤에도 전체 응답은 그대로다(미리 만든 값을 고치지 않는다).
    assert client.get(f"{URL}/JPN").json() == whole


def test_rank_is_kept_after_narrowing(client: TestClient) -> None:
    body = client.get(f"{URL}/JPN", params={"product_type": "토너"}).json()
    assert body["search_interest"]["groups"][0]["products"][0]["rank"] == 2


def test_missing_data_is_unavailable(client: TestClient) -> None:
    body = client.get(f"{URL}/KR").json()
    assert [body[n]["status"] for n in ("exports", "search_interest", "needs", "tiktok_share")] == [
        "unavailable",
        "unavailable",
        "available",
        "unavailable",
    ]
    assert (body["exports"]["months"], body["exports"]["sources"]) == ([], [])


@pytest.mark.parametrize(
    ("path", "status"),
    [("CN", 404), ("CHN", 404), ("J1", 422), ("JP?product_type=선크림", 422)],
)
def test_wrong_request(client: TestClient, path: str, status: int) -> None:
    assert client.get(f"{URL}/{path}").status_code == status


# API와 따로 DB에서 바로 계산해 대조한다. 새 달을 적재해도 맞도록 기준월은 DB에서 구한다.
# 검색 관심도의 기준월은 마지막 주의 다음 주가 속한 달의 앞 달(= 끝난 마지막 달)이다.
CHECK_SQL = """
    WITH ends AS (
        SELECT to_date(max(period) FILTER (WHERE metric = 'export_value'), 'YYYY-MM') AS e,
               date_trunc('month', max(period) FILTER (WHERE metric = 'search_interest')::date
                          + 7) - interval '1 month' AS s
        FROM market_indicators WHERE model_version IS NULL
    ), m AS (
        SELECT to_char(e, 'YYYY-MM') AS e0, to_char(e - interval '2 months', 'YYYY-MM') AS e2,
               to_char(e - interval '11 months', 'YYYY-MM') AS e11,
               to_char(e - interval '12 months', 'YYYY-MM') AS e12,
               to_char(e - interval '14 months', 'YYYY-MM') AS e14,
               to_char(s, 'YYYY-MM') AS s0, to_char(s - interval '2 months', 'YYYY-MM') AS s2
        FROM ends
    )
    SELECT 'export', country_code, '', '',
           (sum(value) FILTER (WHERE period BETWEEN e11 AND e0))::float8
    FROM market_indicators, m
    WHERE metric = 'export_value' AND model_version IS NULL GROUP BY 2
    UNION ALL
    SELECT 'growth', country_code, '', '',
           ((sum(value) FILTER (WHERE period BETWEEN e2 AND e0)
             / sum(value) FILTER (WHERE period BETWEEN e14 AND e12) - 1) * 100)::float8
    FROM market_indicators, m
    WHERE metric = 'export_value' AND model_version IS NULL GROUP BY 2
    UNION ALL
    SELECT 'search', country_code, dimension, grp, avg(month_avg)::float8 FROM (
        SELECT country_code, dimension, split_part(compare_group, '/', 2) AS grp,
               left(period, 7) AS month, avg(value) AS month_avg
        FROM market_indicators, m
        WHERE metric = 'search_interest' AND left(period, 7) BETWEEN s2 AND s0
        GROUP BY 1, 2, 3, 4) monthly
    GROUP BY 2, 3, 4
    UNION ALL
    SELECT 'need', country_code, dimension, '', (value / avg(value)
           FILTER (WHERE country_code <> 'KOR') OVER (PARTITION BY dimension))::float8
    FROM market_indicators WHERE metric = 'need_interest'
    UNION ALL
    SELECT 'share', country_code, dimension, '', value::float8
    FROM market_indicators WHERE metric = 'category_share'
    UNION ALL
    SELECT 'price ' || band, country_code, product_type, currency || ' ' || status, value::float8
    FROM price_bands, LATERAL (VALUES ('low', price_low), ('mid', price_mid), ('high', price_high))
         AS bands(band, value)
"""


def test_real_data_matches_direct_sql() -> None:
    if not os.environ.get(DATABASE_URL_ENV):
        pytest.skip(f"{DATABASE_URL_ENV}가 있을 때만")
    with psycopg.connect(os.environ[DATABASE_URL_ENV], connect_timeout=5) as conn:
        expected = {row[:4]: row[4] for row in conn.execute(CHECK_SQL)}
    client = TestClient(create_app())
    actual = {}
    for code in [*MARKET_COUNTRIES, "KOR"]:
        body = client.get(f"{URL}/{code}").json()
        if body["exports"]["status"] == "available":
            actual["export", code, "", ""] = body["exports"]["recent_12m_total"]
            actual["growth", code, "", ""] = body["exports"]["recent_3m_yoy_pct"]
        for group in body["search_interest"]["groups"]:
            name = {"en": "영어", "local": "현지어"}[group["keyword_language"]]
            for product in group["products"]:
                key = ("search", code, product["product_type"], name)
                actual[key] = product["recent_3m_avg"]
        for need in body["needs"]["items"]:
            actual["need", code, need["need"], ""] = need["ratio_to_average"]
        share = body["tiktok_share"]
        for item in share["beauty_top10_categories"] + share["skincare_top50_product_types"]:
            actual["share", code, item["name"], ""] = item["share_pct"]
        price = body["tiktok_price"]
        statuses = {value: name for name, value in PRICE_RELIABILITY.items()}
        for item in price["items"]:
            for band in ("low", "mid", "high"):
                key = f"{price['unit']} {statuses[item['reliability']]}"
                actual[f"price {band}", code, item["product_type"], key] = item[f"price_{band}"]
    assert actual.keys() == expected.keys()
    for key, value in expected.items():
        assert actual[key] == pytest.approx(value, abs=0.051), key
