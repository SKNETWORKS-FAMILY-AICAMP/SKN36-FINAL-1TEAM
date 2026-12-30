"""Rules that need more than one table: links, scope, mock separation and regression."""

import json
from collections import defaultdict
from datetime import date

from .normalization import COUNTRIES, PRODUCT_NAMES, number
from .provenance import sha256
from .quality import load_rows
from .reporting import all_rows, catalog

MARKETS = {c["iso2"] for c in COUNTRIES}
CONFIRMED = {"OFFICIAL_RANGE_PAST", "OFFICIAL_RANGE_UPCOMING"}


def row_changes(before, after, keys):
    """How many rows were added, removed or edited, by primary key."""
    old, new = ({tuple(str(r.get(k)) for k in keys): r for r in rows} for rows in (before, after))
    return {
        "rows_before": len(before),
        "rows_after": len(after),
        "added": len(new.keys() - old.keys()),
        "removed": len(old.keys() - new.keys()),
        "edited": sum(old[k] != new[k] for k in old.keys() & new.keys()),
    }


def baseline_check(run, baseline, expected=()):
    """Compare with an earlier run. Only the datasets named in `expected` may differ."""
    result = []
    for name in sorted(run.tables) if baseline else []:
        folder = run.tables[name].get("relative_file", f"datasets/{name}.jsonl")
        old = baseline / folder
        if not old.exists():
            continue
        entry = {
            "dataset": name,
            "equal": sha256(old) == sha256(run.output / folder),
            "change_expected": name in expected,
        }
        if not entry["equal"]:
            before = [json.loads(line) for line in old.read_text("utf-8").split("\n") if line]
            keys = run.tables[name]["primary_key_candidate"]
            entry |= row_changes(before, load_rows(run.output, name), keys)
        result.append(entry)
    return result


def unresolved_foreign_keys(run, data):
    """Relations of the table catalog that point to a missing row. NULL is allowed."""
    broken = []
    for name in run.tables:
        for columns, target in catalog()[name]["foreign_keys"].items():
            target = target.split(" ")[0]
            if target not in run.tables:
                continue
            columns = columns.strip("()").split(", ")
            target_key = run.tables[target]["primary_key_candidate"]
            keys = {tuple(r.get(c) for c in target_key) for r in data[target]}
            values = {tuple(r.get(c) for c in columns) for r in data[name]}
            if any(None not in v and v not in keys for v in values):
                broken.append(f"{name}.{','.join(columns)}")
    return broken


def valid_dates(rows):
    for row in rows:
        try:
            start, end = (date.fromisoformat(row[k]) if row[k] else None for k in ("start", "end"))
        except ValueError:
            return False
        if start and end and end < start:
            return False
    return True


def undeclared_conflicts(events):
    """Same shopping event and year with different dates, not marked as conflict.

    Public holidays are left out: one row is one day, so a long holiday has several dates.
    """
    ranges, marked = defaultdict(set), set()
    for row in events:
        if row["scope_class"] == "national_public_holiday":
            continue
        for c in row["countries"]:
            key = (c, tuple(row["platforms"]), row["event_key"], row["year"])
            ranges[key].add((row["start"], row["end"]))
            if row["state"] == "CONFLICT_UNRESOLVED":
                marked.add(key)
    return [key for key, found in ranges.items() if len(found) > 1 and key not in marked]


def review_checks(run, data):
    meta, links = data["consumer_review_metadata"], data["consumer_review_product_links"]
    products = {r["product_ref"] for r in data["consumer_products_reference"]}
    ready = [r for r in meta if r["analysis_status"].startswith("conditional")]
    stats = run.accounting["review_corpus"]
    rejected = sum(r["dataset"] == "review_corpus" for r in run.quarantine)
    return {
        "review_links_cover_every_review": {r["review_key"] for r in meta}
        == {r["review_key"] for r in links},
        "review_product_fk": all(r["product_ref"] in products for r in links if r["product_ref"]),
        "ready_reviews_in_service_scope": all(
            r["country"] in MARKETS
            and r["product_type_candidate"] in PRODUCT_NAMES
            and r["product_link_status"] == "exact_country_product_id"
            and r["text_present"]
            and not r["pii_flags"]
            for r in ready
        ),
        "ready_count_matches_accounting": len(ready) == stats["clean"],
        "review_reject_reasons_complete": rejected == stats["excluded"] + stats["review"],
        "rating_and_date_in_range": all(
            1 <= r["rating"] <= 5 and r["review_date"] <= run.started[:10] for r in meta
        ),
        "no_sentiment_or_topic_claimed": all(
            r["sentiment"] is None and r["topic"] is None and r["product_type_verified"] is None
            for r in meta
        ),
        "coverage_has_42_groups": len(data["consumer_review_coverage"]) == 42,
    }


def calendar_checks(run, data):
    events, observed = data["marketing_calendar_events"], data["calendar_source_observations"]
    traced = {r["observation_id"] for r in events}
    traced |= {i for r in events for i in r["related_observation_ids"]}
    conflicts = undeclared_conflicts(events)
    run.evidence["calendar_undeclared_conflicts"] = [list(map(str, c)) for c in conflicts]
    return {
        "confirmed_needs_official_range": all(
            r["display_as_confirmed"] == (r["state"] in CONFIRMED)
            and (
                not r["display_as_confirmed"]
                or (r["official_source_url"] and r["official_evidence_scope"] == "FULL_RANGE")
            )
            for r in events
        ),
        "confirmed_status_only_when_verified": all(
            (r["ui_status_candidate"] == "confirmed") == r["display_as_confirmed"] for r in events
        ),
        "every_calendar_row_traced": {r["observation_id"] for r in observed} <= traced,
        "calendar_dates_valid": valid_dates(events),
        "calendar_countries_in_scope": all(
            r["countries"] and set(r["countries"]) <= MARKETS for r in events
        ),
        "calendar_not_copied_per_product": all(r["product_type"] is None for r in events),
        "calendar_date_conflicts_declared": not conflicts,
        "calendar_date_rules_recomputed": all(r["date_rule_check"] != "MISMATCH" for r in events),
    }


def occurrence_checks(run, data):
    """Expanding by country and platform must neither lose nor add an event."""
    events, rows = data["marketing_calendar_events"], data["marketing_event_occurrences"]
    expected = {
        (r["event_id"], c, p)
        for r in events
        for c in r["countries"]
        for p in r["platforms"] or ["ALL"]
    }
    days = {tuple(r[k] for k in ("event_key", "country", "platform", "start", "end")) for r in rows}
    states = {r["event_id"]: r["state"] for r in events}
    dated = [r for r in rows if r["start"]]
    return {
        "occurrences_match_events": len(rows) == len(expected)
        and {(r["event_id"], r["country"], r["platform"]) for r in rows} == expected,
        "occurrence_same_day_once": len({k for k in days if k[3]}) == len(dated),
        "occurrence_never_more_certain_than_event": all(
            r["state"] not in CONFIRMED or states[r["event_id"]] in CONFIRMED for r in rows
        ),
    }


def product_master_checks(run, data):
    master = {r["product_ref"]: r for r in data["product_master_staging"]}
    keys = {(r["country"], r["product_id"]): r for r in master.values()}
    listed = {(r["country"], r["product_id"]) for r in data["fastmoss_products_staging"]}
    held = sum(r["dataset"] == "product_master" for r in run.quarantine)
    ready = [
        r
        for r in data.get("consumer_review_metadata", [])
        if r["analysis_status"].startswith("conditional")
    ]
    return {
        "product_master_covers_listings": len(listed - keys.keys()) <= held,
        "product_master_metrics_flag": all(
            r["has_monthly_metrics"] == (k in listed) for k, r in keys.items()
        ),
        "product_master_titles_present": all(r["title"] for r in master.values()),
        "usable_reviews_have_a_product": all(
            r["product_ref"] in master
            and master[r["product_ref"]]["product_type"] == r["product_type_candidate"]
            for r in ready
        ),
    }


def manufacturer_review_checks(data):
    """An excluded or unlinked company must never be offered as a recommendation."""
    reviews = data["manufacturer_reviews_staging"]
    companies = {r["business_number"] for r in data["manufacturer_companies_staging"]}
    offered = [r for r in reviews if r["recommendation_candidate"]]
    excluded = {r["business_number"] for r in reviews if r["review_decision"] == "exclude"}
    return {
        "excluded_manufacturers_never_offered": all(
            r["review_decision"] == "keep" and r["business_number"] not in excluded for r in offered
        ),
        "offered_manufacturers_are_registered": all(
            r["business_number"] in companies for r in offered
        ),
    }


def mock_checks(run, data):
    markets, scenarios = data["radar_mock_markets"], data["radar_mock_scenarios"]
    weeks = data["radar_mock_weeks"]
    market_ids = {r["market_ref"] for r in markets}
    scenario_ids = {r["scenario_ref"] for r in scenarios}
    return {
        "mock_marker_everywhere": all(r["is_mock"] is True for r in markets + scenarios + weeks),
        "mock_market_scope": all(
            r["country"] in MARKETS and r["product_type"] in PRODUCT_NAMES for r in markets
        ),
        "mock_foreign_keys": all(r["market_ref"] in market_ids for r in scenarios + weeks)
        and all(r["scenario_ref"] in scenario_ids for r in weeks),
        "mock_issue_free_or_held": run.accounting["radar_mock"]["review"]
        == run.evidence["radar_mock"]["week_issue_count"],
    }


def unit_checks(run, data):
    """Confirmed units need a matching publisher screen; open answers stay out of staging."""
    trade, market = data.get("trade_monthly_staging", []), data.get("market_size_staging", [])
    candidates = data.get("market_size_unit_candidates", [])
    register = data["unit_confirmation_register"]
    approved = [r for r in register if r["service_approval"] == "APPROVED"]
    seen = run.evidence["unit_confirmations"]
    screens = [(s["rows_equal"], s["rows_compared"]) for s in seen.get("customs_screen", [])]
    screens += [(s["cells_equal"], s["cells_compared"]) for s in seen.get("khiss_screen", [])]
    return {
        "confirmed_units_match_publisher_screen": all(
            r["dataset"] == "trade_monthly_staging"
            and r["official_basis_status"] == "PUBLISHER_SCREEN_UNIT_AND_VALUES_MATCH"
            for r in approved
        ),
        "trade_units_confirmed_and_converted": all(
            (r["source_amount_unit"], r["source_weight_unit"]) == ("thousand_USD", "tonne")
            and all(
                number(r[f"{flow}_{kind}"]) == number(r[f"{flow}_{native}"]) * 1000
                for flow in ("export", "import")
                for kind, native in [
                    ("amount_usd", "amount_native"),
                    ("weight_kg", "weight_native"),
                ]
            )
            for r in trade
        ),
        "market_size_units_stay_null": all(
            r["currency"] is None and r["scale"] is None for r in market
        ),
        "market_size_candidates_cover_staging": len(candidates) == len(market),
        "open_unit_answers_not_applied": all(
            r["service_approval"] == "PENDING" and r["applied_to_staging"] is False
            for r in candidates + [r for r in register if r not in approved]
        ),
        "official_screens_equal_supplied_csv": all(a == b for a, b in screens),
    }


def cross_checks(run, baseline=None, expected=()):
    data, checks = all_rows(run), {}
    if "review_corpus" in run.accounting:
        checks |= review_checks(run, data)
    if "marketing_calendar" in run.accounting:
        checks |= calendar_checks(run, data) | occurrence_checks(run, data)
    if "product_master" in run.accounting:
        checks |= product_master_checks(run, data)
    if "manufacturers" in run.accounting:
        checks |= manufacturer_review_checks(data)
    if "radar_mock" in run.accounting:
        checks |= mock_checks(run, data)
    if "unit_confirmation_register" in run.tables:
        checks |= unit_checks(run, data)
    # A processor that stopped half way may leave tables without row accounting.
    checks["no_processor_stopped"] = not run.failures
    # Location, not only the marker, must keep simulation apart from observations.
    checks["mock_only_in_mock_folder"] = all(
        name.startswith("radar_mock_") == meta.get("relative_file", "").startswith("mock_datasets/")
        for name, meta in run.tables.items()
    )
    checks["no_mock_marker_in_real_data"] = not any(
        "is_mock" in row
        for name, rows in data.items()
        if not name.startswith("radar_mock_")
        for row in rows
    )
    checks["every_table_in_catalog"] = set(run.tables) <= set(catalog())
    broken = unresolved_foreign_keys(run, data) if checks["every_table_in_catalog"] else []
    checks["catalog_foreign_keys_resolve"] = not broken
    regression = baseline_check(run, baseline, expected)
    if regression:
        checks["no_unexpected_dataset_change"] = all(
            r["equal"] or r["change_expected"] for r in regression
        )
    run.evidence["extended_quality"] = {
        "checks": [{"check": k, "pass": bool(v)} for k, v in checks.items()],
        "passed": sum(map(bool, checks.values())),
        "total": len(checks),
        "unresolved_foreign_keys": broken,
        "previous_dataset_regression": regression,
    }
