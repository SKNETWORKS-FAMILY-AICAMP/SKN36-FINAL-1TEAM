#!/usr/bin/env bash
# 서버의 공용 PostgreSQL을 관리한다: sudo bash /opt/fitch-db/infra/db/db.sh <명령>
# 앱 배포(infra/aws/deploy.sh)와 따로 쓴다. 자료를 지우는 명령은 없다. 설명은 docs/architecture/ec2-postgresql.md
set -euo pipefail
cd "$(dirname "${BASH_SOURCE[0]}")"
export PATH="$PATH:/snap/bin" # 예약 실행(cron)에는 AWS CLI 경로가 없다
export COMPOSE_FILE=compose.yaml COMPOSE_PATH_SEPARATOR=:
[ -f compose.aws.yaml ] && COMPOSE_FILE+=:compose.aws.yaml

region=ap-northeast-2
volume=fitch-db-data
local_dir=/var/backups/fitch-db # 최근 3개
prefix=db-backup                # S3에 14일
last_ok=$local_dir/last-success # S3까지 올린 마지막 백업 이름
test_name=fitch-db-restore-test

step() { printf '\n== %s\n' "$*"; }
fail() { printf '\n[중단] %s\n' "$*" >&2; exit 1; }
db() { docker compose exec -T -u postgres db "$@"; }
sql() { db psql -X -q -v ON_ERROR_STOP=1 -d fitch "$@"; }
running() { [ -n "$(docker compose ps -q --status running db)" ] || fail "DB가 꺼져 있습니다. 'db.sh up'을 먼저 실행하세요."; }

# /fitch/dev/db 아래 값은 앱 배포(deploy.sh)가 읽지 않는다.
param() {
  local value
  value="$(aws ssm get-parameters-by-path --region "$region" --path /fitch/dev/db --with-decryption \
    --query "Parameters[?Name=='/fitch/dev/db/$1'].Value | [0]" --output text)" || fail "Parameter Store를 읽지 못했습니다."
  [ -n "$value" ] && [ "$value" != None ] || fail "/fitch/dev/db/$1 값이 없습니다."
  printf '%s' "$value"
}
password() {
  local value
  value="$(param "$1")"
  [[ "$value" =~ ^[0-9A-Za-z_-]{32,}$ ]] || fail "/fitch/dev/db/$1 값은 영문, 숫자, _, -만 써서 32자 이상이어야 합니다."
  printf '%s' "$value"
}
# 비밀번호는 표준 입력으로만 넘겨 프로세스 목록에 보이지 않게 한다.
login_role() { # 이름, 비밀번호, 연결 수, 나머지 속성
  sql <<SQL
SELECT 'CREATE ROLE $1' WHERE NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = '$1') \gexec
ALTER ROLE $1 WITH LOGIN NOSUPERUSER PASSWORD '$2' CONNECTION LIMIT $3 $4;
SQL
}
login_as() { # 이름, 비밀번호: 앱처럼 네트워크로 접속해 본다
  PGPASSWORD="$2" docker run --rm --network fitch-db -e PGPASSWORD -e PGCONNECT_TIMEOUT=5 \
    "$(docker compose config --images db)" psql -X -w -h db -U "$1" -d fitch -Atc 'SELECT current_user' 2>/dev/null
}
admin_account() { login_role fitch_admin "$admin" 5 "CREATEROLE"; }
app_accounts() {
  login_role service_app "$service" 20 "NOCREATEROLE NOCREATEDB"
  login_role loader_app "$loader" 5 "NOCREATEROLE NOCREATEDB"
  login_role reader_app "$reader" 15 "NOCREATEROLE NOCREATEDB"
}
backup_is_recent() { [ -n "$(find "$last_ok" -mmin -1560 2>/dev/null)" ]; } # 26시간
passwords() {
  admin="$(password ADMIN_PASSWORD)"; service="$(password SERVICE_PASSWORD)"
  loader="$(password LOADER_PASSWORD)"; reader="$(password READER_PASSWORD)"
}

case "${1:-}" in
  create) # 처음 한 번
    docker volume inspect "$volume" >/dev/null 2>&1 && fail "이미 DB 볼륨이 있습니다. 켜려면 'db.sh up'을 쓰세요."
    passwords # 값이 빠졌으면 아무것도 만들지 않는다
    step "볼륨과 컨테이너 만들기"
    docker compose pull --quiet db
    docker volume create "$volume" >/dev/null
    docker compose up -d --wait db
    printf '\nDB를 만들었습니다. 다음: db.sh migrate\n'
    ;;

  up) # 설정을 바꿨거나 꺼져 있을 때
    docker volume inspect "$volume" >/dev/null 2>&1 || fail "DB 볼륨이 없습니다. 처음이면 'db.sh create'를 쓰세요."
    docker compose up -d --wait db
    docker compose restart db # 설정 파일만 바뀌면 Compose가 알아채지 못한다
    docker compose up -d --wait db
    ;;

  migrate) # 관리자 계정 → 표 → 접속 계정. 다시 실행해도 된다
    running
    passwords
    step "관리자 계정과 확장"
    # 확장은 최고 관리자만 켤 수 있어 먼저 켜 둔다. 표는 fitch_admin이 만든다.
    admin_account
    sql <<'SQL'
ALTER ROLE postgres PASSWORD NULL;
CREATE EXTENSION IF NOT EXISTS vector;
CREATE EXTENSION IF NOT EXISTS pg_trgm;
ALTER DATABASE fitch OWNER TO fitch_admin;
REVOKE ALL ON DATABASE fitch FROM PUBLIC;
SQL
    step "마이그레이션"
    docker compose build --quiet migrate
    SCHEMA_DATABASE_URL="postgresql://fitch_admin:$admin@db:5432/fitch" docker compose run --rm -T migrate
    step "접속 계정"
    app_accounts
    sql <<'SQL'
GRANT fitch_service TO service_app;
GRANT fitch_loader TO loader_app;
GRANT fitch_reader TO reader_app;
GRANT CONNECT ON DATABASE fitch TO fitch_service, fitch_reader, fitch_mock_reader, fitch_loader;
GRANT TEMPORARY ON DATABASE fitch TO fitch_loader; -- 임시 표에 COPY한 뒤 옮긴다
SQL
    printf '\n표와 계정을 만들었습니다. 다음: db.sh verify\n'
    ;;

  passwords) # Parameter Store의 비밀번호를 DB 계정에 적용한다. 표는 건드리지 않는다
    running
    passwords
    [ "$(sql -Atc "SELECT count(*) FROM pg_roles WHERE rolname = 'reader_app'")" = 1 ] || fail "접속 계정이 없습니다. 'db.sh migrate'를 먼저 실행하세요."
    admin_account
    app_accounts
    for u in fitch_admin:"$admin" service_app:"$service" loader_app:"$loader" reader_app:"$reader"; do
      [ "$(login_as "${u%%:*}" "${u#*:}" || true)" = "${u%%:*}" ] || fail "${u%%:*}가 새 비밀번호로 접속하지 못했습니다."
    done
    echo "계정 4개에 비밀번호를 적용했습니다."
    ;;

  verify)
    running
    passwords
    result="$(sql -At < verify.sql)"
    check() { if [ "$2" = "$3" ]; then result+=$'\n'"[정상] $1"; else result+=$'\n'"[다름] $1"; fi; }
    check "fitch_admin 접속" "$(login_as fitch_admin "$admin" || true)" fitch_admin
    check "service_app 접속" "$(login_as service_app "$service" || true)" service_app
    check "loader_app 접속" "$(login_as loader_app "$loader" || true)" loader_app
    check "reader_app 접속" "$(login_as reader_app "$reader" || true)" reader_app
    check "틀린 비밀번호 거부" "$(login_as reader_app wrong || true)" ""
    check "비밀번호 없는 접속 거부" "$(login_as reader_app "" || true)" ""
    check "postgres 네트워크 접속 거부" "$(login_as postgres init-only || true)" ""
    check "서버 밖으로 열린 포트 없음" "$(docker port "$(docker compose ps -q db)" | grep -vc ' 127\.0\.0\.1:' || true)" 0
    printf '%s\n' "$result"
    if grep -q '^\[다름\]' <<<"$result"; then fail "기대와 다른 항목이 있습니다."; fi
    ;;

  status)
    docker compose ps -a db
    running
    docker stats --no-stream --format '{{.Name}} CPU {{.CPUPerc}} / 메모리 {{.MemUsage}}' "$(docker compose ps -q db)"
    sql -At <<'SQL'
SELECT 'DB 크기: ' || pg_size_pretty(pg_database_size('fitch'));
SELECT '연결: ' || count(*) || ' / ' || current_setting('max_connections') FROM pg_stat_activity WHERE backend_type = 'client backend';
SQL
    df -h /var/lib/docker | tail -1
    free -m
    if backup_is_recent; then echo "마지막 백업: $(cat "$last_ok")"; else echo "[주의] 26시간 안에 S3까지 올린 백업이 없습니다."; fi
    ;;

  report) # 매시간 자동으로 실행한다. 결과 한 줄을 CloudWatch /fitch/dev의 db-monitor에 남긴다
    problem=""
    [ "$(docker inspect -f '{{.State.Health.Status}}' "$(docker compose ps -aq db)" 2>/dev/null)" = healthy ] || problem+=" DB꺼짐"
    disk="$(df --output=pcent /var/lib/docker | tail -1 | tr -dc 0-9)"
    memory="$(awk '/^MemAvailable/ {print int($2 / 1024)}' /proc/meminfo)"
    [ "$disk" -lt 80 ] || problem+=" 디스크부족"
    [ "$memory" -ge 800 ] || problem+=" 메모리부족"
    backup_is_recent || problem+=" 백업없음"
    line="fitch-db $([ -z "$problem" ] && echo OK || echo "PROBLEM$problem") disk=${disk}% memory=${memory}MB"
    echo "$line"
    aws logs create-log-stream --region "$region" --log-group-name /fitch/dev --log-stream-name db-monitor 2>/dev/null || true # 이미 있으면 실패한다
    aws logs put-log-events --region "$region" --log-group-name /fitch/dev --log-stream-name db-monitor \
      --log-events "[{\"timestamp\": $(date +%s%3N), \"message\": \"$line\"}]" >/dev/null
    ;;

  backup) # 매일 자동으로 실행한다(/etc/cron.d/fitch-db)
    running
    bucket="$(param BACKUP_BUCKET)"
    umask 077
    mkdir -p "$local_dir"
    name="fitch-$(date -u +%Y%m%dT%H%M%SZ)"
    trap 'rm -f "$local_dir/$name".*.part' EXIT
    # 계정 이름과 권한. 비밀번호는 넣지 않는다(Parameter Store에 있다).
    db pg_dumpall --globals-only --no-role-passwords > "$local_dir/$name.roles.sql.part"
    db pg_dump -Fc fitch > "$local_dir/$name.dump.part"
    db pg_restore --list < "$local_dir/$name.dump.part" >/dev/null || fail "백업 파일을 읽을 수 없습니다."
    for f in roles.sql dump; do mv "$local_dir/$name.$f.part" "$local_dir/$name.$f"; done
    for f in roles.sql dump; do
      aws s3 cp --region "$region" --only-show-errors "$local_dir/$name.$f" "s3://$bucket/$prefix/$name.$f" || fail "S3에 올리지 못했습니다. 서버의 파일은 남아 있습니다: $name"
    done
    echo "$name" > "$last_ok"
    # 새 백업을 올린 뒤에만 오래된 것을 지운다. 이름은 이 스크립트가 만든 것만 본다.
    find "$local_dir" -name 'fitch-*.dump' | sort | head -n -3 | while read -r f; do rm -f "$f" "${f%.dump}.roles.sql"; done
    limit="fitch-$(date -u -d '14 days ago' +%Y%m%dT%H%M%SZ)"
    aws s3 ls --region "$region" "s3://$bucket/$prefix/" | awk '{print $4}' | grep -E '^fitch-[0-9]{8}T[0-9]{6}Z\.(dump|roles\.sql)$' |
      while read -r f; do if [[ "$f" < "$limit" ]]; then aws s3 rm --region "$region" --only-show-errors "s3://$bucket/$prefix/$f"; fi; done
    echo "백업 완료: $name ($(du -h "$local_dir/$name.dump" | cut -f1))"
    ;;

  restore-test) # S3의 최신 백업을 네트워크가 없는 임시 DB에 풀어 본다. 운영 DB는 건드리지 않는다
    bucket="$(param BACKUP_BUCKET)"
    name="${2:-$(aws s3 ls --region "$region" "s3://$bucket/$prefix/" | awk '{print $4}' | grep '\.dump$' | sort | tail -1)}"
    name="${name%.dump}"
    [ -n "$name" ] || fail "S3에 백업이 없습니다."
    docker container inspect "$test_name" >/dev/null 2>&1 && fail "이전 시험 컨테이너가 있습니다: docker rm -fv $test_name"
    work="$(mktemp -d)" # root만 읽는다
    trap 'docker rm -fv "$test_name" >/dev/null 2>&1; rm -rf "$work"' EXIT
    step "$name 받기"
    for f in roles.sql dump; do aws s3 cp --region "$region" --only-show-errors "s3://$bucket/$prefix/$name.$f" "$work/$f"; done
    step "임시 DB에 복원"
    docker run -d --name "$test_name" --network none --memory 1g --cpus 1 -e POSTGRES_PASSWORD=restore-test \
      "$(docker compose config --images db)" >/dev/null
    t() { docker exec -i -u postgres "$test_name" "$@"; }
    ready=""
    for _ in $(seq 60); do if t pg_isready -q -h 127.0.0.1; then ready=1; break; fi; sleep 1; done
    [ -n "$ready" ] || fail "임시 DB가 켜지지 않았습니다."
    # postgres 계정이 이미 있다는 오류 한 줄은 정상이다.
    t psql -X -q -d postgres < "$work/roles.sql" 2>&1 | grep -v 'role "postgres" already exists' || true
    t pg_restore --create --exit-on-error -d postgres < "$work/dump"
    result="$(t psql -X -At -v ON_ERROR_STOP=1 -d fitch < verify.sql)"
    printf '%s\n' "$result"
    if grep -q '^\[다름\]' <<<"$result"; then fail "복원한 DB가 기대와 다릅니다."; fi
    printf '\n복원 시험 통과. 임시 DB를 지웁니다.\n'
    ;;

  *) fail "사용법: db.sh create | up | migrate | passwords | verify | status | report | backup | restore-test [백업 이름]" ;;
esac
