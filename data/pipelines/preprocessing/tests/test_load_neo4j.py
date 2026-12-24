# load_neo4j.py 테스트: DB 없이 그래프 모양과 멈추는 조건, 실행 순서만 본다
# (실제 적재는 README의 로컬 Docker 시험으로 확인)
import copy

import pytest

import load_neo4j as ln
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
            {"country_code": code, "name_ko": name, "jurisdiction_code": "EU"}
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


def test_check_memo_is_not_loaded(source):
    source["ingredients"][0]["effect_basis"]["미백"] = {**NOTICE, "설명": "확인용 메모"}
    props = ln.build_graph(source)["relations"]["HAS_EFFECT"][0]["props"]
    assert "확인용 메모" not in props.values()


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


def test_other_loaders_relations_are_not_detached():
    queries = [ln.stale_node_query(label) for label in ln.NODE_KEYS]
    assert not any("DETACH" in query for query in queries)


def test_missing_connection_stops(monkeypatch):
    monkeypatch.delenv("NEO4J_PASSWORD", raising=False)
    with pytest.raises(SystemExit, match="NEO4J_PASSWORD"):
        ln.connection()
