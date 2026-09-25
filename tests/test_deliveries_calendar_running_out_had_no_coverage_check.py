"""BLIND-RUN-DEFERRED survivor 18 (data-feeds#10): deliveries entries can run
out, or the unconfirmed Q3 2026 deliveries date can pass, while nothing
watches for it the way ``earnings_coverage`` watches earnings.

``TSLA_SCHEDULE`` holds two kinds, earnings and deliveries, and until this
file existed only earnings had a coverage check. Deliveries carries exactly
the same latent failure earnings had before 2026-09-15: R17's day-window
blackout (`is_in_event_window`, which covers ``kind in ("earnings",
"deliveries")`` identically) goes silently blind past the end of the list,
and none of the four ``TSLA_SCHEDULE`` entries is ever marked ``confirmed``,
so the unconfirmed-date-passed branch is not a hypothetical.

This does not extend R17's *spanning* refusal (a contract whose life crosses
the announcement) to deliveries -- that was tried and cost 11 of 13
otherwise-actionable candidates in a live session, and R17's own docstring
records the decision to keep it earnings-only. ``deliveries_coverage`` is
detection, not a new gate: see
``test_deliveries_calendar_running_out_does_not_change_what_r17_refuses``.
"""
import datetime as dt

from tbot.data.events import TSLA_SCHEDULE, ScheduledEvent, deliveries_coverage
from tbot.market_calendar import ET


# ----------------------------------------------------- the missing capability
def test_deliveries_coverage_says_why_it_cannot_answer():
    """Mirrors `test_earnings_coverage_says_why_it_cannot_answer`: before
    this existed, nothing could tell "no deliveries event is near" apart
    from "the calendar stopped covering the present"."""
    passed_guess = [ScheduledEvent(
        "Q3 2026 deliveries", dt.datetime(2026, 10, 2, 9, 1, tzinfo=ET),
        "deliveries", source="extrapolated from Tesla's deliveries cadence",
        confirmed=False)]
    when = dt.datetime(2026, 10, 5, 11, 0, tzinfo=ET)

    coverage = deliveries_coverage(when, schedule=passed_guess)

    assert coverage.event is None
    assert "Q3 2026 deliveries" in coverage.gap
    assert "2026-10-02" in coverage.gap

    confirmed = [ScheduledEvent(
        "Q3 2026 deliveries", dt.datetime(2026, 10, 9, 9, 1, tzinfo=ET),
        "deliveries", source="Tesla IR press release", confirmed=True)]
    ahead = deliveries_coverage(when, schedule=confirmed)
    assert ahead.event is not None and ahead.gap == ""


def test_deliveries_coverage_steps_over_a_confirmed_announcement():
    """A date read off Tesla's own release can be believed to have
    happened; the calendar moves on to the next deliveries entry."""
    schedule = [
        ScheduledEvent("Q3 2026 deliveries", dt.datetime(2026, 10, 2, 9, 1, tzinfo=ET),
                       "deliveries", source="Tesla IR press release", confirmed=True),
        ScheduledEvent("Q4 2026 deliveries", dt.datetime(2027, 1, 4, 9, 1, tzinfo=ET),
                       "deliveries", source="extrapolated", confirmed=False),
    ]
    coverage = deliveries_coverage(dt.datetime(2026, 11, 3, 11, 0, tzinfo=ET),
                                   schedule=schedule)
    assert coverage.event is not None
    assert coverage.event.name == "Q4 2026 deliveries"


def test_deliveries_coverage_reads_todays_real_calendar_correctly():
    """Requirement zero: the new check must read the actual TSLA_SCHEDULE
    correctly right now, before it is ever wired to anything."""
    now = dt.datetime(2026, 9, 24, 11, 0, tzinfo=ET)
    coverage = deliveries_coverage(now)
    assert coverage.covered, coverage.gap
    assert coverage.event.name == "Q3 2026 deliveries"


def test_deliveries_calendar_running_out_does_not_change_what_r17_refuses():
    """Requirement zero, the other direction: adding this coverage check
    must not resurrect the 11-of-13 over-blocking mistake. R17's spanning
    refusal stays earnings-only; this function has no caller in
    ``r17_no_premium_across_earnings``."""
    import inspect

    from tbot.risk import rules as rules_module
    src = inspect.getsource(rules_module.r17_no_premium_across_earnings)
    assert "deliveries_coverage" not in src, (
        "deliveries_coverage must stay a detection-only helper; wiring it "
        "into R17's refusal would re-run the 11-of-13 mistake its own "
        "docstring already walked back")


# ------------------------------------------------------- the wall-clock alarm
# Mirrors test_earnings_calendar.py's `_LEAD_DAYS` alarm, for the half of
# TSLA_SCHEDULE that never had one. Shorter than the earnings alarm's 14:
# Q3 2026 deliveries, unconfirmed, is only about a week out as this is
# written, and a lead longer than that runway would make this test red on
# arrival for a reason that has nothing to do with whether the fix works.
_LEAD_DAYS = 5


def _deliveries_runs_out_at() -> dt.datetime:
    deliveries = sorted((e for e in TSLA_SCHEDULE if e.kind == "deliveries"),
                        key=lambda e: e.when)
    assert deliveries, "the calendar holds no deliveries entry at all"
    for event in deliveries:
        if not event.confirmed:
            return event.when
    return deliveries[-1].when


# N1, round 2: this alarm used to read `dt.datetime.now(ET)` against the
# REAL `TSLA_SCHEDULE`, which makes it a timer wired to the suite's own exit
# code rather than a test of the code under change: the real unconfirmed
# Q3 2026 deliveries entry was due 2026-09-27 09:01 ET, three days after
# this was written, and from that moment the "full suite green before
# merge" gate would have failed for every fix group in the repository,
# whether or not the code they touched had anything to do with this
# calendar. Below is pinned to a fixed, synthetic instant instead: it proves
# the LEAD-TIME ARITHMETIC (silent this far out, red `_LEAD_DAYS` days
# before a runs-out date) against a schedule built relative to that fixed
# instant, never against the wall clock or the real TSLA_SCHEDULE dates.
# The real calendar's real staleness is the runtime alarm's job now --
# `Engine.tick` calls `deliveries_coverage` every cycle and the result is a
# visible WARNING in `CycleResult.errors` and the dashboard, not a failing
# test -- see
# `test_the_real_deliveries_calendar_running_out_reaches_a_live_cycle` and
# `test_the_suite_went_red_on_a_calendar_date_not_a_code_change`.
_PINNED_NOW = dt.datetime(2026, 1, 1, 11, 0, tzinfo=ET)


def test_the_deliveries_calendar_goes_red_before_it_runs_out():
    """The halt had a date and nothing named it -- the same gap
    `test_the_earnings_calendar_goes_red_before_r17_starts_refusing_everything``
    closed for earnings, now closed for the other half of the same list.

    Pinned (N1): the runs-out date is synthetic, built `_LEAD_DAYS + 20`
    days ahead of a fixed `now`, so this never depends on the wall clock or
    on how close the real TSLA_SCHEDULE happens to be to running out today.
    """
    now = _PINNED_NOW
    runs_out = now + dt.timedelta(days=_LEAD_DAYS + 20)
    schedule = [ScheduledEvent(
        "synthetic deliveries", runs_out, "deliveries",
        source="synthetic, built only to pin this lead-time proof",
        confirmed=False)]
    assert deliveries_coverage(now, schedule=schedule).covered, (
        f"the deliveries calendar stopped covering the present at "
        f"{runs_out:%Y-%m-%d %H:%M %Z}: "
        f"{deliveries_coverage(now, schedule=schedule).gap}")
    horizon = now + dt.timedelta(days=_LEAD_DAYS)
    assert deliveries_coverage(horizon, schedule=schedule).covered, (
        f"the deliveries calendar runs out at {runs_out:%Y-%m-%d %H:%M %Z}, "
        f"{(runs_out - now).days} days from now: refresh TSLA_SCHEDULE's "
        f"deliveries entries against Tesla's own release before then")


def test_the_deliveries_calendar_alarm_is_not_vacuous():
    """Pins the boundary the alarm above asserts: blind one second after the
    calendar runs out, red `_LEAD_DAYS - 1` days before that."""
    runs_out = _deliveries_runs_out_at()
    assert not deliveries_coverage(runs_out + dt.timedelta(seconds=1)).covered, (
        "the deliveries calendar must go blind the instant its last "
        "trusted date passes")
    fires_at = runs_out - dt.timedelta(days=_LEAD_DAYS - 1)
    assert not deliveries_coverage(fires_at + dt.timedelta(days=_LEAD_DAYS)).covered, (
        f"the alarm must be red by {fires_at:%Y-%m-%d}, which is "
        f"{_LEAD_DAYS - 1} days before the halt")
