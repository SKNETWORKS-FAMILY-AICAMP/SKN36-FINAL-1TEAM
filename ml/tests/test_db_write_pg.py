"""실제 PostgreSQL에서 저장 코드를 검증한다. 로컬 임시 DB에서만 돈다.

평소에는 DB 테스트를 건너뛴다(대상 DB 보호 검사 테스트는 DB 없이 항상 돈다).
실행 방법(저장소 루트, PowerShell 기준은 web/refdata/README.md와 같다):
    docker compose -p fitch-ml-pgtest --profile refdb up -d refdb       # 127.0.0.1:5433
    # 공용 DB와 이름이 다른 전용 DB를 만들고, 지워도 된다는 표식을 DB 설명에 붙인다.
    docker compose -p fitch-ml-pgtest exec refdb psql -U fitch -d fitch \
        -c "CREATE DATABASE fitch_ml_pgtest" \
        -c "COMMENT ON DATABASE fitch_ml_pgtest IS 'fitch-ml-pgtest: throwaway, safe to wipe'"
    # web 이미지로 그 DB에 migrate (SCHEMA_DATABASE_URL의 DB 이름만 fitch_ml_pgtest)
    FITCH_ML_PG_TEST_ADMIN_URL=postgresql://fitch:dev-only-refdb@127.0.0.1:5433/fitch_ml_pgtest \
        uv run --group backend pytest ml/tests/test_db_write_pg.py
    docker compose -p fitch-ml-pgtest --profile refdb down -v

주의: 테스트마다 pipeline_run·market_indicators를 비운다. SSM 포트 전달로 공용 DB도 localhost로
보이므로 호스트만 믿지 않는다. 주소가 localhost이고, DB 이름이 fitch_ml_pgtest이고, 그 DB 설명에
위 표식이 있을 때만 역할을 만들거나 행을 지운다.
표식은 테스트가 만들지 않는다(DB 준비 때 사람이 붙인다).
저장은 fitch_forecaster 권한만 가진 테스트 계정으로 한다(실제 ML 계정과 같은 권한).
"""

import os
import threading
import uuid
from contextlib import contextmanager
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from pathlib import Path
from urllib.parse import urlsplit, urlunsplit

import pytest

from export_forecast import db_write as dw
from export_forecast import forecast_batch as fb
from export_forecast.data import COUNTRIES

ADMIN_URL = os.environ.get("FITCH_ML_PG_TEST_ADMIN_URL")
needs_pg = pytest.mark.skipif(not ADMIN_URL, reason="FITCH_ML_PG_TEST_ADMIN_URL 없음(로컬 임시 DB)")

TEST_DB = "fitch_ml_pgtest"
MARKER = "fitch-ml-pgtest: throwaway, safe to wipe"
LOCAL_HOSTS = ("127.0.0.1", "localhost", "::1")
ISO2 = {
    "IDN": "ID", "USA": "US", "THA": "TH", "PHL": "PH", "MYS": "MY", "GBR": "GB", "VNM": "VN",
    "MEX": "MX", "SGP": "SG", "JPN": "JP", "DEU": "DE", "FRA": "FR", "ITA": "IT", "ESP": "ES",
}  # fmt: skip
MARKETS = set(ISO2.values())
TEST_USER = "ml_forecaster_test"
TEST_PASSWORD = "dev-only-test"  # 로컬 임시 DB 전용
LATEST_SQL = (
    Path(__file__).resolve().parents[2] / "web/refdata/sql/queries/latest_export_forecast.sql"
)


class NotThrowawayDB(RuntimeError):
    """임시 테스트 DB라는 증거가 없다. 아무것도 만들거나 지우지 않는다."""


def check_url(url: str) -> None:
    """접속 전 검사: localhost이고 DB 이름이 전용 테스트 DB인지."""
    parts = urlsplit(url or "")
    if parts.hostname not in LOCAL_HOSTS:
        raise NotThrowawayDB(f"localhost가 아닙니다: {parts.hostname!r}")
    if parts.path.lstrip("/") != TEST_DB:
        raise NotThrowawayDB(f"DB 이름이 {TEST_DB}가 아닙니다: {parts.path.lstrip('/')!r}")


def check_db(current_database: str, comment: str | None) -> None:
    """접속 뒤 검사: 실제 접속한 DB 이름과, DB 준비 때 붙인 표식(DB 설명)."""
    if current_database != TEST_DB:
        raise NotThrowawayDB(f"접속한 DB가 {TEST_DB}가 아닙니다: {current_database!r}")
    if comment != MARKER:
        raise NotThrowawayDB("임시 DB 표식(DB 설명)이 없거나 다릅니다")


def _psycopg():
    return pytest.importorskip("psycopg")


def _url_for(user: str, password: str) -> str:
    parts = urlsplit(ADMIN_URL)
    host = f"{parts.hostname}:{parts.port}" if parts.port else parts.hostname
    return urlunsplit((parts.scheme, f"{user}:{password}@{host}", parts.path, "", ""))


@contextmanager
def guarded_admin():
    """검사를 모두 통과한 관리자 연결만 돌려준다. 실패하면 쓰기 전에 멈춘다."""
    psycopg = _psycopg()
    from psycopg.rows import dict_row

    check_url(ADMIN_URL)
    with psycopg.connect(ADMIN_URL, autocommit=True, row_factory=dict_row) as conn:
        row = conn.execute(
            "SELECT current_database() AS db,"
            " shobj_description(d.oid, 'pg_database') AS comment"
            " FROM pg_database d WHERE d.datname = current_database()"
        ).fetchone()
        check_db(row["db"], row["comment"])
        yield conn


def forecaster():
    """실제 ML 연결과 같은 조건: autocommit + dict_row, fitch_forecaster 권한만."""
    psycopg = _psycopg()
    from psycopg.rows import dict_row

    check_url(ADMIN_URL)
    return psycopg.connect(
        _url_for(TEST_USER, TEST_PASSWORD), autocommit=True, row_factory=dict_row
    )


# ---- 대상 DB 보호 검사 (DB 없이 항상 실행) ----


@pytest.mark.parametrize(
    "url",
    [
        "postgresql://fitch:x@127.0.0.1:15432/fitch",  # SSM 포트 전달로 본 공용 DB 이름
        "postgresql://fitch:x@localhost:5433/fitch",
        "postgresql://fitch:x@127.0.0.1:5433/",
        "postgresql://fitch:x@10.0.0.5:5433/fitch_ml_pgtest",  # localhost 아님
        "postgresql://fitch:x@db.example.com/fitch_ml_pgtest",
        "",
    ],
)
def test_check_url_rejects(url):
    with pytest.raises(NotThrowawayDB):
        check_url(url)


@pytest.mark.parametrize(
    "db,comment",
    [
        ("fitch", MARKER),  # 이름이 다름
        (TEST_DB, None),  # 표식 없음
        (TEST_DB, ""),
        (TEST_DB, "fitch-ml-pgtest"),  # 표식 일부만
    ],
)
def test_check_db_rejects(db, comment):
    with pytest.raises(NotThrowawayDB):
        check_db(db, comment)


def test_checks_accept_prepared_throwaway_db():
    check_url("postgresql://fitch:x@127.0.0.1:5433/fitch_ml_pgtest")
    check_db(TEST_DB, MARKER)


def test_test_code_never_creates_the_marker():
    """표식은 DB 준비 때 사람이 붙인다. 테스트 코드가 DB 설명(표식)을 쓰는 문장이 없어야 한다."""
    code = Path(__file__).read_text(encoding="utf-8")
    body = code[code.index('"""', 3) + 3 :]  # 모듈 설명(실행 방법) 다음부터
    assert "COMMENT ON " + "DATABASE" not in body


# ---- 실제 DB 테스트 ----


@pytest.fixture(scope="module")
def test_role():
    with guarded_admin() as conn:
        exists = conn.execute("SELECT 1 FROM pg_roles WHERE rolname = %s", (TEST_USER,)).fetchone()
        if not exists:
            conn.execute(
                f"CREATE ROLE {TEST_USER} LOGIN PASSWORD '{TEST_PASSWORD}' IN ROLE fitch_forecaster"
            )
        markets = {
            r["country_code"].strip()
            for r in conn.execute("SELECT country_code FROM country WHERE is_sales_market")
        }
    assert markets == MARKETS, "seed의 판매 국가가 ML 14개국과 다릅니다"


@pytest.fixture()
def load_run_id(test_role):
    """표를 비우고 관세청 성공 적재 1행을 넣는다(보호 검사를 통과한 임시 DB에서만)."""
    with guarded_admin() as conn:
        conn.execute("DELETE FROM market_indicators")
        conn.execute(
            "DELETE FROM pipeline_run WHERE dataset_code IN ('export_forecast', 'customs')"
        )
        row = conn.execute(
            """INSERT INTO pipeline_run (batch_id, dataset_code, stage, status, finished_at,
                   input_count, loaded_count)
               VALUES (%s, 'customs', 'load', 'success', now(), 658, 658)
               RETURNING pipeline_run_id""",
            (uuid.uuid4(),),
        ).fetchone()
    return int(row["pipeline_run_id"])


def make_rows(load_id: int, sha: str = "a" * 64, minutes: int = 0) -> list[dict]:
    ma = {c: Decimal(f"{1000 * (i + 1)}.7") for i, c in enumerate(COUNTRIES)}
    created = datetime(2026, 12, 31, 9, 0, tzinfo=UTC) + timedelta(minutes=minutes)
    return fb.build_rows(ma, "2026-11", ISO2, load_id, sha, created)


def make_plan(sha="a" * 64, attempt=1, run_reason="manual", batch_id=None) -> dict:
    return {
        "dataset_code": "export_forecast", "stage": "load",
        "batch_id": batch_id or str(uuid.uuid4()), "attempt": attempt, "run_reason": run_reason,
        "input_count": 42, "planned_loaded_count": 42, "input_version": sha,
        "code_version": "test", "log_uri": f"s3://local-test/forecast-input/{sha}.csv",
    }  # fmt: skip


def save(rows, plan):
    return dw.store(forecaster, rows=rows, plan=plan, markets=MARKETS)


def latest():
    sql = LATEST_SQL.read_text(encoding="utf-8")
    params = {"model_version": "moving_average_3", "hs_code": "3304991000", "country_code": None}
    with forecaster() as conn:
        return conn.execute(sql, params).fetchall()


@needs_pg
def test_insert_types_and_latest_query(load_run_id):
    out = save(make_rows(load_run_id), make_plan())
    assert out["status"] == "inserted"
    run_id = out["forecast_run_id"]
    with guarded_admin() as conn:
        run = conn.execute(
            "SELECT * FROM pipeline_run WHERE pipeline_run_id = %s", (run_id,)
        ).fetchone()
        rows = conn.execute(
            "SELECT * FROM market_indicators WHERE forecast_run_id = %s"
            " ORDER BY country_code, horizon",
            (run_id,),
        ).fetchall()
    assert run["status"] == "success" and run["finished_at"] is not None
    assert run["dataset_code"] == "export_forecast" and run["loaded_count"] == 42
    assert run["input_count"] == 42 and run["input_version"] == "a" * 64
    assert len(rows) == 42
    us = [r for r in rows if r["country_code"] == "US"]
    assert [r["period"] for r in us] == [date(2026, 12, 1), date(2027, 1, 1), date(2027, 2, 1)]
    assert {r["value"] for r in us} == {Decimal(2_000_700)}  # 2000.7 천 달러 → 달러 정수
    assert all(r["lower_value"] is None and r["upper_value"] is None for r in rows)
    assert rows[0]["created_at"] == datetime(2026, 12, 31, 9, 0, tzinfo=UTC)
    picked = latest()
    assert len(picked) == 42 and {r["forecast_run_id"] for r in picked} == {run_id}


@needs_pg
def test_retry_same_batch_returns_existing(load_run_id):
    plan = make_plan()
    first = save(make_rows(load_run_id), plan)
    again = save(make_rows(load_run_id, minutes=5), {**plan, "attempt": 2, "run_reason": "retry"})
    assert again["status"] == "existing" and again["forecast_run_id"] == first["forecast_run_id"]
    with guarded_admin() as conn:
        assert conn.execute("SELECT count(*) AS n FROM market_indicators").fetchone()["n"] == 42


@needs_pg
def test_scheduled_same_is_skipped_manual_is_saved(load_run_id):
    save(make_rows(load_run_id), make_plan())
    skipped = save(make_rows(load_run_id, minutes=5), make_plan(run_reason="scheduled"))
    assert skipped["status"] == "skipped"
    manual = save(make_rows(load_run_id, minutes=10), make_plan(run_reason="manual"))
    assert manual["status"] == "inserted"
    assert {r["forecast_run_id"] for r in latest()} == {manual["forecast_run_id"]}
    corrected = save(make_rows(load_run_id, sha="b" * 64, minutes=15),
                     make_plan(sha="b" * 64, run_reason="scheduled"))  # fmt: skip
    assert corrected["status"] == "inserted"  # 실적 정정으로 해시가 다름


@needs_pg
def test_concurrent_scheduled_saves_are_serialized_by_lock(load_run_id):
    """같은 내용의 예약 실행 두 개가 동시에 와도 advisory lock 때문에 하나만 저장된다."""
    barrier = threading.Barrier(2)
    results = []

    def run():
        barrier.wait()
        results.append(save(make_rows(load_run_id), make_plan(run_reason="scheduled")))

    threads = [threading.Thread(target=run) for _ in range(2)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert sorted(r["status"] for r in results) == ["inserted", "skipped"]
    with guarded_admin() as conn:
        assert conn.execute("SELECT count(*) AS n FROM market_indicators").fetchone()["n"] == 42


@needs_pg
def test_db_error_rolls_back_and_records_failure(load_run_id):
    """없는 입력 적재 번호(외래 키 위반) → 전부 롤백, failed 1행(오류 종류만)."""
    plan = make_plan()
    out = save(make_rows(load_run_id + 999), plan)
    assert out["status"] == "failed" and out["error"].startswith("ForeignKeyViolation")
    assert out["failure_record"]["action"] == "recorded"
    with guarded_admin() as conn:
        runs = conn.execute(
            "SELECT status, attempt, error_summary, finished_at FROM pipeline_run"
            " WHERE batch_id = %s",
            (plan["batch_id"],),
        ).fetchall()
        n = conn.execute("SELECT count(*) AS n FROM market_indicators").fetchone()["n"]
    assert n == 0
    assert len(runs) == 1 and runs[0]["status"] == "failed" and runs[0]["attempt"] == 1
    assert runs[0]["finished_at"] is not None
    assert runs[0]["error_summary"].startswith("ForeignKeyViolation")
    assert "5433" not in runs[0]["error_summary"] and TEST_PASSWORD not in runs[0]["error_summary"]
    retry = save(make_rows(load_run_id), {**plan, "attempt": 2, "run_reason": "retry"})
    assert retry["status"] == "inserted"


@needs_pg
def test_forecaster_has_no_update_but_save_works(load_run_id):
    """저장 코드는 UPDATE 권한 없이 끝까지 된다(실행 행을 처음부터 success로 넣음)."""
    out = save(make_rows(load_run_id), make_plan())
    assert out["status"] == "inserted"
    with forecaster() as conn:
        with pytest.raises(_psycopg().errors.InsufficientPrivilege):
            conn.execute("UPDATE pipeline_run SET log_uri = 'x' WHERE pipeline_run_id = %s",
                         (out["forecast_run_id"],))  # fmt: skip


def _mark_db_source(folder):
    """테스트 전용: 스냅샷으로 만든 시험 실행을 DB에서 읽은 실행처럼 표시한다."""
    import json

    path = folder / "run_record.json"
    record = json.loads(path.read_text(encoding="utf-8"))
    path.write_text(json.dumps({**record, "input_source": "db"}), encoding="utf-8")


@needs_pg
def test_write_forecast_end_to_end_with_fake_s3(load_run_id, tmp_path):
    """시험 실행 폴더 → (가짜) S3 입력 파일 → 실제 DB 저장. 같은 폴더·attempt 재실행은 existing."""
    import json

    from test_db_input import BATCH_ID, raw_rows, write_snapshot
    from test_s3_input import FakeS3

    from export_forecast import run_db_forecast as rdf
    from export_forecast import write_forecast as wf

    trade, runs = write_snapshot(tmp_path, raw_rows(load_run_id=load_run_id))
    runs.write_text("pipeline_run_id,dataset_code,stage,status\n"
                    f"{load_run_id},customs,load,success\n", encoding="utf-8")  # fmt: skip
    folder = tmp_path / "dry"
    assert rdf.main(["--out", str(folder), "--snapshot-trade", str(trade), "--snapshot-runs",
                     str(runs), "--batch-id", BATCH_ID]) == 0  # fmt: skip
    _mark_db_source(folder)
    s3 = FakeS3()
    args = ["--from", str(folder), "--bucket", "test-bucket"]
    assert wf.main(args, client=s3, connect=forecaster) == 0
    record = json.loads(sorted(folder.glob("write_*.json"))[-1].read_text(encoding="utf-8"))
    assert record["status"] == "inserted" and record["db_written"] is True
    run_id = record["db"]["forecast_run_id"]
    sha = record["input_sha256"]
    with guarded_admin() as conn:
        run = conn.execute(
            "SELECT * FROM pipeline_run WHERE pipeline_run_id = %s", (run_id,)
        ).fetchone()
    assert run["log_uri"] == f"s3://test-bucket/forecast-input/{sha}.csv"
    assert str(run["batch_id"]) == BATCH_ID and run["input_version"] == sha
    assert s3.objects[f"forecast-input/{sha}.csv"] == (folder / f"{sha}.csv").read_bytes()
    picked = latest()
    assert len(picked) == 42 and {r["forecast_run_id"] for r in picked} == {run_id}
    assert wf.main(args, client=s3, connect=forecaster) == 0  # 같은 attempt로 다시 확인
    again = json.loads(sorted(folder.glob("write_*.json"))[-1].read_text(encoding="utf-8"))
    assert again["status"] == "existing" and again["db"]["forecast_run_id"] == run_id
    assert set(again["s3"]["files"].values()) == {"existing"}


@needs_pg
def test_non_success_load_run_in_target_db_is_invalid(load_run_id, tmp_path):
    """입력 적재 번호가 대상 DB에서 success가 아니면(running) S3·DB 모두 쓰지 않는다."""
    import json

    from test_db_input import BATCH_ID, raw_rows, write_snapshot
    from test_s3_input import FakeS3

    from export_forecast import run_db_forecast as rdf
    from export_forecast import write_forecast as wf

    with guarded_admin() as conn:
        conn.execute("UPDATE pipeline_run SET status = 'running', finished_at = NULL"
                     " WHERE pipeline_run_id = %s", (load_run_id,))  # fmt: skip
    trade, runs = write_snapshot(tmp_path, raw_rows(load_run_id=load_run_id))
    runs.write_text("pipeline_run_id,dataset_code,stage,status\n"
                    f"{load_run_id},customs,load,success\n", encoding="utf-8")  # fmt: skip
    folder = tmp_path / "dry"
    assert rdf.main(["--out", str(folder), "--snapshot-trade", str(trade), "--snapshot-runs",
                     str(runs), "--batch-id", BATCH_ID]) == 0  # fmt: skip
    _mark_db_source(folder)
    s3 = FakeS3()
    assert wf.main(["--from", str(folder), "--bucket", "test-bucket"],
                   client=s3, connect=forecaster) == 1  # fmt: skip
    record = json.loads(sorted(folder.glob("write_*.json"))[-1].read_text(encoding="utf-8"))
    assert record["status"] == "invalid" and str(load_run_id) in record["error"]
    assert s3.calls == []
    with guarded_admin() as conn:
        assert conn.execute("SELECT count(*) AS n FROM market_indicators").fetchone()["n"] == 0
        n = conn.execute(
            "SELECT count(*) AS n FROM pipeline_run WHERE dataset_code = 'export_forecast'"
        ).fetchone()["n"]
    assert n == 0


@needs_pg
def test_check_transaction_is_read_only_on_autocommit_connection(load_run_id):
    """확인 조회와 같은 방식(autocommit 연결 + read_only + transaction)이 실제로 읽기 전용이다."""
    from export_forecast import write_forecast as wf

    assert wf.missing_load_runs(forecaster, frozenset({load_run_id, load_run_id + 1})) == [
        load_run_id + 1
    ]
    conn = forecaster()
    try:
        conn.read_only = True
        with conn.transaction():
            assert conn.execute("SHOW transaction_read_only").fetchone() == {
                "transaction_read_only": "on"
            }
    finally:
        conn.close()
