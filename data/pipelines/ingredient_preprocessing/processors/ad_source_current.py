# ruff: noqa: E501  (긴 한국어 검수 사유)
"""공식 재수집 원문에서 광고 규칙 90개의 인용·페이지·적용 범위를 확인한다."""

import collections
import hashlib
import logging
import re

from ..common.artifacts import artifact_path
from ..common.files import read_csv, write_csv
from ..common.paths import ROOT, latest_delivery
from ..common.source_checks import verified_assets
from .ad_review import CONTEXT_NOTES
from .ad_rules import squash, text_of
from .erd_review import fingerprint

HOSTS = {
    "publications.europa.eu",
    "eur-lex.europa.eu",
    "www.npra.gov.my",
    "asean.org",
    "www.asa.org.uk",
    "www.pref.osaka.lg.jp",
    "www.mhlw.go.jp",
    "www.gob.mx",
    "cosmetic.fda.moph.go.th",
    "www.ftc.gov",
    "congbaocdn.chinhphu.vn",
    "standar-otskk.pom.go.id",
    "jdih.pom.go.id",
    "dof.gob.mx",
    "www.dof.gob.mx",
}


def pages_of(path):
    if path.suffix != ".pdf":
        return [("HTML", text_of(path))]
    from pypdf import PdfReader

    logger = logging.getLogger("pypdf")
    previous = logger.level
    logger.setLevel(logging.CRITICAL)
    try:
        return [
            (str(index), page.extract_text() or "")
            for index, page in enumerate(PdfReader(path).pages, 1)
        ]
    finally:
        logger.setLevel(previous)


def scope_note(row):
    if row["rule_id"] in CONTEXT_NOTES:
        return (
            CONTEXT_NOTES[row["rule_id"]]
            + "; ASEAN 협정 Article 7의 국가별 통제와 지침 자체의 비최종·비한정 성격을 함께 검토"
        )
    source = row["source_file"]
    if "/US/" in source:
        return "건강 관련 효능 주장에 대한 FTC 근거 지침. 모든 일반 미용 표현에 인체 RCT를 일률적으로 요구하는 규칙으로 확대하지 않음"
    if "/TH/" in source:
        return "태국 원문 표의 제품 유형·허용/불가 열·허용 조건을 함께 적용. 성분 존재만으로 광고 효능이 허용되는 것은 아님"
    if "/JP/" in source:
        return "일반 화장품 효능 예시와 성분 강조 표시 통지를 구분. 의약부외품 효능·승인으로 확대하지 않음"
    if "/ASEAN/" in source:
        return "ASEAN 지침은 최종·한정 권위가 아니라고 명시하며 협정 Article 7은 국가별 통제를 규정. 개별 국가의 문구·제품 범위 확인 필요"
    if "/MY/" in source or "/ID/" in source:
        return "국가별 원문의 허용·불가 표와 제품 범위를 함께 읽음. 허용 예시를 다른 국가 또는 치료 효능으로 확대하지 않음"
    return "인용문 존재를 확인했으나 조항의 전후 문맥·제품 범위·최신 개정 전체 검토 및 사람 승인은 별도"


def main(*, check=False):
    assets = verified_assets("mx_ad_review_sources", HOSTS)
    sources = {
        row["original_file"]: row
        for row in assets.values()
        if row.get("original_file") and row.get("group") == "ad"
    }
    if not sources:
        print("재수집한 공식 광고 원문이 없어 검수를 생략함")
        return
    cache_path = artifact_path("ad_source_pages.csv")
    cached = (
        {(row["source_file"], row["page"]): row for row in read_csv(cache_path)}
        if cache_path.exists()
        else {}
    )
    page_cache = {}
    results = []
    counts = collections.Counter()
    context = assets.get("ASEAN_agreement.pdf")
    national_control_found = bool(context) and any(
        "subjectedtonationalcontrol" in squash(text).casefold()
        for _, text in pages_of(context["path"])
    )
    for row in read_csv(latest_delivery() / "ad_rule.csv"):
        source = sources.get(row["source_file"])
        original_sha = hashlib.sha256((ROOT / row["source_file"]).read_bytes()).hexdigest()
        positions = []
        method = "text"
        if source:
            if row["quote_found"].startswith("이미지"):
                method = "ocr"
                page = re.search(r"\d+", row["quote_found"])[0]
                previous = cached.get((row["source_file"], page), {})
                if source["sha256"] == previous.get("source_sha256") == original_sha:
                    if squash(row["quote_original"]) in squash(previous.get("text_original", "")):
                        positions = [page]
            else:
                if row["source_file"] not in page_cache:
                    page_cache[row["source_file"]] = pages_of(source["path"])
                positions = [
                    page
                    for page, text in page_cache[row["source_file"]]
                    if squash(row["quote_original"]) in squash(text)
                ]
        status = "CURRENT_QUOTE_CONFIRMED" if positions else "CURRENT_QUOTE_NOT_VERIFIED"
        if positions and row["needs_check"] == "Y":
            status = "COUNTRY_WORDING_SCOPE_REVIEW"
        if row["approve"] == "N":
            status = "EXCLUDED_FROM_APPLICATION"
        results.append(
            {
                **row,
                "original_review_status": row["review_status"],
                "input_sha256": fingerprint(row),
                "fresh_source_file": source["source_file"] if source else "",
                "fresh_sha256": source["sha256"] if source else "",
                "original_sha256": original_sha,
                "source_url": source["url"] if source else "",
                "checked_at_utc": source["checked_at_utc"] if source else "",
                "byte_identical": "Y" if source and source["sha256"] == original_sha else "N",
                "quote_pages": "|".join(positions),
                "text_method": method,
                "source_check_result": status,
                "national_control_context_verified": "Y" if national_control_found else "",
                "scope_note_ko": scope_note(row),
                "legal_currentness_complete": "N",
                "review_status": "auto",
            }
        )
        counts[row["source_file"]] += 1
    documents = []
    for source_file, count in counts.items():
        source = sources.get(source_file)
        old_sha = hashlib.sha256((ROOT / source_file).read_bytes()).hexdigest()
        documents.append(
            {
                "original_file": source_file,
                "rule_count": count,
                "fresh_source_file": source["source_file"] if source else "",
                "source_url": source["url"] if source else "",
                "fresh_sha256": source["sha256"] if source else "",
                "byte_identical": "Y" if source and source["sha256"] == old_sha else "N",
                "status": "OFFICIAL_COPY_FETCHED" if source else "NOT_VERIFIED",
                "review_status": "auto",
            }
        )
    print(
        "광고 공식 원문 재대조:",
        dict(collections.Counter(row["source_check_result"] for row in results)),
    )
    print(f"공식 배포본 {len(sources)}개 / ASEAN 국가별 통제 문맥 {national_control_found}")
    if check:
        return
    for name, rows in [
        ("ad_source_current_review.csv", results),
        ("ad_document_current_review.csv", documents),
    ]:
        write_csv(artifact_path(name), list(rows[0]), [list(row.values()) for row in rows])
