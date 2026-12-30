# ruff: noqa: E501  (긴 한국어 원문 검수 사유)
"""126개 성분 후보를 수집된 CosIng 원문 행과 대조한다. 승인·병합하지 않는다."""

import collections
import hashlib
import re

from ..common import dictionaries
from ..common.artifacts import artifact_path
from ..common.files import read_csv, write_csv
from ..common.normalization import CAS, norm
from ..common.paths import ROOT, latest, latest_delivery, relative
from .erd_review import GROUP, fingerprint, identity_review


def single_support(candidate, target_cas, target_names, entry):
    """한 CAS·한 INCI·정확한 화학명/공식 별칭에서만 동일성 지지를 표시한다."""
    source_cas = set(CAS.findall(candidate["cas_no"]))
    if GROUP.search(candidate["name_en"]) or re.search(
        r"\bextracts? and oil\b", candidate["name_en"], re.I
    ):
        return False
    return (
        len(source_cas) == 1
        and source_cas == target_cas == set(CAS.findall(entry["cas_original"]))
        and norm(entry["inci_original"]) in target_names
        and (
            norm(candidate["name_en"]) == norm(entry["chemical_original"])
            or norm(candidate["name_en"]) in target_names
        )
    )


def source_entries():
    entries = []
    for path, annex, _, lines, column in dictionaries.annex_tables(latest(ROOT / "CosIng")):
        digest = hashlib.sha256(path.read_bytes()).hexdigest()
        for line in lines:
            entries.append(
                {
                    "source_file": relative(path),
                    "source_sha256": digest,
                    "annex": annex,
                    "reference": line[0],
                    "chemical_original": column(line, "Chemical name"),
                    "inci_original": column(line, "Common Ingredients Glossary")
                    or column(line, "Identified INGREDIENTS"),
                    "cas_original": column(line, "CAS Number"),
                }
            )
    return entries


def main(*, check=False):
    folder = latest_delivery()
    master = {row["ingredient_id"]: row for row in read_csv(folder / "ingredient.csv")}
    aliases = collections.defaultdict(set)
    for row in read_csv(folder / "ingredient_alias.csv"):
        if row["lang"] == "en" and row["source_id"] == "KCIA_DICT":
            aliases[row["ingredient_id"]].add(norm(row["alias"]))
    entries = source_entries()
    results, evidence = [], []
    for row in read_csv(artifact_path("ingredient_match_candidates.csv")):
        identity = fingerprint(row)
        target = master[row["candidate_id"]]
        source_cas = set(CAS.findall(row["cas_no"]))
        target_cas = set(CAS.findall(target["cas_no"]))
        target_names = aliases[row["candidate_id"]] | {norm(target["name_en"])}
        matches = [
            entry for entry in entries if source_cas & set(CAS.findall(entry["cas_original"]))
        ]
        supports = [
            entry for entry in matches if single_support(row, target_cas, target_names, entry)
        ]
        base, decision, reason = identity_review(row, master)
        if base == "GROUP_SCOPE":
            result = "GROUP_SCOPE_RETAINED"
        elif base == "CAS_DISJOINT" and matches:
            result = "GROUP_MAPPING_NOT_IDENTITY"
            reason = "CosIng 원문 행이 여러 CAS·염·수화물 또는 물질을 묶고 있음. 한 INCI 표기는 개별 CAS 물질과 후보 마스터가 동일하다는 증거가 아님"
        elif supports:
            result, decision = "SINGLE_IDENTITY_SUPPORTED", "원문 대조 통과·사람 승인 대기"
            reason = "수집 CosIng의 단일 CAS·단일 INCI와 정확한 화학명/협회 별칭이 일치함. 규제 조건·효능·안전의 승인은 아님"
        else:
            result = "IDENTITY_UNRESOLVED"
        results.append(
            {
                **row,
                "input_sha256": identity,
                "master_sha256": fingerprint(target),
                "original_check_result": base,
                "source_check_result": result,
                "source_rows": len(matches),
                "single_support_rows": len(supports),
                "recommended_decision": decision,
                "reason_ko": reason,
                "review_status": "auto",
            }
        )
        for entry in matches:
            evidence.append(
                {
                    "input_sha256": identity,
                    **entry,
                    "single_identity_support": "Y" if entry in supports else "",
                    "row_cas_count": len(set(CAS.findall(entry["cas_original"]))),
                    "row_fingerprint": fingerprint(entry),
                    "review_status": "auto",
                }
            )
    print(
        "원문 성분 대조:", dict(collections.Counter(row["source_check_result"] for row in results))
    )
    if check:
        return
    for name, rows in [
        ("ingredient_source_review.csv", results),
        ("ingredient_source_evidence.csv", evidence),
    ]:
        write_csv(artifact_path(name), list(rows[0]), [list(row.values()) for row in rows])
