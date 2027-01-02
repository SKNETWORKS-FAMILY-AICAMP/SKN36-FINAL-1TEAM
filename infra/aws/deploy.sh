#!/usr/bin/env bash
# AWS 서버에서 실행한다: sudo bash /opt/fitch/infra/aws/deploy.sh [브랜치, 기본 dev2]
# 최신 코드 받기 → 설정 읽기 → 이미지 만들기 → 새 이미지 점검 → 실행 → 확인
# 승인한 커밋만 배포하려면 앞에 붙인다: sudo FITCH_COMMIT=<커밋 SHA> bash .../deploy.sh dev2
# 공용 DB에 연결만 한다. DB를 켜거나 바꾸지 않고, 마이그레이션은 infra/db/db.sh로 따로 실행한다.
set -euo pipefail
cd "$(dirname "${BASH_SOURCE[0]}")/../.."

branch="${1:-dev2}"
region=ap-northeast-2
last_good=/var/lib/fitch # 마지막으로 성공한 배포의 커밋과 설정
step() { printf '\n== %s\n' "$*"; }
fail() { printf '\n[중단] %s\n' "$*" >&2; exit 1; }

command -v docker >/dev/null || fail "Docker가 없습니다. 서버 첫 설치가 끝났는지 'cloud-init status --long'으로 확인하세요."
command -v aws >/dev/null || fail "AWS CLI가 없습니다. 서버 첫 설치가 끝났는지 'cloud-init status --long'으로 확인하세요."

if [ -z "${FITCH_CODE_READY:-}" ]; then
  # 두 사람이 동시에 배포하면 코드와 설정이 섞인다. 아래 exec 뒤에도 잠금은 이어진다.
  exec 9>/run/lock/fitch-deploy.lock
  flock -n 9 || fail "다른 배포가 실행 중입니다. 끝난 뒤 다시 실행하세요."
  step "1/5 최신 코드 받기 ($branch)"
  git fetch --prune origin
  git checkout --quiet --detach "origin/$branch"
  git log -1 --format='%h %s'
  # 방금 받은 새 배포 스크립트로 이어서 실행한다.
  FITCH_CODE_READY=1 exec bash infra/aws/deploy.sh "$branch"
fi

if [ -n "${FITCH_COMMIT:-}" ] && [ "$(git rev-parse HEAD)" != "$(git rev-parse --verify --quiet "$FITCH_COMMIT^{commit}")" ]; then
  fail "받은 코드($(git rev-parse --short HEAD))가 승인한 커밋($FITCH_COMMIT)과 다릅니다. 실행 중인 서비스는 바꾸지 않았습니다."
fi

step "2/5 Parameter Store에서 설정 읽기"
umask 077
aws ssm get-parameters-by-path --region "$region" --path /fitch/dev --recursive --with-decryption --output json |
  python3 -c '
import json, re, sys

REQUIRED = [
    "DJANGO_SECRET_KEY", "INTERNAL_API_KEY", "DJANGO_ALLOWED_HOSTS",
    "DJANGO_CSRF_TRUSTED_ORIGINS", "ORIGIN_VERIFY",
]
# 필요한 값만 옮긴다. 예전 배포가 쓰던 값(DATABASE_URL, NEO4J_PASSWORD 등)과 DB 관리자·적재 비밀번호는 .env에 적지 않는다.
stored = {p["Name"].removeprefix("/fitch/dev/"): p["Value"].strip() for p in json.load(sys.stdin)["Parameters"]}
found = {n: stored.get(n, "") for n in REQUIRED}

problems = [f"/fitch/dev/{n} 값이 없습니다." for n in REQUIRED if not found[n]]
for name, value in found.items():
    if "\n" in value or "\x27" in value:
        problems.append(f"/fitch/dev/{name} 값에 줄바꿈이나 작은따옴표가 있습니다.")
    if value.startswith("dev-only"):
        problems.append(f"/fitch/dev/{name} 값이 로컬용입니다. 새로 만들어 주세요.")
# 앱이 쓰는 DB 주소. 환경변수 이름: (비밀번호, 계정)
DATABASES = {
    "DATABASE_URL": ("SERVICE_PASSWORD", "service_app"),
    "REFERENCE_DATABASE_URL": ("READER_PASSWORD", "reader_app"),
}
for name, (key, user) in DATABASES.items():
    password = stored.get(f"db/{key}", "")
    if not re.fullmatch(r"[0-9A-Za-z_-]{32,}", password):
        problems.append(f"/fitch/dev/db/{key} 값이 없거나 형식이 다릅니다(영문, 숫자, _, -로 32자 이상).")
    found[name] = f"postgresql://{user}:{password}@db:5432/fitch?connect_timeout=5"
found["DJANGO_DATABASE_ENABLED"] = "1"
if problems:
    sys.exit("\n".join(problems))

print("# deploy.sh가 만든 파일. 직접 고치지 말고 Parameter Store를 고친 뒤 다시 배포한다.")
print("COMPOSE_PATH_SEPARATOR=:")
print("COMPOSE_FILE=compose.yaml:compose.aws.yaml")
print("HTTP_PORT=80")
for name in sorted(found):
    print(f"{name}=\x27{found[name]}\x27")
' > .env.new || { rm -f .env.new; fail "설정을 읽지 못했습니다. 위 내용을 고친 뒤 다시 실행하세요."; }
mv .env.new .env

step "3/5 이미지 만들기 (처음에는 몇 분 걸립니다)"
free_gb() { df --output=avail -BG /var/lib/docker | tail -1 | tr -dc 0-9; }
if [ "$(free_gb)" -lt 8 ]; then
  echo "디스크 여유가 $(free_gb)GB라 쓰지 않는 이미지와 빌드 캐시를 지웁니다."
  docker image prune -f >/dev/null
  docker builder prune -af >/dev/null
  [ "$(free_gb)" -ge 5 ] || fail "디스크 여유가 $(free_gb)GB뿐입니다. 'df -h /'와 'docker system df'를 확인하세요."
fi
docker network inspect fitch-db >/dev/null 2>&1 || fail "공용 DB의 네트워크가 없습니다. 'sudo bash /opt/fitch-db/infra/db/db.sh status'로 DB를 확인하세요."
docker compose build || fail "이미지를 만들지 못했습니다. 실행 중인 서비스는 바꾸지 않았습니다."

# 실행 중인 서비스를 바꾸기 전에 새 이미지가 켜질 수 있는지 본다.
docker compose run --rm --no-deps -T web python manage.py check ||
  fail "새 Django 이미지에 문제가 있습니다. 실행 중인 서비스는 바꾸지 않았습니다."
docker compose run --rm --no-deps -T backend python -c "from backend.app.main import create_app; create_app()" ||
  fail "새 FastAPI 이미지에 문제가 있습니다. 실행 중인 서비스는 바꾸지 않았습니다."
# DB에 접속하지 못하면 바꾸지 않는다. 읽기만 한다.
docker compose run --rm --no-deps -T web python manage.py check_database ||
  fail "Django가 공용 DB에 연결하지 못했습니다. 실행 중인 서비스는 바꾸지 않았습니다."
docker compose run --rm --no-deps -T backend python -c "import sys; from backend.app.core.database import data_ready; sys.exit(not data_ready())" ||
  fail "FastAPI가 공용 DB의 자료를 읽지 못했습니다. 실행 중인 서비스는 바꾸지 않았습니다."

setting() { sed -n "s/^$1='\(.*\)'\$/\1/p" .env; }
status() { curl -s -o /dev/null -m 5 -w '%{http_code}' -H "Host: $(setting DJANGO_ALLOWED_HOSTS)" "$@" http://127.0.0.1/health/ || true; }
start() {
  # 예전 dev의 Neo4j 컨테이너는 되돌릴 때 필요해 지우지 않는다. 경고(orphan containers)가 나와도 정상이다.
  docker compose up -d --no-build || return 1
  # Nginx 설정 파일만 바뀌면 Compose가 알아채지 못해 다시 시작한다.
  docker compose restart nginx || return 1
  # 응답이 느려도 60초 안에 판단한다. 길어지면 되돌릴 때까지 서비스가 멈춰 있다.
  local end=$((SECONDS + 60))
  while [ "$SECONDS" -lt "$end" ]; do
    code="$(status -H "X-Origin-Verify: $(setting ORIGIN_VERIFY)")"
    [ "$code" = 200 ] && return 0
    sleep 2
  done
  echo "서비스가 응답하지 않습니다(응답 코드 $code)."
  return 1
}
# 새 버전이 켜지지 않으면 마지막으로 성공한 버전으로 되돌린다.
undo() {
  printf '\n[실패] %s\n' "$*" >&2
  docker compose ps -a
  [ -f "$last_good/commit" ] || fail "되돌릴 이전 배포가 없습니다. 'docker compose logs --tail 50 web backend'를 확인하세요."
  step "이전 버전으로 되돌리기"
  git checkout --quiet --detach "$(cat "$last_good/commit")"
  cp "$last_good/env" .env
  for name in web backend; do docker tag "skn36-fitch-$name:last-good" "skn36-fitch-$name:latest"; done
  start || fail "이전 버전도 켜지지 않습니다. 'docker compose logs --tail 50 web backend'를 확인하세요."
  fail "새 버전은 배포하지 못했고 이전 버전($(git log -1 --format=%h))으로 되돌렸습니다. 원인은 CloudWatch의 /fitch/dev 로그에서 확인하세요."
}

step "4/5 실행"
start || undo "새 버전이 켜지지 않았습니다."

step "5/5 확인"
docker compose ps
[ "$(status)" = 403 ] || undo "CloudFront를 거치지 않은 요청이 막히지 않았습니다. Nginx 설정을 확인하세요."
docker compose exec -T web python manage.py check_database || undo "Django가 공용 DB에 연결하지 못했습니다."
docker compose exec -T web python manage.py check_backend --require-data || undo "Django가 FastAPI에 연결하지 못했거나 FastAPI가 공용 DB를 읽지 못했습니다."

mkdir -p "$last_good"
for name in web backend; do docker tag "skn36-fitch-$name:latest" "skn36-fitch-$name:last-good"; done
cp .env "$last_good/env"
git rev-parse HEAD > "$last_good/commit"
docker image prune -f >/dev/null
docker builder prune -f --filter until=168h >/dev/null
printf '\n배포가 끝났습니다: https://%s\n' "$(setting DJANGO_ALLOWED_HOSTS)"
