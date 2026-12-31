from data.pipelines.paper_loading import datasets, transforms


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
