"""수집 → 전처리 → 검사 → 적재를 차례로 실행하고 pipeline_run 에 남긴다."""

import contextlib
import datetime
import os
import subprocess
import sys
import uuid
from pathlib import Path

from data.pipelines.ingredient_loading.datasets import DATASETS, Context
from data.pipelines.ingredient_loading.run_load import Blocked, load_selected

PACKAGE = "data.pipelines.ingredient_preprocessing"
# 이름: (수집 모듈, 필요한 키)
SOURCES = {
    "mfds": (f"{PACKAGE}.collectors.mfds", "DATA_GO_KR_SERVICE_KEY"),
    "trends": (f"{PACKAGE}.collectors.trends", "SERPAPI_KEY"),
}
PREPROCESS = "ingredient_preprocess"
KST = datetime.timezone(datetime.timedelta(hours=9))


class Busy(RuntimeError):
    """다른 실행이 처리하고 있다."""


class StepFailed(RuntimeError):
    """수집이나 전처리가 실패했다. 다시 실행하면 될 수 있다."""


def last_saturday(today):
    """Google Trends 의 주는 일~토다. 다 지난 마지막 주의 토요일."""
    return today - datetime.timedelta(days=(today.weekday() - 5) % 7 or 7)


def has_key(root, name):
    env_file = Path(root) / ".env"
    if env_file.exists():
        for line in env_file.read_text(encoding="utf-8-sig").splitlines():
            key, separator, value = line.partition("=")
            if separator and key.strip() == name and value.strip().strip("\"'"):
                return True
    return bool(os.environ.get(name))


def execute(module, args, root, extra=None):
    """별도 프로세스로 실행한다. 전처리 코드는 불러올 때 데이터 폴더를 정한다."""
    env = os.environ | {"FITCH_INGREDIENT_ROOT": str(root), "PYTHONIOENCODING": "utf-8"}
    env.pop("DATABASE_URL", None)  # 수집과 전처리는 DB 를 쓰지 않는다
    code = subprocess.run([sys.executable, "-m", module, *args], env=env | (extra or {})).returncode
    if code:
        raise StepFailed(f"{module.rsplit('.', 1)[-1]} 가 실패했습니다 (종료 코드 {code})")


@contextlib.contextmanager
def recorded(conn, dataset, stage, batch_id, reason, parent=None):
    """실행 이력 1행. 실패해도 남는다. 번호를 돌려준다."""
    run_id = conn.execute(
        "INSERT INTO pipeline_run (batch_id, dataset_code, stage, run_reason, parent_run_id, "
        "code_version) VALUES (%s, %s, %s, %s, %s, %s) RETURNING pipeline_run_id",
        (batch_id, dataset, stage, reason, parent, os.environ.get("FITCH_CODE_VERSION")),
    ).fetchone()[0]
    finish = (
        "UPDATE pipeline_run SET status = %s, finished_at = now(), error_summary = %s "
        "WHERE pipeline_run_id = %s"
    )
    try:
        yield run_id
    except BaseException as error:
        # 검사 문구에는 행의 값이 없다. 그 밖의 오류는 종류만 남긴다
        text = str(error) if isinstance(error, (Blocked, StepFailed)) else type(error).__name__
        conn.execute(finish, ("failed", text[:2000], run_id))
        raise
    conn.execute(finish, ("success", None, run_id))


@contextlib.contextmanager
def locked(conn):
    """한 번에 한 실행만. 접속이 끊기면 DB 가 스스로 푼다."""
    key = "fitch:ingredient_pipeline"
    if not conn.execute("SELECT pg_try_advisory_lock(hashtextextended(%s, 0))", (key,)).fetchone()[
        0
    ]:
        raise Busy("다른 실행이 처리하고 있습니다")
    try:
        yield
    finally:
        if not conn.closed:
            conn.execute("SELECT pg_advisory_unlock(hashtextextended(%s, 0))", (key,))


def run(conn, root, *, collect=(), check_only=False, accept_decrease=False, reason="manual"):
    """conn 은 autocommit 이어야 한다."""
    root = Path(root).resolve()
    for name in collect:
        if not has_key(root, SOURCES[name][1]):
            raise Blocked(f"{SOURCES[name][1]} 가 없습니다")
    batch_id = uuid.uuid4()
    with locked(conn):
        # 잠금을 얻었는데 running 이 남아 있으면 강제로 끊긴 실행이다
        conn.execute(
            "UPDATE pipeline_run SET status = 'failed', finished_at = now(), "
            "error_summary = '실행이 중간에 끊겼다' WHERE status = 'running' "
            "AND dataset_code = ANY(%s)",
            ([*SOURCES, PREPROCESS, *DATASETS],),
        )
        parent = None
        for name in collect:
            extra = None
            if name == "trends":
                extra = {"FITCH_TRENDS_END": str(last_saturday(datetime.datetime.now(KST).date()))}
            with recorded(conn, name, "collect", batch_id, reason, parent) as parent:
                execute(SOURCES[name][0], [], root, extra)
        with recorded(conn, PREPROCESS, "preprocess", batch_id, reason, parent) as parent:
            execute(f"{PACKAGE}.run_pipeline", [], root)
            context = Context(root)
            load_selected(conn, context, DATASETS, check_only=True, accept_decrease=accept_decrease)
        if not check_only:
            load_selected(
                conn,
                context,
                DATASETS,
                accept_decrease=accept_decrease,
                batch_id=batch_id,
                reason=reason,
                parent=parent,
            )


def status(conn):
    """이름별 마지막 실행."""
    names = [*SOURCES, PREPROCESS, *DATASETS]
    rows = conn.execute(
        "SELECT DISTINCT ON (dataset_code) dataset_code, stage, status, started_at, "
        "error_summary FROM pipeline_run WHERE dataset_code = ANY(%s) "
        "ORDER BY dataset_code, pipeline_run_id DESC",
        (names,),
    ).fetchall()
    return [
        {
            "dataset": code,
            "stage": stage,
            "status": state,
            "started_at": started.astimezone(KST).isoformat("T", "minutes"),
            "note": note,
        }
        for code, stage, state, started, note in rows
    ]
