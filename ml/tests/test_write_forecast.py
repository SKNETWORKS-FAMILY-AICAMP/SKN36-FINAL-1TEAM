"""시험 실행 폴더 → S3 → DB 저장(write_forecast) 테스트. 가짜 S3·가짜 저장으로만 돈다."""

import csv
import io
import json
from contextlib import contextmanager

import pytest
from test_db_input import BATCH_ID, raw_rows, write_snapshot
from test_s3_input import ClientErr, FakeS3

from export_forecast import db_read as dr
from export_forecast import db_write as dw
from export_forecast import run_db_forecast as rdf
from export_forecast import write_forecast as wf

BUCKET = "test-bucket"


def make_dry(tmp_path, *, as_db=True):
    """스냅샷 파일로 시험 실행 폴더를 만든다. as_db면 DB에서 읽은 실행처럼 input_source만 바꾼다
    (테스트 전용. 실제 DB 실행 폴더와 같은 모양)."""
    trade, runs = write_snapshot(tmp_path, raw_rows())
    out = tmp_path / "dry"
    code = rdf.main(["--out", str(out), "--snapshot-trade", str(trade), "--snapshot-runs",
                     str(runs), "--batch-id", BATCH_ID])  # fmt: skip
    assert code == 0
    if as_db:
        _edit_json(out / "run_record.json", input_source="db")
    return out


@pytest.fixture()
def folder(tmp_path):
    return make_dry(tmp_path)


class FakeStore:
    """dw.store 대신. 불린 순서와 받은 값을 남긴다."""

    def __init__(self, log, result):
        self.log, self.result, self.calls = log, result, []

    def __call__(self, connect, *, rows, plan, markets):
        self.log.append("store")
        self.calls.append({"rows": rows, "plan": plan, "markets": markets})
        return self.result


class LoggingS3(FakeS3):
    def __init__(self, log, **kw):
        super().__init__(**kw)
        self.log = log

    def put_object(self, **kw):
        self.log.append(("put", kw["Key"].rsplit(".", 2)[-2]))
        return super().put_object(**kw)


def never_connect():
    raise AssertionError("DB 연결을 열면 안 된다")


class CheckConn:
    """적재 번호 확인 조회에만 답하는 가짜 연결. 그 밖의 SQL(쓰기)은 실패한다."""

    def __init__(self, successful):
        self.successful, self.read_only, self.closed, self.queries = successful, False, False, []
        self.in_tx = False

    @contextmanager
    def transaction(self):
        self.tx_read_only, self.in_tx = self.read_only, True
        yield
        self.in_tx = False

    def execute(self, sql, params=None):
        assert sql == dr.SQL_SUCCESSFUL_RUNS, "확인 조회 말고는 실행하면 안 된다"
        assert self.in_tx and self.tx_read_only
        self.queries.append(params)
        found = [{"pipeline_run_id": i} for i in params[0] if i in self.successful]
        return type("Result", (), {"fetchall": lambda _: found})()

    def close(self):
        self.closed = True


class CheckConnect:
    def __init__(self, log, successful=frozenset({1})):
        self.log, self.successful, self.conns = log, successful, []

    def __call__(self):
        self.log.append("check")
        self.conns.append(CheckConn(self.successful))
        return self.conns[-1]


def run(folder, monkeypatch, result, *, extra=(), s3=None, log=None, connect=None):
    log = [] if log is None else log
    store = FakeStore(log, result)
    monkeypatch.setattr(dw, "store", store)
    s3 = s3 or LoggingS3(log)
    connect = connect or CheckConnect(log)
    code = wf.main(["--from", str(folder), "--bucket", BUCKET, *extra],
                   client=s3, connect=connect)  # fmt: skip
    return code, store, s3, log


def records(folder):
    return sorted(folder.glob("write_*.json"))


def read_record(folder, index=-1):
    return json.loads(records(folder)[index].read_text(encoding="utf-8"))


def test_s3_files_first_then_store(folder, monkeypatch):
    code, store, s3, log = run(folder, monkeypatch, {"status": "inserted", "forecast_run_id": 7})
    assert code == 0
    assert [x if isinstance(x, str) else x[0] for x in log] == ["check", "put", "put", "store"]
    plan = store.calls[0]["plan"]
    sha = plan["input_version"]
    assert plan["log_uri"] == f"s3://{BUCKET}/forecast-input/{sha}.csv"
    assert plan["attempt"] == 1 and plan["batch_id"] == BATCH_ID
    assert len(store.calls[0]["rows"]) == 42 and len(store.calls[0]["markets"]) == 14
    # 로컬 파일과 같은 바이트를 올렸다
    assert s3.objects[f"forecast-input/{sha}.csv"] == (folder / f"{sha}.csv").read_bytes()
    src = f"{sha}.{BATCH_ID}.sources.csv"
    assert s3.objects[f"forecast-input/{src}"] == (folder / src).read_bytes()
    record = read_record(folder)
    assert record["status"] == "inserted" and record["db_written"] is True
    assert record["db"]["forecast_run_id"] == 7
    assert set(record["code_sha256"]) == set(wf.CODE_FILES)


def test_rows_read_back_match_dry_run_types(folder):
    prep = wf.load_folder(folder)
    us = [r for r in prep.rows if r["country_code"] == "US"]
    assert [r["horizon"] for r in us] == [1, 2, 3]
    assert all(type(r["input_load_run_id"]) is int and r["lower_value"] is None for r in us)
    assert str(us[0]["value"]).isdigit()


def test_s3_failure_never_touches_db(folder, monkeypatch):
    s3 = LoggingS3([], put_failures=[None, ClientErr("AccessDenied")])
    code, store, _, _ = run(folder, monkeypatch, {"status": "inserted"}, s3=s3)
    assert code == 1 and store.calls == []
    record = read_record(folder)
    assert record["status"] == "s3_failed" and record["db_written"] is False
    assert "AccessDenied" in record["error"]


def test_s3_client_creation_failure_never_touches_db(folder, monkeypatch):
    def broken(region):
        raise RuntimeError("no credentials secret-value")

    monkeypatch.setattr(wf, "_s3_client", broken)
    store = FakeStore([], {"status": "inserted"})
    monkeypatch.setattr(dw, "store", store)
    code = wf.main(["--from", str(folder), "--bucket", BUCKET], connect=never_connect)
    assert code == 1 and store.calls == []
    text = records(folder)[0].read_text(encoding="utf-8")
    assert "RuntimeError" in text and "secret-value" not in text


@pytest.mark.parametrize(
    "status,written,code",
    [("unknown", None, 1), ("existing", False, 0), ("skipped", False, 0), ("failed", False, 1),
     ("invalid", False, 1)],
)  # fmt: skip
def test_db_written_follows_store_status(folder, monkeypatch, status, written, code):
    got, _, _, _ = run(folder, monkeypatch, {"status": status})
    assert got == code
    assert read_record(folder)["db_written"] is written


def test_unknown_then_same_attempt_recheck_is_allowed(folder, monkeypatch):
    """결과 불명 뒤에는 attempt를 올리지 않고 같은 attempt로 다시 확인한다(기록은 새 파일)."""
    first = LoggingS3([])
    code, store, _, _ = run(folder, monkeypatch, {"status": "unknown"}, s3=first)
    assert code == 1 and read_record(folder)["db_written"] is None
    code, store, _, _ = run(folder, monkeypatch, {"status": "existing", "forecast_run_id": 5},
                            s3=LoggingS3([], objects=first.objects))  # fmt: skip
    assert code == 0 and store.calls[0]["plan"]["attempt"] == 1
    assert len(records(folder)) == 2
    assert read_record(folder, 0)["status"] == "unknown"  # 앞 기록은 그대로
    assert read_record(folder, 1)["db"]["forecast_run_id"] == 5


def test_attempt_option_is_passed_to_store(folder, monkeypatch):
    code, store, _, _ = run(folder, monkeypatch, {"status": "inserted"}, extra=["--attempt", "2"])
    assert code == 0 and store.calls[0]["plan"]["attempt"] == 2
    assert read_record(folder)["attempt"] == 2


def test_invalid_plan_is_stopped_before_upload(folder, monkeypatch):
    _edit_json(folder / "planned_run.json", dataset_code="other")
    s3 = LoggingS3([])
    code, store, _, _ = run(folder, monkeypatch, {"status": "inserted"}, s3=s3)
    assert code == 1 and s3.calls == [] and store.calls == []
    assert read_record(folder)["status"] == "invalid"


def test_existing_files_in_s3_are_reused(folder, monkeypatch):
    first = LoggingS3([])
    run(folder, monkeypatch, {"status": "failed"}, s3=first)
    again = LoggingS3([], objects=first.objects)
    code, _, _, _ = run(folder, monkeypatch, {"status": "inserted"}, s3=again,
                        extra=["--attempt", "2"])  # fmt: skip
    assert code == 0
    assert set(read_record(folder)["s3"]["files"].values()) == {"existing"}


def test_password_env_never_recorded(folder, monkeypatch):
    monkeypatch.setenv("PGPASSWORD", "pw-must-not-appear")
    run(folder, monkeypatch, {"status": "inserted", "forecast_run_id": 1})
    assert "pw-must-not-appear" not in records(folder)[0].read_text(encoding="utf-8")


def test_record_write_failure_keeps_db_result(folder, monkeypatch, capsys):
    real = rdf._dump

    def broken(path, data):
        if path.name.startswith("write_"):
            raise OSError("disk full")
        real(path, data)

    monkeypatch.setattr(rdf, "_dump", broken)
    code, _, _, _ = run(folder, monkeypatch, {"status": "inserted", "forecast_run_id": 9})
    assert code == 0  # DB 저장 결과를 기록 실패로 바꾸지 않는다
    out = json.loads(capsys.readouterr().out.strip().splitlines()[-1])
    assert out["status"] == "inserted" and out["record_error"] == "OSError"


# ---- 폴더 검사: 실패하면 기록 파일도 만들지 않고 S3·DB에 손대지 않는다 ----


def _edit_json(path, **changes):
    data = json.loads(path.read_text(encoding="utf-8"))
    for k, v in changes.items():
        if v is None:
            data.pop(k, None)
        else:
            data[k] = v
    path.write_text(json.dumps(data), encoding="utf-8")


def _sha(folder):
    return json.loads((folder / "run_record.json").read_text(encoding="utf-8"))["input_sha256"]


def _rewrite_rows(folder, fn):
    path = folder / "forecast_rows.csv"
    rows = list(csv.DictReader(io.StringIO(path.read_text(encoding="utf-8"))))
    fn(rows)
    buf = io.StringIO()
    w = csv.DictWriter(buf, fieldnames=rdf.ROW_COLUMNS, lineterminator="\n")
    w.writeheader()
    w.writerows(rows)
    path.write_text(buf.getvalue(), encoding="utf-8")


def _drop_last_source(folder):
    path = folder / f"{_sha(folder)}.{BATCH_ID}.sources.csv"
    lines = path.read_text(encoding="utf-8").splitlines(keepends=True)
    path.write_text("".join(lines[:-1]), encoding="utf-8")


def _rewrite_sources(folder, row_index, key, value):
    path = folder / f"{_sha(folder)}.{BATCH_ID}.sources.csv"
    rows = list(csv.DictReader(io.StringIO(path.read_text(encoding="utf-8"))))
    rows[row_index][key] = value
    buf = io.StringIO()
    w = csv.DictWriter(buf, fieldnames=rdf.SOURCE_COLUMNS, lineterminator="\n")
    w.writeheader()
    w.writerows(rows)
    path.write_text(buf.getvalue(), encoding="utf-8", newline="")


def _shift_base(rows):
    """모든 행의 기준월을 한 달 앞으로(형식은 정상, 입력과는 다름)."""
    for r in rows:
        r["base_period"] = "2026-10-01"
        r["period"] = {"1": "2026-11-01", "2": "2026-12-01", "3": "2027-01-01"}[r["horizon"]]


def _set(row_index, key, value):
    def fn(rows):
        rows[row_index][key] = value

    return fn


TAMPER = {
    "not_complete": lambda f: _edit_json(f / "run_record.json", status="failed"),
    "no_markets": lambda f: _edit_json(f / "run_record.json", markets=None),
    "batch_mismatch": lambda f: _edit_json(
        f / "planned_run.json", batch_id="223e4567-e89b-42d3-a456-426614174000"
    ),
    "input_changed": lambda f: (f / f"{_sha(f)}.csv").write_bytes(
        (f / f"{_sha(f)}.csv").read_bytes() + b"KR,US,3304991000,2026-12,1\n"
    ),
    "sources_missing_row": _drop_last_source,
    "sources_file_gone": lambda f: (f / f"{_sha(f)}.{BATCH_ID}.sources.csv").unlink(),
    "value_not_integer": lambda f: _rewrite_rows(f, _set(0, "value", "1.5")),
    "row_sha_changed": lambda f: _rewrite_rows(f, _set(0, "input_sha256", "b" * 64)),
    "horizon_text": lambda f: _rewrite_rows(f, _set(0, "horizon", "x")),
    "value_wrong_but_valid": lambda f: _rewrite_rows(f, _set(0, "value", "1000")),
    "base_shifted": lambda f: _rewrite_rows(f, _shift_base),
    "source_file_id_zero": lambda f: _rewrite_sources(f, 0, "source_file_id", "0"),
    "load_run_id_changed": lambda f: _rewrite_sources(f, 0, "load_run_id", "2"),
    "markets_old_list": lambda f: _edit_json(f / "run_record.json", markets=["US"]),
    "record_base_differs": lambda f: _edit_json(f / "run_record.json", base_period="2026-10"),
    "no_code_version": lambda f: _edit_json(f / "planned_run.json", code_version=None),
    "source_not_db": lambda f: _edit_json(f / "run_record.json", input_source="db-copy"),
    "source_missing": lambda f: _edit_json(f / "run_record.json", input_source=None),
}


@pytest.mark.parametrize("name", sorted(TAMPER))
def test_bad_folder_stops_before_anything(folder, monkeypatch, name):
    TAMPER[name](folder)
    store = FakeStore([], {"status": "inserted"})
    monkeypatch.setattr(dw, "store", store)
    s3 = FakeS3()
    with pytest.raises(SystemExit):
        wf.main(["--from", str(folder), "--bucket", BUCKET], client=s3, connect=never_connect)
    assert s3.calls == [] and store.calls == []
    assert not records(folder)


@pytest.mark.parametrize("extra", [["--attempt", "0"], ["--bucket"]])
def test_bad_args_stop(folder, extra):
    args = ["--from", str(folder), "--bucket", BUCKET]
    args = args[:-2] + extra if extra == ["--bucket"] else args + extra
    with pytest.raises(SystemExit):
        wf.main(args, client=FakeS3(), connect=never_connect)
    assert not records(folder)


def test_missing_folder_stops(tmp_path):
    with pytest.raises(SystemExit):
        wf.main(["--from", str(tmp_path / "none"), "--bucket", BUCKET], client=FakeS3())


# ---- 컨테이너(.git 없음)의 코드 버전 ----

GOOD_COMMIT = "0123456789abcdef0123456789abcdef01234567"


@pytest.mark.parametrize(
    "env,expected",
    [(GOOD_COMMIT, GOOD_COMMIT), (GOOD_COMMIT.upper(), None), ("abc", None), ("", None),
     (GOOD_COMMIT + "0", None)],
)  # fmt: skip
def test_code_version_from_env_without_git(monkeypatch, env, expected):
    monkeypatch.setattr(rdf, "_git", lambda *a: None)
    monkeypatch.setenv("FITCH_CODE_VERSION", env)
    assert rdf.code_version() == expected


def test_git_head_wins_over_env(monkeypatch):
    monkeypatch.setattr(rdf, "_git", lambda *a: "f" * 40)
    monkeypatch.setenv("FITCH_CODE_VERSION", GOOD_COMMIT)
    assert rdf.code_version() == "f" * 40


def test_container_run_records_env_commit(tmp_path, monkeypatch):
    """git이 없을 때 시험 실행 · 저장 기록 모두 빌드 때 넣은 커밋을 남긴다."""
    monkeypatch.setattr(rdf, "_git", lambda *a: None)
    monkeypatch.setenv("FITCH_CODE_VERSION", GOOD_COMMIT)
    trade, runs = write_snapshot(tmp_path, raw_rows())
    out = tmp_path / "dry"
    assert rdf.main(["--out", str(out), "--snapshot-trade", str(trade), "--snapshot-runs",
                     str(runs), "--batch-id", BATCH_ID]) == 0  # fmt: skip
    _edit_json(out / "run_record.json", input_source="db")
    plan = json.loads((out / "planned_run.json").read_text(encoding="utf-8"))
    assert plan["code_version"] == GOOD_COMMIT
    assert (
        json.loads((out / "run_record.json").read_text(encoding="utf-8"))["code_version"]
        == GOOD_COMMIT
    )
    code, store, _, _ = run(out, monkeypatch, {"status": "inserted", "forecast_run_id": 1})
    assert code == 0 and store.calls[0]["plan"]["code_version"] == GOOD_COMMIT
    assert read_record(out)["code_version"] == GOOD_COMMIT


def test_container_without_commit_cannot_write(tmp_path, monkeypatch):
    monkeypatch.setattr(rdf, "_git", lambda *a: None)
    monkeypatch.setenv("FITCH_CODE_VERSION", "")
    trade, runs = write_snapshot(tmp_path, raw_rows())
    out = tmp_path / "dry"
    assert rdf.main(["--out", str(out), "--snapshot-trade", str(trade), "--snapshot-runs",
                     str(runs), "--batch-id", BATCH_ID]) == 0  # fmt: skip
    _edit_json(out / "run_record.json", input_source="db")
    wf.load_folder(out)  # 폴더 검사는 통과하고 코드 버전에서만 멈춘다
    with pytest.raises(SystemExit):
        wf.main(["--from", str(out), "--bucket", BUCKET], client=FakeS3(), connect=never_connect)
    assert not records(out)


# ---- 시험 데이터 저장 방지: 스냅샷 폴더 거부 + 대상 DB 적재 번호 확인 ----


def test_unchanged_snapshot_folder_is_rejected(tmp_path):
    out = make_dry(tmp_path, as_db=False)
    with pytest.raises(wf.FolderError, match="스냅샷"):
        wf.load_folder(out)
    with pytest.raises(SystemExit):
        wf.main(["--from", str(out), "--bucket", BUCKET], client=FakeS3(), connect=never_connect)
    assert not records(out)


def test_check_query_is_read_only_and_gets_all_ids(folder, monkeypatch):
    _rewrite_sources(folder, 0, "load_run_id", "1")  # 그대로(행 적재 번호 1)
    _edit_json(folder / "run_record.json", input_load_run_id=3, row_load_run_ids=[1])
    # 기준 적재 번호 3으로 다시 계산한 42행이어야 폴더 검사를 통과한다
    _rewrite_rows(folder, lambda rows: [r.update(input_load_run_id="3") for r in rows])
    prep = wf.load_folder(folder)
    assert prep.load_run_ids == {1, 3}
    log = []
    connect = CheckConnect(log, successful=frozenset({1, 3}))
    code, store, _, _ = run(folder, monkeypatch, {"status": "inserted"}, log=log, connect=connect)
    assert code == 0 and len(store.calls) == 1
    (conn,) = connect.conns
    assert conn.queries == [([1, 3],)] and conn.tx_read_only and conn.closed


def test_missing_load_run_id_is_invalid_before_s3(folder, monkeypatch):
    log = []
    s3 = LoggingS3(log)
    connect = CheckConnect(log, successful=frozenset())
    code, store, _, _ = run(folder, monkeypatch, {"status": "inserted"}, s3=s3, log=log,
                            connect=connect)  # fmt: skip
    assert code == 1 and s3.calls == [] and store.calls == [] and log == ["check"]
    record = read_record(folder)
    assert record["status"] == "invalid" and record["db_written"] is False
    assert "[1]" in record["error"] and "customs/load/success" in record["error"]
    assert connect.conns[0].closed


def test_check_connection_error_stops_before_s3(folder, monkeypatch):
    def broken():
        raise OSError("connection to host db:5432 failed secret-value")

    s3 = LoggingS3([])
    code, store, _, _ = run(folder, monkeypatch, {"status": "inserted"}, s3=s3, connect=broken)
    assert code == 1 and s3.calls == [] and store.calls == []
    record = read_record(folder)
    assert record["status"] == "db_check_failed" and record["db_written"] is False
    assert record["error"] == "OSError"
    text = records(folder)[0].read_text(encoding="utf-8")
    assert "secret-value" not in text and "5432" not in text


def test_check_query_error_closes_connection(folder, monkeypatch):
    class Failing(CheckConn):
        def execute(self, sql, params=None):
            raise RuntimeError("relation does not exist")

    conns = []

    def connect():
        conns.append(Failing(frozenset({1})))
        return conns[-1]

    code, store, s3, _ = run(folder, monkeypatch, {"status": "inserted"}, connect=connect)
    assert code == 1 and s3.calls == [] and store.calls == []
    assert read_record(folder)["status"] == "db_check_failed" and conns[0].closed
