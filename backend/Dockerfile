# 빌드 위치는 저장소 최상위 폴더다 (compose.yaml 참고).
FROM python:3.12-slim
COPY --from=ghcr.io/astral-sh/uv:0.12.2 /uv /bin/uv
ENV PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1 PATH="/opt/venv/bin:$PATH" UV_PROJECT_ENVIRONMENT=/opt/venv
WORKDIR /srv
COPY pyproject.toml uv.lock ./
# ML 패키지는 빼고 backend 그룹만 설치한다.
RUN uv sync --only-group backend --frozen --no-cache
COPY backend/ backend/
# sLLM 호출 코드. `import sllm`으로 쓰도록 ml 폴더를 import 경로에 넣는다.
COPY ml/sllm/ ml/sllm/
ENV PYTHONPATH=/srv/ml
USER nobody
CMD ["uvicorn", "backend.app.main:create_app", "--factory", "--host", "0.0.0.0", "--port", "8001"]
