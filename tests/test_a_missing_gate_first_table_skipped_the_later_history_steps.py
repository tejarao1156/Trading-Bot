"""LONG-TERM-GATE-FIRST-SHADOW (wave 3, row 17): the recorder's guard in ``Application._record_shadow_loop``.

The review of 22 Nov 2026 (finding S1) planted a mutant that narrowed the guard around ``record_gate_first`` from
``except Exception`` to ``except ZeroDivisionError``, and every test still passed: the guard had no test. It
matters now, not only later.
Until schema v24 (W3-SCHEMA) creates the table, every paper cycle with a priced ``long_term`` candidate writes to a
table that is not there, and ``sqlite3.OperationalError: no such table`` leaving ``_record_shadow_loop`` would end
``_record_history`` for the cycle: no resolution, no signal readings, no pre-market volume flag, no news, no mirror.
A failing table is the same defect with another error.

The mistakes they guard: a missing table that skipped the later history steps; the same error logged on every
cycle for ever; a failed write that blocked the ledger for other connections; and the row that was
never written or never committed when the table IS there. (The ledger connection is autocommit, so a failed
write leaves no transaction of its own open: nothing to undo.)
"""
from __future__ import annotations

import logging
import sqlite3

import pytest

import tbot.app as app_module
from tbot.storage.db import connect, migrate
from tests._long_term_gate_first_support import make_table
from tests.test_long_term_gate_first_record import AT, _look


class _Result:
    """The three attributes ``_record_shadow_loop`` reads from a cycle result."""

    def __init__(self, look):
        self.priced_candidates = []
        self.at = AT
        self.long_term_gate_first = look


def _app(conn, monkeypatch):
    """A real ``Application`` with only what the shadow recorder reads, and its resolution step counted."""
    app = app_module.Application.__new__(app_module.Application)
    app.conn = conn
    app.config = {"shadow_loop_enabled": True}
    ran: list[str] = []
    monkeypatch.setattr(app, "_resolve_shadow_due", lambda: ran.append("resolve"))
    # one log line per cause per PROCESS: a fresh memory for each test
    monkeypatch.setattr(app_module, "_GATE_FIRST_RECORD_FAULTS", set())
    return app, ran


def _fault_lines(caplog):
    return [r for r in caplog.records if "gate-first recording failed" in r.getMessage()]


@pytest.fixture()
def path(tmp_path):
    return tmp_path / "tbot.sqlite3"


def _ledger(path, *, table):
    conn = connect(path)
    migrate(conn)
    conn.execute("DROP TABLE IF EXISTS long_term_gate_first")   # a missing table, whatever schema v24 says
    conn.commit()
    if table:
        make_table(conn)
    return conn


def test_a_missing_gate_first_table_skipped_the_later_history_steps(path, monkeypatch, caplog):
    conn = _ledger(path, table=False)
    app, ran = _app(conn, monkeypatch)
    with caplog.at_level(logging.ERROR):
        app._record_shadow_loop(_Result(_look()), None)          # must not raise
        app._record_shadow_loop(_Result(_look()), None)          # the next cycle: the same error again
    assert ran == ["resolve", "resolve"], "a missing table ended the shadow loop before its resolution step"
    assert len(_fault_lines(caplog)) == 1, "the same missing-table error was logged on every cycle"
    assert "no such table" in _fault_lines(caplog)[0].getMessage()
    conn.close()


def test_a_failing_gate_first_write_skipped_the_later_history_steps(path, monkeypatch, caplog):
    """The table is there and the write fails (a trigger that aborts, as a full disk or a locked file would):
    nothing raises out, the later step runs, and the ledger can still be written by another connection."""
    conn = _ledger(path, table=True)
    conn.execute("CREATE TRIGGER no_write BEFORE INSERT ON long_term_gate_first "
                 "BEGIN SELECT RAISE(ABORT, 'disk full'); END")
    conn.commit()
    app, ran = _app(conn, monkeypatch)
    with caplog.at_level(logging.ERROR):
        app._record_shadow_loop(_Result(_look()), None)
    assert ran == ["resolve"]
    assert len(_fault_lines(caplog)) == 1
    other = sqlite3.connect(path, timeout=0.2)           # a second connection can still write
    other.execute("CREATE TABLE IF NOT EXISTS probe (x)")
    other.execute("INSERT INTO probe VALUES (1)")
    other.commit()
    other.close()
    conn.close()


def test_the_gate_first_row_was_never_written_or_never_committed(path, monkeypatch, caplog):
    conn = _ledger(path, table=True)
    app, ran = _app(conn, monkeypatch)
    with caplog.at_level(logging.ERROR):
        app._record_shadow_loop(_Result(_look()), None)
    assert ran == ["resolve"] and not _fault_lines(caplog)
    other = sqlite3.connect(path)                          # a different connection sees only COMMITTED rows
    rows = other.execute("SELECT live_occ, walk_end FROM long_term_gate_first").fetchall()
    other.close()
    assert rows == [("TSLA261218P00300000", "found")]
    conn.close()


def test_a_cycle_with_no_gate_first_record_wrote_or_logged_anything(path, monkeypatch, caplog):
    """Record off, or no priced long_term pick: ``long_term_gate_first`` is ``None`` and the step is silent."""
    conn = _ledger(path, table=False)                      # even with no table at all
    app, ran = _app(conn, monkeypatch)
    with caplog.at_level(logging.ERROR):
        app._record_shadow_loop(_Result(None), None)
    assert ran == ["resolve"] and not _fault_lines(caplog)
    conn.close()
