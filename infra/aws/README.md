# AWS 배포

서울 리전에 개발 서버 1대를 만들고 CloudFront 기본 주소(`https://xxxx.cloudfront.net`)로 연다.

```text
브라우저 ─HTTPS→ CloudFront ─HTTP→ EC2 [Nginx → Django → FastAPI, Neo4j] ─SSL→ Supabase
```

| 파일 | 역할 |
|---|---|
| `network.yaml` | 스택 `fitch-network`: VPC 1개, 서브넷 1개. 처음 한 번만 만든다. |
| `dev.yaml` | 스택 `fitch-dev`: EC2, 고정 IP, CloudFront, S3, 로그, 알림 |
| `deploy.sh` | 서버에서 실행하는 배포 명령 |
| `../../compose.aws.yaml` | 서버 전용 Compose 설정. 로그를 CloudWatch로 보낸다. |

## 1. 비밀 값 넣기

Systems Manager → Parameter Store에서 등급 **표준**, 유형 **SecureString**으로 만든다. 값은 GitHub, 메신저, 이슈에 적지 않는다.

| 이름 | 값 |
|---|---|
| `/fitch/dev/DJANGO_SECRET_KEY` | 새로 만든 임의 값 |
| `/fitch/dev/INTERNAL_API_KEY` | 새로 만든 임의 값 |
| `/fitch/dev/NEO4J_PASSWORD` | 새로 만든 임의 값. 첫 배포 뒤에는 여기만 바꿔도 Neo4j 비밀번호가 바뀌지 않는다. |
| `/fitch/dev/DATABASE_URL` | Supabase **Session pooler** 주소 + `?sslmode=require` |

쓸 때만 넣는 값도 같은 자리에 만든다. `deploy.sh`는 `/fitch/dev/` 아래의 값을 모두 서버 `.env`로 옮기고, `compose.yaml`에 적힌 값만 컨테이너로 전달된다.

| 이름 | 넣는 시점 |
|---|---|
| `/fitch/dev/FITCH_DATABASE_URL` | 참조 표 18개를 읽는 **읽기 전용 계정** 주소. 성분·시장·제조사 조회 API(#151)를 합친 뒤 |
| `/fitch/dev/NEO4J_URI` | `bolt://neo4j:7687`. Neo4j에 자료를 넣은 뒤 |
| `/fitch/dev/EMBED_MODEL_HOST_DIR` | 서버에 올린 임베딩 모델 폴더. 논문 검색을 켤 때 |

임의 값 만들기: `python -c "import secrets; print(secrets.token_urlsafe(48))"`

`DJANGO_ALLOWED_HOSTS`, `DJANGO_CSRF_TRUSTED_ORIGINS`, `ORIGIN_VERIFY`는 `fitch-dev` 스택이 자동으로 만든다.

## 2. 스택 만들기

CloudFormation → 스택 생성 → 새 리소스 사용 → 템플릿 파일 업로드. 리전이 **서울**인지 먼저 확인한다.

1. `network.yaml`, 스택 이름 `fitch-network`
2. `dev.yaml`, 스택 이름 `fitch-dev`
   - `AlarmEmail`: 알림받을 이메일. 도착한 확인 메일의 링크를 눌러야 알림이 온다.
   - `InstanceType`: 기본 `t3.large`. 무료 플랜에서 막히면 `m7i-flex.large`
   - `CloudFrontPrefixListId`: VPC → 관리형 접두사 목록에서 `com.amazonaws.global.cloudfront.origin-facing`의 ID와 같은지 확인한다.
   - 마지막 화면에서 IAM 리소스 생성 확인을 체크한다.

`출력` 탭의 `SiteUrl`이 서비스 주소다. 배포 전에는 오류 화면이 나온다.

## 3. 배포

`출력` 탭의 `ServerConnect`로 서버에 접속한다. 첫 배포 전에는 팀에 알린다. 공용 Supabase에 Django 테이블이 생긴다.

처음 한 번:

```bash
sudo cloud-init status --wait
```
```bash
sudo git clone https://github.com/SKNETWORKS-FAMILY-AICAMP/SKN36-FINAL-1TEAM.git /opt/fitch
```

배포할 때마다 (`dev` 브랜치의 최신 코드):

```bash
sudo bash /opt/fitch/infra/aws/deploy.sh
```

다른 브랜치를 시험하려면 끝에 이름을 붙인다: `deploy.sh feat/150-web-aws-deploy`

새 버전이 켜지지 않으면 마지막으로 성공한 버전으로 자동으로 되돌린다. **DB 변경은 되돌리지 않으므로**, 칸을 지우거나 이름을 바꾸는 마이그레이션은 두 번에 나눠 배포한다(새 칸 추가 → 코드 교체 → 옛 칸 삭제).

## Neo4j 접속 (자료 적재)

Neo4j는 외부에 열지 않는다. 팀원 컴퓨터에 AWS CLI와 [Session Manager 플러그인](https://docs.aws.amazon.com/systems-manager/latest/userguide/session-manager-working-with-install-plugin.html)을 설치하고 본인 IAM 계정으로 로그인한 뒤, 아래 두 명령을 창 두 개에서 켜 둔다. `i-xxxx`는 `출력` 탭의 `ServerId`다. 로컬 Neo4j가 켜져 있으면 포트가 겹치므로 먼저 끈다.

```powershell
aws ssm start-session --region ap-northeast-2 --target i-xxxx --document-name AWS-StartPortForwardingSession --parameters "portNumber=7474,localPortNumber=7474"
```
```powershell
aws ssm start-session --region ap-northeast-2 --target i-xxxx --document-name AWS-StartPortForwardingSession --parameters "portNumber=7687,localPortNumber=7687"
```

http://localhost:7474 를 열고 아이디 `neo4j`, `/fitch/dev/NEO4J_PASSWORD` 값으로 로그인한다. 적재 프로그램은 `bolt://localhost:7687`로 연결한다.

## 문제가 생기면

서버에서 `cd /opt/fitch` 후 실행한다. 로그는 CloudWatch의 `/fitch/dev`에서도 볼 수 있다(14일 보관).

| 증상 | 확인할 것 |
|---|---|
| 배포가 중단됨 | 화면의 `[실패]`와 `[중단]`에 나온 설명, CloudWatch의 `/fitch/dev` |
| 502, 504 | `sudo docker compose ps`, `sudo docker compose logs --tail 50 web` |
| 403 | `sudo bash infra/aws/deploy.sh`를 다시 실행 |
| DB 연결 실패 | Supabase 프로젝트가 멈췄는지, `DATABASE_URL`이 Session pooler 주소인지 |
| Docker나 AWS CLI가 없음 | `sudo tail -50 /var/log/cloud-init-output.log` |

## 비용과 정리

- 안 쓸 때는 EC2 → 인스턴스 **중지**. 다시 시작하면 주소와 데이터가 그대로이고 서비스도 자동으로 켜진다. 중지해도 디스크와 고정 IP 요금은 나온다.
- 인스턴스를 **종료**하지 않는다. Neo4j 데이터가 서버 디스크에 있다.
- `fitch-dev`를 수정할 때 변경 세트에서 `Server`가 **교체(Replacement)** 로 나오면 실행하지 않는다. 새 Ubuntu 이미지가 나와도 교체로 바뀔 수 있다.
- 모두 지울 때는 EC2 종료 방지를 끄고 `fitch-dev`, `fitch-network` 순서로 삭제한다. S3 버킷은 남으므로 따로 지운다.

## 알아둘 점

- 도메인이 없어 CloudFront와 EC2 사이는 HTTP다. 보안 그룹은 CloudFront에서 온 연결만 받고, Nginx는 우리 CloudFront가 붙인 `X-Origin-Verify` 값을 확인한다. 도메인이 생기면 이 구간도 HTTPS로 바꾼다.
- SSH(22번), FastAPI, Neo4j는 외부에 열지 않는다.
- 기다리는 시간은 안쪽이 먼저 끝난다: FastAPI 45초(예정) → Django 50초 → gunicorn · Nginx · CloudFront 60초
- 메모리 8GB를 Neo4j 약 1.5GB, 임베딩 0.4~0.9GB, 리랭커 2GB, 웹·연산 서버가 나눠 쓴다. 리랭커를 켠 뒤 `docker stats`로 확인한다.
- S3 버킷은 만들어 두기만 했다. 아직 서비스가 쓰지 않는다.
