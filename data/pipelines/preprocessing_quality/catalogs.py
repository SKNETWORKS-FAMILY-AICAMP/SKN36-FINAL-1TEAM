"""Offline quality transformations; original facts and unresolved states are preserved."""

from __future__ import annotations

import json
from collections import defaultdict

from ._io import (
    BuildContext,
    file_sha256,
    normalize_doi,
    normalize_name,
    parse_pg_array,
    read_csv,
    stable_id,
)


def bibliography(ctx: BuildContext, data: dict) -> None:
    rows = [dict(r) for r in data["papers"]]
    doi_keys = {normalize_doi(r["doi"]) for r in rows if r["doi"]}
    ids = {r["paper_id"] for r in rows}
    title_keys = {normalize_name(r["title"]) for r in rows}
    paths = []
    for n in data["newpapers"]:
        key = normalize_doi(n["doi"])
        if (
            n["paper_id"] in ids
            or (key and key in doi_keys)
            or normalize_name(n["title"]) in title_keys
        ):
            raise ValueError("supplement paper collision " + n["paper_id"])
        rows.append(
            {
                "paper_id": n["paper_id"],
                "title": n["title"],
                "year": n["year"],
                "doi": n["doi"],
                "authors": n["authors"],
                "license": "CC BY",
                "has_fulltext": "true",
                "url": n["url"],
            }
        )
        ids.add(n["paper_id"])
        doi_keys.add(key)
        title_keys.add(normalize_name(n["title"]))
        paths.append(
            {
                "paper_id": n["paper_id"],
                "source_file": n["fulltext_file"],
                "source_sha256": file_sha256(ctx.source_file(n["fulltext_file"])),
                "study_scope": n["study_scope"],
                "disposition": n["disposition"],
                "candidate_ingredient_ids": n["candidate_ingredient_ids"],
                "review_note": n["review_note"],
                "review_status": "AI가 범위 확인; 사람 검수 전",
                "effect_code_added": "없음",
                "grade_added": "없음",
            }
        )
    ctx.write_csv("01_성분논문/papers.csv", rows, list(data["papers"][0]))
    ctx.write_csv("01_성분논문/new_paper_provenance.csv", paths)
    access = [
        {
            "paper_id": r["paper_id"],
            "source_declares_has_fulltext": r["has_fulltext"],
            "raw_fulltext_in_this_package": False,
            "source_file": "",
            "state": "기존 목록의 보유 표시만 유지; 이번 묶음에 원문 미인계",
        }
        for r in data["papers"]
    ]
    access.extend(
        {
            "paper_id": r["paper_id"],
            "source_declares_has_fulltext": "true",
            "raw_fulltext_in_this_package": True,
            "source_file": r["source_file"],
            "state": "새로 수집한 원문 XML 동봉",
        }
        for r in paths
    )
    ctx.write_csv("01_성분논문/paper_text_availability.csv", access)
    ctx.counts["papers"] = {
        "existing": len(data["papers"]),
        "new": len(paths),
        "combined": len(rows),
    }


def ingredient_indexes(ctx: BuildContext, data: dict) -> tuple[dict, dict]:
    entries = []
    seen = set()
    lookup = defaultdict(list)
    strict = defaultdict(set)

    def add(text, iid, kind, priority):
        key = normalize_name(text)
        sig = (key, iid, kind, text)
        if not key or sig in seen:
            return
        seen.add(sig)
        row = {
            "normalized_key": key,
            "ingredient_id": iid,
            "surface_form": text,
            "entry_type": kind,
            "priority": priority,
            "minimum_length_ok": len(key) >= 2,
            "resolution_policy": "정규 한글명→정규 INCI→별칭; 동순위 복수 후보는 모호함 유지",
        }
        entries.append(row)
        lookup[key].append(row)

    for r in data["ingredients"]:
        add(r["name_ko"], r["ingredient_id"], "canonical_ko", 0)
        add(r["inci_name"], r["ingredient_id"], "canonical_inci", 1)
        if r["inci_name"]:
            strict[r["inci_name"].strip().casefold()].add(r["ingredient_id"])
    for r in data["ingredient_aliases"]:
        add(r["alias"], r["ingredient_id"], "alias", 2)
    resolutions = []
    collisions = []
    for key, es in sorted(lookup.items()):
        best = min(e["priority"] for e in es)
        preferred = sorted({e["ingredient_id"] for e in es if e["priority"] == best})
        allids = sorted({e["ingredient_id"] for e in es})
        res = {
            "normalized_key": key,
            "preferred_candidate_ids": ";".join(preferred),
            "all_candidate_ids": ";".join(allids),
            "best_priority": best,
            "status": "ambiguous_same_priority"
            if len(preferred) > 1
            else "canonical_preferred"
            if best < 2
            else "unique_alias"
            if len(allids) == 1
            else "ambiguous_alias",
            "minimum_length_ok": len(key) >= 2,
        }
        resolutions.append(res)
        if len(allids) > 1:
            collisions.append(res)
    ctx.write_csv("01_성분논문/ingredient_lookup_entries.csv", entries)
    ctx.write_csv("01_성분논문/ingredient_lookup_resolution.csv", resolutions)
    ctx.write_csv(
        "08_검수대기/alias_collisions.csv",
        collisions,
        [
            "normalized_key",
            "preferred_candidate_ids",
            "all_candidate_ids",
            "best_priority",
            "status",
            "minimum_length_ok",
        ],
    )
    effectrows = []
    core = []
    groupmembers = []
    human_review = "사람 검수 완료를 확인할 자료 없음"
    for r in data["ingredients"]:
        basis = json.loads(r["effect_basis"]) if r["effect_basis"] else {}
        for group in parse_pg_array(r["group_ids"]):
            groupmembers.append(
                {
                    "ingredient_id": r["ingredient_id"],
                    "group_id": group,
                    "mapping_status": "기존 매핑 유지",
                }
            )
        for reference, effects in [
            (False, {k: v for k, v in basis.items() if not k.startswith("_")}),
            (True, basis.get("_참고", {})),
        ]:
            for effect, b in effects.items():
                grade = b.get("등급", "")
                human = b.get("사람 논문 수")
                effectrows.append(
                    {
                        "ingredient_id": r["ingredient_id"],
                        "effect_code": effect,
                        "reference_only": reference,
                        "basis_sources_json": json.dumps(b.get("근거", []), ensure_ascii=False),
                        "existing_grade": grade,
                        "existing_display": b.get("표시", ""),
                        "paper_count": b.get("논문 수"),
                        "human_paper_count": human,
                        "direct_paper_count": b.get("직접 논문 수"),
                        "opposing_paper_count": b.get("효과 없음 논문 수"),
                        "original_mapping_review_status": b.get("검수", ""),
                        "evidence_grade_review_status": human_review if grade else "등급 없음",
                        "human_study_status": "기존 집계상 인체 논문 있음(내용 검수 전)"
                        if isinstance(human, int) and human > 0
                        else "기존 집계상 인체 논문0; 전체 연구 부재를 뜻하지 않음"
                        if human == 0
                        else "인체 논문 집계 없음",
                        "grading_version": "미인계",
                        "grading_paper_ids": "미인계",
                        "notes": b.get("설명", ""),
                        "new_papers_applied": False,
                    }
                )
        if r["is_core"] == "true":
            codes = parse_pg_array(r["effect_codes"])
            reasons = " / ".join(
                dict.fromkeys(
                    b.get("설명", "") for b in basis.get("_참고", {}).values() if b.get("설명")
                )
            )
            core.append(
                {
                    "ingredient_id": r["ingredient_id"],
                    "name_ko": r["name_ko"],
                    "effect_codes": r["effect_codes"],
                    "group_ids": r["group_ids"],
                    "effect_state": "효능코드 있음"
                    if codes
                    else "추천 제외 사유 기록"
                    if "한국 금지" in reasons
                    else "근거 부족/참고 단계",
                    "missing_group_state": "기존 그룹 있음"
                    if r["group_ids"]
                    else "그룹 미분류; 해당없음/누락 구분 미확인",
                    "notes": reasons,
                    "new_papers_applied": False,
                }
            )
    ctx.write_csv("01_성분논문/effect_evidence_status.csv", effectrows)
    ctx.write_csv("01_성분논문/ingredient_group_memberships.csv", groupmembers)
    ctx.write_csv("08_검수대기/core_ingredient_coverage.csv", core)
    ctx.counts["ingredient_lookup"] = {
        "entries": len(entries),
        "keys": len(resolutions),
        "multi_id_keys": len(collisions),
        "ambiguous_preferred_keys": sum(
            r["status"] == "ambiguous_same_priority" for r in resolutions
        ),
        "effect_records_including_reference": len(effectrows),
        "core": len(core),
        "core_without_effects": sum(not r["effect_codes"] for r in core),
    }
    return (lookup, strict)


def source_catalog(ctx: BuildContext, data: dict) -> None:
    sources = [r for r in data["sources"] if r["source_id"] != "2"]
    ctx.write_csv("07_출처검증/existing_sources_without_fastmoss.csv", sources)
    allsup = read_csv(ctx.supplement / "원문출처_manifest.csv")
    rows = []
    for r in allsup:
        url = r["url"]
        provider = (
            "14" if "ebi.ac.uk/europepmc" in url else "18" if "ncbi.nlm.nih.gov" in url else ""
        )
        rows.append(
            {
                **r,
                "document_id": "paper:" + r["paper_id"]
                if r.get("paper_id")
                else stable_id("DOC-", url),
                "existing_provider_source_id": provider,
                "document_role": "new_paper"
                if r.get("paper_id")
                else "source_supplement_or_registry",
                "train_permission": "CC BY 출처표기 조건; 데이터 검수 완료 후 사용범위 결정"
                if r.get("paper_id")
                else "미확인",
                "rag_permission": "문헌 검수·검색평가 전 후보" if r.get("paper_id") else "미확인",
                "baseline_path_unchanged": True,
            }
        )
    ctx.write_csv("07_출처검증/supplement_document_catalog.csv", rows)
    mapping = read_csv(ctx.supplement / "공식자료_출처및중복대조.csv")
    ctx.write_csv("07_출처검증/official_document_semantic_dedup.csv", mapping)
    ctx.counts["sources"] = {
        "existing_sources_excluding_fastmoss": len(sources),
        "supplement_documents": len(rows),
        "new_efficacy_grade_sources_auto_merged": 0,
    }
