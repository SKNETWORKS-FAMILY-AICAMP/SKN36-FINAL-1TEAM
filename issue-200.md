제목: [DB] 통합 ERD v4.1 기반 PostgreSQL(pgvector) 스키마 및 마이그레이션 구축
라벨: area: data-rag, area: backend, phase: p0
담당: 박소희

---

## 작업 목적

통합 ERD v4.1을 기준으로 참조 데이터와 서비스 데이터의 PostgreSQL 스키마, Django 마이그레이션을 구축한다. 5주차 산출물(벡터DB 구축)에 맞춰 벡터 검색은 pgvector를 사용하고, Neo4j는 고도화로 미룬다.

## 작업 내용

### 1. PostgreSQL 스키마
- [ ] 참조 표 30개(`mock` 2개 포함), View 6개 생성
- [ ] 서비스 표 13개(회원, 프로젝트, 실험대, 대화, 노트, 문서, 제조사 추천) 모델
- [ ] v4.1 추가: `vector` 확장, `paper_chunk` 표(논문 조각, 한국어·영어, halfvec 512차원), HNSW·전문 검색 인덱스
- [ ] PK, FK, UNIQUE, CHECK, Index 적용

### 2. 마이그레이션
- [ ] Django `refdata` 앱: `0001_erd_v4`, `0002_roles`, `0003_paper_chunk`, `0004_service_links`, `0005_common_seed`(공통 표 초기값), `accounts`·`workspace` `0001`
- [ ] 스키마 전용 설정 `config.settings_schema` (서비스 설정과 분리)
- [ ] 재실행해도 변화가 없는지 확인

### 3. DB 접근 권한과 연결
- [ ] 환경변수 `SCHEMA_DATABASE_URL`
- [ ] 적재·조회·목업 조회·서비스 역할 분리
- [ ] 로컬 pgvector DB(`refdb`) 추가

### 4. 검증과 문서
- [ ] PostgreSQL 17 + pgvector에서 마이그레이션 실행
- [ ] 표·View 수, 제약조건, 권한, 벡터 정렬 테스트
- [ ] ERD 문서(v4.1)와 실행 가이드 작성

## 완료 기준
- 참조 표 30개, 서비스 표 13개, View 6개가 생성되고 ERD 문서와 일치
- 마이그레이션 실행·재실행 검증
- 권한과 목업 분리 검증
- 자동화 테스트 통과
- 적재 담당자용 실행 가이드 작성

## 작업 범위 제외
- 전처리 데이터 초기 적재, 논문 번역·조각·임베딩 생성
- 검색(RAG) 구현
- Neo4j (고도화)
- 서비스 표를 쓰는 API와 화면, DB 켜기(`compose.yaml`)
- 실제 Supabase·AWS 반영

## 관련
- #195, #199, #202
