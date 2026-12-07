import pytest

from app.core.db import get_session
from app.core.redis import get_redis


async def test_health_returns_ok(client):
    response = await client.get("/health")

    assert response.status_code == 200
    assert response.json() == {"status": "ok"}


async def test_ready_reports_ok_when_db_and_redis_respond(client):
    response = await client.get("/health/ready")

    assert response.status_code == 200
    assert response.json() == {"status": "ok", "postgres": "ok", "redis": "ok"}


async def test_ready_returns_503_when_db_and_redis_fail(app, client):
    class BrokenSession:
        async def execute(self, *args, **kwargs):
            raise ConnectionError("db down")

    class BrokenRedis:
        async def ping(self):
            raise ConnectionError("redis down")

    async def broken_session():
        yield BrokenSession()

    async def broken_redis():
        return BrokenRedis()

    app.dependency_overrides[get_session] = broken_session
    app.dependency_overrides[get_redis] = broken_redis

    response = await client.get("/health/ready")

    assert response.status_code == 503
    assert response.json() == {"status": "error", "postgres": "error", "redis": "error"}


@pytest.mark.parametrize("domain", ["runs", "content", "security", "platform"])
async def test_domain_router_is_registered(client, domain):
    response = await client.get(f"/api/{domain}/ping")

    assert response.status_code == 200
    assert response.json() == {"domain": domain}
