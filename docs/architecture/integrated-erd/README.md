# FIT:CH 통합 데이터 ERD v5

> 이슈 #200, 2026-12-30. PostgreSQL + pgvector 하나를 쓴다. 표 45개(참조 32, 서비스 13)와 View 6개다.
> 공용 DB는 기존 EC2의 PostgreSQL이다(#211, [EC2 공용 PostgreSQL](../ec2-postgresql.md)). 2026-12-31 공용 DB(기존 EC2)에 표를 만들고 성분·규제와 시장 데이터를 적재했다. 논문은 적재 전이고, 수출 예측 표(#219)는 아직 공용 DB에 없다.

DB에 적용하는 것은 `web/refdata`, `web/accounts`, `web/workspace`의 Django 마이그레이션이다. 19번 DDL은 그 결과를 뽑은 참고 자료이므로 직접 실행하지 않는다. 실행 방법은 [web/refdata/README.md](../../../web/refdata/README.md)에 있다.

## 참조 표의 관계

출처·원본·실행 이력 표(`data_source`, `source_file`, `pipeline_run`)로 가는 선은 뺐다.

```mermaid
erDiagram
  country ||--o{ manufacturer : ""
  country ||--o{ market_indicators : ""
  country ||--o{ market_size_yearly : ""
  country ||--o{ marketing_event : ""
  country ||--o{ mock_radar_scenario : ""
  country ||--o{ product : ""
  country ||--o{ search_interest : ""
  country ||--o{ trade_monthly : ""
  ingredient ||--o{ ingredient_alias : ""
  ingredient ||--o{ ingredient_merge : ""
  ingredient ||--o{ ingredient_pair_evidence : ""
  ingredient ||--o{ ingredient_regulation : ""
  ingredient ||--o{ paper_ingredient : ""
  ingredient ||--o{ reference_product_ingredient : ""
  jurisdiction ||--o{ ad_expression_rule : ""
  jurisdiction ||--o{ country : ""
  jurisdiction ||--o{ ingredient_regulation : ""
  manufacturer ||--o{ manufacturer_certification : ""
  manufacturer ||--o{ manufacturer_offer : ""
  manufacturer ||--o{ manufacturer_site : ""
  manufacturer_site ||--o{ manufacturer_certification : ""
  mock_radar_scenario ||--o{ mock_radar_week : ""
  paper ||--o{ ingredient_pair_evidence : ""
  paper ||--o{ paper_chunk : ""
  paper ||--o{ paper_ingredient : ""
  paper_chunk ||--o{ paper_card : ""
  product ||--o{ product_monthly : ""
  product ||--o{ product_review : ""
  product_type ||--o{ mock_radar_scenario : ""
  product_type ||--o{ product : ""
  product_type ||--o{ search_interest : ""
  reference_product ||--o{ reference_product_ingredient : ""
```

## 서비스 표의 관계

```mermaid
erDiagram
  ai_runs ||--o{ chat_messages : ""
  ai_runs ||--o{ documents : ""
  ai_runs ||--o{ lab_ab_tests : ""
  ai_runs ||--o{ lab_notes : ""
  country ||--o{ project_versions : ""
  country ||--o{ projects : ""
  documents ||--o{ manufacturer_matches : ""
  documents ||--o{ saved_documents : ""
  ingredient ||--o{ bench_items : ""
  lab_notes ||--o{ lab_ab_tests : ""
  lab_notes ||--o{ projects : ""
  manufacturer ||--o{ manufacturer_matches : ""
  note_folders ||--o{ lab_notes : ""
  product_type ||--o{ projects : ""
  projects ||--o{ ai_runs : ""
  projects ||--o{ bench_items : ""
  projects ||--o{ chat_messages : ""
  projects ||--o{ documents : ""
  projects ||--o{ lab_ab_tests : ""
  projects ||--o{ lab_notes : ""
  projects ||--o{ note_folders : ""
  projects ||--o{ project_versions : ""
  projects ||--o{ saved_documents : ""
  users ||--o{ ai_runs : ""
  users ||--o{ ai_usage : ""
  users ||--o{ projects : ""
```

## 문서

HTML은 내려받아 브라우저로 연다. 3·5·10·20번은 Neo4j 문서라 `future-neo4j/`로 옮겼다.

| 번호 | 파일 | 내용 |
|---|---|---|
| 00 | [00-changes.md](00-changes.md) | v4에서 바뀐 것 |
| 01 | [01-data-architecture.html](01-data-architecture.html) | 전체 구성, 저장 위치, 화면별 데이터 |
| 02 | [02-postgresql-erd.html](02-postgresql-erd.html) | 전체 ERD(확대, 표를 누르면 연결 강조) |
| 04 | [04-postgresql-erd.dbml](04-postgresql-erd.dbml) | ERD 원본 DBML |
| 04 | [04-postgresql-erd.mmd](04-postgresql-erd.mmd) | ERD 원본 Mermaid |
| 06 | [06-dataset-validation.md](06-dataset-validation.md) | 데이터셋 검증 결과 |
| 07 | [07-shared-and-duplicate-data.md](07-shared-and-duplicate-data.md) | 공통 데이터와 중복 분석 |
| 08 | [08-storage-decisions.md](08-storage-decisions.md) | 데이터별 저장 위치 |
| 09 | [09-postgresql-tables.md](09-postgresql-tables.md) | 참조 표 32개의 컬럼 정의 |
| 11 | [11-id-mapping-and-sync.md](11-id-mapping-and-sync.md) | 번호 연결, 적재·갱신·삭제 |
| 12 | [12-screen-data-mapping.md](12-screen-data-mapping.md) | 화면별 조회 |
| 13 | [13-ml-rag-agent-mapping.md](13-ml-rag-agent-mapping.md) | ML·RAG·에이전트 조회 |
| 14 | [14-structure-optimization.md](14-structure-optimization.md) | 표를 줄인 근거 |
| 15 | [15-performance-and-cost.md](15-performance-and-cost.md) | 성능과 비용 |
| 16 | [16-mock-data-separation.md](16-mock-data-separation.md) | 목업 분리 |
| 17 | [17-initial-load-checklist.md](17-initial-load-checklist.md) | 적재 순서와 체크리스트 |
| 18 | [18-decisions-and-open-items.md](18-decisions-and-open-items.md) | 확정 내용과 남은 일 |
| 19 | [19-postgresql-ddl.sql](19-postgresql-ddl.sql) | 전체 DDL(참고용) |
| 22 | [22-service-tables.md](22-service-tables.md) | 서비스 표 13개 |
| 23 | [23-export-forecast-contract.md](23-export-forecast-contract.md) | 수출 예측의 저장, 입력 추적, 단위, 최신 묶음 조회 |
| - | [future-neo4j/](future-neo4j/README.md) | 고도화 때 참고할 v4의 Neo4j 설계. 지금 구조가 아니다 |

## 확인한 것

2026-12-30, 로컬 PostgreSQL 17.12 + pgvector에서 확인했다.

- 마이그레이션 결과와 19번 DDL이 같다. DBML과 Mermaid의 표 43개도 DDL과 맞는다.
- 두 담당자의 전처리 자료를 모두 넣었다. 제약 위반 0건이고 행 수가 17번 문서와 같다.
- View 6개가 실제 자료로 조회된다.

2026-12-31에 수출 예측 표를 더한 뒤 DDL, DBML, Mermaid, HTML의 표 44개와 칸 504개를 DB와 다시 대조했다.

확인하지 못한 것은 논문 조각 적재, 검색 정확도와 속도, AWS 적용이다. 원본과 전처리 결과는 저장소에 없다.
