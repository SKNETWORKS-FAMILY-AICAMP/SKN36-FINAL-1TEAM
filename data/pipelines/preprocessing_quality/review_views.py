"""Offline review views; preserve source values, ambiguity and comparison holds."""

from __future__ import annotations

import argparse
import csv
import json
from collections import Counter, defaultdict
from decimal import ROUND_HALF_UP, Decimal
from pathlib import Path

from ._io import QualityError, file_sha256, read_csv


def new_output(path: Path, inputs: list[Path]) -> Path:
    output = path.resolve()
    if any((p / ".git").exists() for p in (output, *output.parents)):
        raise QualityError("데이터 출력은 Git 저장소 밖에 지정하세요.")
    for item in inputs:
        source = item.resolve()
        if output.is_relative_to(source) or source.is_relative_to(output):
            raise QualityError("출력은 입력과 겹치지 않는 새 폴더여야 합니다.")
    if output.exists() and (not output.is_dir() or any(output.iterdir())):
        raise QualityError("기존 결과를 덮어쓰지 않습니다.")
    output.mkdir(parents=True, exist_ok=True)
    return output


def write_rows(path: Path, rows: list[dict], fields: list[str] | None = None) -> None:
    names = list(dict.fromkeys(k for r in rows for k in r)) if rows else fields
    if not names:
        raise QualityError("빈 결과에는 열 이름이 필요합니다.")
    with path.open("w", encoding="utf-8-sig", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=names)
        writer.writeheader()
        writer.writerows(rows)


def ph_roles(rows: list[dict]) -> list[dict]:
    result = []
    for source in rows:
        row = dict(source)
        kind, message = row["kind"], row["message"]
        numeric = bool(row["ph_min"] or row["ph_max"])
        if kind.startswith("규제 조건"):
            role = "provided_regulatory_condition"
        elif "다른 물질" in kind:
            role = "different_material_reference"
        elif "제형 권장값 아님" in message:
            role = "raw_material_solution_spec"
        elif kind.startswith("문헌 참고"):
            role = "literature_reference_only"
        elif kind == "미확인":
            role = "unverified_formulation_reference"
        else:
            role = "supplier_product_specific_reference"
        if numeric:
            blank = "not_blank"
        elif role in {"different_material_reference", "raw_material_solution_spec"}:
            blank = "intentional_scope_exclusion"
        elif role == "literature_reference_only":
            blank = "reference_not_numeric_rule"
        else:
            blank = "reference_gap"
        semantics = "range" if row["ph_min"] and row["ph_max"] else "one_sided"
        if not numeric:
            semantics = "not_a_numeric_rule"
        elif role == "supplier_product_specific_reference":
            if "전후" in message:
                semantics = "approximate_target_needs_source_review"
            elif "초과" in message or "미만" in message:
                semantics = "strict_comparison_needs_material_grade_review"
            elif row["ph_min"] == row["ph_max"]:
                semantics = "recommended_target_not_exact_constraint"
        row.update(
            typed_role=role,
            blank_reason=blank,
            numeric_semantics=semantics,
            automatically_fill_ph=False,
            new_legal_verification=False,
            generalize_to_group=False,
        )
        result.append(row)
    return result


def alias_views(ingredients: list[dict], resolutions: list[dict]) -> tuple[list, list]:
    by_id = {r["ingredient_id"]: r for r in ingredients}
    details, groups = [], defaultdict(list)
    for row in resolutions:
        if row["status"] != "ambiguous_same_priority":
            continue
        ids = tuple(sorted(set(row["preferred_candidate_ids"].split(";"))))
        if len(ids) < 2 or any(i not in by_id for i in ids):
            raise QualityError("별칭의 모호한 후보가 기준 성분표와 맞지 않습니다.")
        groups[ids].append(row["normalized_key"])
        for iid in ids:
            ingredient = by_id[iid]
            details.append(
                {
                    "normalized_key": row["normalized_key"],
                    "ingredient_id": iid,
                    **{k: ingredient.get(k, "") for k in ("name_ko", "inci_name", "cas_no")},
                    "assigned_ingredient_id": "",
                    "human_review_status": "pending",
                }
            )
    clusters = [
        {
            "candidate_ids": ";".join(ids),
            "normalized_keys": ";".join(sorted(keys)),
            "alias_count": len(keys),
            "identity_merge_permitted": False,
        }
        for ids, keys in sorted(groups.items())
    ]
    return details, clusters


def cas_views(ingredients: list[dict], candidates: list[dict]) -> list[dict]:
    by_id = {r["ingredient_id"]: r for r in ingredients}
    output = []
    for row in candidates:
        for iid in filter(None, row["candidate_ingredient_ids"].split(";")):
            if iid not in by_id:
                raise QualityError("CAS 후보가 기준 성분표에 없습니다.")
            ingredient = by_id[iid]
            output.append(
                {
                    **row,
                    "ingredient_candidate_id": iid,
                    "canonical_ko": ingredient["name_ko"],
                    "canonical_inci": ingredient["inci_name"],
                    "dictionary_cas": ingredient["cas_no"],
                    "assigned_ingredient_id": "",
                    "automatic_assignment": False,
                    "human_review_status": "pending",
                }
            )
    return output


def fx_reference(market: list[dict], responses: list[dict]) -> list[dict]:
    rates = {}
    for response in responses:
        data = response["data"]
        if not isinstance(data, list) or len(data) != 2 or not isinstance(data[1], list):
            raise QualityError("World Bank 응답 형식이 다릅니다.")
        for row in data[1]:
            if row["indicator"]["id"] != "PA.NUS.FCRF":
                raise QualityError("연평균 LCU/USD 이외의 지표입니다.")
            key = row["countryiso3code"], row["date"]
            value = None if row["value"] is None else Decimal(str(row["value"]))
            if value is not None and (not value.is_finite() or value <= 0):
                raise QualityError("환율은 유한한 양수 또는 결측이어야 합니다.")
            if key in rates and rates[key][0] != value:
                raise QualityError("동일 국가·연도 환율이 충돌합니다.")
            rates[key] = value, response["sha256"]
    result = []
    for row in market:
        rate, fingerprint = rates.get((row["country_code"], row["period"]), (None, ""))
        forecast = str(row["is_publisher_forecast"]).lower() == "true"
        local = row.get("currency") not in {"", "USD"}
        usable = local and rate is not None and not forecast
        derived = ""
        if usable:
            value = Decimal(row["value_in_base_currency"])
            if not value.is_finite() or value < 0:
                raise QualityError("시장규모는 유한한 음수 아닌 값이어야 합니다.")
            derived = str((value / rate).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP))
        result.append(
            {
                **row,
                "fx_lcu_per_usd": "" if rate is None else str(rate),
                "fx_source_sha256": fingerprint,
                "usd_reference_derived": derived,
                "fx_conversion_state": "same_year_reference_only"
                if usable
                else "forecast_no_future_realized_fx"
                if forecast
                else "not_converted",
                "cross_country_usd_comparable": False,
                "automatic_rank_eligible": False,
            }
        )
    return result


def build(base: Path, output: Path) -> dict:
    inputs = {
        "ph": base / "03_규제/ph_rule_status.csv",
        "ingredients": base / "01_성분논문/ingredients.csv",
        "aliases": base / "01_성분논문/ingredient_lookup_resolution.csv",
        "cas": base / "11_후속검수/02_규제CAS/regulation_cas_review.csv",
    }
    before = {str(p): file_sha256(p) for p in inputs.values()}
    ph = ph_roles(read_csv(inputs["ph"]))
    ingredients = read_csv(inputs["ingredients"])
    details, clusters = alias_views(ingredients, read_csv(inputs["aliases"]))
    cas = cas_views(ingredients, read_csv(inputs["cas"]))
    target = new_output(output, [base])
    write_rows(target / "ph_roles.csv", ph, ["rule_id"])
    write_rows(target / "alias_candidates.csv", details, ["normalized_key", "ingredient_id"])
    write_rows(target / "alias_groups.csv", clusters, ["candidate_ids", "normalized_keys"])
    write_rows(target / "cas_candidates.csv", cas, ["reg_id", "ingredient_candidate_id"])
    if before != {str(p): file_sha256(p) for p in inputs.values()}:
        raise QualityError("처리 중 입력이 변경됐습니다.")
    summary = {
        "ph_rows": len(ph),
        "blank_reasons": dict(Counter(r["blank_reason"] for r in ph)),
        "alias_candidates": len(details),
        "alias_groups": len(clusters),
        "cas_candidate_rows": len(cas),
        "automatic_assignments": 0,
    }
    (target / "summary.json").write_text(json.dumps(summary, ensure_ascii=False), encoding="utf8")
    return summary


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--base-dir", type=Path)
    mode.add_argument("--market-file", type=Path)
    parser.add_argument("--fx-json", type=Path, action="append", default=[])
    parser.add_argument("--output-dir", type=Path, required=True)
    args = parser.parse_args()
    if args.base_dir:
        result = build(args.base_dir.resolve(), args.output_dir)
    else:
        if not args.fx_json:
            parser.error("--market-file에는 --fx-json이 필요합니다.")
        paths = [args.market_file, *args.fx_json]
        before = {str(p): file_sha256(p) for p in paths}
        responses = [
            {"data": json.loads(p.read_text(encoding="utf8")), "sha256": before[str(p)]}
            for p in args.fx_json
        ]
        rows = fx_reference(read_csv(args.market_file), responses)
        target = new_output(args.output_dir, paths)
        write_rows(target / "market_fx_reference.csv", rows, ["record_id"])
        if before != {str(p): file_sha256(p) for p in paths}:
            raise QualityError("처리 중 환율 입력이 변경됐습니다.")
        result = {
            "market_rows": len(rows),
            "converted": sum(bool(r["usd_reference_derived"]) for r in rows),
        }
    print(json.dumps(result, ensure_ascii=False))


if __name__ == "__main__":
    main()
