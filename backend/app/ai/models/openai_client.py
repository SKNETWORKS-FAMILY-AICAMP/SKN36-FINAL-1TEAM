"""OpenAI 호출. ⑥ 마케팅 초안과 ⑦ 홍보 문구에만 쓴다. sLLM 실패를 대신하지 않는다.

키(OPENAI_API_KEY)와 모델 이름(OPENAI_MODEL)은 환경변수로만 받는다.
질문과 생성한 글, 키는 로그에 남기지 않는다.
"""

import json
import logging
import os
import urllib.error
import urllib.request
from dataclasses import dataclass
from time import perf_counter

logger = logging.getLogger(__name__)

URL = "https://api.openai.com/v1/chat/completions"
MAX_OUTPUT_TOKENS = 2000


class OpenAiFailed(Exception):
    """code는 not_configured, timeout, remote_error, bad_response 중 하나다."""

    def __init__(self, code: str):
        super().__init__(code)
        self.code = code


@dataclass(frozen=True)
class Reply:
    text: str
    model: str
    input_tokens: int
    output_tokens: int
    latency_ms: int


def generate(system: str, user: str, timeout_sec: float) -> Reply:
    key, model = os.environ.get("OPENAI_API_KEY", ""), os.environ.get("OPENAI_MODEL", "")
    if not key or not model:
        raise OpenAiFailed("not_configured")
    if timeout_sec <= 0:
        raise OpenAiFailed("timeout")
    body = {
        "model": model,
        "messages": [{"role": "system", "content": system}, {"role": "user", "content": user}],
        "max_completion_tokens": MAX_OUTPUT_TOKENS,
    }
    request = urllib.request.Request(
        URL,
        data=json.dumps(body).encode(),
        headers={"Authorization": f"Bearer {key}", "Content-Type": "application/json"},
    )
    started = perf_counter()
    try:
        with urllib.request.urlopen(request, timeout=timeout_sec) as response:
            data = json.load(response)
        text = data["choices"][0]["message"]["content"]
        usage = data.get("usage") or {}
        if not isinstance(text, str) or not text.strip():
            raise OpenAiFailed("bad_response")
    except urllib.error.HTTPError as exc:
        logger.error("OpenAI 호출 실패 status=%s model=%s", exc.code, model)
        raise OpenAiFailed("remote_error") from None
    except TimeoutError:
        raise OpenAiFailed("timeout") from None
    except urllib.error.URLError as exc:
        code = "timeout" if isinstance(exc.reason, TimeoutError) else "remote_error"
        logger.error("OpenAI 호출 실패 code=%s model=%s", code, model)
        raise OpenAiFailed(code) from None
    except (ValueError, KeyError, IndexError, TypeError):
        raise OpenAiFailed("bad_response") from None
    reply = Reply(
        text=text.strip(),
        model=model,
        input_tokens=int(usage.get("prompt_tokens", 0)),
        output_tokens=int(usage.get("completion_tokens", 0)),
        latency_ms=round((perf_counter() - started) * 1000),
    )
    logger.info(
        "OpenAI 호출 model=%s input_tokens=%d output_tokens=%d latency_ms=%d",
        reply.model,
        reply.input_tokens,
        reply.output_tokens,
        reply.latency_ms,
    )
    return reply
