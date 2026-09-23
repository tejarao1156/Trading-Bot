"""A shock read from a trail nobody has fed is not a shock happening now.

A2-4 gave ``SpotTrail.trend`` a staleness cut-off (``STALE_AFTER_S``) after a
chain outage went on reporting a move 13 minutes after the last reading.
``read_shock`` reads the same trail's points directly and was left without it,
so during a chain outage straight after a >2% move the dashboard's shock chip
kept announcing that move for up to the whole ten-minute window, from readings
that were no longer being taken.

Both directions are pinned here, because a guard that also suppressed a shock
on a healthy cycle would switch the detector off: the engine notes the spot and
the app reads the shock on the same ``now``, so on a cycle whose fetch worked
the newest reading is zero seconds old, and one missed fetch is tolerated
exactly as ``trend`` tolerates it.
"""
from __future__ import annotations

import datetime as dt

from tbot.compute.shock import read_shock
from tbot.risk.exits import SpotTrail

NOW = dt.datetime(2026, 9, 18, 14, 0, tzinfo=dt.UTC)


def _trail(points):
    t = SpotTrail()
    for mins_ago, px in points:
        t.note(px, NOW - dt.timedelta(minutes=mins_ago))
    return t


def test_a_shock_is_not_published_from_a_trail_nobody_fed_during_a_chain_outage():
    """The 3% move ended five minutes ago and no reading has arrived since.

    Five 60-second cycles without a chain is an outage, not a market. The
    detector used to answer from the frozen readings anyway.
    """
    t = _trail([(9, 100.0), (7, 101.5), (5, 103.0)])
    assert read_shock(t, NOW) is None


def test_a_shock_on_a_healthy_cycle_is_still_detected():
    """Requirement zero: the reading noted this very cycle is 0 s old."""
    t = _trail([(9, 100.0), (6, 101.5), (0, 103.0)])
    s = read_shock(t, NOW)
    assert s is not None and s.direction == "up"


def test_one_missed_fetch_does_not_hide_a_shock():
    """One timed-out request is a transient, tolerated exactly as ``trend``
    tolerates it: the cut-off is the trail's own ``STALE_AFTER_S``."""
    age = dt.timedelta(seconds=SpotTrail.STALE_AFTER_S)
    t = SpotTrail()
    for mins_ago, px in ((9, 100.0), (6, 98.5)):
        t.note(px, NOW - dt.timedelta(minutes=mins_ago))
    t.note(97.0, NOW - age)
    s = read_shock(t, NOW)
    assert s is not None and s.direction == "down"


def test_the_shock_and_the_trend_go_quiet_on_the_same_reading():
    """One cut-off, not two: whenever ``trend`` refuses for staleness, the shock
    refuses too, so the chip and the hold logic never disagree about whether
    the trail is live."""
    for gap_s in (0, 60, 119, 120, 121, 180, 300):
        at_last = NOW - dt.timedelta(seconds=gap_s)
        t = SpotTrail()
        for mins_ago, px in ((4, 100.0), (2, 101.0)):
            t.note(px, at_last - dt.timedelta(minutes=mins_ago))
        t.note(103.0, at_last)
        stale = (NOW - at_last).total_seconds() > SpotTrail.STALE_AFTER_S
        assert (t.trend(NOW) is None) == stale, gap_s
        assert (read_shock(t, NOW) is None) == stale, gap_s
