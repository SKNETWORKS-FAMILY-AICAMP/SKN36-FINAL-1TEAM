#!/usr/bin/env bash
# 서버에서 수출 예측 ML을 실행한다: sudo bash /opt/fitch-ml/infra/pipeline/forecast/forecast.sh <명령>
# 순서: build → role → dry → (결과 확인) → save. 설명은 docs/architecture/forecast-ml-runbook.md
# 비밀번호와 임시 자격 증명을 화면에 남기지 않는다(set -x, docker inspect 금지).
set -euo pipefail; set +x
export PATH="$PATH:/snap/bin" AWS_DEFAULT_REGION=ap-northeast-2

code="$(cd "$(dirname "${BASH_SOURCE[0]}")/../../.." && pwd)"
runs=/srv/fitch/ml-runs
role=fitch-dev-ml-forecast
commit="$(git -C "$code" rev-parse HEAD)"
image="fitch-ml-forecast:${commit:0:7}"

fail() { echo "[중단] $*" >&2; exit 1; }

param() { # 이름
  local value
  value="$(aws ssm get-parameters-by-path --path /fitch/dev/db --with-decryption \
    --query "Parameters[?Name=='/fitch/dev/db/$1'].Value | [0]" --output text)" || return 1
  [ -n "$value" ] && [ "$value" != None ] || return 1
  printf '%s' "$value"
}

# Parameter Store는 서버 권한으로만 읽을 수 있다. use_role보다 먼저 부른다.
load_password() {
  docker image inspect "$image" >/dev/null 2>&1 || fail "이미지 $image 가 없습니다. build를 먼저 실행하세요."
  PGPASSWORD="$(param FORECASTER_PASSWORD)" || fail "FORECASTER_PASSWORD를 읽지 못했습니다."
  export PGPASSWORD
}

aws_env=()
use_role() { # forecast-input/에만 쓸 수 있는 15분짜리 임시 자격 증명
  local account creds
  account="$(aws sts get-caller-identity --query Account --output text)"
  creds="$(aws sts assume-role --role-arn "arn:aws:iam::$account:role/$role" \
    --role-session-name "fitch-forecast-$(date -u +%Y%m%dT%H%M%SZ)" --duration-seconds 900 \
    --query 'Credentials.[AccessKeyId,SecretAccessKey,SessionToken]' --output text)" ||
    fail "ML 역할을 쓰지 못했습니다."
  read -r AWS_ACCESS_KEY_ID AWS_SECRET_ACCESS_KEY AWS_SESSION_TOKEN <<<"$creds"
  export AWS_ACCESS_KEY_ID AWS_SECRET_ACCESS_KEY AWS_SESSION_TOKEN
  aws_env=(-e AWS_ACCESS_KEY_ID -e AWS_SECRET_ACCESS_KEY -e AWS_SESSION_TOKEN -e AWS_DEFAULT_REGION)
}

run_ml() {
  docker run --rm --network fitch-db --memory 1g --cpus 1 \
    -e PGHOST=db -e PGPORT=5432 -e PGDATABASE=fitch -e PGUSER=forecaster_app \
    -e PGPASSWORD -e PGCONNECT_TIMEOUT=10 -e AWS_EC2_METADATA_DISABLED=true \
    "${aws_env[@]}" -v "$runs:/runs" "$image" "$@"
}

case "${1:-}" in
  build)
    [ -z "$(git -C "$code" status --porcelain)" ] || fail "코드 폴더에 변경이 있습니다."
    docker build -f "$code/ml/forecast.Dockerfile" --build-arg GIT_COMMIT="$commit" -t "$image" "$code"
    install -d -o 10001 -g 10001 -m 750 "$runs"
    echo "BUILD_OK $image"
    ;;

  role) # ML 역할을 쓸 수 있는지만 본다
    load_password
    use_role
    run_ml python -c "import boto3; print(boto3.client('sts').get_caller_identity()['Arn'].split(':')[-1])"
    ;;

  dry) # DB를 읽고 예측을 계산한다. S3와 DB에 쓰지 않는다
    load_password
    name="db_$(date +%Y%m%d_%H%M%S)"
    run_ml python -m export_forecast.run_db_forecast --out "/runs/$name"
    grep -E '"(status|base_period|input_load_run_id|input_sha256|planned_output_count|code_version)"' \
      "$runs/$name/run_record.json"
    echo "폴더: $name"
    ;;

  save) # 확인한 폴더를 S3와 DB에 저장한다
    [[ "${2:-}" =~ ^db_[0-9_]+$ ]] && [ -d "$runs/$2" ] || fail "시험 실행 폴더 이름을 넣으세요."
    bucket="$(param BACKUP_BUCKET)" || fail "버킷 이름을 읽지 못했습니다."
    load_password
    use_role
    run_ml python -m export_forecast.write_forecast --from "/runs/$2" --bucket "$bucket" "${@:3}"
    ;;

  *) fail "사용법: forecast.sh build | role | dry | save <폴더> [--attempt N]" ;;
esac
