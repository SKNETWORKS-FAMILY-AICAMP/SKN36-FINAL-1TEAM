# load_neo4j.py 테스트: 기본은 DB 없이 그래프 모양과 멈추는 조건, 실행 순서만 본다.
# test_real_로 시작하는 시험은 REAL_ENV를 지정했을 때만 빈 임시 Neo4j에서 돈다(README 'Neo4j 적재')
import copy
import os

import _graph_evidence as ge
import load_neo4j as ln
import pytest
from _common import _TABLES, CheckError, rd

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


def evidence(sentence, **values):
    """evidence_neo4j.csv의 한 행(빈 칸은 '')"""
    return {
        **dict.fromkeys((*ge.NODE_COLS, *ge.LINK_COLS), ""),
        "evidence_key": f"EV-{sentence}",
        "evidence_type": "efficacy",
        "ingredient_id": "ING1",
        "effect_code": "미백",
        "paper_id": "PMC1",
        "sentence": sentence,
        "review_status": "자동 추출",
        "evidence_rank": "1",
        "in_evidence_csv": "true",
        **values,
    }


def stored(row):
    """같은 행을 PostgreSQL에서 읽은 모양(빈 칸은 NULL, 농도와 순서는 숫자)"""
    result = {c: row[c] or None for c in ge.SHARED_COLS}
    rank = int(row["evidence_rank"]) if row["evidence_rank"] else None
    return {
        **result,
        "conc_pct": float(row["conc_pct"]) if row["conc_pct"] else None,
        "evidence_rank": rank,
    }


def rule(number, kind_of_rule, target_a, target_b=None, kind="누적 자극"):
    row = {"rule_id": number, "rule_type": kind_of_rule, "target_a": target_a}
    return {**row, "target_b": target_b, "kind": kind, "severity": "주의", "message": "안내"}


COMBO = {"evidence_type": "combo", "effect_code": "", "ingredient_b": "ING2", "evidence_rank": ""}


@pytest.fixture
def labeled():
    return [
        evidence("a"),
        evidence("b", evidence_type="concentration", effect_code="", conc_pct="2.50"),
        evidence("c", **COMBO, relation="시너지 후보"),
        evidence("d", relation="본문 아님"),
        evidence("e", relation="이름 확인 필요"),
        evidence("f", relation="논문 제목"),
        evidence("g", review_status="오탐 제외"),
        evidence("h", in_evidence_csv="false"),
    ]


@pytest.fixture
def source(labeled):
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
        "papers": [{**dict.fromkeys(ln.SOURCE_COLS["papers"]), "paper_id": "PMC1"}],
        "evidence": [stored(row) for row in labeled if row["in_evidence_csv"] == "true"],
        "sources": [{"source_id": 96, "name": "Open Beauty Facts"}],
        "rules": [rule("G-AHA", "group", "LACTIC ACID"), rule("G-BHA", "group", "SALICYLIC ACID")]
        + [rule("X01", "conflict", "AHA", "BHA"), rule("X13", "conflict", "BHA", "AHA", "시너지")],
        "product_type_ingredients": [
            {"product_type": "serum", "ingredient_id": "ING1", "product_count": 3}
            | {"type_product_total": 4, "share_pct": 75.0, "source_id": 96}
        ],
        "ingredient_co_use": [
            {"ingredient_a": "ING1", "ingredient_b": "ING2", "product_type": "serum"}
            | {"product_count": 3, "share_pct": 75.0, "source_id": 96}
        ],
        "ingredient_related": [
            {"ingredient_id": "ING2", "related_id": "ING1", "relation": "유도체"}
            | {"note": None, "review_status": "확인 전"}
        ],
    }


def test_source_columns_exist_in_db_design():
    for table, cols in ln.SOURCE_COLS.items():
        assert set(cols) <= {c[0] for c in _TABLES[table]}


def test_limits_and_conditions_stay_out_of_graph():
    banned = {"max_conc_pct", "leave_on_max_pct", "rinse_off_max_pct", "limit_note", "conditions"}
    assert not banned & set(ln.SOURCE_COLS["regulations"])


def test_recommended_and_reference_effects_are_separate(source, labeled):
    relations = ln.build_graph(source, labeled)["relations"]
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


def test_reference_effect_keeps_reason(source, labeled):
    """등급이 있어도 추천에 쓰지 않는 이유(금지 성분 등)를 그래프에서 알 수 있어야 한다"""
    reason = "한국 금지 성분 · 추천에 쓰지 않음"
    source["ingredients"][0]["effect_basis"]["_참고"]["진정"] = {**GRADED, "설명": reason}
    props = ln.build_graph(source, labeled)["relations"]["EFFECT_REFERENCE"][0]["props"]
    assert props["note"] == reason and props["grade"] == "B"


def test_unlinked_regulation_is_kept_without_ingredient(source, labeled):
    graph = ln.build_graph(source, labeled)
    assert [r["reg_id"] for r in graph["nodes"]["Regulation"]] == ["REG-1", "REG-2"]
    assert graph["relations"]["APPLIES_TO"] == [ln.link("REG-1", "ING1")]
    assert len(graph["relations"]["ISSUED_BY"]) == 2


def test_only_unlabeled_evidence_is_loaded(source, labeled):
    graph = ln.build_graph(source, labeled)
    rows = {row["evidence_key"]: row for row in graph["nodes"]["Evidence"]}
    assert list(rows) == ["EV-a", "EV-b", "EV-c"]
    assert rows["EV-a"]["evidence_rank"] == 1 and rows["EV-a"]["conc_pct"] is None
    assert rows["EV-b"]["conc_pct"] == 2.5
    assert not set(ge.LINK_COLS) & set(rows["EV-a"])
    assert graph["relations"]["ON_EFFECT"] == [ln.link("EV-a", "미백")]
    assert len(graph["relations"]["FROM_PAPER"]) == 3


def no_effect(key, **changes):
    row = {"relation": "본문 아님", "result_direction": "차이 없음", "finding_type": "직접 결과"}
    return evidence(key, **{**row, "in_evidence_csv": "false", **changes})


@pytest.mark.parametrize("decision", [ge.HELD, ge.EXCLUDED])
def test_reviewed_counter_evidence_leaves_recommendation_alone(source, labeled, decision):
    before = ln.build_graph(source, labeled)
    labeled += [no_effect("x"), no_effect("y")]
    after = ln.build_graph(source, labeled, {"EV-x": ge.ADDED, "EV-y": decision})
    keys = [row["evidence_key"] for row in after["nodes"]["Evidence"]]
    assert keys == ["EV-a", "EV-b", "EV-c", "EV-x"]  # 보류·제외한 y는 넣지 않음
    assert after["nodes"]["Evidence"][-1]["result_direction"] == "차이 없음"
    assert ln.link("EV-x", "미백") in after["relations"]["ON_EFFECT"]
    for name in ("HAS_EFFECT", "EFFECT_REFERENCE", "SYNERGY_WITH"):
        assert after["relations"][name] == before["relations"][name]


@pytest.mark.parametrize(
    "changes",
    [
        {"result_direction": "좋음"},
        {"finding_type": "종설"},
        {"review_status": "오탐 제외"},
        {"evidence_type": "number", "effect_code": ""},
    ],
)
def test_wrong_row_in_counter_list_stops(source, labeled, changes):
    labeled.append(no_effect("x", **changes))
    with pytest.raises(CheckError, match="반대 근거가 아닌"):
        ln.build_graph(source, labeled, {"EV-x": ge.ADDED})


def test_missing_row_in_counter_list_stops(source, labeled):
    with pytest.raises(CheckError, match="근거 표에 없음"):
        ln.build_graph(source, labeled, {"EV-none": ge.ADDED})


def test_unread_counter_evidence_stops(source, labeled):
    """새로 생긴 '효과 없음' 근거가 목록에 없으면, 조용히 빠지지 않고 멈춘다"""
    labeled += [no_effect("x"), no_effect("new")]
    with pytest.raises(CheckError, match="검토하지 않은.*1행.*EV-new"):
        ln.build_graph(source, labeled, {"EV-x": ge.HELD})


@pytest.mark.parametrize(
    "changes",
    [
        {"result_direction": "좋음"},
        {"finding_type": "종설"},
        {"review_status": "오탐 제외"},
        {"relation": "", "in_evidence_csv": "true"},  # 이미 그래프에 들어가는 행
    ],
)
def test_other_rows_need_no_review(source, labeled, changes):
    labeled.append(no_effect("x", **changes))
    source["evidence"] = [stored(row) for row in labeled if row["in_evidence_csv"] == "true"]
    assert ln.build_graph(source, labeled)


def test_counter_list_format():
    row = {"evidence_key": "EV-x", "decision": ge.ADDED}
    assert ge.read_decisions([row]) == {"EV-x": ge.ADDED}
    with pytest.raises(CheckError, match="두 번"):
        ge.read_decisions([row, row])
    with pytest.raises(CheckError, match="decision"):
        ge.read_decisions([row | {"decision": "?"}])
    assert ge.read_decisions(rd(ln.COUNTER_FILE))


def test_combo_evidence_points_to_both_without_synergy_relation(source, labeled):
    """후보 문장을 성분끼리의 시너지로 잇지 않고, 구분은 근거 노드에 남긴다"""
    graph = ln.build_graph(source, labeled)
    about = [r["end"] for r in graph["relations"]["ABOUT"] if r["start"] == "EV-c"]
    assert about == ["ING1", "ING2"]
    assert graph["nodes"]["Evidence"][2]["relation"] == "시너지 후보"
    assert graph["relations"]["SYNERGY_WITH"] == []


def test_confirmed_synergy_keeps_its_evidence(source, labeled):
    row = evidence("s", **COMBO, relation="시너지")
    labeled.append(row)
    source["evidence"].append(stored(row))
    found = ln.build_graph(source, labeled)["relations"]["SYNERGY_WITH"]
    assert [(r["start"], r["end"], r["props"]["evidence_key"]) for r in found] == [
        ("ING1", "ING2", "EV-s")
    ]


def test_rules_become_group_relations(source, labeled):
    source["ingredients"][0]["inci_name"] = "Lactic Acid"  # 규칙은 대문자 이름에 맞춘다
    relations = ln.build_graph(source, labeled)["relations"]
    assert relations["IN_GROUP"] == [ln.link("ING1", "AHA")]
    assert [(r["start"], r["end"]) for r in relations["RULE_CONFLICT"]] == [("AHA", "BHA")]
    assert [r["props"]["rule_id"] for r in relations["RULE_SYNERGY"]] == ["X13"]


def test_rule_with_unknown_group_stops(source, labeled):
    source["rules"][2]["target_b"] = "PHA"
    with pytest.raises(CheckError, match="없는 그룹"):
        ln.build_graph(source, labeled)


def test_usage_relations_name_their_source(source, labeled):
    relations = ln.build_graph(source, labeled)["relations"]
    for name in ("USED_IN", "CO_USED_WITH"):
        assert relations[name][0]["props"]["source_name"] == "Open Beauty Facts"
    assert relations["RELATED_TO"][0]["props"]["review_status"] == "확인 전"


def test_reloading_keeps_values_from_chunk_loader():
    assert "SET n += row" in ln.node_query("Paper")


@pytest.mark.parametrize(
    "change", [{"sentence": "x"}, {"relation": None}, {"conc_pct": 1.0}, {"evidence_rank": 2}]
)
def test_evidence_from_different_runs_stops(source, labeled, change):
    source["evidence"][3].update(change)
    with pytest.raises(CheckError, match="evidence_neo4j.csv가 다름"):
        ln.build_graph(source, labeled)


def test_evidence_with_unknown_paper_stops(source, labeled):
    source["papers"][0]["paper_id"] = "PMC2"
    with pytest.raises(CheckError, match="FROM_PAPER"):
        ln.build_graph(source, labeled)


def test_countries_share_one_jurisdiction(source, labeled):
    graph = ln.build_graph(source, labeled)
    assert graph["nodes"]["Jurisdiction"] == [{"jurisdiction_code": "EU"}]
    assert len(graph["relations"]["FOLLOWS"]) == 2


@pytest.mark.parametrize("table", ln.SOURCE_COLS)
def test_empty_table_stops(source, labeled, table):
    source[table] = []
    with pytest.raises(CheckError, match="비어 있음"):
        ln.build_graph(source, labeled)


@pytest.mark.parametrize(
    "row, message",
    [
        (regulation("REG-3", "ING9"), "APPLIES_TO"),
        (regulation("REG-3", "ING1", "KR"), "ISSUED_BY"),
        (regulation("REG-1", "ING1"), "번호가 겹침"),
    ],
)
def test_broken_regulation_stops(source, labeled, row, message):
    source["regulations"].append(row)
    with pytest.raises(CheckError, match=message):
        ln.build_graph(source, labeled)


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
def test_broken_effect_stops(source, labeled, codes, basis, message):
    source["ingredients"].append(ingredient("ING3", codes, basis))
    with pytest.raises(CheckError, match=message):
        ln.build_graph(source, labeled)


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


def test_replace_order_and_batches(source, labeled, monkeypatch):
    monkeypatch.setattr(ln, "BATCH", 1)
    graph = ln.build_graph(source, labeled)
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


def test_count_mismatch_stops(source, labeled):
    graph = ln.build_graph(source, labeled)
    tx = FakeTx({**counts_of(graph), "Ingredient": 1})
    with pytest.raises(CheckError, match="수가 다름"):
        ln.replace_graph(tx, graph)


def test_shrink_stops_before_any_change(source, labeled):
    graph = ln.build_graph(source, labeled)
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


def test_loaded_props_are_known(source, labeled):
    """여기서 이름을 빼거나 바꿀 때는 옛 이름을 RETIRED_PROPS에 적는다(안 적으면 옛 값이 남음)"""
    nodes = ln.build_graph(source, labeled)["nodes"]
    loaded = {label: set(rows[0]) for label, rows in nodes.items()}
    assert loaded == {
        "Country": {"country_code", "name_ko", "is_market_target"},
        "Jurisdiction": {"jurisdiction_code"},
        "Ingredient": {
            "ingredient_id",
            "name_ko",
            "inci_name",
            "cas_no",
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
        "Paper": set(ln.SOURCE_COLS["papers"]),
        "Evidence": set(ge.NODE_COLS),
        "IngredientGroup": {"group_id", "message"},
        "ProductType": {"product_type"},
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


def load(session, source, labeled, force=False):
    return session.execute_write(ln.replace_graph, ln.build_graph(source, labeled), force=force)


def snapshot(session):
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


def test_real_reload_does_not_duplicate(session, source, labeled):
    counts = load(session, source, labeled)
    before = snapshot(session)
    assert load(session, source, labeled) == counts == counts_of(ln.build_graph(source, labeled))
    assert snapshot(session) == before
    assert [len(part) for part in before] == [
        sum(map(len, group.values())) for group in ln.build_graph(source, labeled).values()
    ]


def test_real_other_loaders_props_survive(session, source, labeled, monkeypatch):
    source["ingredients"][0]["cas_no"] = "50-81-7"
    load(session, source, labeled)
    session.run(
        "MATCH (n:Ingredient {ingredient_id: 'ING1'}) "
        "SET n.embedding = [0.1, 0.2], n.old_name = 'x'"
    ).consume()
    source["ingredients"][0]["cas_no"] = None
    monkeypatch.setattr(ln, "RETIRED_PROPS", {"Ingredient": ("old_name",)})
    load(session, source, labeled)
    props = session.run(
        "MATCH (n:Ingredient {ingredient_id: 'ING1'}) RETURN properties(n) AS props"
    ).single()["props"]
    assert props == {"ingredient_id": "ING1", "embedding": [0.1, 0.2]}


def test_real_shrink_needs_force(session, source, labeled):
    load(session, source, labeled)
    before = snapshot(session)
    source["regulations"].pop()
    with pytest.raises(CheckError, match="--force"):
        load(session, source, labeled)
    assert snapshot(session) == before
    assert load(session, source, labeled, force=True)["Regulation"] == 1


def test_real_node_held_by_other_loader_stops(session, source, labeled):
    from neo4j.exceptions import ConstraintError

    load(session, source, labeled)
    session.run(
        "MATCH (r:Regulation {reg_id: 'REG-2'}) CREATE (:OtherLoader)-[:POINTS_TO]->(r)"
    ).consume()
    before = snapshot(session)
    source["regulations"].pop()
    with pytest.raises(ConstraintError):
        load(session, source, labeled, force=True)
    assert snapshot(session) == before


def test_real_failed_check_rolls_back(session, source, labeled):
    load(session, source, labeled)
    before = snapshot(session)
    source["ingredients"][0]["name_ko"] = "바뀐 이름"
    graph = ln.build_graph(source, labeled)
    # 끝 노드가 없는 관계는 만들어지지 않아 마지막 대조에서 수가 달라진다
    graph["relations"]["APPLIES_TO"].append(ln.link("REG-2", "ING9"))
    with pytest.raises(CheckError, match="수가 다름"):
        session.execute_write(ln.replace_graph, graph)
    assert snapshot(session) == before
