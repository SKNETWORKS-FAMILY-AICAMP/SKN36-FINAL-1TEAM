import json
from dataclasses import replace

import pytest

from data.pipelines.preprocessing_quality import QualityConfig, QualityError, build, verify
from data.pipelines.preprocessing_quality._io import file_sha256, read_csv, read_jsonl

from .conftest import table


def test_build_and_verify_uses_input_counts_and_preserves_sources(package):
    source = package.baseline / "1_DB표/ingredients.csv"
    before = file_sha256(source)
    summary = build(package)
    assert summary["counts"]["papers"]["combined"] == 3
    assert summary["counts"]["manufacturers"]["public_new_condition_records"] == 1
    assert summary["counts"]["rag"]["document_candidates"] == 1
    assert summary["counts"]["training"]["contract_or_integrity_holds"] == 1
    assert verify(package)["passed"]
    assert file_sha256(source) == before


def test_canonical_name_wins_but_equal_priority_aliases_remain_ambiguous(package):
    build(package)
    rows = read_csv(package.output / "01_성분논문/ingredient_lookup_resolution.csv")
    result = {r["normalized_key"]: r for r in rows}
    assert result["성분가"]["preferred_candidate_ids"] == "I1"
    assert result["공통별칭"]["status"] == "ambiguous_same_priority"
    assert set(result["공통별칭"]["preferred_candidate_ids"].split(";")) == {"I1", "I2"}


def test_opposing_results_are_kept_even_when_not_default_positive_context(package):
    build(package)
    candidates = read_csv(package.output / "02_기존근거/retrieval_context_candidates.csv")
    opposing = read_csv(package.output / "02_기존근거/counter_evidence_review.csv")
    assert {r["evidence_key"] for r in candidates} == {"E1"}
    assert {r["evidence_key"] for r in opposing} == {"E2"}
    assert opposing[0]["must_consider_after_scope_match"] == "True"


def test_unknown_flags_and_regulation_matches_are_not_promoted(package):
    build(package)
    mf = read_csv(package.output / "04_제조사/manufacturers_with_unknown_states.csv")[0]
    assert mf["cgmp"] == "false"
    assert "구분 자료 없음" in mf["cgmp_state"]
    queue = read_csv(package.output / "08_검수대기/regulation_unlinked_triage.csv")
    assert queue[0]["candidate_ingredient_ids"] == "I1"
    assert all(not r["assigned_ingredient_id"] for r in queue)
    limits = read_csv(package.output / "03_규제/numeric_limits_long.csv")
    assert len(limits) == 3
    assert all(r["conditions"] == "invented condition" for r in limits)


def test_table_notes_refs_and_held_papers_are_separated(package):
    build(package)
    blocks = read_jsonl(package.output / "06_문헌정제/clean_blocks.jsonl")
    chunks = read_jsonl(package.output / "06_문헌정제/chunk_preview_NOT_PRODUCTION.jsonl")
    assert any("scope footnote" in b["text"] for b in blocks if b["block_type"] == "table")
    assert any(b["block_type"] == "table_note" for b in blocks)
    assert all("References must not" not in b["text"] for b in blocks)
    assert all(c["paper_id"] == "NEW1" and len(c["text"]) <= 80 for c in chunks)
    assert all(not c["production_ready"] for c in chunks)


def test_market_versions_do_not_mix_scopes_or_forecast_with_observations(package):
    build(package)
    rows = read_csv(package.output / "05_시장통계/market_size_all_versions.csv")
    preferred = read_csv(package.output / "05_시장통계/market_size_verified_preferred_view.csv")
    assert len(rows) == 4
    assert len(preferred) == 2
    assert {r["dimension"] for r in preferred} == {"화장품 전체"}
    assert (
        next(r for r in preferred if r["country_code"] == "KOR")["is_publisher_forecast"] == "true"
    )
    for file in ["non_fastmoss_indicators.csv", "export_observations.csv"]:
        assert all(r["source_id"] != "2" for r in read_csv(package.output / "05_시장통계" / file))


def test_empty_subsets_keep_csv_headers(package):
    path = package.baseline / "2_Neo4j용/evidence_neo4j.csv"
    rows = read_csv(path)
    table(path, list(rows[0]), [rows[-1]])
    build(package)
    assert read_csv(package.output / "02_기존근거/retrieval_context_candidates.csv") == []
    assert (
        "evidence_key"
        in (package.output / "02_기존근거/counter_evidence_review.csv")
        .read_text(encoding="utf-8-sig")
        .splitlines()[0]
    )
    assert verify(package)["passed"]


def test_existing_output_and_input_overlap_rejected_without_overwrite(package):
    build(package)
    fingerprint = file_sha256(package.output / "processing_summary.json")
    with pytest.raises(QualityError, match="덮어쓰지"):
        build(package)
    assert file_sha256(package.output / "processing_summary.json") == fingerprint
    with pytest.raises(QualityError, match="겹치지"):
        build(replace(package, output=package.baseline / "result"))


def test_repository_output_is_rejected(package, tmp_path):
    repo = tmp_path / "fake-repository"
    repo.mkdir()
    (repo / ".git").write_text("gitdir: outside", encoding="utf8")
    with pytest.raises(QualityError, match="Git 저장소 밖"):
        build(replace(package, output=repo / "generated"))
    assert not (repo / "generated").exists()


def test_missing_column_fails_before_creating_output(package):
    path = package.baseline / "1_DB표/papers.csv"
    rows = read_csv(path)
    columns = [k for k in rows[0] if k != "license"]
    table(path, columns, [{k: v for k, v in r.items() if k != "license"} for r in rows])
    with pytest.raises(QualityError, match="필요한 열"):
        build(package)
    assert not package.output.exists()


def test_source_path_escape_and_digest_mismatch_are_rejected(package, tmp_path):
    outside = tmp_path / "outside.xml"
    outside.write_text("<article />", encoding="utf8")
    manifest = package.manifest_path()
    rows = read_csv(manifest)
    rows[0]["fulltext_file"] = "../outside.xml"
    table(manifest, list(rows[0]), rows)
    with pytest.raises(QualityError, match="입력 폴더 밖"):
        build(package)
    rows[0]["fulltext_file"] = "raw/a.xml"
    table(manifest, list(rows[0]), rows)
    (package.supplement / "raw/a.xml").write_text("<article />", encoding="utf8")
    with pytest.raises(QualityError, match="해시"):
        build(package)
    assert not package.output.exists()


def test_paper_fold_leakage_is_reported_and_verification_fails(package):
    path = package.baseline / "4_sLLM학습후보/evidence_candidates.jsonl"
    rows = read_jsonl(path)
    rows[1]["fold"] = 2
    path.write_text("\n".join(json.dumps(r) for r in rows), encoding="utf8")
    result = build(package)
    assert result["counts"]["training"]["paper_fold_leakage"] == 1
    with pytest.raises(QualityError, match="folds"):
        verify(package)


def test_separate_runs_do_not_share_counts_or_configuration(package):
    first = build(package)
    second_config = replace(package, output=package.output.parent / "second", chunk_chars=200)
    second = build(second_config)
    assert first["counts"]["papers"] == second["counts"]["papers"]
    assert first["counts"]["rag"]["preview_chunks"] > second["counts"]["rag"]["preview_chunks"]


def test_invalid_chunk_configuration_rejected(package):
    with pytest.raises(QualityError, match="겹침"):
        QualityConfig(
            package.baseline, package.supplement, package.output, chunk_chars=15, overlap_chars=15
        )


def test_blank_dois_are_not_treated_as_duplicate_identities(package):
    path = package.manifest_path()
    rows = read_csv(path)
    for row in rows:
        row["doi"] = ""
    table(path, list(rows[0]), rows)
    assert build(package)["counts"]["papers"]["new"] == 2
    assert verify(package)["passed"]


def test_url_form_doi_duplicate_fails_before_output_creation(package):
    path = package.manifest_path()
    rows = read_csv(path)
    rows[0]["doi"] = "https://doi.org/10.1234/BASELINE"
    table(path, list(rows[0]), rows)
    with pytest.raises(QualityError, match="중복"):
        build(package)
    assert not package.output.exists()


def test_manifest_mismatched_paper_identity_is_rejected(package):
    path = package.supplement / "원문출처_manifest.csv"
    rows = read_csv(path)
    rows[0]["paper_id"] = "NEW2"
    table(path, list(rows[0]), rows)
    with pytest.raises(QualityError, match="논문 ID가 다릅니다"):
        build(package)
    assert not package.output.exists()


def test_failed_reverification_invalidates_previous_pass_report(package):
    build(package)
    assert verify(package)["passed"]
    path = package.supplement / "raw/a.xml"
    path.write_bytes(b"<article>changed source</article>")
    with pytest.raises(QualityError, match="해시"):
        verify(package)
    report = json.loads((package.output / "validation_result.json").read_text(encoding="utf8"))
    assert report["passed"] is False
