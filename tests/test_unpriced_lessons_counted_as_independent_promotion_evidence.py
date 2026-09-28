"""A lesson that contributes no trade and no money must not narrow the
independent-holding-window floor either.

DESIGN-real-money-switch.md sec 3.2: "Promotion requires both: at least 30
trades through `assess_readiness`, and at least 30 independent windows."
Both floors are about the SAME population -- the evidence a real-money
verdict may actually use.

The independent verifier's probe C (docs/audit/fix-RM-B-verify.md, finding
B2): before this fix, `_trades_for_path` counted independent windows over
EVERY graded lesson (`graded_for_path`'s own output), while `trades` kept
only the subset that was both priced (`costs_known`) and had a ledger round
trip. A lesson with unknown friction, or with no ledger round trip at all,
still added a window -- so adding 12 such lessons to a book that was
correctly NOT READY on 20 independent windows against a floor of 30 flipped
the verdict to READY, on evidence that produced not one extra trade and not
one extra dollar. "The traced decision path is evaluate -> from_verdicts ->
admits -> (RM-C) a real-money entry."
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
    ``lots_per_group`` lots that all open and close together -- so the
    number of INDEPENDENT windows is ``groups``, however many raw lots there
    are. (Same fixture shape as
    `test_concurrent_lots_counted_as_independent_promotion_evidence.py`.)
    """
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


def _unpriced_lesson(path: str, decision_id: str, *, day: dt.date) -> Reflection:
    """A resolved, usable lesson with NO ledger round trip and unknown
    friction -- exactly `graded_for_path`'s own kind of evidence that is
    neither a priced trade nor money, the two things `round_trip_net` and
    `costs_known` gate on.
    """
    at = dt.datetime(day.year, day.month, day.day, 10, 0, tzinfo=ET)
    outcome = Outcome(realised_pnl=None, friction=None, fees=None,
                      holding_s=600.0)
    return Reflection(
        decision_id=decision_id, resolved_at=at + dt.timedelta(seconds=600),
        direction="up", event_class="x", sources=(path,), outcome=outcome,
        lesson="", venue="webull", carried_by=path)


def test_unpriced_lessons_counted_as_independent_promotion_evidence():
    # Probe C step 1-2: 20 real independent windows (40 trades over 20 days,
    # 2 concurrent lots per day). Correctly NOT READY on independence alone.
    refs, rtn, opened = _concurrent_book(
        p.OPENING_DRIVE, groups=20, lots_per_group=2)

    baseline = p.evaluate(
        refs, starting_capital=1000.0,
        evidence_since=SINCE_BEFORE_EVERY_TRADE, round_trip_net=rtn, opened_of=opened,
        paths=frozenset({p.OPENING_DRIVE}))[p.OPENING_DRIVE]
    assert baseline.trades == 40
    assert not baseline.ready
    assert "20 independent holding window(s)" in baseline.failures[0]

    # Probe C step 3: 12 more resolved, usable lessons that are NOT trades --
    # no ledger round trip, unknown friction. They must add neither trades
    # nor windows.
    unpriced = [
        _unpriced_lesson(p.OPENING_DRIVE, f"unpriced-{i}",
                        day=dt.date(2026, 6, 1) + dt.timedelta(days=i))
        for i in range(12)
    ]

    mixed = p.evaluate(
        refs + unpriced, starting_capital=1000.0,
        evidence_since=SINCE_BEFORE_EVERY_TRADE, round_trip_net=rtn,
        opened_of=opened, paths=frozenset({p.OPENING_DRIVE}),
    )[p.OPENING_DRIVE]

    assert mixed.trades == baseline.trades, (
        "an unpriced, unledgered lesson must not count as a trade")
    assert not mixed.ready, (
        "adding non-evidence flipped the verdict to READY -- exactly the "
        "defect this test is named after"
    )
    assert "20 independent holding window(s)" in mixed.failures[0], (
        "the independent-window count must not move when nothing priced or "
        "ledgered was added"
    )


def test_an_unledgered_lesson_with_a_known_price_still_adds_no_window():
    """The other half of "no ledger round trip": a lesson may be priced
    (friction known) and still have nothing in `round_trip_net` -- the
    ledger was never asked, or has no row for it. That, too, must add
    neither a trade nor a window.
    """
    refs, rtn, opened = _concurrent_book(
        p.OPENING_DRIVE, groups=20, lots_per_group=2)
    baseline = p.evaluate(
        refs, starting_capital=1000.0,
        evidence_since=SINCE_BEFORE_EVERY_TRADE, round_trip_net=rtn, opened_of=opened,
        paths=frozenset({p.OPENING_DRIVE}))[p.OPENING_DRIVE]

    priced_unledgered = []
    for i in range(12):
        day = dt.date(2026, 6, 1) + dt.timedelta(days=i)
        at = dt.datetime(day.year, day.month, day.day, 10, 0, tzinfo=ET)
        did = f"priced-unledgered-{i}"
        outcome = Outcome(realised_pnl=30.0, friction=5.0, fees=1.0,
                          holding_s=600.0)
        priced_unledgered.append(Reflection(
            decision_id=did, resolved_at=at + dt.timedelta(seconds=600),
            direction="up", event_class="x", sources=(p.OPENING_DRIVE,),
            outcome=outcome, lesson="", venue="webull",
            carried_by=p.OPENING_DRIVE))
        # Deliberately absent from `rtn`: no ledger round trip.

    mixed = p.evaluate(
        refs + priced_unledgered, starting_capital=1000.0,
        evidence_since=SINCE_BEFORE_EVERY_TRADE,
        round_trip_net=rtn, opened_of=opened,
        paths=frozenset({p.OPENING_DRIVE}),
    )[p.OPENING_DRIVE]

    assert mixed.trades == baseline.trades
    assert "20 independent holding window(s)" in mixed.failures[0]


def test_a_lesson_with_unknown_friction_counted_as_promotion_evidence():
    """Round-3 (RN3): the unknown-friction half of B2, on its own. Every
    lesson here HAS a ledger round trip, a dated entry and a winning net, so
    only `costs_known` stands between it and the verdict. The probe-C
    fixture above has no ledger row either, so it is caught by the ledger
    half alone and could not see this filter removed.
    """
    refs, rtn, opened = _concurrent_book(
        p.OPENING_DRIVE, groups=20, lots_per_group=2)
    baseline = p.evaluate(
        refs, starting_capital=1000.0,
        evidence_since=SINCE_BEFORE_EVERY_TRADE, round_trip_net=rtn,
        opened_of=opened, paths=frozenset({p.OPENING_DRIVE}))[p.OPENING_DRIVE]

    unknown_friction, extra_rtn, extra_opened = [], {}, {}
    for i in range(12):
        day = dt.date(2026, 6, 1) + dt.timedelta(days=i)
        at = dt.datetime(day.year, day.month, day.day, 10, 0, tzinfo=ET)
        did = f"unknown-friction-{i}"
        outcome = Outcome(realised_pnl=30.0, friction=None, fees=1.0,
                          holding_s=600.0)
        assert not outcome.costs_known
        unknown_friction.append(Reflection(
            decision_id=did, resolved_at=at + dt.timedelta(seconds=600),
            direction="up", event_class="x", sources=(p.OPENING_DRIVE,),
            outcome=outcome, lesson="", venue="webull",
            carried_by=p.OPENING_DRIVE))
        extra_rtn[did] = 30.0        # the ledger DOES have the round trip
        extra_opened[did] = day

    mixed = p.evaluate(
        refs + unknown_friction, starting_capital=1000.0,
        evidence_since=SINCE_BEFORE_EVERY_TRADE,
        round_trip_net={**rtn, **extra_rtn},
        opened_of={**opened, **extra_opened},
        paths=frozenset({p.OPENING_DRIVE}))[p.OPENING_DRIVE]

    assert mixed.trades == baseline.trades, (
        "a lesson whose friction was never measured counted as a trade")
    assert mixed.independent_windows == baseline.independent_windows == 20
    assert not mixed.ready
