"""시험 실행 결과 폴더를 받아 입력 파일을 S3에 먼저 저장하고, 예측 42행을 DB에 저장한다.

실행 (ml 폴더에서. aws login, SSM 포트 전달, PG* 환경변수는 예측 저장 계정):
    uv run --group forecast-write python -m export_forecast.write_forecast \\
        --from outputs/db_forecast/<시험 실행 폴더> --bucket <버킷> [--attempt N]

- 저장할 파일은 바꾸지 않는다. 시험 실행이 만든 파일(입력·출처·42행·실행 값)의 바이트를 그대로
  쓰고, MA3는 검증용으로만 다시 계산한다.
  같은 batch_id를 다시 시도할 때도 같은 폴더를 쓴다. 결과 불명(unknown)·S3 실패·확인 조회
  실패(db_check_failed) 뒤에는 같은 --attempt로 다시 실행해 확인한다. DB에 failed 행이 남은
  뒤에만 --attempt를 올린다.
  DB를 새로 읽은 계산은 새 시험 실행(새 batch_id)으로 한다.
- 순서(계약 '저장 순서'): 폴더 검사 → 대상 DB 적재 번호 확인(읽기 전용) → S3 입력 파일
  → S3 출처 파일 → DB 저장(db_write.store).
  S3 저장을 확인하지 못하면 DB 쓰기 연결을 열지 않는다. S3 파일은 지우지 않는다.
- 시험 데이터 저장 방지: 스냅샷 파일로 만든 시험 실행(input_source가 "db"가 아님)은 거부하고,
  입력 행과 기준의 적재 번호가 대상 DB에서 customs/load/success인지 확인한다. 다른 DB에서 같은
  번호가 성공인 경우까지 막지는 못하므로 기준월·입력 해시 비교는 그대로 한다. 성공한 적재 행은
  이후 바뀌지 않는다는 운영 전제에 따라 저장 트랜잭션 안에서 다시 확인하지 않는다.
- 기록: 폴더 안 write_<시각>_a<N>.json(실행마다 새 파일). db_written은 inserted만 true,
  unknown(저장됐을 수 있음)은 null이다. 비밀번호·접속 주소·자격 증명은 남기지 않는다.
"""

import argparse
import csv
import hashlib
import io
import json
import sys
from dataclasses import dataclass
from datetime import UTC, datetime
from decimal import Decimal, InvalidOperation
from pathlib import Path

from export_forecast import db_input as di
from export_forecast import db_read as dr
from export_forecast import db_write as dw
from export_forecast import forecast_batch as fb
from export_forecast import run_db_forecast as rdf
from export_forecast import s3_input as s3i

REGION = "ap-northeast-2"
CODE_FILES = (*rdf.CODE_FILES, "db_write.py", "s3_input.py", "write_forecast.py")
OK_STATUSES = ("inserted", "existing", "skipped")


class FolderError(ValueError):
    """시험 실행 폴더가 저장 조건에 맞지 않는다. 아무것도 저장하지 않는다."""


@dataclass(frozen=True)
class Prepared:
    rows: list[dict]
    plan: dict
    markets: set[str]
    sha: str
    batch_id: str
    input_bytes: bytes
    sources_bytes: bytes
    load_run_ids: frozenset[int]  # 입력 행의 적재 번호 + 기준 적재 번호. 대상 DB에서 확인한다


def _json(path: Path) -> dict:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError as e:
        raise FolderError(f"파일이 없습니다: {path.name}") from e


def _csv(data: bytes) -> tuple[list[str], list[dict]]:
    reader = csv.DictReader(io.StringIO(data.decode("utf-8"), newline=""))
    return list(reader.fieldnames or []), list(reader)


def _int(text: str, name: str) -> int:
    if not text.isdigit():
        raise FolderError(f"{name}가 정수가 아닙니다: {text!r}")
    return int(text)


def parse_rows(data: bytes) -> list[dict]:
    """forecast_rows.csv → 저장할 때와 같은 타입의 행. 검사는 fb.check_batch가 다시 한다."""
    header, raw = _csv(data)
    if header != rdf.ROW_COLUMNS:
        raise FolderError("forecast_rows.csv의 열이 계약과 다릅니다")
    rows = []
    for r in raw:
        try:
            value = Decimal(r["value"])
        except InvalidOperation as e:
            raise FolderError(f"value가 숫자가 아닙니다: {r['value']!r}") from e
        rows.append(
            {
                **r,
                "horizon": _int(r["horizon"], "horizon"),
                "value": value,
                "lower_value": None if r["lower_value"] == "" else r["lower_value"],
                "upper_value": None if r["upper_value"] == "" else r["upper_value"],
                "input_load_run_id": _int(r["input_load_run_id"], "input_load_run_id"),
            }
        )
    return rows


def _input_rows(input_bytes: bytes, sources_bytes: bytes, markets: dict[str, str]) -> list:
    """입력 파일(금액) + 출처 파일(적재 번호) → 조회 결과와 같은 입력 행. 계약 검사는 di가 한다."""
    input_header, amounts = _csv(input_bytes)
    sources_header, sources = _csv(sources_bytes)
    if ",".join(input_header) != di.HASH_HEADER or sources_header != rdf.SOURCE_COLUMNS:
        raise FolderError("입력·출처 파일의 첫 줄이 계약과 다릅니다")

    def key(r):
        return (r["reporter_country_code"], r["partner_country_code"], r["hs_code"],
                r["trade_month"])  # fmt: skip

    by_key = {key(r): r for r in sources}
    if len(by_key) != len(sources) or set(by_key) != {key(r) for r in amounts}:
        raise FolderError("입력 파일과 출처 파일의 행(국가·월)이 서로 다릅니다")
    raw = []
    for r in amounts:
        src = by_key[key(r)]
        raw.append(
            {
                **r,
                "trade_month": f"{r['trade_month']}-01",
                "iso3": markets.get(r["partner_country_code"], "?"),
                "load_run_id": src["load_run_id"],
                "source_file_id": src["source_file_id"],
            }
        )
    return di.parse_rows(raw)


def load_folder(folder: Path) -> Prepared:
    """시험 실행 폴더를 읽고 입력 → 계산 → 예측 → 출처가 서로 맞는지 확인한다.

    입력 파일로 MA3를 다시 계산해 저장할 42행과 정확히 비교한다(파일은 바꾸지 않는다).
    """
    record = _json(folder / "run_record.json")
    if record.get("status") != "dry_run_complete" or record.get("dry_run") is not True:
        raise FolderError(f"성공한 시험 실행 폴더가 아닙니다(status={record.get('status')!r})")
    if record.get("input_source") != "db":
        raise FolderError("스냅샷 파일로 만든 시험 실행은 저장하지 않습니다(DB에서 다시 시험 실행)")
    plan = _json(folder / "planned_run.json")
    sha, batch_id = record.get("input_sha256"), plan.get("batch_id")
    if plan.get("input_version") != sha or record.get("batch_id") != batch_id:
        raise FolderError("run_record와 planned_run의 입력 해시·batch_id가 다릅니다")
    markets = record.get("markets")
    if not isinstance(markets, dict):
        raise FolderError("run_record에 판매 국가(markets)가 없습니다. 시험 실행을 다시 하세요")
    try:
        input_name = s3i.input_key(sha).removeprefix(s3i.PREFIX)
        sources_name = s3i.sources_key(sha, batch_id).removeprefix(s3i.PREFIX)
    except (s3i.S3InputError, fb.BatchError) as e:
        raise FolderError(str(e)) from e
    try:
        input_bytes = (folder / input_name).read_bytes()
        sources_bytes = (folder / sources_name).read_bytes()
        rows = parse_rows((folder / "forecast_rows.csv").read_bytes())
    except FileNotFoundError as e:
        raise FolderError(f"파일이 없습니다: {Path(e.filename).name}") from e
    if hashlib.sha256(input_bytes).hexdigest() != sha:
        raise FolderError("입력 파일의 SHA-256이 파일 이름과 다릅니다")
    try:
        inputs = _input_rows(input_bytes, sources_bytes, markets)
        base = di.validate(inputs, markets)
        di.check_load_runs(inputs, record.get("input_load_run_id"),
                           set(record.get("row_load_run_ids") or []))  # fmt: skip
        if di.input_text(inputs).encode("utf-8") != input_bytes:
            raise FolderError("입력 파일이 계약의 해시 원문 형식(정렬·LF 등)과 다릅니다")
        if rdf._csv_bytes(di.sources_rows(inputs), rdf.SOURCE_COLUMNS) != sources_bytes:
            raise FolderError("출처 파일이 입력 행으로 만든 출처와 다릅니다")
        if len(inputs) != plan.get("input_count") or base != record.get("base_period"):
            raise FolderError("입력 행 수·기준월이 시험 실행 기록과 다릅니다")
        fb.check_batch(rows, set(markets))
        ma = fb.ma3_thousand(di.to_thousand_usd(inputs), base, sorted(markets.values()))
        created_at = datetime.fromisoformat(rows[0]["created_at"])
        iso2_of = {v: k for k, v in markets.items()}
        expected = fb.build_rows(ma, base, iso2_of, record["input_load_run_id"], sha, created_at)
    except (di.DbInputError, fb.BatchError, KeyError, ValueError) as e:
        if isinstance(e, FolderError):
            raise
        raise FolderError(f"{type(e).__name__}: {e}") from e
    if rows != expected:
        raise FolderError("저장할 42행이 입력 파일로 다시 계산한 MA3와 다릅니다")
    try:
        ids = {di.positive_int(r.load_run_id, "load_run_id") for r in inputs}
        ids.add(di.positive_int(record["input_load_run_id"], "input_load_run_id"))
    except di.DbInputError as e:
        raise FolderError(str(e)) from e
    return Prepared(rows, plan, set(markets), sha, batch_id, input_bytes, sources_bytes,
                    frozenset(ids))  # fmt: skip


def missing_load_runs(connect, ids: frozenset[int]) -> list[int]:
    """대상 DB에서 customs/load/success가 아닌 적재 번호. 읽기 전용 트랜잭션, 새 연결을 닫는다."""
    conn = connect()
    try:
        conn.read_only = True
        with conn.transaction():
            found = conn.execute(dr.SQL_SUCCESSFUL_RUNS, (sorted(ids),)).fetchall()
    finally:
        conn.close()
    return sorted(ids - {int(r["pipeline_run_id"]) for r in found})


def write(prep: Prepared, *, client, bucket: str, connect, attempt: int) -> dict:
    """최종 검사 → 대상 DB 적재 번호 확인 → S3 두 파일 → DB 저장. 결과 dict(비밀 없음)."""
    plan = {**prep.plan, "attempt": attempt}
    try:
        plan["log_uri"] = s3i.s3_uri(bucket, s3i.input_key(prep.sha)) if bucket else ""
        dw.validate_request(prep.rows, plan, prep.markets)  # 실제 attempt·S3 위치로, 업로드 전에
    except (di.DbInputError, fb.BatchError, dw.WriteError, s3i.S3InputError) as e:
        return {"status": "invalid", "db_written": False, "error": f"{type(e).__name__}: {e}"}
    try:
        missing = missing_load_runs(connect, prep.load_run_ids)
    except Exception as e:  # noqa: BLE001 - 접속 정보가 섞일 수 있어 종류만. 같은 attempt로 다시
        return {"status": "db_check_failed", "db_written": False, "error": type(e).__name__}
    if missing:
        msg = f"대상 DB에서 성공한 관세청 적재(customs/load/success)가 아닌 번호: {missing}"
        return {"status": "invalid", "db_written": False, "error": msg}
    try:
        saved = s3i.save_input_files(
            client,
            bucket,
            sha=prep.sha,
            batch_id=prep.batch_id,
            input_bytes=prep.input_bytes,
            sources_bytes=prep.sources_bytes,
        )
    except s3i.S3InputError as e:
        return {"status": "s3_failed", "db_written": False, "error": str(e)}
    except Exception as e:  # noqa: BLE001 - 자격 증명 오류 등은 메시지 대신 종류만
        return {"status": "s3_failed", "db_written": False, "error": type(e).__name__}
    if saved["log_uri"] != plan["log_uri"]:
        return {"status": "s3_failed", "db_written": False, "error": "S3 위치가 예상과 다릅니다"}
    db = dw.store(connect, rows=prep.rows, plan=plan, markets=prep.markets)
    written = {"inserted": True, "unknown": None}.get(db["status"], False)
    return {"status": db["status"], "db_written": written, "s3": saved, "db": db, "plan": plan}


def _s3_client(region: str):
    import boto3  # forecast-write 의존성 그룹

    return boto3.client("s3", region_name=region)


def _connect():
    """새 쓰기 연결. 접속 정보는 PG* 환경변수(비밀번호는 PGPASSWORD)로만 받는다."""
    import psycopg
    from psycopg.rows import dict_row

    return psycopg.connect(autocommit=True, row_factory=dict_row)


def main(argv: list[str] | None = None, *, client=None, connect=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--from", dest="folder", type=Path, required=True, help="시험 실행 결과 폴더")
    ap.add_argument("--bucket", required=True)
    ap.add_argument(
        "--attempt", type=int, default=None, help="DB에 failed 행이 기록된 뒤 재시도할 때만 올린다"
    )
    ap.add_argument("--region", default=REGION)
    args = ap.parse_args(argv)
    if not args.folder.is_dir():
        ap.error(f"폴더가 없습니다: {args.folder}")
    try:
        prep = load_folder(args.folder)
    except FolderError as e:
        ap.error(f"시험 실행 폴더 검사 실패: {e}")
    if not prep.plan.get("code_version"):
        ap.error(
            "시험 실행 기록에 코드 버전(커밋)이 없습니다. 커밋을 넣어 빌드한 이미지로 다시 하세요"
        )
    attempt = prep.plan["attempt"] if args.attempt is None else args.attempt
    if attempt < 1:
        ap.error(f"--attempt는 1 이상이어야 합니다: {attempt}")

    # 기록은 실행마다 새 파일. 같은 attempt로 다시 확인(unknown 뒤)할 수 있게 attempt와 분리한다.
    stamp = datetime.now(UTC).strftime("%Y%m%dT%H%M%S%fZ")
    record_path = args.folder / f"write_{stamp}_a{attempt}.json"
    record = {
        "status": "running",
        "started_at": datetime.now(UTC).isoformat(),
        "from": args.folder.name,
        "bucket": args.bucket,
        "batch_id": prep.batch_id,
        "attempt": attempt,
        "input_sha256": prep.sha,
        "code_version": rdf.code_version(),
        "code_dirty_files": (rdf._git("status", "--porcelain", "--", ".") or "").splitlines(),
        "code_sha256": {name: rdf._sha(rdf.CODE_DIR / name) for name in CODE_FILES},
    }
    with open(record_path, "x", encoding="utf-8") as f:  # 이미 있으면 멈춤(덮어쓰지 않음)
        f.write(json.dumps(record, ensure_ascii=False, indent=1) + "\n")

    try:
        s3 = client if client is not None else _s3_client(args.region)
    except Exception as e:  # noqa: BLE001
        outcome = {"status": "s3_failed", "db_written": False, "error": type(e).__name__}
    else:
        outcome = write(
            prep, client=s3, bucket=args.bucket, connect=connect or _connect, attempt=attempt
        )
    record.update(outcome)
    record["finished_at"] = datetime.now(UTC).isoformat()
    summary = {k: record.get(k) for k in ("status", "db_written", "error")}
    summary["forecast_run_id"] = record.get("db", {}).get("forecast_run_id")
    try:
        rdf._dump(record_path, record)
    except Exception as e:  # noqa: BLE001 - DB 결과는 바꾸지 않고 화면에 남긴다
        summary["record_error"] = type(e).__name__
        print(json.dumps(record, ensure_ascii=False, default=rdf._json_default), file=sys.stderr)
    print(json.dumps(summary, ensure_ascii=False, default=rdf._json_default))
    return 0 if record["status"] in OK_STATUSES else 1


if __name__ == "__main__":
    raise SystemExit(main())
