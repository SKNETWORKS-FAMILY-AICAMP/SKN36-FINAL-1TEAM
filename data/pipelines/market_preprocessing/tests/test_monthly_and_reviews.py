"""Monthly listings delivered with the reviews, and the team's manufacturer decisions."""

import pytest
from test_products_and_manufacturers import listing, reasons, write_listings

from data.pipelines.market_preprocessing.common.quality import load_rows
from data.pipelines.market_preprocessing.run_pipeline import execute, succeeded

FOLDER = "상품찾기_리뷰용"
PID = "1729385239712345678"
KEPT, WEAK, OUT, MISSING = "1234567891", "2234567891", "3234567891", "4234567891"
HEADER = "업체,처리,이유,사업자번호,번호 출처,공개 MOQ,MOQ 조건,가능 제형,문의 URL,확인일,메모"
OFFICIAL, NAME_ONLY = "공식 홈페이지", "식약처 명단 이름 일치"


def run_months(tmp_path, delivered, listed=()):
    """`delivered`: file name -> rows in the review folder. `listed`: rows of 2026-11."""
    write_listings(tmp_path / "raw", "2026-11", list(listed))
    for name, rows in delivered.items():
        write_listings(tmp_path / "reviews", FOLDER, rows, name)
    run = execute(
        [tmp_path / "raw", tmp_path / "reviews"],
        tmp_path / "out",
        only=["fastmoss_products"],
        extensions={"review_root": tmp_path / "reviews"},
    )
    return run, load_rows(run.output, "fastmoss_products_staging")


def test_month_in_the_file_name_gives_one_row_per_month(tmp_path):
    files = {
        "USA_601619_2026-03_1.json": [listing(period_units_sold=3)],
        "USA_601619_2026-06_1.json": [listing(period_units_sold=6)],
    }
    run, rows = run_months(tmp_path, files, [listing(period_units_sold=11)])
    found = {(r["period_candidate"], r["period_units_sold"], r["period_basis"]) for r in rows}
    assert found == {
        ("2026-03", "3", "file_label"),
        ("2026-06", "6", "file_label"),
        ("2026-11", "11", "folder_label"),
    }
    assert run.evidence["fastmoss_prices"]["listings_per_month"] == {
        "2026-03": 1,
        "2026-06": 1,
        "2026-11": 1,
    }


def test_same_product_and_month_is_stored_once(tmp_path):
    files = {"USA_601619_2026-11_1.json": [listing(price_display="$9.00", floor_price=9)]}
    run, (row,) = run_months(tmp_path, files, [listing()])
    assert row["displayed_price"] == "10.00" and row["listing_count"] == 2
    assert run.accounting["fastmoss_products"]["duplicates"] == 1


def test_same_month_with_different_sales_is_held(tmp_path):
    files = {"USA_601619_2026-11_1.json": [listing(period_units_sold=6)]}
    run, rows = run_months(tmp_path, files, [listing()])
    assert rows == [] and reasons(run) == ["snapshot_conflict"] * 2


@pytest.mark.parametrize("name", ["USA_601619_1.json", "USA_601619_2026-13_1.json"])
def test_file_without_a_month_is_held_and_never_guessed(tmp_path, name):
    files = {name: [listing()], "USA_601619_2026-03_1.json": [listing(period_units_sold=3)]}
    run, rows = run_months(tmp_path, files)
    assert [r["period_candidate"] for r in rows] == ["2026-03"]
    assert reasons(run) == ["month_unknown"]
    assert len(run.evidence["fastmoss_prices"]["sources_held_without_month"]) == 1


def review_line(name, decision="유지", number=KEPT, basis=OFFICIAL, moq="", url="https://a.kr/q"):
    return f"{name},{decision},이유,{number},{basis},{moq},조건,토너·크림,{url},2026-12-23,메모"


def run_reviews(tmp_path, *lines):
    root = tmp_path / "raw"
    root.mkdir()
    registered = [
        f"화장품제조,{i},회사{i},20240101,주소,{number}"
        for i, number in enumerate([KEPT, WEAK, OUT], 1)
    ]
    header = "INDUTY,ENTP_SEQ,ENTP_NAME,ENTP_PERMIT_DATE,FACTORY_ADDR,BIZRNO"
    (root / "registration.csv").write_text("\n".join([header, *registered]), encoding="utf-8")
    (root / "review.csv").write_text("\n".join([HEADER, *lines]), encoding="utf-8")
    run = execute([root], tmp_path / "out", only=["manufacturers"])
    rows = load_rows(run.output, "manufacturer_reviews_staging")
    return run, {r["company_name"]: r for r in rows}


def test_only_kept_and_linked_companies_are_candidates(tmp_path):
    run, rows = run_reviews(
        tmp_path,
        review_line("가", moq="1000"),
        review_line("나", number=WEAK, basis=NAME_ONLY),
        review_line("다", decision="제외", number=OUT, basis=""),
        review_line("라", number="", basis="미확인"),
        review_line("마", number=MISSING),
    )
    assert {name: r["candidate_status"] for name, r in rows.items()} == {
        "가": "candidate",
        "나": "same_company_needs_check",
        "다": "excluded_by_review",
        "라": "business_number_missing",
        "마": "not_in_official_registrations",
    }
    assert [n for n, r in rows.items() if r["recommendation_candidate"]] == ["가"]
    assert rows["마"]["registered_business_number"] is None and succeeded(run)


def test_missing_moq_stays_null(tmp_path):
    _, rows = run_reviews(tmp_path, review_line("가"))
    assert rows["가"]["moq_native"] is None and rows["가"]["recommendation_candidate"]


def test_unknown_or_conflicting_reviews_are_held(tmp_path):
    run, rows = run_reviews(
        tmp_path,
        review_line("가", decision="보류"),
        review_line("나", basis="들은 이야기"),
        review_line("다", number="12345"),
        review_line("라", moq="100"),
        review_line("라", moq="500"),
    )
    assert rows == {}
    assert sorted(reasons(run)) == [
        *["invalid_required_value"] * 3,
        *["manufacturer_review_conflict"] * 2,
    ]


def test_older_month_keeps_sales_but_not_its_price(tmp_path):
    write_listings(tmp_path / "raw", "2026-11", [listing()])
    write_listings(
        tmp_path / "reviews",
        FOLDER,
        [listing(period_units_sold=3), listing("1729385239712345679")],
        "USA_601619_2026-03_1.json",
    )
    run = execute(
        [tmp_path / "raw", tmp_path / "reviews"],
        tmp_path / "out",
        only=["price_bands"],
        extensions={"review_root": tmp_path / "reviews"},
    )
    rows = load_rows(run.output, "fastmoss_products_staging")
    assert {(r["period_candidate"], r["price_basis"]) for r in rows} == {
        ("2026-03", "request_day_price_not_of_this_month"),
        ("2026-11", "newest_response"),
    }
    prices = load_rows(run.output, "price_observations_staging")
    assert [(r["product_id"], r["snapshot_key"]) for r in prices] == [(PID, "2026-11")]
