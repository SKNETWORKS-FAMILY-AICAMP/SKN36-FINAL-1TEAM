"""성분 관계 조회(TL-16): 고른 성분의 기능·그룹, 충돌·시너지, 판매 국가 규제를 찾는다.

규제(TL-04)와 조합(TL-13) 도구에 넘기는 재료다. 일반 상담에는 쓰지 않는다. 여기서 판정하지 않는다.
관계가 없다는 것은 "그래프에 없음"이지 안전하거나 허용된다는 뜻이 아니다.
"""

from collections.abc import Callable, Sequence
from typing import Any

from backend.app.ai.tools.lab_tools import EvidenceQuery, GraphRelation
from backend.app.domains.market.exports import to_iso3

MAX_EFFECT_PAPERS = 3  # 기능 하나에 붙이는 논문 수(사람 연구 등 앞선 근거부터)

# 아래 조회가 따라가는 관계. 하나라도 통째로 없으면 적재가 덜 된 그래프다
NEEDED_RELATIONS = (
    "HAS_EFFECT",
    "ABOUT",
    "ON_EFFECT",
    "FROM_PAPER",
    "IN_GROUP",
    "RULE_CONFLICT",
    "RULE_SYNERGY",
    "SYNERGY_WITH",
    "FOLLOWS",
    "ISSUED_BY",
    "APPLIES_TO",
)
LOADED_QUERY = "RETURN " + ", ".join(
    f"EXISTS {{ ()-[:{name}]->() }} AS {name}" for name in NEEDED_RELATIONS
)
KNOWN_QUERY = """
RETURN COLLECT { MATCH (i:Ingredient) WHERE i.ingredient_id IN $ids RETURN i.ingredient_id } AS ids,
       EXISTS { MATCH (:Country {country_code: $country})-[:FOLLOWS]->(:Jurisdiction) } AS country
"""
# 추천에 쓰는 효능만 읽는다. 참고 효능(EFFECT_REFERENCE)은 효능이 있다고 말할 근거가 아니다
EFFICACY_QUERY = """
MATCH (i:Ingredient)-[r:HAS_EFFECT]->(f:Effect) WHERE i.ingredient_id IN $ids
RETURN i.ingredient_id AS ingredient, f.effect_code AS effect, r.basis AS basis,
       COLLECT {
         MATCH (i)<-[:ABOUT]-(e:Evidence)-[:ON_EFFECT]->(f), (e)-[:FROM_PAPER]->(p:Paper)
         WHERE e.evidence_rank IN [1, 2] AND e.result_direction = '좋음'
         WITH p.paper_id AS paper, min(e.evidence_rank) AS rank
         RETURN paper ORDER BY rank, paper LIMIT $papers
       } AS papers
ORDER BY ingredient, effect
"""
GROUP_QUERY = """
MATCH (i:Ingredient)-[:IN_GROUP]->(g:IngredientGroup) WHERE i.ingredient_id IN $ids
RETURN i.ingredient_id AS ingredient, g.group_id AS group ORDER BY ingredient, group
"""
RULE_QUERY = """
MATCH (a:Ingredient)-[:IN_GROUP]->(ga)-[r:RULE_CONFLICT|RULE_SYNERGY]->(gb)<-[:IN_GROUP]-(b)
WHERE a.ingredient_id IN $ids AND b.ingredient_id IN $ids AND a <> b
RETURN type(r) = 'RULE_CONFLICT' AS conflict, r.rule_id AS rule,
       [a.ingredient_id, ga.group_id, gb.group_id, b.ingredient_id] AS path
ORDER BY rule, path
"""
PAPER_SYNERGY_QUERY = """
MATCH (a:Ingredient)-[r:SYNERGY_WITH]->(b:Ingredient)
WHERE a.ingredient_id IN $ids AND b.ingredient_id IN $ids
RETURN a.ingredient_id AS a, b.ingredient_id AS b, r.evidence_key AS evidence, r.paper_id AS paper
ORDER BY evidence
"""
REGULATION_QUERY = """
MATCH (:Country {country_code: $country})-[:FOLLOWS]->(j:Jurisdiction)
      <-[:ISSUED_BY]-(r:Regulation)-[:APPLIES_TO]->(i:Ingredient)
WHERE i.ingredient_id IN $ids
RETURN i.ingredient_id AS ingredient, r.reg_id AS regulation, j.jurisdiction_code AS jurisdiction,
       r.source_id AS source
ORDER BY ingredient, regulation
"""


ReadWork = Callable[..., list[GraphRelation]]


class GraphDataMissing(LookupError):
    """성분이나 국가가 그래프에 없음. 빈 결과로 돌려주면 충돌이 없다고 잘못 읽힌다"""


def relation(
    kind: str, path: Sequence[str], sources: Sequence[Any], rules: Sequence[str] = (), key: str = ""
) -> GraphRelation:
    """key: 같은 경로에 관계가 여럿일 때 구분하는 번호(규칙·근거)"""
    return GraphRelation(
        relation_id=":".join([kind, *([key] if key else []), *path]),
        kind=kind,
        path=list(path),
        rule_ids=list(rules),
        # 빈 출처가 "None"이라는 글자로 나가지 않게 빼고, 남는 출처가 없으면 여기서 오류가 난다
        source_ids=[str(source) for source in sources if source is not None],
    )


class IngredientGraph:
    """driver는 앱이 하나만 만들어 넘긴다. limit_time은 읽기 작업에 시간 제한을 거는 함수"""

    def __init__(
        self, driver: Any, limit_time: Callable[[ReadWork], ReadWork] = lambda work: work
    ) -> None:
        self._driver = driver
        self._read_relations = limit_time(read_relations)

    def close(self) -> None:
        self._driver.close()

    def require_loaded(self) -> None:
        """적재가 덜 된 그래프로 켜지면 "충돌·규제 없음"이 정상 답처럼 나가므로 멈춘다"""
        with self._driver.session(default_access_mode="READ") as session:
            loaded = session.execute_read(lambda tx: tx.run(LOADED_QUERY).data())[0]
        missing = [name for name in NEEDED_RELATIONS if not loaded[name]]
        if missing:
            raise RuntimeError(
                f"Neo4j에 관계가 없습니다: {', '.join(missing)}. 적재를 확인해주세요."
            )

    def find(self, query: EvidenceQuery) -> list[GraphRelation]:
        ids = list(dict.fromkeys(query.ingredient_ids))
        if not ids:
            return []
        country = to_iso3(query.market_country)
        with self._driver.session(default_access_mode="READ") as session:
            # 한 트랜잭션에서 읽어 다시 적재하는 중에도 자료가 섞이지 않게 한다
            return session.execute_read(self._read_relations, ids, country)


def read_relations(tx: Any, ids: list[str], country: str) -> list[GraphRelation]:
    def rows(query: str, **params: Any) -> list[dict[str, Any]]:
        return tx.run(query, ids=ids, **params).data()

    known = rows(KNOWN_QUERY, country=country)[0]
    lost = sorted(set(ids) - set(known["ids"]))
    if lost:
        raise GraphDataMissing(f"그래프에 없는 성분: {lost[:3]}")
    if not known["country"]:
        raise GraphDataMissing(f"그래프에 없는 국가: {country}")

    found = [
        relation("efficacy", [row["ingredient"], row["effect"]], row["papers"] or row["basis"])
        for row in rows(EFFICACY_QUERY, papers=MAX_EFFECT_PAPERS)
    ]
    # 그룹과 규칙의 출처는 규칙표(rules)의 번호다. 문구와 근거 등급은 TL-13이 그 표에서 읽는다
    for row in rows(GROUP_QUERY):
        rule = f"G-{row['group']}"
        found.append(relation("group", [row["ingredient"], row["group"]], [rule], [rule]))
    for row in rows(RULE_QUERY):
        kind = "conflict" if row["conflict"] else "synergy"
        found.append(relation(kind, row["path"], [row["rule"]], [row["rule"]], row["rule"]))
    for row in rows(PAPER_SYNERGY_QUERY):
        path = [row["a"], row["b"]]
        found.append(relation("paper_synergy", path, [row["paper"]], key=row["evidence"]))
    for row in rows(REGULATION_QUERY, country=country):
        path = [row["ingredient"], row["regulation"], row["jurisdiction"]]
        found.append(relation("regulation", path, [row["source"]]))
    return found
