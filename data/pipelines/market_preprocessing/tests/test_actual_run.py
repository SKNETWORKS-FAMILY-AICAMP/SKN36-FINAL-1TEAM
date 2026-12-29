"""Opt-in assertions on a completed real-data run; no production DB involved."""

import json
import os
from pathlib import Path

import pytest

from data.pipelines.market_preprocessing.common.normalization import country, number
from data.pipelines.market_preprocessing.common.quality import load_rows
from data.pipelines.market_preprocessing.common.readers import product_records, records

RUN_PATH = os.environ.get("FITCH_PREPROCESSING_TEST_RUN")
REGRESSION = "previous_dataset_regression"
pytestmark = pytest.mark.skipif(
    not RUN_PATH, reason="Set FITCH_PREPROCESSING_TEST_RUN for real data"
)


def test_actual_run_invariants():
    path = Path(RUN_PATH)
    evidence = json.loads((path / "evidence.json").read_text(encoding="utf-8"))
    assert all(c["pass"] for c in evidence["quality"]["checks"])
    assert evidence["source_integrity"]["changed"] == []
    trade = load_rows(path, "trade_monthly_staging")
    assert trade and all(r["reporter_country"] == "KR" and r["country"] != "KR" for r in trade)
    assert {r["hs_code"] for r in trade} == {"3304991000"}
    assert all(r["product_type"] is None for r in trade)
    assert all(not missing for missing in evidence["customs"]["missing_months"].values())
    products = load_rows(path, "fastmoss_products_staging")
    assert products and {r["product_type"] for r in products} <= {"serum", "toner", "cream"}
    assert all(r["country"] != "KR" for r in products)
    assert all(r["country"] == "KR" for r in load_rows(path, "manufacturer_registrations_staging"))
    assert evidence["database"]["status"] == "NOT_APPLICABLE"
    checks = evidence["fastmoss_prices"]["csv_check"]
    assert checks and all(c["csv_rows"] == c["json_rows"] == c["equal_rows"] for c in checks)


def test_actual_monthly_json_matches_flattened_reference_only():
    path = Path(RUN_PATH)
    inventory = json.loads((path / "inventory.json").read_text(encoding="utf-8"))
    original = [r for r in inventory if r["input_index"] == 0]
    raw_values = []
    for source in original:
        relative = source["relative_path"]
        if (
            "fastmoss_raw/" not in relative
            or "_skincare_products_p" not in relative
            or not relative.endswith(".json")
        ):
            continue
        for row in product_records(Path(source["path"])):
            raw_values.append(
                (
                    country(row["region"]),
                    str(row["product_id"]),
                    number(row["floor_price"]),
                    number(row["period_units_sold"]),
                    number(row["period_gmv"]),
                )
            )
    csv_source = next(
        r for r in original if r["relative_path"].endswith("fastmoss_2026-11_skincare_products.csv")
    )
    csv_values = [
        (
            country(r["country"]),
            r["product_id"],
            number(r["floor_price"]),
            number(r["period_units_sold"]),
            number(r["period_gmv"]),
        )
        for r in records(Path(csv_source["path"]))
    ]
    assert raw_values and sorted(raw_values) == sorted(csv_values)


def test_actual_extended_sources():
    path = Path(RUN_PATH)
    evidence = json.loads((path / "evidence.json").read_text(encoding="utf-8"))
    if "extended_quality" not in evidence:
        pytest.skip("run without the delivered review/calendar/mock inputs")
    assert [c for c in evidence["extended_quality"]["checks"] if not c["pass"]] == []
    compared = evidence["extended_quality"][REGRESSION]
    assert len(compared) >= 16
    assert all(row["equal"] or row["change_expected"] for row in compared)
    events = load_rows(path, "marketing_calendar_events")
    ledger = json.loads((path / "calendar_evidence_ledger.json").read_text(encoding="utf-8"))
    proven = {(b["url"], b["start"], b["end"]) for b in ledger["bindings"]}
    for row in [r for r in events if r["display_as_confirmed"]]:
        assert (row["official_source_url"], row["start"], row["end"]) in proven


def test_actual_export_totals_recomputed_from_raw_csv():
    """Recompute from the delivered files without calling the processor."""
    path = Path(RUN_PATH)
    inventory = json.loads((path / "inventory.json").read_text(encoding="utf-8"))
    values = {}
    for source in inventory:
        if not {"HS코드", "수출 금액"} <= set(source["columns"]):
            continue
        for row in records(Path(source["path"])):
            market = country(row["국가"])
            if row["HS코드"] == "3304991000" and market and len(row["기간"]) == 7:
                values[market, row["기간"].replace(".", "-")] = number(row["수출 금액"])
    trade = load_rows(path, "trade_monthly_staging")
    assert values == {(r["country"], r["month"]): number(r["export_amount_native"]) for r in trade}
    for row in load_rows(path, "export_summary_staging"):
        months = sorted(m for c, m in values if c == row["country"])[-6:]
        total = sum(values[row["country"], m] for m in months)
        assert total == number(row["last_6m_export_native"])


def test_actual_radar_mock_equals_delivered_file():
    path = Path(RUN_PATH)
    weeks = load_rows(path, "radar_mock_weeks")
    if not weeks:
        pytest.skip("run without the radar mock")
    inventory = json.loads((path / "inventory.json").read_text(encoding="utf-8"))
    source = next(r for r in inventory if r["source_id"] == weeks[0]["source_id"])
    delivered = json.loads(Path(source["path"]).read_text(encoding="utf-8"))
    names = {r["scenario_ref"]: r for r in load_rows(path, "radar_mock_scenarios")}
    markets = {r["market_ref"]: r for r in load_rows(path, "radar_mock_markets")}
    for row in weeks:
        market = markets[row["market_ref"]]["original_market_id"]
        scenario = names[row["scenario_ref"]]["scenario_id"]
        scenarios = delivered["markets"][market]["scenarios"]
        original = next(s for s in scenarios if s["scenario_id"] == scenario)
        assert original["weeks"][row["source_row"] - 1].items() <= row.items()
