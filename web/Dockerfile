# 빌드 위치는 저장소 최상위 폴더다 (compose.yaml 참고).
FROM node:24-slim AS frontend
WORKDIR /frontend
COPY frontend/package*.json ./
RUN npm ci
COPY frontend/ ./
RUN npm run build

FROM python:3.12-slim AS base
ENV PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1
WORKDIR /app
COPY web/requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

FROM base AS production
COPY web/ ./
COPY --from=frontend /frontend/dist ./frontend_dist
RUN DJANGO_DEBUG=1 DJANGO_SECRET_KEY=build INTERNAL_API_KEY=build DATABASE_URL=sqlite:///:memory: \
    python manage.py collectstatic --noinput
USER nobody
CMD ["gunicorn", "config.wsgi", "--bind", "0.0.0.0:8000", "--workers", "2", "--threads", "8", "--timeout", "60", "--worker-tmp-dir", "/dev/shm", "--no-control-socket"]
