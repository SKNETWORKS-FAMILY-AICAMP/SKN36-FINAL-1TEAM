"""연산 서버(FastAPI)를 부르는 유일한 통로."""

import logging

import httpx
from django.conf import settings

logger = logging.getLogger(__name__)


class AiServerError(Exception):
    pass


def run_ai(payload: dict) -> dict:
    try:
        response = httpx.post(
            f"{settings.AI_SERVER_URL}/internal/runs",
            json=payload,
            headers={"X-Internal-Key": settings.INTERNAL_API_KEY},
            timeout=httpx.Timeout(settings.AI_TIMEOUT_SECONDS, connect=5),
        )
        response.raise_for_status()
        return response.json()
    except (httpx.HTTPError, ValueError) as exc:
        # 질문 내용은 로그에 남기지 않는다.
        logger.error("AI 실행 실패 run_id=%s error=%s", payload["run_id"], type(exc).__name__)
        raise AiServerError from exc


def read_reference(path: str) -> dict:
    """성분·시장 같은 참조 자료를 조회한다."""
    try:
        response = httpx.get(
            f"{settings.AI_SERVER_URL}{path}",
            headers={"X-Internal-Key": settings.INTERNAL_API_KEY},
            timeout=settings.REFERENCE_TIMEOUT_SECONDS,
        )
        response.raise_for_status()
        return response.json()
    except (httpx.HTTPError, ValueError) as exc:
        logger.error("참조 자료 조회 실패 path=%s error=%s", path, type(exc).__name__)
        raise AiServerError from exc
