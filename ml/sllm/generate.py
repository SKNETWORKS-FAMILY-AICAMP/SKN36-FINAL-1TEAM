"""질문 + context/facts → 공통 응답 6키. Orchestrator가 부를 함수 (temp-2).

    from sllm.generate import generate
    generate("understand_question", "미국에 낼 세럼에 성분A 넣어도 돼?",
             context={"project": {"market_country": "US", "product_type": "세럼"},
                      "ingredient_candidates": [...], "recent_ingredients": []},
             backend="mock")
    → {"task", "text", "data", "model", "mode", "latency_ms"}

실패는 SllmError(code)로 알린다(HTTP 서버에서는 오류 응답). 실제 모델이 실패해도 mock 답으로
바꾸지 않는다. 생성 태스크에 facts가 비면 모델을 부르지 않고 status=insufficient_evidence를
돌려준다. status=ok는 인용 형식이 맞다는 뜻이지 근거 검증 통과가 아니다.

명령줄:
    uv run python -m sllm.generate --task understand_question --question "..." \
        --context context.json --backend mock
"""

from __future__ import annotations

import argparse
import json
import re
import sys
import time
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any

from sllm.backends import (
    DEFAULT_MODEL,
    BackendError,
    HFBackend,
    HFConfig,
    get_backend,
    resolve_revision,
)
from sllm.prompts import (
    PROMPT_VERSION,
    PROMPT_VERSIONS,
    build_messages,
    check_prompt_version,
    messages_digest,
)
from sllm.schema import (
    CONTRACT,
    INSUFFICIENT,
    INSUFFICIENT_TEXT,
    TASKS,
    UNDERSTAND,
    SllmError,
    adapt_context,
    adapt_facts,
    check_question,
    check_task,
    invalid,
    parse_citations,
    response,
    validate_understanding,
)

FAILURE_MESSAGES = {
    "json_parse": "모델 출력이 JSON이 아닙니다",
    "schema_validation": "모델 출력이 형식 검사를 통과하지 못했습니다",
    "citation_missing": "모델 답에 근거 표시가 없습니다",
    "unknown_citation": "모델 답이 받지 않은 근거를 인용했습니다",
    "empty_output": "모델 답이 비어 있습니다",
    "incomplete_output": "모델 답이 중간에 끊겼습니다",
    "citation_format": "모델 답의 근거 표시 형식이 틀렸습니다",
}


@dataclass
class Run:
    """실행 기록. 응답 6키 밖의 정보(revision, 종료 사유, 원시 생성문 등)는 여기에만 둔다."""

    task: str
    backend: str
    mode: str
    model: str | None = None
    revision: str | None = None  # None = 확인하지 못함
    model_invoked: bool = False  # 모델(또는 목업)을 실제로 불렀는지
    outcome: str = "failed"  # generated / code_insufficient / mock / failed
    raw_text: str | None = None
    finish_reason: str | None = None
    error_code: str | None = None
    problems: list[str] = field(default_factory=list)
    latency_ms: int | None = None
    load_sec: float | None = None
    generate_sec: float | None = None
    request_sec: float | None = None
    response: dict[str, Any] | None = None
    grounding_checked: bool = False  # 근거 충실도는 검증하지 않았다
    contract: str = CONTRACT
    prompt_version: str = PROMPT_VERSION
    # Hash of the complete messages actually passed to the backend.
    messages_sha: str | None = None

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


_FENCE = re.compile(r"^```(?:json)?\s*(.*?)\s*```$", re.DOTALL)


def _parse_json(text: str) -> Any:
    body = text.strip()
    fenced = _FENCE.match(body)
    return json.loads(fenced.group(1) if fenced else body)


def _fail(rec: Run, code: str, problems: list[str] | None = None) -> SllmError:
    rec.error_code, rec.outcome = code, "failed"
    rec.problems = problems or []
    err = SllmError(code, FAILURE_MESSAGES.get(code, "모델 호출에 실패했습니다"), rec.problems)
    err.run = rec
    return err


def run(
    task: str,
    question: str,
    *,
    context: dict[str, Any] | None = None,
    facts: dict[str, Any] | None = None,
    backend: str | Any = "mock",
    prompt_version: str = PROMPT_VERSION,
    **backend_kwargs: Any,
) -> Run:
    """한 번 실행하고 기록을 돌려준다. 실패하면 SllmError(err.run에 기록)를 낸다."""
    start = time.perf_counter()
    check_prompt_version(prompt_version)
    check_task(task)
    question = check_question(question)
    if task == UNDERSTAND:
        if facts not in (None, {}) and adapt_facts(facts):
            raise invalid("질문 이해에는 facts를 보내지 않습니다(null)")
        ctx, items = adapt_context(context), []
    else:
        adapt_context(context)  # 모양만 검사한다. 생성 태스크 프롬프트는 context를 쓰지 않는다
        ctx, items = {}, adapt_facts(facts)

    impl = get_backend(backend, **backend_kwargs) if isinstance(backend, str) else backend
    config = getattr(impl, "config", None)
    rec = Run(
        task=task,
        backend=impl.name,
        mode=impl.mode,
        model=getattr(config, "model", None),
        prompt_version=prompt_version,
    )
    if impl.name == "mock":
        rec.model = "mock"

    def finish(text: str | None, data: dict[str, Any], outcome: str) -> Run:
        rec.latency_ms = round((time.perf_counter() - start) * 1000)
        rec.outcome = outcome
        rec.response = response(task, text, data, rec.model or "", rec.mode, rec.latency_ms)
        return rec

    if task != UNDERSTAND and not items:
        return finish(
            INSUFFICIENT_TEXT, {"status": INSUFFICIENT, "used_fact_ids": []}, "code_insufficient"
        )

    messages = build_messages(
        task, question, context=ctx, facts=items, prompt_version=prompt_version
    )
    rec.messages_sha = messages_digest(messages)
    try:
        rec.model_invoked = True
        gen = impl.generate(task, messages, ctx, items)
    except BackendError as exc:
        for key, value in exc.timing.items():
            setattr(rec, key, value)
        rec.latency_ms = round((time.perf_counter() - start) * 1000)
        raise _fail(rec, exc.code, [exc.detail] if exc.detail else []) from None
    except Exception as exc:  # 백엔드의 예상 못 한 실패도 기록을 남긴다(내용은 숨김)
        rec.latency_ms = round((time.perf_counter() - start) * 1000)
        raise _fail(rec, "generate_failed", [type(exc).__name__]) from None

    rec.model, rec.revision = gen.model, gen.revision
    rec.raw_text, rec.finish_reason = gen.text, gen.finish_reason
    rec.load_sec, rec.generate_sec, rec.request_sec = (
        gen.load_sec,
        gen.generate_sec,
        gen.request_sec,
    )
    rec.latency_ms = round((time.perf_counter() - start) * 1000)
    outcome = "mock" if rec.mode == "mock" else "generated"

    if not gen.text.strip():
        raise _fail(rec, "empty_output")
    if gen.finish_reason != "stop":
        # 중단된 답은 형식이 우연히 맞아도 완성된 답으로 쓰지 않는다
        raise _fail(rec, "incomplete_output", [f"종료 사유: {gen.finish_reason or '알 수 없음'}"])
    if task == UNDERSTAND:
        try:
            data = _parse_json(gen.text)
        except json.JSONDecodeError as exc:
            raise _fail(rec, "json_parse", [str(exc)]) from None
        problems = validate_understanding(data, ctx["allowed_ids"])
        if problems:
            raise _fail(rec, "schema_validation", problems)
        return finish(None, data, outcome)

    data, code, problems = parse_citations(gen.text, [f["fact_id"] for f in items])
    if code:
        raise _fail(rec, code, problems)
    return finish(gen.text, data, outcome)


def generate(
    task: str,
    question: str,
    *,
    context: dict[str, Any] | None = None,
    facts: dict[str, Any] | None = None,
    backend: str | Any = "mock",
    prompt_version: str = PROMPT_VERSION,
    **backend_kwargs: Any,
) -> dict[str, Any]:
    """공통 응답 6키를 돌려준다. 실패는 SllmError."""
    return run(
        task,
        question,
        context=context,
        facts=facts,
        backend=backend,
        prompt_version=prompt_version,
        **backend_kwargs,
    ).response


def _read_json(path: Path | None) -> Any:
    return json.loads(path.read_text(encoding="utf-8")) if path else None


def build_backend(args: argparse.Namespace) -> str | Any:
    if args.backend != "hf":
        return args.backend
    return HFBackend(
        HFConfig(
            model=args.model,
            revision=resolve_revision(args.model, args.revision),
            device=args.device,
            dtype=args.dtype,
            max_new_tokens=args.max_new_tokens,
            max_time=args.max_time,
        )
    )


def add_backend_args(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("--backend", default="mock", choices=["mock", "hf", "remote"])
    parser.add_argument("--model", default=DEFAULT_MODEL, help="hf 전용")
    parser.add_argument("--revision", default="", help="hf 전용, 비우면 고정 revision")
    parser.add_argument("--device", default="cpu", help="hf 전용")
    parser.add_argument("--dtype", default="float32", help="hf 전용")
    parser.add_argument("--max-new-tokens", type=int, default=512, help="hf 전용")
    parser.add_argument("--max-time", type=float, default=300.0, help="hf 전용, 보조 제한")
    parser.add_argument(
        "--prompt-version",
        default=PROMPT_VERSION,
        choices=list(PROMPT_VERSIONS),
        help="프롬프트 버전(prompt-v4는 초안)",
    )


def main(argv: list[str] | None = None) -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    parser = argparse.ArgumentParser(description="sLLM 답 생성 (temp-2)")
    parser.add_argument("--task", required=True, choices=list(TASKS))
    parser.add_argument("--question", required=True)
    parser.add_argument("--context", type=Path, help="질문 이해용 context JSON 파일")
    parser.add_argument("--facts", type=Path, help='{"items": [...]} JSON 파일')
    parser.add_argument("--record", action="store_true", help="응답 대신 실행 기록 전체 출력")
    add_backend_args(parser)
    args = parser.parse_args(argv)

    try:
        rec = run(
            args.task,
            args.question,
            context=_read_json(args.context),
            facts=_read_json(args.facts),
            backend=build_backend(args),
            prompt_version=args.prompt_version,
        )
    except SllmError as err:
        out = err.run.to_dict() if (args.record and err.run) else err.to_body()
        print(json.dumps(out, ensure_ascii=False, indent=1))
        return 2
    print(json.dumps(rec.to_dict() if args.record else rec.response, ensure_ascii=False, indent=1))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
