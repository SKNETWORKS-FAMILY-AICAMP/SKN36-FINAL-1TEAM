"""질문 + 사실 자료 → 답. Orchestrator가 부를 함수(임시 형식).

    from sllm.generate import generate
    result = generate("ingredient_consult", "나이아신아마이드는 어떤 성분이야?",
                      facts={"items": [...]}, backend="mock")
    result.to_dict()

명령줄:
    uv run python -m sllm.generate --task ingredient_consult --question "..." \
        --facts facts.json --backend mock
"""

from __future__ import annotations

import argparse
import json
import sys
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
from sllm.prompts import build_messages
from sllm.schema import (
    EMPTY_OUTPUT,
    INCOMPLETE_OUTPUT,
    MISSING_FACTS,
    NEEDS_FACTS,
    QUERY,
    TASKS,
    Result,
    adapt_facts,
    check_question,
    check_task,
    parse_understanding,
)


def generate(
    task: str,
    question: str,
    facts: dict[str, Any] | None = None,
    backend: str | Any = "mock",
    **backend_kwargs: Any,
) -> Result:
    """잘못된 입력(모르는 태스크, 빈 질문, 틀린 사실 형식)은 예외를 낸다.

    모델 쪽 실패는 예외 대신 Result.error로 돌려준다. 실제 백엔드가 실패해도 mock으로
    바꾸지 않는다. 답이 나와도 근거 준수는 검증하지 않았다(grounding_checked=False).
    """
    check_task(task)
    question = check_question(question)
    items = adapt_facts(facts)
    impl = get_backend(backend, **backend_kwargs) if isinstance(backend, str) else backend
    config = getattr(impl, "config", None)
    result = Result(
        task=task,
        backend=impl.name,
        model=getattr(config, "model", None),
        revision=None,
    )
    if task in NEEDS_FACTS and not items:
        result.error = MISSING_FACTS
        result.problems = ["이 태스크는 사실 자료가 있어야 답합니다"]
        return result

    messages = build_messages(task, question, items)
    try:
        gen = impl.generate(task, messages)
    except BackendError as exc:
        result.error = exc.code
        result.problems = [exc.detail] if exc.detail else []
        for key, value in exc.timing.items():
            setattr(result, key, value)
        return result

    result.model = gen.model
    result.revision = gen.revision
    result.text = gen.text
    result.finish_reason = gen.finish_reason
    result.load_sec = gen.load_sec
    result.generate_sec = gen.generate_sec
    result.request_sec = gen.request_sec
    if not gen.text.strip():
        result.error = EMPTY_OUTPUT
    elif gen.finish_reason != "stop":
        # 중단된 답은 JSON이 우연히 맞아도 완성된 답으로 쓰지 않는다
        result.error = INCOMPLETE_OUTPUT
        result.problems = [f"종료 사유: {gen.finish_reason or '알 수 없음'}"]
    elif task == QUERY:
        result.data, result.error, result.problems = parse_understanding(gen.text)
    return result


def main(argv: list[str] | None = None) -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    parser = argparse.ArgumentParser(description="sLLM 답 생성 (#023 연결 시험)")
    parser.add_argument("--task", required=True, choices=list(TASKS))
    parser.add_argument("--question", required=True)
    parser.add_argument("--facts", type=Path, help='{"items": [...]} JSON 파일')
    parser.add_argument("--backend", default="mock", choices=["mock", "hf", "remote"])
    parser.add_argument("--model", default=DEFAULT_MODEL, help="hf 전용")
    parser.add_argument("--revision", default="", help="hf 전용, 비우면 고정 revision")
    parser.add_argument("--device", default="cpu", help="hf 전용")
    parser.add_argument("--dtype", default="float32", help="hf 전용")
    parser.add_argument("--max-new-tokens", type=int, default=512, help="hf 전용")
    parser.add_argument("--max-time", type=float, default=300.0, help="hf 전용, 보조 제한")
    args = parser.parse_args(argv)

    facts = json.loads(args.facts.read_text(encoding="utf-8")) if args.facts else None
    backend: str | Any = args.backend
    if args.backend == "hf":
        backend = HFBackend(
            HFConfig(
                model=args.model,
                revision=resolve_revision(args.model, args.revision),
                device=args.device,
                dtype=args.dtype,
                max_new_tokens=args.max_new_tokens,
                max_time=args.max_time,
            )
        )
    result = generate(args.task, args.question, facts, backend=backend)
    print(json.dumps(result.to_dict(), ensure_ascii=False, indent=1))
    return 0 if result.ok else 2


if __name__ == "__main__":
    raise SystemExit(main())
