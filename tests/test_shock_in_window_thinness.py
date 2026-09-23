"""The in-window thinness guard in `read_shock`, reached for the first time.

`read_shock` has two thinness checks. The first (`len(points) < 3`) counts the
whole trail; the second (`len(window) < 3`) counts only the points inside the
ten-minute window. Every thin-trail test in `test_shock_detector.py` had fewer
than three points in total, so the first check returned before the second was
ever evaluated: loosening or deleting the in-window guard left all thirteen
shock tests green.

The case it exists for is ordinary. `SpotTrail` retains thirty minutes, and the
engine notes a reading only when a chain fetch succeeds, so a chain outage
leaves old readings in the trail and a gap inside the window. When the feed
comes back, the window holds one or two fresh ticks. A 3% difference between
two ticks either side of a stall is a feed artefact more often than a shock,
and a declared shock is graded into the learning record by
`signal_reading.record_reading` and shown on the dashboard chip.
"""
from __future__ import annotations

import datetime as dt

from tbot.compute.shock import read_shock
from tbot.risk.exits import SpotTrail

NOW = dt.datetime(2026, 9, 18, 18, 0, tzinfo=dt.UTC)


def _trail(points):
    """A real SpotTrail, built through its own public `note`."""
    t = SpotTrail()
    for mins_ago, px in points:
        t.note(px, NOW - dt.timedelta(minutes=mins_ago))
    return t


def test_a_shock_is_not_declared_from_two_fresh_ticks_after_a_stall():
    """Three old readings keep the whole-trail count at five, so only the
    in-window guard stands between two ticks and a `shock_up +3%` reading."""
    t = _trail([(25, 100.0), (22, 100.0), (20, 100.0), (4, 100.0), (0, 103.0)])
    assert len(t._points) == 5, "the trail must hold the stalled readings"
    assert read_shock(t, NOW) is None


def test_three_fresh_ticks_after_a_stall_are_still_read():
    """The other direction: the guard counts the window, not the stall.

    A real move of three fresh readings after an outage must still be detected,
    or tightening the guard would blind the detector every time the feed
    recovers -- which is exactly when a shock is most likely to be in progress.
    """
    t = _trail([(25, 100.0), (22, 100.0), (20, 100.0),
                (6, 100.0), (3, 101.5), (0, 103.0)])
    s = read_shock(t, NOW)
    assert s is not None
    assert s.tag == "shock_up"
    assert s.reference == 100.0 and s.spot == 103.0
