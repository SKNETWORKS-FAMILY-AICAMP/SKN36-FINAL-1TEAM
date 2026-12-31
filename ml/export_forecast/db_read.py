"""dev2 공용 DB에서 MA3 입력을 읽는다(읽기 전용). 쓰기는 하지 않는다.

- 계약의 조회 두 개(입력 42행, 최신 성공 관세청 적재 번호)와 판매 대상 국가, 행별 적재 실행 확인을
  REPEATABLE READ READ ONLY 트랜잭션 하나에서 실행한다. 읽는 중에 적재가 바뀌어도 한 시점의 값이다.
- 접속 정보는 libpq 환경변수(PGHOST, PGPORT, PGDATABASE, PGUSER, PGPASSWORD)로만 받는다.
  코드·기록·오류 메시지에 비밀번호나 접속 주소를 남기지 않는다.
- psycopg는 dev2의 backend 의존성 그룹에 있다: uv run --group backend ...
"""

from dataclasses import dataclass
from datetime import UTC, datetime

from export_forecast.db_input import positive_int

# 계약 SQL에 국가 세 글자 코드(c.iso3)만 더했다. iso3는 해시에 넣지 않는다.
SQL_INPUT = """
SELECT t.reporter_country_code, t.partner_country_code, c.iso3, t.hs_code, t.trade_month,
       t.export_usd, t.load_run_id, t.source_file_id
FROM trade_monthly t
JOIN country c ON c.country_code = t.partner_country_code AND c.is_sales_market
WHERE t.reporter_country_code = 'KR' AND t.hs_code = '3304991000'
  AND t.trade_month > (SELECT max(trade_month) - interval '3 months' FROM trade_monthly
                       WHERE reporter_country_code = 'KR' AND hs_code = '3304991000')
ORDER BY 1, 2, 4, 5
"""
SQL_LATEST_LOAD = """
SELECT max(pipeline_run_id) AS latest FROM pipeline_run
WHERE dataset_code = 'customs' AND stage = 'load' AND status = 'success'
"""
SQL_MARKETS = "SELECT country_code, iso3 FROM country WHERE is_sales_market ORDER BY country_code"
SQL_SUCCESSFUL_RUNS = """
SELECT pipeline_run_id FROM pipeline_run
WHERE dataset_code = 'customs' AND stage = 'load' AND status = 'success'
  AND pipeline_run_id = ANY(%s)
"""


@dataclass(frozen=True)
class Snapshot:
    rows: list[dict]
    markets: dict[str, str]  # 두 글자 → 세 글자
    latest_load_run_id: int | None
    successful_load_run_ids: set[int]
    read_at: str
    source: str  # "db" 또는 스냅샷 파일 설명


def read_snapshot() -> Snapshot:
    """공용 DB에서 한 시점의 입력을 읽는다."""
    import psycopg  # 지연 import: 테스트·오프라인 실행에는 필요 없다
    from psycopg import IsolationLevel
    from psycopg.rows import dict_row

    with psycopg.connect(row_factory=dict_row) as conn:
        conn.isolation_level = IsolationLevel.REPEATABLE_READ
        conn.read_only = True
        with conn.transaction():
            rows = conn.execute(SQL_INPUT).fetchall()
            latest = conn.execute(SQL_LATEST_LOAD).fetchone()["latest"]
            markets = {
                r["country_code"].strip(): r["iso3"].strip()
                for r in conn.execute(SQL_MARKETS).fetchall()
            }
            ids = sorted({positive_int(r["load_run_id"], "load_run_id") for r in rows})
            ok = {
                positive_int(r["pipeline_run_id"], "pipeline_run_id")
                for r in conn.execute(SQL_SUCCESSFUL_RUNS, (ids,)).fetchall()
            }
            read_at = datetime.now(UTC).isoformat()
    return Snapshot(
        rows=[dict(r) for r in rows],
        markets=markets,
        latest_load_run_id=None if latest is None else positive_int(latest, "최신 적재 번호"),
        successful_load_run_ids=ok,
        read_at=read_at,
        source="db",
    )
