"""Synthetic tests for delivered reviews, calendar, radar mock and unit answers."""

import csv
import json
from collections import Counter

import pytest

from data.pipelines.market_preprocessing.common import calendar_rules, cross_checks, reporting
from data.pipelines.market_preprocessing.common.language_hint import language_hint
from data.pipelines.market_preprocessing.common.product_types import product_type
from data.pipelines.market_preprocessing.common.quality import load_rows
from data.pipelines.market_preprocessing.common.review_privacy import clean_text
from data.pipelines.market_preprocessing.processors import marketing_calendar, unit_confirmations
from data.pipelines.market_preprocessing.run_pipeline import execute

PID = "1729385239712345678"
WIDE = "쇼핑몰,행사,나라,2023년,2024년,2025년,2026년,2027년,날짜 확인 상태,출처,준비 안내,비고"
LONG = "iso3,country,event,start,end,category,platform,tier,prep_hint,source,source_url"
OFFICIAL = "https://official.example/prime"


def write(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        value if isinstance(value, str) else json.dumps(value, ensure_ascii=False), encoding="utf-8"
    )
    return path


def write_csv(path, header, rows):
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8-sig", newline="") as handle:
        csv.writer(handle).writerows([header.split(","), *rows])
    return path


def review(rid, content="moisture feels great on skin", rating=5, day="2025-01-02"):
    return {"review_id": rid, "review_text": content, "rating": rating, "review_date": day}


def paged(reviews, pid=PID, country="USA", order="time desc"):
    page = {"reviews": reviews, "at": "2026-12-20T01:00:00+00:00", "order": order}
    return {"product_id": pid, "country": country, "pages": {"1": page}}


def product(title="Glow Serum", category="Serums & Essences", pid=PID, region="US"):
    return {
        "product_id": pid,
        "region": region,
        "title": title,
        "category": {"l3": {"name": category}},
    }


def run_reviews(tmp_path, products, files, **options):
    root = tmp_path / "reviews"
    write(root / "products.json", products)
    for name, data in files.items():
        write(root / name, data)
    run = execute(
        [root],
        tmp_path / "out",
        only=["review_corpus"],
        extensions={"review_root": root, **options},
    )
    assert run.statuses["review_corpus"]["status"] == "WARNING", run.statuses
    return run


def run_calendar(tmp_path, wide=(), long=(), ledger=None):
    paths = [
        write_csv(tmp_path / "wide.csv", WIDE, wide),
        write_csv(tmp_path / "long.csv", LONG, long),
    ]
    evidence = write(tmp_path / "ledger.json", {"as_of": "2026-12-29", **(ledger or {})})
    run = execute(
        paths,
        tmp_path / "out",
        only=["marketing_calendar"],
        extensions={"calendar_inputs": paths, "calendar_evidence": evidence},
    )
    assert run.statuses["marketing_calendar"]["status"] == "WARNING", run.statuses
    return run, load_rows(run.output, "marketing_calendar_events")


def binding(country="US", scope="FULL_RANGE", start="2025-07-08", end="2025-07-11"):
    return {
        "url": OFFICIAL,
        "countries": [country],
        "platform": "Amazon",
        "event_key": "prime_day",
        "start": start,
        "end": end,
        "scope": scope,
        "checked_at": "2026-12-29",
    }


def failures(run):
    checks = run.evidence["extended_quality"]["checks"] + run.evidence["quality"]["checks"]
    return [c["check"] for c in checks if not c["pass"]]


@pytest.mark.parametrize(
    "title, category, expected",
    [
        ("Vitamin C Serum", "Serums & Essences", ("serum", "title_and_category_agree")),
        ("Hydrating Essence Toner", "Toners", ("toner", "title_and_category_agree")),
        ("Augenserum", "Serums & Essences", ("serum", "title_and_category_agree")),
        ("モイスチャー クリーム", "Moisturizers & Mists", ("cream", "title_and_category_agree")),
        ("Daily Lotion", "Moisturizers & Mists", (None, "moisturizer_subtype_unresolved")),
        ("Foam Cleanser", "Facial Cleansers", (None, "out_of_scope_cleanser")),
        ("Serum + Cream Set", "Serums & Essences", (None, "multi_item_listing")),
        ("Serum Cream", "Serums & Essences", (None, "multiple_type_words")),
        ("Night Cream", "Toners", (None, "category_title_conflict")),
        ("Glow Serum", "Perfume", (None, "category_not_in_service_types")),
    ],
)
def test_review_type_needs_title_and_category(title, category, expected):
    assert product_type(title, category) == expected


def test_text_cleaning_keeps_meaning():
    assert clean_text("I <3 this<br>so &amp; much 😍")[0] == "I <3 this so & much 😍"
    assert clean_text("แห้ง  มาก")[0] == "แห้ง มาก"
    cleaned, flags = clean_text("mail me a.b@example.com")
    assert "example.com" not in cleaned and flags == ["email"]


@pytest.mark.parametrize(
    "content, expected",
    [("ดีมาก", "th"), ("とても良い", "ja"), ("this is the best and very good", "en")]
    + [("ok", None), ("", None), ("保湿", None)],
)
def test_language_is_only_a_candidate(content, expected):
    assert language_hint(content)[0] == expected


def test_review_linking_outcomes_and_no_text_in_public_files(tmp_path):
    secret = "zebra moisture sentence never exported"
    files = {
        "a.json": paged([review("1001", secret), review("1002", ""), review("1003", rating=9)]),
        "copy.json": paged([review("1001", secret)]),
        "unknown.json": paged([review("1004")], pid="999"),
        "korea.json": paged([review("1005")], country="KOR"),
        "no_id.json": paged([review("1006")], pid=None),
        "clash.json": paged([review("1007", "first text")]),
        "clash2.json": paged([review("1007", "other text")]),
    }
    run = run_reviews(tmp_path, [product()], files)
    stats = run.accounting["review_corpus"]
    assert (stats["input"], stats["duplicates"], stats["clean"]) == (9, 1, 1)
    status = Counter(
        r["link_status"] for r in load_rows(run.output, "consumer_review_product_links")
    )
    assert status == {
        "exact_country_product_id": 2,
        "product_absent_in_local_raw_not_db_verdict": 1,
        "country_unresolved_or_out_of_scope": 1,
        "missing_product_id": 1,
    }
    reasons = Counter(r["reason"] for r in run.quarantine)
    assert reasons["same_id_conflict"] == 2 and reasons["invalid_rating_date"] == 1
    assert not (run.output / "restricted").exists()
    for path in run.output.rglob("*"):
        if path.is_file():
            assert secret not in path.read_text(encoding="utf-8"), path.name
    assert not failures(run)


def test_similar_title_is_never_linked(tmp_path):
    run = run_reviews(tmp_path, [product(pid="1")], {"a.json": paged([review("1001")], pid="2")})
    assert run.accounting["review_corpus"]["clean"] == 0


def test_cleanser_is_excluded_and_low_rating_sample_is_flagged(tmp_path):
    products = [product(), product("Foam Cleanser", "Facial Cleansers", pid="55")]
    files = {
        "low.json": paged([review("1001", rating=1)], order="rating asc"),
        "foam.json": paged([review("1002")], pid="55"),
    }
    run = run_reviews(tmp_path, products, files)
    assert run.accounting["review_corpus"]["excluded"] == 1
    assert load_rows(run.output, "consumer_review_rating_counts") == []
    flagged = [
        r["low_rating_sample_only"] for r in load_rows(run.output, "consumer_review_metadata")
    ]
    assert sorted(flagged) == [False, True]


def test_missing_groups_are_listed_not_zero_demand(tmp_path):
    run = run_reviews(tmp_path, [product()], {"a.json": paged([review("1001")])})
    rows = load_rows(run.output, "consumer_review_coverage")
    assert len(rows) == 42
    assert sum(r["sample_status"] == "NO_SAMPLE_NOT_ZERO_DEMAND" for r in rows) == 41


def test_internal_text_only_in_restricted_folder(tmp_path):
    run = run_reviews(
        tmp_path, [product()], {"a.json": paged([review("1001")])}, internal_review_text=True
    )
    path = run.output / "restricted" / "reviews_cleaned.jsonl"
    assert "moisture feels great" in path.read_text(encoding="utf-8")
    assert run.evidence["restricted_reviews"]["owner_only_access_verified"]


@pytest.mark.parametrize(
    "value, expected",
    [
        ("7/8 ~ 7/11", ("2025-07-08", "2025-07-11", "PARSED")),
        ("12/26 ~ 1/5", ("2025-12-26", "2026-01-05", "YEAR_BOUNDARY_FROM_EXPLICIT_MONTHS")),
        ("미발표", (None, None, "NOT_ANNOUNCED")),
        ("3/1 ~", ("2025-03-01", None, "END_UNKNOWN")),
    ],
)
def test_wide_calendar_dates(value, expected):
    assert marketing_calendar.wide_dates(value, 2025) == expected


def test_calendar_rules_recomputed():
    assert str(calendar_rules.black_friday(2027)) == "2027-11-26"
    assert str(calendar_rules.winter_sale(2025)) == "2025-01-08"
    row = {"event_key": "black_friday", "year": 2025, "start": "2025-11-27", "end": "2025-11-27"}
    assert calendar_rules.rule_check(row) == "MISMATCH"


def prime(country="USA", start="2025-07-08", end="2025-07-11", name="Amazon Prime Day", tier=""):
    return [country, "", name, start, end, "쇼핑행사", "Amazon", tier, "", "Amazon", OFFICIAL]


def test_url_alone_does_not_confirm_an_event(tmp_path):
    run, events = run_calendar(tmp_path, long=[prime()])
    assert [r["state"] for r in events] == ["SOURCE_UNVERIFIED"]
    assert not events[0]["display_as_confirmed"] and not failures(run)


def test_official_range_is_bound_to_country_and_full_period(tmp_path):
    rows = [prime(), prime("MEX"), prime("JPN")]
    ledger = {"bindings": [binding(), binding("MX", "START_ONLY"), binding("JP", end="2025-07-14")]}
    run, events = run_calendar(tmp_path, long=rows, ledger=ledger)
    states = {r["countries"][0]: r["state"] for r in events}
    assert states == {
        "US": "OFFICIAL_RANGE_PAST",
        "MX": "OFFICIAL_START_ONLY_END_UNVERIFIED",
        "JP": "SOURCE_UNVERIFIED",
    }
    assert [r["countries"] for r in events if r["display_as_confirmed"]] == [["US"]]
    assert not failures(run)


def wide_row(country="미국", dates=("", "", "7/8~7/11", "", "미발표"), name="프라임데이"):
    filled = [d or "자료 없음" for d in dates]
    return ["Amazon", name, country, *filled, "보도 확인", OFFICIAL, "", ""]


def test_versions_compared_per_event_and_conflict_held(tmp_path):
    run, events = run_calendar(tmp_path, [wide_row()], [prime(end="2025-07-12")])
    assert run.evidence["marketing_calendar"]["comparison_summary"]["date_changed"] == 1
    held = [r for r in events if r["state"] == "CONFLICT_UNRESOLVED"]
    assert len(held) == 1 and held[0]["conflicting_ranges"][0]["end"] == "2025-07-11"
    assert held[0]["ui_status_candidate"] == "not_displayable_until_reviewed"
    assert not failures(run)


def test_same_event_in_both_files_is_one_event(tmp_path):
    run, events = run_calendar(tmp_path, [wide_row()], [prime()])
    assert sum(r["year"] == 2025 for r in events) == 1
    assert not failures(run)


def test_verified_country_does_not_lend_evidence(tmp_path):
    _, events = run_calendar(tmp_path, [wide_row("미국·일본")], ledger={"bindings": [binding()]})
    states = {tuple(r["countries"]): r["state"] for r in events if r["year"] == 2025}
    assert states == {("US",): "OFFICIAL_RANGE_PAST", ("JP",): "SOURCE_UNVERIFIED"}


def test_future_estimates_and_holidays_are_not_confirmed(tmp_path):
    def holiday(name, day):
        return ["GBR", "", name, day, day, "공휴일", "전체", "공휴일", "", "lib", "https://x.y"]

    rows = [
        prime(start="2027-07-01", end="2027-07-31", name="Prime Day 2027 (예상)", tier="예상"),
        holiday("Boxing Day", "2027-12-26"),
        holiday("Eid (estimated)", "2027-03-10"),
        ["KOR", "", "추석", "2027-09-15", "2027-09-15", "공휴일", "전체", "공휴일", "", "", ""],
    ]
    run, events = run_calendar(tmp_path, long=rows)
    assert {r["state"] for r in events} == {
        "ESTIMATED_NOT_CONFIRMED",
        "THIRD_PARTY_HOLIDAY_UNVERIFIED",
        "THIRD_PARTY_HOLIDAY_ESTIMATED",
    }
    assert not any(r["display_as_confirmed"] for r in events)
    assert run.accounting["marketing_calendar"]["excluded"] == 1


def test_holiday_and_sale_with_same_name_stay_apart():
    assert marketing_calendar.event_key("Boxing Day", "공휴일") != marketing_calendar.event_key(
        "Boxing Day 세일", "쇼핑행사"
    )


def week(number, day, **changes):
    values = {
        "week": number,
        "week_start": day,
        "sales": 10,
        "forecast_sales": 10,
        "lost_sales": 0,
        "inbound": 0,
        "ordered": 0,
        "stock": 100 - 10 * number,
        "on_order": 0,
        "stock_days": float(7 * (10 - number)),
        "vs_forecast_pct": 0.0,
        "rating": 4.5,
        "review_count": 5 + number,
        "is_mock": True,
    }
    return values | changes


def radar(weeks, country="USA", kind="serum", **changes):
    scenario = {"scenario_id": "radar_normal", "initial_stock": 100, "weeks": weeks}
    market = {"country_iso3": country, "product_type": kind, "scenarios": [scenario]}
    return {"is_mock": True, "markets": {f"{country}_{kind}": market}} | changes


def run_radar(tmp_path, data):
    path = write(tmp_path / "radar.json", data)
    return execute([path], tmp_path / "out", only=["radar_mock"], extensions={"radar_input": path})


def test_mock_is_kept_apart_and_unchanged(tmp_path):
    weeks = [week(1, "2026-11-02"), week(2, "2026-11-09")]
    run = run_radar(tmp_path, radar(weeks))
    assert run.statuses["radar_mock"]["status"] == "PASS" and not failures(run)
    assert not list((run.output / "datasets").glob("radar*"))
    stored = load_rows(run.output, "radar_mock_weeks")
    for source in weeks:
        match = next(r for r in stored if r["week"] == source["week"])
        assert source.items() <= match.items()


@pytest.mark.parametrize(
    "changes, reason",
    [
        ({"stock": 85}, "stock_balance"),
        ({"week_start": "2026-11-16"}, "missing_or_out_of_order_week"),
        ({"sales": -1}, "negative:sales"),
        ({"is_mock": False}, "missing_mock_marker"),
        ({"stock_days": 1.0}, "stock_days_formula"),
        ({"lost_sales": 3}, "lost_sales_with_stock_left"),
        ({"review_count": 1}, "cumulative_reviews_decreased"),
    ],
)
def test_mock_contradictions_are_held_not_repaired(tmp_path, changes, reason):
    run = run_radar(tmp_path, radar([week(1, "2026-11-02"), week(2, "2026-11-09", **changes)]))
    assert reason in {r["reason"] for r in run.quarantine}
    assert run.accounting["radar_mock"]["review"] == 1


def test_mock_scope_and_marker_required(tmp_path):
    run = run_radar(tmp_path, radar([week(1, "2026-11-02")], kind="cleanser"))
    assert run.accounting["radar_mock"]["excluded"] == 1
    unmarked = run_radar(tmp_path / "b", radar([week(1, "2026-11-02")], is_mock=False))
    assert unmarked.statuses["radar_mock"]["status"] == "BLOCKED"
    assert "no_processor_stopped" in failures(unmarked)


def test_unverified_unit_answers_not_registered(tmp_path):
    run = run_radar(tmp_path, radar([week(1, "2026-11-02")]))
    rows = load_rows(run.output, "unit_confirmation_register")
    assert rows == []
    assert run.statuses["unit_confirmations"]["status"] == "BLOCKED"


CUSTOMS = "기간,국가,HS코드,품목명,수출 중량,수출 금액,수입 중량,수입 금액,무역수지"
ANSWERS = {
    "customs_amount": "천 달러",
    "customs_weight": "톤",
    "khiss_country_table": "십억 달러",
    "khiss_type_tables": "백만 달러",
}


def unit_evidence(customs_rows, label="백만달러", **reply):
    def seen(rows, unit):
        labels = {"ton": "[단위] 톤(TON), 천 달러", "kg": "[단위] 킬로그램(KG), 천 달러"}
        period = ["2025-01", "2025-01"]
        return {"period": period, "weight_unit": unit, "unit_label": labels[unit], "rows": rows}

    def table(number_, title, rows):
        extra = {"url": "https://stat.example/" + number_, "updated": "2026-04-27"}
        years = [2023, 2024]
        return extra | {
            "table_id": number_,
            "title": title,
            "unit_label": label,
            "years": years,
            "rows": rows,
        }

    return {
        "owner_reply": {"received_on": "2026-12-30", "channel": "test", "answers": ANSWERS} | reply,
        "customs_screen": {
            "url": "https://customs.example",
            "hs_code": "3304991000",
            "observations": [
                seen(customs_rows, "ton"),
                seen([["미국", "2040", "7", "0", "0"]], "kg"),
                seen([["총계", "2.0", "7", "0.0", "0"]], "ton")
                | {"period": ["2025-01", "2025-02"]},
            ],
        },
        "customs_api_document": {"raw_response": None},
        "khiss_screen": {
            "publisher_correction": None,
            "tables": [
                table(
                    "A", "주요국의 화장품 시장규모", [["미국", "50", "60"], ["합계", "50", "60"]]
                ),
                table("B", "미국의 유형별 화장품 시장규모", [["합계", "50100", "60000"]]),
            ],
        },
    }


def run_units(tmp_path, evidence):
    root = tmp_path / "raw"
    line = ["2025-01", "미국", "3304991000", "기초", "2.0", "7", "0.0", "0", "7"]
    total = ["총계", "", "", "", "2.0", "7", "0.0", "0", "7"]
    later = ["2025-02", "미국", "3304991000", "기초", "0.0", "0", "0.0", "0", "0"]
    write_csv(root / "관세청" / "customs_3304991000_2025.csv", CUSTOMS, [total, line, later])
    # Same months, other product: its total must not be mistaken for the skincare total.
    other = [[*r[:2], "3401300000", *r[3:]] for r in (line, later)]
    wrong = ["총계", "", "", "", "9.0", "99", "0.0", "0", "99"]
    write_csv(root / "관세청" / "customs_3401300000_2025.csv", CUSTOMS, [wrong, *other])
    khiss = root / "KHISS"
    whole = "국가별,시장규모,시장규모\n국가별,2023,2024\n미국,50,60\n합계,50,60\n"
    write(khiss / "주요국의_화장품_시장규모.csv", whole)
    kinds = "화장품종별,2023,2024\n합계,50100,60000\n"
    write(khiss / "미국의_유형별_화장품_시장규모.csv", kinds)
    ledger = write(tmp_path / "units.json", evidence)
    return execute(
        [root],
        tmp_path / "out",
        only=["customs", "market_size"],
        extensions={"unit_evidence": ledger},
    )


def test_owner_reply_publisher_basis_and_approval_stay_apart(tmp_path):
    run = run_units(tmp_path, unit_evidence([["미국", "2.0", "7", "0.0", "0"]]))
    assert not failures(run)
    register = {r["scope"]: r for r in load_rows(run.output, "unit_confirmation_register")}
    assert {r["owner_reply_status"] for r in register.values()} == {"WRITTEN_REPLY_RECEIVED"}
    approved = {s for s, r in register.items() if r["service_approval"] == "APPROVED"}
    assert approved == {"amount", "weight"}
    assert {s for s, r in register.items() if r["applied_to_staging"]} == approved
    assert register["amount"]["official_basis_status"] == unit_confirmations.MATCH
    assert register["all_cosmetics"]["official_basis_status"] == unit_confirmations.CONFLICT
    assert register["by_type_US"]["official_basis_status"] == unit_confirmations.MATCH
    assert register["by_type_JP"]["official_basis_status"] == unit_confirmations.NOT_SEEN
    evidence = run.evidence["unit_confirmations"]
    assert evidence["customs_api_raw_response"] == "NOT_RECEIVED"
    assert evidence["khiss_publisher_correction"] == "NOT_RECEIVED"


def test_confirmed_customs_units_and_open_khiss_units(tmp_path):
    run = run_units(tmp_path, unit_evidence([["미국", "2.0", "7", "0.0", "0"]]))
    trade = load_rows(run.output, "trade_monthly_staging")
    row = next(r for r in trade if r["month"] == "2025-01")
    assert (row["export_amount_native"], row["source_amount_unit"]) == ("7", "thousand_USD")
    assert float(row["export_amount_usd"]) == 7000 and float(row["export_weight_kg"]) == 2000
    market = load_rows(run.output, "market_size_unit_candidates")
    derived = {(r["market_scope"], r["year"]): float(r["derived_bn_usd_candidate"]) for r in market}
    assert derived["all_cosmetics", 2023] == 50 and derived["합계", 2023] == 50.1
    assert all(r["currency"] is None for r in load_rows(run.output, "market_size_staging"))


@pytest.mark.parametrize(
    "shown", [["미국", "2.0", "8", "0.0", "0"], ["없는나라", "1", "1", "0", "0"]]
)
def test_screen_that_differs_from_csv_is_reported(tmp_path, shown):
    run = run_units(tmp_path, unit_evidence([shown]))
    assert "official_screens_equal_supplied_csv" in failures(run)
    assert "confirmed_units_match_publisher_screen" in failures(run)
    register = {r["scope"]: r for r in load_rows(run.output, "unit_confirmation_register")}
    assert register["amount"]["official_basis_status"] == unit_confirmations.MISMATCH


def test_reply_without_date_is_blocked(tmp_path):
    run = run_units(tmp_path, unit_evidence([], received_on=None))
    assert run.statuses["unit_confirmations"]["status"] == "BLOCKED"
    assert "unit_confirmation_register" not in run.tables


def test_target_list_is_checked_as_text_and_by_country(tmp_path):
    other, missing = "1729385239712345679", "1729385239712345680"
    header = "담당,country,product_type,product_id"
    targets = [["1", "USA", "세럼", PID], ["1", "JPN", "세럼", other]]
    write_csv(tmp_path / "reviews" / "대상상품.csv", header, targets)
    products = [product(pid=p) for p in (PID, other, missing)]
    files = {
        f"{i}.json": paged([review(f"100{i}")], pid=p) for i, p in enumerate((PID, other, missing))
    }
    run = run_reviews(tmp_path, products, files)
    check = run.evidence["review_corpus"]["target_list_crosscheck"]
    assert check["reviews_linked"] == 1 and check["reviews_country_conflict"] == 1
    assert check["reviews_not_in_list"] == 1 and check["id_not_19_digits"] == 0
    assert check["id_changed_if_read_as_float"] == 2
    assert check["reviews_clean_csv_received"] is False
    linked = load_rows(run.output, "consumer_review_product_links")
    assert {r["link_status"] for r in linked} == {"exact_country_product_id"}


def test_unit_scale_and_repeated_series_are_computed():
    def cell(scope, value, year=2024):
        return {"country": "JP", "year": year, "market_scope": scope, "value_native": value}

    rows = [cell("all_cosmetics", "50"), cell("합계", "50100")]
    rows += [cell(s, v, y) for s in ("향수", "선케어") for v, y in (("5", 2023), ("6", 2024))]
    result = unit_confirmations.market_size_checks(rows)
    assert result["type_total_vs_country_table"][0]["ratio"] == "1002.0"
    assert result["identical_series"][0]["scopes"] == ["선케어", "향수"]


def test_validation_catches_broken_confirmation_and_changed_baseline(tmp_path):
    run, _ = run_calendar(tmp_path, long=[prime()])
    path = run.output / "datasets" / "marketing_calendar_events.jsonl"
    row = json.loads(path.read_text(encoding="utf-8"))
    row["display_as_confirmed"] = True
    path.write_text(json.dumps(row) + "\n", encoding="utf-8")
    old = tmp_path / "old" / "datasets" / "marketing_calendar_events.jsonl"
    write(old, json.dumps({**row, "event_name": "before"}) + "\n")
    cross_checks.cross_checks(run, tmp_path / "old")
    assert {"confirmed_needs_official_range", "no_unexpected_dataset_change"} <= set(failures(run))
    (change,) = run.evidence["extended_quality"]["previous_dataset_regression"]
    assert (change["added"], change["removed"], change["edited"]) == (0, 0, 1)
    # A declared change is reported but does not fail the run.
    cross_checks.cross_checks(run, tmp_path / "old", ["marketing_calendar_events"])
    assert "no_unexpected_dataset_change" not in failures(run)


def test_broken_foreign_key_is_found(tmp_path):
    run, _ = run_calendar(tmp_path, long=[prime()])
    path = run.output / "datasets" / "marketing_calendar_events.jsonl"
    row = json.loads(path.read_text(encoding="utf-8"))
    path.write_text(json.dumps({**row, "observation_id": "gone"}) + "\n", encoding="utf-8")
    cross_checks.cross_checks(run)
    assert "catalog_foreign_keys_resolve" in failures(run)


def test_catalog_describes_every_known_table():
    fields = {"schema", "label", "source", "status", "load", "open_items", "foreign_keys"}
    entries = reporting.catalog()
    assert len(entries) == 33
    assert all(fields <= set(e) for e in entries.values())
    assert all((e["schema"] == "mock") == n.startswith("radar_mock_") for n, e in entries.items())
