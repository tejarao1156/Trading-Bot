"""``seconds_since_last_close`` subtracted wall clocks, not instants.

THE MISTAKE
    ``(local - bounds[1]).total_seconds()`` with both operands carrying the
    same ``ZoneInfo("America/New_York")`` object. Python does not convert
    through UTC when two aware datetimes share one tzinfo: it subtracts their
    naive wall-clock values. So across any weekend that contains a DST change
    the answer is off by exactly 3,600 seconds.

    Measured by running it, before the fix:

    ==========================  ===========  ===========
    now (UTC)                   returned     true
    ==========================  ===========  ===========
    2026-11-01 17:00Z (fall)    158,400      162,000
    2026-03-08 17:00Z (spring)  162,000      158,400
    ==========================  ===========  ===========

    Fall back understated the closure by an hour and spring forward overstated
    it by one. The value is the calendar floor under every quote age: it feeds
    the dashboard header and ``ChainRouter.max_age_s`` through
    ``age_at_least_s``. In session the function returns ``0.0``, so no order
    gate was moved by it -- but "the book is N hours old" was a wrong number on
    two weekends a year, and a floor that is an hour low is not a floor.

    Every expected value below is computed from UTC instants, never from ET
    wall clocks, so the test cannot share the defect it is checking for.
"""

from __future__ import annotations

import datetime as dt

from tbot.market_calendar import ET, age_at_least_s, seconds_since_last_close

UTC = dt.UTC

# Friday 2026-10-30 16:00 EDT is 20:00Z. DST ends 2026-11-01 02:00 EDT.
FRI_CLOSE_BEFORE_FALL_BACK = dt.datetime(2026, 10, 30, 20, 0, tzinfo=UTC)
SUNDAY_AFTER_FALL_BACK = dt.datetime(2026, 11, 1, 17, 0, tzinfo=UTC)

# Friday 2026-03-06 16:00 EST is 21:00Z. DST starts 2026-03-08 02:00 EST.
FRI_CLOSE_BEFORE_SPRING_FORWARD = dt.datetime(2026, 3, 6, 21, 0, tzinfo=UTC)
SUNDAY_AFTER_SPRING_FORWARD = dt.datetime(2026, 3, 8, 17, 0, tzinfo=UTC)


def test_the_closure_across_fall_back_is_measured_in_real_seconds():
    """Fall back: the weekend really is 45 hours, and 44 was returned."""
    true = (SUNDAY_AFTER_FALL_BACK - FRI_CLOSE_BEFORE_FALL_BACK).total_seconds()
    assert true == 162_000.0            # the instant arithmetic, stated
    got = seconds_since_last_close(SUNDAY_AFTER_FALL_BACK)
    assert got == true, (
        f"the market has been shut {true:,.0f}s of real time since Friday's "
        f"close, and the calendar floor said {got:,.0f}s. Subtracting two "
        f"America/New_York wall clocks drops the hour DST handed back")


def test_the_closure_across_spring_forward_is_measured_in_real_seconds():
    """Spring forward: the weekend really is 44 hours, and 45 was returned."""
    true = (SUNDAY_AFTER_SPRING_FORWARD
            - FRI_CLOSE_BEFORE_SPRING_FORWARD).total_seconds()
    assert true == 158_400.0
    got = seconds_since_last_close(SUNDAY_AFTER_SPRING_FORWARD)
    assert got == true, (
        f"{true:,.0f}s of real time since Friday's close, and the floor said "
        f"{got:,.0f}s -- an hour that never happened, counted")


def test_the_answer_does_not_depend_on_which_zone_the_caller_passed():
    """The same instant, handed over in UTC and in Eastern, is one answer.

    ``age_at_least_s`` is called with ``datetime.now(UTC)`` by the router and
    the page, and a script may pass Eastern. Before the fix both were converted
    to Eastern first, so they agreed with each other and were both wrong; this
    pins that the fix did not make the result depend on the caller's zone.
    """
    for now in (SUNDAY_AFTER_FALL_BACK, SUNDAY_AFTER_SPRING_FORWARD):
        assert (seconds_since_last_close(now)
                == seconds_since_last_close(now.astimezone(ET)))


def test_an_ordinary_weekend_is_unchanged_by_the_fix():
    """The other direction: with no DST change in the span nothing moves.

    Friday 2026-09-18 16:00 EDT to Sunday 2026-09-20 13:00 EDT is 45 hours,
    and wall-clock and instant subtraction agree on it. The fix must return
    exactly what the old code did here, or it has moved something it had no
    business moving.
    """
    now = dt.datetime(2026, 9, 20, 13, 0, tzinfo=ET)
    assert seconds_since_last_close(now) == 45 * 3600.0
    # And in session it is still the measured zero, not an hour of anything.
    assert seconds_since_last_close(
        dt.datetime(2026, 11, 2, 11, 0, tzinfo=ET)) == 0.0


def test_the_header_floor_on_a_dst_sunday_is_the_real_closure():
    """The consumer, not just the function: what the page and router read."""
    got = age_at_least_s(900.0, SUNDAY_AFTER_FALL_BACK)
    assert got == 162_000.0, got
