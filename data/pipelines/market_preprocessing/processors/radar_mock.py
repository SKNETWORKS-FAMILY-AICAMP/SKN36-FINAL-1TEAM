"""Normalize only the delivered simulation. Never generate or repair observations."""

import json
import math
from datetime import date, timedelta
from decimal import ROUND_HALF_UP, Decimal

from ..common.manifest import counts
from ..common.normalization import PRODUCT_NAMES, country
from ..common.provenance import stable_id
from ..common.readers import text


def strict_json(path):
    def unique_pairs(pairs):
        result = {}
        for key, value in pairs:
            if key in result:
                raise ValueError("duplicate JSON key")
            result[key] = value
        return result

    return json.loads(text(path), object_pairs_hook=unique_pairs)


def half_up(value):
    return float(value.quantize(Decimal("0.1"), ROUND_HALF_UP))


def formula_issues(week):
    """Recompute the two formulas stated in the delivered file; never write the result back."""
    issues = []
    forecast = Decimal(str(week["forecast_sales"]))
    if forecast <= 0:
        return ["forecast_not_positive"]
    if half_up(Decimal(str(week["stock"])) / forecast * 7) != week["stock_days"]:
        issues.append("stock_days_formula")
    difference = Decimal(str(week["sales"])) - forecast
    if half_up(difference / forecast * 100) != week["vs_forecast_pct"]:
        issues.append("vs_forecast_formula")
    if week["lost_sales"] > 0 and week["stock"] > 0:
        issues.append("lost_sales_with_stock_left")
    return issues


def week_issues(week, position, previous, initial_stock):
    """Contradictions inside one week and against the week before. Nothing is repaired."""
    reasons = []
    try:
        day = date.fromisoformat(week["week_start"])
        if type(week.get("week")) is not int or week["week"] != position:
            reasons.append("week_sequence")
        if previous and day != date.fromisoformat(previous["week_start"]) + timedelta(days=7):
            reasons.append("missing_or_out_of_order_week")
        for field, value in week.items():
            if field in {"is_mock", "week_start"}:
                continue
            if type(value) not in {int, float} or not math.isfinite(value):
                reasons.append("invalid_numeric:" + field)
            elif field != "vs_forecast_pct" and value < 0:
                reasons.append("negative:" + field)
        if not 0 <= week.get("rating", -1) <= 5:
            reasons.append("rating_range")
        if week.get("is_mock") is not True:
            reasons.append("missing_mock_marker")
        opening = previous["stock"] if previous else initial_stock
        if opening is not None and week["stock"] != opening + week["inbound"] - week["sales"]:
            reasons.append("stock_balance")
        if previous:
            if week["review_count"] < previous["review_count"]:
                reasons.append("cumulative_reviews_decreased")
            if week["on_order"] != previous["on_order"] + week["ordered"] - week["inbound"]:
                reasons.append("on_order_balance")
        reasons.extend(formula_issues(week))
    except (ValueError, KeyError, TypeError):
        reasons.append("invalid_date_or_structure")
    return reasons


def process(run, path):
    data = strict_json(path)
    if data.get("is_mock") is not True or not isinstance(data.get("markets"), dict):
        raise ValueError("Delivered mock marker/market structure required")
    source = next(s for s in run.inventory if s["path"] == str(path))
    stats, markets, scenarios, weeks = counts(), [], [], []
    issues, preserved_summaries = [], []
    for market_key, market in data["markets"].items():
        c, kind = country(market.get("country_iso3")), market.get("product_type")
        in_scope = bool(c and kind in PRODUCT_NAMES)
        market_ref = stable_id("mock", market_key)
        if in_scope:
            markets.append(
                {
                    "market_ref": market_ref,
                    "original_market_id": market_key,
                    "country": c,
                    "product_type": kind,
                    "product_name": market.get("product_name"),
                    "is_mock": True,
                    "data_source_type": "delivered_mock",
                    "source_id": source["source_id"],
                    "channel_claim": market.get("channel"),
                    "assumptions": market.get("borrowed_assumptions", []),
                    "market_settings": market.get("market_settings", {}),
                }
            )
        for scenario in market.get("scenarios", []):
            sid = scenario.get("scenario_id")
            scenario_ref = stable_id(market_ref, sid)
            if in_scope:
                scenarios.append(
                    {
                        "scenario_ref": scenario_ref,
                        "market_ref": market_ref,
                        "scenario_id": sid,
                        "scenario_name": scenario.get("scenario_name"),
                        "description": scenario.get("description"),
                        "is_mock": True,
                        "initial_stock": scenario.get("initial_stock"),
                        "initial_review_count": scenario.get("initial_review_count"),
                        "events": scenario.get("events", []),
                        "summary_original": scenario.get("summary", {}),
                        "source_id": source["source_id"],
                    }
                )
            previous = None
            for position, week in enumerate(scenario.get("weeks", []), 1):
                stats["input"] += 1
                if not in_scope:
                    stats["excluded"] += 1
                    run.reject(
                        "radar_mock", source["source_id"], position, "market_type_scope_excluded"
                    )
                    continue
                key = week.get("week")
                reasons = week_issues(week, position, previous, scenario.get("initial_stock"))
                previous = week
                if reasons:
                    stats["review"] += 1
                    for reason in reasons:
                        run.reject("radar_mock", source["source_id"], position, reason)
                    issues.append({"scenario_ref": scenario_ref, "week": key, "reasons": reasons})
                else:
                    stats["clean"] += 1
                weeks.append(
                    {
                        "observation_ref": stable_id(scenario_ref, position),
                        "scenario_ref": scenario_ref,
                        "market_ref": market_ref,
                        "source_id": source["source_id"],
                        "source_row": position,
                        "source_json_path": (
                            f"$.markets.{market_key}.scenarios.{sid}.weeks[{position - 1}]"
                        ),
                        "is_mock": True,
                        "data_source_type": "delivered_mock",
                        **week,
                        "validation_status": "REVIEW_REQUIRED"
                        if reasons
                        else "STRUCTURE_VALIDATED",
                    }
                )
            if in_scope and scenario.get("weeks"):
                last = scenario["weeks"][-1]
                summary = scenario.get("summary", {})
                differences = [
                    k
                    for k in ["sales", "stock", "on_order", "week"]
                    if k in summary and summary[k] != last.get(k)
                ]
                preserved_summaries.append(
                    {"scenario_ref": scenario_ref, "summary_last_week_mismatches": differences}
                )
    stats["aggregate"] = len(scenarios)
    for name, rows, keys in [
        ("radar_mock_markets", markets, ["market_ref"]),
        ("radar_mock_scenarios", scenarios, ["scenario_ref"]),
        ("radar_mock_weeks", weeks, ["observation_ref"]),
    ]:
        run.table(
            name,
            rows,
            keys=keys,
            storage="mock_datasets",
            notes="Delivered simulation only; no generated or repaired values",
        )
    index_ids = [m.get("market_id") for m in data.get("market_index", [])]
    run.evidence["radar_mock"] = {
        "market_index_matches_markets": sorted(index_ids) == sorted(data["markets"]),
        "summary_mismatch_scenarios": sum(
            bool(s["summary_last_week_mismatches"]) for s in preserved_summaries
        ),
        "week_range": [
            min((w["week_start"] for w in weeks), default=None),
            max((w["week_start"] for w in weeks), default=None),
        ],
        "scenario_ids": sorted({s["scenario_id"] for s in scenarios}),
        "assumption_kinds": {
            k: v.get("kind") for k, v in data.get("assumptions", {}).items() if isinstance(v, dict)
        },
        "delivered_file_sha256": source["sha256"],
        "formulas_rechecked": ["stock", "on_order", "stock_days", "vs_forecast_pct"],
        "top_keys": list(data),
        "original_market_count": len(data["markets"]),
        "retained_market_count": len(markets),
        "scenario_count": len(scenarios),
        "week_issue_count": len(issues),
        "issues": issues,
        "summary_checks": preserved_summaries,
        "original_units": data.get("units"),
        "supplied_assumptions": data.get("assumptions"),
        "existing_validation_claims_not_independently_proven": data.get("not_validated"),
        "training_scope": "UI/scenario/IO prototype only; never real forecasting performance",
    }
    run.finish_dataset(
        "radar_mock",
        stats,
        "WARNING" if stats["review"] else "PASS",
        "Mock-only structural normalization, no new observations generated",
    )
