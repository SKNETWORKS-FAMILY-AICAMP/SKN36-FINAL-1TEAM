import csv
import json

import pandas as pd
import pytest

from export_forecast import to_db_csv as db
from export_forecast.data import COUNTRIES, FIRST_MONTH, LAST_MONTH

CREATED = "2026-12-19T11:42:10.176277+00:00"


def _rows(method: str) -> list[dict[str, str]]:
    rows = []
    for c in COUNTRIES:
        for m in pd.period_range(FIRST_MONTH, LAST_MONTH, freq="M"):
            rows.append(dict(zip(db.SOURCE_COLUMNS, [
                c, str(m), "0", "1075.0", "", "", "", "천달러", "actual", "2026-11", CREATED,
            ], strict=True)))  # fmt: skip
        for h in (1, 2, 3):
            rows.append(dict(zip(db.SOURCE_COLUMNS, [
                c, str(LAST_MONTH + h), str(h), "", "6040.0", "4604.3", "8728.30", "천달러",
                f"{method}_h{h}_o2026-11", "2026-11", CREATED,
            ], strict=True)))  # fmt: skip
    return rows


def _write(path, rows, bom=True):
    with path.open("w", encoding="utf-8-sig" if bom else "utf-8", newline="") as file:
        writer = csv.DictWriter(file, fieldnames=db.SOURCE_COLUMNS)
        writer.writeheader()
        writer.writerows(rows)


def _jobs(tmp_path, ma3_rows=None, half_rows=None, half_method="seas_half"):
    a, b = tmp_path / "ma3.csv", tmp_path / "half.csv"
    _write(a, ma3_rows or _rows("moving_average_3"))
    _write(b, half_rows or _rows("seas_half"))
    return (
        db.Job(a, "forecast_ma3_o2026-11.csv", "moving_average_3", "공식"),
        db.Job(b, "forecast_seas_half_o2026-11.csv", half_method, "실험안"),
    )


def test_convert_writes_two_files_without_changing_values(tmp_path):
    out = tmp_path / "tl07_db"
    manifest = db.write(db.build(_jobs(tmp_path)), out)

    raw = (out / "forecast_ma3_o2026-11.csv").read_bytes()
    assert not raw.startswith(b"\xef\xbb\xbf")  # BOM 없음
    with (out / "forecast_ma3_o2026-11.csv").open(encoding="utf-8", newline="") as file:
        rows = list(csv.DictReader(file))
    assert list(rows[0]) == db.OUTPUT_COLUMNS
    assert len(rows) == 14 * 47 + 14 * 3
    assert {r["unit"] for r in rows} == {"usd_k"}
    forecast = [r for r in rows if r["horizon"] != "0"]
    assert forecast[0]["value"] == "6040.0" and forecast[0]["upper_value"] == "8728.30"  # 원문
    assert {r["created_at"] for r in rows} == {CREATED}

    saved = json.loads((out / "manifest.json").read_text(encoding="utf-8"))
    assert saved == manifest
    info = saved["files"]["forecast_seas_half_o2026-11.csv"]
    assert info["forecast_rows"] == 42 and info["actual_rows"] == 658
    assert info["model_versions"] == [f"seas_half_h{h}_o2026-11" for h in (1, 2, 3)]


def test_refuses_existing_output(tmp_path):
    out = tmp_path / "tl07_db"
    out.mkdir()
    with pytest.raises(FileExistsError):
        db.write(db.build(_jobs(tmp_path)), out)
    with pytest.raises(SystemExit):
        db.main(["--out", str(out)])


@pytest.mark.parametrize(
    ("change", "message"),
    [
        (lambda rows: rows.pop(), "예측 행이"),
        (lambda rows: rows.pop(0), "실적 행이"),
        (lambda rows: rows[-1].update(pred="NaN"), "유한한 숫자"),
        (lambda rows: rows[-1].update(pred="abc"), "숫자가 아닙니다"),
        (lambda rows: rows[-1].update(pred_low="9999"), "lower ≤ value"),
        (lambda rows: rows[-1].update(pred_high=""), "비었습니다"),
        (lambda rows: rows[0].update(pred="1.0"), "실적 행에 예측"),
        (lambda rows: rows[-1].update(actual="1.0"), "예측 행에 실적"),
        (lambda rows: rows[-1].update(base_period="2026-10"), "base_period"),
        (lambda rows: rows[-1].update(month="2027-03"), "예측 행이"),
        (lambda rows: rows[-1].update(model_version="other_h3_o2026-11"), "model_version"),
        (lambda rows: rows[-1].update(unit="달러"), "unit"),
    ],
)
def test_check_rejects_bad_rows_and_writes_nothing(tmp_path, change, message):
    half = _rows("seas_half")
    change(half)
    jobs = _jobs(tmp_path, half_rows=half)
    with pytest.raises(ValueError, match=message):
        db.build(jobs)


def test_rejects_overlapping_model_versions(tmp_path):
    jobs = _jobs(tmp_path, half_rows=_rows("moving_average_3"), half_method="moving_average_3")
    with pytest.raises(ValueError, match="겹칩니다"):
        db.build(jobs)


def test_rejects_unexpected_columns(tmp_path):
    path = tmp_path / "bad.csv"
    path.write_text("country,month\nDEU,2026-12\n", encoding="utf-8")
    with pytest.raises(ValueError, match="열이 예상과"):
        db.read_rows(path)


def test_check_detects_changed_cells():
    source = _rows("seas_half")
    output = db.convert(source)
    output[5]["value"] = "1.0"
    assert any("원본과 다릅니다" in p for p in db.check(source, output, "seas_half"))
