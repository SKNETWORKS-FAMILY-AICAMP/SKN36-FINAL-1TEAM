"""수집 → 전처리 → 검증 → 적재. 초기 적재와 정기 갱신이 같은 검증과 적재를 쓴다."""

import contextlib
import datetime
import hashlib
import json
import uuid
from collections import Counter
from pathlib import Path

from psycopg.types.json import Jsonb

from data.pipelines.market_loading import datasets, db
from data.pipelines.market_preprocessing import run_pipeline as preprocessing

from . import trade_changes, validate
from .client import Client, CollectError, NeedsPerson
from .collectors import customs, mfds, store

CONFIG = json.loads(
    (Path(__file__).parent / "config" / "datasets.json").read_text(encoding="utf-8")
)
AUTOMATIC = [name for name, c in CONFIG.items() if c["automation"] == "FULL_AUTO"]
COUNTS = {
    "input": "input_count",
    "duplicates": "duplicate_count",
    "excluded": "excluded_count",
    "review": "held_count",
    "clean": "clean_count",
}


class Blocked(RuntimeError):
    """검증에서 막혔다. 다시 실행해도 같으므로 사람이 확인해야 한다."""


class Options:
    """실행 1번의 조건."""

    def __init__(self, work_dir, **values):
        self.work_dir = Path(work_dir).resolve()
        self.key = values.get("key")
        self.start, self.end = values.get("start"), values.get("end")
        self.inputs = [Path(p).resolve() for p in values.get("inputs") or []]
        self.extensions = values.get("extensions") or {}
        self.data_root = values.get("data_root")
        self.dry_run = values.get("dry_run", False)
        self.validate_only = values.get("validate_only", False)
        self.reason = values.get("reason", "manual")
        self.refresh = values.get("refresh", False)
        self.report = None  # 이번 실행 결과의 상대 경로. pipeline_run.log_uri 에도 적는다
        self.now = values.get("now") or datetime.datetime.now(store.KST)
        self.opener = values.get("opener")  # 시험에서 가짜 응답을 넣는다


@contextlib.contextmanager
def recorded(conn, options, code, name, batch_id, parent=None):
    """DB 에 쓰는 실행일 때만 pipeline_run 에 남긴다."""
    if conn is None or options.dry_run or options.validate_only:
        yield db.Stage(None)
        return
    with db.stage(conn, code, name, batch_id=batch_id, reason=options.reason, parent=parent) as run:
        run.values["log_uri"] = options.report
        yield run


def months(conn, options, config):
    """받을 기간. 따로 정하지 않으면 최근 24개월이고, 그보다 오래 비었으면 빈 달부터 받는다."""
    end = options.end or customs.last_month(options.now.date())
    if options.start:
        start = options.start
    else:
        start = customs.shift(end, 1 - config["months"])
        if conn is not None:
            last = conn.execute(
                "SELECT to_char(max(trade_month), 'YYYY-MM') FROM trade_monthly"
            ).fetchone()[0]
            if last and last < start:
                start = customs.shift(last, 1)
    if start > end:
        raise Blocked(f"기간이 거꾸로입니다: {start}~{end}")
    return start, end


def collect(name, conn, options, config):
    """받은 폴더를 돌려준다. 같은 날 같은 조건으로 끝낸 수집이 있으면 다시 부르지 않는다."""
    day = f"{options.now:%Y%m%d}"
    if name == "customs":
        start, end = months(conn, options, config)
        day += f"_{start.replace('-', '')}-{end.replace('-', '')}"
    if options.refresh:
        day += f"_{options.now:%H%M%S}"
    folder = options.work_dir / "raw" / name / day
    record = store.read_record(folder)
    if record:
        return folder, record, 0
    client = Client(options.key, max_calls=config["max_calls"], opener=options.opener)
    if name == "customs":
        record = customs.collect(client, folder, start, end)
    else:
        record = mfds.collect(client, folder, f"{options.now:%Y-%m-%d}")
    return folder, record, client.calls


def version_of(record):
    """받은 표들의 내용으로 만든 버전."""
    text = "".join(sorted(f["sha256"] for f in record["files"].values()))
    return hashlib.sha256(text.encode()).hexdigest()


def preprocess(name, inputs, options, config, batch_id):
    steps = list(config["steps"])
    if options.extensions.get("review_root"):
        steps += config.get("review_steps", [])
    output = options.work_dir / "runs" / f"{options.now:%Y%m%dT%H%M%S}_{name}_{batch_id.hex[:8]}"
    output.parent.mkdir(parents=True, exist_ok=True)
    roots = list(inputs)
    for path in preprocessing.extension_roots(options.extensions):
        if path not in roots:
            roots.append(path)
    run = preprocessing.execute(roots, output, only=steps, extensions=options.extensions)
    counts = Counter()
    for step in steps:
        counts.update(run.accounting.get(step, {}))
    return output, counts


def accounting(root, config):
    """이미 만든 전처리 결과에 적힌 건수."""
    counts, path = Counter(), root / "accounting.json"
    if path.is_file():
        recorded_counts = json.loads(path.read_text(encoding="utf-8"))
        for step in [*config["steps"], *config.get("review_steps", [])]:
            counts.update(recorded_counts.get(step, {}))
    return counts


def load_codes(root, config):
    """이번 결과 폴더로 적재할 데이터. 리뷰는 리뷰 결과가 있을 때만 넣는다."""
    codes = list(config["load"])
    reviews = root / "datasets" / "consumer_review_metadata.jsonl"
    if config.get("review_load") and reviews.is_file():
        codes += config["review_load"]
    return codes


def inputs_of(codes):
    return list(dict.fromkeys(path for code in codes for path in datasets.DATASETS[code][1]))


def with_provenance(load, record, folder, options, collect_run):
    """수집기로 받은 파일이면 원본 파일 행에 요청 조건과 시각을 남긴다."""

    def wrapped(context, cur, run_id):
        result = load(context, cur, run_id)
        for name, file in (record or {}).get("files", {}).items():
            uri = folder.joinpath(name)
            with contextlib.suppress(ValueError):  # 작업 폴더 밖에서 받은 파일
                uri = uri.relative_to(options.work_dir)
            cur.execute(
                "UPDATE source_file SET storage_uri = %s, request_params = %s, collected_at = %s, "
                "collect_run_id = %s WHERE sha256 = %s AND collected_at IS NULL",
                (
                    uri.as_posix(),
                    Jsonb(record["request"]),
                    record["collected_at"],
                    collect_run,
                    file["sha256"],
                ),
            )
        return result

    return wrapped


def outcome(result, status):
    if result is None:
        return {"status": "SKIPPED", "reason": "마지막 적재와 같은 버전"}
    changes = {k: result.changes[k] for k in ("inserted", "updated", "deleted")}
    run = {"load_run_id": result.run_id} if result.run_id else {}  # dry-run 의 번호는 되돌린다
    return {"status": status, **run, "read": result.read, **changes}


def load_all(conn, root, codes, options, batch_id, parent, wrap, results):
    """results 에 끝난 것부터 담는다. 뒤의 데이터가 실패해도 앞의 결과가 기록에 남는다."""
    context = datasets.Context(root)
    # 리뷰는 앞에서 넣은 상품이 있어야 하므로 dry-run 은 모두 넣어 본 뒤 한꺼번에 되돌린다
    trial = conn.transaction(force_rollback=True) if options.dry_run else contextlib.nullcontext()
    with trial:
        for code in codes:
            load, paths = datasets.DATASETS[code]
            load, changes = wrap(load), {}
            if code == "customs":
                load = trade_changes.tracked(load, changes)

            def call(cur, run_id, load=load):
                return load(context, cur, run_id)

            if options.dry_run:
                results[code] = outcome(db.try_dataset(conn, code, call), "DRY_RUN") | changes
                continue
            loaded = db.run_dataset(
                conn,
                code,
                context.version(*paths),
                call,
                batch_id=batch_id,
                reason=options.reason,
                parent=parent,
                log_uri=options.report,
            )
            if code == "customs" and loaded is None:
                now = trade_changes.snapshot(conn)
                changes = trade_changes.summarize(now, now, len(context.read(paths[0])))
            results[code] = outcome(loaded, "SUCCESS") | changes
            if code == "customs":
                results[code]["input_load_run_id"] = trade_changes.input_load_run_id(conn)


def run(name, options, conn=None):
    """데이터 1종을 끝까지 처리하고 결과를 dict 로 돌려준다."""
    if conn is None and not options.validate_only:
        raise ValueError("적재와 dry-run 에는 DB 접속이 필요합니다")
    # 적재와 같은 잠금을 처음부터 잡는다. 제조사 등록과 조사 자료처럼 표가 같으면 함께 막힌다
    code = CONFIG[name]["load"][0]
    lock = db.dataset_lock(conn, code) if conn else contextlib.nullcontext()
    batch_id = uuid.uuid4()
    result = {
        "dataset": name,
        "automation": CONFIG[name]["automation"],
        "batch_id": str(batch_id),
        "started_at": options.now.isoformat(timespec="seconds"),
    }
    options.report = f"reports/{options.now:%Y%m%dT%H%M%S}_{name}_{batch_id.hex[:8]}.json"
    with lock:
        try:
            _run(name, options, conn, batch_id, result)
        except BaseException as error:
            person = isinstance(error, (Blocked, NeedsPerson))
            result["status"] = "BLOCKED" if person else "FAILED"
            result["error"] = str(error) if person else db.safe_message(error)
            with contextlib.suppress(OSError):  # 원래 오류를 가리지 않는다
                write_report(options, result)
            raise
        write_report(options, result)
    return result


def _run(name, options, conn, batch_id, result):
    config = CONFIG[name]
    writes = conn is not None and not options.dry_run and not options.validate_only
    if writes:
        # 이력에는 적재할 때와 같은 이름을 쓴다. 남아 있는 running 은 끊긴 실행이다
        db.close_stale_runs(conn, config["load"][0])
    code, parent, record, folder, collect_run = config["load"][0], None, None, None, None
    root = Path(options.data_root).resolve() if options.data_root else None

    if root is None:
        inputs = options.inputs
        if inputs:
            for path in inputs:
                if not path.exists():
                    raise Blocked(f"입력 경로가 없습니다: {path.name}")
            folder = inputs[0]
            record = store.read_record(folder) if folder.is_dir() else None
            if record and record["dataset"] != name:
                raise Blocked(f"{record['dataset']} 원본입니다. {name} 이 아닙니다")
        elif options.extensions:
            pass
        elif config["automation"] != "FULL_AUTO":
            raise Blocked(f"{name} 은 자동 수집 대상이 아닙니다. --input 으로 받은 파일을 주세요")
        else:
            with recorded(conn, options, code, "collect", batch_id) as stage:
                folder, record, calls = collect(name, conn, options, config)
                rows = sum(f["rows"] for f in record["files"].values())
                stage.values |= {"input_count": rows, "output_version": version_of(record)}
                result["collect"] = {
                    "folder": str(folder),
                    "rows": rows,
                    "calls": calls,
                    "warnings": record["warnings"],
                }
                parent = stage.run_id
            inputs = [folder]
        if record:
            result["source"] = {k: record[k] for k in ("collected_at", "request", "files")}
        if record and conn is not None:
            found = conn.execute(
                "SELECT max(pipeline_run_id) FROM pipeline_run WHERE dataset_code = %s "
                "AND stage = 'collect' AND status = 'success' AND output_version = %s",
                (code, version_of(record)),
            ).fetchone()
            collect_run = found[0]

    with recorded(conn, options, code, "preprocess", batch_id, parent) as stage:
        if root is None:
            if record:
                stage.values["input_version"] = version_of(record)
            root, counts = preprocess(name, inputs, options, config, batch_id)
        else:
            counts = accounting(root, config)
        stage.values |= {column: counts[k] for k, column in COUNTS.items()}
        result["preprocess"] = {k: counts[k] for k in COUNTS}
        result["output"] = str(root)
        codes = load_codes(root, config)
        report = validate.validate(
            name,
            root,
            inputs_of(codes),
            config,
            conn,
            options.now.date(),
            request=record and record["request"],
        )
        result["checks"] = report.checks
        if report.blocked:
            raise Blocked(report.summary(validate.BLOCKED))
        if warnings := report.summary(validate.WARNING):
            stage.values["error_summary"] = f"[확인 필요] {warnings}"[:500]
        stage.values["output_version"] = datasets.Context(root).version(*inputs_of(codes))
        parent = stage.run_id

    if options.validate_only:
        result["status"] = "VALIDATED"
    else:
        result["load"] = {}
        load_all(
            conn,
            root,
            codes,
            options,
            batch_id,
            parent,
            lambda load: with_provenance(load, record, folder, options, collect_run),
            result["load"],
        )
        result["status"] = "DRY_RUN" if options.dry_run else "SUCCESS"
        if report.of(validate.WARNING):
            result["note"] = "적재했지만 확인할 항목이 있습니다"


def write_report(options, result):
    """실행 결과 1건. 행의 내용은 들어 있지 않다."""
    result["finished_at"] = datetime.datetime.now(store.KST).isoformat(timespec="seconds")
    path = options.work_dir / options.report
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(result, ensure_ascii=False, indent=2, default=str), encoding="utf-8")


def status(conn, today=None):
    """데이터별 마지막 성공, 마지막 결과, 자료의 기준일."""
    today = today or datetime.datetime.now(store.KST).date()
    latest = {
        "customs": "SELECT max(trade_month) FROM trade_monthly",
        "manufacturers": "SELECT max(last_listed_on) FROM manufacturer_site",
        "fastmoss": "SELECT max(observed_month) FROM product_monthly",
        "market_size": "SELECT make_date(max(stat_year), 1, 1) FROM market_size_yearly",
        "marketing_calendar": "SELECT max(checked_on) FROM marketing_event",
        "manufacturer_survey": "SELECT max(checked_on) FROM manufacturer_offer",
    }
    rows = []
    for name, query in latest.items():
        config, code = CONFIG[name], CONFIG[name]["load"][0]
        success = conn.execute(
            "SELECT max(finished_at) FROM pipeline_run WHERE dataset_code = %s AND stage = 'load' "
            "AND status IN ('success', 'skipped')",
            (code,),
        ).fetchone()[0]
        last = conn.execute(
            "SELECT stage, status, started_at, error_summary FROM pipeline_run "
            "WHERE dataset_code = %s ORDER BY pipeline_run_id DESC LIMIT 1",
            (code,),
        ).fetchone()
        as_of = conn.execute(query).fetchone()[0]
        limit = config["stale_after_days"]
        rows.append(
            {
                "dataset": name,
                "automation": config["automation"],
                "last_success": success and success.astimezone(store.KST).isoformat("T", "minutes"),
                "last_run": last and f"{last[0]} {last[1]}",
                "note": last and last[3],
                "data_as_of": as_of and str(as_of),
                "stale": None if limit is None or as_of is None else (today - as_of).days > limit,
            }
        )
        if name == "customs":
            rows[-1]["ml_input"] = trade_changes.ml_input(trade_changes.snapshot(conn)) | {
                "input_load_run_id": trade_changes.input_load_run_id(conn)
            }
    return rows


__all__ = ["AUTOMATIC", "Blocked", "CONFIG", "CollectError", "NeedsPerson", "Options", "run"]
