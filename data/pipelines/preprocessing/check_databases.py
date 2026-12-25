"""적재를 시작하기 전 확인. DB는 바꾸지 않는다

  python -X utf8 check_databases.py [--psql "<psql 명령>"] [--schema <fitch_schema.sql>] [--neo4j]
  --schema : 빈 DB를 이 SQL로 새로 만들 예정이면 지정. 표가 하나도 없어야 통과한다
  --neo4j  : 환경변수 NEO4J_*로 Neo4j에 접속되는지도 본다

PostgreSQL이 지금 설계(db_design/schema_spec.py)와 같은 구조인지 본다. 적재하는 표만 본다.
칸이 없거나, 설계에서 뺀 칸이 남아 있거나, 형식이 다르면 멈춘다.
"""

import json
import os
import re
import shlex
import subprocess
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from _common import _TABLES, DB_COLS, _arg, require
from load_neo4j import connection
from load_postgres import LOAD
from load_radar import TABLES as RADAR_TABLES

TABLES = tuple(dict.fromkeys([table for _, table in LOAD] + list(RADAR_TABLES)))
READ_SQL = """
SELECT coalesce(json_object_agg(name, cols), '{}') FROM (
  SELECT c.relname AS name, json_object_agg(a.attname, format_type(a.atttypid, a.atttypmod)) AS cols
  FROM pg_class c JOIN pg_attribute a ON a.attrelid = c.oid
  WHERE c.relnamespace = 'public'::regnamespace AND c.relkind = 'r'
    AND a.attnum > 0 AND NOT a.attisdropped
  GROUP BY c.relname) t;
"""
# 설계에 적은 형식 → PostgreSQL이 돌려주는 이름
SAME_TYPES = (
    (r"^VARCHAR", "character varying"),
    (r"^CHAR(?=\()", "character"),
    (r"^SERIAL$", "integer"),
    (r"^BIGSERIAL$", "bigint"),
    (r"^INT$", "integer"),
    (r"^TIMESTAMP$", "timestamp without time zone"),
)


def design_type(text: str) -> str:
    for pattern, name in SAME_TYPES:
        text = re.sub(pattern, name, text)
    return text.lower()


def design_columns() -> dict[str, dict[str, str]]:
    return {
        table: {c[0]: design_type(c[1]) for c in _TABLES[table] if c[0] in DB_COLS[table]}
        for table in TABLES
    }


def differences(design: dict, actual: dict) -> list[str]:
    """설계와 다른 곳을 사람이 읽는 문장으로"""
    found = []
    for table, cols in design.items():
        if table not in actual:
            found.append(f"{table}: 표가 없음")
            continue
        have = actual[table]
        found += [f"{table}.{name}: 칸이 없음" for name in cols if name not in have]
        found += [f"{table}.{name}: 설계에 없는 칸" for name in have if name not in cols]
        found += [
            f"{table}.{name}: 형식이 다름(설계 {cols[name]}, DB {have[name]})"
            for name in cols
            if name in have and cols[name] != have[name]
        ]
    return found


def read_columns(psql: list[str]) -> dict[str, dict[str, str]]:
    command = [*psql, "-X", "-q", "-At", "-v", "ON_ERROR_STOP=1", "-c", READ_SQL]
    done = subprocess.run(command, capture_output=True, encoding="utf-8", check=False)
    if done.returncode:
        raise SystemExit(f"PostgreSQL을 읽지 못했습니다:\n{done.stderr}")
    return json.loads(done.stdout)


def check_neo4j() -> None:
    from neo4j import GraphDatabase  # 테스트는 이 패키지 없이 돈다

    uri, auth = connection()
    with GraphDatabase.driver(uri, auth=auth) as driver:
        driver.verify_connectivity()
    print("Neo4j 접속됨")


def main() -> None:
    if "--neo4j" in sys.argv:
        check_neo4j()
    actual = read_columns(shlex.split(_arg("--psql") or "psql"))
    if _arg("--schema"):
        require(not actual, f"--schema는 빈 DB에만 씁니다. 이미 있는 표: {sorted(actual)[:5]}")
        print("빈 DB · 적재할 때 새 설계로 표를 만듦")
        return
    found = differences(design_columns(), actual)
    shown = "\n  ".join(found[:20])
    require(
        not found,
        f"DB가 지금 설계와 다름({len(found)}곳). 새 DB를 만들고 --schema를 붙여 다시 실행하세요"
        f"\n  {shown}",
    )
    print(f"표 {len(TABLES)}개가 설계와 같음")


if __name__ == "__main__":
    main()
