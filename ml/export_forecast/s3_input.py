"""예측에 쓴 입력 파일 2개를 S3에 먼저 저장한다(덮어쓰지 않음, 지우지 않음).

계약: docs/architecture/integrated-erd/23-export-forecast-contract.md '재현'
    forecast-input/<input_sha256>.csv                    해시를 만든 글 그대로(파일 해시 = 이름)
    forecast-input/<input_sha256>.<batch_id>.sources.csv 행별 국가·월·load_run_id·source_file_id

- 조건부 업로드(IfNoneMatch="*")로 이미 있는 파일은 S3가 거절한다(원자적 덮어쓰기 방지).
  412(이미 있음): 내려받아 바이트를 비교한다. 같으면 통과, 다르면 멈춘다.
  409(동시 업로드 충돌)·통신 오류(응답 유실): 파일이 있다는 보장이 없으므로 같은 조건으로 몇 번
  다시 시도한다. 그 밖의 오류(권한·자격 증명·설정)는 바로 멈춘다.
- 올린 뒤에도 내려받아 바이트가 같은지 확인한다. 확인되지 않으면 DB 저장으로 넘어가지 않는다.
- client는 호출하는 쪽이 만든다(실제는 boto3 S3 client, 테스트는 가짜). 이 모듈은 boto3를 import
  하지 않는다. 오류 기록에는 버킷·키·오류 종류만 남긴다(자격 증명·서명 주소 없음).
"""

import hashlib
import time
from collections.abc import Callable

from export_forecast import forecast_batch as fb

PREFIX = "forecast-input/"
TRIES = 3
# 응답을 못 받은 통신 오류(botocore 클래스 이름). 이것만 다시 시도한다.
# 자격 증명·설정 오류는 즉시 멈춤.
NETWORK_ERRORS = {"HTTPClientError", "ConnectionError", "ReadTimeoutError", "ConnectTimeoutError"}


class S3InputError(RuntimeError):
    """입력 파일을 S3에 저장했다고 확인하지 못했다. 예측을 DB에 저장하지 않는다."""


def input_key(sha: str) -> str:
    if not isinstance(sha, str) or not fb.SHA256_RE.fullmatch(sha):
        raise S3InputError("input_sha256이 소문자 16진수 64자가 아닙니다")
    return f"{PREFIX}{sha}.csv"


def sources_key(sha: str, batch_id: str) -> str:
    input_key(sha)
    fb.check_batch_id(batch_id)
    return f"{PREFIX}{sha}.{batch_id}.sources.csv"


def s3_uri(bucket: str, key: str) -> str:
    return f"s3://{bucket}/{key}"


def _code(error: BaseException) -> str | None:
    """botocore ClientError의 오류 코드. 응답이 없는 오류(접속 끊김 등)는 None."""
    response = getattr(error, "response", None)
    if not isinstance(response, dict):
        return None
    return response.get("Error", {}).get("Code") or None


def _is_network(error: BaseException) -> bool:
    if isinstance(error, (ConnectionError, TimeoutError)):
        return True
    return any(c.__name__ in NETWORK_ERRORS for c in type(error).__mro__)


def _read(client, bucket: str, key: str) -> bytes:
    try:
        stream = client.get_object(Bucket=bucket, Key=key)["Body"]
        try:
            return stream.read()
        finally:
            stream.close()
    except Exception as e:  # noqa: BLE001 - 메시지에 서명 주소가 섞일 수 있어 종류만 남긴다
        raise S3InputError(
            f"파일을 내려받아 확인하지 못했습니다: {key} ({_code(e) or type(e).__name__})"
        ) from e


def _same_or_stop(client, bucket: str, key: str, body: bytes) -> None:
    if _read(client, bucket, key) != body:
        raise S3InputError(
            f"같은 이름의 다른 내용 파일이 이미 있습니다: {key}. 덮어쓰지 않고 멈춥니다"
        )


def put_once(
    client, bucket: str, key: str, body: bytes, *, sleep: Callable[[float], None] = time.sleep
) -> str:
    """파일 하나를 덮어쓰지 않고 저장한다. 'created' 또는 'existing'. 확인 못 하면 S3InputError."""
    last = "?"
    for i in range(TRIES):
        try:
            client.put_object(
                Bucket=bucket, Key=key, Body=body, IfNoneMatch="*", ContentType="text/csv"
            )
        except Exception as e:  # noqa: BLE001
            code = _code(e)
            if code == "PreconditionFailed":  # 412: 이미 있음
                _same_or_stop(client, bucket, key, body)
                return "existing"
            if code is not None and code != "ConditionalRequestConflict":
                raise S3InputError(f"업로드 거절: {key} ({code})") from e
            if code is None and not _is_network(e):
                raise S3InputError(f"업로드 실패: {key} ({type(e).__name__})") from e
            # 409 또는 통신 오류(접속 끊김·시간 초과): 올라갔는지 모른다. 같은 조건으로 다시 시도.
            last = code or type(e).__name__
            if i + 1 < TRIES:
                sleep(0.5 * (i + 1))
            continue
        _same_or_stop(client, bucket, key, body)  # 올린 뒤 내용 확인
        return "created"
    raise S3InputError(
        f"{TRIES}번 시도했지만 저장을 확인하지 못했습니다: {key} (마지막 오류 {last})"
    )


def save_input_files(
    client,
    bucket: str,
    *,
    sha: str,
    batch_id: str,
    input_bytes: bytes,
    sources_bytes: bytes,
    sleep: Callable[[float], None] = time.sleep,
) -> dict:
    """입력 파일 → 출처 파일 순서로 저장한다. 둘 다 확인돼야 돌려준다(log_uri 포함)."""
    if not bucket:
        raise S3InputError("버킷 이름이 없습니다")
    if hashlib.sha256(input_bytes).hexdigest() != sha:
        raise S3InputError("입력 파일의 SHA-256이 파일 이름과 다릅니다")
    files = [(input_key(sha), input_bytes), (sources_key(sha, batch_id), sources_bytes)]
    result = {}
    for key, body in files:
        result[key] = put_once(client, bucket, key, body, sleep=sleep)
    return {"bucket": bucket, "files": result, "log_uri": s3_uri(bucket, files[0][0])}
