# ruff: noqa: E501  (긴 한국어 검수 사유)
"""광고 규칙 68개와 충돌 예시 4개를 원문·OCR에 대조한다. 승인하지 않는다."""

import hashlib
import re

from ..common.artifacts import artifact_path, resolve_read_path
from ..common.files import read_csv, write_csv
from ..common.paths import ROOT, latest_delivery
from .ad_rules import squash, text_of
from .erd_review import fingerprint

CONTEXT_NOTES = {
    "FC-AD-0014": "MY p5 허용 열은 signs of aging, ASEAN 금지 문구는 physiological changes. 겉 징후와 생리적 노화로 범위를 나눠야 함. 포괄적인 노화 예방 허용으로 사용하지 않음",
    "FC-AD-0015": "말레이시아 NPRA 5쪽의 허용 예시이나, 제품별 실증·문맥을 확인하지 않은 범용 자동 허용 규칙에서는 적용 제외(N). 치료·치유·완치 허용 또는 법적 금지 판정이 아님. AI 검토에 따른 내부 적용 제외.",
    "FC-AD-0070": "ID p16 허용 열은 moisturizer의 tanda-tanda penuaan dini(이른 노화 징후), p30 금지는 penuaan(노화). 제품 유형·징후 표현을 생략해 일반 허용하지 않음. moisturizer→cream 매핑도 미확정",
    "FC-AD-0071": "ID p16 여드름 피부용 제품의 merawat(관리) 예시와 p29 menghilangkan/mengatasi/menghentikan(제거·해결·중단)을 구분. ASEAN 예방·치료 문구에 확대하지 않음",
}


def main(*, check=False, ocr=False):
    cache_path = artifact_path("ad_source_pages.csv")
    cached = read_csv(cache_path) if resolve_read_path(cache_path).exists() else []
    pages = {(row["source_file"], row["page"]): row for row in cached}
    texts, hashes, results = {}, {}, []
    engine = None
    for row in read_csv(latest_delivery() / "ad_rule.csv"):
        if row["judgement"] == "사용 가능 예시" and row["needs_check"] != "Y":
            continue
        source = row["source_file"]
        if source not in hashes:
            hashes[source] = hashlib.sha256((ROOT / source).read_bytes()).hexdigest()
        is_ocr = row["quote_found"].startswith("이미지")
        if is_ocr:
            page = re.search(r"\d+", row["quote_found"])[0]
            cached_page = pages.get((source, page), {})
            content = (
                cached_page.get("text_original", "")
                if cached_page.get("source_sha256") == hashes[source]
                else ""
            )
            if not content and ocr:
                import pymupdf
                from rapidocr_onnxruntime import RapidOCR

                from .regulation_documents import local_ocr

                if engine is None:
                    engine = RapidOCR()
                with pymupdf.open(ROOT / source) as document:
                    content, minimum, mean = local_ocr(document[int(page) - 1], engine)
                pages[source, page] = {
                    "source_file": source,
                    "source_sha256": hashes[source],
                    "page": page,
                    "text_method": "ocr",
                    "ocr_confidence_min": minimum,
                    "ocr_confidence_mean": mean,
                    "text_original": content,
                    "review_status": "auto",
                }
        else:
            page = ""
            if source not in texts:
                texts[source] = text_of(ROOT / source)
            content = texts[source]
        # 공백만 무시한다. OCR의 다른 글자를 임의로 바꾸지 않는다.
        chars = [index for index, char in enumerate(content) if not char.isspace()]
        position = squash(content).find(squash(row["quote_original"]))
        found = position >= 0 and bool(content)
        excerpt = ""
        if found:
            start, end = (
                chars[position],
                chars[position + len(squash(row["quote_original"])) - 1] + 1,
            )
            excerpt = content[max(0, start - 240) : end + 400]
        conflict = row["rule_id"] in CONTEXT_NOTES
        result = (
            "EXCLUDED_FROM_APPLICATION"
            if row["approve"] == "N"
            else "SCOPE_REVIEW_REQUIRED"
            if conflict
            else "OCR_QUOTE_CONFIRMED"
            if found and is_ocr
            else "TEXT_QUOTE_CONFIRMED"
            if found
            else "QUOTE_NOT_CONFIRMED"
        )
        note = CONTEXT_NOTES.get(
            row["rule_id"],
            "수집 원문에 인용문 존재 확인. 단어의 무조건 차단 규칙이 아니라 제품 종류·문맥·단서까지 사람이 검토해야 함",
        )
        if not found:
            note += "; 인용문 완전 일치 실패. 페이지를 눈으로 대조한 뒤 승인"
        if is_ocr:
            note += "; OCR은 표의 열·행 대응을 보장하지 않으므로 이미지도 대조"
        results.append(
            {
                **row,
                "original_review_status": row["review_status"],
                "input_sha256": fingerprint(row),
                "source_sha256": hashes[source],
                "page": page,
                "quote_verified": "Y" if found else "N",
                "check_result": result,
                "source_excerpt": excerpt,
                "reason_ko": note,
                "recommended_decision": "적용 제외"
                if row["approve"] == "N"
                else "보류"
                if conflict or not found
                else "문맥·유효성 확인 후 승인 검토",
                "review_status": "auto",
            }
        )
    print(
        f"광고 검수 {len(results)}개 / 충돌 {sum(row['check_result'] == 'SCOPE_REVIEW_REQUIRED' for row in results)}개"
    )
    if not check:
        write_csv(
            artifact_path("ad_rule_review.csv"),
            list(results[0]),
            [list(row.values()) for row in results],
        )
        if engine is not None:
            write_csv(
                cache_path,
                list(next(iter(pages.values()))),
                [list(row.values()) for row in pages.values()],
            )
