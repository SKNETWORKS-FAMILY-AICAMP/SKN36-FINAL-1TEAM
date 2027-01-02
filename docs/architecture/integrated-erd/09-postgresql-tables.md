# PostgreSQL 테이블과 컬럼 정의서

> **통합 ERD v5, 2026-12-30.** PostgreSQL + pgvector 기준이다. 표 45개(참조 32 + 서비스 13)와 View 6개. 2026-12-31 공용 DB(기존 EC2)에 표를 만들고 성분·규제와 시장 데이터를 적재했다. 수출 예측 표(#219)는 아직 공용 DB에 없다. 논문은 적재 전이다. Neo4j는 고도화로 미뤘다.

참조 표 32개, 컬럼 375개, 관계 83개. 서비스 표 13개는 22번 문서. PostgreSQL 15 이상을 기준으로 한다.

모든 FK는 부모 행을 지우지 못하게 막는다. `mock.radar_week`와 `reference_product_ingredient`만 부모와 함께 지운다.

# 공통 관리

## country (국가)

| 항목 | 내용 |
|---|---|
| 담당 | 공통 |
| 한 행의 뜻 | 국가 1개 |
| 필요한 이유 | 여러 표와 소희 담당 데이터가 같은 국가 코드를 쓴다. 한국은 표에 있지만 판매 대상은 아니라는 사실을 한 곳에서 관리한다. |
| 원본 | 전처리 설정 14개국 + 한국 |
| 초기 행 수 | 15. 판매 대상 14 + 한국 1 |
| PK | country_code |
| UNIQUE | iso3 |
| 여러 컬럼 규칙 | 없음 |
| 인덱스 | 추가 없음 |
| 갱신 | 거의 바뀌지 않음 |
| 주요 조회 | 코드로 JOIN, 판매 대상만 거르기 |
| 쓰는 곳 | 모든 화면의 국가 선택과 이름 표시 |
| 부모 | jurisdiction(0..1:N) |
| 자식 | manufacturer, market_indicators, market_size_yearly, marketing_event, mock.radar_scenario, product, search_interest, trade_monthly |

| 컬럼 | 설명 | 타입 | 키 | NULL | 기본값 | CHECK | 단위 | 원본 대응 | 확보 상태 |
|---|---|---|---|---|---|---|---|---|---|
| `country_code` | ISO 3166-1 두 자리 코드 | char(2) | PK | 불가 |  | 대문자 2자리 |  | 전처리 설정 countries.json iso2 | 실제 원본 데이터 확보 |
| `iso3` | 세 자리 코드. 원본 파일 이름, 행사 CSV, 목업이 이 코드를 쓴다 | char(3) | UNIQUE | 불가 |  | 대문자 3자리 |  | countries.json iso3 | 실제 원본 데이터 확보 |
| `name_ko` | 한국어 이름 | varchar(40) |  | 불가 |  |  |  | countries.json ko | 실제 원본 데이터 확보 |
| `name_en` | 영어 이름 | varchar(60) |  | 불가 |  |  |  | countries.json en | 실제 원본 데이터 확보 |
| `is_sales_market` | 판매 대상 여부. 14개국 true, 한국 false | boolean |  | 불가 | false |  |  | 서비스 확정 범위 | 검증된 파생 데이터 |
| `bloc_code` | 함께 적용되는 지역 규제. FR DE IT ES는 EU, 동남아 6개국은 ASEAN, 나머지는 NULL | varchar(5) | FK → jurisdiction.jurisdiction_code | 허용 |  |  |  | 소희 regulations.py의 EU·ASEAN 국가 목록 | 검증된 파생 데이터 |

## jurisdiction (규제 관할)

| 항목 | 내용 |
|---|---|
| 담당 | 공통 |
| 한 행의 뜻 | 규제를 정하는 나라나 지역 1곳 |
| 필요한 이유 | EU와 ASEAN은 국가가 아니라서 국가 표에 넣으면 안 된다. 규제와 광고 규칙 두 표가 함께 참조하고, 국가 표가 소속 지역을 가리킨다. |
| 원본 | 소희 전처리의 지역 구분 |
| 초기 행 수 | 16. 판매국 14 + EU, ASEAN |
| PK | jurisdiction_code |
| UNIQUE | name_ko |
| 여러 컬럼 규칙 | 없음 |
| 인덱스 | 추가 없음 |
| 갱신 | 거의 바뀌지 않음 |
| 주요 조회 | 국가의 규제를 찾을 때 국가 코드와 소속 지역으로 거르기 |
| 쓰는 곳 | S07·S08 규제, S12 광고 표현 |
| 부모 | 없음 |
| 자식 | ad_expression_rule, country, ingredient_regulation |

| 컬럼 | 설명 | 타입 | 키 | NULL | 기본값 | CHECK | 단위 | 원본 대응 | 확보 상태 |
|---|---|---|---|---|---|---|---|---|---|
| `jurisdiction_code` | EU, ASEAN 또는 국가 코드와 같은 두 글자 | varchar(5) | PK | 불가 |  |  |  | regulation.original_region, ad_rule.country_codes | 검증된 파생 데이터 |
| `name_ko` | 유럽연합, 아세안, 미국 등 | varchar(40) | UNIQUE | 불가 |  |  |  | 국가 이름, 지역 이름 | 검증된 파생 데이터 |
| `kind` | 나라인지 여러 나라의 묶음인지 | varchar(8) |  | 불가 |  | country, bloc |  | 원본 지역 구분 | 검증된 파생 데이터 |

## product_type (제품 유형)

| 항목 | 내용 |
|---|---|
| 담당 | 공통 |
| 한 행의 뜻 | 제품 유형 1개 |
| 필요한 이유 | 상품과 목업이 참조하고 소희 담당 데이터도 같은 코드를 쓸 예정이다. CHECK로 표마다 적으면 유형을 바꿀 때 양쪽 담당자의 표를 모두 고쳐야 한다. |
| 원본 | 전처리 설정 |
| 초기 행 수 | 3. 세럼·토너·크림 |
| PK | product_type_code |
| UNIQUE | name_ko |
| 여러 컬럼 규칙 | 없음 |
| 인덱스 | 추가 없음 |
| 갱신 | 거의 바뀌지 않음 |
| 주요 조회 | 코드로 JOIN |
| 쓰는 곳 | 모든 화면의 제품 유형 선택 |
| 부모 | 없음 |
| 자식 | mock.radar_scenario, product, search_interest |

| 컬럼 | 설명 | 타입 | 키 | NULL | 기본값 | CHECK | 단위 | 원본 대응 | 확보 상태 |
|---|---|---|---|---|---|---|---|---|---|
| `product_type_code` | serum, toner, cream | varchar(20) | PK | 불가 |  | 소문자 영문 |  | product_types.json 키 | 실제 원본 데이터 확보 |
| `name_ko` | 세럼, 토너, 크림 | varchar(20) | UNIQUE | 불가 |  |  |  | product_types.json 값 | 실제 원본 데이터 확보 |

## data_source (데이터 출처)

| 항목 | 내용 |
|---|---|
| 담당 | 공통 |
| 한 행의 뜻 | 제공 기관의 자료 1종(통계표, API, 조사 목록) |
| 필요한 이유 | 이용 조건과 기관 정보는 파일마다가 아니라 자료 종류마다 정해진다. 파일에 적으면 같은 내용이 원본 파일마다 반복된다. |
| 원본 | 01_원본데이터_출처및수집현황.md |
| 초기 행 수 | 34. 나지인 13 + 소희 21(광고 지침 9종 포함 |
| PK | data_source_id |
| UNIQUE | source_code |
| 여러 컬럼 규칙 | 없음 |
| 인덱스 | 추가 없음 |
| 갱신 | 새 출처가 생기거나 조건을 확인했을 때 |
| 주요 조회 | 출처 문구 표시, 허용 여부 확인 |
| 쓰는 곳 | 모든 화면의 출처 표시, 학습·RAG 입력 거르기 |
| 부모 | 없음 |
| 자식 | market_size_yearly, source_file |

| 컬럼 | 설명 | 타입 | 키 | NULL | 기본값 | CHECK | 단위 | 원본 대응 | 확보 상태 |
|---|---|---|---|---|---|---|---|---|---|
| `data_source_id` | 출처 번호 | bigint | PK | 불가 | 자동 증가 |  |  | 적재할 때 생성 | 수집·관리용 시스템 메타데이터 |
| `source_code` | 사람이 읽는 코드. 예: customs_trade, khiss_country_total | varchar(50) | UNIQUE | 불가 |  |  |  | 합의해서 정함 | 수집·관리용 시스템 메타데이터 |
| `name` | 자료 이름 | varchar(200) |  | 불가 |  |  |  | 출처 보고서 | 실제 원본 데이터 확보 |
| `provider` | 제공 기관이나 업체 | varchar(100) |  | 불가 |  |  |  | 출처 보고서 | 실제 원본 데이터 확보 |
| `source_kind` | 자료를 받은 방식 | varchar(20) |  | 불가 |  | api, file, web, manual, mock |  | 출처 보고서 | 수집·관리용 시스템 메타데이터 |
| `reference_url` | 공식 안내 주소 | text |  | 허용 |  |  |  | source_url | 실제 원본 데이터 확보 |
| `document_ref` | 예: DT_358N_DF050, 15100475 | varchar(100) |  | 허용 |  |  |  | 통계표 ID, 공공데이터 번호 | 실제 원본 데이터 확보 |
| `update_cycle` | 갱신 주기 | varchar(20) |  | 허용 |  | monthly, yearly, irregular, none |  | 출처 보고서 | 수집·관리용 시스템 메타데이터 |
| `allow_display` | 화면 표시 허용. NULL은 아직 모름 | boolean |  | 허용 |  |  |  | 이용 조건 원문 | 확인 대기 |
| `allow_training` | 모델 학습 허용. NULL은 아직 모름 | boolean |  | 허용 |  |  |  | 이용 조건 원문 | 확인 대기 |
| `allow_rag` | RAG 사용 허용. NULL은 아직 모름 | boolean |  | 허용 |  |  |  | 이용 조건 원문 | 확인 대기 |
| `terms_note` | 조건 요약과 주의점 | text |  | 허용 |  |  |  | 이용 조건 원문 | 확인 대기 |
| `terms_checked_on` | 조건을 확인한 날 | date |  | 허용 |  |  |  | 이용 조건 원문 | 확인 대기 |

## source_file (원본 파일)

| 항목 | 내용 |
|---|---|
| 담당 | 공통 |
| 한 행의 뜻 | 받은 파일, API 응답, 원본 폴더 1개 |
| 필요한 이유 | 수치 하나가 어느 원본에서 왔는지 되짚고, 같은 파일을 두 번 적재하지 않게 막는다. |
| 원본 | inventory.json |
| 초기 행 수 | 619. 나지인 516 + 소희 68. 승인 전 자료의 원본도 포함 |
| PK | source_file_id |
| UNIQUE | source_key; data_source_id + sha256 |
| 여러 컬럼 규칙 | 없음 |
| 인덱스 | data_source_id, collected_at |
| 갱신 | 파일을 받을 때마다 |
| 주요 조회 | 행에서 원본 찾기, 이미 받은 파일인지 확인 |
| 쓰는 곳 | 출처 추적, 재적재 방지 |
| 부모 | data_source(1:N), pipeline_run(0..1:N) |
| 자식 | 원본과 적재 이력을 남기는 모든 표 |

| 컬럼 | 설명 | 타입 | 키 | NULL | 기본값 | CHECK | 단위 | 원본 대응 | 확보 상태 |
|---|---|---|---|---|---|---|---|---|---|
| `source_file_id` | 원본 파일 번호 | bigint | PK | 불가 | 자동 증가 |  |  | 적재할 때 생성 | 수집·관리용 시스템 메타데이터 |
| `data_source_id` | 어느 출처의 파일인지 | bigint | FK → data_source.data_source_id | 불가 |  |  |  | 출처 보고서 | 수집·관리용 시스템 메타데이터 |
| `collect_run_id` | 받아 온 수집 실행. 사람이 받은 기존 파일은 NULL | bigint | FK → pipeline_run.pipeline_run_id | 허용 |  |  |  | 수집기가 기록 | 수집·관리용 시스템 메타데이터 |
| `source_key` | 전처리 결과가 원본을 가리키는 값. 전처리 행과 잇는 열쇠 | varchar(120) | UNIQUE | 불가 |  |  |  | 나지인 source_id, 소희 source_file 경로 | 전처리 결과 확보 |
| `sha256` | 파일 내용의 해시. 식약처 API처럼 여러 쪽을 폴더로 받은 원본은 값이 없어 NULL | char(64) |  | 허용 |  |  |  | inventory.json, 수집기록.csv 비고 | 전처리 결과 확보 |
| `storage_uri` | 보관 위치(S3 주소나 상대 경로) | text |  | 불가 |  |  |  | relative_path | 수집·관리용 시스템 메타데이터 |
| `request_params` | API 요청 조건(국가, 월, 카테고리). 인증키는 넣지 않는다 | jsonb |  | 허용 |  |  |  | 수집기가 기록 | 추가 수집 필요 |
| `collected_at` | 받은 시각. 모르면 NULL | timestamptz |  | 허용 |  |  |  | 원본에 대부분 없음 | 추가 수집 필요 |

## pipeline_run (파이프라인 실행)

| 항목 | 내용 |
|---|---|
| 담당 | 공통 |
| 한 행의 뜻 | 데이터 1종의 한 단계(수집·전처리·적재·그래프 반영)를 1번 실행 |
| 필요한 이유 | 네 단계의 기록 항목이 거의 같아 한 표로 관리한다. 단계는 stage로, 앞뒤 관계는 parent_run_id로 구분한다. |
| 원본 | manifest.json, execution_log.json |
| 초기 행 수 | 49. 데이터 16종 × 3단계와 그래프 반영을 1번 돌렸을 때의 예상 |
| PK | pipeline_run_id |
| UNIQUE | batch_id + dataset_code + stage + attempt |
| 여러 컬럼 규칙 | success와 failed면 finished_at이 있어야 함 |
| 인덱스 | dataset_code, stage, started_at DESC |
| 갱신 | 실행할 때마다 |
| 주요 조회 | 데이터별 마지막 성공 실행, 실패 목록 |
| 쓰는 곳 | 운영 점검, 모든 행의 적재 버전 추적 |
| 부모 | pipeline_run(0..1:N) |
| 자식 | 원본과 적재 이력을 남기는 모든 표 |

| 컬럼 | 설명 | 타입 | 키 | NULL | 기본값 | CHECK | 단위 | 원본 대응 | 확보 상태 |
|---|---|---|---|---|---|---|---|---|---|
| `pipeline_run_id` | 실행 번호 | bigint | PK | 불가 | 자동 증가 |  |  | 실행기가 생성 | 수집·관리용 시스템 메타데이터 |
| `batch_id` | 한 번에 같이 돌린 실행 묶음 | uuid |  | 불가 |  |  |  | 실행기가 생성 | 수집·관리용 시스템 메타데이터 |
| `dataset_code` | customs, fastmoss_products 등 | varchar(50) |  | 불가 |  |  |  | row_accounting의 키 | 수집·관리용 시스템 메타데이터 |
| `stage` | 작업 단계 | varchar(12) |  | 불가 |  | collect, preprocess, load, graph_sync |  | 실행기가 기록 | 수집·관리용 시스템 메타데이터 |
| `attempt` | 몇 번째 시도인지 | smallint |  | 불가 | 1 | 1 이상 |  | 실행기가 기록 | 수집·관리용 시스템 메타데이터 |
| `run_reason` | 정기, 수동, 재시도, 정정 | varchar(12) |  | 불가 | scheduled | scheduled, manual, retry, correction |  | 실행기가 기록 | 수집·관리용 시스템 메타데이터 |
| `parent_run_id` | 앞 단계나 다시 시도한 원래 실행 | bigint | FK → pipeline_run.pipeline_run_id | 허용 |  |  |  | 실행기가 기록 | 수집·관리용 시스템 메타데이터 |
| `status` | 실행 상태 | varchar(10) |  | 불가 | running | running, success, failed, skipped |  | execution_log.json | 수집·관리용 시스템 메타데이터 |
| `started_at` | 시작 시각(UTC) | timestamptz |  | 불가 | now() |  |  | execution_log.json started_at | 수집·관리용 시스템 메타데이터 |
| `finished_at` | 종료 시각. 실행 중이면 NULL | timestamptz |  | 허용 |  |  |  | execution_log.json finished_at | 수집·관리용 시스템 메타데이터 |
| `input_count` | 읽은 건수 | integer |  | 허용 |  | 0 이상 | 건 | row_accounting.input | 수집·관리용 시스템 메타데이터 |
| `duplicate_count` | 중복으로 뺀 건수 | integer |  | 허용 |  | 0 이상 | 건 | row_accounting.duplicates | 수집·관리용 시스템 메타데이터 |
| `excluded_count` | 서비스 범위 밖이라 뺀 건수 | integer |  | 허용 |  | 0 이상 | 건 | row_accounting.excluded | 수집·관리용 시스템 메타데이터 |
| `held_count` | 사람 검토를 기다리는 건수 | integer |  | 허용 |  | 0 이상 | 건 | row_accounting.review | 수집·관리용 시스템 메타데이터 |
| `clean_count` | 정제를 통과한 건수 | integer |  | 허용 |  | 0 이상 | 건 | row_accounting.clean | 수집·관리용 시스템 메타데이터 |
| `loaded_count` | 새로 넣거나 고친 행 수 | integer |  | 허용 |  | 0 이상 | 건 | 적재기가 기록 | 수집·관리용 시스템 메타데이터 |
| `input_version` | 입력 데이터 버전 | varchar(64) |  | 허용 |  |  |  | 앞 단계의 output_version | 수집·관리용 시스템 메타데이터 |
| `output_version` | 결과 데이터 버전 | varchar(64) |  | 허용 |  |  |  | manifest.json data_version | 수집·관리용 시스템 메타데이터 |
| `code_version` | 실행한 코드 버전 | varchar(40) |  | 허용 |  |  |  | Git 커밋 | 수집·관리용 시스템 메타데이터 |
| `log_uri` | 자세한 로그의 위치(CloudWatch나 S3) | text |  | 허용 |  |  |  | 외부 로그 주소 | 수집·관리용 시스템 메타데이터 |
| `error_summary` | 실패 이유 요약 | text |  | 허용 |  |  |  | 실행기가 기록 | 수집·관리용 시스템 메타데이터 |

# 시장 인텔리전스

## trade_monthly (월별 수출입)

| 항목 | 내용 |
|---|---|
| 담당 | 나지인 |
| 한 행의 뜻 | 작성국 × 상대국 × 품목번호 × 월 |
| 필요한 이유 | 국가와 월마다 관측되는 통계다. 금액과 중량, 수출과 수입은 같은 원본 행의 값이라 한 표에 둔다. |
| 원본 | 관세청 품목별 국가별 수출입실적 |
| 초기 행 수 | 658. 14개국 × 47개월 |
| PK | trade_monthly_id |
| UNIQUE | reporter_country_code + partner_country_code + hs_code + trade_month |
| 여러 컬럼 규칙 | reporter_country_code와 partner_country_code는 달라야 함 |
| 인덱스 | trade_month, partner_country_code |
| 갱신 | 매월. 최근 몇 달은 정정될 수 있어 다시 받는다 |
| 주요 조회 | 국가 하나의 6~47개월 추이, 14개국의 최근 6개월 합계 |
| 쓰는 곳 | S02 국가 비교, S03 수출 추이, S04, S12, 수출 예측 모델 입력 |
| 부모 | country(1:N), country(1:N) |
| 자식 |  |

| 컬럼 | 설명 | 타입 | 키 | NULL | 기본값 | CHECK | 단위 | 원본 대응 | 확보 상태 |
|---|---|---|---|---|---|---|---|---|---|
| `trade_monthly_id` | 행 번호. 에이전트가 근거로 인용 | bigint | PK | 불가 | 자동 증가 |  |  | 적재할 때 생성 | 수집·관리용 시스템 메타데이터 |
| `reporter_country_code` | 통계를 낸 나라. 지금은 모두 KR | char(2) | FK → country.country_code | 불가 |  |  |  | reporter_country | 전처리 결과 확보 |
| `partner_country_code` | 상대국. 판매 대상 14개국 | char(2) | FK → country.country_code | 불가 |  |  |  | country(원본: 국가) | 전처리 결과 확보 |
| `hs_code` | 품목번호. 지금은 3304991000(기초화장품)만 | char(10) |  | 불가 |  | 숫자 10자리 |  | hs_code | 전처리 결과 확보 |
| `trade_month` | 관측 월 | date |  | 불가 |  | 매월 1일 |  | month(원본: 기간) | 전처리 결과 확보 |
| `export_usd` | 한국에서 상대국으로 수출한 금액 | numeric(18,0) |  | 불가 |  | 0 이상 | 달러 | export_amount_usd | 전처리 결과 확보 |
| `export_kg` | 수출 중량 | numeric(18,3) |  | 불가 |  | 0 이상 | kg | export_weight_kg | 전처리 결과 확보 |
| `import_usd` | 상대국에서 수입한 금액 | numeric(18,0) |  | 불가 |  | 0 이상 | 달러 | import_amount_usd | 전처리 결과 확보 |
| `import_kg` | 수입 중량 | numeric(18,3) |  | 불가 |  | 0 이상 | kg | import_weight_kg | 전처리 결과 확보 |
| `source_unit` | 원본 단위. CSV는 천 달러·톤이라 금액이 ±500달러까지 다를 수 있다 | varchar(20) |  | 불가 |  | thousand_usd_tonne, usd_kg |  | source_amount_unit, source_weight_unit | 전처리 결과 확보 |
| `is_provisional` | 잠정치 여부. 원본에 표시가 없어 지금은 NULL | boolean |  | 허용 |  |  |  | provisional(658행 모두 NULL) | 추가 수집 필요 |
| `source_file_id` | 이 행이 나온 원본 파일 | bigint | FK → source_file.source_file_id | 불가 |  |  |  | source_id | 수집·관리용 시스템 메타데이터 |
| `source_locator` | 원본 파일 안의 위치(행 번호나 JSON 경로) | varchar(120) |  | 불가 |  |  |  | source_row | 수집·관리용 시스템 메타데이터 |
| `load_run_id` | 마지막으로 이 행을 쓴 적재 실행 | bigint | FK → pipeline_run.pipeline_run_id | 불가 |  |  |  | 적재할 때 생성 | 수집·관리용 시스템 메타데이터 |
| `updated_at` | 마지막으로 바뀐 시각(UTC) | timestamptz |  | 불가 | now() |  |  | 적재할 때 생성 | 수집·관리용 시스템 메타데이터 |

## market_indicators (수출 예측, #219)

| 항목 | 내용 |
|---|---|
| 담당 | 표는 나지인, 저장은 임성경(ML) |
| 한 행의 뜻 | 예측 실행 × 국가 × 1~3개월 뒤 |
| 필요한 이유 | 실적은 정정되면 바뀌고 예측은 실행마다 새로 쌓인다. 실적과 섞이지 않게 나눈다. 고치거나 지우지 않는다. |
| 원본 | ML 예측 결과(T-07). 입력은 `trade_monthly` |
| 초기 행 수 | 0. 예측 한 번에 42행(14개국 × 3개월) |
| PK | indicator_id |
| UNIQUE | forecast_run_id + country_code + horizon |
| 여러 컬럼 규칙 | period는 base_period + horizon개월. lower_value와 upper_value는 함께 있거나 함께 비고, 있으면 하한 ≤ 예측 ≤ 상한. 예측 실행과 입력 실행은 다른 번호 |
| 인덱스 | 추가 없음. UNIQUE의 인덱스를 쓴다 |
| 갱신 | 매월, 또는 실적이 정정됐을 때 새 묶음을 더한다. 고치거나 지우지 않는다 |
| 주요 조회 | 가장 최근에 완성된 묶음 하나 |
| 쓰는 곳 | S03 수출 추이의 3개월 예측 |
| 부모 | country(1:N), pipeline_run(1:N, 예측 실행), pipeline_run(1:N, 입력 적재) |
| 자식 |  |

저장·재시도·해시·조회 규칙은 [23번 문서](23-export-forecast-contract.md)에 있다.

| 컬럼 | 설명 | 타입 | 키 | NULL | 기본값 | CHECK | 단위 | 원본 대응 | 확보 상태 |
|---|---|---|---|---|---|---|---|---|---|
| `indicator_id` | 행 번호. 에이전트가 근거로 인용 | bigint | PK | 불가 | 자동 증가 |  |  | 저장할 때 생성 | 수집·관리용 시스템 메타데이터 |
| `forecast_run_id` | 예측 실행 번호. 한 번에 계산한 42행이 같은 값을 가진다 | bigint | FK → pipeline_run.pipeline_run_id | 불가 |  | input_load_run_id와 다름 |  | 저장할 때 생성 | 수집·관리용 시스템 메타데이터 |
| `country_code` | 수출 상대국. 판매 대상 14개국 | char(2) | FK → country.country_code | 불가 |  |  |  | ML 출력 country_code(세 글자에서 변환) | ML 결과 |
| `hs_code` | 품목번호. 지금은 3304991000(기초화장품)만 | char(10) |  | 불가 |  | 숫자 10자리 |  | ML 입력의 HS 코드 | ML 결과 |
| `base_period` | 예측 기준월. 입력의 마지막 달 | date |  | 불가 |  | 매월 1일 |  | ML 출력 base_period | ML 결과 |
| `horizon` | 기준월에서 몇 개월 뒤인지 | smallint |  | 불가 |  | 1~3 | 개월 | ML 출력 horizon | ML 결과 |
| `period` | 예측 대상월 | date |  | 불가 |  | 기준월 + horizon개월 |  | ML 출력 period | ML 결과 |
| `value` | 예측 수출금액 | numeric(18,0) |  | 불가 |  | 0 이상, NaN·무한대 불가 | 달러 | ML 출력 value(천 달러) × 1,000 | ML 결과 |
| `lower_value` | 예측 하한. 검증한 범위가 없어 지금은 NULL | numeric(18,0) |  | 허용 |  | 0 이상, value 이하. 상한과 함께만 | 달러 | 없음 | 추가 검증 필요 |
| `upper_value` | 예측 상한. 검증한 범위가 없어 지금은 NULL | numeric(18,0) |  | 허용 |  | value 이상. 하한과 함께만 | 달러 | 없음 | 추가 검증 필요 |
| `unit` | 금액 단위 | varchar(10) |  | 불가 |  | USD |  | 저장할 때 고정 | ML 결과 |
| `model_version` | 모델 이름과 설정. 기준월과 개월은 넣지 않는다 | varchar(50) |  | 불가 |  | 빈 글자 불가 |  | ML 출력 model_version(moving_average_3) | ML 결과 |
| `input_load_run_id` | 입력을 읽을 때 가장 최근에 성공한 관세청 적재 실행 | bigint | FK → pipeline_run.pipeline_run_id | 불가 |  |  |  | pipeline_run | 수집·관리용 시스템 메타데이터 |
| `input_sha256` | 모델이 읽은 입력 표의 SHA-256. 원본 파일의 해시가 아니다 | char(64) |  | 불가 |  | 소문자 16진수 64자리 |  | 23번 문서의 규칙 | 수집·관리용 시스템 메타데이터 |
| `created_at` | 예측을 계산한 시각(UTC). 묶음 안에서 같다 | timestamptz |  | 불가 |  |  |  | ML 출력 created_at | 수집·관리용 시스템 메타데이터 |

## market_size_yearly (연도별 시장 규모)

| 항목 | 내용 |
|---|---|
| 담당 | 나지인 |
| 한 행의 뜻 | 출처 × 국가 × 연도 × 화장품 분류 |
| 필요한 이유 | 월별 수출과 관측 단위가 다르고(연 단위, 화장품 분류) 단위 확정 상태도 따로 관리해야 한다. |
| 원본 | KHISS 주요국 표, 미국·일본·프랑스 유형별 표 |
| 초기 행 수 | 126. 전체 27 + 유형별 99 |
| PK | market_size_id |
| UNIQUE | data_source_id + country_code + stat_year + category_label |
| 여러 컬럼 규칙 | value_musd가 있으면 unit_status는 confirmed |
| 인덱스 | 추가 없음 |
| 갱신 | 매년 |
| 주요 조회 | 국가 하나의 연도별 값, 같은 연도의 국가 비교 |
| 쓰는 곳 | S03 시장 규모(승인 전이라 아직 표시하지 않음) |
| 부모 | data_source(1:N), country(1:N) |
| 자식 |  |

| 컬럼 | 설명 | 타입 | 키 | NULL | 기본값 | CHECK | 단위 | 원본 대응 | 확보 상태 |
|---|---|---|---|---|---|---|---|---|---|
| `market_size_id` | 행 번호 | bigint | PK | 불가 | 자동 증가 |  |  | 적재할 때 생성 | 수집·관리용 시스템 메타데이터 |
| `data_source_id` | 어느 통계표인지. 같은 국가·연도를 다른 기관 자료가 제공할 수 있다 | bigint | FK → data_source.data_source_id | 불가 |  |  |  | source_id로 찾음 | 수집·관리용 시스템 메타데이터 |
| `country_code` | 국가. 지금은 9개국 | char(2) | FK → country.country_code | 불가 |  |  |  | country | 전처리 결과 확보 |
| `stat_year` | 통계 연도 | smallint |  | 불가 |  | 2000~2100 | 년 | year | 전처리 결과 확보 |
| `category_label` | all_cosmetics 또는 원본 분류명(스킨케어제품류 등). 세럼·토너·크림이 아니다 | varchar(40) |  | 불가 |  |  |  | market_scope | 전처리 결과 확보 |
| `value_native` | 원본에 적힌 숫자 그대로 | numeric(18,3) |  | 불가 |  | 0 이상 | published_unit 참고 | value_native | 전처리 결과 확보 |
| `published_unit` | 기관 화면에 적힌 단위. 모두 백만달러 | varchar(20) |  | 허용 |  |  |  | market_size_unit_candidates.source_label | 전처리 결과 확보 |
| `unit_status` | 단위 확인 상태 | varchar(12) |  | 불가 | unknown | confirmed, screen_match, conflict, unknown |  | verification_status | 전처리 결과 확보 |
| `value_musd` | 화면에 쓸 값. 단위가 confirmed일 때만 채운다 | numeric(18,3) |  | 허용 |  | 0 이상 | 백만 달러 | 단위 확정 후 계산 | 확인 대기 |
| `value_basis` | 실적·추정·전망 구분. 원본에 표시가 없다 | varchar(10) |  | 허용 |  | actual, estimate, forecast |  | actual_or_estimate(모두 NULL) | 확인 대기 |
| `source_file_id` | 이 행이 나온 원본 파일 | bigint | FK → source_file.source_file_id | 불가 |  |  |  | source_id | 수집·관리용 시스템 메타데이터 |
| `source_locator` | 원본 파일 안의 위치(행 번호나 JSON 경로) | varchar(120) |  | 불가 |  |  |  | source_row와 source_column | 수집·관리용 시스템 메타데이터 |
| `load_run_id` | 마지막으로 이 행을 쓴 적재 실행 | bigint | FK → pipeline_run.pipeline_run_id | 불가 |  |  |  | 적재할 때 생성 | 수집·관리용 시스템 메타데이터 |
| `updated_at` | 마지막으로 바뀐 시각(UTC) | timestamptz |  | 불가 | now() |  |  | 적재할 때 생성 | 수집·관리용 시스템 메타데이터 |

## search_interest (검색 관심도)

| 항목 | 내용 |
|---|---|
| 담당 | 박소희 |
| 한 행의 뜻 | 요청 묶음 × 국가 × 검색어 × 기간 |
| 필요한 이유 | 주별 추이와 국가별 비교는 컬럼이 같고, 둘 다 같은 요청 안에서만 비교할 수 있다. 수집기와 갱신 책임도 같아 한 표에 둔다. |
| 원본 | Google Trends(SerpApi) |
| 초기 행 수 | 14,464. 주별 14,352 + 국가별 112 |
| PK | search_interest_id |
| UNIQUE | request_key + country_code + keyword + period_start |
| 여러 컬럼 규칙 | period_end는 period_start보다 빠를 수 없음; 고민 검색어면 product_type_code는 NULL |
| 인덱스 | country_code, keyword_kind, period_start |
| 갱신 | 매월. 다시 받으면 과거 값도 바뀌므로 묶음 전체를 교체 |
| 주요 조회 | 국가 하나의 주별 추이, 고민 하나의 국가별 비교 |
| 쓰는 곳 | S02 고민별 관심도, S03 검색 관심도, 시장 에이전트 |
| 부모 | country(1:N), product_type(0..1:N) |
| 자식 |  |

| 컬럼 | 설명 | 타입 | 키 | NULL | 기본값 | CHECK | 단위 | 원본 대응 | 확보 상태 |
|---|---|---|---|---|---|---|---|---|---|
| `search_interest_id` | 행 번호 | bigint | PK | 불가 | 자동 증가 |  |  | 적재할 때 생성 | 수집·관리용 시스템 메타데이터 |
| `request_key` | 요청 묶음. 값은 같은 묶음 안에서만 비교한다 | varchar(30) |  | 불가 |  |  |  | trend.request_id, trend_region.request_id | 전처리 결과 확보 |
| `country_code` | 국가 | char(2) | FK → country.country_code | 불가 |  |  |  | country_code | 전처리 결과 확보 |
| `keyword` | 실제로 조회한 검색어 | varchar(40) |  | 불가 |  |  |  | keyword | 전처리 결과 확보 |
| `keyword_lang` | 영어 검색어인지 현지어 검색어인지 | varchar(5) |  | 불가 |  | en, local |  | language(trend_region은 en) | 전처리 결과 확보 |
| `keyword_kind` | product는 주별 제품 검색어, concern은 국가별 고민 검색어 | varchar(8) |  | 불가 |  | product, concern |  | 어느 파일에서 왔는지 | 검증된 파생 데이터 |
| `product_type_code` | 제품 유형. moisturizer를 크림으로 볼지 합의 전. 고민 검색어는 NULL | varchar(20) | FK → product_type.product_type_code | 허용 |  |  |  | collection_targets.json의 검색어 순서 | 확인 대기 |
| `period_start` | 주별 값은 그 주 일요일, 국가별 값은 조회 시작일 | date |  | 불가 |  |  |  | week_start, 수집 조건의 시작일 | 전처리 결과 확보 |
| `period_end` | 기간의 마지막 날 | date |  | 불가 |  |  |  | week_start + 6일, 수집 조건의 종료일 | 검증된 파생 데이터 |
| `value` | 같은 묶음의 최댓값을 100으로 둔 상대 관심도. 검색 횟수가 아니다 | smallint |  | 불가 |  | 0~100 | 상대값 | value | 전처리 결과 확보 |
| `source_file_id` | 이 행이 나온 원본이나 전달 파일 | bigint | FK → source_file.source_file_id | 불가 |  |  |  | request_id와 같은 이름의 JSON | 수집·관리용 시스템 메타데이터 |
| `load_run_id` | 마지막으로 이 행을 쓴 적재 실행 | bigint | FK → pipeline_run.pipeline_run_id | 불가 |  |  |  | 적재할 때 생성 | 수집·관리용 시스템 메타데이터 |

# 상품·리뷰

## product (상품)

| 항목 | 내용 |
|---|---|
| 담당 | 나지인 |
| 한 행의 뜻 | 플랫폼의 상품 1개 |
| 필요한 이유 | 상품명과 유형은 거의 그대로지만 판매량은 달마다 바뀐다. 리뷰는 있는데 월별 지표가 없는 상품도 11개라 지표 표 하나로는 리뷰를 연결할 수 없다. |
| 원본 | FastMoss 상품 JSON, 리뷰용 상품 찾기 JSON |
| 초기 행 수 | 736. 월별 지표가 있는 상품 725 + 리뷰에만 있는 상품 11 |
| PK | product_id |
| UNIQUE | platform + external_product_id |
| 여러 컬럼 규칙 | volume_value와 volume_unit은 둘 다 있거나 둘 다 없음 |
| 인덱스 | country_code, product_type_code |
| 갱신 | 매월 |
| 주요 조회 | 국가와 유형으로 상품 목록, 외부 ID로 찾기 |
| 쓰는 곳 | S03 인기 상품, 가격대, 리뷰 분석 |
| 부모 | country(1:N), product_type(1:N) |
| 자식 | product_monthly, product_review |

| 컬럼 | 설명 | 타입 | 키 | NULL | 기본값 | CHECK | 단위 | 원본 대응 | 확보 상태 |
|---|---|---|---|---|---|---|---|---|---|
| `product_id` | 우리 DB의 상품 번호 | bigint | PK | 불가 | 자동 증가 |  |  | 적재할 때 생성 | 수집·관리용 시스템 메타데이터 |
| `platform` | 판매 플랫폼. 지금은 TikTok Shop만 | varchar(30) |  | 불가 |  |  |  | price_observations.platform | 전처리 결과 확보 |
| `external_product_id` | FastMoss 상품 ID 19자리. 숫자로 읽으면 값이 바뀌므로 문자로 저장 | varchar(32) |  | 불가 |  |  |  | product_id, official_product_id | 전처리 결과 확보 |
| `country_code` | 판매국 | char(2) | FK → country.country_code | 불가 |  |  |  | country(원본: region) | 전처리 결과 확보 |
| `product_type_code` | 제품 유형. 판정이 보류된 상품은 적재하지 않는다 | varchar(20) | FK → product_type.product_type_code | 불가 |  |  |  | product_type, product_type_candidate | 전처리 결과 확보 |
| `type_status` | 유형을 자동으로 정했는지 사람이 확인했는지 | varchar(15) |  | 불가 | auto | auto, human_verified |  | 검수결과_유형언어.csv | 전처리 결과 확보 |
| `title` | 상품명. 원본 표기 그대로 | text |  | 불가 |  |  |  | product_master_staging.title | 전처리 결과 확보 |
| `shop_external_id` | 판매점 ID | varchar(32) |  | 허용 |  |  |  | shop_id | 전처리 결과 확보 |
| `shop_name` | 판매점 이름 | varchar(200) |  | 허용 |  |  |  | product_master_staging.shop_name | 전처리 결과 확보 |
| `platform_category` | 플랫폼 카테고리 | varchar(100) |  | 허용 |  |  |  | product_master_staging.platform_category | 전처리 결과 확보 |
| `launch_date` | 플랫폼 등록일 | date |  | 허용 |  |  |  | product_master_staging.launch_date | 전처리 결과 확보 |
| `volume_value` | 상품명에서 읽은 용량. 없으면 NULL | numeric(8,2) |  | 허용 |  | 0 초과 | volume_unit 참고 | volume_value | 전처리 결과 확보 |
| `volume_unit` | 용량 단위 | varchar(2) |  | 허용 |  | ml, g |  | volume_unit | 전처리 결과 확보 |
| `source_file_id` | 이 행이 나온 원본 파일 | bigint | FK → source_file.source_file_id | 불가 |  |  |  | source_id | 수집·관리용 시스템 메타데이터 |
| `source_locator` | 원본 파일 안의 위치(행 번호나 JSON 경로) | varchar(120) |  | 불가 |  |  |  | source_row | 수집·관리용 시스템 메타데이터 |
| `load_run_id` | 마지막으로 이 행을 쓴 적재 실행 | bigint | FK → pipeline_run.pipeline_run_id | 불가 |  |  |  | 적재할 때 생성 | 수집·관리용 시스템 메타데이터 |
| `updated_at` | 마지막으로 바뀐 시각(UTC) | timestamptz |  | 불가 | now() |  |  | 적재할 때 생성 | 수집·관리용 시스템 메타데이터 |

## product_monthly (상품 월별 지표)

| 항목 | 내용 |
|---|---|
| 담당 | 나지인 |
| 한 행의 뜻 | 상품 × 관측 월 |
| 필요한 이유 | 판매량은 달마다 새 값이 생긴다. 상품 표에 두면 지난달 값이 사라진다. 가격은 가장 최근 달만 넣는다. 지난달을 조회해도 가격은 조회한 날 값이 오기 때문이다. |
| 원본 | FastMoss 상품 JSON, 리뷰 폴더의 월별 상품 목록 |
| 초기 행 수 | 979. 2025-09~2026-11 중 9개 월. 가격이 있는 행은 2026-11의 589행뿐이다 |
| PK | product_monthly_id |
| UNIQUE | product_id + observed_month |
| 여러 컬럼 규칙 | price_low는 price_high보다 클 수 없음; 가격 컬럼 3개는 모두 있거나 모두 없음 |
| 인덱스 | observed_month, units_sold DESC |
| 갱신 | 매월 |
| 주요 조회 | 한 달의 판매량 순위, 상품 하나의 월별 변화, 가격 분위수 |
| 쓰는 곳 | S03 인기 상품, 가격대, 제품군 비중 |
| 부모 | product(1:N) |
| 자식 |  |

| 컬럼 | 설명 | 타입 | 키 | NULL | 기본값 | CHECK | 단위 | 원본 대응 | 확보 상태 |
|---|---|---|---|---|---|---|---|---|---|
| `product_monthly_id` | 행 번호 | bigint | PK | 불가 | 자동 증가 |  |  | 적재할 때 생성 | 수집·관리용 시스템 메타데이터 |
| `product_id` | 어느 상품인지 | bigint | FK → product.product_id | 불가 |  |  |  | product_id | 전처리 결과 확보 |
| `observed_month` | 판매량이 집계된 달 | date |  | 불가 |  | 매월 1일 |  | snapshot_key | 전처리 결과 확보 |
| `month_basis` | 월이 적힌 자료인지, 같은 판매량으로 확인한 달인지 | varchar(20) |  | 불가 |  | labelled, same_sales |  | period_basis | 전처리 결과 확보 |
| `currency` | 표시가격의 현지 통화 | char(3) |  | 불가 |  | 대문자 3자리 |  | currency | 전처리 결과 확보 |
| `price_low` | 표시가격의 가장 낮은 값. 받을 때 이미 지난 달이면 NULL | numeric(14,2) |  | 허용 |  | 0 이상 | currency 참고 | displayed_price_low | 전처리 결과 확보 |
| `price_high` | 표시가격의 가장 높은 값. price_low와 같으면 단일 가격 | numeric(14,2) |  | 허용 |  | 0 이상 | currency 참고 | displayed_price_high | 전처리 결과 확보 |
| `price_variant_count` | 같은 달 응답에서 나온 서로 다른 가격 수. 가격이 NULL이면 NULL | smallint |  | 허용 |  | 1 이상 | 개 | price_variant_count | 전처리 결과 확보 |
| `units_sold` | 그달 판매량. 0은 실제 0이다 | integer |  | 불가 |  | 0 이상 | 개 | period_units_sold | 전처리 결과 확보 |
| `gmv_native` | 그달 판매금액. 세금·환불·할인 기준은 모른다 | numeric(18,2) |  | 허용 |  | 0 이상 | 현지 통화로 추정 | period_gmv_raw | 전처리 결과 확보 |
| `gmv_status` | 판매금액 통화의 확인 상태 | varchar(10) |  | 불가 | estimated | estimated, confirmed |  | gmv_currency_estimate | 전처리 결과 확보 |
| `collected_at` | 가격을 본 시각. 수집기가 기록해야 한다 | timestamptz |  | 허용 |  |  |  | 원본에 없음 | 추가 수집 필요 |
| `source_file_id` | 이 행이 나온 원본 파일 | bigint | FK → source_file.source_file_id | 불가 |  |  |  | source_id | 수집·관리용 시스템 메타데이터 |
| `source_locator` | 원본 파일 안의 위치(행 번호나 JSON 경로) | varchar(120) |  | 불가 |  |  |  | source_row | 수집·관리용 시스템 메타데이터 |
| `load_run_id` | 마지막으로 이 행을 쓴 적재 실행 | bigint | FK → pipeline_run.pipeline_run_id | 불가 |  |  |  | 적재할 때 생성 | 수집·관리용 시스템 메타데이터 |
| `updated_at` | 마지막으로 바뀐 시각(UTC) | timestamptz |  | 불가 | now() |  |  | 적재할 때 생성 | 수집·관리용 시스템 메타데이터 |

## product_review (상품 리뷰)

| 항목 | 내용 |
|---|---|
| 담당 | 나지인 |
| 한 행의 뜻 | 리뷰 1개 |
| 필요한 이유 | 상품 하나에 리뷰가 여러 개다. 국가와 제품 유형은 상품에서 알 수 있어 반복하지 않는다. |
| 원본 | FastMoss 리뷰 JSON |
| 초기 행 수 | 7,117. 조건부 사용 판정을 받은 리뷰만 |
| PK | product_review_id |
| UNIQUE | review_key |
| 여러 컬럼 규칙 | 없음 |
| 인덱스 | product_id, review_date |
| 갱신 | 매월 |
| 주요 조회 | 국가·유형별 별점 분포, 상품별 리뷰 수 |
| 쓰는 곳 | S02·S03 소비자 반응, 리뷰 주제 분류의 대상 목록 |
| 부모 | product(1:N) |
| 자식 |  |

| 컬럼 | 설명 | 타입 | 키 | NULL | 기본값 | CHECK | 단위 | 원본 대응 | 확보 상태 |
|---|---|---|---|---|---|---|---|---|---|
| `product_review_id` | 행 번호 | bigint | PK | 불가 | 자동 증가 |  |  | 적재할 때 생성 | 수집·관리용 시스템 메타데이터 |
| `review_key` | 원본 리뷰 ID로 만든 해시. 같은 리뷰의 중복 적재를 막는다 | char(24) | UNIQUE | 불가 |  |  |  | review_key | 전처리 결과 확보 |
| `product_id` | 어느 상품의 리뷰인지. 7,117건 모두 연결됨 | bigint | FK → product.product_id | 불가 |  |  |  | product_ref를 거쳐 연결 | 전처리 결과 확보 |
| `rating` | 별점 | smallint |  | 불가 |  | 1~5 | 점 | rating | 전처리 결과 확보 |
| `review_date` | 작성일 | date |  | 불가 |  |  |  | review_date | 전처리 결과 확보 |
| `collected_at` | 받은 시각. 작성일과 다르다 | timestamptz |  | 허용 |  |  |  | collected_at | 전처리 결과 확보 |
| `language_candidate` | 자동으로 추정한 언어. 1,424건은 NULL | varchar(10) |  | 허용 |  |  |  | language_candidate | 전처리 결과 확보 |
| `text_length` | 본문 글자 수. 본문은 저장하지 않는다 | integer |  | 불가 |  | 0 이상 | 자 | text_length | 전처리 결과 확보 |
| `is_low_rating_sample` | 낮은 별점만 골라 받은 리뷰. 별점 분포에서 뺀다 | boolean |  | 불가 | false |  |  | low_rating_sample_only | 전처리 결과 확보 |
| `source_file_id` | 이 행이 나온 원본 파일 | bigint | FK → source_file.source_file_id | 불가 |  |  |  | source_id | 수집·관리용 시스템 메타데이터 |
| `source_locator` | 원본 파일 안의 위치(행 번호나 JSON 경로) | varchar(120) |  | 불가 |  |  |  | json_path와 source_row | 수집·관리용 시스템 메타데이터 |
| `load_run_id` | 마지막으로 이 행을 쓴 적재 실행 | bigint | FK → pipeline_run.pipeline_run_id | 불가 |  |  |  | 적재할 때 생성 | 수집·관리용 시스템 메타데이터 |
| `updated_at` | 마지막으로 바뀐 시각(UTC) | timestamptz |  | 불가 | now() |  |  | 적재할 때 생성 | 수집·관리용 시스템 메타데이터 |

# 성분·규제

## ingredient (성분)

| 항목 | 내용 |
|---|---|
| 담당 | 박소희 |
| 한 행의 뜻 | 성분 1개 |
| 필요한 이유 | 모든 성분 자료가 이 번호로 만난다. |
| 원본 | 식약처 원료성분, 사용제한 원료 |
| 초기 행 수 | 26,616. 원료 21,998 + 사용제한에만 4,618 |
| PK | ingredient_id |
| UNIQUE | PK로 충분 |
| 여러 컬럼 규칙 | cas_nos가 있으면 cas_source도 있어야 함 |
| 인덱스 | name_ko, name_en 부분 검색(pg_trgm GIN) |
| 갱신 | 매월 또는 식약처 갱신 때 |
| 주요 조회 | 이름 검색, 번호로 찾기 |
| 쓰는 곳 | S07 성분 선반과 정보, 모든 성분 기능 |
| 부모 | 없음 |
| 자식 | ingredient_alias, ingredient_merge, ingredient_pair_evidence, ingredient_regulation, paper_ingredient, reference_product_ingredient |

| 컬럼 | 설명 | 타입 | 키 | NULL | 기본값 | CHECK | 단위 | 원본 대응 | 확보 상태 |
|---|---|---|---|---|---|---|---|---|---|
| `ingredient_id` | 성분 번호. 등록부(ingredient_id_registry)가 한 번 준 번호를 계속 쓴다 | varchar(13) | PK | 불가 |  | FC-ING-숫자 6자리 |  | ingredient_id | 전처리 결과 확보 |
| `name_ko` | 국문명. 최대 797자 | text |  | 불가 |  |  |  | name_ko | 전처리 결과 확보 |
| `name_en` | 영문명(INCI). 1,300개는 없다. 물질마다 하나라는 보장이 없어 UNIQUE가 아니다 | text |  | 허용 |  |  |  | name_en | 전처리 결과 확보 |
| `cas_nos` | CAS 번호 목록. 여러 성분이 같은 번호를 가질 수 있어 연결 열쇠로 쓰지 않는다 | text[] |  | 허용 |  |  |  | cas_no를 나눔 | 전처리 결과 확보 |
| `cas_source` | CAS를 어디서 가져왔는지 | varchar(6) |  | 허용 |  | MFDS, CosIng |  | cas_source | 전처리 결과 확보 |
| `kcia_codes` | 대한화장품협회 성분코드 | text[] |  | 허용 |  |  |  | kcia_code를 나눔 | 전처리 결과 확보 |
| `mfds_regl_codes` | 식약처 규제 성분코드 | text[] |  | 허용 |  |  |  | mfds_regl_code를 나눔 | 전처리 결과 확보 |
| `description_ko` | 식약처의 기원과 정의 | text |  | 허용 |  |  |  | origin_note | 전처리 결과 확보 |
| `synonym_text` | 식약처 이명 원문. 화학명에 쉼표가 있어 나누지 않았다 | text |  | 허용 |  |  |  | ingredient_alias 중 lang=mixed | 전처리 결과 확보 |
| `is_restricted_only` | 사용제한 목록에만 있고 원료 목록과 이름이 맞지 않은 물질 | boolean |  | 불가 | false |  |  | match_status=unmatched | 전처리 결과 확보 |
| `source_file_id` | 이 행이 나온 원본이나 전달 파일 | bigint | FK → source_file.source_file_id | 불가 |  |  |  | ingredient.csv | 수집·관리용 시스템 메타데이터 |
| `load_run_id` | 마지막으로 이 행을 쓴 적재 실행 | bigint | FK → pipeline_run.pipeline_run_id | 불가 |  |  |  | 적재할 때 생성 | 수집·관리용 시스템 메타데이터 |

## ingredient_merge (합쳐진 성분 번호)

| 항목 | 내용 |
|---|---|
| 담당 | 박소희 |
| 한 행의 뜻 | 사라진 옛 성분 번호 1개 |
| 필요한 이유 | 같은 성분으로 확인돼 합치면 옛 번호가 성분 표에서 없어진다. 저장해 둔 실험이나 노트가 옛 번호로도 성분을 찾게 한다. 성분 표에 빈 행을 남기면 검색과 집계마다 빼야 해서 따로 둔다. |
| 원본 | 성분 번호 등록부, 승인한 연결 후보 |
| 초기 행 수 | 17. 2026-12-30에 승인한 17건 |
| PK | old_ingredient_id |
| UNIQUE | PK로 충분 |
| 여러 컬럼 규칙 | old_ingredient_id와 ingredient_id는 달라야 함 |
| 인덱스 | ingredient_id |
| 갱신 | 성분을 합칠 때 |
| 주요 조회 | 옛 번호로 지금 번호 찾기 |
| 쓰는 곳 | S07·S08에서 저장한 실험대와 노트를 다시 열 때 |
| 부모 | ingredient(1:N) |
| 자식 |  |

두 성분을 합치는 순서다. 모두 한 트랜잭션으로 처리한다.

1. 옛 번호를 쓰는 다른 이름, 규제, 전성분, 논문 연결, 조합 근거를 새 번호로 고친다. 같은 행이 이미 있으면 옛 행을 지운다.
2. 새 번호를 가리키던 `ingredient_merge` 행이 옛 번호를 가리키고 있으면 마지막 번호로 고친다. 그래서 한 번만 찾으면 된다.
3. `ingredient`에서 옛 번호를 지우고 `ingredient_merge`에 넣는다. 빠뜨린 참조가 있으면 FK가 삭제를 막는다.

옛 번호로 찾을 때는 먼저 이 표를 본다.

```sql
SELECT i.*
FROM ingredient i
WHERE i.ingredient_id = coalesce(
  (SELECT m.ingredient_id FROM ingredient_merge m WHERE m.old_ingredient_id = $1), $1);
```

| 컬럼 | 설명 | 타입 | 키 | NULL | 기본값 | CHECK | 단위 | 원본 대응 | 확보 상태 |
|---|---|---|---|---|---|---|---|---|---|
| `old_ingredient_id` | 없어진 옛 번호. 성분 표에 없는 값이라 FK가 아니다 | varchar(13) | PK | 불가 |  | FC-ING-숫자 6자리 |  | 등록부에는 있고 ingredient에는 없는 번호 | 검증된 파생 데이터 |
| `ingredient_id` | 지금 쓰는 번호. 또 합쳐지면 이 값을 마지막 번호로 고친다 | varchar(13) | FK → ingredient.ingredient_id | 불가 |  |  |  | ingredient_match_candidates의 candidate_id | 전처리 결과 확보 |
| `merge_basis` | 합친 근거. 모두 사람이 승인한 것만 넣는다 | varchar(15) |  | 불가 |  | cas_approved, cosing_approved, manual |  | ingredient_matches의 match_method | 전처리 결과 확보 |
| `load_run_id` | 마지막으로 이 행을 쓴 적재 실행 | bigint | FK → pipeline_run.pipeline_run_id | 불가 |  |  |  | 적재할 때 생성 | 수집·관리용 시스템 메타데이터 |

## ingredient_alias (성분 다른 이름)

| 항목 | 내용 |
|---|---|
| 담당 | 박소희 |
| 한 행의 뜻 | 성분 × 다른 이름 |
| 필요한 이유 | 한 성분에 이름이 여러 개고, 같은 이름을 여러 성분이 갖기도 한다. 배열로 두면 겹치는 이름을 찾아 되묻기 어렵다. |
| 원본 | 대한화장품협회 성분사전, 식약처 고시명 |
| 초기 행 수 | 11,059. 대표 이름과 겹치는 행을 뺀 수 |
| PK | ingredient_alias_id |
| UNIQUE | ingredient_id + alias_key |
| 여러 컬럼 규칙 | 없음 |
| 인덱스 | alias_key |
| 갱신 | 성분과 함께 |
| 주요 조회 | 입력한 이름으로 성분 후보 찾기. 둘 이상이면 되묻기 |
| 쓰는 곳 | S07 검색, 질문 이해(TL-02) |
| 부모 | ingredient(1:N) |
| 자식 |  |

| 컬럼 | 설명 | 타입 | 키 | NULL | 기본값 | CHECK | 단위 | 원본 대응 | 확보 상태 |
|---|---|---|---|---|---|---|---|---|---|
| `ingredient_alias_id` | 행 번호 | bigint | PK | 불가 | 자동 증가 |  |  | 적재할 때 생성 | 수집·관리용 시스템 메타데이터 |
| `ingredient_id` | 어느 성분의 이름인지 | varchar(13) | FK → ingredient.ingredient_id | 불가 |  |  |  | ingredient_id | 전처리 결과 확보 |
| `alias` | 옛 이름, 다른 표기. 대표 이름과 같은 것은 넣지 않는다 | text |  | 불가 |  |  |  | alias | 전처리 결과 확보 |
| `alias_key` | 이름을 비교하는 값 | text |  | 불가 |  |  |  | alias에서 공백을 빼고 소문자로 | 검증된 파생 데이터 |
| `lang` | 언어 | varchar(2) |  | 불가 |  | ko, en |  | lang | 전처리 결과 확보 |
| `source_file_id` | 이 행이 나온 원본이나 전달 파일 | bigint | FK → source_file.source_file_id | 불가 |  |  |  | 성분사전, 사용제한 원료 | 수집·관리용 시스템 메타데이터 |
| `load_run_id` | 마지막으로 이 행을 쓴 적재 실행 | bigint | FK → pipeline_run.pipeline_run_id | 불가 |  |  |  | 적재할 때 생성 | 수집·관리용 시스템 메타데이터 |

## ingredient_regulation (성분 규제)

| 항목 | 내용 |
|---|---|
| 담당 | 박소희 |
| 한 행의 뜻 | 관할 × 원문 조항 × 성분 |
| 필요한 이유 | 성분 하나에 관할과 조항이 여러 개다. 국가마다 복사하지 않고 관할로 한 번만 저장한다. |
| 원본 | CosIng, 식약처, 영국·멕시코·아세안·미국 원문 |
| 초기 행 수 | 17,280. 국가 반복과 미연결을 뺀 수. 전처리 결과는 80,190행 |
| PK | ingredient_regulation_id |
| UNIQUE | content_key |
| 여러 컬럼 규칙 | 없음 |
| 인덱스 | ingredient_id, jurisdiction_code (is_current인 행만) |
| 갱신 | 원문이 개정될 때 |
| 주요 조회 | 성분 여러 개와 국가 하나의 조항 |
| 쓰는 곳 | S07·S08 규제 판정(TL-04), 연구 에이전트 |
| 부모 | ingredient(1:N), jurisdiction(1:N) |
| 자식 |  |

| 컬럼 | 설명 | 타입 | 키 | NULL | 기본값 | CHECK | 단위 | 원본 대응 | 확보 상태 |
|---|---|---|---|---|---|---|---|---|---|
| `ingredient_regulation_id` | 행 번호. FC-REG 번호는 실행할 때마다 다시 매겨져 쓰지 않는다 | bigint | PK | 불가 | 자동 증가 |  |  | 적재할 때 생성 | 수집·관리용 시스템 메타데이터 |
| `content_key` | 같은 조항의 중복 적재를 막는 값 | char(32) | UNIQUE | 불가 |  |  |  | 관할·성분·출처·조항·본문의 md5 | 검증된 파생 데이터 |
| `ingredient_id` | 성분. 연결되지 않은 조항은 적재하지 않고 파일에 남긴다 | varchar(13) | FK → ingredient.ingredient_id | 불가 |  |  |  | ingredient_id | 전처리 결과 확보 |
| `jurisdiction_code` | EU·유럽은 EU, 아세안은 ASEAN | varchar(5) | FK → jurisdiction.jurisdiction_code | 불가 |  |  |  | original_region을 통일 | 전처리 결과 확보 |
| `list_type` | 금지 목록, 제한 목록, 허용 목록 | varchar(12) |  | 불가 |  | banned, restricted, allowed_list |  | type | 전처리 결과 확보 |
| `needs_verification` | 예외나 용도 한정이 있어 금지·제한을 단정할 수 없는 조항 | boolean |  | 불가 | false |  |  | judgement=확인 필요 | 전처리 결과 확보 |
| `substance_name` | 원문의 물질 이름 | text |  | 불가 |  |  |  | substance_name | 전처리 결과 확보 |
| `cas_text` | 원문의 CAS 번호 | text |  | 허용 |  |  |  | cas_no | 전처리 결과 확보 |
| `max_concentration` | 한도 원문. 제품마다 다른 값이 섞여 숫자로 바꾸지 않았다 | text |  | 허용 |  |  |  | max_concentration | 전처리 결과 확보 |
| `product_scope` | 적용 제품 원문 | text |  | 허용 |  |  |  | product_scope | 전처리 결과 확보 |
| `conditions` | 조건 원문 | text |  | 허용 |  |  |  | conditions | 전처리 결과 확보 |
| `reference` | 조항 번호. 식약처 API 행에는 없다 | varchar(80) |  | 허용 |  |  |  | reference | 전처리 결과 확보 |
| `match_method` | 성분을 연결한 방법. unmatched는 사용제한에만 있는 성분에 그대로 붙인 것 | varchar(15) |  | 불가 |  | name, alias, kor, eng, kcia, unmatched, manual, cas_approved, cosing_approved |  | match_method | 전처리 결과 확보 |
| `source_as_of` | 원문 기준일. 연도만 아는 것이 있어 문자다. 시행일이 아니다 | varchar(10) |  | 허용 |  |  |  | as_of | 전처리 결과 확보 |
| `review_status` | 자동 연결인지 사람이 확인했는지. 지금은 모두 auto | varchar(8) |  | 불가 | auto | auto, approved |  | review_status | 전처리 결과 확보 |
| `is_current` | 최신 원문에 있는지. 사라진 조항은 지우지 않고 false | boolean |  | 불가 | true |  |  | 적재기가 기록 | 수집·관리용 시스템 메타데이터 |
| `source_file_id` | 이 행이 나온 원본이나 전달 파일 | bigint | FK → source_file.source_file_id | 불가 |  |  |  | source_file | 수집·관리용 시스템 메타데이터 |
| `load_run_id` | 마지막으로 이 행을 쓴 적재 실행 | bigint | FK → pipeline_run.pipeline_run_id | 불가 |  |  |  | 적재할 때 생성 | 수집·관리용 시스템 메타데이터 |

## ad_expression_rule (광고 표현 규칙)

| 항목 | 내용 |
|---|---|
| 담당 | 박소희 |
| 한 행의 뜻 | 관할 × 원문 문구 |
| 필요한 이유 | 성분이 아니라 문구에 대한 규칙이라 성분 규제와 열쇠가 다르다. |
| 원본 | 국가별 광고 지침 12개 문서 |
| 초기 행 수 | 89. 90건 중 승인 89건(금지 48, 주의 20, 예시 21). FC-AD-0015는 적용 제외(approve=N) |
| PK | ad_expression_rule_id |
| UNIQUE | jurisdiction_code + quote_original |
| 여러 컬럼 규칙 | 없음 |
| 인덱스 | 추가 없음 |
| 갱신 | 원문이 개정될 때 |
| 주요 조회 | 국가 하나의 규칙 목록 |
| 쓰는 곳 | S12 마케팅 문구 검사(TL-05) |
| 부모 | jurisdiction(1:N) |
| 자식 |  |

| 컬럼 | 설명 | 타입 | 키 | NULL | 기본값 | CHECK | 단위 | 원본 대응 | 확보 상태 |
|---|---|---|---|---|---|---|---|---|---|
| `ad_expression_rule_id` | 행 번호. FC-AD 번호는 순서라 바뀔 수 있다 | bigint | PK | 불가 | 자동 증가 |  |  | 적재할 때 생성 | 수집·관리용 시스템 메타데이터 |
| `jurisdiction_code` | 규칙이 적용되는 관할 | varchar(5) | FK → jurisdiction.jurisdiction_code | 불가 |  |  |  | country_codes를 관할로 | 전처리 결과 확보 |
| `category` | 질병 치료, 노화 등 | varchar(20) |  | 불가 |  |  |  | category | 전처리 결과 확보 |
| `judgement` | 사용 불가, 주의, 사용 가능 예시 | varchar(15) |  | 불가 |  | prohibited, caution, allowed_example |  | judgement | 전처리 결과 확보 |
| `summary_ko` | 규칙 요약 | varchar(100) |  | 불가 |  |  |  | summary_ko | 전처리 결과 확보 |
| `quote_original` | 원문 인용 | varchar(200) |  | 불가 |  |  |  | quote_original | 전처리 결과 확보 |
| `source_page` | 이미지 문서라 사람이 확인한 쪽 | smallint |  | 허용 |  | 1 이상 | 쪽 | quote_found | 전처리 결과 확보 |
| `note` | 다른 규칙과 충돌하는 점. 값이 있는 예시는 자동 허용에 쓰지 않는다 | text |  | 허용 |  |  |  | note | 전처리 결과 확보 |
| `source_file_id` | 이 행이 나온 원본이나 전달 파일 | bigint | FK → source_file.source_file_id | 불가 |  |  |  | source_file | 수집·관리용 시스템 메타데이터 |
| `load_run_id` | 마지막으로 이 행을 쓴 적재 실행 | bigint | FK → pipeline_run.pipeline_run_id | 불가 |  |  |  | 적재할 때 생성 | 수집·관리용 시스템 메타데이터 |

## reference_product (전성분 제품)

| 항목 | 내용 |
|---|---|
| 담당 | 박소희 |
| 한 행의 뜻 | 바코드 1개 |
| 필요한 이유 | FastMoss 상품과 공통 식별자가 없어 합칠 수 없다. 전성분 참고 자료로만 쓴다. |
| 원본 | Open Beauty Facts |
| 초기 행 수 | 337. 크림 247, 세럼 76, 토너 14(대표 유형 기준) |
| PK | barcode |
| UNIQUE | PK로 충분 |
| 여러 컬럼 규칙 | 없음 |
| 인덱스 | 추가 없음 |
| 갱신 | 덤프를 새로 받을 때 |
| 주요 조회 | 유형과 국가로 제품 찾기 |
| 쓰는 곳 | 성분 랩실의 제품 사례, 연구 에이전트 |
| 부모 | 없음 |
| 자식 | reference_product_ingredient |

| 컬럼 | 설명 | 타입 | 키 | NULL | 기본값 | CHECK | 단위 | 원본 대응 | 확보 상태 |
|---|---|---|---|---|---|---|---|---|---|
| `barcode` | 바코드. 앞자리 0이 있어 문자다 | varchar(14) | PK | 불가 |  |  |  | barcode | 전처리 결과 확보 |
| `name` | 제품 이름. 17개는 없다 | varchar(200) |  | 허용 |  |  |  | name | 전처리 결과 확보 |
| `brand` | 브랜드. 원본의 brands_en 열. 337개 중 325개가 있다 | varchar(200) |  | 허용 |  |  |  | brand(12개 빈칸) | 전처리 결과 확보 |
| `product_type_codes` | 제품 유형. 12개는 세럼과 크림 둘 다 | varchar(20)[] |  | 불가 |  | serum, toner, cream만 |  | all_types | 전처리 결과 확보 |
| `country_codes` | 등록된 판매국 목록 | char(2)[] |  | 불가 |  |  |  | countries | 전처리 결과 확보 |
| `source_modified_on` | 원본이 마지막으로 바뀐 날 | date |  | 허용 |  |  |  | last_modified | 전처리 결과 확보 |
| `source_file_id` | 이 행이 나온 원본이나 전달 파일 | bigint | FK → source_file.source_file_id | 불가 |  |  |  | Open Beauty Facts 덤프 | 수집·관리용 시스템 메타데이터 |
| `load_run_id` | 마지막으로 이 행을 쓴 적재 실행 | bigint | FK → pipeline_run.pipeline_run_id | 불가 |  |  |  | 적재할 때 생성 | 수집·관리용 시스템 메타데이터 |

## reference_product_ingredient (제품 전성분)

| 항목 | 내용 |
|---|---|
| 담당 | 박소희 |
| 한 행의 뜻 | 제품 × 표기 순서 |
| 필요한 이유 | 제품 하나에 성분이 여러 개고, 성분으로 제품을 거꾸로 찾아야 한다. 연결하지 못한 표기도 원문으로 남긴다. |
| 원본 | Open Beauty Facts |
| 초기 행 수 | 8,716. 연결률 88.0% |
| PK | barcode, position |
| UNIQUE | PK로 충분 |
| 여러 컬럼 규칙 | 없음 |
| 인덱스 | ingredient_id |
| 갱신 | 제품과 함께 교체 |
| 주요 조회 | 제품의 전성분, 성분이 든 제품 |
| 쓰는 곳 | 제품 사례, 함께 쓰인 성분 집계 |
| 부모 | reference_product(1:N), ingredient(0..1:N) |
| 자식 |  |

| 컬럼 | 설명 | 타입 | 키 | NULL | 기본값 | CHECK | 단위 | 원본 대응 | 확보 상태 |
|---|---|---|---|---|---|---|---|---|---|
| `barcode` | 제품 | varchar(14) | PK, FK → reference_product.barcode | 불가 |  |  |  | product_id | 전처리 결과 확보 |
| `position` | 전성분 표기 순서 | smallint | PK | 불가 |  | 1 이상 | 순서 | position | 전처리 결과 확보 |
| `raw_name` | 라벨 표기 원문 | text |  | 불가 |  |  |  | raw_name | 전처리 결과 확보 |
| `ingredient_id` | 연결된 성분. 1,045행은 NULL | varchar(13) | FK → ingredient.ingredient_id | 허용 |  |  |  | ingredient_id | 전처리 결과 확보 |
| `match_method` | 연결 방법 | varchar(15) |  | 불가 |  | exact_name, exact_alias, cleaned_name, cleaned_alias, part_name, part_alias, unmatched |  | match_method | 전처리 결과 확보 |

# 논문·근거

## paper (논문)

| 항목 | 내용 |
|---|---|
| 담당 | 박소희 |
| 한 행의 뜻 | 논문 1편 |
| 필요한 이유 | 논문 정보의 기준이다. 본문은 여기 두지 않고 paper_chunk 조각에 둔다. |
| 원본 | Europe PMC |
| 초기 행 수 | 2,442. 근거로 쓸 논문만 고른 것(#217, 적재 전) |
| PK | paper_id |
| UNIQUE | doi |
| 여러 컬럼 규칙 | 없음 |
| 인덱스 | 추가 없음 |
| 갱신 | 주 1회 새 논문만 |
| 주요 조회 | 번호로 제목·연도·링크 가져오기 |
| 쓰는 곳 | S07 논문 근거, RAG 근거 카드 |
| 부모 | 없음 |
| 자식 | ingredient_pair_evidence, paper_chunk, paper_ingredient |

| 컬럼 | 설명 | 타입 | 키 | NULL | 기본값 | CHECK | 단위 | 원본 대응 | 확보 상태 |
|---|---|---|---|---|---|---|---|---|---|
| `paper_id` | Europe PMC 번호. MED면 PMID와 같다 | varchar(15) | PK | 불가 |  |  |  | paper_id | 전처리 결과 확보 |
| `epmc_source` | 원문 링크를 만들 때 쓴다. DOI면 Europe PMC에 없는 논문이라 doi로 링크를 만든다 | char(3) |  | 불가 |  | MED, PPR, PMC, DOI |  | url의 자료 구분 | 전처리 결과 확보 |
| `pmcid` | PMC 번호 | varchar(11) |  | 허용 |  |  |  | pmcid | 전처리 결과 확보 |
| `doi` | DOI | varchar(60) | UNIQUE | 허용 |  |  |  | doi | 전처리 결과 확보 |
| `pub_year` | 발행 연도 | smallint |  | 불가 |  | 1900~2100 | 년 | year | 전처리 결과 확보 |
| `title` | 제목 | text |  | 불가 |  |  |  | title | 전처리 결과 확보 |
| `authors` | 저자. 화면에 필요하다 | text |  | 허용 |  |  |  | paper.csv의 authors | 전처리 결과 확보 |
| `license` | 논문별 이용 조건. 값이 있다고 화면·학습·RAG 사용이 허락된 것은 아니다 | varchar(20) |  | 허용 |  |  |  | paper.csv의 license | 전처리 결과 확보 |
| `is_review` | 종설인지 | boolean |  | 불가 | false |  |  | is_review | 전처리 결과 확보 |
| `has_human_terms` | 초록에 사람 시험 단어가 있는지. 사람 시험이라는 판정이 아니다 | boolean |  | 불가 | false |  |  | study_human | 전처리 결과 확보 |
| `has_animal_terms` | 초록에 동물 시험 단어가 있는지 | boolean |  | 불가 | false |  |  | study_animal | 전처리 결과 확보 |
| `has_cell_terms` | 초록에 세포 시험 단어가 있는지 | boolean |  | 불가 | false |  |  | study_cell | 전처리 결과 확보 |
| `abstract_sha256` | 초록이 바뀐 논문만 조각을 다시 만들기 위한 값 | char(64) |  | 불가 |  |  |  | abstract의 해시 | 검증된 파생 데이터 |
| `review_status` | 자동 선별, 사람 확인, 철회. 철회되면 논문 정보는 남기고 paper_chunk 조각만 지운다 | varchar(9) |  | 불가 | auto | auto, approved, retracted |  | review_status | 전처리 결과 확보 |
| `source_file_id` | 이 행이 나온 원본이나 전달 파일 | bigint | FK → source_file.source_file_id | 불가 |  |  |  | paper.csv | 수집·관리용 시스템 메타데이터 |
| `load_run_id` | 마지막으로 이 행을 쓴 적재 실행 | bigint | FK → pipeline_run.pipeline_run_id | 불가 |  |  |  | 적재할 때 생성 | 수집·관리용 시스템 메타데이터 |

## paper_chunk (논문 조각, v4.1)

| 항목 | 내용 |
|---|---|
| 담당 | 박소희 |
| 한 행의 뜻 | 논문 1편의 조각 1개 |
| 필요한 이유 | 질문과 의미가 가까운 근거를 찾는다(pgvector). |
| 원본 | 논문 원본(XML, 없으면 PDF·초록)의 초록·본문·표·참고문헌과 한국어 번역 |
| 초기 행 수 | 적재 전 |
| PK | paper_id, chunk_no |
| 인덱스 | embedding(HNSW, cosine), text_en(GIN) |
| 갱신 | 원본이 바뀌면 조각 교체, 철회·삭제하면 조각 삭제 |
| 부모 | paper(1:N) |

| 컬럼 | 설명 | 타입 | 키 | NULL |
|---|---|---|---|---|
| `paper_id` | 논문 | varchar(15) | PK, FK | 불가 |
| `chunk_no` | 논문 안의 조각 순서 | smallint | PK | 불가 |
| `label` | 이름표. 초록·서론·방법·결과·표·참고문헌 등 15종 | varchar(20) |  | 불가 |
| `section_title` | 소제목 | text |  | 허용 |
| `text_ko` | 한국어 번역 | text |  | 불가 |
| `text_en` | 영어 원문 | text |  | 불가 |
| `embedding` | 임베딩. 검색에 쓰지 않는 조각은 비움 | halfvec(512) |  | 허용 |
| `embed_model` | 임베딩 모델 | varchar(60) |  | 허용 |
| `source_sha256` | 조각을 만든 원본(XML·PDF·초록)의 해시 | char(64) |  | 불가 |
| `load_run_id` | 적재 실행 | bigint | FK | 불가 |
| `translation_model` | 한국어로 번역한 모델 | varchar(60) |  | 허용 |
| `is_abstract_only` | 본문 없이 초록만 있는 논문인지 | boolean |  | 허용 |
| `source_paragraphs` | 조각이 나온 원문 문단 번호 | smallint[] |  | 허용 |

## paper_card (논문 정리 카드)

| 항목 | 내용 |
|---|---|
| 담당 | 강민지 |
| 한 행의 뜻 | 논문 1편에서 원문과 맞춰 본 결과 1개 |
| 필요한 이유 | sLLM이 답할 때 읽는 짧은 근거다. 카드가 없는 논문은 sLLM에 넘기지 않는다. |
| 원본 | 논문 영어 원문을 읽고 정리한 카드 |
| 초기 행 수 | 적재 전 |
| PK | card_no |
| 인덱스 | paper_id, chunk_no |
| 갱신 | 쓸 카드 전체 파일로 맞춤. 파일에서 뺀 카드는 지움. 조각을 지우면 그 조각의 카드도 함께 지워짐(CASCADE) |
| 부모 | paper_chunk(1:N), ingredient(1:N) |

효능 9종: 항산화, 주름, 미백, 보습, 장벽, 진정, 피지, 각질, 자외선

| 컬럼 | 설명 | 타입 | 키 | NULL |
|---|---|---|---|---|
| `card_no` | 카드 번호. 논문 번호-순서(예: 40586182-6) | varchar(20) | PK | 불가 |
| `paper_id` | 논문 | varchar(15) | FK | 불가 |
| `chunk_no` | 결과가 나온 조각 | smallint | FK | 불가 |
| `ingredient_id` | 성분 | varchar(13) | FK | 불가 |
| `ingredient_name` | 카드에 쓰는 성분 이름 | text |  | 불가 |
| `subject` | 시험 대상(사람, 동물, 세포와 인원) | text |  | 불가 |
| `dose` | 농도·제형 | text |  | 불가 |
| `duration` | 기간 | text |  | 불가 |
| `result` | 결과 | text |  | 불가 |
| `direction` | 결과 방향: 좋아짐, 일부 좋아짐, 엇갈림, 차이 없음, 일부 나빠짐, 나빠짐 | varchar(6) |  | 불가 |
| `effects` | 효능 9종 중 1개 이상 | varchar(3)[] |  | 불가 |
| `reviewed_by` | 맞춰 본 쪽: 사람, AI(AI만 맞춰 봄) | varchar(50) |  | 불가 |
| `reviewed_on` | 맞춰 본 날 | date |  | 불가 |
| `load_run_id` | 적재 실행 | bigint | FK | 불가 |

## paper_ingredient (논문·성분 검색 연결)

| 항목 | 내용 |
|---|---|
| 담당 | 박소희 |
| 한 행의 뜻 | 논문 × 성분 |
| 필요한 이유 | 논문과 성분은 N:M이다. 그 이름으로 검색됐다는 뜻이며 효능 근거가 아니다. |
| 원본 | Europe PMC 성분별 검색 |
| 초기 행 수 | 5,883. 성분 206개, 논문 4,439편 |
| PK | paper_id, ingredient_id |
| UNIQUE | PK로 충분 |
| 여러 컬럼 규칙 | 없음 |
| 인덱스 | ingredient_id |
| 갱신 | 논문과 함께 |
| 주요 조회 | 성분 하나의 논문 목록 |
| 쓰는 곳 | S07 논문 근거 |
| 부모 | paper(1:N), ingredient(1:N) |
| 자식 |  |

| 컬럼 | 설명 | 타입 | 키 | NULL | 기본값 | CHECK | 단위 | 원본 대응 | 확보 상태 |
|---|---|---|---|---|---|---|---|---|---|
| `paper_id` | 논문 | varchar(15) | PK, FK → paper.paper_id | 불가 |  |  |  | paper_id | 전처리 결과 확보 |
| `ingredient_id` | 성분 | varchar(13) | PK, FK → ingredient.ingredient_id | 불가 |  |  |  | ingredient_id | 전처리 결과 확보 |
| `is_ambiguous_name` | 다른 뜻으로도 쓰이는 이름으로 찾았는지 | boolean |  | 불가 | false |  |  | ambiguous_name | 전처리 결과 확보 |
| `load_run_id` | 마지막으로 이 행을 쓴 적재 실행 | bigint | FK → pipeline_run.pipeline_run_id | 불가 |  |  |  | 적재할 때 생성 | 수집·관리용 시스템 메타데이터 |

## ingredient_pair_evidence (성분 조합 근거)

| 항목 | 내용 |
|---|---|
| 담당 | 박소희 |
| 한 행의 뜻 | 근거 문장 × 성분 두 개 |
| 필요한 이유 | 조합 관계는 문장마다 논문과 뜻이 다르다. 성분 쌍 하나에 논문이 여러 편일 수 있다. |
| 원본 | Europe PMC 초록 |
| 초기 행 수 | 0. 승인된 근거 0건. 직접 근거 후보 8건은 검토해 모두 제외했다. 나머지 91건은 승인 전이라 파일에 둔다 |
| PK | evidence_id |
| UNIQUE | PK로 충분 |
| 여러 컬럼 규칙 | ingredient_a_id < ingredient_b_id |
| 인덱스 | ingredient_a_id, ingredient_b_id; paper_id |
| 갱신 | 새 근거를 승인할 때 |
| 주요 조회 | 실험대 성분들 사이의 근거 |
| 쓰는 곳 | S08 조합 검토(TL-13) |
| 부모 | ingredient(1:N), ingredient(1:N), paper(1:N) |
| 자식 |  |

전처리의 한글 관계 이름은 아래처럼 바꿔 넣는다. 사람이 승인할 때 뜻이 맞는지 함께 본다.

| 전처리 relation | relation_type |
|---|---|
| 병용 효과 | combined_use |
| 자극·안전 | irritation |
| 안정성 | stability |
| 흡수 | absorption |
| 상승 후보 | synergy |
| 상충 후보 | conflict |

| 컬럼 | 설명 | 타입 | 키 | NULL | 기본값 | CHECK | 단위 | 원본 대응 | 확보 상태 |
|---|---|---|---|---|---|---|---|---|---|
| `evidence_id` | 논문·성분·문장으로 만든 값. 다시 실행해도 같다 | char(12) | PK | 불가 |  |  |  | evidence_id | 전처리 결과 확보 |
| `ingredient_a_id` | 성분 번호가 작은 쪽 | varchar(13) | FK → ingredient.ingredient_id | 불가 |  |  |  | ingredient_id_a, b 중 작은 값 | 전처리 결과 확보 |
| `ingredient_b_id` | 성분 번호가 큰 쪽 | varchar(13) | FK → ingredient.ingredient_id | 불가 |  |  |  | ingredient_id_a, b 중 큰 값 | 전처리 결과 확보 |
| `paper_id` | 근거 논문 | varchar(15) | FK → paper.paper_id | 불가 |  |  |  | paper_id | 전처리 결과 확보 |
| `relation_type` | 관계 종류. 사람이 승인한 값 | varchar(12) |  | 불가 |  | conflict, irritation, stability, absorption, synergy, combined_use |  | relation | 전처리 결과 확보 |
| `sentence_en` | 근거 문장 | text |  | 불가 |  |  |  | sentence_en | 전처리 결과 확보 |
| `reviewed_on` | 사람이 승인한 날 | date |  | 허용 |  |  |  | 기록 없음 | 추가 수집 필요 |
| `source_file_id` | 이 행이 나온 원본이나 전달 파일 | bigint | FK → source_file.source_file_id | 불가 |  |  |  | combo_evidence_candidates.csv | 수집·관리용 시스템 메타데이터 |
| `load_run_id` | 마지막으로 이 행을 쓴 적재 실행 | bigint | FK → pipeline_run.pipeline_run_id | 불가 |  |  |  | 적재할 때 생성 | 수집·관리용 시스템 메타데이터 |

# 제조사

## manufacturer (제조사)

| 항목 | 내용 |
|---|---|
| 담당 | 나지인 |
| 한 행의 뜻 | 사업자 1곳(사업자등록번호) |
| 필요한 이유 | 같은 이름의 다른 회사가 있어 사업자번호를 기준으로 삼아야 한다. 공장과 인증이 이 표를 참조한다. |
| 원본 | 식약처 화장품 업체 목록 |
| 초기 행 수 | 4,135.  |
| PK | manufacturer_id |
| UNIQUE | business_number |
| 여러 컬럼 규칙 | 없음 |
| 인덱스 | company_name |
| 갱신 | 매월 |
| 주요 조회 | 이름 검색, 사업자번호로 찾기 |
| 쓰는 곳 | S15 제조사 카드 |
| 부모 | country(1:N) |
| 자식 | manufacturer_certification, manufacturer_offer, manufacturer_site |

| 컬럼 | 설명 | 타입 | 키 | NULL | 기본값 | CHECK | 단위 | 원본 대응 | 확보 상태 |
|---|---|---|---|---|---|---|---|---|---|
| `manufacturer_id` | 제조사 번호 | bigint | PK | 불가 | 자동 증가 |  |  | 적재할 때 생성 | 수집·관리용 시스템 메타데이터 |
| `business_number` | 사업자등록번호 | char(10) | UNIQUE | 불가 |  | 숫자 10자리, 0000000000 제외 |  | business_number(원본: BIZRNO) | 전처리 결과 확보 |
| `company_name` | 회사 이름. 이름만으로 연결하지 않는다 | varchar(100) |  | 불가 |  |  |  | names(원본: ENTP_NAME) | 전처리 결과 확보 |
| `country_code` | 제조사가 있는 나라. 판매 대상 국가와 다른 뜻 | char(2) | FK → country.country_code | 불가 | KR |  |  | country | 전처리 결과 확보 |
| `source_file_id` | 이 행이 나온 원본 파일 | bigint | FK → source_file.source_file_id | 불가 |  |  |  | 등록 원본의 source_id | 수집·관리용 시스템 메타데이터 |
| `source_locator` | 원본 파일 안의 위치(행 번호나 JSON 경로) | varchar(120) |  | 불가 |  |  |  | 등록 원본의 source_row | 수집·관리용 시스템 메타데이터 |
| `load_run_id` | 마지막으로 이 행을 쓴 적재 실행 | bigint | FK → pipeline_run.pipeline_run_id | 불가 |  |  |  | 적재할 때 생성 | 수집·관리용 시스템 메타데이터 |
| `updated_at` | 마지막으로 바뀐 시각(UTC) | timestamptz |  | 불가 | now() |  |  | 적재할 때 생성 | 수집·관리용 시스템 메타데이터 |

## manufacturer_site (제조업 등록·공장)

| 항목 | 내용 |
|---|---|
| 담당 | 나지인 |
| 한 행의 뜻 | 제조업 등록번호 × 공장 주소 |
| 필요한 이유 | 등록 65건은 공장이 2~4곳이고, 인증은 공장마다 받는다. 등록 정보(번호, 허가일)는 열이 두 개뿐이라 이 표에 함께 둔다. |
| 원본 | 식약처 화장품 업체 목록 중 화장품제조 |
| 초기 행 수 | 4,212.  |
| PK | manufacturer_site_id |
| UNIQUE | registration_no + address_sigungu |
| 여러 컬럼 규칙 | UNIQUE는 NULL도 같은 값으로 비교(NULLS NOT DISTINCT) |
| 인덱스 | manufacturer_id |
| 갱신 | 매월 |
| 주요 조회 | 회사의 공장 목록, 지역 검색 |
| 쓰는 곳 | S15 제조업 등록 확인, 공장 위치 |
| 부모 | manufacturer(1:N) |
| 자식 | manufacturer_certification |

| 컬럼 | 설명 | 타입 | 키 | NULL | 기본값 | CHECK | 단위 | 원본 대응 | 확보 상태 |
|---|---|---|---|---|---|---|---|---|---|
| `manufacturer_site_id` | 공장 번호 | bigint | PK | 불가 | 자동 증가 |  |  | 적재할 때 생성 | 수집·관리용 시스템 메타데이터 |
| `manufacturer_id` | 어느 회사의 공장인지 | bigint | FK → manufacturer.manufacturer_id | 불가 |  |  |  | business_number로 연결 | 전처리 결과 확보 |
| `registration_no` | 제조업 등록번호 | varchar(10) |  | 불가 |  |  |  | registration_id(원본: ENTP_SEQ) | 전처리 결과 확보 |
| `permit_date` | 제조업 허가일 | date |  | 불가 |  |  |  | permit_date | 전처리 결과 확보 |
| `address_sigungu` | 시·군·구까지의 주소. 29곳은 원본이 비어 있다 | varchar(60) |  | 허용 |  |  |  | site_address(원본: FACTORY_ADDR) | 전처리 결과 확보 |
| `last_listed_on` | 이 공장을 목록에서 마지막으로 확인한 날 | date |  | 불가 |  |  |  | retrieved_at | 전처리 결과 확보 |
| `source_file_id` | 이 행이 나온 원본 파일 | bigint | FK → source_file.source_file_id | 불가 |  |  |  | source_id | 수집·관리용 시스템 메타데이터 |
| `source_locator` | 원본 파일 안의 위치(행 번호나 JSON 경로) | varchar(120) |  | 불가 |  |  |  | source_row | 수집·관리용 시스템 메타데이터 |
| `load_run_id` | 마지막으로 이 행을 쓴 적재 실행 | bigint | FK → pipeline_run.pipeline_run_id | 불가 |  |  |  | 적재할 때 생성 | 수집·관리용 시스템 메타데이터 |
| `updated_at` | 마지막으로 바뀐 시각(UTC) | timestamptz |  | 불가 | now() |  |  | 적재할 때 생성 | 수집·관리용 시스템 메타데이터 |

## manufacturer_certification (제조사 인증)

| 항목 | 내용 |
|---|---|
| 담당 | 나지인 |
| 한 행의 뜻 | 인증 종류 × 사업자 × 공장 주소 |
| 필요한 이유 | 등록과 다른 목록에서 따로 갱신된다. 공장을 못 찾은 5건과 회사를 못 찾은 1건도 버리지 않고 남겨야 한다. |
| 원본 | 식약처 GMP 적합업소 목록 |
| 초기 행 수 | 187.  |
| PK | certification_id |
| UNIQUE | cert_type + business_number + address_sigungu |
| 여러 컬럼 규칙 | manufacturer_site_id가 있으면 manufacturer_id도 있어야 함; UNIQUE는 NULL도 같은 값으로 비교(NULLS NOT DISTINCT) |
| 인덱스 | manufacturer_id; manufacturer_site_id |
| 갱신 | 매월 |
| 주요 조회 | 회사나 공장의 인증 여부 |
| 쓰는 곳 | S15 CGMP 표시 |
| 부모 | manufacturer(0..1:N), manufacturer_site(0..1:N) |
| 자식 |  |

| 컬럼 | 설명 | 타입 | 키 | NULL | 기본값 | CHECK | 단위 | 원본 대응 | 확보 상태 |
|---|---|---|---|---|---|---|---|---|---|
| `certification_id` | 인증 번호 | bigint | PK | 불가 | 자동 증가 |  |  | 적재할 때 생성 | 수집·관리용 시스템 메타데이터 |
| `manufacturer_id` | 인증받은 회사. 1건은 등록 목록에 없어 NULL | bigint | FK → manufacturer.manufacturer_id | 허용 |  |  |  | 사업자번호로 연결 | 전처리 결과 확보 |
| `manufacturer_site_id` | 인증받은 공장. 6건은 NULL | bigint | FK → manufacturer_site.manufacturer_site_id | 허용 |  |  |  | certification_links.site_id | 전처리 결과 확보 |
| `cert_type` | 인증 종류. 지금은 CGMP만 | varchar(20) |  | 불가 | CGMP |  |  | raw_material_flag | 전처리 결과 확보 |
| `business_number` | 인증 원본의 사업자번호. 연결 전에도 남아 있어야 한다 | char(10) |  | 불가 |  | 숫자 10자리 |  | business_number | 전처리 결과 확보 |
| `listed_company_name` | 인증 원본의 회사 이름 | varchar(100) |  | 불가 |  |  |  | company_name | 전처리 결과 확보 |
| `address_sigungu` | 인증 원본의 주소. 4건은 비어 있다 | varchar(60) |  | 허용 |  |  |  | site_address | 전처리 결과 확보 |
| `last_listed_on` | 인증 목록에서 마지막으로 확인한 날. 현재 유효하다는 뜻은 아니다 | date |  | 불가 |  |  |  | retrieved_at | 전처리 결과 확보 |
| `source_file_id` | 이 행이 나온 원본 파일 | bigint | FK → source_file.source_file_id | 불가 |  |  |  | source_id | 수집·관리용 시스템 메타데이터 |
| `source_locator` | 원본 파일 안의 위치(행 번호나 JSON 경로) | varchar(120) |  | 불가 |  |  |  | source_row | 수집·관리용 시스템 메타데이터 |
| `load_run_id` | 마지막으로 이 행을 쓴 적재 실행 | bigint | FK → pipeline_run.pipeline_run_id | 불가 |  |  |  | 적재할 때 생성 | 수집·관리용 시스템 메타데이터 |
| `updated_at` | 마지막으로 바뀐 시각(UTC) | timestamptz |  | 불가 | now() |  |  | 적재할 때 생성 | 수집·관리용 시스템 메타데이터 |

## manufacturer_offer (제조사 조사·확인)

| 항목 | 내용 |
|---|---|
| 담당 | 나지인 |
| 한 행의 뜻 | 업체 × 확인일(한 번의 조사) |
| 필요한 이유 | 공식 등록이 아니라 홈페이지 조사와 담당자 판단이다. 같은 업체를 날짜마다 다시 확인하고, 등록된 회사와 연결되지 않은 업체도 있어 제조사 표에 섞지 않는다. |
| 원본 | small_batch_candidates_new22.csv, 2026-12-23 담당자 확인 결과 |
| 초기 행 수 | 124. 12월 17일 조사 22 + 12월 23일 확인 102 |
| PK | manufacturer_offer_id |
| UNIQUE | listed_company_name + checked_on |
| 여러 컬럼 규칙 | 이름만 같은 번호면 manufacturer_id는 NULL; evidence_url이나 decision_reason 중 하나는 있어야 함 |
| 인덱스 | manufacturer_id |
| 갱신 | 매월 확인, 새 조사는 새 행 |
| 주요 조회 | v_manufacturer_candidate로 추천 후보, 희망 수량 이하인 업체 |
| 쓰는 곳 | S15 추천 후보, MOQ, 제품 유형, 문의 링크 |
| 부모 | manufacturer(0..1:N) |
| 자식 |  |

| 컬럼 | 설명 | 타입 | 키 | NULL | 기본값 | CHECK | 단위 | 원본 대응 | 확보 상태 |
|---|---|---|---|---|---|---|---|---|---|
| `manufacturer_offer_id` | 조사 번호 | bigint | PK | 불가 | 자동 증가 |  |  | 적재할 때 생성 | 수집·관리용 시스템 메타데이터 |
| `manufacturer_id` | 등록된 회사. 사업자번호가 맞을 때만 채운다. 번호 근거가 이름뿐이면 비운다. 지금은 84행 | bigint | FK → manufacturer.manufacturer_id | 허용 |  |  |  | business_number로 연결 | 전처리 결과 확보 |
| `listed_company_name` | 조사 자료의 업체 이름 | varchar(100) |  | 불가 |  |  |  | company_name | 전처리 결과 확보 |
| `business_number` | 조사에서 찾은 사업자번호 | char(10) |  | 허용 |  | 숫자 10자리 |  | business_number | 전처리 결과 확보 |
| `business_number_basis` | 사업자번호를 어떻게 확인했는지. 12월 17일 조사에는 없어 NULL | varchar(30) |  | 허용 |  | official_website, gmp_list_and_website_number, gmp_list_and_website_address, registry_name_and_address, registry_name_only, unknown |  | business_number_basis(원본: 번호 출처) | 전처리 결과 확보 |
| `review_decision` | 담당자가 유지했는지 제외했는지. NULL은 판단 전 | varchar(10) |  | 허용 |  | keep, exclude |  | review_decision(원본: 처리) | 전처리 결과 확보 |
| `decision_reason` | 유지·제외한 이유 | varchar(100) |  | 허용 |  |  |  | decision_reason(원본: 이유) | 전처리 결과 확보 |
| `company_role` | 제조사인지 중개인지. 원본 문구 그대로. 12월 23일 확인에는 없다 | varchar(100) |  | 허용 |  |  |  | raw_company_role | 전처리 결과 확보 |
| `moq_min` | 공개된 가장 작은 주문 수량. 숫자가 없으면 NULL | integer |  | 허용 |  | 1 이상 | 개 | moq_native | 전처리 결과 확보 |
| `moq_condition` | 수량이 적용되는 조건(처방, 용기, 용량) | text |  | 허용 |  |  |  | moq_conditions | 전처리 결과 확보 |
| `product_type_codes` | 만들 수 있는 제품 유형. NULL은 확인 전 | varchar(20)[] |  | 허용 |  | serum, toner, cream만 |  | supported_forms_claim을 사람이 정리 | 확인 대기 |
| `supported_forms_text` | 가능 제형 원문 | text |  | 허용 |  |  |  | supported_forms_claim | 전처리 결과 확보 |
| `contact_url` | 공식 문의 페이지. 이메일과 전화는 저장하지 않는다 | text |  | 허용 |  |  |  | official_contact_url | 전처리 결과 확보 |
| `evidence_url` | 근거 페이지. 12월 23일 확인은 따로 없고 review_note에 적혀 있다 | text |  | 허용 |  |  |  | source_url | 전처리 결과 확보 |
| `review_note` | 담당자 메모와 근거 주소 | text |  | 허용 |  |  |  | review_note(원본: 메모) | 전처리 결과 확보 |
| `checked_on` | 확인한 날 | date |  | 불가 |  |  |  | checked_at | 전처리 결과 확보 |
| `is_company_confirmed` | 업체가 직접 확인해 줬는지 | boolean |  | 허용 |  |  |  | manufacturer_confirmed(모두 NULL) | 추가 수집 필요 |
| `source_file_id` | 이 행이 나온 원본 파일 | bigint | FK → source_file.source_file_id | 불가 |  |  |  | source_id | 수집·관리용 시스템 메타데이터 |
| `source_locator` | 원본 파일 안의 위치(행 번호나 JSON 경로) | varchar(120) |  | 불가 |  |  |  | source_row | 수집·관리용 시스템 메타데이터 |
| `load_run_id` | 마지막으로 이 행을 쓴 적재 실행 | bigint | FK → pipeline_run.pipeline_run_id | 불가 |  |  |  | 적재할 때 생성 | 수집·관리용 시스템 메타데이터 |
| `updated_at` | 마지막으로 바뀐 시각(UTC) | timestamptz |  | 불가 | now() |  |  | 적재할 때 생성 | 수집·관리용 시스템 메타데이터 |

# 마케팅 캘린더

## marketing_event (마케팅 행사)

| 항목 | 내용 |
|---|---|
| 담당 | 나지인 |
| 한 행의 뜻 | 행사 × 국가 × 플랫폼 × 연도 × 그해 몇 번째 |
| 필요한 이유 | 1,552건 중 1,546건이 이미 한 국가의 행사다. 국가와 플랫폼마다 날짜와 공식 확인 상태가 달라질 수 있어 한 행에 하나씩 둔다. |
| 원본 | 행사 CSV 2개 |
| 초기 행 수 | 1,805. 행사 1,552건을 국가와 플랫폼으로 펼친 수 |
| PK | marketing_event_id |
| UNIQUE | event_key + country_code + platform + event_year + occurrence_no |
| 여러 컬럼 규칙 | start_date는 end_date보다 늦을 수 없음; OFFICIAL_로 시작하는 상태면 official_url과 checked_on이 있어야 함 |
| 인덱스 | country_code, start_date; platform, start_date |
| 갱신 | 매월. 공지가 나오면 바로 |
| 주요 조회 | 국가와 월로 달력 조회, 플랫폼 거르기 |
| 쓰는 곳 | 마케팅 캘린더, 마케팅 에이전트 |
| 부모 | country(1:N) |
| 자식 |  |

| 컬럼 | 설명 | 타입 | 키 | NULL | 기본값 | CHECK | 단위 | 원본 대응 | 확보 상태 |
|---|---|---|---|---|---|---|---|---|---|
| `marketing_event_id` | 행사 번호 | bigint | PK | 불가 | 자동 증가 |  |  | 적재할 때 생성 | 수집·관리용 시스템 메타데이터 |
| `event_key` | 같은 행사를 묶는 키. 예: prime_day | varchar(150) |  | 불가 |  |  |  | event_key | 전처리 결과 확보 |
| `event_name` | 행사 이름 | varchar(150) |  | 불가 |  |  |  | event_name | 전처리 결과 확보 |
| `country_code` | 행사 국가 | char(2) | FK → country.country_code | 불가 |  |  |  | countries의 각 값 | 전처리 결과 확보 |
| `platform` | 쇼핑몰. 특정 쇼핑몰이 없으면 ALL | varchar(30) |  | 불가 | ALL |  |  | platforms의 각 값 | 전처리 결과 확보 |
| `event_year` | 행사 연도 | smallint |  | 불가 |  | 2000~2100 | 년 | year | 전처리 결과 확보 |
| `occurrence_no` | 같은 해에 되풀이되는 행사의 순번. 날짜가 바뀌어도 같은 행을 고치기 위해 필요 | smallint |  | 불가 | 1 | 1 이상 |  | 같은 해 날짜 순서로 계산 | 검증된 파생 데이터 |
| `category` | 행사 유형 | varchar(20) |  | 허용 |  | public_holiday, shopping, gift_season |  | event_category | 전처리 결과 확보 |
| `start_date` | 시작일. 미발표면 NULL | date |  | 허용 |  |  |  | start | 전처리 결과 확보 |
| `end_date` | 종료일. 모르면 NULL | date |  | 허용 |  |  |  | end | 전처리 결과 확보 |
| `evidence_status` | 공식 확인, 시작일만 확인, 반복 규칙, 예상, 미발표 등을 구분 | varchar(40) |  | 불가 |  | 아래 상태 11종 |  | state | 전처리 결과 확보 |
| `official_url` | 날짜를 확인한 공식 공지 | text |  | 허용 |  |  |  | official_source_url | 전처리 결과 확보 |
| `reference_urls` | 그 밖의 참고 주소 | text[] |  | 허용 |  |  |  | source_urls | 전처리 결과 확보 |
| `checked_on` | 공식 근거를 확인한 날 | date |  | 허용 |  |  |  | checked_at | 전처리 결과 확보 |
| `is_held` | 실제로 열렸는지. 행사 뒤 확인하기 전에는 NULL | boolean |  | 허용 |  |  |  | 원본에 없음 | 추가 수집 필요 |
| `prep_hint` | 준비 안내 문구 | text |  | 허용 |  |  |  | prep_hint | 전처리 결과 확보 |
| `source_file_id` | 이 행이 나온 원본 파일 | bigint | FK → source_file.source_file_id | 불가 |  |  |  | source_id | 수집·관리용 시스템 메타데이터 |
| `source_locator` | 원본 파일 안의 위치(행 번호나 JSON 경로) | varchar(120) |  | 불가 |  |  |  | source_row | 수집·관리용 시스템 메타데이터 |
| `load_run_id` | 마지막으로 이 행을 쓴 적재 실행 | bigint | FK → pipeline_run.pipeline_run_id | 불가 |  |  |  | 적재할 때 생성 | 수집·관리용 시스템 메타데이터 |
| `updated_at` | 마지막으로 바뀐 시각(UTC) | timestamptz |  | 불가 | now() |  |  | 적재할 때 생성 | 수집·관리용 시스템 메타데이터 |

# 목업 전용

## mock.radar_scenario (목업 상황)

| 항목 | 내용 |
|---|---|
| 담당 | 나지인 |
| 한 행의 뜻 | 국가 × 제품 유형 × 상황 |
| 필요한 이유 | 시장 42개의 정보는 상품명과 채널 정도라 별도 표로 나누지 않고 상황에 함께 둔다. 값이 고정된 시연 파일이라 갱신 문제가 없다. |
| 원본 | pitch_radar_mock.json |
| 초기 행 수 | 126. 42개 시장 × 3개 상황. 클렌저 제외 |
| PK | radar_scenario_id |
| UNIQUE | country_code + product_type_code + scenario_code |
| 여러 컬럼 규칙 | 없음 |
| 인덱스 | 추가 없음 |
| 갱신 | 새 목업 파일을 받을 때 전체 교체 |
| 주요 조회 | 국가·유형·상황 하나 |
| 쓰는 곳 | S16 피치 레이더 |
| 부모 | country(1:N), product_type(1:N) |
| 자식 | mock.radar_week |

| 컬럼 | 설명 | 타입 | 키 | NULL | 기본값 | CHECK | 단위 | 원본 대응 | 확보 상태 |
|---|---|---|---|---|---|---|---|---|---|
| `radar_scenario_id` | 상황 번호 | bigint | PK | 불가 | 자동 증가 |  |  | 적재할 때 생성 | 수집·관리용 시스템 메타데이터 |
| `country_code` | 국가 | char(2) | FK → country.country_code | 불가 |  |  |  | radar_mock_markets.country | 전처리 결과 확보 |
| `product_type_code` | 제품 유형 | varchar(20) | FK → product_type.product_type_code | 불가 |  |  |  | radar_mock_markets.product_type | 전처리 결과 확보 |
| `scenario_code` | 상황 코드 | varchar(40) |  | 불가 |  | radar_normal, radar_promo_season, radar_competitor_launch |  | scenario_id | 전처리 결과 확보 |
| `scenario_name` | 정상, 행사 시즌, 경쟁 제품 출시 | varchar(40) |  | 불가 |  |  |  | scenario_name | 전처리 결과 확보 |
| `description` | 상황 설명 | text |  | 불가 |  |  |  | description | 전처리 결과 확보 |
| `mock_product_name` | 시연용 상품 이름. 실제 상품과 연결하지 않는다 | varchar(60) |  | 불가 |  |  |  | product_name | 전처리 결과 확보 |
| `channel_claim` | 가정한 판매 채널 | varchar(60) |  | 불가 |  |  |  | channel_claim | 전처리 결과 확보 |
| `initial_stock` | 시작 재고 | integer |  | 불가 |  | 0 이상 | 개 | initial_stock | 전처리 결과 확보 |
| `initial_review_count` | 시작 리뷰 수 | integer |  | 불가 |  | 0 이상 | 개 | initial_review_count | 전처리 결과 확보 |
| `lead_time_days` | 납기 | smallint |  | 불가 |  | 1 이상 | 일 | summary_original.lead_time_days | 전처리 결과 확보 |
| `reorder_point` | 재발주 기준 재고 | integer |  | 불가 |  | 0 이상 | 개 | summary_original.reorder_point | 전처리 결과 확보 |
| `events` | 행사와 경쟁 제품 정보. 화면이 통째로 읽는다 | jsonb |  | 불가 | [] |  |  | events | 전처리 결과 확보 |
| `radar_scores` | 목업의 5개 점수. 화면이 통째로 읽는다 | jsonb |  | 불가 |  |  |  | summary_original.radar | 전처리 결과 확보 |
| `is_mock` | 목업 표시. false를 넣을 수 없다 | boolean |  | 불가 | true | 항상 true |  | is_mock | 전처리 결과 확보 |
| `source_file_id` | 원본 목업 파일 | bigint | FK → source_file.source_file_id | 불가 |  |  |  | source_id | 수집·관리용 시스템 메타데이터 |
| `load_run_id` | 적재 실행 | bigint | FK → pipeline_run.pipeline_run_id | 불가 |  |  |  | 적재할 때 생성 | 수집·관리용 시스템 메타데이터 |

## mock.radar_week (목업 주간 값)

| 항목 | 내용 |
|---|---|
| 담당 | 나지인 |
| 한 행의 뜻 | 상황 × 주차 |
| 필요한 이유 | 상황 하나에 8주 값이 있는 시계열이다. |
| 원본 | pitch_radar_mock.json |
| 초기 행 수 | 1,008. 126개 상황 × 8주 |
| PK | radar_scenario_id, week_no |
| UNIQUE | PK로 충분 |
| 여러 컬럼 규칙 | 없음 |
| 인덱스 | 추가 없음 |
| 갱신 | 목업과 함께 교체 |
| 주요 조회 | 상황 하나의 8주 값 |
| 쓰는 곳 | S16 판매·재고·평점 그래프 |
| 부모 | mock.radar_scenario(1:N) |
| 자식 |  |

| 컬럼 | 설명 | 타입 | 키 | NULL | 기본값 | CHECK | 단위 | 원본 대응 | 확보 상태 |
|---|---|---|---|---|---|---|---|---|---|
| `radar_scenario_id` | 어느 상황의 값인지 | bigint | PK, FK → mock.radar_scenario.radar_scenario_id | 불가 |  |  |  | scenario_ref | 전처리 결과 확보 |
| `week_no` | 주차 | smallint | PK | 불가 |  | 1~8 | 주차 | week | 전처리 결과 확보 |
| `week_start` | 주 시작일 | date |  | 불가 |  |  |  | week_start | 전처리 결과 확보 |
| `sales` | 가상 판매 | integer |  | 불가 |  | 0 이상 | 개/주 | sales | 전처리 결과 확보 |
| `forecast_sales` | 가상 예상 판매 | integer |  | 불가 |  | 1 이상 | 개/주 | forecast_sales | 전처리 결과 확보 |
| `lost_sales` | 재고가 없어 못 판 수. 지금은 모두 실제 0 | integer |  | 불가 |  | 0 이상 | 개/주 | lost_sales | 전처리 결과 확보 |
| `stock` | 주말 재고 | integer |  | 불가 |  | 0 이상 | 개 | stock | 전처리 결과 확보 |
| `inbound` | 입고 | integer |  | 불가 |  | 0 이상 | 개 | inbound | 전처리 결과 확보 |
| `ordered` | 발주 | integer |  | 불가 |  | 0 이상 | 개 | ordered | 전처리 결과 확보 |
| `on_order` | 발주했지만 아직 안 들어온 수량 | integer |  | 불가 |  | 0 이상 | 개 | on_order | 전처리 결과 확보 |
| `rating` | 가상 누적 평점 | numeric(2,1) |  | 불가 |  | 1~5 | 점 | rating | 전처리 결과 확보 |
| `review_count` | 가상 누적 리뷰 수 | integer |  | 불가 |  | 0 이상 | 개 | review_count | 전처리 결과 확보 |

# View

Materialized View는 없다. 가장 큰 표도 3만 행이 안 된다.

| View | 역할 |
|---|---|
| v_regulation_by_country | 국가별 성분 규제. 관할 단위로 저장한 조항을 그 국가와 소속 지역 기준으로 펼친다 |
| v_export_summary | 최근 6개월 수출액, 14개국 안의 순위, 최근 3개월 전년 동기 대비 성장률 |
| v_price_band | 국가·유형·통화·월·용량별 가격 분위수. 단일 가격 상품만 쓴다. 표본 수를 함께 보여야 한다 |
| v_product_sales_share | 국가 안에서 제품 유형별 판매량 비중. 받은 상품 표본 안의 비중이다 |
| v_review_rating | 국가·유형별 별점 분포. 낮은 별점만 골라 받은 리뷰는 뺀다 |
| v_manufacturer_candidate | 추천할 수 있는 제조사. 업체마다 가장 최근의 담당자 확인만 보고, 유지로 판단했고 등록된 회사와 사업자번호로 이어진 곳만 남긴다 |
