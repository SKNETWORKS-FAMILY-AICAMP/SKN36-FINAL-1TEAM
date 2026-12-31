"""DB 저장 테스트. 실제 DB 없이 가짜 연결(커밋 때만 반영되는 메모리 DB)로 돈다."""

import re
from contextlib import contextmanager
from datetime import UTC, date, datetime
from decimal import Decimal
from pathlib import Path
from types import SimpleNamespace

import pytest

from export_forecast import db_input as di
from export_forecast import db_write as dw
from export_forecast import forecast_batch as fb
from export_forecast.data import COUNTRIES

ISO2 = {
    "IDN": "ID",
    "USA": "US",
    "THA": "TH",
    "PHL": "PH",
    "MYS": "MY",
    "GBR": "GB",
    "VNM": "VN",
    "MEX": "MX",
    "SGP": "SG",
    "JPN": "JP",
    "DEU": "DE",
    "FRA": "FR",
    "ITA": "IT",
    "ESP": "ES",
}
MARKETS = set(ISO2.values())
BASE = "2026-11"
SHA_A = "a" * 64
SHA_B = "b" * 64
BATCH = "123e4567-e89b-42d3-a456-426614174000"
SECRET = "host=10.1.2.3 password=hunter2"
REPO = Path(__file__).resolve().parents[2]


def make_rows(sha=SHA_A, load_id=1, bump=0):
    ma = {c: Decimal(1000 * (i + 1) + bump) for i, c in enumerate(COUNTRIES)}
    created = datetime(2026, 12, 31, 9, 0, tzinfo=UTC)
    return fb.build_rows(ma, BASE, ISO2, load_id, sha, created)


def make_plan(
    sha=SHA_A, attempt=1, run_reason="manual", log_uri="s3://bucket/forecast-input/x.csv"
):
    return {
        "dataset_code": "export_forecast",
        "stage": "load",
        "batch_id": BATCH,
        "attempt": attempt,
        "run_reason": run_reason,
        "input_count": 42,
        "planned_loaded_count": 42,
        "input_version": sha,
        "code_version": "abc123",
        "log_uri": log_uri,
    }


# ---- 가짜 DB ----


class FakeDB:
    """커밋 때만 반영되는 메모리 DB. pipeline_run·market_indicators만 흉내 낸다."""

    def __init__(self):
        self.runs = [
            {
                "pipeline_run_id": 1,
                "batch_id": "customs",
                "dataset_code": "customs",
                "stage": "load",
                "attempt": 1,
                "status": "success",
                "input_version": None,
            }
        ]
        self.rows = []  # market_indicators
        self.next_id = 2
        self.log = []
        self.fail = {}  # 이름 → 예외 (execute 이름, "commit", "commit_after_apply", "connect")
        self.rowcount_override = None
        self.force_next_id = None
        self.connects = 0
        self.rows_committed = False

    def connect(self):
        self.connects += 1
        if "connect" in self.fail:
            raise self.fail["connect"]
        return FakeConn(self)

    def current(self):
        """지금 조회되는 묶음: 성공 실행 중 기준월·created_at 최신."""
        ok = {
            r["pipeline_run_id"]
            for r in self.runs
            if r["dataset_code"] == "export_forecast" and r["status"] == "success"
        }
        groups = {}
        for r in self.rows:
            if r["forecast_run_id"] in ok:
                groups.setdefault(r["forecast_run_id"], []).append(r)
        full = [(rid, g) for rid, g in groups.items() if len(g) == 42]
        if not full:
            return None
        rid, g = max(full, key=lambda x: (x[1][0]["base_period"], x[1][0]["created_at"], x[0]))
        return {
            "forecast_run_id": rid,
            "base_period": g[0]["base_period"],
            "input_sha256": g[0]["input_sha256"],
        }


class FakeConn:
    def __init__(self, db):
        self.db = db
        self.autocommit = True
        self.read_only = None
        self.status = "IDLE"
        self.pending = None

    @property
    def info(self):
        if self.status == "IDLE" and "post_status" in self.db.fail and self.db.rows_committed:
            raise self.db.fail.pop("post_status")  # 커밋 뒤 상태 확인 실패(한 번만)
        return SimpleNamespace(transaction_status=SimpleNamespace(name=self.status))

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.db.log.append(("close", id(self)))
        if exc[0] is None and "close" in self.db.fail:  # 연결 종료 오류(한 번만)
            raise self.db.fail.pop("close")
        return False

    @contextmanager
    def transaction(self):
        self.db.log.append(("begin", id(self), self.read_only))
        self.status = "INTRANS"
        self.pending = {"runs": [], "rows": []}
        try:
            yield
        except BaseException:
            self.db.log.append(("rollback", id(self)))
            self.status, self.pending = "IDLE", None
            raise
        if "commit" in self.db.fail:  # 커밋 실패는 한 번만(확인용 새 연결은 정상)
            self.db.log.append(("commit_failed", id(self)))
            self.status, self.pending = "IDLE", None
            raise self.db.fail.pop("commit")
        self.db.runs += self.pending["runs"]
        self.db.rows += self.pending["rows"]
        self.db.rows_committed = True
        self.db.log.append(("commit", id(self)))
        self.status, self.pending = "IDLE", None
        if "commit_after_apply" in self.db.fail:  # 커밋은 됐지만 응답 전에 끊김(한 번만)
            raise self.db.fail.pop("commit_after_apply")

    def _name(self, sql):
        return {
            dw.SQL_LOCK: "lock",
            dw.SQL_BATCH_RUNS: "batch_runs",
            dw.SQL_RUN_ROWS: "run_rows",
            dw.SQL_CURRENT: "current",
            dw.SQL_INSERT_RUN: "insert_run",
            dw.SQL_INSERT_FAILED: "insert_failed",
            dw.SQL_INSERT_ROW: "insert_row",
        }[sql]

    def execute(self, sql, params=None):
        name = self._name(sql)
        self.db.log.append(("execute", name, id(self), self.status, params))
        assert self.status == "INTRANS", "트랜잭션 밖에서 실행"
        if name in self.db.fail:
            raise self.db.fail[name]
        runs = self.db.runs + self.pending["runs"]
        if name == "lock":
            return _cur([{"pg_advisory_xact_lock": ""}])
        if name == "batch_runs":
            return _cur(
                [
                    r
                    for r in runs
                    if r["batch_id"] == params["batch_id"]
                    and r["dataset_code"] == "export_forecast"
                ]
            )
        if name == "run_rows":
            return _cur(
                [
                    r
                    for r in self.db.rows + self.pending["rows"]
                    if r["forecast_run_id"] == params["forecast_run_id"]
                ]
            )
        if name == "current":
            assert params == {"model_version": "moving_average_3", "hs_code": "3304991000"}
            cur = self.db.current()
            return _cur([cur] if cur else [])
        if name in ("insert_run", "insert_failed"):
            if any(
                r["batch_id"] == params["batch_id"] and r["attempt"] == params["attempt"]
                for r in runs
            ):
                raise RuntimeError("duplicate key (batch_id, dataset_code, stage, attempt)")
            rid = self.db.force_next_id or self.db.next_id
            self.db.next_id += 1
            self.pending["runs"].append(
                {
                    **params,
                    "pipeline_run_id": rid,
                    "dataset_code": "export_forecast",
                    "stage": "load",
                    "status": "success" if name == "insert_run" else "failed",
                }
            )
            return _cur([{"pipeline_run_id": rid}])
        raise AssertionError(name)

    def cursor(self):
        return FakeCursor(self)


class FakeCursor:
    def __init__(self, conn):
        self.conn, self.rowcount = conn, -1

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def executemany(self, sql, seq):
        conn = self.conn
        assert sql == dw.SQL_INSERT_ROW and conn.status == "INTRANS"
        seq = list(seq)
        conn.db.log.append(("executemany", id(conn), len(seq)))
        if "insert_row" in conn.db.fail:
            raise conn.db.fail["insert_row"]
        conn.pending["rows"] += [dict(r) for r in seq]
        self.rowcount = conn.db.rowcount_override or len(seq)


def _cur(rows):
    return SimpleNamespace(fetchall=lambda: rows, fetchone=lambda: rows[0] if rows else None)


def executed(db, name):
    return [e for e in db.log if e[0] == "execute" and e[1] == name]


def store(db, rows=None, plan=None):
    return dw.store(db.connect, rows=rows or make_rows(), plan=plan or make_plan(), markets=MARKETS)


# ---- 저장할지 판단 ----

KEY_A = {"base_period": "2026-11-01", "input_sha256": SHA_A}
CUR_A = {"base_period": date(2026, 11, 1), "input_sha256": SHA_A}
CUR_B = {"base_period": date(2026, 11, 1), "input_sha256": SHA_B}


@pytest.mark.parametrize(
    "batch_id,current,reason,expected",
    [
        (7, None, "retry", "existing"),
        (None, CUR_A, "scheduled", "skip"),  # 지금 조회되는 묶음과 같음
        (None, CUR_B, "scheduled", "insert"),  # 실적 정정으로 해시가 다름
        (None, CUR_A, "manual", "insert"),  # 사람이 일부러 다시 실행
        (None, CUR_B, "correction", "insert"),
        (None, None, "scheduled", "insert"),  # 조회되는 묶음 없음
        (None, {"base_period": date(2026, 10, 1), "input_sha256": SHA_A}, "scheduled", "insert"),
    ],
)
def test_decide(batch_id, current, reason, expected):
    action, _ = dw.decide(batch_success_id=batch_id, current=current, key=KEY_A, run_reason=reason)
    assert action == expected


def test_a_b_a_saves_new_batch():
    """A → B → A: 지금 조회되는 것은 B이므로 A를 다시 저장한다."""
    db = FakeDB()
    assert (
        store(db, make_rows(SHA_A), make_plan(SHA_A, run_reason="scheduled"))["status"]
        == "inserted"
    )
    b_plan = {
        **make_plan(SHA_B, run_reason="correction"),
        "batch_id": "223e4567-e89b-42d3-a456-426614174000",
    }
    assert store(db, make_rows(SHA_B), b_plan)["status"] == "inserted"
    a2 = {
        **make_plan(SHA_A, run_reason="scheduled"),
        "batch_id": "323e4567-e89b-42d3-a456-426614174000",
    }
    later = [{**r, "created_at": "2026-12-31T10:00:00+00:00"} for r in make_rows(SHA_A)]
    assert store(db, later, a2)["status"] == "inserted"
    assert len(db.rows) == 126


# ---- 정상 저장 ----


def test_insert_one_transaction_lock_first():
    db = FakeDB()
    out = store(db)
    assert out["status"] == "inserted" and out["forecast_run_id"] == 2
    tx = [e for e in db.log if e[0] in ("begin", "execute", "executemany", "commit")]
    assert tx[0][0] == "begin" and tx[0][2] is False  # 쓰기 트랜잭션
    assert tx[1][1] == "lock"  # 첫 문장이 advisory lock
    assert len({e[2] if e[0] == "execute" else e[1] for e in tx[1:]}) == 1  # 같은 연결
    assert [e[0] for e in tx].count("commit") == 1 and tx[-1][0] == "commit"
    run = db.runs[-1]
    assert run["status"] == "success" and run["dataset_code"] == "export_forecast"
    assert run["input_version"] == SHA_A and run["loaded_count"] == 42 and run["attempt"] == 1
    assert run["log_uri"] == "s3://bucket/forecast-input/x.csv"
    assert len(db.rows) == 42 and {r["forecast_run_id"] for r in db.rows} == {2}
    r = db.rows[0]
    assert isinstance(r["base_period"], date) and isinstance(r["period"], date)
    assert isinstance(r["created_at"], datetime) and r["created_at"].tzinfo is not None
    assert isinstance(r["value"], Decimal) and r["lower_value"] is None


def test_existing_same_batch_returns_number_without_insert():
    db = FakeDB()
    first = store(db)
    retry = [{**r, "created_at": "2026-12-31T11:00:00+00:00"} for r in make_rows()]  # 재계산
    again = store(db, retry, make_plan(attempt=2, run_reason="retry"))
    assert again["status"] == "existing" and again["forecast_run_id"] == first["forecast_run_id"]
    assert len(db.rows) == 42 and len(db.runs) == 2
    assert len(executed(db, "insert_run")) == 1


def test_existing_batch_with_different_rows_is_error():
    db = FakeDB()
    store(db)
    out = store(db, make_rows(bump=1), make_plan(attempt=2, run_reason="retry"))
    assert out["status"] == "failed" and "다른 42행" in out["error"]
    assert out["failure_record"]["action"] == "already_success"
    assert len(db.rows) == 42 and len(db.runs) == 2


def test_existing_batch_with_different_hash_is_error():
    db = FakeDB()
    store(db)
    out = store(db, make_rows(SHA_B), make_plan(SHA_B, attempt=2, run_reason="retry"))
    assert out["status"] == "failed" and "다른 입력 해시" in out["error"]


def test_scheduled_same_current_is_skipped():
    db = FakeDB()
    store(db)
    plan = {**make_plan(run_reason="scheduled"), "batch_id": "223e4567-e89b-42d3-a456-426614174000"}
    out = store(db, make_rows(), plan)
    assert out["status"] == "skipped" and len(db.rows) == 42 and len(db.runs) == 2


def test_manual_same_hash_is_saved_again():
    db = FakeDB()
    store(db)
    plan = {**make_plan(), "batch_id": "223e4567-e89b-42d3-a456-426614174000"}
    assert store(db, make_rows(), plan)["status"] == "inserted" and len(db.rows) == 84


# ---- 연결 상태 ----


def test_requires_autocommit_idle_connection():
    db = FakeDB()
    conn = FakeConn(db)
    conn.autocommit = False
    with pytest.raises(dw.WriteError, match="autocommit"):
        dw.save_batch(conn, rows=make_rows(), plan=make_plan(), markets=MARKETS)
    conn = FakeConn(db)
    conn.status = "INTRANS"
    with pytest.raises(dw.WriteError, match="열린 트랜잭션"):
        dw.save_batch(conn, rows=make_rows(), plan=make_plan(), markets=MARKETS)
    assert not executed(db, "lock")


# ---- 확정 실패: 롤백 + failed 기록 ----


def test_rowcount_mismatch_rolls_back_and_records_failure():
    db = FakeDB()
    db.rowcount_override = 41
    out = store(db)
    assert out["status"] == "failed" and "행 수 41" in out["error"]
    assert db.rows == [] and ("rollback",) == db.log[[e[0] for e in db.log].index("rollback")][:1]
    failed = [r for r in db.runs if r["status"] == "failed"]
    assert (
        len(failed) == 1
        and failed[0]["attempt"] == 1
        and "WriteError" in failed[0]["error_summary"]
    )
    assert not any(
        r["status"] == "success" and r["dataset_code"] == "export_forecast" for r in db.runs
    )


def test_run_id_equal_to_input_load_run_id_is_rejected():
    db = FakeDB()
    db.force_next_id = 1
    out = store(db)
    assert out["status"] == "failed" and "입력 적재 번호" in out["error"] and db.rows == []


def test_db_error_message_is_not_recorded():
    db = FakeDB()
    db.fail["insert_row"] = RuntimeError(f"insert failed: {SECRET}")
    out = store(db)
    assert out["status"] == "failed" and out["error"].startswith("RuntimeError")
    assert db.rows == [] and out["failure_record"]["action"] == "recorded"
    summary = [r for r in db.runs if r["status"] == "failed"][0]["error_summary"]
    for text in (str(out), summary):
        assert "hunter2" not in text and "10.1.2.3" not in text


def test_same_attempt_already_recorded_needs_new_attempt():
    db = FakeDB()
    db.rowcount_override = 41
    store(db)  # attempt 1 failed 기록
    db.rowcount_override = None
    out = store(db)  # 같은 attempt로 다시
    assert out["status"] == "failed" and "attempt를 올려야" in out["error"]
    assert out["failure_record"]["action"] == "already_recorded"
    assert store(db, plan=make_plan(attempt=2, run_reason="retry"))["status"] == "inserted"


def test_failure_record_error_keeps_original_error():
    db = FakeDB()
    db.fail["insert_row"] = RuntimeError(SECRET)
    db.fail["insert_failed"] = RuntimeError(f"record failed: {SECRET}")
    out = store(db)
    assert out["status"] == "failed" and out["error"].startswith("RuntimeError")
    assert out["failure_record_error"].startswith("RuntimeError")
    assert "hunter2" not in str(out)


# ---- 커밋 결과 불명 ----


def test_commit_applied_but_connection_lost_is_confirmed():
    db = FakeDB()
    db.fail["commit_after_apply"] = RuntimeError(f"server closed: {SECRET}")
    out = store(db)
    assert out["status"] == "inserted" and out["forecast_run_id"] == 2
    assert not any(r["status"] == "failed" for r in db.runs)


def test_commit_unknown_not_found_records_nothing():
    db = FakeDB()
    db.fail["commit"] = RuntimeError(f"server closed: {SECRET}")
    out = store(db)
    assert out["status"] == "unknown" and "CommitUnknownError" in out["error"]
    assert "찾지 못함" in out["confirm"]
    assert not executed(db, "insert_failed") and db.rows == []
    assert "hunter2" not in str(out)


def test_commit_unknown_and_confirm_fails():
    db = FakeDB()
    db.fail["commit"] = RuntimeError(SECRET)
    real_connect = db.connect

    def connect_once():
        if db.connects >= 1:
            db.connects += 1
            raise RuntimeError(f"cannot connect: {SECRET}")
        return real_connect()

    out = dw.store(connect_once, rows=make_rows(), plan=make_plan(), markets=MARKETS)
    assert out["status"] == "unknown" and out["confirm_error"].startswith("RuntimeError")
    assert "hunter2" not in str(out) and not executed(db, "insert_failed")


# ---- DB에 붙기 전 검사 ----


@pytest.mark.parametrize(
    "rows,plan",
    [
        (make_rows()[:-1], make_plan()),  # 41행
        (make_rows(), make_plan(log_uri="")),  # 입력 파일 위치 없음
        (make_rows(), make_plan(SHA_B)),  # 실행 해시 ≠ 행 해시
        (make_rows(), {**make_plan(), "dataset_code": "customs"}),
        (make_rows(), {**make_plan(), "batch_id": "not-a-uuid"}),
    ],
)
def test_invalid_request_never_connects(rows, plan):
    db = FakeDB()
    out = dw.store(db.connect, rows=rows, plan=plan, markets=MARKETS)
    assert out["status"] == "invalid" and db.connects == 0


def test_count_rules_are_enforced_independently():
    """국가 2개·6행·계획 6행처럼 서로 맞춘 작은 묶음도, input_count=1도 연결 전에 막는다 (R104)."""
    db = FakeDB()
    two = {"US", "JP"}
    small = [r for r in make_rows() if r["country_code"] in two]
    plan6 = {**make_plan(), "planned_loaded_count": 6}
    out = dw.store(db.connect, rows=small, plan=plan6, markets=two)
    assert out["status"] == "invalid" and "판매 대상 국가가 2개" in out["error"]
    for override, msg in (
        ({"input_count": 1}, "input_count"),
        ({"input_count": 41}, "input_count"),
        ({"planned_loaded_count": 41}, "planned_loaded_count"),
    ):
        out = dw.store(
            db.connect, rows=make_rows(), plan={**make_plan(), **override}, markets=MARKETS
        )
        assert out["status"] == "invalid" and msg in out["error"]
    assert db.connects == 0 and db.rows == []


# ---- 커밋 뒤 오류: 저장 실패로 보지 않고 새 연결에서 내용 확인 (R104) ----


@pytest.mark.parametrize("kind", ["close", "post_status"])
def test_error_after_commit_is_confirmed_not_failed(kind):
    db = FakeDB()
    db.fail[kind] = RuntimeError(f"after commit: {SECRET}")
    out = store(db)
    assert out["status"] == "inserted" and out["forecast_run_id"] == 2
    assert out["cleanup_error"].startswith(("RuntimeError", "CommitUnknownError"))
    assert len(db.rows) == 42 and not executed(db, "insert_failed")
    assert "hunter2" not in str(out)


def test_error_after_commit_with_changed_content_stays_unknown():
    """커밋 뒤 확인에서 내용이 다르면 성공으로 바꾸지 않는다(already_success만 믿지 않음)."""
    db = FakeDB()
    db.fail["close"] = RuntimeError(SECRET)
    real_exit = FakeConn.__exit__

    def tamper_exit(self, *exc):
        if db.rows and db.rows[0]["value"] != Decimal(-1):
            db.rows[0] = {**db.rows[0], "value": db.rows[0]["value"] + 1}  # 다른 내용이 저장된 상황
        return real_exit(self, *exc)

    FakeConn.__exit__ = tamper_exit
    try:
        out = store(db)
    finally:
        FakeConn.__exit__ = real_exit
    assert out["status"] == "unknown" and "다른 42행" in out["confirm_error"]
    assert not executed(db, "insert_failed")


def test_close_error_after_skip_keeps_skip():
    db = FakeDB()
    store(db)
    db.fail["close"] = RuntimeError(SECRET)
    plan = {**make_plan(run_reason="scheduled"), "batch_id": "223e4567-e89b-42d3-a456-426614174000"}
    out = store(db, make_rows(), plan)
    assert out["status"] == "skipped" and "cleanup_error" in out
    assert len(db.rows) == 42 and not executed(db, "insert_failed")


# ---- 최신 묶음 SQL이 기준 SQL과 같은지 ----


def _from_to_limit(sql: str) -> str:
    body = sql[sql.index("FROM market_indicators m") : sql.index("LIMIT 1") + len("LIMIT 1")]
    body = re.sub(r"--[^\n]*", "", body)
    return " ".join(body.split())


def test_current_sql_matches_refdata_query():
    ref = (REPO / "web/refdata/sql/queries/latest_export_forecast.sql").read_text(encoding="utf-8")
    assert _from_to_limit(dw.SQL_CURRENT) == _from_to_limit(ref)


def test_error_summary():
    assert dw.error_summary(dw.WriteError("행 수 41")) == "WriteError: 행 수 41"
    assert dw.error_summary(di.DbInputError("x")).startswith("DbInputError: x")
    assert "hunter2" not in dw.error_summary(RuntimeError(SECRET))
