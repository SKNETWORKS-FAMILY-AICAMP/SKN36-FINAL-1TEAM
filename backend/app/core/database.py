import sqlite3
from collections.abc import Iterator
from contextlib import closing, contextmanager
from pathlib import Path

SCHEMA = """
CREATE TABLE IF NOT EXISTS projects (
    project_id TEXT PRIMARY KEY,
    product_name TEXT NOT NULL,
    created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS condition_versions (
    project_id TEXT NOT NULL REFERENCES projects(project_id),
    version INTEGER NOT NULL,
    conditions TEXT NOT NULL,
    PRIMARY KEY (project_id, version)
);
CREATE TABLE IF NOT EXISTS lab_turns (
    turn_id INTEGER PRIMARY KEY,
    project_id TEXT NOT NULL,
    condition_version INTEGER NOT NULL,
    request_id TEXT NOT NULL,
    response TEXT NOT NULL,
    FOREIGN KEY (project_id, condition_version) REFERENCES condition_versions(project_id, version),
    UNIQUE (project_id, request_id)
);
CREATE INDEX IF NOT EXISTS lab_turns_by_condition
    ON lab_turns(project_id, condition_version, turn_id);
CREATE TABLE IF NOT EXISTS lab_turn_facts (
    project_id TEXT NOT NULL,
    request_id TEXT NOT NULL,
    facts TEXT NOT NULL,
    PRIMARY KEY (project_id, request_id),
    FOREIGN KEY (project_id, request_id) REFERENCES lab_turns(project_id, request_id)
);
CREATE TABLE IF NOT EXISTS experiment_notes (
    note_id TEXT PRIMARY KEY,
    project_id TEXT NOT NULL REFERENCES projects(project_id),
    request_id TEXT NOT NULL,
    record TEXT NOT NULL,
    FOREIGN KEY (project_id, request_id) REFERENCES lab_turns(project_id, request_id),
    UNIQUE (project_id, request_id)
);
CREATE TABLE IF NOT EXISTS experiment_note_publications (
    note_id TEXT PRIMARY KEY REFERENCES experiment_notes(note_id),
    published INTEGER NOT NULL DEFAULT 0 CHECK (published IN (0, 1))
);
CREATE TABLE IF NOT EXISTS applied_experiments_c (
    application_id INTEGER PRIMARY KEY,
    experiment_c_id TEXT NOT NULL UNIQUE,
    project_id TEXT NOT NULL,
    condition_version INTEGER NOT NULL,
    proposal_execution_id TEXT NOT NULL,
    record TEXT NOT NULL,
    FOREIGN KEY (project_id, condition_version) REFERENCES condition_versions(project_id, version),
    UNIQUE (project_id, proposal_execution_id)
);
CREATE INDEX IF NOT EXISTS applied_experiments_c_by_condition
    ON applied_experiments_c(project_id, condition_version, application_id);
CREATE TABLE IF NOT EXISTS bench_items (
    project_id TEXT NOT NULL REFERENCES projects(project_id),
    ingredient_id TEXT NOT NULL,
    name TEXT NOT NULL,
    conc_pct REAL CHECK (conc_pct IS NULL OR conc_pct BETWEEN 0 AND 100),
    added_at TEXT NOT NULL,
    PRIMARY KEY (project_id, ingredient_id)
);
"""


class Database:
    def __init__(self, path: Path) -> None:
        self.path = path
        path.parent.mkdir(parents=True, exist_ok=True)
        with closing(self.connect()) as connection:
            connection.executescript(SCHEMA)

    def connect(self) -> sqlite3.Connection:
        connection = sqlite3.connect(self.path, timeout=10, isolation_level=None)
        connection.row_factory = sqlite3.Row
        connection.execute("PRAGMA foreign_keys = ON")
        return connection

    @contextmanager
    def transaction(self, *, write: bool = False) -> Iterator[sqlite3.Connection]:
        with closing(self.connect()) as connection, connection:
            connection.execute("BEGIN IMMEDIATE" if write else "BEGIN")
            yield connection
