"""FastMoss listings: one row per country, product and month, plus the listing price."""

import re
from collections import Counter, defaultdict
from decimal import Decimal
from pathlib import Path, PurePosixPath

from ..common.inventory import unique_sources
from ..common.manifest import counts
from ..common.normalization import (
    POLICY,
    country,
    displayed_price_ends,
    identifier,
    number,
    volume_claim,
)
from ..common.product_types import ACCEPTED, OUT_OF_SCOPE, product_type
from ..common.readers import product_records, records

DATASET = "fastmoss_products"
KEY = ["country", "product_id", "snapshot_key"]
# Facts of the month. Two collections of one month must agree on these; the price may move.
MONTH_FACTS = ["product_type", "currency", "period_units_sold"]
# A currency check only: listings with few sales and a wider gap say nothing about the currency.
GMV_CHECK_MIN_UNITS, GMV_TOLERANCE = 20, Decimal("0.3")

# Listings delivered with the reviews carry the requested month in the file name.
LISTING_FOLDER, FILE_MONTH = "상품찾기", re.compile(r"_(20\d{2}-(?:0[1-9]|1[0-2]))_\d+\.json$")
# The labelled ranking first, then a labelled file, then a month proven by equal sales.
BASIS_ORDER = ["folder_label", "file_label", "same_monthly_sales_as_labelled_folder", "unknown"]
OLDER_MONTH_PRICE = "request_day_price_not_of_this_month"

CSV_FACTS = ["floor_price", "period_units_sold", "period_gmv"]
CSV_COLUMNS = {"country", "product_id", *CSV_FACTS}


def is_listing_file(source, review_root):
    if source["format"] != ".json":
        return False
    if review_root and Path(source["path"]).is_relative_to(review_root):
        return LISTING_FOLDER in source["relative_path"]
    return "fastmoss" in source["relative_path"].lower()


def read_listings(run, review_root=None):
    """Return (source, line, folder, raw row) of every product listing.

    A file with its own month gets a separate folder key, so it never lends that month to others.
    """
    found, unreadable = [], []
    for source, path in unique_sources(run, lambda s: is_listing_file(s, review_root)):
        try:
            data = product_records(path)
        except (ValueError, AttributeError):
            unreadable.append(source["source_id"])
            continue
        folder = f"{source['input_index']}:{PurePosixPath(source['relative_path']).parent}"
        if label := FILE_MONTH.search(source["relative_path"]):
            folder += f"#{label[1]}"
        for line, row in enumerate(data, 1):
            if isinstance(row, dict) and "product_id" in row:
                found.append((source, line, folder, row))
    return found, unreadable


def folder_periods(listings):
    """Month of each folder: its own label, or proven by identical monthly sales.

    A folder without a month gets one only when every product it shares with a labelled folder has
    the same period_units_sold, over enough products that this cannot be chance.
    """
    units, periods = defaultdict(dict), {}
    for _, _, folder, row in listings:
        label = re.search(r"(?:^|[:/#])(\d{4}-\d{2})(?:/|$)", folder)
        basis = "file_label" if "#" in folder else "folder_label"
        periods[folder] = (label[1], basis) if label else (None, "unknown")
        units[folder][row.get("region"), str(row["product_id"])] = row.get("period_units_sold")
    # Only a whole labelled folder can prove a month; single files are too few to compare.
    labelled = [f for f, (_, basis) in periods.items() if basis == "folder_label"]
    unlabelled = [f for f, (month, _) in periods.items() if not month]
    evidence = []
    for folder in sorted(unlabelled):
        for reference in sorted(labelled):
            shared = units[folder].keys() & units[reference].keys()
            equal = sum(units[folder][k] == units[reference][k] for k in shared)
            evidence.append(
                {"folder": folder, "reference": reference, "shared": len(shared), "equal": equal}
            )
            if len(shared) >= POLICY["period_match_min_products"] and equal == len(shared):
                periods[folder] = (periods[reference][0], "same_monthly_sales_as_labelled_folder")
                break
    return periods, evidence


def normalize(source, line, row, period, basis, kind):
    currency = row.get("currency_code")
    units, gmv = number(row.get("period_units_sold")), number(row.get("period_gmv"))
    raw_price = number(row.get("floor_price"))
    low, high = displayed_price_ends(row.get("price_display", ""), currency, raw_price)
    if any(v is not None and v < 0 for v in [units, gmv, raw_price, low]):
        raise ValueError("negative")
    if units is not None and units != units.to_integral_value():
        raise ValueError("noninteger units")
    amount = low if low == high else None
    volume, volume_unit = volume_claim(row.get("title", ""))
    return {
        "country": country(row.get("region")),
        "product_id": identifier(row["product_id"]),
        "snapshot_key": period or "unknown:" + source["sha256"][:12],
        "period_candidate": period,
        "period_basis": basis,
        "product_type": kind,
        "currency": currency,
        "displayed_price": amount,
        "displayed_price_low": low,
        "displayed_price_high": high,
        "raw_floor_price": raw_price,
        "observed_raw_to_display_ratio": raw_price / low if raw_price is not None and low else None,
        "period_units_sold": units,
        "period_gmv_raw": gmv,
        "gmv_unit_verified": None,
        "gmv_currency_estimate": currency if gmv is not None else None,
        "realized_average_price": None,
        "shop_id": identifier(row.get("shop", {}).get("shop_id")),
        "volume_value": volume,
        "volume_unit": volume_unit,
        "volume_evidence": "single_title_label_claim_unverified" if volume else None,
        "source_id": source["source_id"],
        "source_row": line,
        "validation_status": "WARNING_LEXICAL_TYPE_AND_PERIOD_CANDIDATE",
    }


def merge_months(run, stats, candidates):
    """One row per product and month. The labelled ranking response has priority for the price."""
    groups, cleaned = defaultdict(list), []
    for row in candidates:
        groups[tuple(row[k] for k in KEY)].append(row)
    for group in groups.values():
        if len({tuple(str(r[k]) for k in MONTH_FACTS) for r in group}) > 1:
            stats["review"] += len(group)
            for r in group:
                run.reject(DATASET, r["source_id"], r["source_row"], "snapshot_conflict")
            continue
        stats["duplicates"] += len(group) - 1
        first = min(
            group,
            key=lambda r: (
                BASIS_ORDER.index(r["period_basis"]),
                r["source_id"],
                r["source_row"],
            ),
        )
        prices = {(r["displayed_price_low"], r["displayed_price_high"]) for r in group}
        cleaned.append({**first, "listing_count": len(group), "price_variant_count": len(prices)})
    return cleaned


def mark_price_basis(products):
    """Responses for an older month repeat the price of the day of the request, not of that month.

    Sales differ from month to month while price and title stay the same. So only the newest
    month feeds prices; older rows keep the value with a marker.
    """
    newest = max((r["period_candidate"] for r in products if r["period_candidate"]), default=None)
    for row in products:
        older = row["period_candidate"] is not None and row["period_candidate"] < newest
        row["price_basis"] = OLDER_MONTH_PRICE if older else "newest_response"
    return [r for r in products if r["price_basis"] != OLDER_MONTH_PRICE]


def sales_share(products):
    groups, result = defaultdict(list), []
    for row in products:
        groups[(row["country"], row["snapshot_key"])].append(row)
    for (market, period), group in groups.items():
        complete = all(r["period_units_sold"] is not None for r in group)
        total = sum((r["period_units_sold"] or Decimal(0) for r in group), Decimal(0))
        for kind in sorted({r["product_type"] for r in group}):
            subset = [r for r in group if r["product_type"] == kind]
            units = sum((r["period_units_sold"] or Decimal(0) for r in subset), Decimal(0))
            result.append(
                {
                    "country": market,
                    "snapshot_key": period,
                    "product_type": kind,
                    "product_count": len(subset),
                    "period_units_sold": units if complete else None,
                    "unit_share_pct": units / total * 100 if complete and total else None,
                    "gmv_share_pct": None,
                    "scope": "accepted_lexical_candidates_only_not_national_market",
                    "validation_status": "WARNING_REVIEW_REQUIRED",
                }
            )
    return result


def gmv_currency_check(products):
    """How often GMV / units lands near the displayed local price, per currency.

    This supports the local-currency estimate. It says nothing about tax, refunds or discounts.
    """
    found = defaultdict(lambda: [0, 0])
    for row in products:
        units, gmv, low = (
            row[k] for k in ["period_units_sold", "period_gmv_raw", "displayed_price_low"]
        )
        if not gmv or not low or units is None or units < GMV_CHECK_MIN_UNITS:
            continue
        near = low * (1 - GMV_TOLERANCE) <= gmv / units
        near = near and gmv / units <= row["displayed_price_high"] * (1 + GMV_TOLERANCE)
        found[row["currency"]][0] += 1
        found[row["currency"]][1] += near
    return [
        {"currency": k, "products_compared": n, "near_displayed_price": near}
        for k, (n, near) in sorted(found.items())
    ]


def csv_check(run, listings, periods):
    """Compare the flattened CSV with the JSON of the labelled month folders, row by row."""
    raw = Counter(
        (
            country(row.get("region")),
            identifier(row["product_id"]),
            *(number(row.get(k)) for k in CSV_FACTS),
        )
        for _, _, folder, row in listings
        if periods[folder][1] == "folder_label"
    )
    result = []
    for source, path in unique_sources(run, lambda s: CSV_COLUMNS <= set(s["columns"])):
        flat = Counter(
            (
                country(row["country"]),
                identifier(row["product_id"]),
                *(number(row[k]) for k in CSV_FACTS),
            )
            for row in records(path)
        )
        result.append(
            {
                "file": source["relative_path"],
                "csv_rows": flat.total(),
                "json_rows": raw.total(),
                "equal_rows": (flat & raw).total(),
            }
        )
    return result


def process(run, review_root=None):
    stats, candidates = counts(), []
    categories, bases, unknown_month = Counter(), Counter(), set()
    listings, unreadable = read_listings(run, review_root)
    periods, period_evidence = folder_periods(listings)
    for source, line, folder, row in listings:
        stats["input"] += 1
        category = row.get("category", {}).get("l3", {}).get("name", "")
        kind, basis = product_type(row.get("title", ""), category)
        categories[category] += 1
        bases[basis] += 1
        if not country(row.get("region")) or basis in OUT_OF_SCOPE:
            stats["excluded"] += 1
            reason = basis if country(row.get("region")) else "country_out_of_scope"
            run.reject(DATASET, source["source_id"], line, reason)
            continue
        if basis != ACCEPTED or not identifier(row["product_id"]):
            stats["review"] += 1
            reason = basis if basis != ACCEPTED else "invalid_product_id"
            run.reject(DATASET, source["source_id"], line, reason)
            continue
        delivered = review_root and Path(source["path"]).is_relative_to(review_root)
        if delivered and not periods[folder][0]:
            stats["review"] += 1
            unknown_month.add(source["source_id"])
            run.reject(DATASET, source["source_id"], line, "month_unknown")
            continue
        try:
            candidates.append(normalize(source, line, row, *periods[folder], kind))
        except ValueError:
            stats["review"] += 1
            run.reject(DATASET, source["source_id"], line, "invalid_number")
    cleaned = merge_months(run, stats, candidates)
    stats["clean"] = len(cleaned)
    priced = mark_price_basis(cleaned)
    shares = sales_share(cleaned)
    stats["aggregate"] = len(shares)
    run.table(
        "fastmoss_products_staging", cleaned, keys=KEY, notes="Not service-approved classification"
    )
    run.table(
        "fastmoss_sales_share_staging", shares, keys=["country", "snapshot_key", "product_type"]
    )
    ratios = Counter(
        (r["currency"], str(r["observed_raw_to_display_ratio"]))
        for r in cleaned
        if r["observed_raw_to_display_ratio"] is not None
    )
    run.evidence["fastmoss_prices"] = {
        "observed_ratios_not_global_conversion_rules": [
            {"currency": k[0], "ratio": k[1], "count": v} for k, v in sorted(ratios.items())
        ],
        "platform_categories": dict(categories),
        "product_type_basis_counts": dict(bases),
        "folder_periods": {k: {"month": m, "basis": b} for k, (m, b) in periods.items()},
        "period_match_evidence": period_evidence,
        "csv_check": csv_check(run, listings, periods),
        "sources_held_without_month": sorted(unknown_month),
        "listings_per_month": dict(sorted(Counter(r["snapshot_key"] for r in cleaned).items())),
        "unreadable_sources": unreadable,
        "classification": "Title and platform category must agree; not manually confirmed",
        "gmv": POLICY["unit_decisions"]["fastmoss_gmv"],
        "gmv_currency_check": gmv_currency_check(priced),
    }
    run.finish_dataset(
        DATASET,
        stats,
        "WARNING" if cleaned else "BLOCKED",
        "Staging only; types not checked by a person. No FastMoss DB, checked against the CSV",
    )
    prices = [
        {
            **row,
            "platform": "TikTok Shop",
            "price_kind": "displayed_listing",
            "price": row["displayed_price"],
        }
        for row in priced
    ]
    links = defaultdict(set)
    for row in cleaned:
        links[(row["country"], row["product_id"])].add(row["product_type"])
    return cleaned, prices, links
