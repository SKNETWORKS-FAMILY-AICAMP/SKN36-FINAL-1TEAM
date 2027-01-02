"""LangGraph 실행 흐름: Orchestrator → Agent들 → 답.

② 추천한 성분이 ③ 규제 점검에서 걸리면 ②로 돌아가 다른 후보를 채운다(최대 2번).
"""

import asyncio
import logging
from collections.abc import Callable
from operator import add
from time import perf_counter
from typing import Annotated, Any, TypedDict

from langgraph.graph import END, START, StateGraph

from backend.app.ai.agents import ingredient, marketing, mock_agents, regulation
from backend.app.ai.models.openai_client import OpenAiFailed
from backend.app.ai.models.sllm_client import SllmFailed
from backend.app.ai.retrieval.cards import CardsUnavailable, load_effect_cards
from backend.app.ai.schemas import (
    Action,
    AnswerStatus,
    ProposedChange,
    RunError,
    RunRequest,
    RunResponse,
    RunResult,
    TraceStep,
)
from backend.app.ai.workflows import consult
from backend.app.ai.workflows.orchestrator import Plan, make_plan

logger = logging.getLogger(__name__)

MAX_REPLACEMENTS = 2
# 실행 한 번에 쓸 수 있는 시간. Django 50초, 프록시 60초보다 짧다.
RUN_LIMIT_SEC = 45
SLLM_ERRORS = {"timeout": "응답 시간이 초과됐어요. 잠시 후 다시 물어봐 주세요."}
CARDS_ERROR = "논문 근거를 불러오지 못했어요. 잠시 후 다시 물어봐 주세요."
OPENAI_ERRORS = {
    "not_configured": "AI 글쓰기 설정이 아직 없어요.",
    "timeout": SLLM_ERRORS["timeout"],
}
OPENAI_ERROR = "AI 글을 만들지 못했어요. 잠시 후 다시 요청해 주세요."
SLLM_ERROR = "AI 설명을 만들지 못했어요. 잠시 후 다시 물어봐 주세요."
NO_CANDIDATE = "목표 효능의 근거가 확인된 성분을 찾지 못했어요. 효과가 없다는 뜻은 아니에요."
ALL_REJECTED = "규제 점검을 통과한 후보가 없어 추천을 보류해요."
ADD_WARNINGS = [
    "효능이 더 강한 순서가 아니라 근거 논문이 많은 순서예요.",
    "규제는 아직 조회하지 않았어요. 적용 전에 확인해 주세요.",
]
MOCK_WARNING = "뼈대 확인용 모의 결과예요. 실제 근거·규제·시장 자료가 아니에요."


class State(TypedDict, total=False):
    run: RunRequest
    plan: Plan
    # 아직 실행하지 않은 Agent.
    queue: tuple[str, ...]
    candidates: list[ingredient.Candidate]
    rejected: tuple[str, ...]
    # 규제에 걸려 후보를 다시 채운 횟수
    replacements: int
    changes: list[ProposedChange]
    # 실행을 시작한 시각(perf_counter)과 성분 설명 결과.
    started: float
    explained: RunResult
    notes: Annotated[list[str], add]
    # ⑥·⑦이 쓴 글
    drafts: Annotated[list[marketing.Draft], add]
    trace: Annotated[list[TraceStep], add]


def _orchestrator(state: State) -> dict[str, Any]:
    plan = make_plan(state["run"])
    return {"plan": plan, "queue": plan.steps}


def _ingredient(state: State) -> dict[str, Any]:
    run, plan = state["run"], state["plan"]
    items = [item.ingredient_id for item in run.bench.items] if run.bench else []
    if plan.action is Action.REMOVE:
        change = ProposedChange(op="remove", ingredient_id=items[-1], reason="모의 제거 후보")
        return {"changes": [change], "queue": state["queue"][1:]}

    picked = ingredient.pick_additions(
        load_effect_cards(plan.effects), {*items, *state.get("rejected", ())}
    )
    # 후보가 없으면 점검할 것도 없다.
    return {"candidates": picked, "queue": state["queue"][1:] if picked else ()}


def _regulation(state: State) -> dict[str, Any]:
    run, queue = state["run"], state["queue"][1:]
    country = run.project.market_country if run.project else None
    candidates = state.get("candidates")

    if not candidates:
        # 광고 표현 검사(TL-05)는 아직 없다. 글을 쓴 쪽이 "검사 전" 안내를 붙인다.
        if "content" in state["plan"].steps:
            return {"queue": queue}
        notes = []
        for item in run.bench.items if run.bench else []:
            found = regulation.check(item.ingredient_id, country)
            notes.append(f"{item.ingredient_id}: {found.decision}")
        return {"notes": notes, "queue": queue}

    changes, passed, banned = [], [], []
    for candidate in candidates:
        found = regulation.check(candidate.ingredient_id, country)
        if found.decision == "금지":
            banned.append(candidate.ingredient_id)
            continue
        passed.append(candidate)
        changes.append(
            ProposedChange(
                op="add",
                ingredient_id=candidate.ingredient_id,
                reason=candidate.reason,
                regulation=found,
            )
        )

    update = {"changes": changes, "candidates": passed, "queue": queue}
    replacements = state.get("replacements", 0)
    if banned:
        update["rejected"] = (*state.get("rejected", ()), *banned)
        if replacements < MAX_REPLACEMENTS:
            update["replacements"] = replacements + 1
            update["queue"] = ("ingredient", "regulation", *queue)
    return update


def _recommendation(state: State) -> RunResult:
    plan, changes = state["plan"], state.get("changes", [])
    if not changes:
        if state.get("rejected"):
            return RunResult(answer_status=AnswerStatus.ANSWERED, answer=ALL_REJECTED)
        return RunResult(answer_status=AnswerStatus.INSUFFICIENT_EVIDENCE, answer=NO_CANDIDATE)

    candidates = state["candidates"]
    lines = [f"{'·'.join(plan.effects)} 근거가 확인된 성분이에요."]
    lines += [f"{n}. {c.name}: {c.reason}" for n, c in enumerate(candidates, start=1)]
    return RunResult(
        answer_status=AnswerStatus.ANSWERED,
        answer="\n".join(lines),
        sources=[
            {
                key: card[key]
                for key in ("paper_id", "ingredient_id", "card_no", "title", "year", "url")
            }
            for candidate in candidates
            for card in candidate.cards
        ],
        proposed_changes=changes,
        warnings=ADD_WARNINGS,
    )


def _consult(state: State) -> dict[str, Any]:
    left = RUN_LIMIT_SEC - (perf_counter() - state["started"])
    explained = asyncio.run(consult.explain(state["run"], state["plan"], left))
    return {"explained": explained, "queue": state["queue"][1:]}


def _write(
    agent: Callable[[RunRequest, float], marketing.Draft],
) -> Callable[[State], dict[str, Any]]:
    def node(state: State) -> dict[str, Any]:
        left = RUN_LIMIT_SEC - (perf_counter() - state["started"])
        return {"drafts": [agent(state["run"], left)], "queue": state["queue"][1:]}

    return node


def _mock(agent: Callable[[], str]) -> Callable[[State], dict[str, Any]]:
    def node(state: State) -> dict[str, Any]:
        return {"notes": [agent()], "queue": state["queue"][1:]}

    return node


def _traced(actor: str, node: Callable[[State], dict[str, Any]]):
    def run_node(state: State) -> dict[str, Any]:
        started = perf_counter()
        update = node(state)
        latency = round((perf_counter() - started) * 1000)
        return update | {"trace": [TraceStep(actor=actor, latency_ms=latency)]}

    return run_node


def _next(state: State) -> str:
    return state["queue"][0] if state["queue"] else END


def _build():
    nodes = {
        "market": _mock(mock_agents.market),
        "ingredient": _ingredient,
        "regulation": _regulation,
        "experiment": _mock(mock_agents.experiment),
        "request": _mock(mock_agents.request),
        "strategy": _write(marketing.strategy),
        "content": _write(marketing.content),
        "consult": _consult,
    }
    graph = StateGraph(State)
    graph.add_node("orchestrator", _traced("orchestrator", _orchestrator))
    graph.add_edge(START, "orchestrator")
    for name, node in nodes.items():
        # 성분 설명은 ②의 일이라 기록에는 ingredient로 남긴다.
        graph.add_node(name, _traced("ingredient" if name == "consult" else name, node))
    for name in ("orchestrator", *nodes):
        graph.add_conditional_edges(name, _next, [*nodes, END])
    return graph.compile()


GRAPH = _build()


def _result(state: State) -> RunResult:
    plan = state["plan"]
    if plan.answer_status:
        return RunResult(answer_status=plan.answer_status, answer=plan.answer)
    if "explained" in state:
        return state["explained"]
    if plan.action is Action.ADD:
        return _recommendation(state)
    if drafts := state.get("drafts"):
        return RunResult(
            answer_status=AnswerStatus.ANSWERED,
            answer="\n\n".join(draft.text for draft in drafts),
            sources=[source for draft in drafts for source in draft.sources],
            warnings=list(dict.fromkeys(w for draft in drafts for w in draft.warnings)),
        )

    changes = state.get("changes", [])
    notes = state.get("notes", [])
    warnings = [MOCK_WARNING]
    if changes:
        answer = "모의 결과: 뺄 후보 1개를 제안해요. 적용 전에 확인해 주세요."
    else:
        answer = "\n".join(notes)
    return RunResult(
        answer_status=AnswerStatus.ANSWERED,
        answer=answer,
        proposed_changes=changes,
        warnings=warnings,
    )


def _usage(drafts: list[marketing.Draft]) -> dict[str, Any] | None:
    """OpenAI를 부른 경우의 모델·토큰·시간."""
    if not drafts:
        return None
    replies = [draft.reply for draft in drafts]
    return {
        "model": replies[0].model,
        "input_tokens": sum(r.input_tokens for r in replies),
        "output_tokens": sum(r.output_tokens for r in replies),
        "latency_ms": sum(r.latency_ms for r in replies),
    }


def execute(run: RunRequest) -> RunResponse:
    try:
        state = GRAPH.invoke({"run": run, "started": perf_counter()})
    except OpenAiFailed as exc:
        logger.error("마케팅 글 실패 run_id=%s code=%s", run.run_id, exc.code)
        return RunResponse(
            run_id=run.run_id,
            status="failed",
            mock=False,
            error=RunError(code=exc.code, message=OPENAI_ERRORS.get(exc.code, OPENAI_ERROR)),
        )
    except CardsUnavailable:
        return RunResponse(
            run_id=run.run_id,
            status="failed",
            mock=False,
            error=RunError(code="data_unavailable", message=CARDS_ERROR),
        )
    except SllmFailed as exc:
        logger.error("성분 설명 실패 run_id=%s code=%s", run.run_id, exc.code)
        return RunResponse(
            run_id=run.run_id,
            status="failed",
            mock=False,
            error=RunError(code=exc.code, message=SLLM_ERRORS.get(exc.code, SLLM_ERROR)),
        )
    plan = state["plan"]
    drafts = state.get("drafts", [])
    real = plan.answer_status or "explained" in state or plan.action is Action.ADD or drafts
    return RunResponse(
        run_id=run.run_id,
        status="success",
        # 되묻기·범위 밖·성분 설명·성분 추천·마케팅 글은 모의 값이 없다. 나머지는 모의 값이다.
        mock=not real,
        result=_result(state),
        trace=state["trace"],
        usage=_usage(drafts),
    )
