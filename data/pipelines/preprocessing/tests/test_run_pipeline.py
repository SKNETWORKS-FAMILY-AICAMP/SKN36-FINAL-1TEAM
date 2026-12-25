import os

import pytest
import run_pipeline as rp

VALUES = {
    "data-dir": "d",
    "out-dir": "o",
    "model-dir": "m",
    "psql": "psql",
    "evidence": "e",
    "schema": None,
}


def test_files_are_ready_before_databases_change():
    writes = [step.writes_db for step in rp.STEPS]
    assert writes == sorted(writes)
    assert all(os.path.exists(os.path.join(rp.HERE, s.script)) for s in (*rp.STEPS, rp.CHECK))


def test_missing_settings_are_reported_before_start(monkeypatch):
    for name in rp.NEO4J_ENV:
        monkeypatch.delenv(name, raising=False)
    missing = rp.missing_settings(rp.STEPS, {**VALUES, "model-dir": None})
    assert missing == ["--model-dir", *rp.NEO4J_ENV]
    assert rp.missing_settings(rp.pick_steps("verify", "check"), VALUES) == []


def test_steps_and_commands():
    assert [step.name for step in rp.pick_steps("postgres", "vectors")] == rp.NAMES[4:]
    with pytest.raises(SystemExit):
        rp.pick_steps("graph", "chunks")
    parts = rp.command(rp.STEPS[rp.NAMES.index("graph")], VALUES)
    assert parts[-4:] == ["--psql", "psql", "--evidence", "e"]


def test_schema_is_passed_only_when_given():
    postgres = rp.STEPS[rp.NAMES.index("postgres")]
    assert "--schema" not in rp.command(postgres, VALUES)
    assert rp.command(postgres, {**VALUES, "schema": "s.sql"})[-2:] == ["--schema", "s.sql"]


def test_every_design_table_is_loaded():
    """설계에 참조 표를 더하고 적재에 넣지 않으면 여기서 걸린다"""
    from _common import _schema
    from check_databases import TABLES

    assert set(TABLES) == {table[0] for table in _schema.T} - _schema.SERVICE


def run_main(monkeypatch, *args, fail=None):
    done = []

    def fake(parts, name):
        done.append((name, parts))
        if name == fail:
            raise SystemExit(name)

    monkeypatch.setattr(rp, "run", fake)
    for name in rp.NEO4J_ENV:
        monkeypatch.setenv(name, "x")
    argv = ["run_pipeline.py", "--data-dir", "d", "--model-dir", "m", "--psql", "psql", *args]
    monkeypatch.setattr("sys.argv", argv)
    return done


def test_databases_are_checked_before_long_steps(monkeypatch):
    done = run_main(monkeypatch)
    rp.main()
    assert [name for name, _ in done] == ["databases", *rp.NAMES]
    assert "--neo4j" in done[0][1]


def test_nothing_runs_after_a_failed_check(monkeypatch):
    done = run_main(monkeypatch, fail="databases")
    with pytest.raises(SystemExit):
        rp.main()
    assert len(done) == 1


def test_file_steps_do_not_need_databases(monkeypatch):
    done = run_main(monkeypatch, "--to", "embed")
    rp.main()
    assert [name for name, _ in done] == rp.NAMES[:4]
