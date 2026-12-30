"""Manufacturer registrations, factory sites, GMP certificates, MOQ claims and team reviews."""

import re
from collections import Counter, defaultdict
from datetime import date

from ..common.inventory import unique_sources
from ..common.manifest import counts
from ..common.normalization import POLICY, business_number, identifier, number
from ..common.provenance import safe_url, stable_id
from ..common.readers import records
from ..common.validation import deduplicate
from . import manufacturer_reviews
from .manufacturer_evidence import website_evidence

DATASET = "manufacturers"
SOURCES = {"official_api_extract_candidate", "manual_evidence_review_required"}
# One registration number may list several factories. These facts must still agree.
REGISTRATION_FACTS = ["business_number", "company_name", "permit_date"]


def required_business_number(row):
    value = business_number(row.get("BIZRNO"))
    if not value:
        raise ValueError("invalid business number")
    return value


def site_row(source, line, row):
    registration = identifier(row.get("ENTP_SEQ"))
    if not registration:
        raise ValueError("invalid registration number")
    permit = row.get("ENTP_PERMIT_DATE")
    if permit and re.fullmatch(r"\d{8}", permit):
        permit = str(date.fromisoformat(f"{permit[:4]}-{permit[4:6]}-{permit[6:]}"))
    else:
        permit = None
    address = row.get("FACTORY_ADDR") or None
    return {
        "site_id": stable_id(registration, address),
        "registration_id": registration,
        "business_number": required_business_number(row),
        "company_name": row["ENTP_NAME"].strip(),
        "country": "KR",
        "site_address": address,
        "industry": row["INDUTY"],
        "permit_date": permit,
        "retrieved_at": row.get("retrieved") or None,
        "source_id": source["source_id"],
        "source_row": line,
        "source_url": POLICY["urls"]["registration"],
        "registration_status": "present_in_supplied_official_extract",
    }


def certification_row(source, line, row):
    number_ = required_business_number(row)
    return {
        "certification_id": stable_id(number_, row.get("ENTP_NAME"), row.get("MFTR_ADDR")),
        "business_number": number_,
        "company_name": row.get("ENTP_NAME"),
        "site_address": row.get("MFTR_ADDR"),
        "country": "KR",
        "raw_material_flag": row.get("MAKE_MATERIAL_FLAG"),
        "current_certification_status": None,
        "retrieved_at": row.get("retrieved") or None,
        "source_id": source["source_id"],
        "source_row": line,
        "source_url": POLICY["urls"]["gmp"],
        "validation_status": "WARNING_ORIGINAL_API_FIELD_SEMANTICS_REQUIRED",
    }


def manual_row(source, line, row):
    """A manually assembled candidate is evidence, not an official registration fact."""
    return {
        "evidence_id": stable_id(source["source_id"], line),
        "company_name": row.get("업체명"),
        "business_number": identifier(row.get("사업자번호")),
        "country": "KR",
        "raw_company_role": row.get("유형"),
        "moq_native": number(row.get("공개MOQ")),
        "moq_conditions": row.get("MOQ조건") or None,
        "supported_forms_claim": row.get("가능제형") or None,
        "official_contact_url": safe_url(row.get("문의경로")),
        "source_url": safe_url(row.get("MOQ근거URL")),
        "checked_at": row.get("확인일") or None,
        "source_id": source["source_id"],
        "source_row": line,
        "manufacturer_confirmed": None,
        "unit_cost": None,
        "lead_time": None,
        "validation_status": "WARNING_MANUAL_CLAIM_NEEDS_PRIMARY_EVIDENCE",
    }


def read_rows(run, stats):
    sites, certificates, offers, reviews = [], [], [], []
    for source, path in unique_sources(run, lambda s: s["classification"] in SOURCES):
        for line, row in enumerate(records(path), 2):
            stats["input"] += 1
            if "INDUTY" in row and row["INDUTY"] != "화장품제조":
                stats["excluded"] += 1
                reason = "not_manufacturing_registration"
                run.reject(DATASET, source["source_id"], line, reason)
                continue
            try:
                if "INDUTY" in row:
                    sites.append(site_row(source, line, row))
                elif "MAKE_MATERIAL_FLAG" in row:
                    certificates.append(certification_row(source, line, row))
                elif "처리" in row:
                    reviews.append(manufacturer_reviews.review_row(source, line, row))
                else:
                    offers.append(manual_row(source, line, row))
            except (KeyError, ValueError, TypeError):
                stats["review"] += 1
                run.reject(DATASET, source["source_id"], line, "invalid_required_value")
    return sites, certificates, offers, reviews


def split_registrations(rows):
    """Same number and same company facts: one registration with one or more factory sites."""
    groups, registrations, sites, conflicts, duplicates = defaultdict(list), [], [], [], 0
    for row in rows:
        groups[row["registration_id"]].append(row)
    for group in groups.values():
        if len({tuple(r[k] for k in REGISTRATION_FACTS) for r in group}) > 1:
            conflicts.extend(group)
            continue
        listed = Counter(r["site_id"] for r in group)
        kept = list({r["site_id"]: r for r in reversed(group)}.values())
        duplicates += len(group) - len(kept)
        sites.extend({**r, "listed_count": listed[r["site_id"]]} for r in kept)
        registrations.append(
            {k: v for k, v in group[0].items() if k != "site_id"}
            | {
                "site_address": group[0]["site_address"] if len(kept) == 1 else None,
                "site_count": len(kept),
            }
        )
    return registrations, sites, conflicts, duplicates


def link_certificates(certificates, sites):
    by_business = defaultdict(list)
    for site in sites:
        by_business[site["business_number"]].append(site)
    links = []
    for row in certificates:
        candidates = by_business.get(row["business_number"], [])
        facts = (row["site_address"], row["company_name"])
        exact = [s for s in candidates if (s["site_address"], s["company_name"]) == facts]
        status = "business_only_site_unresolved" if candidates else "unmatched"
        links.append(
            {
                "certification_id": row["certification_id"],
                "business_number": row["business_number"],
                "registration_id": exact[0]["registration_id"] if len(exact) == 1 else None,
                "site_id": exact[0]["site_id"] if len(exact) == 1 else None,
                "link_status": "exact_name_address_candidate" if len(exact) == 1 else status,
                "candidate_site_count": len(candidates),
            }
        )
    return links


def companies_of(registrations):
    by_business = defaultdict(list)
    for row in registrations:
        by_business[row["business_number"]].append(row)
    return [
        {
            "business_number": number_,
            "country": "KR",
            "registration_count": len(rows),
            "registration_ids": sorted(r["registration_id"] for r in rows),
            "names": sorted({r["company_name"] for r in rows}),
            "cgmp_current_status": None,
        }
        for number_, rows in sorted(by_business.items())
    ]


def process(run):
    stats = counts()
    rows, certificate_rows, offers, review_rows = read_rows(run, stats)
    registrations, sites, conflicts, repeated = split_registrations(rows)
    certificates, certificate_conflicts, certificate_repeats = deduplicate(
        certificate_rows, ["certification_id"], ignored=["source_id", "source_row"]
    )
    links, companies = link_certificates(certificates, sites), companies_of(registrations)
    reviews, review_conflicts, review_repeats = manufacturer_reviews.process(
        run, review_rows, companies
    )
    stats["duplicates"] = repeated + certificate_repeats + review_repeats
    stats["review"] += len(conflicts) + len(certificate_conflicts) + len(review_conflicts)
    for row in [*conflicts, *certificate_conflicts]:
        run.reject(DATASET, row["source_id"], row["source_row"], "official_id_conflict")
    for row in review_conflicts:
        run.reject(DATASET, row["source_id"], row["source_row"], "manufacturer_review_conflict")
    stats["clean"] = len(sites) + len(certificates) + len(offers) + len(reviews)
    stats["aggregate"] = len(registrations) + len(companies) + len(links)
    website_evidence(run, registrations)
    run.table(
        "manufacturer_registrations_staging",
        registrations,
        keys=["registration_id"],
        notes="Official extract snapshot; no live registration verification",
    )
    run.table(
        "manufacturer_sites_staging",
        sites,
        keys=["site_id"],
        notes="Factory address is given only to city or district level",
    )
    run.table("manufacturer_companies_staging", companies, keys=["business_number"])
    run.table("manufacturer_certifications_staging", certificates, keys=["certification_id"])
    run.table("manufacturer_certification_links_staging", links, keys=["certification_id"])
    run.table(
        "manufacturer_manual_evidence_staging",
        offers,
        keys=["evidence_id"],
        notes="Manual claims preserved as unverified evidence, not service facts",
    )
    run.evidence[DATASET] = {
        "registration_rows": len(registrations),
        "sites": len(sites),
        "multi_site_registrations": sum(r["site_count"] > 1 for r in registrations),
        "companies": len(companies),
        "certifications": len(certificates),
        "manual_candidates": len(offers),
        "links": dict(sorted(Counter(r["link_status"] for r in links).items())),
        "warning": "No company merged by name; unverified status is NULL, never false",
    }
    run.finish_dataset(
        DATASET,
        stats,
        "WARNING" if registrations else "BLOCKED",
        "Official snapshots normalized; site-level certification and MOQ evidence pending",
    )
