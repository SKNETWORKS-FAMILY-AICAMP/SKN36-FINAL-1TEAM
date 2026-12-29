import math
import os
import re
import socket
from collections.abc import Callable
from datetime import date
from urllib.error import HTTPError, URLError
from urllib.parse import urlsplit
from urllib.request import Request, urlopen

from pydantic import ValidationError

from backend.app.ai.sllm_contract import (
    FactBundle,
    GenerateRequest,
    GenerateResponse,
    InferenceContext,
    Task,
    UnderstoodQuestion,
    response_adapter,
)

FACT_REFERENCE = re.compile(r"\[([^\[\]\s]+)\]")


class InferenceError(Exception):
    def __init__(self, code: str, message: str, status_code: int = 502) -> None:
        super().__init__(message)
        self.code = code
        self.status_code = status_code


class SllmClient:
    def __init__(self, request: Callable[[GenerateRequest], bytes]) -> None:
        self.request = request

    def generate(
        self,
        task: Task,
        question: str,
        *,
        context: InferenceContext | None = None,
        facts: FactBundle | None = None,
        as_of_date: date | None = None,
    ) -> GenerateResponse:
        request = GenerateRequest(
            task=task, question=question, context=context, facts=facts, as_of_date=as_of_date
        )
        try:
            response = response_adapter.validate_json(self.request(request))
        except ValidationError as exc:
            raise InferenceError(
                "invalid_output", "추론 응답 형식이 계약과 일치하지 않습니다."
            ) from exc
        validate_output(request, response)
        return response


def validate_output(request: GenerateRequest, response: GenerateResponse) -> None:
    if request.task != response.task:
        raise InferenceError("invalid_output", "요청과 응답의 추론 태스크가 일치하지 않습니다.")
    if isinstance(response, UnderstoodQuestion):
        context = request.context
        allowed = (
            {
                item.ingredient_id
                for item in context.ingredient_candidates + context.recent_ingredients
            }
            if context is not None
            else set()
        )
        data = response.data
        ids = set(data.ingredient_ids) | {amount.ingredient_id for amount in data.concentrations}
        if not ids <= allowed:
            raise InferenceError("invalid_output", "추론 응답에 후보 밖의 성분 ID가 있습니다.")
        if data.needs_clarification:
            if not data.clarifying_question or not data.clarifying_question.strip():
                raise InferenceError("invalid_output", "되묻기 문장이 비어 있습니다.")
        elif data.clarifying_question is not None:
            raise InferenceError("invalid_output", "되묻기 상태와 문장이 일치하지 않습니다.")
        return

    supplied = {fact.fact_id for fact in request.facts.items} if request.facts else set()
    used = set(response.data.used_fact_ids)
    if response.data.status == "ok":
        cited = set(FACT_REFERENCE.findall(response.text or ""))
        if not cited or not cited <= used <= supplied:
            raise InferenceError(
                "invalid_output", "추론 응답의 근거 ID가 전달한 근거와 일치하지 않습니다."
            )
    elif not used <= supplied:
        raise InferenceError("invalid_output", "추론 응답에 전달하지 않은 근거 ID가 있습니다.")


class HttpInference:
    def __init__(self, url: str, timeout: float, api_key: str = "") -> None:
        address = urlsplit(url)
        if address.scheme not in {"http", "https"} or not address.hostname:
            raise ValueError("SLLM_GENERATE_URL에 http(s) 추론 주소를 지정해주세요.")
        if not math.isfinite(timeout) or timeout <= 0:
            raise ValueError("SLLM_TIMEOUT_SECONDS에는 양의 시간(초)을 지정해주세요.")
        self.url = url
        self.timeout = timeout
        self.api_key = api_key

    def __call__(self, request: GenerateRequest) -> bytes:
        outbound = Request(
            self.url,
            data=request.model_dump_json().encode("utf-8"),
            headers={"Content-Type": "application/json", "Accept": "application/json"},
            method="POST",
        )
        if self.api_key:
            # 서버가 다른 주소로 돌려보내도 키는 따라가지 않는다.
            outbound.add_unredirected_header("Authorization", f"Bearer {self.api_key}")
        try:
            with urlopen(outbound, timeout=self.timeout) as response:
                return response.read()
        except HTTPError as exc:
            status_code = exc.code
            exc.close()
            if status_code == 422:
                raise InferenceError(
                    "invalid_request", "추론 서버가 요청 형식을 거부했습니다.", 422
                ) from exc
            if status_code == 504:
                raise InferenceError("timeout", "추론 서버 응답 시간이 초과됐습니다.", 504) from exc
            raise InferenceError(
                "upstream_failure", "추론 서버에서 응답을 생성하지 못했습니다."
            ) from exc
        except (TimeoutError, URLError, OSError) as exc:
            reason = exc.reason if isinstance(exc, URLError) else exc
            if isinstance(reason, socket.timeout):
                raise InferenceError("timeout", "추론 서버 응답 시간이 초과됐습니다.", 504) from exc
            raise InferenceError("upstream_failure", "추론 서버에 연결하지 못했습니다.") from exc


def configured_sllm() -> SllmClient:
    from backend.app.ai.sllm_mock import mock_inference

    url = os.environ.get("SLLM_GENERATE_URL", "").strip()
    if not url:
        return SllmClient(mock_inference)
    timeout = float(os.environ.get("SLLM_TIMEOUT_SECONDS", "15"))
    api_key = os.environ.get("SLLM_SERVER_API_KEY", "").strip()
    return SllmClient(HttpInference(url, timeout, api_key))
