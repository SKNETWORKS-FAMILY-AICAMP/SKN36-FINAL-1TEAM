"""논문 카드 읽기. DB 테스트는 로컬 시험용 DB가 있을 때만 돌고 넣은 행은 되돌린다."""

import os
from collections.abc import Iterator
from typing import Any

import psycopg
import pytest
from psycopg.rows import dict_row

from backend.app.ai.retrieval import cards
from backend.app.core import database

# 표를 만든 계정의 주소. 로컬 시험용 DB만 쓴다.
OWNER_URL = os.environ.get("FITCH_TEST_OWNER_URL", "")
needs_db = pytest.mark.skipif(not OWNER_URL, reason="FITCH_TEST_OWNER_URL이 없음")

INGREDIENT = "FC-ING-900001"


def test_no_ingredient_does_not_touch_the_db(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv(database.URL_NAME, raising=False)
    assert cards.load_cards([]) == []


def test_unreachable_db_is_not_an_empty_list(monkeypatch: pytest.MonkeyPatch) -> None:
    def broken():
        raise psycopg.OperationalError("down")

    monkeypatch.setattr(cards, "reference_db", broken)
    with pytest.raises(cards.CardsUnavailable):
        cards.load_cards([INGREDIENT])


@pytest.fixture
def conn() -> Iterator[psycopg.Connection[Any]]:
    with psycopg.connect(OWNER_URL, row_factory=dict_row) as connection:
        with connection.transaction(force_rollback=True):
            _seed(connection)
            yield connection


def _seed(conn: psycopg.Connection[Any]) -> None:
    source = conn.execute(
        "INSERT INTO data_source (source_code, name, provider, source_kind)"
        " VALUES ('test-card', 't', 't', 'mock') RETURNING data_source_id"
    ).fetchone()["data_source_id"]
    run = conn.execute(
        "INSERT INTO pipeline_run (batch_id, dataset_code, stage)"
        " VALUES (gen_random_uuid(), 'test-card', 'load') RETURNING pipeline_run_id"
    ).fetchone()["pipeline_run_id"]
    file = conn.execute(
        "INSERT INTO source_file (data_source_id, source_key, storage_uri)"
        " VALUES (%s, 'test-card', 'test') RETURNING source_file_id",
        (source,),
    ).fetchone()["source_file_id"]
    conn.execute(
        "INSERT INTO ingredient (ingredient_id, name_ko, source_file_id, load_run_id)"
        " VALUES (%s, '시험 성분', %s, %s)",
        (INGREDIENT, file, run),
    )
    for paper_id, doi, status in [
        ("90001", "10.1/x", "auto"),
        ("90002", None, "auto"),
        ("90003", None, "retracted"),
    ]:
        conn.execute(
            "INSERT INTO paper (paper_id, epmc_source, pub_year, title, doi, abstract_sha256,"
            " review_status, source_file_id, load_run_id)"
            " VALUES (%s, 'MED', 2020, 'Study', %s, repeat('0', 64), %s, %s, %s)",
            (paper_id, doi, status, file, run),
        )
        conn.execute(
            "INSERT INTO paper_chunk (paper_id, chunk_no, label, text_ko, text_en,"
            " source_sha256, load_run_id)"
            " VALUES (%s, 0, 'abstract', '가', 'a', repeat('0', 64), %s)",
            (paper_id, run),
        )
        conn.execute(
            "INSERT INTO paper_card (card_no, paper_id, chunk_no, ingredient_id, ingredient_name,"
            " subject, dose, duration, result, direction, effects, reviewed_by, reviewed_on,"
            " load_run_id) VALUES (%s, %s, 0, %s, '시험 성분', '사람', '1%%', '8주', '감소',"
            " '좋아짐', ARRAY['주름'], 'AI', '2027-01-01', %s)",
            (f"{paper_id}-1", paper_id, INGREDIENT, run),
        )


@needs_db
def test_reads_cards_with_the_paper_to_show(conn: psycopg.Connection[Any]) -> None:
    found = cards.read_cards(conn, [INGREDIENT])

    # 철회 논문의 카드는 빠진다.
    assert [card["card_no"] for card in found] == ["90001-1", "90002-1"]
    assert (found[0]["title"], found[0]["year"], found[0]["effects"]) == ("Study", 2020, ["주름"])
    assert [card["url"] for card in found] == [
        "https://doi.org/10.1/x",
        "https://europepmc.org/article/MED/90002",
    ]
    assert cards.read_cards(conn, ["FC-ING-999999"]) == []


@needs_db
def test_reads_cards_by_effect(conn: psycopg.Connection[Any]) -> None:
    found = cards.read_effect_cards(conn, ["보습", "주름"])

    assert [card["card_no"] for card in found] == ["90001-1", "90002-1"]
    assert cards.read_effect_cards(conn, ["미백"]) == []
