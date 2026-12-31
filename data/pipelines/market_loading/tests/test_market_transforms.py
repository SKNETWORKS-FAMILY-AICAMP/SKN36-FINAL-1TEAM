import pytest

from data.pipelines.market_loading import datasets, transforms

ORIGIN = {"source_id": "a" * 24, "source_row": 3}


def monthly(**values):
    return {
        "product_id": "1",
        "snapshot_key": "2026-11",
        "period_basis": "file_label",
        "currency": "EUR",
        "displayed_price_low": "10.00",
        "displayed_price_high": "12.00",
        "price_variant_count": 1,
        "price_basis": "newest_response",
        "period_units_sold": 0,
        "period_gmv_raw": "0",
        **ORIGIN,
        **values,
    }


def site(**values):
    return {
        "site_id": "s1",
        "business_number": "1234567890",
        "company_name": "가",
        "country": "KR",
        "registration_id": "1",
        "permit_date": "2020-01-01",
        "site_address": "서울특별시 중구",
        "retrieved_at": "2026-12-17",
        **ORIGIN,
        **values,
    }


def offer(**values):
    return {
        "company_name": "가",
        "business_number": "1234567890",
        "moq_native": "1000",
        "moq_conditions": None,
        "supported_forms_claim": None,
        "official_contact_url": None,
        "checked_at": "2026-12-23",
        **ORIGIN,
        **values,
    }


def test_past_month_price_is_empty_but_zero_sales_stay():
    now, past = transforms.product_months(
        [
            monthly(),
            monthly(
                snapshot_key="2026-03",
                period_basis="same_monthly_sales_as_labelled_folder",
                price_basis="request_day_price_not_of_this_month",
            ),
        ]
    )
    assert (now["price_low"], now["price_high"], now["price_variant_count"]) == (
        "10.00",
        "12.00",
        1,
    )
    assert (past["price_low"], past["price_high"], past["price_variant_count"]) == (None,) * 3
    assert (past["observed_month"], past["month_basis"]) == ("2026-03-01", "same_sales")
    assert past["units_sold"] == 0


def test_known_price_survives_a_later_empty_price():
    def row(price):
        return {
            "product_id": 7,
            "observed_month": "2026-11-01",
            "currency": "EUR",
            "price_low": price,
            "price_high": price,
            "price_variant_count": price and 1,
        }

    known = {(7, "2026-11-01"): ("EUR", 10, 12, 1)}
    kept, changed = transforms.keep_known_prices([row(None), row(9)], known)
    assert (kept["price_low"], kept["price_high"], kept["price_variant_count"]) == (10, 12, 1)
    assert changed["price_low"] == 9
    assert transforms.keep_known_prices([row(None)], {})[0]["price_low"] is None


def test_market_size_never_fills_display_value():
    record = {
        "country": "DE",
        "year": 2022,
        "market_scope": "all_cosmetics",
        "value_native": "17",
        "actual_or_estimate": None,
        "source_column": 2,
        **ORIGIN,
    }
    unit = {
        **record,
        "source_label": "백만달러",
        "verification_status": "PUBLISHER_LABEL_CONFLICTS_WITH_OWNER",
    }
    row = transforms.market_sizes([record], [unit])[0]
    assert (row["unit_status"], row["value_musd"]) == ("conflict", None)
    assert row["_source_code"] == "khiss_country_total"
    assert transforms.market_source({"market_scope": "합계", "country": "US"}) == "khiss_type_us"


def trade(amount_unit, weight_unit):
    flows = {
        f"{flow}_{kind}": "1"
        for flow in ("export", "import")
        for kind in ("amount_usd", "weight_kg")
    }
    return {
        "source_amount_unit": amount_unit,
        "source_weight_unit": weight_unit,
        "reporter_country": "KR",
        "country": "US",
        "month": "2026-11",
        "hs_code": "3304991000",
        "provisional": None,
        **flows,
        **ORIGIN,
    }


def test_trade_accepts_only_known_unit_pairs():
    rows = transforms.trade([trade("thousand_USD", "tonne"), trade("USD", "kg")])
    assert [r["source_unit"] for r in rows] == ["thousand_usd_tonne", "usd_kg"]
    for units in [("KRW", "kg"), ("USD", "tonne")]:
        with pytest.raises(ValueError):
            transforms.trade([trade(*units)])


def test_human_verified_type_is_kept():
    row = {"platform": "T", "external_product_id": "1", "product_type_code": "serum"}
    row["type_status"] = "auto"
    (kept,) = transforms.keep_verified_types([dict(row)], {("T", "1"): "cream"})
    assert (kept["product_type_code"], kept["type_status"]) == ("cream", "human_verified")
    assert transforms.keep_verified_types([dict(row)], {}) == [row]


def test_only_usable_reviews_are_loaded_without_text():
    review = {
        "review_key": "k",
        "product_ref": "p",
        "rating": 5,
        "review_date": "2026-12-01",
        "collected_at": None,
        "language_candidate": None,
        "text_length": 0,
        "low_rating_sample_only": False,
        "json_path": "$.pages.1.reviews",
        "analysis_status": transforms.USABLE_REVIEW,
        **ORIGIN,
    }
    rows = transforms.reviews(
        [review, {**review, "analysis_status": "review_required"}],
        [{"product_ref": "p", "product_id": "19"}],
    )
    assert [r["_product"] for r in rows] == ["19"]
    assert not any("text" in name and name != "text_length" for name in rows[0])


def test_company_name_comes_from_latest_registration():
    rows = transforms.manufacturers(
        [site(company_name="새 이름", permit_date="2026-01-30"), site(company_name="옛 이름")]
    )
    assert [r["company_name"] for r in rows] == ["새 이름"]


def test_certification_keeps_unlinked_site_and_empty_address():
    cert = {
        "certification_id": "c1",
        "raw_material_flag": "CGMP",
        "business_number": "1234567890",
        "company_name": "가",
        "site_address": "",
        "retrieved_at": "2026-12-17",
        **ORIGIN,
    }
    links = [
        {"certification_id": "c1", "site_id": "s1"},
        {"certification_id": "c2", "site_id": None},
    ]
    rows = transforms.certifications([cert, {**cert, "certification_id": "c2"}], links, [site()])
    assert [r["_site"] for r in rows] == [("1", "서울특별시 중구"), None]
    assert rows[0]["address_sigungu"] is None


def test_offer_with_name_only_match_is_not_linked():
    survey, name_only = transforms.offers(
        [offer(source_url="https://example.com")],
        [offer(business_number_basis="registry_name_only", moq_native=None)],
    )
    assert transforms.linkable(survey) and not transforms.linkable(name_only)
    assert (survey["moq_min"], name_only["moq_min"]) == (1000, None)


def test_radar_refuses_rows_without_mock_flag():
    with pytest.raises(ValueError):
        transforms.radar([{"is_mock": False}], [], [])


def test_changed_source_file_gets_a_new_key():
    old = {"source_id": "a" * 24, "sha256": "1" * 64}
    assert datasets.source_key(old) == "a" * 24 + "@" + "1" * 12
    assert datasets.source_key(old) != datasets.source_key({**old, "sha256": "2" * 64})
