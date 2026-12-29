"""주 1회 자동 수집(collect_weekly.py): 하나가 실패해도 계속하고 기록을 남긴다"""

import collect_weekly as weekly
import pytest


@pytest.fixture
def run(tmp_path, monkeypatch):
    """작은 스크립트를 단계로 넣고 돌린다. (종료 코드, 기록)을 돌려준다"""
    folders = {"BASE": str(tmp_path), "OUT": str(tmp_path), "LOG": str(tmp_path)}
    monkeypatch.setattr(weekly, "paths", lambda: folders)
    monkeypatch.setattr("_run_script.HERE", str(tmp_path))

    def run_steps(**scripts):
        for name, code in scripts.items():
            (tmp_path / f"{name}.py").write_text(code, encoding="utf-8")
        monkeypatch.setattr(weekly, "STEPS", tuple(f"{name}.py" for name in scripts))
        return weekly.main(), (tmp_path / weekly.LOG_FILE).read_text(encoding="utf-8")

    return run_steps


def test_failed_step_does_not_stop_the_next_one(run):
    code, log = run(first="raise SystemExit('서버 연결 실패')", second="print('승인할 후보 3')")
    assert code == 1
    assert "first.py 실패\n서버 연결 실패" in log
    assert "second.py 성공\n승인할 후보 3" in log


def test_success_is_added_to_the_log(run):
    run(first="print('첫째 주')")
    code, log = run(first="print('둘째 주')")
    assert code == 0
    assert "첫째 주" in log and "둘째 주" in log


def test_step_that_takes_too_long_stops_and_the_next_one_runs(run, monkeypatch):
    monkeypatch.setattr(weekly, "STEP_TIMEOUT_SECONDS", 1)
    code, log = run(first="import time; time.sleep(30)", second="print('다음')")
    assert code == 1
    assert "first.py 실패\n0분 안에 끝나지 않아" in log
    assert "second.py 성공\n다음" in log


def test_paper_search_is_a_weekly_step():
    """승인한 논문을 붙이거나 DB에 넣는 일은 사람이 확인한 뒤에 하므로 예약에 없다"""
    assert "find_new_papers.py" in weekly.STEPS
    assert not {"add_approved_papers.py", "run_pipeline.py"} & set(weekly.STEPS)


@pytest.mark.parametrize(
    ("collect", "compare"),
    [
        ("collect_customs.py", "refresh_export_tables.py"),
        ("collect_mfds.py", "refresh_mfds_tables.py"),
    ],
)
def test_tables_are_compared_after_the_collection(collect, compare):
    assert weekly.STEPS.index(collect) < weekly.STEPS.index(compare)
