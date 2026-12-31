# 시장·상품·제조사 데이터 파이프라인

나지인 담당 데이터를 받아서 전처리, 검증한 뒤 공용 PostgreSQL에 넣는다. 처음 넣을 때와 매월 갱신할 때 같은 코드를 쓴다.
성분·규제·논문 데이터는 박소희 담당 파이프라인이 따로 처리한다.

> 2026-12-31 서버에 배포했다. 관세청·제조사를 실제 API로 받아 공용 DB에 넣었고 예약 실행을 켰다. **예약 시각에 저절로 도는 것은 아직 확인하지 못했다.** 첫 실행은 2027-01-05(제조사)와 2027-01-18(관세청)이다. [서버 결과](#서버-결과-2026-12-31)

## 흐름

```mermaid
flowchart LR
  A1["관세청·식약처 API"] --> R["원본 저장<br/>응답, 요청 조건, 해시"]
  A2["받은 파일<br/>FastMoss, KHISS, 행사, 조사"] --> T
  R --> T["전처리<br/>market_preprocessing"]
  T --> V{"검증"}
  V -- 막힘 --> X["적재하지 않음<br/>실패 이력"]
  V -- 통과 --> L["적재<br/>임시 표 COPY, UPSERT"]
  P["이미 만든 전처리 결과"] --> V
  L --> D[("PostgreSQL")]
  L --> H["pipeline_run, source_file"]
  R -. 공공데이터만 .-> S[("S3 pipeline-raw/market/")]
```

| 코드 | 하는 일 |
|---|---|
| [`market_automation`](../../data/pipelines/market_automation/README.md) | 명령, 수집, 검증, 전체 순서 |
| [`market_preprocessing`](../../data/pipelines/market_preprocessing/README.md) | 전처리(#187). 그대로 쓰고 관세청 API 열만 추가 |
| [`market_loading`](../../data/pipelines/market_loading/README.md) | 적재(#214). 잠금, 재시도, 빈 값 보호를 추가 |
| `infra/pipeline/market` | Docker, 서버 스크립트, 예약 실행 |

## 데이터별 상태

`FULL_AUTO`는 받는 것부터 적재까지 자동이다. `SEMI_AUTO`는 사람이 파일을 받아 넣으면 그 뒤가 자동이다.

| 데이터 | 자동화 | 주기 | 표 | 처음 넣는 행 | 전처리에서 검토 대기 |
|---|---|---|---|---|---|
| 관세청 수출입 `customs` | FULL_AUTO | 매월 18일 05:00 | trade_monthly | 658 | 0 |
| 제조사 등록·GMP `manufacturers` | FULL_AUTO | 매월 5일 05:00 | manufacturer, manufacturer_site, manufacturer_certification | 4,135 / 4,212 / 187 | 2 |
| 제조사 MOQ·조사 `manufacturer_survey` | SEMI_AUTO | 조사할 때 | manufacturer_offer | 124 | 위에 포함 |
| FastMoss 상품 `fastmoss` | SEMI_AUTO | 매월 | product, product_monthly | 736 / 979 | 1,044 |
| FastMoss 리뷰 `fastmoss` | SEMI_AUTO | 매월 | product_review | 7,117 | 3,833 |
| 시장 규모 `market_size` | SEMI_AUTO | 매년 | market_size_yearly | 126 | 0 |
| 시장 가격 | 상품과 함께 | 상품과 같음 | 표 없음. View `v_price_band`가 product_monthly로 계산 | - | 225 |
| 마케팅 캘린더 `marketing_calendar` | SEMI_AUTO | 매월 | marketing_event | 1,805 | 0 |
| 피치 레이더 목업 `radar_mock` | 시연용 | 고정 | mock.radar_scenario, mock.radar_week | 126 / 1,008 | 0 |

위 행은 2026-12-31에 #214로 공용 DB에 들어갔다. 같은 날 관세청과 제조사는 API 값으로 갱신했다. 같은 자료를 다시 실행하면 건너뛴다.

## 출처와 이용 조건

2026-12-31에 공식 페이지에서 확인했다.

| 출처 | 인증 | 한도와 비용 | 제공 주기 | 이용 조건 |
|---|---|---|---|---|
| [관세청 품목별 국가별 수출입실적](https://www.data.go.kr/data/15100475/openapi.do) | 공공데이터포털 인증키 | 무료. 개발계정 10,000회(활용신청 화면에서 다시 확인) | 매월 15일경. 과거 달의 정정·취하도 반영 | 이용허락범위 제한 없음 |
| [식약처 화장품 업체](https://www.data.go.kr/data/15020628/openapi.do) | 같은 키, 활용신청은 따로 | 무료. 10,000회 | 수시 | 이용허락범위 제한 없음 |
| [식약처 화장품 GMP 적합업체](https://www.data.go.kr/data/15111770/openapi.do) | 같은 키, 활용신청은 따로 | 무료. 10,000회 | 수시 | 이용허락범위 제한 없음 |
| [FastMoss API](https://developers.fastmoss.com/api/overview) | API 키 | [호출당 0.01달러부터](https://developers.fastmoss.com/api/pricing). 무료 한도는 확인하지 못함 | - | **확인 필요.** 약관 원문을 읽지 못했다 |
| [KOSIS](https://kosis.kr/openapi/devGuide/devGuide_0201List.do)의 KHISS 통계표 | API 키 | 호출 한도를 확인하지 못함 | 매년 | **확인 필요.** 외부 조사기관(Euromonitor) 자료다 |
| 행사 공식 공지, 제조사 홈페이지 | 없음 | 무료 | 수시 | 사실과 링크만 저장 |

- FastMoss는 돈이 들고 약관을 확인하지 못해 자동 호출을 만들지 않았다. 팀이 정당하게 받은 응답 파일을 넣는다. 결제와 자동 저장 허용이 확인되면 수집기만 추가한다.
- KHISS는 단위와 이용 조건이 정해지지 않아 파일로 넣고 `value_musd`를 비운다.
- 크롤링, 로그인 우회, 비공개 API는 쓰지 않는다.
- 이용 허용 여부는 `data_source.allow_*`에 확인한 사람이 적는다. `allow_display`가 `false`면 적재를 막고, 비어 있으면 경고만 남긴다.

매월 호출 수는 관세청 28회(14개국 × 2회), 제조사 약 334회다.

## DB 매핑

기준은 `web/refdata/migrations`다. 스키마는 바꾸지 않았다. 모든 표에 `source_file_id`(원본), `source_locator`(원본 행), `load_run_id`(적재 실행)가 들어간다.
`*`는 빈 값을 허용하지 않는 열이다. 갱신 방식은 모두 고유 키 UPSERT이고 값이 바뀐 행만 고친다.

### trade_monthly — READY

고유 키: `reporter_country_code, partner_country_code, hs_code, trade_month`. FK: `country`(두 국가 열).

| CSV 열 / API 필드 | 열 | 타입 | 변환 |
|---|---|---|---|
| 국가 / `statCd` | partner_country_code* | char | ISO 2자리. 신고국은 KR |
| HS코드 / `hsCd` | hs_code* | char | 3304991000(기초화장품) |
| 기간 / `year` | trade_month* | date | 그달 1일. 총계 행은 뺀다 |
| 수출·수입 금액 / `expDlr`, `impDlr` | export_usd*, import_usd* | numeric(18,0) | 달러. CSV는 천 달러라 1,000을 곱한다 |
| 수출·수입 중량 / `expWgt`, `impWgt` | export_kg*, import_kg* | numeric(18,3) | kg. CSV는 톤이라 1,000을 곱한다 |
| - | source_unit* | varchar | `thousand_usd_tonne` 또는 `usd_kg` |

HS 3304991000은 기초화장품 전체라 세럼·토너·크림으로 나뉘지 않는다. API로 받은 정확한 값은 반올림된 CSV 값으로 덮어쓰지 않는다.

### market_size_yearly — 원래 값만 READY, 달러 값은 BLOCKED

고유 키: `data_source_id, country_code, stat_year, category_label`. FK: `data_source`, `country`.

| 원본 | 열 | 타입 | 변환 |
|---|---|---|---|
| 국가, 연도, 유형 | country_code*, stat_year*, category_label* | char, int2, varchar | 표준 코드 |
| 값 | value_native* | numeric(18,3) | 바꾸지 않는다 |
| 화면의 단위 | published_unit, unit_status* | varchar | 화면과 값이 맞으면 `screen_match`(99행), 어긋나면 `conflict`(27행) |
| - | value_musd | numeric(18,3) | **비운다.** 단위가 확정된 뒤 채운다 |

### product, product_monthly — READY

고유 키: product는 `platform, external_product_id`, product_monthly는 `product_id, observed_month`. FK: `country`, `product_type`, `product`.

| 원본 | 열 | 타입 | 변환 |
|---|---|---|---|
| 상품 번호, 국가, 제목 | external_product_id*, country_code*, title* | varchar, char, text | |
| 제목 | product_type_code*, type_status* | varchar | serum·toner·cream. 사람이 확인한 `human_verified`는 덮어쓰지 않는다 |
| 상점, 분류, 출시일 | shop_*, platform_category, launch_date | varchar, date | 새 값이 비면 기존 값을 지킨다 |
| 조회 월 | observed_month*, month_basis* | date, varchar | 월을 모르면 넣지 않는다 |
| 표시 가격 | price_low, price_high, currency* | numeric(14,2), char | 현지 통화. 가장 최근 달만 넣고 지난달은 비운다 |
| 판매량 | units_sold* | int4 | |
| 판매금액 | gmv_native, gmv_status* | numeric(18,2), varchar | 통화가 추정이라 `estimated` |

판매가 평균(ASP)은 저장하지 않는다.

### product_review — 확인 후 사용

고유 키: `review_key`(원문이 아닌 해시). FK: `product`. 별점, 날짜, 글자 수, 언어 후보만 넣는다. **본문, 작성자, 리뷰 번호는 넣지 않는다.** 이용 조건은 아직 확인하지 않았다.

### manufacturer, manufacturer_site, manufacturer_certification — READY

| 원본 필드 | 열 | 타입 | 변환 |
|---|---|---|---|
| `BIZRNO` | manufacturer.business_number*(고유 키) | char | 숫자 10자리 |
| `ENTP_NAME` | company_name* | varchar | 가장 최근 등록의 이름 |
| `ENTP_SEQ` + `FACTORY_ADDR` | manufacturer_site.registration_no*, address_sigungu(고유 키) | varchar | 주소는 시군구까지만 |
| `ENTP_PERMIT_DATE`, 받은 날 | permit_date*, last_listed_on* | date | |
| `MAKE_MATERIAL_FLAG` + `BIZRNO` + `MFTR_ADDR` | manufacturer_certification.cert_type*, business_number*, address_sigungu(고유 키) | varchar | |

- FK는 사업자번호로 `manufacturer`를, 등록번호와 주소로 `manufacturer_site`를 찾는다. 이름만 같으면 잇지 않는다.
- GMP의 공식 명세에는 `BIZRNO`가 없지만 2026-12-31 실제 응답으로는 인증이 연결됐다. 나중에 응답에서 빠지면 **인증만 갱신하지 않고** 경고를 남긴다. 등록은 그대로 갱신한다.
- 목록에서 사라진 업체는 지우지 않는다. `last_listed_on`이 최근이 아니면 현재 유효하다고 보지 않는다.

### manufacturer_offer — 있는 값만 READY

고유 키: `listed_company_name, checked_on`. FK: `manufacturer`(사업자번호). `moq_min`은 업체가 공개한 숫자만 넣는다. 124곳 가운데 84곳은 MOQ를 몰라 비워 둔다. 가능 유형(`product_type_codes`)은 사람이 정리하기 전이라 비워 둔다.

### marketing_event — READY

고유 키: `event_key, country_code, platform, event_year, occurrence_no`. FK: `country`. 날짜, 근거 상태, 공식 주소, 확인일을 넣는다. 공식 출처를 확인한 행사는 1,805개 가운데 38개다. 화면에서는 `evidence_status`를 보고 구분한다.

## 적재 순서

`customs → manufacturers → fastmoss 상품 → fastmoss 리뷰 → market_size → marketing_calendar → radar_mock`

리뷰는 상품이, 인증은 등록이 먼저 있어야 한다. 나머지는 서로 상관없다. `country`와 `product_type`은 마이그레이션이 넣은 값을 읽기만 한다. 박소희 담당 표는 필요하지 않다.

## ML 수출 예측과의 연계 (T-07)

저장 규칙은 [수출 예측 계약](integrated-erd/23-export-forecast-contract.md)에 있다. 이 파이프라인은 **실적과 실행 기록만** 제공한다. 입력 해시(`input_sha256`), 예측, `market_indicators` 저장, 재예측 판단은 ML 모듈(임성경)이 한다.

### 정정 처리

관세청은 매월 15일경 신고의 정정과 취하를 과거 달에도 반영한다. 연간 확정치는 다음 해 2월 중순에 나온다.

- 매월 **최근 24개월**을 다시 받는다(28회 호출). ML 입력은 3개월이지만, 2월 실행이 전년 1월까지 닿으려면 13개월이 필요하고 13개월과 24개월의 호출 수가 같다.
- 값이 바뀐 행만 고치고, 그 행의 `load_run_id`만 새 번호가 된다. 그래서 42행의 번호는 서로 다를 수 있다.
- 물어본 기간의 첫 달이 없거나, 한 나라라도 달이 빠지거나, DB에 있던 달이 응답에서 사라지면 넣지 않는다.
- 새 달이 아직 안 나왔으면 경고를 남기고 과거 달의 정정만 넣는다.

### 무엇이 달라졌는지

적재할 때마다 `reports/*.json`의 `load.customs`에 남긴다. 파일 위치는 `pipeline_run.log_uri`에 있고, 서버에서는 `s3://<버킷>/pipeline-raw/market/` 아래에 같은 경로로 올라간다.

| 항목 | 뜻 |
|---|---|
| `load_run_id`, `input_load_run_id` | 이번 적재 번호, 가장 최근에 성공한 적재 번호 |
| `new`, `revised`, `precision`, `unchanged` | 새 행, 정정된 행, 반올림만 풀린 행, 그대로인 행 |
| `revised_rows` | 정정된 국가와 월 |
| `previous_base_month`, `ml_input.base_month` | 적재 전과 후의 기준월 |
| `ml_input.ready` | 14개국 × 3개월이 모두 있고 0보다 큰지 |
| `ml_input.changed`, `ml_input.events` | 최근 3개월의 수출 금액이 바뀌었는지와 이유 |

같은 파일의 `source`에 요청 기간, 원본 파일과 해시, `checks`에 검증 결과가 있다. 원본 파일의 해시는 `source_file.sha256`이고 `input_sha256`과 다른 값이다.

| 상황 | `pipeline_run`(`customs`) | `ml_input.events` | ML이 할 일 |
|---|---|---|---|
| 새 기준월 | `load success` | `new_month` | 새 기준월로 예측 |
| 최근 3개월 정정 | `load success` | `correction` | 해시가 달라지므로 다시 예측 |
| CSV 값이 정확한 API 값으로 바뀜 | `load success` | `precision` | 위와 같음. 관세청의 정정은 아니다 |
| 오래된 달이나 수입·중량만 바뀜 | `load success` | 없음 | 해시가 같아 저장하지 않음 |
| 달라진 것 없음 | `load success` 또는 `load skipped` | 없음 | 위와 같음 |
| 자료 누락, 형식 이상 | `preprocess failed` | - | 이전 입력 그대로 |
| API 오류 | `collect failed` | - | 이전 입력 그대로 |
| 적재 실패 | `load failed` | - | 이전 입력 그대로 |

**최종 판단은 이벤트가 아니라 해시로 한다.** 이벤트는 이유를 설명하는 참고 정보다. 한 번에 여러 달의 실행을 놓쳐도 해시는 틀리지 않는다.

첫 API 적재 때 CSV의 천 달러 반올림이 풀려 **입력 해시가 한 번 바뀐다.** 그 전에 임성경에게 알린다.

### 믿을 수 있는 실행 번호

- `input_load_run_id`는 `dataset_code='customs' AND stage='load' AND status='success'`인 가장 큰 번호다. `failed`, `skipped`, `running`은 쓰지 않는다.
- 자료와 `success` 기록을 한 트랜잭션으로 커밋한다. 실패로 남은 번호를 가진 행은 생기지 않는다.
- dry-run은 번호를 알려 주지 않는다. 모두 되돌리기 때문이다.
- `pipeline.sh status`의 `ml_input`에서 기준월, 42행 여부, 번호를 볼 수 있다.

### S3 경로

| 경로 | 쓰는 쪽 | 내용 |
|---|---|---|
| `pipeline-raw/market/` | 이 파이프라인 | 관세청·식약처 원본, 실행 결과 |
| `forecast-input/`(제안) | ML | `<input_sha256>.csv`, 행별 `load_run_id` 파일 |
| `db-backup/` | DB 백업 | 건드리지 않는다 |

이 파이프라인은 `forecast-input/`을 만들거나 지우지 않는다.

### ML 접속 계정과 S3 권한 (승인 후)

**ML은 이 EC2에서 실행하기로 했다.** 계정은 아직 만들지 않았고, ML 저장 코드가 준비되면 만든다. 계정 이름 `forecaster_app`과 연결 수 2는 제안이다.

1. **CloudShell** — 비밀번호를 만든다. 화면에는 나오지 않는다. 정상: `1`

```bash
aws ssm put-parameter --region ap-northeast-2 --name /fitch/dev/db/FORECASTER_PASSWORD --type SecureString --value "$(openssl rand -hex 32)" --query Version --output text
```

2. **EC2 ServerConnect** — 계정을 만들고 접속을 허용한다. `fitch_forecaster`에는 DB 접속 권한이 없어 함께 준다. 다시 실행해도 된다. 정상: `ACCOUNT_OK`

```bash
sudo bash -c 'set -euo pipefail; export PATH="$PATH:/snap/bin"; P=$(aws ssm get-parameters-by-path --region ap-northeast-2 --path /fitch/dev/db --with-decryption --query "Parameters[?Name==\`/fitch/dev/db/FORECASTER_PASSWORD\`].Value | [0]" --output text); [[ "$P" =~ ^[0-9A-Za-z_-]{32,}$ ]]; printf "SELECT \$\$CREATE ROLE forecaster_app\$\$ WHERE NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = \$\$forecaster_app\$\$) \\\\gexec\nALTER ROLE forecaster_app WITH LOGIN NOSUPERUSER NOCREATEROLE NOCREATEDB PASSWORD \$\$%s\$\$ CONNECTION LIMIT 2;\nGRANT fitch_forecaster TO forecaster_app;\nGRANT CONNECT ON DATABASE fitch TO fitch_forecaster;\n" "$P" | docker exec -i -u postgres fitch-db-db-1 psql -X -q -v ON_ERROR_STOP=1 -d fitch; echo ACCOUNT_OK'
```

3. **S3** — ML을 이 EC2에서 돌리면 IAM을 바꿀 필요가 없다. 서버 역할이 이미 버킷에 쓸 수 있으므로 호스트에서 올린다. 다른 곳에서 돌리면 그곳의 역할에 아래 권한만 준다(IAM 변경이라 승인 필요).

```json
{"Version": "2012-10-17", "Statement": [{"Effect": "Allow", "Action": ["s3:GetObject", "s3:PutObject"], "Resource": "arn:aws:s3:::<버킷>/forecast-input/*"}]}
```

`db.sh passwords`와 `verify`는 이 계정을 모른다. 계속 쓰기로 하면 `db.sh`에 더한다.

## 검증

하나라도 막히면 그 데이터는 넣지 않고 기존 값을 그대로 둔다.

| 검사 | 기준 | 걸리면 |
|---|---|---|
| 전처리 완료, 품질 검사, 결과 파일 해시 | 모두 통과 | 막음 |
| 국가 14개, 유형 3종, 고유 키, 필수 값, 날짜 | 어긋나는 행 0개 | 막음 |
| 관세청 국가·월, 물어본 첫 달, DB에 있던 달 | 빠진 것 0개 | 막음 |
| 관세청 금액 | 달러 정수. DB는 소수를 오류 없이 반올림한다 | 막음 |
| 관세청 같은 달 합계 | 2배 넘게 달라짐 | 막음 |
| 제조사 등록 수, 주소 표기 | 지난 목록의 90% 미만 | 막음 |
| FastMoss 통화, 최근 달 | 한 국가 한 통화, DB보다 오래된 파일 금지 | 막음 |
| 리뷰 | 본문·작성자 열이 있으면 | 막음 |
| 이용 금지로 적힌 출처 | `allow_display = false` | 막음 |
| 이용 조건 미확인, MOQ 없음, 단위 미확정, 정정된 값, 새 달이 아직 없음, 최근 3개월 수출이 0 | - | 경고 |

숫자와 이유는 [`datasets.json`](../../data/pipelines/market_automation/config/datasets.json)에 있다. **2배와 90%는 잠정값**이다. 갱신 기록이 쌓이면 다시 정한다.

## 실행 이력

새 표를 만들지 않고 `pipeline_run`에 단계(`collect`, `preprocess`, `load`)마다 1행을 남긴다. `batch_id`가 같으면 한 번의 실행이다.

- 상태: `running`, `success`, `failed`, `skipped`. 검증에서 막히면 `preprocess failed`다.
- 시작과 실패는 적재 트랜잭션 밖에서 쓴다. 적재를 되돌려도 `failed`가 남는다. `success`는 자료와 함께 커밋한다.
- 강제 종료로 남은 `running`은 다음 실행이 `failed`로 바꾼다.
- INSERT와 UPDATE 건수는 표에 열이 없어 작업 폴더의 `reports/*.json`과 로그에 남긴다. 실패한 실행도 남기고, 파일 위치는 `log_uri`에 적는다.
- 로그에는 인증키, 비밀번호, 행 내용을 쓰지 않는다.

## 박소희 파이프라인과 함께 실행할 때

- 서로의 업무 표에 쓰지 않는다. 함께 쓰는 표는 `data_source`, `source_file`, `pipeline_run`뿐이다.
- 번호는 DB가 만든다. `data_source`는 `source_code`로, 원본은 출처와 해시로 찾는다. `source_code`는 서로 겹치지 않는다.
- 같은 데이터를 두 번 동시에 실행하면 나중 것이 바로 끝난다(advisory lock). 다른 데이터는 함께 돌 수 있다.
- 잠금을 30초 넘게 기다리거나 교착이 나면 되돌리고 최대 3번 시도한다.
- `loader_app`은 연결이 모두 5개다. 이 파이프라인은 1개만 쓴다.
- 03:30은 DB 백업, 05:00은 이 파이프라인이다. 박소희 파이프라인을 예약할 때는 매월 5일과 18일 05:00~06:00을 피한다. 그쪽 예약 시간은 아직 정해지지 않았다.

## 서버에 배포하기

2026-12-31에 이 순서로 배포했다. 서버를 새로 만들 때만 승인을 받고 다시 쓴다.

`fitch-dev` 스택의 `ServerConnect` 창에서 실행한다. 앱(`/opt/fitch`)과 DB(`/opt/fitch-db`)는 바꾸지 않는다. IAM, 보안 그룹, CloudFormation도 바꾸지 않는다.

### 0. 인증키 준비

공공데이터포털에서 위의 세 API를 활용신청한다. 그다음 CloudShell에서 키를 저장한다. 입력한 키는 화면에 나오지 않는다. 키를 새로 만드는 것이라 `--overwrite`를 쓰지 않는다.

```bash
read -rsp "인증키: " K; echo; umask 077; F=$(mktemp); printf '%s' "$K" > "$F"; unset K
aws ssm put-parameter --region ap-northeast-2 --name /fitch/dev/pipeline/DATA_GO_KR_SERVICE_KEY --type SecureString --value "file://$F" --query Version --output text; rm -f "$F"
```

정상: `1`

### 1. 백업과 상태 확인

```bash
sudo bash /opt/fitch-db/infra/db/db.sh backup
sudo bash /opt/fitch-db/infra/db/db.sh report
```

정상: `백업 완료`, `fitch-db OK`. **아니면 멈춘다.**

### 2. 코드와 이미지

`<커밋>`은 `dev2`에 병합된 커밋이다.

```bash
sudo bash -c 'set -e; git clone --quiet --no-checkout https://github.com/SKNETWORKS-FAMILY-AICAMP/SKN36-FINAL-1TEAM.git /opt/fitch-pipeline; cd /opt/fitch-pipeline; git checkout --quiet --detach <커밋>; git log -1 --format="%H %s"'
sudo bash /opt/fitch-pipeline/infra/pipeline/market/pipeline.sh build
sudo bash /opt/fitch-pipeline/infra/pipeline/market/pipeline.sh status
```

정상: 커밋 번호, `이미지를 만들었습니다.`, 데이터 6줄. `last_success`가 비어 있으면 [처음 넣기](#처음-넣기)를 먼저 한다.

### 3. 적은 양부터 넣기

```bash
P=/opt/fitch-pipeline/infra/pipeline/market/pipeline.sh
sudo bash $P run --dataset customs --dry-run
sudo bash $P run --dataset customs
sudo bash $P run --dataset manufacturers --dry-run
sudo bash $P run --dataset manufacturers
```

한 줄씩 실행하고 결과를 본다.

- 정상: dry-run은 `"status": "DRY_RUN"`, 실제 실행은 `"status": "SUCCESS"`다. 관세청은 14개국 24개월이라 336행을 읽는다. 첫 적재에서는 `precision`이 많고 `revised`는 적어야 한다. `revised`가 많으면 단위나 품목을 먼저 확인한다.
- `[WARNING]`은 적재를 막지 않는다. 내용을 읽고 넘어간다.
- `BLOCKED`나 `FAILED`가 나오면 **멈춘다.** 넣지 않은 상태다.
- 제조사 dry-run에서 `BIZRNO 없음`이 나오면 인증은 갱신되지 않는다.

관세청 전체 기간을 API 값으로 바꾸려면 `run --dataset customs --from 2023-01`을 쓴다(56회 호출).

### 4. 확인

```bash
sudo bash $P status
sudo bash /opt/fitch-db/infra/db/db.sh verify
sudo bash $P upload
curl -s -o /dev/null -w '%{http_code}\n' https://d25bz4ans6ntnr.cloudfront.net/
```

정상: `last_run`이 `load success`, `stale`이 `false`, `올렸습니다.`, `200`. 서버 안에서 `http://127.0.0.1/`로 열면 `403`이 정상이다. CloudFront를 거치지 않은 요청을 막기 때문이다.

### 5. 예약 실행 켜기

앞의 단계가 모두 정상일 때만 켠다.

```bash
sudo cp /opt/fitch-pipeline/infra/pipeline/market/systemd/* /etc/systemd/system/
sudo systemctl daemon-reload
sudo systemctl enable --now fitch-market-customs.timer fitch-market-manufacturers.timer
systemctl list-timers 'fitch-market*'
```

정상: 두 타이머의 다음 시각이 나온다. 서버가 UTC면 전날 20:00으로 보인다. 예약과 같은 방식으로 한 번 확인하려면 `sudo systemctl start fitch-market@customs.service`를 쓴다.

## 처음 넣기

공용 DB에는 이미 들어 있다. DB를 새로 만들었을 때만 쓴다. [팀원 접속](ec2-postgresql.md#팀원-접속)의 SSM 터널을 켜고 `DATABASE_URL`을 [데이터 적재](ec2-postgresql.md#데이터-적재)대로 둔 뒤, PC의 저장소 루트에서 실행한다.

```powershell
python -m data.pipelines.market_automation initial-load --dataset all --data-root <전처리 결과 폴더> --work-dir <저장소 밖 폴더> --dry-run
```

문제가 없으면 `--dry-run`을 빼고 다시 실행한다. 이미 넣은 자료는 `SKIPPED`다.

## 파일을 받아 갱신하기

같은 방법으로 접속하고 PC에서 실행한다. 이용 조건을 확인하기 전에는 FastMoss와 시장 규모 원본을 S3나 서버에 올리지 않는다.

```powershell
python -m data.pipelines.market_automation run --dataset fastmoss --input <상품 폴더> --review-root <리뷰 폴더> --work-dir <저장소 밖 폴더> --dry-run
```

상품은 **DB에 있는 가장 최근 달의 파일까지** 함께 넣는다. 다른 데이터의 명령은 [README](../../data/pipelines/market_automation/README.md)에 있다.

## 운영

| 상황 | 할 일 |
|---|---|
| 상태 보기 | `pipeline.sh status`. `stale: true`면 자료가 늦은 것이다 |
| 로그 | `journalctl -u fitch-market@customs.service` 또는 CloudWatch `/fitch/dev`의 `market-pipeline` |
| 수집 실패(종료 코드 1) | 1시간 뒤 자동으로 다시 한다(하루 3번까지). 받은 응답은 다시 부르지 않는다 |
| `BLOCKED`(종료 코드 2) | 자동으로 다시 하지 않는다. 이유를 확인하고 `run`을 직접 실행한다 |
| 받은 원본 다시 처리 | `run --dataset customs --input /work/raw/customs/<폴더>` |
| 특정 기간 다시 받기 | `run --dataset customs --from 2026-01 --to 2026-06` |
| 오늘 받은 원본이 잘못됨 | `run --dataset customs --refresh` |
| 서버가 꺼져 예약을 놓침 | 켜진 뒤 한 번 실행된다 |
| S3 업로드 실패 | 적재 결과는 그대로다. 원인을 고치고 `pipeline.sh upload` |

원본은 `/var/lib/fitch-pipeline/market`에 90일 두고, S3에 올린 뒤에만 지운다. S3의 원본은 자동으로 지우지 않는다.

실패를 메일로 알리는 기능은 없다. 매월 6일과 19일에 `status`를 본다.

## 되돌리기

- **실행 중 실패:** 그 데이터 전체가 자동으로 취소된다.
- **예약 끄기:** `sudo systemctl disable --now fitch-market-customs.timer fitch-market-manufacturers.timer`. 앱과 DB는 그대로다.
- **코드 되돌리기:** `/opt/fitch-pipeline`에서 이전 커밋을 checkout하고 `build`를 다시 실행한다.
- **잘못된 값이 들어감:** 예약을 끄고 `pipeline_run`에서 실행 번호를 찾는다. 바뀐 행은 `load_run_id`가 그 번호다. 올바른 원본을 다시 넣는 것이 먼저다. 안 되면 백업을 임시 DB에 복원해 그 행만 관리자가 되돌린다. 전체 복구는 다른 사람의 자료도 되돌리므로 [실제 복구](ec2-postgresql.md#실제-복구)를 팀과 정한 뒤 한다.
- **주의:** API로 바뀐 관세청 값은 예전 CSV를 다시 넣어도 돌아가지 않는다.

## 비용

공공데이터 API는 무료다. 새 EC2, RDS, 상시 실행 서버는 없다. 늘어나는 것은 S3 보관과 로그뿐이고 월 0.1달러 미만으로 본다. 원본이 한 달 100MB라도 1년에 1.2GB이고, GB당 월 0.025달러로 계산하면 월 0.03달러다. 실제 청구액은 확인하지 않았다.

컨테이너는 메모리 768MB, CPU 0.5개로 제한하고 끝나면 사라진다.

## 검증 결과 (2026-12-31, 로컬)

| 항목 | 결과 |
|---|---|
| 실제 전처리 결과를 빈 DB에 적재 | PASS. 건수가 위 표와 같음 |
| #214 코드로 넣은 DB에 새 코드로 다시 실행 | PASS. 7종 모두 건너뜀 |
| 원본 파일부터 끝까지(6개 데이터) | PASS |
| 반복, 정정, 급변, 되돌리기, 제약 위반, 동시 실행, 교착, 강제 종료, 접속 끊김 | PASS |
| API 시간 초과, 429, 5xx, 키 없음, 형식 변경, 빈 응답, 이어받기 | PASS(가짜 응답) |
| 서버와 같은 제한의 컨테이너에서 dry-run | PASS. 최대 메모리는 제조사 75MB, FastMoss 160MB. 시간은 7초, 40초 |
| 서버 스크립트, S3 업로드 성공·실패 | PASS(가짜 AWS) |
| systemd 파일 문법, 다음 실행 시각 | PASS |
| `0007`까지 적용한 DB에서 전체 시험, `refdata` 시험 30개 | PASS |
| 실제 CSV 자료의 ML 입력 해시가 계약 문서의 값과 같음 | PASS |
| 새 달, 정정, 반올림 해소, 변경 없음, 누락, API 오류, 적재 실패의 구분 | PASS(가짜 응답) |
| 예측 역할로 입력 읽기, 42행 저장, 정정 뒤 재예측, 최신 묶음 조회 | PASS(로컬 DB, 시험값) |
| ML 계정 만들기 명령 | PASS(로컬 DB). 서버에서는 NOT RUN |
| 박소희 적재 코드와 동시 실행 | NOT RUN. 공통 표에 동시에 쓰는 시험만 함 |

## 서버 결과 (2026-12-31)

설치한 커밋은 `8757907`(PR #225 병합)이다.

| 항목 | 결과 |
|---|---|
| 관세청 API | PASS. 28회 호출, 14개국 24개월(2024-12~2026-11) 336행 |
| 관세청 적재 | PASS. `load_run_id` 19. 336행 모두 반올림만 풀렸고 정정은 0건 |
| ML 입력 | PASS. 기준월 2026-11, 42행, `ready: true`, `input_load_run_id` 19 |
| 제조사 API | PASS. 333회 호출, 업체 33,100행과 GMP 194행 |
| 제조사 적재 | PASS. `load_run_id` 23. 정상 4,401행, 추가 44행, 수정 4,383행(대부분 확인일 갱신) |
| DB 구조와 권한(`db.sh verify`) | PASS. 다른 항목 없음 |
| S3에 원본 올리기 | PASS |
| 웹 서비스(CloudFront 주소) | PASS. 200 |
| 예약과 같은 방식으로 관세청 실행 | PASS. `Result=success` |
| 예약 켜기 | PASS. 다음 실행은 제조사 2027-01-05, 관세청 2027-01-18 05:00 KST |
| 예약 시각에 저절로 실행, CloudWatch 로그 확인 | NOT RUN |

## 남은 일

| 항목 | 필요한 것 |
|---|---|
| 첫 예약 실행 확인 | 2027-01-05 제조사, 2027-01-18 관세청 뒤에 `pipeline.sh status`와 로그 확인 |
| 공공데이터 이용 조건 기록 | `data_source`의 관세청·식약처 3개 출처에 확인한 사람이 기록. 그전에는 실행할 때마다 경고가 나온다 |
| ML 연결 | ML 저장 코드와 실행 방법이 병합된 뒤 계정을 만들고 예약 |
| FastMoss 이용 조건, 유료 이용 | 약관 원문이나 답변, 결제 여부 결정 |
| KHISS 단위와 이용 조건 | 한국보건산업진흥원 답변 |
| 2배, 90% 기준 | 몇 달의 갱신 기록 |
| 실패 알림 | CloudWatch 알람 추가 여부(AWS 변경이라 승인 필요) |
