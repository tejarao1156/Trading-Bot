"""EVENTS-Q3: Tesla announced its Q3 2026 earnings date and the calendar kept
calling it a guess.

Tesla's production-and-deliveries release of Friday 2 October 2026 said its
results come "after market close on Wednesday, October 21, 2026", with the Q&A
webcast at 4:30 p.m. Central (5:30 p.m. Eastern). The hand-kept entry
``Q3 2026 earnings`` already sat on exactly that day and minute, but as
``confirmed=False`` with a source that read "extrapolated ... the aggregators
say 2026-10-28". Nothing about the *value* was wrong. What was wrong is what a
guess does when its date passes: ``earnings_coverage`` stops at the first past
entry that is not confirmed and will not step over it, so from Wed 21 Oct 16:05
ET the calendar went blind, and R17 refused every new position, open-ended, from
Thu 22 Oct 16:06 ET until somebody replaced the entry in place. Measured with
the repository's own functions: Fri 23 Oct, Mon 26 Oct and every session after,
refused as ``CALENDAR_STALE``, for an announcement Tesla had made nineteen days
earlier.

Four things this feature has to name (CLAUDE.md, upstream and downstream):

* writer   -- the hand-kept ``TSLA_SCHEDULE`` entry in ``tbot.data.events``,
              edited by a person who has read the company's announcement;
* reader   -- R17 (``earnings_coverage`` and ``is_in_event_window``, every
              candidate, every cycle), and the Known-ahead panel and header chip
              (``/api/news``, which reads the same coverage with ``quiet=True``);
* restart  -- the list is a module constant read at import, so the file on
              disk is the whole state and a restart is what loads an edit;
* venue    -- not per venue: a calendar of one company's events.

Every test pins ``now``; none reads the wall clock (see
``test_calendar_alarms_do_not_depend_on_the_wall_clock``). Each one carries a
control built from ``dataclasses.replace(EARNINGS, confirmed=False)`` -- the
defect reinstated -- and asserts that the claim FAILS for it, so a test that
passes whatever the flag says cannot be mistaken for a guard.
"""

from __future__ import annotations

import dataclasses
import datetime as dt
import logging
import re

import pytest

from tbot.data import events as events_module
from tbot.data.events import (
    _LEAD_TIME_TRADING_DAYS,
    TSLA_SCHEDULE,
    earnings_coverage,
    is_in_event_window,
)
from tbot.market_calendar import ET, is_trading_day
from tbot.risk.rules import r17_no_premium_across_earnings
from tests.test_risk_rules import ctx, quote, single_leg

EARNINGS = next(e for e in TSLA_SCHEDULE if e.name == "Q3 2026 earnings")
Q4_EARNINGS = next(e for e in TSLA_SCHEDULE if e.name == "Q4 2026 earnings")
STALE = "CALENDAR_STALE: "


def _et(month: int, day: int, hh: int, mm: int, *, year: int = 2026) -> dt.datetime:
    return dt.datetime(year, month, day, hh, mm, tzinfo=ET)


def _as_it_was(schedule=None):
    """The calendar with the defect reinstated: the Q3 entry back to a guess."""
    schedule = TSLA_SCHEDULE if schedule is None else schedule
    return [dataclasses.replace(e, confirmed=False) if e.name == EARNINGS.name else e
            for e in schedule]


def _r17(now: dt.datetime, expiry: dt.date, *, schedule=None):
    """R17 exactly as the engine calls it: the module's own schedule, read at call time.

    ``schedule`` replaces ``tbot.data.events.TSLA_SCHEDULE`` for the one call, which
    is how ``test_r17_reads_the_live_calendar_rather_than_a_copy_taken_at_import``
    proves the gate does not hold a copy.
    """
    intent = single_leg(quote=quote(expiry=expiry), submitted_at=now)
    # `full`: this file holds the window as the calendar defines it. The paper default is now
    # `same_day` (R17-SAME-DAY, 19 Oct 2026); tests/test_r17_same_day.py holds that mode.
    context = ctx(now=now, asof=now.date(),
                  config={**ctx().config, "earnings_blackout_mode": "full"})
    if schedule is None:
        return r17_no_premium_across_earnings(intent, context)
    with pytest.MonkeyPatch.context() as mp:
        mp.setattr(events_module, "TSLA_SCHEDULE", schedule)
        return r17_no_premium_across_earnings(intent, context)


# --------------------------------------------------------- the entry itself
def test_the_q3_2026_earnings_entry_stayed_pencilled_in_after_tesla_announced_the_date():
    """The announcement was out and on the record; the entry must say so, and say
    exactly how much of it was read.

    The value does not move: Tesla's own sentence names the day the entry already
    carried. What changes is ``confirmed``, because a date read off the company's
    own announcement is an observation, and a confirmed date in the past is
    stepped over rather than halting the calendar.
    """
    assert EARNINGS.when == dt.datetime(2026, 10, 21, 16, 5, tzinfo=ET), (
        "Tesla announced Wednesday 21 October 2026, after the close; the entry's "
        "date and minute are not what this fix changes")
    assert EARNINGS.kind == "earnings"
    assert EARNINGS.confirmed is True, (
        "Tesla announced this date on 2 Oct 2026 (8-K Item 2.02, accession "
        "0001628280-26-064366) and the entry is still a pencilled-in guess, so the "
        "earnings calendar goes blind at 16:05 ET on 21 Oct and R17 refuses every "
        "new position from Thu 22 Oct 16:06 ET")

    source = EARNINGS.source
    # What the announcement said.
    assert "October 21, 2026" in source
    assert "5:30 p.m. Eastern" in source
    assert "0001628280-26-064366" in source, "the filing is the record that the release was out"
    # The honesty clauses: what was read, at what level, and what was not.
    assert "secondary" in source.lower(), (
        "the text was read in a wire copy of the release; the entry must say that "
        "is a secondary reading")
    assert "primary" in source.lower()
    assert "NOT READ" in source, (
        "the primary page was never opened (HTTP 403 and a refusal); the entry "
        "must not imply it was")
    assert "13 Oct 2026" in source, "a retrieval note: when this was read"
    # The contradiction is recorded, and settled by Tesla's own text.
    assert "2026-10-28" in source and "contradicted" in source

    # Control: the entry as it was is a guess, and a guess whose date has passed
    # leaves the calendar unable to answer.
    assert earnings_coverage(_et(10, 23, 9, 31), _as_it_was(), quiet=True).covered is False


# ------------------------------------------------------- the halt it caused
def test_the_calendar_went_blind_at_the_announced_date_and_refused_every_entry():
    """From the minute the announced date passed, the calendar could not answer.

    With the entry a guess, ``earnings_coverage`` stopped at it and returned a
    ``CALENDAR_STALE`` gap; R17 turned that into "no new premium: the earnings
    calendar cannot answer" for every contract, including one expiring on 30 Oct,
    nine days after the announcement and so nowhere near spanning it.

    With the entry confirmed, the announcement is stepped over and the next
    earnings entry (Q4 2026, 27 Jan 2027) answers. A contract expiring after the
    announcement and before January spans nothing, and passes.
    """
    for now in (_et(10, 21, 16, 6), _et(10, 22, 16, 6), _et(10, 23, 9, 31),
                _et(10, 26, 9, 31)):
        coverage = earnings_coverage(now, quiet=True)
        assert coverage.covered, (
            f"{now:%a %d %b %H:%M} ET: the earnings calendar reports {coverage.gap!r}")
        assert coverage.gap == ""
        assert coverage.event is not None and coverage.event.name == "Q4 2026 earnings", (
            "a confirmed lapsed entry is stepped over; the next one answers")

    # The announcement day itself: the confirmed entry still answers for the
    # minutes before it, so the spanning half keeps naming Q3 until it happens.
    before = earnings_coverage(_et(10, 21, 16, 4), quiet=True)
    assert before.covered and before.event.name == "Q3 2026 earnings"

    # R17 for a contract that expires after the announcement and spans nothing.
    friday = _et(10, 23, 9, 31)
    verdict = _r17(friday, dt.date(2026, 10, 30))
    assert verdict.passed, verdict.detail
    # ... and still refuses one that does span the next announcement.
    spans = _r17(friday, Q4_EARNINGS.when.astimezone(ET).date())
    assert not spans.passed and "Q4 2026 earnings" in spans.detail

    # Control: the same Friday with the entry back to a guess. The calendar is
    # blind and R17 refuses the contract that spans nothing.
    guess = _as_it_was()
    blind = earnings_coverage(friday, guess, quiet=True)
    assert not blind.covered and blind.gap.startswith(STALE)
    assert "Q3 2026 earnings" in blind.gap and "never confirmed" in blind.gap
    refused = _r17(friday, dt.date(2026, 10, 30), schedule=guess)
    assert not refused.passed
    assert "no new premium: the earnings calendar cannot answer" in refused.detail


# -------------------------------------------- what the fix must not loosen
def test_confirming_the_earnings_date_left_the_blackout_window_alone():
    """The flag is read in three places and ``window()`` is not one of them.

    Earnings keep their three days before and one after: Sun 18 Oct 16:05 ET to
    Thu 22 Oct 16:05 ET, so the sessions refused are Mon 19 through Thu 22 Oct.
    Confirming the date must not shorten that by a minute, and must not open the
    gate inside it.
    """
    assert EARNINGS.window() == (_et(10, 18, 16, 5), _et(10, 22, 16, 5))
    assert EARNINGS.blackout_days_before == 3
    assert EARNINGS.blackout_before is None and EARNINGS.blackout_after is None
    # The flag moves nothing about the window itself.
    assert dataclasses.replace(EARNINGS, confirmed=False).window() == EARNINGS.window()

    def next_day(now: dt.datetime) -> dt.date:
        return now.date() + dt.timedelta(days=1)

    # Inside the window: refused, and by the window, not by the calendar.
    for now in (_et(10, 18, 16, 6), _et(10, 19, 10, 0), _et(10, 21, 15, 59),
                _et(10, 22, 16, 4)):
        assert is_in_event_window(now).name == "Q3 2026 earnings", now
        verdict = _r17(now, next_day(now))
        assert not verdict.passed and "inside the blackout" in verdict.detail, (now, verdict)

    # Outside it: open on the Sunday before, and open again once it has closed.
    assert is_in_event_window(_et(10, 18, 16, 4)) is None
    assert is_in_event_window(_et(10, 22, 16, 6)) is None
    for now in (_et(10, 18, 16, 4), _et(10, 22, 16, 6), _et(10, 23, 9, 31)):
        verdict = _r17(now, next_day(now))
        assert verdict.passed, (f"{now:%a %d %b %H:%M} ET", verdict.detail)

    # Control: with the entry a guess, the very same Thursday 16:06 is refused
    # outright. That is the halt this fix removes, and it is the one instant in
    # this test the flag decides.
    refused = _r17(_et(10, 22, 16, 6), dt.date(2026, 10, 23), schedule=_as_it_was())
    assert not refused.passed and "cannot answer" in refused.detail


def test_the_confirmed_earnings_entry_no_longer_lights_the_lead_time_warning(caplog):
    """The lead-time warning exists to say "a guess is about to go blind".

    This entry is no longer a guess. Left unconfirmed it fired every day from the
    moment it came inside ten trading days -- a sentence telling the operator to
    confirm a date Tesla had already announced, which teaches them to read past
    the one line in the log that means something.
    """
    now = _et(10, 13, 10, 0)
    coverage = earnings_coverage(now, quiet=True)
    assert coverage.covered and coverage.event.name == "Q3 2026 earnings"
    assert coverage.lead_time_warning == "", coverage.lead_time_warning

    # And the loop's own (non-quiet) read writes nothing to the log either.
    with caplog.at_level(logging.WARNING, logger="tbot.data.events"):
        earnings_coverage(now)
    assert not [r for r in caplog.records if "pencilled in" in r.message], (
        "a confirmed date must never be logged as pencilled in")

    # Control: the same instant with the entry a guess warns, and names the date.
    guess = earnings_coverage(now, _as_it_was(), quiet=True)
    assert guess.covered and guess.lead_time_warning
    assert "2026-10-21" in guess.lead_time_warning


# --------------------------------------- the alarm this must not disarm
def test_the_q4_alarm_stayed_unarmed_behind_an_unconfirmed_q3_guess():
    """Confirming Q3 must leave the NEXT guess free to alarm, in time.

    Q4 2026 earnings (Wed 27 Jan 2027, 16:05 ET) is still a guess: nobody has
    read it off a release, and Tesla will not announce it until its Q4 deliveries
    release in the first days of January. It has to warn before it goes blind.

    With Q3 still a guess, that never happened. ``earnings_coverage`` stops at
    the first past unconfirmed entry, so on every day of January 2027 the walk
    ended at Q3 and Q4 was never reached: no lead-time warning, only a blind
    calendar that had been blind since October.

    The numbers, derived on 2026-10-13 with the repository's own functions for
    the entry as it stood: the warning starts on Wed 13 Jan 2027 (ten trading
    days inclusive of the 27th, with Mon 18 Jan a market holiday), fourteen
    calendar days before the calendar goes blind at Wed 27 Jan 16:05:01 ET, and
    R17 refuses outright from Fri 29 Jan 2027 (Thu 28 Jan is still inside the
    blackout).

    The test derives them from the entry's own date and forces it back to a
    guess, so the legitimate edit -- Tesla announces the January date and an
    operator replaces the entry in place -- does not fail it.
    """
    guess = dataclasses.replace(Q4_EARNINGS, confirmed=False)
    schedule = [guess if e.name == guess.name else e for e in TSLA_SCHEDULE]
    assert EARNINGS in schedule, "Q3 is the entry in front of the one under test"
    event_day = guess.when.astimezone(ET).date()

    def at(day: dt.date, hh: int, mm: int) -> dt.datetime:
        return dt.datetime(day.year, day.month, day.day, hh, mm, tzinfo=ET)

    # The warning's first day, found by scanning trading days with the real function.
    first_warning = None
    day = event_day - dt.timedelta(days=45)
    while day <= event_day:
        if is_trading_day(day) and earnings_coverage(
                at(day, 10, 0), schedule, quiet=True).lead_time_warning:
            first_warning = day
            break
        day += dt.timedelta(days=1)

    # ... which must be the tenth trading day counting back from the event's own
    # date, both ends included: `_LEAD_TIME_TRADING_DAYS` read off the module.
    expected, counted, day = None, 0, event_day
    while expected is None:
        if is_trading_day(day):
            counted += 1
            if counted == _LEAD_TIME_TRADING_DAYS:
                expected = day
        day -= dt.timedelta(days=1)
    assert first_warning == expected, (
        f"the {guess.name} lead-time warning should start on {expected}; scanning "
        f"found {first_warning}. With Q3 a guess the walk never reaches Q4 and "
        f"finds nothing")

    # It is in time: at least ten calendar days before the halt it warns about.
    assert guess.when - at(first_warning, 10, 0) >= dt.timedelta(days=10)

    # The trading day before it is quiet, so the warning is not background noise.
    before = first_warning - dt.timedelta(days=1)
    while not is_trading_day(before):
        before -= dt.timedelta(days=1)
    quiet_day = earnings_coverage(at(before, 10, 0), schedule, quiet=True)
    assert quiet_day.covered and quiet_day.lead_time_warning == ""

    # While warning, the calendar is still covering: a warning is not a second halt.
    inside = earnings_coverage(at(first_warning, 10, 0), schedule, quiet=True)
    assert inside.covered and inside.event.name == guess.name
    assert f"{event_day:%Y-%m-%d}" in inside.lead_time_warning

    # The halt itself, a minute after the guess passes: blind, and flagged.
    gone = earnings_coverage(guess.when + dt.timedelta(minutes=1), schedule, quiet=True)
    assert not gone.covered and gone.gap.startswith(STALE)
    assert guess.name in gone.gap

    # The last session inside the blackout is refused by the window; the first one
    # after it is refused outright by the blind calendar. (Thu 28 Jan and Fri 29
    # Jan 2027 for the entry as it stood.)
    window_end = guess.window()[1]
    first_blind = window_end.astimezone(ET).date()
    while not (is_trading_day(first_blind) and at(first_blind, 9, 31) > window_end):
        first_blind += dt.timedelta(days=1)
    last_inside = first_blind - dt.timedelta(days=1)
    while not is_trading_day(last_inside):
        last_inside -= dt.timedelta(days=1)
    assert is_in_event_window(at(last_inside, 9, 31), schedule).name == guess.name
    assert is_in_event_window(at(first_blind, 9, 31), schedule) is None
    assert not earnings_coverage(at(first_blind, 9, 31), schedule, quiet=True).covered
    refused = _r17(at(first_blind, 9, 31), first_blind + dt.timedelta(days=7),
                   schedule=schedule)
    assert not refused.passed and "cannot answer" in refused.detail

    # Control: with Q3 back to a guess, the same day is blind and never warns.
    stale = _as_it_was(schedule)
    probe = earnings_coverage(at(first_warning, 10, 0), stale, quiet=True)
    assert not probe.covered and probe.lead_time_warning == ""


# ------------------------------------- the next entry cannot do the same
_EVIDENCE_LEVEL = re.compile(r"\b(primary|secondary)\b", re.I)
_A_DATE = re.compile(
    r"\d{4}-\d{2}-\d{2}"
    r"|\d{1,2} (?:Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec)[a-z]* \d{4}")


def _what_the_source_never_says(source: str) -> list[str]:
    """What a confirmed entry's provenance leaves out; empty when it is complete.

    Two things a reader needs and a bare "Tesla IR press release" does not give:
    at what level the date was read (the company's own page, or a copy of it),
    and when it was read. A source that says neither reads as checked without
    saying what was checked.
    """
    missing = []
    if not _EVIDENCE_LEVEL.search(source):
        missing.append("never says whether it was read at a primary source or a "
                       "secondary copy")
    if not (re.search(r"\bread\b", source, re.I) and _A_DATE.search(source)):
        missing.append("carries no retrieval note (the word 'read' and a date)")
    return missing


def test_a_confirmed_entry_whose_source_never_names_what_was_read_is_refused():
    """``confirmed=True`` is a claim, and this entry's claim was nearly made with
    the old string.

    The edit this repository was about to receive is the smallest one: flip the
    flag and leave the source saying "extrapolated from Tesla's published
    earnings cadence". The entry would then read as confirmed with a provenance
    that says it is a guess, or, worse, with a provenance that says nothing
    about what was looked at. The repository has one guard on sources
    (``test_no_scheduled_events_source_cites_another_events_dates``) and it is
    about dates in the wrong part of the month, not about whether the source
    admits what was read.

    There is no production validator to extend: ``ScheduledEvent.__post_init__``
    checks only for a naive datetime, and raising there would crash the import
    of ``tbot.data.events`` in the live bot over a prose field, and break every
    test fixture that builds ``confirmed=True, source="test fixture"``. So the
    guard is a build-time test over the real list, in the style of the existing
    source guard: it fails the build rather than asking anyone to remember.
    """
    confirmed = [e for e in TSLA_SCHEDULE if e.confirmed]
    assert EARNINGS in confirmed, "Q3 2026 earnings is a confirmed entry"
    assert len(confirmed) >= 2, "the deliveries entry (CAL-52) is the other"
    for event in confirmed:
        missing = _what_the_source_never_says(event.source)
        assert not missing, (
            f"{event.name} is confirmed but its source {'; '.join(missing)}: "
            f"{event.source!r}")

    # Controls: the string that would have shipped with the flag flipped, and a
    # bare attribution, are both refused by the same predicate.
    extrapolated = (
        "extrapolated from Tesla's published earnings cadence (Q3 2024 10-23, Q3 2025 "
        "10-22, Q4 2025 01-28, Q1 2026 04-22, Q2 2026 07-22), every one a Wednesday "
        "with results posted after the close; unconfirmed by Tesla as of 2026-09-15; "
        "the aggregators say 2026-10-28")
    flipped_with_old_source = dataclasses.replace(EARNINGS, source=extrapolated)
    assert flipped_with_old_source.confirmed
    assert _what_the_source_never_says(flipped_with_old_source.source)
    assert _what_the_source_never_says("Tesla IR press release")
    assert _what_the_source_never_says("Tesla said so, read on 13 Oct 2026")  # no level
    assert _what_the_source_never_says("a secondary copy of the release")      # no date
    assert not _what_the_source_never_says(
        "secondary: a Business Wire copy, read 13 Oct 2026")

    # The next edit this guards against, in the form it is most likely to take:
    # the following quarter's entry flipped to confirmed with its extrapolation
    # string left in place. Unconfirmed, a source may say what it likes;
    # confirmed, this one is refused.
    flipped_next_quarter = dataclasses.replace(
        Q4_EARNINGS, confirmed=True, source=extrapolated)
    assert _what_the_source_never_says(flipped_next_quarter.source)
