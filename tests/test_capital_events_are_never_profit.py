"""Money added is never profit; money taken out is never a loss (CAPITAL-CORE).

``docs/audit/research/capital-ledger.md`` sections 3 and 4.1. A deposit, a
withdrawal and a reserve release move the cash, the reserve and the float. None
of them may touch realised P&L, the per-day tables, the round trips, the win
rate, or the dollars a losing day is measured in. That is the whole of "money
added is never profit", and it holds by construction -- the events live in their
own table and in their own fields of the book -- so these tests pin the
construction.

Each test is named after the mistake it prevents and was watched to fail with
that mistake reinstated.
"""
from __future__ import annotations

import datetime as dt

import pytest

from tbot.risk.losing_streak import losing_streak
from tbot.risk.portfolio import Portfolio
from tbot.storage.capital import load_capital_events, record_capital_events
from tbot.storage.db import connect, migrate
from tbot.storage.roundtrips import pnl_summary, read_round_trips
from tbot.storage.trades import rebuild_portfolio
from tests._capital_support import (
    OCC_A,
    OCC_B,
    SUNDAY_NOON,
    UTC,
    applied,
    fill,
    round_trip,
    stored_event,
)
from tests.test_readiness_reads_the_ledger import OCC, _fill


@pytest.fixture()
def ledger(tmp_path):
    conn = connect(tmp_path / "tbot.sqlite3")
    migrate(conn)
    return conn


MON = dt.date(2026, 9, 28)
TUE = dt.date(2026, 9, 29)
NOW = dt.datetime(2026, 10, 4, 15, 0, tzinfo=UTC)


def _facts(pf: Portfolio) -> dict:
    """Every number a profit-and-loss reader takes off a book."""
    b = pf.book
    return {"realised_pnl": b.realised_pnl, "fees_paid": b.fees_paid,
            "by_day": dict(b.realised_by_day), "fees_by_day": dict(b.fees_by_day),
            "friction_by_day": dict(b.friction_by_day),
            "positions": {o: (p.realised, p.last_round_trip, p.fees_paid)
                          for o, p in b.positions.items()}}


def test_a_deposit_was_counted_as_profit():
    pf = Portfolio(starting_cash=1000.0)
    round_trip(pf, OCC_A, paid=1.00, sold=1.50, day=MON)           # +$50 realised
    before = _facts(pf)
    assert pf.reserve == pytest.approx(50.0)

    assert pf.apply_capital_event(
        applied("deposit", 13582, recorded_at=SUNDAY_NOON))

    assert _facts(pf) == before, "a deposit moved a profit-and-loss figure"
    assert pf.cash == pytest.approx(1050.0 + 135.82)
    assert pf.reserve == pytest.approx(50.0), (
        "a deposit that reaches the sweep becomes banked profit: the reserve "
        "would read 185.82 and the float would stay at 1,000")
    assert pf.float_amount == pytest.approx(1135.82)
    assert pf.float_equity(None) == pytest.approx(1135.82)


def test_a_withdrawal_was_counted_as_a_loss():
    pf = Portfolio(starting_cash=1000.0)
    round_trip(pf, OCC_A, paid=1.50, sold=1.00, day=MON)           # -$50 realised
    cfg = {"consecutive_loss_days": 1, "consecutive_loss_day_fraction": 0.04}
    before_streak = losing_streak(pf, cfg).as_json()["days"]
    lost_before = -(pf.realised_on(MON) - pf.fees_on(MON))
    before = _facts(pf)

    pf.apply_capital_event(applied("withdrawal", 20000, recorded_at=SUNDAY_NOON))

    assert _facts(pf) == before
    assert -(pf.realised_on(MON) - pf.fees_on(MON)) == lost_before == pytest.approx(50.0), (
        "the kill switch's numerator moved when money was taken out")
    days = losing_streak(pf, cfg).as_json()["days"]
    assert [d["lost"] for d in days] == [d["lost"] for d in before_streak] == [50.0], (
        "a withdrawal changed the dollars a losing day lost")
    assert pf.day_loss_fraction(MON, equity=pf.float_equity(None)) > 0.0


def test_a_withdrawal_manufactured_a_losing_day():
    """No fill, no day: an event on its own adds no row to the by-day tables."""
    pf = Portfolio(starting_cash=1000.0)
    pf.apply_capital_event(applied("withdrawal", 50000, recorded_at=SUNDAY_NOON))
    pf.apply_capital_event(applied("deposit", 70000, recorded_at=SUNDAY_NOON))
    assert dict(pf.realised_by_day) == {} == dict(pf.fees_by_day)
    cfg = {"consecutive_loss_days": 1, "consecutive_loss_day_fraction": 0.01}
    assert losing_streak(pf, cfg).as_json()["traded_days"] == 0


def test_a_fill_after_a_deposit_banked_the_deposit_as_profit():
    """The `apply_fill` rebuild trap (red team, medium).

    ``Portfolio.apply_fill`` publishes the finished book with a fresh
    ``Book(...)`` built by keyword (``tests/test_merge_gaps.py`` pins the text
    ``self._book = Book(``, so a ``replace()`` cannot be used). If that
    construction drops ``float_amount`` and ``capital``, the next fill reverts
    the float to its opening value, the sweep sees ``equity - float`` = the
    deposit, and a deposit becomes banked profit. A $100 deposit followed by a
    zero-P&L round trip must leave the reserve at zero and the float at 1,100.
    """
    pf = Portfolio(starting_cash=1000.0)
    pf.apply_capital_event(applied("deposit", 10000, recorded_at=SUNDAY_NOON))
    assert pf.float_amount == pytest.approx(1100.0)

    round_trip(pf, OCC_A, paid=1.00, sold=1.00, day=MON)           # zero P&L

    assert pf.reserve == pytest.approx(0.0, abs=1e-9)
    assert pf.float_amount == pytest.approx(1100.0)
    assert [c.kind for c in pf.book.capital] == ["deposit"], (
        "the applied events were dropped by the fill, so a restart-free replay "
        "would apply the deposit a second time")
    assert pf.contributed == pytest.approx(1100.0)


def test_a_release_was_counted_as_a_profit_when_a_fill_followed():
    pf = Portfolio(starting_cash=1000.0)
    round_trip(pf, OCC_A, paid=1.00, sold=2.00, day=MON)           # +$100, swept
    assert pf.reserve == pytest.approx(100.0)
    pf.apply_capital_event(applied("reserve_release", 10000, recorded_at=SUNDAY_NOON))
    assert pf.reserve == pytest.approx(0.0, abs=1e-9)
    assert pf.float_amount == pytest.approx(1100.0)

    round_trip(pf, OCC_B, paid=1.00, sold=1.00, day=TUE)

    assert pf.reserve == pytest.approx(0.0, abs=1e-9)
    assert pf.float_amount == pytest.approx(1100.0)
    assert pf.realised_pnl == pytest.approx(100.0)


def _two_trips(conn) -> None:
    _fill(conn, occ=OCC, key="in1", qty=1, price=1.00,
          at=dt.datetime(2026, 9, 28, 14, 0, tzinfo=UTC))
    _fill(conn, occ=OCC, key="out1", qty=-1, price=1.50,
          at=dt.datetime(2026, 9, 28, 15, 0, tzinfo=UTC))
    _fill(conn, occ=OCC, key="in2", qty=1, price=2.00,
          at=dt.datetime(2026, 9, 29, 14, 0, tzinfo=UTC))
    _fill(conn, occ=OCC, key="out2", qty=-1, price=1.60,
          at=dt.datetime(2026, 9, 29, 15, 0, tzinfo=UTC))


def test_a_capital_row_was_counted_as_a_trade(ledger):
    """The trade reader, the headline and the win rate never see the table."""
    _two_trips(ledger)
    trips_before, orphans_before = read_round_trips(ledger)
    summary_before = pnl_summary(trips_before, now=NOW)

    record_capital_events(ledger, [
        stored_event(kind="deposit", cents=13582, recorded_at=SUNDAY_NOON),
        stored_event(kind="withdrawal", cents=5000, recorded_at=SUNDAY_NOON),
        stored_event(kind="reserve_release", cents=1000, recorded_at=SUNDAY_NOON)])
    assert len(load_capital_events(ledger)) == 3

    trips, orphans = read_round_trips(ledger)
    assert (trips, orphans) == (trips_before, orphans_before)
    summary = pnl_summary(trips, now=NOW)
    assert summary == summary_before, (
        "a capital event reached today / week / all-time / by_day")
    assert summary["all_time"]["trades"] == 2
    assert [t.won for t in trips] == [True, False], "win rate input moved"


def test_book_total_stopped_reconciling_once_money_was_added(ledger):
    """``book_total.net == equity - float`` becomes ``equity - contributed``.

    Before capital events the float never moved, so the invariant the dashboard
    relies on (``storage/roundtrips.py``, test CM8) was written against it. With
    a deposit on the book the old form is off by exactly the deposit; the form
    that holds is equity less what was contributed, which is the realised P&L.
    """
    _two_trips(ledger)
    record_capital_events(ledger, [
        stored_event(kind="deposit", cents=13582, recorded_at=SUNDAY_NOON),
        stored_event(kind="withdrawal", cents=5000, recorded_at=SUNDAY_NOON),
        stored_event(kind="reserve_release", cents=2000, recorded_at=SUNDAY_NOON)])
    pf = rebuild_portfolio(ledger, 1000.0)
    assert not pf.open_positions

    trips, _orphans = read_round_trips(ledger)
    net = pnl_summary(trips, now=NOW)["all_time"]["book_total"]["net"]

    assert net == pytest.approx(round(pf.equity() - pf.contributed, 2), abs=0.005), (
        "book_total no longer reconciles with the account once money was added")
    assert pf.contributed == pytest.approx(1000.0 + 135.82 - 50.0)
    assert pf.equity() - pf.float_amount == pytest.approx(net - 20.0, abs=0.005), (
        "a release raises the float without adding a dollar to the book, so "
        "the old form (equity - float) is no longer the invariant")


def test_a_deposit_changed_the_by_day_tables_of_a_restart(ledger):
    """The replay of a ledger with events gives the by-day tables of one without."""
    _two_trips(ledger)
    plain = rebuild_portfolio(ledger, 1000.0)
    record_capital_events(ledger, [
        stored_event(kind="deposit", cents=99999, recorded_at=SUNDAY_NOON)])
    with_event = rebuild_portfolio(ledger, 1000.0)
    assert _facts(with_event) == _facts(plain)
    assert with_event.cash == pytest.approx(plain.cash + 999.99)


def test_an_event_was_booked_as_a_fill_by_the_dedupe_keys():
    """An event key can never collide with a fill key in the book's seen-set."""
    pf = Portfolio(starting_cash=1000.0)
    ev = applied("deposit", 100, recorded_at=SUNDAY_NOON, key="2026-10-05:add:100:0")
    pf.apply_capital_event(ev)
    assert not pf.has_fill(ev.event_key)
    assert pf.apply_fill(fill(OCC_A, 1, 1.0, dt.datetime(2026, 10, 5, 10, 0, tzinfo=UTC)),
                         fill_key="2026-10-05:add:100:0")
