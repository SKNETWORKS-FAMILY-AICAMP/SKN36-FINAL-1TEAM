"""DB 입력 검사·해시·단위 변환·예측 묶음 테스트. DB 없이 가짜 행으로 돈다."""

import csv
import hashlib
import json
import sys
import types
from contextlib import contextmanager
from datetime import UTC, date, datetime
from decimal import Decimal

import pytest

from export_forecast import db_input as di
from export_forecast import db_read as dbr
from export_forecast import forecast_batch as fb
from export_forecast import run_db_forecast as rdf
from export_forecast.data import COUNTRIES

ISO2 = {
    "IDN": "ID", "USA": "US", "THA": "TH", "PHL": "PH", "MYS": "MY", "GBR": "GB", "VNM": "VN",
    "MEX": "MX", "SGP": "SG", "JPN": "JP", "DEU": "DE", "FRA": "FR", "ITA": "IT", "ESP": "ES",
}  # fmt: skip
MARKETS = {v: k for k, v in ISO2.items()}
MONTHS = ("2026-09", "2026-10", "2026-11")
BASE = "2026-11"
BATCH_ID = "123e4567-e89b-42d3-a456-426614174000"
SECRET = "host=10.1.2.3 password=hunter2"


def usd_of(iso3: str, month: str) -> int:
    """가짜 달러 정수: 천 달러 단위로 떨어지는 값."""
    i = COUNTRIES.index(iso3)
    return (1_000 * (i + 1) + 10 * MONTHS.index(month)) * 1_000


def raw_rows(months=MONTHS, countries=COUNTRIES, **override) -> list[dict]:
    rows = []
    for c in countries:
        for m in months:
            r = {
                "reporter_country_code": "KR",
                "partner_country_code": ISO2[c],
                "iso3": c,
                "hs_code": "3304991000",
                "trade_month": date(int(m[:4]), int(m[5:]), 1),
                "export_usd": Decimal(usd_of(c, m)) if m in MONTHS else Decimal(1_000_000),
                "load_run_id": 1,
                "source_file_id": 4,
            }
            r.update(override)
            rows.append(r)
    return rows


# ---- 해시 ----


def test_contract_example_hash():
    rows = di.parse_rows(
        [
            {
                "reporter_country_code": "KR",
                "partner_country_code": "US",
                "iso3": "USA",
                "hs_code": "3304991000",
                "trade_month": "2026-11-01",
                "export_usd": 135245000,
                "load_run_id": 1,
                "source_file_id": 4,
            },
            {
                "reporter_country_code": "KR",
                "partner_country_code": "JP",
                "iso3": "JPN",
                "hs_code": "3304991000",
                "trade_month": "2026-11-01",
                "export_usd": "36418000",
                "load_run_id": 1,
                "source_file_id": 4,
            },
        ]  # fmt: skip
    )
    text = di.input_text(rows)
    assert text == (
        "reporter_country_code,partner_country_code,hs_code,trade_month,export_usd\n"
        "KR,JP,3304991000,2026-11,36418000\n"
        "KR,US,3304991000,2026-11,135245000\n"
    )
    assert di.input_sha256(text) == (
        "3b93f99e77aff6e68fc861978c4f006e06befe38c10601f64cb7fda7ed7da7ff"
    )


def test_hash_ignores_row_order_and_load_run_id():
    a = di.parse_rows(raw_rows())
    b = di.parse_rows(list(reversed(raw_rows(load_run_id=7))))
    assert di.input_sha256(di.input_text(a)) == di.input_sha256(di.input_text(b))


def test_hash_text_format():
    text = di.input_text(di.parse_rows(raw_rows()))
    data = text.encode("utf-8")
    assert not data.startswith(b"\xef\xbb\xbf")
    assert b"\r" not in data and data.endswith(b"\n") and not data.endswith(b"\n\n")
    assert '"' not in text and "." not in text
    assert len(text.splitlines()) == 1 + 42


# ---- 행 읽기 ----


@pytest.mark.parametrize(
    "field,value",
    [
        ("export_usd", 1075000.0),  # float
        ("export_usd", "1075000.5"),  # 소수
        ("export_usd", 0),
        ("export_usd", -5),
        ("export_usd", "NaN"),
        ("export_usd", "abc"),
        ("trade_month", "2026-11-15"),
        ("trade_month", date(2026, 11, 2)),
        ("trade_month", "2026-11"),
        ("trade_month", "2026-13-01"),  # 없는 달
        ("trade_month", "2026-1-01"),
        ("trade_month", datetime(2026, 11, 1, 0, 0)),  # 시각 포함
        ("iso3", ""),
        ("iso3", "US"),
        ("partner_country_code", "us"),
        ("partner_country_code", "U1"),
        ("reporter_country_code", "KOR"),
        ("hs_code", "33049910"),
        ("load_run_id", None),
        ("load_run_id", Decimal("1.9")),  # int()가 1로 바꾸면 안 된다
        ("load_run_id", 1.0),
        ("load_run_id", True),
        ("load_run_id", 0),
        ("load_run_id", "1.9"),
        ("source_file_id", "-1"),
        ("source_file_id", Decimal("4.5")),
    ],
)
def test_parse_rejects(field, value):
    rows = raw_rows()
    rows[0][field] = value
    with pytest.raises(di.DbInputError):
        di.parse_rows(rows)


def test_parse_accepts_date_string_and_int():
    rows = raw_rows()
    rows[0]["trade_month"] = "2026-09-01"
    rows[0]["export_usd"] = 1075000
    rows[0]["load_run_id"] = Decimal("2")
    rows[0]["source_file_id"] = "3"
    parsed = di.parse_rows(rows)
    assert parsed[0].trade_month == "2026-09"
    assert parsed[0].export_usd == Decimal(1075000)
    assert (parsed[0].load_run_id, parsed[0].source_file_id) == (2, 3)


# ---- 계약 검사 ----


def test_validate_ok_returns_base():
    assert di.validate(di.parse_rows(raw_rows()), MARKETS) == BASE


def test_validate_rejects_missing_row():
    with pytest.raises(di.DbInputError, match="행 수"):
        di.validate(di.parse_rows(raw_rows()[:-1]), MARKETS)


def test_validate_rejects_extra_row():
    rows = raw_rows() + raw_rows(months=("2026-08",), countries=("USA",))
    with pytest.raises(di.DbInputError):
        di.validate(di.parse_rows(rows), MARKETS)


def test_validate_rejects_missing_country():
    rows = raw_rows(countries=COUNTRIES[:-1])
    with pytest.raises(di.DbInputError):
        di.validate(di.parse_rows(rows), MARKETS)


def test_validate_rejects_duplicate():
    rows = raw_rows()
    rows[1] = dict(rows[0])
    with pytest.raises(di.DbInputError, match="중복"):
        di.validate(di.parse_rows(rows), MARKETS)


def test_partial_latest_month_stops_without_falling_back():
    """최신 달이 일부 국가에만 있으면 멈춘다. 이전 달로 물러나지 않는다."""
    rows = [r for r in raw_rows() if not (r["iso3"] == "ESP" and r["trade_month"].month == 11)]
    rows += raw_rows(months=("2026-08",), countries=("ESP",))
    with pytest.raises(di.DbInputError, match="같은 3개월"):
        di.validate(di.parse_rows(rows), MARKETS)


def test_validate_rejects_non_consecutive_months():
    rows = [r for r in raw_rows() if not (r["iso3"] == "USA" and r["trade_month"].month == 10)]
    rows += raw_rows(months=("2026-07",), countries=("USA",))
    with pytest.raises(di.DbInputError):
        di.validate(di.parse_rows(rows), MARKETS)


def test_validate_rejects_wrong_reporter_or_hs():
    for override in ({"reporter_country_code": "JP"}, {"hs_code": "3304990000"}):
        rows = raw_rows()
        rows[0].update(override)
        with pytest.raises(di.DbInputError, match="작성국"):
            di.validate(di.parse_rows(rows), MARKETS)


def test_validate_rejects_market_mismatch():
    with pytest.raises(di.DbInputError, match="14개국"):
        di.validate(di.parse_rows(raw_rows()), {**MARKETS, "KR": "KOR"})
    swapped = {**MARKETS, "US": "JPN", "JP": "USA"}
    with pytest.raises(di.DbInputError, match="대응"):
        di.validate(di.parse_rows(raw_rows()), swapped)
    dup = {k: v for k, v in MARKETS.items() if k != "ES"} | {"ES": "USA"}
    with pytest.raises(di.DbInputError, match="겹칩니다"):
        di.validate(di.parse_rows(raw_rows()), dup)


# ---- 적재 실행 ----


def test_check_load_runs():
    rows = di.parse_rows(raw_rows())
    di.check_load_runs(rows, 1, {1})
    mixed = di.parse_rows(raw_rows()[:21] + raw_rows(load_run_id=2)[21:])
    di.check_load_runs(mixed, 2, {1, 2})  # 섞이는 것은 정상
    with pytest.raises(di.DbInputError, match="없습니다"):
        di.check_load_runs(rows, None, set())
    with pytest.raises(di.DbInputError, match="아닌"):
        di.check_load_runs(mixed, 2, {1})
    with pytest.raises(di.DbInputError, match="양의 정수"):
        di.check_load_runs(rows, Decimal("1.5"), {1})


# ---- 단위 ----


def test_to_thousand_exact_no_rounding():
    rows = di.parse_rows(raw_rows())
    values = di.to_thousand_usd(rows)
    assert values[("USA", "2026-09")] == Decimal(usd_of("USA", "2026-09")) / 1000
    one = di.parse_rows(
        [{**raw_rows()[0], "export_usd": 1_075_000}, {**raw_rows()[1], "export_usd": 1_075_500}]
    )
    v = di.to_thousand_usd(one)
    assert v[("IDN", "2026-09")] == Decimal("1075")
    assert v[("IDN", "2026-10")] == Decimal("1075.5")


def test_ma3_contract_us_example():
    values = {
        ("USA", "2026-09"): Decimal(119_231_000) / 1000,
        ("USA", "2026-10"): Decimal(122_321_000) / 1000,
        ("USA", "2026-11"): Decimal(135_245_000) / 1000,
    }
    ma = fb.ma3_thousand(values, BASE, ["USA"])
    assert ma["USA"] == Decimal("125599.0")
    assert fb.to_usd(ma["USA"]) == Decimal(125_599_000)


@pytest.mark.parametrize(
    "month_values,expected",
    [
        (("0.15", "0.15", "0.15"), "0.2"),  # 짝수 반올림 경계
        (("0.25", "0.25", "0.25"), "0.2"),
        (("0.35", "0.35", "0.35"), "0.4"),
        (("1", "1", "2"), "1.3"),  # 1.333…
        (("1", "2", "2"), "1.7"),  # 1.666…
    ],
)
def test_ma3_rounding(month_values, expected):
    values = {("USA", m): Decimal(v) for m, v in zip(MONTHS, month_values, strict=True)}
    assert fb.ma3_thousand(values, BASE, ["USA"])["USA"] == Decimal(expected)


def test_to_usd_rejects():
    with pytest.raises(fb.BatchError, match="정수"):
        fb.to_usd(Decimal("1.2345"))
    with pytest.raises(fb.BatchError, match="범위"):
        fb.to_usd(Decimal(10) ** 16)
    with pytest.raises(fb.BatchError, match="범위"):
        fb.to_usd(Decimal("-1"))
    assert fb.to_usd(Decimal("999999999999999.9")) == Decimal("999999999999999900")


def test_factor_1000_mistake_is_caught_by_exact_value():
    """÷1000을 빼먹으면 정확한 기대값과 달라진다(범위로 거르지 않는다)."""
    rows = di.parse_rows(raw_rows())
    good = fb.ma3_thousand(di.to_thousand_usd(rows), BASE, COUNTRIES)
    wrong = fb.ma3_thousand({(r.iso3, r.trade_month): r.export_usd for r in rows}, BASE, COUNTRIES)
    assert good["IDN"] == Decimal("1010.0")
    assert wrong["IDN"] == Decimal("1010000.0") != good["IDN"]


# ---- 예측 묶음 ----


def make_batch():
    rows = di.parse_rows(raw_rows())
    ma = fb.ma3_thousand(di.to_thousand_usd(rows), BASE, COUNTRIES)
    created = datetime(2026, 12, 31, 9, 0, tzinfo=UTC)
    return fb.build_rows(ma, BASE, ISO2, 1, "a" * 64, created)


def test_build_rows_contract():
    batch = make_batch()
    fb.check_batch(batch, set(MARKETS))
    assert len(batch) == 42
    us = [r for r in batch if r["country_code"] == "US"]
    assert [r["period"] for r in us] == ["2026-12-01", "2027-01-01", "2027-02-01"]
    assert {r["value"] for r in us} == {Decimal(2_010_000)}  # 같은 기준월이면 1·2·3개월 같은 값
    assert all(r["lower_value"] is None and r["upper_value"] is None for r in batch)
    assert {r["unit"] for r in batch} == {"USD"}
    assert {r["model_version"] for r in batch} == {"moving_average_3"}
    assert len({r["created_at"] for r in batch}) == 1
    assert "forecast_run_id" not in batch[0]


@pytest.mark.parametrize(
    "tamper",
    [
        lambda b: b.pop(),
        lambda b: b[0].update(created_at="2026-12-31T10:00:00+00:00"),
        lambda b: b[0].update(period="2027-03-01"),
        lambda b: b[0].update(value=Decimal("1.5")),
        lambda b: b[0].update(lower_value=Decimal(1), upper_value=Decimal(2)),
        lambda b: b[0].update(model_version="moving_average_3_h1_o2026-11"),
        lambda b: b.append(dict(b[0])),
        # 생성 경로와 별개로 최종 검사가 막아야 하는 값 (R98)
        lambda b: b[0].update(value=Decimal("Infinity")),
        lambda b: b[0].update(value=Decimal("NaN")),
        lambda b: b[0].update(value=Decimal(10) ** 18),
        lambda b: b[0].update(value=Decimal(-1)),
        lambda b: b[0].update(value=5),  # Decimal이 아님
        lambda b: b[0].update(horizon=True),
        lambda b: b[0].update(period="2027-02-30"),
        lambda b: b[0].update(country_code="KR"),
        lambda b: b[0].pop("lower_value"),
        lambda b: [r.update(input_sha256="xyz") for r in b],
        lambda b: [r.update(input_sha256="A" * 64) for r in b],
        lambda b: [r.update(base_period="2026-11-15") for r in b],
        lambda b: [r.update(base_period="2026-13-01") for r in b],
        lambda b: [r.update(input_load_run_id=None) for r in b],
        lambda b: [r.update(input_load_run_id=0) for r in b],
        lambda b: [r.update(created_at=None) for r in b],
        lambda b: [r.update(created_at="2026-12-31T09:00:00") for r in b],  # 시간대 없음
        lambda b: [r.update(created_at="어제") for r in b],
    ],
)
def test_check_batch_rejects(tamper):
    batch = make_batch()
    tamper(batch)
    with pytest.raises(fb.BatchError):
        fb.check_batch(batch, set(MARKETS))


def test_period_crosses_year():
    assert fb.period_of("2026-12", 1) == "2027-01-01"
    assert fb.period_of("2026-11", 3) == "2027-02-01"


def test_planned_run_has_no_saved_fields():
    plan = fb.planned_run(**PLAN)
    assert plan["input_version"] == "a" * 64
    assert not {"status", "finished_at", "pipeline_run_id", "forecast_run_id"} & set(plan)


PLAN = dict(
    batch_id=BATCH_ID, attempt=1, run_reason="manual", input_count=42, planned_output_count=42,
    input_sha256="a" * 64, code_version="abc", log_uri="x.csv",
)  # fmt: skip


@pytest.mark.parametrize(
    "override",
    [
        {"run_reason": "later"},
        {"batch_id": "not-a-uuid"},
        {"batch_id": BATCH_ID.upper()},
        {"batch_id": None},
        {"attempt": 0},
        {"attempt": True},
        {"input_count": 0},
        {"planned_output_count": Decimal(42)},
        {"input_sha256": "xyz"},
    ],
)
def test_planned_run_rejects(override):
    with pytest.raises(fb.BatchError):
        fb.planned_run(**{**PLAN, **override})


# ---- 시험 실행(dry-run) ----


def write_snapshot(tmp_path, rows):
    trade = tmp_path / "trade.csv"
    with open(trade, "w", encoding="utf-8", newline="") as f:
        w = csv.DictWriter(f, fieldnames=list(rows[0]))
        w.writeheader()
        for r in rows:
            w.writerow({**r, "trade_month": f"{r['trade_month']:%Y-%m-%d}"})
    runs = tmp_path / "runs.csv"
    runs.write_text(
        "pipeline_run_id,dataset_code,stage,status\n1,customs,load,success\n", encoding="utf-8"
    )
    return trade, runs


def test_dry_run_end_to_end(tmp_path):
    older = raw_rows(months=("2026-06", "2026-07", "2026-08"))  # 계산에 안 쓰는 옛 달
    trade, runs = write_snapshot(tmp_path, older + raw_rows())
    out = tmp_path / "out"
    code = rdf.main(["--out", str(out), "--snapshot-trade", str(trade), "--snapshot-runs",
                     str(runs), "--batch-id", BATCH_ID])  # fmt: skip
    assert code == 0
    record = json.loads((out / "run_record.json").read_text(encoding="utf-8"))
    assert record["status"] == "dry_run_complete"
    assert record["dry_run"] is True and record["db_written"] is False
    assert record["planned_output_count"] == 42 and record["input_rows"] == 42
    digest = record["input_sha256"]
    data = (out / f"{digest}.csv").read_bytes()
    assert hashlib.sha256(data).hexdigest() == digest
    assert (out / f"{digest}.{BATCH_ID}.sources.csv").exists()
    assert isinstance(record["ma3_thousand_usd"]["USA"], str)  # Decimal은 문자열로
    plan = json.loads((out / "planned_run.json").read_text(encoding="utf-8"))
    assert plan["batch_id"] == BATCH_ID and "status" not in plan
    assert set(record["code_sha256"]) == set(rdf.CODE_FILES)
    for name, sha in record["code_sha256"].items():
        assert sha == hashlib.sha256((rdf.CODE_DIR / name).read_bytes()).hexdigest()
    with open(out / "forecast_rows.csv", encoding="utf-8") as f:
        assert len(list(csv.DictReader(f))) == 42
    with pytest.raises(FileExistsError):
        rdf.main(["--out", str(out), "--snapshot-trade", str(trade), "--snapshot-runs", str(runs)])


def test_dry_run_failure_is_recorded(tmp_path):
    trade, runs = write_snapshot(tmp_path, raw_rows()[:-1])
    out = tmp_path / "out"
    code = rdf.main(["--out", str(out), "--snapshot-trade", str(trade), "--snapshot-runs",
                     str(runs)])  # fmt: skip
    assert code == 1
    record = json.loads((out / "run_record.json").read_text(encoding="utf-8"))
    assert record["status"] == "failed" and "DbInputError" in record["error"]
    assert not (out / "forecast_rows.csv").exists()


@pytest.mark.parametrize(
    "extra",
    [
        ["--batch-id", "not-a-uuid"],
        ["--batch-id", BATCH_ID.upper()],
        ["--attempt", "0"],
    ],
)
def test_bad_cli_args_stop_before_making_folder(tmp_path, extra):
    trade, runs = write_snapshot(tmp_path, raw_rows())
    out = tmp_path / "out"
    with pytest.raises(SystemExit):
        rdf.main(["--out", str(out), "--snapshot-trade", str(trade), "--snapshot-runs",
                  str(runs), *extra])  # fmt: skip
    assert not out.exists()


def test_missing_snapshot_file_stops_before_making_folder(tmp_path):
    trade, _ = write_snapshot(tmp_path, raw_rows())
    out = tmp_path / "out"
    with pytest.raises(SystemExit):
        rdf.main(["--out", str(out), "--snapshot-trade", str(trade), "--snapshot-runs",
                  str(tmp_path / "없음.csv")])  # fmt: skip
    assert not out.exists()


# ---- DB 읽기 경로(가짜 연결, 실제 DB 접속 없음) ----


class FakeConn:
    """psycopg 연결 흉내. 설정·트랜잭션·조회 순서를 log에 남긴다."""

    def __init__(self, log, answers, fail_execute=False):
        self.log, self.answers, self.fail_execute = log, answers, fail_execute
        self.in_tx = False

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.log.append(("close",))
        return False

    @property
    def isolation_level(self):
        return None

    @isolation_level.setter
    def isolation_level(self, value):
        self.log.append(("isolation", value))

    @property
    def read_only(self):
        return None

    @read_only.setter
    def read_only(self, value):
        self.log.append(("read_only", value))

    @contextmanager
    def transaction(self):
        self.log.append(("begin",))
        self.in_tx = True
        try:
            yield
            self.log.append(("commit",))
        except BaseException:
            self.log.append(("rollback",))
            raise
        finally:
            self.in_tx = False

    def execute(self, sql, params=None):
        name = {dbr.SQL_INPUT: "input", dbr.SQL_LATEST_LOAD: "latest", dbr.SQL_MARKETS: "markets",
                dbr.SQL_SUCCESSFUL_RUNS: "runs"}[sql]  # fmt: skip
        self.log.append(("execute", name, id(self), self.in_tx, params))
        if self.fail_execute:
            raise RuntimeError(f"query failed: {SECRET}")
        rows = self.answers[name]
        return types.SimpleNamespace(fetchall=lambda: rows, fetchone=lambda: rows[0])


def db_answers(latest=1, successful=(1,)):
    return {
        "input": raw_rows(),
        "latest": [{"latest": latest}],
        "markets": [{"country_code": k, "iso3": v} for k, v in sorted(MARKETS.items())],
        "runs": [{"pipeline_run_id": i} for i in successful],
    }


def install_fake_psycopg(monkeypatch, answers=None, fail_execute=False, fail_connect=False):
    log, connects = [], []

    def connect(**kwargs):
        connects.append(kwargs)
        if fail_connect:
            raise RuntimeError(f"connection failed: {SECRET}")
        return FakeConn(log, answers or db_answers(), fail_execute)

    mod = types.ModuleType("psycopg")
    mod.connect = connect
    mod.IsolationLevel = types.SimpleNamespace(REPEATABLE_READ="REPEATABLE_READ")
    rows = types.ModuleType("psycopg.rows")
    rows.dict_row = "dict_row"
    mod.rows = rows
    monkeypatch.setitem(sys.modules, "psycopg", mod)
    monkeypatch.setitem(sys.modules, "psycopg.rows", rows)
    return log, connects


def test_read_snapshot_one_read_only_repeatable_read_transaction(monkeypatch):
    log, connects = install_fake_psycopg(monkeypatch)
    snap = dbr.read_snapshot()
    assert connects == [{"row_factory": "dict_row"}]
    first_query = next(i for i, e in enumerate(log) if e[0] == "execute")
    assert ("isolation", "REPEATABLE_READ") in log[:first_query]
    assert ("read_only", True) in log[:first_query]
    queries = [e for e in log if e[0] == "execute"]
    assert [q[1] for q in queries] == ["input", "latest", "markets", "runs"]
    assert len({q[2] for q in queries}) == 1  # 같은 연결
    assert all(q[3] for q in queries)  # 모두 트랜잭션 안
    assert log.count(("begin",)) == 1 and log.count(("commit",)) == 1
    assert queries[3][4] == ([1],)
    assert snap.source == "db" and snap.latest_load_run_id == 1
    assert snap.successful_load_run_ids == {1} and snap.markets == MARKETS
    assert len(snap.rows) == 42


def run_db_main(tmp_path):
    out = tmp_path / "out"
    code = rdf.main(["--out", str(out), "--batch-id", BATCH_ID])
    record = json.loads((out / "run_record.json").read_text(encoding="utf-8"))
    return code, record, out


def test_db_dry_run_end_to_end(monkeypatch, tmp_path):
    install_fake_psycopg(monkeypatch)
    code, record, out = run_db_main(tmp_path)
    assert code == 0 and record["status"] == "dry_run_complete"
    assert record["input_source"] == "db" and record["db_written"] is False
    assert (out / "forecast_rows.csv").exists()


@pytest.mark.parametrize(
    "answers,match",
    [
        (db_answers(latest=None, successful=()), "없습니다"),  # 성공한 적재 없음
        (db_answers(latest=2, successful=()), "아닌"),  # 행의 적재 번호가 성공 적재가 아님
    ],
)
def test_db_load_run_problems_are_recorded(monkeypatch, tmp_path, answers, match):
    install_fake_psycopg(monkeypatch, answers=answers)
    code, record, out = run_db_main(tmp_path)
    assert code == 1 and record["status"] == "failed"
    assert "DbInputError" in record["error"] and match in record["error"]
    assert not (out / "forecast_rows.csv").exists()


@pytest.mark.parametrize("kind", ["execute", "connect"])
def test_db_errors_do_not_leak_connection_info(monkeypatch, tmp_path, capsys, kind):
    log, _ = install_fake_psycopg(
        monkeypatch, fail_execute=kind == "execute", fail_connect=kind == "connect"
    )
    code, record, out = run_db_main(tmp_path)
    assert code == 1 and record["status"] == "failed"
    assert record["error"].startswith("RuntimeError")
    printed = capsys.readouterr()
    saved = (out / "run_record.json").read_text(encoding="utf-8")
    for text in (saved, printed.out, printed.err):
        assert "hunter2" not in text and "10.1.2.3" not in text
    if kind == "execute":
        assert ("rollback",) in log
