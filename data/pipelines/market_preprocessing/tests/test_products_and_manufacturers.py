"""Rules that decide which listings, prices, months and factories are kept."""

import json
from decimal import Decimal

import pytest

from data.pipelines.market_preprocessing import run_pipeline
from data.pipelines.market_preprocessing.common.normalization import (
    business_number,
    displayed_price,
    displayed_price_ends,
)
from data.pipelines.market_preprocessing.common.quality import load_rows
from data.pipelines.market_preprocessing.run_pipeline import execute, succeeded


@pytest.fixture(autouse=True)
def no_database(monkeypatch):
    monkeypatch.delenv("FITCH_DATABASE_URL", raising=False)


def listing(product_id="1729385239712345678", **changes):
    row = {
        "product_id": product_id,
        "region": "US",
        "title": "Vitamin C Serum 30ml",
        "category": {"l3": {"name": "Serums & Essences"}},
        "currency_code": "USD",
        "price_display": "$10.00",
        "floor_price": 10,
        "period_units_sold": 5,
        "period_gmv": 50,
        "shop": {"shop_id": "7495123456789012345"},
    }
    return row | changes


def write_listings(root, folder, rows, name="USA_1.json"):
    path = root / "fastmoss" / folder / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(rows), encoding="utf-8")


def run_products(tmp_path, only="price_bands"):
    return execute([tmp_path / "raw"], tmp_path / "out", only=[only])


def reasons(run):
    return [r["reason"] for r in run.quarantine]


@pytest.mark.parametrize(
    "title, category, kept",
    [
        ("Augenserum mit Hyaluron", "Serums & Essences", True),
        ("Kem dưỡng ẩm", "Moisturizers & Mists", True),
        ("Toner Pads 60 pcs", "Toners", False),
        ("TONER BADAN WHITENING AHA", "Toners", False),
        ("Crème apaisante pour varices 50 g", "Moisturizers & Mists", False),
        ("Kojic Acid Toner for Face & Body", "Toners", True),
        ("Everybody Loves This Serum", "Serums & Essences", True),
        ("Serum + Cream Combo", "Serums & Essences", False),
    ],
)
def test_products_use_the_multilingual_rule(tmp_path, title, category, kept):
    row = listing(title=title, category={"l3": {"name": category}})
    write_listings(tmp_path / "raw", "2026-11", [row])
    run = run_products(tmp_path)
    assert run.accounting["fastmoss_products"]["clean"] == kept
    assert run.accounting["fastmoss_products"]["review"] == (not kept)


def test_month_is_taken_only_from_a_label_or_full_sales_match(tmp_path):
    rows = [listing(str(10**18 + i), period_units_sold=100 + i) for i in range(30)]
    root = tmp_path / "raw"
    write_listings(root, "2026-11", rows)
    write_listings(root, "same", [{**r, "price_display": "$9.00"} for r in rows])
    write_listings(root, "other", [{**r, "period_units_sold": 1} for r in rows])
    write_listings(root, "few", [{**r, "floor_price": 11} for r in rows[:5]])
    run = run_products(tmp_path)
    periods = run.evidence["fastmoss_prices"]["folder_periods"]
    assert periods["0:fastmoss/same"]["basis"] == "same_monthly_sales_as_labelled_folder"
    assert periods["0:fastmoss/other"]["month"] is None
    assert periods["0:fastmoss/few"]["month"] is None
    november = [
        r for r in load_rows(run.output, "fastmoss_products_staging") if r["period_candidate"]
    ]
    assert len(november) == 30
    # The labelled response supplies the price; the other observation is counted, not lost.
    assert {(r["displayed_price"], r["price_variant_count"]) for r in november} == {("10.00", 2)}


def test_same_month_with_different_sales_is_held(tmp_path):
    write_listings(tmp_path / "raw", "2026-11", [listing(), listing(period_units_sold=6)])
    run = run_products(tmp_path)
    assert run.accounting["fastmoss_products"]["clean"] == 0
    assert reasons(run) == ["snapshot_conflict"] * 2


@pytest.mark.parametrize(
    "text, currency, floor, expected",
    [
        ("Rp9.000", "IDR", 9, Decimal(9000)),
        ("28.500₫", "VND", 28.5, Decimal(28500)),
        ("Rp9.000", "IDR", None, None),
        ("Rp9.000", "IDR", 9000, None),
        ("Rp9.5", "IDR", 9.5, None),
    ],
)
def test_thousands_need_the_api_number_to_agree(text, currency, floor, expected):
    assert displayed_price(text, currency, floor) == expected


def test_price_range_is_kept_but_never_averaged(tmp_path):
    assert displayed_price_ends("$1.50 - $2.00", "USD") == (Decimal("1.50"), Decimal("2.00"))
    assert displayed_price_ends("Rp9.000 - Rp12.000", "IDR", 9) == (Decimal(9000), Decimal(12000))
    assert displayed_price_ends("Rp9.000 - Rp12.000", "IDR", 7) == (None, None)
    write_listings(tmp_path / "raw", "2026-11", [listing(price_display="$10.00 - $20.00")])
    run = run_products(tmp_path)
    (row,) = load_rows(run.output, "fastmoss_products_staging")
    assert row["displayed_price"] is None and row["displayed_price_high"] == "20.00"
    assert "price_range_listing" in reasons(run)
    assert run.tables["price_bands_staging"]["rows"] == 0


def test_small_price_group_is_marked(tmp_path):
    write_listings(tmp_path / "raw", "2026-11", [listing()])
    (band,) = load_rows(run_products(tmp_path).output, "price_bands_staging")
    assert band["sample_status"] == "SMALL_SAMPLE_DO_NOT_SERVE"


def manufacturer_run(tmp_path, *rows):
    header = "INDUTY,ENTP_SEQ,ENTP_NAME,ENTP_PERMIT_DATE,FACTORY_ADDR,BIZRNO\n"
    path = tmp_path / "raw" / "registration.csv"
    path.parent.mkdir(parents=True)
    path.write_text(header + "\n".join(rows), encoding="utf-8")
    return execute([tmp_path / "raw"], tmp_path / "out", only=["manufacturers"])


def test_one_registration_keeps_all_factories(tmp_path):
    base = "화장품제조,1,회사,20240101,{},1234567890"
    run = manufacturer_run(tmp_path, *[base.format(a) for a in ("가", "나", "나")])
    (registration,) = load_rows(run.output, "manufacturer_registrations_staging")
    assert registration["site_count"] == 2 and registration["site_address"] is None
    sites = load_rows(run.output, "manufacturer_sites_staging")
    assert {(s["site_address"], s["listed_count"]) for s in sites} == {("가", 1), ("나", 2)}
    assert run.accounting["manufacturers"]["duplicates"] == 1 and succeeded(run)


def test_placeholder_business_number_is_not_a_company(tmp_path):
    assert business_number("0000000000") is None and business_number("692803421") is None
    run = manufacturer_run(tmp_path, "화장품제조,1,회사,20240101,가,0000000000")
    assert run.tables["manufacturer_companies_staging"]["rows"] == 0
    assert reasons(run) == ["invalid_required_value"]


def test_crash_is_located_reported_and_fails_the_run(tmp_path, monkeypatch):
    def broken(run):
        raise ValueError("private value 010-1234-5678")

    monkeypatch.setattr(run_pipeline.customs, "process", broken)
    write_listings(tmp_path / "raw", "2026-11", [listing()])
    run = execute([tmp_path / "raw"], tmp_path / "out")
    assert run.failures == ["customs"] and not succeeded(run)
    assert run.statuses["customs"]["where"].startswith("test_products_and_manufacturers.py:")
    assert run.accounting["fastmoss_products"]["clean"] == 1  # other datasets still ran
    log = (run.output / "execution_log.json").read_text(encoding="utf-8")
    assert "010-1234-5678" not in log


def test_selected_dataset_without_its_input_is_an_error(tmp_path):
    (tmp_path / "raw").mkdir()
    with pytest.raises(ValueError, match="radar_mock"):
        execute([tmp_path / "raw"], tmp_path / "out", only=["radar_mock"])


def test_gmv_currency_is_an_estimate_with_its_evidence(tmp_path):
    rows = [
        listing("1729385239712345671", period_units_sold=20, period_gmv=230),
        listing("1729385239712345672", period_units_sold=20, period_gmv=2000),
        listing("1729385239712345673", period_units_sold=19, period_gmv=190),
        listing("1729385239712345674", period_units_sold=0, period_gmv=None),
    ]
    write_listings(tmp_path / "raw", "2026-11", rows)
    run = run_products(tmp_path, only="fastmoss_products")
    products = {r["product_id"][-1]: r for r in load_rows(run.output, "fastmoss_products_staging")}
    assert products["1"]["gmv_currency_estimate"] == "USD"
    assert products["4"]["gmv_currency_estimate"] is None
    assert {r["gmv_unit_verified"] for r in products.values()} == {None}
    assert {r["realized_average_price"] for r in products.values()} == {None}
    # 20 sales are the minimum; one of the two is far from the displayed price.
    assert run.evidence["fastmoss_prices"]["gmv_currency_check"] == [
        {"currency": "USD", "products_compared": 2, "near_displayed_price": 1}
    ]


def test_flat_csv_is_compared_with_the_labelled_json(tmp_path):
    rows = [listing("1729385239712345671"), listing("1729385239712345672")]
    write_listings(tmp_path / "raw", "2026-11", rows)
    header = "country,product_id,floor_price,period_units_sold,period_gmv"
    same, changed = "US,1729385239712345671,10,5,50", "US,1729385239712345672,10,6,50"
    flat = tmp_path / "raw" / "fastmoss" / "flat.csv"
    flat.write_text("\n".join([header, same, changed]) + "\n", encoding="utf-8")
    run = run_products(tmp_path, only="fastmoss_products")
    found = run.evidence["fastmoss_prices"]["csv_check"]
    assert [(c["csv_rows"], c["json_rows"], c["equal_rows"]) for c in found] == [(2, 2, 1)]
