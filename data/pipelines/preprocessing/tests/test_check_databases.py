import check_databases as cd
import pytest

DESIGN = {"papers": {"paper_id": "character varying(20)", "year": "smallint"}}


@pytest.mark.parametrize(
    "text, name",
    [
        ("VARCHAR(20)", "character varying(20)"),
        ("CHAR(3)", "character(3)"),
        ("SERIAL", "integer"),
        ("NUMERIC(5,2)", "numeric(5,2)"),
        ("TEXT[]", "text[]"),
        ("TIMESTAMP", "timestamp without time zone"),
    ],
)
def test_design_types_match_postgres_names(text, name):
    assert cd.design_type(text) == name


def test_same_structure_has_no_difference():
    assert cd.differences(DESIGN, {**DESIGN, "users": {"id": "uuid"}}) == []


@pytest.mark.parametrize(
    "actual, message",
    [
        ({}, "papers: 표가 없음"),
        ({"papers": {"paper_id": "character varying(20)"}}, "papers.year: 칸이 없음"),
        ({"papers": {**DESIGN["papers"], "old": "text"}}, "papers.old: 설계에 없는 칸"),
        ({"papers": {**DESIGN["papers"], "year": "text"}}, "papers.year: 형식이 다름"),
    ],
)
def test_old_structure_is_reported(actual, message):
    (found,) = cd.differences(DESIGN, actual)
    assert found.startswith(message)


def test_dropped_columns_are_not_in_design():
    cols = cd.design_columns()["ingredients"]
    assert not {"aliases", "kcia_names", "search_text"} & set(cols)
