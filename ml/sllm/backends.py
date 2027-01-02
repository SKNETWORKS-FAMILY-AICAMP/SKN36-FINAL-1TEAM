"""모델 호출 백엔드 3가지.

- mock: 모델 없이 고정 답(mode=mock). 받은 후보·사실에 맞춘 답을 만들어 같은 검사를 통과한다.
  문장 답 앞에 "(목업)"을 붙인다. torch·transformers가 필요 없다.
- hf: 이 PC에서 transformers로 모델을 직접 불러 생성한다(개발·연결 시험용).
- remote: OpenAI 호환 /chat/completions 서버를 HTTP로 부른다. RunPod에 OpenAI 호환
  엔드포인트(vLLM 등)를 띄웠을 때 쓴다. 표준 라이브러리만 쓴다.

실제 백엔드가 실패해도 mock으로 바꾸지 않는다. 실패는 BackendError로 알린다.
mode: mock 백엔드는 "mock", 학습 전 모델은 "base". "finetuned"는 #036에서 실제 학습 모델·어댑터를
불러올 때만 쓴다(설정 문자열만 바꿔 표시하지 않는다).

종료 사유(finish_reason): "stop" 정상 종료, "length" 출력 토큰 상한 도달,
"time" 생성 시간 제한 도달, None 알 수 없음. stop이 아니면 완성된 답으로 쓰지 않는다.

기한(Deadline): service.py가 요청마다 만들어 generate(..., deadline=)로 넘긴다. hf는 잠금을 남은
시간만큼만 기다리고 max_time을 남은 시간으로 줄인다. remote는 소켓 timeout을 남은 시간으로
줄인다. 둘 다 협력적 제한이라 이미 시작한 계산이나 한 번의 소켓 대기를 강제로 끊지는 못한다
(hf max_time은 토큰 사이에서만 확인된다). 기한 뒤에 끝난 답은 generate.run이 돌려주지 않는다.
"""

from __future__ import annotations

import json
import math
import os
import threading
import time
import urllib.error
import urllib.request
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from sllm.schema import UNDERSTAND

EMPTY_OUTPUT = "empty_output"
GENERATE_FAILED = "generate_failed"
INPUT_TOO_LONG = "input_too_long"
LOAD_FAILED = "load_failed"
REMOTE_ERROR = "remote_error"
TIMEOUT = "timeout"


class BackendError(RuntimeError):
    """백엔드 실패. code는 schema의 오류 코드다. 메시지에 키·질문·사실을 넣지 않는다."""

    def __init__(self, code: str, detail: str = "", **timing: float | None):
        super().__init__(f"{code}: {detail}" if detail else code)
        self.code = code
        self.detail = detail
        self.timing = timing


@dataclass
class Generation:
    text: str
    finish_reason: str | None
    model: str
    revision: str | None  # None = 확인하지 못함
    load_sec: float | None = None  # hf만: 모델 불러오기 시간(이미 불러와 있으면 0)
    generate_sec: float | None = None  # hf만: 생성 시간
    request_sec: float | None = None  # remote만: 요청부터 응답까지(네트워크·대기 포함)


class Deadline:
    """요청 하나의 절대 기한. clock은 시험에서 가짜 시계로 바꾼다."""

    def __init__(self, seconds: float, clock: Callable[[], float] = time.monotonic):
        self.clock = clock
        self.seconds = seconds
        self.end = clock() + seconds

    def remaining(self) -> float:
        return self.end - self.clock()

    def expired(self) -> bool:
        return self.remaining() <= 0


def _acquire(lock: Any, deadline: Deadline | None, **timing: float | None) -> None:
    """잠금을 기한 안에서만 기다린다. 못 얻으면 timeout."""
    if deadline is None:
        lock.acquire()
        return
    if not lock.acquire(timeout=max(0.0, deadline.remaining())):
        raise BackendError(TIMEOUT, "잠금 대기 시간 초과", **timing)


# --- mock -----------------------------------------------------------------

MOCK_MODEL = "mock"
MOCK_CLARIFY = "(목업) 어느 나라에 낼 제품인가요?"


def mock_text(task: str, context: dict[str, Any], facts: list[dict[str, Any]]) -> str:
    """받은 후보·사실에 맞춘 고정 답. 실제 모델 답이 아니다."""
    if task == UNDERSTAND:
        country = context.get("project", {}).get("market_country") or None
        data = {
            "intent": "ingredient_info",
            "ingredient_ids": context.get("allowed_ids", [])[:1],
            "country": country,
            "concentrations": [],
            "needs_clarification": country is None,
            "clarifying_question": MOCK_CLARIFY if country is None else None,
        }
        return json.dumps(data, ensure_ascii=False)
    return f"(목업) 실제 모델 답이 아닙니다. [{facts[0]['fact_id']}]"


class MockBackend:
    name = "mock"
    mode = "mock"

    def generate(
        self,
        task: str,
        messages: list[dict[str, str]],
        context: dict[str, Any] | None = None,
        facts: list[dict[str, Any]] | None = None,
        *,
        deadline: Deadline | None = None,  # 목업은 기다리지 않으므로 쓰지 않는다
    ) -> Generation:
        return Generation(
            text=mock_text(task, context or {}, facts or []),
            finish_reason="stop",
            model=MOCK_MODEL,
            revision=None,
            load_sec=0.0,
            generate_sec=0.0,
        )


# --- hf (로컬 transformers) ----------------------------------------------

DEFAULT_MODEL = "Qwen/Qwen3-0.6B"
# 고정 revision: 2026-12-21 Hugging Face API에서 확인한 커밋(둘 다 Apache-2.0).
# 바꿀 때는 WORKLOG에 기록한다. 목록에 없는 모델은 revision을 직접 넘긴다.
REVISIONS: dict[str, str] = {
    "Qwen/Qwen3-0.6B": "c1899de289a04d12100db370d81485cdf75e47ca",
    "Qwen/Qwen3-4B": "1cfa9a7208912126459214e8b04321603b3df60c",
    # 2026-12-27 확인한 main 최신 커밋(마지막 수정 2025-07-26). 베이스 진단 8B 비교용
    "Qwen/Qwen3-8B": "b968826d9c46dd6066d109eabc6255188de91218",
}


def resolve_revision(model: str, revision: str | None = None) -> str:
    if revision:
        return revision
    if model not in REVISIONS:
        raise ValueError(f"{model}의 고정 revision이 없습니다. --revision으로 넘기세요")
    return REVISIONS[model]


@dataclass(frozen=True)
class HFConfig:
    model: str = DEFAULT_MODEL
    revision: str = REVISIONS[DEFAULT_MODEL]
    device: str = "cpu"
    dtype: str = "float32"
    max_input_tokens: int = 4096
    max_new_tokens: int = 512
    max_time: float = 300.0  # 보조 제한. 강제 종료가 아니다(smoke.py가 프로세스째 제한한다)
    seed: int = 42
    # 기본은 greedy(서비스 · 기록 기준). sampling을 주면 그 값으로 샘플링한다(베이스 진단의 작은
    # 비교용). 예: {"temperature": 0.7, "top_p": 0.8, "top_k": 20, "min_p": 0.0}(Qwen3 비사고 권장)
    sampling: tuple[tuple[str, float], ...] | None = None

    def __post_init__(self) -> None:
        if self.sampling is not None:
            check_sampling(self.sampling)

    @property
    def cache_key(self) -> tuple[str, str, str, str]:
        return (self.model, self.revision, self.device, self.dtype)

    @property
    def decoding(self) -> str:
        if self.sampling is None:
            return "greedy"
        return "sample(" + ", ".join(f"{k}={v}" for k, v in self.sampling) + f", seed={self.seed})"


SAMPLING_KEYS = {"temperature", "top_p", "top_k", "min_p"}


def check_sampling(sampling: tuple[tuple[str, Any], ...]) -> None:
    """키 · 값 검사. 이상하면 조용히 고치지 않고 ValueError."""
    try:
        keys = [k for k, _ in sampling]
    except (TypeError, ValueError):
        raise ValueError(f"sampling 모양이 이상합니다: {sampling}") from None
    bad = sorted(set(keys) - SAMPLING_KEYS)
    if bad or len(keys) != len(set(keys)) or "temperature" not in keys:
        raise ValueError(f"sampling 키가 이상합니다: {keys}")
    for key, value in sampling:
        if isinstance(value, bool) or not isinstance(value, (int, float)):
            raise ValueError(f"{key} 값은 숫자여야 합니다: {value!r}")
        if not math.isfinite(value):
            raise ValueError(f"{key} 값이 유한하지 않습니다: {value!r}")
        if key == "top_k" and (not isinstance(value, int) or value < 1):
            raise ValueError(f"top_k는 1 이상의 정수여야 합니다: {value!r}")
        if key == "temperature" and not 0 < value <= 5:
            raise ValueError(f"temperature는 0 초과 5 이하: {value!r}")
        if key == "top_p" and not 0 < value <= 1:
            raise ValueError(f"top_p는 0 초과 1 이하: {value!r}")
        if key == "min_p" and not 0 <= value <= 1:
            raise ValueError(f"min_p는 0 이상 1 이하: {value!r}")


def sampling_kwargs(cfg: HFConfig) -> dict[str, Any]:
    """model.generate에 넘길 디코딩 인자. greedy면 do_sample=False만."""
    if cfg.sampling is None:
        return {"do_sample": False}
    out: dict[str, Any] = {"do_sample": True}
    for key, value in cfg.sampling:
        out[key] = value if key == "top_k" else float(value)
    return out


def load_hf(config: HFConfig) -> tuple[Any, Any]:
    """토크나이저와 모델을 같은 이름·revision으로 불러온다. torch는 여기서만 불러온다."""
    import torch
    from transformers import AutoModelForCausalLM, AutoTokenizer

    tokenizer = AutoTokenizer.from_pretrained(config.model, revision=config.revision)
    model = AutoModelForCausalLM.from_pretrained(
        config.model, revision=config.revision, dtype=getattr(torch, config.dtype)
    )
    model.to(config.device)
    model.eval()
    return tokenizer, model


_HF_CACHE: dict[tuple[str, str, str, str], tuple[Any, Any]] = {}
# 서버에서 여러 요청이 동시에 와도 모델을 한 번만 불러오고, 생성은 한 번에 하나씩 한다
_LOAD_LOCK = threading.Lock()
_GENERATE_LOCK = threading.Lock()


class HFBackend:
    """generate 설정은 연결 시험용 고정값이다(greedy, thinking 끔). 공식 권장 설정이 아니다."""

    name = "hf"
    mode = "base"  # 학습 전 모델만 불러온다. 어댑터(finetuned)는 #036에서 추가

    def __init__(self, config: HFConfig | None = None, loader: Callable | None = None):
        self.config = config or HFConfig()
        self.loader = loader or load_hf

    def preload(self) -> float:
        """서버 시작 때 모델을 미리 불러온다. 불러오는 데 걸린 초를 돌려준다.

        첫 요청의 로드 시간만 줄인다. 생성 시간은 그대로라 응답 시간 상한을 보장하지 않는다.
        """
        return self._get()[2]

    def _get(self, deadline: Deadline | None = None) -> tuple[Any, Any, float]:
        key = self.config.cache_key
        start = time.perf_counter()
        _acquire(_LOAD_LOCK, deadline, load_sec=None)
        try:
            if key in _HF_CACHE:
                return (*_HF_CACHE[key], 0.0)
            try:
                loaded = self.loader(self.config)
            except Exception as exc:  # 다운로드·로드 실패
                raise BackendError(
                    LOAD_FAILED, type(exc).__name__, load_sec=time.perf_counter() - start
                ) from exc
            _HF_CACHE[key] = loaded
        finally:
            _LOAD_LOCK.release()
        return (*loaded, time.perf_counter() - start)

    def generate(
        self,
        task: str,
        messages: list[dict[str, str]],
        context: dict[str, Any] | None = None,
        facts: list[dict[str, Any]] | None = None,
        *,
        deadline: Deadline | None = None,
    ) -> Generation:
        cfg = self.config
        tokenizer, model, load_sec = self._get(deadline)
        try:
            prompt = tokenizer.apply_chat_template(
                messages, tokenize=False, add_generation_prompt=True, enable_thinking=False
            )
            inputs = tokenizer(prompt, return_tensors="pt")
            n_input = int(inputs["input_ids"].shape[-1])
        except Exception as exc:  # 템플릿·토큰화 실패
            raise BackendError(GENERATE_FAILED, type(exc).__name__, load_sec=load_sec) from exc
        if n_input > cfg.max_input_tokens:
            # 사실을 몰래 잘라내지 않고 실패로 알린다
            raise BackendError(
                INPUT_TOO_LONG, f"{n_input} > {cfg.max_input_tokens}", load_sec=load_sec
            )
        # 한 번에 하나씩 생성한다. 기한이 있으면 남은 시간만큼만 기다린다.
        _acquire(_GENERATE_LOCK, deadline, load_sec=load_sec)
        try:  # generate_sec는 잠금을 얻은 뒤부터 잰다(대기 시간 제외)
            max_time = cfg.max_time
            if deadline is not None:
                remaining = deadline.remaining()
                if remaining <= 0:
                    raise BackendError(TIMEOUT, "기한 초과", load_sec=load_sec)
                max_time = min(max_time, remaining)
            start = time.perf_counter()
            try:
                output = self._call_model(model, inputs.to(cfg.device), max_time=max_time)
                new_tokens = output[0][n_input:].tolist()  # 생성된 부분만
                text = tokenizer.decode(new_tokens, skip_special_tokens=True).strip()
                finish = hf_finish_reason(new_tokens, eos_ids(model, tokenizer), cfg)
            except Exception as exc:  # 생성·디코딩 실패
                raise BackendError(
                    GENERATE_FAILED,
                    type(exc).__name__,
                    load_sec=load_sec,
                    generate_sec=time.perf_counter() - start,
                ) from exc
            generate_sec = time.perf_counter() - start
        finally:
            _GENERATE_LOCK.release()
        return Generation(
            text=text,
            finish_reason=finish,
            model=cfg.model,
            revision=cfg.revision,
            load_sec=load_sec,
            generate_sec=generate_sec,
        )

    def _call_model(self, model: Any, inputs: Any, max_time: float | None = None) -> Any:
        """기본은 greedy(do_sample=False). config.sampling이 있으면 샘플링. torch는 여기서만 쓴다.

        max_time은 토큰 사이에서만 확인된다(진행 중인 forward 한 번은 끊지 못함).
        """
        import torch

        cfg = self.config
        # greedy면 결과에 영향이 없다. 샘플링은 같은 장비 · 버전에서만 재현된다
        torch.manual_seed(cfg.seed)
        with torch.no_grad():
            return model.generate(
                **inputs,
                max_new_tokens=cfg.max_new_tokens,
                max_time=cfg.max_time if max_time is None else max_time,
                **sampling_kwargs(cfg),
            )


def eos_ids(model: Any, tokenizer: Any) -> set[int]:
    ids = getattr(getattr(model, "generation_config", None), "eos_token_id", None)
    if ids is None:
        ids = tokenizer.eos_token_id
    if ids is None:
        return set()
    return {ids} if isinstance(ids, int) else set(ids)


def hf_finish_reason(new_tokens: list[int], eos: set[int], cfg: HFConfig) -> str:
    """끝 토큰이 eos면 stop, 상한만큼 만들었으면 length, 그 밖에는 시간 제한(time)."""
    if new_tokens and new_tokens[-1] in eos:
        return "stop"
    if len(new_tokens) >= cfg.max_new_tokens:
        return "length"
    return "time"


# --- remote (OpenAI 호환 서버) ---------------------------------------------


@dataclass(frozen=True)
class RemoteConfig:
    """base_url은 /v1까지 포함한다(예: https://<주소>/v1). 여기에 /chat/completions만 붙인다."""

    base_url: str
    model: str  # 서버가 받는 모델 식별자
    api_key: str = ""
    timeout: float = 120.0
    max_new_tokens: int = 512
    # vLLM처럼 chat_template_kwargs를 받는 서버에서만 켠다(thinking 끄기)
    send_template_kwargs: bool = False

    @classmethod
    def from_env(cls) -> RemoteConfig:
        base_url = os.environ.get("SLLM_BASE_URL", "").rstrip("/")
        model = os.environ.get("SLLM_MODEL", "")
        if not base_url or not model:
            raise ValueError("SLLM_BASE_URL과 SLLM_MODEL 환경 변수가 필요합니다")
        return cls(
            base_url=base_url,
            model=model,
            api_key=os.environ.get("SLLM_API_KEY", ""),
            send_template_kwargs=os.environ.get("SLLM_TEMPLATE_KWARGS", "") == "1",
        )

    def __repr__(self) -> str:  # 키가 로그에 찍히지 않게
        return f"RemoteConfig(base_url={self.base_url!r}, model={self.model!r})"


# 서버가 오류 코드로 길이 초과를 밝힌 경우만 input_too_long으로 본다(400만으로 추정하지 않음)
LENGTH_ERROR_CODES = frozenset({"context_length_exceeded"})


class RemoteBackend:
    name = "remote"
    mode = "base"  # 학습 전 모델로 본다. 학습한 어댑터는 service.AdapterBackend(finetuned)가 부른다

    def __init__(self, config: RemoteConfig | None = None, opener: Callable | None = None):
        self.config = config or RemoteConfig.from_env()
        self.opener = opener or urllib.request.urlopen

    def _request(self, messages: list[dict[str, str]]) -> urllib.request.Request:
        cfg = self.config
        body: dict[str, Any] = {
            "model": cfg.model,
            "messages": messages,
            "max_tokens": cfg.max_new_tokens,
            "temperature": 0,
        }
        if cfg.send_template_kwargs:
            body["chat_template_kwargs"] = {"enable_thinking": False}
        headers = {"Content-Type": "application/json"}
        if cfg.api_key:
            headers["Authorization"] = f"Bearer {cfg.api_key}"
        return urllib.request.Request(
            cfg.base_url + "/chat/completions",
            data=json.dumps(body).encode("utf-8"),
            headers=headers,
            method="POST",
        )

    def generate(
        self,
        task: str,
        messages: list[dict[str, str]],
        context: dict[str, Any] | None = None,
        facts: list[dict[str, Any]] | None = None,
        *,
        deadline: Deadline | None = None,
    ) -> Generation:
        timeout = self.config.timeout
        if deadline is not None:
            remaining = deadline.remaining()
            if remaining <= 0:
                raise BackendError(TIMEOUT, "기한 초과", request_sec=0.0)
            timeout = min(timeout, remaining)  # 소켓 단위 제한이라 총시간 보장은 아니다
        start = time.perf_counter()
        try:
            with self.opener(self._request(messages), timeout=timeout) as resp:
                raw = resp.read()
        except urllib.error.HTTPError as exc:
            code = INPUT_TOO_LONG if error_code(exc) in LENGTH_ERROR_CODES else REMOTE_ERROR
            # 오류 본문은 남기지 않고 상태 코드만 남긴다
            raise BackendError(
                code, f"HTTP {exc.code}", request_sec=time.perf_counter() - start
            ) from None
        except (urllib.error.URLError, TimeoutError, OSError) as exc:
            reason = getattr(exc, "reason", exc)
            code = TIMEOUT if isinstance(reason, TimeoutError) else REMOTE_ERROR
            raise BackendError(
                code, type(exc).__name__, request_sec=time.perf_counter() - start
            ) from None
        request_sec = time.perf_counter() - start
        text, finish_reason = parse_completion(raw, request_sec)
        return Generation(
            text=text,
            finish_reason=finish_reason,
            model=self.config.model,
            revision=None,  # 서버에서 revision을 확인하지 못함
            request_sec=request_sec,
        )


def error_code(exc: urllib.error.HTTPError) -> str | None:
    """HTTP 오류 본문에서 error.code만 꺼낸다. 본문은 저장하지 않는다."""
    try:
        payload = json.loads(exc.read() or b"{}")
    except (ValueError, OSError):
        return None
    err = payload.get("error") if isinstance(payload, dict) else None
    code = err.get("code") if isinstance(err, dict) else None
    return code if isinstance(code, str) else None


def parse_completion(raw: bytes, request_sec: float) -> tuple[str, str | None]:
    """HTTP 200 응답을 검사한다. 구조가 틀리면 remote_error, 답이 비면 empty_output."""

    def fail(code: str, detail: str) -> BackendError:
        return BackendError(code, detail, request_sec=request_sec)

    try:
        payload = json.loads(raw)
    except ValueError:
        raise fail(REMOTE_ERROR, "응답 JSON 파싱 실패") from None
    choices = payload.get("choices") if isinstance(payload, dict) else None
    if not isinstance(choices, list) or not choices or not isinstance(choices[0], dict):
        raise fail(REMOTE_ERROR, "choices 없음")
    message = choices[0].get("message")
    content = message.get("content") if isinstance(message, dict) else None
    if content is not None and not isinstance(content, str):
        raise fail(REMOTE_ERROR, "message 구조 오류")
    if not content or not content.strip():
        raise fail(EMPTY_OUTPUT, "빈 답")
    reason = choices[0].get("finish_reason")
    if reason is not None and not isinstance(reason, str):
        raise fail(REMOTE_ERROR, "finish_reason 구조 오류")
    return content.strip(), reason if reason in {"stop", "length"} else None


def get_backend(name: str, **kwargs: Any) -> MockBackend | HFBackend | RemoteBackend:
    if name == "mock":
        return MockBackend()
    if name == "hf":
        return HFBackend(**kwargs)
    if name == "remote":
        return RemoteBackend(**kwargs)
    raise ValueError(f"모르는 백엔드입니다: {name!r} (가능: mock, hf, remote)")
