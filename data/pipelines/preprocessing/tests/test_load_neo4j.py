# load_neo4j.py 테스트: DB 없이 그래프 모양과 멈추는 조건, 실행 순서만 본다
# (실제 적재는 README의 로컬 Docker 시험으로 확인)
import copy

import pytest

import _graph_evidence as ge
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
    """같은 행을 PostgreSQL에서 읽은 모양(빈 칸은 NULL, 농도는 숫자)"""
    result = {c: row[c] or None for c in ge.SHARED_COLS}
    return {**result, "conc_pct": float(row["conc_pct"]) if row["conc_pct"] else None}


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
            {"country_code": code, "name_ko": name, "jurisdiction_code": "EU"}
            for code, name in (("DEU", "독일"), ("FRA", "프랑스"))
        ],
        "ingredients": [
            ingredient("ING1", ["미백"], {"미백": NOTICE, "_참고": {"진정": GRADED}}),
            ingredient("ING2"),
        ],
        "regulations": [regulation("REG-1", "ING1"), regulation("REG-2", None)],
        "papers": [{**dict.fromkeys(ln.SOURCE_COLS["papers"]), "paper_id": "PMC1"}],
        "evidence": [stored(row) for row in labeled if row["in_evidence_csv"] == "true"],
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


def test_check_memo_is_not_loaded(source, labeled):
    source["ingredients"][0]["effect_basis"]["미백"] = {**NOTICE, "설명": "확인용 메모"}
    props = ln.build_graph(source, labeled)["relations"]["HAS_EFFECT"][0]["props"]
    assert "확인용 메모" not in props.values()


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


def test_combo_evidence_points_to_both_without_synergy_relation(source, labeled):
    """후보 문장을 성분끼리의 시너지로 잇지 않고, 구분은 근거 노드에 남긴다"""
    graph = ln.build_graph(source, labeled)
    about = [r["end"] for r in graph["relations"]["ABOUT"] if r["start"] == "EV-c"]
    assert about == ["ING1", "ING2"]
    assert graph["nodes"]["Evidence"][2]["relation"] == "시너지 후보"
    assert ("Ingredient", "Ingredient") not in ln.RELATIONS.values()


@pytest.mark.parametrize("change", [{"sentence": "x"}, {"relation": None}, {"conc_pct": 1.0}])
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


def test_other_loaders_relations_are_not_detached():
    queries = [ln.stale_node_query(label) for label in ln.NODE_KEYS]
    assert not any("DETACH" in query for query in queries)


def test_missing_connection_stops(monkeypatch):
    monkeypatch.delenv("NEO4J_PASSWORD", raising=False)
    with pytest.raises(SystemExit, match="NEO4J_PASSWORD"):
        ln.connection()
