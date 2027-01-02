"""규제 판정(TL-04). DB 테스트는 성분과 규제를 적재한 로컬 DB에 reader_app으로 접속할 때만 돈다."""

import os
from collections.abc import Iterator
from contextlib import contextmanager
from typing import Any

import psycopg
import pytest
from fastapi.testclient import TestClient

from backend.app.api import regulations
from backend.app.core import database
from backend.app.domains.regulations import check
from backend.app.main import create_app

KEY = "test-internal-key"
HEADERS = {"X-Internal-Key": KEY}
TEST_URL = os.environ.get("FITCH_TEST_READER_URL", "")
needs_db = pytest.mark.skipif(not TEST_URL, reason="FITCH_TEST_READER_URL이 없음")
PATH = "/internal/regulations"
NO_SUCH = "FC-ING-999999"


def clause(list_type: str, unclear: bool = False, conditions: bool = False) -> dict[str, Any]:
    return {
        "list_type": list_type,
        "needs_verification": unclear,
        "has_conditions": conditions,
    }


@pytest.mark.parametrize(
    ("clauses", "expected"),
    [
        ([clause("banned")], "prohibited"),
        ([clause("banned"), clause("banned")], "prohibited"),
        ([clause("banned", unclear=True)], "needs_verification"),
        ([clause("banned"), clause("banned", unclear=True)], "needs_verification"),
        ([clause("banned"), clause("restricted")], "needs_verification"),
        ([clause("banned"), clause("allowed_list")], "needs_verification"),
        ([clause("restricted")], "restricted"),
        ([clause("restricted"), clause("allowed_list")], "restricted"),
        ([clause("restricted", unclear=True)], "needs_verification"),
        ([clause("allowed_list")], "allowed"),
    ],
)
def test_decision(clauses: list[dict[str, Any]], expected: str) -> None:
    decision, reasons = check.decide(clauses)
    assert decision == expected
    # 금지가 아니면 한도를 비교하지 않았다고 꼭 알린다.
    assert (check.LIMIT_NOT_CHECKED in reasons) == (decision != "prohibited")


def test_no_clause_is_not_allowed() -> None:
    assert check.decide([]) == ("needs_verification", [check.NO_CLAUSE])


def test_extra_conditions_are_mentioned() -> None:
    _, reasons = check.decide([clause("restricted", conditions=True)])
    assert check.MORE_CONDITIONS in reasons


@pytest.fixture
def client(monkeypatch: pytest.MonkeyPatch) -> Iterator[TestClient]:
    monkeypatch.setenv("INTERNAL_API_KEY", KEY)
    monkeypatch.setenv(database.URL_NAME, TEST_URL)
    database.close_reference_db()
    yield TestClient(create_app())
    database.close_reference_db()


def test_needs_internal_key(client: TestClient) -> None:
    params = {"country": "US", "ingredient_id": NO_SUCH}
    assert client.get(PATH, params=params).status_code == 401


@pytest.mark.parametrize(
    "params",
    [
        {"country": "US"},
        {"ingredient_id": NO_SUCH},
        {"country": "usa", "ingredient_id": NO_SUCH},
        {"country": "US", "ingredient_id": "retinol"},
        {"country": "US", "ingredient_id": [NO_SUCH] * 101},
    ],
)
def test_rejects_malformed_request(client: TestClient, params: dict[str, Any]) -> None:
    assert client.get(PATH, params=params, headers=HEADERS).status_code == 422


def test_database_failure_is_503_without_secrets(
    client: TestClient, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    @contextmanager
    def broken() -> Iterator[Any]:
        raise psycopg.OperationalError("password=secret-pw")
        yield

    monkeypatch.setattr(regulations, "reference_db", broken)
    response = client.get(PATH, params={"country": "US", "ingredient_id": NO_SUCH}, headers=HEADERS)
    assert response.status_code == 503
    assert "secret-pw" not in response.text + caplog.text


def get(client: TestClient, country: str, *ids: str) -> dict[str, Any]:
    response = client.get(
        PATH, params={"country": country, "ingredient_id": list(ids)}, headers=HEADERS
    )
    assert response.status_code == 200, response.text
    return response.json()


def rows(sql: str, *args: Any) -> list[dict[str, Any]]:
    with database.reference_db() as conn:
        return conn.execute(sql, args).fetchall()


@needs_db
@pytest.mark.parametrize("country", ["US", "JP", "GB", "MX", "FR", "VN"])
def test_every_ingredient_follows_its_clauses(client: TestClient, country: str) -> None:
    """실제 자료 전체: 조항을 빠뜨리지 않고, 금지는 분명한 금지 조항만 있을 때만이다."""
    expected = {
        row["ingredient_id"]: row
        for row in rows(
            "SELECT ingredient_id, count(*) AS n,"
            " bool_and(list_type = 'banned' AND NOT needs_verification) AS banned"
            " FROM v_regulation_by_country WHERE country_code = %s GROUP BY ingredient_id",
            country,
        )
    }
    assert expected
    with database.reference_db() as conn:
        report = check.check_regulations(conn, country, [*expected][:500])
    for item in report.items:
        row = expected[item.ingredient_id]
        assert len(item.facts) == row["n"]
        assert (item.decision == "prohibited") == row["banned"]
        assert item.limit_exceeded is None
    known = {source.source_code for source in report.sources}
    assert {id for item in report.items for fact in item.facts for id in fact.source_ids} == known


@needs_db
def test_unknown_values_stay_in_the_answer(client: TestClient) -> None:
    free = rows(
        "SELECT ingredient_id FROM ingredient i WHERE NOT EXISTS"
        " (SELECT 1 FROM ingredient_regulation r WHERE r.ingredient_id = i.ingredient_id) LIMIT 1"
    )[0]["ingredient_id"]
    items = get(client, "US", NO_SUCH, free)["items"]
    assert [item["ingredient_id"] for item in items] == [NO_SUCH, free]
    assert [item["reasons"] for item in items] == [[check.NO_INGREDIENT], [check.NO_CLAUSE]]
    korea = get(client, "KR", free)["items"][0]
    assert (korea["decision"], korea["reasons"]) == ("needs_verification", [check.NO_COUNTRY])


@needs_db
def test_merged_number_uses_the_current_clauses(client: TestClient) -> None:
    merged = rows(
        "SELECT m.old_ingredient_id AS old, m.ingredient_id AS now, v.country_code"
        " FROM ingredient_merge m JOIN v_regulation_by_country v USING (ingredient_id) LIMIT 1"
    )
    if not merged:
        pytest.skip("규제가 있는 합쳐진 성분이 없음")
    old, now, country = merged[0].values()
    first, second = get(client, country, old, now)["items"]
    assert first["ingredient_id"] == old
    assert {**first, "ingredient_id": now} == second
