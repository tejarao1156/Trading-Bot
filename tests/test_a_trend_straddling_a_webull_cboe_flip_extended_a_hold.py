"""VAL-3 survivor 4: a book-source flip inside the trend window read as a move.

``SpotTrail`` recorded ``(timestamp, spot)`` with no source, and ``trend()``
differenced the window's first and last point regardless of where each one
came from. After Webull is armed, the chain router can hand ``_run_exits`` a
real-time ``webull_chain`` book one cycle and fall back to a 900-second-old
``cboe_delayed`` one the next; a 15-minute window straddling that flip
differenced two different clocks and reported it as a genuine move, which
``trend_favours`` could then read as permission to extend a decaying hold up
to the full ``max_hold_hours_ceiling``, on an artifact rather than on the
underlying actually moving.
"""
import datetime as dt

import pytest

from tbot.risk.exits import SpotTrail

ET = dt.timezone(dt.timedelta(hours=-4))
NOW = dt.datetime(2026, 9, 27, 11, 0, tzinfo=ET)


def test_a_trend_straddling_a_webull_cboe_flip_extended_a_hold():
    """The exact shape: two ordinary readings, one source flip, one big lie.

    Every reading here is individually unremarkable -- a flat book, then a
    flat book -- and nothing about the underlying moved at all. The only
    thing that changed mid-window is which book answered. Before this fix,
    ``trend`` read that as a +30% move; after it, the window straddles a flip
    and the answer is ``None``, exactly as an empty or too-thin window
    already reads.
    """
    trail = SpotTrail()
    # 14 minutes ago: the real-time book, quoting the underlying at $100.
    trail.note(100.0, NOW - dt.timedelta(minutes=14))
    trail.tag_last("webull_chain")
    # 8 minutes ago: Webull refused this cycle, the router fell back to the
    # 900-second-old Cboe book, which is still quoting the underlying at
    # $100 -- its own book has not moved either.
    trail.note(100.0, NOW - dt.timedelta(minutes=8))
    trail.tag_last("cboe_delayed")
    # Now: still on the delayed book, whose STALE stamp corresponds to a
    # print struck considerably later than the real-time book's own $100 --
    # not because TSLA moved, but because the two feeds are not one clock.
    trail.note(130.0, NOW)
    trail.tag_last("cboe_delayed")

    assert trail.trend(NOW) is None, (
        "a window straddling a webull_chain/cboe_delayed flip must not "
        "report a trend; the mixed-source window was differenced as though "
        "it were one continuous clock")


def test_a_trend_measured_on_one_book_throughout_still_works():
    """The fix must not blind the gate on an ordinary, single-source window.

    Requirement zero: a guard that could refuse a legitimate reading has to
    be proven not to on the case it must keep passing. Same three readings,
    same 30-point rise, but every one of them is tagged with the same
    source -- nothing flipped, and the move is real.
    """
    trail = SpotTrail()
    trail.note(100.0, NOW - dt.timedelta(minutes=14))
    trail.tag_last("webull_chain")
    trail.note(115.0, NOW - dt.timedelta(minutes=8))
    trail.tag_last("webull_chain")
    trail.note(130.0, NOW)
    trail.tag_last("webull_chain")

    got = trail.trend(NOW)
    assert got is not None, "a single-source window must still report a trend"
    assert got == pytest.approx((130.0 - 100.0) / 100.0)


def test_a_trend_with_no_source_stated_anywhere_is_unaffected():
    """Every caller that predates this field, or never states a source.

    ``research/lab.py`` calls ``note`` with no ``source`` at all, and several
    tests in ``tests/test_trend_aware_hold.py`` build a trail by assigning
    ``_points`` directly, bypassing ``note`` (and ``_sources``) entirely.
    Both must keep reading exactly as they did before this field existed --
    ``None`` is "unstated", never a source of its own to conflict with
    another unstated reading.
    """
    trail = SpotTrail()
    trail.note(100.0, NOW - dt.timedelta(minutes=14))
    trail.note(115.0, NOW - dt.timedelta(minutes=8))
    trail.note(130.0, NOW)

    got = trail.trend(NOW)
    assert got == pytest.approx((130.0 - 100.0) / 100.0)

    # The direct-assignment style several tests in test_trend_aware_hold.py
    # use, which leaves `_sources` shorter than `_points`.
    direct = SpotTrail()
    direct._points = [(NOW - dt.timedelta(minutes=m), 100.0 + m)
                      for m in (9, 6, 3, 1)]
    assert direct._sources == [], "a fresh trail's _sources starts empty"
    got = direct.trend(NOW)
    assert got is not None
    assert got == pytest.approx((101.0 - 109.0) / 109.0)


def test_a_flip_anywhere_inside_the_window_is_caught_not_only_at_the_edges():
    """The fix reads every point, not only the window's first and last.

    A naive fix that compared only the two endpoints' sources would miss a
    flip that both starts and ends on the same book but visits a different
    one in between -- a Webull refusal for a cycle or two, then a recovery.
    """
    trail = SpotTrail()
    trail.note(100.0, NOW - dt.timedelta(minutes=14))
    trail.tag_last("webull_chain")
    trail.note(130.0, NOW - dt.timedelta(minutes=8))
    trail.tag_last("cboe_delayed")          # the one cycle that flipped
    trail.note(100.0, NOW)
    trail.tag_last("webull_chain")          # back to the real-time book

    assert trail.trend(NOW) is None, (
        "first and last agree (webull_chain) but the window still visited "
        "a different book in between, and the fix must still refuse")


def test_tag_last_on_an_empty_trail_is_a_no_op():
    """Nothing to tag before the first reading, and nothing raises either."""
    trail = SpotTrail()
    trail.tag_last("webull_chain")           # must not raise
    assert trail._sources == []
    trail.note(100.0, NOW)
    trail.tag_last("webull_chain")
    assert trail._sources == ["webull_chain"]
