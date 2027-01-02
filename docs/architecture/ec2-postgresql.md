# EC2 공용 PostgreSQL 17 + pgvector

이슈 #211. 기존 EC2(`t3.large`) 안에 `dev2`의 공용 DB를 둔다. Supabase와 Neo4j는 쓰지 않는다(팀 결정).

> **상태: 2026-12-31 실제 서버에 만들었다.** 표와 기준값만 있고 업무 데이터는 없으며, 앱은 아직 연결하지 않았다. [실제 서버 결과](#실제-서버-결과-2026-12-31)와 [로컬 시험 결과](#로컬-시험-결과)를 나눠 적었다.

## 구조

```mermaid
flowchart LR
  U[브라우저] -->|HTTPS| CF[CloudFront] --> N
  T[팀원 PC] -->|SSM 포트 전달| P
  subgraph EC2[EC2 t3.large]
    subgraph A[앱: Compose skn36-fitch]
      N[Nginx] --> W[Django] --> F[FastAPI]
    end
    subgraph D[DB: Compose fitch-db]
      P[127.0.0.1:5432] --> DB[(PostgreSQL 17 + pgvector)]
      DB --- V[(볼륨 fitch-db-data, EBS)]
    end
  end
  W -.->|후속 이슈| DB
  F -.->|후속 이슈| DB
  DB -->|매일 pg_dump| S3[기존 S3 버킷]
  DB -->|로그| CW[기존 CloudWatch /fitch/dev]
```

**DB를 만들어도 앱은 연결되지 않는다.** 앱은 지금처럼 "연동 준비 중"으로 동작한다. 로그인·저장, 데이터 조회 연결은 후속 이슈에서 한다.

| 파일 (`infra/db/`) | 역할 |
|---|---|
| `compose.yaml`, `compose.aws.yaml` | DB 컨테이너, 마이그레이션 실행용 컨테이너, CloudWatch 로그 |
| `postgres/` | PostgreSQL 설정, 접속 허용 규칙 |
| `db.sh` | 만들기, 마이그레이션, 확인, 백업, 복원 시험, 상태 기록 |
| `verify.sql` | 스키마와 권한 확인 |

- 코드는 앱과 다른 폴더 `/opt/fitch-db`에 둔다. 앱 배포나 롤백이 `/opt/fitch`의 버전을 바꿔도 DB 설정은 그대로다.
- 볼륨은 `external`이라 `docker compose down -v`로도 지워지지 않는다. **`docker volume rm fitch-db-data`와 `docker volume prune -a`는 쓰지 않는다.**
- DB는 메모리 2GB, CPU 1.5개, 연결 50개로 제한한다.
- 이미지는 PostgreSQL 17.12, pgvector 1.0.0이고 `sha256`까지 고정했다.

## 스키마

기준은 Django 마이그레이션이다. `db.sh migrate`가 `config.settings_schema`로 실행한다. 앱 컨테이너와 앱 이미지는 쓰지 않는다. 표 45개(참조 32, 서비스 13)와 View 6개가 생기고, 공통 기준값 34행(관할 16, 국가 15, 제품 유형 3) 외의 데이터는 넣지 않는다.

새 마이그레이션이 병합되면 [코드 바꾸기](#코드-바꾸기) 뒤 `db.sh migrate`를 실행한다. 제약이나 인덱스 수가 바뀌는 변경이면 `verify.sql`의 숫자도 같은 PR에서 고친다.

## 계정

| 계정 | 역할 | 할 수 있는 일 | 연결 수 |
|---|---|---|---|
| `postgres` | 최고 관리자 | 서버의 컨테이너 안에서만 접속. 비밀번호 없음 | - |
| `fitch_admin` | 관리자 | 마이그레이션. 표의 주인 | 5 |
| `service_app` | `fitch_service` | 서비스 표 읽기·쓰기, 참조 표 읽기 (Django) | 20 |
| `loader_app` | `fitch_loader` | 참조 표 읽기·쓰기. 회원 정보는 못 봄 (데이터 적재) | 5 |
| `reader_app` | `fitch_reader` | 참조 표 읽기. 회원 정보와 목업은 못 봄 (FastAPI, 팀원 조회) | 15 |
| `forecaster_app` | `fitch_forecaster` | 관세청 실적 읽기, 수출 예측과 실행 이력 더하기 ([ML](forecast-ml-runbook.md)). `db.sh`가 아니라 따로 만든다 | 2 |

## Parameter Store

모두 새 이름이다. 예전 Supabase 주소인 `/fitch/dev/DATABASE_URL`은 예전 `dev`로 되돌릴 때 필요하므로 **바꾸거나 지우지 않는다.**

| 이름 | 유형 |
|---|---|
| `/fitch/dev/db/ADMIN_PASSWORD`, `SERVICE_PASSWORD`, `LOADER_PASSWORD`, `READER_PASSWORD` | SecureString |
| `/fitch/dev/db/FORECASTER_PASSWORD` | SecureString. [ML 계정](forecast-ml-runbook.md#1-db-계정)에서 만든다 |
| `/fitch/dev/db/BACKUP_BUCKET` | String. `fitch-dev` 스택 출력의 `FilesBucketName` |

`deploy.sh`는 `/fitch/dev` 바로 아래만 읽으므로 이 값은 앱으로 가지 않는다. 서버 권한은 이미 `/fitch/dev/*`를 읽을 수 있어 IAM을 바꾸지 않는다.

## 서버에 만들기

2026-12-31에 이 순서로 만들었다. **이미 만든 DB에는 다시 실행하지 않는다.** 서버를 새로 만들 때만 승인을 받고 쓴다. **한 단계씩 실행하고, 결과가 다르면 다음으로 가지 않는다.** 모든 단계에서 앱은 계속 동작한다.

### 1. 서버 상태 확인

위치: EC2 터미널. 읽기만 한다.

```bash
sudo bash -c '
echo "== 5432 포트"; ss -Hltn "( sport = :5432 )" | wc -l;
echo "== DB 볼륨"; docker volume ls -q | grep -c "^fitch-db-data$";
echo "== DB 폴더"; ls -d /opt/fitch-db 2>/dev/null || echo "없음";
echo "== cron"; systemctl is-active cron;
echo "== 여유"; df -h / | tail -1; free -m | sed -n 2p;
echo "== 앱"; docker ps --format "{{.Names}} | {{.Status}}";
echo "== 앱 컨테이너의 서버 권한"; docker exec skn36-fitch-web-1 python -c "
import urllib.request as u
try:
    t = u.urlopen(u.Request(\"http://169.254.169.254/latest/api/token\", method=\"PUT\", headers={\"X-aws-ec2-metadata-token-ttl-seconds\": \"60\"}), timeout=3).read().decode()
    print(\"쓸 수 있음\" if t else \"막힘\")
except Exception: print(\"막힘\")";
'
```

정상: `0`, `0`, `없음`, `active`, 디스크 여유 10GB 이상, 메모리 `available` 4000 이상, 앱 컨테이너 3개 `Up`.

| 다른 결과 | 대응 |
|---|---|
| 포트나 볼륨이 `0`이 아님 | 이미 DB가 있다는 뜻이다. 누가 만들었는지 확인할 때까지 멈춘다 |
| cron이 `active`가 아님 | 6번의 자동 백업이 동작하지 않는다. 6번 전에 해결한다 |
| 서버 권한이 `쓸 수 있음` | 2번을 먼저 한다 |

### 2. 앱 컨테이너가 DB 비밀번호를 읽지 못하게 막기

위치: AWS CloudShell. **AWS 설정을 바꾸므로 따로 승인받는다.** 요금과 재시작은 없다.

스택의 기본값(`HttpPutResponseHopLimit: 2`)에서는 앱 컨테이너도 서버의 IAM 권한을 쓸 수 있다. 앱에 침입한 사람이 `/fitch/dev/db/`의 관리자 비밀번호와 S3 백업을 읽을 수 있으므로 1로 줄인다. 앱은 이 권한을 쓰지 않고, 로그 전송과 `db.sh`는 컨테이너 밖에서 실행되어 영향이 없다.

```bash
export AWS_PAGER="" AWS_DEFAULT_REGION=ap-northeast-2
ID=$(aws cloudformation describe-stacks --stack-name fitch-dev --query "Stacks[0].Outputs[?OutputKey=='ServerId'].OutputValue" --output text)
aws ec2 modify-instance-metadata-options --instance-id "$ID" --http-put-response-hop-limit 1 --query "InstanceMetadataOptions.HttpPutResponseHopLimit" --output text
```

정상: `1`. 1분 뒤 1번을 다시 실행하면 `막힘`이 나온다. 되돌리려면 같은 명령에서 `1`을 `2`로 바꾼다.

**실제 서버는 1이고 `infra/aws/dev.yaml`에는 2로 적혀 있다.** 스택을 수정하거나 서버를 다시 만들면 1인지 확인한다. 템플릿이 2로 둔 이유는 Django가 서버 권한으로 S3를 쓰게 하려는 것이었다. 앞으로 앱이 S3를 써야 하면 2로 되돌리지 말고, 앱에 필요한 권한만 주는 방법을 정한다.

### 3. 비밀번호 만들기

위치: AWS CloudShell. 값은 화면에 나오지 않는다. 같은 이름이 있으면 덮어쓰지 않고 오류가 난다.

```bash
export AWS_PAGER="" AWS_DEFAULT_REGION=ap-northeast-2
for n in ADMIN SERVICE LOADER READER; do aws ssm put-parameter --name /fitch/dev/db/${n}_PASSWORD --type SecureString --value "$(openssl rand -hex 32)" --query Version --output text; done
aws ssm put-parameter --name /fitch/dev/db/BACKUP_BUCKET --type String --value "$(aws cloudformation describe-stacks --stack-name fitch-dev --query "Stacks[0].Outputs[?OutputKey=='FilesBucketName'].OutputValue" --output text)" --query Version --output text
aws ssm describe-parameters --parameter-filters Key=Path,Values=/fitch/dev/db --query "Parameters[].[Name,Type]" --output text
```

정상: `1`이 5번 나오고 이름 5개가 보인다. `ParameterAlreadyExists`가 나오면 덮어쓰지 말고 누가 만들었는지 확인한다.

### 4. 코드 받기

위치: EC2 터미널. `<커밋>`에 승인한 `dev2` 커밋의 전체 SHA를 넣는다.

```bash
sudo bash -c '
set -e; T=<커밋>;
git clone --quiet --no-checkout https://github.com/SKNETWORKS-FAMILY-AICAMP/SKN36-FINAL-1TEAM.git /opt/fitch-db;
cd /opt/fitch-db; git checkout --quiet --detach "$T"; git log -1 --format="%H %s"; ls infra/db;
'
```

정상: 승인한 SHA와 `compose.yaml`, `db.sh` 등이 보인다. 중간에 끊겨 `/opt/fitch-db`가 이미 있다고 나오면 [코드 바꾸기](#코드-바꾸기) 명령을 쓴다.

### 5. DB와 표 만들기

위치: EC2 터미널. 하나씩 실행한다.

```bash
sudo bash /opt/fitch-db/infra/db/db.sh create
```
```bash
sudo bash /opt/fitch-db/infra/db/db.sh migrate
```
```bash
sudo bash /opt/fitch-db/infra/db/db.sh verify
```

| 명령 | 정상 | 실패하면 |
|---|---|---|
| `create` | `DB를 만들었습니다` | 비밀번호 단계에서 멈췄으면 아무것도 만들지 않은 것이다. 그 뒤면 원인을 고치고 `db.sh up`으로 켠다. 로그: `sudo docker logs --tail 50 fitch-db-db-1` |
| `migrate` | 모두 `OK`, `표와 계정을 만들었습니다` | 마이그레이션은 하나씩 전부 적용되거나 취소된다. 원인을 고치고 다시 실행한다 |
| `verify` | 모두 `[정상]`, `기준값을 뺀 데이터: 0행` | `[다름]` 줄을 확인할 때까지 멈춘다 |

`vite manifest` 경고는 화면 파일이 없는 이미지라 나오는 것으로 문제없다.

### 6. 백업, 복원 시험, 자동 실행

위치: EC2 터미널.

```bash
sudo bash /opt/fitch-db/infra/db/db.sh backup
```
```bash
sudo bash /opt/fitch-db/infra/db/db.sh restore-test
```
```bash
sudo bash /opt/fitch-db/infra/db/db.sh report
```

정상: `백업 완료`, `복원 시험 통과`, `fitch-db OK`. S3 오류가 나면 서버의 백업 파일은 남으므로 원인을 고치고 `backup`을 다시 실행한다.

셋 다 정상이면 매일 03:30(KST) 백업과 매시간 상태 기록을 켠다.

```bash
sudo tee /etc/cron.d/fitch-db > /dev/null <<'EOF'
30 18 * * * root bash /opt/fitch-db/infra/db/db.sh backup 2>&1 | logger -t fitch-db
10 * * * * root bash /opt/fitch-db/infra/db/db.sh report 2>&1 | logger -t fitch-db
EOF
```

다음 날 `sudo journalctl -t fitch-db --since yesterday`에서 `백업 완료`를 확인한다.

### 7. 외부 차단, 로그, 앱 확인

위치: AWS CloudShell.

```bash
export AWS_PAGER="" AWS_DEFAULT_REGION=ap-northeast-2
IP=$(aws ec2 describe-instances --filters Name=tag:Name,Values=fitch-dev --query "Reservations[].Instances[].PublicIpAddress" --output text)
B=$(aws ssm get-parameter --name /fitch/dev/db/BACKUP_BUCKET --query Parameter.Value --output text)
echo "== 5432"; timeout 5 bash -c "</dev/tcp/$IP/5432" 2>/dev/null && echo "열림" || echo "차단됨"
echo "== 백업"; aws s3 ls "s3://$B/db-backup/"
echo "== 백업 암호화"; aws s3api get-bucket-encryption --bucket "$B" --query "ServerSideEncryptionConfiguration.Rules[0].ApplyServerSideEncryptionByDefault.SSEAlgorithm" --output text
echo "== 공개 차단"; aws s3api get-public-access-block --bucket "$B" --query "PublicAccessBlockConfiguration" --output text
echo "== CloudFront 원본"; aws cloudfront list-distributions --query "DistributionList.Items[].Origins.Items[].DomainName" --output text
echo "== 로그"; aws logs describe-log-streams --log-group-name /fitch/dev --query "logStreams[].logStreamName" --output text
echo "== 사이트"; curl -s -o /dev/null -w '%{http_code}\n' https://d25bz4ans6ntnr.cloudfront.net/
```

정상: `차단됨`, 백업 파일 2개, `AES256`, `True` 4개, 원본은 `ec2-…` 하나(S3 없음), `postgres`와 `db-monitor`가 있음, `200`.

`열림`이 나오면 [되돌리기](#되돌리기)로 DB를 멈춘다. 보안 그룹은 넓히지 않는다.

## 운영

| 할 일 | 명령 (`sudo bash /opt/fitch-db/infra/db/db.sh …`) |
|---|---|
| 상태, 크기, 연결 수, 마지막 백업 | `status` |
| 꺼진 DB 켜기, 설정 다시 적용(잠깐 끊김) | `up` |
| 비밀번호 바꾸기 | Parameter Store 값을 바꾼 뒤 `passwords`. 적용 전까지는 예전 비밀번호가 계속 쓰인다. 그 계정을 쓰는 프로그램도 새 값으로 바꾼다 |
| 복원 시험(한 달에 한 번, 큰 적재 뒤) | `restore-test` |

로그는 CloudWatch `/fitch/dev`의 `postgres` 스트림에 14일 남는다. SQL과 오류 상세는 남기지 않는다. `db-monitor` 스트림에는 매시간 상태가 한 줄씩 남는다.

### 알람 (선택)

`report`는 DB가 꺼짐, 디스크 80% 이상, 남은 메모리 800MB 미만, 26시간 안에 S3 백업 없음 중 하나라도 있으면 `OK` 대신 `PROBLEM`을 남긴다. 아래 알람 1개로 이 네 가지와 서버·cron이 멈춘 경우까지 기존 알림 메일로 받는다.

**새 AWS 자원 2개(지표 필터, 알람)를 만들므로 따로 승인받는다.** 계정의 무료 한도(지표 10개, 알람 10개) 안이면 무료이고, 넘으면 월 약 0.40달러로 추정한다. 만들지 않으면 `status`와 `db-monitor`를 직접 본다.

위치: AWS CloudShell. 6번의 자동 실행을 켜고 2시간 뒤에 한다.

```bash
export AWS_PAGER="" AWS_DEFAULT_REGION=ap-northeast-2
TOPIC=$(aws cloudformation describe-stack-resource --stack-name fitch-dev --logical-resource-id AlarmTopic --query StackResourceDetail.PhysicalResourceId --output text)
aws logs put-metric-filter --log-group-name /fitch/dev --filter-name fitch-db-ok --filter-pattern '"fitch-db OK"' --metric-transformations metricName=DbOk,metricNamespace=Fitch,metricValue=1
aws cloudwatch put-metric-alarm --alarm-name fitch-dev-db --alarm-description "FIT:CH DB: down, disk, memory or backup problem" --namespace Fitch --metric-name DbOk --statistic Sum --period 3600 --evaluation-periods 2 --threshold 1 --comparison-operator LessThanThreshold --treat-missing-data breaching --alarm-actions "$TOPIC" --ok-actions "$TOPIC"
```

지우기: `aws cloudwatch delete-alarms --alarm-names fitch-dev-db`, `aws logs delete-metric-filter --log-group-name /fitch/dev --filter-name fitch-db-ok`

### 코드 바꾸기

```bash
sudo bash -c 'set -e; cd /opt/fitch-db; git fetch --quiet origin; git checkout --quiet --detach <커밋>; git log -1 --format="%H %s"'
```

먼저 `backup`, 그다음 바뀐 내용에 따라 `migrate`나 `up`을 실행하고 `verify`로 확인한다.

### 수출 예측 표 더하기 (#219)

> **아직 실행하지 않았다.** 승인을 받은 뒤 한 단계씩 한다. 위치는 모두 EC2 터미널이다.

`refdata.0007`은 표 `market_indicators`와 역할 `fitch_forecaster`를 더한다. 기존 표의 구조와 자료는 바꾸지 않는다. 다만 외래 키를 만드는 동안 `country`와 `pipeline_run`에 쓰기가 잠깐 막히므로 적재가 없는 시간에 한다.

1. PR이 `dev2`에 병합됐는지 보고 병합 커밋의 전체 SHA를 승인받는다.
2. 지금 버전과 접속을 확인한다. 정상: 코드가 `dd3d58c`(또는 그 뒤에 승인한 커밋), 마이그레이션이 `0006_paper_doi_chunk_columns`, `loader_app` 접속 없음.

```bash
sudo bash -c 'git -C /opt/fitch-db log -1 --format="%H %s"; docker exec -u postgres fitch-db-db-1 psql -X -d fitch -Atc "SELECT max(name) FROM django_migrations WHERE app = '"'refdata'"'" -c "SELECT usename, state, count(*) FROM pg_stat_activity WHERE datname = '"'fitch'"' AND pid <> pg_backend_pid() GROUP BY 1, 2"'
```

3. 데이터 적재 담당과 예약 실행 담당에게 알리고, 끝날 때까지 적재를 멈춘다.
4. 표마다 건수를 적어 둔다.

```bash
sudo docker exec -i -u postgres fitch-db-db-1 psql -X -d fitch -At > ~/fitch-rows-before.txt <<'SQL'
SELECT format('SELECT %L, count(*) FROM %s;', c.oid::regclass, c.oid::regclass) FROM pg_class c
WHERE relkind = 'r' AND relnamespace IN ('public'::regnamespace, 'mock'::regnamespace) AND relname NOT LIKE 'django%' AND relname <> 'market_indicators' ORDER BY 1 \gexec
SQL
wc -l ~/fitch-rows-before.txt
```

5. 백업한다. 정상: `백업 완료`. 실패하면 멈춘다.

```bash
sudo bash /opt/fitch-db/infra/db/db.sh backup
```

6. 코드를 승인한 커밋으로 바꾸고, 적용할 것이 `0007` 하나인지 본다. 정상: 승인한 SHA, `0007` 파일 이름. `0008` 이후가 있거나 다른 앱의 새 마이그레이션이 섞였으면 멈춘다.

```bash
sudo bash -c 'set -e; cd /opt/fitch-db; O=$(git rev-parse HEAD); git fetch --quiet origin; git checkout --quiet --detach <커밋>; git log -1 --format="%H %s"; git diff --name-only "$O" HEAD -- "web/*/migrations/*.py"'
```

7. 적용한다. 정상: `Applying refdata.0007_market_indicators... OK`.

```bash
sudo bash /opt/fitch-db/infra/db/db.sh migrate
```

8. 표, 제약, 권한을 확인한다. 정상: 모두 `[정상]`(참조 표 31, 컬럼 504, FK 110, CHECK 143, 예측 역할 4줄 포함).

```bash
sudo bash /opt/fitch-db/infra/db/db.sh verify
```

9. 건수를 비교한다. 4번의 명령에서 파일 이름만 `fitch-rows-after.txt`로 바꿔 실행한 뒤 비교한다. 정상: `기존 자료 그대로`.

```bash
diff ~/fitch-rows-before.txt ~/fitch-rows-after.txt && echo "기존 자료 그대로"
```

10. 사이트가 `200`인지 보고, 새 상태를 백업하고 복원해 본다. `restore-test`는 새 백업으로 한다. `0007` 전의 백업은 새 `verify.sql`과 표 수가 달라 `[다름]`이 나온다.

```bash
curl -s -o /dev/null -w '%{http_code}\n' https://d25bz4ans6ntnr.cloudfront.net/
```
```bash
sudo bash /opt/fitch-db/infra/db/db.sh backup
```
```bash
sudo bash /opt/fitch-db/infra/db/db.sh restore-test
```

11. 결과를 이 문서에 적고 적재를 다시 켠다.

| 문제 | 할 일 |
|---|---|
| 2, 4, 5, 6번에서 다름 | DB는 바뀌지 않았다. 멈추고 확인한다. 6번이면 이전 커밋으로 다시 checkout한다 |
| `migrate` 실패 | 이 마이그레이션은 전부 적용되거나 전부 취소된다. 오류를 확인하고 다시 실행한다. 표를 손으로 만들지 않는다 |
| `verify`에 `[다름]` | 적재를 켜지 않고 확인한다. 빈 표는 남아 있어도 기존 기능에 영향이 없으므로 급히 지우지 않는다. 고칠 것은 새 마이그레이션으로 고친다 |
| 기존 자료의 건수가 다름 | 그사이 적재가 있었는지 `pipeline_run`에서 먼저 확인한다. 설명되지 않으면 승인을 받고 [실제 복구](#실제-복구)를 한다 |

**예측을 저장한 뒤에는 표를 지우는 방식으로 되돌리지 않는다.** 예측 이력은 다시 만들 수 없다. `0007`을 되돌리는 마이그레이션은 예측이 한 행이라도 있으면 멈추게 했다. 5번의 백업으로 복구해도 그 뒤의 자료는 모두 사라진다.

### 팀원 접속

포트를 열지 않고 SSM으로 연결한다. PC에 AWS CLI와 Session Manager 플러그인이 있고, AWS 계정에 이 서버의 `AWS-StartPortForwardingSession` 권한이 있어야 한다. `<서버 ID>`는 스택 출력의 `ServerId`다.

```powershell
aws ssm start-session --region ap-northeast-2 --target <서버 ID> --document-name AWS-StartPortForwardingSession --parameters "portNumber=5432,localPortNumber=15432"
```

창을 켜 둔 채 `127.0.0.1:15432`, DB `fitch`에 접속한다. 조회는 `reader_app`, 적재 담당은 `loader_app`을 쓴다. `ADMIN_PASSWORD`와 `SERVICE_PASSWORD`는 나누지 않는다. 비밀번호는 메신저나 이슈에 적지 않는다.

SSM 터널로 DB까지 연결되는 것은 CloudShell에서 확인했다. 팀원의 IAM 권한은 아직 만들지 않았다. 서버 셸(`ServerConnect`)까지 열어 주면 root 권한을 주는 것과 같으므로 아래처럼 포트 전달과 조회 비밀번호 읽기만 허용한다. IAM → 정책 → 정책 생성 → JSON에 넣고 `<계정 번호>`, `<서버 ID>`를 바꾼 뒤 팀원 사용자에게 연결한다. 적재 담당에게는 `LOADER_PASSWORD` 줄을 더한다. 요금은 없다.

```json
{
  "Version": "2012-10-17",
  "Statement": [
    {
      "Effect": "Allow",
      "Action": "ssm:StartSession",
      "Resource": [
        "arn:aws:ec2:ap-northeast-2:<계정 번호>:instance/<서버 ID>",
        "arn:aws:ssm:ap-northeast-2::document/AWS-StartPortForwardingSession"
      ],
      "Condition": { "BoolIfExists": { "ssm:SessionDocumentAccessCheck": "true" } }
    },
    {
      "Effect": "Allow",
      "Action": ["ssm:TerminateSession", "ssm:ResumeSession"],
      "Resource": "arn:aws:ssm:*:*:session/${aws:username}-*"
    },
    {
      "Effect": "Allow",
      "Action": "ssm:GetParameter",
      "Resource": "arn:aws:ssm:ap-northeast-2:<계정 번호>:parameter/fitch/dev/db/READER_PASSWORD"
    }
  ]
}
```

비밀번호 보기: `aws ssm get-parameter --region ap-northeast-2 --name /fitch/dev/db/READER_PASSWORD --with-decryption --query Parameter.Value --output text`

### 데이터 적재

[성분·규제·광고·Trends·참고 제품](../../data/pipelines/ingredient_loading/README.md)과 [시장·상품·제조사·행사·목업](../../data/pipelines/market_loading/README.md) 적재 코드를 PC에서 실행한다. 관세청과 제조사를 매월 자동으로 갱신하는 방법은 [시장 데이터 파이프라인](market-data-pipeline.md)에 있다.

1. 서버 관리자가 `db.sh backup`을 실행한다.
2. 위의 SSM 터널을 켜 둔다.
3. 다른 PowerShell 창의 저장소 루트에서 실행한다. 비밀번호는 화면에 나오지 않고, 창을 닫으면 사라진다.

```powershell
$pw = aws ssm get-parameter --region ap-northeast-2 --name /fitch/dev/db/LOADER_PASSWORD --with-decryption --query Parameter.Value --output text
$env:DATABASE_URL = "postgresql://loader_app:$pw@127.0.0.1:15432/fitch"
python -m data.pipelines.ingredient_loading.run_load --data-root <데이터 폴더>
```

4. 건수를 확인하고, 서버 관리자가 `db.sh verify`와 `db.sh backup`을 실행한다.

데이터 1종이 한 트랜잭션이라 실패하면 그 데이터만 취소된다. 다시 실행하면 이미 넣은 것은 건너뛴다. 표를 직접 고치지 않는다. `paper_chunk`는 형식이 정해질 때까지 넣지 않는다.

## 백업

| 항목 | 값 |
|---|---|
| 방법 | `pg_dump` 압축 파일 + 계정 권한 파일(비밀번호 제외) |
| 서버 | `/var/backups/fitch-db`, root만 읽기, 최근 3개 |
| S3 | 기존 비공개 버킷의 `db-backup/`, 14일. 지운 파일도 버전 관리로 30일 더 남는다 |
| 암호화 | 전송은 HTTPS, S3 저장은 기본 암호화(SSE-S3) |
| 잃을 수 있는 자료 | 마지막 백업 이후, 최대 하루치 |

**앱 롤백과 DB 백업·복구는 서로 영향을 주지 않는다.** 앱을 되돌려도 DB는 그대로다.

### 실제 복구

운영 DB를 바꾸므로 승인을 받고 한다. 지금 DB는 지우지 않고 `fitch_before_restore`로 이름만 바꾼다. 복구하는 동안 DB를 쓰는 앱과 적재를 멈춘다.

서버를 새로 만들었으면 먼저 4번과 `db.sh create`를 하고, S3의 `db-backup/`에서 같은 이름의 `.dump`, `.roles.sql`을 `/var/backups/fitch-db`로 받는다. `<백업 이름>`은 `fitch-20270101T183000Z` 같은 형식이다.

```bash
sudo bash <<'EOS'
set -euo pipefail
cd /opt/fitch-db/infra/db
export COMPOSE_FILE=compose.yaml:compose.aws.yaml
F=/var/backups/fitch-db/<백업 이름>
db() { docker compose exec -T -u postgres db "$@"; }
db psql -X -q -d postgres < "$F.roles.sql" 2>&1 | grep -v 'already exists' || true
db createdb -T template0 fitch_restore < /dev/null
db pg_restore --exit-on-error -d fitch_restore < "$F.dump"
db psql -X -q -v ON_ERROR_STOP=1 -d postgres <<'SQL'
SELECT pg_terminate_backend(pid) FROM pg_stat_activity WHERE datname IN ('fitch', 'fitch_restore') \g /dev/null
ALTER DATABASE fitch RENAME TO fitch_before_restore;
ALTER DATABASE fitch_restore RENAME TO fitch;
SQL
bash db.sh migrate < /dev/null
bash db.sh verify < /dev/null
EOS
```

## 되돌리기

DB는 앱과 분리되어 있어 멈춰도 지금 서비스에는 영향이 없다. 볼륨과 백업은 남는다.

```bash
sudo rm -f /etc/cron.d/fitch-db
sudo bash -c 'cd /opt/fitch-db/infra/db && docker compose -f compose.yaml -f compose.aws.yaml stop db'
```

다시 켜려면 `db.sh up`과 6번의 자동 실행을 켠다.

## 비용

필수 구축에 새 AWS 자원은 없다. EC2 유형, EBS, 보안 그룹, CloudFormation을 바꾸지 않는다. 늘어나는 것은 S3 백업 보관과 로그뿐이다(알람은 선택). 백업 하나가 100MB라도 최대 44일치가 약 4.4GB이고, S3 표준 요금을 GB당 월 0.025달러로 보면 월 약 0.11달러다. 요금은 추정이며 실제 청구액은 확인하지 않았다.

## 앱 연결

> 2027-01-03 서버에 배포했다(앱 `6d336d7`). FastAPI가 공용 DB의 수출 실적과 예측을 읽는 것을 확인했다.

| 앱 | 계정 | 환경변수 | 연결 수 |
|---|---|---|---|
| Django | `service_app` | `DJANGO_DATABASE_ENABLED=1`, `DATABASE_URL` | 최대 16(worker 2 × thread 8) |
| FastAPI | `reader_app` | `REFERENCE_DATABASE_URL` | 최대 5 |

- `compose.aws.yaml`의 `web`과 `backend`는 외부 네트워크 `fitch-db`에 들어가 `db:5432`로 접속한다.
- `deploy.sh`가 `SERVICE_PASSWORD`와 `READER_PASSWORD`로 주소를 만든다. 예전 `/fitch/dev/DATABASE_URL`과 관리자·적재 비밀번호는 `.env`에 쓰지 않는다.
- 앱 배포는 migrate를 실행하지 않는다.
- FastAPI 코드는 `backend/app/core/database.py`의 `reference_db()`로만 읽는다. 읽기 전용이고 조회 하나는 10초까지다.

### 배포

배포하면 회원가입, 로그인, `/admin/` 주소가 외부에 열리므로 먼저 팀에 알린다. 관리자 계정은 만들지 않는다.

1. `sudo bash /opt/fitch-db/infra/db/db.sh backup`
2. `sudo bash /opt/fitch-db/infra/db/db.sh verify`에 `[다름]`이 없는지 본다.
3. `sudo FITCH_COMMIT=<dev2 커밋> bash /opt/fitch/infra/aws/deploy.sh dev2`

컨테이너를 바꾸기 전에 두 앱이 DB를 읽는지 확인한다. 실패하면 기존 서비스를 그대로 둔다. 바꾼 뒤의 확인이 실패하면 이전 버전으로 되돌린다.

배포 뒤 `/opt/fitch`에서 `sudo docker compose exec -T web python manage.py check_database`와 `sudo docker compose exec -T web python manage.py check_backend --require-data`로 다시 볼 수 있다.

비밀번호를 바꾸면 `db.sh passwords` 뒤에 앱도 다시 배포한다.

## 실제 서버 결과 (2026-12-31)

| 항목 | 값 |
|---|---|
| 만든 시각 | 2026-12-31 01:31 (KST) |
| DB 코드 | `e193ac31a63a555841ddf4f1faec27713c5c2e5d` (PR #212 병합 커밋), `/opt/fitch-db` |
| 앱 | `47ade91` 그대로 |
| 버전 | PostgreSQL 17.12, pgvector 1.0.0, pg_trgm 1.6 |
| 컨테이너, 볼륨 | `fitch-db-db-1`, `fitch-db-data` |

| 항목 | 결과 |
|---|---|
| 마이그레이션 26개 | PASS. 접속한 곳이 새 DB 컨테이너인 것을 먼저 확인했다 |
| 표 43(참조 30, 서비스 13), 컬럼 486, View 6, PK 43, FK 107, UNIQUE 31, CHECK 132, 인덱스 127 | PASS. 같은 커밋으로 로컬에 만든 스키마와 타입, 정의, 권한의 해시까지 같음 |
| 벡터 컬럼, AI 중복 방지 | PASS. `paper_chunk.embedding` `halfvec(512)`, `unique_run_request` |
| 데이터 | PASS. 기준값 34행(관할 16, 국가 15, 제품 유형 3) 외 0행 |
| 계정별 접속, 막혀야 하는 작업 5개 | PASS |
| 외부 접속 차단(22, 80, 5432, 7687, 8000, 8001) | PASS. 보안 그룹은 전과 같이 CloudFront의 80만 허용 |
| 앱 컨테이너의 서버 권한 차단 | PASS. hop limit 2 → 1 |
| 백업, S3 암호화(`AES256`), 임시 DB 복원 | PASS. `fitch-20261230T163824Z`, 244KB |
| 백업 공개 차단 | PASS. S3 주소 403, CloudFront 주소 404 |
| 백업이 없을 때 감지 | PASS. `PROBLEM 백업없음`, 백업 뒤 `OK` |
| DB 컨테이너 재시작 뒤 자료 유지 | PASS |
| CloudWatch 로그(`postgres`, `db-monitor`) | PASS |
| SSM 터널 | PASS. CloudShell에서 PostgreSQL 응답까지 확인. 팀원 PC에서는 NOT RUN |
| 기존 서비스 | PASS. 사이트 200, 로그인이 필요한 화면은 로그인으로 이동, 앱의 DB 설정 0개, 오류 로그 0건 |
| 자원 | DB 메모리 38~55MB(자료 없음), DB 크기 11MB. 서버 메모리 6.7GB 여유, 디스크 20% 사용 |
| 매일 자동 백업 | 켰다. 첫 실행 결과는 NOT RUN. 후속으로 확인한다 |
| 서버 전체 재부팅, 앱 재배포와 롤백, S3 장애, 실제 복구 | NOT RUN. 로컬에서만 확인. Docker와 cron이 부팅 때 켜지는 설정은 확인했다 |
| 팀원 IAM 정책, 알람 | NOT RUN. 만들지 않았다 |

남은 위험: DB와 앱이 서버 한 대를 함께 쓴다. 서버가 고장 나면 둘 다 멈추고, 마지막 백업 이후 자료(최대 하루치)를 잃을 수 있다. 자료를 적재하면 메모리와 백업 크기를 다시 잰다.

## 로컬 시험 결과

로컬 Docker 안에 서버와 같은 구성을 만들어 `dev2` `47ade91` 앱과 함께 시험했다(2026-12-31). AWS는 가짜로 대신했다.

| 항목 | 결과 |
|---|---|
| 마이그레이션, 다시 실행 | PASS. 두 번째는 `No migrations to apply` |
| ERD v5와 비교 | PASS. `19-postgresql-ddl.sql`과 1,651줄이 모두 같음. DBML·Mermaid·정의서와 컬럼 486개의 타입, FK 107개가 모두 같음. NULL 여부는 DBML, 기본값은 정의서(참조 표)로 비교 |
| 표 43, 컬럼 486, View 6, PK 43, FK 107, UNIQUE 31, CHECK 132, 인덱스 127 | PASS |
| 데이터 | PASS. 기준값 외 0행 |
| 계정별 권한, 비밀번호 없는 접속과 `postgres` 네트워크 접속 거부 | PASS |
| 비밀번호 교체(`passwords`) | PASS. 예전 비밀번호는 거부됨 |
| 강제 종료, `down -v`, 서버 재시작 뒤 자료 유지 | PASS |
| 백업, 네트워크 없는 임시 DB에 복원, 깨진 백업 감지 | PASS |
| S3 장애 | PASS. 서버 파일은 남고 `status`와 `report`가 문제로 표시 |
| 실제 복구 절차(같은 서버, 빈 서버) | PASS |
| 앱 재배포와 DB의 독립 | PASS. 기존 `deploy.sh` 그대로. DB 컨테이너가 바뀌지 않음 |
| 부하(동시 40개 연결, 25초) | PASS. DB 메모리 약 510MB, 앱 응답 0.6초 이내. 서버보다 빠른 PC에서 잰 값 |
