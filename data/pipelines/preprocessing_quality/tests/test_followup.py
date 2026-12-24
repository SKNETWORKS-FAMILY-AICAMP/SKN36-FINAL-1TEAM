"""Meaningful regressions for provenance, ambiguity and split overlap."""

import json
from copy import deepcopy

import pytest

from data.pipelines.preprocessing_quality import QualityError, build, verify
from data.pipelines.preprocessing_quality._io import read_csv
from data.pipelines.preprocessing_quality.followup import (
    cas_review,
    fact_text_key,
    grade_review,
    load_grade_policy,
    prepare_training_candidates,
    run,
    training_overlap,
    valid_cas,
)


def ingredient(iid="I1", cas="64-17-5"):
    return {
        "ingredient_id": iid,
        "name_ko": "합성 예시",
        "inci_name": "INVENTED",
        "cas_no": cas,
        "is_core": "true",
        "effect_basis": "",
    }


def evidence(pid, rank="2", **changes):
    return {
        "ingredient_id": "I1",
        "effect_code": "보습",
        "paper_id": pid,
        "evidence_key": "EV-" + pid,
        "evidence_type": "efficacy",
        "review_status": "자동 추출",
        "evidence_rank": rank,
        "finding_type": "직접 결과",
        "test_route": "바름",
        "test_subject": "세포",
        "exclude_reason": "",
        "result_direction": "좋음",
        **changes,
    }


def fact(fid, pid, fold, text, iid="I1"):
    return {
        "task": "ingredient_consult",
        "name": "합성 예시",
        "effects": ["보습"],
        "service_deferred": False,
        "ingredient_id": iid,
        "fold": fold,
        "fact": {"fact_id": fid, "source_ids": [pid], "value": text},
    }


@pytest.mark.parametrize(
    ("cas", "expected"),
    [
        ("64-17-5", True),
        ("50-00-0", True),
        ("64-17-6", False),
        ("0-00-0", False),
        ("64-17-5 / 50-00-0", False),
    ],
)
def test_cas_checksum(cas, expected):
    assert valid_cas(cas) is expected


def test_cas_mixture_and_invalid_tokens_never_assigned():
    regs = [
        {
            "reg_id": "R1",
            "ingredient_id": "",
            "raw_name": "Invented mixture",
            "jurisdiction_code": "TEST",
            "source_id": "S1",
            "conditions": "원문CAS: 64-17-5 / 64-17-6",
            "limit_note": "",
        }
    ]
    rows, counts = cas_review([ingredient(), ingredient("I2")], regs)
    good, bad = rows
    assert good["candidate_ingredient_ids"] == "I1;I2"
    assert good["candidate_state"] == "multiple_dictionary_ids"
    assert not bad["checksum_valid"] and not bad["candidate_ingredient_ids"]
    assert all(not r["assigned_ingredient_id"] for r in rows)
    assert counts["rows_with_core_candidates"] == 1
    location = json.loads(good["source_locations"])[0]
    assert regs[0][location["field"]][location["start"] :].startswith(good["cas_token"])


def test_grade_b_without_human_and_stored_mismatch_is_visible():
    item = ingredient()
    item["effect_basis"] = json.dumps({"보습": {"등급": "B", "사람 논문 수": 1}})
    rows = [evidence("P1"), evidence("P2")]
    original = deepcopy(rows)
    traces, members, mismatches, counts = grade_review([item], rows, load_grade_policy())
    assert traces[0]["recomputed_grade_for_audit"] == "B"
    assert traces[0]["has_human_study"] is False
    assert mismatches[0]["mismatch_fields"] == "사람 논문 수"
    assert {r["paper_id"] for r in members} == {"P1", "P2"}
    assert counts["grade_updates"] == 0 and rows == original


def test_same_paper_positive_and_opposing_counting_matches_existing_policy():
    rows = [
        evidence("P1", "1"),
        evidence("P1", "9", exclude_reason="효과 없음·나빠짐"),
        evidence("P2", "9", exclude_reason="효과 없음·나빠짐"),
    ]
    traces, members, _, _ = grade_review([ingredient()], rows, load_grade_policy())
    assert traces[0]["human_paper_count"] == 1
    assert traces[0]["against_paper_ids"] == "P2"
    assert next(r for r in members if r["paper_id"] == "P1")["count_roles"] == "all;human;direct"


def test_manual_policy_exclusion_keeps_evidence_pointer():
    policy = load_grade_policy()
    (pid, inci, effect), why = next(iter(policy["READ_OUT"].items()))
    item = ingredient()
    item["inci_name"] = inci
    item["effect_basis"] = json.dumps({effect: {"근거": ["synthetic"]}})
    traces, members, _, _ = grade_review([item], [evidence(pid, "1", effect_code=effect)], policy)
    assert traces[0]["human_paper_count"] == 0
    assert members[0]["not_counted_reason"] == "policy_READ_OUT"
    assert members[0]["policy_READ_OUT_reason"] == why
    assert members[0]["evidence_keys"] == "EV-" + pid


def test_exact_text_cross_paper_leak_proposes_same_group_without_changing_folds():
    rows = [fact("F1", "P1", 1, "A  10% result."), fact("F2", "P2", 2, "a 10% result.", "I2")]
    exact, _, groups, summary = training_overlap(rows)
    assert exact[0]["cross_fold"] is True
    assert len({r["proposed_split_group"] for r in groups}) == 1
    assert summary["proposed_groups_with_cross_fold"] == 1
    assert [r["original_fold"] for r in groups] == [1, 2]
    assert all(not r["training_ready"] and not r["fold_changed"] for r in groups)


def test_near_duplicate_is_review_candidate_not_automatic_group():
    text = " ".join(f"word{i}" for i in range(100))
    rows = [fact("F1", "P1", 1, text), fact("F2", "P2", 2, text.replace("word50", "NOT"))]
    exact, near, groups, summary = training_overlap(rows)
    assert not exact and len(near) == 1 and near[0]["cross_fold"] is True
    assert len({r["proposed_split_group"] for r in groups}) == 2
    assert summary["near_matches_automatically_grouped"] is False
    assert fact_text_key("10% effective") != fact_text_key("1% not effective")


def test_empty_text_does_not_join_unrelated_papers():
    _, near, groups, summary = training_overlap([fact("F1", "P1", 1, ""), fact("F2", "P2", 2, "")])
    assert not near and len({r["proposed_split_group"] for r in groups}) == 2
    assert summary["exact_text_groups"] == 0


def test_followup_end_to_end_preserves_inputs_and_reports_current_policy(package):
    config = package
    build(config)
    verify(config)
    output = config.output.parent / "followup"
    result = run(config.baseline, config.output, output)
    assert result["machine_checks_passed"] is True
    assert len(result["checks"]) == 10
    assert result["rule_sha256"] == load_grade_policy()["sha256"]
    assert result["content_review_complete"] is False
    assert all(
        r["training_ready"] == "False"
        for r in read_csv(output / "03_학습중복/proposed_split_membership.csv")
    )
    assert (output / "output_fingerprints.json").is_file()
    with pytest.raises(QualityError):
        run(config.baseline, config.output, output)


def test_changed_baseline_rejected_before_output(package):
    config = package
    build(config)
    verify(config)
    path = config.baseline / "1_DB표/ingredients.csv"
    path.write_bytes(path.read_bytes() + b"\n")
    output = config.output.parent / "followup"
    with pytest.raises(QualityError, match="검증 당시"):
        run(config.baseline, config.output, output)
    assert not output.exists()


def test_text_preparation_keeps_original_fact_and_service_contract():
    rows = [
        fact("F1", "P1", 1, "BackgroundMedical result at 0.005–0.015%."),
        fact("F2", "P1", 1, "Medical result at 0.005-0.015%."),
    ]
    rows[0]["service_fact"] = {"fact_id": "SERVICE1", "value": rows[0]["fact"]["value"]}
    original = deepcopy(rows)
    prepared, changes, holds, summary = prepare_training_candidates(rows, [])
    assert len(prepared) == 2 and len(changes) == 1 and not holds
    assert prepared[0]["followup_preprocessing"]["prepared_fact_text"] == rows[1]["fact"]["value"]
    assert prepared[1]["followup_preprocessing"]["duplicate_of_fact_id"] == "F1"
    assert rows == original and prepared[0]["fact"] == original[0]["fact"]
    assert prepared[0]["service_fact"] == original[0]["service_fact"]
    assert summary["duplicate_review_records"] == 1


def test_same_text_different_effects_not_marked_as_duplicate_fact():
    rows = [fact("F1", "P1", 1, "Same paragraph."), fact("F2", "P1", 1, "Same paragraph.")]
    rows[1]["effects"] = ["주름"]
    prepared, _, _, summary = prepare_training_candidates(rows, [])
    assert summary["duplicate_review_records"] == 0
    assert all(not r["followup_preprocessing"]["duplicate_of_fact_id"] for r in prepared)


def test_kr_snapshot_hold_is_scoped_and_existing_flag_remains_unchanged():
    rows = [fact("F1", "P1", 1, "Invented fact."), fact("F2", "P2", 2, "Other.", "I2")]
    regs = [
        {
            "ingredient_id": "I1",
            "jurisdiction_code": "KR",
            "status": "prohibited",
            "reg_id": "R1",
            "source_id": "S1",
        },
        {
            "ingredient_id": "I2",
            "jurisdiction_code": "OTHER",
            "status": "prohibited",
            "reg_id": "R2",
            "source_id": "S2",
        },
    ]
    prepared, _, holds, summary = prepare_training_candidates(rows, regs)
    assert len(holds) == 1 and holds[0]["scope_jurisdiction"] == "KR"
    assert holds[0]["reg_ids"] == "R1" and holds[0]["source_ids"] == "S1"
    assert summary["KR_snapshot_scope_review_records"] == 1
    assert prepared[0]["service_deferred"] is False
    assert prepared[1]["followup_preprocessing"]["scope_jurisdiction"] == ""


def test_normal_prose_minus_sign_and_existing_contract_hold_preserved():
    rows = [fact("F1", "P1", 1, "Background research at 3−2 units.")]
    rows[0]["service_deferred"] = True
    prepared, changes, holds, summary = prepare_training_candidates(rows, [])
    assert not changes
    assert prepared[0]["followup_preprocessing"]["prepared_fact_text"] == rows[0]["fact"]["value"]
    assert holds[0]["flags"] == "existing_service_contract_deferred"
    assert summary["training_ready_records"] == 0
