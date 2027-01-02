"""연산 서버. 켤 때 DB, 외부 서버, AI 모델에 연결하지 않는다."""

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI

from backend.app.api.experiments import router as experiments_router
from backend.app.api.internal import router as internal_router
from backend.app.api.manufacturers import router as manufacturers_router
from backend.app.api.market import router as market_router
from backend.app.api.regulations import router as regulations_router
from backend.app.core.database import close_reference_db


@asynccontextmanager
async def lifespan(_: FastAPI) -> AsyncIterator[None]:
    yield
    close_reference_db()


def create_app() -> FastAPI:
    app = FastAPI(title="FIT:CH 연산 서버", lifespan=lifespan)
    app.include_router(internal_router)
    app.include_router(market_router)
    app.include_router(manufacturers_router)
    app.include_router(experiments_router)
    app.include_router(regulations_router)

    @app.get("/health", tags=["상태"])
    async def health() -> dict[str, str]:
        """서버가 켜져 있는지만 알린다. 데이터 기능의 준비 여부는 /internal/status에 있다."""
        return {"status": "ok"}

    return app
