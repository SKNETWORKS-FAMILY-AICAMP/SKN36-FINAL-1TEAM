# 수출 예측 저장·조회 계약 (T-07)

> 이슈 #219, 2026-12-31. 표 `market_indicators`는 `refdata.0007` 마이그레이션이 만든다. 이 문서는 ML 적재 코드와 API가 지킬 약속이다.
> 적재 코드(#230)와 조회 API([TL-07](#조회-api-tl-07))는 있다. 2027-01-02 공용 DB에 첫 예측을 저장했다([실행 방법과 결과](../forecast-ml-runbook.md)). **화면은 아직이다.** ML 담당(임성경)과 정한 것과 남은 확인은 [맨 아래](#확인할-것)에 모았다.

## 흐름과 담당

관세청 → `trade_monthly`(실적, 달러) → ML이 읽고 해시 계산 → MA3 예측 → `market_indicators`에 42행 → FastAPI → 화면

| 하는 일 | 담당 |
|---|---|
| 실적 수집·정정·적재 | 시장 데이터 파이프라인 (나지인) |
| 입력 읽기, 해시, 예측, 저장, 자동 실행 | ML (임성경, 후속) |
| 최신 묶음 조회 API | FastAPI (TL-07, 나지인) |

예측은 실적과 섞지 않는다. 실적은 `trade_monthly`에만 있고, 이 표에는 실적 칸이나 구분값이 없다.

## 예측 묶음

한 번 계산한 결과 42행(14개국 × 1·2·3개월 뒤)이 한 묶음이다. 묶음 번호 `forecast_run_id`는 `pipeline_run`의 실행 번호다. 실행 표를 새로 만들지 않고 구조도 바꾸지 않는다.

| `pipeline_run` 칸 | 예측 실행에 넣는 값 |
|---|---|
| `dataset_code`, `stage` | `export_forecast`, `load` |
| `batch_id` | 실행 요청마다 새 UUID. **재시도에는 같은 값을 쓴다** |
| `attempt` | 1부터. 실패를 기록한 뒤 다시 하면 1을 더한다 |
| `run_reason` | `scheduled`, `manual`, `retry`, `correction`(실적 정정) |
| `status`, `finished_at` | 42행과 함께 저장할 때 `success`, 실행 행을 넣은 시각(커밋 직전, `clock_timestamp()`) |
| `input_count`, `loaded_count` | 읽은 입력 행 수, 42 |
| `input_version` | `input_sha256`과 같은 값 |
| `code_version` | ML 코드 커밋 |
| `log_uri` | 보관한 입력 파일의 위치([입력 추적](#입력-추적)) |

묶음 안의 42행은 `base_period`, `model_version`, `hs_code`, `unit`, `input_load_run_id`, `input_sha256`, `created_at`이 모두 같다. `created_at`은 계산을 마친 시각을 한 번만 구해 모든 행에 넣는다.

### 누가 무엇을 막는가

| 막을 것 | 막는 곳 |
|---|---|
| 없는 국가, 1~3이 아닌 개월, 날짜 형식, 대상월 ≠ 기준월 + 개월, 음수·NaN, 달러가 아닌 단위, 해시 형식, 한쪽만 있는 상하한, 묶음 안 중복 | 표의 제약조건 |
| 일부만 저장 | 적재 코드의 트랜잭션 하나. 중간에 실패하면 42행과 실행 행이 모두 취소된다 |
| 42행이 다 있는지, 14개국이 맞는지, 메타데이터가 같은지 | **저장 전에 적재 코드가 검사**한다. 빠뜨려도 조회 SQL이 그 묶음을 고르지 않는다 |
| 입력 실행이 관세청의 성공한 적재인지 | 적재 코드. 외래 키는 번호가 있는지만 본다 |
| 수정과 삭제 | 권한. `fitch_forecaster`는 더하기만 할 수 있다 |

행 하나씩 보는 CHECK로는 42행이 모두 있는지 알 수 없다. 트리거는 쓰지 않았다. 트랜잭션과 조회 조건으로 충분하고, 적재가 단순해진다.

## 저장 순서

1. [입력을 읽고](#입력-추적) 해시를 계산한다.
2. 예측하고 42행을 검사한다. 금액이 달러 정수가 아니면 저장하지 않고 멈춘다.
3. [입력 파일](#재현)을 먼저 저장한다. 실패하면 예측도 저장하지 않는다.
4. 트랜잭션을 연다. 동시에 두 번 저장하지 않게 `pg_advisory_xact_lock(hashtext('export_forecast'))`을 잡는다.
5. 아래 [재시도 규칙](#다시-실행할-때)으로 저장할지 정한다.
6. `pipeline_run` 1행(`success`)과 42행을 넣고 커밋한다.
7. 실패하면 롤백한 뒤, 따로 `failed` 1행과 오류 요약을 남긴다. 오류에 비밀번호나 접속 주소를 넣지 않는다.

실행 행을 처음부터 `success`로 넣어도 커밋 전에는 아무도 볼 수 없다. 그래서 예측 역할에 수정(UPDATE) 권한이 필요 없다.

### 다시 실행할 때

| 상황 | 처리 |
|---|---|
| 저장 중 연결이 끊겨 결과를 모름 | 같은 `batch_id`로 성공한 실행이 있으면 그 번호를 돌려주고 끝낸다. 같은 `batch_id`와 `attempt`를 두 번 넣는 것은 DB도 막는다 |
| 예약 실행인데 새로 계산할 이유가 없음 | **지금 조회되는 묶음**과 기준월, 모델, HS 코드, 입력 해시가 모두 같으면 저장하지 않는다 |
| 실적이 정정됨 | 해시가 달라지므로 새 묶음을 저장한다. 이전 묶음은 그대로 둔다 |
| 정정했다가 원래 값으로 돌아감(A → B → A) | 새 묶음을 저장한다. 지금 조회되는 것은 B이기 때문이다 |
| 사람이 일부러 다시 실행 | 새 `batch_id`와 `run_reason='manual'`로 저장한다. 해시가 같아도 막지 않는다 |

해시에 유일 규칙을 걸지 않은 이유가 마지막 두 줄이다. 묶음 안에서만 `forecast_run_id + country_code + horizon`이 유일하다. 대상월은 기준월과 개월로 정해지므로 대상월 중복도 함께 막힌다.

## 입력 추적

### 읽기

**예측 계산에 실제로 쓰는 행만** 읽는다. MA3는 14개국 × 최근 3개월 = 42행이다. 읽는 중에 값이 바뀌지 않게, 적재 실행 번호까지 `REPEATABLE READ READ ONLY` 트랜잭션 하나에서 조회한다.

```sql
SELECT reporter_country_code, partner_country_code, hs_code, trade_month, export_usd,
       load_run_id, source_file_id
FROM trade_monthly
JOIN country ON country_code = partner_country_code AND is_sales_market
WHERE reporter_country_code = 'KR' AND hs_code = '3304991000'
  AND trade_month > (SELECT max(trade_month) - interval '3 months' FROM trade_monthly
                     WHERE reporter_country_code = 'KR' AND hs_code = '3304991000')
ORDER BY 1, 2, 3, 4;

SELECT max(pipeline_run_id) FROM pipeline_run
WHERE dataset_code = 'customs' AND stage = 'load' AND status = 'success';
```

마지막 달이 기준월이다. 실행 전에 확인한다: 정확히 42행이고, 14개국 모두 같은 3개월이 있고, 0 이하 값이 없다. 하나라도 어긋나면 예측하지 않는다.

### `input_load_run_id`

두 번째 조회의 결과, 곧 **입력을 읽을 때 가장 최근에 성공한 관세청 적재 번호**다.

이 번호 하나로 모든 행의 출처를 설명할 수는 없다. 적재 코드는 값이 바뀐 행만 고치므로 행마다 `load_run_id`가 다르다. 정정 뒤 실제로 두 실행이 섞이는 것을 확인했다. 행별 출처는 아래 보관 파일에 남긴다.

### `input_sha256`

**예측 계산에 실제로 쓴 행**(MA3는 위의 42행)을 아래 규칙으로 글로 바꿔 SHA-256을 구한다. 계산에 쓰지 않는 옛날 달이 정정돼도 해시와 묶음은 그대로다. 관세청 원본 파일의 해시가 아니다.

| 항목 | 규칙 |
|---|---|
| 넣는 행 | 예측 계산에 쓴 행만. MA3는 14개국 × 최근 3개월 = 42행. 모델이 다른 기간을 쓰면 그 기간에 맞춘다 |
| 첫 줄 | `reporter_country_code,partner_country_code,hs_code,trade_month,export_usd` |
| 행 순서 | 작성국, 상대국, HS 코드, 월의 오름차순(글자 코드 순서) |
| 국가, 월 | 두 글자 대문자, `YYYY-MM` |
| 금액 | **달러 정수.** 쉼표, 소수점, 지수 표기 없음. ML 단위로 바꾸기 전의 값 |
| 빈 값 | 허용하지 않는다. 있으면 계산을 멈춘다 |
| 형식 | 쉼표로 구분, 따옴표 없음, 줄바꿈 `\n`, 마지막 줄 끝에도 `\n`, UTF-8(BOM 없음) |
| 결과 | 소문자 16진수 64자리 |

형식을 맞춰 보는 예시. 아래 3줄의 해시는 `3b93f99e77aff6e68fc861978c4f006e06befe38c10601f64cb7fda7ed7da7ff`다.

```text
reporter_country_code,partner_country_code,hs_code,trade_month,export_usd
KR,JP,3304991000,2026-11,36418000
KR,US,3304991000,2026-11,135245000
```

실제 자료의 예: 2026-12-31에 적재한 관세청 자료(기준월 2026-11, 42행)의 해시는 `f8c4cbe5274fe129714bc82c4b28fbf7656ae79a04530283c3e90fcdddbddbe4`다. ML 코드가 같은 값을 만드는지 여기에 맞춰 본다.

`load_run_id`는 해시에 넣지 않는다. 값이 같으면 다시 적재해도 같은 해시여야 한다.

### 재현

`trade_monthly`는 정정되면 덮어써지고 해시로는 값을 되살릴 수 없다. `input_load_run_id`만으로도 그때의 값을 볼 수 없다. 그래서 입력을 파일로 남긴다.

| 파일 이름 | 내용 |
|---|---|
| `<input_sha256>.csv` | 해시를 만든 글 그대로(첫 줄 + 42행, 약 1.5KB). 파일의 SHA-256이 이름과 같아야 한다 |
| `<input_sha256>.<batch_id>.sources.csv` | 행별 국가, 월, `load_run_id`, `source_file_id` |

- 예측보다 먼저 저장한다. 그래서 예측이 있으면 파일도 반드시 있다. 파일만 남고 예측 저장이 실패한 경우는 해가 없으므로 그대로 둔다.
- 같은 입력이면 첫 파일은 이름과 내용이 같아 다시 저장해도 된다.
- `<input_sha256>.csv`의 위치를 `pipeline_run.log_uri`에 적는다.
- 위치는 기존 비공개 S3 버킷의 `forecast-input/`이다. ML은 전용 IAM 역할로 이 경로에 쓴다.

## 단위

| 곳 | 단위 | 근거 |
|---|---|---|
| 관세청 CSV | 천 달러(반올림) | 수집 담당 답변, 관세청 화면과 366행 일치 |
| 관세청 API | 달러 | ML 기록: 2018~2022년 원값이 달러·kg. 우리 파이프라인으로는 실제 응답을 아직 못 봤다 |
| `trade_monthly.export_usd` | **달러** | 658행 모두 CSV 값 × 1,000과 같음 |
| ML 코드의 입력, 계산, 평가, 출력 | 천 달러 (`usd_k`) | `ml/export_forecast` |
| `market_indicators.value` | **달러** (`USD`만 허용) | 이 계약 |

변환은 ML의 DB 입출력 부분 한 곳에서만, 읽을 때와 쓸 때 한 번씩 한다. 모델과 평가 코드는 그대로 두어 이전 결과를 다시 만들 수 있게 한다.

`export_usd`(달러) → **÷ 1,000** → 기존 MA3(천 달러, 소수 1자리) → **× 1,000** → `value`(달러)

**`value`는 `numeric(18,0)`, 곧 달러 정수(소수 0자리)다.** 기존 MA3가 천 달러에서 소수 1자리로 반올림하므로 1,000을 곱하면 늘 100달러 단위의 정수가 되고, 저장하면서 잃는 값은 없다. 소수가 남은 값을 넣으면 DB가 오류 없이 반올림하므로, 코드가 저장 전에 정수인지 확인한다. 계산과 저장은 float이 아니라 Decimal로 한다.

입력을 1,000으로 나눌 때는 반올림하지 않는다. API로 받은 달부터는 천 달러 값에 소수가 생긴다. 예: 미국 2026-09~11월 119,231,000 / 122,321,000 / 135,245,000달러 → 평균 125,599.0천 달러 → `125599000`.

## 예전 CSV와 다른 점

| 예전 (`dev`) | 지금 | 이유 |
|---|---|---|
| `country_code` 세 글자(`USA`) | 두 글자(`US`) | 새 DB의 국가 코드. `country.iso3`로 바꾼다 |
| `period`, `base_period` 글자(`2026-12`) | 날짜(그달 1일) | `trade_monthly`와 같다. 월 계산을 DB가 검사한다 |
| `actual`, `horizon` 0인 실적 행 | 없음 | 실적은 `trade_monthly`에만 둔다 |
| `value` 천 달러, 소수 2자리 | 달러 정수 | 단위 통일 |
| `unit` `usd_k` | `USD` | 위와 같다 |
| `lower_value`, `upper_value` 필수 | NULL 허용, **지금은 NULL** | 예전 범위는 미래 포함률을 검증하지 않았다 |
| `model_version` `moving_average_3_h1_o2026-11` | `moving_average_3` | 개월과 기준월은 따로 칸이 있다. 이름에 넣으면 묶음 안에서 값이 달라진다 |
| `dimension`(HS 코드) | `hs_code` | `trade_monthly`와 같은 이름. 품목이 늘어도 구분된다 |
| `metric`, `keyword`, `compare_group` | 없음 | 수출 예측만 둔다. 검색 관심도는 `search_interest`에 있다 |
| `source_id` | `input_load_run_id` | 출처는 적재 실행에서 찾는다 |
| 같은 기준월이면 지우고 다시 넣음 | 새 묶음을 더함 | 이력 보존 |

모델 설정(기간 수, 특징 등)이 바뀌면 이름을 바꾼다. 예: `moving_average_3_v2`.

## 최신 묶음 조회

기준 SQL은 [`latest_export_forecast.sql`](../../../web/refdata/sql/queries/latest_export_forecast.sql)이고 `refdata` 테스트가 실행한다. FastAPI 이미지에는 `web/`이 없어 `backend/app/domains/market/exports.py`에 같은 SQL을 옮겨 두었다. 둘이 달라지면 backend 테스트가 실패한다.

1. `export_forecast` 적재가 `success`인 묶음 중에서
2. 공식 모델과 HS 코드가 맞고, 14개국 × 3개월이 모두 있고, 메타데이터가 한 가지인 묶음만 남긴다.
3. 기준월이 가장 최근인 것, 같으면 `created_at`이 가장 늦은 것, 그것도 같으면 실행 번호가 큰 것 하나를 고른다.
4. 그 묶음의 행만 읽는다. 한 나라만 필요해도 묶음을 먼저 고르고 3행을 거른다.

공식 모델은 `moving_average_3`이다. 바꿀 때는 `exports.py`의 `MODEL_VERSION`을 바꾼다. 고를 묶음이 없으면 빈 결과이고, 화면은 "예측 준비 중"처럼 보여 준다. 예전 묶음의 값을 섞거나 0으로 채우지 않는다.

조회용 인덱스는 더하지 않았다. 묶음 482개(20,244행, 매월 한 번이면 40년치)로 재니 가운데 값이 47ms였다. 한 묶음을 읽는 일은 묶음 안의 유일 규칙이 만든 인덱스가 맡는다. 느려지면 `(base_period DESC)` 인덱스부터 검토한다.

판매 대상 국가가 바뀌면 예전 묶음은 국가 수가 맞지 않아 조회되지 않는다. 그때는 새 국가로 예측을 다시 실행한다.

## 조회 API (TL-07)

`GET /internal/market/exports/{두 글자 국가 코드}`. Django만 내부 키(`X-Internal-Key`)로 부른다. Agent는 같은 함수 `read_exports()`를 직접 쓴다.

| 필드 | 뜻 |
|---|---|
| `country_code`, `country_name`, `hs_code`, `unit` | 국가, HS 코드, 단위(`USD`) |
| `actual.status`, `actual.rows`, `actual.sources` | 저장된 모든 달의 실적(`month`, `export_usd`)과 출처 |
| `forecast.status`, `forecast.reason` | `available` 또는 `unavailable`과 그 이유 |
| `forecast.base_period`, `model_version`, `created_at`, `forecast_run_id` | 기준월, 모델, 만든 시각, 묶음 번호 |
| `forecast.rows` | `month`, `horizon`, `export_usd`, `lower_usd`, `upper_usd`(상하한은 지금 NULL) |

| `reason` | 뜻 |
|---|---|
| `not_saved` | 조건에 맞는 예측 묶음이 없음 |
| `outdated` | 예측의 기준월이 그 나라의 마지막 실적 월과 다름. 새 실적으로 다시 예측해 저장하면 풀린다 |
| `not_sales_market` | 한국처럼 예측 대상이 아닌 국가 |

- 예측이 없어도 실적은 그대로 준다. 이때 응답은 200이다.
- `country` 표에 없는 국가는 404, 형식이 틀린 코드는 422, DB를 읽지 못하면 503이다.
- **기준월은 같고 실적만 정정된 경우는 거르지 않는다.** ML이 다시 예측할 때까지 정정 전 예측이 보인다.
- 금액은 기초화장품(HS 3304991000) 수출액이다. 특정 제품의 판매량이나 매출로 쓰지 않는다.

## 권한

| 역할 | 할 수 있는 일 |
|---|---|
| `fitch_forecaster` (ML) | `trade_monthly`, `country`, `data_source`, `source_file` 읽기. `pipeline_run`, `market_indicators` 읽기와 더하기 |
| `fitch_reader` (FastAPI), `fitch_service` (Django), `fitch_loader` (데이터 적재) | `market_indicators` 읽기 |

`fitch_loader`를 함께 쓰지 않고 역할을 나눴다. 적재 역할은 모든 참조 표를 고치고 지울 수 있어 ML 오류가 실적까지 바꿀 수 있다. 대신 계정이 하나 늘어난다. `pipeline_run`은 데이터 종류별로 권한을 나눌 수 없어, ML이 다른 `dataset_code`로 기록하지 않는 것은 코드가 지켜야 한다.

접속 계정은 `forecaster_app`이다. 만드는 방법은 [수출 예측 ML 실행](../forecast-ml-runbook.md#처음-만들기)에 있다.

## 확인할 것

| 번호 | 내용 | 정한 것·제안 | 상태 |
|---|---|---|---|
| 1 | 모델 이름 | `moving_average_3`만 저장 | 확정(임성경, 2026-12-31). 기존 코드에서 옛 이름 형식을 쓰는 곳은 임성경이 확인 |
| 2 | 단위 변환 | ML 계산은 천 달러. DB에서 읽고 쓸 때 한 곳에서만 변환 | 확정(임성경, 2026-12-31) |
| 3 | 해시에 넣을 행 | 예측 계산에 실제로 쓴 행. MA3는 14개국 × 최근 3개월 | 확정(임성경, 2026-12-31) |
| 4 | 입력 파일 보관 | 42행을 파일로 남기고, 파일을 먼저 저장한 뒤 예측을 저장 | 확정(임성경, 2026-12-31) |
| 5 | 입력 파일의 경로와 쓰기 권한 | 기존 비공개 S3 버킷의 `forecast-input/`. ML 전용 IAM 역할로 쓴다 | 확정. 2027-01-02 첫 저장에 사용 |
| 6 | 관세청 API의 실제 단위 | 달러로 예상 | BLOCKED. 인증키로 첫 응답을 받아 확인 |
| 7 | 상하한을 다시 쓸 조건 | 미래 포함률을 검증한 뒤 | 임성경 |
