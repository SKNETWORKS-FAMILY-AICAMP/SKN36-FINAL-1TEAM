from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, TypeAdapter

Task = Literal[
    "understand_question", "ingredient_consult", "combination_explain", "experiment_note"
]
Intent = Literal[
    "ingredient_info", "combination_check", "regulation_check", "experiment_note", "other"
]
Mode = Literal["mock", "base", "finetuned"]


class IngredientReference(BaseModel):
    ingredient_id: str
    name: str


class ProjectContext(BaseModel):
    market_country: str
    product_type: str


class InferenceContext(BaseModel):
    project: ProjectContext
    ingredient_candidates: list[IngredientReference]
    recent_ingredients: list[IngredientReference]


class Fact(BaseModel):
    fact_id: str
    kind: str
    value: str
    source_ids: list[str]


class FactBundle(BaseModel):
    items: list[Fact]


class GenerateRequest(BaseModel):
    task: Task
    question: str
    context: InferenceContext | None = None
    facts: FactBundle | None = None


class Concentration(BaseModel):
    ingredient_id: str
    value: Annotated[float, Field(strict=True, ge=0, le=100)]
    unit: Literal["%"]


class QuestionData(BaseModel):
    model_config = ConfigDict(extra="forbid")

    intent: Intent
    ingredient_ids: list[str]
    country: Annotated[str, Field(pattern=r"^[A-Z]{2}$")] | None
    concentrations: list[Concentration]
    needs_clarification: Annotated[bool, Field(strict=True)]
    clarifying_question: str | None


class GeneratedData(BaseModel):
    model_config = ConfigDict(extra="forbid")

    status: Literal["ok", "insufficient_evidence"]
    used_fact_ids: list[str]


class ModelCall(BaseModel):
    task: Task
    model: Annotated[str, Field(min_length=1)]
    mode: Mode
    latency_ms: Annotated[float, Field(strict=True, ge=0, allow_inf_nan=False)]


class UnderstoodQuestion(ModelCall):
    model_config = ConfigDict(extra="forbid")

    task: Literal["understand_question"]
    text: None
    data: QuestionData


class GeneratedText(ModelCall):
    model_config = ConfigDict(extra="forbid")

    task: Literal["ingredient_consult", "combination_explain", "experiment_note"]
    text: str | None
    data: GeneratedData


GenerateResponse = Annotated[UnderstoodQuestion | GeneratedText, Field(discriminator="task")]
response_adapter = TypeAdapter(GenerateResponse)
