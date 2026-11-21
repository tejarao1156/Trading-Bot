"""A server that ANSWERED was taken for a dead link (review D1 of 20 Nov 2026, OPS-1).

The first OPS-1 fix called any psycopg ``OperationalError`` a dead link. In psycopg 3 that class is
also the parent of codes the SERVER sends on a live connection: ``QueryCanceled`` (57014, the
statement timeout), ``DeadlockDetected``, ``SerializationFailure``, ``DiskFull``, ``OutOfMemory``,
``LockNotAvailable``, ``ProgramLimitExceeded``. A mirror that drops, redials and STOPS on those does
worse than base ``99493c58``:

* a multi-row INSERT cancelled by the server used to be split by ``_send``'s per-row fallback and
  every row landed; the branch stopped the batch, re-sent the same batch every cycle and copied
  nothing (6 fills against 0 over 3 cycles in the review's run);
* a queued row refused with ``DiskFull`` used to leave the connection alone (1 dial in 4 cycles);
  the branch redialled every cycle, the "redialled every cycle" failure the ``drain`` docstring
  records as fixed.

Only a connection class (SQLSTATE 08, 57P01 to 57P03, XX), a FATAL severity, or an error with no
SQLSTATE at all (the client or the socket) is a dead link.
"""
from __future__ import annotations

import psycopg
import pytest
from test_the_mirror_disagreed_with_the_ledger_it_copies import (
    _INSERT,
    OCC,
    SqlitePg,
    _dial,
    _mirror,
    _trade,
)

from tbot.storage.db import connect, migrate
from tbot.storage.postgres import _link_error


def _err(code: str) -> BaseException:
    return psycopg.errors.lookup(code)(f"test {code}")


# ------------------------------------------------------------------ the classifier itself
@pytest.mark.parametrize("code", [
    "57014",   # QueryCanceled: the statement timeout
    "40P01",   # DeadlockDetected
    "40001",   # SerializationFailure
    "54000",   # ProgramLimitExceeded (a row too big)
    "54011",   # TooManyColumns
    "53100",   # DiskFull
    "53200",   # OutOfMemory
    "53300",   # TooManyConnections
    "53400",   # ConfigurationLimitExceeded
    "55P03",   # LockNotAvailable
    "22001", "22P02", "23505", "23502", "42P01", "42703", "42501",
])
def test_a_server_answer_was_taken_for_a_dead_link(code):
    assert _link_error(_err(code)) is False, f"{code} is the server answering on a live link"


@pytest.mark.parametrize("code", [
    "08000", "08003", "08006", "08001", "08P01",          # connection exceptions
    "57P01", "57P02", "57P03",                            # admin shutdown, crash, cannot connect now
    "XX000", "XX001",                                     # internal error, data corrupted
])
def test_a_connection_class_error_was_taken_for_a_live_link(code):
    assert _link_error(_err(code)) is True, f"{code} is a connection-class error"


class _Fatal(Exception):
    """A server error whose own severity says the backend is gone (idle-in-transaction timeout
    25P03, idle session timeout 57P05): not in the connection classes, but FATAL ends the session."""

    def __init__(self, sqlstate: str, severity: str):
        super().__init__("terminating connection")
        self.sqlstate = sqlstate

        class _Diag:
            severity_nonlocalized = severity

        self.diag = _Diag()


def test_a_fatal_severity_was_taken_for_a_live_link():
    assert _link_error(_Fatal("25P03", "FATAL")) is True
    assert _link_error(_Fatal("57P05", "PANIC")) is True
    assert _link_error(_Fatal("25P03", "ERROR")) is False, "the same code at ERROR is an answer"


def test_the_client_and_the_socket_were_taken_for_a_live_link():
    """No SQLSTATE: the error did not come from the server. The three branches that carried the
    live failure of 20 Nov (class, OSError, words) each have a test of their own."""
    # class branch: a psycopg error with no sqlstate and none of the words
    assert _link_error(psycopg.OperationalError("something odd happened")) is True
    assert _link_error(psycopg.InterfaceError("something odd happened")) is True
    # OSError branch: the 10 s statement cut raises TimeoutError, a socket reset ConnectionResetError
    assert _link_error(TimeoutError("statement exceeded 10s; connection cut")) is True
    assert _link_error(ConnectionResetError("reset")) is True
    assert _link_error(BrokenPipeError()) is True
    assert _link_error(EOFError()) is True
    # words branch: an error class this module does not know, but a message the link speaks
    assert _link_error(RuntimeError("server closed the connection unexpectedly")) is True
    assert _link_error(RuntimeError("another command is already in progress")) is True
    assert _link_error(RuntimeError("could not send data to server: Can't assign requested address")) is True


def test_an_error_that_is_not_the_link_was_taken_for_it():
    assert _link_error(RuntimeError("boom")) is False
    assert _link_error(ValueError("bad value")) is False
    assert _link_error(psycopg.ProgrammingError("cannot adapt type 'X'")) is False
    assert _link_error(psycopg.DataError("a value")) is False


# ------------------------------------------------------------------ against the mirror
class _Answering(SqlitePg):
    """A live Postgres that answers a multi-row INSERT with ``QueryCanceled`` (the statement
    timeout) and every single-row INSERT with a normal answer."""

    def __init__(self, path, *, multi=None, single=None):
        super().__init__(path)
        self.multi, self.single = multi, single
        self.refusals = 0

    def run(self, sql, params):
        m = _INSERT.search(sql)
        if m is not None:
            cols = [c.strip() for c in m.group("cols").split(",")]
            rows = len(list(params or [])) // max(1, len(cols))
            code = self.multi if rows > 1 else self.single
            if code:
                self.refusals += 1
                raise _err(code)
        return super().run(sql, params)


@pytest.fixture()
def ledger(tmp_path):
    conn = connect(tmp_path / "t.sqlite3")
    migrate(conn)
    yield conn
    conn.close()


def test_a_cancelled_batch_was_taken_for_a_dead_link(ledger, tmp_path, monkeypatch):
    """Base copied all six fills over three cycles (the per-row fallback split the cancelled batch)
    on one connection. The branch before this fix copied none and dialled three times."""
    pg = _Answering(tmp_path / "pg.sqlite3", multi="57014")
    for i in range(6):
        _trade(ledger, OCC[i], i)
    dials = _dial(monkeypatch, pg)
    m = _mirror(tmp_path)

    for _ in range(3):
        m.mirror_local(ledger)

    assert pg.one("SELECT count(*) FROM fill")[0] == 6, "a cancelled batch was never split"
    assert pg.refusals > 0, "the fixture never cancelled a batch, so this proved nothing"
    assert dials["n"] == 1, f"{dials['n']} dials: a server answer dropped the connection"
    assert m.status()["connected"] is True


def test_a_disk_full_drain_redialled_every_cycle(ledger, tmp_path, monkeypatch):
    """Base: one dial in four cycles and the row stays queued. Before this fix: a dial a cycle and
    `connected` False."""
    pg = _Answering(tmp_path / "pg.sqlite3", multi="53100", single="53100")
    m = _mirror(tmp_path)
    monkeypatch.setattr(psycopg, "connect",
                        lambda *a, **k: (_ for _ in ()).throw(psycopg.OperationalError("down")))
    assert m.write("rejection", {"as_of": "x", "rule_code": "R3"}) is True
    m._retry_at = 0.0
    dials = _dial(monkeypatch, pg)

    for _ in range(4):
        m.drain()

    assert dials["n"] == 1, f"{dials['n']} dials in 4 cycles against a server that said DiskFull"
    assert pg.refusals >= 1
    assert m.status()["connected"] is True
    assert m.pending() == 1, "a row Postgres refused left the queue"


def test_a_server_that_answered_still_dropped_the_link_for_a_table_it_refused(
        ledger, tmp_path, monkeypatch):
    """A table-specific answer (ProgramLimitExceeded on one table) used to `_STOP` every table
    behind it; base `_SKIP`ped only that one."""
    pg = _Answering(tmp_path / "pg.sqlite3", multi="54000", single="54000")
    _trade(ledger, OCC[0], 0)
    _dial(monkeypatch, pg)
    m = _mirror(tmp_path)

    m.mirror_local(ledger)

    assert m._conn is not None and m.status()["connected"] is True
    assert pg.refusals >= 2, "more than one table was tried: the first answer did not stop the rest"
