from backend.app.ai.agents.lab import (
    ConsultationDetails,
    ConsultIntent,
    LabResult,
)
from backend.app.ai.sllm_client import FACT_REFERENCE, SllmClient
from backend.app.ai.sllm_contract import (
    FactBundle,
    GeneratedText,
    InferenceContext,
    IngredientReference,
    Intent,
    ModelCall,
    ProjectContext,
    Task,
    UnderstoodQuestion,
)
from backend.app.ai.tools.lab_tools import (
    EvidenceQuery,
    LabScope,
    LabTools,
    ToolEvidence,
    catalog_facts,
)

INSUFFICIENT_EVIDENCE = "확인된 근거가 부족해 답변을 보류했어요."
OUT_OF_SCOPE = "성분 상담·조합·규제·실험 노트에 관한 질문에 답할 수 있어요."
INTENT_MAP: dict[Intent, ConsultIntent] = {
    "ingredient_info": "recommendation",
    "other": "recommendation",
    "combination_check": "combination",
    "regulation_check": "regulation",
    "experiment_note": "experiment_note",
    "out_of_scope": "out_of_scope",
}


def run_ingredient_consultation(
    scope: LabScope,
    message: str,
    previous: LabResult | None,
    previous_facts: FactBundle | None,
    sllm: SllmClient,
    tools: LabTools,
) -> tuple[LabResult, FactBundle]:
    question = message.casefold()
    recent = previous.ingredients if previous else []
    candidates, lookup_mode = tools.lookup(scope, message, recent)
    context = InferenceContext(
        project=ProjectContext(
            market_country=scope.market_country, product_type=scope.product_type
        ),
        ingredient_candidates=[
            IngredientReference(ingredient_id=item.ingredient_id, name=item.name)
            for item in candidates
        ],
        recent_ingredients=[
            IngredientReference(ingredient_id=item.ingredient_id, name=item.name) for item in recent
        ],
    )
    understood = sllm.generate("understand_question", message, context=context)
    assert isinstance(understood, UnderstoodQuestion)
    parsed = understood.data
    known = {item.ingredient_id: item for item in recent + candidates}
    selected = [known[ident] for ident in dict.fromkeys(parsed.ingredient_ids)]
    intent = INTENT_MAP[parsed.intent]
    if intent == "experiment_note" and not selected:
        selected = recent
    if intent == "recommendation" and any(term in question for term in ("근거", "출처", "논문")):
        intent = "evidence"
    details = ConsultationDetails(
        intent=intent,
        candidate_ids=[item.ingredient_id for item in candidates or selected],
        tool_ids=["TL-02"],
        source_ids=[],
        clarification=parsed.clarifying_question,
        tool_modes={"TL-02": lookup_mode},
    )
    calls = [model_call(understood)]
    if intent == "out_of_scope":
        # 직전 성분과 근거를 이어 둬야 다음 후속 질문과 실험 노트가 끊기지 않는다.
        is_sample = (
            lookup_mode == "mock"
            or understood.mode == "mock"
            or (previous is not None and previous.data_mode == "sample")
        )
        details.candidate_ids = []
        details.clarification = None
        return LabResult(
            answer=OUT_OF_SCOPE,
            ingredients=recent,
            consultation=details,
            model_calls=calls,
            data_mode="sample" if is_sample else "recorded",
        ), previous_facts or FactBundle(items=[])
    if parsed.needs_clarification:
        label = f"{scope.market_country} 판매용 {scope.product_type}"
        is_sample = lookup_mode == "mock" or understood.mode == "mock"
        prefix = "[시연용 샘플] " if is_sample else ""
        return LabResult(
            answer=f"{prefix}{label}에서 {parsed.clarifying_question}",
            ingredients=selected or candidates,
            consultation=details,
            model_calls=calls,
            data_mode="sample" if is_sample else "recorded",
        ), FactBundle(items=[])

    task: Task = "ingredient_consult"
    if intent == "experiment_note":
        task = "experiment_note"
        evidence = note_evidence(previous, previous_facts)
    else:
        selected_ids = [item.ingredient_id for item in selected]
        evidence = tools.evidence(
            intent,
            EvidenceQuery(
                **scope.model_dump(),
                question=message,
                ingredient_ids=selected_ids,
                concentrations=[
                    item for item in parsed.concentrations if item.ingredient_id in selected_ids
                ],
            ),
        )
        if intent == "combination":
            task = "combination_explain"
    details.tool_ids.extend(evidence.tool_modes)
    details.tool_modes.update(evidence.tool_modes)
    facts = FactBundle(items=evidence.facts)
    generated = sllm.generate(
        task, message, context=context, facts=facts, as_of_date=evidence.as_of_date
    )
    assert isinstance(generated, GeneratedText)
    calls.append(model_call(generated))
    details.status = generated.data.status
    is_sample = (
        "mock" in details.tool_modes.values()
        or any(call.mode == "mock" for call in calls)
        or (intent == "experiment_note" and previous is not None and previous.data_mode == "sample")
    )
    used_facts = []
    if details.status == "insufficient_evidence":
        answer = INSUFFICIENT_EVIDENCE
    else:
        used = generated.data.used_fact_ids
        used_facts = [fact for fact in facts.items if fact.fact_id in used]
        details.used_fact_ids = used
        details.source_ids = list(
            dict.fromkeys(source for fact in used_facts for source in fact.source_ids)
        )
        display = FACT_REFERENCE.sub("", generated.text or "")
        prefix = "[시연용 샘플] " if is_sample else ""
        answer = prefix + "\n".join(line.rstrip() for line in display.splitlines()).strip()
    return LabResult(
        answer=answer,
        ingredients=selected,
        consultation=details,
        model_calls=calls,
        data_mode="sample" if is_sample else "recorded",
        regulatory_status=evidence.regulatory_status,
    ), FactBundle(items=used_facts)


def model_call(response: ModelCall) -> ModelCall:
    """응답에서 호출 기록에 남길 칸만 옮긴다."""
    return ModelCall(**response.model_dump(include=set(ModelCall.model_fields)))


def note_evidence(previous: LabResult | None, previous_facts: FactBundle | None) -> ToolEvidence:
    if previous_facts is not None:
        return ToolEvidence(facts=previous_facts.items, tool_modes={})
    if previous is None or previous.consultation is None or previous.data_mode != "sample":
        return ToolEvidence(facts=[], tool_modes={})
    source_ids = previous.consultation.source_ids
    legacy = [item for item in previous.ingredients if item.source_id in source_ids]
    return ToolEvidence(facts=catalog_facts(legacy), tool_modes={})
