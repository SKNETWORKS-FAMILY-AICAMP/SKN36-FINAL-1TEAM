FROM python:3.12-slim

# uv(패키지 관리 도구)를 공식 이미지에서 복사해 온다.
COPY --from=ghcr.io/astral-sh/uv:0.12.2 /uv /uvx /bin/

# 가상환경을 /opt/venv 에 둔다. 개발 중 소스 폴더를 덮어씌워도(volume) 지워지지 않게 하기 위해서다.
ENV UV_PROJECT_ENVIRONMENT=/opt/venv \
    UV_COMPILE_BYTECODE=1 \
    UV_LINK_MODE=copy \
    PATH="/opt/venv/bin:$PATH" \
    PYTHONUNBUFFERED=1

WORKDIR /app

# 의존성 목록만 먼저 복사해 설치한다. 코드만 바뀌면 이 단계는 다시 실행되지 않는다(빌드가 빨라진다).
COPY pyproject.toml uv.lock ./
RUN uv sync --frozen --no-dev --no-install-project

COPY alembic.ini ./
COPY alembic ./alembic
COPY app ./app

# root 가 아닌 일반 사용자로 실행한다.
RUN useradd --create-home appuser
USER appuser

EXPOSE 8000
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000"]
