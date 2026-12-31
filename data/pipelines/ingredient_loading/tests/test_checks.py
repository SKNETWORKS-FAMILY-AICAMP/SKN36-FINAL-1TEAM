from data.pipelines.ingredient_loading import checks


def test_decrease_over_five_percent_only():
    assert checks.decreased("x", 95, 100) == []
    assert checks.decreased("x", 94, 100)
    assert checks.decreased("x", 0, 0) == []


def test_lost_jurisdiction():
    assert checks.lost_jurisdictions(["EU"], {"EU": 1, "JP": 2}) == ["규제: JP 관할이 0건입니다"]


def test_one_jurisdiction_shrinks_even_if_total_does_not():
    old = {"EU": 100, "JP": 100}
    new = ["EU"] * 110 + ["JP"] * 90
    assert checks.shrunk_jurisdictions(new, old) == ["JP 규제: 100건에서 90건으로 줄었습니다"]
    assert checks.shrunk_jurisdictions(["EU"] * 100, old) == []


def test_removed_and_renumbered_ingredients():
    master = [
        {"ingredient_id": "A", "name_ko": "글리세린"},
        {"ingredient_id": "B", "name_ko": "물"},
    ]
    assert checks.changed_ids(master, [("A", "글리세린"), ("B", "정제수")]) == []
    assert "사라졌" in checks.changed_ids(master, [("C", "없는 성분")])[0]
    assert "번호가 바뀌었" in checks.changed_ids(master, [("B", "글리세린")])[0]


def test_missing_file_and_column(tmp_path):
    (tmp_path / "trend_region.csv").write_text("request_id,keyword\n", encoding="utf-8")

    class Folder:
        def path(self, name):
            found = tmp_path / name
            if not found.is_file():
                raise FileNotFoundError(name)
            return found

    problems = checks.missing_inputs(Folder(), ["trend.csv", "trend_region.csv"])
    assert problems == [
        "trend.csv: 파일이 없습니다",
        "trend_region.csv: 열이 없습니다: country_code, value",
    ]
