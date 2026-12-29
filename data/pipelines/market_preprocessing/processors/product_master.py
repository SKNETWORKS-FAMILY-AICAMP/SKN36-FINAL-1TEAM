"""One row per product: monthly listings plus the products seen only in the review files."""

import re
from collections import defaultdict

from ..common.manifest import counts
from ..common.provenance import stable_id
from .review_corpus import resolve_type

DATASET = "product_master"
PLATFORM = "TikTok Shop"


def master_row(key, kind, listing, monthly):
    return {
        "product_ref": stable_id(*key),
        "platform": PLATFORM,
        "country": key[0],
        "product_id": key[1],
        "product_type": kind,
        **listing["details"],
        "has_monthly_metrics": monthly,
        "source_id": listing["source_id"],
        "source_row": listing["source_row"],
        "validation_status": "WARNING_TYPE_NOT_CHECKED_BY_A_PERSON",
    }


def latest(listings):
    """The listing from the newest month named in its path; the order is otherwise fixed."""

    def order(listing):
        month = re.findall(r"20\d{2}-\d{2}", listing["path"])
        return (max(month, default=""), listing["source_id"], listing["source_row"])

    return max(listings, key=order)


def process(run, products, listings, reviewed):
    """`listings`: every raw listing per product. `reviewed`: products with usable reviews."""
    stats, rows, months = counts(), [], defaultdict(list)
    for row in products:
        months[row["country"], row["product_id"]].append(row)
    stats["input"] = len(products) + len(reviewed)
    for key, group in months.items():
        if len({r["product_type"] for r in group}) > 1:
            stats["review"] += len(group)
            for r in group:
                run.reject(DATASET, r["source_id"], r["source_row"], "type_differs_across_months")
            continue
        stats["duplicates"] += len(group) - 1
        row = max(group, key=lambda r: (r["period_candidate"] or "", r["snapshot_key"]))
        place = (row["source_id"], row["source_row"])
        listing = next(m for m in listings[key] if (m["source_id"], m["source_row"]) == place)
        rows.append(master_row(key, row["product_type"], listing, True))
    for key in sorted(reviewed):
        if key in months:
            stats["duplicates"] += 1
            continue
        rows.append(master_row(key, resolve_type(listings[key])[0], latest(listings[key]), False))
    stats["clean"] = len(rows)
    run.table(
        "product_master_staging",
        rows,
        keys=["country", "product_id"],
        notes="Usable products only; no price or sales. Those stay in fastmoss_products_staging",
    )
    run.evidence[DATASET] = {
        "with_monthly_metrics": sum(r["has_monthly_metrics"] for r in rows),
        "review_only": sum(not r["has_monthly_metrics"] for r in rows),
        "missing_values": {
            k: sum(r[k] is None for r in rows)
            for k in ["title", "shop_id", "shop_name", "platform_category", "launch_date"]
        },
    }
    run.finish_dataset(DATASET, stats, "WARNING", "Staging only; types not checked by a person")
