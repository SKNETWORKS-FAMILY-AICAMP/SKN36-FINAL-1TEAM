# 빌드 위치는 저장소 최상위 폴더다 (compose.yaml 참고).
FROM python:3.12-slim
COPY --from=ghcr.io/astral-sh/uv:0.12.2 /uv /bin/uv
ENV PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1 PATH="/opt/venv/bin:$PATH" UV_PROJECT_ENVIRONMENT=/opt/venv
WORKDIR /srv
COPY pyproject.toml uv.lock ./
# ML 패키지는 빼고 backend 그룹만 설치한다.
RUN uv sync --only-group backend --frozen --no-cache
COPY backend/ backend/
COPY data/fixtures/ data/fixtures/
USER nobody
CMD ["uvicorn", "backend.app.main:create_app", "--factory", "--host", "0.0.0.0", "--port", "8001"]
