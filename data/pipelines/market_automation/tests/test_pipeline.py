"""DB 없이 수집부터 검증까지."""

import datetime
import json
import shutil

import pytest

from data.pipelines.market_automation import __main__ as cli
from data.pipelines.market_automation import runner, trade_changes, validate
from data.pipelines.market_automation.tests.fakes import business

NOW = datetime.datetime(2027, 1, 20, 5, tzinfo=runner.store.KST)


def options(api, tmp_path, **values):
    base = {"key": "SECRET", "now": NOW, "opener": api, "validate_only": True}
    return runner.Options(tmp_path, **base | values)


def failed(report):
    return {c["check"] for c in report.of(validate.BLOCKED)}


def test_customs_api_values_stay_in_dollars_and_kg(api, tmp_path):
    result = runner.run("customs", options(api, tmp_path))
    assert result["status"] == "VALIDATED"
    assert result["preprocess"] == {
        "input": 14 * (24 + 2),
        "duplicates": 0,
        "excluded": 14 * 2,  # 응답마다 총계 행
        "review": 0,
        "clean": 14 * 24,
    }
    path = tmp_path / result["output"] / "datasets" / "trade_monthly_staging.jsonl"
    row = json.loads(path.read_text(encoding="utf-8").splitlines()[0])
    assert (row["export_amount_usd"], row["source_amount_unit"]) == ("1234567", "USD")


def test_unpublished_month_is_not_an_error_but_a_hole_is(api, tmp_path):
    api.last_month = "2026-11"
    assert runner.run("customs", options(api, tmp_path / "a"))["status"] == "VALIDATED"
    api.skip = {("MX", "2026-10")}
    with pytest.raises(runner.Blocked, match="MX 2026-10"):
        runner.run("customs", options(api, tmp_path / "b"))


def test_customs_rows_with_another_hs_code_are_blocked(api, tmp_path):
    """물어본 품목이 아닌 행만 오면 맞추지 않고 멈춘다."""
    normal = api.customs
    api.customs = lambda query: normal(query).replace(b"<hsCd>3304991000<", b"<hsCd>330499<")
    with pytest.raises(runner.Blocked, match="정상 행이 없습니다"):
        runner.run("customs", options(api, tmp_path))


def test_window_covers_last_january_when_february_closes_the_year(api, tmp_path):
    """연간 확정치는 다음 해 2월 중순에 나온다."""
    february = datetime.datetime(2027, 2, 18, 5, tzinfo=runner.store.KST)
    start, end = runner.months(None, options(api, tmp_path, now=february), runner.CONFIG["customs"])
    assert start <= "2026-01" and end == "2027-01"
    runner.run("customs", options(api, tmp_path))
    assert len(api.calls) == 28


def test_missing_start_of_the_period_is_blocked(api, tmp_path):
    api.skip = {(c, "2025-01") for c in validate.MARKETS}
    with pytest.raises(runner.Blocked, match="받은 기간"):
        runner.run("customs", options(api, tmp_path))


def test_refresh_calls_the_api_again_on_the_same_day(api, tmp_path):
    runner.run("customs", options(api, tmp_path))
    calls = len(api.calls)
    runner.run("customs", options(api, tmp_path, refresh=True))
    assert len(api.calls) == calls * 2


def test_dollar_fractions_are_blocked_and_zero_exports_are_noted(api, tmp_path):
    api.revised = {("US", "2026-12"): "1234.5"}
    with pytest.raises(runner.Blocked, match="달러 정수"):
        runner.run("customs", options(api, tmp_path / "a"))
    api.revised = {("US", "2026-12"): 0}
    result = runner.run("customs", options(api, tmp_path / "b"))
    assert "ML 입력" in {c["check"] for c in result["checks"] if c["status"] == "WARNING"}


def test_every_failure_leaves_a_report(api, tmp_path):
    api.skip = {("MX", "2026-10")}
    with pytest.raises(runner.Blocked):
        runner.run("customs", options(api, tmp_path / "a"))
    api.customs = lambda query: b"<html>"
    with pytest.raises(runner.CollectError):
        runner.run("customs", options(api, tmp_path / "b"))
    found = {}
    for name in "ab":
        text = next((tmp_path / name / "reports").iterdir()).read_text(encoding="utf-8")
        found[name] = json.loads(text)["status"]
        assert "SECRET" not in text
    assert found == {"a": "BLOCKED", "b": "FAILED"}


def trade_rows(usd=1_000_000, months=("2026-09", "2026-10", "2026-11"), unit="usd_kg"):
    return {(c, m): (usd, 100, 10, 1, unit, 7) for c in validate.MARKETS for m in months}


@pytest.mark.parametrize(
    ("key", "value", "counts", "events"),
    [
        (("US", "2026-12"), (5, 1, 1, 1, "usd_kg", 8), (1, 0, 0), ["new_month"]),
        (("US", "2026-10"), (999, 100, 10, 1, "usd_kg", 8), (0, 1, 0), ["correction"]),
        # 수입만 바뀌면 ML 입력은 그대로다
        (("US", "2026-10"), (1_000_000, 100, 99, 1, "usd_kg", 8), (0, 1, 0), []),
        # 3개월보다 오래된 달
        (("US", "2026-08"), (999, 100, 10, 1, "usd_kg", 8), (0, 1, 0), []),
    ],
)
def test_changes_that_matter_to_the_forecast(key, value, counts, events):
    before = trade_rows(months=("2026-08", "2026-09", "2026-10", "2026-11"))
    found = trade_changes.summarize(before, before | {key: value}, 56)
    assert (found["new"], found["revised"], found["precision"]) == counts
    assert found["unchanged"] == 56 - 1
    assert found["ml_input"]["events"] == events
    assert found["ml_input"]["changed"] is bool(events)


def test_exact_api_value_of_a_rounded_csv_value_is_not_a_correction():
    before = trade_rows(unit=trade_changes.ROUNDED)
    exact = (1_000_400, 130, 10, 1, "usd_kg", 8)
    found = trade_changes.summarize(before, before | {("US", "2026-11"): exact}, 42)
    assert (found["revised"], found["precision"]) == (0, 1)
    assert found["ml_input"]["events"] == ["precision"]  # 입력 해시는 달라진다
    far = (1_000_501, 130, 10, 1, "usd_kg", 8)
    found = trade_changes.summarize(before, before | {("US", "2026-11"): far}, 42)
    assert found["ml_input"]["events"] == ["correction"]


def test_same_day_run_reuses_the_collected_files(api, tmp_path):
    runner.run("customs", options(api, tmp_path))
    calls = len(api.calls)
    again = runner.run("customs", options(api, tmp_path))
    assert len(api.calls) == calls and again["collect"]["calls"] == 0


def test_interrupted_collection_continues(api, tmp_path):
    broken = api.customs

    def stop_at_mx(query):
        if query["cntyCd"] == "MX":
            raise TimeoutError
        return broken(query)

    api.customs = stop_at_mx
    with pytest.raises(runner.CollectError):
        runner.run("customs", options(api, tmp_path))
    api.customs, before = broken, len(api.calls)
    runner.run("customs", options(api, tmp_path))
    assert len(api.calls) - before < 28


def test_raw_folder_can_be_processed_again_without_the_api(api, tmp_path):
    first = runner.run("manufacturers", options(api, tmp_path))
    calls = len(api.calls)
    again = options(api, tmp_path, inputs=[first["collect"]["folder"]], key=None)
    assert runner.run("manufacturers", again)["status"] == "VALIDATED"
    assert len(api.calls) == calls
    with pytest.raises(runner.Blocked, match="manufacturers 원본"):
        runner.run("customs", again)


def test_gmp_without_business_number_does_not_stop_registrations(api, tmp_path):
    api.gmp = [{k: v for k, v in row.items() if k != "BIZRNO"} for row in api.gmp]
    result = runner.run("manufacturers", options(api, tmp_path))
    assert result["preprocess"]["review"] == 3
    assert "GMP 인증" in {c["check"] for c in result["checks"] if c["status"] == "WARNING"}


def test_full_street_address_is_blocked(api, tmp_path):
    api.business = [business(1, FACTORY_ADDR="서울특별시 중구 " + "가" * 80)]
    with pytest.raises(runner.Blocked, match="주소 형식"):
        runner.run("manufacturers", options(api, tmp_path))


def test_files_are_required_for_manual_datasets(api, tmp_path):
    with pytest.raises(runner.Blocked, match="자동 수집 대상이 아닙니다"):
        runner.run("fastmoss", options(api, tmp_path))


def test_changed_result_file_is_blocked(api, tmp_path):
    result = runner.run("customs", options(api, tmp_path / "w"))
    copy = tmp_path / "copy"
    shutil.copytree(result["output"], copy)
    path = copy / "datasets" / "trade_monthly_staging.jsonl"
    path.write_text(path.read_text(encoding="utf-8").replace("1234567", "9"), encoding="utf-8")
    inputs = ["datasets/trade_monthly_staging.jsonl"]
    report = validate.validate("customs", copy, inputs, runner.CONFIG["customs"], today=NOW.date())
    assert failed(report) == {"결과 파일 무변경"}


def test_folder_without_records_is_blocked(tmp_path):
    report = validate.validate("customs", tmp_path, ["datasets/x.jsonl"], {})
    assert failed(report) == {"입력 파일", "전처리 기록"}


class Folder(validate.Data):
    def __init__(self, root, **tables):
        super().__init__(root)
        self.tables = tables

    def rows(self, name):
        return self.tables.get(name.split("/")[-1].removesuffix(".jsonl"), [])


def product(**values):
    return {
        "platform": "TikTok Shop",
        "product_id": "1",
        "country": "US",
        "product_type": "serum",
    } | values


def month(**values):
    return {
        "product_id": "1",
        "country": "US",
        "snapshot_key": "2026-12",
        "period_candidate": "2026-12",
        "currency": "USD",
    } | values


def check(name, folder):
    report = validate.Report()
    validate.CHECKS[name](report, folder, runner.CONFIG[name], None, NOW.date())
    return failed(report)


def test_product_rules(tmp_path):
    def result(products, months):
        tables = {"product_master_staging": products, "fastmoss_products_staging": months}
        return check("fastmoss", Folder(tmp_path, **tables))

    assert result([product()], [month()]) == set()
    assert result([product(country="KR")], [month()]) == {"국가 범위"}
    assert result([product(product_type="cleanser")], [month()]) == {"제품 유형 범위"}
    assert result([product()], [month(), month(product_id="2", currency="EUR")]) == {"통화"}
    assert result([product()], [month(period_candidate=None)]) == {"관측 월"}
    assert result([product(), product()], [month()]) == {"고유 키"}


def test_market_size_needs_unit_evidence(tmp_path):
    place = {"source_id": "a", "source_row": 1, "source_column": 2}
    rows = [{"country": "US", "year": 2024, **place}]
    assert check("market_size", Folder(tmp_path, market_size_staging=rows)) == {"단위 근거"}


def test_official_event_needs_a_source(tmp_path):
    event = {
        "event_key": "x",
        "country": "US",
        "platform": "ALL",
        "year": 2026,
        "occurrence_no": 1,
        "start": "2026-11-02",
        "end": "2026-11-01",
        "state": "OFFICIAL_RANGE_PAST",
        "official_source_url": None,
        "checked_at": None,
    }
    found = check("marketing_calendar", Folder(tmp_path, marketing_event_occurrences=[event]))
    assert found == {"날짜 순서", "공식 출처"}


def test_cli_exit_codes(monkeypatch, tmp_path, capsys):
    monkeypatch.delenv("DATABASE_URL", raising=False)
    monkeypatch.delenv("DATA_GO_KR_SERVICE_KEY", raising=False)
    base = ["run", "--dataset", "customs", "--work-dir", str(tmp_path)]
    assert cli.main(base) == cli.PERSON  # DB 주소 없음
    assert cli.main([*base, "--validate-only"]) == cli.PERSON  # 인증키 없음
    assert "DATA_GO_KR_SERVICE_KEY" in capsys.readouterr().err
    with pytest.raises(SystemExit):
        cli.main([*base, "--from", "2026-13"])
