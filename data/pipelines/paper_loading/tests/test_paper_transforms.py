import pytest

from data.pipelines.paper_loading import datasets, run_load, transforms


def test_paper_keeps_table_columns_and_blank_is_null():
    record = {name: "x" for name in transforms.PAPER_COLUMNS}
    record.update(pmcid="", our_paper_id="old", is_review_basis="참고")
    row = transforms.paper(record)
    assert row["pmcid"] is None
    assert "our_paper_id" not in row and "is_review_basis" not in row


def test_chunk_keeps_vector_and_array_text():
    record = {name: "x" for name in transforms.CHUNK_COLUMNS}
    record.update(embedding="[0.1,0.2]", source_paragraphs="{1,2}", section_title="")
    row = transforms.chunk(record)
    assert (row["embedding"], row["source_paragraphs"]) == ("[0.1,0.2]", "{1,2}")
    assert row["section_title"] is None


def test_changed_file_gets_a_new_source_key():
    assert datasets.source_key("a.csv", "1" * 64) != datasets.source_key("a.csv", "2" * 64)


def test_link_keeps_only_table_columns():
    record = {"paper_id": "1", "ingredient_id": "FC-ING-000001", "is_ambiguous_name": "true"}
    assert transforms.link({**record, "name_ko": "x"}) == record


def test_card_splits_effects_and_drops_other_columns():
    record = {name: "1" for name in transforms.CARD_COLUMNS}
    row = transforms.card({**record, "effects": "보습, 장벽", "memo": "x"})
    assert row["effects"] == ["보습", "장벽"]
    assert "memo" not in row


@pytest.mark.parametrize("blank", ["reviewed_by", "reviewed_on"])
def test_card_without_review_is_not_loaded(monkeypatch, blank):
    monkeypatch.setattr(datasets, "file_id", lambda *args: 1)
    good = {name: "1" for name in transforms.CARD_COLUMNS} | {"effects": "보습"}

    class Files:
        def read(self, name):
            return [good, {**good, "card_no": "1-7", blank: ""}]

    with pytest.raises(ValueError, match="없는 카드: 1-7$"):
        datasets.load_paper_card(Files(), None, 1)


def test_repeated_card_number_is_named(monkeypatch):
    monkeypatch.setattr(datasets, "file_id", lambda *args: 1)
    good = {name: "1" for name in transforms.CARD_COLUMNS} | {"effects": "보습"}

    class Files:
        def read(self, name):
            return [{**good, "card_no": number} for number in ("1-1", "1-2", "1-2")]

    with pytest.raises(ValueError, match="^겹친 카드 번호: 1-2$"):
        datasets.load_paper_card(Files(), None, 1)


def test_cards_of_retracted_papers_are_skipped(monkeypatch):
    monkeypatch.setattr(datasets, "file_id", lambda *args: 1)
    monkeypatch.setattr(datasets, "retracted", lambda cur: {"2"})
    saved, deleted = [], []
    monkeypatch.setattr(
        datasets.db, "upsert", lambda cur, table, rows, key: saved.extend(rows) or len(rows)
    )
    good = {name: "1" for name in transforms.CARD_COLUMNS} | {"effects": "보습"}

    class Files:
        def read(self, name):
            return [{**good, "card_no": "1-1"}, {**good, "card_no": "2-1", "paper_id": "2"}]

    class Cursor:
        rowcount = 0

        def execute(self, query, values):
            deleted.append(values)

    assert datasets.load_paper_card(Files(), Cursor(), 1) == (1, 1)
    assert [row["card_no"] for row in saved] == ["1-1"]
    # 표에 남아 있던 철회 논문의 카드도 지운다
    assert deleted == [(["1-1"],)]


@pytest.mark.parametrize(
    ("only", "missing"), [([], "paper_2442.csv"), (["--only", "paper_card"], "cards.csv")]
)
def test_only_chosen_files_are_required(tmp_path, monkeypatch, only, missing):
    monkeypatch.setenv("DATABASE_URL", "postgresql://unused")
    with pytest.raises(SystemExit) as error:
        run_load.main(["--data-root", str(tmp_path), *only])
    assert missing in str(error.value)
    assert ("cards.csv" in str(error.value)) == bool(only)
