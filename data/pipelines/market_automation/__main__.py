"""시장 데이터 파이프라인: python -m data.pipelines.market_automation <명령>

DB 주소는 DATABASE_URL, 공공데이터포털 인증키는 DATA_GO_KR_SERVICE_KEY 환경변수로 받는다.
종료 코드: 0 성공, 1 다시 실행하면 될 수 있는 실패, 2 사람이 확인해야 하는 실패.
"""

import argparse
import json
import os
import re
import signal
import sys
from pathlib import Path

from data.pipelines.market_loading import db

from . import runner

RETRY, PERSON = 1, 2


def month(value):
    if not re.fullmatch(r"20\d{2}-(0[1-9]|1[0-2])", value):
        raise argparse.ArgumentTypeError("YYYY-MM 형식으로 적으세요")
    return value


def arguments(argv):
    parser = argparse.ArgumentParser(
        prog="python -m data.pipelines.market_automation",
        description=__doc__,
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("status", help="데이터별 마지막 실행과 최신성")
    names = list(runner.CONFIG)

    def common(name, text, choices):
        command = commands.add_parser(name, help=text)
        command.add_argument("--dataset", required=True, choices=choices)
        command.add_argument(
            "--work-dir",
            type=Path,
            default=os.environ.get("FITCH_PIPELINE_DIR"),
            help="원본과 결과를 둘 폴더. Git 저장소 밖이어야 한다 (FITCH_PIPELINE_DIR)",
        )
        mode = command.add_mutually_exclusive_group()
        mode.add_argument("--dry-run", action="store_true", help="적재해 보고 모두 되돌린다")
        mode.add_argument("--validate-only", action="store_true", help="검증까지만. DB 는 선택")
        return command

    update = common("run", "새 자료를 받아 갱신", [*names, "all"])
    update.add_argument("--scheduled", action="store_true", help="이력에 정기 실행으로 남긴다")
    update.add_argument(
        "--refresh", action="store_true", help="오늘 받은 원본이 있어도 다시 받는다"
    )
    update.add_argument("--from", dest="start", type=month, help="관세청 시작 월 YYYY-MM")
    update.add_argument("--to", dest="end", type=month, help="관세청 끝 월 YYYY-MM")
    update.add_argument(
        "--input",
        action="append",
        type=Path,
        default=[],
        help="API 대신 쓸 원본 폴더나 파일. 이미 받은 raw 폴더를 주면 다시 처리한다",
    )
    for option in ("--review-root", "--calendar-evidence", "--unit-evidence", "--radar-input"):
        update.add_argument(option, type=Path)
    update.add_argument("--calendar-input", action="append", type=Path, default=[])

    initial = common("initial-load", "이미 만든 전처리 결과를 적재", [*names, "all"])
    initial.add_argument("--data-root", type=Path, required=True, help="전처리 결과 폴더")
    args = parser.parse_args(argv)
    if args.command != "status":
        if not args.work_dir:
            parser.error("--work-dir 이나 FITCH_PIPELINE_DIR 가 필요합니다")
        if args.command == "run" and args.dataset == "all" and args.input:
            parser.error("--input 은 데이터를 하나만 골라 쓰세요")
    return args


def options_of(args):
    values = {
        "dry_run": args.dry_run,
        "validate_only": args.validate_only,
        "key": os.environ.get("DATA_GO_KR_SERVICE_KEY"),
    }
    if args.command == "initial-load":
        return values | {"data_root": args.data_root}
    extensions = {
        "review_root": args.review_root,
        "calendar_inputs": args.calendar_input,
        "calendar_evidence": args.calendar_evidence,
        "unit_evidence": args.unit_evidence,
        "radar_input": args.radar_input,
    }
    return values | {
        "start": args.start,
        "end": args.end,
        "refresh": args.refresh,
        "inputs": args.input,
        "extensions": {
            k: [p.resolve() for p in v] if isinstance(v, list) else v.resolve()
            for k, v in extensions.items()
            if v
        },
        "reason": "scheduled" if args.scheduled else "manual",
    }


def selected(args):
    if args.dataset != "all":
        return [args.dataset]
    if args.command == "run":
        return runner.AUTOMATIC
    # 결과 폴더 하나에 제조사 등록과 조사 자료가 함께 있으므로 한 번만 넣는다
    return [n for n in runner.CONFIG if n != "manufacturer_survey"]


def show(result):
    checks = result.pop("checks", [])
    print(json.dumps(result, ensure_ascii=False, indent=2, default=str), flush=True)
    for check in checks:
        if check["status"] != "PASS":
            print(f"[{check['status']}] {check['check']}: {check['detail']}", flush=True)


def execute(args, conn):
    worst = 0
    for name in selected(args):
        try:
            show(runner.run(name, runner.Options(args.work_dir, **options_of(args)), conn))
            continue
        except (runner.Blocked, runner.NeedsPerson) as error:
            code, label = PERSON, "BLOCKED"
            message = str(error)
        except db.Busy as error:
            code, label, message = RETRY, "SKIPPED", str(error)
        except Exception as error:  # 한 데이터가 실패해도 다음 데이터는 계속한다
            code, label, message = RETRY, "FAILED", db.safe_message(error)
        print(f"{name}: {label} - {message}", file=sys.stderr, flush=True)
        worst = RETRY if RETRY in (worst, code) else code
        if conn is not None and conn.closed:
            break
    return worst


def stop(signum, frame):
    """서버가 멈추라고 하면 실패 이력을 남기고 끝낸다."""
    raise SystemExit(RETRY)


def main(argv=None):
    args = arguments(argv)
    signal.signal(signal.SIGTERM, stop)
    url = os.environ.get("DATABASE_URL")
    if not url:
        if args.command == "status" or not args.validate_only:
            print("DATABASE_URL 이 필요합니다", file=sys.stderr)
            return PERSON
        return execute(args, None)
    try:
        conn = db.connect(url)
    except db.psycopg.OperationalError:
        print("DB 에 접속하지 못했습니다", file=sys.stderr)
        return RETRY
    with conn:
        if args.command == "status":
            for row in runner.status(conn):
                print(json.dumps(row, ensure_ascii=False))
            return 0
        return execute(args, conn)


if __name__ == "__main__":
    for stream in (sys.stdout, sys.stderr):
        stream.reconfigure(encoding="utf-8")
    raise SystemExit(main())
