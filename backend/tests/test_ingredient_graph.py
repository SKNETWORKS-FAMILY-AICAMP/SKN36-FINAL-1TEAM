"""성분 관계 조회(TL-16) 테스트: DB 없이 결과 모양과 멈추는 조건을 본다."""

import os
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from pydantic import ValidationError

from backend.app.ai.ontology import api
from backend.app.ai.ontology import ingredient_graph as ig
from backend.app.ai.retrieval.connect import NEO4J_ENV, neo4j_driver_from_env, query_time_limit
from backend.app.ai.retrieval.settings import NEO4J_CONNECT_TIMEOUT_SECONDS, NEO4J_RETRY_SECONDS
from backend.app.ai.tools.lab_tools import EvidenceQuery, GraphResponse
from backend.app.core.team_api import TeamEndpoint


class FakeDriver:
    """질의마다 정해 둔 행을 돌려준다"""

    def __init__(self, **answers):
        known = {"ids": ["A", "B"], "country": True} | answers.pop("known", {})
        loaded = dict.fromkeys(ig.NEEDED_RELATIONS, True) | answers.pop("loaded", {})
        self.answers = {ig.KNOWN_QUERY: [known], ig.LOADED_QUERY: [loaded]}
        self.answers |= {
            getattr(ig, f"{name.upper()}_QUERY"): rows for name, rows in answers.items()
        }
        self.calls = []
        self.closed = False
        self.broken = False

    def session(self, default_access_mode):
        assert default_access_mode == "READ"
        return self

    def __enter__(self):
        return self

    def __exit__(self, *error):
        return None

    def close(self):
        self.closed = True

    def execute_read(self, work, *args):
        return work(self, *args)

    def run(self, query, **params):
        if self.broken:
            raise ConnectionError("Neo4j")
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


def test_time_limit_wraps_the_read():
    wrapped = []

    def limit_time(work):
        wrapped.append(work)
        return work

    ig.IngredientGraph(FakeDriver(), limit_time)
    assert wrapped == [ig.read_relations]


BODY = {
    "project_id": str(uuid4()),
    "condition_version": 1,
    "market_country": "JP",
    "product_type": "serum",
    "question": "같이 써도 되나요?",
    "ingredient_ids": ["A", "B"],
    "concentrations": [],
}


def ask(driver, **changes):
    with TestClient(api.create_app(ig.IngredientGraph(driver))) as client:
        response = client.post("/api/ingredients/relations", json=BODY | changes)
    assert driver.closed  # 서버를 끄면 연결도 닫는다
    return response


def test_api_returns_relations():
    path = ["A", "AHA", "RETINOID", "B"]
    response = ask(FakeDriver(rule=[{"conflict": True, "rule": "X02", "path": path}]))
    assert response.status_code == 200
    assert response.json() == {
        "relations": [
            {
                "relation_id": "conflict:X02:A:AHA:RETINOID:B",
                "kind": "conflict",
                "path": path,
                "rule_ids": ["X02"],
                "source_ids": ["X02"],
            }
        ]
    }


def test_api_no_relation_is_an_empty_list():
    response = ask(FakeDriver())
    assert (response.status_code, response.json()) == (200, {"relations": []})


@pytest.mark.parametrize("known", [{"ids": ["A"]}, {"country": False}])
def test_api_missing_data_is_404_not_an_empty_list(known):
    assert ask(FakeDriver(known=known)).status_code == 404


def test_api_wrong_input_is_422():
    assert ask(FakeDriver(), ingredient_ids="A").status_code == 422


def test_server_does_not_start_without_neo4j_settings(monkeypatch):
    for name in NEO4J_ENV:
        monkeypatch.delenv(name, raising=False)
    with pytest.raises(RuntimeError, match="NEO4J_URI"):
        api.create_app()


@pytest.mark.parametrize("name", ["RULE_CONFLICT", "APPLIES_TO"])
def test_server_does_not_start_on_a_half_loaded_graph(name):
    # 켜지면 충돌이나 규제가 있는데도 빈 목록이 정상 답처럼 나간다
    driver = FakeDriver(loaded={name: False})
    with pytest.raises(RuntimeError, match=name):
        api.create_app(ig.IngredientGraph(driver))
    assert driver.closed


def test_neo4j_failure_is_an_error_and_the_next_request_works():
    driver = FakeDriver()
    app = api.create_app(ig.IngredientGraph(driver))
    with TestClient(app, raise_server_exceptions=False) as client:
        driver.broken = True
        assert client.post("/api/ingredients/relations", json=BODY).status_code == 500
        driver.broken = False
        assert client.post("/api/ingredients/relations", json=BODY).status_code == 200


def test_relation_without_source_is_an_error():
    rows = [{"ingredient": "A", "regulation": "REG-1", "jurisdiction": "JP", "source": None}]
    with pytest.raises(ValidationError, match="source_ids"):
        find(FakeDriver(regulation=rows))


def test_repeated_ingredient_is_asked_once():
    driver = FakeDriver()
    find(driver, ids=("A", "B", "A"))
    assert all(call["ids"] == ["A", "B"] for call in driver.calls)


@pytest.mark.parametrize("country", ["jp", "JPN", "jpn"])
def test_country_can_be_written_in_other_ways(country):
    driver = FakeDriver()
    find(driver, country=country)
    assert driver.calls[0]["country"] == "JPN"


def test_each_query_runs_once_per_request():
    driver = FakeDriver()
    find(driver)
    assert len(driver.calls) == 6


def test_outage_ends_before_the_caller_gives_up(monkeypatch):
    monkeypatch.delenv("FITCH_TEAM_API_TIMEOUT_SECONDS", raising=False)
    monkeypatch.setenv("FITCH_TL16_URL", "http://127.0.0.1:8005")
    caller = TeamEndpoint.from_env("FITCH_TL16_URL", "TL-16")
    assert NEO4J_CONNECT_TIMEOUT_SECONDS + NEO4J_RETRY_SECONDS < caller.timeout


@pytest.fixture(scope="module")
def real_graph():
    pytest.importorskip("neo4j")
    if not all(os.environ.get(name) for name in NEO4J_ENV):
        pytest.skip("Neo4j 접속 정보가 없음")
    graph = ig.IngredientGraph(neo4j_driver_from_env(), query_time_limit())
    yield graph
    graph.close()


def test_real_graph(real_graph):
    """레티놀(ING04403)과 글라이콜릭애씨드(ING01229)는 함께 쓸 때 주의하는 조합이다"""
    real_graph.require_loaded()
    query = EvidenceQuery(**BODY | {"ingredient_ids": ["ING04403", "ING01229"]})
    found = real_graph.find(query)
    assert "conflict:X02:ING01229:AHA:RETINOID:ING04403" in {item.relation_id for item in found}
    assert len({item.relation_id for item in found}) == len(found)
    with pytest.raises(ig.GraphDataMissing):
        real_graph.find(query.model_copy(update={"ingredient_ids": ["없는 성분"]}))
