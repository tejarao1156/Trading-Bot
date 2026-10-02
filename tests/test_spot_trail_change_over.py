"""``SpotTrail.change_over`` (EA-2): the underlying's move over the last ~3 minutes,
or ``None`` -- never ``0`` -- when it cannot be measured.

MOM3 grades a lot on the underlying's 3-minute move. A restart empties the trail,
a feed outage stops it, and a source flip would difference two clocks; in each of
those the honest answer is "not measurable", and a zero would read as "momentum
held" (Unknown is not zero, CLAUDE.md section 2).
"""
from __future__ import annotations

import datetime as dt

from tbot.market_calendar import ET
from tbot.risk.exits import SpotTrail

NOW = dt.datetime(2026, 9, 28, 11, 0, tzinfo=ET)


def _trail(points, sources=None):
    t = SpotTrail()
    for i, (sec, px) in enumerate(points):
        t.note(px, NOW + dt.timedelta(seconds=sec))
        if sources:
            t.tag_last(sources[i])
    return t


def test_the_change_is_the_newest_print_minus_the_one_three_minutes_back():
    t = _trail([(-240, 380.0), (-180, 381.0), (-120, 381.5), (-60, 382.0), (0, 383.5)])
    assert t.change_over(NOW) == 383.5 - 381.0


def test_a_restart_gave_a_zero_change_instead_of_none():
    """An empty trail (what a restart leaves) has no change; it must not say 0.0."""
    assert SpotTrail().change_over(NOW) is None


def test_a_feed_outage_kept_a_stale_change_alive():
    """The newest reading is older than the trail's own freshness gate: the move
    it describes is not the move happening now."""
    t = _trail([(-185, 380.0), (-150, 381.0)])   # a print is 5 s from the target
    assert t.change_over(NOW) is None
    assert _trail([(-185, 380.0), (-100, 381.0)]).change_over(NOW) == 1.0


def test_no_print_near_three_minutes_back_is_none_not_the_nearest_one():
    """Readings only 60 and 0 seconds old: the nearest 'earlier' print is 120 s
    from the 180 s target, outside the 40 s tolerance."""
    t = _trail([(-60, 380.0), (0, 381.0)])
    assert t.change_over(NOW) is None


def test_a_print_inside_the_tolerance_counts_and_one_outside_does_not():
    inside = _trail([(-215, 380.0), (-100, 380.4), (0, 381.0)])   # 35 s from target
    outside = _trail([(-225, 380.0), (-100, 380.4), (0, 381.0)])  # 45 s from target
    assert inside.change_over(NOW) == 1.0
    assert outside.change_over(NOW) is None


def test_a_source_flip_inside_the_window_was_differenced_as_one_clock():
    t = _trail([(-180, 380.0), (-120, 380.5), (-60, 381.0), (0, 384.0)],
               sources=["cboe_delayed", "cboe_delayed", "webull_chain", "webull_chain"])
    assert t.change_over(NOW) is None
    same = _trail([(-180, 380.0), (-120, 380.5), (-60, 381.0), (0, 384.0)],
                  sources=["webull_chain"] * 4)
    assert same.change_over(NOW) == 4.0


def test_the_change_is_signed_so_a_falling_underlying_is_negative():
    t = _trail([(-180, 385.0), (-90, 383.0), (0, 382.0)])
    assert t.change_over(NOW) == -3.0


def test_the_seconds_and_tolerance_are_arguments():
    t = _trail([(-300, 380.0), (-100, 381.0), (0, 382.0)])
    assert t.change_over(NOW, seconds=300, tolerance=5) == 2.0
    assert t.change_over(NOW) is None      # nothing within 40 s of 180 s back
