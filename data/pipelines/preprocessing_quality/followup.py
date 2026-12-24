"""Trace existing grades, CAS candidates and training overlap without changing source facts."""

from __future__ import annotations

import argparse
import ast
import csv
import html
import json
import re
import sys
import unicodedata
from collections import Counter, defaultdict
from datetime import UTC, datetime
from pathlib import Path

from ._io import (
    BuildContext,
    QualityConfig,
    QualityError,
    file_sha256,
    read_csv,
    read_jsonl,
    stable_id,
)

CAS_PATTERN = re.compile(r"(?<![\d-])\d{2,7}-\d{2}-\d(?![\d-])")
POLICY_CONSTANTS = {
    "READ_OUT",
    "RANK_HUMAN",
    "RANK_LAB",
    "RANK_UNUSED",
    "NO_EFFECT",
    "RESULT_TYPES",
    "NOT_APPLIED",
}
POLICY_FUNCTIONS = {"grade_of", "count_papers", "one_side_only"}
POLICY_PATH = Path(__file__).resolve().parents[1] / "preprocessing/13_paper_effects.py"


def load_grade_policy(path: Path = POLICY_PATH) -> dict:
    """Reuse three pure functions; importing the legacy script requires private data paths.

    The repository-owned script is the authority. Only literal policy constants and
    named function definitions are loaded; imports, path resolution and main never run.
    The full script SHA is recorded so a policy revision cannot silently replace this run.
    """
    tree = ast.parse(path.read_text(encoding="utf-8-sig"))
    namespace = {"defaultdict": defaultdict}
    functions = []
    for node in tree.body:
        if isinstance(node, ast.Assign):
            names = set()
            for target in node.targets:
                if isinstance(target, ast.Name):
                    names.add(target.id)
                elif isinstance(target, ast.Tuple):
                    names.update(x.id for x in target.elts if isinstance(x, ast.Name))
            if not names & POLICY_CONSTANTS:
                continue
            value = ast.literal_eval(node.value)
            if isinstance(node.targets[0], ast.Tuple):
                for name, part in zip(node.targets[0].elts, value, strict=True):
                    namespace[name.id] = part
            else:
                namespace[node.targets[0].id] = value
        if isinstance(node, ast.FunctionDef) and node.name in POLICY_FUNCTIONS:
            functions.append(node)
    if not POLICY_CONSTANTS <= namespace.keys() or {n.name for n in functions} != POLICY_FUNCTIONS:
        raise QualityError("기존 등급 코드의 구조가 바뀌었습니다. 정책 연결을 검토하세요.")
    module = ast.Module(body=functions, type_ignores=[])
    exec(compile(module, str(path), "exec"), namespace)
    namespace["sha256"] = file_sha256(path)
    return namespace


def valid_cas(value: str) -> bool:
    if not CAS_PATTERN.fullmatch(value):
        return False
    digits = value.replace("-", "")
    return sum(i * int(c) for i, c in enumerate(reversed(digits[:-1]), 1)) % 10 == int(digits[-1])


def cas_review(
    ingredients: list[dict], regulations: list[dict], sources: dict | None = None
) -> tuple[list[dict], dict]:
    index = defaultdict(set)
    core = {r["ingredient_id"] for r in ingredients if r["is_core"].casefold() == "true"}
    for row in ingredients:
        for token in CAS_PATTERN.findall(row["cas_no"]):
            if valid_cas(token):
                index[token].add(row["ingredient_id"])
    output = []
    unlinked = [r for r in regulations if not r["ingredient_id"]]
    for row in unlinked:
        tokens = defaultdict(list)
        for field in ("raw_name", "conditions", "limit_note"):
            for match in CAS_PATTERN.finditer(row[field]):
                tokens[match.group()].append({"field": field, "start": match.start()})
        # Preserve all original tokens: a checksum alone cannot correct a truncated number.
        for token, locations in sorted(tokens.items()):
            ok = valid_cas(token)
            ids = sorted(index[token]) if ok else []
            output.append(
                {
                    "reg_id": row["reg_id"],
                    "jurisdiction_code": row["jurisdiction_code"],
                    "source_id": row["source_id"],
                    "source_url": (sources or {}).get(row["source_id"], {}).get("url", ""),
                    "list_type": row.get("list_type", ""),
                    "status": row.get("status", ""),
                    "ref_no": row.get("ref_no", ""),
                    "raw_name": row["raw_name"],
                    "cas_token": token,
                    "checksum_valid": ok,
                    "candidate_ingredient_ids": ";".join(ids),
                    "core_candidate_ids": ";".join(i for i in ids if i in core),
                    "candidate_state": "invalid_checksum"
                    if not ok
                    else "no_dictionary_match"
                    if not ids
                    else "multiple_dictionary_ids"
                    if len(ids) > 1
                    else "unique_dictionary_candidate",
                    "source_locations": json.dumps(locations, ensure_ascii=False),
                    "tokens_in_regulation_row": len(tokens),
                    "correction_note_present": "CAS보정" in row["conditions"],
                    "raw_conditions": row["conditions"],
                    "assigned_ingredient_id": "",
                    "human_verdict": "",
                    "human_note": "",
                    "next_action": (
                        "행 전체의 혼합물·그룹·염·교정 이력을 원문과 대조; " "후보 자동 연결 금지"
                    ),
                }
            )
    counts = Counter(r["candidate_state"] for r in output)
    return output, {
        "unlinked_regulations": len(unlinked),
        "rows_with_cas": len({r["reg_id"] for r in output}),
        "token_rows": len(output),
        "candidate_states": dict(counts),
        "rows_with_dictionary_candidates": len(
            {r["reg_id"] for r in output if r["candidate_ingredient_ids"]}
        ),
        "rows_with_core_candidates": len({r["reg_id"] for r in output if r["core_candidate_ids"]}),
        "automatically_assigned": 0,
    }


def grade_review(ingredients: list[dict], evidence: list[dict], policy: dict) -> tuple:
    inci = {r["ingredient_id"]: r["inci_name"].upper() for r in ingredients}
    counts, read_out = policy["count_papers"](evidence, inci)
    grouped = defaultdict(list)
    for row in evidence:
        if row["evidence_type"] == "efficacy":
            grouped[row["ingredient_id"], row["effect_code"], row["paper_id"]].append(row)
    traces, memberships, mismatches = [], [], []
    fields = {
        "등급": None,
        "논문 수": "all",
        "사람 논문 수": "human",
        "직접 논문 수": "direct",
        "효과 없음 논문 수": "against",
    }
    for ingredient in ingredients:
        iid = ingredient["ingredient_id"]
        basis = json.loads(ingredient["effect_basis"] or "{}")
        entries = {(k, "shown"): v for k, v in basis.items() if not k.startswith("_")}
        entries.update({(k, "reference"): v for k, v in basis.get("_참고", {}).items()})
        for effect in counts.get(iid, {}):
            if not any(k[0] == effect for k in entries):
                entries[effect, "not_in_effect_basis"] = {}
        for (effect, location), stored in sorted(entries.items()):
            count = counts.get(iid, {}).get(effect, {})
            count = {k: set(count.get(k, set())) for k in ("all", "human", "direct", "against")}
            grade = policy["grade_of"](count)
            mismatch = []
            for key, category in fields.items():
                if key not in stored or stored[key] is None:
                    continue
                recomputed = grade if category is None else len(count[category])
                if stored[key] != recomputed:
                    mismatch.append(key)
            trace = {
                "ingredient_id": iid,
                "name_ko": ingredient["name_ko"],
                "is_core": ingredient["is_core"],
                "effect_code": effect,
                "basis_location": location,
                "stored_grade": stored.get("등급", ""),
                "recomputed_grade_for_audit": grade,
                "human_paper_ids": ";".join(sorted(count["human"])),
                "direct_paper_ids": ";".join(sorted(count["direct"])),
                "against_paper_ids": ";".join(sorted(count["against"])),
                "counted_paper_ids": ";".join(sorted(count["all"])),
                "human_paper_count": len(count["human"]),
                "direct_paper_count": len(count["direct"]),
                "against_paper_count": len(count["against"]),
                "paper_count": len(count["all"]),
                "has_human_study": bool(count["human"]),
                "official_and_paper_sources_as_stored": json.dumps(
                    stored.get("근거", []), ensure_ascii=False
                ),
                "review_status_as_stored": stored.get("검수", ""),
                "stored_values_comparison": "mismatch"
                if mismatch
                else "stored_fields_match"
                if stored
                else "no_stored_fields",
                "mismatch_fields": ";".join(mismatch),
                "rule_sha256": policy["sha256"],
                "original_calculated_at": "",
                "human_review_complete": False,
                "grade_updated": False,
            }
            traces.append(trace)
            if mismatch:
                mismatches.append(trace)
            paper_ids = {p for i, e, p in grouped if (i, e) == (iid, effect)}
            for pid in sorted(paper_ids):
                rows = grouped[iid, effect, pid]
                roles = [k for k in count if pid in count[k]]
                key = (pid, inci[iid], effect)
                memberships.append(
                    {
                        "ingredient_id": iid,
                        "effect_code": effect,
                        "paper_id": pid,
                        "basis_location": location,
                        "count_roles": ";".join(roles),
                        "not_counted_reason": ""
                        if roles
                        else "policy_READ_OUT"
                        if key in policy["READ_OUT"]
                        else "review_status_or_rank_excluded",
                        "policy_READ_OUT_reason": policy["READ_OUT"].get(key, ""),
                        "evidence_keys": ";".join(sorted(r["evidence_key"] for r in rows)),
                        "evidence_ranks": ";".join(sorted({r["evidence_rank"] for r in rows})),
                        "finding_types": ";".join(sorted({r["finding_type"] for r in rows})),
                        "test_subjects": ";".join(sorted({r["test_subject"] for r in rows})),
                        "test_routes": ";".join(sorted({r["test_route"] for r in rows})),
                        "test_conditions": ";".join(
                            sorted({r.get("test_condition", "") for r in rows})
                        ),
                        "result_directions": ";".join(
                            sorted({r["result_direction"] for r in rows})
                        ),
                        "exclude_reasons": ";".join(sorted({r["exclude_reason"] for r in rows})),
                        "rule_sha256": policy["sha256"],
                        "human_review_complete": False,
                    }
                )
    return (
        traces,
        memberships,
        mismatches,
        {
            "effect_records": len(traces),
            "stored_effect_records": sum(
                r["basis_location"] != "not_in_effect_basis" for r in traces
            ),
            "unlisted_effect_records": sum(
                r["basis_location"] == "not_in_effect_basis" for r in traces
            ),
            "paper_membership_rows": len(memberships),
            "stored_value_mismatch_records": len(mismatches),
            "READ_OUT_used": len(read_out),
            "grade_updates": 0,
            "original_calculation_timestamp_recovered": False,
        },
    )


def fact_text_key(text: str) -> str:
    # Preserve punctuation, negation and numbers. This is an overlap key, not fact identity.
    return re.sub(
        r"\s+", " ", unicodedata.normalize("NFKC", html.unescape(text)).casefold()
    ).strip()


def training_overlap(rows: list[dict], threshold: float = 0.85) -> tuple:
    texts = [fact_text_key(r["fact"]["value"]) for r in rows]
    exact = defaultdict(list)
    for i, text in enumerate(texts):
        if text:
            exact[text].append(i)
    exact_rows = []
    for text, indices in sorted(exact.items()):
        if len(indices) < 2:
            continue
        folds = {rows[i]["fold"] for i in indices}
        exact_rows.append(
            {
                "text_group_id": stable_id("TEXT-", text),
                "fact_ids": ";".join(rows[i]["fact"]["fact_id"] for i in indices),
                "ingredient_ids": ";".join(sorted({rows[i]["ingredient_id"] for i in indices})),
                "paper_ids": ";".join(
                    sorted({p for i in indices for p in rows[i]["fact"]["source_ids"]})
                ),
                "folds": ";".join(map(str, sorted(folds))),
                "cross_fold": len(folds) > 1,
                "normalized_text": text,
                "action": "문장 중복 검토; 서로 다른 성분의 사실은 자동 병합 금지",
            }
        )
    # Exact set-Jaccard over token 5-grams. Full postings avoid approximate-search misses.
    shingles = []
    for text in texts:
        tokens = re.findall(r"\w+", text)
        shingles.append({tuple(tokens[i : i + 5]) for i in range(len(tokens) - 4)})
    postings = defaultdict(list)
    near = []
    for i, grams in enumerate(shingles):
        if len(grams) < 6:
            continue  # Short passages are too weak for the near-duplicate heuristic.
        candidates = Counter(j for g in grams for j in postings[g])
        for j, common in sorted(candidates.items()):
            if texts[i] == texts[j]:
                continue
            score = common / (len(grams) + len(shingles[j]) - common)
            if score < threshold:
                continue
            a, b = rows[j], rows[i]
            near.append(
                {
                    "left_fact_id": a["fact"]["fact_id"],
                    "right_fact_id": b["fact"]["fact_id"],
                    "left_ingredient_id": a["ingredient_id"],
                    "right_ingredient_id": b["ingredient_id"],
                    "left_papers": ";".join(a["fact"]["source_ids"]),
                    "right_papers": ";".join(b["fact"]["source_ids"]),
                    "left_fold": a["fold"],
                    "right_fold": b["fold"],
                    "cross_fold": a["fold"] != b["fold"],
                    "token_5gram_jaccard": round(score, 8),
                    "left_text": a["fact"]["value"],
                    "right_text": b["fact"]["value"],
                    "human_verdict": "",
                    "action": "숫자·부정·대상 차이 검토 후 분할 묶음 결정",
                }
            )
        for gram in grams:
            postings[gram].append(i)
    # A proposed split group joins only same-paper and identical-text records, not near matches.
    parent = list(range(len(rows)))

    def find(i):
        while parent[i] != i:
            parent[i] = parent[parent[i]]
            i = parent[i]
        return i

    owners = {}
    for i, row in enumerate(rows):
        keys = [("paper", p) for p in row["fact"]["source_ids"]]
        if texts[i]:
            keys.append(("text", texts[i]))
        for key in keys:
            if key in owners:
                parent[find(i)] = find(owners[key])
            else:
                owners[key] = i
    groups = defaultdict(list)
    for i in range(len(rows)):
        groups[find(i)].append(i)
    membership = []
    for indices in groups.values():
        gid = stable_id("SPLIT-", *sorted(rows[i]["fact"]["fact_id"] for i in indices))
        folds = {rows[i]["fold"] for i in indices}
        for i in indices:
            membership.append(
                {
                    "fact_id": rows[i]["fact"]["fact_id"],
                    "source_row": i + 1,
                    "proposed_split_group": gid,
                    "original_fold": rows[i]["fold"],
                    "group_original_folds": ";".join(map(str, sorted(folds))),
                    "group_cross_fold": len(folds) > 1,
                    "basis": "same_source_paper_or_identical_normalized_text",
                    "fold_changed": False,
                    "training_ready": False,
                }
            )
    return (
        exact_rows,
        near,
        membership,
        {
            "input_candidates": len(rows),
            "exact_text_groups": len(exact_rows),
            "exact_text_cross_fold_groups": sum(r["cross_fold"] for r in exact_rows),
            "near_duplicate_pairs": len(near),
            "near_duplicate_cross_fold_pairs": sum(r["cross_fold"] for r in near),
            "proposed_split_groups": len(groups),
            "proposed_groups_with_cross_fold": sum(
                len({rows[i]["fold"] for i in v}) > 1 for v in groups.values()
            ),
            "near_duplicate_threshold": threshold,
            "near_matches_automatically_grouped": False,
            "folds_changed": 0,
            "training_ready": False,
        },
    )


def prepare_training_candidates(rows: list[dict], regulations: list[dict]) -> tuple:
    """Prepare reversible text and review holds while keeping every original field.

    KR restrictions describe the supplied snapshot, not verified current law.
    They trigger purpose/jurisdiction review, never worldwide prohibition.
    """
    restricted = defaultdict(list)
    for reg in regulations:
        if (
            reg["ingredient_id"]
            and reg["jurisdiction_code"] == "KR"
            and reg.get("status") == "prohibited"
        ):
            restricted[reg["ingredient_id"]].append(reg)
    prepared, changes, holds = [], [], []
    keys = defaultdict(list)
    for i, row in enumerate(rows):
        text = row["fact"]["value"]
        clean = text
        applied = []
        # A heading joined to an uppercase word, not ordinary "Background ..." prose.
        clean, count = re.subn(r"^(?:Background|Methods|Results|Conclusions?)(?=[A-Z])", "", clean)
        if count:
            applied.append("remove_joined_section_heading")
        clean, count = re.subn(r"(?<=\d)–(?=\d)", "-", clean)
        if count:
            applied.append("normalize_numeric_range_dash")
        spaced = re.sub(r"\s+", " ", clean).strip()
        if spaced != clean:
            applied.append("normalize_whitespace")
        clean = spaced
        refs = restricted[row["ingredient_id"]]
        flags = []
        if row["service_deferred"]:
            flags.append("existing_service_contract_deferred")
        if refs:
            flags.append("KR_prohibited_in_supplied_snapshot_purpose_review")
        meta = {
            "prepared_fact_text": clean,
            "text_changes": applied,
            "scope_flags": flags,
            "scope_reg_ids": sorted(r["reg_id"] for r in refs),
            "scope_source_ids": sorted({r["source_id"] for r in refs}),
            "scope_jurisdiction": "KR" if refs else "",
            "duplicate_of_fact_id": "",
            "duplicate_basis": "",
            "review_state": "hold_for_contract_or_jurisdiction_review"
            if flags
            else "content_review_pending",
            "human_review_complete": False,
            "training_ready": False,
            "original_fields_preserved": True,
        }
        prepared.append({**row, "followup_preprocessing": meta})
        key = (
            row["task"],
            row["ingredient_id"],
            tuple(sorted(row["effects"])),
            tuple(sorted(row["fact"]["source_ids"])),
            fact_text_key(clean),
        )
        if key[-1]:
            keys[key].append(i)
        if applied:
            changes.append(
                {
                    "fact_id": row["fact"]["fact_id"],
                    "ingredient_id": row["ingredient_id"],
                    "paper_ids": ";".join(row["fact"]["source_ids"]),
                    "fold": row["fold"],
                    "changes": ";".join(applied),
                    "original_fact_text": text,
                    "prepared_fact_text": clean,
                    "original_fact_replaced": False,
                }
            )
        if flags:
            holds.append(
                {
                    "fact_id": row["fact"]["fact_id"],
                    "ingredient_id": row["ingredient_id"],
                    "name": row["name"],
                    "effects": ";".join(row["effects"]),
                    "paper_ids": ";".join(row["fact"]["source_ids"]),
                    "flags": ";".join(flags),
                    "scope_jurisdiction": "KR" if refs else "",
                    "reg_ids": ";".join(meta["scope_reg_ids"]),
                    "source_ids": ";".join(meta["scope_source_ids"]),
                    "next_action": "국가·설명/추천 목적·답변 계약 검수; 세계 공통 금지로 확대 금지",
                    "human_verdict": "",
                    "training_ready": False,
                }
            )
    duplicates = 0
    for indices in keys.values():
        ordered = sorted(indices, key=lambda i: (rows[i]["fact"]["fact_id"], i))
        for i in ordered[1:]:
            meta = prepared[i]["followup_preprocessing"]
            meta["duplicate_of_fact_id"] = rows[ordered[0]]["fact"]["fact_id"]
            meta["duplicate_basis"] = "same_task_ingredient_effect_source_and_prepared_text"
            duplicates += 1
    return (
        prepared,
        changes,
        holds,
        {
            "input_candidates": len(rows),
            "preserved_candidates": len(prepared),
            "text_prepared_records": len(changes),
            "duplicate_review_records": duplicates,
            "existing_service_contract_holds": sum(r["service_deferred"] for r in rows),
            "KR_snapshot_scope_review_records": sum(
                bool(r["followup_preprocessing"]["scope_reg_ids"]) for r in prepared
            ),
            "combined_review_holds": len(holds),
            "original_fact_texts_replaced": 0,
            "answers_generated": 0,
            "training_ready_records": 0,
        },
    )


def _load(path: Path, required: set[str]) -> list[dict]:
    with path.open(encoding="utf-8-sig", newline="") as stream:
        fields = set(csv.DictReader(stream).fieldnames or [])
    if not required <= fields:
        raise QualityError(f"{path.name}: 필요한 열이 없습니다.")
    return read_csv(path)


def run(baseline: Path, quality: Path, output: Path) -> dict:
    config = QualityConfig(baseline=baseline, supplement=quality, output=output)
    config.validate_output(building=True)
    ctx = BuildContext(config)
    paths = [
        config.baseline / "1_DB표/ingredients.csv",
        config.baseline / "1_DB표/regulations.csv",
        config.baseline / "2_Neo4j용/evidence_neo4j.csv",
        config.baseline / "4_sLLM학습후보/evidence_candidates.jsonl",
        config.supplement / "validation_result.json",
        config.supplement / "input_locations.json",
        config.supplement / "01_성분논문/new_paper_provenance.csv",
        config.supplement / "07_출처검증/input_fingerprints.csv",
        config.baseline / "1_DB표/sources.csv",
        POLICY_PATH,
    ]
    if not all(p.is_file() for p in paths):
        raise QualityError("후속 점검에 필요한 기존 패키지 또는 품질 보완본 파일이 없습니다.")
    before = {p: file_sha256(p) for p in paths}
    result = json.loads(paths[4].read_text(encoding="utf8"))
    locations = json.loads(paths[5].read_text(encoding="utf8"))
    if result.get("passed") is not True or Path(locations["baseline"]).resolve() != config.baseline:
        raise QualityError("검증을 통과한 동일 기준 패키지의 품질 보완본이 필요합니다.")
    prior_hashes = {Path(r["path"]).resolve(): r["sha256"] for r in read_csv(paths[7])}
    if any(prior_hashes.get(p) != before[p] for p in paths if p.is_relative_to(config.baseline)):
        raise QualityError(
            "품질 보완본 검증 당시와 기준 입력이 다릅니다. build·verify를 다시 실행하세요."
        )
    ingredients = _load(
        paths[0], {"ingredient_id", "name_ko", "inci_name", "cas_no", "is_core", "effect_basis"}
    )
    regulations = _load(
        paths[1],
        {
            "reg_id",
            "ingredient_id",
            "jurisdiction_code",
            "source_id",
            "raw_name",
            "conditions",
            "limit_note",
        },
    )
    evidence = _load(
        paths[2],
        {
            "evidence_key",
            "evidence_type",
            "ingredient_id",
            "effect_code",
            "paper_id",
            "evidence_rank",
            "finding_type",
            "test_route",
            "review_status",
            "exclude_reason",
            "test_subject",
            "result_direction",
        },
    )
    rows = read_jsonl(paths[3])
    policy = load_grade_policy()
    traces, members, mismatches, grade_counts = grade_review(ingredients, evidence, policy)
    sources = {r["source_id"]: r for r in _load(paths[8], {"source_id", "url"})}
    cas, cas_counts = cas_review(ingredients, regulations, sources)
    matched = defaultdict(list)
    for row in cas:
        if row["candidate_ingredient_ids"]:
            matched[row["reg_id"]].append(row)
    name_of = {r["ingredient_id"]: r["name_ko"] for r in ingredients}
    priority_review = []
    for reg_id, matches in sorted(matched.items()):
        candidate_ids = sorted(
            {i for r in matches for i in r["candidate_ingredient_ids"].split(";")}
        )
        first = matches[0]
        priority_review.append(
            {
                "규제ID": reg_id,
                "관할": first["jurisdiction_code"],
                "원문물질명": first["raw_name"],
                "일치CAS": ";".join(r["cas_token"] for r in matches),
                "성분후보ID": ";".join(candidate_ids),
                "성분후보명": ";".join(name_of[i] for i in candidate_ids),
                "출처ID": first["source_id"],
                "출처URL": first["source_url"],
                "원문참조번호": first["ref_no"],
                "목록구분": first["list_type"],
                "원문조건": first["raw_conditions"],
                "검수할내용": "개별 물질인지 그룹·혼합물인지 확인하고 CAS 교정 이력과 원문 대조",
                "연결확정ID": "",
                "검수자": "",
                "검수메모": "",
            }
        )
    exact, near, split, train_counts = training_overlap(rows)
    prepared, text_changes, scope_holds, preparation_counts = prepare_training_candidates(
        rows, regulations
    )
    # All validation and calculations complete before writing a new output directory.
    config.output.mkdir(parents=True, exist_ok=True)
    tables = {
        "01_효능등급/effect_grade_trace.csv": (traces, ["ingredient_id", "effect_code"]),
        "01_효능등급/paper_count_membership.csv": (
            members,
            ["ingredient_id", "effect_code", "paper_id"],
        ),
        "01_효능등급/stored_value_mismatches.csv": (
            mismatches,
            list(traces[0]) if traces else ["ingredient_id", "effect_code"],
        ),
        "02_규제CAS/regulation_cas_review.csv": (
            cas,
            ["reg_id", "cas_token", "candidate_ingredient_ids", "assigned_ingredient_id"],
        ),
        "02_규제CAS/규제_우선검토_후보.csv": (
            priority_review,
            ["규제ID", "성분후보ID", "연결확정ID", "검수자", "검수메모"],
        ),
        "03_학습중복/exact_text_groups.csv": (exact, ["text_group_id", "fact_ids", "cross_fold"]),
        "03_학습중복/near_duplicate_pairs.csv": (
            near,
            ["left_fact_id", "right_fact_id", "cross_fold"],
        ),
        "03_학습중복/proposed_split_membership.csv": (
            split,
            ["fact_id", "proposed_split_group", "training_ready"],
        ),
    }
    tables.update(
        {
            "04_학습전처리/text_preparation_changes.csv": (
                text_changes,
                ["fact_id", "original_fact_text", "prepared_fact_text"],
            ),
            "04_학습전처리/contract_and_jurisdiction_holds.csv": (
                scope_holds,
                ["fact_id", "ingredient_id", "flags", "reg_ids", "training_ready"],
            ),
        }
    )
    for filename, (data, empty_fields) in tables.items():
        ctx.write_csv(filename, data, list(data[0]) if data else empty_fields)
    ctx.write_jsonl("04_학습전처리/prepared_candidates_NOT_TRAIN_READY.jsonl", prepared)
    newpapers = read_csv(paths[6])
    raw_inputs_unchanged = all(file_sha256(p) == sha for p, sha in before.items())
    if not raw_inputs_unchanged:
        raise QualityError("후속 점검 중 입력 파일이 변경됐습니다.")
    checks = {
        "inputs_unchanged": raw_inputs_unchanged,
        "all_training_candidates_have_one_split_membership": len(split) == len(rows)
        and sorted(r["source_row"] for r in split) == list(range(1, len(rows) + 1)),
        "original_folds_preserved": all(
            rows[r["source_row"] - 1]["fold"] == r["original_fold"] for r in split
        ),
        "no_regulation_ids_assigned": all(not r["assigned_ingredient_id"] for r in cas),
        "invalid_cas_has_no_candidates": all(
            not r["candidate_ingredient_ids"] for r in cas if not r["checksum_valid"]
        ),
        "against_and_direct_papers_disjoint": all(
            not (set(r["against_paper_ids"].split(";")) - {""})
            & (set(r["direct_paper_ids"].split(";")) - {""})
            for r in traces
        ),
        "human_marker_uses_count_not_grade": all(
            r["has_human_study"] == (r["human_paper_count"] > 0) for r in traces
        ),
        "new_papers_not_added_to_grade_counts": not (
            {r["paper_id"] for r in newpapers} & {r["paper_id"] for r in members}
        ),
    }
    checks.update(
        {
            "all_original_candidate_fields_preserved": len(prepared) == len(rows)
            and all(
                {key: item[key] for key in old} == old
                for old, item in zip(rows, prepared, strict=True)
            ),
            "no_prepared_candidate_training_ready": all(
                not item["followup_preprocessing"]["training_ready"] for item in prepared
            ),
        }
    )
    if not all(checks.values()):
        raise QualityError("후속 산출물 정합성 검사 실패")
    summary = {
        "version": "non-fastmoss-followup-v1",
        "created_at_utc": datetime.now(UTC).isoformat(),
        "rule_file": "data/pipelines/preprocessing/13_paper_effects.py",
        "rule_sha256": policy["sha256"],
        "grade_trace": grade_counts,
        "regulation_cas": cas_counts,
        "training_overlap": train_counts,
        "training_preparation": preparation_counts,
        "checks": checks,
        "machine_checks_passed": True,
        "content_review_complete": False,
        "fastmoss_processed": False,
        "database_loaded": False,
        "api_changed": False,
    }
    ctx.write_json("followup_summary.json", summary)
    ctx.write_csv(
        "input_fingerprints.csv", [{"path": str(p), "sha256": sha} for p, sha in before.items()]
    )
    ctx.write_json(
        "output_fingerprints.json",
        {
            str(p.relative_to(config.output)): file_sha256(p)
            for p in sorted(config.output.rglob("*"))
            if p.is_file()
        },
    )
    return summary


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="기존 등급 추적·규제 CAS·학습 중복 후속 점검")
    parser.add_argument("--baseline-dir", type=Path, required=True)
    parser.add_argument("--quality-dir", type=Path, required=True)
    parser.add_argument("--output-dir", type=Path, required=True)
    args = parser.parse_args(argv)
    try:
        result = run(args.baseline_dir, args.quality_dir, args.output_dir)
    except (QualityError, OSError, ValueError, KeyError) as error:
        print(f"후속 점검 오류: {error}", file=sys.stderr)
        return 1
    print(json.dumps(result, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
