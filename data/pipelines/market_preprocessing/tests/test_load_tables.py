"""Tables shaped for loading: one row per product, one row per event, country and platform."""

from test_extended_sources import (
    PID,
    binding,
    failures,
    paged,
    prime,
    product,
    review,
    run_calendar,
    write,
)
from test_products_and_manufacturers import listing, write_listings

from data.pipelines.market_preprocessing.common.quality import load_rows
from data.pipelines.market_preprocessing.run_pipeline import execute

SHOP = {"shop_id": "7495123456789012345", "shop_name": "Glow Shop"}


def run_master(tmp_path, listings, review_products=(), files=None, only=("product_master",)):
    for month, rows in listings.items():
        write_listings(tmp_path / "raw", month, rows)
    roots, extensions = [tmp_path / "raw"], {}
    if files is not None:
        root = tmp_path / "reviews"
        write(root / "2026-10" / "products.json", list(review_products))
        for name, data in files.items():
            write(root / name, data)
        roots.append(root)
        extensions = {"review_root": root}
    run = execute(roots, tmp_path / "out", only=list(only), extensions=extensions)
    rows = load_rows(run.output, "product_master_staging")
    return run, {r["product_id"]: r for r in rows}


def test_master_has_names_and_products_seen_only_in_reviews(tmp_path):
    only_review = product(pid="55", category="Serums & Essences\t") | {
        "shop": SHOP,
        "launch_date": "2025-05-01",
    }
    no_review = product(pid="66") | {"shop": SHOP}
    listed = listing(shop=SHOP, launch_date="2024-10-21")
    run, rows = run_master(
        tmp_path,
        {"2026-11": [listed]},
        [only_review, no_review],
        {"a.json": paged([review("1001")]), "b.json": paged([review("1002")], pid="55")},
    )
    assert set(rows) == {PID, "55"}
    assert rows[PID]["title"] == "Vitamin C Serum 30ml" and rows[PID]["has_monthly_metrics"]
    assert rows["55"]["title"] == "Glow Serum" and not rows["55"]["has_monthly_metrics"]
    assert rows["55"]["shop_name"] == "Glow Shop" and rows["55"]["launch_date"] == "2025-05-01"
    assert rows["55"]["platform_category"] == "Serums & Essences"
    # The added product gets no invented price or sales.
    assert len(load_rows(run.output, "fastmoss_products_staging")) == 1
    assert run.accounting["product_master"]["clean"] == 2
    assert not failures(run)


def test_master_works_without_reviews_and_keeps_one_row_per_product(tmp_path):
    months = {
        "2026-10": [listing(title="Old Name Serum", shop=SHOP)],
        "2026-11": [listing(title="New Name Serum", shop={"shop_id": "1"})],
    }
    run, rows = run_master(tmp_path, months)
    assert len(rows) == 1 and rows[PID]["title"] == "New Name Serum"
    assert rows[PID]["shop_name"] is None  # Missing stays NULL.
    assert run.accounting["product_master"]["duplicates"] == 1
    assert not failures(run)


def test_product_whose_type_changes_between_months_is_held(tmp_path):
    toner = listing(title="Glow Toner", category={"l3": {"name": "Toners"}})
    run, rows = run_master(tmp_path, {"2026-10": [listing()], "2026-11": [toner]})
    assert rows == {}
    assert [r["reason"] for r in run.quarantine] == ["type_differs_across_months"] * 2
    assert not failures(run)


def event(day, platform="전체", name="Substitute Holiday", category="공휴일"):
    return ["JPN", "", name, day, day, category, platform, category, "", "lib", "https://x.y"]


def test_event_is_split_by_platform_and_repeated_days_are_numbered(tmp_path):
    rows = [
        event("2025-11-11", "Shopee·Lazada", "11.11", "쇼핑 행사"),
        event("2025-11-24"),
        event("2025-05-06"),
    ]
    run, events = run_calendar(tmp_path, long=rows)
    found = load_rows(run.output, "marketing_event_occurrences")
    assert len(events) == 3 and len(found) == 4
    assert {r["platform"] for r in found if r["event_name"] == "11.11"} == {"Shopee", "Lazada"}
    holidays = {r["start"]: r["occurrence_no"] for r in found if r["platform"] == "ALL"}
    assert holidays == {"2025-05-06": 1, "2025-11-24": 2}
    assert not failures(run)


def test_official_date_of_one_platform_is_not_lent_to_another(tmp_path):
    row = prime()
    row[6] = "Amazon·Shopee"
    run, _ = run_calendar(tmp_path, long=[row], ledger={"bindings": [binding()]})
    found = {r["platform"]: r for r in load_rows(run.output, "marketing_event_occurrences")}
    assert found["Amazon"]["state"] == "OFFICIAL_RANGE_PAST"
    assert found["Shopee"]["state"] == "SOURCE_UNVERIFIED"
    assert found["Shopee"]["official_source_url"] is None
    assert not failures(run)
