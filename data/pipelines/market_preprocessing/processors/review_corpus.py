"""Delivered review corpus. Keep legacy audit tables and product preprocessing unchanged."""

import hashlib
import re
from collections import Counter, defaultdict
from datetime import UTC, date, datetime
from pathlib import Path

from ..common.language_hint import language_hint
from ..common.manifest import counts, json_write
from ..common.normalization import (
    COUNTRIES,
    PRODUCT_NAMES,
    country,
    identifier,
    number,
    volume_claim,
)
from ..common.product_types import ACCEPTED, OUT_OF_SCOPE, product_type
from ..common.provenance import stable_id
from ..common.readers import json_data, records
from ..common.review_privacy import clean_text, script_hint, write_internal

DATASET = "review_corpus"
LINKED = "exact_country_product_id"
TARGET_TYPES = {name: code for code, name in PRODUCT_NAMES.items()} | {"클렌저": "cleanser"}
BIASED_ORDER = "rating asc"


def review_pages(data):
    if not isinstance(data, dict):
        return
    embedded = data.get("product", {})
    pid = identifier(data.get("product_id") or embedded.get("product_id"))
    market = country(data.get("country") or embedded.get("country") or embedded.get("region"))
    if isinstance(data.get("reviews"), list):
        yield data["reviews"], pid, market, None, "$.reviews", "unspecified"
    pages = data.get("pages", {})
    if isinstance(pages, list):
        pages = dict(enumerate(pages))
    if isinstance(pages, dict):
        for page_number, page in pages.items():
            if isinstance(page, dict) and isinstance(page.get("reviews"), list):
                yield (
                    page["reviews"],
                    pid,
                    market,
                    page.get("at"),
                    f"$.pages.{page_number}.reviews",
                    page.get("order") or "unspecified",
                )


def listing_details(row):
    """Descriptive fields of one raw listing. Empty text stays NULL."""
    shop, title = row.get("shop") or {}, (row.get("title") or "").strip()
    category = (row.get("category") or {}).get("l3") or {}
    volume, unit = volume_claim(title)
    return {
        "title": title or None,
        "shop_id": identifier(shop.get("shop_id")),
        "shop_name": (shop.get("shop_name") or "").strip() or None,
        "platform_category": (category.get("name") or "").strip() or None,
        "launch_date": row.get("launch_date") or None,
        "volume_value": volume,
        "volume_unit": unit,
    }


def product_index(run, review_root):
    index = defaultdict(list)
    for source in run.inventory:
        relative = source["relative_path"].lower()
        if source["format"] != ".json" or source["read_status"] != "PASS":
            continue
        is_new = bool(review_root) and Path(source["path"]).is_relative_to(review_root)
        if not is_new and "fastmoss" not in relative:
            continue
        data = json_data(Path(source["path"]))
        if isinstance(data, list):
            rows = data
        else:
            rows = data.get("list", [])
            if isinstance(data.get("product"), dict):
                rows = [*rows, data["product"]]
        for line, row in enumerate(rows, 1):
            if not isinstance(row, dict) or not identifier(row.get("product_id")):
                continue
            market = country(row.get("region") or row.get("country"))
            if not market:
                continue
            category = row.get("category", {}).get("l3", {}).get("name", row.get("l3", ""))
            kind, basis = product_type(row.get("title", ""), category)
            index[market, str(row["product_id"])].append(
                {
                    "kind": kind,
                    "basis": basis,
                    "source_id": source["source_id"],
                    "title": row.get("title"),
                    "existing_input": not is_new,
                    "source_row": line,
                    "path": source["relative_path"],
                    "details": listing_details(row),
                }
            )
    return index


def resolve_type(matches):
    """All listings seen for one product must give the same answer; otherwise hold it."""
    answers = {(m["kind"], m["basis"]) for m in matches}
    return next(iter(answers)) if len(answers) == 1 else (None, "type_differs_across_snapshots")


def target_list_check(run, pairs, resolved, requested, index, reviews_by_product):
    """Compare with the collector's target list. A cross-check only: its labels are never used."""
    received = any(Path(r["relative_path"]).name == "reviews_clean.csv" for r in run.inventory)
    for source in run.inventory:
        if not {"product_id", "country", "product_type", "담당"} <= set(source["columns"]):
            continue
        targets, rows = {}, records(Path(source["path"]))
        for row in rows:
            key = (country(row["country"]), identifier(row["product_id"]))
            targets[key] = TARGET_TYPES.get(row["product_type"])
        markets = defaultdict(set)
        for market, pid in targets:
            markets[pid].add(market)
        if len({k for k in targets if k in pairs}) == 0:
            continue
        labelled = [(resolved[p][0], targets[p]) for p in pairs if p in targets and resolved[p][0]]
        return {
            "source_id": source["source_id"],
            "file": source["relative_path"],
            "target_products": len(targets),
            "review_products": len(pairs),
            "review_products_in_target_list": sum(p in targets for p in pairs),
            "own_type_candidates_compared": len(labelled),
            "own_type_candidates_equal": sum(a == b for a, b in labelled),
            "usage": "cross-check only",
            "sha256": source["sha256"],
            "columns": source["columns"],
            "rows": len(rows),
            "id_not_19_digits": sum(not re.fullmatch(r"\d{19}", r["product_id"]) for r in rows),
            "id_changed_if_read_as_float": sum(
                str(int(float(r["product_id"]))) != r["product_id"]
                for r in rows
                if r["product_id"].isdigit()
            ),
            "duplicate_country_product": len(rows) - len(targets),
            "same_id_in_several_countries": sum(len(m) > 1 for m in markets.values()),
            "targets_in_raw_product_listings": sum(bool(index.get(k)) for k in targets),
            "targets_requested": sum(k in requested for k in targets),
            "targets_requested_without_reviews": sum(
                k in requested and not requested[k] for k in targets
            ),
            "reviews_linked": sum(n for k, n in reviews_by_product.items() if k in targets),
            "reviews_not_in_list": sum(
                n for k, n in reviews_by_product.items() if k[1] not in markets
            ),
            "reviews_country_conflict": sum(
                n for k, n in reviews_by_product.items() if k not in targets and k[1] in markets
            ),
            "products_not_in_list": Counter(
                resolved[p][0] or resolved[p][1] for p in pairs if p not in targets
            ),
            "reviews_clean_csv_received": received,
        }
    return {"status": "target list not supplied", "reviews_clean_csv_received": received}


def collected_time(value):
    if value is None:
        return None
    if isinstance(value, (int, float)):
        return datetime.fromtimestamp(value, UTC).isoformat()
    return datetime.fromisoformat(str(value).replace("Z", "+00:00")).isoformat()


def file_shape(data):
    if isinstance(data, list):
        return "product_list"
    if "pages" in data:
        return "paged_review_request"
    return "review_response_with_product" if "reviews" in data else "other"


def parse_review(raw, today):
    """Validated fields of one raw review. Raises when the rating or date is unusable."""
    normalized, pii = clean_text(raw.get("review_text"))
    rating = number(raw.get("rating"))
    if rating is None or not 1 <= rating <= 5 or rating != rating.to_integral_value():
        raise ValueError("rating")
    review_date = date.fromisoformat(raw["review_date"])
    if review_date > today:
        raise ValueError("future review")
    return {
        "rating": int(rating),
        "review_date": str(review_date),
        "text": normalized,
        "pii_flags": pii,
        "text_hash": hashlib.sha256(normalized.encode()).hexdigest(),
        "language": raw.get("language") or raw.get("lang"),
        "script_hint": script_hint(normalized),
    }


def read_reviews(run, review_root, stats):
    """Group every occurrence by country and review ID. Unusable rows are held, never repaired."""
    groups, requested = defaultdict(list), Counter()
    files, shapes, fields = [], Counter(), Counter()
    today = date.fromisoformat(run.started[:10])
    for source in run.inventory:
        path = Path(source["path"])
        if not path.is_relative_to(review_root) or source["format"] != ".json":
            continue
        data = json_data(path)
        shape = file_shape(data)
        shapes[shape] += 1
        file_rows = 0
        if shape == "paged_review_request":
            requested[country(data.get("country")), identifier(data.get("product_id"))] += 0
        for reviews, pid, market, at, location, order in review_pages(data):
            if shape == "paged_review_request":
                requested[market, pid] += len(reviews)
            for line, raw in enumerate(reviews, 1):
                stats["input"] += 1
                file_rows += 1
                fields.update(raw.keys())
                rid = identifier(raw.get("review_id"))
                if not rid:
                    stats["review"] += 1
                    run.reject(DATASET, source["source_id"], line, "missing_review_id")
                    continue
                try:
                    entry = parse_review(raw, today) | {"collected_at": collected_time(at)}
                except (ValueError, KeyError, OverflowError, OSError):
                    stats["review"] += 1
                    run.reject(DATASET, source["source_id"], line, "invalid_rating_date")
                    continue
                groups[(market, rid)].append(
                    entry
                    | {
                        "source_id": source["source_id"],
                        "source_row": line,
                        "json_path": location,
                        "pid": pid,
                        "country": market,
                        "order": order,
                        "review_key": stable_id(market, rid),
                    }
                )
        files.append(
            {
                "source_id": source["source_id"],
                "shape": shape,
                "review_occurrences": file_rows,
                "top_keys": list(data) if isinstance(data, dict) else None,
            }
        )
    return groups, requested, {"files": files, "shapes": shapes, "fields": fields}


def link_status_of(market, pid, matches):
    if not pid:
        return "missing_product_id"
    if not market:
        return "country_unresolved_or_out_of_scope"
    return LINKED if matches else "product_absent_in_local_raw_not_db_verdict"


def hold_reason(row, link_status, basis):
    if not row["text"]:
        return "empty_text"
    if row["pii_flags"]:
        return "pii_review"
    if len(row["text"]) < 3:
        return "short_text_review"
    return link_status if link_status != LINKED else basis


def assess(row, matches):
    """Return (link status, type, basis, outcome, reason) for one unique review."""
    market = row["country"]
    kind, basis = resolve_type(matches) if matches else (None, "product_not_found")
    link_status = link_status_of(market, row["pid"], matches)
    if not market or basis in OUT_OF_SCOPE:
        reason = basis if market else link_status
        return link_status, kind, basis, "excluded_from_service_scope", reason
    usable = len(row["text"]) >= 3 and not row["pii_flags"]
    if link_status == LINKED and basis == ACCEPTED and usable:
        return link_status, kind, basis, "conditional_internal_analysis_candidate", None
    return link_status, kind, basis, "review_required", hold_reason(row, link_status, basis)


def public_row(row, orders, assessment):
    """Metadata without text, author or raw review ID."""
    link_status, kind, basis, outcome, _ = assessment
    market, pid = row["country"], row["pid"]
    language, language_basis = language_hint(row["text"])
    copied = ["review_key", "country", "rating", "review_date", "collected_at", "source_id"]
    copied += ["source_row", "json_path", "language", "script_hint", "pii_flags"]
    return {k: row[k] for k in copied} | {
        "product_ref": stable_id(market, pid) if market and pid else None,
        "product_type_candidate": kind,
        "product_type_basis": basis,
        "product_link_status": link_status,
        "language_candidate": language,
        "language_candidate_basis": language_basis,
        "collection_orders": orders,
        "low_rating_sample_only": orders == [BIASED_ORDER],
        "text_length": len(row["text"]),
        "product_type_verified": None,
        "text_present": bool(row["text"]),
        "short_text_manual_review": len(row["text"]) < 3,
        "language_status": "source_provided" if row["language"] else "NOT_PROVIDED",
        "analysis_status": outcome,
        "sentiment": None,
        "topic": None,
    }


def link_row(row, public, matches):
    return {
        "review_key": row["review_key"],
        "product_ref": public["product_ref"],
        "official_product_id": row["pid"],
        "country": row["country"],
        "link_status": public["product_link_status"],
        "match_source_ids": sorted({m["source_id"] for m in matches}),
        "exists_in_previous_raw": any(m["existing_input"] for m in matches),
        "existing_db_status": "NO_DATABASE",
    }


def rating_counts(metadata):
    """Samples collected only by lowest rating would distort the distribution, so leave them out."""
    found = Counter(
        (r["country"], r["product_type_candidate"], r["rating"])
        for r in metadata
        if r["analysis_status"].startswith("conditional") and not r["low_rating_sample_only"]
    )
    return [
        {
            "country": market,
            "product_type_candidate": kind,
            "rating": rating,
            "review_count": count,
            "is_nationally_representative": False,
            "service_approval": "PENDING",
        }
        for (market, kind, rating), count in sorted(found.items())
    ]


def product_references(links, index):
    keys = {(r["country"], r["official_product_id"]) for r in links}
    result = []
    for key in sorted(k for k in keys if all(k)):
        matching = index.get(key, [])
        kind, basis = resolve_type(matching) if matching else (None, None)
        result.append(
            {
                "product_ref": stable_id(*key),
                "country": key[0],
                "official_product_id": key[1],
                "product_name_variants": sorted({m["title"] for m in matching if m["title"]}),
                "product_type_candidate": kind,
                "product_type_basis": basis,
                "source_ids": sorted({m["source_id"] for m in matching}),
                "product_url": None,
                "found_in_local_products": bool(matching),
            }
        )
    return result


def sample_status(usable, per_product):
    if not usable:
        return "NO_SAMPLE_NOT_ZERO_DEMAND"
    top = max(per_product.values())
    if len(usable) < 50 or len(per_product) < 3 or 2 * top > len(usable):
        return "small_or_concentrated_sample"
    return "observed_sample"


def coverage_rows(metadata):
    groups, coverage = defaultdict(list), []
    for row in metadata:
        groups[row["country"], row["product_type_candidate"]].append(row)
    for c in COUNTRIES:
        for kind in PRODUCT_NAMES:
            subset = groups[c["iso2"], kind]
            usable = [r for r in subset if r["analysis_status"].startswith("conditional")]
            per_product = Counter(r["product_ref"] for r in usable)
            dates = sorted(r["review_date"] for r in usable)
            top = max(per_product.values(), default=0)
            coverage.append(
                {
                    "country": c["iso2"],
                    "product_type_candidate": kind,
                    "retained_review_count": len(subset),
                    "conditional_analysis_count": len(usable),
                    "low_rating_sample_only_count": sum(
                        r["low_rating_sample_only"] for r in usable
                    ),
                    "product_count": len(per_product),
                    "top_product_share_pct": round(100 * top / len(usable), 1) if usable else None,
                    "first_review_date": dates[0] if dates else None,
                    "last_review_date": dates[-1] if dates else None,
                    "sample_status": sample_status(usable, per_product),
                }
            )
    return coverage


def process(run, review_root, internal_text=False):
    stats = counts()
    index = product_index(run, review_root)
    groups, requested, seen = read_reviews(run, review_root, stats)
    metadata, internal, links, provenance = [], [], [], []
    link_counts, basis_counts, text_groups = Counter(), Counter(), Counter()
    for group in groups.values():
        signatures = {(r["pid"], r["text_hash"], r["rating"], r["review_date"]) for r in group}
        if len(signatures) > 1:
            stats["review"] += len(group)
            link_counts["review_identity_or_content_conflict"] += len(group)
            for r in group:
                run.reject(DATASET, r["source_id"], r["source_row"], "same_id_conflict")
            continue
        stats["duplicates"] += len(group) - 1
        # Prefer an occurrence that recorded its request time; order is otherwise stable.
        row = min(group, key=lambda r: (r["collected_at"] is None, r["collected_at"] or ""))
        matches = index.get((row["country"], row["pid"]), [])
        assessment = assess(row, matches)
        public = public_row(row, sorted({r["order"] for r in group}), assessment)
        outcome, reason = assessment[3:]
        bucket = {"excluded_from_service_scope": "excluded", "review_required": "review"}
        stats[bucket.get(outcome, "clean")] += 1
        if reason:
            run.reject(DATASET, row["source_id"], row["source_row"], reason)
        link_counts[public["product_link_status"]] += 1
        basis_counts[public["product_type_basis"]] += 1
        text_groups[public["product_ref"], row["text_hash"], len(row["text"])] += 1
        metadata.append(public)
        links.append(link_row(row, public, matches))
        place = ["source_id", "source_row", "json_path", "collected_at"]
        provenance.append(
            {
                "review_key": row["review_key"],
                "sources": [{k: r[k] for k in place} for r in group],
            }
        )
        # Metadata and internal text are deliberately separate exports.
        internal.append(
            {
                "review_key": row["review_key"],
                "text_cleaned": row["text"],
                "pii_flags": row["pii_flags"],
                "analysis_status": outcome,
            }
        )
    ratings = rating_counts(metadata)
    stats["aggregate"] = len(ratings)
    write_tables(run, metadata, links, ratings, product_references(links, index))
    json_write(run.output / "review_provenance.json", provenance)
    if internal_text:
        run.evidence["restricted_reviews"] = write_internal(run, internal)
    run.evidence[DATASET] = {
        "product_type_basis_counts": dict(basis_counts),
        "target_list_crosscheck": crosscheck(run, links, index, requested),
        "repeated_long_text_extra_rows": sum(
            n - 1 for (_, _, length), n in text_groups.items() if n > 1 and length >= 20
        ),
        "reviews_before_2024": sum(r["review_date"] < "2024-01-01" for r in metadata),
        "low_rating_sample_only": sum(r["low_rating_sample_only"] for r in metadata),
        "file_shapes": dict(seen["shapes"]),
        "file_details": seen["files"],
        "column_presence": dict(seen["fields"]),
        "link_status_counts": dict(link_counts),
        "language_candidate_distribution": dict(
            Counter(
                r["language_candidate"] or "undetermined:" + r["language_candidate_basis"]
                for r in metadata
            )
        ),
        "product_counts": [
            {"country": k[0], "product_ref": k[1], "count": v}
            for k, v in Counter((r["country"], r["product_ref"]) for r in metadata).items()
        ],
        "unique_review_metadata": len(metadata),
        "conditional_analysis_count": stats["clean"],
        "semantic_analysis_completed": False,
        "missing_product_url": len(metadata),
        "warning": "Types and languages are candidates; the source has no language field",
        "matched_source_identity": "wrapper or embedded product_id and country; never filename",
    }
    run.finish_dataset(
        DATASET,
        stats,
        "WARNING",
        "Structurally cleaned; conditional internal analysis; service approval pending",
    )
    usable = {r["review_key"] for r in metadata if r["analysis_status"].startswith("conditional")}
    return index, {
        (r["country"], r["official_product_id"]) for r in links if r["review_key"] in usable
    }


def crosscheck(run, links, index, requested):
    per_product = Counter((r["country"], r["official_product_id"]) for r in links)
    resolved = {
        key: resolve_type(index[key]) if index.get(key) else (None, "product_not_found")
        for key in per_product
    }
    return target_list_check(run, set(resolved), resolved, requested, index, per_product)


def write_tables(run, metadata, links, ratings, references):
    run.table(
        "consumer_review_metadata",
        metadata,
        keys=["review_key"],
        notes="No text, reviewer identifiers, raw review IDs, or unvalidated semantic labels",
    )
    run.table(
        "consumer_review_product_links",
        links,
        keys=["review_key"],
        notes="Exact supplied wrapper/embedded product ID; no fuzzy title or SKU joins",
    )
    run.table(
        "consumer_review_rating_counts",
        ratings,
        keys=["country", "product_type_candidate", "rating"],
        notes="Internal candidates; low-rating-only samples left out; no topics or sentiment",
    )
    run.table(
        "consumer_products_reference",
        references,
        keys=["product_ref"],
        notes="Official ID references; listing title variants retained, no fuzzy joining",
    )
    run.table(
        "consumer_review_coverage",
        coverage_rows(metadata),
        keys=["country", "product_type_candidate"],
    )
