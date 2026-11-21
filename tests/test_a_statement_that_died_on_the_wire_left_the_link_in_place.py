"""`_execute` is the layer that drops a dead link; it rested on one test (review D3, 20 Nov 2026).

Mutant M1 (`_execute` never drops) failed only the schema-script test, because `_send` and `_drain`
also close on `_link_error(exc)`. The drop is meant to hold at the one place every statement passes,
so this calls `_insert` and `_query` DIRECTLY, with no caller above to close for it. It also states
what `connected` means: a connection is held that no statement has found dead. It is not "a statement
has worked" (a fresh dial reads connected before its first statement); `last_statement_ok` says which
of None (none yet), True and False (the link failed it) the last statement was.
"""
from __future__ import annotations

import psycopg
import pytest
from test_the_mirror_disagreed_with_the_ledger_it_copies import SqlitePg, _dial, _mirror


class _Dies(SqlitePg):
    def run(self, sql, params):
        if sql.lstrip().upper().startswith(("INSERT", "SELECT 1")):
            raise psycopg.OperationalError("sending query and params failed: another command is "
                                           "already in progress")
        return super().run(sql, params)


def _connected(tmp_path, monkeypatch, pg):
    _dial(monkeypatch, pg)
    m = _mirror(tmp_path)
    assert m.connect() is True
    return m


def test_a_statement_that_died_on_the_wire_left_the_link_in_place(tmp_path, monkeypatch):
    m = _connected(tmp_path, monkeypatch, _Dies(tmp_path / "pg.sqlite3"))
    with pytest.raises(psycopg.OperationalError):
        m._insert("rejection", {"as_of": "x", "rule_code": "R3"}, None)   # no caller above to close

    assert m._conn is None, "`_execute` kept a connection the statement had just proved dead"
    s = m.status()
    assert s["connected"] is False and s["last_statement_ok"] is False
    assert "already in progress" in (s["last_error"] or "")


def test_a_probe_that_died_on_the_wire_left_the_link_in_place(tmp_path, monkeypatch):
    m = _connected(tmp_path, monkeypatch, _Dies(tmp_path / "pg.sqlite3"))
    with m._lock, m._conn.cursor() as cur, pytest.raises(psycopg.OperationalError):
        m._execute(cur, "SELECT 1")
    assert m._conn is None and m.status()["last_statement_ok"] is False


def test_a_statement_the_server_refused_kept_the_link_and_said_it_was_answered(tmp_path,
                                                                                monkeypatch):
    pg = SqlitePg(tmp_path / "pg.sqlite3")
    pg.refuse[("rejection", "x")] = psycopg.errors.NumericValueOutOfRange("too big")
    m = _connected(tmp_path, monkeypatch, pg)
    with pytest.raises(psycopg.errors.NumericValueOutOfRange):
        m._insert("rejection", {"as_of": "x", "rule_code": "R3"}, None)

    assert m._conn is not None
    s = m.status()
    assert s["connected"] is True and s["last_statement_ok"] is True


def test_a_fresh_dial_said_a_statement_had_worked(tmp_path, monkeypatch):
    """`connected` is not evidence of a working statement before the first one: the status says
    so (None), and the page can draw "no statement yet" rather than a green it has not earned."""
    m = _connected(tmp_path, monkeypatch, SqlitePg(tmp_path / "pg.sqlite3"))

    s = m.status()

    assert s["connected"] is True
    assert s["last_statement_ok"] is None
