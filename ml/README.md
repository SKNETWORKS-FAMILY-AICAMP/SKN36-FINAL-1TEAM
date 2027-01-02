# 수출 예측 ML (T-07)

관세청 HS 3304991000(기초화장용 제품류) 국가별 월 수출액으로 **1·2·3개월 뒤 수출액**을 예측한다.
담당: 임성경. 서비스 방식은 국가별 최근 3개월 평균(MA3)이다.

**이전 범위(#220):** 기존 dev에서 만든 CSV 기반 실험·예측 코드와 테스트를 dev2로 옮긴 것이다.
dev2 DB(`trade_monthly`) 입력은 DB에 쓰지 않는 시험 실행까지 만들었다(#227, [DB 입력 시험 실행](#db-입력-시험-실행-227)). 예측 저장은 #230에서 만들어 2027-01-02 첫 42행을 저장했다. 화면 연결은 후속 작업이다.
작업 과정 기록(WORKLOG)은 이번 이전 범위 밖이며 별도로 정리한다.

Python 의존성은 저장소 루트의 [pyproject.toml](../pyproject.toml)과 [uv.lock](../uv.lock)에서 관리한다.

## 준비

1. 데이터 파일을 `ml/data/`에 둔다 (깃에 올라가지 않는다). 데이터는 저장소에 없고 별도로 제공받는다(기존 작업 환경에서는 `FITCH_ML_데이터.zip`을 `ml/data/fitch_ml_data/`에 풀어 사용했다).
   - 파일: `customs_3304991000_2023-2026_14countries.csv` (14개국 × 47개월 = 658행, 2023-01~2026-11)
   - 출처: 수집 데이터 통합본 HTML의 "CSV ↓" 버튼 (2026-12-17 기준)
   - 단위: 수출금액 천 달러
2. 저장소 루트에서 의존성을 설치한다: `uv sync --frozen --python 3.12 --group dev` (이전 검사에 사용한 명령)

아래 예측 명령은 `ml/`에서 실행한다. uv는 상위 폴더의 프로젝트 설정을 사용한다. 테스트·Ruff 검사는 저장소 루트에서 실행한다([테스트](#테스트)).

## 실행 (1단계: 점검 · 탐색 분석 · 학습 표 · 기준선)

```bash
uv run python -m export_forecast.run --data data/fitch_ml_data/원본데이터/관세청/customs_3304991000_2023-2026_14countries.csv
```

- 기본 열 이름은 14개국 파일 기준(`iso3` / `기간` / `수출금액_천달러`)이다. 다른 파일이면 `--country-col`, `--month-col`, `--value-col`로 넘긴다.
- 월은 `2023-01`, `2023.01`, `2023/01`, `202301` 모두 읽는다. 숫자 안의 쉼표와 `총계` 행은 자동으로 처리한다.

결과는 `outputs/`에 저장된다 (깃 제외).

| 파일 | 내용 |
|---|---|
| `eda/exports_by_country.png` | 국가별 월 수출액 (알려진 이상값은 빨간 점) |
| `eda/country_share.*` | 국가별 비중 |
| `eda/growth_by_country.csv` | 국가별 월 로그 증가율 평균·표준편차 (출렁임) |
| `eda/seasonality.*` | 달별 평균 로그 증가율 |
| `training_table.csv` | 학습 표 (476행) |
| `baseline_scores.csv` | 기준선 3개의 WAPE·MAE·MAPE (롤링 검증 구간) |
| `baseline_wape_by_country.csv` | 기준선 × 국가별 WAPE |
| `run_record.json` | 실험 기록: 데이터 파일 해시, 기간, 분할, 결과 |

## 실행 (2단계: Ridge · LightGBM 비교)

```bash
uv run python -m export_forecast.run_models --data data/fitch_ml_data/원본데이터/관세청/customs_3304991000_2023-2026_14countries.csv
```

기준선 3개 + Ridge(alpha 0.1·1·10·100) + LightGBM(잎 7·15)을 같은 롤링 검증으로 비교한다.
결과는 `outputs/models/` (예측, 전체·국가별 WAPE, LightGBM 특징 중요도, 실행 기록).

## 실행 (3단계: 예측 기간 1~3개월 테스트 · 재학습 · 미래 예측)

```bash
# 개발 구간 재현 확인만 (테스트 구간은 보지 않음)
uv run python -m export_forecast.run_final --data <CSV> --dev-only
# 테스트 1회 + 재학습 + 예측 (2026-12-19에 1회 실행함. 다시 돌리지 않는다)
uv run python -m export_forecast.run_final --data <CSV>
# 테스트 뒤 단계에서 실패했을 때만: 저장된 테스트 예측으로 이어서
uv run python -m export_forecast.run_final --data <CSV> --resume
```

- 테스트 전에 `settings.json`(데이터 해시, 기간, 채택 규칙)을 먼저 쓴다. 이 파일이 있으면 테스트는 다시 돌지 않는다. 출력 폴더를 바꿔 다시 돌리는 것도 금지한다.
- 결과는 `outputs/final/`: `test_scores.csv`(기간 × 방법별 WAPE·MAE·MAPE·bias), `test_wape_by_country.csv`, `test_wape_by_month.csv`, `test_predictions.csv`, `forecast_tl07.csv`(예전 TL-07 7열 형식), `forecast_detail.csv`(+ `horizon`, `origin_month`), `run_record.json`
- `forecast_tl07.csv`의 7열은 예전 dev 기준 전달 형식이다. dev2의 예측 저장 계약과 같다고 보지 않는다.
- 결과 요약: 테스트 구간에서 Ridge가 1~3개월 모두 3개월 평균에 져서 **3개월 평균으로 서비스**한다. 이 테스트 결과로 서비스 방식을 골랐으므로 이 점수는 선택 뒤의 독립 평가가 아니다.

## 실행 (4단계: 후보 모델 비교 · 과거 데이터 확장)

```bash
# 2018~2022 연도별 파일을 기존 14개국 파일에 붙이기 (원본은 그대로, 합본은 가공데이터에)
uv run python -m export_forecast.merge_history \
  --base data/fitch_ml_data/원본데이터/관세청/customs_3304991000_2023-2026_14countries.csv \
  --yearly-dir data/fitch_ml_data/원본데이터/관세청 --years 2018 2019 2020 2021 2022 \
  --out data/fitch_ml_data/가공데이터/관세청/customs_3304991000_2018-2026_14countries.csv

# 후보 비교 (Ridge · CatBoost · Theta [+ LightGBM] vs 기준선 3개, 개발 구간만)
uv run python -m export_forecast.run_compare --data <CSV> --first-month 2018-01 \
  --candidates ridge_a1 catboost_d4 theta lgbm_l15 --experiment <이름> --out outputs/<폴더>
```

- 후보·규칙은 실행 전에 `settings.json`에 쓰고, 같은 폴더로 다시 돌리면 거부한다.
- 채택 규칙: 가장 좋은 기준선보다 WAPE 1%p 이상 낮고 앞·뒤 6개월 모두 우세하면 **잠정 후보**. 서비스는 바꾸지 않고 새 실적으로 확인한다.
- 2018~2022 자료는 기존 작업 환경의 `data/fetch_customs_2018_2022.py`(공공데이터포털 API, 인증키는 환경변수 `CUSTOMS_KEY`)로 받았다. 이 스크립트는 `data/` 아래라 깃에 없고, 이번 이전에도 포함하지 않았다.

## 실행 (5단계: 계절·성장 기준선 · 예측 구간)

```bash
# seas_ma3 · yoy_growth vs 3개월 평균 (2026-12-19에 1회 실행함, outputs/seasonal)
uv run python -m export_forecast.run_seasonal --data <2018~2026 합본 CSV> --out outputs/<폴더>
```

- 규칙(14개국·미국 제외 WAPE 모두 MA3보다 1%p 넘게 나쁘지 않으면 채택)은 실행 전에 `settings.json`에 쓴다. 다시 돌리면 거부한다.
- 고른 방식의 개발 구간 상대오차 10·90% 분위수로 80% 예측 구간을 만들고, 기준월 예측을 확장 TL-07 제안 파일(`forecast_tl07_extended.csv`)로 저장한다. 기존 7열 파일은 건드리지 않는다.
- 이 범위는 과거 개발 구간 오차로 만든 실험 결과이며 미래 포함률은 검증하지 않았다. dev2 예측 저장에서는 상한·하한을 비워 두는(NULL) 안으로 지인님과 맞추는 중이다(#219).
- 2026-06~11은 결정을 저장한 뒤 참고로만 채점한다.

## 실행 (6단계: 추세를 뺀 계절 지수 후보 A·B·C)

```bash
# seas_cma · seas_half · seas_shape vs 3개월 평균 (2026-12-19에 1회 실행함, outputs/seasonal_v2)
uv run python -m export_forecast.run_seasonal_v2 --data <2018~2026 합본 CSV> --out outputs/<폴더>
```

- 계절 지수 = 그 달 ÷ 중심 2x12 이동평균(기준월 6개월 전까지). 규칙·순서·보호 장치는 5단계와 같다.

## 실행 (7~8단계: 미국 혼합 후보 · 나라별 예측 범위)

```bash
uv run python -m export_forecast.run_hybrid --data <2018~2026 합본 CSV>     # 미국 혼합 후보
uv run python -m export_forecast.run_intervals --data <2018~2026 합본 CSV>  # 나라별 예측 범위
```

## 매달: 새 실적 확인

```bash
# 새 달 자료로 합본을 갱신한 뒤, 실적을 보기 전에 새 기준월 예측을 동결
uv run python -m export_forecast.track freeze --data <합본 CSV>
# 지난 예측을 채점 (판정 근거만 출력, 교체는 사람이 결정)
uv run python -m export_forecast.track score --data <합본 CSV>
```

- 동결 파일·판정 규칙(`outputs/tracking/rules.json`)은 다시 쓰지 않는다. 기준월은 14개국이 모두 있는 마지막 달.
- 채점 전에 동결 폴더의 해시(`manifest.json`)를 검사하고, 실적을 본 뒤 만든 예측·입력 자료가 다른 예측은 뺀다. 해시 목록이 없는 옛 폴더는 `track seal`로 먼저 봉인한다.
- 새 방법은 기존 파일을 두고 추가 등록으로 동결한다. v2: 미국 혼합 `hybrid_usa_cma`, v3: 가중 이동평균 `wma_3` = 0.5·y[o] + 0.3·y[o-1] + 0.2·y[o-2]. 기본 `--registry all`이 v1과 추가 등록을 함께 동결한다. 이미 동결한 기준월에 새 등록만 더할 때는 `--registry v3`처럼 그 버전만 지정한다.

## DB 입력 시험 실행 (#227)

dev2 DB의 `trade_monthly`에서 MA3 입력 42행(14개국 × 최근 3개월)을 읽어 검사하고, 저장 계약(#219, #223)에 맞춘 저장 예정 값을 파일로만 만든다. **DB에는 쓰지 않는다.** 실제 저장은 아래 「DB 저장 (#230)」이 이 결과 폴더를 받아 한다.

```bash
# ml/에서. 공용 DB에서 읽기: psycopg가 있는 backend 그룹 필요.
# 접속은 SSM 포트 전달 + PG* 환경변수(조회 전용 계정). 비밀번호는 환경변수로만 두고 쓴 뒤 지운다.
uv run --group backend python -m export_forecast.run_db_forecast --out outputs/db_forecast/<이름>
# DB 없이, 조회 계정으로 \copy 해 둔 스냅샷 파일로 (backend 그룹 불필요)
uv run python -m export_forecast.run_db_forecast --out outputs/db_forecast/<이름> \
  --snapshot-trade <trade_monthly CSV> --snapshot-runs <load_runs CSV>
```

- 결과 폴더가 이미 있으면 멈춘다. 인자(`--batch-id`는 소문자 UUID, `--attempt` ≥ 1)는 폴더를 만들기 전에 검사한다.
- 결과: `<input_sha256>.csv`(해시 원문), `<input_sha256>.<batch_id>.sources.csv`(행별 적재 번호), `forecast_rows.csv`(`market_indicators` 저장 예정 42행, 달러 정수), `planned_run.json`(`pipeline_run` 저장 예정 값), `run_record.json`(`dry_run=true`, `db_written=false`, 실행한 코드 파일 SHA256).
- 입력이 계약과 하나라도 다르면(국가·달 누락, 최신 달 일부만 있음, 정수 달러 아님 등) 이전 달로 물러나지 않고 멈춘다. 실패도 `run_record.json`에 남기되, 접속 오류는 메시지 없이 종류만 남긴다.
- 스냅샷 모드는 판매 국가 목록을 DB 대신 파일에 있는 국가로 쓴다.

## DB 저장 (#230)

시험 실행 폴더를 받아 **입력 파일 2개를 S3 `forecast-input/`에 먼저 저장**하고, 확인된 뒤에만 `pipeline_run` 1행 + `market_indicators` 42행을 저장한다(계약 「저장 순서」).

```bash
# ml/에서. boto3 · psycopg · pandas만 든 forecast-write 그룹. AWS 자격 증명은 기본 체인(키를 코드·.env에 넣지 않음)
uv run --group forecast-write python -m export_forecast.write_forecast \
  --from outputs/db_forecast/<시험 실행 폴더> --bucket <버킷> [--attempt N]
```

- 저장할 파일은 바꾸지 않고 폴더 파일의 바이트를 그대로 올린다. 저장 전에 입력 파일로 MA3를 검증용으로 다시 계산해 42행과 정확히 비교한다.
- S3: 조건부 업로드(덮어쓰기 금지). 이미 있으면 내용 비교(같으면 통과, 다르면 멈춤), 올린 뒤에도 내려받아 확인. 삭제 없음. **S3에서 확인되지 않으면 DB 저장으로 진행하지 않는다.**
- 기록: 폴더 안 `write_<UTC 시각>_a<attempt>.json`(실행마다 새 파일). `db_written`은 `inserted`만 true, `unknown`은 null.
- 코드 버전(커밋)이 없는 시험 실행 폴더는 저장하지 않는다.
- 시험 데이터 저장 방지: 스냅샷 파일로 만든 시험 실행 폴더는 거부한다. S3에 올리기 전에 입력 행과 기준의 적재 번호가 **대상 DB에서** `customs/load/success`인지 읽기 전용으로 확인한다. 다른 DB에서 만든 폴더의 번호가 우연히 대상 DB에서도 성공인 경우까지 막지는 못하므로, 저장 직전 기준월 · 입력 해시 대조는 그대로 한다(성공한 적재 행은 이후 바뀌지 않는다는 운영 전제).

| 결과(`status`) | 다음 행동 |
|---|---|
| `inserted` | 끝. 최신 조회 결과가 기록의 `db.forecast_run_id` 42행인지 확인 |
| `existing` | 같은 batch가 이미 저장돼 있다. 돌려준 `db.forecast_run_id`의 42행을 확인한다(지금 최신 묶음과는 다를 수 있음) |
| `skipped` | 예약 실행인데 지금 최신 묶음과 같아 저장하지 않았다(번호 없음). 최신 조회 결과만 확인 |
| `db_check_failed` | 적재 번호 확인 조회의 연결 · 조회 실패(종류만 기록). S3 · DB에 아무것도 쓰지 않았다. 원인을 고친 뒤 **같은 명령**(같은 attempt) |
| `s3_failed` | 원인(권한 등)을 고친 뒤 **같은 명령**(같은 attempt) |
| `unknown` | 저장됐을 수 있다. **같은 명령**으로 다시 확인(같은 batch면 `existing`) |
| `failed` | 기록의 `db.failure_record.action`에 따라: `recorded` · `already_recorded`면 그 batch · attempt의 `failed` 행이 DB에 있는지 확인한 뒤 원인을 고치고 `--attempt <이번 attempt + 1>`. `already_success`면 같은 batch가 이미 성공으로 저장돼 있으니 다시 실행하지 말고 원래 오류와 저장된 묶음(입력 해시 · 42행)을 확인한다. 다르면 멈추고 원인을 찾는다. 실패 행 기록도 실패했으면(`failure_record_error`) attempt를 올리지 말고 같은 명령 |
| `invalid` | 폴더 · 계약 문제, 또는 적재 번호가 대상 DB에서 `customs/load/success`가 아님(기록의 `error`에 번호). S3 · DB에 쓰지 않았다. 대상 DB에서 새 시험 실행(새 batch_id) |

## EC2 실행 (#230)

> **실제로 실행할 때는 [수출 예측 ML 실행](../docs/architecture/forecast-ml-runbook.md)을 따른다.** 아래 절차를 `infra/pipeline/forecast/forecast.sh`의 `build` · `role` · `dry` · `save` 명령으로 묶었다. 아래는 설계 설명으로 남긴다.

기존 EC2에서 **ML 전용 일회성 컨테이너**로 돌린다(Docker 네트워크 `fitch-db`, DB 호스트 `db`). 이미지에는 키 · 비밀번호가 없다.

- DB 비밀번호: 실행할 때 서버에서 Parameter Store로 조회해 `PGPASSWORD` 환경변수로만 넘긴다.
- S3 권한: 서버는 앱 컨테이너가 서버 역할을 쓰지 못하게 막아 두었다(IMDSv2 필수, hop limit 1, [EC2 운영 문서](../docs/architecture/ec2-postgresql.md)). 이 차단은 그대로 두고, **실제 저장 단계에서만** 서버가 ML 전용 역할(`forecast-input/*`의 `PutObject` · `GetObject`만 허용)을 AssumeRole해 받은 **15분짜리 임시 자격 증명**을 컨테이너에 넘긴다. 장기 키는 쓰지 않는다.

```bash
# 저장소 최상위 폴더에서, 승인된 커밋을 받은 깨끗한 작업 폴더로 빌드한다.
# 이미지 = ml/forecast.Dockerfile (넣는 파일은 ml/forecast.Dockerfile.dockerignore)
unset IMAGE
if [ -n "$(git status --porcelain)" ]; then
  echo "작업 폴더에 변경이 있어 빌드하지 않습니다" >&2
else
  COMMIT=$(git rev-parse HEAD); TAG="fitch-ml-forecast:${COMMIT:0:7}"
  docker build -f ml/forecast.Dockerfile --build-arg GIT_COMMIT="$COMMIT" -t "$TAG" . \
    && IMAGE=$(docker image inspect -f '{{.Id}}' "$TAG") && echo "IMAGE=$IMAGE"
fi  # 빌드가 실패하면 IMAGE가 비어 아래 run_ml이 멈춘다. 시험 실행 · 저장에 같은 IMAGE를 쓴다

# 결과 폴더(위치는 서버 담당과 정함). 컨테이너 사용자 10001:10001이 쓸 수 있어야 한다.
RUNS=/srv/fitch/ml-runs
# 아래 두 값은 저장소에 적지 않는다. 서버 담당에게 받아 실행할 때 채운다(비어 있으면 저장 단계가 멈춘다).
BUCKET=""    # 입력 파일 버킷(SSE-S3). 형식: <버킷 이름>
ROLE_ARN=""  # ML 전용 역할(forecast-input/* Get · Put). 형식: arn:aws:iam::<계정 번호>:role/<역할 이름>
sudo install -d -o 10001 -g 10001 -m 750 "$RUNS"

# 비밀번호 · 임시 자격 증명은 이 서브셸 안에서만 쓰고, 값을 출력하지 않는다
# (set -x 금지, docker inspect · env 출력 금지). 서브셸이 끝나면 함께 사라진다.
# 첫 인자가 --with-aws일 때만 ML 전용 역할의 임시 자격 증명(900초)을 받아 넘긴다. 실행마다 새로 받는다.
run_ml() (
  set -euo pipefail; set +x
  [ -n "${IMAGE:-}" ] && [ -n "${RUNS:-}" ] || { echo "IMAGE · RUNS가 비어 있습니다" >&2; exit 1; }
  PGPASSWORD="$(aws ssm get-parameter --region ap-northeast-2 \
    --name /fitch/dev/db/FORECASTER_PASSWORD --with-decryption --query Parameter.Value --output text)"
  [ -n "$PGPASSWORD" ] || { echo "비밀번호 조회 실패" >&2; exit 1; }
  export PGPASSWORD
  aws_env=(-e AWS_EC2_METADATA_DISABLED=true)  # 컨테이너가 서버 역할을 찾지 않게 한다
  if [ "${1:-}" = "--with-aws" ]; then
    shift
    [ -n "${ROLE_ARN:-}" ] || { echo "ROLE_ARN이 비어 있습니다" >&2; exit 1; }
    CREDS="$(aws sts assume-role --region ap-northeast-2 --role-arn "$ROLE_ARN" \
      --role-session-name "fitch-forecast-$(date -u +%Y%m%dT%H%M%SZ)" --duration-seconds 900 \
      --query 'Credentials.[AccessKeyId,SecretAccessKey,SessionToken]' --output text)"
    read -r AWS_ACCESS_KEY_ID AWS_SECRET_ACCESS_KEY AWS_SESSION_TOKEN <<<"$CREDS"
    unset CREDS
    for v in "${AWS_ACCESS_KEY_ID:-}" "${AWS_SECRET_ACCESS_KEY:-}" "${AWS_SESSION_TOKEN:-}"; do
      [ -n "$v" ] && [ "$v" != "None" ] || { echo "임시 자격 증명 발급 실패" >&2; exit 1; }
    done
    export AWS_ACCESS_KEY_ID AWS_SECRET_ACCESS_KEY AWS_SESSION_TOKEN
    aws_env+=(-e AWS_ACCESS_KEY_ID -e AWS_SECRET_ACCESS_KEY -e AWS_SESSION_TOKEN
              -e AWS_REGION=ap-northeast-2 -e AWS_DEFAULT_REGION=ap-northeast-2)
  fi
  docker run --rm --network fitch-db --memory 1g --cpus 1 \
    -e PGHOST=db -e PGPORT=5432 -e PGDATABASE=fitch -e PGUSER=forecaster_app \
    -e PGPASSWORD -e PGCONNECT_TIMEOUT=10 "${aws_env[@]}" \
    -v "$RUNS:/runs" "$IMAGE" "$@"
)

# 1) 시험 실행(DB 읽기만, AWS 자격 증명 없음)
run_ml python -m export_forecast.run_db_forecast --out /runs/db_YYYYMMDD
# 2) 대조: status = dry_run_complete, 기준월 · 입력 해시 · 42행 · code_version
sudo grep -E '"(status|base_period|input_sha256|planned_output_count|code_version)"' "$RUNS/db_YYYYMMDD/run_record.json"
# 3) 컨테이너의 역할 신원 확인: assumed-role/<ROLE_ARN의 역할 이름>/fitch-forecast-… 이어야 한다.
#    누구인지만 확인한다(S3 권한 검증이 아님, S3에는 아무것도 쓰지 않음).
run_ml --with-aws python -c "import boto3; print(boto3.client('sts', region_name='ap-northeast-2').get_caller_identity()['Arn'])"
# 4) 실제 저장(아래 「첫 저장 전 확인」이 끝난 뒤에만). S3 입력 · 출처 파일 2개를 조건부 업로드하고
#    내려받아 바이트까지 확인한 뒤에만 DB에 42행을 저장한다. 실제 S3 권한 · 경로 검증은 여기서 된다.
[ -n "$BUCKET" ] || echo "BUCKET이 비어 있습니다" >&2
[ -n "$BUCKET" ] && run_ml --with-aws python -m export_forecast.write_forecast \
  --from /runs/db_YYYYMMDD --bucket "$BUCKET"
# 5) 결과: sudo cat "$RUNS/db_YYYYMMDD/"write_*.json 의 status에 따라 위 「DB 저장」 표대로 확인
#    (최신 조회 SQL: web/refdata/sql/queries/latest_export_forecast.sql)
```

- `-e 이름`으로 값 없이 넘겨 명령줄에 비밀번호 · 자격 증명이 보이지 않는다. 컨테이너 환경변수까지 숨기는 방식은 아니므로 실행 중 컨테이너 설정을 출력하지 않는다. `--rm`으로 끝나면 지운다.
- 임시 자격 증명은 900초 뒤 만료되고 자동으로 갱신되지 않는다. 실제 저장은 몇 초면 끝난다. 만료 등으로 `s3_failed`이면 **같은 폴더 · 같은 attempt로 같은 명령**을 다시 실행한다(그때 새로 발급). `unknown`이면 위 표의 결과 불명 재확인 규칙을 따른다.
- 결과 폴더는 지우지 않는다(입력 · 출처 · 실행 기록). 다시 시도할 때 같은 폴더를 쓴다. 폴더 주인이 10001이라 서버 사용자는 `sudo`로 읽는다.

**첫 저장 전 확인 (서버 담당과 함께)**
1. **컨테이너의 AWS 권한:** ML 전용 역할을 AssumeRole한 15분 임시 자격 증명을 저장 단계(3 · 4)에만 넘긴다. hop limit · 서버 역할 차단은 그대로다. 3)의 신원이 `ROLE_ARN`의 역할과 같은지 확인한다.
2. **S3 암호화:** 버킷 기본 암호화가 SSE-S3라 KMS 키 권한은 필요 없다(서버 담당 확인).
3. **Parameter Store 조회:** 서버(컨테이너 밖)에서 조회되는지, 값이 출력되지 않는지.
4. **대조:** 저장 직전 시험 실행의 기준월 · 입력 해시를 함께 확인하고 기록한다. 시험 실행은 같은 대상 DB에서 한 폴더여야 한다(저장 단계가 적재 번호를 그 DB에서 다시 확인한다).

## 설계

- **학습 표**: 한 행 = (국가, 예측 대상 월 T). 특징은 T보다 앞선 달의 값만 쓴다.
  - 지연값 1·2·3·6·12개월, 이동평균 3·6개월, 전년 대비(직전 달 기준), 달, 국가
  - 나라별 금액 차이가 커서 특징은 `lag_1` 대비 로그 비율로 넣는다.
  - 전년 대비에 13개월 전 값이 필요해 국가마다 앞 13개월이 빠진다 → 14 × 34 = 476행
- **목표**: 다음 달 로그 증가율 `log(y[T] / y[T-1])`. 예측 금액은 `lag_1 × exp(예측)`으로 되돌린다.
- **예측 기간 1~3개월** (`horizon.py`): 한 행 = (국가, 기준월 o, 기간 h). 특징은 o까지, 목표는 `log(y[o+h] / y[o])`, 달 특징은 맞힐 달 기준. 맞힐 달 m을 평가할 때 학습은 맞힐 달이 m-h 이하인 행만 쓴다. 기간마다 모델을 따로 둔다(직접 예측).
- **분할** (시간순):
  - 테스트: 마지막 6개월 (2026-06~11, 84행). 모델을 다 고른 뒤 **한 번만** 쓴다. 1단계에서는 떼어 두기만 한다.
  - 롤링 검증: 개발 구간의 마지막 12개월(2025-06~2026-05)을 한 달씩, 학습은 그보다 앞선 모든 달
- **기준선**: 전년 동월(`lag_12`), 직전 달(`lag_1`), 최근 3개월 평균(`ma_3`). 5단계에서 계절 보정 3개월 평균(`seas_ma3`)·작년 같은 달 × 최근 성장률(`yoy_growth`) 추가(`seasonal.py`)
- **지표**: 수출액 기준 WAPE(메인), MAE, MAPE. 전체와 국가별(미국이 약 48%)
- 이상값(ESP 2024-01, IDN 2024-01~03, ITA 2024-08)은 지우지 않는다.

## 테스트

실제 데이터 없이 가짜 데이터로 돈다. 저장소 루트에서 실행한다.

```bash
uv run pytest ml/tests
uv run ruff check ml && uv run ruff format --check ml
```

## 다음 단계

1. ~~Ridge · LightGBM 비교~~ (12/19 완료)
2. ~~테스트 1회 → 재학습 → 예측~~ (12/19 완료, 3개월 평균으로 서비스)
3. ~~계절·성장 기준선, 예측 구간~~ (12/19 완료, MA3 유지 · 구간은 제안 파일)
4. ~~추세를 뺀 계절 지수 후보~~ (12/19 완료, B seas_half 잠정 선택 · 서비스는 MA3)
5. ~~새 실적 확인 도구, 미국 혼합 후보, 나라별 범위~~ (12/19 완료)
6. dev2 DB 입력 → MA3 계산 → 예측 저장 (#227 시험 실행, #230 저장, 2027-01-02 첫 저장 완료, 계약은 #219)
7. 고도화: 최근 몇 년 오차로 범위, 환율 · Trends 특징을 같은 롤링 검증으로 비교

## 미정

- (확정) 예측 기간 1~3개월 모두 제공 — 기획서·요구사항정의서 기준
- Ridge 등 실험 모델은 기간마다 모델을 따로 두는 직접 예측 방식이다. 서비스 MA3는 같은 기준월의 1·2·3개월 뒤에 같은 평균값을 쓴다
- 테스트 구간(2026-06~11)은 이미 사용했다. 다시 쓰지 않는다
- 운영 기준월·예측 저장 형식은 dev2 예측 저장 계약(#219)에 따른다
