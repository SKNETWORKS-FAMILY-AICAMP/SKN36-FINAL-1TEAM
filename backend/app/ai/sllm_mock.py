from backend.app.ai.agents.lab import understand_sample_question
from backend.app.ai.sllm_contract import (
    GeneratedData,
    GeneratedText,
    GenerateRequest,
    Intent,
    QuestionData,
    UnderstoodQuestion,
)

MOCK_MODEL = "fitch-sllm-mock"
# 시연용 규칙이다. 실제 범위 판단은 sLLM이 맡는다.
OFF_TOPIC_WORDS = ("날씨", "점심", "맛집", "영화", "주식", "환율", "축구", "야구")
LAB_WORDS = ("성분", "조합", "규제", "근거", "화장품")


def mock_understand(request: GenerateRequest) -> UnderstoodQuestion:
    context = request.context
    question = request.question.casefold()
    candidates = context.ingredient_candidates if context else []
    intent: Intent = "ingredient_info"
    if any(word in question for word in ("실험 노트", "실험노트", "랩 노트")):
        intent = "experiment_note"
        if not candidates and context is not None:
            candidates = context.recent_ingredients
        clarification = None
    elif (
        not candidates
        and any(word in question for word in OFF_TOPIC_WORDS)
        and not any(word in question for word in LAB_WORDS)
    ):
        intent = "out_of_scope"
        clarification = None
    else:
        parsed_intent, clarification = understand_sample_question(question, candidates)
        if parsed_intent == "regulation":
            intent = "regulation_check"
        elif any(word in question for word in ("조합", "충돌", "시너지")):
            intent = "combination_check"
    return UnderstoodQuestion(
        task="understand_question",
        text=None,
        data=QuestionData(
            intent=intent,
            ingredient_ids=[item.ingredient_id for item in candidates],
            country=context.project.market_country if context else None,
            concentrations=[],
            needs_clarification=clarification is not None,
            clarifying_question=clarification,
        ),
        model=MOCK_MODEL,
        mode="mock",
        latency_ms=0.0,
    )


def mock_inference(request: GenerateRequest) -> bytes:
    task = request.task
    if task == "understand_question":
        return mock_understand(request).model_dump_json().encode("utf-8")

    facts = request.facts.items if request.facts else []
    text = None
    if facts:
        statements = [
            f"{fact.value} (예시 출처 {', '.join(fact.source_ids)}) [{fact.fact_id}]"
            for fact in facts
        ]
        if task == "experiment_note":
            text = "실험 노트 초안\n검토 대상 및 근거\n- " + "\n- ".join(statements)
        else:
            scope = request.context.project if request.context else None
            prefix = f"{scope.market_country} 판매용 {scope.product_type}의 " if scope else ""
            text = prefix + "샘플 근거는 " + "; ".join(statements) + "입니다."
    response = GeneratedText(
        task=task,
        text=text,
        data=GeneratedData(
            status="ok" if facts else "insufficient_evidence",
            used_fact_ids=[fact.fact_id for fact in facts],
        ),
        model=MOCK_MODEL,
        mode="mock",
        latency_ms=0.0,
    )
    return response.model_dump_json().encode("utf-8")
