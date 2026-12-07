"""FastAPI 앱 진입점. 도메인 라우터 4개를 /api 아래에 등록한다."""

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI

from app.content.router import router as content_router
from app.core.db import engine
from app.core.health import router as health_router
from app.core.redis import redis_client
from app.platform.router import router as platform_router
from app.runs.router import router as runs_router
from app.security.router import router as security_router


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    yield
    # 서버가 꺼질 때 열려 있던 연결을 정리한다.
    await redis_client.aclose()
    await engine.dispose()


def create_app() -> FastAPI:
    app = FastAPI(title="뷰티 크리에이터 AI 오피스", lifespan=lifespan)

    app.include_router(health_router)
    for domain_router in (runs_router, content_router, security_router, platform_router):
        app.include_router(domain_router, prefix="/api")

    return app


app = create_app()
