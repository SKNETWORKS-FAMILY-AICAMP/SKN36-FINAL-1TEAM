"""성분 조회. DB 테스트는 마이그레이션한 로컬 시험용 DB가 있을 때만 돌고, 넣은 행은 되돌린다."""

import os
from collections.abc import Iterator
from typing import Any

import psycopg
import pytest
from psycopg.rows import dict_row

from backend.app.ai.tools import ingredients
from data.pipelines.ingredient_preprocessing.common.normalization import norm

# 표를 만든 계정의 주소. 로컬 시험용 DB만 쓴다.
OWNER_URL = os.environ.get("FITCH_TEST_OWNER_URL", "")
needs_db = pytest.mark.skipif(not OWNER_URL, reason="FITCH_TEST_OWNER_URL이 없음")


@pytest.mark.parametrize("value", ["Vitamin C", "  레티놀 ", "ß-Glucan", "Niacin\tamide"])
def test_name_key_matches_the_loader(value: str) -> None:
    assert ingredients.name_key(value) == norm(value)


def test_blank_query_does_not_touch_the_db() -> None:
    assert ingredients.find(None, "   ") == []  # type: ignore[arg-type]


@pytest.fixture
def conn() -> Iterator[psycopg.Connection[Any]]:
    with psycopg.connect(OWNER_URL, row_factory=dict_row) as connection:
        with connection.transaction(force_rollback=True):
            _seed(connection)
            yield connection


def _seed(conn: psycopg.Connection[Any]) -> None:
    source = conn.execute(
        "INSERT INTO data_source (source_code, name, provider, source_kind)"
        " VALUES ('test-tl02', 't', 't', 'mock') RETURNING data_source_id"
    ).fetchone()["data_source_id"]
    run = conn.execute(
        "INSERT INTO pipeline_run (batch_id, dataset_code, stage)"
        " VALUES (gen_random_uuid(), 'test-tl02', 'load') RETURNING pipeline_run_id"
    ).fetchone()["pipeline_run_id"]
    file = conn.execute(
        "INSERT INTO source_file (data_source_id, source_key, storage_uri)"
        " VALUES (%s, 'test-tl02', 'test') RETURNING source_file_id",
        (source,),
    ).fetchone()["source_file_id"]
    for ingredient_id, name_ko, name_en in [
        ("FC-ING-900001", "시험 성분 가", "Test Alpha"),
        ("FC-ING-900002", "시험성분나", None),
    ]:
        conn.execute(
            "INSERT INTO ingredient (ingredient_id, name_ko, name_en, source_file_id,"
            " load_run_id) VALUES (%s, %s, %s, %s, %s)",
            (ingredient_id, name_ko, name_en, file, run),
        )
    for ingredient_id, alias in [
        ("FC-ING-900001", "겹치는 이름"),
        ("FC-ING-900002", "겹치는 이름"),
        ("FC-ING-900002", "Test Alpha"),
    ]:
        conn.execute(
            "INSERT INTO ingredient_alias (ingredient_id, alias, alias_key, lang,"
            " source_file_id, load_run_id) VALUES (%s, %s, %s, 'ko', %s, %s)",
            (ingredient_id, alias, norm(alias), file, run),
        )
    conn.execute(
        "UPDATE ingredient SET synonym_text = %s WHERE ingredient_id = 'FC-ING-900002'",
        ("섞인 이름 A\n둘째 줄 이름",),
    )
    conn.execute(
        "INSERT INTO ingredient_merge (old_ingredient_id, ingredient_id, merge_basis,"
        " load_run_id) VALUES ('FC-ING-900009', 'FC-ING-900001', 'manual', %s)",
        (run,),
    )


def found(conn: psycopg.Connection[Any], query: str) -> list[tuple[str, str]]:
    return [(m.ingredient_id, m.matched_by) for m in ingredients.find(conn, query)]


@needs_db
@pytest.mark.parametrize(
    ("query", "expected"),
    [
        ("fc-ing-900001", [("FC-ING-900001", "id")]),
        ("FC-ING-900009", [("FC-ING-900001", "merged_id")]),
        ("FC-ING-999999", []),
        ("시험성분가", [("FC-ING-900001", "name")]),
        ("겹치는이름", [("FC-ING-900001", "alias"), ("FC-ING-900002", "alias")]),
        ("test alpha", [("FC-ING-900001", "name"), ("FC-ING-900002", "alias")]),
        ("없는 성분", []),
        ("섞인이름a", [("FC-ING-900002", "alias")]),
        ("둘째 줄 이름", [("FC-ING-900002", "alias")]),
    ],
)
def test_search(conn: psycopg.Connection[Any], query: str, expected: list) -> None:
    assert found(conn, query) == expected
