"""입력 파일 S3 저장(s3_input) 테스트. 가짜 S3로만 돈다(boto3 불필요)."""

import hashlib
import io

import pytest

from export_forecast import s3_input as s3i

BUCKET = "test-bucket"
BATCH_ID = "123e4567-e89b-42d3-a456-426614174000"
INPUT = (
    b"reporter_country_code,partner_country_code,hs_code,trade_month,export_usd\n"
    b"KR,US,1,2026-11,5\n"
)
SHA = hashlib.sha256(INPUT).hexdigest()
SOURCES = b"reporter_country_code,partner_country_code,hs_code,trade_month,load_run_id\n"
IN_KEY = f"forecast-input/{SHA}.csv"
SRC_KEY = f"forecast-input/{SHA}.{BATCH_ID}.sources.csv"
SECRET = "X-Amz-Signature=do-not-log"


class ClientErr(Exception):
    """botocore ClientError 흉내: response['Error']['Code']. 메시지에 비밀이 섞여 있다."""

    def __init__(self, code):
        super().__init__(f"{code} {SECRET}")
        self.response = {"Error": {"Code": code}}


class Lost(ConnectionError):
    """응답 없는 통신 오류(접속 끊김). 메시지에 비밀이 섞여 있다."""

    def __init__(self):
        super().__init__(SECRET)


class FakeS3:
    """put 실패를 순서대로 한 번씩 낸다. 'lost_after_write'는 저장은 됐는데 응답이 끊긴 경우."""

    def __init__(self, objects=None, put_failures=None, get_failure=None):
        self.objects = dict(objects or {})
        self.put_failures = list(put_failures or [])
        self.get_failure = get_failure
        self.calls = []
        self.bodies = []

    def put_object(self, *, Bucket, Key, Body, IfNoneMatch, ContentType):
        self.calls.append(("put", Key, IfNoneMatch))
        assert Bucket == BUCKET and isinstance(Body, bytes)
        if self.put_failures:
            failure = self.put_failures.pop(0)
            if failure == "lost_after_write":
                self.objects.setdefault(Key, Body)
                raise Lost()
            if failure is not None:
                raise failure
        if Key in self.objects:
            raise ClientErr("PreconditionFailed")
        self.objects[Key] = Body
        return {}

    def get_object(self, *, Bucket, Key):
        self.calls.append(("get", Key))
        if self.get_failure is not None:
            raise self.get_failure
        if Key not in self.objects:
            raise ClientErr("NoSuchKey")
        body = io.BytesIO(self.objects[Key])
        self.bodies.append(body)
        return {"Body": body}

    def delete_object(self, **kw):  # 불리면 안 된다
        self.calls.append(("delete", kw.get("Key")))


def save(s3, **kw):
    args = {"sha": SHA, "batch_id": BATCH_ID, "input_bytes": INPUT, "sources_bytes": SOURCES}
    args.update(kw)
    return s3i.save_input_files(s3, BUCKET, sleep=lambda _: None, **args)


def puts(s3):
    return [c for c in s3.calls if c[0] == "put"]


def test_new_files_are_created_conditionally_and_checked():
    s3 = FakeS3()
    out = save(s3)
    assert out["files"] == {IN_KEY: "created", SRC_KEY: "created"}
    assert out["log_uri"] == f"s3://{BUCKET}/{IN_KEY}"
    assert s3.objects == {IN_KEY: INPUT, SRC_KEY: SOURCES}
    assert all(c[2] == "*" for c in puts(s3))  # 항상 조건부(덮어쓰기 금지)
    assert [c[0] for c in s3.calls] == ["put", "get", "put", "get"]  # 올린 뒤 내용 확인
    assert not any(c[0] == "delete" for c in s3.calls)


def test_same_files_already_there_are_existing():
    s3 = FakeS3({IN_KEY: INPUT, SRC_KEY: SOURCES})
    out = save(s3)
    assert out["files"] == {IN_KEY: "existing", SRC_KEY: "existing"}


def test_different_content_stops_without_overwrite():
    s3 = FakeS3({IN_KEY: INPUT, SRC_KEY: b"other sources\n"})
    with pytest.raises(s3i.S3InputError, match="다른 내용"):
        save(s3)
    assert s3.objects[SRC_KEY] == b"other sources\n"
    assert not any(c[0] == "delete" for c in s3.calls)


def test_input_hash_must_match_name_before_any_call():
    s3 = FakeS3()
    with pytest.raises(s3i.S3InputError, match="SHA-256"):
        save(s3, input_bytes=INPUT + b"x")
    assert s3.calls == []


@pytest.mark.parametrize(
    "kw",
    [{"sha": SHA.upper()}, {"sha": "abc"}, {"batch_id": BATCH_ID.upper()}, {"batch_id": "x"}],
)
def test_bad_names_rejected_before_any_call(kw):
    s3 = FakeS3()
    with pytest.raises((s3i.S3InputError, ValueError)):
        save(s3, **kw)
    assert s3.calls == []


def test_empty_bucket_rejected():
    with pytest.raises(s3i.S3InputError):
        s3i.save_input_files(FakeS3(), "", sha=SHA, batch_id=BATCH_ID, input_bytes=INPUT,
                             sources_bytes=SOURCES)  # fmt: skip


def test_conflict_409_is_retried_with_same_condition():
    s3 = FakeS3(put_failures=[ClientErr("ConditionalRequestConflict")])
    out = save(s3)
    assert out["files"][IN_KEY] == "created"
    assert len(puts(s3)) == 3 and all(c[2] == "*" for c in puts(s3))


def test_conflict_409_every_time_stops():
    s3 = FakeS3(put_failures=[ClientErr("ConditionalRequestConflict")] * s3i.TRIES)
    with pytest.raises(s3i.S3InputError, match="확인하지 못했습니다"):
        save(s3)
    assert SRC_KEY not in s3.objects  # 첫 파일이 확인되지 않으면 다음 파일로 가지 않는다


def test_lost_response_after_write_is_confirmed_by_retry():
    """올라갔는데 응답이 끊김 → 조건부 재시도가 412 → 내용 비교로 확인."""
    s3 = FakeS3(put_failures=["lost_after_write"])
    out = save(s3)
    assert out["files"][IN_KEY] == "existing"
    assert s3.objects[IN_KEY] == INPUT


def test_lost_response_every_time_stops():
    s3 = FakeS3(put_failures=[Lost()] * s3i.TRIES)
    with pytest.raises(s3i.S3InputError) as e:
        save(s3)
    assert SECRET not in str(e.value)


class ReadTimeoutError(Exception):
    """botocore 통신 오류 흉내(내장 ConnectionError를 상속하지 않음, 이름으로 판단)."""


class NoCredentialsError(Exception):
    """자격 증명 없음 흉내. 다시 시도해도 소용없으므로 바로 멈춰야 한다."""

    def __init__(self):
        super().__init__(SECRET)


def test_botocore_timeout_is_retried():
    s3 = FakeS3(put_failures=[ReadTimeoutError()])
    assert save(s3)["files"][IN_KEY] == "created"
    assert len([c for c in puts(s3) if c[1] == IN_KEY]) == 2


def test_credentials_error_stops_at_once_without_secret():
    s3 = FakeS3(put_failures=[NoCredentialsError()])
    with pytest.raises(s3i.S3InputError) as e:
        save(s3)
    assert len(puts(s3)) == 1
    assert "NoCredentialsError" in str(e.value) and SECRET not in str(e.value)


def test_download_bodies_are_closed():
    s3 = FakeS3()
    save(s3)
    assert s3.bodies and all(b.closed for b in s3.bodies)


def test_access_denied_stops_at_once_without_secret():
    s3 = FakeS3(put_failures=[ClientErr("AccessDenied")])
    with pytest.raises(s3i.S3InputError) as e:
        save(s3)
    assert len(puts(s3)) == 1
    assert "AccessDenied" in str(e.value) and SECRET not in str(e.value)


def test_second_file_failure_raises():
    s3 = FakeS3(put_failures=[None, ClientErr("AccessDenied")])
    with pytest.raises(s3i.S3InputError, match="sources"):
        save(s3)
    assert IN_KEY in s3.objects  # 첫 파일은 남겨 둔다(해가 없음, 지우지 않음)


def test_check_download_failure_stops_without_secret():
    s3 = FakeS3({IN_KEY: INPUT}, get_failure=ClientErr("AccessDenied"))
    with pytest.raises(s3i.S3InputError) as e:
        save(s3)
    assert "AccessDenied" in str(e.value) and SECRET not in str(e.value)


def test_module_does_not_import_boto3():
    code = (s3i.__file__ and open(s3i.__file__, encoding="utf-8").read()) or ""
    assert "import boto3" not in code and "delete_object" not in code
