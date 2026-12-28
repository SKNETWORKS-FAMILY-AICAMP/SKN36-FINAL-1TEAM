"""전처리 결과 → PostgreSQL → Neo4j(그래프·논문 조각·벡터)를 정해진 순서로 한 번에 실행한다.

  python -X utf8 run_pipeline.py --data-dir <데이터 폴더> --model-dir <모델 폴더> \
      --psql "<psql 명령>" [--schema <fitch_schema.sql>] [--from <단계>] [--to <단계>] [--dry-run]

--schema는 빈 DB에 표부터 만들 때만 쓴다(db_design/build_db_design.py가 만드는 SQL).

Neo4j 접속 정보: 환경변수 NEO4J_URI · NEO4J_USER · NEO4J_PASSWORD
DB를 읽거나 쓰는 실행이면 먼저 두 DB에 접속되고 PostgreSQL이 지금 설계와 같은지 확인한다.
한 단계라도 실패하면 거기서 멈춘다. DB를 바꾸는 단계는 파일 검사와 벡터 만들기가 모두 끝난 뒤에
시작하므로, 새 논문에 문제가 있으면 DB에는 이전 자료가 그대로 남는다.
전처리(01~28번)는 실행하지 않는다. 그 결과를 넣기만 한다.
"""

import argparse
import os
import shlex
import subprocess
import sys
import time
from dataclasses import dataclass

HERE = os.path.dirname(os.path.abspath(__file__))
NEO4J_ENV = ("NEO4J_URI", "NEO4J_USER", "NEO4J_PASSWORD")
EVIDENCE_FILE = ("Neo4j용", "evidence_neo4j.csv")


@dataclass(frozen=True)
class Step:
    name: str
    script: str
    note: str
    arguments: tuple[str, ...] = ()  # 이 실행에서 꼭 넘길 인자 이름
    optional: tuple[str, ...] = ()  # 값이 있을 때만 넘길 인자 이름
    writes_db: bool = False


STEPS = (
    Step("verify", "verify_outputs.py", "전처리 결과 검사"),
    Step("chunks", "30_rag_chunks.py", "논문을 조각으로 나누기"),
    Step("check", "check_rag_chunks.py", "조각을 원문과 다시 견주기"),
    Step("embed", "embed_chunks.py", "새 조각의 벡터 만들기", ("model-dir",)),
    Step("postgres", "load_postgres.py", "PostgreSQL 적재", ("psql",), ("schema",), True),
    Step("radar", "load_radar.py", "피치 레이더 시연용 목업 적재", ("psql",), (), True),
    Step("graph", "load_neo4j.py", "Neo4j 그래프 적재", ("psql", "evidence"), (), True),
    Step("vectors", "load_neo4j_chunks.py", "Neo4j에 조각과 벡터 넣기", (), (), True),
)
NAMES = [step.name for step in STEPS]
CHECK = Step("databases", "check_databases.py", "두 DB 접속과 구조 확인", ("psql",), ("schema",))


def pick_steps(first: str, last: str) -> tuple[Step, ...]:
    start, end = NAMES.index(first), NAMES.index(last)
    if start > end:
        raise SystemExit(f"--from({first})이 --to({last})보다 뒤에 있습니다")
    return STEPS[start : end + 1]


def needs_neo4j(steps: tuple[Step, ...]) -> bool:
    return any(step.name in ("graph", "vectors") for step in steps)


def missing_settings(steps: tuple[Step, ...], values: dict[str, str | None]) -> list[str]:
    """몇 시간 뒤에 멈추지 않도록, 필요한 값이 있는지 시작 전에 모두 본다"""
    needed = dict.fromkeys(name for step in steps for name in step.arguments)
    missing = [f"--{name}" for name in needed if not values.get(name)]
    if needs_neo4j(steps):
        missing += [name for name in NEO4J_ENV if not os.environ.get(name)]
    return missing


def command(step: Step, values: dict[str, str | None]) -> list[str]:
    parts = [sys.executable, "-X", "utf8", os.path.join(HERE, step.script)]
    parts += ["--data-dir", values["data-dir"], "--out-dir", values["out-dir"]]
    for name in step.arguments:
        parts += [f"--{name}", values[name]]
    for name in step.optional:
        if values.get(name):
            parts += [f"--{name}", values[name]]
    return parts


def run(parts: list[str], name: str) -> None:
    if subprocess.run(parts, check=False).returncode:
        raise SystemExit(f"\n{name} 단계에서 멈췄습니다. 위 내용을 고친 뒤 다시 실행하세요")


def read_values(args: argparse.Namespace) -> dict[str, str | None]:
    data_dir = args.data_dir or os.environ.get("FITCH_DATA_DIR")
    if not data_dir:
        raise SystemExit("데이터 폴더를 지정하세요: --data-dir 또는 환경변수 FITCH_DATA_DIR")
    out_dir = args.out_dir or os.environ.get("FITCH_OUT_DIR")
    out_dir = out_dir or os.path.join(data_dir, "전처리데이터")
    return {
        "data-dir": data_dir,
        "out-dir": out_dir,
        "model-dir": args.model_dir,
        "psql": args.psql,
        "schema": args.schema,
        "evidence": os.path.join(out_dir, *EVIDENCE_FILE),
    }


def main() -> None:
    parser = argparse.ArgumentParser()
    for name in ("--data-dir", "--out-dir", "--model-dir", "--psql", "--schema"):
        parser.add_argument(name)
    parser.add_argument("--from", dest="first", choices=NAMES, default=NAMES[0])
    parser.add_argument("--to", dest="last", choices=NAMES, default=NAMES[-1])
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args()
    values = read_values(args)
    steps = pick_steps(args.first, args.last)
    missing = missing_settings(steps, values)
    if missing:
        raise SystemExit(f"빠진 설정: {', '.join(missing)}")
    if args.schema and "postgres" not in [step.name for step in steps]:
        raise SystemExit("--schema는 postgres 단계가 있을 때만 씁니다")
    if any("psql" in step.arguments for step in steps):
        parts = command(CHECK, values) + (["--neo4j"] if needs_neo4j(steps) else [])
        print(f"[시작 전] {CHECK.note}", flush=True)
        if args.dry_run:
            print(shlex.join(parts))
        else:
            run(parts, CHECK.name)
    for number, step in enumerate(steps, 1):
        mark = " [DB를 바꿈]" if step.writes_db else ""
        print(f"\n[{number}/{len(steps)}] {step.name}: {step.note}{mark}", flush=True)
        parts = command(step, values)
        if args.dry_run:
            print(shlex.join(parts))
            continue
        started = time.monotonic()
        run(parts, step.name)
        print(f"끝남 · {time.monotonic() - started:.0f}초", flush=True)
    print("\n모든 단계가 끝났습니다")


if __name__ == "__main__":
    main()
