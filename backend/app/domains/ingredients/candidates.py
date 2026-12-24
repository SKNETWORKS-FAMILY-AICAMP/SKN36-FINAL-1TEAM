"""TL-02 성분 후보 찾기.

판단 순서는 랩실 샘플 경로(`backend.app.ai.agents.lab.lookup_sample_candidates`)와 같다.
질문의 성분 이름 → 후속 질문이면 직전 성분 → 목표 효능 순서로 찾는다.
"""

from backend.app.ai.agents.lab import ORDINALS, SampleIngredient
from backend.app.ai.sllm_contract import IngredientReference
from backend.app.ai.tools.lab_tools import CandidateQuery
from backend.app.domains.ingredients.catalog import (
    Ingredient,
    IngredientCatalog,
    question_effects,
)

# 직전 성분을 가리키는 표현
REFERENCE_PHRASES = ("그 성분", "이 성분", "방금")
# 직전 성분에 대한 목표 답변('진정 목적이에요')
GOAL_REPLY = "목적"
# 이 말로 시작하는 질문은 직전 성분에 대한 후속 질문으로 본다
FOLLOW_UP_PREFIXES = ("근거", "출처", "논문", "규제", "함량", "허용", "한도", "금지")
# 효능으로 찾을 때 돌려줄 최대 후보 수(상담 화면에서 한 번에 고를 수 있는 정도)
MAX_EFFECT_CANDIDATES = 5


def to_candidate(item: Ingredient) -> SampleIngredient:
    return SampleIngredient(
        ingredient_id=item.ingredient_id,
        name=item.name,
        inci=item.inci,
        tags=item.effects,
        source_id=item.source_id,
        effect_evidence=item.effect_evidence,
    )


def recent_candidates(
    catalog: IngredientCatalog, recent: list[IngredientReference]
) -> list[SampleIngredient]:
    """직전 성분을 자료의 값으로 채운다. 자료에 없는 ID(예: 샘플 ID)는 받은 그대로 둔다."""
    return [
        to_candidate(catalog.ingredients[item.ingredient_id])
        if item.ingredient_id in catalog.ingredients
        else SampleIngredient(ingredient_id=item.ingredient_id, name=item.name)
        for item in recent
    ]


def find_candidates(catalog: IngredientCatalog, query: CandidateQuery) -> list[SampleIngredient]:
    question = query.question
    named = catalog.find_named(question)
    if named:
        return [to_candidate(catalog.ingredients[ingredient_id]) for ingredient_id in named]

    recent = query.recent_ingredients
    for phrase, index in ORDINALS.items():
        if phrase in question:
            return recent_candidates(catalog, recent[index : index + 1])
    if any(phrase in question for phrase in REFERENCE_PHRASES):
        return recent_candidates(catalog, recent)
    if recent and GOAL_REPLY in question:
        return recent_candidates(catalog, recent)

    effects = question_effects(question)
    if effects:
        ranked = catalog.with_effect(effects, query.product_type)
        return [to_candidate(item) for item in ranked[:MAX_EFFECT_CANDIDATES]]
    if question.startswith(FOLLOW_UP_PREFIXES):
        return recent_candidates(catalog, recent)
    return []
