# v4 → v5 변경사항 (2026-12-30)

| 항목 | v4 | v5 |
|---|---|---|
| 데이터베이스 | PostgreSQL + Neo4j | PostgreSQL + pgvector (Neo4j는 고도화) |
| 표 | 29개 | 43개 (참조 30 + 서비스 13) |
| 논문 조각 | Neo4j, 초록, 384차원 | `paper_chunk`, 본문, 한국어·영어, halfvec 512 |
| 회원·프로젝트 | 없음 | 서비스 표 13개, 회원 번호 UUID |
| 공통 표 초기값 | 없음 | 마이그레이션에 포함 |
| 적용 방법 | DDL 파일 | Django 마이그레이션 (#200, PR 206 머지) |

## 파일 안내
- 먼저 `01-data-architecture.html`, `02-postgresql-erd.html`을 연다.
- 문서 번호는 v4와 같다. 03·05·10·20(Neo4j)은 `future-neo4j/`에 옮겼다. 21번(효능 그룹 검토 초안)은 팀에서 정한 내용이 아니라 뺐다.
- v4의 그림 파일(`images/`)은 다시 만들지 않았다. 02번 HTML이 대신한다.

## v5 검토 뒤 고친 것
- `ai_runs`에 `(project_id, request_id)` 유일 규칙을 추가했다(`workspace.0002`). 예전 서비스와 같은 방식으로 중복 실행을 막는다.
- `paper.review_status` 설명을 고쳤다. 철회된 논문은 정보를 남기고 `paper_chunk` 조각만 지운다.

## 나중에 정할 것
`paper_chunk` 형식(논문 범위, 임베딩 모델과 차원, `text_ko` 필수 여부), 논문 역할 분담, 자료 이용 조건 (18번 문서). 공용 DB 위치는 #211에서 기존 EC2로 정했다.
