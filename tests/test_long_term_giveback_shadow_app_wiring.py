"""LONG-TERM-GIVEBACK-SHADOW (10 Nov 2026): ``Application._record_long_term_giveback_shadow``
reads ``Engine.long_term_giveback_shadows()`` (one entry per open lot, F7, 24 Nov 2026) and persists each through the real recorder --
never recomputes anything, never touches a real order.

A lightweight unit test of the wiring method itself (the engine-side mechanics are proven in
``tests/test_engine_long_term_exit_snapshot.py``; the recorder's own behaviour in
``tests/test_long_term_giveback_shadow.py``) -- a stand-in with just ``.conn``/``.engine``
duck-typed, the same way ``Application``'s other thin per-cycle hooks are usually unit-tested
apart from a full ``build()`` scaffold.
"""
import datetime as dt
import types

import pytest

from tbot.app import Application
from tbot.paper_trading.learning.long_term_giveback_shadow import giveback_shadow_rows
from tbot.risk.exits import GivebackReading
from tbot.storage.db import connect, migrate

OPENED = dt.datetime(2026, 11, 9, 14, 48, 3, tzinfo=dt.UTC)
NOW = OPENED + dt.timedelta(minutes=5)


@pytest.fixture()
def ledger(tmp_path):
    conn = connect(tmp_path / "tbot.sqlite3")
    migrate(conn)
    yield conn
    conn.close()


def _fake_app(conn, snapshot):
    """``snapshot`` is one lot's entry, or ``None`` for a cycle with no ``long_term`` lot."""
    entries = [] if snapshot is None else [snapshot]
    return types.SimpleNamespace(
        conn=conn, engine=types.SimpleNamespace(long_term_giveback_shadows=lambda: entries))


def test_no_snapshot_this_cycle_writes_nothing(ledger):
    app = _fake_app(ledger, None)
    Application._record_long_term_giveback_shadow(app, NOW)
    assert giveback_shadow_rows(ledger) == []


def test_no_connection_yet_is_a_no_op():
    app = types.SimpleNamespace(conn=None, engine=types.SimpleNamespace(
        long_term_giveback_shadows=lambda: pytest.fail("must not be read with no connection")))
    Application._record_long_term_giveback_shadow(app, NOW)  # must not raise


def test_a_real_snapshot_is_persisted_through_the_real_recorder(ledger):
    reading = GivebackReading(fired=False, bid=9.40, previous_bid=9.30, peak_bid=9.40,
                              armed=True, eligible=True, why="", sell_at=None)
    snapshot = {"occ_symbol": "TSLA261127C00395000", "opened_at": OPENED, "venue": "webull",
               "price_paid": 9.00, "quantity": 1, "reading": reading}
    app = _fake_app(ledger, snapshot)
    Application._record_long_term_giveback_shadow(app, NOW)
    [row] = giveback_shadow_rows(ledger)
    assert row["occ_symbol"] == "TSLA261127C00395000"
    assert row["last_bid"] == 9.40
    assert row["armed"] == 1
