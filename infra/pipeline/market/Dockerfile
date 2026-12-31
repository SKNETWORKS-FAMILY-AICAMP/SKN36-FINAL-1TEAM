# 시장 데이터 파이프라인. 실행할 때만 켜지고 끝나면 지워진다.
FROM python:3.12-slim
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PYTHONIOENCODING=utf-8
WORKDIR /app
COPY infra/pipeline/market/requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY data/pipelines/market_preprocessing data/pipelines/market_preprocessing
COPY data/pipelines/market_loading data/pipelines/market_loading
COPY data/pipelines/market_automation data/pipelines/market_automation
USER 10001
ENTRYPOINT ["python", "-m", "data.pipelines.market_automation"]
