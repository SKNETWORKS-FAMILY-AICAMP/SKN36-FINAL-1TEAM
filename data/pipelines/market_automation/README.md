# 시장 데이터 수집·검증·적재

수집, [전처리](../market_preprocessing/README.md), 검증, [적재](../market_loading/README.md)를 한 명령으로 실행한다.
구조, DB 매핑, 서버 배포는 [파이프라인 문서](../../../docs/architecture/market-data-pipeline.md)에 있다.

## 준비

Python 3.12와 psycopg만 있으면 된다. 저장소 루트에서 실행한다.

```powershell
pip install "psycopg[binary]>=3.2,<4"
```

| 환경변수 | 뜻 |
|---|---|
| `DATABASE_URL` | 적재 계정 `loader_app`의 접속 주소 |
| `DATA_GO_KR_SERVICE_KEY` | 공공데이터포털 인증키. 자동 수집에만 필요 |
| `FITCH_PIPELINE_DIR` | 원본과 결과를 둘 폴더. `--work-dir`로도 줄 수 있다. 저장소 밖이어야 한다 |
| `FITCH_CODE_VERSION` | 이력에 남길 커밋. 서버에서는 `pipeline.sh`가 넣는다. 없으면 비워 둔다 |

## 명령

앞에 `python -m data.pipelines.market_automation`을 붙인다.

| 할 일 | 명령 |
|---|---|
| 관세청 최근 24개월(새 달과 정정) | `run --dataset customs` |
| 관세청 기간 지정 | `run --dataset customs --from 2026-01 --to 2026-06` |
| 오늘 받은 원본이 있어도 다시 받기 | `run --dataset customs --refresh` |
| 제조사 새 자료 | `run --dataset manufacturers` |
| 자동 수집하는 것 모두 | `run --dataset all` |
| 받은 원본으로 다시 처리 | `run --dataset customs --input <raw 폴더>` |
| FastMoss 파일 | `run --dataset fastmoss --input <상품 폴더> --review-root <리뷰 폴더>` |
| 시장 규모 파일 | `run --dataset market_size --input <폴더> --unit-evidence <단위 근거>` |
| 행사 파일 | `run --dataset marketing_calendar --calendar-input <파일> --calendar-evidence <공식 확인 자료>` |
| 제조사 조사 파일 | `run --dataset manufacturer_survey --input <폴더>` |
| 이미 만든 전처리 결과 | `initial-load --dataset all --data-root <결과 폴더>` |
| 마지막 실행과 최신성 | `status` |

- `--dry-run`: DB에 넣어 보고 모두 되돌린다. 행과 이력은 남지 않는다. DB 접속이 필요하고, 자동 번호가 건너뛸 수 있다. API는 실제로 부르고 원본도 저장한다.
- `--validate-only`: 검증까지만 한다. `DATABASE_URL`이 없으면 기존 값과의 비교를 `NOT_RUN`으로 남긴다.

종료 코드는 0 성공, 1 다시 하면 될 수 있는 실패, 2 사람이 확인해야 하는 실패다.

## 작업 폴더

| 폴더 | 내용 |
|---|---|
| `raw/<데이터>/<날짜>/` | API 응답 그대로, 전처리가 읽는 CSV, `collection.json`(요청 조건, 시각, 해시) |
| `runs/` | 전처리 결과 |
| `reports/` | 실행마다 1개(실패 포함). 건수, 검증 결과, 넣은 행과 고친 행. 관세청은 [ML 입력이 바뀌었는지](../../../docs/architecture/market-data-pipeline.md#ml-수출-예측과의-연계-t-07)도 남긴다 |

수집이 중간에 끊기면 같은 날 다시 실행할 때 남은 것만 받는다.

## 설정

[`config/datasets.json`](config/datasets.json)에 자동화 수준, 호출 한도, 검증 기준과 그 이유가 있다. 기준을 바꾸면 이유도 함께 고친다.

## 테스트

```powershell
python -m pytest data/pipelines/market_automation data/pipelines/market_loading data/pipelines/market_preprocessing -q
```

PostgreSQL 시험은 `FITCH_TEST_DATABASE_URL`이 있을 때만 돈다. 표를 비우므로 **로컬의 시험용 DB만** 쓴다. 실제 API는 부르지 않는다. `FITCH_PREPROCESSING_TEST_RUN`에 전처리 결과 폴더를 주면 실제 자료의 ML 입력 해시도 확인한다.
