"""성분·규제 파이프라인: python -m data.pipelines.ingredient_automation <명령>

DB 주소는 DATABASE_URL, 데이터 폴더는 --data-root 나 FITCH_INGREDIENT_ROOT.
종료 코드: 0 성공, 1 다시 실행하면 될 수 있는 실패, 2 사람이 확인해야 하는 실패.
"""

import argparse
import json
import os
import signal
import sys
from pathlib import Path

import psycopg

from . import runner

RETRY, PERSON = 1, 2


def arguments(argv):
    parser = argparse.ArgumentParser(
        prog="python -m data.pipelines.ingredient_automation",
        description=__doc__,
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("status", help="마지막 실행 결과")
    run = commands.add_parser("run", help="수집(선택) → 전처리 → 검사 → 적재")
    run.add_argument("--data-root", type=Path, default=os.environ.get("FITCH_INGREDIENT_ROOT"))
    run.add_argument(
        "--collect", nargs="+", choices=runner.SOURCES, default=[], help="먼저 API 로 받을 원천"
    )
    run.add_argument(
        "--check-only", action="store_true", help="DB 에 넣지 않는다. 전처리 결과 파일은 바뀐다"
    )
    run.add_argument("--accept-decrease", action="store_true", help="건수 감소를 확인했다")
    run.add_argument("--scheduled", action="store_true", help="이력에 정기 실행으로 남긴다")
    args = parser.parse_args(argv)
    if args.command == "run" and not args.data_root:
        parser.error("--data-root 나 FITCH_INGREDIENT_ROOT 가 필요합니다")
    return args


def stop(signum, frame):
    """서버가 멈추라고 하면 실패 이력을 남기고 끝낸다."""
    raise SystemExit(RETRY)


def main(argv=None):
    args = arguments(argv)
    signal.signal(signal.SIGTERM, stop)
    url = os.environ.get("DATABASE_URL")
    if not url:
        print("DATABASE_URL 이 필요합니다", file=sys.stderr)
        return PERSON
    try:
        conn = psycopg.connect(url, autocommit=True, connect_timeout=10)
    except psycopg.OperationalError:
        print("DB 에 접속하지 못했습니다", file=sys.stderr)
        return RETRY
    with conn:
        if args.command == "status":
            for row in runner.status(conn):
                print(json.dumps(row, ensure_ascii=False))
            return 0
        try:
            runner.run(
                conn,
                args.data_root,
                collect=args.collect,
                check_only=args.check_only,
                accept_decrease=args.accept_decrease,
                reason="scheduled" if args.scheduled else "manual",
            )
        except runner.Blocked as error:
            print(f"BLOCKED - {error}", file=sys.stderr)
            return PERSON
        except (runner.Busy, runner.StepFailed) as error:
            print(f"FAILED - {error}", file=sys.stderr)
            return RETRY
        except Exception as error:  # DB 오류의 상세 문구에는 행의 값이 들어 있다
            print(f"FAILED - {type(error).__name__}", file=sys.stderr)
            return RETRY
    return 0


if __name__ == "__main__":
    for stream in (sys.stdout, sys.stderr):
        stream.reconfigure(encoding="utf-8")
    raise SystemExit(main())
