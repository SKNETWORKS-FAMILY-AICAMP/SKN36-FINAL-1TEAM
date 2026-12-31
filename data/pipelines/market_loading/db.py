"""적재 도구: 접속, 데이터별 잠금, 실행 이력, 임시 표 COPY 후 UPSERT.

성분 적재(ingredient_loading)와 따로 고칠 수 있게 나눠 두었다. 함께 쓰는 표 3개(data_source,
source_file, pipeline_run)의 번호는 DB 가 매기므로 두 적재가 동시에 돌아도 겹치지 않는다.
"""

import contextlib
import hashlib
import os
import time
import uuid
from collections import Counter
from typing import NamedTuple

import psycopg
from psycopg import sql

TRANSIENT = (
    psycopg.errors.DeadlockDetected,
    psycopg.errors.LockNotAvailable,
    psycopg.errors.SerializationFailure,
)
ATTEMPTS = 3
# 잠금 대기와 실행 시간을 제한해 서비스나 다른 적재를 오래 막지 않는다
SESSION = (
    "-c lock_timeout=30s -c statement_timeout=600s -c idle_in_transaction_session_timeout=300s"
)
RUN_COLUMNS = {
    "input_count",
    "duplicate_count",
    "excluded_count",
    "held_count",
    "clean_count",
    "loaded_count",
    "input_version",
    "output_version",
    "log_uri",
    "error_summary",
}


class Busy(RuntimeError):
    """같은 데이터를 다른 실행이 처리하고 있다."""


class Loaded(NamedTuple):
    read: int
    changes: Counter  # inserted, updated, deleted
    run_id: int | None = None


def connect(url, *, attempts=ATTEMPTS, wait=5):
    """접속 1개를 연다. DB가 잠깐 꺼져 있으면 몇 번 더 시도한다."""
    for attempt in range(1, attempts + 1):
        try:
            return psycopg.connect(
                url,
                autocommit=True,
                connect_timeout=10,
                application_name="fitch-market",
                options=SESSION,
                keepalives_idle=60,
            )
        except psycopg.OperationalError:
            if attempt == attempts:
                raise
            time.sleep(wait * attempt)


def safe_message(error):
    """오류를 한 줄로 줄인다. DB 오류의 상세 문구에는 행의 값이 들어 있어 뺀다."""
    if isinstance(error, psycopg.Error):
        diag = error.diag
        text = " / ".join(filter(None, [diag.message_primary, diag.table_name]))
        return f"{type(error).__name__}: {text or 'DB 연결 문제'}"[:500]
    if isinstance(error, (SystemExit, KeyboardInterrupt)):
        return "중지 신호를 받아 멈췄다"
    return f"{type(error).__name__}: {error}"[:500]


@contextlib.contextmanager
def dataset_lock(conn, code):
    """데이터 1종을 한 번에 한 실행만 처리하게 한다. 접속이 끊기면 DB가 스스로 푼다."""
    key = f"fitch:{code}"
    if not conn.execute("SELECT pg_try_advisory_lock(hashtextextended(%s, 0))", (key,)).fetchone()[
        0
    ]:
        raise Busy(f"{code}: 다른 실행이 처리하고 있습니다")
    try:
        yield
    finally:
        if not conn.closed:
            conn.execute("SELECT pg_advisory_unlock(hashtextextended(%s, 0))", (key,))


def close_stale_runs(conn, code):
    """잠금을 얻었는데 running 이 남아 있으면 강제 종료된 실행이다."""
    return conn.execute(
        "UPDATE pipeline_run SET status = 'failed', finished_at = now(), "
        "error_summary = '실행이 중간에 끊겼다' WHERE dataset_code = %s AND status = 'running'",
        (code,),
    ).rowcount


class Stage:
    def __init__(self, run_id):
        self.run_id = run_id
        self.status = "success"
        self.values = {}
        self.finished = False


@contextlib.contextmanager
def stage(conn, code, name, *, batch_id, reason="manual", attempt=1, parent=None):
    """실행 이력 1행. 본 작업의 트랜잭션 밖에서 쓰므로 되돌려도 실패 기록이 남는다."""
    run_id = conn.execute(
        "INSERT INTO pipeline_run (batch_id, dataset_code, stage, attempt, run_reason, "
        "parent_run_id, code_version) VALUES (%s, %s, %s, %s, %s, %s, %s) "
        "RETURNING pipeline_run_id",
        (batch_id, code, name, attempt, reason, parent, os.environ.get("FITCH_CODE_VERSION")),
    ).fetchone()[0]
    run = Stage(run_id)
    try:
        yield run
    except BaseException as error:
        run.status = "failed"
        run.values["error_summary"] = safe_message(error)
        with contextlib.suppress(psycopg.Error):  # 접속이 끊겼으면 다음 실행이 정리한다
            finish(conn, run)
        raise
    if not run.finished:
        finish(conn, run)


def finish(conn, run):
    if unknown := run.values.keys() - RUN_COLUMNS:
        raise ValueError(f"pipeline_run 에 없는 열: {unknown}")
    assignments = [sql.SQL("{} = %s").format(sql.Identifier(c)) for c in run.values]
    conn.execute(
        sql.SQL("UPDATE pipeline_run SET {} WHERE pipeline_run_id = %s").format(
            sql.SQL(", ").join(
                [sql.SQL("status = %s"), sql.SQL("finished_at = now()"), *assignments]
            )
        ),
        (run.status, *run.values.values(), run.run_id),
    )


def already_loaded(conn, code, version):
    """마지막으로 성공한 적재가 같은 버전인지."""
    row = conn.execute(
        "SELECT output_version FROM pipeline_run WHERE dataset_code = %s AND stage = 'load' "
        "AND status = 'success' ORDER BY pipeline_run_id DESC LIMIT 1",
        (code,),
    ).fetchone()
    return row is not None and row[0] == version


def try_dataset(conn, code, load):
    """실제로 넣어 보고 건수만 센다. 호출한 쪽이 force_rollback 트랜잭션으로 감싸야 한다."""
    with stage(conn, code, "load", batch_id=uuid.uuid4()) as run, conn.cursor() as cur:
        return Loaded(*load(cur, run.run_id))


def run_dataset(
    conn, code, version, load, *, batch_id=None, reason="manual", parent=None, log_uri=None
):
    """데이터 1종을 한 트랜잭션으로 적재한다. 같은 버전이면 None 을 돌려준다.

    load(cur, run_id) 는 (읽은 건수, 변경 건수 Counter)를 돌려준다. conn 은 autocommit 이어야 한다.
    자료와 success 기록을 함께 커밋한다. 실패로 남은 실행 번호를 가진 행이 생기지 않는다.
    """
    batch_id = batch_id or uuid.uuid4()
    with dataset_lock(conn, code):
        close_stale_runs(conn, code)
        if already_loaded(conn, code, version):
            with stage(conn, code, "load", batch_id=batch_id, reason=reason, parent=parent) as run:
                run.status = "skipped"
                run.values |= {"output_version": version, "log_uri": log_uri}
            return None
        for attempt in range(1, ATTEMPTS + 1):
            try:
                with stage(
                    conn,
                    code,
                    "load",
                    batch_id=batch_id,
                    reason=reason if attempt == 1 else "retry",
                    attempt=attempt,
                    parent=parent,
                ) as run:
                    run.values["log_uri"] = log_uri
                    with conn.transaction(), conn.cursor() as cur:
                        result = Loaded(*load(cur, run.run_id))
                        run.values |= {
                            "input_count": result.read,
                            "loaded_count": result.changes.total(),
                            "output_version": version,
                        }
                        finish(conn, run)
                    run.finished = True
                return result._replace(run_id=run.run_id)
            except TRANSIENT:
                if attempt == ATTEMPTS:
                    raise
                time.sleep(attempt)


def table_id(name):
    return sql.Identifier(*name.split("."))


def copy_temp(cur, table, rows, columns):
    """본 표와 같은 타입의 임시 표를 만들어 COPY 한다. 제약은 본 표에 넣을 때 검사된다."""
    temp = sql.Identifier("tmp_" + table.replace(".", "_"))
    names = sql.SQL(", ").join(map(sql.Identifier, columns))
    cur.execute(sql.SQL("DROP TABLE IF EXISTS pg_temp.{}").format(temp))
    cur.execute(
        sql.SQL("CREATE TEMP TABLE {} ON COMMIT DROP AS SELECT {} FROM {} WITH NO DATA").format(
            temp, names, table_id(table)
        )
    )
    with cur.copy(sql.SQL("COPY {} ({}) FROM STDIN").format(temp, names)) as copy:
        for row in rows:
            copy.write_row([row[column] for column in columns])
    return temp


def upsert(cur, table, rows, conflict, *, keep=("load_run_id",), fill=()):
    """새 행과 값이 바뀐 행만 쓰고 건수를 Counter 로 돌려준다.

    keep 열만 다르면 그대로 둔다. fill 열은 새 값이 비어 있으면 DB 에 있던 값을 지킨다.
    """
    if not rows:
        return Counter()
    columns = list(rows[0])
    temp = copy_temp(cur, table, rows, columns)
    names = sql.SQL(", ").join(map(sql.Identifier, columns))
    updates = [c for c in columns if c not in conflict]
    compared = [c for c in updates if c not in keep]

    def new(column):
        pattern = "coalesce(EXCLUDED.{0}, t.{0})" if column in fill else "EXCLUDED.{0}"
        return sql.SQL(pattern).format(sql.Identifier(column))

    action = sql.SQL("DO NOTHING")
    if compared:
        action = sql.SQL("DO UPDATE SET {} WHERE ({}) IS DISTINCT FROM ({})").format(
            sql.SQL(", ").join(
                sql.SQL("{} = {}").format(sql.Identifier(c), new(c)) for c in updates
            ),
            sql.SQL(", ").join(sql.SQL("t.{}").format(sql.Identifier(c)) for c in compared),
            sql.SQL(", ").join(new(c) for c in compared),
        )
    cur.execute(
        sql.SQL(
            "WITH written AS (INSERT INTO {} AS t ({}) SELECT {} FROM {} ORDER BY {} "
            "ON CONFLICT ({}) {} RETURNING (t.xmax = 0) AS inserted) "
            "SELECT count(*) FILTER (WHERE inserted), count(*) FILTER (WHERE NOT inserted) "
            "FROM written"
        ).format(
            table_id(table),
            names,
            names,
            temp,
            # 항상 같은 순서로 잠가야 동시에 돌 때 서로 물리지 않는다
            sql.SQL(", ").join(map(sql.Identifier, conflict)),
            sql.SQL(", ").join(map(sql.Identifier, conflict)),
            action,
        )
    )
    inserted, updated = cur.fetchone()
    return Counter(inserted=inserted, updated=updated)


def file_sha256(path):
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()


def register_source(cur, source):
    """data_source 를 넣고 번호를 돌려준다. 이미 있으면 사람이 적은 이용 조건을 덮어쓰지 않는다."""
    columns = list(source)
    cur.execute(
        sql.SQL(
            "INSERT INTO data_source ({}) VALUES ({}) ON CONFLICT (source_code) DO NOTHING"
        ).format(
            sql.SQL(", ").join(map(sql.Identifier, columns)),
            sql.SQL(", ").join(sql.Placeholder() * len(columns)),
        ),
        list(source.values()),
    )
    cur.execute(
        "SELECT data_source_id FROM data_source WHERE source_code = %s", (source["source_code"],)
    )
    return cur.fetchone()[0]
