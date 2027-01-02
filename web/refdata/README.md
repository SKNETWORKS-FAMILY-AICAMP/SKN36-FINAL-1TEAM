# 참조 데이터 스키마 (통합 ERD v4.1)

성분, 규제, 시장, 논문 등 참조 데이터 표를 Django 마이그레이션으로 만든다. 회원·프로젝트 등 서비스 표는
`accounts`, `workspace` 앱의 모델이며 같은 명령으로 함께 만들어진다.

| 마이그레이션 | 내용 |
| --- | --- |
| `0001_erd_v4` | 표 29개(`mock` 2개 포함), View 6개 |
| `0002_roles` | 권한 역할 3개 |
| `0003_paper_chunk` | pgvector 확장, 논문 조각 표 |
| `0004_service_links` | 서비스 표의 외래 키와 `fitch_service` 권한 |
| `0005_common_seed` | 국가 15개, 규제 관할 16개, 제품 유형 3개 |
| `0006_paper_doi_chunk_columns` | 논문 구분에 `DOI` 추가, 논문 조각에 번역 모델·초록만 여부·원문 문단 번호 추가 |
| `0007_market_indicators` | 수출 예측 표, 예측 실행 역할 `fitch_forecaster` |
| `0008_paper_card` | 논문 정리 카드 표 |

DB 구조의 기준은 이 마이그레이션이다. `docs/architecture/integrated-erd/19-postgresql-ddl.sql`은 적용 결과를 뽑은 참고 자료다. 적용한 SQL 파일은 고치지 말고 새 마이그레이션을 추가한다.

## 로컬에서 만들기

저장소 루트에서 실행한다. DB는 `refdb` 컨테이너(127.0.0.1:5433)다.

```powershell
docker compose --profile refdb up -d refdb
```

```powershell
docker compose run --rm --no-deps -e SCHEMA_DATABASE_URL=postgresql://fitch:dev-only-refdb@refdb:5432/fitch web python manage.py migrate --settings=config.settings_schema
```

## 테스트

```powershell
docker compose run --rm --no-deps -e SCHEMA_DATABASE_URL=postgresql://fitch:dev-only-refdb@refdb:5432/fitch web python manage.py test refdata --settings=config.settings_schema
```

## 권한

| 역할 | 할 수 있는 것 | 쓰는 곳 |
| --- | --- | --- |
| 표를 만든 계정 | 스키마 변경 | 마이그레이션 |
| `fitch_loader` | 참조·목업 표 읽기와 쓰기 | 적재 배치 |
| `fitch_reader` | 참조 표와 View 읽기 | 서비스 |
| `fitch_mock_reader` | 목업 표 읽기 | 시연 화면 |
| `fitch_forecaster` | 관세청 실적 읽기, 예측과 실행 이력 더하기(수정·삭제 불가) | ML 수출 예측 |
| `fitch_service` | 서비스 표 읽기·쓰기, 참조 표 읽기 | Django |

접속 계정은 환경마다 따로 만든다. 예: `CREATE ROLE loader_app LOGIN PASSWORD '...' IN ROLE fitch_loader;`

## 데이터를 넣을 때

- 부모 표부터 넣는다: `data_source` → `source_file`·`pipeline_run` → 참조 표 → 자식 표.
- 적재할 때마다 `pipeline_run` 행을 남긴다.
- `market_indicators`는 ML만 넣는다. 규칙은 [수출 예측 계약](../../docs/architecture/integrated-erd/23-export-forecast-contract.md)에 있고, 조회 SQL은 `sql/queries/latest_export_forecast.sql`이다.
- `paper_chunk`는 원본(XML, 없으면 PDF·초록)의 해시(`source_sha256`)가 바뀌면 다시 만든다. 철회된 논문의 조각은 지운다.
- `paper_card`는 원문과 맞춰 본 카드만 넣는다. `reviewed_by`는 `사람`이나 `AI`(AI만 맞춰 봄)이고, `reviewed_on`은 맞춰 본 날이다. 조각을 지우면 그 조각의 카드도 함께 지워진다. 조각을 다시 나눴으면 카드의 조각 번호를 고쳐 다시 넣는다. 조각 번호는 그대로인데 내용만 바뀐 경우는 DB가 알 수 없으니 카드를 다시 확인한다.

## 서버에 적용하기 전에

- **기존 `dev`가 쓰던 Supabase DB에 바로 적용하지 않는다.** 표 이름이 겹칠 수 있다. 새 DB나 백업한 빈 스키마에서 확인한다.
- 표를 만드는 계정에 `CREATE ROLE` 권한이 있어야 한다.
- 공용 DB는 EC2의 PostgreSQL이다. 직접 migrate하지 않고 [`db.sh migrate`](../../docs/architecture/ec2-postgresql.md)로 적용한다.
