"""A stand-in for the rule loop's database, built to the contract (CONTRACT-wave3 section 2).

The real file is written by the nightly runner (LEARNING-LOOP T3.2, ``ll/g8``), which this
branch does not hold. Every table and column here is the contract's, spelled out by hand, so
a test of the Apply gate (T3.6) reads a file shaped exactly as the gate will meet it. The gate
names its columns, so extra columns of the real file do not matter.

Used only by tests. Writes only under the directory a test passes in (``tmp_path``).
"""
from __future__ import annotations

import json
import sqlite3
from pathlib import Path
from typing import Any

DB_NAME = "rule_loop.sqlite3"

_DDL = """
CREATE TABLE meta (key TEXT PRIMARY KEY, value TEXT);
CREATE TABLE run (run_id TEXT PRIMARY KEY, session_date TEXT, started_at TEXT,
                  completed_at TEXT, frozen_input_hash TEXT, status TEXT);
CREATE TABLE promotion (rule_id TEXT NOT NULL, version INTEGER NOT NULL, rule_hash TEXT,
                        paper_setting_key TEXT, paper_setting_value_json TEXT,
                        s6_passed_at TEXT, run_id TEXT, approved INTEGER NOT NULL DEFAULT 0,
                        approved_words TEXT, approved_at TEXT,
                        PRIMARY KEY (rule_id, version));
"""


def loop_db_path(data_dir: Path | str) -> Path:
    return Path(data_dir) / DB_NAME


def make_loop_db(data_dir: Path | str, *, key: str | None = "long_term_stop_fraction",
                 value: Any = 0.25, approved: int = 1, run_status: str | None = "complete",
                 schema_version: str | None = "1", rule_id: str = "long_term@one_a_day",
                 value_json: str | None = None) -> Path:
    """Create ``<data_dir>/rule_loop.sqlite3`` with one promotion row and the run it names.

    ``key=None`` writes no promotion row. ``run_status=None`` writes no run row (the promotion
    row then names a run that does not exist). ``schema_version=None`` writes no meta row.
    ``value_json`` overrides the stored value text (to hold a boolean, say).
    """
    path = loop_db_path(data_dir)
    path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(path)
    try:
        conn.executescript(_DDL)
        if schema_version is not None:
            conn.execute("INSERT INTO meta(key, value) VALUES ('schema_version', ?)",
                         (schema_version,))
        if run_status is not None:
            conn.execute(
                "INSERT INTO run(run_id, session_date, started_at, completed_at, "
                "frozen_input_hash, status) VALUES ('run-1', '2026-11-16', "
                "'2026-11-16T21:20:00+00:00', ?, 'h', ?)",
                ("2026-11-16T21:40:00+00:00" if run_status == "complete" else None, run_status))
        if key is not None:
            conn.execute(
                "INSERT INTO promotion(rule_id, version, rule_hash, paper_setting_key, "
                "paper_setting_value_json, s6_passed_at, run_id, approved, approved_words, "
                "approved_at) VALUES (?, 1, 'rh', ?, ?, '2026-11-16T21:30:00+00:00', 'run-1', "
                "?, ?, ?)",
                (rule_id, key, value_json if value_json is not None else json.dumps(value),
                 approved, "approved by the test" if approved else None,
                 "2026-11-17T01:00:00+00:00" if approved else None))
        conn.commit()
    finally:
        conn.close()
    return path
