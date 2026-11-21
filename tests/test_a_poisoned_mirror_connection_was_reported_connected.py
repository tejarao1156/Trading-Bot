"""A mirror connection poisoned on the wire was kept, and the page said "connected".

Live, 20 Nov 2026 (gap hunt OPS-1 = RULES-9, `docs/research/gap-hunt-2026-11-20/`
`refute-A.md` and `refute-B.md`): the last `mirrored 8 local rows to Postgres` was
17:05 ET, then the host slept twice and from 18:59 every statement failed with
`sending query and params failed ... Can't assign requested address` (132
times) and `another command is already in progress` (329 times) until the 21:33
restart. The network was up from 21:10, hundreds of HTTP 200 an hour, and the
same error went on. The same signature is in the log of four more nights
(29 Oct, 2 Nov, 17 Nov, 18 Nov), each ending at the 06:00 restart.

Cause: `_send`, `_apply_schema`, `_mirror_local` and `_drain` dropped the connection
only `if getattr(self._conn, "closed", False)`. psycopg does not reliably flip
`.closed` for every way a socket dies (the 27 Sep 2026 fix in `_query` says so
in its own comment), so `connect()`'s cheap check kept reusing the dead
connection, and `status()` read `connected` from the same flag.

These tests use a connection that is broken on the wire and whose `.closed` stays
False, which is the shape the live one had.
"""
from __future__ import annotations

import datetime as dt

import psycopg
import pytest
from test_the_mirror_disagreed_with_the_ledger_it_copies import (
    OCC,
    SqlitePg,
    _dial,
    _mirror,
    _trade,
)

from tbot.storage.db import connect, migrate
from tbot.storage.postgres import PostgresMirror

CANT_ASSIGN = ("sending query and params failed: could not send data to "
               "server: Can't assign requested address")
IN_PROGRESS = "sending query and params failed: another command is already in progress"


class _PoisonedPg(SqlitePg):
    """Healthy for the catalogue probes, then dead on the wire for the rest.

    `.closed` is never set: psycopg did not set it live either.
    """

    def __init__(self, path, message=CANT_ASSIGN, *, poison_ddl=False):
        super().__init__(path)
        self.message = message
        self.poisoned = True
        self.poison_ddl = poison_ddl
        self.inserts = 0
        self.ddl_attempts = 0
        self.closed_when_failed: list[bool] = []

    def run(self, sql, params):
        head = sql.strip().upper()
        if self.poisoned and "information_schema" not in sql and (
                "pg_index" not in sql):
            if head.startswith("INSERT"):
                self.inserts += 1
                self.closed_when_failed.append(self.closed)
                raise psycopg.OperationalError(self.message)
            if self.poison_ddl and (head.startswith("CREATE")
                                    or head.startswith("ALTER")):
                self.ddl_attempts += 1
                self.closed_when_failed.append(self.closed)
                raise psycopg.OperationalError(self.message)
        return super().run(sql, params)


@pytest.fixture()
def ledger(tmp_path):
    conn = connect(tmp_path / "t.sqlite3")
    migrate(conn)
    yield conn
    conn.close()


@pytest.mark.parametrize("message", [CANT_ASSIGN, IN_PROGRESS],
                         ids=["cant-assign", "command-in-progress"])
def test_a_poisoned_mirror_connection_was_reported_connected(
        ledger, tmp_path, monkeypatch, message):
    """The live defect: every statement failed, `.closed` stayed False, the
    connection was kept for hours and `connected` read true."""
    bad = _PoisonedPg(tmp_path / "bad.sqlite3", message)
    for i in range(3):
        _trade(ledger, OCC[i], i)
    dials = _dial(monkeypatch, bad)
    m = _mirror(tmp_path)

    m.mirror_local(ledger)

    s = m.status()
    assert bad.inserts >= 1, "the poisoned connection was never written to"
    assert bad.closed_when_failed and not any(bad.closed_when_failed), (
        "this test needs the live shape: the failure raised with .closed False")
    assert s["connected"] is False, (
        "every statement failed on the wire and status() still said connected")
    assert m._conn is None, "the poisoned connection was kept for the next cycle"
    assert "Can't assign" in (s["last_error"] or "") or "already in progress" in (
        s["last_error"] or ""), s["last_error"]
    assert dials["n"] == 1


def test_a_poisoned_connection_was_reused_by_the_next_cycle(
        ledger, tmp_path, monkeypatch):
    """The consequence: the next cycle must dial fresh, and the rows must then
    arrive without a restart (the live bot needed one)."""
    bad = _PoisonedPg(tmp_path / "bad.sqlite3")
    good = SqlitePg(tmp_path / "good.sqlite3")
    for i in range(3):
        _trade(ledger, OCC[i], i)
    dials = _dial(monkeypatch, bad, good)
    clock = {"t": 0.0}
    m = _mirror(tmp_path)
    m.clock = lambda: clock["t"]    # a drop holds the next dial off `retry_base_s` (review D2)

    m.mirror_local(ledger)
    assert good.one("SELECT count(*) FROM fill")[0] == 0
    clock["t"] += m.retry_base_s + 1.0
    m.mirror_local(ledger)

    assert dials["n"] == 2, "the second cycle reused the poisoned connection"
    assert good.one("SELECT count(*) FROM fill")[0] == 3, (
        "the rows did not arrive on the fresh connection")
    s = m.status()
    assert s["connected"] is True
    assert s["behind_rows"] == 0


def test_a_poisoned_batch_was_retried_one_row_at_a_time_on_a_dead_link(
        ledger, tmp_path, monkeypatch):
    """A link error is not a poison row: shredding the batch into one statement
    per row on a dead socket sends N more failing statements."""
    bad = _PoisonedPg(tmp_path / "bad.sqlite3")
    for i in range(6):
        _trade(ledger, OCC[i], i)
    _dial(monkeypatch, bad)
    m = _mirror(tmp_path)

    m.mirror_local(ledger)

    assert bad.inserts == 1, (
        f"{bad.inserts} INSERTs went to a dead link; one failure must stop the "
        "stage")


def test_a_poisoned_queue_drain_kept_the_connection(
        ledger, tmp_path, monkeypatch):
    """`drain` had the same `.closed`-only check."""
    bad = _PoisonedPg(tmp_path / "bad.sqlite3", IN_PROGRESS)
    m = _mirror(tmp_path)
    monkeypatch.setattr(psycopg, "connect",
                        lambda *a, **k: (_ for _ in ()).throw(
                            psycopg.OperationalError("down")))
    assert m.write("rejection", {"as_of": "x", "rule_code": "R3"}) is True
    assert m.pending() == 1
    m._retry_at = 0.0
    _dial(monkeypatch, bad)

    m.drain()

    assert m.status()["connected"] is False
    assert m._conn is None
    assert m.pending() == 1, "a row Postgres never accepted left the queue"


def test_a_poisoned_schema_script_kept_the_connection(tmp_path, monkeypatch):
    """`_apply_schema` caught each statement's error and went on with the next
    one on the same dead connection, `.closed` still False."""
    bad = _PoisonedPg(tmp_path / "bad.sqlite3", poison_ddl=True)
    _dial(monkeypatch, bad)
    m = _mirror(tmp_path)
    assert m.connect() is True

    m.apply_schema("CREATE TABLE IF NOT EXISTS a (x INTEGER);\n"
                   "CREATE TABLE IF NOT EXISTS b (x INTEGER);\n"
                   "CREATE TABLE IF NOT EXISTS c (x INTEGER);")

    assert m.status()["connected"] is False
    assert m._conn is None
    assert bad.ddl_attempts == 1, (
        f"{bad.ddl_attempts} CREATE statements were sent on a dead link")


def test_a_row_refusal_does_not_drop_a_working_connection(
        ledger, tmp_path, monkeypatch):
    """The other side of the rule: Postgres answering "no" about one row is a
    live link. Only link errors drop the connection."""
    pg = SqlitePg(tmp_path / "pg.sqlite3")
    for i in range(2):
        _trade(ledger, OCC[i], i)
    pg.refuse[("fill", 1)] = psycopg.errors.NumericValueOutOfRange("too big")
    _dial(monkeypatch, pg)
    m = _mirror(tmp_path)

    m.mirror_local(ledger)

    assert m._conn is not None, "a refused row dropped a healthy connection"
    assert m.status()["connected"] is True


def test_the_mirror_did_not_say_how_long_since_a_row_arrived(
        ledger, tmp_path, monkeypatch):
    """`last_write_at` is served already; the age is what the page needs, so a
    stall of four hours does not have to be read off a timestamp."""
    pg = SqlitePg(tmp_path / "pg.sqlite3")
    _trade(ledger, OCC[0], 0)
    _dial(monkeypatch, pg)
    m = _mirror(tmp_path)
    assert m.status()["last_write_age_s"] is None, "never written is not age 0"

    m.mirror_local(ledger)
    first = m.status()
    assert first["last_write_at"] is not None
    assert 0.0 <= first["last_write_age_s"] < 5.0

    later = dt.datetime.fromisoformat(first["last_write_at"]) + dt.timedelta(
        hours=4)
    m.wall_now = lambda: later
    assert m.status()["last_write_age_s"] == pytest.approx(4 * 3600, abs=1.0)


def test_an_unkeyed_table_held_behind_rows_above_zero_for_ever(
        ledger, tmp_path, monkeypatch):
    """Live: `gex_levels` has no unique index in Postgres, is never copied, and
    held `behind_rows` at 15,076 for ever, so "behind" could not reach 0 and a
    real stall hid in the permanent floor. The unkeyed rows are named, not
    summed into the number that means "waiting to be copied"."""
    from tbot.storage.trades import record_rejection

    pg = SqlitePg(tmp_path / "pg.sqlite3")
    _dial(monkeypatch, pg)
    for i in range(5):
        record_rejection(ledger, as_of=dt.datetime(2026, 9, 22, 14, i,
                                                   tzinfo=dt.UTC),
                         rule_code="R3", detail=f"spread {i}")
    _trade(ledger, OCC[0], 1)
    real = pg.unique

    def without_rejection():
        u = real()
        u.pop("rejection", None)
        return u

    pg.unique = without_rejection
    m = _mirror(tmp_path)

    m.mirror_local(ledger)

    s = m.status()
    assert "rejection" in s["unkeyed"], "the table is not named as unkeyed"
    assert s["behind"].get("rejection") == 5, "the per-table figure is kept"
    assert s["behind_unkeyed"] == {"rejection": 5}, s["behind_unkeyed"]
    assert s["behind_unkeyed_rows"] == 5
    assert s["behind_rows"] == 0, (
        "rows of a table that can never be copied were summed into the number "
        "that must fall to 0 when the mirror has caught up")


def test_the_mirror_class_has_no_import_of_psycopg_at_module_scope():
    """`postgres.py` imports psycopg lazily (an absent driver turns the mirror
    off, it does not break the boot). The link test must not break that."""
    import pathlib

    import tbot.storage.postgres as module
    top = [line for line in pathlib.Path(module.__file__).read_text().splitlines()
           if line.startswith(("import psycopg", "from psycopg"))]
    assert top == [], top
    assert isinstance(PostgresMirror(dsn=None, enabled=False), PostgresMirror)
