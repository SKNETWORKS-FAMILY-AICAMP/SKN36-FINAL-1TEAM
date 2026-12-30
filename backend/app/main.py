"""연산 서버. 켤 때 DB, 외부 서버, AI 모델에 연결하지 않는다."""

from fastapi import FastAPI

from backend.app.api.internal import router as internal_router


def create_app() -> FastAPI:
    app = FastAPI(title="FIT:CH 연산 서버")
    app.include_router(internal_router)

    @app.get("/health", tags=["상태"])
    async def health() -> dict[str, str]:
        """서버가 켜져 있는지만 알린다. 데이터 기능의 준비 여부는 /internal/status에 있다."""
        return {"status": "ok"}

    return app
