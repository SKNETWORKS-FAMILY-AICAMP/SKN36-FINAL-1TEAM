"""수출 예측 묶음을 dev2 DB에 저장한다: pipeline_run 1행(success) + market_indicators 42행.

계약: docs/architecture/integrated-erd/23-export-forecast-contract.md "저장 순서"·"다시 실행할 때"
- 트랜잭션 하나. 첫 문장으로 pg_advisory_xact_lock(hashtext('export_forecast'))을 잡는다.
- 같은 batch_id로 성공한 실행이 있으면, 저장된 42행이 이번 요청과 같은지 확인하고
  그 번호를 돌려준다.
- 예약 실행(scheduled)인데 지금 조회되는 묶음과 기준월·모델·HS 코드·입력 해시가 모두 같으면
  저장하지 않는다.
- fitch_forecaster는 SELECT·INSERT만 있다(UPDATE 없음). 그래서 실행 행을 처음부터 success로 넣는다.
  finished_at은 실행 행을 넣는 순간의 clock_timestamp()(커밋 직전 시각)다. UPDATE 권한이 없는
  계약 구조상 커밋 완료 시각과 밀리초 차이가 날 수 있다.
- 확정 실패(커밋 전 오류)는 롤백한 뒤 별도 트랜잭션으로 failed 1행을 남긴다.
  다음 재시도는 attempt + 1.
- 커밋 중 오류는 실제로 저장됐을 수 있다. 새 연결에서 같은 batch_id를 확인하고, 확인되지 않으면
  failed 행을 넣지 않고 '결과 불명'으로만 돌려준다. 같은 batch_id·attempt로 다시 실행하면 정리된다.
- 연결은 호출하는 쪽이 만든다. connect()는 autocommit=True, row_factory=dict_row 연결을
  돌려줘야 한다
  (트랜잭션은 이 모듈이 직접 연다). 이 모듈은 접속 정보를 모른다.
- 커밋 뒤 상태 확인·연결 종료에서 오류가 나도 '저장 실패'로 보지 않는다.
  새 연결에서 내용까지 다시 확인한다.
- 오류 기록에는 계약·검사 오류의 메시지만 남기고, DB 예외는 종류만 남긴다(접속 정보 방지).
"""

from dataclasses import dataclass
from datetime import date, datetime
from decimal import Decimal

from export_forecast import forecast_batch as fb
from export_forecast.data import COUNTRIES
from export_forecast.db_input import HS_CODE, WINDOW, DbInputError

DATASET_CODE = "export_forecast"  # 다른 dataset_code로는 절대 쓰지 않는다
EXPECTED_COUNTRIES = len(COUNTRIES)  # 14
EXPECTED_ROWS = EXPECTED_COUNTRIES * len(fb.HORIZONS)  # 42
EXPECTED_INPUT = EXPECTED_COUNTRIES * WINDOW  # 42
SQL_LOCK = "SELECT pg_advisory_xact_lock(hashtext('export_forecast'))"
SQL_BATCH_RUNS = """
SELECT pipeline_run_id, attempt, status, input_version
FROM pipeline_run
WHERE dataset_code = 'export_forecast' AND stage = 'load' AND batch_id = %(batch_id)s
ORDER BY pipeline_run_id
"""
SQL_RUN_ROWS = """
SELECT country_code, hs_code, base_period, horizon, period, value, lower_value, upper_value,
       unit, model_version, input_load_run_id, input_sha256
FROM market_indicators
WHERE forecast_run_id = %(forecast_run_id)s
ORDER BY country_code, horizon
"""
# 지금 화면에 조회되는 묶음. FROM ~ LIMIT은 web/refdata/sql/queries/latest_export_forecast.sql의
# latest와 같아야 한다(테스트가 비교). 묶음 안 메타데이터가 한 가지이므로 max()는 그 값이다.
SQL_CURRENT = """
SELECT m.forecast_run_id, max(m.base_period) AS base_period, max(m.input_sha256) AS input_sha256
FROM market_indicators m
JOIN pipeline_run r ON r.pipeline_run_id = m.forecast_run_id
LEFT JOIN country c ON c.country_code = m.country_code AND c.is_sales_market
WHERE r.dataset_code = 'export_forecast' AND r.stage = 'load' AND r.status = 'success'
GROUP BY m.forecast_run_id
HAVING bool_and(m.model_version = %(model_version)s AND m.hs_code = %(hs_code)s)
  AND count(*) = 3 * (SELECT count(*) FROM country WHERE is_sales_market)
  AND count(*) = count(c.country_code)
  AND count(DISTINCT (m.base_period, m.created_at, m.input_load_run_id, m.input_sha256)) = 1
ORDER BY max(m.base_period) DESC, max(m.created_at) DESC, m.forecast_run_id DESC
LIMIT 1
"""
SQL_INSERT_RUN = """
INSERT INTO pipeline_run (
  batch_id, dataset_code, stage, attempt, run_reason, status, finished_at,
  input_count, loaded_count, input_version, code_version, log_uri
) VALUES (
  %(batch_id)s, 'export_forecast', 'load', %(attempt)s, %(run_reason)s, 'success',
  clock_timestamp(),
  %(input_count)s, %(loaded_count)s, %(input_version)s, %(code_version)s, %(log_uri)s
)
RETURNING pipeline_run_id
"""
SQL_INSERT_ROW = """
INSERT INTO market_indicators (
  forecast_run_id, country_code, hs_code, base_period, horizon, period, value,
  lower_value, upper_value, unit, model_version, input_load_run_id, input_sha256, created_at
) VALUES (
  %(forecast_run_id)s, %(country_code)s, %(hs_code)s, %(base_period)s, %(horizon)s, %(period)s,
  %(value)s, %(lower_value)s, %(upper_value)s, %(unit)s, %(model_version)s,
  %(input_load_run_id)s, %(input_sha256)s, %(created_at)s
)
"""
SQL_INSERT_FAILED = """
INSERT INTO pipeline_run (
  batch_id, dataset_code, stage, attempt, run_reason, status, finished_at,
  input_count, input_version, code_version, log_uri, error_summary
) VALUES (
  %(batch_id)s, 'export_forecast', 'load', %(attempt)s, %(run_reason)s, 'failed', clock_timestamp(),
  %(input_count)s, %(input_version)s, %(code_version)s, %(log_uri)s, %(error_summary)s
)
RETURNING pipeline_run_id
"""


class WriteError(RuntimeError):
    """저장 결과가 기대와 다르다. 메시지에는 DB 예외 원문을 넣지 않는다."""


class CommitUnknownError(WriteError):
    """커밋 중·뒤 오류: 실제로 저장됐는지 알 수 없다. result는 커밋 전에 정한 결과(없으면 None)."""

    def __init__(self, message: str, result: "SaveResult | None" = None):
        super().__init__(message)
        self.result = result


@dataclass(frozen=True)
class SaveResult:
    action: str  # "inserted" | "existing" | "skipped"
    forecast_run_id: int | None
    reason: str


def decide(
    *, batch_success_id: int | None, current: dict | None, key: dict, run_reason: str
) -> tuple[str, str]:
    """저장할지 정한다. key = 이번 묶음의 base_period(YYYY-MM-01), input_sha256.

    current는 모델·HS 코드로 이미 거른 '지금 조회되는 묶음'이다(없으면 None).
    """
    if batch_success_id is not None:
        return "existing", f"같은 batch_id로 성공한 실행이 있습니다: {batch_success_id}"
    if run_reason == "scheduled" and current is not None:
        same = (
            str(current["base_period"])[:10] == key["base_period"]
            and str(current["input_sha256"]).strip() == key["input_sha256"]
        )
        if same:
            return "skip", "예약 실행인데 지금 조회되는 묶음과 기준월·모델·HS·입력 해시가 같습니다"
    return "insert", "새 묶음을 저장합니다"


def _require_idle(conn) -> None:
    """autocommit이고 열린 트랜잭션이 없는 연결만 받는다(transaction()이 저장점이 되지 않게)."""
    if conn.autocommit is not True:
        raise WriteError("autocommit 연결만 받습니다. 트랜잭션은 이 모듈이 직접 엽니다")
    status = conn.info.transaction_status
    if getattr(status, "name", None) != "IDLE":
        raise WriteError(f"연결에 열린 트랜잭션이 있습니다: {getattr(status, 'name', status)}")


def _comparable(r: dict) -> tuple:
    """저장된 행과 이번 행을 비교할 값(created_at은 재계산마다 달라 빼고 비교)."""

    def opt(v):
        return None if v is None else Decimal(v)

    return (
        str(r["country_code"]).strip(),
        str(r["hs_code"]).strip(),
        str(r["base_period"])[:10],
        int(r["horizon"]),
        str(r["period"])[:10],
        Decimal(r["value"]),
        opt(r["lower_value"]),
        opt(r["upper_value"]),
        str(r["unit"]).strip(),
        str(r["model_version"]),
        int(r["input_load_run_id"]),
        str(r["input_sha256"]).strip(),
    )


def _check_same_batch(conn, run: dict, rows: list[dict], plan: dict) -> None:
    """같은 batch_id로 성공한 실행이 이번 요청과 같은 내용인지(42행 전부)."""
    if str(run["input_version"]).strip() != plan["input_version"]:
        raise WriteError("같은 batch_id의 성공 실행이 다른 입력 해시로 저장돼 있습니다")
    saved = conn.execute(SQL_RUN_ROWS, {"forecast_run_id": run["pipeline_run_id"]}).fetchall()
    if sorted(_comparable(r) for r in saved) != sorted(_comparable(r) for r in rows):
        raise WriteError("같은 batch_id의 성공 실행이 이번 묶음과 다른 42행으로 저장돼 있습니다")


def _success(runs: list[dict]) -> dict | None:
    done = [r for r in runs if r["status"] == "success"]
    return done[0] if done else None


def _db_row(r: dict, forecast_run_id: int) -> dict:
    """CSV용 문자열을 DB 타입으로. 금액은 Decimal 그대로."""
    return {
        **r,
        "forecast_run_id": forecast_run_id,
        "base_period": date.fromisoformat(r["base_period"]),
        "period": date.fromisoformat(r["period"]),
        "created_at": datetime.fromisoformat(r["created_at"]),
    }


def validate_request(rows: list[dict], plan: dict, markets: set[str]) -> None:
    """DB에 붙기 전에 묶음과 실행 값을 다시 검사한다. 14개국·42행·입력 42행은 따로 강제한다."""
    if len(markets) != EXPECTED_COUNTRIES:
        raise WriteError(f"판매 대상 국가가 {len(markets)}개입니다 (기대 {EXPECTED_COUNTRIES})")
    if len(rows) != EXPECTED_ROWS:
        raise WriteError(f"예측 행이 {len(rows)}행입니다 (기대 {EXPECTED_ROWS})")
    if plan["input_count"] != EXPECTED_INPUT:
        raise WriteError(f"input_count가 {plan['input_count']!r}입니다 (기대 {EXPECTED_INPUT})")
    if plan["planned_loaded_count"] != EXPECTED_ROWS:
        raise WriteError(
            f"planned_loaded_count가 {plan['planned_loaded_count']!r}입니다 (기대 {EXPECTED_ROWS})"
        )
    fb.check_batch(rows, markets)
    fb.planned_run(
        batch_id=plan["batch_id"],
        attempt=plan["attempt"],
        run_reason=plan["run_reason"],
        input_count=plan["input_count"],
        planned_output_count=plan["planned_loaded_count"],
        input_sha256=plan["input_version"],
        code_version=plan["code_version"],
        log_uri=plan["log_uri"],
    )
    if plan["dataset_code"] != DATASET_CODE or plan["stage"] != "load":
        raise WriteError("dataset_code·stage가 export_forecast·load가 아닙니다")
    if plan["planned_loaded_count"] != len(rows):
        raise WriteError("실행 행의 loaded_count와 묶음 행 수가 다릅니다")
    if plan["input_version"] != rows[0]["input_sha256"]:
        raise WriteError("실행 행의 input_version과 묶음의 input_sha256이 다릅니다")
    if not plan["log_uri"]:
        raise WriteError("입력 파일 위치(log_uri)가 없습니다. 입력 파일을 먼저 저장해야 합니다")


def save_batch(conn, *, rows: list[dict], plan: dict, markets: set[str]) -> SaveResult:
    """검사한 묶음을 트랜잭션 하나로 저장한다.

    커밋 전 오류는 롤백되고 그대로 올라간다(확정 실패).
    커밋 중 오류와 커밋 뒤 상태 확인 실패는 CommitUnknownError.
    """
    validate_request(rows, plan, markets)
    _require_idle(conn)
    key = {"base_period": rows[0]["base_period"], "input_sha256": rows[0]["input_sha256"]}
    conn.read_only = False
    committing = False
    try:
        with conn.transaction():
            conn.execute(SQL_LOCK)
            runs = conn.execute(SQL_BATCH_RUNS, {"batch_id": plan["batch_id"]}).fetchall()
            done = _success(runs)
            current = conn.execute(
                SQL_CURRENT, {"model_version": fb.MODEL_VERSION, "hs_code": HS_CODE}
            ).fetchone()
            action, reason = decide(
                batch_success_id=None if done is None else int(done["pipeline_run_id"]),
                current=current,
                key=key,
                run_reason=plan["run_reason"],
            )
            if action == "existing":
                _check_same_batch(conn, done, rows, plan)
                result = SaveResult("existing", int(done["pipeline_run_id"]), reason)
            elif action == "skip":
                result = SaveResult("skipped", None, reason)
            else:
                if any(int(r["attempt"]) == plan["attempt"] for r in runs):
                    raise WriteError(
                        "같은 batch_id·attempt 기록이 이미 있습니다. attempt를 올려야 합니다"
                    )
                run = conn.execute(
                    SQL_INSERT_RUN,
                    {
                        "batch_id": plan["batch_id"],
                        "attempt": plan["attempt"],
                        "run_reason": plan["run_reason"],
                        "input_count": plan["input_count"],
                        "loaded_count": len(rows),
                        "input_version": plan["input_version"],
                        "code_version": plan["code_version"],
                        "log_uri": plan["log_uri"],
                    },
                ).fetchone()
                forecast_run_id = int(run["pipeline_run_id"])
                if forecast_run_id == rows[0]["input_load_run_id"]:
                    raise WriteError("예측 실행 번호가 입력 적재 번호와 같습니다")
                with conn.cursor() as cur:
                    cur.executemany(SQL_INSERT_ROW, [_db_row(r, forecast_run_id) for r in rows])
                    if cur.rowcount != len(rows):
                        raise WriteError(f"저장한 행 수 {cur.rowcount} (기대 {len(rows)})")
                result = SaveResult("inserted", forecast_run_id, reason)
            committing = True  # 여기서 블록을 나가면 커밋한다
    except Exception as e:
        if committing:
            raise CommitUnknownError("커밋 중 오류로 저장 결과를 알 수 없습니다") from e
        raise
    try:
        _require_idle(conn)  # 커밋이 끝나 트랜잭션이 닫혔는지
    except Exception as e:
        raise CommitUnknownError("커밋 뒤 연결 상태를 확인하지 못했습니다", result) from e
    return result


def confirm_batch(conn, *, rows: list[dict], plan: dict) -> int | None:
    """새 연결에서 같은 batch_id의 성공 실행을 찾고 내용까지 확인한다. 없으면 None."""
    _require_idle(conn)
    conn.read_only = True
    with conn.transaction():
        done = _success(conn.execute(SQL_BATCH_RUNS, {"batch_id": plan["batch_id"]}).fetchall())
        if done is None:
            return None
        _check_same_batch(conn, done, rows, plan)
        return int(done["pipeline_run_id"])


def error_summary(error: BaseException) -> str:
    """기록할 오류 요약. 계약·검사 오류만 메시지를 남기고, 나머지는 종류만(접속 정보 방지)."""
    if isinstance(error, (DbInputError, fb.BatchError, WriteError)):
        return f"{type(error).__name__}: {error}"[:2000]
    return f"{type(error).__name__} (메시지는 접속 정보가 섞일 수 있어 기록하지 않음)"


def record_failure(conn, *, plan: dict, error: BaseException) -> dict:
    """확정 실패를 별도 트랜잭션으로 남긴다.

    성공 실행이나 같은 attempt 기록이 있으면 넣지 않는다.
    """
    _require_idle(conn)
    conn.read_only = False
    with conn.transaction():
        conn.execute(SQL_LOCK)
        runs = conn.execute(SQL_BATCH_RUNS, {"batch_id": plan["batch_id"]}).fetchall()
        done = _success(runs)
        if done is not None:
            return {"action": "already_success", "pipeline_run_id": int(done["pipeline_run_id"])}
        same = [r for r in runs if int(r["attempt"]) == plan["attempt"]]
        if same:
            return {
                "action": "already_recorded",
                "pipeline_run_id": int(same[0]["pipeline_run_id"]),
            }
        row = conn.execute(
            SQL_INSERT_FAILED,
            {
                "batch_id": plan["batch_id"],
                "attempt": plan["attempt"],
                "run_reason": plan["run_reason"],
                "input_count": plan["input_count"],
                "input_version": plan["input_version"],
                "code_version": plan["code_version"],
                "log_uri": plan["log_uri"],
                "error_summary": error_summary(error),
            },
        ).fetchone()
    return {"action": "recorded", "pipeline_run_id": int(row["pipeline_run_id"])}


def _after_commit_problem(connect, *, rows, plan, error, result: SaveResult | None) -> dict:
    """커밋 중·뒤 오류. 저장됐을 수 있으므로 failed로 기록하지 않는다.

    새 연결에서 내용까지 확인한다.
    """
    if result is not None and result.action in ("existing", "skipped"):
        # 이 트랜잭션은 아무것도 쓰지 않았다(existing은 내용 확인까지 끝남).
        return {
            "status": result.action,
            "forecast_run_id": result.forecast_run_id,
            "reason": result.reason,
            "cleanup_error": error_summary(error),
        }
    outcome = {
        "status": "unknown",
        "error": error_summary(error),
        "next": "같은 batch_id·attempt로 다시 실행해 확인한다",
    }
    try:
        with connect() as conn:
            found = confirm_batch(conn, rows=rows, plan=plan)
    except Exception as e2:  # noqa: BLE001 - 확인 실패(내용 불일치 포함)도 결과 불명으로 둔다
        outcome["confirm_error"] = error_summary(e2)
        return outcome
    if found is not None:
        return {
            "status": "inserted",
            "forecast_run_id": found,
            "reason": "커밋 중·뒤 오류가 있었지만 새 연결에서 같은 내용의 저장을 확인했습니다",
            "cleanup_error": error_summary(error),
        }
    outcome["confirm"] = (
        "새 연결에서 성공 실행을 찾지 못함(늦은 커밋 가능성 때문에 failed로 기록하지 않음)"
    )
    return outcome


def store(connect, *, rows: list[dict], plan: dict, markets: set[str]) -> dict:
    """저장 전체 흐름. connect()는 새 연결(autocommit=True, row_factory=dict_row)을 돌려주는 함수다.

    돌려주는 status: inserted / existing / skipped / unknown(결과 불명, DB 기록 없음) /
    invalid(DB에 붙기 전 검사 실패, 연결 안 함) / failed(확정 실패, failed 행 기록 시도).
    """
    try:
        validate_request(rows, plan, markets)
    except (DbInputError, fb.BatchError, WriteError) as e:
        return {"status": "invalid", "error": error_summary(e)}
    result = None
    try:
        with connect() as conn:
            result = save_batch(conn, rows=rows, plan=plan, markets=markets)
        return {
            "status": result.action,
            "forecast_run_id": result.forecast_run_id,
            "reason": result.reason,
        }
    except CommitUnknownError as e:
        return _after_commit_problem(connect, rows=rows, plan=plan, error=e, result=e.result)
    except Exception as e:  # noqa: BLE001
        if result is not None:  # 커밋까지 끝난 뒤 연결 종료에서 난 오류
            return _after_commit_problem(connect, rows=rows, plan=plan, error=e, result=result)
        # 확정 실패: 원래 오류를 보존하고 failed 기록을 시도
        outcome = {"status": "failed", "error": error_summary(e)}
        try:
            with connect() as conn:
                outcome["failure_record"] = record_failure(conn, plan=plan, error=e)
        except Exception as e2:  # noqa: BLE001
            outcome["failure_record_error"] = error_summary(e2)
        return outcome
