"""Synthetic regression tests. 원본 데이터를 읽지 않는다."""

import importlib
import json

import pytest


@pytest.fixture(scope="module", autouse=True)
def data_root(tmp_path_factory):
    patch = pytest.MonkeyPatch()
    patch.setenv("FITCH_INGREDIENT_ROOT", str(tmp_path_factory.mktemp("data")))
    yield
    patch.undo()


def load(name):
    return importlib.import_module(f"data.pipelines.ingredient_preprocessing.{name}")


def test_names_ignore_case_and_spaces():
    norm = load("common.normalization").norm
    assert norm("Salicylic  Acid") == norm("salicylicacid")


def test_comma_before_digit_is_part_of_a_chemical_name():
    split = load("common.normalization").split_inci
    assert split("1,3-Butadiene") == ["1,3-Butadiene"]
    assert split("Retinol; Retinal") == ["Retinol", " Retinal"]


def test_asean_entry_is_not_split_at_comma():
    names = load("processors.regulation_asean").substance_names
    found = names("Benzoic acid, 2-hydroxy-\n\nSalicylic acid\n\nCAS No 69-72-7")
    assert "Salicylic acid" in found
    assert "Benzoic acid" not in found


def test_broken_cas_numbers_are_joined():
    join = load("processors.regulation_asean").join_cas
    assert join("107-\n19-7") == "107-19-7"
    assert join("81892-72-0 \n1,3-bis") == "81892-72-0"


def test_only_one_candidate_is_linked():
    find = load("processors.regulations").find
    assert find(["Retinol"], {"retinol": {"A"}}, {}) == ("A", "name")
    assert find(["Retinol"], {"retinol": {"A", "B"}}, {}) == ("", "ambiguous")
    assert find(["Unknown"], {}, {}) == ("", "unmatched")


def test_scope_is_fourteen_countries_and_three_types():
    settings = load("common.settings")
    assert len(set(settings.COUNTRIES.values())) == 14
    assert "KR" not in settings.COUNTRIES.values()
    assert set(settings.TYPES) == {"serum", "toner", "cream"}


def test_ad_rules_have_quotes_and_known_sources():
    package = load("common.paths")
    config = json.loads((package.CONFIG / "ad_rules.json").read_text(encoding="utf-8"))
    assert all(r["quote"] and r["source"] in config["files"] for r in config["rules"])


def test_longer_ingredient_name_wins():
    find, names = load("processors.combo_evidence").patterns()
    found = [names[m.lower()] for m in find.findall("3-o-ethyl ascorbic acid with niacinamide")]
    assert "ASCORBIC ACID" not in found
    assert "NIACINAMIDE" in found
