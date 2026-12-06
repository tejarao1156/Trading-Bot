"""W3-CAL C3-1: Tesla's event calendar past Thu 28 Jan 2027.

The list ends in two guesses, ``Q4 2026 deliveries`` and ``Q4 2026 earnings`` (Wed 27 Jan 2027
16:05 ET), and the coverage code (``_schedule_coverage``) will not step over an unconfirmed row
that has passed. So the earnings calendar goes blind at the minute of that guess, and R17 refuses
every new position from Thu 28 Jan 2027 16:06 ET, with or without a row after it. Evidence:
``docs/audit/research/calendar-refresh-2026-11-21.md`` section 1.1 (a read-only probe, 21 Nov 2026).

What this file pins, and what it does not:

* The two ``Q1 2027`` rows exist, as guesses, with their own sources. They exist so that the
  January edit is ONE in-place edit of the Q4 row, and the list cannot run out behind it.
* **They do not remove the cliff.** The cliff goes away only when a person reads Tesla's Q4
  deliveries release (2 to 4 Jan 2027), replaces the Q4 earnings row in place with the date Tesla
  names and ``confirmed=True``, and a source that says what was read. Nothing here confirms any
  Tesla date. Loosening ``_schedule_coverage`` so that it steps over a passed guess when a later
  row exists would remove the cliff without a date; it loosens R17 (a report that slips past the
  guess would be traded into), needs the operator's word, and is NOT built.

The tests build their calendars by ``dataclasses.replace`` copies of the shipped rows and never
edit the real list. The ones that hold the cliff force the Q4 earnings row back to a guess, as
``test_the_q3_earnings_date_stayed_a_guess_after_tesla_announced_it`` does, so the legitimate
January edit does not fail them. Every walk reads the real ``earnings_coverage`` /
``deliveries_coverage``; no expected blind minute is typed: each is derived from the rows.
"""

from __future__ import annotations

import ast
import contextlib
import dataclasses
import datetime as dt
import functools
import importlib
import inspect
import re
import sys
from pathlib import Path

import pytest

from tbot.data import events as events_module
from tbot.data.events import (
    _DELIVERIES_AFTER,
    _DELIVERIES_BEFORE,
    _LEAD_TIME_TRADING_DAYS,
    MACRO_SCHEDULE,
    TSLA_SCHEDULE,
    deliveries_coverage,
    earnings_coverage,
    is_in_event_window,
    next_scheduled,
    same_day_cutoff,
    upcoming_events,
)
from tbot.market_calendar import ET, is_trading_day, session_for
from tbot.risk.exits import PRE_RELEASE_DAYS, ExitRules, event_aware_rules
from tbot.risk.rules import r17_no_premium_across_earnings
from tests.test_risk_rules import ctx, quote, single_leg
from tests.test_the_q3_earnings_date_stayed_a_guess_after_tesla_announced_it import (
    _what_the_source_never_says,
)

EVENTS_FILE = Path(events_module.__file__)
STALE = "CALENDAR_STALE: "


def _row(name: str) -> events_module.ScheduledEvent | None:
    return next((e for e in TSLA_SCHEDULE if e.name == name), None)


Q4_EARNINGS = _row("Q4 2026 earnings")
Q4_DELIVERIES = _row("Q4 2026 deliveries")
Q1_EARNINGS = _row("Q1 2027 earnings")
Q1_DELIVERIES = _row("Q1 2027 deliveries")
Q1_NAMES = ("Q1 2027 earnings", "Q1 2027 deliveries")


def _need_the_q1_rows() -> None:
    """The tests below are about a Q1 row BESIDE a stale Q4 guess, so they need the rows."""
    assert Q1_EARNINGS is not None and Q1_DELIVERIES is not None, (
        "TSLA_SCHEDULE holds no 'Q1 2027 earnings' / 'Q1 2027 deliveries' row: the January edit "
        "would be two edits (Q4 in place, then a new row), and the list could run out behind it")

# A source that says what was read, as the in-place January edit must write it. Written in the
# "2 Jan 2027" style: an ISO date in a source is read as an example date by another test.
_CONFIRMED_SOURCE = (
    "Tesla's own announcement, in its Q4 2026 production-and-deliveries release of 4 Jan 2027. "
    "Secondary reading: a wire copy of that release, read on 4 Jan 2027 by a person. A primary "
    "page was not read")


def _at(day: dt.date, hh: int = 10, mm: int = 0) -> dt.datetime:
    return dt.datetime(day.year, day.month, day.day, hh, mm, tzinfo=ET)


def _replace_row(schedule, name, **changes):
    return [dataclasses.replace(e, **changes) if e.name == name else e for e in schedule]


def _without(schedule, *names):
    return [e for e in schedule if e.name not in names]


def _q4_guess_schedule(schedule=None):
    """The shipped list with the Q4 earnings row forced back to a guess: the state of 21 Nov
    2026. Forced, so the legitimate January edit does not turn the tests that hold the cliff red."""
    _need_the_q1_rows()
    schedule = list(TSLA_SCHEDULE) if schedule is None else schedule
    return _replace_row(schedule, Q4_EARNINGS.name, confirmed=False)


def _q4_deliveries_guess_schedule(schedule=None):
    """The shipped list with the Q4 DELIVERIES row forced back to a guess (REVIEW R3): January's
    step 3 replaces that row in place with ``confirmed=True``, and the deliveries tests that hold
    the Q4 deliveries cliff must not read the person's edit as a defect."""
    schedule = list(TSLA_SCHEDULE) if schedule is None else schedule
    return _replace_row(schedule, Q4_DELIVERIES.name, confirmed=False)


def _q4_edited_in_place(schedule=None):
    """The one edit January needs: the Q4 earnings row replaced in place, confirmed, with a
    source that says what was read. The date is left where it is: only the flag and the source
    move, so every derived minute below is derived from the same row."""
    _need_the_q1_rows()
    schedule = list(TSLA_SCHEDULE) if schedule is None else schedule
    row = dataclasses.replace(Q4_EARNINGS, confirmed=True, source=_CONFIRMED_SOURCE)
    assert not _what_the_source_never_says(row.source)
    return [row if e.name == Q4_EARNINGS.name else e for e in schedule]


@pytest.fixture(autouse=True)
def _cached_trading_days(monkeypatch):
    """The lead-time walk asks ``is_trading_day`` for up to 60 days on every coverage call. A
    dictionary in front of it gives the same answers and makes a walk of thousands of probe
    minutes take seconds. The function behind it is the real one."""
    monkeypatch.setattr(events_module, "is_trading_day",
                        functools.lru_cache(maxsize=None)(events_module.is_trading_day))


def _covered(schedule, when, kind="earnings") -> bool:
    fn = earnings_coverage if kind == "earnings" else deliveries_coverage
    return fn(when, schedule, quiet=True).covered


def _first_blind_minute(schedule, start, end, kind="earnings"):
    """The first minute in ``[start, end]`` at which the calendar cannot answer, found by walking
    the real coverage function: hourly across the range, then minute by minute across the hour
    before the first blind sample. ``None`` when every sample is covered.

    Coverage only ever goes covered to blind and stays there (a passed guess stops the walk for
    good, and a list that has ended stays ended), so the hourly samples cannot step over a
    blind spell."""
    t = start
    while t <= end:
        if not _covered(schedule, t, kind):
            break
        t += dt.timedelta(hours=1)
    else:
        return None
    minute = max(start, t - dt.timedelta(hours=1))
    while _covered(schedule, minute, kind):
        minute += dt.timedelta(minutes=1)
    return minute


def _end_of_list(schedule, kind="earnings") -> dt.datetime:
    return max(e.when for e in schedule if e.kind == kind) + dt.timedelta(days=2)


def _derived_first_blind(schedule, kind="earnings") -> dt.datetime:
    """Where the rows say the calendar goes blind: the first unconfirmed row of the kind (a guess
    that has passed stops the walk), or the last row of the kind when every one is confirmed.
    Derived from the rows handed in, never typed."""
    rows = sorted((e for e in schedule if e.kind == kind), key=lambda e: e.when)
    for row in rows:
        if not row.confirmed:
            return row.when
    return rows[-1].when


def _probe(schedule):
    """THE PROBE as a function: ``(the first blind minute the real coverage code reports, the
    first blind minute the rows say)``, walking from Mon 25 Jan 2027. The two are computed apart,
    so a loosened coverage function makes them differ."""
    start = dt.datetime(2027, 1, 25, 9, 0, tzinfo=ET)
    return (_first_blind_minute(schedule, start, _end_of_list(schedule)),
            _derived_first_blind(schedule))


def _loosened(real):
    """``_schedule_coverage`` with the loosening the repository refuses to build: a passed guess
    is stepped over when a later row of the same kind exists."""
    def loosened(now, kind, schedule, refresh_hint, **kw):
        rows = sorted((e for e in schedule if e.kind == kind), key=lambda e: e.when)
        kept = [e for e in schedule
                if e.kind != kind or e.confirmed or e.when > now or e is rows[-1]]
        return real(now, kind, kept, refresh_hint, **kw)
    return loosened


def _r17(now, expiry, schedule, *, mode="full"):
    """R17 as the engine calls it, with the module's own schedule replaced for the one call."""
    intent = single_leg(quote=quote(expiry=expiry), submitted_at=now)
    context = ctx(now=now, asof=now.date(),
                  config={**ctx().config, "earnings_blackout_mode": mode})
    with pytest.MonkeyPatch.context() as mp:
        mp.setattr(events_module, "TSLA_SCHEDULE", schedule)
        return r17_no_premium_across_earnings(intent, context)


# ------------------------------------------------------------------ the new rows
def test_the_q1_2027_rows_are_unconfirmed_guesses_with_their_own_source():
    """Two rows that only ADD refusals in April 2027, and say they are guesses."""
    _need_the_q1_rows()
    assert Q1_EARNINGS.when == dt.datetime(2027, 4, 21, 16, 5, tzinfo=ET)
    assert Q1_EARNINGS.when.strftime("%a") == "Wed"
    assert Q1_EARNINGS.kind == "earnings" and Q1_EARNINGS.blackout_days_before == 3
    assert Q1_EARNINGS.blackout_before is None and Q1_EARNINGS.blackout_after is None
    # Sun 18 Apr 16:05 to Thu 22 Apr 16:05: the three days before and the day after.
    assert Q1_EARNINGS.window() == (dt.datetime(2027, 4, 18, 16, 5, tzinfo=ET),
                                    dt.datetime(2027, 4, 22, 16, 5, tzinfo=ET))

    assert Q1_DELIVERIES.when == dt.datetime(2027, 4, 2, 9, 1, tzinfo=ET)
    assert Q1_DELIVERIES.when.strftime("%a") == "Fri"
    assert is_trading_day(Q1_DELIVERIES.when.date()), "2 Apr 2027 is a session on the exchange calendar"
    assert Q1_DELIVERIES.kind == "deliveries"
    assert Q1_DELIVERIES.blackout_before == _DELIVERIES_BEFORE
    assert Q1_DELIVERIES.blackout_after == _DELIVERIES_AFTER
    assert Q1_DELIVERIES.window() == (Q1_DELIVERIES.when,
                                      Q1_DELIVERIES.when + dt.timedelta(minutes=30))

    for row in (Q1_EARNINGS, Q1_DELIVERIES):
        assert row.confirmed is False, f"{row.name}: nobody has read this date off a Tesla release"
        source = row.source.lower()
        assert "estimate" in source and "unconfirmed" in source, row.source
    # Each kind has its own provenance: one sentence is not the source of both.
    assert not Q1_EARNINGS.source.startswith(Q1_DELIVERIES.source)
    assert not Q1_DELIVERIES.source.startswith(Q1_EARNINGS.source)
    assert Q1_EARNINGS.source != Q4_EARNINGS.source, "the Q1 earnings row has its OWN source"
    assert "Wednesday" in Q1_EARNINGS.source or "Wed" in Q1_EARNINGS.source


def _flatten_minutes(schedule, start: dt.date, end: dt.date) -> dict[dt.date, float]:
    """``close_before_end_min`` the exit ladder uses at 15:35 on each session from ``start`` to
    ``end``, read from the real ``event_aware_rules`` with the schedule handed in."""
    base = ExitRules()
    out: dict[dt.date, float] = {}
    day = start
    while day <= end:
        if is_trading_day(day):
            now = dt.datetime(day.year, day.month, day.day, 15, 35, tzinfo=ET)
            out[day] = event_aware_rules(now, base, schedule).close_before_end_min
        day += dt.timedelta(days=1)
    return out


def test_the_q1_rows_change_no_answer_before_the_q4_guess_passes():
    """Fact 17 of the wave-3 map: the lead-time warning, the 'contract lives through the event'
    half of R17 and the cliff all read the NEXT row of a kind, which stays Q4. So with and without
    the two Q1 rows the coverage answers are the same up to the minute each Q4 row passes, and no
    R17 answer differs before a Q1 window opens.

    **That is not "nothing changes".** REVIEW R1: three other readers of the same rows move, all
    on the safe side, and this test pins each of them:

    * the session-end flatten (``event_aware_rules``, ``risk/exits.py``) starts 10 minutes earlier
      (20 becomes 30 minutes before the close) on the one or two sessions before a release and on
      the day of an after-the-close report: five sessions, Wed 31 Mar, Thu 1 Apr, Mon 19, Tue 20
      and Wed 21 Apr 2027. None is before the Q4 report;
    * ``next_scheduled`` (read by ``Engine._next_tesla_event_date``, the ``long_term`` event
      flatten) answers ``None`` after the Q4 report on the old list and the Q1 deliveries guess
      on the new one: the event flatten reads a guessed date from 28 Jan 2027;
    * ``upcoming_events`` (the page's ``/api/news`` list, a fixed number of days ahead) shows the
      Q1 deliveries guess from that many days before it (3 Dec 2026), with ``confirmed`` false.
    """
    _need_the_q1_rows()
    with_q1 = list(TSLA_SCHEDULE)
    without_q1 = _without(with_q1, *Q1_NAMES)
    start = dt.date(2026, 11, 21)
    for kind, last in (("earnings", Q4_EARNINGS.when), ("deliveries", Q4_DELIVERIES.when)):
        t = _at(start, 0, 0)
        while t <= last:
            a = (fn := earnings_coverage if kind == "earnings" else deliveries_coverage)(
                t, with_q1, quiet=True)
            b = fn(t, without_q1, quiet=True)
            assert (a.covered, a.event and a.event.name, a.gap) == (
                b.covered, b.event and b.event.name, b.gap), (kind, t)
            assert a.lead_time_warning == b.lead_time_warning, (kind, t)
            t += dt.timedelta(hours=1)
    # The windows: nothing before the first Q1 window opens (Fri 2 Apr 09:01) answers differently.
    first_q1_window = min(Q1_DELIVERIES.window()[0], Q1_EARNINGS.window()[0])
    t = _at(start, 0, 0)
    while t < first_q1_window:
        a = is_in_event_window(t, schedule=with_q1 + MACRO_SCHEDULE)
        b = is_in_event_window(t, schedule=without_q1 + MACRO_SCHEDULE)
        assert (a and a.name) == (b and b.name), t
        t += dt.timedelta(hours=1)

    # R1, the flatten. The sessions that differ are derived from the rows and the rule's own
    # `PRE_RELEASE_DAYS`: a day one or two calendar days before a Q1 release, and the release
    # day itself when the report lands at or after that day's close.
    q4_day = Q4_EARNINGS.when.astimezone(ET).date()
    end = Q1_EARNINGS.when.astimezone(ET).date() + dt.timedelta(days=3)
    flat_with = _flatten_minutes(with_q1, start, end)
    flat_without = _flatten_minutes(without_q1, start, end)
    differs = sorted(d for d in flat_with if flat_with[d] != flat_without[d])
    expected = set()
    for row in (Q1_EARNINGS, Q1_DELIVERIES):
        release = row.when.astimezone(ET).date()
        for d in flat_with:
            lead = (release - d).days
            session = session_for(release)
            after_close = session is not None and row.when >= session.close
            if lead in PRE_RELEASE_DAYS or (lead == 0 and after_close):
                expected.add(d)
    assert differs == sorted(expected), (differs, sorted(expected))
    assert all(d > q4_day for d in differs), "a Q1 row moved the flatten before the Q4 report"
    base_minutes = ExitRules().close_before_end_min
    for d in differs:
        assert flat_without[d] == base_minutes
        assert flat_with[d] == base_minutes + ExitRules().pre_release_extra_flatten_min
    # The shipped guess, typed: it moves with the rows (the April edit changes it).
    assert differs == [dt.date(2027, 3, 31), dt.date(2027, 4, 1), dt.date(2027, 4, 19),
                       dt.date(2027, 4, 20), dt.date(2027, 4, 21)], differs

    # R1, the next-event readers. Equal up to the Q4 report; after it the old list has no next
    # event and the new one has the Q1 deliveries guess (which `long_term`'s event flatten reads).
    t = _at(start, 0, 0)
    while t <= Q4_EARNINGS.when:
        a, b = next_scheduled(t, schedule=with_q1), next_scheduled(t, schedule=without_q1)
        assert (a and a.name) == (b and b.name), t
        t += dt.timedelta(hours=1)
    after_q4 = Q4_EARNINGS.when + dt.timedelta(minutes=1)
    first_q1 = min((Q1_EARNINGS, Q1_DELIVERIES), key=lambda e: e.when)
    assert next_scheduled(after_q4, schedule=without_q1) is None
    assert next_scheduled(after_q4, schedule=with_q1) is first_q1
    from tbot import engine as engine_module
    with pytest.MonkeyPatch.context() as mp:
        mp.setattr(engine_module, "TSLA_SCHEDULE", with_q1)
        before = engine_module.Engine._next_tesla_event_date(Q4_EARNINGS.when - dt.timedelta(days=1))
        after = engine_module.Engine._next_tesla_event_date(after_q4)
        mp.setattr(engine_module, "TSLA_SCHEDULE", without_q1)
        old_before = engine_module.Engine._next_tesla_event_date(
            Q4_EARNINGS.when - dt.timedelta(days=1))
        old_after = engine_module.Engine._next_tesla_event_date(after_q4)
    assert before == old_before and old_after is None
    assert after == first_q1.when.astimezone(ET).date()

    # R1, the page list. How many days ahead `/api/news` looks is read from the API's own source.
    api_text = (EVENTS_FILE.parent.parent / "web" / "api.py").read_text(encoding="utf-8")
    days = int(re.search(r"upcoming_events\(now, days=(\d+)\)", api_text).group(1))
    appears = Q1_DELIVERIES.when - dt.timedelta(days=days)
    t = _at(start, 0, 0)
    while t < appears:
        a = [e.name for e in upcoming_events(t, days=days, schedule=with_q1)]
        b = [e.name for e in upcoming_events(t, days=days, schedule=without_q1)]
        assert a == b, t
        t += dt.timedelta(hours=1)
    listed = [e for e in upcoming_events(appears, days=days, schedule=with_q1)]
    assert Q1_DELIVERIES in listed and Q1_DELIVERIES.confirmed is False
    assert Q1_DELIVERIES.name not in [e.name for e in upcoming_events(
        appears, days=days, schedule=without_q1)]


def test_the_same_day_allowance_was_not_renewed_for_the_q1_report():
    """**Changed 21 Nov 2026 (R17-EVERY-REPORT).** This test pinned the one-report allowance:
    ``SAME_DAY_AUTHORISED_THROUGH`` (22 Oct 2026) gave the Q1 2027 report no cut-off and a FULL
    blackout in both modes. The operator renewed the allowance for every report ("anyway we look at
    all the values right it shouldnt stop trading it have to trade whateevr it is", 19:47:11 ET),
    so the Q1 window is open to paper on the days before the report, shut from 14:00 on the report
    day, and a FULL blackout on prod and in full mode. Same name, so a reader of the list finds it."""
    _need_the_q1_rows()
    assert same_day_cutoff(Q1_EARNINGS) == dt.datetime.combine(
        Q1_EARNINGS.when.astimezone(ET).date(), dt.time(14, 0), tzinfo=ET)
    day = Q1_EARNINGS.when.astimezone(ET).date()
    inside = dt.datetime(day.year, day.month, day.day, 10, 0, tzinfo=ET) - dt.timedelta(days=1)
    assert Q1_EARNINGS.contains(inside)
    schedule = _q4_edited_in_place(list(TSLA_SCHEDULE))
    full = _r17(inside, day, schedule, mode="full")
    assert not full.passed and "Q1 2027 earnings" in full.detail, full
    paper = _r17(inside, day, schedule, mode="same_day")
    assert paper.passed, paper.detail
    at_cutoff = dt.datetime(day.year, day.month, day.day, 14, 0, tzinfo=ET)
    refused = _r17(at_cutoff, day, schedule, mode="same_day")
    assert not refused.passed and "no new position after 14:00 ET" in refused.detail, refused


# ---------------------------------------------------------------- the probe past 28 Jan
def test_the_calendar_went_blind_at_the_q4_guess_with_a_q1_row_beside_it():
    """THE PROBE. Walk the real earnings coverage on the shipped list, from Mon 25 Jan 2027 to the
    end of the list, and name the first blind minute. It is the minute of the first unconfirmed
    earnings row, whatever rows come after it: a Q1 row beside a stale Q4 guess does not stop the
    walk from going blind at Q4. (Fact 16 of the wave-3 map; the brief measured the same.)

    The expected minute is derived from the rows, not typed. On 21 Nov 2026 it is Wed 27 Jan 2027
    16:05 ET; after the January edit it is the Q1 row's minute, and this test still holds."""
    schedule = list(TSLA_SCHEDULE)
    start = dt.datetime(2027, 1, 25, 9, 0, tzinfo=ET)
    blind, expected = _probe(schedule)
    assert blind == expected, (
        f"the earnings calendar goes blind at {blind}, but the first unconfirmed row says "
        f"{expected}")
    # Minute by minute across the hour around it: covered to the last minute before, blind from it.
    assert _covered(schedule, expected - dt.timedelta(minutes=1))
    assert not _covered(schedule, expected)
    assert not _covered(schedule, expected + dt.timedelta(minutes=1))
    # Control: with the shipped Q4 row forced back to a guess, as it stands on 21 Nov 2026, the
    # blind minute is Q4's, and the Q1 row sits behind it unread.
    guess = _q4_guess_schedule()
    assert _first_blind_minute(guess, start, _end_of_list(guess)) == Q4_EARNINGS.when
    assert Q1_EARNINGS.when > Q4_EARNINGS.when


def test_a_probe_with_a_typed_date_passed_while_the_cliff_was_gone():
    """REVIEW R4 (its M02). Nothing tested the probe itself: with the loosening planted AND the
    probe's walk replaced by a typed minute, the probe still passed, and only older tests caught
    the loosening. This runs the probe on the list as it stands on 21 Nov 2026 (the Q4 earnings
    row a guess), once against the real coverage code and once against a coverage code that steps
    over a passed guess when a later row exists. Against the real code the probe's two minutes
    agree. Against the loosened code they must DISAGREE, and the minute the probe measures moves to
    the Q1 guess. A probe that types its answer, or does not read the coverage function it
    names, cannot disagree, so it fails this test."""
    guess = _q4_guess_schedule()
    blind, expected = _probe(guess)
    assert blind == expected == Q4_EARNINGS.when
    with pytest.MonkeyPatch.context() as mp:
        mp.setattr(events_module, "_schedule_coverage",
                   _loosened(events_module._schedule_coverage))
        loose_blind, loose_expected = _probe(guess)
    assert loose_expected == expected, "the rows did not change, so the derived minute must not"
    assert loose_blind != loose_expected, (
        "the probe did not notice a coverage function that steps over a passed guess: it reads "
        "nothing from the code it claims to probe")
    assert loose_blind == Q1_EARNINGS.when, loose_blind


def test_a_second_unconfirmed_row_was_added_beside_a_stale_one_and_called_a_fix():
    """The shape of the mistake: under time pressure a person ADDS rows. Any number of later
    guesses beside a stale Q4 guess leaves the first blind minute exactly where it was, because a
    guess that is behind us cannot be stepped over. The Q1 rows are therefore not the fix; the
    in-place edit of the Q4 row is. Q2 and Q3 2027 rows, added here as copies, change nothing."""
    base = _q4_guess_schedule()
    start = dt.datetime(2027, 1, 25, 9, 0, tzinfo=ET)
    more = [
        *base,
        dataclasses.replace(Q1_EARNINGS, name="Q2 2027 earnings",
                            when=dt.datetime(2027, 7, 21, 16, 5, tzinfo=ET)),
        dataclasses.replace(Q1_EARNINGS, name="Q3 2027 earnings",
                            when=dt.datetime(2027, 10, 20, 16, 5, tzinfo=ET)),
    ]
    assert (_first_blind_minute(base, start, _end_of_list(base))
            == _first_blind_minute(more, start, _end_of_list(more)) == Q4_EARNINGS.when)
    # And a CONFIRMED later row beside the stale guess does not clear it either (the existing
    # test_appending_a_confirmed_date_beside_a_stale_guess_does_not_clear_the_halt, on this list).
    confirmed_later = [*base, dataclasses.replace(
        Q1_EARNINGS, name="Q1 2027 earnings (announced)", confirmed=True,
        source=_CONFIRMED_SOURCE)]
    assert _first_blind_minute(confirmed_later, start,
                               _end_of_list(confirmed_later)) == Q4_EARNINGS.when


def test_confirming_the_q4_row_alone_left_the_calendar_blind_at_the_same_minute():
    """The brief's change A: mark Q4 confirmed and add nothing. The confirmed row is stepped over,
    the list ends, and the gap is 'the calendar ends at Q4 2026 earnings'. The first blind minute
    is the same minute."""
    only_q4 = _without(_q4_edited_in_place(), Q1_NAMES[0])
    start = dt.datetime(2027, 1, 25, 9, 0, tzinfo=ET)
    blind = _first_blind_minute(only_q4, start, _end_of_list(only_q4))
    assert blind == Q4_EARNINGS.when
    gap = earnings_coverage(blind, only_q4, quiet=True).gap
    assert gap.startswith(STALE) and "the calendar ends at Q4 2026 earnings" in gap, gap


def test_one_in_place_edit_of_the_q4_row_kept_the_calendar_covered_past_28_jan():
    """The brief's change B: Q4 replaced in place (confirmed, with a source that says what was
    read) AND the unconfirmed Q1 row present. Covered at every probe minute past 28 Jan, and the
    next cliff is the Q1 row's minute, derived. This is the whole January edit, and it is one
    edit because the Q1 row already exists."""
    edited = _q4_edited_in_place(_replace_row(list(TSLA_SCHEDULE), Q1_NAMES[0],
                                              confirmed=False))
    start = dt.datetime(2027, 1, 25, 9, 0, tzinfo=ET)
    # Every minute from Mon 25 Jan 09:00 to Mon 1 Feb 00:00, which holds the old cliff and the
    # whole R17 window of the Q4 row.
    t, stop = start, dt.datetime(2027, 2, 1, 0, 0, tzinfo=ET)
    while t < stop:
        coverage = earnings_coverage(t, edited, quiet=True)
        assert coverage.covered, (t, coverage.gap)
        t += dt.timedelta(minutes=1)
    # Past it: the walk goes on hourly to the Q1 guess, which is the first blind minute.
    first_blind = _first_blind_minute(edited, start, _end_of_list(edited))
    assert first_blind == Q1_EARNINGS.when, first_blind
    assert first_blind > Q4_EARNINGS.when + dt.timedelta(days=60)
    # Next event after Q4 passes is the Q1 row.
    after_q4 = earnings_coverage(Q4_EARNINGS.when + dt.timedelta(minutes=1), edited, quiet=True)
    assert after_q4.covered and after_q4.event.name == "Q1 2027 earnings"
    # Control: the same edit WITHOUT the Q1 row is blind at Q4's minute (change A above).
    assert not _covered(_without(edited, Q1_NAMES[0]), Q4_EARNINGS.when)


def test_the_q1_guess_is_the_next_cliff_and_its_warning_starts_on_8_apr():
    """With Q4 edited in place and Q1 still a guess, Q1 is the next cliff, and its lead-time
    warning starts on the tenth trading day counting back from the report's own date (both ends
    included): Thu 8 Apr 2027. The warning is the log line and the page note that say 'confirm or
    replace this row'; it blocks nothing. The Q1 row is forced back to a guess here, so the April
    in-place edit does not turn this test red."""
    schedule = _q4_edited_in_place(_replace_row(list(TSLA_SCHEDULE), Q1_NAMES[0],
                                                confirmed=False))
    event_day = Q1_EARNINGS.when.astimezone(ET).date()
    first_warning, day = None, event_day - dt.timedelta(days=45)
    while day <= event_day:
        if is_trading_day(day) and earnings_coverage(
                _at(day, 10, 0), schedule, quiet=True).lead_time_warning:
            first_warning = day
            break
        day += dt.timedelta(days=1)
    expected, counted, day = None, 0, event_day
    while expected is None:
        if is_trading_day(day):
            counted += 1
            if counted == _LEAD_TIME_TRADING_DAYS:
                expected = day
        day -= dt.timedelta(days=1)
    assert first_warning == expected, (first_warning, expected)
    assert first_warning == dt.date(2027, 4, 8), (
        "the brief's figure for the shipped Q1 guess; it moves with the row")
    # The window the Q1 guess opens: Sun 18 Apr 16:05 to Thu 22 Apr 16:05, so Mon 19 to Thu 22 Apr
    # are refused, and the calendar goes blind at the guess itself (Wed 21 Apr 16:05).
    assert is_in_event_window(dt.datetime(2027, 4, 19, 10, 0, tzinfo=ET),
                              schedule=schedule).name == "Q1 2027 earnings"
    assert not _covered(schedule, Q1_EARNINGS.when)


def test_r17_refused_every_position_from_28_jan_16_06():
    """The real R17 rule on the list as it stands on 21 Nov 2026 (Q4 earnings a guess, Q1 row
    beside it). Inside the Q4 window R17 refuses for the window in full mode (and, in same-day
    mode, from the report day's cut-off; see below); from the minute after the window ends it
    refuses every position because the calendar cannot answer, in BOTH blackout modes, through the
    whole probe range, and a contract that spans nothing is refused too. The Q1 row does not
    change that. **Changed 21 Nov 2026 (R17-EVERY-REPORT):** the inside-the-window half used to
    assert "refused in both modes" because the one-report allowance had ended.

    The minutes are derived from the Q4 row: its window ends at Thu 28 Jan 2027 16:05 for the date
    shipped on 21 Nov 2026, so the first refusal for the blind calendar is 16:06 that day."""
    schedule = _q4_guess_schedule()
    window_start, window_end = Q4_EARNINGS.window()
    first_after = window_end + dt.timedelta(minutes=1)
    assert not _covered(schedule, first_after)

    inside = [window_start, window_start + dt.timedelta(days=2, hours=17, minutes=55),
              Q4_EARNINGS.when, window_end]
    cutoff = same_day_cutoff(Q4_EARNINGS)
    assert cutoff is not None, "the same-day allowance covers every report since 21 Nov 2026"
    for mode in ("full", "same_day"):
        # Inside the window. Full mode: refused by the window itself. Same-day mode (R17-EVERY-REPORT,
        # 21 Nov 2026, the allowance renewed for every report): open until the report day's cut-off,
        # refused from the cut-off to the report, and from the minute after the report refused
        # because the calendar cannot answer (this Q4 row is still a guess, which no allowance
        # changes: the cliff stands).
        for now in inside:
            verdict = _r17(now, now.date() + dt.timedelta(days=1), schedule, mode=mode)
            if mode == "full":
                assert not verdict.passed and "inside the blackout for Q4 2026 earnings" in verdict.detail, (
                    mode, now, verdict.detail)
            elif now < cutoff:
                assert verdict.passed, (mode, now, verdict.detail)
            elif now <= Q4_EARNINGS.when:
                assert not verdict.passed and "no new position after 14:00 ET" in verdict.detail, (
                    mode, now, verdict.detail)
            else:
                assert not verdict.passed and "the earnings calendar cannot answer" in verdict.detail, (
                    mode, now, verdict.detail)
        # From the first minute after the window: refused, whatever the contract, because the
        # calendar cannot answer. Samples sit outside every other window too (a macro release or
        # the Q1 windows would answer first, with their own reason).
        samples = [first_after]
        day = first_after.astimezone(ET).date() + dt.timedelta(days=1)
        for _ in range(60):
            if is_trading_day(day):
                samples.append(_at(day, 10, 0))
            day += dt.timedelta(days=2)
        samples = [t for t in samples
                   if is_in_event_window(t, schedule=[*schedule, *MACRO_SCHEDULE]) is None]
        assert len(samples) > 20
        for now in samples:
            verdict = _r17(now, now.date() + dt.timedelta(days=1), schedule, mode=mode)
            assert not verdict.passed, (mode, now, "R17 let a position through")
            assert "the earnings calendar cannot answer" in verdict.detail, (mode, now, verdict)

    # Before the window opens the calendar answers and a contract that spans nothing passes.
    early = window_start - dt.timedelta(days=5)
    verdict = _r17(early, early.date() + dt.timedelta(days=2), schedule)
    assert verdict.passed, verdict.detail

    # Control: the one in-place edit, with the Q1 row present, lets R17 through at the same minute.
    edited = _q4_edited_in_place(schedule)
    lifted = _r17(first_after, first_after.date() + dt.timedelta(days=2), edited)
    assert lifted.passed, lifted.detail


def test_the_deliveries_calendar_stayed_stale_after_2_jan_with_a_q1_row_beside_it():
    """Deliveries has the same cliff, and it is an alarm and no refusal. After the Q4 deliveries
    guess passes (Sat 2 Jan 2027 09:01), ``deliveries_coverage`` is blind with a Q1 row beside it,
    exactly as earnings is. The engine writes that gap as an error line each cycle; R17 refuses
    nothing for it (the earnings half still answers) and the Q4 window itself fell on a Saturday.

    Both Q4 rows are forced back to guesses (REVIEW R3), so January's edit of either does not
    turn this red."""
    schedule = _q4_deliveries_guess_schedule(_q4_guess_schedule())
    start = dt.datetime(2026, 12, 28, 9, 0, tzinfo=ET)
    blind = _first_blind_minute(schedule, start, _end_of_list(schedule, "deliveries"),
                                kind="deliveries")
    assert blind == Q4_DELIVERIES.when
    gap = deliveries_coverage(Q4_DELIVERIES.when + dt.timedelta(days=2), schedule, quiet=True).gap
    assert gap.startswith(STALE) and "Q4 2026 deliveries" in gap and "never confirmed" in gap
    # A person's January edit of the deliveries row, in place, plus the Q1 row, clears it.
    edited = _replace_row(schedule, Q4_DELIVERIES.name, confirmed=True, source=_CONFIRMED_SOURCE)
    assert _first_blind_minute(edited, start, _end_of_list(edited, "deliveries"),
                               kind="deliveries") == Q1_DELIVERIES.when
    # No refusal: Mon 4 Jan 2027 at 10:00 is outside any window, the earnings calendar answers,
    # and R17 passes a contract that spans nothing.
    monday = dt.datetime(2027, 1, 4, 10, 0, tzinfo=ET)
    assert _covered(schedule, monday, "earnings") and not _covered(schedule, monday, "deliveries")
    verdict = _r17(monday, dt.date(2027, 1, 8), schedule)
    assert verdict.passed, verdict.detail


# ------------------------------------------------------------- the false comment, the procedure
def test_a_saturday_release_was_called_impossible():
    """The Q4 deliveries source and the comment above the list said a Saturday 2 Jan 2027 'cannot
    be right' and that a release 'cannot land there'. Tesla's own record of releases says it can:
    weekend releases on Sat 2 Jan 2021, Sat 2 Oct 2021, Sun 2 Jan 2022, Sat 2 Apr 2022, Sat 2 Jul
    2022, Sun 2 Oct 2022, Sun 2 Apr 2023 and Sun 2 Jul 2023 (the local research file built from
    data.sec.gov and the IR sitemap on 3 Oct 2026). Every release since Q3 2023 was on a weekday,
    but no weekend case has come up since, so the Q4 2026 day is unknown: Sat 2 Jan (no session, so
    it refuses nothing) or Mon 4 Jan (it refuses 09:01 to 09:31)."""
    source = Q4_DELIVERIES.source
    assert "cannot be right" not in source
    if not Q4_DELIVERIES.confirmed:
        # While the day is a guess the source says it is unknown. Once a person has read Tesla's
        # release (January's step 3) the row says what was read instead, and these pins stand
        # down (REVIEW R3).
        assert "unknown" in source.lower(), source
        assert "Saturday" in source and "Monday" in source
        assert "2 Jul 2023" in source, (
            "the last time the second fell on a weekend, and Tesla released")
    text = EVENTS_FILE.read_text(encoding="utf-8")
    for false_text in ("cannot be right", "A release cannot land there",
                       "almost certainly Monday"):
        assert false_text not in text, (
            f"events.py still says {false_text!r}: a Saturday release is possible (Sat 2 Jan 2021, "
            f"Sat 2 Oct 2021, Sun 2 Jan 2022 and five more weekend dates to 2 Jul 2023)")
    # The row itself did not move: the correction is text, not a date. (Until a person confirms it.)
    if not Q4_DELIVERIES.confirmed:
        assert Q4_DELIVERIES.when == dt.datetime(2027, 1, 2, 9, 1, tzinfo=ET)


def _second_of_each_month(first: dt.date, last: dt.date):
    """Every 2nd of a month from ``first`` to ``last`` inclusive, as ``dt.date``."""
    y, m = first.year, first.month
    while (y, m) <= (last.year, last.month):
        day = dt.date(y, m, 2)
        if first <= day <= last:
            yield day
        y, m = (y + 1, 1) if m == 12 else (y, m + 1)


def test_a_claim_about_the_second_of_a_month_was_false():
    """REVIEW R2. The Q4 deliveries source and the comment above the list said "the second of a
    month has not fallen on a weekend since 2 Jul 2023". That is false: 2 Mar 2024 (Sat), 2 Jun
    2024 (Sun), 2 Feb 2025 (Sun), 2 Mar 2025 (Sun), 2 Aug 2025 (Sat) and 2 Nov 2025 (Sun) were
    weekend days. The author meant the second day of a QUARTER (Jan, Apr, Jul, Oct), the day
    Tesla's deliveries release uses. The operator reads this source in the CALENDAR_STALE line,
    so the sentence is checked against ``dt.date``, not against memory."""
    weekend_months = [d for d in _second_of_each_month(dt.date(2023, 8, 1), dt.date(2025, 12, 31))
                      if d.weekday() >= 5]
    assert dt.date(2024, 3, 2) in weekend_months and dt.date(2025, 11, 2) in weekend_months, (
        "the premise: the second of a plain month did fall on a weekend after 2 Jul 2023")
    source = Q4_DELIVERIES.source
    text = EVENTS_FILE.read_text(encoding="utf-8")
    assert "second of a month" not in source, source
    assert "second of a month" not in text, "events.py still says the second of a month"
    if not Q4_DELIVERIES.confirmed:                 # a confirmed row says what was read instead
        assert "second day of a quarter" in source, source


def test_the_second_day_of_a_quarter_has_not_fallen_on_a_weekend_since_2_jul_2023():
    """The claim the source now makes, checked with ``dt.date`` for January, April, July and
    October from Oct 2023 to Oct 2026: every one a weekday. The last weekend one was Sun 2 Jul
    2023, and the next one is the Saturday this row sits on (Sat 2 Jan 2027), which is why the Q4
    2026 day is unknown."""
    quarter_months = (1, 4, 7, 10)
    since = [d for d in _second_of_each_month(dt.date(2023, 10, 1), dt.date(2026, 10, 31))
             if d.month in quarter_months]
    assert len(since) == 13, since
    assert all(d.weekday() < 5 for d in since), [d for d in since if d.weekday() >= 5]
    assert dt.date(2023, 7, 2).weekday() == 6, "2 Jul 2023 was a Sunday, the last weekend case"
    assert dt.date(2027, 1, 2).weekday() == 5, "2 Jan 2027 is a Saturday"
    assert Q4_DELIVERIES.when.astimezone(ET).date() == dt.date(2027, 1, 2) or Q4_DELIVERIES.confirmed
    assert "since 2 Jul 2023" in Q4_DELIVERIES.source or Q4_DELIVERIES.confirmed


def _attribute_docstring(tree: ast.Module, name: str) -> str | None:
    """The string literal that follows ``name = ...`` at module level, the way this file documents
    a constant (`_LEAD_TIME_TRADING_DAYS`, `SAME_DAY_AUTHORISED_THROUGH`)."""
    body = tree.body
    for i, node in enumerate(body[:-1]):
        targets = ([node.target] if isinstance(node, ast.AnnAssign)
                   else node.targets if isinstance(node, ast.Assign) else [])
        if any(isinstance(t, ast.Name) and t.id == name for t in targets):
            nxt = body[i + 1]
            if (isinstance(nxt, ast.Expr) and isinstance(nxt.value, ast.Constant)
                    and isinstance(nxt.value.value, str)):
                return nxt.value.value
    return None


def test_the_january_procedure_was_only_in_a_chat_message():
    """The one edit that removes the 27 Jan cliff is a person's, and nothing in the code said how
    to make it. The procedure now sits in the docstring of ``TSLA_SCHEDULE``, where the person who
    opens the list finds it: read Tesla's deliveries release of 2 to 4 Jan, replace the Q4 earnings
    row IN PLACE (new date, ``confirmed=True``, a source that says primary or secondary, 'read' and
    the date), leave the Q1 row unconfirmed and add the row after it, and repeat each quarter."""
    tree = ast.parse(EVENTS_FILE.read_text(encoding="utf-8"))
    doc = _attribute_docstring(tree, "TSLA_SCHEDULE")
    assert doc is not None, "TSLA_SCHEDULE has no docstring"
    flat = " ".join(doc.split())
    for needle in ("2 to 4 Jan", "deliveries release", "in place", "confirmed=True", "Q4 2026 earnings",
                   "Q1 2027 earnings", "primary", "secondary", "read", "each quarter",
                   "does not clear", "27 Jan 2027"):
        assert needle in flat, f"the procedure never says {needle!r}"
    # It says plainly that the Q1 rows do not remove the cliff.
    assert re.search(r"Q1 2027 rows? (?:do|does) not remove", flat), flat
    # And it does not say the cliff is gone or loosen the rule.
    assert "step over" in flat or "stepped over" in flat


# ------------------------------------------------------ the January edit, planted in memory
# REVIEW R3. The person who edits this list in January is not the builder, and a test that goes
# red on the very edit the repository asks for punishes them (DATA-4's N1 and N2 were that
# defect). The meta tests below plant the whole January edit in memory (Q4 earnings AND Q4
# deliveries replaced in place, confirmed, with sources that say what was read; the earnings date
# moved a day, the deliveries date moved to the Monday) and run the tests that must survive it.
_JANUARY_EARNINGS_SOURCE = (
    "Tesla's own announcement, in its Q4 2026 production-and-deliveries release of 4 Jan 2027: "
    "results after market close on Tuesday, January 26, 2027. Secondary reading: a wire copy of "
    "that release, read on 4 Jan 2027 by a person. A primary page was not read")
_JANUARY_DELIVERIES_SOURCE = (
    "Tesla's own release of its Q4 2026 production and deliveries, published on Monday 4 Jan "
    "2027. Secondary reading: a wire copy of the release, read on 4 Jan 2027 by a person. The "
    "8-K was not opened")

# The existing tests that DO go red at the January edit, because they pin the Q4 rows as guesses.
# The edit has to update them, and the docstring of `TSLA_SCHEDULE` (step 5) names them so the
# person editing does not have to find them. `test_the_tests_the_january_edit_turns_red_...` checks
# that this list is still true in both directions.
JANUARY_EDIT_TURNS_RED = (
    ("tests.test_r17_same_day", "test_a_blind_calendar_refused_nothing_in_same_day_mode"),
    ("tests.test_the_deliveries_calendar_confirmation",
     "test_the_deliveries_window_after_confirmation_is_unchanged"),
    ("tests.test_the_deliveries_calendar_confirmation",
     "test_the_real_calendar_still_alarms_when_the_next_deliveries_date_passes_unconfirmed"),
    ("tests.test_the_deliveries_window_blocked_three_sessions",
     "test_the_calendar_alarms_for_deliveries_are_unchanged"),
    # Verifier note N1 (21-22 Nov): three more. The first two type Wed 3 Feb 2027 as a blind
    # calendar and go red on the MINIMAL edit (Q4 earnings confirmed at the same date); the third
    # asserts the next report is exactly 27 Jan 16:05, so it goes red only if the date moves.
    ("tests.test_r17_same_day_config",
     "test_the_boot_line_named_an_event_when_the_calendar_was_blind"),
    ("tests.test_the_r17_text_named_the_wrong_reason_for_the_full_blackout",
     "test_a_blind_calendar_was_told_the_report_is_not_after_the_close"),
    ("tests.test_the_r17_text_named_the_wrong_reason_for_the_full_blackout",
     "test_the_r17_text_named_the_wrong_reason_for_the_full_blackout"),
)
# Test modules whose tests without arguments must survive it.
JANUARY_EDIT_SURVIVORS_ELSEWHERE = (
    "tests.test_earnings_calendar",
    "tests.test_the_q3_earnings_date_stayed_a_guess_after_tesla_announced_it",
    "tests.test_deliveries_calendar_running_out_had_no_coverage_check",
    "tests.test_macro_calendar",
)


@contextlib.contextmanager
def _the_january_edit_planted():
    """Replace the two Q4 rows IN PLACE in the shipped list (the same list object every module
    imported) and in this file's own constants, then put everything back."""
    me = sys.modules[__name__]
    shipped = list(TSLA_SCHEDULE)
    earnings = dataclasses.replace(
        Q4_EARNINGS, when=dt.datetime(2027, 1, 26, 16, 5, tzinfo=ET), confirmed=True,
        source=_JANUARY_EARNINGS_SOURCE)
    deliveries = dataclasses.replace(
        Q4_DELIVERIES, when=dt.datetime(2027, 1, 4, 9, 1, tzinfo=ET), confirmed=True,
        source=_JANUARY_DELIVERIES_SOURCE)
    for row in (earnings, deliveries):
        assert not _what_the_source_never_says(row.source), row.name
    edited = [earnings if e.name == Q4_EARNINGS.name
              else deliveries if e.name == Q4_DELIVERIES.name else e for e in shipped]
    with pytest.MonkeyPatch.context() as mp:
        mp.setattr(me, "Q4_EARNINGS", earnings)
        mp.setattr(me, "Q4_DELIVERIES", deliveries)
        TSLA_SCHEDULE[:] = edited
        try:
            yield edited
        finally:
            TSLA_SCHEDULE[:] = shipped


def _tests_without_arguments(module_name: str):
    module = importlib.import_module(module_name)
    return [(name, fn) for name, fn in sorted(vars(module).items())
            if name.startswith("test_") and inspect.isfunction(fn)
            and not inspect.signature(fn).parameters]


def _failures(tests) -> dict[str, str]:
    out: dict[str, str] = {}
    for name, fn in tests:
        try:
            fn()
        except pytest.skip.Exception:
            # A test that SKIPS is not red (wave-3 join fix M, 22 Nov 2026). Since the wave-3 CLAUDE.md step,
            # tests/test_night_21_nov_claude_md_entries.py types the Q4 report's date, so this file runs its tests
            # without arguments too; in a git-archive export two of them skip ("the session transcript is not on this
            # machine", "git cannot show db886661 here") by raising pytest's Skipped, which this BaseException catch
            # counted as a failure. A skip says the test could not look, not that the January edit turned it red.
            continue
        except BaseException as exc:                        # an assertion, or an error
            out[name] = f"{type(exc).__name__}: {str(exc)[:200]}"
    return out


def test_the_january_edit_turned_a_test_of_this_file_red():
    """Plant the full January edit and run every test of THIS file (and the plain-argument tests
    of the other calendar files named above) against it. None may go red: the probe and the cliff
    tests force the Q4 rows back to guesses, the Saturday pins read a confirmed row as the row the
    person has now read, and the rows of the Q1 pins do not depend on Q4."""
    me = sys.modules[__name__]
    mine = [(n, f) for n, f in _tests_without_arguments(__name__)
            if n != "test_the_january_edit_turned_a_test_of_this_file_red"
            and not n.startswith("test_the_tests_the_january_edit")]
    assert len(mine) >= 14, [n for n, _ in mine]
    shipped = list(TSLA_SCHEDULE)
    with _the_january_edit_planted() as edited:
        assert Q4_EARNINGS.confirmed and me.Q4_DELIVERIES.confirmed
        assert next(e for e in TSLA_SCHEDULE if e.name == Q4_EARNINGS.name).confirmed
        failed = _failures(mine)
        for module_name in JANUARY_EDIT_SURVIVORS_ELSEWHERE:
            failed.update({f"{module_name}.{k}": v
                           for k, v in _failures(_tests_without_arguments(module_name)).items()})
        # The key outcomes, asserted directly on the planted list as well.
        probe = _first_blind_minute(edited, dt.datetime(2027, 1, 25, 9, 0, tzinfo=ET),
                                    _end_of_list(edited))
        assert probe == Q1_EARNINGS.when, probe
        verdict = _r17(dt.datetime(2027, 1, 28, 16, 6, tzinfo=ET), dt.date(2027, 1, 29), edited)
        assert verdict.passed, verdict.detail
        assert _first_blind_minute(edited, dt.datetime(2026, 12, 28, 9, 0, tzinfo=ET),
                                   _end_of_list(edited, "deliveries"),
                                   kind="deliveries") == Q1_DELIVERIES.when
    assert not failed, f"the January edit turns these red: {failed}"
    assert list(TSLA_SCHEDULE) == shipped, "the planted edit was not put back"


_Q4_REPORT_PINNED = re.compile(
    r"Q4 2026|2027, 1, 2[0-9]|2027, 2, [0-9]|2027-01-2|27 Jan 2027|28 Jan 2027|Jan 2027")


def _modules_that_pin_the_q4_report() -> list[str]:
    """The test modules (by dotted name) whose text types the Q4 report's date or name, found by
    reading ``tests/``, plus the modules of ``JANUARY_EDIT_TURNS_RED``. This file is left out (it
    would run itself). A module that pins the date in another spelling is not found."""
    here = Path(__file__).resolve()
    names = {module for module, _ in JANUARY_EDIT_TURNS_RED}
    for path in sorted(here.parent.glob("test_*.py")):
        if path == here or path.name == "test_the_expiry_tags.py":
            continue                                    # itself; and the expiry labels
        if _Q4_REPORT_PINNED.search(path.read_text(encoding="utf-8")):
            names.add(f"tests.{path.stem}")
    return sorted(names)


def test_the_tests_the_january_edit_turns_red_are_the_ones_the_procedure_names():
    """The other direction. The existing tests that pin the Q4 rows as guesses DO go red at the
    edit; they are listed in ``JANUARY_EDIT_TURNS_RED`` and by name in the docstring of
    ``TSLA_SCHEDULE`` (step 5), so the person editing updates them instead of finding them. Each
    still goes red under the planted edit (a test made edit-proof leaves the list), and each is
    named in the docstring. In each listed module no other test without arguments goes red (the
    first list held four and seven went red: verifier note N1)."""
    tree = ast.parse(EVENTS_FILE.read_text(encoding="utf-8"))
    flat = " ".join((_attribute_docstring(tree, "TSLA_SCHEDULE") or "").split())
    with _the_january_edit_planted():
        for module_name, test_name in JANUARY_EDIT_TURNS_RED:
            fn = getattr(importlib.import_module(module_name), test_name)
            assert not inspect.signature(fn).parameters, f"{test_name} takes a fixture now"
            try:
                fn()
            except AssertionError:
                pass
            else:
                raise AssertionError(
                    f"{module_name}.{test_name} no longer goes red at the January edit: take it "
                    f"off JANUARY_EDIT_TURNS_RED and off the docstring of TSLA_SCHEDULE")
            assert test_name in flat, (
                f"the docstring of TSLA_SCHEDULE does not name {test_name}, which the January "
                f"edit turns red")
        # The other direction (verifier note N1). The list held four when seven went red, and the
        # three it missed sat in two modules nobody had named. So the check does not stop at the
        # modules of the list: it runs the tests without arguments of every test module that
        # types the Q4 report's date or name, and no test outside the list may go red.
        listed: dict[str, set[str]] = {}
        for module_name, test_name in JANUARY_EDIT_TURNS_RED:
            listed.setdefault(module_name, set()).add(test_name)
        for module_name in _modules_that_pin_the_q4_report():
            names = listed.get(module_name, set())
            unlisted = {n: why for n, why in _failures(_tests_without_arguments(module_name)).items()
                        if n not in names}
            assert not unlisted, (
                f"the January edit turns tests of {module_name} red that "
                f"JANUARY_EDIT_TURNS_RED and the TSLA_SCHEDULE docstring do not name: {unlisted}")


def test_a_skipped_test_was_counted_as_turned_red_by_the_january_edit():
    """Wave-3 join fix M (22 Nov 2026): `_failures` counted pytest's Skipped (a BaseException) as red, so a test that
    cannot look in an export (no transcript, no git history) made the January-edit meta test fail there. A skip is not
    red; an assertion and an error still are."""
    def skips():
        pytest.skip("the session transcript is not on this machine")

    def fails():
        raise AssertionError("red")

    def raises():
        raise ValueError("an error")

    def passes():
        return None

    assert _failures([("skips", skips), ("fails", fails), ("raises", raises), ("passes", passes)]) == {
        "fails": "AssertionError: red", "raises": "ValueError: an error"}
