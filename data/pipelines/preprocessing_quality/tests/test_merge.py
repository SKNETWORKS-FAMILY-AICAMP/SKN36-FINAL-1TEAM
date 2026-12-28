"""Synthetic package integration: identity contracts, holds, portability and tamper rejection."""

import json
import shutil
from argparse import Namespace
from decimal import Decimal

import pytest

from data.pipelines.preprocessing_quality import build, verify
from data.pipelines.preprocessing_quality.followup import run as followup
from data.pipelines.preprocessing_quality.merge import (
    digest,
    identity,
    index_papers,
    jl,
    rd,
    run,
    wt,
)
from data.pipelines.preprocessing_quality.verify_integrated import contract_id
from data.pipelines.preprocessing_quality.verify_integrated import verify as verify_integrated


def seal(root):
    wt(
        root,
        "파일목록_SHA256.csv",
        [
            {"file": p.relative_to(root).as_posix(), "sha256": digest(p)}
            for p in sorted(root.rglob("*"))
            if p.is_file() and p.name != "파일목록_SHA256.csv"
        ],
    )


@pytest.fixture
def merge_inputs(package):
    # The base quality fixture uses short invented IDs; this integration enforces real ID shapes.
    for root in (package.baseline, package.supplement):
        for path in root.rglob("*"):
            if path.is_file() and path.suffix in (".csv", ".jsonl"):
                text = path.read_text(encoding="utf-8-sig")
                for old, new in [("BASE", "PMC9000"), ("NEW1", "PMC9001"), ("NEW2", "PMC9002")]:
                    text = text.replace(old, new)
                path.write_text(text, encoding="utf-8-sig")
    base_tables = package.baseline / "1_DB표"
    wt(
        base_tables,
        "evidence.csv",
        [{"paper_id": "PMC9000", "ingredient_id": "I1", "ingredient_b": ""}],
    )
    wt(
        base_tables,
        "ingredient_co_use.csv",
        [{"ingredient_a": "I1", "ingredient_b": "I2", "source_id": "1"}],
    )
    wt(base_tables, "ingredient_related.csv", [{"ingredient_id": "I1", "related_id": "I2"}])
    wt(
        base_tables,
        "product_type_ingredients.csv",
        [{"ingredient_id": "I1", "product_type": "serum"}],
    )
    wt(base_tables, "market_entry_checks.csv", [{"country_code": "USA", "source_id": "1"}])
    build(package)
    verify(package)
    followup_dir = package.output.parent / "followup"
    followup(package.baseline, package.output, followup_dir)
    collection = package.output.parent / "collection"
    collection.mkdir()
    common = {
        "collection_id": "LIT-SYNTHETIC-A",
        "paper_id": "",
        "pmid": "9003",
        "doi": "10.1234/extra",
        "title": "Invented new bibliography",
        "year": "2030",
        "authors": "Example Author",
        "licence_as_metadata": "",
        "source_url": "https://example.invalid/new",
        "ingredient_id": "I1",
        "disposition": "검토 후보",
        "review_note": "Invented fixture; content review pending.",
        "study_scope": "합성 예시",
        "fulltext_file": "",
        "licence_url": "",
        "test_material": "invented material",
        "participants": "unknown",
        "duration": "unknown",
        "effect_candidates": "보습",
        "screening_source_locator": "invented abstract",
    }
    held = {
        **common,
        "collection_id": "LIT-SYNTHETIC-HOLD",
        "pmid": "",
        "doi": "10.1234/uncertain",
        "title": "Invented uncertain bibliography",
        "disposition": "서지 불일치 보류",
    }
    raw = collection / "raw/new.xml"
    raw.parent.mkdir()
    raw.write_bytes((package.supplement / "raw/a.xml").read_bytes())
    full = {
        **common,
        "collection_id": "LIT-SYNTHETIC-FULL",
        "paper_id": "PMC9004",
        "pmid": "9004",
        "doi": "10.1234/full",
        "title": "Invented new full text",
        "fulltext_file": "raw/new.xml",
        "licence_as_metadata": "cc by",
        "licence_url": "https://creativecommons.org/licenses/by/4.0/",
    }
    wt(collection, "논문_신규수집_검토목록.csv", [common, held, full])
    wt(
        collection,
        "논문_기존중복_제외기록.csv",
        [],
        ["collection_id", "existing_paper_id", "existing_match_basis"],
    )
    wt(collection, "논문_원문출처_manifest.csv", [{"file": "raw/new.xml", "sha256": digest(raw)}])
    wt(
        collection,
        "시장_출처와_검증기록.csv",
        [
            {
                "url": "https://example.invalid/market",
                "report_vintage": "2031",
                "source_sha256": "f" * 64,
                "source_type": "invented_public_summary",
                "source_key": "MKT-SYNTHETIC",
                "source_locator": "invented summary",
            }
        ],
    )
    wt(collection, "논문_검색범위와_응답지문.csv", [], ["query", "sha256"])
    market = {
        "country_code": "USA",
        "metric": "market_size",
        "dimension": "Invented BPC total",
        "period": "2030",
        "original_value": "7.5",
        "original_scale": "1000",
        "currency": "TST",
        "value_local_currency": "7500",
        "value_type": "reported_2030_retail_value",
        "report_vintage": "2031",
        "source_url": "https://example.invalid/market",
        "comparison_group": "invented|TST|2031",
        "reuse_status": "unverified",
        "source_type": "invented_public_summary",
        "source_sha256": "f" * 64,
        "source_locator": "invented summary",
        "notes": "Not a real market.",
        "original_provider": "invented",
    }
    wt(
        collection,
        "4개국_시장규모_신규수집.csv",
        [market, {**market, "period": "2031", "value_type": "publisher_forecast_chart_dark_bar"}],
    )
    (collection / "수집검증결과.json").write_text(json.dumps({"passed": True}), encoding="utf8")
    seal(collection)
    return Namespace(
        baseline=package.baseline,
        quality=package.output,
        supplement=package.supplement,
        followup=followup_dir,
        collection=collection,
        output=package.output.parent / "merged",
    )


def test_merge_preserves_base_ids_and_quarantines_missing_identifiers(merge_inputs):
    args = merge_inputs
    summary = run(args)
    assert summary["papers"]["total"] == 6
    assert summary["papers"]["contract_compatible_master"] == 5
    assert summary["papers"]["explicit_holds"] == 2
    assert {r["paper_id"] for r in rd(args.output / "01_성분논문/papers.csv")} == {
        "PMC9000",
        "PMC9001",
        "PMC9002",
        "PMID9003",
        "PMC9004",
    }
    unresolved = rd(args.output / "10_보류자료/paper_identifiers_unresolved.csv")
    assert unresolved[0]["paper_id"] == "" and unresolved[0]["record_id"] == "LIT-SYNTHETIC-HOLD"
    assert all(
        not d["production_ready"]
        for d in jl(args.output / "06_문헌정제/rag_document_candidates.jsonl")
    )


@pytest.mark.parametrize(
    ("value", "ok"),
    [
        ("PMC9000", True),
        ("PMID9003", True),
        ("DOI0123456789ab", True),
        ("DOI0123456789", False),  # 12자리가 아님
        ("DOI0123456789AB", False),  # 소문자 16진수만
        ("LIT-SYNTHETIC-HOLD", False),
        ("PMC" + "1" * 18, False),  # 20자를 넘음
        ("", False),
    ],
)
def test_paper_id_contract_is_the_preprocessing_one(value, ok):
    assert contract_id(value) is ok


def test_doi_paper_id_is_kept_in_the_master(merge_inputs):
    """PMC·PubMed에 없어 DOI 번호를 받은 논문을 식별자 보류로 보내지 않는다"""
    args, pid = merge_inputs, "DOI0123456789ab"
    rows = rd(args.collection / "논문_신규수집_검토목록.csv")
    rows[0].update(paper_id=pid, pmid="")
    wt(args.collection, "논문_신규수집_검토목록.csv", rows)
    seal(args.collection)
    run(args)
    assert pid in {r["paper_id"] for r in rd(args.output / "01_성분논문/papers.csv")}
    crosswalk = rd(args.output / "01_성분논문/paper_identifier_crosswalk.csv")
    assert {r["paper_id"]: r["id_namespace"] for r in crosswalk}[pid] == "DOI"
    unresolved = rd(args.output / "10_보류자료/paper_identifiers_unresolved.csv")
    assert pid not in {r["record_id"] for r in unresolved}
    assert verify_integrated(args.output)


def test_holds_and_sources_are_separated_without_losing_original_text(merge_inputs):
    args = merge_inputs
    run(args)
    active = jl(args.output / "06_문헌정제/clean_blocks.jsonl")
    held = jl(args.output / "10_보류자료/held_clean_blocks.jsonl")
    assert {r["paper_id"] for r in active} == {"PMC9001", "PMC9004"}
    assert {r["paper_id"] for r in held} == {"PMC9002"}
    manifest = rd(args.output / "07_출처검증/retained_fulltext_manifest.csv")
    assert next(r for r in manifest if r["paper_id"] == "PMC9002")["file"].startswith(
        "10_보류자료/"
    )
    assert all(digest(args.output / r["file"]) == r["sha256"] for r in manifest)
    assert verify_integrated(args.output, check_manifest=False)


def test_market_currency_scale_is_exact_and_forecast_not_actual(merge_inputs):
    args = merge_inputs
    run(args)
    new = [
        r
        for r in rd(args.output / "05_시장통계/market_size_all_versions.csv")
        if r["origin"] == "latest_collection"
    ]
    assert all(Decimal(r["value_in_base_currency"]) == Decimal("7500") for r in new)
    assert all(r["currency"] == "TST" and r["cross_country_usd_comparable"] == "False" for r in new)
    assert next(r for r in new if r["period"] == "2031")["is_publisher_forecast"] == "true"
    assert next(r for r in new if r["period"] == "2030")["is_publisher_forecast"] != "true"


def test_training_facts_folds_and_followup_holds_remain_intact(merge_inputs):
    args = merge_inputs
    run(args)
    before = jl(args.quality / "09_학습검수/existing_candidates_checked_NOT_TRAIN_READY.jsonl")
    after = jl(args.output / "09_학습검수/existing_candidates_checked_NOT_TRAIN_READY.jsonl")
    assert all(
        all(row[k] == v for k, v in old.items()) for old, row in zip(before, after, strict=True)
    )
    assert (
        len(jl(args.output / "10_보류자료/training_usage_held_candidates_NOT_TRAIN_READY.jsonl"))
        == 1
    )
    assert all(not r["followup_preprocessing"]["training_ready"] for r in after)


def test_duplicate_incoming_bibliography_is_logged_not_appended(merge_inputs):
    args = merge_inputs
    path = args.collection / "논문_신규수집_검토목록.csv"
    rows = rd(path)
    wt(args.collection, path.name, [*rows, {**rows[0], "collection_id": "ANOTHER-RECORD"}])
    seal(args.collection)
    summary = run(args)
    assert summary["papers"]["total"] == 6
    assert summary["papers"]["duplicate_exclusions_recorded"] == 1


def test_identity_conflict_rejected_and_DOI_URL_normalized():
    index = index_papers(
        [
            {"paper_id": "PMC1", "doi": "10.1/a", "title": "First <i>title</i>"},
            {"paper_id": "PMC2", "doi": "10.1/b", "title": "Second title"},
        ]
    )
    row = {
        "paper_id": "",
        "pmid": "",
        "doi": "https://doi.org/10.1/A",
        "title": "First title",
        "collection_id": "S",
    }
    assert identity(row, index) == "PMC1"
    with pytest.raises(ValueError, match="different papers"):
        identity({**row, "paper_id": "PMC2"}, index)


def test_tampered_collection_rejected_before_output(merge_inputs):
    args = merge_inputs
    with (args.collection / "논문_신규수집_검토목록.csv").open("a", encoding="utf8") as stream:
        stream.write("\n")
    with pytest.raises(ValueError, match="Collection file changed"):
        run(args)
    assert not args.output.exists()


def test_path_traversal_in_manifest_rejected_before_output(merge_inputs):
    args = merge_inputs
    wt(args.collection, "파일목록_SHA256.csv", [{"file": "../outside.csv", "sha256": "0" * 64}])
    with pytest.raises(ValueError, match="Invalid source path"):
        run(args)
    assert not args.output.exists()


def test_existing_output_and_input_overlap_rejected(merge_inputs):
    args = merge_inputs
    args.output.mkdir()
    keep = args.output / "keep.txt"
    keep.write_text("keep", encoding="utf8")
    with pytest.raises(ValueError, match="new empty"):
        run(args)
    assert keep.read_text(encoding="utf8") == "keep"
    args.output = args.collection / "nested"
    with pytest.raises(ValueError, match="overlaps"):
        run(args)


def test_portable_manifest_detects_mutation_and_extra_files(merge_inputs):
    args = merge_inputs
    run(args)
    seal(args.output)
    assert verify_integrated(args.output)
    extra = args.output / "unexpected.txt"
    extra.write_text("extra", encoding="utf8")
    with pytest.raises(ValueError, match="manifest_complete"):
        verify_integrated(args.output)
    extra.unlink()
    file = args.output / "01_성분논문/papers.csv"
    file.write_bytes(file.read_bytes() + b"\n")
    with pytest.raises(ValueError, match="manifest mismatch"):
        verify_integrated(args.output)


def test_input_packages_can_be_relocated_without_reading_original_paths(merge_inputs):
    args = merge_inputs
    relocated = args.output.parent / "relocated"
    values = {}
    for name in ["baseline", "quality", "supplement", "followup", "collection"]:
        values[name] = relocated / name
        shutil.copytree(getattr(args, name), values[name])
    original = args.baseline / "1_DB표/papers.csv"
    original.write_bytes(original.read_bytes() + b"\n")
    summary = run(Namespace(**values, output=relocated / "result"))
    assert summary["papers"]["total"] == 6


def test_source_table_footnote_loss_is_detected_even_without_file_manifest(merge_inputs):
    args = merge_inputs
    run(args)
    path = args.output / "06_문헌정제/clean_blocks.jsonl"
    rows = jl(path)
    target = next(r for r in rows if r["block_type"] == "table")
    target["text"] = target["text"].replace("Keep this invented scope footnote.", "REMOVED")
    path.write_text("\n".join(json.dumps(r) for r in rows), encoding="utf8")
    with pytest.raises(ValueError, match="footnote lost"):
        verify_integrated(args.output, check_manifest=False)
