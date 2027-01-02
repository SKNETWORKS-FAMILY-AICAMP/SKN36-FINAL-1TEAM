"""sLLM 호출 모듈(ml/sllm)을 부르고, 나눠 부른 답을 하나로 합친다.

요청은 데이터 담당 함수가 만든 JSON 그대로 넘긴다. 성분이 2개이거나 카드 결과 항목이 많으면
요청이 여러 개이며 동시에 부른다.
"""

import asyncio
import logging
from collections.abc import Awaitable, Callable, Mapping, Sequence
from typing import Any

from backend.app.ai.schemas import AnswerStatus, RunResult

logger = logging.getLogger(__name__)

Call = Callable[..., Awaitable[dict[str, Any]]]

PARTIAL_WARNING = "일부 내용은 확인하지 못해 보여 드리지 않았어요."
NO_EVIDENCE = "이 조건에 맞는 확인된 근거를 찾지 못했어요."


class SllmFailed(Exception):
    """하나도 답을 받지 못했다. code는 timeout, remote_error 등이다."""

    def __init__(self, code: str):
        super().__init__(code)
        self.code = code


async def _acall(req: Mapping[str, Any], deadline_sec: float) -> dict[str, Any]:
    from sllm.service import acall_sllm  # ml/sllm. 모델을 쓸 때만 불러온다.

    return await acall_sllm(req, deadline_sec=deadline_sec)


async def explain(
    requests: Sequence[Mapping[str, Any]], deadline_sec: float, call: Call = _acall
) -> RunResult:
    """설명 요청들을 부른다. deadline_sec는 이번 실행에 남은 시간(초)이다."""
    outcomes = await asyncio.gather(
        *(call(req, deadline_sec=deadline_sec) for req in requests), return_exceptions=True
    )
    bodies, errors = [], []
    for outcome in outcomes:
        if isinstance(outcome, Exception):
            errors.append(getattr(outcome, "code", "internal_error"))
        elif isinstance(outcome, BaseException):
            raise outcome
        else:
            bodies.append(outcome)
    if errors:
        # 질문과 근거 글은 로그에 남기지 않는다.
        logger.error("sLLM 호출 실패 %d건: %s", len(errors), ", ".join(errors))
        if not bodies:
            raise SllmFailed(errors[0])

    by_status: dict[str, list[dict[str, Any]]] = {}
    for body in bodies:
        by_status.setdefault(body["data"].get("status", "ok"), []).append(body)
    for status, answer_status in (
        ("ok", AnswerStatus.ANSWERED),
        ("held", AnswerStatus.HELD),
        ("insufficient_evidence", AnswerStatus.INSUFFICIENT_EVIDENCE),
    ):
        if chosen := by_status.get(status):
            used = (fact for body in chosen for fact in body["data"].get("used_fact_ids", []))
            return RunResult(
                answer_status=answer_status,
                answer="\n\n".join(dict.fromkeys(body["text"] for body in chosen)),
                used_fact_ids=list(dict.fromkeys(used)),
                warnings=[PARTIAL_WARNING] if len(chosen) < len(requests) else [],
            )
    return RunResult(answer_status=AnswerStatus.INSUFFICIENT_EVIDENCE, answer=NO_EVIDENCE)
