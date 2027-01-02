# GitHub 이슈 초안 (커밋하지 않는 작업용 파일)

담당: 2·4·5·7번 박소희, 1·3·6·8·10번 나지인, 9·11번 공동.

---

## 1. [DB] 통합 ERD v4 기반 PostgreSQL 스키마 및 마이그레이션 구축

라벨: `area: backend`, `area: data-rag`, `enhancement`, `phase: p0`
담당: 나지인

```markdown
## 배경
통합 ERD v4(#195)를 기준으로 PostgreSQL 스키마를 만듭니다. 스키마는 한 사람이 관리합니다.

## 작업
- [ ] DDL과 Django 마이그레이션 중 적용 방식 확정
- [ ] 표 29개, View 6개 생성 확인
- [ ] PK, FK, UNIQUE, CHECK, Index 확인
- [ ] 읽기·쓰기 권한 분리
- [ ] 공통 표(country, product_type, jurisdiction) 초기 데이터 생성
- [ ] 회원·프로젝트·대화·보고서 등 서비스 운영 표는 dev2 백엔드 구조에 맞게 확인

## 참고
- docs/architecture/integrated-erd/19-postgresql-ddl.sql
- 2026-12-30 임시 PostgreSQL 17에서 DDL v4 실행 성공(표 29개, View 6개)

## 완료 조건
- 빈 DB에서 스키마를 한 번에 만들 수 있음
- dev2 대상 PR 리뷰 및 병합
```

---

## 2. [DB] Neo4j 스키마 및 제약조건·인덱스 구축

라벨: `area: data-rag`, `enhancement`, `phase: p0`
담당: 박소희

```markdown
## 배경
논문 검색과 성분 조합 근거를 위한 Neo4j 그래프를 만듭니다.

## 작업
- [ ] 노드·관계 구성 확정 (Ingredient, Paper, PaperChunk, GraphVersion)
- [ ] 효능·계열·규칙 후보 사람 승인 (21-effect-group-design.md)
- [ ] 고유 제약 5개, 키워드 인덱스 1개, 벡터 인덱스 1개 생성
- [ ] 임베딩 모델과 벡터 차원 확정 (현재 설계: multilingual-e5-small, 384)
- [ ] 폐기 예정 Cypher 문법 `CALL { WITH p ... }` 를 `CALL (p) { ... }` 로 변경
- [ ] 문서의 "확인 전" 표시 갱신

## 참고
- docs/architecture/integrated-erd/10-neo4j-nodes-relationships.md
- docs/architecture/integrated-erd/20-neo4j-constraints.cypher
- 2026-12-30 임시 Neo4j 5.26에서 제약·인덱스 생성 성공

## 완료 조건
- 빈 Neo4j에서 제약·인덱스를 만들고 조회 4개가 실행됨
- dev2 대상 PR 리뷰 및 병합
```

---

## 3. [Data] 공통 데이터 적재 모듈 구축 및 시장 데이터 초기 적재

라벨: `area: data-rag`, `enhancement`, `phase: p0`
담당: 나지인

```markdown
## 배경
두 담당자가 함께 쓰는 적재 규격을 만들고 시장 데이터를 적재합니다.

## 작업
- [ ] 공통 DB 연결·적재 모듈 (COPY 후 UPSERT, 데이터 1종 단위 트랜잭션)
- [ ] data_source, source_file, pipeline_run 기록 방식 확정
- [ ] 관세청 수출입, FastMoss 상품·리뷰, 시장 규모, 제조사, 마케팅 캘린더, 목업 적재
- [ ] 적재 전후 건수 비교

## 주의
- 단위와 이용 조건이 확인되지 않은 자료는 서비스에 노출하지 않음
- 목업 데이터는 실제 데이터와 분리(mock 스키마)

## 완료 조건
- 같은 자료를 두 번 넣어도 행 수가 그대로임
- dev2 대상 PR 리뷰 및 병합
```

---

## 4. [Data] 성분·규제·논문 데이터 초기 적재

라벨: `area: data-rag`, `enhancement`, `phase: p0`
담당: 박소희

```markdown
## 배경
전처리한 성분·규제·광고·검색 관심도·논문·제품 데이터를 PostgreSQL에 적재합니다.

## 작업
- [ ] 성분, 옛 성분 번호, 성분 별칭 적재
- [ ] 국가별 성분 규제, 광고 표현 규칙 적재
- [ ] Google Trends, Europe PMC 논문, Open Beauty Facts 적재
- [ ] 재적재 시 중복이 없는지 확인
- [ ] 공통 적재 규격이 정해지면 연결

## 주의
- 성분에 연결되지 않은 규제 조항은 적재하지 않음
- 승인(approve=Y)한 광고 규칙만 적재
- 승인된 성분 조합 근거가 없어 ingredient_pair_evidence 는 0행
- moisturizer를 크림으로 볼지 합의 전이라 제품 유형을 비움

## 완료 조건
- 적재 건수가 검증 문서와 일치
- 06-dataset-validation.md 의 국가별 규제 조항 수(74,859)를 원본 기준(74,887)과 대조해 정정
- dev2 대상 PR 리뷰 및 병합
```

---

## 5. [Data] PostgreSQL-Neo4j 그래프 동기화 파이프라인 구축

라벨: `area: data-rag`, `enhancement`, `phase: p0`
담당: 박소희

```markdown
## 배경
PostgreSQL을 기준으로 배치 작업이 Neo4j를 맞춥니다. 두 DB에 동시에 쓰지 않습니다.

## 작업
- [ ] 성분·논문 노드와 RETRIEVED_FOR 관계 생성
- [ ] 초록 HTML 태그 제거, 약 1,000자 조각 나누기, 임베딩 생성
- [ ] 초록 해시가 바뀐 논문만 다시 생성
- [ ] GraphVersion 으로 updating / ready 관리
- [ ] 개수·번호 검사, 철회 논문과 합쳐진 성분 반영

## 참고
- docs/architecture/integrated-erd/11-id-mapping-and-sync.md

## 완료 조건
- 여러 번 실행해도 노드·관계가 늘지 않음
- PostgreSQL에 없는 번호 0개, 조각 없는 논문 0편
- dev2 대상 PR 리뷰 및 병합
```

---

## 6. [Data] 시장 데이터 자동 수집 및 전처리 파이프라인 구축

라벨: `area: data-rag`, `enhancement`, `phase: p0`
담당: 나지인

```markdown
## 작업
- [ ] 관세청 수출입: 매월
- [ ] FastMoss 상품·리뷰: API 한도에 따라 결정
- [ ] 제조사 정보: 매월
- [ ] 시장 규모: 원본 갱신 시
- [ ] 마케팅 캘린더: 매월
- [ ] 초기 적재와 같은 적재 코드 사용

## 완료 조건
- 수집 → 전처리 → 검증 → 갱신이 명령 하나로 실행됨
- dev2 대상 PR 리뷰 및 병합
```

---

## 7. [Data] 성분·규제·논문 자동 수집 파이프라인 구축

라벨: `area: data-rag`, `enhancement`, `phase: p0`
담당: 박소희

```markdown
## 작업
- [ ] 식약처 성분: 매월
- [ ] 국가별 규제: 매주 변경 확인
- [ ] Europe PMC 논문: 매주
- [ ] Google Trends: 초기 매월, 필요하면 단축
- [ ] 초기 적재와 같은 적재 코드 사용
- [ ] 공통 스케줄러 규격에 연결

## 주의
- 사람 승인이 필요한 값은 자동으로 승인하지 않음

## 완료 조건
- 수집 → 전처리 → 검증 → 갱신이 명령 하나로 실행됨
- dev2 대상 PR 리뷰 및 병합
```

---

## 8. [Infra] 공통 데이터 스케줄러 및 S3·실행 로그 관리 구축

라벨: `area: backend`, `enhancement`, `phase: p0`
담당: 나지인

```markdown
## 작업
- [ ] 기존 EC2에서 쓰는 경량 스케줄러 구성 (Airflow·Kafka는 도입하지 않음)
- [ ] S3 저장 경로와 데이터 버전 규칙
- [ ] 실행 로그, API 호출량 관리
- [ ] 실패 재시도와 알림, 중복 실행 방지

## 완료 조건
- 정해진 주기에 실행되고 실패가 알림으로 확인됨
- dev2 대상 PR 리뷰 및 병합
```

---

## 9. [Backend] 실제 DB 기반 서비스 API 및 Agent 연동

라벨: `area: backend`, `area: agent`, `enhancement`, `phase: p0`
담당: 공동

```markdown
## 작업
- [ ] 시장·제조사 API 연동 (나지인)
- [ ] 성분·규제 API와 Agent 연동 (박소희)
- [ ] GraphVersion 이 updating 이면 논문 검색만 "잠시 후 다시" 안내
- [ ] 이용 조건이 확인되지 않은 자료는 화면에 내지 않음

## 완료 조건
- 화면이 실제 DB 값을 보여 줌
- dev2 대상 PR 리뷰 및 병합
```

---

## 10. [Infra] dev2 기반 AWS 배포 환경 재구성 및 기존 인프라 연동

라벨: `area: backend`, `enhancement`, `phase: p0`
담당: 나지인 (박소희 지원)

```markdown
## 배경
기존 AWS 리소스는 재사용하고 배포 설정만 dev2에 맞춥니다. dev2의 infra/ 는 비어 있습니다.

## 작업
- [ ] 기존 AWS 리소스와 운영 상태 확인
- [ ] PostgreSQL·Neo4j·환경변수·배포 정보 백업
- [ ] dev의 인프라 코드 중 필요한 부분만 이관
- [ ] Dockerfile, Docker Compose, Nginx, 배포 스크립트 구성
- [ ] 분리된 시험 환경에서 마이그레이션·적재 검증
- [ ] Parameter Store, S3·DB 접근 권한 확인
- [ ] 배포, CloudFront 연결, 롤백 확인

## 주의
- 변경 시 EC2 교체 여부와 Neo4j 볼륨 보존 여부 확인
- 안정화 전까지 dev 브랜치를 삭제하지 않음

## 완료 조건
- 기존 접속 URL에서 dev2 서비스가 동작함
```

---

## 11. [QA] 데이터 자동화 및 AWS 배포 통합 검증

라벨: `area: qa`, `phase: p0`
담당: 공동

```markdown
## 작업
- [ ] 데이터 자동 갱신 확인
- [ ] PostgreSQL-Neo4j 정합성 확인
- [ ] 서비스 전체 테스트
- [ ] 배포와 롤백 확인

## 완료 조건
- 위 항목 결과를 기록하고 남은 문제는 별도 이슈로 분리
```
