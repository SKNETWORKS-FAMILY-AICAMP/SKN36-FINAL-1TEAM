"""Invented records cover access failures, identity holds and numeric reference semantics."""

import json

import pytest

from data.pipelines.preprocessing_quality._io import QualityError, file_sha256
from data.pipelines.preprocessing_quality.public_papers import prepare
from data.pipelines.preprocessing_quality.public_sources import discovery_url, download, public_url
from data.pipelines.preprocessing_quality.review_views import (
    alias_views,
    cas_views,
    fx_reference,
    new_output,
    ph_roles,
)


def ph(kind, message, low="", high=""):
    return {"kind": kind, "message": message, "ph_min": low, "ph_max": high}


def test_blank_ph_is_not_automatically_a_missing_limit():
    rows = [
        ph("문헌 참고", "링크만"),
        ph("미확인", "그룹 범위 미확인"),
        ph("참고 전용(다른 물질)", "다른 유도체"),
        ph("원료사 공개 TDS 권장(참고)", "원료 용액 pH; 제형 권장값 아님"),
    ]
    result = ph_roles(rows)
    assert [r["blank_reason"] for r in result] == [
        "reference_not_numeric_rule",
        "reference_gap",
        "intentional_scope_exclusion",
        "intentional_scope_exclusion",
    ]
    assert all(not r["automatically_fill_ph"] for r in result)
    assert [(r["ph_min"], r["ph_max"]) for r in result] == [("", "")] * 4


def test_supplier_target_strict_and_approximate_values_are_not_hard_ranges():
    rows = [
        ph("원료사 참고", "권장 목표", "6", "6"),
        ph("원료사 참고", "5.5 초과", "5.5"),
        ph("원료사 참고", "3.5 전후", "", "3.5"),
    ]
    result = ph_roles(rows)
    assert [r["numeric_semantics"] for r in result] == [
        "recommended_target_not_exact_constraint",
        "strict_comparison_needs_material_grade_review",
        "approximate_target_needs_source_review",
    ]
    assert all(not r["new_legal_verification"] and not r["generalize_to_group"] for r in result)


def test_alias_candidates_and_cas_stay_unassigned():
    ingredients = [
        {"ingredient_id": f"I{i}", "name_ko": f"예시{i}", "inci_name": f"EXAMPLE {i}", "cas_no": ""}
        for i in (1, 2)
    ]
    resolutions = [
        {
            "status": "ambiguous_same_priority",
            "normalized_key": key,
            "preferred_candidate_ids": "I2;I1",
        }
        for key in ("shared", "same")
    ]
    details, groups = alias_views(ingredients, resolutions)
    assert len(details) == 4 and len(groups) == 1 and groups[0]["alias_count"] == 2
    assert all(not r["assigned_ingredient_id"] for r in details)
    result = cas_views(ingredients, [{"candidate_ingredient_ids": "I1;I2", "reg_id": "R"}])
    assert len(result) == 2 and all(not r["automatic_assignment"] for r in result)
    with pytest.raises(QualityError):
        cas_views(ingredients, [{"candidate_ingredient_ids": "MISSING"}])


def response(value, year="2025", indicator="PA.NUS.FCRF"):
    return {
        "sha256": "example",
        "data": [
            {},
            [
                {
                    "countryiso3code": "ZZZ",
                    "date": year,
                    "value": value,
                    "indicator": {"id": indicator},
                }
            ],
        ],
    }


def market(year="2025", forecast="false"):
    return {
        "country_code": "ZZZ",
        "period": year,
        "currency": "ZZD",
        "value_in_base_currency": "10",
        "is_publisher_forecast": forecast,
        "value_type": "estimate_unspecified",
    }


def test_fx_exact_year_null_and_forecast_are_separate():
    rows = [market(), market("2026", "true"), market("2024")]
    result = fx_reference(rows, [response(4), response(None, "2024"), response(5, "2026")])
    assert [r["usd_reference_derived"] for r in result] == ["2.50", "", ""]
    assert result[1]["fx_conversion_state"] == "forecast_no_future_realized_fx"
    assert all(not r["cross_country_usd_comparable"] for r in result)
    assert all(r["value_type"] == "estimate_unspecified" for r in result)


@pytest.mark.parametrize("rate", [0, -1, "NaN", "Infinity"])
def test_invalid_fx_rejected(rate):
    with pytest.raises(QualityError):
        fx_reference([market()], [response(rate)])


def test_conflicting_fx_and_wrong_indicator_rejected():
    with pytest.raises(QualityError):
        fx_reference([market()], [response(3), response(4)])
    with pytest.raises(QualityError):
        fx_reference([market()], [response(3, indicator="OTHER")])


@pytest.mark.parametrize("url", ["http://example.org", "https://u:p@example.org", "file:///tmp/x"])
def test_download_rejects_nonpublic_transport(url):
    with pytest.raises(QualityError):
        public_url(url)


def test_discovery_only_requests_metadata():
    url = discovery_url({"doi": "10.example/a"})
    assert "abstract" not in url and "locations" in url
    assert "pmid:123" in discovery_url({"pmid": "123"})


def test_html_response_is_not_counted_as_pdf(tmp_path, monkeypatch):
    class Response:
        url = "https://example.org/file"

        def __enter__(self):
            return self

        def __exit__(self, *_):
            return None

        def read(self, _):
            return b"<html>access page</html>"

    monkeypatch.setattr("urllib.request.urlopen", lambda *a, **k: Response())
    result = download("https://example.org/file", tmp_path, "pdf")
    assert result["status"] == "not_pdf_or_access_page" and not result["production_ready"]


def setup_paper(tmp_path):
    pytest.importorskip("bs4")
    source = tmp_path / "input"
    source.mkdir()
    path = source / "paper.html"
    path.write_text(
        """<article><h1>Invented paper</h1><span>10.example/paper</span>
      <section class="main-article-body"><section id="methods"><h2>Methods</h2>
      <p>Value 10<sup>2</sup> with control.</p></section>
      <section id="refs"><h2>References</h2><p>Excluded reference.</p></section>
      <table class="disp-formula"><tr><td><img src="a.gif"/></td></tr></table>
      <table class="disp-formula"><tr><td><img src="b.gif"/></td></tr></table>
      </section></article>""",
        encoding="utf8",
    )
    row = {
        "record_id": "R1",
        "paper_id": "TEST1",
        "title": "Invented paper",
        "doi": "10.example/paper",
        "file": path.name,
        "sha256": file_sha256(path),
        "license_url": "https://creativecommons.org/licenses/by/2.0/",
        "license_evidence_url": "https://example.org/paper",
        "license_evidence_section": "Rights",
        "source_url": "https://example.org/paper",
        "explicit_hold": False,
    }
    return source, row


def manifest(tmp_path, rows):
    path = tmp_path / "manifest.json"
    path.write_text(json.dumps(rows), encoding="utf8")
    return path


def test_prepare_retains_superscript_and_distinct_image_equations(tmp_path):
    source, row = setup_paper(tmp_path)
    output = tmp_path / "out"
    summary = prepare(manifest(tmp_path, [row]), source, [], output)
    assert summary["active_blocks"] == 3
    blocks = [
        json.loads(s) for s in (output / "clean_blocks_REVIEW_ONLY.jsonl").read_text().splitlines()
    ]
    assert "<sup>" in blocks[0]["scientific_inline_markup"]
    assert [r["image_references"][0]["src"] for r in blocks[1:]] == ["a.gif", "b.gif"]
    assert not any(r["training_ready"] for r in blocks)


def test_permission_hold_has_no_body_copy(tmp_path):
    source, row = setup_paper(tmp_path)
    row["license_url"] = "https://creativecommons.org/licenses/by-nc-nd/4.0/"
    output = tmp_path / "out"
    result = prepare(manifest(tmp_path, [row]), source, [], output)
    assert result["raw_copies_added"] == 0 and not (output / "raw").exists()


def test_identity_mismatch_and_path_escape_fail_before_output(tmp_path):
    source, row = setup_paper(tmp_path)
    row["title"] = "Other article"
    output = tmp_path / "out"
    with pytest.raises(QualityError):
        prepare(manifest(tmp_path, [row]), source, [], output)
    assert not output.exists()
    row["file"] = "../outside.html"
    with pytest.raises(QualityError):
        prepare(manifest(tmp_path, [row]), source, [], output)


def test_duplicate_and_explicit_hold_stay_separate(tmp_path):
    source, row = setup_paper(tmp_path)
    row.update(explicit_hold=True, paper_id="", hold_reason="Identifier discrepancy")
    output = tmp_path / "held"
    result = prepare(manifest(tmp_path, [row]), source, [], output)
    assert result["active_blocks"] == 0 and result["held_blocks"] == 3
    existing = tmp_path / "existing.csv"
    existing.write_text("paper_id,sha256\nR1," + row["sha256"] + "\n", encoding="utf8")
    result = prepare(manifest(tmp_path, [row]), source, [existing], tmp_path / "duplicate")
    assert result["raw_copies_added"] == 0


def test_existing_output_and_git_directory_rejected(tmp_path):
    out = tmp_path / "output"
    out.mkdir()
    (out / "keep.txt").write_text("existing")
    with pytest.raises(QualityError):
        new_output(out, [])
    (tmp_path / ".git").mkdir()
    with pytest.raises(QualityError):
        new_output(tmp_path / "new", [])


def test_pdf_repeated_text_keeps_both_page_locations(tmp_path):
    pymupdf = pytest.importorskip("pymupdf")

    source = tmp_path / "input"
    source.mkdir()
    path = source / "paper.pdf"
    with pymupdf.open() as doc:
        for _ in range(2):
            page = doc.new_page()
            page.insert_text((50, 50), "Invented PDF paper 10.example/pdf")
        doc.save(path)
    row = {
        "record_id": "PDF1",
        "paper_id": "TEST-PDF",
        "title": "Invented PDF paper",
        "doi": "10.example/pdf",
        "file": path.name,
        "sha256": file_sha256(path),
        "source_url": "https://example.org/pdf",
        "license_url": "https://creativecommons.org/licenses/by/4.0/",
        "license_evidence_url": "https://example.org/rights",
        "license_evidence_section": "Rights",
        "explicit_hold": True,
    }
    output = tmp_path / "out"
    prepare(manifest(tmp_path, [row]), source, [], output)
    blocks = [json.loads(s) for s in (output / "held/clean_blocks.jsonl").read_text().splitlines()]
    assert [r["page_1based"] for r in blocks] == [1, 2]
