#!/usr/bin/env bash
# 서버에서 시장 데이터 파이프라인을 실행한다: sudo bash /opt/fitch-pipeline/infra/pipeline/market/pipeline.sh <명령>
# 설명은 docs/architecture/market-data-pipeline.md
# 종료 코드: 0 성공, 1 다시 실행하면 될 수 있는 실패, 2 사람이 확인해야 하는 실패
set -euo pipefail
cd "$(dirname "${BASH_SOURCE[0]}")"
export PATH="$PATH:/snap/bin" # 예약 실행에는 AWS CLI 경로가 없다
export COMPOSE_FILE=compose.yaml COMPOSE_PATH_SEPARATOR=:
[ -f compose.aws.yaml ] && COMPOSE_FILE+=:compose.aws.yaml

region=ap-northeast-2
prefix=pipeline-raw/market # DB 백업(db-backup/)과 다른 경로
work=/var/lib/fitch-pipeline/market
export FITCH_PIPELINE_HOST_DIR="$work"
keep_days=90

fail() { printf '[중단] %s\n' "$*" >&2; exit 2; }

# 값이 화면이나 프로세스 목록에 보이지 않게 환경변수로만 넘긴다.
param() { # 경로, 이름
  local value
  value="$(aws ssm get-parameters-by-path --region "$region" --path "/fitch/dev/$1" --with-decryption \
    --query "Parameters[?Name=='/fitch/dev/$1/$2'].Value | [0]" --output text)" || return 1
  [ -n "$value" ] && [ "$value" != None ] || return 1
  printf '%s' "$value"
}

secrets() {
  local password
  password="$(param db LOADER_PASSWORD)" || fail "/fitch/dev/db/LOADER_PASSWORD 를 읽지 못했습니다."
  export DATABASE_URL="postgresql://loader_app:$password@db:5432/fitch"
  # 인증키가 없어도 status 와 --input 은 쓸 수 있다. 수집은 파이프라인이 멈춘다.
  DATA_GO_KR_SERVICE_KEY="$(param pipeline DATA_GO_KR_SERVICE_KEY || true)"
  export DATA_GO_KR_SERVICE_KEY
  FITCH_CODE_VERSION="$(git -c safe.directory='*' rev-parse HEAD 2>/dev/null || true)"
  export FITCH_CODE_VERSION
}

pipeline() { # 컨테이너 이름, 파이프라인 명령
  local name="$1" child code=0
  shift
  install -d -m 700 -o 10001 -g 10001 "$work"
  secrets
  # 같은 이름의 컨테이너가 있으면 docker 가 거절하므로 서버 안에서 겹쳐 돌지 않는다.
  docker compose run --rm -T --name "$name" pipeline "$@" < /dev/null &
  child=$!
  trap 'docker stop -t 30 "$name" >/dev/null 2>&1 || true' TERM INT
  wait "$child" || code=$?
  if [ "$code" -gt 128 ]; then wait "$child" 2>/dev/null || true; fi
  trap - TERM INT
  return "$code"
}

# 공공데이터 원본과 실행 결과만 올린다. FastMoss, 시장 규모 원본은 이용 조건 확인 전이라 올리지 않는다.
upload() {
  local bucket
  bucket="$(param db BACKUP_BUCKET)" || { echo "[주의] 버킷 이름을 읽지 못했습니다." >&2; return 1; }
  for folder in raw/customs raw/manufacturers reports; do
    [ -d "$work/$folder" ] || continue
    aws s3 sync --region "$region" --only-show-errors --exclude '*.part' "$work/$folder" "s3://$bucket/$prefix/$folder" || return 1
  done
}

# S3 에 올린 뒤에만 서버의 오래된 파일을 지운다.
clean() {
  for folder in raw/customs raw/manufacturers runs; do
    [ -d "$work/$folder" ] || continue
    find "$work/$folder" -mindepth 1 -maxdepth 1 -type d -mtime "+$keep_days" -exec rm -rf {} +
  done
}

case "${1:-}" in
  build) docker compose build --quiet pipeline && echo "이미지를 만들었습니다." ;;

  scheduled) # systemd 가 부른다
    dataset="${2:-}"
    [[ "$dataset" =~ ^(customs|manufacturers)$ ]] || fail "자동 수집 대상이 아닙니다: $dataset"
    code=0
    pipeline "fitch-market-$dataset" run --dataset "$dataset" --scheduled || code=$?
    # 실패한 수집의 원본도 남긴다. 올리지 못해도 적재 결과는 그대로다.
    if upload; then clean; else echo "[주의] 원본을 S3 에 올리지 못했습니다. 서버의 파일은 남아 있습니다: $work" >&2; fi
    exit "$code"
    ;;

  run | initial-load | status) pipeline "fitch-market-manual" "$@" ;;

  upload) upload && echo "올렸습니다." ;;

  *) fail "사용법: pipeline.sh build | scheduled <customs|manufacturers> | run … | initial-load … | status | upload" ;;
esac
