"""LangGraph 실행 흐름: Orchestrator → Agent들 → 답.

② 추천한 성분이 ③ 규제 점검에서 걸리면 ②로 돌아가 다른 후보를 고른다(최대 2번).
"""

import asyncio
import logging
from collections.abc import Callable
from operator import add
from time import perf_counter
from typing import Annotated, Any, TypedDict

from langgraph.graph import END, START, StateGraph

from backend.app.ai.agents import ingredient, mock_agents, regulation
from backend.app.ai.models.sllm_client import SllmFailed
from backend.app.ai.retrieval.cards import CardsUnavailable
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
SLLM_ERROR = "AI 설명을 만들지 못했어요. 잠시 후 다시 물어봐 주세요."
MOCK_WARNING = "뼈대 확인용 모의 결과예요. 실제 근거·규제·시장 자료가 아니에요."


class State(TypedDict, total=False):
    run: RunRequest
    plan: Plan
    # 아직 실행하지 않은 Agent.
    queue: tuple[str, ...]
    candidate: ProposedChange | None
    rejected: tuple[str, ...]
    changes: list[ProposedChange]
    # 실행을 시작한 시각(perf_counter)과 성분 설명 결과.
    started: float
    explained: RunResult
    notes: Annotated[list[str], add]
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

    picked = ingredient.pick_addition({*items, *state.get("rejected", ())})
    candidate = picked and ProposedChange(op="add", ingredient_id=picked, reason="모의 추가 후보")
    # 후보가 없으면 점검할 것도 없다.
    return {"candidate": candidate, "queue": state["queue"][1:] if picked else ()}


def _regulation(state: State) -> dict[str, Any]:
    run, queue = state["run"], state["queue"][1:]
    country = run.project.market_country if run.project else None
    candidate = state.get("candidate")

    if candidate is None:
        if "content" in state["plan"].steps:
            return {"notes": [regulation.check_ad_text(run.message, country)], "queue": queue}
        notes = []
        for item in run.bench.items if run.bench else []:
            found = regulation.check(item.ingredient_id, country)
            notes.append(f"{item.ingredient_id}: {found.decision}")
        return {"notes": notes, "queue": queue}

    found = regulation.check(candidate.ingredient_id, country)
    if found.decision != "금지":
        change = candidate.model_copy(update={"regulation": found})
        return {"changes": [change], "candidate": None, "queue": queue}

    rejected = (*state.get("rejected", ()), candidate.ingredient_id)
    retry = len(rejected) <= MAX_REPLACEMENTS
    return {
        "rejected": rejected,
        "candidate": None,
        "queue": ("ingredient", "regulation", *queue) if retry else queue,
    }


def _consult(state: State) -> dict[str, Any]:
    left = RUN_LIMIT_SEC - (perf_counter() - state["started"])
    explained = asyncio.run(consult.explain(state["run"], state["plan"], left))
    return {"explained": explained, "queue": state["queue"][1:]}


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
        "strategy": _mock(mock_agents.strategy),
        "content": _mock(mock_agents.content),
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

    changes = state.get("changes", [])
    notes = state.get("notes", [])
    warnings = [MOCK_WARNING]
    status = AnswerStatus.ANSWERED
    if plan.action is Action.ADD and not changes:
        if state.get("rejected"):
            answer = "규제 점검을 통과한 후보가 없어 추천을 보류해요."
        else:
            status = AnswerStatus.INSUFFICIENT_EVIDENCE
            answer = "더할 수 있는 후보를 찾지 못했어요."
    elif changes:
        verb = "더할" if changes[0].op == "add" else "뺄"
        answer = f"모의 결과: {verb} 후보 1개를 제안해요. 적용 전에 확인해 주세요."
    else:
        answer = "\n".join(notes)
    return RunResult(
        answer_status=status, answer=answer, proposed_changes=changes, warnings=warnings
    )


def execute(run: RunRequest) -> RunResponse:
    try:
        state = GRAPH.invoke({"run": run, "started": perf_counter()})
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
    return RunResponse(
        run_id=run.run_id,
        status="success",
        # 되묻기·범위 밖·성분 설명은 모의 값이 없다. 나머지 Agent는 아직 모의 값이다.
        mock=not (state["plan"].answer_status or "explained" in state),
        result=_result(state),
        trace=state["trace"],
    )
