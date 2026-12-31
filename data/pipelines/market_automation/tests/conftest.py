import os

import pytest

from data.pipelines.market_automation import client
from data.pipelines.market_automation.tests.fakes import TEST_DB, FakeApi


@pytest.fixture
def api():
    return FakeApi()


@pytest.fixture(autouse=True)
def waits(monkeypatch):
    """기다리지 않고 기다린 시간만 적는다."""
    found = []
    monkeypatch.setattr(client.time, "sleep", found.append)
    return found


@pytest.fixture
def conn():
    """시험 전용 DB. 이름을 따로 준 환경변수만 보므로 운영 DB 에서는 돌지 않는다."""
    url = os.environ.get(TEST_DB)
    if not url:
        pytest.skip(f"{TEST_DB} 없음")
    if not any(host in url for host in ("127.0.0.1", "localhost")) or ":15432" in url:
        pytest.fail("시험은 로컬 시험 DB 에서만 실행합니다")
    from data.pipelines.market_loading import db

    with db.connect(url, attempts=1) as connection:
        yield connection
