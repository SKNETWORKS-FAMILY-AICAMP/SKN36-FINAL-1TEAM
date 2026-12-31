#!/usr/bin/env bash
# 서버에서 성분·규제 파이프라인을 실행한다: sudo bash /opt/fitch-pipeline/infra/pipeline/ingredient/pipeline.sh <명령>
# 설명은 data/pipelines/ingredient_automation/README.md
# 종료 코드: 0 성공, 1 다시 실행하면 될 수 있는 실패, 2 사람이 확인해야 하는 실패
set -euo pipefail
cd "$(dirname "${BASH_SOURCE[0]}")"
export PATH="$PATH:/snap/bin" # 예약 실행에는 AWS CLI 경로가 없다
export COMPOSE_FILE=compose.yaml COMPOSE_PATH_SEPARATOR=:
[ -f compose.aws.yaml ] && COMPOSE_FILE+=:compose.aws.yaml

region=ap-northeast-2
work=/var/lib/fitch-pipeline/ingredient
export FITCH_INGREDIENT_HOST_DIR="$work"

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
  # 키가 없어도 status 는 쓸 수 있다. 수집은 파이프라인이 멈춘다.
  # 시장 파이프라인의 DATA_GO_KR_SERVICE_KEY 와 따로 둔다. 컨테이너 안의 이름은 같다
  DATA_GO_KR_SERVICE_KEY="$(param pipeline MFDS_SERVICE_KEY || true)"
  SERPAPI_KEY="$(param pipeline SERPAPI_KEY || true)"
  export DATA_GO_KR_SERVICE_KEY SERPAPI_KEY
  FITCH_CODE_VERSION="$(git -c safe.directory='*' rev-parse HEAD 2>/dev/null || true)"
  export FITCH_CODE_VERSION
}

pipeline() { # 컨테이너 이름, 파이프라인 명령
  local name="$1" child code=0
  shift
  [ -d "$work/전처리" ] || fail "원본 데이터가 없습니다. 데이터 폴더를 $work 에 먼저 올리세요."
  chown -R 10001:10001 "$work"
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

case "${1:-}" in
  build) docker compose build --quiet pipeline && echo "이미지를 만들었습니다." ;;

  scheduled) # systemd 가 부른다
    source="${2:-}"
    [[ "$source" =~ ^(mfds|trends)$ ]] || fail "자동 수집 대상이 아닙니다: $source"
    pipeline fitch-ingredient run --collect "$source" --scheduled
    ;;

  run | status) pipeline fitch-ingredient "$@" ;;

  *) fail "사용법: pipeline.sh build | scheduled <mfds|trends> | run … | status" ;;
esac
