"""Schema v24: the one migration of the 21 Nov 2026 wave 3 (S3-0, S3-1).

What v24 holds:

* ``strategy_parameter_candidate`` is REBUILT once with ``contract`` in its unique key
  (``UNIQUE (strategy, key, proposed_value, cycle_at, contract)``). Two ``long_term`` lots that fire on one
  cycle used to share one key; wave 2 worked round it with a one-microsecond offset per lot. SQLite cannot
  change a table-level ``UNIQUE``, so the table is rebuilt (the first rebuild since v3).
* ``long_term_gate_first`` is a NEW local-only table (row 17, the gate-first picker's record).

The shared Postgres gets nothing of v24 until the operator says yes: see
``test_p21w3_mirror_v24_first_boot.py``. Tests are named after the mistake they catch. A change to the
columns below, after this has merged, is a new version, not an edit of this one.
"""

from __future__ import annotations

import logging
import re
import sqlite3
from pathlib import Path

import pytest

from tbot.storage import db as db_module
from tbot.storage.db import SCHEMA_VERSION, connect, migrate

# The candidate table as it stood at v23, verbatim from `sqlite_master` of the 21 Nov 2026 15:34 ledger backup
# (comments removed). A v23 ledger has exactly this and cannot be built from `schema.sql` any more.
OLD_CANDIDATE_DDL = """CREATE TABLE strategy_parameter_candidate (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    strategy        TEXT NOT NULL,
    key             TEXT NOT NULL,
    proposed_value  REAL NOT NULL,
    cycle_at        TEXT NOT NULL,
    market_date     TEXT NOT NULL,
    occ_symbol      TEXT,
    direction       TEXT,
    entry_price     REAL,
    quantity        INTEGER NOT NULL DEFAULT 1,
    status          TEXT NOT NULL,
    resolution      TEXT,
    pnl_dollars     REAL,
    resolved_at     TEXT,
    recorded_at     TEXT NOT NULL,
    UNIQUE (strategy, key, proposed_value, cycle_at)
)"""
CANDIDATE_INDEXES = ("ix_strategy_parameter_candidate_open", "ix_strategy_parameter_candidate_grading")
TABLE = "strategy_parameter_candidate"

GATE_FIRST_COLUMNS: tuple[tuple[str, str, int], ...] = (
    # (name, declared type, NOT NULL)
    ("cycle_at", "TEXT", 1), ("market_date", "TEXT", 1), ("direction", "TEXT", 0),
    ("live_occ", "TEXT", 1), ("live_allowed", "INTEGER", 1), ("live_refusing", "TEXT", 0),
    ("n_ranked", "INTEGER", 0), ("n_examined", "INTEGER", 0), ("first_allowed_occ", "TEXT", 0),
    ("first_allowed_rank", "INTEGER", 0), ("first_allowed_ask", "REAL", 0),
    ("first_allowed_quote_age_s", "REAL", 0), ("walk_end", "TEXT", 1),
    ("first_allowed_book_tier", "TEXT", 0), ("first_allowed_carried", "INTEGER", 0),
    ("examined_blockers", "TEXT", 0), ("recorded_at", "TEXT", 1),
)


def _make_v23(conn: sqlite3.Connection) -> None:
    """Turn a freshly migrated (and so empty) ledger into the shape a v23 ledger had: the candidate table with
    its old unique key and no ``contract`` column, no ``long_term_gate_first`` table, no version-24 row."""
    assert conn.execute(f"SELECT COUNT(*) FROM {TABLE}").fetchone()[0] == 0, "rebuild a v23 shape from an empty ledger"
    conn.execute(f"DROP TABLE {TABLE}")
    conn.execute(OLD_CANDIDATE_DDL)
    conn.execute("CREATE INDEX ix_strategy_parameter_candidate_open ON strategy_parameter_candidate(strategy, status)")
    conn.execute("CREATE INDEX ix_strategy_parameter_candidate_grading "
                 "ON strategy_parameter_candidate(strategy, key, proposed_value, status)")
    conn.execute("DROP TABLE IF EXISTS long_term_gate_first")
    conn.execute("DELETE FROM schema_version WHERE version >= 24")
    conn.commit()


_COLS = ("strategy, key, proposed_value, cycle_at, market_date, occ_symbol, direction, entry_price, quantity, "
         "status, resolution, pnl_dollars, resolved_at, recorded_at")
T = "2026-11-23T15:00:00+00:00"
T_PLUS_1US = "2026-11-23T15:00:00.000001+00:00"
A = "TSLA261120C00400000"
B = "TSLA261120P00350000"


def _seed_v23_rows(conn: sqlite3.Connection) -> list[tuple]:
    """Rows written the way the wave-2 code wrote them: a macd_rsi row with no contract, an opening_drive row, two
    long_term exit rows one microsecond apart (the offset workaround), and a row that was written and then deleted
    so that the AUTOINCREMENT counter is ahead of the highest id."""
    rows = [
        ("macd_rsi", "macd_rsi_rsi_low", 44.3, "2026-11-23T14:31:00+00:00", "2026-11-23", None, "up", None, 1,
         "open", None, None, None, "2026-11-23T14:31:01+00:00"),
        ("opening_drive", "opening_drive_move_threshold", 0.2, "2026-11-23T14:32:00+00:00", "2026-11-23", A, "up",
         2.5, 1, "open", None, None, None, "2026-11-23T14:32:01+00:00"),
        ("long_term", "long_term_stop_fraction", 0.1, T, "2026-11-23", A, None, 9.0, 1, "resolved", "LOSS",
         -100.0, T, "2026-11-23T15:00:01+00:00"),
        ("long_term", "long_term_stop_fraction", 0.1, T_PLUS_1US, "2026-11-23", B, None, 4.8, 1, "resolved", "LOSS",
         -80.0, T, "2026-11-23T15:00:01+00:00"),
    ]
    for row in rows:
        conn.execute(f"INSERT INTO {TABLE} ({_COLS}) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)", row)
    conn.execute(f"INSERT INTO {TABLE} ({_COLS}) VALUES ('long_term','k',1.0,'2026-11-23T16:00:00+00:00',"
                 "'2026-11-23',NULL,NULL,NULL,1,'open',NULL,NULL,NULL,'x')")
    conn.execute(f"DELETE FROM {TABLE} WHERE id = 5")
    conn.commit()
    return conn.execute(f"SELECT id, {_COLS} FROM {TABLE} ORDER BY id").fetchall()


def _fresh(path: Path) -> sqlite3.Connection:
    conn = connect(path)
    migrate(conn)
    return conn


def _shape(conn: sqlite3.Connection) -> dict:
    """Columns (name, type, notnull, default, pk), the unique index columns and the secondary index names."""
    info = [tuple(r)[1:] for r in conn.execute(f"PRAGMA table_info({TABLE})").fetchall()]
    unique = []
    for idx in conn.execute(f"PRAGMA index_list({TABLE})").fetchall():
        if idx[2]:
            unique.append(tuple(r[2] for r in conn.execute(f"PRAGMA index_info({idx[1]})").fetchall()))
    names = sorted(r[0] for r in conn.execute(
        "SELECT name FROM sqlite_master WHERE type = 'index' AND tbl_name = ? AND sql IS NOT NULL", (TABLE,)))
    return {"columns": info, "unique": sorted(unique), "indexes": names}


def test_schema_version_moved_to_24():
    assert SCHEMA_VERSION >= 24


def test_a_fresh_ledger_builds_at_v24(tmp_path):
    conn = _fresh(tmp_path / "t.sqlite3")
    names = [r[1] for r in conn.execute(f"PRAGMA table_info({TABLE})")]
    assert names[-1] == "contract", "contract must be the LAST column: the migrated and the fresh table must agree"
    assert conn.execute("SELECT 1 FROM schema_version WHERE version = ?", (SCHEMA_VERSION,)).fetchone()
    conn.close()


def test_a_fresh_ledger_and_a_migrated_one_disagreed_about_the_candidate_table(tmp_path):
    fresh = _fresh(tmp_path / "fresh.sqlite3")
    old = _fresh(tmp_path / "old.sqlite3")
    _make_v23(old)
    assert "contract" not in [r[1] for r in old.execute(f"PRAGMA table_info({TABLE})")], "the fixture is not v23"
    assert migrate(old) == SCHEMA_VERSION
    assert _shape(old) == _shape(fresh)
    unique = _shape(fresh)["unique"]
    assert unique == [("strategy", "key", "proposed_value", "cycle_at", "contract")], unique
    assert set(_shape(fresh)["indexes"]) == set(CANDIDATE_INDEXES)
    fresh.close()
    old.close()


def test_the_candidate_table_rebuild_lost_a_row(tmp_path):
    path = tmp_path / "t.sqlite3"
    conn = _fresh(path)
    _make_v23(conn)
    before = _seed_v23_rows(conn)
    assert [r[0] for r in before] == [1, 2, 3, 4], "the fixture did not leave a gap in the ids"
    old_seq = conn.execute("SELECT seq FROM sqlite_sequence WHERE name = ?", (TABLE,)).fetchone()[0]
    assert old_seq == 5
    conn.close()

    conn = connect(path)
    assert migrate(conn) == SCHEMA_VERSION
    after = conn.execute(f"SELECT id, {_COLS}, contract FROM {TABLE} ORDER BY id").fetchall()
    assert [tuple(r[:-1]) for r in after] == [tuple(r) for r in before], "a row changed or was lost by the rebuild"
    assert [r["contract"] for r in after] == ["", A, A, B]
    # the wave-2 offset rows are kept as they were: the same two cycle_at texts, one microsecond apart
    assert [r["cycle_at"] for r in after if r["strategy"] == "long_term"] == [T, T_PLUS_1US]
    # AUTOINCREMENT stays monotonic across the rebuild: the next id is above the deleted one
    assert conn.execute("SELECT seq FROM sqlite_sequence WHERE name = ?", (TABLE,)).fetchone()[0] >= old_seq
    conn.execute(f"INSERT INTO {TABLE} ({_COLS}) VALUES ('macd_rsi','k',2.0,'2026-11-24T14:31:00+00:00','2026-11-24',"
                 "NULL,NULL,NULL,1,'open',NULL,NULL,NULL,'x')")
    assert conn.execute(f"SELECT MAX(id) FROM {TABLE}").fetchone()[0] == 6, "a deleted row's id was reused"
    assert set(_shape(conn)["indexes"]) == set(CANDIDATE_INDEXES), "the rebuild dropped an index"
    conn.close()


def test_a_ledger_with_no_candidate_rows_failed_the_rebuild(tmp_path):
    """The live position on 21 Nov 2026: the table has never held a row."""
    conn = _fresh(tmp_path / "t.sqlite3")
    _make_v23(conn)
    assert migrate(conn) == SCHEMA_VERSION
    assert conn.execute(f"SELECT COUNT(*) FROM {TABLE}").fetchone()[0] == 0
    assert _shape(conn)["unique"] == [("strategy", "key", "proposed_value", "cycle_at", "contract")]
    conn.close()


def test_two_lots_on_one_cycle_shared_a_candidate_key_in_the_rebuilt_table(tmp_path):
    """The mistake the rebuild exists for, at the table: two contracts, one trial, one cycle."""
    conn = _fresh(tmp_path / "t.sqlite3")
    _make_v23(conn)
    migrate(conn)
    for occ in (A, B):
        conn.execute(f"INSERT INTO {TABLE} ({_COLS}, contract) VALUES ('long_term','long_term_stop_fraction',0.1,?,"
                     "'2026-11-23',?,NULL,9.0,1,'resolved','LOSS',-100.0,?,'x',?)", (T, occ, T, occ))
    assert conn.execute(f"SELECT COUNT(*) FROM {TABLE}").fetchone()[0] == 2
    with pytest.raises(sqlite3.IntegrityError):          # the same lot twice is still one key
        conn.execute(f"INSERT INTO {TABLE} ({_COLS}, contract) VALUES ('long_term','long_term_stop_fraction',0.1,?,"
                     "'2026-11-23',?,NULL,9.0,1,'resolved','LOSS',-100.0,?,'x',?)", (T, A, T, A))
    conn.close()


def test_the_v24_migration_ran_twice_changed_the_ledger(tmp_path):
    path = tmp_path / "t.sqlite3"
    conn = _fresh(path)
    _make_v23(conn)
    _seed_v23_rows(conn)
    assert migrate(conn) == SCHEMA_VERSION
    first = (conn.execute("SELECT name, sql FROM sqlite_master ORDER BY name").fetchall(),
             conn.execute(f"SELECT * FROM {TABLE} ORDER BY id").fetchall(),
             conn.execute("SELECT * FROM sqlite_sequence ORDER BY name").fetchall())
    assert migrate(conn) == SCHEMA_VERSION
    db_module._migrate_v24(conn)
    second = (conn.execute("SELECT name, sql FROM sqlite_master ORDER BY name").fetchall(),
              conn.execute(f"SELECT * FROM {TABLE} ORDER BY id").fetchall(),
              conn.execute("SELECT * FROM sqlite_sequence ORDER BY name").fetchall())
    assert [tuple(r) for r in first[0]] == [tuple(r) for r in second[0]]
    assert [tuple(r) for r in first[1]] == [tuple(r) for r in second[1]]
    assert [tuple(r) for r in first[2]] == [tuple(r) for r in second[2]]
    assert conn.execute("SELECT COUNT(*) FROM schema_version WHERE version = ?", (SCHEMA_VERSION,)).fetchone()[0] == 1
    conn.close()


def test_a_failed_candidate_rebuild_stopped_the_boot(tmp_path, monkeypatch, caplog):
    """The table is evidence only (no decision reads it). A rebuild that fails logs ERROR, rolls back, and lets the
    boot go on; the next boot retries. v3 raises and stops the boot: v24 must not."""
    path = tmp_path / "t.sqlite3"
    conn = _fresh(path)
    _make_v23(conn)
    before = _seed_v23_rows(conn)
    # fails AFTER the new table was created and BEFORE the old one is dropped: a mid-transaction failure
    monkeypatch.setattr(db_module, "_CANDIDATE_V24_COPY_COLUMNS", ("id", "a_column_that_is_not_there"))
    with caplog.at_level(logging.ERROR, logger="tbot.storage.db"):
        assert migrate(conn) == SCHEMA_VERSION          # does not raise
    assert any("strategy_parameter_candidate" in r.getMessage() and r.levelno == logging.ERROR
               for r in caplog.records), "a failed rebuild said nothing"
    assert not conn.in_transaction, "the failed rebuild left a transaction open"
    assert "contract" not in [r[1] for r in conn.execute(f"PRAGMA table_info({TABLE})")]
    assert [tuple(r) for r in conn.execute(f"SELECT id, {_COLS} FROM {TABLE} ORDER BY id")] == [tuple(r) for r in before]
    assert not conn.execute("SELECT 1 FROM sqlite_master WHERE name = 'strategy_parameter_candidate_v24'").fetchone(), (
        "the half-built table survived the rollback")
    monkeypatch.undo()
    assert migrate(conn) == SCHEMA_VERSION              # the next boot retries and completes
    assert "contract" in [r[1] for r in conn.execute(f"PRAGMA table_info({TABLE})")]
    assert [tuple(r[:-1]) for r in conn.execute(f"SELECT id, {_COLS}, contract FROM {TABLE} ORDER BY id")] == [
        tuple(r) for r in before]
    conn.close()


def test_two_processes_rebuilt_the_candidate_table_twice(tmp_path, monkeypatch):
    """A second process may have rebuilt the table between the first look for the column and the lock. The look
    must be repeated INSIDE the transaction, or the second rebuild drops a table a writer is already using."""
    path = tmp_path / "t.sqlite3"
    conn = _fresh(path)                                  # already v24
    conn.commit()
    seen: list[str] = []
    conn.set_trace_callback(seen.append)
    real = db_module.has_column
    calls = {"n": 0}

    def lying_once(c, table, column):
        if table == TABLE and column == "contract":
            calls["n"] += 1
            if calls["n"] == 1:
                return False                             # the stale first look
        return real(c, table, column)

    monkeypatch.setattr(db_module, "has_column", lying_once)
    db_module._migrate_v24(conn)
    assert calls["n"] >= 2, "the column was looked for once, outside the transaction"
    assert not [s for s in seen if re.match(r"\s*DROP TABLE strategy_parameter_candidate\b", s, re.I)], (
        "the table was dropped although another process had already rebuilt it")
    conn.close()


def test_an_index_on_the_new_column_stopped_the_boot_of_an_old_ledger():
    """``migrate`` runs ``schema.sql`` FIRST on the old ledger. An index naming ``contract`` fails there ("no such
    column") before the rebuild has run, and the boot dies. No ``CREATE INDEX`` of the candidate table may name it."""
    sql = Path(db_module.__file__).with_name("schema.sql").read_text()
    body = "\n".join(line.split("--")[0] for line in sql.splitlines())
    for statement in body.split(";"):
        if re.search(r"CREATE\s+(UNIQUE\s+)?INDEX", statement, re.I) and re.search(
                r"\bON\s+strategy_parameter_candidate\b", statement, re.I):
            assert not re.search(r"\bcontract\b", statement, re.I), statement.strip()


def test_schema_sql_ran_first_on_an_old_ledger_with_rows(tmp_path):
    """The statement that would fail, run for real: the v24 ``schema.sql`` over a v23 table full of rows."""
    conn = _fresh(tmp_path / "t.sqlite3")
    _make_v23(conn)
    _seed_v23_rows(conn)
    conn.executescript(Path(db_module.__file__).with_name("schema.sql").read_text())   # what migrate() does first
    assert "contract" not in [r[1] for r in conn.execute(f"PRAGMA table_info({TABLE})")]
    conn.close()


# ----------------------------------------------------------------------------- long_term_gate_first
def test_a_ledger_from_v23_did_not_gain_the_wave_three_table(tmp_path):
    """``CREATE TABLE IF NOT EXISTS`` in schema.sql creates the new table on a ledger that lacks it."""
    conn = _fresh(tmp_path / "t.sqlite3")
    _make_v23(conn)
    assert not conn.execute("SELECT 1 FROM sqlite_master WHERE name = 'long_term_gate_first'").fetchone()
    assert migrate(conn) == SCHEMA_VERSION
    info = conn.execute("PRAGMA table_info(long_term_gate_first)").fetchall()
    assert tuple((r[1], r[2], r[3]) for r in info) == GATE_FIRST_COLUMNS, "the table is not the one specified"
    assert [r[1] for r in sorted((r for r in info if r[5]), key=lambda r: r[5])] == ["cycle_at", "live_occ"]
    conn.close()


def test_a_gate_first_row_was_written_twice(tmp_path):
    """One row per (cycle, live pick): a retry cannot duplicate it."""
    conn = _fresh(tmp_path / "t.sqlite3")
    row = ("2026-11-23T15:00:00+00:00", "2026-11-23", "up", A, 0, "R6", 7, 3, None, None, None, None, "exhausted",
           None, None, '{"R6": 3}', "2026-11-23T15:00:01+00:00")
    marks = ",".join("?" * len(row))
    conn.execute(f"INSERT INTO long_term_gate_first VALUES ({marks})", row)
    with pytest.raises(sqlite3.IntegrityError):
        conn.execute(f"INSERT INTO long_term_gate_first VALUES ({marks})", row)
    with pytest.raises(sqlite3.IntegrityError):      # walk_end is NOT NULL: a time stop is never a silent NULL
        conn.execute(f"INSERT INTO long_term_gate_first VALUES ({marks})",
                     (row[0], "2026-11-23", "up", B, *row[4:12], None, *row[13:]))
    conn.close()


def test_the_gate_first_table_is_local_only():
    from tbot.storage.postgres import LEDGER_TABLES
    assert "long_term_gate_first" not in [spec.table for spec in LEDGER_TABLES]
    assert "strategy_parameter_candidate" not in [spec.table for spec in LEDGER_TABLES]


def test_the_v24_lists_name_exactly_what_v24_added():
    assert db_module.V24_NEW_COLUMNS == (("strategy_parameter_candidate", "contract", "TEXT"),)
    assert db_module.V24_NEW_TABLES == ("long_term_gate_first",)
