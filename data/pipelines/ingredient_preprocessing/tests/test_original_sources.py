"""원문 식별·저자 역할·군 범위의 잘못된 적용을 막는다."""

import hashlib
import importlib
import json

import pytest


@pytest.fixture(autouse=True)
def root(tmp_path, monkeypatch):
    monkeypatch.setenv("FITCH_INGREDIENT_ROOT", str(tmp_path))


def load(name):
    return importlib.import_module(f"data.pipelines.ingredient_preprocessing.{name}")


XML = b"""<article><front><article-meta><article-id pub-id-type="pmc">123</article-id>
<title-group><article-title>Example</article-title></title-group>
<contrib-group content-type="author"><contrib><name><given-names>A</given-names>
<surname>B</surname></name></contrib><contrib contrib-type="editor">
<name><surname>Editor</surname></name></contrib></contrib-group>
<contrib-group content-type="editor"><contrib><name><surname>AnotherEditor</surname>
</name></contrib></contrib-group>
</article-meta></front><body><sec><title>Methods</title></sec></body>
<back><ref-list><ref><name><surname>ReferenceAuthor</surname></name></ref></ref-list></back></article>"""


def test_author_group_does_not_include_editors_or_reference_authors():
    parsed = load("common.paper_metadata").parse_metadata(XML, "PMC123", "Example.")
    assert parsed["authors_xml"] == "A B"
    assert parsed["body_present"] == "Y"
    assert parsed["license_urls"] == ""


@pytest.mark.parametrize("pmcid,title", [("PMC999", "Example"), ("PMC123", "Different study")])
def test_wrong_article_metadata_is_rejected(pmcid, title):
    with pytest.raises(ValueError):
        load("common.paper_metadata").parse_metadata(XML, pmcid, title)


def test_title_typography_does_not_change_word_identity():
    key = load("common.paper_metadata").title_key
    assert key("Nano‐based formulation.") == key("Nano-based formulation")
    assert key("Nano-based formulation") != key("Other formulation")


def test_author_supplement_fills_only_missing_source_author():
    attribution = load("processors.paper_tables").attribution
    assert attribution(
        {"authorString": "Original", "license": "cc by"}, {"authors_xml": "New"}
    ) == ("Original", "cc by")
    assert attribution({"license": "cc by"}, {"authors_xml": "New"}) == ("New", "cc by")


def test_single_cosing_mapping_rejects_group_and_multiple_cas():
    supports = load("processors.identity_sources").single_support
    row = {"name_en": "Etidronic acid and its salts", "cas_no": "2809-21-4"}
    entry = {
        "chemical_original": row["name_en"],
        "inci_original": "Etidronic Acid",
        "cas_original": "2809-21-4",
    }
    assert not supports(row, {"2809-21-4"}, {"etidronicacid"}, entry)
    row["name_en"] = "Etidronic Acid"
    assert supports(row, {"2809-21-4"}, {"etidronicacid"}, entry)
    entry["cas_original"] += "/97-53-0"
    assert not supports(row, {"2809-21-4"}, {"etidronicacid"}, entry)
    row["name_en"] = "Gum extract and oil"
    entry.update(chemical_original=row["name_en"], cas_original="2809-21-4")
    assert not supports(row, {"2809-21-4"}, {"etidronicacid"}, entry)


def test_modified_original_is_not_used_as_author_evidence(tmp_path, monkeypatch):
    module = load("common.paper_metadata")
    monkeypatch.setattr(module, "ROOT", tmp_path)
    monkeypatch.setattr(module, "relative", lambda path: path.relative_to(tmp_path).as_posix())
    folder = tmp_path / "original_review_sources" / "2026-12-30"
    folder.mkdir(parents=True)
    original = folder / "PMC123.xml"
    original.write_bytes(XML)
    manifest = folder / "inventory.json"
    row = {
        "paper_id": "P1",
        "status": "FETCHED",
        "url": "https://www.ebi.ac.uk/example",
        "file": original.name,
        "sha256": hashlib.sha256(XML).hexdigest(),
    }
    manifest.write_text(json.dumps([row]), encoding="utf-8")
    papers = {"P1": {"pmcid": "PMC123", "title": "Example"}}
    assert module.verified_metadata(papers)["P1"]["authors_xml"] == "A B"
    original.write_bytes(XML.replace(b"Example", b"Edited"))
    with pytest.raises(ValueError, match="해시"):
        module.verified_metadata(papers)
