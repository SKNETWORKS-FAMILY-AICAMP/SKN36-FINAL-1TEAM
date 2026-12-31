# 시장·상품·제조사·행사·목업 적재

[시장 전처리 결과](../market_preprocessing/README.md)를 통합 ERD v5의 PostgreSQL 표에 넣는다. 임시 표 `COPY`, UPSERT, 잠금,
실행 이력은 이 폴더의 `db.py`가 맡는다. 새 자료를 받아 검증까지 하려면 [수집·검증·적재](../market_automation/README.md)를 쓴다.

## 실행

저장소 루트에서 실행한다. [마이그레이션](../../../web/refdata/README.md)이 먼저 적용돼 있어야 한다. 공용 DB에 접속하는 방법은
[EC2 공용 PostgreSQL](../../../docs/architecture/ec2-postgresql.md)에 있다.

```powershell
pip install "psycopg[binary]>=3.2,<4"
```

```powershell
$env:DATABASE_URL = "postgresql://<사용자>:<비밀번호>@<호스트>:<포트>/<DB>"
```

```powershell
python -m data.pipelines.market_loading.run_load --data-root <전처리 결과 폴더>
```

`--data-root`는 전처리가 만든 `inventory.json`, `datasets/`, `mock_datasets/`가 있는 폴더다. 원본 파일은 없어도 된다.
접속 계정은 적재용 `loader_app`(`fitch_loader` 역할)을 쓴다. `--only customs manufacturers`처럼 골라 넣을 수 있다.
`fastmoss_reviews`는 `fastmoss_products`가 먼저 들어 있어야 한다.

## 넣는 표

| 데이터 | 표 | 행 |
|---|---|---|
| `customs` | trade_monthly | 658 |
| `market_size` | market_size_yearly | 126 |
| `fastmoss_products` | product / product_monthly | 736 / 979 |
| `fastmoss_reviews` | product_review | 7,117 |
| `manufacturers` | manufacturer / manufacturer_site / manufacturer_certification / manufacturer_offer | 4,135 / 4,212 / 187 / 124 |
| `marketing_calendar` | marketing_event | 1,805 |
| `radar_mock` | mock.radar_scenario / mock.radar_week | 126 / 1,008 |
| 공통 | data_source / source_file | 13 / 551 |

2026-12-31에 로컬 pgvector PostgreSQL 17에서 `loader_app` 계정으로 넣어 확인한 건수다. 같은 날 공용 DB에도 넣었고 적재 건수가 같았다.

## 동작

- 데이터 1종이 한 트랜잭션이다. 실패하면 그 데이터만 되돌리고 `pipeline_run`에 `failed`를 남긴다.
- 직전에 성공한 것과 입력 파일이 같으면 건너뛴다. 값이 바뀐 행만 고친다.
- 같은 데이터를 동시에 두 번 실행하면 나중 것은 바로 끝난다. 교착이나 잠금 대기로 실패하면 최대 3번 시도한다.
- 관세청은 CSV(천 달러·톤)와 API(달러·kg)를 모두 받는다. API로 받은 값은 반올림된 CSV 값으로 덮어쓰지 않는다.
- 사람이 확인한 제품 유형(`human_verified`)은 덮어쓰지 않는다. 상점과 출시일은 새 값이 비면 기존 값을 지킨다.
- 원본 파일의 내용이 바뀌면 `source_file`에 새 행으로 남긴다(`source_key`는 파일 번호와 해시 앞 12자).
- 지난달 상품의 가격은 그달 가격이 아니라서 비운다. 한 번 넣은 가격은 나중에 빈 값으로 덮어쓰지 않는다.
- 리뷰는 조건부 사용 판정을 받은 것만 넣고 본문은 넣지 않는다. 판정이 취소되면 지운다.
- 시장 규모는 단위가 확정되지 않아 `value_musd`를 비운다. 주요국 표 27행은 `conflict`, 유형별 표 99행은 `screen_match`다.
- 조사 자료의 사업자번호가 이름만으로 찾은 것이면 등록된 제조사와 잇지 않는다.
- 이용 허용 여부(`allow_*`)는 확인 전이라 비운다. DB에서 채운 값은 다시 적재해도 바뀌지 않는다.
- 목업은 `mock` 스키마에만 넣고, 새 파일을 받으면 전체를 바꾼다. 화면 표시만 허용하고 학습과 RAG는 막는다.

## 아직 없는 것

- 제조사의 제품 유형(`product_type_codes`). 가능 제형 원문을 사람이 정리해야 한다
- 전처리 결과에서 사라진 상품·제조사·행사를 지우는 처리(지금은 남긴다)
- 매월 자동 실행. 코드는 있고 [서버에 켜는 일](../../../docs/architecture/market-data-pipeline.md)이 남았다

## 테스트

```powershell
python -m pytest data/pipelines/market_loading/tests -q
```
