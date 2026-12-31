import datetime
import os

import pytest

from data.pipelines.ingredient_automation import runner
from data.pipelines.ingredient_preprocessing.common.folders import INCOMPLETE, latest


def test_last_saturday_is_a_finished_week():
    assert runner.last_saturday(datetime.date(2027, 1, 4)) == datetime.date(2027, 1, 2)
    # 토요일에는 그 주가 아직 끝나지 않았다
    assert runner.last_saturday(datetime.date(2027, 1, 2)) == datetime.date(2026, 12, 26)


def test_latest_skips_incomplete_folder(tmp_path):
    (tmp_path / "2026-12-30").mkdir()
    (tmp_path / "2027-01-05").mkdir()
    (tmp_path / "2027-01-05" / INCOMPLETE).touch()
    assert latest(tmp_path).name == "2026-12-30"


def test_missing_key_stops_before_touching_the_db(tmp_path, monkeypatch):
    monkeypatch.delenv("SERPAPI_KEY", raising=False)
    with pytest.raises(runner.Blocked, match="SERPAPI_KEY"):
        runner.run(None, tmp_path, collect=["trends"])


def test_key_can_come_from_env_file_or_environment(tmp_path, monkeypatch):
    monkeypatch.delenv("SERPAPI_KEY", raising=False)
    (tmp_path / ".env").write_text("SERPAPI_KEY=x\n", encoding="utf-8")
    assert runner.has_key(tmp_path, "SERPAPI_KEY")
    monkeypatch.setenv("DATA_GO_KR_SERVICE_KEY", "y")
    assert runner.has_key(tmp_path, "DATA_GO_KR_SERVICE_KEY")


def test_step_does_not_receive_the_database_url(tmp_path, monkeypatch):
    seen = {}

    def fake(command, env):
        seen.update(env)
        return type("Done", (), {"returncode": 1})

    monkeypatch.setenv("DATABASE_URL", "secret")
    monkeypatch.setattr(runner.subprocess, "run", fake)
    with pytest.raises(runner.StepFailed):
        runner.execute("a.b", [], tmp_path)
    assert "DATABASE_URL" not in seen and os.environ["DATABASE_URL"] == "secret"
