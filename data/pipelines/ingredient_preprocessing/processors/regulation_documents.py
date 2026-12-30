"""미처리 규제 원문을 쪽별 텍스트·표 블록·검토 후보로 만든다.

원문을 읽기만 하며 regulation.csv의 판정을 변경하지 않는다.
스캔본은 --ocr로 로컬 OCR을 실행한다. 다음 실행에서는 원문 해시가 같은 OCR을 재사용한다.
"""

import collections
import hashlib
import json
import re
import sys
import unicodedata

import pymupdf

from ..common.artifacts import artifact_path, resolve_read_path
from ..common.files import read_csv, write_csv
from ..common.ingredient_index import find, names_index
from ..common.paths import ROOT, latest, relative

PAGE_HEADER = [
    "country_code",
    "source_file",
    "source_sha256",
    "page",
    "text_method",
    "ocr_confidence_min",
    "ocr_confidence_mean",
    "text_original",
    "review_status",
]
CANDIDATE_HEADER = [
    "candidate_id",
    "country_code",
    "ingredient_id",
    "substance_name_original",
    "rule_type_candidate",
    "max_concentration_original",
    "scope_original",
    "conditions_original",
    "source_file",
    "source_sha256",
    "page",
    "reference",
    "match_method",
    "review_status",
    "approve",
]
TABLE_HEADER = [
    "block_id",
    "country_code",
    "source_file",
    "source_sha256",
    "page",
    "table_index",
    "cells_json",
    "needs_manual_split",
    "review_status",
]


def m020_entries(text):
    """목차가 아닌 M020.10 본문의 17개 항목을 원문 그대로 추출한다."""
    pattern = re.compile(r"^\(([a-z])\)\s+(.+?)\s+up to\s+(\d+(?:\.\d+)?)\s+percent\.", re.M)
    entries = pattern.findall(text)
    if entries and [r[0] for r in entries] != list("abcdefghijklmnopq"):
        raise ValueError("M020.10 항목 수·순서가 바뀌었습니다. 원문 확인이 필요합니다.")
    return entries


def jp_banned_entries(text):
    normalized = unicodedata.normalize("NFKC", text)
    normalized = re.sub(r"\d+\s*/\s*12", "", normalized)
    matches = list(re.finditer(r"(?m)^\s*(\d{1,2})\s+", normalized))
    entries = []
    for i, match in enumerate(matches):
        end = matches[i + 1].start() if i + 1 < len(matches) else len(normalized)
        entries.append((int(match[1]), " ".join(normalized[match.end() : end].split())))
    if [number for number, _ in entries] != list(range(1, 31)):
        raise ValueError("일본 별표1의 30개 항목을 확인할 수 없습니다.")
    return entries


def local_ocr(page, engine):
    import numpy as np

    pix = page.get_pixmap(matrix=pymupdf.Matrix(2, 2), alpha=False)
    array = np.frombuffer(pix.samples, dtype=np.uint8).reshape(pix.height, pix.width, pix.n)
    result, _ = engine(array[:, :, :3][:, :, ::-1])
    if not result:
        return "", "", ""
    scores = [float(item[2]) for item in result]
    return "\n".join(item[1] for item in result), min(scores), sum(scores) / len(scores)


def main(*, check=False, ocr=False):
    folder = latest(ROOT / "국가별규제")
    targets = [
        folder / "JP/MHLW_cosmetic_standard.pdf",
        folder / "US/M020_sunscreen_monograph_current.pdf",
    ]
    targets += sorted((folder / "PH").glob("*.pdf"))
    targets += sorted((folder / "VN").glob("*.pdf"))
    cached_path = artifact_path("regulation_document_pages.csv")
    cached = {}
    if resolve_read_path(cached_path).exists():
        cached = {
            (r["source_sha256"], int(r["page"])): r
            for r in read_csv(cached_path)
            if r["text_method"] == "ocr"
        }
    engine = None
    if ocr:
        from rapidocr_onnxruntime import RapidOCR

        engine = RapidOCR()
    main_names, aliases = names_index()
    pages, candidates, tables = [], [], []

    def candidate(country, name, kind, maximum, scope, conditions, source, digest, page, reference):
        ident, method = find([name], main_names, aliases)
        key = f"{source}|{digest}|{page}|{reference}|{name}"
        candidates.append(
            [
                hashlib.sha256(key.encode()).hexdigest()[:20],
                country,
                ident,
                name,
                kind,
                maximum,
                scope,
                conditions,
                source,
                digest,
                page,
                reference,
                method,
                "auto",
                "",
            ]
        )

    for path in targets:
        if not path.exists():
            raise FileNotFoundError(path)
        source, digest = relative(path), hashlib.sha256(path.read_bytes()).hexdigest()
        country = path.parent.name
        with pymupdf.open(path) as doc:
            texts = []
            for number, page in enumerate(doc, 1):
                text = page.get_text(sort=True).strip()
                method, minimum, average = "pdf_text", "", ""
                if not text:
                    old = cached.get((digest, number))
                    if old:
                        text, method = old["text_original"], "ocr"
                        minimum, average = old["ocr_confidence_min"], old["ocr_confidence_mean"]
                    elif engine is not None:
                        text, minimum, average = local_ocr(page, engine)
                        method = "ocr" if text else "ocr_required"
                    else:
                        method = "ocr_required"
                texts.append(text)
                pages.append(
                    [country, source, digest, number, method, minimum, average, text, "auto"]
                )
                if country == "JP" and number >= 4:
                    for index, table in enumerate(page.find_tables().tables, 1):
                        key = f"{digest}|{number}|{index}"
                        tables.append(
                            [
                                hashlib.sha256(key.encode()).hexdigest()[:20],
                                country,
                                source,
                                digest,
                                number,
                                index,
                                json.dumps(table.extract(), ensure_ascii=False),
                                "Y",
                                "auto",
                            ]
                        )
            if country == "US":
                conditions = "\n\n".join(texts[:4])
                for letter, name, maximum in m020_entries(texts[1]):
                    candidate(
                        country,
                        name,
                        "otc_sunscreen_active",
                        f"up to {maximum} percent",
                        "OTC sunscreen drug products",
                        conditions,
                        source,
                        digest,
                        2,
                        f"M020.10({letter})",
                    )
                if not m020_entries(texts[1]):
                    raise ValueError("M020.10 본문이 없습니다.")
            elif country == "JP":
                for number, name in jp_banned_entries(texts[2]):
                    candidate(
                        country,
                        name,
                        "banned_list",
                        "",
                        "化粧品基準 別表第1",
                        texts[0],
                        source,
                        digest,
                        3,
                        f"別表第1 #{number}",
                    )
    path = artifact_path("regulation_extraction_candidates.csv")
    if resolve_read_path(path).exists():
        approved = {r["candidate_id"]: r["approve"] for r in read_csv(path)}
        for row in candidates:
            row[-1] = approved.get(row[0], "")
    counts = collections.Counter(row[4] for row in pages)
    print(f"규제 원문 {len(targets)}개 / {len(pages)}쪽: {dict(counts)}")
    print(f"규제 추출 후보 {len(candidates)}건 / 일본 표 원형 {len(tables)}블록 (승인 전)")
    if not check:
        write_csv(cached_path, PAGE_HEADER, pages)
        write_csv(path, CANDIDATE_HEADER, candidates)
        write_csv(artifact_path("regulation_table_blocks.csv"), TABLE_HEADER, tables)


if __name__ == "__main__":
    main(check="--check" in sys.argv, ocr="--ocr" in sys.argv)
