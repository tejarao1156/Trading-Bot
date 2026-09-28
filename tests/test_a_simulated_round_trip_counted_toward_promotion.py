"""A round trip at a venue that was its own counterparty must never earn a
real-money promotion.

CLAUDE.md: "Never mix sources inside one snapshot" and "Data provenance
travels with every result and tiers are never blended." Measured on this
project's own live record (`calibration.py`'s `grade_paths` docstring): the
drive read 2 wins from 6 with BOTH wins from before the Webull cutover, at a
simulator that was its own counterparty -- at the real venue it was 0 from 3.
Averaging the two tiers made the strategy look twice as good as it was.

`evaluate` must produce the exact same verdict whether or not a batch of
simulated round trips is mixed into the reflection log, because
`graded_for_path` (reused, never reimplemented) already excludes them via
`SIMULATED_VENUES`.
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


def _reflection(decision_id, *, at, net, venue, carried_by="opening_drive"):
    outcome = Outcome(realised_pnl=net, friction=5.0, fees=1.0, holding_s=600.0)
    return Reflection(
        decision_id=decision_id, resolved_at=at + dt.timedelta(seconds=600),
        direction="up", event_class="x", sources=(carried_by,),
        outcome=outcome, lesson="", venue=venue, carried_by=carried_by)


def _real_book(n=32):
    refs, rtn, opened = [], {}, {}
    for i in range(n):
        did = f"real-{i}"
        day = dt.date(2026, 1, 1) + dt.timedelta(days=i)
        at = dt.datetime(day.year, day.month, day.day, 10, 0, tzinfo=ET)
        net = -20.0 if i % 3 == 0 else 30.0
        refs.append(_reflection(did, at=at, net=net, venue="webull"))
        rtn[did] = net
        opened[did] = at.date()
    return refs, rtn, opened


def test_a_simulated_round_trip_counted_toward_promotion():
    real_refs, rtn, opened = _real_book()

    baseline = p.evaluate(real_refs, starting_capital=1000.0,
                          evidence_since=SINCE_BEFORE_EVERY_TRADE,
                          round_trip_net=rtn, opened_of=opened,
                          paths=frozenset({p.OPENING_DRIVE}))[p.OPENING_DRIVE]

    # A pile of simulator round trips, all winners, mixed into the same log --
    # if they counted, this alone would be enough to swing a marginal verdict.
    sim_refs = []
    for i in range(50):
        day = dt.date(2026, 6, 1) + dt.timedelta(days=i)
        at = dt.datetime(day.year, day.month, day.day, 10, 0, tzinfo=ET)
        did = f"sim-{i}"
        sim_refs.append(_reflection(did, at=at, net=500.0, venue="simulator"))
        rtn[did] = 500.0
        opened[did] = at.date()

    mixed = p.evaluate(real_refs + sim_refs, starting_capital=1000.0,
                       evidence_since=SINCE_BEFORE_EVERY_TRADE,
                       round_trip_net=rtn, opened_of=opened,
                       paths=frozenset({p.OPENING_DRIVE}))[p.OPENING_DRIVE]

    assert mixed.trades == baseline.trades
    assert mixed.net_after_costs == baseline.net_after_costs
    assert mixed.ready == baseline.ready
