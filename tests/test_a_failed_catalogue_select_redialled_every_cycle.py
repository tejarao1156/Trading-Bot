"""S3-2 (21 Nov 2026, wave 3): a server that answers a catalogue probe with an error was redialled every cycle.

``PostgresMirror._query`` closed the link on ANY exception from a probe, with no hold-off. After the OPS-1 fix
(``_execute`` drops a link only when the statement shows a dead link, and holds the dial off ``retry_base_s``), that
blanket ``close()`` was the last place that called a server that ANSWERED a dead link. A server that fails every
catalogue probe at ERROR severity (a permission error, or a statement timeout ``57014`` on ``information_schema``
under load) was therefore redialled every cycle, and each new connection re-applied the WHOLE remembered schema, about
106 statements: measured on the repo's fake server, 18 s of the 21 s stage at 0.17 s a statement, every cycle, and
nothing copied. (The W2-LEARN review saw 31 dials in 300 s: 10 s cycles. Live cycles are 60 s: 5 dials in 300 s, with
the same 106 statements each.)

The fix keeps the link on a server answer and holds only the probe off for ``retry_base_s``. The tests below run the
whole mirror (``apply_schema`` at boot, then ``mirror_local`` and ``drain`` every cycle) against a fake server, the
real classifier and the real hold-off. Tests are named after the mistake.
"""
from __future__ import annotations

import logging
import math
import re
from collections import Counter

import psycopg
import pytest
from test_a_fatal_server_answer_redialled_forever_through_the_full_mirror import _answer
from test_the_mirror_disagreed_with_the_ledger_it_copies import (
    OCC,
    UNREACHABLE,
    SqlitePg,
    _dial,
    _full_schema,
    _trade,
)

from tbot.storage import postgres as pgmod
from tbot.storage.db import connect, migrate
from tbot.storage.postgres import PostgresMirror
from tests.test_p21w2_migration_v23 import _make_v22

PER_STATEMENT_S = 0.17
ERROR_42501 = _answer("42501", "ERROR")          # permission denied: a server answer on a live link


class _FailsSome(SqlitePg):
    """A Postgres that answers some statements with ``error``. ``scope``: ``probes`` (the two catalogue SELECTs),
    ``identity`` (the data probe of ``_same_ledger``) or ``every`` (every statement). Stops failing at ``heal_at``."""

    def __init__(self, path, clock, error, *, scope="probes", heal_at=None):
        super().__init__(path, clock=clock, per_statement_s=PER_STATEMENT_S)
        self.error, self.scope, self.heal_at = error, scope, heal_at
        self.refused = 0

    def failing(self, sql: str) -> bool:
        if self.heal_at is not None and self.clock["t"] >= self.heal_at:
            return False
        if self.scope == "every":
            return True
        if self.scope == "probes":
            return "information_schema.columns" in sql or "pg_index" in sql
        return sql.lstrip().upper().startswith('SELECT "') and ' WHERE "' in sql

    def run(self, sql, params):
        if self.failing(sql):
            self.statements.append(sql)
            self.clock["t"] += self.per_statement_s
            self.refused += 1
            raise self.error
        return super().run(sql, params)


@pytest.fixture()
def ledger(tmp_path):
    conn = connect(tmp_path / "t.sqlite3")
    migrate(conn)
    for i in range(3):
        _trade(conn, OCC[i], i)
    yield conn
    conn.close()


def _setup(tmp_path, monkeypatch, *, scope="probes", error=ERROR_42501, heal_at=None, v22=False):
    clock = {"t": 0.0}
    pg = _FailsSome(tmp_path / "pg.sqlite3", clock, error, scope=scope, heal_at=heal_at)
    if v22:
        _make_v22(pg.db)
    dials = _dial(monkeypatch, pg)
    mirror = PostgresMirror(dsn=UNREACHABLE, queue_path=tmp_path / "q.db", clock=lambda: clock["t"],
                            stage_clock=lambda: clock["t"])
    return clock, pg, dials, mirror


def _cycles(mirror, ledger, clock, *, cycle_s, cycles):
    """The loop's mirror stage: ``mirror_local`` then ``drain`` when the queue has rows, one per cycle."""
    for _ in range(cycles):
        mirror.mirror_local(ledger)
        if mirror.pending():
            mirror.drain()
        clock["t"] += cycle_s


def _n_declared() -> int:
    return len(pgmod._statements(_full_schema()))


# ============================================================ the whole mirror against a failing probe
@pytest.mark.parametrize("scope", ["probes", "every"])
@pytest.mark.parametrize("cycle_s,cycles", [(10.0, 30), (60.0, 5)], ids=["10s-cycles", "60s-cycles"])
def test_a_failed_catalogue_select_redialled_every_cycle(ledger, tmp_path, monkeypatch, scope, cycle_s, cycles):
    clock, pg, dials, mirror = _setup(tmp_path, monkeypatch, scope=scope)
    mirror.apply_schema(_full_schema())                                  # boot, as app.build does
    _cycles(mirror, ledger, clock, cycle_s=cycle_s, cycles=cycles)

    holds = 1 + math.ceil(cycles * cycle_s / mirror.retry_base_s)
    assert dials["n"] == 1, (f"{dials['n']} dials in {cycles} cycles of {cycle_s:.0f} s against a server that "
                             "answered every catalogue probe with an error: the link was dropped and redialled")
    assert len(pg.statements) <= _n_declared() + 2 + holds, (
        f"{len(pg.statements)} statements: the schema was re-applied on a new connection")
    status = mirror.status()
    assert status["connected"] is True, "a link the server answered on was reported down"
    assert status["last_statement_ok"] is True
    assert len(status["stalled"]) == len(pgmod.LEDGER_TABLES), "the tables the mirror cannot read the catalogue for are not named"
    reasons = list(status["stalled"].values())
    assert any("could not read what Postgres has" in why for why in reasons), reasons
    assert all("could not read what Postgres has" in why or why.startswith("waiting on") for why in reasons), reasons
    assert status["behind_rows"] > 0, "unread is not caught up: the rows behind are counted from local disk"
    assert pg.one("SELECT count(*) FROM fill")[0] == 0, "fixture: nothing may have been copied"


def test_a_healed_server_got_the_trade_record_after_the_hold(ledger, tmp_path, monkeypatch):
    """The probe is asked again after the hold; once it answers the copy resumes on the SAME connection."""
    clock, pg, dials, mirror = _setup(tmp_path, monkeypatch, heal_at=100.0)
    _cycles(mirror, ledger, clock, cycle_s=60.0, cycles=6)
    assert dials["n"] == 1
    assert pg.one("SELECT count(*) FROM fill")[0] == 3, "the held probe was never asked again"
    status = mirror.status()
    assert status["stalled"] == {} and status["behind_rows"] == 0


# ============================================================ the probe itself
def _connected(tmp_path, monkeypatch, **kw):
    clock, pg, dials, mirror = _setup(tmp_path, monkeypatch, **kw)
    assert mirror.connect() is True
    return clock, pg, dials, mirror


def test_a_server_error_on_the_probe_closed_a_healthy_link(tmp_path, monkeypatch):
    _clock, _pg, dials, mirror = _connected(tmp_path, monkeypatch)
    assert mirror._columns_in_postgres() is None
    assert mirror._conn is not None and mirror.status()["connected"] is True, "the answered link was closed"
    assert mirror.status()["last_statement_ok"] is True
    assert dials["n"] == 1 and mirror.last_error and mirror.last_error.startswith("probe:")


def test_the_probe_was_retried_inside_its_hold(tmp_path, monkeypatch):
    clock, pg, _dials, mirror = _connected(tmp_path, monkeypatch)
    assert mirror._columns_in_postgres() is None
    assert "asked again in 60 s" in mirror._probe_wait_note("columns", "unique"), "the panel is not told when it is asked again"
    asked = len(pg.statements)
    clock["t"] = 30.0
    assert mirror._columns_in_postgres() is None
    assert len(pg.statements) == asked, "the probe was sent again inside its hold-off"
    assert mirror.last_error.startswith("probe:"), "a held probe overwrote the reason on the panel"
    clock["t"] = mirror.retry_base_s + 1.0
    assert mirror._columns_in_postgres() is None
    assert len(pg.statements) == asked + 1, "the probe was not asked again once its hold-off ended"


def test_a_probe_hold_survived_a_new_dial(tmp_path, monkeypatch):
    """A fresh backend deserves a fresh probe: ``connect`` clears the holds with the cached catalogue."""
    _clock, pg, _dials, mirror = _connected(tmp_path, monkeypatch)
    assert mirror._columns_in_postgres() is None
    assert mirror._probe_hold, "the failed probe set no hold"
    mirror.close()
    assert mirror.connect() is True
    assert mirror._probe_hold == {}, "a hold from the old connection outlived it"
    asked = len(pg.statements)
    mirror._columns_in_postgres()
    assert len(pg.statements) == asked + 1


def test_a_link_error_on_the_probe_was_held_off_twice(tmp_path, monkeypatch, caplog):
    """An error that shows a DEAD link is dropped once, by ``_execute``, with D2's hold-off: one WARNING, one
    ``retry_base_s``. ``_query`` must not drop or hold it a second time."""
    error = psycopg.OperationalError("server closed the connection unexpectedly")      # no SQLSTATE: a link error
    _clock, _pg, _dials, mirror = _connected(tmp_path, monkeypatch, error=error)
    with caplog.at_level(logging.WARNING, logger="tbot.storage.postgres"):
        assert mirror._columns_in_postgres() is None
    assert mirror._conn is None
    assert mirror.status()["retry_in_s"] == pytest.approx(mirror.retry_base_s)
    assert len([r for r in caplog.records if "Postgres mirror lost" in r.getMessage()]) == 1


class _FetchFails:
    """A connection whose statement runs and whose RESULT read fails as a dead socket would: the error is raised
    outside ``_execute``, where nothing has dropped the link or held the dial off."""

    closed = False

    class _Cursor:
        def __enter__(self):
            return self

        def __exit__(self, *_exc):
            return False

        def execute(self, sql, params=None):
            return None

        def fetchall(self):
            raise psycopg.OperationalError("server closed the connection unexpectedly")

    def cursor(self):
        return self._Cursor()


def test_a_link_error_outside_execute_was_not_held_off(caplog):
    """The mistake the blanket ``close()`` hid: a link error raised by the cursor (not by ``_execute``) was closed
    with no hold-off, so the next cycle redialled at once."""
    now = {"t": 0.0}
    mirror = PostgresMirror(dsn=UNREACHABLE, enabled=True, clock=lambda: now["t"])
    mirror._conn = _FetchFails()
    mirror._was_connected = True
    with caplog.at_level(logging.WARNING, logger="tbot.storage.postgres"):
        assert mirror._query("SELECT 1", hold="columns") is None
    assert mirror._conn is None
    assert mirror.status()["retry_in_s"] == pytest.approx(mirror.retry_base_s), "the dial was not held off"
    assert len([r for r in caplog.records if "Postgres mirror lost" in r.getMessage()]) == 1


# ============================================================ the coupling: unasked is never "done"
def test_a_probe_that_was_never_answered_marked_the_schema_done(ledger, tmp_path, monkeypatch):
    """``_add_missing_columns`` returned ``not out_of_time and not link_down`` when the probe gave nothing. That was
    False only because ``_query`` had closed the link. With the link kept it would be True, the schema script would be
    recorded DONE for the connection, and the column catch-up (the ALTERs) would never run again on it."""
    clock, pg, dials, mirror = _setup(tmp_path, monkeypatch, heal_at=100.0, v22=True)
    _cycles(mirror, ledger, clock, cycle_s=60.0, cycles=1)
    assert mirror._schema_done == set(), "the schema was recorded done though the columns were never read"
    _cycles(mirror, ledger, clock, cycle_s=60.0, cycles=3)
    assert dials["n"] == 1
    alters = [s for s in pg.statements if s.strip().upper().startswith("ALTER TABLE")]
    assert len(alters) == 9, f"the nine v23 columns were not added after the probe recovered: {len(alters)}"
    assert len(mirror._schema_done) == 1


# ============================================================ the other probes and the single-row write
def test_a_table_identity_probe_failed_every_cycle_forever(ledger, tmp_path, monkeypatch):
    """``_same_ledger`` asks one row of a DATA table through ``_query``. A server error there closed the link too."""
    clock, pg, dials, mirror = _setup(tmp_path, monkeypatch, scope="identity")
    mirror.apply_schema(_full_schema())
    _cycles(mirror, ledger, clock, cycle_s=10.0, cycles=30)
    assert dials["n"] == 1, f"{dials['n']} dials: a refused identity probe dropped the link"
    # Counted PER PROBED TABLE (review S2): in this fixture only option_contract is ever probed, because the tables
    # that need it are "waiting on" it, so a bound over every identity table (9 x 6 = 54) let the missing hold
    # through (mutant M19: 30 probes in 300 s against 5 with the hold).
    per_table = Counter(m.group(1) for sql in pg.statements
                        if sql.lstrip().startswith('SELECT "') and (m := re.search(r'FROM "(\w+)" WHERE "', sql)))
    assert per_table, "premise: no identity probe was sent, so the test cannot show the hold"
    bound = 1 + math.ceil(300 / mirror.retry_base_s)           # one probe per hold-off, and the first
    assert all(n <= bound for n in per_table.values()), (
        f"identity probes per table in 300 s (at most {bound}): {dict(per_table)}: not held off per table")
    assert sum(per_table.values()) == pg.refused, "a refused statement that is not an identity probe"
    assert mirror.status()["connected"] is True


def test_a_single_row_write_closed_a_healthy_link_on_a_server_refusal(tmp_path, monkeypatch):
    """``write`` (the settings table's path) also closed the link on any error and enqueued the row."""
    clock = {"t": 0.0}
    pg = SqlitePg(tmp_path / "pg.sqlite3", clock=clock)
    pg.refuse[("rejection", "R3")] = psycopg.errors.NumericValueOutOfRange("too big")
    dials = _dial(monkeypatch, pg)
    mirror = PostgresMirror(dsn=UNREACHABLE, queue_path=tmp_path / "q.db", clock=lambda: clock["t"])
    for _ in range(5):
        assert mirror.write("rejection", {"as_of": "a", "rule_code": "R3", "recorded_at": "b"}) is True
        clock["t"] += 10.0
    assert dials["n"] == 1, f"{dials['n']} dials in 5 writes against a server that refused the row"
    assert mirror.pending() == 5, "a refused row was not queued"
    assert mirror.status()["connected"] is True
