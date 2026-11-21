"""Macro releases: the whole tape moving at a published minute.

The bot knew Tesla's own calendar and nothing else. Asked on the eve of the
2026-09-16 FOMC statement whether a rate decision was accounted for, the answer
was no: `TSLA_SCHEDULE` held four company events, and `events.py`'s own
docstring named "a Federal Reserve decision" as an example of scheduled news
while no such date existed anywhere in the system.

Every date here was read from a primary source on 2026-09-15 and each event
carries that source in `.source`. Every test is named after the way this could
go wrong, and the largest of those is over-blocking.
"""
from __future__ import annotations

import datetime as dt
import re

import pytest

from tbot.data.events import (
    MACRO_SCHEDULE,
    TSLA_SCHEDULE,
    earnings_coverage,
    is_in_event_window,
)

# The real zone, not a fixed offset. A hardcoded UTC-4 passed every test in
# September and failed on the November CPI date, because November is EST: the
# 08:45 it built was really 07:45 and fell outside the window it was asserting
# on. "Every timestamp is timezone-aware" is not satisfied by picking one of the
# two offsets and hoping the test dates stay on that side of the DST change.
from tbot.market_calendar import ET


def test_the_fomc_statement_tomorrow_is_known():
    """The question that prompted all of this."""
    fomc = [e for e in MACRO_SCHEDULE
            if e.when.date() == dt.date(2026, 9, 16) and "FOMC" in e.name]
    assert len(fomc) == 1, "the 2026-09-16 FOMC statement is not in the calendar"
    assert fomc[0].when.hour == 14 and fomc[0].when.minute == 0
    assert fomc[0].kind == "macro"
    assert fomc[0].confirmed is True
    assert "federalreserve.gov" in fomc[0].source


def test_no_new_position_into_the_statement_or_the_press_conference():
    day = dt.date(2026, 9, 16)
    for h, m in ((13, 35), (14, 0), (14, 30), (15, 29)):
        t = dt.datetime(day.year, day.month, day.day, h, m, tzinfo=ET)
        assert is_in_event_window(t) is not None, f"{h:02d}:{m:02d} was not refused"


def test_the_fomc_window_does_not_reach_the_opening_drive():
    """The drive fires 09:46-09:58 ET and is the only strategy that has traded.

    A window that swallowed it would cost the bot its entire trade flow on eight
    days a year to protect against an announcement six hours later.
    """
    day = dt.date(2026, 9, 16)
    for h, m in ((9, 46), (9, 58), (11, 50), (13, 29)):
        t = dt.datetime(day.year, day.month, day.day, h, m, tzinfo=ET)
        assert is_in_event_window(t) is None, f"{h:02d}:{m:02d} was wrongly refused"


@pytest.mark.parametrize("day", [dt.date(2026, 10, 14), dt.date(2026, 11, 10)])
def test_an_0830_release_window_closes_before_the_opening_bell(day):
    """CPI and the jobs report land at 08:30, an hour before the market opens.

    By 09:30 the number is in the opening print -- which is the price the
    opening drive measures its move from -- so refusing entries after the bell
    would remove the drive on all 24 of those days for a risk that R10 already
    prices directly off the volatility term structure.
    """
    pre = dt.datetime(day.year, day.month, day.day, 8, 45, tzinfo=ET)
    assert is_in_event_window(pre) is not None, "the release itself is not recorded"

    for h, m in ((9, 30), (9, 46), (10, 0)):
        t = dt.datetime(day.year, day.month, day.day, h, m, tzinfo=ET)
        assert is_in_event_window(t) is None, \
            f"{h:02d}:{m:02d} blocked on a pre-open release day"


# The most of ONE calendar year's weekdays that macro windows may touch.
#
# Why 0.15, and why it is a share of one year: a macro window is intraday (the
# test below caps it at three hours) and refuses entries only inside itself, so
# the share of weekdays it touches is just "how many release days a year there
# are". The full 2026 calendar (8 FOMC, 12 CPI, 12 jobs reports) touches 32 of
# 261 weekdays, 12.3%. 0.15 leaves room for the BLS calendar of a later year to
# differ a little from that one, and it sits far under the 41% the day-granularity
# blackout would cost, which is the failure this test exists to catch.
#
# It was a count of the blocked days of EVERY row divided by the weekdays of 2026
# alone. That is right while the file holds one year, and wrong the moment it holds
# two: the eight 2027 FOMC rows made it 40 of 261, 15.3%, and the test went red for
# a calendar that blocks 3% of 2027. A window of 2027 is a window of 2027's year.
MACRO_MAX_SHARE_OF_A_YEAR = 0.15


def _weekdays_in(year: int) -> int:
    day, n = dt.date(year, 1, 1), 0
    while day.year == year:
        n += day.weekday() < 5
        day += dt.timedelta(days=1)
    return n


def _blocked_share_by_year(schedule) -> dict[int, tuple[int, int]]:
    """``{year: (weekdays a macro window touches, weekdays in that year)}``."""
    blocked: dict[int, set[dt.date]] = {}
    for e in schedule:
        start, end = e.window()
        d = start.date()
        while d <= end.date():
            if d.weekday() < 5:
                blocked.setdefault(d.year, set()).add(d)
            d += dt.timedelta(days=1)
    return {y: (len(days), _weekdays_in(y)) for y, days in sorted(blocked.items())}


def test_the_macro_calendar_does_not_eat_the_trading_year():
    """The failure this design exists to avoid, asserted as a number.

    Applying the day-granularity blackout -- two days before, one day after --
    to the 2026 FOMC, CPI and Employment Situation calendars blocks 106 of 261
    weekdays: 41% of the year, on a bot whose measured problem is that it trades
    too little. R17's spanning half against deliveries already cost 11 of 13
    candidates in one live session; this would be the same error much larger.

    Counted per calendar year (see `MACRO_MAX_SHARE_OF_A_YEAR`).
    """
    for e in MACRO_SCHEDULE:
        start, end = e.window()
        assert end - start <= dt.timedelta(hours=3), (
            f"{e.name}: a {end - start} macro window is a day blackout in "
            f"disguise")
    shares = _blocked_share_by_year(MACRO_SCHEDULE)
    assert 2026 in shares, shares
    for year, (blocked, weekdays) in shares.items():
        assert blocked / weekdays < MACRO_MAX_SHARE_OF_A_YEAR, (
            f"{year}: {blocked} of {weekdays} weekdays touched -- too much of "
            f"the year")


def test_a_year_of_day_blackouts_still_fails_the_per_year_limit():
    """The per-year count must not be a way to stop failing. The same 2026 rows
    with the old two-days-before, one-day-after window are over the limit."""
    from dataclasses import replace

    day_blackout = [
        replace(e, blackout_before=dt.timedelta(days=2),
                blackout_after=dt.timedelta(days=1))
        for e in MACRO_SCHEDULE if e.when.year == 2026]
    blocked, weekdays = _blocked_share_by_year(day_blackout)[2026]
    assert blocked / weekdays > MACRO_MAX_SHARE_OF_A_YEAR, (blocked, weekdays)


def test_macro_events_do_not_trigger_the_earnings_blackout():
    """R17's multi-day blackout is measured on a single company's own event.

    -11% at t=19.55 is about premium bought into *this stock's* announcement.
    Extending it to a rate decision would be an analogy, not a measurement.
    """
    for e in MACRO_SCHEDULE:
        assert e.kind == "macro", f"{e.name} would be caught by the R17 blackout"


def test_a_rate_decision_is_never_mistaken_for_an_earnings_date():
    """`earnings_coverage` answers "where is the next EARNINGS announcement".

    It reads `TSLA_SCHEDULE` alone, deliberately. Feeding it the macro calendar
    would make R17's spanning half measure a contract's tenor against the Fed.
    """
    now = dt.datetime(2026, 9, 16, 12, 0, tzinfo=ET)
    coverage = earnings_coverage(now)
    assert coverage.covered
    for attr in ("when", "next_at", "next_event"):
        got = getattr(coverage, attr, None)
        when = getattr(got, "when", got)
        if isinstance(when, dt.datetime):
            assert when.date() != dt.date(2026, 9, 16), \
                "earnings coverage picked up the FOMC date"


# The day each year's rows were read from their publisher. A row says when ITS OWN
# source was read: the 2026 rows on 2026-09-15, the 2027 FOMC rows on 2026-11-20
# (the Fed's page, "Last Update: November 18, 2026"). The test asserted the 2026
# read date on every row, so a row read later had to lie about when it was read.
# A year with no entry here fails with the instruction to add one.
_READ_ON = {2026: "2026-09-15", 2027: "2026-11-20"}
_READ_DATE = re.compile(r"read 20\d\d-\d\d-\d\d")


def test_every_macro_date_carries_the_source_it_was_read_from():
    """Four literal datetimes that gate money had to name their provenance, and
    thirty-two more do not get an exemption."""
    for e in MACRO_SCHEDULE:
        assert e.source and len(e.source) > 30, f"{e.name} has no usable source"
        assert any(h in e.source for h in ("federalreserve.gov", "bls.gov")), \
            f"{e.name}: source does not name a primary publisher"
        assert _READ_DATE.search(e.source), \
            f"{e.name}: source does not say when it was read"
        read_on = _READ_ON.get(e.when.year)
        assert read_on is not None, (
            f"{e.name}: no read date is recorded for {e.when.year} rows; add "
            f"the day they were read to _READ_ON")
        assert f"read {read_on}" in e.source, (
            f"{e.name}: source does not carry its own read date, {read_on}")


def test_the_company_calendar_is_unchanged():
    """The macro work must not have moved Tesla's own dates."""
    assert len(TSLA_SCHEDULE) == 4
    assert {e.kind for e in TSLA_SCHEDULE} == {"earnings", "deliveries"}
    for e in TSLA_SCHEDULE:
        start, end = e.window()
        if e.kind == "earnings":
            # Earnings keep exactly their window: three days before, one after.
            assert (start, end) == (e.when - dt.timedelta(days=3),
                                    e.when + dt.timedelta(days=1)), \
                f"{e.name}: the earnings blackout moved"
        else:
            # Updated 2026-10-01 (R17D-A, operator-approved): a deliveries
            # release is blacked out only from its release minute, for under
            # an hour. This assertion used to say "at least three days" of
            # every company entry; that is now true of earnings alone, and the
            # deliveries entries are pinned to the other side so neither can
            # drift back unseen.
            assert start == e.when and end - start < dt.timedelta(hours=1), \
                f"{e.name}: the deliveries window is not the intraday one"
