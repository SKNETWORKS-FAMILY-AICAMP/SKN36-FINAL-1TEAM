# 04(수출 실적) 테스트: 합성 관세청 자료로 빠진 달을 알리고 멈추는지 본다 (원본 데이터 없이)
import csv
import os
import subprocess
import sys

import pytest
from _common import CUSTOMS_PERIOD, EXPORT_HS, customs_file, month_list

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
NAMES = {"USA": "미국", "JPN": "일본"}
MONTHS = month_list(*CUSTOMS_PERIOD)
MIDDLE = "2025-02"
FULL = {(country, month): ("1200", "3.4") for country in NAMES for month in MONTHS}


def put(path, rows):
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "w", encoding="utf-8", newline="") as f:
        csv.writer(f).writerows(rows)


def run(tmp_path, values, last=""):
    """values: {(국가 코드, 월): (금액, 중량)}. 통합본과 연도별 파일도 같은 값으로 만든다"""
    customs = tmp_path / "원본데이터" / "관세청"
    head = ["기간", "국가", "수출금액_천달러", "수출중량_톤"]
    total = [[month, NAMES[c], usd, ton] for (c, month), (usd, ton) in values.items()]
    raw = [[*row, country, EXPORT_HS] for row, (country, _) in zip(total, values, strict=True)]
    put(customs / customs_file(EXPORT_HS, "14countries"), [[*head, "iso3", "HS코드"], *raw])
    put(customs / customs_file(EXPORT_HS, "all"), [head, *total])
    for year in {row[0][:4] for row in total}:
        rows = [row for row in total if row[0].startswith(year)]
        put(
            customs / f"customs_{EXPORT_HS}_{year}.csv",
            [["기간", "국가", "수출 금액", "수출 중량"], *rows],
        )
    put(
        tmp_path / "countries.csv",
        [["country_code", "is_market_target"], *([c, "true"] for c in NAMES)],
    )
    put(tmp_path / "sources.csv", [["source_id", "name", "file_path"], ["1", "관세청", ""]])
    script = os.path.join(HERE, "04_market_export.py")
    folders = ["--data-dir", str(tmp_path), "--out-dir", str(tmp_path)]
    done = subprocess.run(
        [sys.executable, "-X", "utf8", script, *folders],
        capture_output=True,
        text=True,
        encoding="utf-8",
        env={**os.environ, "FITCH_CUSTOMS_LAST": last},
    )
    return done, tmp_path / "market_export.csv"


def excluded_list(tmp_path):
    return (tmp_path / "_기록" / "market_export_제외목록.csv").read_text(encoding="utf-8-sig")


def without(*keys):
    return {key: value for key, value in FULL.items() if key not in keys}


def test_every_month_present_makes_two_rows_each(tmp_path):
    done, path = run(tmp_path, FULL)
    assert done.returncode == 0, done.stderr[-300:]
    with open(path, encoding="utf-8", newline="") as f:
        rows = list(csv.DictReader(f))
    assert len(rows) == len(FULL) * 2
    assert {row["period"] for row in rows} == set(MONTHS)


def test_values_of_2027_go_to_the_table_and_2028_stops(tmp_path):
    new = {
        (country, month): ("1300", "3.5") for country in NAMES for month in ("2026-12", "2027-01")
    }
    done, path = run(tmp_path, {**FULL, **new}, last="2027-01")
    assert done.returncode == 0, done.stderr[-300:]
    with open(path, encoding="utf-8", newline="") as f:
        assert max(row["period"] for row in csv.DictReader(f)) == "2027-01"
    late = {(country, "2028-01"): ("1", "1") for country in NAMES}
    done, _ = run(tmp_path, {**FULL, **new, **late}, last="2028-01")
    assert done.returncode != 0
    assert "기간 2023~2027 밖(2028-01)" in excluded_list(tmp_path)


@pytest.mark.parametrize("lost", [MONTHS[0], MIDDLE, MONTHS[-1]])
def test_stops_when_month_is_missing_in_every_country(tmp_path, lost):
    done, path = run(tmp_path, without(*((country, lost) for country in NAMES)))
    assert done.returncode != 0 and not path.exists()
    assert f"모든 국가에서 빠진 달: ['{lost}']" in done.stderr


def test_stops_when_month_is_missing_in_one_country(tmp_path):
    done, path = run(tmp_path, without(("JPN", MIDDLE)))
    assert done.returncode != 0 and not path.exists()
    assert f"일부 국가에서 빠진 (국가, 월): [('JPN', '{MIDDLE}')]" in done.stderr


@pytest.mark.parametrize("blank", [("", "3.4"), ("1200", "")])
def test_blank_amount_or_weight_counts_as_missing_and_keeps_reason(tmp_path, blank):
    done, path = run(tmp_path, {**FULL, ("JPN", MIDDLE): blank})
    assert done.returncode != 0 and not path.exists()
    assert f"('JPN', '{MIDDLE}')" in done.stderr
    assert "market_export_제외목록.csv" in done.stderr
    assert "값 없음(미확인)" in excluded_list(tmp_path)


def test_old_excluded_list_is_cleared_after_the_source_is_fixed(tmp_path):
    run(tmp_path, {**FULL, ("JPN", MIDDLE): ("", "3.4")})
    assert MIDDLE in excluded_list(tmp_path)
    done, _ = run(tmp_path, FULL)
    assert done.returncode == 0, done.stderr[-300:]
    assert excluded_list(tmp_path).splitlines() == ["기간,iso3,국가,사유"]


def test_source_with_only_a_header_reports_missing_months(tmp_path):
    done, path = run(tmp_path, {})
    assert done.returncode != 0 and not path.exists()
    assert "모든 국가에서 빠진 달" in done.stderr


def test_zero_is_a_value_not_a_missing_month(tmp_path):
    done, _ = run(tmp_path, {**FULL, ("JPN", MIDDLE): ("0", "0")})
    assert done.returncode == 0, done.stderr[-300:]
