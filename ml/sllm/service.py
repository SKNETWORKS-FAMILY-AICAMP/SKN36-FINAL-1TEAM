"""sLLM 호출 모듈: 데이터 담당 JSON → prompt-v5 → 태스크별 어댑터(vLLM) → 검사 → 응답 6키.

    from sllm.service import acall_sllm, call_sllm
    body = await acall_sllm(req, deadline_sec=20.0)   # FastAPI(async)
    body = call_sllm(req)                              # 동기

req는 데이터 담당 함수가 만든 JSON 그대로다:
    {"task", "question",
     "context": {"project", "ingredient_candidates", "recent_ingredients"},
     "facts": {"items": [{"fact_id", "kind", "value", "source_ids"}]}}

흐름: dev2_adapter.adapt_request(검사 · 변환) → generate.run(prompt-v5 고정, 형식 복구 끔)
→ 태스크로 고른 어댑터 이름으로 OpenAI 호환 /chat/completions 호출 → 형식 · 인용 · 잘림 검사
→ schema.response 6키(task, text, data, model, mode, latency_ms) + 값이 있을 때만
adapter_version · prompt_version.

- 질문 이해(understand_question)는 fitch-understand, 성분 상담 · 조합 설명 · 실험 노트는
  fitch-explain 어댑터를 쓴다. 이름은 vLLM에 --lora-modules로 등록한 이름이다. 서버에 없는
  이름이면 vLLM 오류(remote_error)로 실패하고 기본 모델로 바꾸지 않는다.
- facts.items가 빈 목록이면 모델을 부르지 않고 data.status=insufficient_evidence와 태스크별
  정해진 문장을 돌려준다. facts 키가 없거나 null이면 invalid_request다.
- 모델 답이 형식 · 인용 · 잘림 검사에 걸리면 다시 생성하지 않고(greedy라 같은 답)
  data.status=held, data.hold_reason=검사 코드, text=정해진 문장을 돌려준다. 모델 글은 넣지 않는다.
- 입력 오류 · vLLM 오류 · 시간 초과는 schema.SllmError(code)를 낸다(code: invalid_request,
  input_too_long, remote_error, generate_failed, timeout).
- 제한 시간: 태스크 상한(질문 이해 10초 · 설명 30초)과 deadline_sec(부르는 쪽의 남은 시간) 중
  짧은 쪽. 기한은 요청을 받은 순간(acall은 스레드에 넘기기 전)부터 재고, 스레드 대기 · 동시 호출
  대기 · 모델 호출 · 검사가 같은 기한을 쓴다. urllib 제한은 소켓 단위라 기한을 조금 넘길 수
  있지만, 기한 뒤에 끝난 답은 정상 · 보류 모두 돌려주지 않고 timeout을 낸다.
- 키 · 질문 · 근거 글은 로그 · 예외 메시지에 넣지 않는다.
"""

from __future__ import annotations

import asyncio
import logging
import math
import os
import threading
import time
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from typing import Any

from sllm.backends import Deadline, RemoteBackend, RemoteConfig
from sllm.dev2_adapter import Adapted, adapt_request, load_product_types
from sllm.generate import run
from sllm.prompts import PROMPT_V5
from sllm.schema import (
    HELD,
    HELD_TEXT_EXPLAIN,
    HELD_TEXT_UNDERSTAND,
    HOLD_CODES,
    UNDERSTAND,
    SllmError,
    invalid,
    response,
)

SERVICE_VERSION = "sllm-service-v1"
PROMPT_VERSION = PROMPT_V5  # 학습 데이터(synth-v0.3)와 같은 프롬프트. 바꾸면 재학습이 필요하다
EXPLAIN = "explain"  # 성분 상담 · 조합 설명 · 실험 노트가 함께 쓰는 어댑터 묶음

UNDERSTAND_MODEL = "fitch-understand"
EXPLAIN_MODEL = "fitch-explain"
UNDERSTAND_TIMEOUT_SEC = 10.0
EXPLAIN_TIMEOUT_SEC = 30.0
MAX_CONCURRENCY = 4  # 프로세스당 동시에 vLLM을 부르는 수. 성분 2개 동시 요청보다 크게
CALLER_GRACE_SEC = 0.5  # acall이 기한 뒤에 더 기다리는 시간(스레드가 timeout을 내고 끝날 여유)

# 환경 변수 이름(값은 코드 · 문서 · 테스트에 넣지 않는다)
ENV_BASE_URL = "SLLM_BASE_URL"  # /v1까지 포함
ENV_API_KEY = "SLLM_API_KEY"
ENV_UNDERSTAND_ADAPTER_VERSION = "SLLM_UNDERSTAND_ADAPTER_VERSION"
ENV_EXPLAIN_ADAPTER_VERSION = "SLLM_EXPLAIN_ADAPTER_VERSION"
ENV_UNDERSTAND_MODEL = "SLLM_UNDERSTAND_MODEL"
ENV_EXPLAIN_MODEL = "SLLM_EXPLAIN_MODEL"
ENV_UNDERSTAND_TIMEOUT_SEC = "SLLM_UNDERSTAND_TIMEOUT_SEC"
ENV_EXPLAIN_TIMEOUT_SEC = "SLLM_EXPLAIN_TIMEOUT_SEC"
REQUIRED_ENV = (
    ENV_BASE_URL,
    ENV_API_KEY,
    ENV_UNDERSTAND_ADAPTER_VERSION,
    ENV_EXPLAIN_ADAPTER_VERSION,
)

log = logging.getLogger(__name__)


@dataclass(frozen=True)
class Route:
    """어댑터 하나: vLLM에 등록한 이름, 배포한 어댑터 버전, 태스크 상한(초)."""

    model: str
    adapter_version: str
    timeout_sec: float


@dataclass(frozen=True)
class ServiceConfig:
    base_url: str
    api_key: str = field(repr=False)  # 키가 repr · 로그에 찍히지 않게
    understand: Route
    explain: Route

    @classmethod
    def from_env(cls, env: Mapping[str, str] | None = None) -> ServiceConfig:
        """환경 변수에서 읽는다. 빠진 값은 이름만 알린다(값은 메시지에 넣지 않는다)."""
        env = os.environ if env is None else env
        missing = [name for name in REQUIRED_ENV if not env.get(name, "").strip()]
        if missing:
            raise ValueError(f"sLLM 환경 변수가 필요합니다: {', '.join(missing)}")
        return cls(
            base_url=env[ENV_BASE_URL].strip().rstrip("/"),
            api_key=env[ENV_API_KEY].strip(),
            understand=Route(
                model=env.get(ENV_UNDERSTAND_MODEL, "").strip() or UNDERSTAND_MODEL,
                adapter_version=env[ENV_UNDERSTAND_ADAPTER_VERSION].strip(),
                timeout_sec=_seconds(env, ENV_UNDERSTAND_TIMEOUT_SEC, UNDERSTAND_TIMEOUT_SEC),
            ),
            explain=Route(
                model=env.get(ENV_EXPLAIN_MODEL, "").strip() or EXPLAIN_MODEL,
                adapter_version=env[ENV_EXPLAIN_ADAPTER_VERSION].strip(),
                timeout_sec=_seconds(env, ENV_EXPLAIN_TIMEOUT_SEC, EXPLAIN_TIMEOUT_SEC),
            ),
        )

    def route(self, task: str) -> Route:
        return self.understand if task == UNDERSTAND else self.explain


def _seconds(env: Mapping[str, str], name: str, default: float) -> float:
    raw = env.get(name, "").strip()
    if not raw:
        return default
    try:
        value = float(raw)
    except ValueError:
        raise ValueError(f"{name}는 초 단위 숫자여야 합니다") from None
    if not math.isfinite(value) or value <= 0:
        raise ValueError(f"{name}는 0보다 큰 숫자여야 합니다")
    return value


class AdapterBackend(RemoteBackend):
    """학습한 어댑터 하나를 부르는 remote 백엔드. 어댑터마다 객체를 따로 둔다.

    요청마다 공용 설정(config.model)을 바꾸지 않으므로 동시 호출에서 모델 이름이 섞이지 않는다.
    """

    mode = "finetuned"

    def __init__(self, config: RemoteConfig, adapter_version: str, opener: Callable | None = None):
        super().__init__(config, opener)
        self.adapter_version = adapter_version


class SllmService:
    """어댑터 두 개(질문 이해 · 설명)와 동시 호출 제한을 가진 호출기. 스레드에서 같이 써도 된다."""

    def __init__(
        self,
        config: ServiceConfig,
        *,
        opener: Callable | None = None,
        max_concurrency: int = MAX_CONCURRENCY,
        clock: Callable[[], float] = time.monotonic,
    ):
        if max_concurrency < 1:
            raise ValueError("max_concurrency는 1 이상이어야 합니다")
        self.config = config
        self.clock = clock
        self._slots = threading.BoundedSemaphore(max_concurrency)
        self._types = load_product_types()  # 요청마다 파일을 읽지 않게 한 번만 읽는다
        self._backends = {
            UNDERSTAND: self._backend(config.understand, opener),
            EXPLAIN: self._backend(config.explain, opener),
        }

    def _backend(self, route: Route, opener: Callable | None) -> AdapterBackend:
        remote = RemoteConfig(
            base_url=self.config.base_url,
            model=route.model,
            api_key=self.config.api_key,
            timeout=route.timeout_sec,
            send_template_kwargs=True,  # vLLM: Qwen3 thinking 끄기(학습 때와 같은 템플릿)
        )
        return AdapterBackend(remote, route.adapter_version, opener)

    def backend(self, task: str) -> AdapterBackend:
        return self._backends[UNDERSTAND if task == UNDERSTAND else EXPLAIN]

    def call(self, req: Any, deadline_sec: float | None = None) -> dict[str, Any]:
        """요청 하나를 처리해 응답 dict를 돌려준다. 실패는 SllmError."""
        adapted, route, deadline = self._prepare(req, deadline_sec)
        return self._execute(adapted, route, deadline)

    async def acall(self, req: Any, deadline_sec: float | None = None) -> dict[str, Any]:
        """call의 async판. 기한은 여기(스레드에 넘기기 전)에서 정해 스레드 대기 시간도 포함한다.

        부르는 쪽은 기한 + CALLER_GRACE_SEC까지만 기다린다. 기다림을 멈춰도 이미 시작한
        스레드는 끝날 때까지 돈다(그 결과는 버린다. 동시 호출 자리는 끝날 때 돌려준다).
        """
        adapted, route, deadline = self._prepare(req, deadline_sec)
        wait = max(0.0, deadline.remaining()) + CALLER_GRACE_SEC
        try:
            return await asyncio.wait_for(
                asyncio.to_thread(self._execute, adapted, route, deadline), wait
            )
        except TimeoutError:
            raise SllmError("timeout", "제한 시간을 넘었습니다") from None

    def _prepare(self, req: Any, deadline_sec: float | None) -> tuple[Adapted, Route, Deadline]:
        """입력 검사 · 변환과 기한 정하기. 모델은 부르지 않는다."""
        start = self.clock()
        adapted = adapt_request(req, self._types)
        for warning in adapted.warnings:  # 경고에는 요청에서 받은 값이 들어가지 않는다
            log.warning("sllm 입력 경고(%s): %s", adapted.task, warning)
        route = self.config.route(adapted.task)
        limit = _limit(route.timeout_sec, deadline_sec)
        deadline = Deadline(limit, self.clock)
        deadline.end = start + limit  # 입력 검사에 쓴 시간도 기한에 넣는다
        return adapted, route, deadline

    def _execute(self, adapted: Adapted, route: Route, deadline: Deadline) -> dict[str, Any]:
        if deadline.expired():  # 스레드를 기다리는 동안 기한이 지났으면 모델을 부르지 않는다
            raise SllmError("timeout", "남은 시간이 없습니다")
        if not self._slots.acquire(timeout=max(0.0, deadline.remaining())):
            raise SllmError("timeout", "동시 호출 대기 시간 초과")
        try:
            rec = run(
                adapted.task,
                adapted.question,
                context=adapted.context,
                facts={"items": adapted.facts},  # run은 {"items": [...]} 모양을 받는다
                backend=self.backend(adapted.task),
                prompt_version=PROMPT_VERSION,
                as_of_date=adapted.as_of_date,
                repair=False,  # 검사에 걸리면 다시 부르지 않고 보류한다
                deadline=deadline,
            )
        except SllmError as err:
            if err.code not in HOLD_CODES:
                raise
            if deadline.expired():  # 기한 뒤에 끝난 검사 실패는 보류가 아니라 시간 초과다
                raise SllmError("timeout", "제한 시간을 넘었습니다") from None
            return held_response(adapted.task, err, route)
        finally:
            self._slots.release()
        return rec.response


def _limit(task_sec: float, deadline_sec: float | None) -> float:
    if deadline_sec is None:
        return task_sec
    if isinstance(deadline_sec, bool) or not isinstance(deadline_sec, (int, float)):
        raise invalid("deadline_sec는 초 단위 숫자여야 합니다")
    if not math.isfinite(deadline_sec):
        raise invalid("deadline_sec는 유한한 숫자여야 합니다")
    return min(task_sec, float(deadline_sec))


def held_response(task: str, err: SllmError, route: Route) -> dict[str, Any]:
    """검사에 걸린 답 → 보류 응답. 모델 글(err.run.raw_text)은 넣지 않는다."""
    rec = err.run
    data: dict[str, Any] = {"status": HELD, "hold_reason": err.code}
    if task != UNDERSTAND:
        data = {"status": HELD, "used_fact_ids": [], "hold_reason": err.code}
    return response(
        task,
        HELD_TEXT_UNDERSTAND if task == UNDERSTAND else HELD_TEXT_EXPLAIN,
        data,
        (rec.model if rec is not None else None) or route.model,
        "finetuned",
        rec.latency_ms if rec is not None and rec.latency_ms is not None else 0,
        adapter_version=route.adapter_version,
        prompt_version=PROMPT_VERSION,  # 모델을 부른 뒤에만 보류가 생긴다
    )


_default: SllmService | None = None
_default_lock = threading.Lock()


def default_service() -> SllmService:
    """환경 변수로 만든 호출기 하나(처음 부를 때 만든다).

    서버 시작 때 한 번 불러 두면 환경 변수 빠짐을 첫 요청 전에 알 수 있다.
    """
    global _default
    with _default_lock:
        if _default is None:
            _default = SllmService(ServiceConfig.from_env())
        return _default


def call_sllm(req: Any, deadline_sec: float | None = None) -> dict[str, Any]:
    return default_service().call(req, deadline_sec)


async def acall_sllm(req: Any, deadline_sec: float | None = None) -> dict[str, Any]:
    return await default_service().acall(req, deadline_sec)
