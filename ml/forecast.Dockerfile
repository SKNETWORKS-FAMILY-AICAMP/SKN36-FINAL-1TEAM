# 수출 예측 시험 실행 · 저장용 일회성 컨테이너 (#230). 실행 방법은 ml/README.md 'EC2 실행'.
# 빌드 위치는 저장소 최상위 폴더다. 넣는 파일은 forecast.Dockerfile.dockerignore가 정한다.
#   docker build -f ml/forecast.Dockerfile --build-arg GIT_COMMIT="$(git rev-parse HEAD)" \
#       -t fitch-ml-forecast:<커밋 7자리> .
# 키 · 비밀번호는 이미지에 넣지 않는다. 비밀번호는 실행할 때 PGPASSWORD 환경변수로만 받는다.
FROM python:3.12-slim
COPY --from=ghcr.io/astral-sh/uv:0.12.2 /uv /bin/uv
ENV PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1 \
    UV_PROJECT_ENVIRONMENT=/opt/venv PATH="/opt/venv/bin:$PATH" PYTHONPATH=/srv/ml
# git이 없으므로 실행 기록의 code_version은 빌드 때 넣은 커밋을 쓴다. 없거나 형식이 틀리면 빌드를 멈춘다.
ARG GIT_COMMIT
RUN echo "$GIT_COMMIT" | grep -Eqx '[0-9a-f]{40}' \
    || { echo "GIT_COMMIT에 40자 커밋 해시를 넣어 빌드하세요" >&2; exit 1; }
WORKDIR /srv
COPY pyproject.toml uv.lock ./
# 프로젝트 기본 의존성(CatBoost · LightGBM 등)은 빼고 저장에 필요한 그룹만 설치한다.
RUN uv sync --only-group forecast-write --frozen --no-cache
COPY ml/export_forecast/ ml/export_forecast/
ENV FITCH_CODE_VERSION=$GIT_COMMIT
# 고정 번호의 일반 사용자. 결과 폴더(서버 쪽)는 이 번호가 쓸 수 있어야 한다.
RUN groupadd --gid 10001 forecast && useradd --uid 10001 --gid 10001 --no-create-home forecast
USER 10001:10001
WORKDIR /srv/ml
