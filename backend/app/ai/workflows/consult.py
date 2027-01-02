"""성분 질문 → 근거 카드 → sLLM 설명. 근거가 없으면 모델을 부르지 않는다."""

from typing import Any

from backend.app.ai.models import sllm_client
from backend.app.ai.retrieval.cards import load_cards
from backend.app.ai.retrieval.pick_cards import make_requests
from backend.app.ai.schemas import AnswerStatus, RunRequest, RunResult
from backend.app.ai.workflows.orchestrator import Plan

NO_EVIDENCE = (
    "이 성분의 해당 효능은 아직 확인된 논문 근거를 찾지 못했어요. 효과가 없다는 뜻은 아니에요."
)
# 시험에서 바꿔 끼운다.
CALL = sllm_client._acall


async def explain(run: RunRequest, plan: Plan, deadline_sec: float) -> RunResult:
    """deadline_sec는 이번 실행에 남은 시간(초)이다. 하나도 답을 못 받으면 SllmFailed를 던진다."""
    cards = load_cards(plan.ingredient_ids)
    made = make_requests(
        run.message,
        [],  # 논문 검색은 아직 없다.
        cards,
        [{"ingredient_id": key, "name": name} for key, name in plan.ingredients],
        list(plan.effects),
        run.project.market_country,
        run.project.product_type,
    )
    if not any(one["request"]["facts"]["items"] for one in made):
        return RunResult(answer_status=AnswerStatus.INSUFFICIENT_EVIDENCE, answer=NO_EVIDENCE)
    result = await sllm_client.explain([one["request"] for one in made], deadline_sec, CALL)
    sources: dict[str, Any] = {}
    for one in made:
        sources.update(one["sources"])
    # 화면에 출처 논문을 보여 줄 값
    papers = {
        card["paper_id"]: {key: card[key] for key in ("title", "year", "url") if key in card}
        for card in cards
    }
    result.sources = [
        {"fact_id": fact_id, **sources[fact_id], **papers[sources[fact_id]["paper_id"]]}
        for fact_id in result.used_fact_ids
        if fact_id in sources
    ]
    return result
