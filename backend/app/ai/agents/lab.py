from collections.abc import Sequence
from typing import Literal

from pydantic import BaseModel, Field, computed_field

from backend.app.ai.sllm_contract import IngredientReference, ModelCall

ConsultIntent = Literal[
    "recommendation",
    "evidence",
    "regulation",
    "combination",
    "experiment_note",
    "out_of_scope",
]
RegulatoryDecision = Literal[
    "allowed", "restricted", "prohibited", "not_listed", "needs_verification"
]


EvidenceGrade = Literal["A", "B", "C", "D"]
# 지금 자료에는 사람이 검수한 값이 없다. unknown은 검수 상태를 읽지 못한 것이며 검수 완료가 아니다.
EvidenceReviewStatus = Literal["unreviewed", "unknown"]


class EffectEvidence(BaseModel):
    """효능별 연구 근거 등급. 연구 근거의 양과 종류이며 효과의 크기나 효과 보장이 아니다.

    논문 수의 None은 0편이 아니라 자료에 값이 없다는 뜻이다.
    필드 뜻과 주의할 점은 backend/app/domains/ingredients/README.md에 있다.
    """

    effect: str
    grade: EvidenceGrade | None = None
    # human + nonhuman + other. 효과 없음 논문은 들어 있지 않다.
    paper_count: int | None = None
    # 그 성분의 효과를 사람에게서 직접 본 논문. 효과가 없었던 사람 연구는 들어 있지 않다.
    human_paper_count: int | None = None
    # 그 성분의 효과를 동물·세포·시험관·화학 실험으로만 직접 본 논문
    nonhuman_paper_count: int | None = None
    # 섞은 제품·시술 병행(사람 대상도 있음), 인용·종설
    other_paper_count: int | None = None
    # 효과가 없거나 나빠졌다는 논문. 섞은 제품·시술 병행 연구도 들어 있다.
    no_effect_paper_count: int | None = None
    official_sources: tuple[str, ...] = ()
    review_status: EvidenceReviewStatus = "unknown"

    @computed_field
    @property
    def has_human_study(self) -> bool:
        return bool(self.human_paper_count)


class SampleIngredient(IngredientReference):
    inci: str = ""
    tags: tuple[str, ...] = ()
    source_id: str | None = None
    effect_evidence: tuple[EffectEvidence, ...] = ()


class ConsultationDetails(BaseModel):
    intent: ConsultIntent
    candidate_ids: list[str]
    tool_ids: list[str]
    source_ids: list[str]
    clarification: str | None = None
    status: Literal["ok", "insufficient_evidence"] | None = None
    used_fact_ids: list[str] = Field(default_factory=list)
    tool_modes: dict[str, Literal["api", "mock"]] = Field(default_factory=dict)


class LabResult(BaseModel):
    answer: str
    data_mode: Literal["sample", "recorded"] = "sample"
    ingredients: list[SampleIngredient]
    regulatory_status: RegulatoryDecision = "needs_verification"
    consultation: ConsultationDetails | None = None
    model_calls: list[ModelCall] = Field(default_factory=list)


CATALOG = (
    SampleIngredient(
        ingredient_id="sample-panthenol",
        name="판테놀",
        inci="Panthenol",
        tags=("보습", "진정"),
        source_id="DEMO-01",
    ),
    SampleIngredient(
        ingredient_id="sample-glycerin",
        name="글리세린",
        inci="Glycerin",
        tags=("보습",),
        source_id="DEMO-02",
    ),
    SampleIngredient(
        ingredient_id="sample-niacinamide",
        name="나이아신아마이드",
        inci="Niacinamide",
        tags=("미백",),
        source_id="DEMO-03",
    ),
    SampleIngredient(
        ingredient_id="sample-centella-asiatica",
        name="병풀추출물",
        inci="Centella Asiatica Extract",
        tags=("진정",),
        source_id="DEMO-04",
    ),
)
INGREDIENT_ALIASES = {"sample-centella-asiatica": ("시카", "병풀", "센텔라", "centella asiatica")}
GOAL_ALIASES = {"보습": ("보습", "건조"), "진정": ("진정", "민감"), "미백": ("미백",)}
ORDINALS = {"첫 번째": 0, "두 번째": 1}


def lookup_sample_candidates(
    question: str, previous: list[SampleIngredient]
) -> list[SampleIngredient]:
    named = [
        item
        for item in CATALOG
        if any(
            alias in question
            for alias in (
                item.name,
                item.inci.casefold(),
                *INGREDIENT_ALIASES.get(item.ingredient_id, ()),
            )
        )
    ]
    if named:
        return named
    for phrase, index in ORDINALS.items():
        if phrase in question:
            return previous[index : index + 1]
    if any(phrase in question for phrase in ("그 성분", "이 성분", "방금")):
        return previous
    if previous and "목적" in question:
        return previous
    goals = {
        goal
        for goal, aliases in GOAL_ALIASES.items()
        if any(alias in question for alias in aliases)
    }
    if goals:
        return [item for item in CATALOG if goals.intersection(item.tags)]
    if question.startswith(("근거", "출처", "논문", "규제", "함량", "허용", "한도", "금지")):
        return previous
    return []


def understand_sample_question(
    question: str, ingredients: Sequence[IngredientReference]
) -> tuple[ConsultIntent, str | None]:
    intent: ConsultIntent = "recommendation"
    if any(word in question for word in ("규제", "허용", "한도", "함량", "금지")):
        intent = "regulation"
    elif any(word in question for word in ("근거", "출처", "논문")):
        intent = "evidence"
    if not ingredients:
        return intent, "검토할 성분명이나 목표 효능(보습·진정·미백)을 알려주세요."
    if intent == "recommendation" and "넣" in question:
        has_goal = any(alias in question for aliases in GOAL_ALIASES.values() for alias in aliases)
        if not has_goal:
            names = ", ".join(item.name for item in ingredients)
            return intent, f"{names} 후보를 찾았어요. 어떤 목표 효능을 위해 넣으려는 건가요?"
    return intent, None
