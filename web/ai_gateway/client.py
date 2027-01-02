"""연산 서버(FastAPI)를 부르는 유일한 통로."""

import logging

import httpx
from django.conf import settings

logger = logging.getLogger(__name__)


class AiServerError(Exception):
    pass


def _call(method: str, path: str, *, timeout: float, **kwargs) -> dict:
    try:
        response = httpx.request(
            method,
            f"{settings.AI_SERVER_URL}{path}",
            headers={"X-Internal-Key": settings.INTERNAL_API_KEY},
            timeout=httpx.Timeout(timeout, connect=5),
            **kwargs,
        )
        response.raise_for_status()
        return response.json()
    except (httpx.HTTPError, ValueError) as exc:
        code = exc.response.status_code if isinstance(exc, httpx.HTTPStatusError) else "-"
        # 질문 내용은 로그에 남기지 않는다.
        logger.error("연산 서버 오류 path=%s status=%s error=%s", path, code, type(exc).__name__)
        raise AiServerError(f"{type(exc).__name__} status={code}") from exc


def run_ai(payload: dict) -> dict:
    return _call("POST", "/internal/runs", json=payload, timeout=settings.AI_TIMEOUT_SECONDS)


def compare_experiments(
    snapshot_a: dict,
    snapshot_b: dict,
    *,
    eval_total_a: int,
    positive_a: int,
    eval_total_b: int,
    positive_b: int,
) -> dict:
    """A/B 비교 계산. 저장하지 않는다. 모양: docs/api/experiment-compare-v1.md"""
    payload = {
        "snapshot_a": snapshot_a,
        "snapshot_b": snapshot_b,
        "eval_total_a": eval_total_a,
        "positive_a": positive_a,
        "eval_total_b": eval_total_b,
        "positive_b": positive_b,
    }
    return _call("POST", "/internal/experiments/compare", json=payload, timeout=10)


def check_regulations(country: str | None, ingredient_ids: list[str]) -> dict:
    """성분별 규제 판정. 모양: docs/api/regulation-check-v1.md"""
    params = {"country": country, "ingredient_id": ingredient_ids}
    return _call("GET", "/internal/regulations", params=params, timeout=10)


def read_status() -> dict:
    """연결과 내부 키가 맞는지, 데이터 기능이 준비됐는지 확인한다."""
    return _call("GET", "/internal/status", timeout=5)
