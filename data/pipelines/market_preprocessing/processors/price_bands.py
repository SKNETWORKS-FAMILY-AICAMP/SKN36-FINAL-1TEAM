from collections import Counter, defaultdict
from decimal import Decimal

from ..common.manifest import counts
from ..common.normalization import POLICY
from ..common.provenance import stable_id
from ..common.validation import quantile


def process(run, observations):
    stats, groups = counts(), defaultdict(list)
    valid_observations = []
    stats["input"] = len(observations)
    for row in observations:
        if row["price"] is None or row["price"] <= 0 or not row["currency"]:
            stats["review"] += 1
            is_range = row["displayed_price_low"] is not None and row["price"] is None
            reason = "price_range_listing" if is_range else "invalid_price"
            run.reject("price_bands", row["source_id"], row["source_row"], reason)
            continue
        # Unknown volume is never pooled into a supposedly comparable price distribution.
        key = (
            row["country"],
            row["product_type"],
            row["platform"],
            row["currency"],
            row["snapshot_key"],
            row["volume_value"],
            row["volume_unit"],
        )
        groups[key].append(row)
        valid_observations.append(row)
        stats["clean"] += 1
    bands = []
    for key, group in groups.items():
        values = [r["price"] for r in group]
        shops = Counter(r["shop_id"] for r in group if r["shop_id"])
        bands.append(
            {
                "group_id": stable_id(*key),
                "country": key[0],
                "product_type_candidate": key[1],
                "platform": key[2],
                "currency": key[3],
                "snapshot_key": key[4],
                "volume_value": key[5],
                "volume_unit": key[6],
                "price_kind": "displayed_listing",
                "min": min(values),
                "q25": quantile(values, Decimal("0.25")),
                "median": quantile(values, Decimal("0.5")),
                "q75": quantile(values, Decimal("0.75")),
                "max": max(values),
                "sample_count": len(values),
                "shop_count": len(shops),
                "largest_shop_pct": Decimal(max(shops.values())) / len(group) * 100
                if shops
                else None,
                "sample_status": "SMALL_SAMPLE_DO_NOT_SERVE"
                if len(values) < POLICY["price_band_min_samples"]
                else "REFERENCE_ONLY_NOT_NATIONAL_PRICE",
                "comparability": "same_declared_title_volume_candidate_unverified"
                if key[5] is not None
                else "UNSTANDARDIZED_VOLUME_NOT_COMPARABLE",
                "validation_status": "WARNING_LEXICAL_TYPE_UNVERIFIED_PERIOD",
            }
        )
    stats["aggregate"] = len(bands)
    run.table(
        "price_observations_staging",
        valid_observations,
        keys=["country", "product_id", "snapshot_key"],
        notes="Displayed listing price, not GMV/units or national representative price",
    )
    run.table(
        "price_bands_staging",
        bands,
        keys=["group_id"],
        notes="NULL volume groups are descriptive audit distributions, not comparable market bands",
    )
    run.finish_dataset(
        "price_bands",
        stats,
        "WARNING" if bands else "BLOCKED",
        "Local currencies only; no FX or density/volume assumptions",
    )
