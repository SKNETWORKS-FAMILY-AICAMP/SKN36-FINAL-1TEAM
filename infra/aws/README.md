# AWS 배포

> `dev2`의 이 구성은 **실제 AWS에 배포해 확인하지 않았다.** 이미 스택이 있으면 2번은 건너뛴다.

서울 리전에 개발 서버 1대를 만들고 CloudFront 기본 주소(`https://xxxx.cloudfront.net`)로 연다.

```text
브라우저 ─HTTPS→ CloudFront ─HTTP→ EC2 [Nginx → Django → FastAPI]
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

예전 배포에서 넣은 `DATABASE_URL`, `NEO4J_PASSWORD` 같은 값은 지우지 않는다. `deploy.sh`는 위 두 값, 스택이 만든 값 3개, 공용 DB의 `db/SERVICE_PASSWORD`와 `db/READER_PASSWORD`로 만든 주소만 서버 `.env`에 쓴다.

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

`출력` 탭의 `ServerConnect`로 서버에 접속한다. 배포 전에는 팀에 알린다. 공용 DB에 연결하지만 바꾸지는 않는다.

처음 한 번:

```bash
sudo cloud-init status --wait
```
```bash
sudo git clone https://github.com/SKNETWORKS-FAMILY-AICAMP/SKN36-FINAL-1TEAM.git /opt/fitch
```

배포할 때마다 (`dev2` 브랜치의 최신 코드):

```bash
sudo bash /opt/fitch/infra/aws/deploy.sh dev2
```

예전 `dev`가 배포된 서버에서는 처음 한 번 **브랜치 이름 `dev2`를 꼭 적는다.** 서버에 남아 있는 예전 스크립트의 기본값은 `dev`다.

다른 브랜치를 시험하려면 끝에 이름을 붙인다: `deploy.sh feat/150-web-aws-deploy`

새 버전이 켜지지 않으면 마지막으로 성공한 버전으로 자동으로 되돌린다.

### 예전 `dev` 서비스에서 `dev2`로 바꿀 때

처음 한 번만 한다. 점검, 백업, 배포, 확인, 되돌리기 명령은 [dev2 AWS 배포](../../docs/architecture/dev2-aws-deployment.md)에 있다.

새 서비스는 Neo4j를 쓰지 않는다. 예전 Neo4j 컨테이너와 볼륨은 되돌리기용으로 남기고, 배포를 확인한 뒤 위 문서의 6번으로 멈춘다.

## 공용 DB

앱과 따로 관리한다. 만들기, 백업, 복구는 [EC2 공용 PostgreSQL](../../docs/architecture/ec2-postgresql.md)에 있다. `deploy.sh`는 DB를 켜거나 바꾸지 않고, DB에 접속하지 못하면 배포를 멈춘다.

## 문제가 생기면

서버에서 `cd /opt/fitch` 후 실행한다. 로그는 CloudWatch의 `/fitch/dev`에서도 볼 수 있다(14일 보관).

| 증상 | 확인할 것 |
|---|---|
| 배포가 중단됨 | 화면의 `[실패]`와 `[중단]`에 나온 설명, CloudWatch의 `/fitch/dev` |
| 502, 504 | `sudo docker compose ps`, `sudo docker compose logs --tail 50 web` |
| 403 | `sudo bash infra/aws/deploy.sh`를 다시 실행 |
| Docker나 AWS CLI가 없음 | `sudo tail -50 /var/log/cloud-init-output.log` |

## 비용과 정리

- 안 쓸 때는 EC2 → 인스턴스 **중지**. 다시 시작하면 주소와 데이터가 그대로이고 서비스도 자동으로 켜진다. 중지해도 디스크와 고정 IP 요금은 나온다.
- 인스턴스를 **종료**하지 않는다. 공용 DB 자료, 예전 서비스로 되돌릴 이미지와 Neo4j 데이터가 서버 디스크에 있다.
- `fitch-dev`를 수정할 때 변경 세트에서 `Server`가 **교체(Replacement)** 로 나오면 실행하지 않는다. 새 Ubuntu 이미지가 나와도 교체로 바뀔 수 있다.
- 모두 지울 때는 EC2 종료 방지를 끄고 `fitch-dev`, `fitch-network` 순서로 삭제한다. S3 버킷은 남으므로 따로 지운다.

## 알아둘 점

- 도메인이 없어 CloudFront와 EC2 사이는 HTTP다. 보안 그룹은 CloudFront에서 온 연결만 받고, Nginx는 우리 CloudFront가 붙인 `X-Origin-Verify` 값을 확인한다. 도메인이 생기면 이 구간도 HTTPS로 바꾼다.
- SSH(22번)와 FastAPI는 외부에 열지 않는다.
- 기다리는 시간은 안쪽이 먼저 끝난다: FastAPI 45초(예정) → Django 50초 → gunicorn · Nginx · CloudFront 60초
- S3 버킷에는 DB 백업(`db-backup/`)만 둔다. 화면은 아직 쓰지 않는다.
