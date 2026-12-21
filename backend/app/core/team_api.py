import math
import os
import socket
from http.client import HTTPException
from typing import TypeVar
from urllib.error import HTTPError, URLError
from urllib.parse import parse_qsl, urlencode, urlsplit
from urllib.request import Request, urlopen

from pydantic import BaseModel, ValidationError

ResponseModel = TypeVar("ResponseModel", bound=BaseModel)
MAX_RESPONSE_BYTES = 1024 * 1024


class TeamApiError(Exception):
    def __init__(self, service: str, code: str, message: str, status_code: int = 502) -> None:
        super().__init__(message)
        self.service = service
        self.code = code
        self.status_code = status_code


class TeamEndpoint:
    def __init__(self, url: str, service: str, timeout: float) -> None:
        self.address = urlsplit(url)
        if self.address.scheme not in {"http", "https"} or not self.address.hostname:
            raise ValueError(f"{service}에 유효한 http(s) 주소를 지정해주세요.")
        if not math.isfinite(timeout) or timeout <= 0:
            raise ValueError("FITCH_TEAM_API_TIMEOUT_SECONDS에는 양의 시간을 지정해주세요.")
        self.service = service
        self.timeout = timeout

    @classmethod
    def from_env(cls, name: str, service: str) -> "TeamEndpoint | None":
        url = os.environ.get(name, "").strip()
        if not url:
            return None
        return cls(url, service, float(os.environ.get("FITCH_TEAM_API_TIMEOUT_SECONDS", "10")))

    def request(
        self,
        response_model: type[ResponseModel],
        *,
        payload: BaseModel | None = None,
        query: dict[str, str] | None = None,
        idempotency_key: str | None = None,
    ) -> ResponseModel:
        url = self.address
        if query:
            params = dict(parse_qsl(url.query, keep_blank_values=True)) | query
            url = url._replace(query=urlencode(params))
        headers = {"Accept": "application/json"}
        data = None
        if payload is not None:
            headers["Content-Type"] = "application/json"
            data = payload.model_dump_json().encode("utf-8")
        if idempotency_key is not None:
            headers["Idempotency-Key"] = idempotency_key
        request = Request(url.geturl(), data=data, headers=headers)
        try:
            with urlopen(request, timeout=self.timeout) as response:
                raw = response.read(MAX_RESPONSE_BYTES + 1)
        except HTTPError as exc:
            exc.close()
            if exc.code == 504:
                raise self.timeout_error() from exc
            raise TeamApiError(
                self.service, "upstream_failure", "팀 API 요청이 실패했어요."
            ) from exc
        except (OSError, HTTPException) as exc:
            reason = exc.reason if isinstance(exc, URLError) else exc
            if isinstance(reason, socket.timeout):
                raise self.timeout_error() from exc
            raise TeamApiError(
                self.service, "upstream_failure", "팀 API에 연결하지 못했어요."
            ) from exc
        if len(raw) > MAX_RESPONSE_BYTES:
            raise self.invalid_output()
        try:
            return response_model.model_validate_json(raw)
        except ValidationError as exc:
            raise self.invalid_output() from exc

    def timeout_error(self) -> TeamApiError:
        return TeamApiError(self.service, "timeout", "팀 API 응답 시간이 초과됐어요.", 504)

    def invalid_output(self) -> TeamApiError:
        return TeamApiError(self.service, "invalid_output", "팀 API 응답이 연결 계약과 달라요.")
