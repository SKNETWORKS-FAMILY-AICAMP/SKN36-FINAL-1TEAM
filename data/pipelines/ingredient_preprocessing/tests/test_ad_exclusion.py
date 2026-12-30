"""내부 적용 제외 N을 재실행 때 허용 승인으로 바꾸지 않는다."""

import csv
import importlib


def test_ad_pipeline_preserves_exclusion(tmp_path, monkeypatch):
    monkeypatch.setenv("FITCH_INGREDIENT_ROOT", str(tmp_path))
    module = importlib.import_module("data.pipelines.ingredient_preprocessing.processors.ad_rules")
    path = tmp_path / "ad_rule.csv"
    with path.open("w", encoding="utf-8-sig", newline="") as file:
        writer = csv.DictWriter(file, fieldnames=module.HEADER)
        writer.writeheader()
        writer.writerow({"country_codes": "MY", "quote_original": "Example", "approve": "N"})
    monkeypatch.setattr(module, "ROOT", tmp_path)
    monkeypatch.setattr(module, "OUT", tmp_path)
    monkeypatch.setattr(module, "latest", lambda path: tmp_path)
    monkeypatch.setattr(module, "delivery_folder", lambda: tmp_path)
    monkeypatch.setattr(module, "relative", lambda path: "example.txt")
    monkeypatch.setattr(module, "FILES", {"MY": "example.txt"})
    monkeypatch.setattr(
        module, "RULES", [("MY", "MY", "category", "사용 가능 예시", "summary", "Example")]
    )
    monkeypatch.setattr(module, "text_of", lambda path: "Example")
    module.main()
    with path.open(encoding="utf-8-sig", newline="") as file:
        row = next(csv.DictReader(file))
    assert row["approve"] == "N"
    assert row["review_status"] == "auto"
    assert row["judgement"] == "사용 가능 예시"
