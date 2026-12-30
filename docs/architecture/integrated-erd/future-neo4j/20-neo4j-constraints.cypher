// FIT:CH Neo4j 제약과 인덱스 v4 (2026-12-30). 강민지 확인 전이며 실행하지 않았다.
// 참고: 효능·계열(v5) 구조는 고도화 예정이며 21-effect-group-design.md에만 남긴다.
// Neo4j 5.13 이상을 가정했다. 실제 서버 버전을 확인한 뒤 쓴다.
// Community판은 고유 제약만 지원한다. 필수 속성은 적재기가 검사한다.

// 1. 고유 제약 (같은 속성의 인덱스가 함께 생긴다)
CREATE CONSTRAINT ingredient_id_unique IF NOT EXISTS FOR (i:Ingredient) REQUIRE i.ingredient_id IS UNIQUE;
CREATE CONSTRAINT paper_id_unique IF NOT EXISTS FOR (p:Paper) REQUIRE p.paper_id IS UNIQUE;
CREATE CONSTRAINT chunk_id_unique IF NOT EXISTS FOR (c:PaperChunk) REQUIRE c.chunk_id IS UNIQUE;
CREATE CONSTRAINT graph_version_unique IF NOT EXISTS FOR (g:GraphVersion) REQUIRE g.name IS UNIQUE;
CREATE CONSTRAINT pair_evidence_unique IF NOT EXISTS FOR ()-[r:PAIR_EVIDENCE]-() REQUIRE r.evidence_id IS UNIQUE;

// 2. 논문 검색용 인덱스 (키워드와 의미)
CREATE FULLTEXT INDEX chunk_text IF NOT EXISTS FOR (c:PaperChunk) ON EACH [c.text]
OPTIONS {indexConfig: {`fulltext.analyzer`: 'english'}};
CREATE VECTOR INDEX chunk_embedding IF NOT EXISTS FOR (c:PaperChunk) ON (c.embedding)
OPTIONS {indexConfig: {`vector.dimensions`: 384, `vector.similarity_function`: 'cosine'}};

// 3. 적재 (배치 컨테이너가 $rows를 나눠 보낸다. 조각은 한 번에 500개부터 시작해 메모리를 보고 조정)
// 시작할 때 버전 표시를 updating으로 바꾼다
MERGE (g:GraphVersion {name: 'active'}) SET g.status = 'updating', g.graph_sync_run_id = $run_id;

UNWIND $rows AS r
MERGE (i:Ingredient {ingredient_id: r.ingredient_id});

UNWIND $rows AS r
MERGE (p:Paper {paper_id: r.paper_id})
SET p.is_review = r.is_review, p.has_human_terms = r.has_human_terms;

// 초록이 바뀐 논문만: 옛 조각을 지우고 새 조각을 넣은 뒤 해시를 쓴다. 한 트랜잭션이라 중간 상태가 남지 않는다
UNWIND $papers AS r
MATCH (p:Paper {paper_id: r.paper_id})
CALL (p) { MATCH (p)-[:HAS_CHUNK]->(old:PaperChunk) DETACH DELETE old }
WITH p, r
UNWIND r.chunks AS c
CREATE (k:PaperChunk {chunk_id: r.paper_id + ':' + toString(c.no), chunk_no: c.no, text: c.text, embedding: c.embedding})
CREATE (p)-[:HAS_CHUNK]->(k)
WITH DISTINCT p, r
SET p.abstract_sha256 = r.abstract_sha256;

UNWIND $rows AS r
MATCH (p:Paper {paper_id: r.paper_id}), (i:Ingredient {ingredient_id: r.ingredient_id})
MERGE (p)-[x:RETRIEVED_FOR]->(i) SET x.is_ambiguous_name = r.is_ambiguous_name;

// 사람이 승인한 근거만. 번호가 작은 성분에서 큰 성분으로 한 방향만 만든다
UNWIND $rows AS r
MATCH (a:Ingredient {ingredient_id: r.ingredient_a_id}), (b:Ingredient {ingredient_id: r.ingredient_b_id})
MERGE (a)-[x:PAIR_EVIDENCE {evidence_id: r.evidence_id}]->(b)
SET x.relation_type = r.relation_type, x.paper_id = r.paper_id;

// 개수 검사를 통과한 뒤에만
MATCH (g:GraphVersion {name: 'active'}) SET g.status = 'ready', g.data_version = $data_version, g.finished_at = datetime();
