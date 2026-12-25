"""Offline quality transformations; original facts and unresolved states are preserved."""

from __future__ import annotations

import json
import re
import unicodedata
from collections import Counter, defaultdict

from ._io import (
    BuildContext,
    normalize_name,
    normalize_text,
    read_csv,
    stable_id,
)


def regulation_queues(ctx: BuildContext, data: dict, lookup: dict, strict: dict) -> None:
    unlinked = []
    statuses = []
    ph = []
    limitrows = []
    group_rx = re.compile(
        (
            "\\b(?:salts?|derivatives?|compounds?|isomers?|except|mixtures?|alkali|radioactive)\\b"
            "|및|그 유도체|염류|화합물|방사성|(?:その|塩類)|(?:y sus|sales de)"
        ),
        re.I,
    )
    for r in data["regulations"]:
        numeric = any(r[c] for c in ["max_conc_pct", "leave_on_max_pct", "rinse_off_max_pct"])
        statuses.append(
            {
                "reg_id": r["reg_id"],
                "ingredient_id": r["ingredient_id"],
                "jurisdiction_code": r["jurisdiction_code"],
                "mapping_state": "기존 연결 유지"
                if r["ingredient_id"]
                else "미연결; 허용으로 해석 금지",
                "numeric_limit_state": "숫자 한도 있음(제품범위/환산/조건과 함께 해석)"
                if numeric
                else "숫자 미기재; 무제한 또는 허용 의미 아님",
                "source_id": r["source_id"],
                "source_version_state": "기존 출처의 원문/시행일 별도 대조",
                "auto_changed": False,
            }
        )
        if not r["ingredient_id"]:
            raw = r["raw_name"]
            matches = lookup.get(normalize_name(raw), [])
            ids = sorted({e["ingredient_id"] for e in matches})
            exact = sorted(strict.get(raw.strip().casefold(), set()))
            if group_rx.search(raw):
                category = "group_or_condition_text_candidate"
            elif len(exact) == 1:
                category = "unique_exact_inci_candidate"
            elif len(ids) > 1:
                category = "multiple_name_candidates"
            elif len(ids) == 1:
                category = "unique_normalized_name_candidate"
            else:
                category = "no_exact_candidate_in_dictionary"
            unlinked.append(
                {
                    "reg_id": r["reg_id"],
                    "jurisdiction_code": r["jurisdiction_code"],
                    "raw_name": raw,
                    "source_id": r["source_id"],
                    "category": category,
                    "candidate_ingredient_ids": ";".join(exact or ids),
                    "candidate_basis": "exact_full_inci"
                    if exact
                    else "normalized_name/alias"
                    if ids
                    else "no_match",
                    "assigned_ingredient_id": "",
                    "review_status": "규제 대상 동일성 사람 검수 필요",
                    "next_action": "그룹/조건 해석"
                    if category.startswith("group")
                    else "후보 원문 대조"
                    if ids
                    else "사전 밖 물질/누락 원문 대조",
                }
            )
        for col in ["max_conc_pct", "leave_on_max_pct", "rinse_off_max_pct"]:
            if r[col]:
                limitrows.append(
                    {
                        "reg_id": r["reg_id"],
                        "ingredient_id": r["ingredient_id"],
                        "jurisdiction_code": r["jurisdiction_code"],
                        "limit_field": col,
                        "value_pct": r[col],
                        "product_scope": r["product_scope"],
                        "limit_scope": r["limit_scope"],
                        "conc_basis": r["conc_basis"],
                        "basis_factor": r["basis_factor"],
                        "limit_note": r["limit_note"],
                        "conditions": r["conditions"],
                        "source_id": r["source_id"],
                        "review_status": "기존 원문 조건 보존; 규제 판정 새로 하지 않음",
                    }
                )
    for r in data["rules"]:
        if r["rule_type"] == "ph":
            ph.append(
                {
                    **r,
                    "numeric_state": "상하한 모두 미기재; 원문 확인 필요"
                    if not r["ph_min"] and (not r["ph_max"])
                    else "일부 또는 전체 수치 있음",
                    "auto_filled": False,
                }
            )
    ctx.write_csv("03_규제/row_status.csv", statuses)
    ctx.write_csv("03_규제/numeric_limits_long.csv", limitrows)
    ctx.write_csv("03_규제/ph_rule_status.csv", ph)
    ctx.write_csv("08_검수대기/regulation_unlinked_triage.csv", unlinked)
    source_links = read_csv(ctx.supplement / "공식자료_출처및중복대조.csv")
    regsupp = [r for r in source_links if r["source_key"].startswith(("jp_", "mx_"))]
    ctx.write_csv("03_규제/existing_regulation_source_supplements.csv", regsupp)
    ctx.counts["regulations"] = {
        "all": len(statuses),
        "unlinked": len(unlinked),
        "categories": dict(Counter(r["category"] for r in unlinked)),
        "normalized_limit_records": len(limitrows),
        "ids_auto_assigned": 0,
        "new_rules_added": 0,
        "ph_rules": len(ph),
        "ph_no_numeric": sum(not r["ph_min"] and (not r["ph_max"]) for r in ph),
    }


def manufacturer_tables(ctx: BuildContext, data: dict) -> None:
    existing = []
    moq = []
    for r in data["manufacturers"]:
        eligibility = (
            "manufacturer"
            if r["vendor_type"] == "제조사"
            else "not_in_default_manufacturer_candidates"
        )
        existing.append(
            {
                **r,
                "mfds_registration_state": "기존자료 true; 실명·공장 대조 전"
                if r["mfds_registered"] == "true"
                else "미확인/미등록 구분 자료 없음",
                "cgmp_state": "기존자료 true; 공식명단 독립대조 전"
                if r["cgmp"] == "true"
                else "미확인/미보유 구분 자료 없음",
                "business_identity_state": "익명화; 실명 대응표 필요",
                "inquiry_state": "익명화 비공개"
                if r["official_inquiry_url"] == "비공개"
                else "URL 있음"
                if r["official_inquiry_url"]
                else "미확인",
                "eligibility": eligibility,
                "cgmp_registry_match": "미연결",
                "auto_matched": False,
            }
        )
        if r["vendor_type"] == "제조사":
            moq.append(
                {
                    "vendor_key": "ANON:" + r["name"],
                    "condition_type": "기존 공개 MOQ",
                    "value_raw": r["public_moq"],
                    "unit": "개" if r["public_moq"] else "",
                    "condition_note": r["moq_condition"],
                    "formulations": r["formulations"],
                    "state": "수치 있음; 조건별 원문 대조 필요"
                    if r["public_moq"]
                    else "미공개/미확인;0으로 채우지 않음",
                    "checked_at": r["checked_at"],
                    "source_status": "기존 익명 표; 업체별 원문 URL 미인계",
                }
            )
    registry = []
    for r in read_csv(ctx.supplement / "제조사_CGMP_공식대조자료.csv"):
        name = r["manufacturer_name"]
        current = re.split("\\(구[,\\s]?|（구[,\\s]?", name, maxsplit=1)[0].strip()

        def company(s):
            return re.sub(
                "주식회사|유한회사|\\(주\\)|㈜|\\s", "", unicodedata.normalize("NFKC", s)
            ).casefold()

        key = stable_id("SITE-", company(current), normalize_text(r["site_address"]))
        state = {"폐업": "closed", "자진취하": "withdrawn", "취소": "cancelled"}.get(
            r["registry_status"], "no_cancellation_flag_in_this_snapshot"
        )
        registry.append(
            {
                **r,
                "manufacturer_name_normalized": company(current),
                "site_key": key,
                "status_code": state,
                "as_of_date": r["as_of"],
                "is_current_today_verified": False,
                "existing_anonymous_vendor_id": "",
                "match_state": "실명 대응표 없음; 자동 매칭 안 함",
            }
        )
    public_conditions = read_csv(ctx.supplement / "제조사_공개조건_보완후보.csv")
    for r in public_conditions:
        value = r["public_value"]
        nums = re.findall("\\d+(?:\\.\\d+)?", value)
        kind = (
            "minimum_content_production"
            if r["condition_type"] == "내용물 생산"
            else "recommended_quantity"
            if "권장" in r["condition_type"]
            else "economic_material_quantity"
            if "경제" in r["condition_type"]
            else "lead_time_reference"
        )
        moq.append(
            {
                "vendor_key": r["candidate_vendor_key"],
                "condition_type": r["condition_type"],
                "value_raw": value,
                "unit": r["unit"],
                "condition_note": r["condition_note"],
                "formulations": r["public_manufacturing_scope"],
                "state": "업체 공식 공개조건; 기존 익명 업체와 연결 전",
                "source_url": r["source_url"],
                "official_inquiry_url": r["official_inquiry_url"],
                "quantity_kind": kind,
                "minimum_numeric": nums[0] if nums and "최대" not in value else "",
                "maximum_numeric": nums[-1] if nums and ("~" in value or "최대" in value) else "",
                "is_finished_product_moq": False,
            }
        )
    ctx.write_csv("04_제조사/manufacturers_with_unknown_states.csv", existing)
    ctx.write_csv("04_제조사/cgmp_registry_normalized.csv", registry)
    ctx.write_csv("04_제조사/moq_and_leadtime_conditions.csv", moq)
    bysite = defaultdict(list)
    for r in registry:
        bysite[r["site_key"]].append(r)
    conflicts = [
        {
            "site_key": k,
            "registry_numbers": ";".join(r["registry_number"] for r in rs),
            "status_codes": ";".join(sorted({r["status_code"] for r in rs})),
            "state": "복수 이력 유지; 최신 지정일만으로 현재유효 판단 금지",
        }
        for k, rs in bysite.items()
        if len(rs) > 1
    ]
    ctx.write_csv(
        "08_검수대기/cgmp_multiple_site_records.csv",
        conflicts,
        ["site_key", "registry_numbers", "status_codes", "state"],
    )
    ctx.counts["manufacturers"] = {
        "anonymous_rows": len(existing),
        "manufacturer_candidates": sum(r["vendor_type"] == "제조사" for r in existing),
        "cgmp_records": len(registry),
        "cgmp_statuses": dict(Counter(r["status_code"] for r in registry)),
        "condition_records": len(moq),
        "public_new_condition_records": len(public_conditions),
        "automatically_matched_vendors": 0,
        "multi_history_sites": len(conflicts),
    }


def market_versions(ctx: BuildContext, data: dict) -> None:
    records = []
    for i, r in enumerate(data["market_indicators"], 2):
        if r["source_id"] == "2":
            continue
        if r["metric"] != "market_size":
            continue
        records.append(
            {
                "record_id": stable_id("MK-", "baseline", i),
                "country_code": r["country_code"],
                "metric": "market_size",
                "dimension": r["dimension"],
                "period": r["period"],
                "value": r["value"],
                "unit": r["unit"],
                "unit_verification": "unverified_original_unit",
                "value_type": "unknown_in_baseline",
                "report_vintage": "unknown",
                "source_as_of": "unknown",
                "source_ref": "19",
                "source_file": "baseline:market_indicators.csv",
                "comparison_group": r["compare_group"],
                "is_market_target": next(
                    c["is_market_target"]
                    for c in data["countries"]
                    if c["country_code"] == r["country_code"]
                ),
                "is_publisher_forecast": "unknown",
                "original_row": i,
                "default_use": "withhold_unit_and_vintage_unverified",
            }
        )
    for r in read_csv(ctx.supplement / "시장규모_공식보고서_확인값.csv"):
        is_forecast = r["value_type"] == "전망(E)"
        records.append(
            {
                "record_id": stable_id("MK-", r["country_code"], r["period"], r["report_vintage"]),
                "country_code": r["country_code"],
                "metric": "market_size",
                "dimension": r["dimension"],
                "period": r["period"],
                "value": r["value"],
                "unit": r["unit"],
                "unit_verification": "verified_in_report_table",
                "value_type": "publisher_forecast" if is_forecast else "not_marked_E_in_report",
                "report_vintage": r["report_vintage"],
                "source_as_of": r["source_as_of"],
                "source_ref": r["source_url"],
                "source_file": r["source_file"],
                "pdf_page": r["pdf_page"],
                "comparison_group": "|".join(
                    [
                        "KHIDI",
                        r["report_vintage"],
                        r["period"],
                        r["dimension"],
                        "E" if is_forecast else "no_E",
                        r["unit"],
                    ]
                ),
                "is_market_target": r["is_market_target"],
                "is_publisher_forecast": str(is_forecast).lower(),
                "default_use": "use_with_scope_vintage_and_forecast_label",
                "training_permission": "미확인; 보고서 전망을 실측 또는 자체ML예측으로 사용 금지",
            }
        )
    groups = defaultdict(list)
    for r in records:
        groups[r["country_code"], r["dimension"], r["period"]].append(r)
    preferred = []
    conflicts = []
    for key, rs in groups.items():
        known = [r for r in rs if r["unit_verification"] == "verified_in_report_table"]
        if known:
            preferred.append(max(known, key=lambda r: int(r["report_vintage"])))
        if len(rs) > 1:
            conflicts.append(
                {
                    "country_code": key[0],
                    "dimension": key[1],
                    "period": key[2],
                    "record_ids": ";".join(r["record_id"] for r in rs),
                    "values_and_vintages_json": json.dumps(
                        [
                            {k: r[k] for k in ["value", "unit", "report_vintage", "value_type"]}
                            for r in rs
                        ],
                        ensure_ascii=False,
                    ),
                    "action": "검증된 보고서 우선 파생뷰; 원자료 모두 보존",
                }
            )
    ctx.write_csv("05_시장통계/market_size_all_versions.csv", records)
    ctx.write_csv("05_시장통계/market_size_verified_preferred_view.csv", preferred)
    ctx.write_csv("08_검수대기/market_size_version_comparisons.csv", conflicts)
    countries = {r["country_code"] for r in data["countries"] if r["is_market_target"] == "true"}
    covered = {r["country_code"] for r in preferred if r["is_market_target"] == "true"}
    ctx.write_csv(
        "05_시장통계/market_size_target_coverage.csv",
        [
            {
                "country_code": c,
                "coverage": "verified_report_available"
                if c in covered
                else "not_in_collected_report_tables",
                "zero_filled": False,
            }
            for c in sorted(countries)
        ],
    )
    indicators = [
        r
        for r in data["market_indicators"]
        if r["source_id"] != "2" and r["metric"] != "market_size"
    ]
    ctx.write_csv("05_시장통계/non_fastmoss_indicators.csv", indicators)
    ctx.write_csv(
        "05_시장통계/export_observations.csv",
        [r for r in data["market_export"] if r["source_id"] != "2"],
    )
    ctx.write_csv(
        "05_시장통계/cleanser_export_observations.csv",
        [r for r in data["market_extra"] if r["source_id"] != "2"],
    )
    ctx.counts["market"] = {
        "all_version_rows": len(records),
        "verified_preferred_rows": len(preferred),
        "prior_rows_withheld": sum(
            r["unit_verification"] != "verified_in_report_table" for r in records
        ),
        "version_comparison_keys": len(conflicts),
        "market_targets_covered": len(covered),
        "market_targets_missing": sorted(countries - covered),
        "fastmoss_rows_in_outputs": 0,
        "non_fastmoss_indicators": len(indicators),
    }
