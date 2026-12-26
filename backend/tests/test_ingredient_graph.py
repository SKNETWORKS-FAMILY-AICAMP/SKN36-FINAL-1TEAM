"""성분 관계 조회(TL-16) 테스트: DB 없이 결과 모양과 멈추는 조건을 본다."""

from uuid import uuid4

import pytest

from backend.app.ai.ontology import ingredient_graph as ig
from backend.app.ai.tools.lab_tools import EvidenceQuery, GraphResponse


class FakeDriver:
    """질의마다 정해 둔 행을 돌려준다"""

    def __init__(self, **answers):
        known = {"ids": ["A", "B"], "country": True} | answers.pop("known", {})
        self.answers = {ig.KNOWN_QUERY: [known]}
        self.answers |= {
            getattr(ig, f"{name.upper()}_QUERY"): rows for name, rows in answers.items()
        }
        self.calls = []

    def session(self, default_access_mode):
        assert default_access_mode == "READ"
        return self

    def __enter__(self):
        return self

    def __exit__(self, *error):
        return None

    def execute_read(self, work, *args):
        return work(self, *args)

    def run(self, query, **params):
        self.calls.append(params)
        self.found = self.answers.get(query, [])
        return self

    def data(self):
        return self.found


def find(driver, ids=("A", "B"), country="JP"):
    query = EvidenceQuery(
        project_id=uuid4(),
        condition_version=1,
        market_country=country,
        product_type="serum",
        question="같이 써도 되나요?",
        ingredient_ids=list(ids),
        concentrations=[],
    )
    return ig.IngredientGraph(driver).find(query)


def test_conflict_keeps_path_and_rule_number():
    path = ["A", "AHA", "RETINOID", "B"]
    [found] = find(FakeDriver(rule=[{"conflict": True, "rule": "X02", "path": path}]))
    assert (found.kind, found.path, found.rule_ids) == ("conflict", path, ["X02"])
    assert found.source_ids == ["X02"]


def test_synergy_rule_and_paper_synergy_are_told_apart():
    path = ["A", "VITC_LAA", "VITE", "B"]
    paper = {"a": "A", "b": "B", "evidence": "EV-1", "paper": "PMC1"}
    rule, study = find(
        FakeDriver(rule=[{"conflict": False, "rule": "X13", "path": path}], paper_synergy=[paper])
    )
    assert (rule.kind, study.kind) == ("synergy", "paper_synergy")
    assert (study.rule_ids, study.source_ids) == ([], ["PMC1"])


def test_effect_without_paper_uses_its_official_basis():
    rows = [
        {"ingredient": "A", "effect": "미백", "basis": ["논문"], "papers": ["PMC1", "PMC2"]},
        {"ingredient": "B", "effect": "미백", "basis": ["식약처 기능성 고시(미백)"], "papers": []},
    ]
    found = find(FakeDriver(efficacy=rows))
    assert [item.source_ids for item in found] == [["PMC1", "PMC2"], ["식약처 기능성 고시(미백)"]]


def test_every_relation_fits_the_contract_and_has_its_own_id():
    synergy = {"a": "A", "b": "B", "paper": "PMC1"}
    path = ["A", "AHA", "RETINOID", "B"]
    regulation = {"ingredient": "A", "jurisdiction": "JP", "source": 7}
    driver = FakeDriver(
        group=[{"ingredient": "A", "group": "AHA"}],
        rule=[{"conflict": True, "rule": rule, "path": path} for rule in ("X01", "X02")],
        paper_synergy=[{**synergy, "evidence": key} for key in ("EV-1", "EV-2")],
        regulation=[{**regulation, "regulation": key} for key in ("REG-1", "REG-2")],
    )
    found = GraphResponse(relations=find(driver)).relations
    assert len({item.relation_id for item in found}) == len(found) == 7
    assert found[-1].source_ids == ["7"]


def test_country_code_is_changed_to_the_graph_code():
    driver = FakeDriver()
    find(driver, country="JP")
    assert driver.calls[0]["country"] == driver.calls[-1]["country"] == "JPN"


@pytest.mark.parametrize("known", [{"ids": ["A"]}, {"country": False}])
def test_missing_data_stops_instead_of_looking_safe(known):
    with pytest.raises(ig.GraphDataMissing):
        find(FakeDriver(known=known))


def test_no_ingredient_does_not_open_the_graph():
    assert find(None, ids=()) == []
