"""공용 테스트 준비물.

실제 Postgres·Redis 없이 테스트가 돌도록, 메모리 SQLite와 fakeredis로 바꿔 끼운다.
"""

from collections.abc import AsyncIterator

import pytest
from fakeredis import FakeAsyncRedis
from httpx import ASGITransport, AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from app.core.db import get_session
from app.core.redis import get_redis
from app.main import create_app


@pytest.fixture
async def app():
    engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    session_factory = async_sessionmaker(engine, expire_on_commit=False)
    fake_redis = FakeAsyncRedis(decode_responses=True)

    async def override_get_session() -> AsyncIterator[AsyncSession]:
        async with session_factory() as session:
            yield session

    async def override_get_redis() -> FakeAsyncRedis:
        return fake_redis

    application = create_app()
    application.dependency_overrides[get_session] = override_get_session
    application.dependency_overrides[get_redis] = override_get_redis

    yield application

    await fake_redis.aclose()
    await engine.dispose()


@pytest.fixture
async def client(app) -> AsyncIterator[AsyncClient]:
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as http_client:
        yield http_client
