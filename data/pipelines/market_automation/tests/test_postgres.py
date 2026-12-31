"""실제 스키마를 만든 로컬 시험 DB 에서 적재 계정(loader_app)으로 확인한다.

가짜 응답으로 만든 행은 시험이 끝나면 모두 되돌리거나 지운다.
"""

import datetime
import hashlib
import json
import os
import threading
import uuid
from collections import Counter
from pathlib import Path

import psycopg
import pytest

from data.pipelines.market_automation import runner, trade_changes
from data.pipelines.market_automation.tests.fakes import TEST_DB, business
from data.pipelines.market_loading import datasets, db, transforms

NOW = datetime.datetime(2027, 1, 20, 5, tzinfo=runner.store.KST)


@pytest.fixture
def code(conn):
    """이 시험만 쓰는 데이터 이름."""
    name = f"test_{uuid.uuid4().hex[:12]}"
    yield name
    conn.execute("DELETE FROM pipeline_run WHERE dataset_code = %s", (name,))


@pytest.fixture
def sandbox(conn):
    """업무 표를 비운 상태로 시작하고, 끝나면 전부 되돌린다."""
    with conn.transaction(force_rollback=True):
        for table in ("trade_monthly", "manufacturer_certification", "manufacturer_offer"):
            conn.execute(f"DELETE FROM {table}")
        conn.execute("DELETE FROM manufacturer_site")
        conn.execute("DELETE FROM manufacturer")
        yield conn


def options(api, tmp_path, **values):
    return runner.Options(tmp_path, **{"key": "SECRET", "now": NOW, "opener": api} | values)


def runs(conn, code):
    return conn.execute(
        "SELECT stage, status, attempt FROM pipeline_run WHERE dataset_code = %s "
        "ORDER BY pipeline_run_id",
        (code,),
    ).fetchall()


def nothing(cur, run_id):
    return 0, Counter()


def test_loader_account_is_not_an_administrator(conn):
    assert conn.execute(
        "SELECT rolsuper OR rolcreaterole FROM pg_roles WHERE rolname = current_user"
    ).fetchone() == (False,)


def test_collect_load_reload_and_revision(sandbox, api, tmp_path):
    first = runner.run("customs", options(api, tmp_path / "1"), sandbox)
    assert first["load"]["customs"]["inserted"] == 14 * 24
    file = sandbox.execute(
        "SELECT f.storage_uri, f.request_params->>'start', f.collected_at IS NOT NULL, r.stage "
        "FROM source_file f JOIN pipeline_run r ON r.pipeline_run_id = f.collect_run_id "
        "WHERE f.source_file_id = (SELECT max(source_file_id) FROM trade_monthly)"
    ).fetchone()
    assert file == (
        "raw/customs/20270120_202501-202612/customs_api_extract.csv",
        "2025-01",
        True,
        "collect",
    )
    api.usd += 1000  # 관세청이 값을 정정했다
    second = runner.run("customs", options(api, tmp_path / "2"), sandbox)
    counts = second["load"]["customs"]
    assert (counts["inserted"], counts["updated"]) == (0, 14 * 24)
    assert any(c["check"] == "정정된 값" and c["status"] == "WARNING" for c in second["checks"])
    api.usd *= 1000  # 단위가 바뀐 것처럼 보이는 값은 넣지 않는다
    with pytest.raises(runner.Blocked, match="급격한 변화"):
        runner.run("customs", options(api, tmp_path / "3"), sandbox)
    assert sandbox.execute("SELECT max(export_usd) FROM trade_monthly").fetchone()[0] == 1235567


def test_rounded_csv_never_replaces_api_values(sandbox, api, tmp_path):
    runner.run("customs", options(api, tmp_path), sandbox)
    exact = set(
        sandbox.execute(
            "SELECT reporter_country_code, partner_country_code, hs_code, trade_month::text "
            "FROM trade_monthly"
        ).fetchall()
    )
    key = next(iter(exact))
    names = ("reporter_country_code", "partner_country_code", "hs_code", "trade_month")
    old = dict(zip(names, key, strict=True)) | {"source_unit": "thousand_usd_tonne"}
    new_month = old | {"trade_month": "2020-01-01"}
    assert transforms.skip_rounded([old, new_month], exact) == [new_month]


def test_long_gap_is_filled_from_the_last_loaded_month(sandbox, api, tmp_path):
    early = options(api, tmp_path, start="2024-06", end="2024-08")
    runner.run("customs", early, sandbox)
    assert runner.months(sandbox, options(api, tmp_path), runner.CONFIG["customs"]) == (
        "2024-09",
        "2026-12",
    )


def test_manufacturers_shrinking_list_and_changed_addresses(sandbox, api, tmp_path):
    first = runner.run("manufacturers", options(api, tmp_path / "1"), sandbox)
    assert first["load"]["manufacturers"]["inserted"] == 150 + 150 + 3
    full = api.business
    api.business = full[:100]
    with pytest.raises(runner.Blocked, match="급격한 감소"):
        runner.run("manufacturers", options(api, tmp_path / "2"), sandbox)
    api.business = [business(i, FACTORY_ADDR="서울 중구") for i in range(1, 151)]
    with pytest.raises(runner.Blocked, match="주소 표기"):
        runner.run("manufacturers", options(api, tmp_path / "3"), sandbox)
    assert sandbox.execute("SELECT count(*) FROM manufacturer_site").fetchone()[0] == 150


def test_dry_run_and_validate_only_change_nothing(conn, api, tmp_path):
    def snapshot():
        tables = ("trade_monthly", "source_file", "data_source", "pipeline_run")
        return [conn.execute(f"SELECT count(*), max(ctid) FROM {t}").fetchone() for t in tables]

    before = snapshot()
    assert (
        runner.run("customs", options(api, tmp_path, dry_run=True, start="2026-12"), conn)["status"]
        == "DRY_RUN"
    )
    runner.run("customs", options(api, tmp_path, validate_only=True, start="2026-12"), conn)
    assert snapshot() == before


def test_failed_load_rolls_back_and_keeps_its_record(conn, code):
    def load(cur, run_id):
        db.register_source(cur, {"source_code": code, "name": "시험", "provider": "시험",
                                 "source_kind": "mock"})  # fmt: skip
        cur.execute("INSERT INTO product_type VALUES ('serum', '비밀값')")

    with pytest.raises(psycopg.errors.UniqueViolation):
        db.run_dataset(conn, code, "v1", load)
    assert runs(conn, code) == [("load", "failed", 1)]
    summary = conn.execute(
        "SELECT error_summary FROM pipeline_run WHERE dataset_code = %s", (code,)
    ).fetchone()[0]
    assert "UniqueViolation" in summary and "(serum)" not in summary
    assert not conn.execute("SELECT 1 FROM data_source WHERE source_code = %s", (code,)).fetchone()


@pytest.mark.parametrize(
    ("statement", "error"),
    [
        (
            "INSERT INTO trade_monthly (reporter_country_code, partner_country_code, hs_code, "
            "trade_month, export_usd, export_kg, import_usd, import_kg, source_unit, "
            "source_file_id, source_locator, load_run_id) VALUES "
            "('KR', 'US', '3304991000', '2020-01-01', -1, 0, 0, 0, 'usd_kg', -1, 'x', -1)",
            psycopg.errors.CheckViolation,
        ),
        (
            "INSERT INTO source_file (data_source_id, source_key, storage_uri) "
            "VALUES (-1, 'x', 'x')",
            psycopg.errors.ForeignKeyViolation,
        ),
    ],
)
def test_database_rules_stop_bad_rows(conn, statement, error):
    with pytest.raises(error), conn.transaction():
        conn.execute(statement)


def test_same_version_is_skipped_and_recorded(conn, code):
    assert db.run_dataset(conn, code, "v1", nothing) is not None
    assert db.run_dataset(conn, code, "v1", nothing) is None
    assert db.run_dataset(conn, code, "v2", nothing) is not None
    assert [status for _, status, _ in runs(conn, code)] == ["success", "skipped", "success"]


def test_deadlock_is_retried(conn, code, monkeypatch):
    monkeypatch.setattr(db.time, "sleep", lambda seconds: None)
    tries = []

    def load(cur, run_id):
        tries.append(run_id)
        if len(tries) < 3:
            raise psycopg.errors.DeadlockDetected("x")
        return 0, Counter()

    db.run_dataset(conn, code, "v1", load)
    assert runs(conn, code) == [
        ("load", "failed", 1),
        ("load", "failed", 2),
        ("load", "success", 3),
    ]


def test_second_run_of_the_same_dataset_is_refused(conn, code):
    with db.connect(os.environ[TEST_DB]) as other, db.dataset_lock(other, code):
        with pytest.raises(db.Busy):
            db.run_dataset(conn, code, "v1", nothing)
        db.run_dataset(conn, code + "_b", "v1", nothing)  # 다른 데이터는 막지 않는다
    conn.execute("DELETE FROM pipeline_run WHERE dataset_code = %s", (code + "_b",))
    assert db.run_dataset(conn, code, "v1", nothing) is not None


def test_killed_run_is_closed_by_the_next_one(conn, code):
    conn.execute(
        "INSERT INTO pipeline_run (batch_id, dataset_code, stage) VALUES (%s, %s, 'load')",
        (uuid.uuid4(), code),
    )
    db.run_dataset(conn, code, "v1", nothing)
    assert [status for _, status, _ in runs(conn, code)] == ["failed", "success"]


def test_lost_connection_leaves_no_rows(conn, code):
    def load(cur, run_id):
        cur.execute("UPDATE product_type SET name_ko = name_ko")
        cur.execute("SELECT pg_terminate_backend(pg_backend_pid())")

    with db.connect(os.environ[TEST_DB]) as other:
        with pytest.raises(psycopg.OperationalError):
            db.run_dataset(other, code, "v1", load)
    assert runs(conn, code) == [("load", "running", 1)]
    db.run_dataset(conn, code, "v1", nothing)
    assert runs(conn, code)[0] == ("load", "failed", 1)


def test_two_loads_share_the_common_tables(conn, code):
    """성분 적재처럼 다른 접속이 같은 공통 표에 동시에 쓰는 상황."""
    errors, gate = [], threading.Barrier(2)
    source = {"source_code": code, "name": "시험", "provider": "시험", "source_kind": "mock"}

    def work(number):
        def load(cur, run_id):
            gate.wait(10)
            source_id = db.register_source(cur, source)
            cur.execute(
                "INSERT INTO source_file (data_source_id, source_key, sha256, storage_uri) "
                "VALUES (%s, %s, %s, 'x')",
                (source_id, f"{code}_{number}", str(number) * 64),
            )
            return 1, Counter(inserted=1)

        try:
            with db.connect(os.environ[TEST_DB]) as own:
                db.run_dataset(own, f"{code}_{number}", "v1", load)
        except Exception as error:
            errors.append(error)

    threads = [threading.Thread(target=work, args=(n,)) for n in (1, 2)]
    [t.start() for t in threads]
    [t.join(60) for t in threads]
    files = conn.execute(
        "SELECT count(*), count(DISTINCT data_source_id) FROM source_file WHERE source_key LIKE %s",
        (code + "%",),
    ).fetchone()
    conn.execute("DELETE FROM source_file WHERE source_key LIKE %s", (code + "%",))
    conn.execute("DELETE FROM data_source WHERE source_code = %s", (code,))
    conn.execute("DELETE FROM pipeline_run WHERE dataset_code LIKE %s", (code + "%",))
    assert errors == [] and files == (2, 1)


def test_empty_value_does_not_erase_a_known_one(sandbox):
    run_id = sandbox.execute(
        "INSERT INTO pipeline_run (batch_id, dataset_code, stage) VALUES (%s, 'x', 'load') "
        "RETURNING pipeline_run_id",
        (uuid.uuid4(),),
    ).fetchone()[0]
    with sandbox.cursor() as cur:
        source = datasets.register_source(cur, "manufacturer_review")
        cur.execute(
            "INSERT INTO source_file (data_source_id, source_key, storage_uri) "
            "VALUES (%s, 'x', 'x') RETURNING source_file_id",
            (source,),
        )
        row = {
            "listed_company_name": "시험",
            "checked_on": "2026-12-01",
            "product_type_codes": ["serum"],
            "moq_min": 100,
            "evidence_url": "https://example.com",
            "source_file_id": cur.fetchone()[0],
            "source_locator": "1",
            "load_run_id": run_id,
        }
        key, fill = ["listed_company_name", "checked_on"], ("product_type_codes",)
        datasets.upsert(cur, "manufacturer_offer", [row], key, fill=fill)
        empty = row | {"product_type_codes": None}
        assert not datasets.upsert(cur, "manufacturer_offer", [empty], key, fill=fill).total()
        changed = datasets.upsert(
            cur, "manufacturer_offer", [empty | {"moq_min": 200}], key, fill=fill
        )
        assert changed == Counter(updated=1)
        cur.execute("SELECT product_type_codes, moq_min FROM manufacturer_offer")
        assert cur.fetchone() == (["serum"], 200)


# --- ML 입력 계약(T-07): docs/architecture/integrated-erd/23-export-forecast-contract.md ---
CONTRACT = Path(__file__).parents[4] / "docs/architecture/integrated-erd"
CONTRACT = (CONTRACT / "23-export-forecast-contract.md").read_text(encoding="utf-8")
INPUT_SQL, RUN_SQL = CONTRACT.split("```sql")[1].split("```")[0].strip().rstrip(";").split(";")


def contract_hash(rows):
    """계약의 직렬화 규칙을 확인하는 시험용 코드. 실제 해시는 ML 모듈이 만든다."""
    lines = ["reporter_country_code,partner_country_code,hs_code,trade_month,export_usd"]
    for reporter, partner, hs_code, month, usd in rows:
        assert usd == int(usd)
        lines.append(f"{reporter},{partner},{hs_code},{month:%Y-%m},{int(usd)}")
    return hashlib.sha256("".join(line + "\n" for line in lines).encode()).hexdigest()


def forecast_input(conn):
    """ML 이 계약의 SQL 로 읽는 것: 42행의 해시, 행의 실행 번호들, input_load_run_id."""
    rows = conn.execute(INPUT_SQL).fetchall()
    assert len(rows) == 42 and all(r[4] > 0 for r in rows)
    return (
        contract_hash(r[:5] for r in rows),
        {r[5] for r in rows},
        conn.execute(RUN_SQL).fetchone()[0],
    )


def customs(conn, api, path, **values):
    return runner.run("customs", options(api, path, **values), conn)["load"]["customs"]


def test_contract_hash_example():
    day = datetime.date(2026, 11, 1)
    rows = [("KR", "JP", "3304991000", day, 36418000), ("KR", "US", "3304991000", day, 135245000)]
    assert contract_hash(rows) in CONTRACT


def test_new_month_correction_and_no_change_are_told_apart(sandbox, api, tmp_path):
    api.last_month = "2026-11"
    first = customs(sandbox, api, tmp_path / "1")
    digest, rows, latest = forecast_input(sandbox)
    assert first["ml_input"]["base_month"] == "2026-11" and first["ml_input"]["ready"]
    assert rows == {first["load_run_id"]} and latest == first["load_run_id"]

    api.last_month = "2026-12"  # 새 달
    second = customs(sandbox, api, tmp_path / "2")
    assert (second["new"], second["revised"], second["unchanged"]) == (14, 0, 14 * 23)
    assert second["previous_base_month"] == "2026-11"
    assert second["ml_input"]["base_month"] == "2026-12"
    assert second["ml_input"]["events"] == ["new_month"]
    new_digest, rows, latest = forecast_input(sandbox)
    assert new_digest != digest and latest == second["load_run_id"]
    assert rows == {first["load_run_id"], second["load_run_id"]}

    api.revised = {("US", "2026-10"): 999}  # 최근 3개월의 정정
    third = customs(sandbox, api, tmp_path / "3")
    assert (third["new"], third["revised"], third["updated"]) == (0, 1, 1)
    assert third["revised_rows"] == ["US 2026-10"]
    assert third["ml_input"]["events"] == ["correction"]
    corrected, rows, latest = forecast_input(sandbox)
    assert corrected != new_digest and third["load_run_id"] in rows

    api.revised[("JP", "2025-03")] = 5  # ML 이 쓰지 않는 옛 달의 정정
    fourth = customs(sandbox, api, tmp_path / "4")
    assert fourth["revised"] == 1 and not fourth["ml_input"]["changed"]
    assert forecast_input(sandbox) == (corrected, rows, fourth["load_run_id"])

    same = customs(sandbox, api, tmp_path / "5")  # 같은 응답
    assert same["status"] == "SKIPPED" and "load_run_id" not in same
    assert same["unchanged"] == 14 * 24 and not same["ml_input"]["changed"]
    assert same["input_load_run_id"] == fourth["load_run_id"]

    shorter = customs(sandbox, api, tmp_path / "6", start="2026-10")  # 기간만 다른 같은 값
    assert shorter["status"] == "SUCCESS" and shorter["updated"] == shorter["inserted"] == 0
    assert forecast_input(sandbox) == (corrected, rows, shorter["load_run_id"])


def test_run_record_points_to_the_report_and_the_source(sandbox, api, tmp_path):
    result = customs(sandbox, api, tmp_path)
    status, started, finished, uri = sandbox.execute(
        "SELECT status, started_at, finished_at, log_uri FROM pipeline_run "
        "WHERE pipeline_run_id = %s",
        (result["load_run_id"],),
    ).fetchone()
    assert status == "success" and finished >= started
    report = json.loads((tmp_path / uri).read_text(encoding="utf-8"))
    assert report["load"]["customs"]["load_run_id"] == result["load_run_id"]
    assert report["source"]["request"]["start"] == "2025-01"
    file = report["source"]["files"]["customs_api_extract.csv"]
    found = sandbox.execute("SELECT DISTINCT f.sha256 FROM trade_monthly JOIN source_file f "
                            "USING (source_file_id)").fetchall()  # fmt: skip
    assert found == [(file["sha256"],)]


def test_failed_runs_are_never_offered_to_the_forecast(sandbox, api, tmp_path, monkeypatch):
    good = customs(sandbox, api, tmp_path / "1")["load_run_id"]
    before = forecast_input(sandbox)

    api.skip = {("MX", "2026-12")}  # 한 나라가 빠짐
    with pytest.raises(runner.Blocked, match="완전성"):
        customs(sandbox, api, tmp_path / "2")
    api.skip, api.last_month = set(), "2026-11"  # 있던 달이 사라짐
    with pytest.raises(runner.Blocked, match="기존 달 유지"):
        customs(sandbox, api, tmp_path / "3")
    api.last_month = "2026-12"
    api.failures = [TimeoutError()] * 10  # API 장애
    with pytest.raises(runner.CollectError):
        customs(sandbox, api, tmp_path / "4")

    api.failures, api.usd, real = [], api.usd + 1, db.finish

    def broken(conn, run):
        """값은 썼는데 성공 기록에서 실패한 경우."""
        if run.status == "success" and "loaded_count" in run.values:
            raise RuntimeError("시험")
        real(conn, run)

    monkeypatch.setattr(db, "finish", broken)
    with pytest.raises(RuntimeError):
        customs(sandbox, api, tmp_path / "5")
    assert forecast_input(sandbox) == before
    assert trade_changes.input_load_run_id(sandbox) == good


def test_dry_run_shows_changes_without_a_run_number(sandbox, api, tmp_path):
    result = customs(sandbox, api, tmp_path, dry_run=True)
    assert result["new"] == 14 * 24 and "load_run_id" not in result
    assert "input_load_run_id" not in result


@pytest.mark.skipif(
    "FITCH_PREPROCESSING_TEST_RUN" not in os.environ, reason="실제 전처리 결과 없음"
)
def test_real_csv_result_gives_the_contract_hash(sandbox, tmp_path):
    """2026-12-31 에 적재한 CSV 결과. 계약 문서의 실제 해시와 같아야 한다."""
    root = os.environ["FITCH_PREPROCESSING_TEST_RUN"]
    runner.run("customs", runner.Options(tmp_path, data_root=root, now=NOW), sandbox)
    assert forecast_input(sandbox)[0] in CONTRACT
