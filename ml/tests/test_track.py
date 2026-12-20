import json

import numpy as np
import pandas as pd
import pytest

from export_forecast import track
from export_forecast.data import COUNTRIES, DEFAULT_COLUMNS, load_checked


def _series(last: str) -> pd.DataFrame:
    rng = np.random.default_rng(7)
    months = pd.period_range("2023-01", "2027-03", freq="M")
    rows = []
    for i, country in enumerate(COUNTRIES):
        for t, month in enumerate(months):
            season = 0.1 * np.sin(2 * np.pi * month.month / 12)
            value = 1_000 * (i + 1) * np.exp(0.02 * t + season + rng.normal(0, 0.05))
            rows.append((country, month, round(value, 1)))
    data = pd.DataFrame(rows, columns=["country", "month", "value"])
    return data[data["month"] <= pd.Period(last, freq="M")]


def _write(path, data: pd.DataFrame):
    pd.DataFrame(
        {
            DEFAULT_COLUMNS["country"]: data["country"],
            DEFAULT_COLUMNS["month"]: data["month"].astype(str),
            DEFAULT_COLUMNS["value"]: data["value"],
        }
    ).to_csv(path, index=False, encoding="utf-8-sig")
    return path


FIRST = pd.Period("2023-01", freq="M")


def test_load_checked_uses_last_month_with_all_14_countries(tmp_path):
    data = _series("2026-12")
    partial = data[~((data["month"] == pd.Period("2026-12", "M")) & (data["country"] == "ESP"))]
    loaded = load_checked(_write(tmp_path / "d.csv", partial), DEFAULT_COLUMNS, FIRST, None)
    assert loaded["month"].max() == pd.Period("2026-11", "M")
    assert len(loaded) == 14 * 47


def test_make_forecasts_registry_and_intervals():
    out = track.make_forecasts(_series("2026-11"))
    assert len(out) == 14 * 9
    assert set(out.loc[out["model"] == "ridge_a1", "horizon"]) == {1}
    assert set(out.loc[out["model"] == "theta", "horizon"]) == {2, 3}
    has_band = out["model"].isin(track.INTERVALS)
    assert out.loc[has_band, "pred_low"].lt(out.loc[has_band, "pred"]).all()
    assert out.loc[~has_band, "pred_low"].isna().all()
    ma3 = out[out["model"] == track.BASELINE].pivot(
        index="country", columns="horizon", values="pred"
    )
    np.testing.assert_allclose(ma3[1], ma3[3])  # MA3는 세 기간 값이 같다


def test_compare_saved_detects_difference(tmp_path):
    out = track.make_forecasts(_series("2026-11"))
    out.to_csv(tmp_path / "same.csv", index=False)
    assert track.compare_saved(out, tmp_path / "same.csv")["same"]
    out.assign(pred=out["pred"] * 1.001).to_csv(tmp_path / "diff.csv", index=False)
    assert not track.compare_saved(out, tmp_path / "diff.csv")["same"]


def test_freeze_is_write_once_and_rules_are_fixed(tmp_path):
    out = tmp_path / "tracking"
    data = _write(tmp_path / "d.csv", _series("2026-11"))
    folder = track.freeze(data, out, FIRST, [])
    meta = json.loads((folder / "meta.json").read_text(encoding="utf-8"))
    assert meta["origin_month"] == "2026-11" and meta["source_sha256"]
    assert (folder / "actuals_snapshot.csv").exists()
    with pytest.raises(SystemExit):  # 같은 기준월 다시 동결 거부
        track.freeze(data, out, FIRST, [])
    (out / "rules.json").write_text("{}", encoding="utf-8")
    with pytest.raises(SystemExit):  # 규칙이 바뀌면 거부
        track.ensure_rules(out)


def test_score_counts_distinct_target_months_and_keeps_first_seen(tmp_path):
    out = tmp_path / "tracking"
    for last in ("2026-11", "2026-12", "2027-01"):
        track.freeze(_write(tmp_path / f"d{last}.csv", _series(last)), out, FIRST, [])
    latest = _series("2027-02").copy()
    fix = (latest["country"] == "USA") & (latest["month"] == pd.Period("2026-12", "M"))
    latest.loc[fix, "value"] *= 1.5  # 관세청 정정
    data = _write(tmp_path / "latest.csv", latest)

    folder = track.score(data, out, FIRST)
    summary = json.loads((folder / "summary.json").read_text(encoding="utf-8"))
    evidence = {(e["model"], e["horizon"]): e for e in summary["evidence_first_seen"]}
    assert evidence[("seas_half", 1)]["target_months"] == 3
    assert "보류" not in evidence[("seas_half", 1)]["status"]
    assert evidence[("seas_half", 2)]["target_months"] == 2
    assert evidence[("theta", 3)]["status"].startswith("판정 보류")
    assert summary["revised_values"] >= 1

    first = pd.read_csv(folder / "metrics_first_seen.csv")
    last = pd.read_csv(folder / "metrics_latest.csv")
    key = (first["model"] == "moving_average_3") & (first["horizon"] == 1)
    assert first.loc[key, "wape"].iloc[0] != last.loc[key, "wape"].iloc[0]

    again = json.loads((track.score(data, out, FIRST) / "summary.json").read_text("utf-8"))
    counts = {(e["model"], e["horizon"]): e["target_months"] for e in again["evidence_latest"]}
    assert counts[("seas_half", 1)] == 3  # 다시 채점해도 목표월은 늘지 않는다


def test_addendum_v2_freezes_hybrid_separately(tmp_path):
    out = tmp_path / "tracking"
    for last in ("2026-11", "2026-12", "2027-01"):
        data = _write(tmp_path / f"d{last}.csv", _series(last))
        track.freeze(data, out, FIRST, [])
        folder = track.freeze(data, out, FIRST, [], version="v2")
    assert folder.name == "o2027-01_v2" and (out / "rules_v2.json").exists()
    assert (out / "rules.json").exists()  # v1 규칙 파일은 그대로
    hybrid = pd.read_csv(folder / "forecasts.csv")
    assert len(hybrid) == 14 * 2 and set(hybrid["horizon"]) == {1, 3}
    v1 = pd.read_csv(out / "o2027-01" / "forecasts.csv")
    ma3 = v1[(v1["model"] == "moving_average_3") & (v1["horizon"] == 1)].set_index("country")
    rest = hybrid[(hybrid["horizon"] == 1) & (hybrid["country"] != "USA")].set_index("country")
    np.testing.assert_allclose(rest["pred"], ma3.loc[rest.index, "pred"])

    data = _write(tmp_path / "latest.csv", _series("2027-02"))
    summary = json.loads((track.score(data, out, FIRST) / "summary.json").read_text("utf-8"))
    evidence = {(e["model"], e["horizon"]): e for e in summary["evidence_first_seen"]}
    assert evidence[("hybrid_usa_cma", 1)]["rule"] == "개선 기준"
    assert evidence[("hybrid_usa_cma", 3)]["status"].startswith("판정 보류")


def test_compare_saved_requires_all_rows(tmp_path):
    out = track.make_forecasts(_series("2026-11"))
    out.iloc[:-5].to_csv(tmp_path / "partial.csv", index=False)  # 일부 행만 저장된 파일
    check = track.compare_saved(out, tmp_path / "partial.csv")
    assert not check["same"] and check["matched_rows"] < check["expected_rows"]


def test_score_stops_when_frozen_file_changed(tmp_path):
    out = tmp_path / "tracking"
    data = _write(tmp_path / "d.csv", _series("2026-11"))
    folder = track.freeze(data, out, FIRST, [])
    path = folder / "forecasts.csv"
    path.write_bytes(path.read_bytes().replace(b"2026-12", b"2026-12", 1) + b"\n")
    with pytest.raises(SystemExit):
        track.score(data, out, FIRST)


def test_seal_legacy_folder_without_manifest(tmp_path):
    out = tmp_path / "tracking"
    data = _write(tmp_path / "d.csv", _series("2026-11"))
    folder = track.freeze(data, out, FIRST, [])
    (folder / "manifest.json").unlink()
    with pytest.raises(SystemExit):  # manifest 없으면 채점 거부
        track.score(data, out, FIRST)
    with pytest.raises(SystemExit):  # 새 형식 폴더는 다시 봉인하지 않는다
        track.seal(out)
    meta = json.loads((folder / "meta.json").read_text(encoding="utf-8"))
    legacy = {k: v for k, v in meta.items() if k != "snapshot_sha256"}  # 옛 형식 흉내
    (folder / "meta.json").write_text(json.dumps(legacy, ensure_ascii=False), encoding="utf-8")
    assert track.seal(out) == [folder.name]
    track.score(data, out, FIRST)


def test_revision_found_against_first_seen_without_new_freeze(tmp_path):
    out = tmp_path / "tracking"
    track.freeze(_write(tmp_path / "d11.csv", _series("2026-11")), out, FIRST, [])
    track.score(_write(tmp_path / "d12.csv", _series("2026-12")), out, FIRST)  # 12월 처음 확인
    revised = _series("2026-12").copy()
    fix = (revised["country"] == "JPN") & (revised["month"] == pd.Period("2026-12", "M"))
    revised.loc[fix, "value"] += 0.1  # 작은 정정도 잡아야 한다
    folder = track.score(_write(tmp_path / "r12.csv", revised), out, FIRST)
    changed = pd.read_csv(folder / "revisions.csv", dtype={"month": str})
    hit = changed[(changed["country"] == "JPN") & (changed["month"] == "2026-12")]
    assert (hit["compared_with"] == "first_seen").any()


def test_late_forecast_is_excluded(tmp_path):
    out = tmp_path / "tracking"
    d11 = _write(tmp_path / "d11.csv", _series("2026-11"))
    track.freeze(d11, out, FIRST, [])
    track.score(_write(tmp_path / "d12.csv", _series("2026-12")), out, FIRST)  # 12월 실적 확인
    track.freeze(d11, out, FIRST, [], version="v2")  # 실적을 본 뒤에 만든 예측
    folder = track.score(_write(tmp_path / "d12b.csv", _series("2026-12")), out, FIRST)
    summary = json.loads((folder / "summary.json").read_text("utf-8"))
    hybrid = {e["horizon"]: e for e in summary["evidence_first_seen"]
              if e["model"] == "hybrid_usa_cma"}  # fmt: skip
    assert hybrid[1]["late_excluded"] == 1 and hybrid[1]["target_months"] == 0
    ma3 = pd.read_csv(folder / "metrics_first_seen.csv")
    assert ma3.loc[(ma3["model"] == "moving_average_3") & (ma3["horizon"] == 1),
                   "target_months"].iloc[0] == 1  # fmt: skip


def test_input_mismatch_is_not_scored(tmp_path):
    out = tmp_path / "tracking"
    base = _series("2026-11")
    track.freeze(_write(tmp_path / "a.csv", base), out, FIRST, [])
    other = base.copy()
    other.loc[other["month"] == pd.Period("2024-01", "M"), "value"] *= 1.1  # 다른 입력 자료
    track.freeze(_write(tmp_path / "b.csv", other), out, FIRST, [], version="v2")
    folder = track.score(_write(tmp_path / "c.csv", _series("2026-12")), out, FIRST)
    summary = json.loads((folder / "summary.json").read_text("utf-8"))
    hybrid = {e["horizon"]: e for e in summary["evidence_first_seen"]
              if e["model"] == "hybrid_usa_cma"}  # fmt: skip
    assert hybrid[1]["input_mismatch"] == 1 and hybrid[1]["target_months"] == 0


def test_snapshot_change_is_caught_even_with_new_manifest(tmp_path):
    out = tmp_path / "tracking"
    data = _write(tmp_path / "d.csv", _series("2026-11"))
    folder = track.freeze(data, out, FIRST, [])
    snap = folder / "actuals_snapshot.csv"
    snap.write_bytes(snap.read_bytes() + b"USA,2026-12,1.0\n")
    (folder / "manifest.json").unlink()
    track._write_manifest(folder, "변조 흉내")  # manifest를 새로 써도
    with pytest.raises(SystemExit):  # meta의 스냅샷 해시로 잡는다
        track.score(data, out, FIRST)


def test_compare_saved_rejects_duplicated_keys(tmp_path):
    out = track.make_forecasts(_series("2026-11"))
    bad = pd.concat([out.iloc[1:], out.iloc[[1]]])  # 한 행 빠지고 다른 행 중복, 행 수는 같음
    bad.to_csv(tmp_path / "bad.csv", index=False)
    check = track.compare_saved(out, tmp_path / "bad.csv")
    assert not check["same"] and check["reason"] == "비교 키 중복"


def test_seal_refuses_other_legacy_looking_folders(tmp_path):
    out = tmp_path / "tracking"
    folder = track.freeze(_write(tmp_path / "d.csv", _series("2026-12")), out, FIRST, [])
    assert folder.name == "o2026-12"
    meta = json.loads((folder / "meta.json").read_text(encoding="utf-8"))
    legacy = {k: v for k, v in meta.items() if k != "snapshot_sha256"}
    (folder / "meta.json").write_text(json.dumps(legacy, ensure_ascii=False), encoding="utf-8")
    (folder / "manifest.json").unlink()
    with pytest.raises(SystemExit):  # 옛 형식처럼 보여도 허용 목록 밖이면 거부
        track.seal(out)
