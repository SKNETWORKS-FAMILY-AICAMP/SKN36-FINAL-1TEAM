"""Postgres 연결. 모델은 Base를 상속하고, 라우터는 Depends(get_session)으로 세션을 받는다."""

from collections.abc import AsyncIterator

from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.orm import DeclarativeBase

from app.core.config import get_settings


class Base(DeclarativeBase):
    """모든 도메인의 SQLAlchemy 모델이 상속하는 공용 Base."""


# 엔진은 여기서 만들어지지만, 실제 접속은 첫 쿼리 때 일어난다.
engine = create_async_engine(get_settings().database_url, pool_pre_ping=True)
SessionLocal = async_sessionmaker(engine, expire_on_commit=False)


async def get_session() -> AsyncIterator[AsyncSession]:
    async with SessionLocal() as session:
        yield session
