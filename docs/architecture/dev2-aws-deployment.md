# dev2 AWS 배포

이슈 #204. 기존 AWS를 그대로 쓰고, 서버에서 실행하는 프로그램만 예전 `dev`에서 `dev2`로 바꾼다.

> **상태: 배포 완료.** 2026-12-30 23:17(한국 시간)에 `dev2` `47ade91`을 배포했고, 예전 Neo4j는 멈췄다. 결과는 맨 아래 [배포 후](#배포-후)에 있다. 예전 서비스로 되돌리는 방법은 7번이다.

**데이터베이스는 PostgreSQL + pgvector로 확정했고, Neo4j는 쓰지 않는다**(2026-12-30 팀 결정). 이번 배포에서는 어떤 DB도 연결하지 않는다.

## 이번에 배포하는 구조

```mermaid
flowchart LR
  B[브라우저] -->|HTTPS| CF[CloudFront] -->|HTTP + X-Origin-Verify| N
  subgraph EC2[EC2 t3.large 1대]
    N[Nginx :80] --> W[Django + React 정적 파일]
    W -->|X-Internal-Key| F[FastAPI]
    OLD[예전 Neo4j: 멈춤, 되돌리기용으로만 보존]
  end
  N & W & F --> LOG[CloudWatch Logs]
  PS[Parameter Store] -->|배포할 때만| EC2
```

## 앞으로의 목표 구조

아직 연결하지 않았다. 별도 이슈에서 진행한다.

```mermaid
flowchart LR
  B[브라우저] --> CF[CloudFront] --> N[Nginx] --> W[Django: 화면·저장]
  W --> F[FastAPI: 조회·계산]
  W -.-> PG[(PostgreSQL + pgvector)]
  F -.-> PG
  P[데이터 자동화 파이프라인] -.-> PG
  F -.-> AI[sLLM · Agent · RAG · Rule Engine]
```

| 구분 | 구성 |
|---|---|
| 이번 배포 | Nginx, Django, FastAPI, React, 기존 AWS. DB 없음 |
| 후속 구축 | PostgreSQL, pgvector, 데이터 자동화, sLLM, Agent, RAG, Rule Engine |
| 예전 서비스에만 남은 자원 | Neo4j 컨테이너·이미지·볼륨, `/fitch/dev/NEO4J_PASSWORD`. 새 구조의 일부가 아니라 되돌리기용이다 |

| AWS 자원 | 이번 배포에서 |
|---|---|
| `fitch-network`, `fitch-dev` 스택, VPC, 보안 그룹, IAM, 고정 IP | 바꾸지 않는다 |
| CloudFront | 바꾸지 않는다. 화면은 캐시하지 않고, `/static/*`은 60초만 캐시하므로 캐시를 지울 필요가 없다 |
| S3 | 지금도 쓰지 않는다. 정적 파일은 Django 이미지에 들어 있다 |
| Parameter Store | 바꾸지 않는다. 예전 DB, Neo4j 값도 그대로 둔다 |
| EC2 | 컨테이너 3개(Nginx, Django, FastAPI)만 새로 만든다 |

새 AWS 자원을 만들지 않으므로 고정 비용은 늘지 않는다.

## 배포 스크립트가 하는 일

`infra/aws/deploy.sh dev2`

1. `dev2` 최신 코드를 받는다. `FITCH_COMMIT`을 주면 그 커밋이 아닐 때 멈춘다.
2. Parameter Store에서 필요한 값 5개만 서버 `.env`에 쓴다. 예전 DB와 Neo4j 값은 옮기지 않는다.
3. 이미지를 만들고, 새 이미지가 켜질 수 있는지 본다. **여기까지는 기존 서비스가 계속 동작한다.**
4. 컨테이너를 바꾼다.
5. 응답, CloudFront 우회 차단, Django–FastAPI 연결을 확인한다. 실패하면 이전 버전으로 자동으로 되돌린다.

migrate, DB 연결, 자료 적재, 수집, 모델 실행은 하지 않는다.

## 1. 서버 접속

CloudFormation → 리전 **서울** → `fitch-dev` → **출력** 탭 → `ServerConnect` 주소를 연다. 2번의 첫 블록을 뺀 나머지 명령은 모두 이 창(EC2 Linux)에서 실행한다.

## 2. 점검 (읽기만 한다)

비밀 값은 출력하지 않는다. 먼저 AWS 콘솔 오른쪽 위 리전을 **서울**로 두고, 위쪽 메뉴의 CloudShell(`>_`)에서 AWS 자원을 본다.

```bash
export AWS_PAGER="" AWS_DEFAULT_REGION=ap-northeast-2
echo "== 스택"; aws cloudformation describe-stacks --query "Stacks[?starts_with(StackName,'fitch')].[StackName,StackStatus]" --output text
echo "== 서버"; aws ec2 describe-instances --filters Name=tag:Name,Values=fitch-dev --query "Reservations[].Instances[].[InstanceId,InstanceType,State.Name]" --output text
echo "== Session Manager"; aws ssm describe-instance-information --query "InstanceInformationList[].[InstanceId,PingStatus]" --output text
echo "== 열린 포트"; aws ec2 describe-security-groups --filters Name=tag:aws:cloudformation:stack-name,Values=fitch-dev --query "SecurityGroups[].IpPermissions[].[FromPort,ToPort,PrefixListIds[0].PrefixListId,IpRanges[0].CidrIp]" --output text
echo "== CloudFront"; aws cloudfront list-distributions --query "DistributionList.Items[].[DomainName,Status,Enabled]" --output text
echo "== 설정 이름"; aws ssm describe-parameters --parameter-filters Key=Path,Values=/fitch/dev --query "Parameters[].[Name,Type]" --output text
echo "== 알람"; aws cloudwatch describe-alarms --query "MetricAlarms[].[AlarmName,StateValue]" --output text
echo "== 로그"; aws logs describe-log-streams --log-group-name /fitch/dev --order-by LastEventTime --descending --max-items 5 --query "logStreams[].logStreamName" --output text
```

다음으로 서버(EC2 Linux)에서 실행한다. 줄마다 `;`로 끝나므로 붙여 넣다가 줄바꿈이 사라져도 실행된다.

```bash
sudo bash -c '
cd /opt/fitch; N=skn36-fitch-neo4j-1;
echo "== 코드"; git log -1 --format="%H %cd %s"; git branch -r --contains HEAD; git status --short | head;
echo "== 마지막 성공 배포"; cat /var/lib/fitch/commit 2>/dev/null || echo "기록 없음";
echo "== 버전"; docker --version; docker compose version;
echo "== 컨테이너"; docker ps -a --format "{{.Names}} | {{.Image}} | {{.Status}} | {{.Ports}}";
echo "== 재시작 횟수와 정책"; docker inspect -f "{{.Name}} {{.RestartCount}} {{.HostConfig.RestartPolicy.Name}}" $(docker ps -aq);
echo "== 이미지"; docker image ls --format "{{.Repository}}:{{.Tag}} {{.ID}} {{.Size}}";
echo "== 볼륨"; docker volume ls;
echo "== Neo4j 저장 위치와 네트워크"; docker inspect -f "{{range .Mounts}}{{.Name}} -> {{.Destination}}{{println}}{{end}}{{range \$k, \$v := .NetworkSettings.Networks}}{{\$k}}{{println}}{{end}}" $N;
echo "== Neo4j 자료 크기"; du -sh /var/lib/docker/volumes/skn36-fitch_neo4j-data/_data/databases/* 2>/dev/null || echo "확인 못 함";
echo "== Neo4j에 연결된 수(0이면 쓰는 곳 없음)"; nsenter -t "$(docker inspect -f "{{.State.Pid}}" $N)" -n ss -Htn state established "( sport = :7687 or sport = :7474 )" | wc -l;
echo "== FastAPI의 Neo4j 주소"; if [ -n "$(docker exec skn36-fitch-backend-1 printenv NEO4J_URI)" ]; then echo "설정됨"; else echo "비어 있음(사용 안 함)"; fi;
echo "== 자원"; uptime; free -m; df -h /; docker system df; docker stats --no-stream --format "{{.Name}} {{.CPUPerc}} {{.MemUsage}}";
echo "== 설정 이름(값은 숨김)"; cut -d= -f1 .env | grep -v "^#";
echo "== 예약 작업"; crontab -l 2>/dev/null || echo "root cron 없음"; ls /etc/cron.d /etc/cron.daily 2>/dev/null; systemctl list-timers --all --no-pager 2>/dev/null | head -20;
echo "== FastAPI 상태"; docker exec skn36-fitch-web-1 python -c "import os,urllib.request as r; print(r.urlopen(os.environ[\"AI_SERVER_URL\"]+\"/openapi.json\", timeout=20).status)";
echo "== 직접 접속(403이면 정상)"; curl -s -o /dev/null -w "%{http_code}\n" http://127.0.0.1/health/;
'
```

| 항목 | 정상 | 다르면 |
|---|---|---|
| 코드, 마지막 성공 배포 | 두 커밋이 같다 | 배포가 중간에 멈춘 상태다. 백업하기 전에 원인을 찾는다 |
| 컨테이너 | `nginx`, `web`, `backend`가 `Up`. `neo4j`는 2026-12-30에 멈춰서 `Exited`가 정상이다 | `docker logs --tail 50 <이름>` |
| 재시작 횟수와 정책 | `0 unless-stopped` | 횟수가 계속 늘면 로그를 본다 |
| Neo4j에 연결된 수 | `0` | 누가 쓰는지 확인할 때까지 Neo4j를 멈추지 않는다 |
| FastAPI의 Neo4j 주소 | `비어 있음(사용 안 함)` | 예전 서비스가 Neo4j를 쓰고 있다. 배포는 할 수 있다 |
| 자원 | 디스크 여유 8GB 이상 | 부족하면 배포 스크립트가 쓰지 않는 이미지와 빌드 캐시를 지운다 |
| FastAPI 상태 / 직접 접속 | `200` / `403` | `docker logs --tail 50 skn36-fitch-backend-1` / Nginx 설정 확인 |

## 3. 백업

기존 이미지, 커밋, 설정, Neo4j의 실행 상태와 재시작 정책을 root만 읽을 수 있는 폴더에 남긴다. DB에는 접속하지 않는다.

```bash
sudo bash -c '
set -e; umask 077; cd /opt/fitch;
B=/var/backups/fitch-before-dev2;
if [ -e "$B" ]; then echo "이미 백업이 있습니다: $B"; exit 1; fi;
mkdir -p "$B";
git rev-parse HEAD > "$B/commit";
cp .env "$B/env";
if [ -d /var/lib/fitch ]; then cp -a /var/lib/fitch "$B/last-good"; fi;
for n in web backend; do docker tag "$(docker inspect -f "{{.Image}}" skn36-fitch-$n-1)" "skn36-fitch-$n:before-dev2"; done;
docker inspect -f "{{.State.Status}} {{.HostConfig.RestartPolicy.Name}}" skn36-fitch-neo4j-1 > "$B/neo4j";
docker ps -a > "$B/containers.txt"; docker image ls > "$B/images.txt"; docker volume ls > "$B/volumes.txt";
echo "백업 완료: $(cat "$B/commit") / Neo4j: $(cat "$B/neo4j")"; ls -l "$B";
docker image ls --filter reference="skn36-fitch-*:before-dev2";
'
```

`백업 완료`, `Neo4j: running unless-stopped`와 이미지 2개(`web`, `backend`)가 나와야 한다. 이미 백업이 있으면 덮어쓰지 않고 멈춘다.

## 4. 배포

`<커밋 SHA>`는 승인한 `dev2` 커밋이다. 브랜치 이름 `dev2`를 꼭 적는다. 서버에 있는 예전 스크립트의 기본값은 `dev`다.

```bash
sudo FITCH_COMMIT=<커밋 SHA> bash /opt/fitch/infra/aws/deploy.sh dev2
```

마지막에 `배포가 끝났습니다`가 나오면 성공이다. `orphan containers` 경고는 예전 Neo4j를 남겨 두었다는 뜻이라 정상이다.

| 출력 | 뜻 |
|---|---|
| `[중단]` | 컨테이너를 바꾸기 전에 멈췄다. 기존 서비스는 그대로다. 단, 서버의 코드와 `.env`는 새것일 수 있으니 `docker compose` 명령을 직접 쓰지 말고, 다시 배포하거나 7번을 실행한다 |
| `[실패]` 뒤 `이전 버전으로 되돌렸습니다` | 새 버전이 켜지지 않아 자동으로 복구했다 |
| `이전 버전도 켜지지 않습니다` | 7번으로 직접 되돌린다 |

## 5. 배포 확인

```bash
sudo bash -c '
cd /opt/fitch
echo "코드: $(git rev-parse HEAD)"; echo "성공 기록: $(cat /var/lib/fitch/commit)"
docker compose ps
docker compose exec -T web python manage.py check_backend
for s in web backend; do echo "$s의 DB 설정 수: $(docker compose exec -T $s env | grep -ciE "DATABASE|NEO4J|SUPABASE")"; done
docker compose logs --since 10m web backend | grep -ciE "traceback|migrat|psycopg" || true
free -m; df -h /; docker stats --no-stream
'
```

DB 설정 수는 둘 다 `0`이어야 한다. 공용 DB를 연결한 버전부터는 `web` 2개, `backend` 1개가 정상이다([앱 연결](ec2-postgresql.md#앱-연결)).

## 6. 예전 Neo4j 중지

새 서비스는 Neo4j를 쓰지 않으므로 메모리를 돌려받기 위해 멈춘다. **5번 확인과 화면 확인이 끝나고, 배포 승인에 중지가 포함됐을 때만** 한다. 팀원이 SSM으로 접속해 쓰는지도 먼저 물어본다. 연결 수는 그 순간의 값이라 가끔 쓰는 사람은 알 수 없다.

```bash
sudo bash -c '
set -eo pipefail; cd /opt/fitch;
N=skn36-fitch-neo4j-1; B=/var/backups/fitch-before-dev2;
if [ ! -s "$B/neo4j" ]; then echo "[중단] 3번 백업이 없습니다."; exit 1; fi;
if docker compose config --services | grep -qx neo4j; then echo "[중단] 아직 예전 서비스입니다."; exit 1; fi;
docker compose exec -T web python manage.py check_backend;
C=$(nsenter -t "$(docker inspect -f "{{.State.Pid}}" $N)" -n ss -Htn state established "( sport = :7687 or sport = :7474 )" | wc -l);
if [ "$C" != 0 ]; then echo "[중단] Neo4j에 연결된 곳이 $C개 있습니다. 누가 쓰는지 먼저 확인하세요."; exit 1; fi;
free -m; docker stop -t 60 $N;
docker inspect -f "{{.Name}} {{.State.Status}} {{.HostConfig.RestartPolicy.Name}}" $N; docker volume ls; free -m;
'
```

- 백업이 없거나, 아직 예전 서비스이거나, 연결된 곳이 있으면 `[중단]`을 내고 멈추지 않는다.
- 마지막에 `exited unless-stopped`가 나와야 한다. 정책이 `unless-stopped`라 직접 멈춘 컨테이너는 서버나 Docker를 다시 켜도 켜지지 않는다. 정책을 바꿀 필요가 없다.
- 컨테이너, 이미지, 볼륨은 지우지 않는다. 되돌리기(7번)를 하면 다시 켜진다.
- 줄어든 메모리는 중지 전후 `free -m`으로 확인한다.

**완전히 지우는 시점.** `dev2`가 안정되고 예전 `dev`로 되돌릴 일이 없다고 팀이 정한 뒤, 별도 승인을 받아 정리한다. 그때 함께 정리할 후보: Neo4j 컨테이너·이미지·볼륨, `/fitch/dev/NEO4J_PASSWORD`, 이미지 태그 `before-dev2`, `dev.yaml`의 Neo4j 설명 2곳(설명뿐이라 동작과 관계없다), 2026-12-30 점검에서 보인 쓰지 않는 `postgres:17-alpine` 이미지.

## 7. 되돌리기

아래 중 하나면 되돌린다: 502·503·504가 계속됨, 주요 화면이 열리지 않음, 컨테이너 반복 재시작, 메모리 부족, 직접 접속이 403이 아님.

3번에서 만든 백업으로 되돌린다. 이미지를 다시 만들지 않고 **migrate도 실행하지 않는다.** `deploy.sh dev`는 기존 Supabase에 migrate를 실행하므로 쓰지 않는다. 되돌린 예전 서비스는 원래대로 Supabase에 다시 연결된다. 멈춘 Neo4j는 백업할 때의 실행 상태와 재시작 정책으로 돌아온다.

```bash
sudo bash -c '
set -e; cd /opt/fitch;
B=/var/backups/fitch-before-dev2; N=skn36-fitch-neo4j-1;
git checkout --quiet --detach "$(cat "$B/commit")";
install -m 600 "$B/env" .env;
if [ -d "$B/last-good" ]; then mkdir -p /var/lib/fitch; cp -a "$B/last-good/." /var/lib/fitch/; fi;
for n in web backend; do for t in latest last-good; do docker tag "skn36-fitch-$n:before-dev2" "skn36-fitch-$n:$t"; done; done;
docker compose up -d --no-build;
docker compose restart nginx;
read -r S P < "$B/neo4j"; docker update --restart "$P" $N > /dev/null; if [ "$S" != running ]; then docker stop $N; fi;
docker compose ps -a; docker inspect -f "Neo4j: {{.State.Status}} {{.HostConfig.RestartPolicy.Name}}" $N;
'
```

마지막 줄이 `Neo4j: running unless-stopped`여야 한다. 이어서 CloudFront 주소를 열어 화면을 확인한다. 정적 파일은 이미지에 들어 있어 함께 돌아오고, 캐시는 60초 뒤 바뀐다.

`docker compose down -v`, `docker system prune -a`, `docker volume prune`은 쓰지 않는다.

## 운영

| 할 일 | 방법 |
|---|---|
| 중지 / 시작 | `cd /opt/fitch && sudo docker compose stop` / `sudo docker compose start` |
| 로그 | CloudWatch → 로그 그룹 `/fitch/dev` → `nginx`, `web`, `backend` |
| 알람 | CloudWatch → 경보. 지금은 서버 상태 검사 1개뿐이다. 메모리와 디스크 알람은 없다 |
| 다시 배포 | 4번. 백업은 처음 한 번만 한다 |

## 이후 작업

아래는 방향만 적는다. 배포한 코드에는 #200의 표 정의와 마이그레이션 파일이 들어 있지만, 배포본에는 DB 설정이 없어 실행되지 않는다. 벡터 차원, 인덱스, 임베딩 모델은 이 이슈에서 정하지 않는다.

- PostgreSQL: 서비스 저장과 시장, 상품, 리뷰, 성분, 규제, 제조사 자료를 맡는다. DB는 같은 EC2에 만들었다(#211, [EC2 공용 PostgreSQL](ec2-postgresql.md)). 앱은 아직 연결하지 않았고, 연결 방법은 그 문서에 있다. migrate는 배포와 따로 실행한다.
- pgvector: 임베딩 저장과 유사도 검색을 맡는다. PostgreSQL 확장이라 서버나 컨테이너를 따로 만들지 않는다. 공용 DB에 켜져 있다.
- 자료 적재, 수집 자동화, API, AI 연결은 별도 이슈에서 한다.

### Neo4j 대신 다시 설계할 것

pgvector는 의미 검색만 대신한다. 나머지는 PostgreSQL 표와 SQL로 다시 설계해야 한다. 근거는 [통합 ERD의 Neo4j 정의서](integrated-erd/future-neo4j/10-neo4j-nodes-relationships.md)다. ERD 문서는 담당자가 수정 중이라 이 이슈에서 고치지 않았다.

| ERD v4에서 Neo4j가 맡던 일 | 바꿀 방향 |
|---|---|
| 논문 초록 조각과 의미 검색 (`PaperChunk`) | 조각 표와 pgvector. 새 표가 필요하다 |
| 논문 키워드 검색 | PostgreSQL 검색 기능. 방식은 정하지 않았다 |
| 논문과 성분 연결 (`RETRIEVED_FOR`) | 이미 있는 `paper_ingredient` 표의 JOIN |
| 성분 조합 근거 (`PAIR_EVIDENCE`) | 이미 있는 `ingredient_pair_evidence` 표의 JOIN. 성분 쌍은 방향이 없어 양쪽을 찾아야 한다. 승인된 근거는 아직 0건이다 |
| 두 DB의 버전 맞추기 (`GraphVersion`) | DB가 하나라 필요 없을 것으로 보인다. ERD에서 정한다 |

## 검증 결과

### 실제 서버 점검 (2026-12-30, 읽기만 함)

| 항목 | 결과 |
|---|---|
| 배포된 코드 | `6d31d0a` (PR #170 merge). 마지막 성공 배포와 같다 |
| 컨테이너 | `nginx`, `web`, `backend`, `neo4j` 4개 모두 실행 중, 재시작 0회 |
| Neo4j | `neo4j:5.26-community`, 서버 안(127.0.0.1)에서만 열림, 메모리 약 390MiB 사용 |
| FastAPI의 Neo4j 사용 | `.env`에 `NEO4J_URI`가 없어 예전 서비스도 연결하지 않는다 |
| 메모리 / 디스크 | 7.8GB 중 6.5GB 사용 가능 / 38GB 중 32GB 여유 |
| 자동 실행 | 우리 서비스의 예약 작업 없음. 우분투 기본 작업만 있다 |
| CloudFront 우회 접속 | 403으로 차단 |
| Neo4j 재시작 정책 | `unless-stopped` |
| Neo4j 자료 크기 | NOT RUN. 쓰는 팀원이 없고 내용도 필요 없다고 확인했다 |
| CloudShell 점검 | 스택 2개 `CREATE_COMPLETE`, `t3.large` 1대 실행 중, 80 포트는 CloudFront 목록만 허용, 알람 `OK`, 로그 기록 중 |

### 배포 예행연습 (2026-12-30)

배포 직전에 최종 커밋 `47ade91`로 다시 실행했다. 만들 수 없는 이미지와 점검에서 실패한 이미지 시나리오는 그 전 커밋으로 확인했고, 그 뒤 배포 스크립트는 바뀌지 않았다.

격리된 Docker 안에 운영 커밋 `6d31d0a`와 진짜 Neo4j 이미지로 예전 서버를 재현하고 이 문서의 명령을 그대로 실행했다. AWS 응답과 비밀 값은 가짜이고, 로그는 CloudWatch 대신 파일에 남겼다. **실제 AWS 검증이 아니다.**

| 항목 | 결과 |
|---|---|
| Django, FastAPI, 전처리 테스트, Ruff, React 빌드, Compose 설정 | PASS |
| Neo4j가 켜진 예전 서버에 배포 | PASS. 응답이 끊긴 시간 약 2~5초, Neo4j 컨테이너와 볼륨 그대로 |
| 승인하지 않은 커밋, 만들 수 없는 이미지, 점검에서 실패한 이미지 | PASS. 모두 컨테이너를 바꾸기 전에 멈춤 |
| 켜지지 않는 버전 | PASS. 자동 복구. 응답이 끊긴 시간 약 69초 |
| Neo4j 라이브러리, 환경변수, 컨테이너 없이 실행 | PASS |
| DB 포트(5432, 6543, 7687, 7474) 접속 시도 | PASS. 화면과 API를 여는 동안 0건 |
| 6번 중지 | PASS. 백업 전, 배포 전, 연결이 있을 때는 멈추지 않음. 중지 뒤 서비스 정상 |
| 중지 후 Docker 재시작, 다시 배포, 배포 실패 | PASS. Neo4j는 멈춘 상태 유지 |
| 7번 되돌리기 | PASS. 4초. Neo4j가 같은 컨테이너, 정책, 자료로 다시 켜짐. migrate 없음 |

### 배포 후

| 항목 | 내용 |
|---|---|
| 배포 | 2026-12-30 23:17:06 ~ 23:17:40 (한국 시간). 약 34초, 자동 롤백 없음. 실제로 응답이 끊긴 시간은 재지 않았다 |
| 예전 커밋 | `6d31d0a50e4df18c8a528e999bf96a103e33ce9b` (`dev`) |
| 새 커밋 | `47ade91acfcfc515f7399784e6c0b296675f8009` (`dev2`, #205·#206·#207 포함) |
| 백업 | 서버 `/var/backups/fitch-before-dev2`, 이미지 태그 `before-dev2` (web `e78523075a98`, backend `bb0264f4b725`) |
| 실행 중인 이미지 | web `66f6799082fd`, backend `c837788ebe6f` |

3번으로 백업하고, 커밋·백업·DB 설정을 점검한 뒤 `FITCH_COMMIT`을 넣은 4번 명령으로 배포했다.

| 검증 | 결과 |
|---|---|
| 메인, 시장 인텔리전스, 소비자 신호, 로그인, 회원가입 | PASS. 화면 정상, 콘솔 오류 0건. 모바일(375px)은 시장 화면만 확인했고 넘침 없음 |
| 새 버전 표시 | PASS. 예전 화면 문구가 없고 "연동 준비 중"이 나온다 |
| 이미지, CSS, JS, 폰트 | PASS. 30개 모두 200 |
| Django–FastAPI 연결 | PASS |
| 로그인이 필요한 화면과 API | PASS. `/app/*`는 로그인으로 이동(302), `/api/projects/`와 `/api/me/`는 401 |
| 성분 랩실, 제조사 추천, 마케팅 캘린더, 워크스페이스 내부 | BLOCKED. 회원 DB가 없어 로그인할 수 없다 |
| HTTPS, CSRF, CORS, 쿠키, DEBUG | PASS. HTTP는 301, 토큰 없는 로그인 요청 403, 다른 사이트 허용 없음, `Secure`, `DEBUG=False` |
| FastAPI 외부 노출 | PASS. `/internal/status`, `/docs`, `/openapi.json` 404 |
| EC2 직접 접속 | PASS. 80, 8000, 8001, 7474, 7687 모두 응답 없음. 서버 안에서 CloudFront를 거치지 않은 요청은 403 |
| DB | PASS. 컨테이너의 DB 설정 0개, DB 포트 연결 0건(점검한 순간), 실행 프로그램은 gunicorn과 uvicorn뿐 |
| CloudWatch | PASS. 세 서비스 로그 기록 중, 오류 로그 0건, 알람 `OK` |
| 컨테이너 | PASS. 재시작 0회 |
| 새 AWS 자원 | 스택 2개와 서버 1대 그대로. 실제 청구 금액은 확인하지 않았다 |

| 자원 | 배포 전 | 배포 후 | Neo4j 중지 후 |
|---|---|---|---|
| 메모리 사용 (`free -m`) | 1,278MB | 1,282MB | 890MB |
| 디스크 사용 | 6.2GB | 6.6GB | 재지 않음 |
| 부하 평균 (1분) | 0.00 | 0.09 | 재지 않음 |

**Neo4j 중지:** 배포 확인 뒤 6번 명령으로 멈췄다. 연결 0건, `exited unless-stopped`, 볼륨 2개 보존. 중지 직전 1,269MB에서 직후 894MB로 약 375MB 줄었다. 중지 뒤에도 사이트와 Django–FastAPI 연결은 정상이다. 서버 재부팅 뒤 꺼진 상태로 남는지는 예행연습에서만 확인했다.

실제 서버에서 롤백은 실행하지 않았다. 필요하지 않았고, 예행연습에서만 확인했다.
