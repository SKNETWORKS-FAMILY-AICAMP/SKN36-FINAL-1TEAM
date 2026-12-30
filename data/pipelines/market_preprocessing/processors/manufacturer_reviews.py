"""The team's manual check of manufacturer candidates: who stays, who is out, and why."""

from collections import Counter

from ..common.normalization import business_number, number
from ..common.provenance import safe_url, stable_id
from ..common.validation import deduplicate

TABLE = "manufacturer_reviews_staging"
DECISIONS = {"유지": "keep", "제외": "exclude"}
# How the reviewer tied the business number to the company.
NUMBER_BASIS = {
    "공식 홈페이지": "official_website",
    "식약처 CGMP 명단(홈페이지 사업자번호 일치)": "gmp_list_and_website_number",
    "식약처 CGMP 명단(홈페이지 주소 일치)": "gmp_list_and_website_address",
    "공식 상호·주소 일치(번호는 식약처 명단)": "registry_name_and_address",
    "현재 운영 업체 상호·주소 일치(번호는 식약처 명단)": "registry_name_and_address",
    "식약처 명단 이름 일치": "registry_name_only",
    "미확인": "unknown",
    "": "unknown",
}
# A shared name does not prove the same company, so these are not offered until checked.
WEAK_BASIS = {"registry_name_only", "unknown"}


def review_row(source, line, row):
    """A decision or basis this code does not know raises, so the row is held for a person."""
    given = row["사업자번호"]
    number_ = business_number(given)
    if given and not number_:
        raise ValueError("invalid business number")
    if not row["업체"] or not row["확인일"]:
        raise ValueError("company or check date missing")
    return {
        "manufacturer_review_id": stable_id("manufacturer_review", row["업체"], row["확인일"]),
        "company_name": row["업체"],
        "review_decision": DECISIONS[row["처리"]],
        "decision_reason": row["이유"] or None,
        "business_number": number_,
        "business_number_basis": NUMBER_BASIS[row["번호 출처"]],
        "country": "KR",
        "moq_native": number(row["공개 MOQ"]),
        "moq_conditions": row["MOQ 조건"] or None,
        "supported_forms_claim": row["가능 제형"] or None,
        "official_contact_url": safe_url(row["문의 URL"]),
        "review_note": row["메모"] or None,
        "checked_at": row["확인일"],
        "source_id": source["source_id"],
        "source_row": line,
    }


def candidate_status(row, registered):
    if row["review_decision"] == "exclude":
        return "excluded_by_review"
    if row["business_number"] is None:
        return "business_number_missing"
    if row["business_number"] not in registered:
        return "not_in_official_registrations"
    if row["business_number_basis"] in WEAK_BASIS:
        return "same_company_needs_check"
    return "candidate"


def process(run, rows, companies):
    """Store every reviewed company. Return (kept rows, conflicts, repeated rows)."""
    kept, conflicts, repeated = deduplicate(
        rows, ["manufacturer_review_id"], ignored=["source_id", "source_row"]
    )
    registered = {r["business_number"] for r in companies}
    result = []
    for row in kept:
        status = candidate_status(row, registered)
        linked = row["business_number"] in registered
        result.append(
            row
            | {
                "registered_business_number": row["business_number"] if linked else None,
                "candidate_status": status,
                "recommendation_candidate": status == "candidate",
                "validation_status": "WARNING_REVIEWED_BY_TEAM_NOT_CONFIRMED_BY_COMPANY",
            }
        )
    run.table(
        TABLE,
        result,
        keys=["manufacturer_review_id"],
        notes="Replaces manufacturer_manual_evidence_staging. Offer only recommendation_candidate",
    )
    run.evidence["manufacturer_reviews"] = {
        "decisions": dict(sorted(Counter(r["review_decision"] for r in result).items())),
        "candidate_status": dict(sorted(Counter(r["candidate_status"] for r in result).items())),
        "candidates_with_moq": sum(
            r["recommendation_candidate"] and r["moq_native"] is not None for r in result
        ),
    }
    return result, conflicts, repeated
