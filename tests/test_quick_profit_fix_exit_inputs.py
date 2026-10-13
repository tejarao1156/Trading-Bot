"""QUICK-PROFIT-2, F1 and F2: what the quick-profit tier is allowed to read.

Three adversarial reviewers found that the first build fired the tier off a quote it had not
checked the age of, and off a bid the book never printed. Each test below is named after the
mistake, goes red with the defect reinstated, and has a counter-case that still fires.

* F1 -- ``Engine._run_exits`` computed ``quote_age_s`` and never passed it to ``should_exit``.
  A held contract the live book no longer carried was sold at a "+$14" taken off a bid that
  had been printed forty minutes earlier.
* F2 -- the tier tested ``sellable``, which is the freshness-corrected MARK less the half
  spread: a modelled number the book never printed. The order is then struck at the worse of
  that and the printed bid, so a trade labelled ``quick_profit`` could realise a loss.
"""
from __future__ import annotations

import datetime as dt
import math

import pytest

from tbot.broker.simulator import SimulatedBroker
from tbot.risk.exits import ExitReason, ExitRules, quick_profit_bid, should_exit
from tests.test_exits_and_marks import NOW, _book, _engine, _snap
from tests.test_risk_rules import quote

OCC = "TSLA260925C00380000"
EXPIRY = dt.date(2026, 9, 25)
ON = ExitRules(quick_profit_enabled=True, quick_profit_dollars=12.0)


class Recorder(SimulatedBroker):
    """The simulator, keeping every order it was asked to place."""

    def __init__(self, *a, **k):
        super().__init__(*a, **k)
        self.sent: list = []

    def submit(self, intent, idempotency_key):
        self.sent.append((intent, idempotency_key))
        return super().submit(intent, idempotency_key)


def _decide(**kw):
    base = dict(now=NOW, entry_price=1.20, mark=1.33, sellable=1.32,
                opened_at=NOW - dt.timedelta(minutes=30), expiry=EXPIRY,
                theta=-0.05, rules=ON, quote_age_s=5.0)
    base.update(kw)
    return should_exit(**base)


# ------------------------------------------------------------------------- F1
def test_a_quick_profit_was_sold_off_a_bid_nobody_had_seen_in_forty_minutes():
    """Through the real exit stage: the live snapshot no longer carries the held contract, the
    history layer hands back its last print -- stamped forty minutes ago, bid paid + $14 --
    and the tier must not sell into it. A STOP would (a stop that does not fire loses money);
    an optional profit tier that fires on a price nobody has seen for forty minutes is a
    guess labelled a gain.
    """
    stale = quote(occ_symbol=OCC, expiry=EXPIRY, bid=1.34, ask=1.38, delta=0.30, theta=-0.05,
                  quoted_at=NOW - dt.timedelta(seconds=2400))
    broker = Recorder(clock=NOW)
    eng = _engine(_book(OCC, price=1.20, at=NOW - dt.timedelta(minutes=30)), None,
                  broker=broker, exit_rules=ON, held_quotes=lambda occs: {OCC: stale})
    lines = eng._run_exits(NOW, marks={OCC: stale.mid}, snapshot=None)
    assert broker.sent == [], f"an order went out against a 2,400 s old bid: {lines}"
    assert eng.last_exit_look[OCC][0] == "hold", eng.last_exit_look[OCC]


def test_a_quick_profit_waited_on_a_fresh_quote_it_should_have_sold_into():
    """The counter-case: the identical lot and bid on a quote five seconds old is sold.

    Without this the test above would pass for a tier that never fires at all.
    """
    fresh = quote(occ_symbol=OCC, expiry=EXPIRY, bid=1.34, ask=1.38, delta=0.30, theta=-0.05,
                  quoted_at=NOW - dt.timedelta(seconds=5))
    broker = Recorder(clock=NOW)
    snap = _snap([fresh], NOW)
    eng = _engine(_book(OCC, price=1.20, at=NOW - dt.timedelta(minutes=30)), snap,
                  broker=broker, exit_rules=ON)
    lines = eng._run_exits(NOW, marks={OCC: fresh.mid}, snapshot=snap)
    assert len(broker.sent) == 1 and "quick_profit" in lines[0], lines
    assert broker.sent[0][0].meta["reason"] == "quick_profit"


def test_a_quick_profit_was_sold_off_a_quote_of_unknown_age():
    """Unknown is not fresh. The history layer's quote carries no vendor stamp, so its age is
    infinite, and the tier is withheld; a quote the live snapshot stamped itself is sold."""
    unstamped = quote(occ_symbol=OCC, expiry=EXPIRY, bid=1.34, ask=1.38, delta=0.30,
                      theta=-0.05)
    assert unstamped.quoted_at is None
    broker = Recorder(clock=NOW)
    eng = _engine(_book(OCC, price=1.20, at=NOW - dt.timedelta(minutes=30)), None,
                  broker=broker, exit_rules=ON, held_quotes=lambda occs: {OCC: unstamped})
    eng._run_exits(NOW, marks={OCC: unstamped.mid}, snapshot=None)
    assert broker.sent == []
    assert eng.last_exit_look[OCC][0] == "hold"


@pytest.mark.parametrize("age", [None, float("nan"), float("inf"), -1.0, 30.01, 600.0, 2400.0])
def test_the_ladder_sold_a_quick_profit_on_a_quote_it_could_not_call_fresh(age):
    """The function's own gate, for every kind of "not fresh": absent, NaN, infinite, negative
    (a clock that ran backwards is not evidence), and past the trail's 30-second freshness."""
    d = _decide(quote_age_s=age)
    assert d.reason is not ExitReason.QUICK_PROFIT, (age, d)


@pytest.mark.parametrize("age", [0.0, 5.0, 29.9, 30.0])
def test_the_ladder_withheld_a_quick_profit_on_a_fresh_quote(age):
    """Counter-case, including the boundary: exactly ``trail_max_quote_age_s`` is fresh."""
    assert _decide(quote_age_s=age).reason is ExitReason.QUICK_PROFIT


def test_the_stop_was_gated_on_quote_freshness_by_the_quick_profit_fix():
    """The fix is for the profit tier only. A stop on a stale quote still fires -- a stop that
    does not fire loses money -- and so does the +50% target, exactly as before."""
    stop = _decide(entry_price=1.20, mark=0.55, sellable=0.54, quote_age_s=2400.0)
    assert stop.reason is ExitReason.STOP, stop
    target = _decide(entry_price=0.40, mark=0.61, sellable=0.60, quote_age_s=2400.0)
    assert target.reason is ExitReason.TARGET, target


# ------------------------------------------------------------------------- F2
def test_a_quick_profit_fired_on_a_modelled_bid_the_book_never_printed():
    """The reviewer's reproduction, through the exit stage. Recorded book 1.14 / 1.18, paid
    1.20, and a freshmark-shifted mid of 1.36 (the underlying has run since the book was
    captured). ``sellable`` is the shifted mark less the half spread: 1.34, "+$14". The order
    is struck at the worse of that and the PRINTED bid, 1.14 -- a loss of $6.00 labelled
    quick_profit. The trigger must be measured on what the order can book.
    """
    q = quote(occ_symbol=OCC, expiry=EXPIRY, bid=1.14, ask=1.18, delta=0.30, theta=-0.05,
              quoted_at=NOW - dt.timedelta(seconds=5))
    broker = Recorder(clock=NOW)
    snap = _snap([q], NOW)
    eng = _engine(_book(OCC, price=1.20, at=NOW - dt.timedelta(minutes=30)), snap,
                  broker=broker, exit_rules=ON)
    lines = eng._run_exits(NOW, marks={OCC: 1.36}, snapshot=snap)      # the shifted mid
    assert broker.sent == [], f"a modelled bid fired a quick profit: {lines}"
    assert eng.last_exit_look[OCC][0] == "hold", eng.last_exit_look[OCC]


def test_a_quick_profit_booked_less_than_the_bid_that_fired_it():
    """The counter-case and the invariant. Printed 1.34 / 1.38 over a shifted mid of 1.36 fires,
    and what the order books is at least the gain the tier named: the trigger never exceeds
    what the order can book."""
    q = quote(occ_symbol=OCC, expiry=EXPIRY, bid=1.34, ask=1.38, delta=0.30, theta=-0.05,
              quoted_at=NOW - dt.timedelta(seconds=5))
    broker = Recorder(clock=NOW)
    snap = _snap([q], NOW)
    pf = _book(OCC, price=1.20, at=NOW - dt.timedelta(minutes=30))
    eng = _engine(pf, snap, broker=broker, exit_rules=ON)
    eng._run_exits(NOW, marks={OCC: 1.36}, snapshot=snap)
    assert len(broker.sent) == 1
    intent, _key = broker.sent[0]
    assert intent.meta["reason"] == "quick_profit"
    assert intent.limit_price <= q.bid
    assert (intent.limit_price - 1.20) * 100.0 >= 12.0 - 1e-6, (
        f"the order is struck at {intent.limit_price}, a gain under the $12 it fired on")


def test_a_quick_profit_bid_was_taken_at_a_price_below_the_tick_it_is_struck_on():
    """``exit_limit`` rounds the limit DOWN to the tick, so a bid of 1.3249 is an order at
    1.32. The trigger takes the same rounding: paid 1.2049 and a modelled sellable 1.3249 is a
    $12.00 gain on the raw bid and $11.51 on the price the order is struck at."""
    assert quick_profit_bid(1.3249, 1.40, 5.0, ON) == pytest.approx(1.32)
    assert _decide(entry_price=1.2049, mark=1.34, sellable=1.3249,
                   printed_bid=1.40).reason is not ExitReason.QUICK_PROFIT
    assert _decide(entry_price=1.20, mark=1.34, sellable=1.3249,
                   printed_bid=1.40).reason is ExitReason.QUICK_PROFIT


@pytest.mark.parametrize("bad", [float("nan"), float("inf"), 0.0, -0.5])
def test_the_quick_profit_was_priced_off_a_printed_bid_it_could_not_read(bad):
    """A printed bid that is not a number the order can be struck at leaves ``exit_limit`` at
    the minimum tick. The tier is withheld; it is not evaluated on ``sellable`` instead."""
    assert _decide(printed_bid=bad).reason is not ExitReason.QUICK_PROFIT


def test_no_printed_bid_supplied_leaves_the_sellable_price_alone():
    """``None`` is "the caller supplied none" (a replay or a unit test), which is a different
    statement from "unreadable", and keeps the function's earlier contract."""
    assert _decide(printed_bid=None).reason is ExitReason.QUICK_PROFIT
    assert quick_profit_bid(1.32, None, 5.0, ON) == pytest.approx(1.32)
    assert math.isclose(quick_profit_bid(1.32, 1.32, 5.0, ON), 1.32)
