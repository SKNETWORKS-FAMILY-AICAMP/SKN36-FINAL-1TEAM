"""Source-based invariants for generated review artifacts; no fixed snapshot counts."""

from __future__ import annotations

import json
import re
import xml.etree.ElementTree as ET
from collections import Counter, defaultdict
from pathlib import Path

from ._io import (
    BuildContext,
    QualityConfig,
    QualityError,
    contained_file,
    file_sha256,
    normalize_doi,
    normalize_text,
    read_csv,
    read_jsonl,
)
from .pipeline import load_inputs


def verify(config: QualityConfig) -> dict:
    config.validate_output(building=False)
    if not (config.output / "processing_summary.json").is_file():
        raise QualityError("완료된 전처리 결과의 processing_summary.json이 없습니다.")
    ctx = BuildContext(config)
    ctx.write_json(
        "validation_result.json",
        {"passed": False, "stage": "verification_not_completed", "checks": 0, "results": []},
    )
    load_inputs(ctx)
    checks = []

    def check(name: str, condition: bool, details: str = "") -> None:
        checks.append({"check": name, "passed": bool(condition), "details": details})
        if not condition:
            ctx.write_json(
                "validation_result.json",
                {"passed": False, "checks": len(checks), "results": checks},
            )
            raise QualityError(name + ": " + str(details))

    papers = read_csv(config.output / "01_성분논문/papers.csv")
    old = read_csv(config.baseline / "1_DB표/papers.csv")
    new = read_csv(config.manifest_path())
    check("original bibliography rows preserved exactly", papers[: len(old)] == old)
    check(
        "new bibliography identities; total equals input sum",
        len(papers) == len(old) + len(new) and len({r["paper_id"] for r in papers}) == len(papers),
    )
    check(
        "new paper DOI disjoint from baseline",
        not {normalize_doi(r["doi"]) for r in new if r["doi"]}
        & {normalize_doi(r["doi"]) for r in old if r["doi"]},
    )
    check(
        "paper text availability matches actual supplied source files",
        sum(
            r["raw_fulltext_in_this_package"] == "True"
            for r in read_csv(config.output / "01_성분논문/paper_text_availability.csv")
        )
        == len(new),
    )
    iids = {r["ingredient_id"] for r in read_csv(config.baseline / "1_DB표/ingredients.csv")}
    for name in [
        "ingredient_lookup_entries.csv",
        "effect_evidence_status.csv",
        "ingredient_group_memberships.csv",
    ]:
        rows = read_csv(config.output / "01_성분논문" / name)
        check(name + " ingredient FK", all(r["ingredient_id"] in iids for r in rows))
    entries = read_csv(config.output / "01_성분논문/ingredient_lookup_entries.csv")
    bykey = defaultdict(list)
    for e in entries:
        bykey[e["normalized_key"]].append(e)
    res = read_csv(config.output / "01_성분논문/ingredient_lookup_resolution.csv")
    check(
        "lookup preferred candidates all tied best-priority rows",
        all(
            set(r["preferred_candidate_ids"].split(";"))
            == {
                e["ingredient_id"]
                for e in bykey[r["normalized_key"]]
                if int(e["priority"]) == min(int(x["priority"]) for x in bykey[r["normalized_key"]])
            }
            for r in res
        ),
    )
    check(
        "same-priority ambiguity not collapsed",
        all(
            r["status"] == "ambiguous_same_priority"
            for r in res
            if len(r["preferred_candidate_ids"].split(";")) > 1
        ),
    )
    neo = read_csv(config.baseline / "2_Neo4j용/evidence_neo4j.csv")
    gated = read_csv(config.output / "02_기존근거/evidence_with_gates.csv")
    check(
        "all original original evidence rows unaltered",
        len(gated) == len(neo)
        and all(({k: r[k] for k in e} == e for e, r in zip(neo, gated, strict=False))),
    )
    candidates = read_csv(config.output / "02_기존근거/retrieval_context_candidates.csv")
    check(
        "context candidates exclude rank9 and exclude_reason",
        all(
            r["evidence_rank"] in ["1", "2", "3", "4"]
            and (not r["exclude_reason"])
            and (r["evidence_type"] == "efficacy")
            for r in candidates
        ),
    )
    partition = [
        read_csv(config.output / p)
        for p in [
            "02_기존근거/retrieval_context_candidates.csv",
            "02_기존근거/reference_values_context_required.csv",
            "08_검수대기/evidence_default_exclusions.csv",
        ]
    ]
    check(
        "evidence partition no loss no overlap",
        Counter(r["evidence_key"] for rs in partition for r in rs)
        == Counter(r["evidence_key"] for r in neo),
    )
    check(
        "no automated human-review pass or grade update",
        all(
            r["human_review_complete"] == "False" and r["automatic_grade_update"] == "False"
            for r in gated
        ),
    )
    counter = read_csv(config.output / "02_기존근거/counter_evidence_review.csv")
    check(
        "opposing results retained for scope-aware review",
        Counter(r["evidence_key"] for r in counter)
        == Counter(r["evidence_key"] for r in neo if r["exclude_reason"] == "효과 없음·나빠짐")
        and all(r["must_consider_after_scope_match"] == "True" for r in counter),
    )
    regs = read_csv(config.baseline / "1_DB표/regulations.csv")
    queue = read_csv(config.output / "08_검수대기/regulation_unlinked_triage.csv")
    check(
        "unlinked queue matches baseline",
        set(r["reg_id"] for r in queue) == {r["reg_id"] for r in regs if not r["ingredient_id"]}
        and len(queue) == sum(not r["ingredient_id"] for r in regs),
    )
    check(
        "no new regulation identity assigned", all(not r["assigned_ingredient_id"] for r in queue)
    )
    check(
        "all regulation proposed candidates exist",
        all(
            not r["candidate_ingredient_ids"]
            or set(r["candidate_ingredient_ids"].split(";")) <= iids
            for r in queue
        ),
    )
    limits = read_csv(config.output / "03_규제/numeric_limits_long.csv")
    expected = Counter(
        (r["reg_id"], c, r[c])
        for r in regs
        for c in ["max_conc_pct", "leave_on_max_pct", "rinse_off_max_pct"]
        if r[c]
    )
    check(
        "every original numeric limit retained exactly once",
        Counter((r["reg_id"], r["limit_field"], r["value_pct"]) for r in limits) == expected,
    )
    originals = {r["reg_id"]: r for r in regs}
    check(
        "regulatory conditions and conversion basis retained",
        all(
            all(
                r[c] == originals[r["reg_id"]][c]
                for c in [
                    "product_scope",
                    "conditions",
                    "basis_factor",
                    "conc_basis",
                    "limit_scope",
                    "limit_note",
                    "source_id",
                ]
            )
            for r in limits
        ),
    )
    oldmf = read_csv(config.baseline / "1_DB표/manufacturers.csv")
    newmf = read_csv(config.output / "04_제조사/manufacturers_with_unknown_states.csv")
    check(
        "manufacturer raw flags and fields retained",
        all(({k: r[k] for k in o} == o for o, r in zip(oldmf, newmf, strict=False)))
        and len(oldmf) == len(newmf),
    )
    check(
        "manufacturer false not inferred as confirmed absence",
        all("구분 자료 없음" in r["cgmp_state"] for r in newmf if r["cgmp"] == "false"),
    )
    registry = read_csv(config.output / "04_제조사/cgmp_registry_normalized.csv")
    raw_registry = read_csv(config.supplement / "제조사_CGMP_공식대조자료.csv")
    status_map = {"폐업": "closed", "취소": "cancelled", "자진취하": "withdrawn"}
    check(
        "CGMP source sequence and status retained",
        len(registry) == len(raw_registry)
        and {r["registry_number"] for r in registry}
        == {r["registry_number"] for r in raw_registry},
    )
    check(
        "CGMP snapshot date not claimed as current",
        all(
            r["as_of_date"]
            == next(
                o["as_of"] for o in raw_registry if o["registry_number"] == r["registry_number"]
            )
            and r["is_current_today_verified"] == "False"
            and not r["existing_anonymous_vendor_id"]
            for r in registry
        ),
    )
    check(
        "closed/cancelled/withdrawn segregated",
        Counter(r["status_code"] for r in registry)
        == Counter(
            status_map.get(r["registry_status"], "no_cancellation_flag_in_this_snapshot")
            for r in raw_registry
        ),
    )
    versioned = read_csv(config.output / "05_시장통계/market_size_all_versions.csv")
    preferred = read_csv(config.output / "05_시장통계/market_size_verified_preferred_view.csv")
    supmarket = read_csv(config.supplement / "시장규모_공식보고서_확인값.csv")
    old_market_count = sum(
        r["metric"] == "market_size" and r["source_id"] != "2"
        for r in read_csv(config.baseline / "1_DB표/market_indicators.csv")
    )
    expected_verified = {
        (r["country_code"], r["dimension"], r["period"]): r
        for r in sorted(supmarket, key=lambda r: int(r["report_vintage"]))
    }
    check(
        "market all versions and verified view",
        len(versioned) == old_market_count + len(supmarket)
        and len(preferred) == len(expected_verified)
        and all(r["unit_verification"] == "verified_in_report_table" for r in preferred),
    )
    check(
        "verified values exactly equal supplied transcription",
        Counter(
            (r["country_code"], r["period"], r["report_vintage"], float(r["value"]))
            for r in preferred
        )
        == Counter(
            (r["country_code"], r["period"], r["report_vintage"], float(r["value"]))
            for r in expected_verified.values()
        ),
    )
    check(
        "market preferred grain unique",
        len({(r["country_code"], r["dimension"], r["period"]) for r in preferred})
        == len(preferred),
    )
    check(
        "forecast years correctly labelled by report vintage",
        all(
            (r["is_publisher_forecast"] == "true")
            == (int(r["period"]) >= (2025 if r["report_vintage"] == "2026" else 2024))
            for r in preferred
        ),
    )
    check(
        "country comparison groups separate vintage scope period and forecast",
        all(
            r["report_vintage"] in r["comparison_group"]
            and r["period"] in r["comparison_group"]
            and (r["dimension"] in r["comparison_group"])
            for r in preferred
        ),
    )
    for file in [
        "non_fastmoss_indicators.csv",
        "export_observations.csv",
        "cleanser_export_observations.csv",
    ]:
        check(
            file + " excludes FastMoss source2",
            all(r["source_id"] != "2" for r in read_csv(config.output / "05_시장통계" / file)),
        )
    check(
        "existing time-series observations not changed",
        read_csv(config.output / "05_시장통계/non_fastmoss_indicators.csv")
        == [
            r
            for r in read_csv(config.baseline / "1_DB표/market_indicators.csv")
            if r["source_id"] != "2" and r["metric"] != "market_size"
        ],
    )
    blocks = read_jsonl(config.output / "06_문헌정제/clean_blocks.jsonl")
    bmap = {b["block_id"]: b for b in blocks}
    docs = read_jsonl(config.output / "06_문헌정제/rag_document_candidates.jsonl")
    chunks = read_jsonl(config.output / "06_문헌정제/chunk_preview_NOT_PRODUCTION.jsonl")
    settings = json.loads((config.output / "preview_settings.json").read_text(encoding="utf8"))
    check("clean block IDs unique", len(blocks) == len(bmap))
    held = {r["paper_id"] for r in new if r["disposition"] == "보류"}
    check(
        "candidate documents exclude held papers",
        {r["paper_id"] for r in docs}
        == {r["paper_id"] for r in new if r["disposition"] == "검토 후보"}
        and not {r["paper_id"] for r in docs} & held,
    )
    check(
        "preview chunks exclude held papers and tables",
        all(
            c["paper_id"] not in held and bmap[c["block_id"]]["block_type"] == "paragraph"
            for c in chunks
        ),
    )
    check(
        "all chunk text exact source-block slice withconfigured char cap",
        all(
            c["text"] == bmap[c["block_id"]]["text"][c["char_start"] : c["char_end"]]
            and 0 < c["char_end"] - c["char_start"] <= settings["chunk_chars"]
            for c in chunks
        ),
    )
    check(
        "all chunks preserve usage limits and licensing",
        all(
            c["use_limit"]
            and c["source_locator"]
            and c["source_sha256"]
            and c["license_url"]
            and c["authors"]
            and (not c["production_ready"])
            and (not c["retrieval_evaluated"])
            for c in chunks
        ),
    )
    byblock = defaultdict(list)
    for c in chunks:
        byblock[c["block_id"]].append((c["char_start"], c["char_end"]))
    for blockid, ranges in byblock.items():
        ranges.sort()
        covered = 0
        for start, end in ranges:
            if start > covered:
                raise QualityError("chunk gap " + blockid)
            covered = max(covered, end)
        if covered != len(bmap[blockid]["text"]):
            raise QualityError("chunk missing tail " + blockid)
    check(
        "preview covers candidate document paragraph blocks without gaps",
        set(byblock) == {i for d in docs for i in d["block_ids"]},
    )
    trees = {
        r["paper_id"]: ET.parse(contained_file(config.supplement, r["fulltext_file"])).getroot()
        for r in new
    }
    for b in blocks:
        if b["block_type"] not in ("paragraph", "table_note"):
            continue
        tree = trees[b["paper_id"]]
        loc = b["source_locator"]
        if loc.startswith("BioC/"):
            i = int(re.search("passage\\[(\\d+)\\]", loc).group(1)) - 1
            p = tree.findall(".//passage")[i]
            checktext = normalize_text(p.findtext("text", ""))
            inf = {e.get("key"): e.text or "" for e in p.findall("infon")}
            if b["block_type"] == "paragraph" and (
                inf.get("section_type") == "REF" or inf.get("type") in ["front", "ref"]
            ):
                raise QualityError("metadata leaked")
        else:
            i = int(re.search("p\\[(\\d+)\\]", loc).group(1)) - 1
            ps = (
                tree.findall(".//front/article-meta/abstract//p")
                if "/front/" in loc
                else tree.findall(".//body//p")
            )
            checktext = normalize_text(" ".join(ps[i].itertext()))
        if b["text"] != checktext:
            raise QualityError("source locator/text mismatch " + b["block_id"])
    check("all paragraph/table-note text matches original XML locator", True)
    check(
        "references/front metadata not present as retrieval paragraphs",
        all(b["section"] not in ["REF", "TITLE"] for b in blocks if b["block_type"] == "paragraph"),
    )
    train = read_jsonl(
        config.output / "09_학습검수/existing_candidates_checked_NOT_TRAIN_READY.jsonl"
    )
    oldtrain = read_jsonl(config.baseline / "4_sLLM학습후보/evidence_candidates.jsonl")
    check(
        "all original training candidate input facts preserved",
        len(train) == len(oldtrain)
        and all(
            (
                {k: r[k] for k in oldrow} == oldrow
                for oldrow, r in zip(oldtrain, train, strict=False)
            )
        ),
    )
    check(
        "no generated answers or unreviewed training-ready flags",
        all(
            not r["preprocessing_checks"]["training_ready"]
            and (not r["preprocessing_checks"]["automatic_answer_generated"])
            and (not r["preprocessing_checks"]["human_review_complete"])
            for r in train
        ),
    )
    trainfolds = defaultdict(set)
    for r in train:
        for pid in r["fact"]["source_ids"]:
            trainfolds[pid].add(r["fold"])
    check("paper-level folds remain isolated", all(len(v) == 1 for v in trainfolds.values()))
    holds = read_csv(config.output / "08_검수대기/training_contract_or_integrity_holds.csv")
    check(
        "all service-deferred facts appear in training hold queue",
        {r["fact"]["fact_id"] for r in train if r["service_deferred"]}
        <= {r["fact_id"] for r in holds},
    )
    for row in read_csv(config.output / "07_출처검증/input_fingerprints.csv"):
        if Path(row["path"]).resolve() not in set(ctx.input_paths):
            raise QualityError("검증 입력 manifest가 설정한 입력 범위를 벗어납니다.")
        if file_sha256(row["path"]) != row["sha256"]:
            raise QualityError("input changed")
    check("all input fingerprints unchanged", True)
    result = {
        "passed": True,
        "checks": len(checks),
        "results": checks,
        "note": (
            "기계 정합성 검사. 사람 내용검수·검색성능·법령 최신성·"
            "미공개 제조사 조건 검증은 별도."
        ),
    }
    (config.output / "validation_result.json").write_text(
        json.dumps(result, ensure_ascii=False, indent=2), encoding="utf8"
    )
    return result
