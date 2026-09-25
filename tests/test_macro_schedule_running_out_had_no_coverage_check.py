"""BLIND-RUN-DEFERRED survivor 17 (data-feeds#9): MACRO_SCHEDULE is 2026 only,
and nothing notices when ``now`` sails past its last entry.

``earnings_coverage`` exists precisely because a hand-written calendar that
runs out silently is indistinguishable from a calendar with nothing left to
say: ``is_in_event_window`` returns ``None`` past the end of the list either
way. ``MACRO_SCHEDULE`` is that same shape of list -- eight FOMC statements
and twenty-four BLS releases, 2026 only, built one calendar year at a time --
and until this file existed nothing asked whether it still covered the
present the way ``earnings_coverage`` asks for ``TSLA_SCHEDULE``.

This does not change what R17 refuses: the macro window is deliberately
narrow, not a full halt (day-granularity blackout on FOMC/CPI/jobs costs 41%
of the trading year, see ``MACRO_NOTE`` and
``test_the_macro_calendar_does_not_eat_the_trading_year``), so running the
macro calendar dry must go on refusing nothing by itself. What closes here is
purely the blind spot: an operator finding out from a refusal log that never
fires, rather than from a build that goes red with weeks of runway.
"""
import datetime as dt

from tbot.data.events import MACRO_SCHEDULE, ScheduledEvent, macro_schedule_coverage
from tbot.market_calendar import ET


# ----------------------------------------------------- the missing capability
def test_macro_schedule_coverage_reports_when_the_2026_calendar_has_run_out():
    """Before this existed, nothing could answer "can the macro calendar
    still be trusted right now" -- `is_in_event_window` just goes quiet.

    One second after the last entry (2026-12-10 08:30 CPI/jobs release
    window), the calendar has nothing left to say and must say so, not read
    the same as a calendar with no release anywhere near.
    """
    last = max(e.when for e in MACRO_SCHEDULE)
    after = last + dt.timedelta(seconds=1)

    coverage = macro_schedule_coverage(after)

    assert not coverage.covered, (
        "the macro calendar ran out and nothing noticed -- 2027's FOMC and "
        "BLS dates are not in MACRO_SCHEDULE, so classify_timing and the "
        "FOMC entry window both go silently blind from here on")
    assert "2026" in coverage.gap or last.strftime("%Y-%m-%d") in coverage.gap


def test_macro_schedule_coverage_says_where_to_look_to_fix_it():
    """The gap sentence must name the exhausted entry and how to extend it,
    the same discipline `earnings_coverage` already applies -- an operator
    told only that the calendar "stopped working" has four candidate lines
    to check; told which one ran out and how it is built, they have one."""
    schedule = [ScheduledEvent(
        "FOMC statement Dec 9", dt.datetime(2026, 12, 9, 14, 0, tzinfo=ET),
        "macro", source="federalreserve.gov, read 2026-09-15", confirmed=True)]
    after = dt.datetime(2026, 12, 9, 14, 1, tzinfo=ET)

    coverage = macro_schedule_coverage(after, schedule=schedule)

    assert not coverage.covered
    assert "FOMC statement Dec 9" in coverage.gap
    assert "federalreserve.gov" in coverage.gap
    assert "extend" in coverage.gap, (
        "the gap must tell the operator to extend the calendar, since a "
        "macro calendar recurs forever and 'no releases coming' is never "
        "the right reading of an empty list")


def test_macro_schedule_coverage_is_covered_while_a_2026_entry_is_still_ahead():
    """Requirement zero: the new check itself must read the real calendar
    correctly today, not just in a synthetic fixture."""
    now = dt.datetime(2026, 9, 24, 11, 0, tzinfo=ET)
    coverage = macro_schedule_coverage(now)
    assert coverage.covered, coverage.gap


def test_macro_schedule_running_out_does_not_change_what_r17_refuses():
    """Requirement zero, the other direction: this is pure detection.

    Running the macro calendar dry must not turn into a new trading refusal
    -- that would re-run the 41%-of-the-year mistake `MACRO_NOTE` already
    paid for. `is_in_event_window` (what R17 actually gates on for macro)
    is untouched by this fix and still returns `None` past the list, exactly
    as before.
    """
    from tbot.data.events import is_in_event_window
    last = max(e.when for e in MACRO_SCHEDULE)
    after = last + dt.timedelta(days=400)
    assert is_in_event_window(after) is None, (
        "the coverage check must be observational only -- it must not make "
        "is_in_event_window start refusing dates past the calendar's end")


# ------------------------------------------------------- the wall-clock alarm
# How much warning the suite gives before the macro calendar goes stale.
# Mirrors test_earnings_calendar.py's `_LEAD_DAYS` alarm for TSLA_SCHEDULE.
_LEAD_DAYS = 30


# N1, round 2: same time bomb as the deliveries alarm, on the macro half of
# the calendar. Pinned to a fixed instant and a synthetic schedule instead
# of the wall clock and the real MACRO_SCHEDULE -- see the long comment in
# `test_deliveries_calendar_running_out_had_no_coverage_check.py` for the
# full reasoning. The runtime alarm (`Engine.tick`, every cycle) still
# watches the real calendar; see
# `test_the_real_macro_calendar_running_out_reaches_a_live_cycle` and
# `test_the_suite_went_red_on_a_calendar_date_not_a_code_change`.
_PINNED_NOW = dt.datetime(2026, 1, 1, 11, 0, tzinfo=ET)


def test_the_macro_calendar_goes_red_before_it_runs_out():
    """The moment MACRO_SCHEDULE stops covering the present has a date, and
    nothing named it before this test existed.

    Pinned (N1): the runs-out date is synthetic, built `_LEAD_DAYS + 20`
    days ahead of a fixed `now`, so this never depends on the wall clock or
    on how close the real MACRO_SCHEDULE happens to be to running out today.
    """
    now = _PINNED_NOW
    last = now + dt.timedelta(days=_LEAD_DAYS + 20)
    schedule = [ScheduledEvent(
        "synthetic FOMC statement", last, "macro",
        source="synthetic, built only to pin this lead-time proof",
        confirmed=True)]
    assert macro_schedule_coverage(now, schedule=schedule).covered, (
        f"MACRO_SCHEDULE's last entry, {last:%Y-%m-%d %H:%M %Z}, is already "
        f"behind us: extend it with the next calendar year's FOMC and BLS "
        f"dates now")
    horizon = now + dt.timedelta(days=_LEAD_DAYS)
    assert macro_schedule_coverage(horizon, schedule=schedule).covered, (
        f"MACRO_SCHEDULE runs out at {last:%Y-%m-%d %H:%M %Z}, "
        f"{(last - now).days} days from now: extend it with the next "
        f"calendar year's FOMC and BLS dates before then")


def test_the_macro_calendar_alarm_is_not_vacuous():
    """The alarm above reads the wall clock, so today it is green by
    construction and proves nothing on its own. This pins the boundary: blind
    one second after the last entry, red `_LEAD_DAYS - 1` days before that."""
    last = max(e.when for e in MACRO_SCHEDULE)
    assert not macro_schedule_coverage(last + dt.timedelta(seconds=1)).covered, (
        "the calendar must go blind the instant its last entry passes")
    fires_at = last - dt.timedelta(days=_LEAD_DAYS - 1)
    assert not macro_schedule_coverage(fires_at + dt.timedelta(days=_LEAD_DAYS)).covered, (
        f"the alarm must be red by {fires_at:%Y-%m-%d}, which is "
        f"{_LEAD_DAYS - 1} days before the calendar runs out")
