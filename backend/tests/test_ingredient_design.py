"""② 자동 추천과 ③ 규제 판정 분기. TL-04 판정은 시험용 값으로 넣는다."""

from datetime import date
from uuid import uuid4

import pytest

from backend.app.ai.agents.ingredient_design import BenchIngredient, recommend_ingredients
from backend.app.ai.agents.lab import SampleIngredient
from backend.app.ai.agents.regulation import next_step
from backend.app.ai.sllm_contract import Fact
from backend.app.ai.tools.lab_tools import EvidenceQuery, LabScope, LabTools, ToolEvidence

SCOPE = LabScope(project_id=uuid4(), condition_version=1, market_country="JP", product_type="세럼")
TEAM_URLS = ("TL02", "TL03", "TL04", "TL13", "TL16")


@pytest.fixture(autouse=True)
def no_team_api(monkeypatch) -> None:
    for name in TEAM_URLS:
        monkeypatch.delenv(f"FITCH_{name}_URL", raising=False)


class JudgedTools:
    """성분마다 정해 둔 판정을 돌려주는 도구."""

    def __init__(self, decisions: dict[str, str]) -> None:
        self.decisions = decisions
        self.queries: list[EvidenceQuery] = []

    def lookup(self, scope, message, recent):
        return [
            SampleIngredient(ingredient_id=ident, name=ident, tags=("보습",))
            for ident in self.decisions
        ], "api"

    def evidence(self, intent, query):
        self.queries.append(query)
        ident = query.ingredient_ids[0]
        decision = self.decisions[ident]
        facts = []
        if decision != "needs_verification":
            facts = [Fact(fact_id=f"rule:{ident}", kind="rule", value="시험", source_ids=["R1"])]
        return ToolEvidence(
            facts=facts,
            tool_modes={"TL-04": "api"},
            regulatory_status=decision,
            as_of_date=date(2026, 12, 1),
        )


@pytest.mark.parametrize(
    ("decision", "concentration", "expected"),
    [
        ("allowed", None, "pass"),
        ("restricted", None, "ask_concentration"),
        ("restricted", 0.5, "pass"),
        ("prohibited", None, "reject"),
        ("not_listed", None, "pass"),
        ("needs_verification", None, "hold"),
    ],
)
def test_next_step_follows_the_decision(decision, concentration, expected) -> None:
    assert next_step(decision, concentration)[0] == expected


def test_each_decision_is_handled_differently() -> None:
    tools = JudgedTools(
        {
            "허용성분": "allowed",
            "제한성분": "restricted",
            "금지성분": "prohibited",
            "목록밖성분": "not_listed",
            "보류성분": "needs_verification",
        }
    )

    result = recommend_ingredients(SCOPE, "보습 성분 추천해 줘", [], tools)

    assert result.status == "needs_approval"
    assert result.is_mock is False
    assert [item.name for item in result.proposal.changes] == ["허용성분", "목록밖성분", "보류성분"]
    assert [item.name for item in result.proposal.rejected] == ["금지성분"]
    assert "2026-12-01 기준" in result.proposal.changes[0].reason
    assert "허용을 뜻하지 않음" in result.proposal.changes[1].reason
    assert "확인 필요" in result.proposal.changes[2].reason
    assert "제한성분: 제한 성분이에요" in result.answer
    assert [query.ingredient_ids for query in tools.queries] == [[name] for name in tools.decisions]


def test_only_restricted_candidates_asks_for_concentration() -> None:
    result = recommend_ingredients(SCOPE, "보습 성분", [], JudgedTools({"제한": "restricted"}))

    assert result.status == "needs_clarification"
    assert result.proposal.changes == []


def test_all_prohibited_keeps_the_reason() -> None:
    result = recommend_ingredients(SCOPE, "보습 성분", [], JudgedTools({"금지": "prohibited"}))

    assert result.status == "insufficient_evidence"
    assert result.proposal.rejected[0].reason == "사용 금지"


def test_asks_for_a_goal_without_calling_tools() -> None:
    tools = JudgedTools({"허용": "allowed"})

    result = recommend_ingredients(SCOPE, "성분 추천해 줘", [], tools)

    assert result.status == "needs_clarification"
    assert result.proposal is None
    assert tools.queries == []


def test_sample_tools_mark_the_result_and_skip_workbench_ingredients() -> None:
    workbench = [BenchIngredient(ingredient_id="ING02", name="판테놀")]

    result = recommend_ingredients(SCOPE, "보습 성분 추천해 줘", workbench, LabTools())

    assert result.status == "needs_approval"
    assert result.is_mock is True
    assert result.answer.startswith("[시연용 샘플]")
    assert [item.name for item in result.proposal.changes] == ["글리세린"]
    assert "확인 필요" in result.proposal.changes[0].reason
    assert workbench == [BenchIngredient(ingredient_id="ING02", name="판테놀")]
