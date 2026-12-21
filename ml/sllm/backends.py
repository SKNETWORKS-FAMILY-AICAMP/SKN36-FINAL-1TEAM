"""모델 호출 백엔드 3가지.

- mock: 모델 없이 태스크별 고정 답. 답 앞에 [MOCK]을 붙인다. torch·transformers가 필요 없다.
- hf: 이 PC에서 transformers로 모델을 직접 불러 생성한다(개발·연결 시험용).
- remote: OpenAI 호환 /chat/completions 서버를 HTTP로 부른다. RunPod에 OpenAI 호환
  엔드포인트(vLLM 등)를 띄웠을 때 쓴다. 표준 라이브러리만 쓴다.

실제 백엔드가 실패해도 mock으로 바꾸지 않는다. 실패는 BackendError로 알린다.

종료 사유(finish_reason): "stop" 정상 종료, "length" 출력 토큰 상한 도달,
"time" 생성 시간 제한 도달, None 알 수 없음. stop이 아니면 완성된 답으로 쓰지 않는다.
"""

from __future__ import annotations

import json
import os
import time
import urllib.error
import urllib.request
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from sllm.schema import (
    EMPTY_OUTPUT,
    GENERATE_FAILED,
    INPUT_TOO_LONG,
    LOAD_FAILED,
    QUERY,
    REMOTE_ERROR,
)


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


# --- mock -----------------------------------------------------------------

MOCK_MODEL = "mock"
MOCK_ANSWERS: dict[str, str] = {
    QUERY: json.dumps(
        {
            "intent": "combination_check",
            "ingredients": ["나이아신아마이드", "비타민C"],
            "countries": [],
            "product_type": "세럼",
            "needs_clarification": ["국가"],
        },
        ensure_ascii=False,
    ),
    "ingredient_consult": "[MOCK] 성분 상담 고정 답입니다. 실제 모델 답이 아닙니다.",
    "combination_explain": "[MOCK] 조합 설명 고정 답입니다. 실제 모델 답이 아닙니다.",
    "experiment_note": "[MOCK] 실험 노트 고정 답입니다. 실제 모델 답이 아닙니다.",
}


class MockBackend:
    name = "mock"

    def generate(self, task: str, messages: list[dict[str, str]]) -> Generation:
        return Generation(
            text=MOCK_ANSWERS[task],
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

    @property
    def cache_key(self) -> tuple[str, str, str, str]:
        return (self.model, self.revision, self.device, self.dtype)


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


class HFBackend:
    """generate 설정은 연결 시험용 고정값이다(greedy, thinking 끔). 공식 권장 설정이 아니다."""

    name = "hf"

    def __init__(self, config: HFConfig | None = None, loader: Callable | None = None):
        self.config = config or HFConfig()
        self.loader = loader or load_hf

    def _get(self) -> tuple[Any, Any, float]:
        key = self.config.cache_key
        if key in _HF_CACHE:
            return (*_HF_CACHE[key], 0.0)
        start = time.perf_counter()
        try:
            loaded = self.loader(self.config)
        except Exception as exc:  # 다운로드·로드 실패
            raise BackendError(
                LOAD_FAILED, type(exc).__name__, load_sec=time.perf_counter() - start
            ) from exc
        _HF_CACHE[key] = loaded
        return (*loaded, time.perf_counter() - start)

    def generate(self, task: str, messages: list[dict[str, str]]) -> Generation:
        cfg = self.config
        tokenizer, model, load_sec = self._get()
        prompt = tokenizer.apply_chat_template(
            messages, tokenize=False, add_generation_prompt=True, enable_thinking=False
        )
        inputs = tokenizer(prompt, return_tensors="pt")
        n_input = int(inputs["input_ids"].shape[-1])
        if n_input > cfg.max_input_tokens:
            # 사실을 몰래 잘라내지 않고 실패로 알린다
            raise BackendError(
                INPUT_TOO_LONG, f"{n_input} > {cfg.max_input_tokens}", load_sec=load_sec
            )
        inputs = inputs.to(cfg.device)
        start = time.perf_counter()
        try:
            output = self._call_model(model, inputs)
        except Exception as exc:
            raise BackendError(
                GENERATE_FAILED,
                type(exc).__name__,
                load_sec=load_sec,
                generate_sec=time.perf_counter() - start,
            ) from exc
        generate_sec = time.perf_counter() - start
        new_tokens = output[0][n_input:].tolist()  # 생성된 부분만
        text = tokenizer.decode(new_tokens, skip_special_tokens=True).strip()
        return Generation(
            text=text,
            finish_reason=hf_finish_reason(new_tokens, eos_ids(model, tokenizer), cfg),
            model=cfg.model,
            revision=cfg.revision,
            load_sec=load_sec,
            generate_sec=generate_sec,
        )

    def _call_model(self, model: Any, inputs: Any) -> Any:
        """연결 시험용 고정 설정: greedy(do_sample=False). torch는 여기서만 쓴다."""
        import torch

        cfg = self.config
        torch.manual_seed(cfg.seed)  # greedy라 결과에 영향은 없다. 장비 간 같은 출력 보장 아님
        with torch.no_grad():
            return model.generate(
                **inputs,
                max_new_tokens=cfg.max_new_tokens,
                do_sample=False,
                max_time=cfg.max_time,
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

    def generate(self, task: str, messages: list[dict[str, str]]) -> Generation:
        start = time.perf_counter()
        try:
            with self.opener(self._request(messages), timeout=self.config.timeout) as resp:
                raw = resp.read()
        except urllib.error.HTTPError as exc:
            code = INPUT_TOO_LONG if error_code(exc) in LENGTH_ERROR_CODES else REMOTE_ERROR
            # 오류 본문은 남기지 않고 상태 코드만 남긴다
            raise BackendError(
                code, f"HTTP {exc.code}", request_sec=time.perf_counter() - start
            ) from None
        except (urllib.error.URLError, TimeoutError, OSError) as exc:
            raise BackendError(
                REMOTE_ERROR, type(exc).__name__, request_sec=time.perf_counter() - start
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
    return content.strip(), reason if reason in {"stop", "length"} else None


def get_backend(name: str, **kwargs: Any) -> MockBackend | HFBackend | RemoteBackend:
    if name == "mock":
        return MockBackend()
    if name == "hf":
        return HFBackend(**kwargs)
    if name == "remote":
        return RemoteBackend(**kwargs)
    raise ValueError(f"모르는 백엔드입니다: {name!r} (가능: mock, hf, remote)")
