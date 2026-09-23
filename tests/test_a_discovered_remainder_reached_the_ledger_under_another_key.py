"""The book and the ledger filed one discovered fill under two different keys.

`Engine._book_discovered` books the *delta* of a venue's cumulative fill under
``{base}:{leg}:{cumulative}``, so a remainder that fills after the cycle is a
new key and is booked exactly once. It then handed the order to
``record_order``, which wrote every fill under ``{base}:{leg}`` -- unqualified,
``ON CONFLICT DO NOTHING``. Two consequences, both reproduced by three
independent refuters on 2026-09-22 (BLIND-RUN-A survivors 0 and 57):

* PARTIAL_FILLED 1 of 2, then FILLED 2 of 2: the live book went to 2, and the
  second delta's ledger row collided with the first on ``{base}:0`` and was
  dropped. ``record_order`` still returned True. The ledger held 1.
* Any restart after the first report: ``rebuild_portfolio`` replayed the stored
  key ``{base}:0``, which ``_unbooked_deltas`` reads as "the whole cumulative
  is booked", so the remainder the venue reported next was a delta of zero and
  was never booked at all.

Either way the book held 1 while Webull held 2. ``_run_exits`` and the
protective sell are sized off the book, so the second contract sat at the
venue with nothing managing it until expiry, and nothing logged it.

Replay must be pure: the rebuilt book has to be the live book.
"""
import datetime as dt
from dataclasses import replace

import pytest

from tbot.engine import VENUE_FILL_KEY_PREFIX
from tbot.risk.portfolio import Portfolio
from tbot.storage.db import connect, migrate
from tbot.storage.trades import (
    load_fills,
    order_key_for,
    rebuild_portfolio,
    record_order,
)
from tests.test_venue_discovery import (
    OCC,
    OPEN,
    ScriptedVenue,
    engine_for,
    foreign_order,
    quote,
    snapshot_of,
)

COID = "c0ffee" * 5 + "ab"
BASE = f"{VENUE_FILL_KEY_PREFIX}|webull|{COID}"


@pytest.fixture()
def ledger(tmp_path):
    conn = connect(tmp_path / "tbot.sqlite3")
    migrate(conn)
    yield conn
    conn.close()


def _partial_then_whole():
    partial = foreign_order(order_id=COID, qty=1, price=1.42)
    whole = replace(partial, fills=[replace(partial.fills[0], quantity=2)])
    return partial, whole


def _cycle(ledger, pf: Portfolio, reported, minute: int):
    """One process's reconcile of one venue report, wired as `app.py` wires it."""
    eng = engine_for(ScriptedVenue(extra=[reported], clock=OPEN), portfolio=pf,
                     snapshot=snapshot_of(quote()),
                     on_order=lambda o: record_order(ledger, o),
                     known_order_key=lambda oid: order_key_for(ledger, oid))
    return eng.tick(OPEN + dt.timedelta(minutes=minute))


def test_a_discovered_remainder_reaches_the_ledger_under_the_key_the_book_used(
        ledger):
    """Variant (a): both reports in one process. The ledger lost the delta."""
    partial, whole = _partial_then_whole()
    pf = Portfolio(starting_cash=2000.0)

    _cycle(ledger, pf, partial, 0)
    _cycle(ledger, pf, whole, 1)
    assert pf.positions[OCC].quantity == 2

    rows = load_fills(ledger)
    assert sorted(k for _oid, k, _f in rows) == sorted(pf.booked_under(BASE)), (
        "the ledger filed a fill under a key the book never used, so a replay "
        "cannot reproduce the book")
    assert sum(f.quantity for _oid, _k, f in rows) == 2, (
        "the remainder's ledger row collided with the partial's and was "
        "dropped: the book holds 2 and the ledger holds 1")

    replayed = rebuild_portfolio(ledger, 2000.0)
    assert replayed.positions[OCC].quantity == 2
    assert replayed.cash == pytest.approx(pf.cash)


def test_a_discovered_remainder_survives_a_restart(ledger):
    """Variant (b): a restart between the partial and the completion."""
    partial, whole = _partial_then_whole()

    # --- process A sees 1 of 2 and dies.
    _cycle(ledger, Portfolio(starting_cash=2000.0), partial, 0)

    # --- process B replays the ledger, then the venue reports 2 of 2.
    pf = rebuild_portfolio(ledger, 2000.0)
    assert pf.positions[OCC].quantity == 1
    result = _cycle(ledger, pf, whole, 5)

    assert pf.positions[OCC].quantity == 2, (
        "the replayed key read as the whole cumulative, so the contract that "
        "filled after the restart was never booked: the book holds 1 while "
        "the venue holds 2")
    assert any("VENUE FILL" in line for line in result.discovered)
    # And the next restart agrees with this one.
    assert rebuild_portfolio(ledger, 2000.0).positions[OCC].quantity == 2


def test_the_same_cumulative_after_a_restart_is_still_booked_once(ledger):
    """The other direction: a report already in the ledger stays a no-op.

    Every cycle re-reads the venue's history, so after every restart the
    ordinary case is the same cumulative arriving again. Qualifying the ledger
    key must not turn that into a second position.
    """
    _partial, whole = _partial_then_whole()
    _cycle(ledger, Portfolio(starting_cash=2000.0), whole, 0)

    pf = rebuild_portfolio(ledger, 2000.0)
    cash = pf.cash
    for minute in (5, 6, 7):
        result = _cycle(ledger, pf, whole, minute)
        assert result.discovered == []

    assert pf.positions[OCC].quantity == 2
    assert pf.cash == pytest.approx(cash)
    assert len(load_fills(ledger)) == 1
    assert rebuild_portfolio(ledger, 2000.0).positions[OCC].quantity == 2


def test_the_venue_fill_line_named_a_key_the_book_does_not_hold(ledger):
    """The audit line said ``booked as {base}:0``; the book held ``{base}:0:2``."""
    partial, whole = _partial_then_whole()
    pf = Portfolio(starting_cash=2000.0)
    _cycle(ledger, pf, partial, 0)
    result = _cycle(ledger, pf, whole, 1)

    lines = [line for line in result.discovered if "booked as" in line]
    assert len(lines) == 1, result.discovered
    named = lines[0].split("booked as ", 1)[1].split()[0]
    assert pf.has_fill(named), (
        f"the VENUE FILL line names {named!r}, a key the book does not hold")
