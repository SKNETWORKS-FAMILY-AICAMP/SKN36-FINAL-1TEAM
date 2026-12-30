"""신규 근거 추출의 과도한 연결과 규제 항목 누락을 방지한다."""

import importlib
import json

import pytest


@pytest.fixture(autouse=True)
def configured_root(tmp_path, monkeypatch):
    monkeypatch.setenv("FITCH_INGREDIENT_ROOT", str(tmp_path))


def load(name):
    return importlib.import_module(f"data.pipelines.ingredient_preprocessing.{name}")


def test_combo_source_requires_every_referenced_paper(tmp_path, monkeypatch):
    module = load("common.paper_sources")
    monkeypatch.setattr(module, "ROOT", tmp_path)
    folder = tmp_path / "조합충돌근거" / "2026-12-30"
    folder.mkdir(parents=True)
    (folder / "001_NIACINAMIDE_p01.json").write_text(
        json.dumps({"resultList": {"result": [{"id": "P1", "title": "Example"}]}}),
        encoding="utf-8",
    )
    records, queries = module.combo_records({"P1"})
    assert records["P1"]["title"] == "Example"
    assert queries["P1"] == {"NIACINAMIDE"}
    with pytest.raises(ValueError, match="P2"):
        module.combo_records({"P1", "P2"})


def test_efficacy_requires_ingredient_mention_and_keeps_negation():
    module = load("processors.paper_efficacy")
    paper = {
        "paper_id": "P1",
        "abstract": "Niacinamide did not improve skin hydration.",
        "is_review": "",
        "study_human": "Y",
        "study_animal": "",
        "study_cell": "",
        "url": "https://example.org/P1",
    }
    ingredients = [{"ingredient_id": "I1", "name_en": "Niacinamide"}]
    links = [{"paper_id": "P1", "ingredient_id": "I1"}]
    result = module.extract([paper], links, ingredients, [])
    assert len(result) == 1
    row = dict(zip(module.HEADER, result[0], strict=True))
    assert row["negation_present"] == "Y"
    assert row["review_status"] == "auto" and row["approve"] == ""
    assert row["sentence_original"] == paper["abstract"]
    paper["abstract"] = "Skin hydration improved."
    assert module.extract([paper], links, ingredients, []) == []
    paper["abstract"] = "This study aimed to evaluate niacinamide for skin hydration."
    assert module.extract([paper], links, ingredients, []) == []
    paper["abstract"] = "Niacinamide reduced pigment epithelial and retinal detachments in the eye."
    assert module.extract([paper], links, ingredients, []) == []


def test_m020_extraction_refuses_missing_letter():
    module = load("processors.regulation_documents")
    text = "\n".join(
        f"({letter}) Ingredient {letter} up to 3 percent." for letter in "abcdefghijklmnopq"
    )
    assert len(module.m020_entries(text)) == 17
    with pytest.raises(ValueError, match="항목"):
        module.m020_entries(text.replace("(c) Ingredient c up to 3 percent.", ""))


def test_japanese_banned_list_requires_all_thirty_entries():
    module = load("processors.regulation_documents")
    text = "別表第１\n" + "\n".join(f"{n} 成分{n}" for n in range(1, 31)) + "\n3／12"
    assert module.jp_banned_entries(text)[-1] == (30, "成分30")
    with pytest.raises(ValueError, match="30"):
        module.jp_banned_entries(text.replace("29 成分29\n", ""))
