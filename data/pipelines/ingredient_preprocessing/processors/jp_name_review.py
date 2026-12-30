"""근거가 준비된 일본 성분명 후보를 재검수한다. 사람 승인·규제 판정은 변경하지 않는다."""

import collections
import hashlib
import html
import re
import sys

import pymupdf

from ..common.artifacts import artifact_path, resolve_read_path
from ..common.files import read_csv, write_csv
from ..common.name_review import evaluate, master_fingerprint, normalize_name
from ..common.paths import ROOT, latest_delivery

HEADER = [
    "match_candidate_id",
    "substance_name_original",
    "candidate_ingredient_id",
    "master_name_en",
    "master_cas",
    "reference_name_en",
    "reference_cas",
    "name_check",
    "cas_check",
    "review_result",
    "review_note",
    "identity_scope",
    "name_evidence_url",
    "name_evidence_locator",
    "cas_evidence_url",
    "cas_evidence_locator",
    "reviewed_master_fingerprint",
    "reviewer",
    "review_status",
    "human_approval_in_candidates",
    "ja_evidence_url",
    "ja_evidence_locator",
]


def checked_source(evidence, prefix, cache):
    relative = evidence[f"{prefix}_source_file"]
    if not relative:
        return ""
    path = (ROOT / relative).resolve()
    if not path.is_relative_to(ROOT.resolve()):
        raise ValueError("근거 파일이 데이터 폴더 밖에 있습니다")
    digest = hashlib.sha256(path.read_bytes()).hexdigest()
    if digest != evidence[f"{prefix}_source_sha256"]:
        raise ValueError(f"근거 원문이 바뀌었습니다: {relative}")
    page = int(evidence.get(f"{prefix}_source_page") or 0)
    key = (relative, page)
    if key not in cache:
        if path.suffix.lower() == ".pdf":
            with pymupdf.open(path) as doc:
                cache[key] = (
                    doc[page - 1].get_text() if page else "\n".join(p.get_text() for p in doc)
                )
        else:
            raw = path.read_bytes()
            charset = re.search(rb"charset\s*=\s*[\"']?([\w-]+)", raw, re.I)
            encoding = charset[1].decode() if charset else "utf-8"
            text = raw.decode(encoding, errors="replace")
            cache[key] = (
                html.unescape(re.sub(r"<[^>]+>", " ", text))
                if path.suffix.lower() in {".html", ".htm"}
                else text
            )
    return cache[key]


def main(*, check=False):
    evidence_path = artifact_path("jp_name_review_evidence.csv")
    if not resolve_read_path(evidence_path).exists():
        print("일본 이름 검수 근거가 없어 검수를 생략합니다.")
        return
    evidence_rows = read_csv(evidence_path)
    evidence = {r["match_candidate_id"]: r for r in evidence_rows}
    if len(evidence) != len(evidence_rows):
        raise ValueError("중복된 이름 검수 근거 ID")
    candidates = read_csv(artifact_path("jp_ingredient_match_candidates.csv"))
    delivery = latest_delivery()
    masters = {r["ingredient_id"]: r for r in read_csv(delivery / "ingredient.csv")}
    aliases = collections.defaultdict(list)
    for row in read_csv(delivery / "ingredient_alias.csv"):
        aliases[row["ingredient_id"]].append(row)
    cache, rows = {}, []
    seen = set()
    for candidate in candidates:
        key = candidate["match_candidate_id"]
        if key not in evidence:
            continue
        seen.add(key)
        record = evidence[key]
        ident = candidate["candidate_ingredient_id"]
        if (
            ident != record["candidate_ingredient_id"]
            or candidate["substance_name_original"] != record["substance_name_original"]
        ):
            raise ValueError("후보 ID 또는 원문 이름과 근거가 다릅니다")
        master = masters[ident]
        ja_text = checked_source(record, "ja", cache)
        if normalize_name(candidate["substance_name_original"]) not in normalize_name(ja_text):
            raise ValueError(f"일본어 원문에 성분명이 없습니다: {ident}")
        text = checked_source(record, "name", cache)
        if normalize_name(record["reference_name_en"]) not in normalize_name(text):
            raise ValueError(f"근거 원문에 검수한 영문명이 없습니다: {ident}")
        cas_text = checked_source(record, "cas", cache)
        if record["reference_cas"] and not all(
            cas in cas_text for cas in record["reference_cas"].split("|")
        ):
            raise ValueError(f"근거 원문에 검수한 CAS가 없습니다: {ident}")
        name_check, cas_check, result = evaluate(master, aliases[ident], record)
        note = record["review_note"]
        if cas_check == "MASTER_CAS_MISSING":
            note += " 마스터 CAS가 비어 있어 이름 수준만 확인."
        elif cas_check == "NOT_INDEPENDENTLY_CHECKED":
            note += " CAS는 이번 근거에서 독립 확인하지 않음."
        rows.append(
            [
                key,
                candidate["substance_name_original"],
                ident,
                master["name_en"],
                master["cas_no"],
                record["reference_name_en"],
                record["reference_cas"],
                name_check,
                cas_check,
                result,
                note.strip(),
                record["identity_scope"],
                record["name_source_url"],
                record["name_source_locator"],
                record["cas_source_url"],
                record["cas_source_locator"],
                master_fingerprint(master, aliases[ident]),
                "AI",
                "auto",
                candidate["approve"],
                record["ja_source_url"],
                record["ja_source_locator"],
            ]
        )
    if seen != evidence.keys():
        raise ValueError("현재 후보 목록에 없는 검수 근거가 있습니다")
    issues = [row for row in rows if row[9] != "NAME_CONFIRMED"]
    print(f"일본 성분명 {len(rows)}개 검수: {dict(collections.Counter(row[9] for row in rows))}")
    print("CAS 대조:", dict(collections.Counter(row[8] for row in rows)))
    if not check:
        write_csv(artifact_path("jp_name_review.csv"), HEADER, rows)
        write_csv(artifact_path("jp_name_review_issues.csv"), HEADER, issues)


if __name__ == "__main__":
    main(check="--check" in sys.argv)
