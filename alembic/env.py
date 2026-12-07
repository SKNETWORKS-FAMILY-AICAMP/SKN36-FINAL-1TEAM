"""Alembic 실행 설정.

- DB 주소는 alembic.ini가 아니라 앱 설정(.env의 DATABASE_URL)에서 가져온다.
- 아래에서 도메인별 models.py를 import해야 autogenerate가 테이블을 찾는다.
"""

import asyncio
from logging.config import fileConfig

from sqlalchemy import pool
from sqlalchemy.engine import Connection
from sqlalchemy.ext.asyncio import create_async_engine

from alembic import context
from app.content import models as content_models  # noqa: F401
from app.core.config import get_settings
from app.core.db import Base
from app.platform import models as platform_models  # noqa: F401
from app.runs import models as runs_models  # noqa: F401
from app.security import models as security_models  # noqa: F401

config = context.config

if config.config_file_name is not None:
    fileConfig(config.config_file_name)

target_metadata = Base.metadata
database_url = get_settings().database_url


def run_migrations_offline() -> None:
    """DB에 접속하지 않고 SQL만 출력한다 (alembic upgrade --sql)."""
    context.configure(
        url=database_url,
        target_metadata=target_metadata,
        literal_binds=True,
        dialect_opts={"paramstyle": "named"},
    )

    with context.begin_transaction():
        context.run_migrations()


def do_run_migrations(connection: Connection) -> None:
    context.configure(connection=connection, target_metadata=target_metadata)

    with context.begin_transaction():
        context.run_migrations()


async def run_async_migrations() -> None:
    connectable = create_async_engine(database_url, poolclass=pool.NullPool)

    async with connectable.connect() as connection:
        await connection.run_sync(do_run_migrations)

    await connectable.dispose()


def run_migrations_online() -> None:
    """DB에 접속해서 마이그레이션을 적용한다."""
    asyncio.run(run_async_migrations())


if context.is_offline_mode():
    run_migrations_offline()
else:
    run_migrations_online()
