"""sLLM 추론 API (temp-3). 표준 라이브러리 서버라 운영용 형태는 아니다(로컬·연결 시험용).

    export SLLM_SERVER_API_KEY=...   # 백엔드 → 이 서버 인증 키(난수로 만든다)
    uv run python -m sllm.server --backend mock --port 8765
    uv run python -m sllm.server --backend hf            # hf는 시작할 때 모델을 미리 불러온다
    uv run python -m sllm.server --backend mock --allow-no-auth   # 루프백 시험용, 인증 끔
    uv run python -m sllm.server --backend hf --prompt-version prompt-v4   # 서버마다 버전을 고른다
    POST /generate  {"task", "question", "context", "facts", "as_of_date"(선택)}
                    → 공통 응답(필수 6키 + 값이 있는 선택 키 prompt_version · adapter_version)
    GET  /health    인증 없이 {"status": "ok"}만. 키가 맞으면 backend·mode도 보여 준다

표준 라이브러리 ThreadingHTTPServer를 쓴다. Python 문서도 운영용으로 권하지 않으므로
운영 형태(vLLM 앞단·uvicorn 등)와 RunPod 경로는 박소희님과 정한 뒤 다시 결정한다.

인증(12/25 아키텍처)
- 헤더 "Authorization: Bearer <키>". 키는 환경 변수 SLLM_SERVER_API_KEY에서 읽는다.
  (remote 백엔드가 vLLM에 보내는 SLLM_API_KEY와는 다른 키다.)
- 키가 없으면 시작하지 않는다. --allow-no-auth는 실제로 묶인 주소가 루프백일 때만 허용한다.
- 서버는 키 원문 대신 sha256 값만 갖고 hmac.compare_digest로 비교한다. 본문을 읽기 전에
  검사하고, 실패하면 연결을 닫는다. 키 교체는 환경 변수를 바꾸고 다시 시작한다.

시간 제한(전체 15초, --deadline-sec)
- 요청 헤더를 받은 직후(do_POST 진입)부터 잰다. 본문 읽기 · 대기 · 첫 생성 · 형식 복구 ·
  최종 검사가 모두 이 안에 들어간다. 헤더를 받기 전 시간은 들어가지 않는다.
- 본문은 조각마다 min(30초 소켓 제한, 남은 시간)으로 읽는다. 기한 안에 다 못 받으면 408.
- 생성은 작업 스레드 1개에서 하고, 요청 스레드는 남은 시간만큼만 기다린다. 시간이 다 되면
  생성이 안 끝났어도 504를 먼저 돌려주고, 늦게 끝난 결과는 버린다.
- 한계: hf가 이미 시작한 계산은 강제로 멈출 수 없다(max_time은 토큰 사이에서만 확인된다).
  끝나지 않은 작업은 끝날 때까지 자리를 차지하므로 다음 요청이 기다리거나 503을 받을 수 있다.
  remote의 timeout은 소켓 단위라 총시간을 보장하지 않는다. 클라이언트가 끊어도 계산은 계속된다.
- 동시 처리: 생성 1건 + 대기 --max-waiting건(기본 2). 넘치면 503 busy로 바로 거절한다.

형식 복구: 질문 이해 JSON의 형식 실패만 1번 복구한다(sllm.generate 설명, repair-v1).

프롬프트 버전: --prompt-version으로 서버마다 고른다(기본값은 prompts.PROMPT_VERSION). 전역 기본값은
바꾸지 않는다. as_of_date는 v4 생성 태스크 입력에만 들어간다. v3 서버도 날짜가 있는 요청을
거절하지 않는다(받은 날짜와 사용 여부는 실행 기록에만 남는다).

오류 응답(임시안): {"error": {"code", "message"}}
- 401 unauthorized, 503 busy, 504 timeout
- 422 잘못된 요청(invalid_request, input_too_long), 400 본문 길이 오류·짧은 본문,
  408 본문 읽기 시간 초과, 411 길이 정보 없음, 413 본문이 너무 큼, 404 없는 경로
- 502 모델 응답·형식 실패(json_parse, schema_validation 등), 500 그 밖의 서버 오류
메시지에 질문·사실·키·내부 예외 내용을 넣지 않는다. 요청 본문은 로그에 남기지 않는다.
"""

from __future__ import annotations

import argparse
import hashlib
import hmac
import ipaddress
import json
import os
import socket
import sys
import threading
from concurrent.futures import Future, ThreadPoolExecutor
from concurrent.futures import TimeoutError as FutureTimeout
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any

from sllm.backends import BackendError, Deadline
from sllm.generate import REPAIR_MIN_SEC, Run, add_backend_args, build_backend, run
from sllm.prompts import PROMPT_VERSION, check_prompt_version
from sllm.schema import SllmError, invalid

MAX_BODY_BYTES = 1_000_000
READ_TIMEOUT_SEC = 30  # 본문 조각 하나를 기다리는 소켓 제한
READ_CHUNK = 65_536
REQUEST_KEYS = {"task", "question", "context", "facts", "as_of_date"}

KEY_ENV = "SLLM_SERVER_API_KEY"
MIN_KEY_CHARS = 16  # 길이만으로 강도가 보장되지는 않는다. 키는 secrets 같은 난수로 만든다
DEADLINE_SEC = 15.0
MAX_WAITING = 2
RESPONSE_MARGIN_SEC = 0.2  # 응답을 쓰는 데 남겨 두는 시간
LINGER_SEC = 0.5  # 연결을 닫기 전, 읽지 않은 본문을 버리며 기다리는 시간
LINGER_MAX_BYTES = MAX_BODY_BYTES

UNAUTHORIZED = {"error": {"code": "unauthorized", "message": "인증 실패"}}
BUSY = {"error": {"code": "busy", "message": "요청이 많아 지금 처리할 수 없습니다"}}
TIMED_OUT = {"error": {"code": "timeout", "message": "제한 시간을 넘었습니다"}}
INTERNAL = {"error": {"code": "internal_error", "message": "서버 오류"}}


def handle_generate(
    payload: Any,
    backend: Any,
    *,
    deadline: Deadline | None = None,
    repair: bool = False,
    repair_min_sec: float = REPAIR_MIN_SEC,
    prompt_version: str = PROMPT_VERSION,
) -> tuple[int, dict[str, Any]]:
    """요청 본문(JSON 값) → (HTTP 상태, 응답 본문). 서버 없이도 시험할 수 있게 분리했다."""
    status, body, _ = _handle(
        payload,
        backend,
        deadline=deadline,
        repair=repair,
        repair_min_sec=repair_min_sec,
        prompt_version=prompt_version,
    )
    return status, body


def _handle(
    payload: Any,
    backend: Any,
    *,
    deadline: Deadline | None,
    repair: bool,
    repair_min_sec: float,
    prompt_version: str = PROMPT_VERSION,
) -> tuple[int, dict[str, Any], Run | None]:
    try:
        if not isinstance(payload, dict):
            raise invalid("요청 본문은 JSON 객체여야 합니다")
        extra = sorted(set(payload) - REQUEST_KEYS)
        if extra:
            raise invalid(f"모르는 요청 키: {extra}")
        rec = run(
            payload.get("task"),
            payload.get("question"),
            context=payload.get("context"),
            facts=payload.get("facts"),
            as_of_date=payload.get("as_of_date"),
            backend=backend,
            prompt_version=prompt_version,
            repair=repair,
            deadline=deadline,
            repair_min_sec=repair_min_sec,
        )
    except SllmError as err:
        return err.http_status, err.to_body(), err.run
    except Exception:  # 내부 예외 내용은 응답에 넣지 않는다
        return 500, INTERNAL, None
    return 200, rec.response, rec


class Gate:
    """생성 작업 스레드 1개와 자리 수 제한. 끝나지 않은 작업은 끝날 때까지 자리를 차지한다."""

    def __init__(self, max_waiting: int = MAX_WAITING):
        if max_waiting < 0:
            raise ValueError("max_waiting은 0 이상이어야 합니다")
        self.limit = 1 + max_waiting
        self._executor = ThreadPoolExecutor(max_workers=1, thread_name_prefix="sllm-generate")
        self._lock = threading.Lock()
        self._in_flight = 0

    @property
    def in_flight(self) -> int:
        with self._lock:
            return self._in_flight

    def submit(self, fn: Any) -> Future | None:
        """자리가 없으면 None(바로 거절)."""
        with self._lock:
            if self._in_flight >= self.limit:
                return None
            self._in_flight += 1
        try:
            future = self._executor.submit(fn)
        except RuntimeError:  # 서버를 닫는 중
            self._release(None)
            return None
        future.add_done_callback(self._release)
        return future

    def _release(self, _: Any) -> None:
        with self._lock:
            self._in_flight -= 1

    def shutdown(self) -> None:
        self._executor.shutdown(wait=False, cancel_futures=True)


def check_key(key: str) -> None:
    """키 모양 검사. 오류 메시지에 키를 넣지 않는다."""
    if len(key) < MIN_KEY_CHARS:
        raise ValueError(f"{KEY_ENV}가 너무 짧습니다(최소 {MIN_KEY_CHARS}자, 난수로 만드세요)")
    if any(ch.isspace() for ch in key):
        raise ValueError(f"{KEY_ENV}에 공백을 넣을 수 없습니다")


def key_digest(key: str) -> bytes:
    return hashlib.sha256(key.encode("utf-8")).digest()


def is_loopback(address: str) -> bool:
    try:
        return ipaddress.ip_address(address).is_loopback
    except ValueError:
        return False


class Handler(BaseHTTPRequestHandler):
    backend: Any = "mock"
    key_digest: bytes | None = None  # None = 인증 끔(루프백 시험용)
    deadline_sec: float = DEADLINE_SEC
    repair_min_sec: float = REPAIR_MIN_SEC
    prompt_version: str = PROMPT_VERSION
    gate: Gate | None = None
    timeout = READ_TIMEOUT_SEC  # 요청 읽기 시간 제한(헤더 포함, 조각 하나 기준)

    def _send(self, status: int, body: dict[str, Any], *, close: bool = False) -> None:
        data = json.dumps(body, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(data)))
        if status == 401:
            self.send_header("WWW-Authenticate", "Bearer")
        if close:  # 본문을 읽지 않고 답하는 경우 연결을 닫는다
            self.send_header("Connection", "close")
            self.close_connection = True
        self.end_headers()
        self.wfile.write(data)
        if close:
            self._linger()

    def _linger(self) -> None:
        """응답을 먼저 보낸 뒤 쓰기를 닫고, 남은 본문을 잠깐 읽어 버린다.

        읽지 않은 데이터가 남은 채 닫으면 TCP 재설정(RST)으로 클라이언트가 응답(401 등)을
        못 받을 수 있다. 버리는 양과 시간은 LINGER_MAX_BYTES · LINGER_SEC로 묶는다.
        """
        try:
            self.wfile.flush()
            self.connection.shutdown(socket.SHUT_WR)
            self.connection.settimeout(LINGER_SEC)
            dropped = 0
            while dropped < LINGER_MAX_BYTES:
                chunk = self.connection.recv(READ_CHUNK)
                if not chunk:
                    break
                dropped += len(chunk)
        except OSError:  # 시간 초과 · 상대가 먼저 끊음
            pass

    def _authorized(self) -> bool:
        if self.key_digest is None:
            return True
        scheme, _, token = (self.headers.get("Authorization") or "").partition(" ")
        given = hashlib.sha256(token.strip().encode("utf-8")).digest()
        same = hmac.compare_digest(given, self.key_digest)  # 길이 같은 digest끼리 비교
        return same and scheme.lower() == "bearer"

    def do_GET(self) -> None:  # noqa: N802
        if self.path == "/health":
            body: dict[str, Any] = {"status": "ok"}
            if self.key_digest is None or self._authorized():
                backend = self.backend
                body["backend"] = backend if isinstance(backend, str) else backend.name
                body["mode"] = "mock" if backend == "mock" else getattr(backend, "mode", None)
            self._send(200, body)
            return
        if not self._authorized():
            self._send(401, UNAUTHORIZED, close=True)
            return
        self._send(404, {"error": {"code": "not_found", "message": "없는 경로"}})

    def do_POST(self) -> None:  # noqa: N802
        deadline = Deadline(self.deadline_sec)  # 헤더를 받은 직후부터 잰다
        if not self._authorized():
            self._send(401, UNAUTHORIZED, close=True)
            return
        if self.path != "/generate":
            self._send(404, {"error": {"code": "not_found", "message": "없는 경로"}}, close=True)
            return
        try:
            length = int(self.headers.get("Content-Length", ""))
        except ValueError:
            body = {"error": {"code": "invalid_request", "message": "길이 정보 없음"}}
            self._send(411, body, close=True)
            return
        if length < 0:
            body = {"error": {"code": "invalid_request", "message": "길이 정보가 틀림"}}
            self._send(400, body, close=True)
            return
        if length > MAX_BODY_BYTES:
            body = {"error": {"code": "invalid_request", "message": "본문이 너무 큼"}}
            self._send(413, body, close=True)
            return
        try:
            raw = self._read_body(length, deadline)
        except TimeoutError:
            body = {"error": {"code": "invalid_request", "message": "본문 읽기 시간 초과"}}
            self._send(408, body, close=True)
            return
        if len(raw) < length:
            body = {"error": {"code": "invalid_request", "message": "본문이 길이보다 짧음"}}
            self._send(400, body, close=True)
            return
        try:
            payload = json.loads(raw or b"null")
        except (ValueError, UnicodeDecodeError):
            body = invalid("요청 본문이 JSON이 아닙니다").to_body()
            self._send(HTTPStatus.UNPROCESSABLE_ENTITY, body)
            return
        status, body, rec = self._generate(payload, deadline)
        self._send(status, body)
        self._log_generate(status, rec, deadline)

    def _read_body(self, length: int, deadline: Deadline) -> bytes:
        """조각마다 min(소켓 제한, 남은 시간)으로 읽는다. 기한이 지나면 TimeoutError."""
        chunks: list[bytes] = []
        got = 0
        while got < length:
            remaining = deadline.remaining()
            if remaining <= 0:
                raise TimeoutError
            self.connection.settimeout(min(self.timeout or READ_TIMEOUT_SEC, remaining))
            chunk = self.rfile.read1(min(READ_CHUNK, length - got))
            if not chunk:
                break
            chunks.append(chunk)
            got += len(chunk)
        return b"".join(chunks)

    def _generate(self, payload: Any, deadline: Deadline) -> tuple[int, dict[str, Any], Any]:
        def job() -> tuple[int, dict[str, Any], Run | None]:
            if deadline.expired():  # 기다리는 동안 기한이 지난 요청은 모델을 부르지 않는다
                return 504, TIMED_OUT, None
            return _handle(
                payload,
                self.backend,
                deadline=deadline,
                repair=True,
                repair_min_sec=self.repair_min_sec,
                prompt_version=self.prompt_version,
            )

        future = self.gate.submit(job) if self.gate else None
        if future is None:
            return 503, BUSY, None
        try:
            status, body, rec = future.result(
                timeout=max(0.0, deadline.remaining() - RESPONSE_MARGIN_SEC)
            )
        except FutureTimeout:  # 작업은 계속될 수 있다. 늦게 끝난 결과는 버린다
            return 504, TIMED_OUT, None
        except Exception:
            return 500, INTERNAL, None
        if status == 200 and deadline.expired():
            return 504, TIMED_OUT, rec
        return status, body, rec

    def _log_generate(self, status: int, rec: Run | None, deadline: Deadline) -> None:
        # 태스크 이름·상태·복구 결과·걸린 시간만 남긴다(질문·사실·키·본문은 남기지 않음)
        elapsed = round((deadline.seconds - deadline.remaining()) * 1000)
        task = rec.task if rec else "-"
        repair = (rec.repair_result or "-") if rec else "-"
        sys.stderr.write(
            f"generate task={task} status={status} repair={repair} elapsed_ms={elapsed}\n"
        )

    def log_message(self, format: str, *args: Any) -> None:  # noqa: A002
        # 경로·상태만 남긴다(본문은 남기지 않음)
        sys.stderr.write(f"{self.command} {self.path} {args[1] if len(args) > 1 else ''}\n")


class SllmServer(ThreadingHTTPServer):
    daemon_threads = True

    def __init__(self, address: tuple[str, int], handler: type, gate: Gate):
        self.gate = gate
        super().__init__(address, handler)

    def server_close(self) -> None:
        super().server_close()
        self.gate.shutdown()


def make_server(
    host: str,
    port: int,
    backend: Any,
    *,
    api_key: str | None,
    deadline_sec: float = DEADLINE_SEC,
    repair_min_sec: float = REPAIR_MIN_SEC,
    max_waiting: int = MAX_WAITING,
    prompt_version: str = PROMPT_VERSION,
) -> SllmServer:
    """api_key=None(인증 끔)은 실제로 묶인 주소가 루프백일 때만 허용한다."""
    check_prompt_version(prompt_version)  # 모르는 버전은 기본값으로 바꾸지 않고 거부
    if api_key is not None:
        check_key(api_key)
    if not deadline_sec > 0 or repair_min_sec < 0:
        raise ValueError("deadline_sec는 0보다 크고 repair_min_sec는 0 이상이어야 합니다")
    gate = Gate(max_waiting)
    attrs = {
        "backend": backend,
        "key_digest": key_digest(api_key) if api_key is not None else None,
        "deadline_sec": deadline_sec,
        "repair_min_sec": repair_min_sec,
        "prompt_version": prompt_version,
        "gate": gate,
    }
    handler = type("BoundHandler", (Handler,), attrs)
    server = SllmServer((host, port), handler, gate)
    if api_key is None and not is_loopback(server.server_address[0]):
        server.server_close()
        raise ValueError("인증 없이 열 수 있는 주소는 루프백(127.0.0.1 등)뿐입니다")
    return server


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="sLLM 추론 API (연결 시험용)")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8765)
    parser.add_argument(
        "--preload",
        action="store_true",
        help="hf 전용(예전 옵션). 이제 hf는 항상 시작할 때 모델을 미리 불러온다",
    )
    parser.add_argument(
        "--allow-no-auth",
        action="store_true",
        help=f"{KEY_ENV} 없이 인증을 끈다. 루프백 주소에서만 허용(시험용)",
    )
    parser.add_argument("--deadline-sec", type=float, default=DEADLINE_SEC)
    parser.add_argument("--repair-min-sec", type=float, default=REPAIR_MIN_SEC)
    parser.add_argument("--max-waiting", type=int, default=MAX_WAITING)
    add_backend_args(parser)
    args = parser.parse_args(argv)

    api_key = os.environ.get(KEY_ENV, "").strip() or None
    if api_key is None and not args.allow_no_auth:
        parser.error(f"{KEY_ENV} 환경 변수가 필요합니다(루프백 시험은 --allow-no-auth)")
    if api_key is not None:
        try:
            check_key(api_key)
        except ValueError as exc:
            parser.error(str(exc))
    backend = build_backend(args)
    if args.preload and not hasattr(backend, "preload"):
        parser.error("--preload는 --backend hf에서만 쓸 수 있습니다")
    if hasattr(backend, "preload"):  # 로드 시간은 기한으로 막을 수 없어 시작 때 끝낸다
        try:
            print(f"모델 미리 불러오기: {backend.preload():.1f}초", flush=True)
        except BackendError as exc:
            print(f"모델을 불러오지 못해 서버를 열지 않습니다: {exc.code}", file=sys.stderr)
            return 1
    try:
        server = make_server(
            args.host,
            args.port,
            backend,
            api_key=api_key,
            deadline_sec=args.deadline_sec,
            repair_min_sec=args.repair_min_sec,
            max_waiting=args.max_waiting,
            prompt_version=args.prompt_version,
        )
    except ValueError as exc:
        parser.error(str(exc))
    auth = "켬" if api_key else "꺼짐(루프백 시험용)"
    print(
        f"sLLM 서버: http://{args.host}:{args.port} (backend={args.backend}, 인증 {auth}, "
        f"기한 {args.deadline_sec:g}초, {args.prompt_version})",
        flush=True,
    )
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
