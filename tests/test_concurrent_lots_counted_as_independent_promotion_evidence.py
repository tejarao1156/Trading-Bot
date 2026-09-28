"""Five lots held over one window are one trial repeated five times, not five
independent trials.

`calibration._independent`'s own docstring gives the exact measured case this
guards: "five `opening_drive` lots opened 2026-09-21 and all settled together
2026-09-22T13:32:41 -- each counted separately toward the 30-observation
floor and narrowed the interval as if they were five independent trials of
the same coin, when they are one trial repeated five times over."

`evaluate` adds its OWN 30-independent-window floor beside
`assess_readiness`'s ordinary trade-count floor (sec 3.2), specifically so a
book that is only "30 trades" because of five-way-concurrent lots still
correctly reads NOT READY on independence, even though the raw trade count
alone would look sufficient.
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


def _concurrent_book(path: str, *, groups: int, lots_per_group: int):
    """``groups`` non-overlapping holding windows, each containing
    ``lots_per_group`` lots that all open and close together -- so the number
    of INDEPENDENT windows is ``groups``, however many raw lots there are."""
    refs, rtn, opened = [], {}, {}
    for g in range(groups):
        day = dt.date(2026, 1, 1) + dt.timedelta(days=g)
        opened_at = dt.datetime(day.year, day.month, day.day, 10, 0, tzinfo=ET)
        resolved_at = opened_at + dt.timedelta(seconds=600)
        for lot in range(lots_per_group):
            did = f"{path}-{g}-{lot}"
            net = -20.0 if g % 3 == 0 else 30.0
            outcome = Outcome(realised_pnl=net, friction=5.0, fees=1.0,
                              holding_s=600.0)
            refs.append(Reflection(
                decision_id=did, resolved_at=resolved_at, direction="up",
                event_class="x", sources=(path,), outcome=outcome, lesson="",
                venue="webull", carried_by=path))
            rtn[did] = net
            opened[did] = opened_at.date()
    return refs, rtn, opened


def test_concurrent_lots_counted_as_independent_promotion_evidence():
    # 8 independent windows, 5 lots each: 40 raw trades, only 8 independent
    # ones. `assess_readiness`'s own trade-count floor (30) is cleared by the
    # raw count; the independent-window floor (also 30) must not be.
    refs, rtn, opened = _concurrent_book(
        p.OPENING_DRIVE, groups=8, lots_per_group=5)

    verdicts = p.evaluate(refs, starting_capital=1000.0,
                          evidence_since=SINCE_BEFORE_EVERY_TRADE, round_trip_net=rtn,
                          opened_of=opened,
                          paths=frozenset({p.OPENING_DRIVE}))
    verdict = verdicts[p.OPENING_DRIVE]

    assert verdict.trades == 40
    assert not verdict.ready
    assert any("independent holding window" in f for f in verdict.failures)
    assert "8 independent holding window(s)" in verdict.failures[0]
    # Named first, so a reader of `summary()` (which quotes `failures[0]`)
    # sees the independence shortfall rather than some other, later failure.
    assert verdict.summary().startswith("NOT READY: 8 independent")


def test_thirty_true_independent_windows_are_not_penalised_by_this_floor():
    refs, rtn, opened = _concurrent_book(
        p.OPENING_DRIVE, groups=40, lots_per_group=1)
    verdicts = p.evaluate(refs, starting_capital=1000.0,
                          evidence_since=SINCE_BEFORE_EVERY_TRADE, round_trip_net=rtn,
                          opened_of=opened,
                          paths=frozenset({p.OPENING_DRIVE}))
    verdict = verdicts[p.OPENING_DRIVE]
    assert not any("independent holding window" in f for f in verdict.failures)
