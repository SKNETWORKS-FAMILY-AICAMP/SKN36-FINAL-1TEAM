# load_neo4j.py 테스트: 기본은 DB 없이 그래프 모양과 멈추는 조건, 실행 순서만 본다.
# test_real_로 시작하는 시험은 REAL_ENV를 지정했을 때만 빈 임시 Neo4j에서 돈다(README 'Neo4j 적재')
import copy
import os

import load_neo4j as ln
import pytest
from _common import _TABLES, CheckError

GRADED = {
    "근거": ["논문 문장 자동 추출"],
    "논문 수": 3,
    "검수": "자동 추출·검수 전",
    "등급": "B",
    "표시": "근거가 적음",
    "사람 논문 수": 1,
    "직접 논문 수": 2,
    "효과 없음 논문 수": 0,
}
# 실제 적재용 NEO4J_URI와 이름을 달리해, 쓰던 그래프를 시험이 건드리지 않게 한다
REAL_ENV = ("NEO4J_TEST_URI", "NEO4J_TEST_USER", "NEO4J_TEST_PASSWORD")
NOTICE = {"근거": ["식약처 기능성 고시"], "논문 수": None, "검수": "자동 매핑"}


def ingredient(number, codes=None, basis=None):
    row = dict.fromkeys(ln.SOURCE_COLS["ingredients"])
    return {**row, "ingredient_id": number, "effect_codes": codes, "effect_basis": basis}


def regulation(number, ingredient_id, jurisdiction="EU"):
    row = dict.fromkeys(ln.SOURCE_COLS["regulations"])
    return {
        **row,
        "reg_id": number,
        "ingredient_id": ingredient_id,
        "jurisdiction_code": jurisdiction,
    }


@pytest.fixture
def source():
    return {
        "countries": [
            {
                "country_code": code,
                "name_ko": name,
                "jurisdiction_code": "EU",
                "is_market_target": True,
            }
            for code, name in (("DEU", "독일"), ("FRA", "프랑스"))
        ],
        "ingredients": [
            ingredient("ING1", ["미백"], {"미백": NOTICE, "_참고": {"진정": GRADED}}),
            ingredient("ING2"),
        ],
        "regulations": [regulation("REG-1", "ING1"), regulation("REG-2", None)],
    }


def test_source_columns_exist_in_db_design():
    for table, cols in ln.SOURCE_COLS.items():
        assert set(cols) <= {c[0] for c in _TABLES[table]}


def test_limits_and_conditions_stay_out_of_graph():
    banned = {"max_conc_pct", "leave_on_max_pct", "rinse_off_max_pct", "limit_note", "conditions"}
    assert not banned & set(ln.SOURCE_COLS["regulations"])


def test_recommended_and_reference_effects_are_separate(source):
    relations = ln.build_graph(source)["relations"]
    assert [(r["start"], r["end"]) for r in relations["HAS_EFFECT"]] == [("ING1", "미백")]
    assert relations["HAS_EFFECT"][0]["props"]["paper_count"] is None
    reference = relations["EFFECT_REFERENCE"]
    assert [(r["start"], r["end"]) for r in reference] == [("ING1", "진정")]
    assert reference[0]["props"] == {
        "basis": ["논문 문장 자동 추출"],
        "paper_count": 3,
        "review_status": "자동 추출·검수 전",
        "grade": "B",
        "label": "근거가 적음",
        "human_paper_count": 1,
        "direct_paper_count": 2,
        "no_effect_paper_count": 0,
    }


def test_reference_effect_keeps_reason(source):
    """등급이 있어도 추천에 쓰지 않는 이유(금지 성분 등)를 그래프에서 알 수 있어야 한다"""
    reason = "한국 금지 성분 · 추천에 쓰지 않음"
    source["ingredients"][0]["effect_basis"]["_참고"]["진정"] = {**GRADED, "설명": reason}
    props = ln.build_graph(source)["relations"]["EFFECT_REFERENCE"][0]["props"]
    assert props["note"] == reason and props["grade"] == "B"


def test_unlinked_regulation_is_kept_without_ingredient(source):
    graph = ln.build_graph(source)
    assert [r["reg_id"] for r in graph["nodes"]["Regulation"]] == ["REG-1", "REG-2"]
    assert graph["relations"]["APPLIES_TO"] == [ln.link("REG-1", "ING1")]
    assert len(graph["relations"]["ISSUED_BY"]) == 2


def test_countries_share_one_jurisdiction(source):
    graph = ln.build_graph(source)
    assert graph["nodes"]["Jurisdiction"] == [{"jurisdiction_code": "EU"}]
    assert len(graph["relations"]["FOLLOWS"]) == 2


@pytest.mark.parametrize("table", ln.SOURCE_COLS)
def test_empty_table_stops(source, table):
    source[table] = []
    with pytest.raises(CheckError, match="비어 있음"):
        ln.build_graph(source)


@pytest.mark.parametrize(
    "row, message",
    [
        (regulation("REG-3", "ING9"), "APPLIES_TO"),
        (regulation("REG-3", "ING1", "KR"), "ISSUED_BY"),
        (regulation("REG-1", "ING1"), "번호가 겹침"),
    ],
)
def test_broken_regulation_stops(source, row, message):
    source["regulations"].append(row)
    with pytest.raises(CheckError, match=message):
        ln.build_graph(source)


@pytest.mark.parametrize(
    "codes, basis, message",
    [
        (["미백"], {}, "효능이 다름"),
        ([], {"미백": NOTICE}, "효능이 다름"),
        (["미백"], {"미백": {**NOTICE, "새 항목": 1}}, "모르는 항목"),
        (["미백"], {"미백": {**NOTICE, "설명": "쓰지 않는 이유"}}, "모르는 항목"),
        (["미백"], {"미백": NOTICE, "_참고": {"미백": GRADED}}, "함께 있음"),
    ],
)
def test_broken_effect_stops(source, codes, basis, message):
    source["ingredients"].append(ingredient("ING3", codes, basis))
    with pytest.raises(CheckError, match=message):
        ln.build_graph(source)


class FakeTx:
    """실행한 문장을 적어 두고, 세는 문장에는 정한 수를 돌려준다"""

    def __init__(self, counts):
        self.counts, self.runs = counts, []

    def run(self, query, **params):
        self.runs.append((query, params))
        self.answer = next(
            (n for name, n in self.counts.items() if ln.count_query(name) == query), 0
        )
        return self

    def consume(self):
        return None

    def single(self):
        return {"n": self.answer}


def counts_of(graph):
    return {name: len(rows) for group in graph.values() for name, rows in group.items()}


def test_replace_order_and_batches(source, monkeypatch):
    monkeypatch.setattr(ln, "BATCH", 1)
    graph = ln.build_graph(source)
    before = copy.deepcopy(graph)
    tx = FakeTx(counts_of(graph))
    assert ln.replace_graph(tx, graph) == counts_of(graph)
    assert graph == before
    queries = [query for query, _ in tx.runs]
    # 옛 관계를 먼저 지워야 빠진 노드를 지울 수 있고, 노드가 모두 있어야 관계를 만들 수 있다
    last_delete = max(queries.index(ln.delete_relation_query(name)) for name in ln.RELATIONS)
    stale = [queries.index(ln.stale_node_query(label)) for label in ln.NODE_KEYS]
    last_node = max(i for i, q in enumerate(queries) if "MERGE (n:" in q)
    first_relation = min(i for i, q in enumerate(queries) if "CREATE (a)" in q)
    assert last_delete < min(stale) and last_node < first_relation
    assert queries.count(ln.node_query("Ingredient")) == 2


def test_count_mismatch_stops(source):
    graph = ln.build_graph(source)
    tx = FakeTx({**counts_of(graph), "Ingredient": 1})
    with pytest.raises(CheckError, match="수가 다름"):
        ln.replace_graph(tx, graph)


def test_shrink_stops_before_any_change(source):
    graph = ln.build_graph(source)
    tx = FakeTx({**counts_of(graph), "Regulation": 100})
    with pytest.raises(CheckError, match=r"Regulation.*100, 2.*--force"):
        ln.replace_graph(tx, graph)
    assert {query for query, _ in tx.runs} == {ln.count_query(name) for name in counts_of(graph)}


@pytest.mark.parametrize("before, want, stops", [(0, 5, False), (100, 90, False), (100, 89, True)])
def test_shrink_limit(before, want, stops):
    if stops:
        with pytest.raises(CheckError, match="줄어듦"):
            ln.check_shrink({"Regulation": before}, {"Regulation": want})
    else:
        ln.check_shrink({"Regulation": before}, {"Regulation": want})


def test_loaded_props_are_known(source):
    """여기서 이름을 빼거나 바꿀 때는 옛 이름을 RETIRED_PROPS에 적는다(안 적으면 옛 값이 남음)"""
    nodes = ln.build_graph(source)["nodes"]
    loaded = {label: set(rows[0]) for label, rows in nodes.items()}
    assert loaded == {
        "Country": {"country_code", "name_ko", "is_market_target"},
        "Jurisdiction": {"jurisdiction_code"},
        "Ingredient": {
            "ingredient_id",
            "name_ko",
            "inci_name",
            "cas_no",
            "aliases",
            "group_ids",
            "is_core",
        },
        "Effect": {"effect_code"},
        "Regulation": {
            "reg_id",
            "raw_name",
            "list_type",
            "status",
            "ref_no",
            "product_scope",
            "source_id",
        },
    }
    for label, props in ln.RETIRED_PROPS.items():
        assert not loaded[label] & set(props)


def test_other_loaders_relations_are_not_detached():
    queries = [ln.stale_node_query(label) for label in ln.NODE_KEYS]
    assert not any("DETACH" in query for query in queries)


def test_missing_connection_stops(monkeypatch):
    monkeypatch.delenv("NEO4J_PASSWORD", raising=False)
    with pytest.raises(SystemExit, match="NEO4J_PASSWORD"):
        ln.connection()


@pytest.fixture(scope="module")
def driver():
    if not os.environ.get(REAL_ENV[0]):
        pytest.skip(f"{REAL_ENV[0]}가 있을 때만")
    from neo4j import GraphDatabase

    uri, auth = ln.connection(REAL_ENV)
    with GraphDatabase.driver(uri, auth=auth) as opened:
        yield opened


@pytest.fixture
def session(driver):
    with driver.session() as opened:
        # 쓰던 그래프에 연결했으면 아무것도 지우지 않고 멈춘다
        if opened.run("MATCH (n) RETURN count(n) AS n").single()["n"]:
            pytest.fail("시험용 Neo4j가 비어 있지 않음: 새로 띄운 빈 Neo4j에서 실행하세요")
        for query in ln.constraint_queries():
            opened.run(query).consume()
        yield opened
        opened.run("MATCH (n) DETACH DELETE n").consume()


def load(session, source, force=False):
    return session.execute_write(ln.replace_graph, ln.build_graph(source), force=force)


def stored(session):
    """그래프 전체의 내용. 같은 관계가 두 번 있으면 두 번 나온다"""
    nodes = session.run("MATCH (n) RETURN labels(n) AS label, properties(n) AS props").data()
    relations = session.run(
        "MATCH (a)-[r]->(b) RETURN type(r) AS name, properties(r) AS props, "
        "properties(a) AS start, properties(b) AS end"
    ).data()
    return sorted(map(repr_sorted, nodes)), sorted(map(repr_sorted, relations))


def repr_sorted(value):
    """속성 순서와 상관없이 비교할 수 있는 글자"""
    if isinstance(value, dict):
        return repr(sorted((name, repr_sorted(item)) for name, item in value.items()))
    return repr(value)


def test_real_reload_does_not_duplicate(session, source):
    counts = load(session, source)
    before = stored(session)
    assert load(session, source) == counts == counts_of(ln.build_graph(source))
    assert stored(session) == before
    assert [len(part) for part in before] == [
        sum(map(len, group.values())) for group in ln.build_graph(source).values()
    ]


def test_real_other_loaders_props_survive(session, source, monkeypatch):
    source["ingredients"][0]["cas_no"] = "50-81-7"
    load(session, source)
    session.run(
        "MATCH (n:Ingredient {ingredient_id: 'ING1'}) "
        "SET n.embedding = [0.1, 0.2], n.old_name = 'x'"
    ).consume()
    source["ingredients"][0]["cas_no"] = None
    monkeypatch.setattr(ln, "RETIRED_PROPS", {"Ingredient": ("old_name",)})
    load(session, source)
    props = session.run(
        "MATCH (n:Ingredient {ingredient_id: 'ING1'}) RETURN properties(n) AS props"
    ).single()["props"]
    assert props == {"ingredient_id": "ING1", "embedding": [0.1, 0.2]}


def test_real_shrink_needs_force(session, source):
    load(session, source)
    before = stored(session)
    source["regulations"].pop()
    with pytest.raises(CheckError, match="--force"):
        load(session, source)
    assert stored(session) == before
    assert load(session, source, force=True)["Regulation"] == 1


def test_real_node_held_by_other_loader_stops(session, source):
    from neo4j.exceptions import ConstraintError

    load(session, source)
    session.run(
        "MATCH (r:Regulation {reg_id: 'REG-2'}) CREATE (:OtherLoader)-[:POINTS_TO]->(r)"
    ).consume()
    before = stored(session)
    source["regulations"].pop()
    with pytest.raises(ConstraintError):
        load(session, source, force=True)
    assert stored(session) == before


def test_real_failed_check_rolls_back(session, source):
    load(session, source)
    before = stored(session)
    source["ingredients"][0]["name_ko"] = "바뀐 이름"
    graph = ln.build_graph(source)
    # 끝 노드가 없는 관계는 만들어지지 않아 마지막 대조에서 수가 달라진다
    graph["relations"]["APPLIES_TO"].append(ln.link("REG-2", "ING9"))
    with pytest.raises(CheckError, match="수가 다름"):
        session.execute_write(ln.replace_graph, graph)
    assert stored(session) == before
