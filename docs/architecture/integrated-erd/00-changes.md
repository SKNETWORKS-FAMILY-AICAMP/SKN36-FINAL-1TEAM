# v4 → v5 변경사항 (2026-12-30)

| 항목 | v4 | v5 |
|---|---|---|
| 데이터베이스 | PostgreSQL + Neo4j | PostgreSQL + pgvector (Neo4j는 고도화) |
| 표 | 29개 | 43개 (참조 30 + 서비스 13). #219에서 44개 |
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

## v5에 더한 것 (2026-12-31, #217)

버전은 v5를 유지한다. 표와 관계 수는 같고 칸은 486개에서 489개가 됐다. 적용은 `refdata.0006` 마이그레이션이다.

| 표 | 변경 |
|---|---|
| `paper` | `epmc_source` 허용 값에 `DOI` 추가(Europe PMC에 없는 논문) |
| `paper_chunk` | `translation_model`, `is_abstract_only`, `source_paragraphs` 추가. 모두 비울 수 있다 |

## 수출 예측 표 추가 (2026-12-31, #219)

버전은 v5를 유지한다. 적용은 `refdata.0007` 마이그레이션이다. **공용 DB에는 아직 적용하지 않았다.** 기존 표와 View는 바뀌지 않는다.

| 항목 | 전 | 후 |
|---|---|---|
| 표 | 43 (참조 30) | 44 (참조 31) |
| 칸 / FK / UNIQUE / CHECK / 인덱스 | 489 / 107 / 31 / 132 / 127 | 504 / 110 / 32 / 143 / 129 |
| View | 6 | 6 |
| 권한 역할 | 4 | 5 (`fitch_forecaster`) |

`market_indicators`에 ML 수출 예측을 실행마다 42행씩 쌓는다. 저장·조회 규칙은 [23번 문서](23-export-forecast-contract.md)에 있다.

## 나중에 정할 것
논문 역할 분담, 자료 이용 조건 (18번 문서). `paper_chunk` 형식은 #217에서 정했다. 공용 DB 위치는 #211에서 기존 EC2로 정했다.
