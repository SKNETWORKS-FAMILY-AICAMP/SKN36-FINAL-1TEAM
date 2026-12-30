# 시장 데이터 전처리 (#187, #193, #196)

시장·상품·리뷰·제조사·행사 원본을 검사하고 정제해서 **DB 적재 전 검토용 표(staging)** 를 만든다.
수집, DB 적재, 스케줄 실행은 하지 않는다. 실제 데이터와 결과는 저장소에 넣지 않는다.

데이터 출처, EDA, 전처리 이유, 데이터 사전, 남은 일은 [`docs/data/market-preprocessing`](../../../docs/data/market-preprocessing)에 있다.

## 흐름

```text
원본 폴더 ─ inventory ─ processors ─ quality / cross_checks ─ reports
(읽기만)    해시·형식    데이터별 정제   표 안 / 표 사이 검사      표·사유·사전
```

1. 모든 파일의 해시와 형식을 기록한다. 내용이 같은 파일은 한 번만 쓴다.
2. 데이터별 처리기가 행을 **정제 / 중복 / 범위 제외 / 검토 대기** 로 나눈다. 네 값의 합은 입력과 같아야 한다.
3. 키, 타입, 표 사이 관계, 목업 분리, 원본 무변경을 검사한다. 하나라도 실패하면 종료 코드가 1이다.
4. 결과 표, 제외 사유, 데이터 사전, 한국어 보고서를 새 폴더에 쓴다.

## 공통 기준

| 항목 | 기준 | 위치 |
|---|---|---|
| 국가 | 14개 판매국의 ISO2. 한국은 수출국·제조국으로만 남긴다 | `config/countries.json`, `normalization.country` |
| 제품유형 | 플랫폼 카테고리와 제목이 같은 유형을 가리킬 때만 인정. 몸 전용(바디·겨드랑이·두피) 제품은 보류하고 얼굴·몸 겸용은 인정한다. 상품과 리뷰가 같은 함수를 쓴다 | `common/product_types.py` |
| 숫자 | Decimal. 모르면 NULL이며 0으로 채우지 않는다 | `normalization.number` |
| ID | 문자열. 숫자로 읽으면 19자리 ID가 바뀐다 | `normalization.identifier` |
| 가격 | 화면에 적힌 단일 가격만 분위수에 쓴다. 범위 가격은 하한·상한을 따로 남긴다. IDR·VND는 API 숫자와 맞을 때만 읽는다 | `normalization.displayed_price` |
| 관세청 단위 | 천 달러·톤으로 확정. 원본 값 옆에 달러·kg 값을 둔다. 근거는 `config/datasets.json`의 `unit_decisions` | `processors/customs.py` |
| 시장 규모 단위 | 확정 전이라 원본 값과 NULL 단위를 그대로 두고 변환값은 `market_size_unit_candidates`에만 둔다 | `processors/unit_confirmations.py` |
| FastMoss 판매금액 | 통화는 현지 통화로 추정(`gmv_currency_estimate`). 세금·환불·할인 기준을 몰라 평균 단가와 금액 비중은 계산하지 않는다 | `processors/fastmoss_products.py` |
| 상품의 월 | 폴더나 파일 이름에 적힌 월. 표시가 없으면 월 판매수량이 전부 같을 때만 인정하고, 아니면 보류한다. 과거 월의 가격은 조회한 날의 값이라 가격대에 쓰지 않는다 | `processors/fastmoss_products.py` |
| 제조사 추천 후보 | 담당자가 유지로 판단했고 제조업 등록이 있으며 번호 근거가 이름만이 아닌 업체 | `processors/manufacturer_reviews.py` |
| 중복·충돌 | 내용까지 같을 때만 합친다. 값이 다르면 어느 쪽도 고르지 않고 모두 보류한다 | `validation.deduplicate` |
| 목업 | `mock_datasets/`에만 저장하고 모든 행에 `is_mock=true` | `processors/radar_mock.py` |

DB에 넣기 좋게 만든 표가 두 개 있다. `product_master_staging`은 상품마다 한 행이고 리뷰에만 나온 상품도 포함한다.
`marketing_event_occurrences`는 행사를 국가·플랫폼마다 한 행으로 펼친 것이다. 둘 다 다른 표에서 만들며 새 값을 추가하지 않는다.

국가나 제품유형이 없는 통계를 14개국이나 3개 유형으로 나누거나 복제하지 않는다.

## 실행

Python 3.12 이상, 표준 라이브러리만으로 동작한다. Windows와 Linux에서 같은 결과가 나온다.
pypdf는 PDF 쪽수 확인, psycopg는 `FITCH_DATABASE_URL`을 줬을 때 읽기 전용 DB 점검에만 쓴다.
FastMoss DB는 없다. 대신 팀이 받은 CSV를 원본 JSON과 행 단위로 비교한다.

```powershell
python -m data.pipelines.market_preprocessing.run_pipeline `
  --input $env:FITCH_RAW_ROOT `
  --input $env:FITCH_MANUFACTURER_ROOT `
  --input $env:FITCH_MARKET_ROOT `
  --input $env:FITCH_FASTMOSS_ROOT `
  --review-root $env:FITCH_REVIEW_ROOT `
  --calendar-input $env:FITCH_CALENDAR_WIDE `
  --calendar-input $env:FITCH_CALENDAR_LONG `
  --calendar-evidence $env:FITCH_CALENDAR_EVIDENCE `
  --radar-input $env:FITCH_RADAR_MOCK `
  --unit-evidence $env:FITCH_UNIT_EVIDENCE `
  --output-base $env:FITCH_OUTPUT_BASE --run-id run_a
```

| 옵션 | 내용 |
|---|---|
| `--input` | 원본 폴더. 순서가 `source_id`에 들어가므로 바꾸지 않는다 |
| `--review-root`, `--calendar-input`, `--radar-input` | 리뷰 폴더, 행사 CSV, 목업 JSON. 준 것만 처리한다 |
| `--calendar-evidence` | 공식 공지에서 직접 확인한 날짜 기록. 없으면 어떤 행사도 확정하지 않는다 |
| `--unit-evidence` | 담당자 답변과 공식 화면의 단위·값. 없으면 단위 확인이 BLOCKED다 |
| `--internal-review-text` | 정제한 리뷰 본문을 `restricted/`에 저장. 기본은 저장하지 않는다 |
| `--only customs manufacturers` | 고른 데이터만 처리. 가격, 시험 리뷰, 상품 목록은 상품을 함께 처리한다. 상품 목록은 리뷰 폴더를 주면 리뷰도 처리한다 |
| `--baseline-results`, `--expected-change` | 이전 결과와 비교. 이름을 적지 않은 표가 달라지면 실패한다 |

결과 폴더는 입력 폴더와 Git 저장소 밖에 있어야 하고, 이미 있으면 덮어쓰지 않고 멈춘다.

증거 파일은 저장소 밖에 둔다. 캘린더 증거는 `as_of`와 `bindings`를 가지며, 한 건은
`url, countries, platform, event_key, start, end, scope, checked_at`이다. `scope`는
`FULL_RANGE`(기간 전체)나 `START_ONLY`(시작일만)다.

## 결과 폴더

| 경로 | 내용 |
|---|---|
| `datasets/`, `mock_datasets/` | 정제 표(JSONL). 목업은 따로 |
| `quarantine.json` | 제외·보류한 행의 파일 ID, 행 번호, 사유 |
| `inventory.csv` | 원본 파일별 해시, 행 수, 상태 |
| `manifest.json`, `accounting.csv` | 버전, 표 해시, 행 수 |
| `execution_log.json` | 데이터별 상태. 멈춘 처리기는 오류 종류와 코드 위치 |
| `자동보고서/` | 데이터 사전, 스키마 초안, 품질, 사유, 데이터별 보고서 |
| `restricted/` | 리뷰 본문. 만든 계정만 열 수 있다. 공유하거나 커밋하지 않는다 |

상태의 `WARNING`은 정제는 끝났고 승인이나 확인이 남았다는 뜻이다.

## 검사

```powershell
python -m pytest data/pipelines/market_preprocessing/tests -q
python -m ruff check data/pipelines/market_preprocessing
python -m ruff format --check data/pipelines/market_preprocessing
```

```powershell
# 실제 결과 검사. 환경변수가 없으면 이 테스트들은 건너뛴다.
$env:FITCH_PREPROCESSING_TEST_RUN = "$env:FITCH_OUTPUT_BASE/run_a"
python -m pytest data/pipelines/market_preprocessing/tests/test_actual_run.py -q
```

```powershell
# 같은 조건으로 run_b를 만든 뒤 재현성 비교
python -m data.pipelines.market_preprocessing.compare_runs "$env:FITCH_OUTPUT_BASE/run_a" "$env:FITCH_OUTPUT_BASE/run_b"
```

## 코드 구조

| 파일 | 역할 |
|---|---|
| `run_pipeline.py` | 옵션, 실행 순서, 종료 코드 |
| `compare_runs.py` | 두 결과의 해시 비교 |
| `common/inventory.py`, `readers.py`, `documents.py` | 파일 검사와 읽기 |
| `common/normalization.py`, `product_types.py`, `validation.py`, `provenance.py` | 공통 기준, 중복 판정, 해시·ID |
| `common/language_hint.py`, `review_privacy.py`, `calendar_rules.py` | 언어 후보, 개인정보 표시·접근 제한, 날짜 규칙 |
| `common/manifest.py`, `quality.py`, `cross_checks.py` | 결과 저장, 표 검사, 표 사이 검사 |
| `common/reporting.py`, `source_reports.py` | 공통 보고서, 데이터별 보고서 |
| `common/database.py` | 접속 정보를 줬을 때만 읽기 전용 점검 |
| `processors/` | 데이터별 정제 |
| `config/` | 국가, 유형, 기준값, 표·컬럼 설명 |

`processors/fastmoss_reviews.py`는 원본 폴더의 시험 리뷰 20건만, `review_corpus.py`는 실제 리뷰를 다룬다.
리뷰의 주제·감성 분류 기준은 `REVIEW_CLASSIFICATION_PROTOCOL.md`에 있고, 아직 분류하지 않는다.

## 문제가 생기면

| 증상 | 확인할 것 |
|---|---|
| `Use a new run_id` | 같은 이름의 결과가 있다. 다른 `--run-id`를 쓴다 |
| `outside Git repositories` | `--output-base`를 저장소 밖으로 옮긴다 |
| `Input option missing for` | `--only`로 고른 데이터의 입력 옵션이 빠졌다 |
| 종료 코드 1 | `execution_log.json`의 `stopped_processors`, 그다음 `자동보고서/12_품질검증결과.md` |
| `missing input root` | 폴더 경로와 환경변수 |
