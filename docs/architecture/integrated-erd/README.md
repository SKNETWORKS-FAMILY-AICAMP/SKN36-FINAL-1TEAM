# FIT:CH 통합 데이터 ERD v4

> 이슈 #195, 2026-12-30. PostgreSQL 구조는 확정본이다. 서비스 DB에는 아직 만들거나 적재하지 않았다. Neo4j 범위는 강민지 확인 전이다.
>
> **v4.1(2026-12-30 팀 합의):** 벡터 검색은 pgvector(`paper_chunk` 표, 총 30개), Neo4j는 고도화로 미룬다. 아래 그림은 v4다. [00-changes.md](00-changes.md) 참고.

나지인과 박소희의 전처리 결과 16종을 PostgreSQL 표 29개와 View 6개, 작은 Neo4j 그래프로 합쳤다. 기존 `dev`의 ERD, 모델, 마이그레이션은 쓰지 않았다.

## PostgreSQL

![PostgreSQL 전체 ERD](images/postgresql-erd.svg)

## Neo4j

![Neo4j 그래프](images/neo4j-graph.svg)

## 먼저 볼 문서

- 표를 만드는 사람: [19번 DDL](19-postgresql-ddl.sql), [09번 정의서](09-postgresql-tables.md)
- 적재하는 사람: [17번 체크리스트](17-initial-load-checklist.md), [11번 동기화](11-id-mapping-and-sync.md)
- 화면과 AI를 만드는 사람: [12번 화면](12-screen-data-mapping.md), [13번 AI](13-ml-rag-agent-mapping.md)
- 남은 일: [18번](18-decisions-and-open-items.md)

HTML 파일은 GitHub에서 그림으로 보이지 않는다. 내려받아 브라우저로 연다.

## 전체 문서

문서 안의 "9번 문서"는 아래 번호를 가리킨다.

| 번호 | 파일 | 내용 |
|---|---|---|
| 00 | [00-changes.md](00-changes.md) | v2·v3에서 바뀐 것 |
| 01 | [01-data-architecture.html](01-data-architecture.html) | 전체 설계를 한 화면에 모은 HTML |
| 02 | [02-postgresql-erd.html](02-postgresql-erd.html) | PostgreSQL ERD HTML(확대·이동, 표 정의) |
| 03 | [03-neo4j-graph.html](03-neo4j-graph.html) | Neo4j 그래프 HTML |
| 04 | [04-postgresql-erd.dbml](04-postgresql-erd.dbml)<br>[04-postgresql-erd.mmd](04-postgresql-erd.mmd) | PostgreSQL ERD 원본(DBML, Mermaid) |
| 05 | [05-neo4j-graph.json](05-neo4j-graph.json)<br>[05-neo4j-graph.mmd](05-neo4j-graph.mmd) | Neo4j 그래프 원본(JSON, Mermaid) |
| 06 | [06-dataset-validation.md](06-dataset-validation.md) | 데이터셋 검증 결과와 파일별 컬럼 |
| 07 | [07-shared-and-duplicate-data.md](07-shared-and-duplicate-data.md) | 공통 데이터와 중복 분석 |
| 08 | [08-storage-decisions.md](08-storage-decisions.md) | 데이터별 저장 위치 |
| 09 | [09-postgresql-tables.md](09-postgresql-tables.md) | 표와 컬럼 정의 |
| 10 | [10-neo4j-nodes-relationships.md](10-neo4j-nodes-relationships.md) | 노드와 관계 정의, 대표 조회 |
| 11 | [11-id-mapping-and-sync.md](11-id-mapping-and-sync.md) | 두 DB의 번호 연결과 동기화 |
| 12 | [12-screen-data-mapping.md](12-screen-data-mapping.md) | 화면별 조회 |
| 13 | [13-ml-rag-agent-mapping.md](13-ml-rag-agent-mapping.md) | ML·RAG·에이전트 조회 |
| 14 | [14-structure-optimization.md](14-structure-optimization.md) | 표와 그래프를 줄인 근거 |
| 15 | [15-performance-and-cost.md](15-performance-and-cost.md) | 성능과 AWS 비용 |
| 16 | [16-mock-data-separation.md](16-mock-data-separation.md) | 목업 분리 |
| 17 | [17-initial-load-checklist.md](17-initial-load-checklist.md) | 적재 순서와 체크리스트 |
| 18 | [18-decisions-and-open-items.md](18-decisions-and-open-items.md) | 확정 내용과 남은 일 |
| 19 | [19-postgresql-ddl.sql](19-postgresql-ddl.sql) | PostgreSQL DDL |
| 20 | [20-neo4j-constraints.cypher](20-neo4j-constraints.cypher) | Neo4j 제약과 인덱스 |

## 확인하지 못한 것

- v4 DDL은 실제 PostgreSQL에서 실행하지 않았다. v3는 임시 PostgreSQL 17에서 성공했고, v4는 `ingredient_merge` 표 하나를 더했다.
- 행 검사는 파이썬 메모리에서 했다. 나지인 자료는 실제 DB에 넣어 보지 않았다.
- Cypher는 실행하지 않았다.

원본과 전처리 결과는 저장소에 없다.
