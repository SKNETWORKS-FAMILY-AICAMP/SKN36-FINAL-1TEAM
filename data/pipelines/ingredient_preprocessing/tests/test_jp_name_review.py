"""검수 결과가 CAS 충돌·입력 변경·염과 혼합물 범위를 놓치지 않는지 확인한다."""

import hashlib
import importlib

import pytest


@pytest.fixture(autouse=True)
def root(tmp_path, monkeypatch):
    monkeypatch.setenv("FITCH_INGREDIENT_ROOT", str(tmp_path))


def rules():
    return importlib.import_module("data.pipelines.ingredient_preprocessing.common.name_review")


def evidence(master, aliases, **changes):
    row = {
        "reference_name_en": master["name_en"],
        "reference_cas": master["cas_no"],
        "identity_scope": "individual",
        "expected_master_fingerprint": rules().master_fingerprint(master, aliases),
    }
    return {**row, **changes}


def test_cas_conflict_blocks_even_when_names_match():
    master = {"ingredient_id": "I1", "name_en": "o-Cymen-5-ol", "cas_no": "39660-61-2"}
    result = rules().evaluate(master, [], evidence(master, [], reference_cas="3228-02-2"))
    assert result == ("MATCH", "CONFLICT", "CAS_CONFLICT")
    assert master["cas_no"] == "39660-61-2"


def test_missing_cas_is_not_counted_as_verified_cas():
    master = {"ingredient_id": "I1", "name_en": "Example", "cas_no": ""}
    assert rules().evaluate(master, [], evidence(master, [], reference_cas="69-72-7")) == (
        "MATCH",
        "MASTER_CAS_MISSING",
        "NAME_CONFIRMED",
    )


def test_master_change_invalidates_previous_review():
    master = {"ingredient_id": "I1", "name_en": "Example", "cas_no": "69-72-7"}
    old = evidence(master, [])
    master["cas_no"] = "65-85-0"
    assert rules().evaluate(master, [], old)[2] == "STALE_MASTER"


def test_mixture_is_not_confirmed_as_single_substance():
    master = {"ingredient_id": "I1", "name_en": "Mixed Cresols", "cas_no": "1319-77-3"}
    assert (
        rules().evaluate(master, [], evidence(master, [], identity_scope="isomer_mixture"))[2]
        == "SCOPE_REVIEW_REQUIRED"
    )


def test_salts_and_isomers_are_not_normalized_to_same_name():
    normalize = rules().normalize_name
    assert normalize("Chlorhexidine") != normalize("Chlorhexidine Digluconate")
    assert normalize("p-Chlorophenol") != normalize("o-Chlorophenol")
    assert normalize("4-tert-Butyl-4’-methoxy") == normalize("4-tert-Butyl-4'-methoxy")


def test_plain_text_source_is_not_parsed_as_html(tmp_path, monkeypatch):
    module = importlib.import_module(
        "data.pipelines.ingredient_preprocessing.processors.jp_name_review"
    )
    monkeypatch.setattr(module, "ROOT", tmp_path)
    path = tmp_path / "cosing.txt"
    path.write_text("amount < 1; identity 69-72-7; later > 2", encoding="utf-8")
    record = {
        "cas_source_file": path.name,
        "cas_source_sha256": hashlib.sha256(path.read_bytes()).hexdigest(),
        "cas_source_page": "",
    }
    assert "69-72-7" in module.checked_source(record, "cas", {})
    path.write_text("changed", encoding="utf-8")
    with pytest.raises(ValueError, match="원문"):
        module.checked_source(record, "cas", {})
