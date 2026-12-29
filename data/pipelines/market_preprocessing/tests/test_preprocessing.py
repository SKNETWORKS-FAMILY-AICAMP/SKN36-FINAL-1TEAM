"""Synthetic regression tests. Never read personal data or connect to an external DB."""

import csv
import json
from decimal import Decimal

import pytest

from data.pipelines.market_preprocessing.common.database import audit_database
from data.pipelines.market_preprocessing.common.inventory import inventory
from data.pipelines.market_preprocessing.common.manifest import Run, column_spec
from data.pipelines.market_preprocessing.common.normalization import (
    COUNTRIES,
    convert_trade_units,
    country,
    displayed_price,
    identifier,
    number,
    volume_claim,
)
from data.pipelines.market_preprocessing.common.product_types import product_type
from data.pipelines.market_preprocessing.common.provenance import safe_url, sha256
from data.pipelines.market_preprocessing.common.quality import column_type_valid
from data.pipelines.market_preprocessing.common.readers import records
from data.pipelines.market_preprocessing.common.validation import (
    assert_accounting,
    deduplicate,
    months_between,
    quantile,
)
from data.pipelines.market_preprocessing.processors import customs, manufacturers
from data.pipelines.market_preprocessing.run_pipeline import execute


def csv_file(path, rows):
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8-sig", newline="") as handle:
        csv.writer(handle).writerows(rows)


@pytest.mark.parametrize(
    "value, expected",
    [
        ("UK", "GB"),
        ("GBR", "GB"),
        ("미국", "US"),
        ("Viet Nam", "VN"),
        ("Japan", "JP"),
        ("KOR", None),
        ("KR", None),
        ("CA", None),
        (None, None),
    ],
)
def test_country_scope(value, expected):
    assert country(value) == expected
    assert len(COUNTRIES) == 14


@pytest.mark.parametrize(
    "title,category,expected",
    [
        ("Hydrating Serum", "Serums & Essences\\t", "serum"),
        ("Soothing Toner", "Toners", "toner"),
        ("Face Cream", "Moisturizers & Mists", "cream"),
        ("Foam Cleanser", "", None),
        ("Gift Serum Set", "", None),
        ("Serum Mist", "", None),
        ("Serum Cream", "", None),
        ("Perfume Serum", "Serums & Essences", None),
        ("Serum", "Toners", None),
        ("Other moisturizer", "", None),
    ],
)
def test_conservative_product_type(title, category, expected):
    assert product_type(title, category)[0] == expected


@pytest.mark.parametrize(
    "value,currency,expected",
    [
        ("€ 1,23", "EUR", Decimal("1.23")),
        ("29,99 €", "EUR", Decimal("29.99")),
        ("$1,234.50", "USD", Decimal("1234.50")),
        ("¥1,234", "JPY", Decimal("1234")),
        ("Rp1.234", "IDR", None),
        ("₫123.456", "VND", None),
        ("$1-2", "USD", None),
    ],
)
def test_displayed_price_no_blanket_division(value, currency, expected):
    assert displayed_price(value, currency) == expected


def test_decimal_null_and_actual_zero():
    assert number("") is None
    assert number("0") == Decimal(0)
    assert number("1,234.123456789") == Decimal("1234.123456789")
    with pytest.raises(ValueError):
        number("Infinity")
    assert identifier("1729471510999109867") == "1729471510999109867"
    assert identifier("1.2") is None


def test_boolean_schema_not_misclassified_as_integer():
    assert column_spec("has_moq_statement", True, [])["type"] == "boolean"
    assert column_spec("has_cgmp_claim", False, [])["type"] == "boolean"
    assert column_type_valid(True, "boolean")
    assert not column_type_valid(True, "bigint")
    assert not column_type_valid("True", "boolean")


def test_free_from_claim_is_not_a_free_gift():
    assert product_type("Fragrance-free Toner", "Toners")[0] == "toner"
    assert product_type("Oil free Face Cream", "Moisturizers & Mists")[0] == "cream"
    assert product_type("Free Serum Gift Set", "Serums & Essences")[0] is None


def test_explicit_evidence_unit_conversion():
    assert convert_trade_units("1.234", "2.3", "thousand_USD", "tonne") == (
        Decimal("1234.000"),
        Decimal("2300.0"),
    )
    assert convert_trade_units("0", "0", "USD", "kg") == (Decimal(0), Decimal(0))
    with pytest.raises(ValueError):
        convert_trade_units("1", "1", None, None)


def test_volume_only_explicit_single_label_no_density_conversion():
    assert volume_claim("Face Cream (30 ml)") == (Decimal(30), "ml")
    assert volume_claim("Face Cream 30g") == (Decimal(30), "g")
    assert volume_claim("Serum 30ml + 10ml") == (None, None)
    assert volume_claim("2x30ml Serum") == (None, None)
    assert volume_claim("Cream 1 oz") == (None, None)


def test_excluded_prior_doc_warning_not_mistaken_for_readable(tmp_path):
    root = tmp_path / "raw"
    doc = root / "규제원문" / "sample.doc"
    doc.parent.mkdir(parents=True)
    doc.write_bytes(b"unsupported document")
    prior = tmp_path / "prior"
    prior.mkdir()
    (prior / "01_inventory.json").write_text(
        json.dumps([{"path": str(doc), "sha256": sha256(doc), "read_status": "WARNING"}]),
        encoding="utf-8",
    )
    run = Run(tmp_path / "out", [root])
    inventory(run, prior)
    assert run.inventory[0]["read_status"] == "WARNING"


def test_all_conflicting_versions_quarantined():
    rows = [
        {"key": "x", "v": "1"},
        {"key": "x", "v": "2"},
        {"key": "y", "v": "3"},
        {"key": "y", "v": "3"},
    ]
    clean, conflicts, dup = deduplicate(rows, ["key"])
    assert clean == [{"key": "y", "v": "3"}]
    assert len(conflicts) == 2 and dup == 1


def test_month_continuity_and_decimal_quantile():
    assert months_between("2024-11", "2025-02") == ["2024-11", "2024-12", "2025-01", "2025-02"]
    assert quantile([Decimal(1), Decimal(3)], Decimal("0.25")) == Decimal("1.50")


def test_preserve_multiline_csv_and_header_failure(tmp_path):
    p = tmp_path / "data.csv"
    csv_file(p, [["id", "text"], ["1", "a\nb"]])
    assert records(p)[0]["text"] == "a\nb"
    csv_file(p, [["id", "id"], ["1", "2"]])
    with pytest.raises(ValueError):
        records(p)


def test_file_hash_copies_not_double_counted(tmp_path):
    a, b = tmp_path / "a", tmp_path / "b"
    csv_file(a / "one.csv", [["x"], ["1"]])
    csv_file(b / "two.csv", [["x"], ["1"]])
    run = Run(tmp_path / "out", [a, b])
    inventory(run)
    assert len(run.inventory) == 2
    assert run.inventory[1]["copy_of_original_root"]
    assert run.inventory[0]["sha256"] == run.inventory[1]["sha256"]


def test_missing_root_blocked_and_no_db_to_audit(tmp_path, monkeypatch):
    monkeypatch.delenv("FITCH_DATABASE_URL", raising=False)
    assert audit_database()["status"] == "NOT_APPLICABLE"
    run = Run(tmp_path / "out", [tmp_path / "missing"])
    inventory(run)
    assert run.statuses["input_0"]["status"] == "BLOCKED"


def test_no_overwrite_or_output_in_input(tmp_path):
    root = tmp_path / "raw"
    root.mkdir()
    with pytest.raises(ValueError):
        Run(root / "output", [root])
    with pytest.raises(FileExistsError):
        Run(root, [])


def test_customs_korean_reporter_no_cleanser_and_confirmed_units(tmp_path):
    root = tmp_path / "raw"
    csv_file(
        root / "annual.csv",
        [
            ["기간", "국가", "HS코드", "수출 금액", "수입 금액", "수출 중량", "수입 중량"],
            ["2025-01", "미국", "3304991000", "1234", "2", "3.4", "5"],
            ["2025-01", "미국", "3401300000", "999", "2", "3.4", "5"],
            ["2025-01", "한국", "3304991000", "5", "2", "3.4", "5"],
        ],
    )
    run = Run(tmp_path / "out", [root])
    inventory(run)
    output = customs.process(run)
    assert len(output) == 1 and output[0]["reporter_country"] == "KR"
    assert output[0]["export_amount_native"] == Decimal("1234")
    assert output[0]["source_amount_unit"] == "thousand_USD"
    assert output[0]["export_amount_usd"] == Decimal("1234000")
    assert output[0]["export_weight_kg"] == Decimal("3400")
    assert output[0]["product_type"] is None
    assert run.accounting["customs"]["excluded"] == 2


def test_registration_site_not_merged_by_company_name(tmp_path):
    root = tmp_path / "raw"
    csv_file(
        root / "registration.csv",
        [
            ["INDUTY", "ENTP_SEQ", "ENTP_NAME", "ENTP_PERMIT_DATE", "FACTORY_ADDR", "BIZRNO"],
            ["화장품제조", "1", "Same", "20240101", "Site A", "1234567890"],
            ["화장품제조", "2", "Same", "20240101", "Site B", "1234567890"],
            ["화장품책임판매", "3", "Same", "20240101", "Site C", "9999999999"],
        ],
    )
    run = Run(tmp_path / "out", [root])
    inventory(run)
    manufacturers.process(run)
    assert run.tables["manufacturer_registrations_staging"]["rows"] == 2
    assert run.tables["manufacturer_companies_staging"]["rows"] == 1
    assert run.tables["manufacturer_companies_staging"]["example"]["country"] == "KR"


def test_reproducibility_raw_sha_and_privacy(tmp_path, monkeypatch):
    monkeypatch.delenv("FITCH_DATABASE_URL", raising=False)
    root = tmp_path / "raw" / "fastmoss_raw" / "reviews_test"
    root.mkdir(parents=True)
    p = root / "USA_123_p1.json"
    secret_text = "private reviewer text user@example.test"
    p.write_text(
        json.dumps(
            {
                "reviews": [
                    {
                        "review_id": "456",
                        "review_text": secret_text,
                        "rating": 5,
                        "review_date": "2024-01-01",
                    }
                ]
            }
        ),
        encoding="utf-8",
    )
    before = sha256(p)
    first = execute([tmp_path / "raw"], tmp_path / "one", only=["fastmoss_reviews"])
    second = execute([tmp_path / "raw"], tmp_path / "two", only=["fastmoss_reviews"])
    assert sha256(p) == before
    for name in first.tables:
        assert first.tables[name]["sha256"] == second.tables[name]["sha256"]
    for file in first.output.rglob("*"):
        if file.is_file():
            content = file.read_text(encoding="utf-8-sig")
            assert secret_text not in content and "user@example.test" not in content
    assert first.accounting["fastmoss_reviews"]["review"] == 1


def test_accounting_rejects_lost_rows():
    with pytest.raises(AssertionError):
        assert_accounting({"input": 2, "duplicates": 0, "excluded": 0, "review": 0, "clean": 1})
    assert safe_url("https://example.test/p?serviceKey=secret") == "https://example.test/p"


def test_review_conflicts_remove_all_versions(tmp_path, monkeypatch):
    monkeypatch.delenv("FITCH_DATABASE_URL", raising=False)
    root = tmp_path / "raw" / "fastmoss_raw"
    root.mkdir(parents=True)
    for i, rating in enumerate([1, 5]):
        (root / f"USA_123_{i}.json").write_text(
            json.dumps(
                {
                    "reviews": [
                        {
                            "review_id": "456",
                            "review_text": "sample text",
                            "rating": rating,
                            "review_date": "2024-01-01",
                        }
                    ]
                }
            ),
            encoding="utf-8",
        )
    run = execute([tmp_path / "raw"], tmp_path / "out", only=["fastmoss_reviews"])
    assert run.accounting["fastmoss_reviews"]["review"] == 2
    assert run.tables["review_metadata_audit"]["rows"] == 0


def test_manufacturer_company_fact_conflicts_are_not_selected(tmp_path):
    root = tmp_path / "raw"
    csv_file(
        root / "registration.csv",
        [
            ["INDUTY", "ENTP_SEQ", "ENTP_NAME", "FACTORY_ADDR", "BIZRNO"],
            ["화장품제조", "1", "One", "Site A", "1234567890"],
            ["화장품제조", "1", "Other", "Site B", "1234567890"],
        ],
    )
    run = Run(tmp_path / "out", [root])
    inventory(run)
    manufacturers.process(run)
    assert run.accounting["manufacturers"]["review"] == 2
    assert run.tables["manufacturer_registrations_staging"]["rows"] == 0
