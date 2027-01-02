"""DB 없이 도는 테스트와, 시험용 PostgreSQL이 있을 때만 도는 테스트."""

import os
from collections.abc import Iterator

import psycopg
import pytest
from fastapi.testclient import TestClient

from backend.app.core import database
from backend.app.main import create_app

KEY = "test-internal-key"
# 마이그레이션한 로컬 DB에 reader_app으로 접속하는 주소. 읽기만 한다.
TEST_URL = os.environ.get("FITCH_TEST_READER_URL", "")
needs_db = pytest.mark.skipif(not TEST_URL, reason="FITCH_TEST_READER_URL이 없음")


@pytest.fixture(autouse=True)
def clean_pool(monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    monkeypatch.delenv(database.URL_NAME, raising=False)
    yield
    database.close_reference_db()


def test_not_ready_without_url() -> None:
    assert database.data_ready() is False
    with pytest.raises(psycopg.OperationalError), database.reference_db():
        pass


def test_server_starts_and_reports_not_ready_when_db_is_down(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    monkeypatch.setenv("INTERNAL_API_KEY", KEY)
    monkeypatch.setenv(database.URL_NAME, "postgresql://reader:secret-pw@127.0.0.1:1/fitch")
    monkeypatch.setattr(database, "WAIT_SECONDS", 1)
    with TestClient(create_app()) as client:
        assert client.get("/health").status_code == 200
        response = client.get("/internal/status", headers={"X-Internal-Key": KEY})
    assert response.json() == {"status": "ok", "data_ready": False}
    assert "참조 DB를 읽지 못했습니다" in caplog.text
    assert "secret-pw" not in caplog.text


@needs_db
def test_reads_dict_rows(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv(database.URL_NAME, TEST_URL)
    with database.reference_db() as conn:
        row = conn.execute("SELECT count(*) AS n FROM country").fetchone()
    assert row == {"n": 15}


@needs_db
@pytest.mark.parametrize("sql", ["DELETE FROM country", "SELECT * FROM users"])
def test_cannot_write_or_read_members(monkeypatch: pytest.MonkeyPatch, sql: str) -> None:
    monkeypatch.setenv(database.URL_NAME, TEST_URL)
    with pytest.raises(psycopg.Error), database.reference_db() as conn:
        conn.execute(sql)
