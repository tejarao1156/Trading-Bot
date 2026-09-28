"""A trade held through a degraded cycle must never count as promotion
evidence.

CLAUDE.md: "Periods when the system was degraded are excluded. An outage is
not a market condition." `Reflection.usable_for_learning` is the ONE place
this is enforced (sec: `reflection.py`'s own docstring on
`_mark_impaired_pending` and `resolve(..., impaired=)` covers a hold that
entered healthy and ran through an outage that froze its exit, not only one
opened while already degraded).

`evaluate` filters on `usable_for_learning` before anything else, so an
impaired reflection must never reach `trades`, `trading_days` or the
independent-window count for any path -- this pins that filter rather than
trusting `graded_for_path` to have applied it (it does, via `calibration.
tier_by_path`'s own caller contract, but `evaluate` filters `usable` itself
first, and this test is what catches the day someone removes that filter
believing the downstream call already covers it).
"""

from __future__ import annotations

import datetime as dt

from tbot.learning import promotion as p
from tbot.learning.reflection import Outcome, Reflection

ET = dt.timezone(dt.timedelta(hours=-4))


SINCE_BEFORE_EVERY_TRADE = {path: dt.date(2025, 12, 1) for path in p.ALL_PATHS}
"""Round-3 (RB2): a path with no evidence cutoff is judged on NO evidence, so
a test about some other filter names a cutoff that predates every trade it
builds -- otherwise its "nothing changed" comparison would compare zero with
zero and could never fail."""


def _reflection(decision_id, *, at, net, impaired=False, provisional=False):
    outcome = Outcome(realised_pnl=net, friction=5.0, fees=1.0, holding_s=600.0)
    return Reflection(
        decision_id=decision_id, resolved_at=at + dt.timedelta(seconds=600),
        direction="up", event_class="x", sources=(p.OPENING_DRIVE,),
        outcome=outcome, lesson="", venue="webull", impaired=impaired,
        provisional=provisional, carried_by=p.OPENING_DRIVE)


def _healthy_book(n=32):
    refs, rtn, opened = [], {}, {}
    for i in range(n):
        did = f"healthy-{i}"
        day = dt.date(2026, 1, 1) + dt.timedelta(days=i)
        at = dt.datetime(day.year, day.month, day.day, 10, 0, tzinfo=ET)
        net = -20.0 if i % 3 == 0 else 30.0
        refs.append(_reflection(did, at=at, net=net))
        rtn[did] = net
        opened[did] = at.date()
    return refs, rtn, opened


def test_an_impaired_hold_counted_toward_promotion():
    refs, rtn, opened = _healthy_book()
    baseline = p.evaluate(refs, starting_capital=1000.0,
                          evidence_since=SINCE_BEFORE_EVERY_TRADE, round_trip_net=rtn,
                          opened_of=opened,
                          paths=frozenset({p.OPENING_DRIVE}))[p.OPENING_DRIVE]

    # A pile of huge, impaired winners: an outage that happened to resolve in
    # the strategy's favour. If they counted, this alone would move the net
    # and the trade count.
    impaired_refs, extra_rtn, extra_opened = [], {}, {}
    for i in range(40):
        day = dt.date(2026, 6, 1) + dt.timedelta(days=i)
        at = dt.datetime(day.year, day.month, day.day, 10, 0, tzinfo=ET)
        did = f"impaired-{i}"
        impaired_refs.append(_reflection(did, at=at, net=1000.0, impaired=True))
        extra_rtn[did] = 1000.0
        extra_opened[did] = at.date()

    mixed = p.evaluate(
        refs + impaired_refs, starting_capital=1000.0,
        evidence_since=SINCE_BEFORE_EVERY_TRADE,
        round_trip_net={**rtn, **extra_rtn}, opened_of={**opened, **extra_opened},
        paths=frozenset({p.OPENING_DRIVE}))[p.OPENING_DRIVE]

    assert mixed.trades == baseline.trades
    assert mixed.net_after_costs == baseline.net_after_costs
    assert mixed.ready == baseline.ready


def test_a_provisional_mark_counted_toward_promotion():
    """The same guarantee for the OTHER half of `usable_for_learning`: a mark
    on a position still open is a price nobody was paid."""
    refs, rtn, opened = _healthy_book()
    baseline = p.evaluate(refs, starting_capital=1000.0,
                          evidence_since=SINCE_BEFORE_EVERY_TRADE, round_trip_net=rtn,
                          opened_of=opened,
                          paths=frozenset({p.OPENING_DRIVE}))[p.OPENING_DRIVE]

    provisional_refs, extra_rtn, extra_opened = [], {}, {}
    for i in range(40):
        day = dt.date(2026, 6, 1) + dt.timedelta(days=i)
        at = dt.datetime(day.year, day.month, day.day, 10, 0, tzinfo=ET)
        did = f"provisional-{i}"
        provisional_refs.append(
            _reflection(did, at=at, net=1000.0, provisional=True))
        extra_rtn[did] = 1000.0
        extra_opened[did] = at.date()

    mixed = p.evaluate(
        refs + provisional_refs, starting_capital=1000.0,
        evidence_since=SINCE_BEFORE_EVERY_TRADE,
        round_trip_net={**rtn, **extra_rtn}, opened_of={**opened, **extra_opened},
        paths=frozenset({p.OPENING_DRIVE}))[p.OPENING_DRIVE]

    assert mixed.trades == baseline.trades
    assert mixed.net_after_costs == baseline.net_after_costs
