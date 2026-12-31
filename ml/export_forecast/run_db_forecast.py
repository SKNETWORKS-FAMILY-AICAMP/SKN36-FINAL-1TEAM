"""DB 입력 → 검사 → 입력 파일 → MA3 → 예측 묶음(저장 예정 값)을 만드는 시험 실행(dry-run).

DB에는 쓰지 않는다. 실제 저장은 이 결과 폴더를 받아 write_forecast가 한다(입력 파일 S3 → DB).

실행 (ml 폴더에서):
    # 공용 DB에서 읽기 (SSM 포트 전달 + PG* 환경변수, 조회 계정)
    uv run --group backend python -m export_forecast.run_db_forecast \\
        --out outputs/db_forecast/<이름>
    # DB 없이, 사용자가 추출한 스냅샷 파일로
    uv run python -m export_forecast.run_db_forecast --out outputs/db_forecast/<이름> \\
        --snapshot-trade <trade_monthly CSV> --snapshot-runs <load_runs CSV>

결과 폴더(이미 있으면 멈춤):
    <input_sha256>.csv                    해시를 만든 원문(파일 해시 = 이름)
    <input_sha256>.<batch_id>.sources.csv 행별 국가·월·load_run_id·source_file_id
    forecast_rows.csv                     market_indicators 저장 예정 42행
    planned_run.json                      pipeline_run 저장 예정 값(status·실행 번호 없음)
    run_record.json                       dry_run=true, db_written=false, 입력·검사·결과 요약,
                                          실행한 코드 파일의 SHA256(미커밋 실행도 재현 확인용)
"""

import argparse
import csv
import hashlib
import io
import json
import os
import re
import subprocess
import sys
import uuid
from datetime import UTC, datetime
from decimal import Decimal
from pathlib import Path

import pandas as pd

from export_forecast import db_input as di
from export_forecast import forecast_batch as fb
from export_forecast.db_read import Snapshot, read_snapshot

CODE_DIR = Path(__file__).resolve().parent
CODE_FILES = ("db_input.py", "forecast_batch.py", "db_read.py", "run_db_forecast.py", "data.py")
ROW_COLUMNS = list(fb.ROW_KEYS)
SOURCE_COLUMNS = [
    "reporter_country_code", "partner_country_code", "hs_code", "trade_month", "load_run_id",
    "source_file_id",
]  # fmt: skip


def _git(*args: str) -> str | None:
    try:
        out = subprocess.run(
            ["git", *args], cwd=CODE_DIR, capture_output=True, text=True, check=True
        )
    except (OSError, subprocess.CalledProcessError):
        return None
    return out.stdout.strip()


def code_version() -> str | None:
    """실행한 커밋. git이 없는 컨테이너에서는 빌드 때 넣은 FITCH_CODE_VERSION(40자 16진수)만."""
    head = _git("rev-parse", "HEAD")
    if head:
        return head
    env = os.environ.get("FITCH_CODE_VERSION", "")
    return env if re.fullmatch(r"[0-9a-f]{40}", env) else None


def _json_default(value):
    """Decimal은 float를 거치지 않고 문자열로 쓴다."""
    if isinstance(value, Decimal):
        return str(value)
    raise TypeError(f"JSON으로 쓸 수 없는 값: {type(value).__name__}")


def _dump(path: Path, data: dict) -> None:
    text = json.dumps(data, ensure_ascii=False, indent=1, default=_json_default) + "\n"
    path.write_bytes(text.encode("utf-8"))


def _csv_bytes(rows: list[dict], columns: list[str]) -> bytes:
    buf = io.StringIO()
    w = csv.DictWriter(buf, fieldnames=columns, lineterminator="\n")
    w.writeheader()
    for r in rows:
        w.writerow({k: "" if r[k] is None else str(r[k]) for k in columns})
    return buf.getvalue().encode("utf-8")


def read_snapshot_files(trade_csv: Path, runs_csv: Path) -> Snapshot:
    """사용자가 \\copy로 뽑은 파일에서 DB 조회와 같은 입력을 만든다.

    판매 국가 목록은 DB 대신 파일에 있는 국가로 쓴다.
    """
    with open(trade_csv, encoding="utf-8", newline="") as f:
        trade = [
            r
            for r in csv.DictReader(f)
            if r["reporter_country_code"] == di.REPORTER and r["hs_code"] == di.HS_CODE
        ]
    with open(runs_csv, encoding="utf-8", newline="") as f:
        runs = [
            r
            for r in csv.DictReader(f)
            if (r["dataset_code"], r["stage"], r["status"]) == ("customs", "load", "success")
        ]
    last = max(r["trade_month"][:7] for r in trade)
    start = str(pd.Period(last, freq="M") - (di.WINDOW - 1))
    rows = [r for r in trade if r["trade_month"][:7] >= start]
    ok = {di.positive_int(r["pipeline_run_id"], "pipeline_run_id") for r in runs}
    return Snapshot(
        rows=rows,
        markets={r["partner_country_code"]: r["iso3"] for r in trade},
        latest_load_run_id=max(ok) if ok else None,
        successful_load_run_ids=ok,
        read_at=datetime.now(UTC).isoformat(),
        source=f"snapshot files: {trade_csv.name} (sha256 {_sha(trade_csv)}), "
        f"{runs_csv.name} (sha256 {_sha(runs_csv)}); 판매 국가는 파일의 국가로 대신함",
    )


def _sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def code_sha256() -> dict[str, str]:
    """이번 실행에 쓴 코드 파일의 SHA256. code_version(HEAD)만으로는 미커밋 변경을 알 수 없다."""
    return {name: _sha(CODE_DIR / name) for name in CODE_FILES}


def run(snapshot: Snapshot, out: Path, *, batch_id: str, attempt: int, run_reason: str) -> dict:
    """검사·파일·계산. 실패하면 예외. 성공하면 기록(dict)을 돌려준다."""
    rows = di.parse_rows(snapshot.rows)
    base = di.validate(rows, snapshot.markets)
    di.check_load_runs(rows, snapshot.latest_load_run_id, snapshot.successful_load_run_ids)

    text = di.input_text(rows)
    digest = di.input_sha256(text)
    input_file = out / f"{digest}.csv"
    input_file.write_bytes(text.encode("utf-8"))
    if _sha(input_file) != digest:
        raise RuntimeError("저장한 입력 파일의 해시가 파일 이름과 다릅니다")
    sources_file = out / f"{digest}.{batch_id}.sources.csv"
    sources_file.write_bytes(_csv_bytes(di.sources_rows(rows), SOURCE_COLUMNS))

    thousand = di.to_thousand_usd(rows)
    iso3_list = sorted(snapshot.markets.values())
    ma = fb.ma3_thousand(thousand, base, iso3_list)
    created_at = datetime.now(UTC)
    iso2_of = {v: k for k, v in snapshot.markets.items()}
    batch = fb.build_rows(ma, base, iso2_of, snapshot.latest_load_run_id, digest, created_at)
    fb.check_batch(batch, set(snapshot.markets))
    plan = fb.planned_run(
        batch_id=batch_id,
        attempt=attempt,
        run_reason=run_reason,
        input_count=len(rows),
        planned_output_count=len(batch),
        input_sha256=digest,
        code_version=code_version(),
        log_uri=str(input_file),
    )
    (out / "forecast_rows.csv").write_bytes(_csv_bytes(batch, ROW_COLUMNS))
    _dump(out / "planned_run.json", plan)
    return {
        "base_period": base,
        "input_sha256": digest,
        "input_rows": len(rows),
        "input_load_run_id": snapshot.latest_load_run_id,
        "row_load_run_ids": sorted({r.load_run_id for r in rows}),
        "planned_output_count": len(batch),
        "markets": dict(sorted(snapshot.markets.items())),  # 저장 단계(write_forecast)가 다시 검사
        "ma3_thousand_usd": {k: v for k, v in sorted(ma.items())},
        "files": {
            "input": input_file.name,
            "sources": sources_file.name,
            "rows": "forecast_rows.csv",
            "planned_run": "planned_run.json",
        },
    }


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--out", type=Path, required=True)
    ap.add_argument("--snapshot-trade", type=Path)
    ap.add_argument("--snapshot-runs", type=Path)
    ap.add_argument("--batch-id", default=None, help="재시도면 처음 실행의 batch_id를 그대로")
    ap.add_argument("--attempt", type=int, default=1)
    ap.add_argument("--run-reason", default="manual", choices=fb.RUN_REASONS)
    args = ap.parse_args(argv)
    # 인자 검사는 결과 폴더를 만들기 전에 한다.
    if bool(args.snapshot_trade) != bool(args.snapshot_runs):
        ap.error("--snapshot-trade와 --snapshot-runs는 함께 줘야 합니다")
    for path in (args.snapshot_trade, args.snapshot_runs):
        if path is not None and not path.is_file():
            ap.error(f"스냅샷 파일이 없습니다: {path}")
    batch_id = args.batch_id or str(uuid.uuid4())
    try:
        fb.check_batch_id(batch_id)
    except fb.BatchError as e:
        ap.error(str(e))
    if args.attempt < 1:
        ap.error(f"--attempt는 1 이상이어야 합니다: {args.attempt}")

    args.out.mkdir(parents=True, exist_ok=False)  # 이미 있으면 멈춤(덮어쓰기·동시 실행 방지)
    record = {
        "dry_run": True,
        "db_written": False,
        "status": "running",
        "started_at": datetime.now(UTC).isoformat(),
        "batch_id": batch_id,
        "attempt": args.attempt,
        "run_reason": args.run_reason,
        "code_version": code_version(),
        "code_dirty_files": (_git("status", "--porcelain", "--", ".") or "").splitlines(),
        "code_sha256": code_sha256(),
        "python": sys.version.split()[0],
        "note": "시험 실행. pipeline_run·market_indicators에 쓰지 않았다. 실행 번호·success는 없음",
    }
    try:
        if args.snapshot_trade:
            snapshot = read_snapshot_files(args.snapshot_trade, args.snapshot_runs)
        else:
            snapshot = read_snapshot()
        record["input_source"] = snapshot.source
        record["read_at"] = snapshot.read_at
        record.update(
            run(
                snapshot,
                args.out,
                batch_id=batch_id,
                attempt=args.attempt,
                run_reason=args.run_reason,
            )  # fmt: skip
        )
        record["status"] = "dry_run_complete"
    except (di.DbInputError, fb.BatchError) as e:
        record["status"] = "failed"
        record["error"] = f"{type(e).__name__}: {e}"
    except Exception as e:  # noqa: BLE001 - 접속 오류 메시지에 주소가 섞일 수 있어 종류만 남긴다
        record["status"] = "failed"
        record["error"] = f"{type(e).__name__} (메시지는 접속 정보가 섞일 수 있어 기록하지 않음)"
    record["finished_at"] = datetime.now(UTC).isoformat()
    _dump(args.out / "run_record.json", record)
    print(json.dumps({k: record.get(k) for k in ("status", "error", "base_period",
                                                  "input_sha256", "planned_output_count")},
                     ensure_ascii=False, default=_json_default))  # fmt: skip
    return 0 if record["status"] == "dry_run_complete" else 1


if __name__ == "__main__":
    raise SystemExit(main())
