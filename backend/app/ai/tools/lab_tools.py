from datetime import date
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, Field

from backend.app.ai.agents.lab import (
    CATALOG,
    ConsultIntent,
    RegulatoryDecision,
    SampleIngredient,
    lookup_sample_candidates,
)
from backend.app.ai.sllm_contract import Concentration, Fact, IngredientReference
from backend.app.core.team_api import TeamApiError, TeamEndpoint

ToolMode = Literal["api", "mock"]


class LabScope(BaseModel):
    project_id: UUID
    condition_version: int
    market_country: str
    product_type: str


class CandidateQuery(LabScope):
    question: str
    recent_ingredients: list[IngredientReference]


class CandidateResponse(BaseModel):
    candidates: list[SampleIngredient]


class EvidenceQuery(LabScope):
    question: str
    ingredient_ids: list[str]
    concentrations: list[Concentration]


class GraphRelation(BaseModel):
    relation_id: str
    kind: str
    path: list[str] = Field(min_length=1)
    rule_ids: list[str] = Field(default_factory=list)
    source_ids: list[str] = Field(min_length=1)


class GraphResponse(BaseModel):
    relations: list[GraphRelation]


class RuleQuery(EvidenceQuery):
    relations: list[GraphRelation]


class SourcedFact(Fact):
    fact_id: str = Field(pattern=r"^[^\[\]\s]+$")
    source_ids: list[str] = Field(min_length=1)


class EvidenceResponse(BaseModel):
    facts: list[SourcedFact]


class RuleResponse(EvidenceResponse):
    status: Literal["confirmed", "needs_verification"]
    decision: RegulatoryDecision | None = None
    as_of_date: date | None = None


class ToolEvidence(BaseModel):
    facts: list[Fact]
    tool_modes: dict[str, ToolMode]
    regulatory_status: RegulatoryDecision = "needs_verification"
    as_of_date: date | None = None


def catalog_facts(ingredients: list[SampleIngredient]) -> list[Fact]:
    return [
        Fact(
            fact_id=f"ingredient:{item.ingredient_id}",
            kind="ingredient_profile",
            value=f"{item.name}({'·'.join(item.tags)})",
            source_ids=[item.source_id],
        )
        for item in ingredients
        if item.source_id
    ]


def unique_facts(facts: list[Fact]) -> list[Fact]:
    by_id: dict[str, Fact] = {}
    for fact in facts:
        previous = by_id.get(fact.fact_id)
        if previous is not None and previous.model_dump() != fact.model_dump():
            raise TeamApiError(
                "lab_tools", "invalid_output", "같은 근거 ID에 서로 다른 값이 있어요."
            )
        by_id[fact.fact_id] = fact
    return list(by_id.values())


class LabTools:
    def __init__(self) -> None:
        self.candidates = TeamEndpoint.from_env("FITCH_TL02_URL", "TL-02")
        self.literature = TeamEndpoint.from_env("FITCH_TL03_URL", "TL-03")
        self.graph = TeamEndpoint.from_env("FITCH_TL16_URL", "TL-16")
        self.regulation = TeamEndpoint.from_env("FITCH_TL04_URL", "TL-04")
        self.combination = TeamEndpoint.from_env("FITCH_TL13_URL", "TL-13")

    def lookup(
        self, scope: LabScope, message: str, recent: list[SampleIngredient]
    ) -> tuple[list[SampleIngredient], ToolMode]:
        if self.candidates is None:
            return lookup_sample_candidates(message.casefold(), recent), "mock"
        result = self.candidates.request(
            CandidateResponse,
            payload=CandidateQuery(
                **scope.model_dump(),
                question=message,
                recent_ingredients=[
                    IngredientReference(ingredient_id=item.ingredient_id, name=item.name)
                    for item in recent
                ],
            ),
        )
        ids = [item.ingredient_id for item in result.candidates]
        if len(ids) != len(set(ids)):
            raise self.candidates.invalid_output()
        return result.candidates, "api"

    def evidence(self, intent: ConsultIntent, query: EvidenceQuery) -> ToolEvidence:
        modes: dict[str, ToolMode] = {}
        if not query.ingredient_ids:
            return ToolEvidence(facts=[], tool_modes=modes)
        relations: list[GraphRelation] = []
        if self.graph is not None:
            relations = self.graph.request(GraphResponse, payload=query).relations
            modes["TL-16"] = "api"
        if intent in {"regulation", "combination"}:
            return self.rule_evidence(intent, query, relations, modes)

        if self.literature is not None:
            facts: list[Fact] = list(self.literature.request(EvidenceResponse, payload=query).facts)
            modes["TL-03"] = "api"
        else:
            facts = catalog_facts(
                [item for item in CATALOG if item.ingredient_id in query.ingredient_ids]
            )
            modes["TL-03"] = "mock"
        facts.extend(
            Fact(
                fact_id=f"graph:{item.relation_id}",
                kind=item.kind,
                value=" → ".join(item.path),
                source_ids=item.source_ids,
            )
            for item in relations
            if item.kind in {"ingredient", "function", "efficacy", "group"}
        )
        return ToolEvidence(facts=unique_facts(facts), tool_modes=modes)

    def rule_evidence(
        self,
        intent: ConsultIntent,
        query: EvidenceQuery,
        relations: list[GraphRelation],
        modes: dict[str, ToolMode],
    ) -> ToolEvidence:
        tool_id, endpoint = (
            ("TL-04", self.regulation) if intent == "regulation" else ("TL-13", self.combination)
        )
        modes[tool_id] = "api" if endpoint is not None else "mock"
        if endpoint is None:
            return ToolEvidence(facts=[], tool_modes=modes)
        result = endpoint.request(
            RuleResponse,
            payload=RuleQuery(**query.model_dump(), relations=relations),
        )
        if result.status == "needs_verification":
            return ToolEvidence(facts=[], tool_modes=modes)
        if not result.facts or (
            intent == "regulation" and result.decision in {None, "needs_verification"}
        ):
            raise endpoint.invalid_output()
        decision = result.decision if intent == "regulation" else None
        return ToolEvidence(
            facts=unique_facts(list(result.facts)),
            tool_modes=modes,
            regulatory_status=decision or "needs_verification",
            as_of_date=result.as_of_date,
        )
