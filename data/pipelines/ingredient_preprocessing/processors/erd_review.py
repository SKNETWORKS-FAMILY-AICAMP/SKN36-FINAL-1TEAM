# ruff: noqa: E501  (긴 한국어 검수 사유)
"""ERD 전달 전 자동 검수표. 사람의 approve와 원본 표를 변경하지 않는다.

이 결과는 동일성·법적 효력의 승인이 아니다. 그룹 규정을 단일 물질로
합치지 않도록 위험을 분류하고, 원문과 승인할 대상을 함께 전달한다.
"""

import collections
import hashlib
import json
import re

from ..common.artifacts import artifact_path, resolve_read_path
from ..common.files import read_csv, write_csv
from ..common.normalization import CAS, norm
from ..common.paths import CONFIG, latest_delivery
from ..common.settings import COUNTRIES


def fingerprint(row):
    return hashlib.sha256(json.dumps(row, ensure_ascii=False, sort_keys=True).encode()).hexdigest()


def cas_set(value):
    return set(CAS.findall(value or ""))


def valid_cas(value):
    digits = value.replace("-", "")
    return sum(
        int(digit) * index for index, digit in enumerate(reversed(digits[:-1]), 1)
    ) % 10 == int(digits[-1])


GROUP = re.compile(
    r"mixture|and (?:its|their|other)|salts|oil and extract|oils and extracts|"
    r"extracts and distillates|including|except|hydrochloride and|"
    r"y sus |y derivados|compuestos|preparaciones|mezcla|sales|sustancias",
    re.I,
)


def identity_review(row, master):
    candidate = master.get(row["candidate_id"])
    if not candidate:
        return "MISSING_MASTER", "보류", "후보 ID를 성분 마스터에서 찾지 못함"
    source_cas, target_cas = cas_set(row["cas_no"]), cas_set(candidate["cas_no"])
    if GROUP.search(row["name_en"]):
        return (
            "GROUP_SCOPE",
            "N 권고",
            "군·염·혼합물·조건부 규정을 단일 물질과 동일 ID로 합치면 범위가 줄어듦. 규정-성분 관계로 따로 검토",
        )
    if source_cas and target_cas and not source_cas & target_cas:
        return (
            "CAS_DISJOINT",
            "N 권고",
            "양쪽 CAS 집합이 겹치지 않음. 원본 오류 여부까지 확인 후 재검토",
        )
    if source_cas != target_cas or not source_cas:
        return (
            "CAS_SCOPE_REVIEW",
            "보류",
            "CAS 누락 또는 집합 차이. 한 CAS의 겹침은 동일성 증명이 아님",
        )
    if any(not valid_cas(cas) for cas in source_cas | target_cas):
        return "CAS_CHECK_DIGIT", "보류", "CAS 검증 숫자가 맞지 않아 원본 대조 필요"
    if norm(row["name_en"]) == norm(candidate["name_en"]):
        return (
            "NAME_CAS_AGREE",
            "승인 검토",
            "본명과 전체 CAS 집합 일치. 원본과 동시 확인 후 사람이 승인",
        )
    return "CAS_ONLY", "보류", "CAS가 같아도 이성질체·식물 부위·오일/추출물·염 형태가 다를 수 있음"


def mexico_review(row):
    if not row["candidate_id"]:
        return "NO_CANDIDATE", "보류", "연결 후보 없음"
    if GROUP.search(row["substance_name"]):
        return (
            "GROUP_SCOPE",
            "보류",
            "스페인어 원문이 염·유도체·혼합물·제제까지 포함함. 한 성분으로 전체 범위를 대체하지 않음",
        )
    if row["substance_name"] == "Aceite de antraceno" and "120-12-7" in cas_set(
        row["candidate_cas"]
    ):
        return (
            "MIXTURE_PURE_CAS",
            "N 권고",
            "원문은 antraceno의 aceite(오일), 후보 CAS는 순수 anthracene으로 기록됨. 동일성 승인 금지, 원본 CAS 재검토",
        )
    if any(not valid_cas(cas) for cas in cas_set(row["candidate_cas"])):
        return "CAS_CHECK_DIGIT", "보류", "후보 CAS 검증 숫자 오류"
    return (
        "TRANSLATION_UNVERIFIED",
        "보류",
        "영문 번역 후보와 이름 일치만 확인됨. 스페인어 원문·범위와 독립 신원 자료 대조 필요",
    )


def save(name, rows, *, check):
    print(f"{name}: {len(rows):,}행")
    if not check:
        write_csv(
            artifact_path(name),
            list(rows[0]) if rows else ["review_status"],
            [list(row.values()) for row in rows],
        )


def main(*, check=False):
    folder = latest_delivery()
    master = {row["ingredient_id"]: row for row in read_csv(folder / "ingredient.csv")}
    candidates = read_csv(artifact_path("ingredient_match_candidates.csv"))
    reviewed = []
    for row in candidates:
        result, decision, reason = identity_review(row, master)
        target = master.get(row["candidate_id"], {})
        reviewed.append(
            {
                **row,
                "candidate_master_cas": target.get("cas_no", ""),
                "input_sha256": fingerprint(row),
                "check_result": result,
                "recommended_decision": decision,
                "reason_ko": reason,
                "review_status": "auto",
            }
        )
    save("ingredient_identity_review.csv", reviewed, check=check)
    reviewed = []
    for row in read_csv(artifact_path("mx_match_candidates.csv")):
        result, decision, reason = mexico_review(row)
        reference = (
            "https://echa.europa.eu/documents/10162/4f3f648a-ef8f-4652-948c-9ccc9fdb512d"
            if result == "MIXTURE_PURE_CAS"
            else ""
        )
        reviewed.append(
            {
                **row,
                "input_sha256": fingerprint(row),
                "check_result": result,
                "recommended_decision": decision,
                "reason_ko": reason,
                "reference_url": reference,
                "review_status": "auto",
            }
        )
    save("mx_identity_review.csv", reviewed, check=check)

    # 논문 처리기는 기본 실행에서 빠졌다. 결과 파일이 있을 때만 검수표를 만든다
    papers = {}
    combo_file = resolve_read_path(artifact_path("combo_evidence_candidates.csv"))
    if resolve_read_path(folder / "paper.csv").exists() and combo_file.exists():
        papers = {row["paper_id"]: row for row in read_csv(folder / "paper.csv")}
        decisions = json.loads((CONFIG / "combo_review.json").read_text(encoding="utf-8"))
        reviewed = []
        for row in read_csv(artifact_path("combo_evidence_candidates.csv")):
            if row["evidence_id"] not in decisions:
                continue
            decision = decisions[row["evidence_id"]]
            paper = papers[row["paper_id"]]
            abstract = " ".join(re.sub(r"<[^>]+>", "", paper["abstract"]).split())
            quote = decision.get("result_quote", row["sentence_en"])
            if quote not in abstract:
                raise ValueError(f"검토 인용문이 수집 초록과 다름: {row['evidence_id']}")
            reviewed.append(
                {
                    **row,
                    "input_sha256": fingerprint(row),
                    **decision,
                    "result_quote": quote,
                    "source_scope": "수집된 초록; 전문 미검토",
                    "review_status": "auto",
                }
            )
        missing = set(decisions) - {row["evidence_id"] for row in reviewed}
        if missing:
            print(f"이번 배치에 없는 과거 조합 검토 {len(missing)}건은 적용하지 않음")
        save("combo_direct_review.csv", reviewed, check=check)
    else:
        print("논문 결과가 없어 논문·조합 검수표는 건너뜀")

    regulations = read_csv(folder / "regulation.csv")
    unresolved = collections.defaultdict(list)
    for row in regulations:
        if not row["ingredient_id"]:
            key = tuple(
                (name, value)
                for name, value in row.items()
                if name not in {"regulation_id", "country_code", "review_status"}
            )
            unresolved[key].append(row)
    reviewed = []
    for key, rows in unresolved.items():
        reviewed.append(
            {
                "claim_key": hashlib.sha256(
                    json.dumps(key, ensure_ascii=False).encode()
                ).hexdigest()[:24],
                **dict(key),
                "country_codes": "|".join(sorted({row["country_code"] for row in rows})),
                "expanded_rows": len(rows),
                "resolution_status": "확인 필요",
                "review_status": "auto",
            }
        )
    save("regulation_unlinked_review.csv", reviewed, check=check)
    coverage = []
    for country in sorted(set(COUNTRIES.values())):
        country_rows = [row for row in regulations if row["country_code"] == country]
        coverage.append(
            {
                "country_code": country,
                "regulation_rows": len(country_rows),
                "unlinked_rows": sum(not row["ingredient_id"] for row in country_rows),
                "coverage_status": "검수 미완료",
                "no_match_label": "확인 필요",
                "review_status": "auto",
            }
        )
    save("regulation_coverage.csv", coverage, check=check)
    policy = [
        {"key": key, "value": value, "reason_ko": reason}
        for key, value, reason in [
            (
                "regulation_no_match_label",
                "확인 필요",
                "규제 목록 미등재는 허용을 뜻하지 않음. 미연결·미확정 규정 존재",
            ),
            (
                "combo_no_approved_evidence_label",
                "확인된 근거 없음",
                "근거 미확인은 안전·충돌 없음의 증명이 아님",
            ),
            (
                "human_approval_required",
                "true",
                "검수표의 추천은 approve 값이 아니며 자동 적재 승인으로 사용하지 않음",
            ),
            (
                "exclude_ad_with_needs_check",
                "true",
                "기존 approve=Y여도 needs_check=Y인 충돌 예시는 자동 허용에서 제외",
            ),
            (
                "paper_license_is_reuse_clearance",
                "false",
                "원본 license 메타데이터만 전사. 이용 목적별 조건은 별도 확인",
            ),
        ]
    ]
    save("data_review_policy.csv", policy, check=check)

    if papers:
        attribution = [
            {
                "paper_id": row["paper_id"],
                "authors_missing": "Y" if not row["authors"] else "",
                "license_missing": "Y" if not row["license"] else "",
                "license_original": row["license"],
                "reuse_status": "이용 조건 별도 검토" if row["license"] else "확인 필요",
                "review_status": "auto",
            }
            for row in papers.values()
        ]
        save("paper_attribution_audit.csv", attribution, check=check)
