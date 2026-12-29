import hashlib
import re
from collections import Counter
from datetime import date

from ..common.inventory import unique_sources
from ..common.manifest import counts
from ..common.normalization import country, identifier, number
from ..common.readers import json_data
from ..common.validation import deduplicate


def process(run, links):
    stats, seen, metadata, distribution = counts(), [], [], Counter()
    reasons = Counter()
    for source, path in unique_sources(
        run, lambda s: s["format"] == ".json" and "fastmoss" in s["relative_path"].lower()
    ):
        data = json_data(path)
        if not isinstance(data, dict) or not isinstance(data.get("reviews"), list):
            continue
        context = re.search(r"([A-Z]{3})_(\d+)_", path.name)
        c = country(context[1]) if context else None
        pid = identifier(context[2]) if context else None
        for line, row in enumerate(data["reviews"], 1):
            stats["input"] += 1
            rid = identifier(row.get("review_id"))
            content = str(row.get("review_text") or "").strip()
            fingerprint = hashlib.sha256(content.encode()).hexdigest()
            if not c:
                stats["excluded"] += 1
                run.reject("fastmoss_reviews", source["source_id"], line, "country_unresolved")
                continue
            try:
                rating = number(row.get("rating"))
                if (
                    rating is None
                    or rating < 1
                    or rating > 5
                    or rating != rating.to_integral_value()
                    or not rid
                ):
                    raise ValueError("bad rating/id")
                review_date = date.fromisoformat(row["review_date"])
                if review_date > date.fromisoformat(run.started[:10]):
                    raise ValueError("future date")
            except (KeyError, ValueError):
                stats["review"] += 1
                run.reject("fastmoss_reviews", source["source_id"], line, "invalid_review_metadata")
                continue
            types = links.get((c, pid), set())
            kind = next(iter(types)) if len(types) == 1 else None
            quality = (
                "empty"
                if not content
                else "short_text_manual_review"
                if len(re.sub(r"[\W_]+", "", content)) < 3
                else "content_present"
            )
            reasons[quality] += 1
            # Metadata is safe for internal validation; IDs/text/authors never leave memory.
            seen.append(
                {
                    "private_key": (c, rid),
                    "private_signature": (pid, str(rating), review_date.isoformat(), fingerprint),
                    "private_pid": pid,
                    "source_id": source["source_id"],
                    "source_row": line,
                    "country_context": c,
                    "product_type_candidate": kind,
                    "rating": rating,
                    "review_date": review_date.isoformat(),
                    "quality": quality,
                    "product_link_status": "candidate" if kind else "unresolved",
                    "expectation_vs_usage": None,
                    "shipping_vs_product": None,
                    "topic": None,
                    "validation_status": "WARNING_MANUAL_SEMANTIC_REVIEW_REQUIRED",
                }
            )
    cleaned, conflicts, stats["duplicates"] = deduplicate(
        seen, ["private_key"], ignored=["source_id", "source_row"]
    )
    stats["review"] += len(conflicts)
    for row in conflicts:
        run.reject("fastmoss_reviews", row["source_id"], row["source_row"], "review_id_conflict")
    for row in cleaned:
        public = {k: v for k, v in row.items() if not k.startswith("private_")}
        metadata.append(public)
        if not row["product_type_candidate"] or row["quality"] != "content_present":
            stats["review"] += 1
            run.reject(
                "fastmoss_reviews",
                row["source_id"],
                row["source_row"],
                "unresolved_product_link" if not row["product_type_candidate"] else row["quality"],
            )
        else:
            stats["clean"] += 1
            distribution[
                (row["country_context"], row["product_type_candidate"], str(row["rating"]))
            ] += 1
    aggregates = [
        {
            "country": k[0],
            "product_type_candidate": k[1],
            "rating": k[2],
            "review_count": v,
            "validation_status": "WARNING",
        }
        for k, v in sorted(distribution.items())
    ]
    stats["aggregate"] = len(aggregates)
    run.table(
        "review_metadata_audit",
        metadata,
        keys=["source_id", "source_row"],
        notes="No text, review IDs, product IDs, usernames, or semantic topic claims",
    )
    run.table(
        "review_aggregates_staging",
        aggregates,
        keys=["country", "product_type_candidate", "rating"],
        status="BLOCKED",
        notes="Not public/AI-ready; DB and permissions unverified",
    )
    run.evidence["reviews"] = {
        "quality_counts": dict(reasons),
        "unique_products_in_memory": len({v["private_pid"] for v in cleaned}),
        "max_product_share_pct": max(Counter(v["private_pid"] for v in cleaned).values())
        * 100
        / len(cleaned)
        if cleaned
        else None,
        "semantic_classification": "BLOCKED: no validated multilingual labelled criteria",
        "expectation_usage_shipping_seller": "UNKNOWN; not inferred by keyword guesses",
    }
    run.finish_dataset(
        "fastmoss_reviews",
        stats,
        "BLOCKED",
        "Metadata validation executed; source review corpus/DB/rights/topic evidence missing",
    )
