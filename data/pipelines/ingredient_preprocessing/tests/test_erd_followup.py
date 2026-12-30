"""ERD 전달표의 날짜·출처·동의어 연결 회귀 검사."""

import importlib

import pytest


@pytest.fixture(autouse=True)
def root(tmp_path, monkeypatch):
    monkeypatch.setenv("FITCH_INGREDIENT_ROOT", str(tmp_path))


def load(name):
    return importlib.import_module(f"data.pipelines.ingredient_preprocessing.{name}")


@pytest.mark.parametrize(
    "value, expected",
    [
        ("1791300233", "2026-10-06"),
        ("2026-12-30T00:30:00+09:00", "2026-12-29"),
        ("2026-12-30", "2026-12-30"),
        ("", ""),
        (0, "1970-01-01"),
    ],
)
def test_product_date_uses_utc(value, expected):
    assert load("processors.trends_products").modified_date(value) == expected


@pytest.mark.parametrize("value", ["1791300233000", "2026-02-30", "invalid"])
def test_product_date_rejects_unusable_value(value):
    with pytest.raises(ValueError):
        load("processors.trends_products").modified_date(value)


def test_license_not_inferred_from_open_access():
    attribution = load("processors.paper_tables").attribution
    assert attribution({"authorString": "A, B.", "license": "cc by"}) == ("A, B.", "cc by")
    assert attribution({"isOpenAccess": "Y"}) == ("", "")
    assert attribution({"authorList": {"author": [{"fullName": "A"}, {}]}}) == ("A", "")


def test_paper_alias_does_not_hide_ambiguous_main_name():
    resolve = load("common.paper_ingredients").resolve
    assert resolve("Titanium Dioxide", {}, {"TITANIUM-DIOXIDE": {"I1"}}) == "I1"
    assert resolve("Leaf Extract", {"LEAF-EXTRACT": {"I1", "I2"}}, {"LEAF-EXTRACT": {"I1"}}) == ""
    assert resolve("Unknown", {}, {}) == ""


def test_source_catalog_is_unique_and_contains_us_cfr():
    rows = load("common.source_catalog").source_rows(["a", "b", "c", "d", "e"])
    ids = [row[0] for row in rows]
    assert len(ids) == len(set(ids)) == 12
    assert "US_CFR" in ids


def test_group_rule_is_not_merged_with_single_ingredient():
    review = load("processors.erd_review")
    row = {"candidate_id": "I1", "name_en": "Etidronic acid and its salts", "cas_no": "2809-21-4"}
    master = {"I1": {"name_en": "Etidronic Acid", "cas_no": "2809-21-4"}}
    result, decision, _ = review.identity_review(row, master)
    assert (result, decision) == ("GROUP_SCOPE", "N 권고")
    assert "approve" not in row


def test_cas_overlap_alone_is_not_identity_approval():
    review = load("processors.erd_review")
    row = {"candidate_id": "I1", "name_en": "Unverified synonym", "cas_no": "97-53-0"}
    master = {"I1": {"name_en": "Eugenol", "cas_no": "97-53-0"}}
    assert review.identity_review(row, master)[:2] == ("CAS_ONLY", "보류")
    row["cas_no"] = "75-05-8"
    assert review.identity_review(row, master)[:2] == ("CAS_DISJOINT", "N 권고")


def test_mexico_mixture_is_not_given_pure_substance_cas():
    review = load("processors.erd_review")
    row = {
        "candidate_id": "I1",
        "substance_name": "Aceite de antraceno",
        "candidate_cas": "120-12-7",
    }
    assert review.mexico_review(row)[:2] == ("MIXTURE_PURE_CAS", "N 권고")


def test_cas_check_digit():
    valid = load("processors.erd_review").valid_cas
    assert valid("97-53-0")
    assert not valid("97-53-1")
