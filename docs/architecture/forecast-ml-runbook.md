# 수출 예측 ML 실행 (T-07)

이슈 #257. EC2에서 수출 예측을 계산해 공용 DB에 저장하는 방법이다. 저장 규칙은 [수출 예측 계약](integrated-erd/23-export-forecast-contract.md), 코드 설명은 [ml/README.md](../../ml/README.md#db-저장-230)에 있다.

> 2027-01-02 서버에 배포하고 첫 예측 42행을 저장했다(실행 번호 31). 자동 실행은 아직 없다. [첫 저장 결과](#첫-저장-결과-2027-01-02)

## 흐름

```mermaid
flowchart LR
  T[("trade_monthly")] --> D["dry<br/>입력 42행 검사, 예측 계산"]
  D --> F["결과 폴더<br/>/srv/fitch/ml-runs"]
  F --> C{"사람이 확인"}
  C --> S["save"]
  S -->|먼저| S3["S3 forecast-input/"]
  S -->|S3 확인 뒤| M[("market_indicators<br/>pipeline_run")]
```

ML 서버가 따로 켜져 있지 않다. 실행할 때만 컨테이너가 뜨고 끝나면 사라진다.

| 것 | 이름 |
|---|---|
| 코드 | `/opt/fitch-ml` (앱 `/opt/fitch`, DB `/opt/fitch-db`와 별개) |
| 실행 스크립트 | `infra/pipeline/forecast/forecast.sh` |
| 결과 폴더 | `/srv/fitch/ml-runs/db_<시각>`. 지우지 않는다. 폴더 이름은 서버 시각(UTC) |
| DB 계정 | `forecaster_app`(역할 `fitch_forecaster`). 예측과 실행 이력을 더할 수만 있다 |
| 비밀번호 | Parameter Store `/fitch/dev/db/FORECASTER_PASSWORD` |
| IAM 역할 | `fitch-dev-ml-forecast`. `forecast-input/*` 읽기와 쓰기만 |

## 실행

CloudShell이 아니라 **EC2 터미널**에서 한다. CloudFormation → `fitch-dev` → 출력 → `ServerConnect`로 연다.

```bash
sudo bash /opt/fitch-ml/infra/pipeline/forecast/forecast.sh dry
```

`dry`는 DB를 읽기만 한다. 아래를 확인한다.

| 항목 | 정상 |
|---|---|
| `status` | `dry_run_complete` |
| `planned_output_count` | 42 (14개국 × 1·2·3개월 뒤) |
| `base_period` | 관세청 실적의 마지막 달. **새 달이 들어왔다고 생각했는데 지난달이면 저장하지 않고 관세청 적재부터 본다** |
| `input_sha256` | 입력이 그대로면 같고, 실적이 새로 들어오거나 정정되면 바뀐다 |

맞으면 마지막 줄에 나온 폴더 이름으로 저장한다. 저장한 예측은 ML 계정으로 고치거나 지울 수 없다.

```bash
sudo bash /opt/fitch-ml/infra/pipeline/forecast/forecast.sh save <폴더 이름>
```

정상: `"status": "inserted"`와 `forecast_run_id`. 다른 결과면 `dry`부터 다시 하지 말고 [상태별 다음 행동](../../ml/README.md#db-저장-230)을 따른다. 시도 번호를 올려야 할 때는 뒤에 `--attempt 2`처럼 붙인다.

저장한 뒤 DB에서 확인한다.

```bash
sudo docker exec -u postgres fitch-db-db-1 psql -X -d fitch -Atc "SELECT forecast_run_id, base_period, count(*), count(DISTINCT country_code) FROM market_indicators GROUP BY 1,2 ORDER BY 1"
```

정상: 방금 받은 번호의 줄이 `번호|기준월|42|14`

## 매월 할 일

관세청 자동 적재는 매월 18일 05:00(KST)이다. 예측은 저절로 다시 돌지 않는다.

1. 관세청 적재가 성공했는지 본다: `sudo bash /opt/fitch-pipeline/infra/pipeline/market/pipeline.sh status`
2. `dry` → 확인 → `save`

새 실적이 들어온 뒤 다시 예측하기 전까지 조회 API는 지난 예측을 보여 주지 않고 `outdated`로 답한다.

첫 번째인 2027-01-18~19는 임성경이 직접 확인하고 실행한다. 잘 되면 그다음부터 자동으로 바꾼다.

## 처음 만들기

2027-01-02에 한 번 했다. 서버나 DB를 새로 만들었을 때만 한다.

### 1. DB 계정

**CloudShell** — 비밀번호를 만든다. 화면에는 나오지 않는다. 정상: `1`

```bash
aws ssm put-parameter --region ap-northeast-2 --name /fitch/dev/db/FORECASTER_PASSWORD --type SecureString --value "$(openssl rand -hex 32)" --query Version --output text
```

**EC2** — 계정을 만들고 접속을 허용한다. 다시 실행해도 된다. 정상: `ACCOUNT_OK`

```bash
sudo bash -c 'set -euo pipefail; export PATH="$PATH:/snap/bin"; P=$(aws ssm get-parameters-by-path --region ap-northeast-2 --path /fitch/dev/db --with-decryption --query "Parameters[?Name==\`/fitch/dev/db/FORECASTER_PASSWORD\`].Value | [0]" --output text); [[ "$P" =~ ^[0-9A-Za-z_-]{32,}$ ]]; printf "SELECT \$\$CREATE ROLE forecaster_app\$\$ WHERE NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = \$\$forecaster_app\$\$) \\\\gexec\nALTER ROLE forecaster_app WITH LOGIN NOSUPERUSER NOCREATEROLE NOCREATEDB PASSWORD \$\$%s\$\$ CONNECTION LIMIT 2;\nGRANT fitch_forecaster TO forecaster_app;\nGRANT CONNECT ON DATABASE fitch TO fitch_forecaster;\n" "$P" | docker exec -i -u postgres fitch-db-db-1 psql -X -q -v ON_ERROR_STOP=1 -d fitch; echo ACCOUNT_OK'
```

`db.sh passwords`와 `verify`는 이 계정을 모른다.

### 2. IAM 역할

**CloudShell** — `forecast-input/` 읽기와 쓰기만 되는 역할이다. EC2 서버 역할만 이 역할을 쓸 수 있다. 정상: `ROLE_OK`

```bash
(
set -euo pipefail
export AWS_DEFAULT_REGION=ap-northeast-2
R=fitch-dev-ml-forecast
SERVER=$(aws cloudformation describe-stack-resource --stack-name fitch-dev --logical-resource-id ServerRole --query StackResourceDetail.PhysicalResourceId --output text)
SERVER_ARN=$(aws iam get-role --role-name "$SERVER" --query Role.Arn --output text)
BUCKET=$(aws cloudformation describe-stacks --stack-name fitch-dev --query "Stacks[0].Outputs[?OutputKey=='FilesBucketName'].OutputValue" --output text)
aws iam create-role --role-name "$R" --query Role.RoleName --output text --assume-role-policy-document "{\"Version\":\"2012-10-17\",\"Statement\":[{\"Effect\":\"Allow\",\"Principal\":{\"AWS\":\"$SERVER_ARN\"},\"Action\":\"sts:AssumeRole\"}]}"
aws iam put-role-policy --role-name "$R" --policy-name forecast-input --policy-document "{\"Version\":\"2012-10-17\",\"Statement\":[{\"Effect\":\"Allow\",\"Action\":[\"s3:GetObject\",\"s3:PutObject\"],\"Resource\":\"arn:aws:s3:::$BUCKET/forecast-input/*\"}]}"
echo ROLE_OK
)
```

- 삭제 권한은 주지 않는다.
- 이 역할은 CloudFormation 스택 밖에 있다. 서버 역할이 새로 만들어지면 이 역할이 믿는 대상도 다시 지정해야 한다.

### 3. 코드와 이미지

**EC2** — 정상: 커밋 한 줄, `BUILD_OK`, `assumed-role/fitch-dev-ml-forecast/…`

```bash
sudo bash -c 'set -e; git clone --quiet --no-checkout https://github.com/SKNETWORKS-FAMILY-AICAMP/SKN36-FINAL-1TEAM.git /opt/fitch-ml; cd /opt/fitch-ml; git checkout --quiet --detach <커밋>; git log -1 --format="%h %s"'
sudo bash /opt/fitch-ml/infra/pipeline/forecast/forecast.sh build
sudo bash /opt/fitch-ml/infra/pipeline/forecast/forecast.sh role
```

## 코드 바꾸기

`dry`와 `save` 사이에는 바꾸지 않는다. 바꾼 뒤에는 `build`부터 다시 한다.

```bash
sudo bash -c 'set -e; cd /opt/fitch-ml; git fetch --quiet origin; git checkout --quiet --detach <커밋>; git log -1 --format="%h %s"'
sudo bash /opt/fitch-ml/infra/pipeline/forecast/forecast.sh build
```

첫 저장 때는 같은 내용의 스크립트를 서버의 `/opt/fitch-ml.sh`에 직접 만들어 썼다. 이 문서가 병합되면 위 명령으로 코드를 바꾸고 `role`과 `dry`를 확인한 뒤, 저장소의 스크립트만 쓰고 `/opt/fitch-ml.sh`는 지운다.

## 문제가 생기면

| 증상 | 원인과 할 일 |
|---|---|
| `No such container: fitch-db-db-1` | CloudShell에서 실행했다. EC2 터미널에서 한다 |
| `FORECASTER_PASSWORD를 읽지 못했습니다` | Parameter Store에 값이 있는지 본다. ML 역할에 `ssm` 권한을 주지 않는다. 비밀번호는 서버 권한으로 먼저 읽는다 |
| `ML 역할을 쓰지 못했습니다` | IAM 역할이 없거나 서버 역할을 믿지 않는다. [IAM 역할](#2-iam-역할)을 본다 |
| `이미지 … 가 없습니다` | 코드를 바꾼 뒤 `build`를 하지 않았다 |
| `save`가 `s3_failed`, `unknown`, `failed` | [상태별 다음 행동](../../ml/README.md#db-저장-230) |

## 첫 저장 결과 (2027-01-02)

| 항목 | 결과 |
|---|---|
| 코드 | `c80d1d9` |
| IAM 역할 만들기, 서버에서 역할 쓰기 | PASS |
| 시험 실행 | PASS. 기준월 2026-11, 42행, 폴더 `db_20270102_133106` |
| 입력 해시 | `5833f373f300b6484989271b3d5450617e40f2061b263d8182dd118ad9c5547a` |
| 저장 | PASS. `inserted`, `forecast_run_id` 31 |
| DB 확인 | PASS. 42행, 14개국 |
| 저장소의 `forecast.sh`로 서버에서 실행 | NOT RUN |
| 서버의 조회 API(2027-01-03, 앱 `6d336d7`) | PASS. 14개국 모두 실적 47개월과 예측 3개월이 조회되고, 예측 42개가 DB의 실행 번호 31과 같음 |

### 입력 해시가 12월 31일과 다른 이유

| 시점 | 수출액 | 해시 |
|---|---|---|
| 2026-12-31 첫 적재(CSV) | 천 달러로 반올림 | `f8c4cbe5…` |
| 2026-12-31 이후(관세청 API) | 정확한 달러 | `5833f373…` |

해시는 1달러만 달라도 바뀐다. 첫 API 적재 기록에는 336행 모두 반올림만 풀렸고 실적 정정은 0건이었다([서버 결과](market-data-pipeline.md#서버-결과-2026-12-31)). 임성경이 차이를 확인하고 저장에 동의했다.
