"""질문 + context/facts → 공통 응답(필수 6키 + 선택 키). Orchestrator가 부를 함수 (temp-3).

    from sllm.generate import generate
    generate("understand_question", "미국에 낼 세럼에 성분A 넣어도 돼?",
             context={"project": {"market_country": "US", "product_type": "세럼"},
                      "ingredient_candidates": [...], "recent_ingredients": []},
             backend="mock")
    → {"task", "text", "data", "model", "mode", "latency_ms"}

응답 선택 키(계약 #114): prompt_version은 실제로 프롬프트를 만들어 모델을 부른 답(outcome
generated)에만 넣는다(mock · code_insufficient는 뺀다). 복구가 있어도 처음 프롬프트 버전이다.
adapter_version은 mode=finetuned 백엔드가 실제 설정값(adapter_version 속성)을 가질 때만 넣는다.
as_of_date(판정 기준일)는 모든 태스크에서 받아 형식을 검사하고, v4 생성 태스크 입력에만 넣는다.

실패는 SllmError(code)로 알린다(HTTP 서버에서는 오류 응답). 실제 모델이 실패해도 mock 답으로
바꾸지 않는다. 생성 태스크에 facts가 비면 모델을 부르지 않고 status=insufficient_evidence를
돌려준다. status=ok는 인용 형식이 맞다는 뜻이지 근거 검증 통과가 아니다.

형식 복구(repair=True, 기본 꺼짐): 질문 이해 답이 JSON으로 읽히지 않거나 형식 문제(추가·빠진
키, 칸 타입)만 있을 때 repair-v1 지시로 1번만 다시 부른다. 값(intent·국가·함량) 문제나 내용
문제(후보 밖 ID 등)가 하나라도 있으면 복구하지 않는다. 복구 답이 처음 답의 맞던 값을 바꾸면
실패다. 처음 답을 JSON으로 읽지 못했으면 값 보존은 확인할 수 없다(repair_check=unverifiable).
복구 여부는 실행 기록(Run)에만 남기고 응답에는 넣지 않는다. 기본값은 repair=False라
베이스 비교 기록(run_base)은 바뀌지 않는다.

기한(deadline): service.py가 넘긴다. 기한이 지나면 timeout(504)이고, 기한 뒤에 끝난 정상 답도
돌려주지 않는다. 남은 시간이 repair_min_sec보다 적으면 복구를 시작하지 않는다.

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
    INPUT_TOO_LONG,
    BackendError,
    Deadline,
    HFBackend,
    HFConfig,
    get_backend,
    resolve_revision,
)
from sllm.prompts import (
    PROMPT_VERSION,
    PROMPT_VERSIONS,
    REPAIR_VERSION,
    build_messages,
    build_repair_messages,
    check_prompt_version,
    messages_digest,
    uses_as_of_date,
)
from sllm.schema import (
    CONTRACT,
    FORMAT,
    INSUFFICIENT,
    INSUFFICIENT_TEXTS,
    TASKS,
    UNDERSTAND,
    UNDERSTANDING_KEYS,
    SllmError,
    adapt_context,
    adapt_facts,
    check_as_of_date,
    check_question,
    check_task,
    invalid,
    parse_citations,
    response,
    understanding_problems,
)

REPAIR_MIN_SEC = 3.0  # 복구를 시작하려면 남아 있어야 하는 시간(어림값, 실측 아님)

FAILURE_MESSAGES = {
    "json_parse": "모델 출력이 JSON이 아닙니다",
    "schema_validation": "모델 출력이 형식 검사를 통과하지 못했습니다",
    "citation_missing": "모델 답에 근거 표시가 없습니다",
    "unknown_citation": "모델 답이 받지 않은 근거를 인용했습니다",
    "empty_output": "모델 답이 비어 있습니다",
    "incomplete_output": "모델 답이 중간에 끊겼습니다",
    "citation_format": "모델 답의 근거 표시 형식이 틀렸습니다",
    "timeout": "제한 시간을 넘었습니다",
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
    adapter_version: str | None = None  # mode=finetuned 백엔드의 실제 설정값만
    as_of_date: str | None = None  # 받은 판정 기준일(검사를 마친 YYYY-MM-DD)
    as_of_date_used: bool = False  # 모델 입력에 실제로 넣었는지(v4 생성 태스크만)
    # 백엔드에 넘긴 messages의 sha256(prompts.messages_digest). 모델을 부르지 않아 메시지를
    # 만들지 않았으면 None. 토크나이저 적용 뒤 토큰 해시는 아니다.
    messages_sha: str | None = None
    # 형식 복구(repair=True일 때만). raw_text · finish_reason · *_sec는 처음 생성 기준이다.
    repair_version: str | None = None  # 복구를 켠 실행만
    repair_attempted: bool = False  # 복구 호출을 실제로 했는지
    # ok / failed / changed_value / skipped_time / skipped_too_long / None(복구 대상 아님)
    repair_result: str | None = None
    repair_check: str | None = None  # preserved(맞던 값 그대로) / unverifiable(처음 답 못 읽음)
    repair_new_fields: list[str] = field(default_factory=list)  # 처음에 없거나 틀렸던 칸
    first_error_code: str | None = None
    first_problems: list[str] = field(default_factory=list)
    repair_messages_sha: str | None = None
    repair_raw_text: str | None = None
    repair_finish_reason: str | None = None
    repair_generate_sec: float | None = None
    repair_request_sec: float | None = None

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
    as_of_date: Any = None,
    repair: bool = False,
    deadline: Deadline | None = None,
    repair_min_sec: float = REPAIR_MIN_SEC,
    **backend_kwargs: Any,
) -> Run:
    """한 번 실행하고 기록을 돌려준다. 실패하면 SllmError(err.run에 기록)를 낸다."""
    start = time.perf_counter()
    check_prompt_version(prompt_version)  # 모르는 버전은 기본값으로 바꾸지 않고 거부
    check_task(task)
    question = check_question(question)
    as_of = check_as_of_date(as_of_date)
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
        as_of_date=as_of,
        repair_version=REPAIR_VERSION if repair else None,
    )
    if impl.name == "mock":
        rec.model = "mock"
    if impl.mode == "finetuned":  # 환경 변수만으로 학습 모델이라고 주장하지 않는다
        rec.adapter_version = getattr(impl, "adapter_version", None) or None

    def finish(text: str | None, data: dict[str, Any], outcome: str) -> Run:
        if deadline is not None and deadline.expired():  # 기한 뒤에 끝난 답은 돌려주지 않는다
            rec.latency_ms = round((time.perf_counter() - start) * 1000)
            raise _fail(rec, "timeout", ["기한 뒤에 끝남"])
        rec.latency_ms = round((time.perf_counter() - start) * 1000)
        rec.outcome = outcome
        rec.response = response(
            task,
            text,
            data,
            rec.model or "",
            rec.mode,
            rec.latency_ms,
            adapter_version=rec.adapter_version,
            prompt_version=rec.prompt_version if outcome == "generated" else None,
        )
        return rec

    if task != UNDERSTAND and not items:
        return finish(
            INSUFFICIENT_TEXTS[task],
            {"status": INSUFFICIENT, "used_fact_ids": []},
            "code_insufficient",
        )

    use_date = as_of is not None and uses_as_of_date(task, prompt_version)
    messages = build_messages(
        task,
        question,
        context=ctx,
        facts=items,
        prompt_version=prompt_version,
        as_of_date=as_of if use_date else None,
    )
    rec.as_of_date_used = use_date
    rec.messages_sha = messages_digest(messages)  # 생성이 실패해도 남는다
    gen = _call_backend(rec, impl, task, messages, ctx, items, deadline, start)
    rec.model, rec.revision = gen.model, gen.revision
    rec.raw_text, rec.finish_reason = gen.text, gen.finish_reason
    rec.load_sec, rec.generate_sec, rec.request_sec = (
        gen.load_sec,
        gen.generate_sec,
        gen.request_sec,
    )
    rec.latency_ms = round((time.perf_counter() - start) * 1000)
    outcome = "mock" if rec.mode == "mock" else "generated"
    _check_finished(rec, gen, deadline)

    if task == UNDERSTAND:
        original, code, problems, repairable = _judge_understanding(gen.text, ctx["allowed_ids"])
        if code is None:
            return finish(None, original, outcome)
        if not (repair and repairable):
            raise _fail(rec, code, problems)
        data = _repair(
            rec,
            impl,
            messages,
            ctx,
            gen.text,
            original,
            code,
            problems,
            deadline,
            repair_min_sec,
            start,
        )
        return finish(None, data, outcome)

    data, code, problems = parse_citations(gen.text, [f["fact_id"] for f in items])
    if code:  # 생성 태스크의 인용 문제는 내용 검사라 복구하지 않는다
        raise _fail(rec, code, problems)
    return finish(gen.text, data, outcome)


def _call_backend(
    rec: Run,
    impl: Any,
    task: str,
    messages: list[dict[str, str]],
    ctx: dict[str, Any],
    items: list[dict[str, Any]],
    deadline: Deadline | None,
    start: float,
) -> Any:
    """백엔드를 부른다. 실패는 기록을 붙인 SllmError로 바꾼다. 기한이 있을 때만 넘긴다."""
    if deadline is not None and deadline.expired():
        rec.latency_ms = round((time.perf_counter() - start) * 1000)
        raise _fail(rec, "timeout", ["모델 호출 전 기한 초과"])
    try:
        rec.model_invoked = True
        if deadline is None:
            return impl.generate(task, messages, ctx, items)
        return impl.generate(task, messages, ctx, items, deadline=deadline)
    except BackendError as exc:
        for key, value in exc.timing.items():
            setattr(rec, key, value)
        rec.latency_ms = round((time.perf_counter() - start) * 1000)
        raise _fail(rec, exc.code, [exc.detail] if exc.detail else []) from None
    except Exception as exc:  # 백엔드의 예상 못 한 실패도 기록을 남긴다(내용은 숨김)
        rec.latency_ms = round((time.perf_counter() - start) * 1000)
        raise _fail(rec, "generate_failed", [type(exc).__name__]) from None


def _check_finished(rec: Run, gen: Any, deadline: Deadline | None) -> None:
    """빈 답·중단된 답·기한 초과를 거른다(복구 대상 아님)."""
    if deadline is not None and (deadline.expired() or gen.finish_reason == "time"):
        raise _fail(rec, "timeout", [f"종료 사유: {gen.finish_reason or '알 수 없음'}"])
    if not gen.text.strip():
        raise _fail(rec, "empty_output")
    if gen.finish_reason != "stop":
        # 중단된 답은 형식이 우연히 맞아도 완성된 답으로 쓰지 않는다
        raise _fail(rec, "incomplete_output", [f"종료 사유: {gen.finish_reason or '알 수 없음'}"])


def _judge_understanding(
    text: str, allowed_ids: list[str]
) -> tuple[Any, str | None, list[str], bool]:
    """(읽은 값, 오류 코드, 문제 목록, 형식만 틀려 복구할 수 있는지)."""
    try:
        data = _parse_json(text)
    except json.JSONDecodeError as exc:
        return (
            None,
            "json_parse",
            [f"JSON으로 읽을 수 없습니다(줄 {exc.lineno}, 칸 {exc.colno})"],
            True,
        )
    found = understanding_problems(data, allowed_ids)
    if not found:
        return data, None, [], False
    kinds = {kind for kind, _, _ in found}
    repairable = kinds == {FORMAT}  # 값·내용 문제가 섞이면 복구하지 않는다
    return data, "schema_validation", [msg for _, _, msg in found], repairable


def _repair(
    rec: Run,
    impl: Any,
    messages: list[dict[str, str]],
    ctx: dict[str, Any],
    failed_text: str,
    original: Any,
    code: str,
    problems: list[str],
    deadline: Deadline | None,
    repair_min_sec: float,
    start: float,
) -> dict[str, Any]:
    """형식 실패를 1번만 고친다. 성공하면 고친 data, 아니면 SllmError."""
    rec.first_error_code, rec.first_problems = code, list(problems)
    if deadline is not None and deadline.remaining() < repair_min_sec:
        rec.repair_result = "skipped_time"
        if deadline.expired():
            raise _fail(rec, "timeout", ["복구 전 기한 초과"])
        raise _fail(rec, code, problems)

    repair_messages = build_repair_messages(messages, failed_text, problems)
    rec.repair_messages_sha = messages_digest(repair_messages)
    shadow = Run(task=rec.task, backend=rec.backend, mode=rec.mode)  # 복구 호출 시간만 따로 받는다
    rec.repair_attempted = True
    try:
        gen = _call_backend(shadow, impl, UNDERSTAND, repair_messages, ctx, [], deadline, start)
    except SllmError as err:
        rec.repair_generate_sec, rec.repair_request_sec = shadow.generate_sec, shadow.request_sec
        rec.latency_ms = shadow.latency_ms
        if err.code == INPUT_TOO_LONG:  # 복구 입력이 길면 처음 실패를 그대로 알린다
            rec.repair_result = "skipped_too_long"
            raise _fail(rec, code, problems) from None
        rec.repair_result = "failed"
        raise _fail(rec, err.code, err.problems) from None

    rec.repair_raw_text, rec.repair_finish_reason = gen.text, gen.finish_reason
    rec.repair_generate_sec, rec.repair_request_sec = gen.generate_sec, gen.request_sec
    rec.latency_ms = round((time.perf_counter() - start) * 1000)
    rec.repair_result = "failed"  # 아래 검사를 모두 통과하면 ok로 바꾼다
    _check_finished(rec, gen, deadline)
    repaired, new_code, new_problems, _ = _judge_understanding(gen.text, ctx["allowed_ids"])
    if new_code:
        raise _fail(rec, new_code, new_problems)

    if isinstance(original, dict):
        broken = {
            f
            for kind, f, _ in understanding_problems(original, ctx["allowed_ids"])
            if kind == FORMAT and f
        }
        kept = [k for k in UNDERSTANDING_KEYS if k in original and k not in broken]
        changed = [k for k in kept if repaired.get(k) != original[k]]
        rec.repair_new_fields = [k for k in UNDERSTANDING_KEYS if k not in kept]
        if changed:
            rec.repair_result = "changed_value"
            raise _fail(rec, "schema_validation", [f"복구가 처음 답의 값을 바꿨습니다: {changed}"])
        rec.repair_check = "preserved"
    else:
        rec.repair_new_fields = list(UNDERSTANDING_KEYS)
        rec.repair_check = "unverifiable"
    rec.repair_result = "ok"
    return repaired


def generate(
    task: str,
    question: str,
    *,
    context: dict[str, Any] | None = None,
    facts: dict[str, Any] | None = None,
    backend: str | Any = "mock",
    prompt_version: str = PROMPT_VERSION,
    as_of_date: str | None = None,
    **backend_kwargs: Any,
) -> dict[str, Any]:
    """공통 응답(필수 6키 + 값이 있는 선택 키)을 돌려준다. 실패는 SllmError."""
    return run(
        task,
        question,
        context=context,
        facts=facts,
        backend=backend,
        prompt_version=prompt_version,
        as_of_date=as_of_date,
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
    parser = argparse.ArgumentParser(description="sLLM 답 생성 (temp-3)")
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
