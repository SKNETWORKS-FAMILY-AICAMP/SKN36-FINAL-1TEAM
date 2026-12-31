# 성분·규제 파이프라인. 실행할 때만 켜지고 끝나면 지워진다.
FROM python:3.12-slim
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PYTHONIOENCODING=utf-8
WORKDIR /app
COPY infra/pipeline/ingredient/requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY data/pipelines/ingredient_preprocessing data/pipelines/ingredient_preprocessing
COPY data/pipelines/ingredient_loading data/pipelines/ingredient_loading
COPY data/pipelines/ingredient_automation data/pipelines/ingredient_automation
USER 10001
ENTRYPOINT ["python", "-m", "data.pipelines.ingredient_automation"]
