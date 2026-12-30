"""일본 표의 단위·빈칸·줄바꿈이 서로 섞이지 않는지 확인한다."""

import importlib

import pytest


@pytest.fixture(autouse=True)
def root(tmp_path, monkeypatch):
    monkeypatch.setenv("FITCH_INGREDIENT_ROOT", str(tmp_path))


def module():
    return importlib.import_module(
        "data.pipelines.ingredient_preprocessing.processors.regulation_jp"
    )


def line(text, y):
    return {"text": text, "y": y, "bbox": (0, y - 6, 50, y + 6)}


def test_blank_circle_and_prohibition_remain_distinct():
    parse = module().value_fields
    assert parse("", "g_per_100g") == ("blank_in_source", "", "", "")
    assert parse("○（注２）", "g_per_100g") == ("circle_in_source", "", "", "")
    assert parse("配合不可", "g_per_100g") == ("prohibited_in_source", "", "", "")


def test_international_units_and_combined_limit_are_not_percentages():
    parse = module().value_fields
    assert parse("合計量として20000 国\n際単位", "g_per_100g") == (
        "amount_in_source",
        "20000",
        "international_units_per_100g",
        "Y",
    )
    assert parse("0.050", "g_per_100g") == ("amount_in_source", "0.050", "g_per_100g", "")


def test_wrapped_names_are_aligned_as_complete_groups():
    names = [line("長い名前", 10), line("続き", 28), line("最後", 46), line("次の名前", 70)]
    values = [[line("1.0", 28), line("2.0", 70)], [line("0.10", 28)]]
    grouped, matched, scope = module().align_cell(names, values, False)
    assert [len(group) for group in grouped] == [3, 1]
    assert matched[1][1] == []  # 빈칸을 앞 성분의 값으로 채우지 않는다
    assert scope == ""


def test_indented_name_is_separate_from_product_scope():
    names = [line("製品の範囲", 10), line(" 成分名", 28), line("続き", 46)]
    grouped, _, scope = module().align_cell(names, [[line("配合不可", 28)]], True)
    assert scope == "製品の範囲"
    assert "".join(item["text"].strip() for item in grouped[0]) == "成分名続き"


def test_unassigned_name_line_stops_extraction():
    with pytest.raises(ValueError, match="분할"):
        module().align_cell([line("one", 10), line("two", 40)], [[line("1.0", 10)]], False)
