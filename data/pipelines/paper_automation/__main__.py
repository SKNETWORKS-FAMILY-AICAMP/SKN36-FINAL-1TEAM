"""논문 정기 작업: python -m data.pipelines.paper_automation <명령>

DB 주소는 DATABASE_URL, 모델 키는 OPENAI_API_KEY(screen 만).
종료 코드: 0 성공, 1 다시 실행하면 될 수 있는 실패, 2 사람이 확인해야 하는 실패.
"""

import argparse
import json
import os
import sys
from pathlib import Path

import psycopg

from . import collect, retractions, screen

RETRY, PERSON = 1, 2


def arguments(argv):
    parser = argparse.ArgumentParser(
        prog="python -m data.pipelines.paper_automation",
        description=__doc__,
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    commands = parser.add_subparsers(dest="command", required=True)
    check = commands.add_parser("retractions", help="적재한 논문의 철회 확인")
    check.add_argument("--check-only", action="store_true", help="DB 를 바꾸지 않는다")
    check.add_argument("--max", type=int, default=20, help="이보다 많이 걸리면 멈춘다")
    check.add_argument("--scheduled", action="store_true", help="이력에 정기 실행으로 남긴다")
    search = commands.add_parser("collect", help="새 논문 검색과 규칙 선별 (논문 표는 안 바뀐다)")
    search.add_argument("--queries", type=Path, required=True, help="검색식·낱말 CSV 폴더")
    search.add_argument("--work-dir", type=Path, required=True)
    search.add_argument("--since", help="색인일 시작 YYYY-MM-DD. 첫 실행에 필요")
    judge = commands.add_parser("screen", help="후보를 모델로 선별 (유료)")
    judge.add_argument("--work-dir", type=Path, required=True)
    judge.add_argument("--limit-usd", type=float, required=True, help="이번 실행의 비용 상한")
    judge.add_argument("--send", action="store_true", help="없으면 대상 수만 보고 보내지 않는다")
    return parser.parse_args(argv)


def report(result, changed):
    print(
        f"대상 {result['checked']:,}편 / 찾음 {result['matched']:,} / "
        f"못 찾음 {len(result['unmatched']):,}"
    )
    if result["unmatched"]:
        print("못 찾은 논문:", ", ".join(result["unmatched"]))
    for level, label in (("retracted", "철회"), ("concern", "확인 필요(우려·부분 철회)")):
        print(f"{label}: {len(result[level])}편")
        for paper_id, item in sorted(result[level].items()):
            print(" ", json.dumps({"paper_id": paper_id, **item}, ensure_ascii=False))
    if changed:
        print(
            f"반영: 논문 {changed['papers']}편 표시, 조각 {changed['chunks']:,}개와 "
            f"성분 연결 {changed['links']:,}건 삭제"
        )
        print("이 논문을 근거로 쓴 정리 카드가 있는지 확인하세요.")
    else:
        print("DB 는 바꾸지 않았습니다.")


def judge(args):
    """DB 를 쓰지 않는다."""
    if not args.send:
        print(f"보낼 후보 {len(screen.pending(args.work_dir)):,}편 (보내려면 --send)")
        return 0
    key = os.environ.get("OPENAI_API_KEY")
    if not key:
        print("OPENAI_API_KEY 가 필요합니다", file=sys.stderr)
        return PERSON
    try:
        summary = screen.run(args.work_dir, key, limit_usd=args.limit_usd)
    except retractions.Unavailable as error:
        print(f"FAILED - {error}", file=sys.stderr)
        return RETRY
    print(json.dumps(summary, ensure_ascii=False))
    return PERSON if summary.get("stopped_by_limit") else 0


def main(argv=None):
    args = arguments(argv)
    if args.command == "screen":
        return judge(args)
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
        try:
            if args.command == "collect":
                summary = collect.run(conn, args.queries, args.work_dir, since=args.since)
                print(json.dumps(summary, ensure_ascii=False))
                return 0
            result, changed = retractions.run(
                conn,
                check_only=args.check_only,
                limit=args.max,
                reason="scheduled" if args.scheduled else "manual",
                code_version=os.environ.get("FITCH_CODE_VERSION"),
            )
        except (retractions.Blocked, collect.Blocked) as error:
            print(f"BLOCKED - {error}", file=sys.stderr)
            return PERSON
        except retractions.Unavailable as error:
            print(f"FAILED - {error}", file=sys.stderr)
            return RETRY
        except Exception as error:  # DB 오류의 상세 문구에는 행의 값이 들어 있다
            print(f"FAILED - {type(error).__name__}", file=sys.stderr)
            return RETRY
    report(result, changed)
    return 0


if __name__ == "__main__":
    for stream in (sys.stdout, sys.stderr):
        stream.reconfigure(encoding="utf-8")
    raise SystemExit(main())
