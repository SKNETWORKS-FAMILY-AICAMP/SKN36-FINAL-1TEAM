"""최종 테스트가 한 번만 도는지 가짜 데이터로 확인한다."""

import pandas as pd
import pytest

from export_forecast import run_final
from export_forecast.metrics import bias


def _guard_test_months(monkeypatch):
    """테스트 구간을 다시 평가하려 하면 실패하게 만든다."""
    original = run_final.evaluate

    def guarded(series, months):
        if months.equals(run_final.TEST_MONTHS):
            raise AssertionError("최종 테스트를 다시 돌렸습니다")
        return original(series, months)

    monkeypatch.setattr(run_final, "evaluate", guarded)


def test_full_run_then_rerun_is_refused(csv_path, tmp_path):
    out = tmp_path / "final"
    run_final.main(["--data", str(csv_path), "--out", str(out)])
    for name in ("settings.json", "test_predictions.csv", "test_scores.csv", "forecast_tl07.csv"):
        assert (out / name).exists(), name
    tl07 = pd.read_csv(out / "forecast_tl07.csv")
    assert list(tl07.columns) == [
        "country", "month", "actual", "pred", "model_version", "base_period", "created_at",
    ]  # fmt: skip
    assert len(tl07) == 42 and not tl07.duplicated(["country", "month"]).any()
    assert set(tl07["month"]) == {"2026-12", "2027-01", "2027-02"}

    settings_before = (out / "settings.json").read_bytes()
    with pytest.raises(SystemExit):
        run_final.main(["--data", str(csv_path), "--out", str(out)])
    assert (out / "settings.json").read_bytes() == settings_before


def test_resume_after_test_reuses_saved_predictions(csv_path, tmp_path, monkeypatch):
    out = tmp_path / "final"
    run_final.main(["--data", str(csv_path), "--out", str(out)])
    predictions_before = (out / "test_predictions.csv").read_bytes()
    for name in ("test_scores.csv", "forecast_tl07.csv", "run_record.json"):
        (out / name).unlink()  # 테스트 뒤 단계에서 실패한 상황

    _guard_test_months(monkeypatch)
    run_final.main(["--data", str(csv_path), "--out", str(out), "--resume"])
    assert (out / "forecast_tl07.csv").exists()
    assert (out / "test_predictions.csv").read_bytes() == predictions_before


def test_crash_during_test_blocks_rerun_and_resume(csv_path, tmp_path, monkeypatch):
    out = tmp_path / "final"
    original = run_final.evaluate

    def crash_on_test(series, months):
        if months.equals(run_final.TEST_MONTHS):
            raise RuntimeError("테스트 도중 실패")
        return original(series, months)

    monkeypatch.setattr(run_final, "evaluate", crash_on_test)
    with pytest.raises(RuntimeError):
        run_final.main(["--data", str(csv_path), "--out", str(out)])
    assert (out / "settings.json").exists()

    _guard_test_months(monkeypatch)
    with pytest.raises(SystemExit):
        run_final.main(["--data", str(csv_path), "--out", str(out)])
    with pytest.raises(SystemExit):
        run_final.main(["--data", str(csv_path), "--out", str(out), "--resume"])


def test_bias_sign():
    assert bias([100, 100], [90, 80]) == pytest.approx(-0.15)  # 과소예측은 음수
    assert bias([100], [110]) == pytest.approx(0.10)
