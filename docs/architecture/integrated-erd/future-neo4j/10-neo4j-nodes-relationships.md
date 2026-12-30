# Neo4j 노드와 관계 정의서

> **통합 ERD 확정본 v4, 2026-12-30.** 나지인·박소희의 최신 전처리 결과와 검토 의견을 반영했다. 서비스 DB에는 아직 만들거나 적재하지 않았다. v3 DDL은 박소희가 임시 PostgreSQL 17에서 실행해 성공했고, v4에서 더한 `ingredient_merge` 표와 Cypher는 실행 전이다. Neo4j 부분은 강민지 확인 전이다.

노드 4종, 관계 3종이다. 노드 하나(GraphVersion)는 관리용이다.

## 노드

### Ingredient

논문이나 승인된 조합 근거와 이어진 성분. 고유 식별자는 `ingredient_id`, 예상 206개.

| 속성 | 타입 | 필수 | 원본 대응 | 뜻 |
|---|---|---|---|---|
| ingredient_id | STRING | 필수 | ingredient.ingredient_id | 성분 번호 |

### Paper

선별을 통과하고 철회되지 않은 논문. 고유 식별자는 `paper_id`, 예상 15,602개.

| 속성 | 타입 | 필수 | 원본 대응 | 뜻 |
|---|---|---|---|---|
| paper_id | STRING | 필수 | paper.paper_id | Europe PMC 번호 |
| is_review | BOOLEAN | 필수 | paper.is_review | 종설 여부. 순위 조정에 쓴다 |
| has_human_terms | BOOLEAN | 필수 | paper.has_human_terms | 사람 시험 단어가 있는지. 순위 조정에 쓴다 |
| abstract_sha256 | STRING | 필수 | paper.abstract_sha256 | 조각을 만든 초록의 해시. 바뀐 논문을 찾는다 |

### PaperChunk

초록을 문장 끝에서 약 1,000자로 나눈 글. 고유 식별자는 `chunk_id`, 예상 34,866개(태그를 지우고 1,000자 기준으로 계산한 추정).

| 속성 | 타입 | 필수 | 원본 대응 | 뜻 |
|---|---|---|---|---|
| chunk_id | STRING | 필수 | paper_id + 순번 | 조각 번호 |
| chunk_no | INTEGER | 필수 | 생성 | 논문 안의 순서 |
| text | STRING | 필수 | paper.csv abstract | HTML 태그를 지운 글 |
| embedding | LIST<FLOAT> 384개 | 필수 | multilingual-e5-small | 의미 검색용 벡터 |

### GraphVersion

두 DB의 버전을 맞춰 보는 표시. 고유 식별자는 `name`, 예상 1개.

| 속성 | 타입 | 필수 | 원본 대응 | 뜻 |
|---|---|---|---|---|
| name | STRING | 필수 | 고정값 active | 노드 하나만 둔다 |
| status | STRING | 필수 | 동기화 작업 | updating 또는 ready |
| graph_sync_run_id | INTEGER | 필수 | pipeline_run.pipeline_run_id | 마지막 그래프 반영 실행 |
| data_version | STRING | ready일 때 | pipeline_run.output_version | 반영한 데이터 버전 |
| finished_at | DATETIME | ready일 때 | 동기화 작업 | 끝난 시각 |

## 관계

| 종류 | 방향 | 예상 수 | 뜻 | 중복을 막는 기준 | 속성 | 만드는 조건 |
|---|---|---|---|---|---|---|
| RETRIEVED_FOR | Paper → Ingredient | 5,883 | 논문이 그 성분 이름으로 검색됨. 효능 근거가 아니다 | 두 노드의 조합 | is_ambiguous_name | paper_ingredient 한 행마다 하나 |
| HAS_CHUNK | Paper → PaperChunk | 34,866 | 논문의 초록 조각 | 조각이 논문 하나에만 속함 | 없음 | 조각마다 하나 |
| PAIR_EVIDENCE | Ingredient → Ingredient | 0 | 사람이 승인한 조합·충돌 근거. 뜻은 대칭이라 번호가 작은 쪽에서 큰 쪽으로만 만들고, 찾을 때는 방향을 보지 않는다 | evidence_id | relation_type, paper_id | 승인된 ingredient_pair_evidence 한 행마다 하나 |

농도, pH, 제형, 근거 수준은 자료에 없어 속성을 만들지 않았다. 근거가 생기면 `ingredient_pair_evidence`에 먼저 컬럼을 더한다.

**근거를 노드로 만들지 않은 이유.** 근거 하나는 성분 두 개와 논문 하나로 끝난다. 근거마다 관계를 하나씩 만들면 같은 성분 쌍에 논문이 여러 편이어도 모두 표현된다. 후보 80쌍 중 논문이 2편 이상인 쌍은 10쌍이다.

## 넣지 않은 것

| 후보 | 결정 | 이유 |
|---|---|---|
| 제품(Product) | 제외 | 성분이 든 제품은 PostgreSQL JOIN 한 번이면 된다. 제품 337개뿐이다 |
| 국가·관할(Jurisdiction) | 제외 | 규제 판정은 PostgreSQL에서만 한다. 팀이 정한 방식이다 |
| 규제(Regulation) | 제외 | 조항 17,280개를 복사해도 새로 가능한 조회가 없다 |
| 효능(Effect) | 제외 | 효능 자료가 없다. 임의로 만들지 않는다 |
| 근거(Evidence) | 관계로 표현 | 근거 하나는 성분 두 개와 논문 하나뿐이다. 관계를 근거마다 하나씩 만들면 여러 논문도 표현된다 |
| 논문을 찾지 않은 성분 26,410개 | 제외 | 이어진 관계가 없는 노드는 탐색에 쓰이지 않는다 |
| 버전 표시(GraphVersion) | 추가 | 두 DB가 어긋났는지 확인하는 노드 1개 |

## 제약과 인덱스

고유 제약 5개, 키워드 인덱스 1개, 벡터 인덱스 1개다. 정의는 20번 파일에 있다. Community판에는 필수 속성 제약이 없어 적재기가 검사한다([Neo4j 문서](https://neo4j.com/docs/cypher-manual/current/schema/constraints/create-constraints/)).

## 자주 쓰는 조회

### 실험대 성분들 사이의 근거와 원문

```cypher
MATCH (a:Ingredient)-[r:PAIR_EVIDENCE]-(b:Ingredient)
WHERE a.ingredient_id IN $ids AND b.ingredient_id IN $ids AND a.ingredient_id < b.ingredient_id
MATCH (p:Paper {paper_id: r.paper_id})-[:HAS_CHUNK]->(c:PaperChunk)
RETURN a.ingredient_id, b.ingredient_id, r.relation_type, r.evidence_id, p.paper_id, collect(c.text)[..3] AS texts
LIMIT 50
```

성분, 다른 성분, 논문, 조각을 잇는다. SQL로도 되지만 JOIN 4번이 필요하고, 조각이 이미 Neo4j에 있어 한 번에 끝난다.

### 의미 검색 뒤 물어본 성분의 논문을 위로

```cypher
CALL db.index.vector.queryNodes('chunk_embedding', 50, $question_vector) YIELD node, score
MATCH (p:Paper)-[:HAS_CHUNK]->(node)
OPTIONAL MATCH (p)-[x:RETRIEVED_FOR]->(i:Ingredient) WHERE i.ingredient_id IN $ids
RETURN p.paper_id, node.chunk_id, node.text, score, count(i) AS matched, p.has_human_terms
ORDER BY score DESC
```

검색 결과에서 바로 논문과 성분으로 이어 간다. PostgreSQL에서 하려면 검색 결과를 다시 옮겨야 한다.

### 키워드 검색

```cypher
CALL db.index.fulltext.queryNodes('chunk_text', $keywords, {limit: 50}) YIELD node, score
MATCH (p:Paper)-[:HAS_CHUNK]->(node)
RETURN p.paper_id, node.chunk_id, node.text, score
```

의미 검색과 같은 자리에서 순위를 합친다.

### 한 성분과 근거가 있는 다른 성분

```cypher
MATCH (a:Ingredient {ingredient_id: $id})-[r:PAIR_EVIDENCE]-(b:Ingredient)
RETURN b.ingredient_id, r.relation_type, count(*) AS papers
ORDER BY papers DESC LIMIT 20
```

방향과 관계없이 이웃을 바로 찾는다. SQL은 양쪽 컬럼을 따로 찾아 합쳐야 한다.

조회는 최대 3단계로 묶고 `LIMIT`를 붙인다. 길이를 정하지 않은 탐색(`*`)은 쓰지 않는다.
