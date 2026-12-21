"""로컬 연결 시험용 추론 API (temp-2). 운영 서버가 아니다.

    uv run python -m sllm.server --backend mock --port 8765
    uv run python -m sllm.server --backend hf --preload   # 시작할 때 모델을 미리 불러옴
    POST /generate  {"task", "question", "context", "facts"} → 공통 응답 6키
    GET  /health    모델을 불러오거나 생성하지 않는다

표준 라이브러리 ThreadingHTTPServer를 쓴다. Python 문서도 운영용으로 권하지 않으므로
RunPod 운영 위치·경로는 박소희님과 정한 뒤 다시 결정한다(임시 경로 /generate).

오류 응답(임시안): {"error": {"code", "message"}}
- 422 잘못된 요청(invalid_request, input_too_long), 400 본문 길이 오류·짧은 본문,
  408 본문 읽기 시간 초과, 411 길이 정보 없음, 413 본문이 너무 큼
- 502 모델 응답·형식 실패, 504 시간 초과, 500 그 밖의 서버 오류
메시지에 질문·사실·키·내부 예외 내용을 넣지 않는다. 요청 본문은 로그에 남기지 않는다.

hf 백엔드는 모델 로드·생성을 한 번에 하나씩 한다. 클라이언트가 기다리다 끊어도 이미 시작한
모델 계산은 멈추지 않는다(max_time은 보조 제한일 뿐 강제 종료가 아니다).
"""

from __future__ import annotations

import argparse
import json
import sys
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any

from sllm.generate import add_backend_args, build_backend, run
from sllm.schema import SllmError, invalid

MAX_BODY_BYTES = 1_000_000
READ_TIMEOUT_SEC = 30
REQUEST_KEYS = {"task", "question", "context", "facts"}


def handle_generate(payload: Any, backend: Any) -> tuple[int, dict[str, Any]]:
    """요청 본문(JSON 값) → (HTTP 상태, 응답 본문). 서버 없이도 시험할 수 있게 분리했다."""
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
            backend=backend,
        )
    except SllmError as err:
        return err.http_status, err.to_body()
    except Exception:  # 내부 예외 내용은 응답에 넣지 않는다
        return 500, {"error": {"code": "internal_error", "message": "서버 오류"}}
    return 200, rec.response


class Handler(BaseHTTPRequestHandler):
    backend: Any = "mock"
    timeout = READ_TIMEOUT_SEC  # 요청 읽기 시간 제한

    def _send(self, status: int, body: dict[str, Any]) -> None:
        data = json.dumps(body, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self) -> None:  # noqa: N802
        if self.path != "/health":
            self._send(404, {"error": {"code": "not_found", "message": "없는 경로"}})
            return
        backend = self.backend
        self._send(
            200,
            {
                "status": "ok",
                "backend": backend if isinstance(backend, str) else backend.name,
                "mode": "mock" if backend == "mock" else getattr(backend, "mode", None),
            },
        )

    def do_POST(self) -> None:  # noqa: N802
        if self.path != "/generate":
            self._send(404, {"error": {"code": "not_found", "message": "없는 경로"}})
            return
        try:
            length = int(self.headers.get("Content-Length", ""))
        except ValueError:
            self._send(411, {"error": {"code": "invalid_request", "message": "길이 정보 없음"}})
            return
        if length < 0:
            self._send(400, {"error": {"code": "invalid_request", "message": "길이 정보가 틀림"}})
            return
        if length > MAX_BODY_BYTES:
            self._send(413, {"error": {"code": "invalid_request", "message": "본문이 너무 큼"}})
            return
        try:
            raw = self.rfile.read(length)
        except TimeoutError:  # 읽기 시간 제한(READ_TIMEOUT_SEC)
            self._send(
                408, {"error": {"code": "invalid_request", "message": "본문 읽기 시간 초과"}}
            )
            return
        if len(raw) < length:
            self._send(
                400, {"error": {"code": "invalid_request", "message": "본문이 길이보다 짧음"}}
            )
            return
        try:
            payload = json.loads(raw or b"null")
        except (ValueError, UnicodeDecodeError):
            body = invalid("요청 본문이 JSON이 아닙니다").to_body()
            self._send(HTTPStatus.UNPROCESSABLE_ENTITY, body)
            return
        status, body = handle_generate(payload, self.backend)
        self._send(status, body)

    def log_message(self, format: str, *args: Any) -> None:  # noqa: A002
        # 경로·상태만 남긴다(본문은 남기지 않음)
        sys.stderr.write(f"{self.command} {self.path} {args[1] if len(args) > 1 else ''}\n")


def make_server(host: str, port: int, backend: Any) -> ThreadingHTTPServer:
    handler = type("BoundHandler", (Handler,), {"backend": backend})
    return ThreadingHTTPServer((host, port), handler)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="sLLM 로컬 연결 시험용 추론 API")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8765)
    parser.add_argument(
        "--preload",
        action="store_true",
        help="hf 전용: 시작할 때 모델을 미리 불러온다(첫 요청 로드 시간만 줄고 생성 시간은 그대로)",
    )
    add_backend_args(parser)
    args = parser.parse_args(argv)
    backend = build_backend(args)
    if args.preload:
        if not hasattr(backend, "preload"):
            parser.error("--preload는 --backend hf에서만 쓸 수 있습니다")
        print(f"모델 미리 불러오기: {backend.preload():.1f}초", flush=True)
    server = make_server(args.host, args.port, backend)
    print(f"sLLM 시험 서버: http://{args.host}:{args.port} (backend={args.backend})", flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
