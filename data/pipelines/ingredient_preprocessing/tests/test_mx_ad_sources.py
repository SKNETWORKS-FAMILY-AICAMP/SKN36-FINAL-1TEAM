"""원문 위치·이중 언어 표·군 범위·외부 파일의 잘못된 적용을 막는다."""

import hashlib
import importlib
import json

import pytest


@pytest.fixture(autouse=True)
def configured_root(tmp_path, monkeypatch):
    monkeypatch.setenv("FITCH_INGREDIENT_ROOT", str(tmp_path))


def load(name):
    return importlib.import_module(f"data.pipelines.ingredient_preprocessing.{name}")


def test_spanish_normalization_keeps_chemical_locants():
    key = load("common.bilingual_ingredients").key
    assert key("Ácido 2- etil") == key("Acido 2-etil")
    assert key("2-Aminofenol") != key("4-Aminofenol")


def test_bilingual_rowspan_does_not_drop_second_substance(tmp_path):
    path = tmp_path / "es.xhtml"
    path.write_text(
        """<html><p>ANEXO II</p><table><tr><td>CAS</td></tr>
<tr><td rowspan="2">1</td><td>Acido A</td><td>123-45-6</td><td/></tr>
<tr><td>Sal A</td><td>555-55-5</td><td/></tr></table></html>""",
        encoding="utf-8",
    )
    rows = load("common.bilingual_ingredients").load(path)
    assert rows["II", "1"]["cas"] == ["123-45-6", "555-55-5"]
    assert rows["II", "1"]["chemical"] == ["Acido A", "Sal A"]


def test_wrong_consolidation_date_is_rejected(tmp_path):
    path = tmp_path / "es.xhtml"
    path.write_text("<html><p>02009R1223 — ES — 01.05.2026 — 040.001</p></html>", encoding="utf-8")
    with pytest.raises(ValueError):
        load("common.bilingual_ingredients").document_version(path, "ES")


def test_group_scope_wins_over_exact_candidate_cas():
    classify = load("processors.mx_source_review").classify
    row = {"candidate_id": "I1", "substance_name": "Acido y sus sales", "note": ""}
    assert classify(row, {"65-85-0"}, [{"cas": ["65-85-0"]}], []) == "GROUP_SCOPE_REQUIRED"
    row["substance_name"] = "Acido benzoico"
    assert classify(row, {"65-85-0"}, [{"cas": ["65-85-0"]}], []) == "BILINGUAL_NAME_CAS_SUPPORTED"
    assert classify(row, set(), [{"cas": ["65-85-0"]}], []) == "NAME_SUPPORTED_MASTER_CAS_MISSING"
    assert (
        classify(row, {"65-85-0"}, [], [{"cas": ["65-85-0", "532-32-1"]}])
        == "CAS_SCOPE_REVIEW_REQUIRED"
    )
    assert classify(row, {"65-85-0"}, [], [{"cas": ["65-85-0"]}]) == "PUBCHEM_SYNONYM_CAS_SUPPORTED"
    row["substance_name"] = "Formaldehído y p-formaldehido"
    assert classify(row, {"50-00-0"}, [], [{"cas": ["50-00-0"]}]) == "GROUP_SCOPE_REQUIRED"


def test_amendment_with_missing_accented_glyph_keeps_section(tmp_path, monkeypatch):
    module = load("processors.mx_source_evidence")
    monkeypatch.setattr(module.mx, "folder", lambda country: tmp_path)
    monkeypatch.setattr(module, "relative", lambda path: path.name)
    (tmp_path / "DOF_2010_acuerdo.html").write_text("<html/>", encoding="utf-8")
    (tmp_path / "DOF_2014_modificacion.html").write_text(
        """<table><tr><td>
<p>ARTCULO TERCERO.- Amendment</p><table><tr><td>11 bis</td><td>Example compound</td></tr></table>
</td></tr></table>""",
        encoding="utf-8",
    )
    rows = module.records()
    assert (
        rows["DOF_2014_modificacion.html", "banned", "11 bis"][0]["declared_name"]
        == "Example compound"
    )


def test_source_hash_is_checked_before_use(tmp_path, monkeypatch):
    module = load("common.source_checks")
    monkeypatch.setattr(module, "ROOT", tmp_path)
    monkeypatch.setattr(module, "relative", lambda path: path.relative_to(tmp_path).as_posix())
    folder = tmp_path / "sources" / "2026-12-30"
    folder.mkdir(parents=True)
    source = folder / "response.json"
    source.write_bytes(b"{}")
    manifest = [
        {
            "status": "FETCHED",
            "name": "test",
            "file": source.name,
            "url": "https://pubchem.ncbi.nlm.nih.gov/example",
            "sha256": hashlib.sha256(b"{}").hexdigest(),
        }
    ]
    (folder / "inventory.json").write_text(json.dumps(manifest), encoding="utf-8")
    assert module.verified_assets("sources", {"pubchem.ncbi.nlm.nih.gov"})["test"]["path"] == source
    source.write_bytes(b"modified")
    with pytest.raises(ValueError, match="해시"):
        module.verified_assets("sources", {"pubchem.ncbi.nlm.nih.gov"})
