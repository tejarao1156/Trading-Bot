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
    macro_family,
)

# The real zone, not a fixed offset. A hardcoded UTC-4 passed every test in
# September and failed on the November CPI date, because November is EST: the
# 08:45 it built was really 07:45 and fell outside the window it was asserting
# on. "Every timestamp is timezone-aware" is not satisfied by picking one of the
# two offsets and hoping the test dates stay on that side of the DST change.
from tbot.market_calendar import ET, is_trading_day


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


# The day each (year, family)'s rows were read from their publisher. A row says when ITS OWN
# source was read: the 2026 rows on 2026-09-15, the 2027 FOMC rows on 2026-11-20 (the Fed's
# page, "Last Update: November 18, 2026"). The test asserted the 2026 read date on every row,
# so a row read later had to lie about when it was read.
#
# Keyed by year AND family, not by year alone: the 2027 BLS rows will be read by a person on
# another day than the 2027 FOMC rows, and one date per year could hold only one of them (the
# review's finding C3: the honest row failed, and the instruction to "edit _READ_ON[2027]"
# would have failed the FOMC rows instead). When the BLS rows land, add
# (2027, "CPI") and (2027, "jobs report") with the day they were read.
_READ_ON = {
    (2026, "FOMC"): "2026-09-15",
    (2026, "CPI"): "2026-09-15",
    (2026, "jobs report"): "2026-09-15",
    (2027, "FOMC"): "2026-11-20",
}
_READ_DATE = re.compile(r"read 20\d\d-\d\d-\d\d")


def _source_problem(e, read_on) -> str | None:
    """Why this row's source is not honest about when it was read, or None."""
    if not (e.source and len(e.source) > 30):
        return f"{e.name} has no usable source"
    if not any(h in e.source for h in ("federalreserve.gov", "bls.gov")):
        return f"{e.name}: source does not name a primary publisher"
    if not _READ_DATE.search(e.source):
        return f"{e.name}: source does not say when it was read"
    key = (e.when.year, macro_family(e))
    day = read_on.get(key)
    if day is None:
        return (f"{e.name}: no read date is recorded for {key}; add the day those rows "
                f"were read to _READ_ON")
    if f"read {day}" not in e.source:
        return f"{e.name}: source does not carry its own read date, {day}"
    return None


def test_every_macro_date_carries_the_source_it_was_read_from():
    """Four literal datetimes that gate money had to name their provenance, and
    thirty-two more do not get an exemption."""
    for e in MACRO_SCHEDULE:
        problem = _source_problem(e, _READ_ON)
        assert problem is None, problem


def test_rows_of_one_year_read_on_two_days_are_both_honest():
    """The case the per-year map could not hold: the 2027 FOMC rows read on one day and the
    2027 BLS rows read by a person on another. Each passes against its own family's date, and
    a BLS row that carries the FOMC rows' date, or a family with no entry, does not.

    The map and every row are hand-built here, and none is read from the real ``_READ_ON`` or
    the real ``MACRO_SCHEDULE``. The first version built ``{**_READ_ON, ...}`` and took the 2027
    jobs report as its "no entry" case, so the day the real map held that key the case had a
    date and the test raised ``TypeError`` (DATA-4 review note N1;
    ``test_the_two_day_read_test_raised_when_the_bls_rows_landed``). The "no entry" family is
    now one that no real map will hold: a row whose name starts with none of the three real
    families is ``other macro``, and ``_READ_ON`` has no such key."""
    from tbot.data.events import ScheduledEvent

    read_on = {(2027, "FOMC"): "2026-11-20", (2027, "CPI"): "2026-12-02"}

    def row(name, when, source):
        return ScheduledEvent(name, when, "macro", source=source, confirmed=True)

    fomc = row("FOMC statement Jan 27", dt.datetime(2027, 1, 27, 14, 0, tzinfo=ET),
               "federalreserve.gov/monetarypolicy/fomccalendars.htm, read 2026-11-20 23:58 ET "
               "by the builder")
    cpi = row("CPI Jan 2027", dt.datetime(2027, 1, 13, 8, 30, tzinfo=ET),
              "bls.gov/schedule/news_release/cpi.htm, read 2026-12-02 by the operator in a browser")
    assert macro_family(fomc) == "FOMC" and macro_family(cpi) == "CPI"
    assert _source_problem(fomc, read_on) is None
    assert _source_problem(cpi, read_on) is None
    wrong_day = row("CPI Jan 2027", cpi.when,
                    "bls.gov/schedule/news_release/cpi.htm, read 2026-11-20 by the operator")
    assert "does not carry its own read date" in _source_problem(wrong_day, read_on)
    unlisted = row("quarterly note Jan 2027", dt.datetime(2027, 1, 8, 8, 30, tzinfo=ET),
                   "bls.gov/schedule/news_release/empsit.htm, read 2026-12-02 by the operator")
    assert macro_family(unlisted) == "other macro", "the 'no entry' family must be one no map holds"
    assert (2027, "other macro") not in _READ_ON
    assert "no read date is recorded" in _source_problem(unlisted, read_on)


def test_the_two_day_read_test_raised_when_the_bls_rows_landed(monkeypatch):
    """DATA-4 review note N1: the day a person adds the 2027 BLS rows they also add
    ``(2027, "CPI")`` and ``(2027, "jobs report")`` to the real ``_READ_ON`` map, which is the
    instruction the map's own comment gives. The test above built its map as
    ``{**_READ_ON, ...}`` and used the 2027 jobs report as its "no read date is recorded" case,
    so on that day the case had a date, ``_source_problem`` returned ``None`` and the test died
    with ``TypeError: argument of type 'NoneType' is not iterable`` instead of passing. A test
    that goes red on the very edit the repository asks for punishes the person doing it.

    This puts those two entries in the real map, as the edit will, and runs the test again.
    """
    monkeypatch.setitem(_READ_ON, (2027, "CPI"), "2026-12-02")
    monkeypatch.setitem(_READ_ON, (2027, "jobs report"), "2026-12-02")
    test_rows_of_one_year_read_on_two_days_are_both_honest()


# The statement days of the Fed's 2027 calendar, as the Fed's page lists them
# (federalreserve.gov/monetarypolicy/fomccalendars.htm, "2027 FOMC Meetings", read
# 2026-11-20 23:58 ET, page last updated 2026-11-18): eight two-day meetings, the
# statement on the second day. Typed here on purpose: this pins the data, and the
# data is what the Fed published.
FOMC_2027 = [dt.date(2027, 1, 27), dt.date(2027, 3, 17), dt.date(2027, 4, 28),
             dt.date(2027, 6, 9), dt.date(2027, 7, 28), dt.date(2027, 9, 15),
             dt.date(2027, 10, 27), dt.date(2027, 11, 17)]


def test_the_2027_fomc_statements_are_in_the_calendar():
    """The calendar ended at the CPI of 10 Dec 2026: from 11 Dec the bot would have
    traded into a rate decision with no refusal and logged CALENDAR_STALE every cycle."""
    rows = [e for e in MACRO_SCHEDULE
            if e.name.startswith("FOMC") and e.when.year == 2027]
    assert sorted(e.when.date() for e in rows) == FOMC_2027
    for e in rows:
        assert e.kind == "macro" and e.confirmed is True
        assert e.when.tzinfo is not None, f"{e.name}: a naive timestamp"
        assert e.when.astimezone(ET).time() == dt.time(14, 0), (
            f"{e.name}: not 14:00 on the Eastern clock")
        assert e.when.weekday() == 2, f"{e.name}: not a Wednesday"
        assert is_trading_day(e.when.date()), (
            f"{e.name}: not a trading day on the exchange calendar")
        assert is_trading_day(e.when.date() - dt.timedelta(days=1)), (
            f"{e.name}: the first day of the meeting is not a trading day")
        # The same window every FOMC statement has: 30 min before, 90 after.
        assert e.window() == (e.when - dt.timedelta(minutes=30),
                              e.when + dt.timedelta(minutes=90)), e.name
        assert "federalreserve.gov" in e.source and "tentative" in e.source, e.name
        assert str(e.when.year) in e.name, (
            f"{e.name}: the name must carry the year, or it repeats a 2026 name")


def test_the_october_2027_meeting_carries_the_pages_own_caveat():
    """The Fed's page labels 26-27 Oct 2027 a "Monetary Policy Strategy Meeting" and does
    not say a normal statement follows. The row is an ordinary statement day, with the
    doubt written on it, not left for someone to rediscover."""
    row = next(e for e in MACRO_SCHEDULE if e.when.date() == dt.date(2027, 10, 27))
    assert "Monetary Policy Strategy Meeting" in row.note
    others = [e for e in MACRO_SCHEDULE
              if e.name.startswith("FOMC") and e is not row]
    assert all("Strategy" not in e.note for e in others)


def test_a_2027_statement_name_does_not_repeat_a_2026_name():
    names = [e.name for e in MACRO_SCHEDULE]
    assert len(names) == len(set(names))


def test_the_2026_fomc_rows_did_not_move():
    """Adding a year must not touch the year already read."""
    got = sorted(e.when.date() for e in MACRO_SCHEDULE
                 if e.name.startswith("FOMC") and e.when.year == 2026)
    assert got == [dt.date(2026, m, d) for m, d in
                   ((1, 28), (3, 18), (4, 29), (6, 17), (7, 29), (9, 16),
                    (10, 28), (12, 9))]


# (clock time, inside the FOMC window?) around one statement day. The window is 30
# minutes before the 14:00 statement to 90 after it, both ends included.
_AROUND_A_STATEMENT = [((9, 31), False), ((13, 29), False), ((13, 30), True),
                       ((14, 0), True), ((14, 30), True), ((15, 30), True),
                       ((15, 31), False)]


def test_each_2027_statement_refuses_new_entries_from_1330_to_1530_and_no_other_time():
    """What R17 reads (`is_in_event_window`) for the new rows: the same window the 2026
    statements have, on the eight statement days, and nothing on the day outside it."""
    rows = [e for e in MACRO_SCHEDULE
            if e.name.startswith("FOMC") and e.when.year == 2027]
    assert len(rows) == 8
    for e in rows:
        day = e.when.date()
        for (h, m), inside in _AROUND_A_STATEMENT:
            t = dt.datetime(day.year, day.month, day.day, h, m, tzinfo=ET)
            got = is_in_event_window(t, schedule=MACRO_SCHEDULE)
            assert (got is not None and got.name == e.name) == inside, (
                f"{e.name} at {h:02d}:{m:02d}: {got and got.name}")


def test_r17_refuses_a_new_position_inside_each_2027_statement_window():
    """The rule itself, not just the window function, on every 2027 statement day. The
    27 Jan statement shares its day with Tesla's Q4 2026 earnings entry, whose window R17
    also refuses on, so there the answer is a refusal for either reason."""
    from tbot.risk.rules import r17_no_premium_across_earnings
    from tests.test_risk_rules import ctx, single_leg

    rows = [e for e in MACRO_SCHEDULE
            if e.name.startswith("FOMC") and e.when.year == 2027]
    for e in rows:
        day = e.when.date()
        for h, m in ((13, 30), (14, 0), (14, 30), (15, 30)):
            t = dt.datetime(day.year, day.month, day.day, h, m, tzinfo=ET)
            v = r17_no_premium_across_earnings(single_leg(), ctx(now=t, asof=day))
            assert not v.passed, f"{e.name} at {h:02d}:{m:02d}: a new position was allowed"
            if day != dt.date(2027, 1, 27):
                assert "release window" in v.detail, (e.name, v.detail)


def test_the_2027_rows_block_no_time_before_27_jan_2027():
    """Adding the 2027 FOMC rows changes no refusal before the first statement: the earliest
    window any of them opens is 27 Jan 2027 13:30 ET, and every day from now to the day
    before gives the same answer with and without them. (Only the FOMC rows of 2027: a later
    BLS row of 2027 is not one of them and has its own windows.)"""
    from tbot.data.events import TSLA_SCHEDULE

    new_rows = [e for e in MACRO_SCHEDULE
                if e.when.year == 2027 and macro_family(e) == "FOMC"]
    assert len(new_rows) == 8
    assert min(e.window()[0] for e in new_rows) == dt.datetime(2027, 1, 27, 13, 30, tzinfo=ET)
    without = TSLA_SCHEDULE + [e for e in MACRO_SCHEDULE if not any(e is n for n in new_rows)]
    with_rows = TSLA_SCHEDULE + MACRO_SCHEDULE
    day = dt.date(2026, 11, 21)
    while day <= dt.date(2027, 1, 26):
        for h, m in ((0, 0), (8, 30), (9, 31), (13, 30), (14, 0), (15, 30), (23, 59)):
            t = dt.datetime(day.year, day.month, day.day, h, m, tzinfo=ET)
            a = is_in_event_window(t, schedule=without)
            b = is_in_event_window(t, schedule=with_rows)
            assert (a and a.name) == (b and b.name), (t, a, b)
        day += dt.timedelta(days=1)


def test_the_company_calendar_is_unchanged():
    """The macro work must not have moved Tesla's own dates.

    This pinned ``len(TSLA_SCHEDULE) == 4``. W3-CAL C3-1 added two unconfirmed Q1 2027 rows, and
    every quarterly refresh adds one more, so a count would go red on each of them. What it
    guarded is that the four rows of the 21 Nov 2026 list are still there, each by name, and that
    the list holds company events only. Both are checked; the count is not."""
    names = {e.name for e in TSLA_SCHEDULE}
    assert {"Q3 2026 deliveries", "Q3 2026 earnings", "Q4 2026 deliveries",
            "Q4 2026 earnings"} <= names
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
