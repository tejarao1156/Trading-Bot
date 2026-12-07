"""Scheduled versus unscheduled news, and what each implies.

The distinction matters more than it first appears, because the two demand
opposite trades.

**Scheduled** news has a known time: earnings, delivery numbers, a product event,
a Federal Reserve decision. The market prices the *uncertainty* in advance, which
shows up as a front-month volatility premium. Measured on 2026-09-03, the expiry
one day out priced 72.4% implied volatility against 43-46% for every later one.
Buying an option into that premium means paying for a move that is already in the
price, and the premium collapses whatever the outcome. The right response to
scheduled news is usually to wait for it.

**Unscheduled** news arrives without warning: a recall, a regulatory probe, an
executive departure, a Musk post. Nothing is priced in, so the reaction is the
opportunity. The right response is speed and confidence.

Everything here is deterministic. A model may later add colour, but the
scheduled-or-not classification is a calendar lookup and a keyword match, because
it gates a trading decision and must be reproducible.
"""

from __future__ import annotations

import datetime as dt
import logging
import re
from collections.abc import Mapping
from dataclasses import dataclass, replace
from enum import StrEnum
from typing import Any

from tbot.config import EARNINGS_BLACKOUT_MODES, PAPER
from tbot.data.news import EventClass, NewsCluster
from tbot.market_calendar import ET, is_trading_day, session_for

log = logging.getLogger(__name__)

__all__ = [
    "MACRO_FAMILIES",
    "MACRO_NOTE",
    "MACRO_SCHEDULE",
    "R17_SPAN_LIFT_KEY",
    "SAME_DAY_ENTRY_CUTOFF",
    "SCHEDULED_CLASSES",
    "TSLA_SCHEDULE",
    "UNSCHEDULED_CLASSES",
    "EarningsCoverage",
    "ScheduledEvent",
    "Timing",
    "classify_timing",
    "deliveries_coverage",
    "earnings_blackout_mode",
    "earnings_coverage",
    "is_in_event_window",
    "macro_family",
    "macro_schedule_coverage",
    "next_scheduled",
    "r17_span_lift_on",
    "same_day_cutoff",
    "upcoming_events",
]


class Timing(StrEnum):
    SCHEDULED = "scheduled"        # the market knew it was coming
    UNSCHEDULED = "unscheduled"    # nothing was priced in
    UNKNOWN = "unknown"


@dataclass(frozen=True, slots=True)
class ScheduledEvent:
    """A known future event, with the window around it that is dangerous.

    ``source`` is required, and it is required because of what this list is:
    four literal datetimes that gate money, with no feed behind them and no
    exchange calendar to fall back on. A reader has to be able to tell a date
    read off the company's own announcement from a date somebody extrapolated
    from last quarter, and until ``source`` existed it could not. Provenance
    travels with the result.

    ``confirmed`` is the machine-readable half of that and defaults to
    ``False``: an entry added without thought is a guess, because unknown is
    not zero. It is what :func:`earnings_coverage` uses to decide whether a date
    in the past can be believed to have happened.
    """

    name: str
    when: dt.datetime              # Eastern wall time. The market's clock, never UTC
    kind: str                      # earnings | deliveries | product | macro
    source: str                    # where this datetime was read from, in words
    confirmed: bool = False        # True only when the company has announced it
    blackout_days_before: int = 2
    note: str = ""
    blackout_before: dt.timedelta | None = None
    blackout_after: dt.timedelta | None = None
    """An **intraday** window, for events measured in minutes rather than days.

    A company announcement moves one stock and the premium builds over days, so
    ``blackout_days_before`` is the right unit for earnings and deliveries. A
    macro release does not work that way: it lands at a published minute, moves
    the whole tape at once, and is over.

    Measured before this existed: applying the day window to the 2026 FOMC, CPI
    and Employment Situation calendars blocks **106 of 261 weekdays, 41% of the
    trading year**. This repository has already paid for exactly that shape of
    mistake once -- R17's spanning half against deliveries rejected 11 of 13
    otherwise-actionable candidates in a live session -- and 41% would be the
    same error an order of magnitude larger, on a bot whose measured problem is
    that it trades too little.

    When either is set, :meth:`window` uses them and ignores the day count.
    """

    def __post_init__(self) -> None:
        # A naive datetime is an error, not a default-to-UTC. Guessing a zone is
        # how an announcement ends up an hour from where it really is: the
        # January entry below was stamped `20:05 UTC` to mean "after the close"
        # and sat at 15:05 EST, 55 minutes before it.
        if self.when.tzinfo is None:
            raise ValueError(
                f"{self.name}: a scheduled event needs a timezone-aware datetime; "
                f"got a naive {self.when.isoformat()}")

    def window(self) -> tuple[dt.datetime, dt.datetime]:
        """The period in which new positions are blocked.

        Opens before the event because the volatility premium builds in advance,
        and closes after it because the collapse happens at the next open.

        It closes one day after and no later, deliberately. de Silva, Smith and
        So's third component -- a further -9% at t = 8.26 over the following
        fortnight -- is measured on retail *closing sluggishly*, that is, on
        holding a position bought before the announcement for a fortnight after
        it. It is not a result about opening fresh premium into a chain whose
        event premium has already collapsed, and extending the blackout by two
        weeks on the strength of it would give up roughly a fifth of the trading
        year for an analogy. The repository has already paid for exactly that
        mistake once, in R17's spanning half against deliveries: 11 of 13
        otherwise-actionable candidates rejected in a live simulated session.
        """
        if self.blackout_before is not None or self.blackout_after is not None:
            before = self.blackout_before or dt.timedelta(0)
            after = self.blackout_after or dt.timedelta(0)
            return (self.when - before, self.when + after)
        return (
            self.when - dt.timedelta(days=self.blackout_days_before),
            self.when + dt.timedelta(days=1),
        )

    def contains(self, ts: dt.datetime) -> bool:
        start, end = self.window()
        return start <= ts <= end


@dataclass(frozen=True, slots=True)
class EarningsCoverage:
    """What the calendar can still say about the next earnings announcement.

    Either an event, or ``None`` plus a sentence saying why there is none. The
    sentence is the point: the alternative -- returning ``None`` alone -- is
    what the old code effectively did, and a rule that cannot tell "no
    announcement is near" from "I have no idea" will always choose the answer
    that lets the trade through.

    ``lead_time_warning`` is the other half, added for CAL-1: ``gap`` only ever
    fires the instant the calendar has *already* gone blind, and until then
    ``covered`` is a clean ``True`` right up to that second -- an unconfirmed
    date passing is a cliff, not a slope, and an operator staring at a green
    field one cycle before the halt has no more warning than one staring at it
    a month before. This field is non-empty while the calendar is still
    ``covered`` but the event answering for it is an unconfirmed guess inside
    the lead-time window, so a trading day is not spent silent between "fine"
    and "every entry refused."
    """

    event: ScheduledEvent | None
    gap: str = ""                  # why there is no event, when ``event`` is None
    lead_time_warning: str = ""    # non-blocking: still covered, but about to not be

    @property
    def covered(self) -> bool:
        return self.event is not None


# What actually clears a blind calendar, spelled out inside the gap sentence
# because the shape an operator reaches for under time pressure is to *append*
# Tesla's announced date and leave the stale guess where it is -- and that
# leaves the bot halted. `earnings_coverage` stops at the first
# past-unconfirmed entry and will not step over it however many confirmed dates
# follow, because the real announcement may sit between the guess and them.
_REFRESH_IN_PLACE = (
    "Replace that entry in place with Tesla's announced date and mark it "
    "confirmed; adding a later line beside it does not clear this")


# Classes whose timing is knowable in advance. A delivery release is scheduled
# even though its *content* is not.
SCHEDULED_CLASSES = frozenset({
    EventClass.DELIVERIES,
    EventClass.MACRO,
    EventClass.FILING_8K,          # often an earnings release
})

# Classes that by nature arrive without warning.
UNSCHEDULED_CLASSES = frozenset({
    EventClass.RECALL,
    EventClass.HALT,
    EventClass.REGULATORY,
    EventClass.LEGAL,
    EventClass.EXEC_CHANGE,
    EventClass.MUSK_POST,
    EventClass.PRICE_CHANGE,
    # Added 2026-09-08. These three were in neither set, so `classify_timing`
    # fell through to UNKNOWN for every one of them -- and UNKNOWN has no panel
    # on the dashboard, so a live session showed an empty "Breaking news" box
    # while 12 stories sat in a bucket nothing rendered: 7 FSD_ROBOTAXI,
    # 4 UNCLASSIFIED, 1 ANALYST_RATING.
    #
    # None of them is foreseeable, which is the whole test this function
    # applies. Tesla ships an FSD build when it ships one; an analyst upgrade
    # is not on a calendar; a line stoppage or a factory story is not either.
    # The quarterly production *report* is scheduled, but that lands in
    # DELIVERIES, which is already SCHEDULED and matched first.
    #
    # This changes no trading behaviour: `explain` blocks only SCHEDULED, and
    # UNKNOWN and UNSCHEDULED both come back `action=normal` with no blockers.
    # It changes what the operator is shown, which is the defect.
    EventClass.FSD_ROBOTAXI,
    EventClass.ANALYST_RATING,
    EventClass.PRODUCTION,
})

# UNCLASSIFIED is deliberately in neither set. It is the class for a headline
# the classifier could not place, and asserting it arrived without warning
# would be inventing a fact about it. Unknown is not zero.

# Headlines that announce a *future* event are scheduled news about it, not the
# event itself. "Tesla will report earnings on the 22nd" is not an earnings move.
_FORWARD_LOOKING = re.compile(
    r"\b(will report|to report|scheduled for|ahead of|announces date|"
    r"set to (?:report|host|unveil)|upcoming|preview)\b", re.I
)

# Tesla's recurring calendar. Deliveries land in the first days of a quarter and
# earnings a few weeks later, historically after the close.
#
# **As of 2026-09-15 not one of these dates had been read off a Tesla
# announcement** (two have been since: see CAL-52 and EVENTS-Q3 below), and the
# list has no feed behind it. That is the state of this calendar, recorded
# here rather than implied, because it is the input to R17 -- the
# best-evidenced rule in the codebase -- and CLAUDE.md's holiday rule applies to
# it in spirit: a hard-coded list silently rots. There is no exchange calendar
# for a company's announcement date, so what replaces the feed is
# :func:`earnings_coverage`, which refuses to answer once the list stops
# covering the present, and R17, which refuses to trade when it cannot.
#
# Checked 2026-09-15 against primary and near-primary sources:
#
#   * Tesla's own results dates, from its IR webcast pages: Q3 2024
#     2024-10-23, Q3 2025 2025-10-22, Q4 2025 2026-01-28, Q1 2026 2026-04-22,
#     Q2 2026 2026-07-22. Every one a Wednesday, results posted after the close
#     with the Q&A webcast at 17:30 ET.
#   * **Tesla had announced no Q3 2026 date.** No 8-K after 2026-09-09 in
#     EDGAR, and no `ir.tesla.com/webcast-2026-10-*` page exists.
#   * The aggregators (TipRanks, Investing.com, MarketBeat) carry 2026-10-28.
#     The cadence above says 2026-10-21. **The two disagree by a week** and the
#     contradiction is recorded rather than settled, because there is nothing to
#     settle it with until Tesla says. The entry keeps 2026-10-21 -- changing
#     one guess for another buys nothing -- and is marked unconfirmed, which is
#     what makes the disagreement cost the right thing: R17 stops trusting the
#     calendar the moment that date passes unconfirmed, instead of skipping
#     ahead to January and waving a November contract through an announcement
#     two days later.
#   * Tesla's production-and-deliveries releases, each verified against the
#     8-K filed the same day: Q3 2025 2025-10-02 (`tsla-20251002`), Q4 2025
#     2026-01-02 (`tsla-20260102`), Q1 2026 2026-04-02 (`tsla-20260402`),
#     Q2 2026 2026-07-02 (`tsla-20260702`). Every one the **second day of the
#     quarter**, pre-open -- the two 2026 wires carry a 13:04-13:05 UTC
#     timestamp, which is 09:04-09:05 ET.
#   * `Q4 2026 deliveries` is stamped 2027-01-02, which is a **Saturday**, with
#     2027-01-01 a market holiday. The day Tesla will use for this release is
#     UNKNOWN: Saturday 2 Jan or Monday 4 Jan 2027. An earlier version of this
#     note called a Saturday release impossible and said the real date was
#     near-certain to be the Monday. That was wrong. Tesla's own record has
#     weekend releases on Sat 2 Jan 2021, Sat 2 Oct 2021, Sun 2 Jan 2022, Sat 2
#     Apr 2022, Sat 2 Jul 2022, Sun 2 Oct 2022, Sun 2 Apr 2023 and Sun 2 Jul 2023
#     (docs/audit/research/event-calendar-tesla.csv, built 3 Oct 2026 from the
#     data.sec.gov submissions and the ir.tesla.com sitemap). Every release since
#     Q3 2023 fell on a weekday, but the second day of a quarter (2 Jan, 2 Apr,
#     2 Jul, 2 Oct) has not fallen on a weekend since 2 Jul 2023, so no weekend
#     case has been seen since. (The second of an ordinary month did: 2 Mar 2024
#     was a Saturday, 2 Jun 2024 a Sunday.) The entry
#     is left alone and flagged rather than moved: moving it would be inventing a
#     second date to cover the first, and the person who reads Tesla's January
#     release replaces it in place (see the docstring after `TSLA_SCHEDULE`). What
#     the entry does as it stands: a Saturday release refuses no session
#     (2027-01-01 is a holiday and 2027-01-02 and -03 are the weekend); a Monday
#     release refuses 09:01 to 09:31 on 4 Jan 2027. Separately, the deliveries
#     calendar goes blind at 09:01 on the 2nd, because the row is an unconfirmed
#     guess that has passed, and says so as an alarm line, not as a refusal.
#
# Re-checked 2026-09-27 (CAL-1): still no primary confirmation. A web search
# turned up the same aggregator figure as before, 2026-10-28, from TipRanks,
# Plus500 and WallStreetHorizon -- no new source, the same one restated three
# ways. `ir.tesla.com/press` was fetched directly to look for the announcement
# itself and returned HTTP 403 to the fetch, which is a block, not a "nothing
# there": it says nothing about whether Tesla has posted the date, only that
# this check could not read the page. `robots.txt` was read first and does not
# disallow `/press`, so the 403 is the server's, not a policy this project
# declines to cross. Absent a page that actually loads, the aggregator's word
# is exactly as good as it was on 2026-09-15 -- which is to say, not good
# enough to flip `confirmed`. The entry stays as it was.
#
# Times are Eastern wall time, which is the clock the market keeps. They were
# `dt.UTC` until 2026-09-15 and that was wrong twice a year by construction:
# `20:05 UTC` is 16:05 EDT in October, which is what "after the close" means,
# and 15:05 EST in January, which is 55 minutes *before* the close -- so the
# January entry described itself as after the close and sat inside the session.
# The deliveries time of day is nominal: the release is pre-open, and the
# blackout window is measured in days, so the minute changes nothing.
#
# The two cadences are kept apart because they are two different observations.
# One string covered all four entries until 2026-09-15, and it described the
# earnings Wednesdays -- so both delivery entries, on the second of the month,
# cited four dates in the third and fourth weeks of a month as their evidence.
# A provenance field that misdescribes its own date is worse than none, because
# it reads as checked, and the guard that was supposed to catch it asserted only
# that the string was non-empty. What guards it now is
# `test_no_scheduled_events_source_cites_another_events_dates`, which fails the
# build rather than asking anyone to remember.
_EARNINGS_CADENCE = (
    "extrapolated from Tesla's published earnings cadence (Q3 2024 10-23, "
    "Q3 2025 10-22, Q4 2025 01-28, Q1 2026 04-22, Q2 2026 07-22), every one a "
    "Wednesday with results posted after the close; unconfirmed by Tesla "
    "as of 2026-09-15")
_DELIVERIES_CADENCE = (
    "extrapolated from Tesla's production-and-deliveries cadence, which lands "
    "on the second day of the new quarter, pre-open (Q3 2025 10-02, Q4 2025 "
    "01-02, Q1 2026 04-02, Q2 2026 07-02, each read off the 8-K Tesla filed "
    "that day); unconfirmed by Tesla as of 2026-09-15")

_FOMC_SOURCE = (
    "federalreserve.gov/monetarypolicy/fomccalendars.htm, read 2026-09-15: the "
    "2026 calendar lists eight two-day meetings with the statement released on "
    "the second day. The 14:00 ET release time is the Fed's long-standing "
    "practice, not a figure on that page, which is why `confirmed` is True for "
    "the DATE and this note carries the caveat on the MINUTE")
# The 2027 rows were read on 2026-11-20 at 23:58 ET from the same Fed page, after it was
# last updated on 2026-11-18. The page ends with "Each meeting date is tentative until
# confirmed at the meeting immediately preceding it", so a 2027 date can still move: read
# the page again after each meeting. The `confirmed` flag follows the 2026 rows (the DATE
# was read off the Fed's own calendar) and the caveat on tentativeness lives here.
_FOMC_SOURCE_2027 = (
    "federalreserve.gov/monetarypolicy/fomccalendars.htm, read 2026-11-20 (page last "
    "updated 2026-11-18): the 2027 calendar lists eight two-day meetings with the "
    "statement released on the second day. The Fed calls each date tentative until "
    "confirmed at the meeting before it. The 14:00 ET release time is the Fed's "
    "long-standing practice, not a figure on that page, which is why `confirmed` is "
    "True for the DATE and this note carries the caveat on the MINUTE")
_FOMC_SOURCES = {2026: _FOMC_SOURCE, 2027: _FOMC_SOURCE_2027}
# What the page says about one meeting beyond its date. Keyed by (year, month, day).
_FOMC_CAVEATS = {
    (2027, 10, 27): (
        "; the Fed's page labels the 26-27 Oct 2027 meeting a \"Monetary Policy Strategy "
        "Meeting\" and does not say whether an ordinary 14:00 statement follows, so it is "
        "treated as an ordinary statement day: read the page again after the Sep meeting"),
}
_BLS_CPI_SOURCE = (
    "bls.gov/schedule/news_release/cpi.htm, read 2026-09-15: every 2026 CPI "
    "release is published for 08:30 ET")
_BLS_JOBS_SOURCE = (
    "bls.gov/schedule/news_release/empsit.htm, read 2026-09-15: every 2026 "
    "Employment Situation release is published for 08:30 ET")

# An announcement plus the half hour before it and the press conference after.
# Entries are refused inside this and nowhere else -- see `MACRO_NOTE` below.
_FOMC_BEFORE = dt.timedelta(minutes=30)
_FOMC_AFTER = dt.timedelta(minutes=90)

# 08:30 releases get a window that CLOSES BEFORE THE OPENING BELL, deliberately.
# It exists to colour the morning's news as scheduled rather than to refuse
# anything: by 09:30 the number is an hour old and is already in the opening
# print, which is the price the opening drive measures its move from. A window
# that reached the drive's first entry (09:31 by default, 09:46 when this was
# written) would kill the drive on all 24 CPI and jobs days -- the
# only strategy that has ever traded here -- for a risk that R10 already prices
# directly off the volatility term structure rather than guessing from a date.
_PREOPEN_BEFORE = dt.timedelta(minutes=30)
_PREOPEN_AFTER = dt.timedelta(minutes=30)

MACRO_NOTE = """Macro releases move the whole tape, and this bot trades one stock's options.

They are here for two jobs and no others. They tell `classify_timing` that a
morning's news is scheduled rather than a surprise, and the FOMC window refuses
new entries while the statement and the press conference are happening.

They deliberately do NOT trigger R17's blackout: that rule fires on
`kind in ("earnings", "deliveries")`, and its measurement -- -11% at t=19.55 for
premium bought into an announcement -- is about a single company's own event,
not about a rate decision. Applying the day-granularity blackout to these
calendars would block 41% of the trading year.
"""

def _fomc(month: int, day: int, year: int = 2026) -> ScheduledEvent:
    """One FOMC statement. 14:00 ET, the second day of a two-day meeting.

    The 2026 names carry no year ("FOMC statement Oct 28"): tests and the page read them
    by name. Every other year's carry it ("FOMC statement Oct 27 2027"), so a later year
    never repeats an earlier name. A year with no source in `_FOMC_SOURCES` raises at
    import: a row must say which page it was read from.
    """
    date = dt.date(year, month, day)
    return ScheduledEvent(
        f"FOMC statement {date:%b %-d}" + ("" if year == 2026 else f" {year}"),
        dt.datetime(year, month, day, 14, 0, tzinfo=ET),
        "macro", source=_FOMC_SOURCES[year], confirmed=True,
        blackout_before=_FOMC_BEFORE, blackout_after=_FOMC_AFTER,
        note=("statement 14:00 ET, press conference 14:30; no new entries inside"
              + _FOMC_CAVEATS.get((year, month, day), "")))


def _bls(name: str, month: int, day: int, source: str) -> ScheduledEvent:
    """One 08:30 ET Bureau of Labor Statistics release, before the open."""
    return ScheduledEvent(
        name, dt.datetime(2026, month, day, 8, 30, tzinfo=ET),
        "macro", source=source, confirmed=True,
        blackout_before=_PREOPEN_BEFORE, blackout_after=_PREOPEN_AFTER,
        note="pre-open; the number is in the opening print the drive measures from")


MACRO_SCHEDULE: list[ScheduledEvent] = [
    # Statement released on the second day of each two-day meeting.
    *(_fomc(m, d) for m, d in
      ((1, 28), (3, 18), (4, 29), (6, 17), (7, 29), (9, 16), (10, 28), (12, 9))),
    # 2027: read from the Fed's page on 2026-11-20 (`_FOMC_SOURCE_2027`). There is no
    # December 2027 meeting on it; the next one after 17 Nov 2027 is 25-26 Jan 2028.
    *(_fomc(m, d, 2027) for m, d in
      ((1, 27), (3, 17), (4, 28), (6, 9), (7, 28), (9, 15), (10, 27), (11, 17))),
    # CPI and the jobs report: 2026 only, on purpose. bls.gov refused automated retrieval
    # on 2026-11-20 (HTTP 403, robots.txt included) and no 2027 date has been read, so
    # none is written. Unknown is not a date. The per-family alarm
    # (`macro_schedule_coverage`) names the jobs calendar from 2026-12-04 08:30 ET and the
    # CPI calendar from 2026-12-10 08:30 ET until a person reads the two BLS pages in a
    # browser and adds the rows, each sourced with the day it was read.
    *(_bls(f"CPI {dt.date(2026, m, d):%b}", m, d, _BLS_CPI_SOURCE) for m, d in
      ((1, 13), (2, 13), (3, 11), (4, 10), (5, 12), (6, 10),
       (7, 14), (8, 12), (9, 11), (10, 14), (11, 10), (12, 10))),
    *(_bls(f"jobs report {dt.date(2026, m, d):%b}", m, d, _BLS_JOBS_SOURCE)
      for m, d in ((1, 9), (2, 11), (3, 6), (4, 3), (5, 8), (6, 5),
                   (7, 2), (8, 7), (9, 4), (10, 2), (11, 6), (12, 4))),
]

# A deliveries release refuses a new position for this long from the release
# minute, and for no time before it. R17's evidence (-11% at t=19.55) is for
# EARNINGS; for deliveries it is an analogy, and the old two-days-before,
# one-day-after window blacked out three sessions (Wed 30 Sep 09:01 to Sat 3 Oct
# 09:01 for the Q3 2026 release) for a bot that is flat by 15:40 every night and
# so cannot be holding on the morning the number prints.
#
# Thirty minutes from a 09:01 release ends at 09:31: after the number is in the
# opening print, and at the minute the opening drive can first fire (09:31 with
# `opening_drive_first_entry_min` at its default of 1.0; this comment said 09:46
# while that was the start). Earnings keep exactly their day window, and macro
# keeps its own; see `MACRO_NOTE`.
_DELIVERIES_BEFORE = dt.timedelta(0)
_DELIVERIES_AFTER = dt.timedelta(minutes=30)

# CAL-52. Q3 2026 deliveries were released on Friday 2 Oct 2026 and the entry was
# never marked confirmed, so from 09:01 ET the deliveries coverage reported
# CALENDAR_STALE every cycle for an event that had happened. A date that has been
# read off the company's own release is an observation, not a guess, and a
# confirmed date in the past is stepped over (see `_schedule_coverage`).
#
# What was read, and what was not, stated plainly:
#   * READ: the SEC submissions record for Tesla (data.sec.gov, fetched
#     2026-10-02 with a neutral agent string; that host publishes no robots.txt):
#     an 8-K, Item 2.02, accession 0001628280-26-064366, reportDate 2026-10-02,
#     accepted 13:04:26 UTC, which is 09:04:26 EDT. Every earlier quarter's
#     deliveries 8-K sits in the same record the same way.
#   * NOT READ: the release page on ir.tesla.com (HTTP 403 to a neutral fetch, as
#     on 2026-09-27; robots.txt does not disallow /press, so the 403 is the
#     server's) and the 8-K document itself, so the exact minute Tesla published
#     is unverified. The filing was accepted three minutes after the nominal
#     09:01, and a filing never precedes its release, so `when` stays at the
#     nominal minute rather than being moved on a stand-in. The R17 window is
#     intraday, measured from that minute, and unchanged.
#   * SECONDARY, for the headline figure only: the bot's own news feed carried
#     "Tesla (TSLA) Q3 2026 deliveries slip 2% to 486,532, but beat estimates"
#     (electrek.co and notateslaapp.com, first seen 09:11:13 ET) and a further
#     report from teslarati.com (first seen 10:13:48 ET).
_DELIVERIES_Q3_2026_SOURCE = (
    "SEC filing record for Tesla (data.sec.gov submissions, read 2026-10-02): an "
    "8-K, Item 2.02, accession 0001628280-26-064366, reportDate 2026-10-02, "
    "accepted 09:04:26 ET -- the primary record that the release was out. The "
    "ir.tesla.com release page returned HTTP 403 and was not read, and the 8-K "
    "document itself was not opened, so the release minute is unverified: 09:01 "
    "is the nominal pre-open minute, and the filing cannot have preceded the "
    "release. Secondary, headline figure only: the bot's news feed carried "
    "\"Q3 2026 deliveries slip 2% to 486,532\" from two outlets at 09:11 ET")

# EVENTS-Q3 (13 Oct 2026). Tesla announced its Q3 2026 results date in the
# production-and-deliveries release of 2 Oct 2026, and this entry went on
# calling it a guess. The value was right: the release says results come "after
# market close on Wednesday, October 21, 2026", with the Q&A webcast at 4:30 p.m.
# Central (5:30 p.m. Eastern) -- the day and minute the cadence had already put
# here. The aggregators' 2026-10-28 is contradicted by that text.
#
# What changes is `confirmed`, because it is what `_schedule_coverage` reads once
# a date has passed: an unconfirmed entry stops the walk and the calendar goes
# blind, so R17 would have refused every new position, open-ended, from Thu 22
# Oct 16:06 ET (Fri 23 Oct, Mon 26 Oct and on) until someone replaced the entry
# in place. Confirmed, the announcement is stepped over once it has happened and
# the next entry answers.
#
# What does not change: the date, the minute and the blackout window. The window
# is Sun 18 Oct 16:05 to Thu 22 Oct 16:05 ET, which refuses Mon 19 to Thu 22 Oct;
# `window()` never reads `confirmed`. The next halt is now Q4 2026 earnings, an
# unconfirmed guess at 2027-01-27: its lead-time warning starts Wed 13 Jan 2027,
# the calendar goes blind at 16:05 ET on Wed 27 Jan, and the first session
# refused outright is Fri 29 Jan 2027. Tesla's Q4 deliveries release, in the
# first days of January, is what should confirm or move it.
#
# What was read, and what was not, stated plainly. The reading was done by a
# research check on 13 Oct 2026 and was not repeated when this was built:
#   * READ at a primary host, the filing's existence only: data.sec.gov
#     submissions for Tesla, an 8-K, Item 2.02, accession 0001628280-26-064366,
#     reportDate 2026-10-02, accepted 13:04:26 UTC, which is 09:04:26 EDT. That
#     record does not carry the release text.
#   * READ, secondary: the announcing sentence verbatim in a Business Wire copy
#     of the release (financialcontent.com, stamped 9:06 AM EDT on 2 Oct 2026).
#     Also read, at ir.tesla.com: the same wording in the seven preceding
#     quarters' deliveries 8-Ks, each with a date Tesla then kept.
#   * NOT READ: the Q3 2026 release page on ir.tesla.com (HTTP 403 to a neutral
#     fetch), Tesla's own copy of this 8-K (HTTP 404) and the exhibit on sec.gov
#     (refused an unidentified agent). This one release's text has not been read
#     at its own primary page, and a wrong flip is bounded: the date and window
#     are the same either way, and what the flag buys is only the stepping over.
#   * The check that settles it empirically: after Wed 21 Oct 16:15 ET,
#     data.sec.gov should list a new 8-K with reportDate 2026-10-21 and items
#     2.02, 9.01. If it does not, the flag was wrong and this entry needs the
#     same in-place replacement the gap sentence describes.
#   * `tbot.research.event_calendar` keeps `date_verified=False` for this date on
#     purpose. It means "a primary page was read", which has not happened;
#     `confirmed` here means "the company has announced it", which has.
#
# The source string is what a test reads (`test_a_confirmed_entry_whose_source_
# never_names_what_was_read_is_refused`): a confirmed entry must say at what
# level it was read and when. The date of the release is written as "2 Oct 2026"
# and not in ISO form on purpose, because `test_no_scheduled_events_source_cites_
# another_events_dates` reads an ISO date in a source as an example and a 2 in a
# 21st-of-the-month entry fails it.
_EARNINGS_Q3_2026_SOURCE = (
    "Tesla's own announcement, in its Q3 2026 production-and-deliveries release of "
    "2 Oct 2026 (8-K, Item 2.02, accession 0001628280-26-064366, accepted 09:04:26 "
    "ET): \"Tesla will post its financial results for the third quarter of 2026 "
    "after market close on Wednesday, October 21, 2026\", with the Q&A webcast "
    "\"that day at 4:30 p.m. Central Time (5:30 p.m. Eastern Time)\". Secondary "
    "reading: a research check read that sentence on 13 Oct 2026 in a Business "
    "Wire copy of the release (financialcontent.com, stamped 9:06 AM EDT on 2 Oct "
    "2026), and read the same wording, each with a date Tesla then kept, in the "
    "seven preceding quarters' 8-Ks on ir.tesla.com. The filing's existence and "
    "acceptance time were read at data.sec.gov, a primary record that does not "
    "carry the release text. NOT READ at a primary source: the ir.tesla.com "
    "release page (HTTP 403), ir.tesla.com's own copy of this 8-K (HTTP 404) and "
    "the 8-K exhibit on sec.gov (refused an unidentified agent), so this one "
    "release is unverified at its own page. The release minute is nominal: 'after "
    "market close', and Tesla's results pages carried 16:02 to 16:10 ET over the "
    "last eight quarters. The aggregators' 2026-10-28 is contradicted by Tesla's "
    "own text")

# W3-CAL C3-1 (21 Nov 2026). The Q4 2026 deliveries row keeps its guessed date and now says the
# day is unknown. Every source below is written with dates as "2 Jan 2027" and not in ISO form,
# for the reason given at `_EARNINGS_Q3_2026_SOURCE`.
_DELIVERIES_Q4_2026_SOURCE = (
    _DELIVERIES_CADENCE + "; 2 Jan 2027 is a Saturday, so the day Tesla will use for this "
    "release is UNKNOWN (Saturday 2 Jan or Monday 4 Jan 2027): Tesla released on weekend dates "
    "from 2021 to Sun 2 Jul 2023 (Sat 2 Jan 2021, Sat 2 Oct 2021, Sun 2 Jan 2022, Sat 2 Apr "
    "2022, Sat 2 Jul 2022, Sun 2 Oct 2022, Sun 2 Apr 2023, Sun 2 Jul 2023) and on weekdays "
    "since Q3 2023, and the second day of a quarter (2 Jan, 2 Apr, 2 Jul, 2 Oct) has not "
    "fallen on a weekend since 2 Jul 2023 (a Sunday)")
# The Q1 2027 rows are ESTIMATES. Nobody has read either date off a Tesla release; they exist so
# that the January edit is one in-place edit of the Q4 row and the list cannot run out behind it.
# They do NOT remove the 27 Jan 2027 cliff (see the docstring after `TSLA_SCHEDULE`).
_EARNINGS_Q1_2027_SOURCE = (
    "an ESTIMATE extrapolated from Tesla's first-quarter pattern, not a Tesla announcement, "
    "written on 21 Nov 2026: Tesla's first-quarter "
    "results fell on 19 to 23 April in each of the last five years (20 Apr 2022, 19 Apr 2023, "
    "23 Apr 2024, 22 Apr 2025, 22 Apr 2026, read from Tesla's SEC filing record at data.sec.gov "
    "and the ir.tesla.com sitemap on 3 Oct 2026), and Wed 21 Apr 2027 is the only Wednesday in "
    "that range; 19 of the 24 reports from Jan 2021 to Oct 2026 were on a Wednesday (3 on a "
    "Tuesday, 2 on a Monday), so Tue 20 Apr or Thu 22 Apr 2027 cannot be ruled out. "
    "Unconfirmed by Tesla: nothing was announced as of 21 Nov 2026, and Tesla names the date "
    "in its production-and-deliveries release, expected on 2 Apr 2027")
_DELIVERIES_Q1_2027_SOURCE = (
    "an ESTIMATE, not a Tesla announcement, written on 21 Nov 2026: extrapolated from Tesla's "
    "production-and-deliveries cadence, which lands on the second day of the new quarter, "
    "pre-open (Q1 2026 04-02, Q2 2026 07-02, Q3 2026 10-02, each read off the 8-K Tesla filed "
    "that day). Fri 2 Apr 2027 is a session on the exchange calendar (Good Friday, Fri 26 Mar "
    "2027, is the closed day near it). Unconfirmed by Tesla: nothing was announced as of 21 Nov "
    "2026")

TSLA_SCHEDULE: list[ScheduledEvent] = [
    ScheduledEvent("Q3 2026 deliveries", dt.datetime(2026, 10, 2, 9, 1, tzinfo=ET),
                   "deliveries", source=_DELIVERIES_Q3_2026_SOURCE,
                   confirmed=True,
                   blackout_before=_DELIVERIES_BEFORE,
                   blackout_after=_DELIVERIES_AFTER,
                   note="pre-open release"),
    ScheduledEvent("Q3 2026 earnings", dt.datetime(2026, 10, 21, 16, 5, tzinfo=ET),
                   "earnings", source=_EARNINGS_Q3_2026_SOURCE, confirmed=True,
                   blackout_days_before=3,
                   note="after the close; Q&A webcast 17:30 ET (4:30 p.m. CT)"),
    ScheduledEvent("Q4 2026 deliveries", dt.datetime(2027, 1, 2, 9, 1, tzinfo=ET),
                   "deliveries",
                   blackout_before=_DELIVERIES_BEFORE,
                   blackout_after=_DELIVERIES_AFTER,
                   source=_DELIVERIES_Q4_2026_SOURCE,
                   note="a Saturday: the real day is unknown (Sat 2 Jan or Mon 4 Jan)"),
    ScheduledEvent("Q4 2026 earnings", dt.datetime(2027, 1, 27, 16, 5, tzinfo=ET),
                   "earnings", source=_EARNINGS_CADENCE, blackout_days_before=3,
                   note="after the close"),
    ScheduledEvent("Q1 2027 deliveries", dt.datetime(2027, 4, 2, 9, 1, tzinfo=ET),
                   "deliveries",
                   blackout_before=_DELIVERIES_BEFORE,
                   blackout_after=_DELIVERIES_AFTER,
                   source=_DELIVERIES_Q1_2027_SOURCE,
                   note="an estimate; pre-open release"),
    ScheduledEvent("Q1 2027 earnings", dt.datetime(2027, 4, 21, 16, 5, tzinfo=ET),
                   "earnings", source=_EARNINGS_Q1_2027_SOURCE, blackout_days_before=3,
                   note="an estimate; after the close"),
]
"""How a person keeps this list covering the present (W3-CAL C3-1, 21 Nov 2026).

Nothing in it is read from Tesla by the bot: ir.tesla.com answers a script with HTTP 403 and there
is no feed, so every row after ``Q3 2026`` is an estimate until a person replaces it.

**The cliff.** ``Q4 2026 earnings`` (Wed 27 Jan 2027 16:05 ET) is unconfirmed, and
``_schedule_coverage`` will not step over an unconfirmed row that has passed. From that minute the
earnings calendar cannot answer, and R17 refuses every new position from Thu 28 Jan 2027 16:06 ET,
with or without a row after it. The Q1 2027 rows do not remove that cliff. They exist so that the
edit below is ONE edit and the list cannot run out behind it. Adding a later row beside a stale one
does not clear it, and confirming the Q4 row with no row after it leaves the calendar blind at the
same minute. Letting the walk step over a passed guess would remove the cliff without a date; it
loosens R17 (a report that slips past the guess would be traded into), needs the operator's word,
and is not built.

**The January procedure, and every quarter after it.**

1. On 2 to 4 Jan 2027 a person reads Tesla's Q4 2026 production-and-deliveries release (on
   ir.tesla.com, or a wire copy of it) for the results date. The bot cannot read it. Tesla names
   the results date there, 19 to 27 days ahead.
2. Replace ``Q4 2026 earnings`` IN PLACE: the date and minute Tesla names, ``confirmed=True``, and
   a source that says whether it was read at a primary source or at a secondary copy, with the word
   "read" and the date, written "4 Jan 2027" and not in ISO form.
   ``test_a_confirmed_entry_whose_source_never_names_what_was_read_is_refused`` and
   ``test_no_scheduled_events_source_cites_another_events_dates`` fail the build otherwise.
3. Replace ``Q4 2026 deliveries`` in place the same way, with the day Tesla used.
4. Leave ``Q1 2027 earnings`` and ``Q1 2027 deliveries`` unconfirmed (move them if Tesla names
   other dates), and add the rows after them, unconfirmed, each with its own source.
5. Repeat each quarter on the 2nd to 4th: replace the next row in place, add the row after it.
   Then update this docstring and the tests that pin the old list. The January edit turns these
   seven red, because each pins a Q4 row as a guess, and
   ``test_the_tests_the_january_edit_turns_red_are_the_ones_the_procedure_names`` checks this list:
   ``test_a_blind_calendar_refused_nothing_in_same_day_mode`` (tests/test_r17_same_day.py),
   ``test_the_deliveries_window_after_confirmation_is_unchanged`` and
   ``test_the_real_calendar_still_alarms_when_the_next_deliveries_date_passes_unconfirmed``
   (tests/test_the_deliveries_calendar_confirmation.py),
   ``test_the_calendar_alarms_for_deliveries_are_unchanged``
   (tests/test_the_deliveries_window_blocked_three_sessions.py),
   ``test_the_boot_line_named_an_event_when_the_calendar_was_blind``
   (tests/test_r17_same_day_config.py) and
   ``test_a_blind_calendar_was_told_the_report_is_not_after_the_close`` and
   ``test_the_r17_text_named_the_wrong_reason_for_the_full_blackout``
   (tests/test_the_r17_text_named_the_wrong_reason_for_the_full_blackout.py). The first six go red
   on the minimal edit (Q4 earnings confirmed at the same date); the seventh asserts the next
   report is exactly 27 Jan 16:05, so it goes red only if the date moves. The tests of
   tests/test_the_tesla_calendar_past_28_jan_2027.py are written to survive the edit
   (``test_the_january_edit_turned_a_test_of_this_file_red`` plants it and runs them), but its
   Q1 pins (dates, ``confirmed`` false, the 8 Apr warning, the five April flatten days) move with
   the Q1 rows at the April edit.
"""


def _legacy_deliveries(schedule: list[ScheduledEvent],
                       deliveries_intraday: bool) -> list[ScheduledEvent]:
    """The schedule with the deliveries windows put back, when the switch is off.

    `deliveries_blackout_intraday` is the rollback for the intraday window: with
    it ``False`` a deliveries entry loses its ``blackout_before``/``after`` and
    ``window()`` returns the day-granularity default it always had (two days
    before, one day after). Earnings and macro entries are returned as they
    are. With the switch on, the very same list comes back untouched.
    """
    if deliveries_intraday:
        return schedule
    return [replace(e, blackout_before=None, blackout_after=None)
            if e.kind == "deliveries" else e for e in schedule]


def classify_timing(cluster: NewsCluster, *, now: dt.datetime | None = None,
                    schedule: list[ScheduledEvent] | None = None,
                    deliveries_intraday: bool = True) -> Timing:
    """Whether this cluster was foreseeable.

    A headline merely *announcing* a future event is scheduled news about it, not
    the event itself, and must not be treated as a reaction to trade.
    """
    # Both calendars: the company's own events and the macro releases are
    # different risks refused by different rules, but "is now inside some
    # published event window" is one question with one answer.
    schedule = _legacy_deliveries(
        (TSLA_SCHEDULE + MACRO_SCHEDULE) if schedule is None else schedule,
        deliveries_intraday)
    now = now or cluster.first_seen or dt.datetime.now(dt.UTC)

    titles = " ".join(i.title for i in cluster.items)
    if _FORWARD_LOOKING.search(titles):
        return Timing.SCHEDULED

    if cluster.event_class in SCHEDULED_CLASSES:
        return Timing.SCHEDULED
    if cluster.event_class in UNSCHEDULED_CLASSES:
        return Timing.UNSCHEDULED

    # Inside a known window, a headline the classifier could not place is
    # coloured by the event everyone is waiting for -- the job `MACRO_NOTE`
    # gives the macro calendar. Until 2026-09-23 this branch tested
    # SCHEDULED_CLASSES, which the line after it returned anyway, so it was
    # dead and timing ignored the calendar entirely: an UNCLASSIFIED story
    # three days before earnings or on an FOMC afternoon came back UNKNOWN.
    # A class known to arrive without warning is decided above and is not
    # overturned by the date; a recall in earnings week is still a surprise.
    #
    # It changes no order. Both callers pass this `now` to `is_in_event_window`
    # as well, and `explain` blocks on the window alone, so every cluster this
    # recolours was already BLOCKED -- pinned by
    # `test_reading_the_calendar_refuses_no_trade_that_was_not_already_refused`.
    if any(e.contains(now) for e in schedule):
        return Timing.SCHEDULED
    return Timing.UNKNOWN


def upcoming_events(now: dt.datetime, *, days: int = 90,
                    schedule: list[ScheduledEvent] | None = None) -> list[ScheduledEvent]:
    # Both calendars: the company's own events and the macro releases are
    # different risks refused by different rules, but "is now inside some
    # published event window" is one question with one answer.
    schedule = (TSLA_SCHEDULE + MACRO_SCHEDULE) if schedule is None else schedule
    horizon = now + dt.timedelta(days=days)
    return sorted(
        (e for e in schedule if now <= e.when <= horizon), key=lambda e: e.when
    )


def next_scheduled(now: dt.datetime,
                   schedule: list[ScheduledEvent] | None = None) -> ScheduledEvent | None:
    upcoming = upcoming_events(now, days=365, schedule=schedule)
    return upcoming[0] if upcoming else None


# DEF-2 round 2, N2: `Engine.tick` writes this gap sentence into
# `CycleResult.errors` as ``f"{kind} calendar: {gap}"``, and `app.py`'s
# `_record_refusals` files every entry intent that never gets proposed under
# `_refusal_code`, which falls through to ``NO_CANDIDATE`` -- "the cycle
# produced nothing worth buying" -- for anything it does not recognise. A
# calendar that has stopped covering the present is a different problem with
# a different fix (refresh the hard-coded list, not "wait for a better
# candidate"), and it must not be filed under the same code as an ordinary
# quiet session. This prefix is what a future `_refusal_code` branch in
# `app.py` (out of this group's reach -- app.py belongs to another group) can
# match on to give it its own ``CALENDAR_STALE`` code, the same way
# ``VENUE_HALT`` and ``DRAWDOWN_HALT`` already got their own codes instead of
# drowning in ``NO_CANDIDATE``. See
# ``test_the_calendar_alarm_does_not_masquerade_as_no_candidate``.
_CALENDAR_STALE_PREFIX = "CALENDAR_STALE: "


_LEAD_TIME_TRADING_DAYS = 10
"""How far ahead the CAL-1 lead-time warning fires.

Ten trading days is two calendar weeks on a normal run of sessions -- enough
that an operator who checks the log on any weekday sees the warning at least
once before the entry it names can pass unconfirmed, without making the
warning fire so early that it is background noise for a whole quarter. It has
no measurement behind it the way R17's blackout window does; there has never
been a live near-miss to calibrate it against, because until this fix nothing
fired early enough to produce one.
"""

_LEAD_TIME_SCAN_CAP_DAYS = 60
"""Bounds the trading-day walk below, the same way `market_calendar`'s own
closed-time walks are bounded (see its `_MAX_SPAN_DAYS`): a health check must
not grow into the cycle budget. No entry in `TSLA_SCHEDULE` or
`MACRO_SCHEDULE` is meant to sit exactly `_LEAD_TIME_TRADING_DAYS` trading
days out very often, but nothing stops a future entry from being edited to a
date a year away, and this keeps that case a few dozen calendar lookups
instead of an unbounded one.
"""

_LEAD_TIME_WARNING_SAID: set[tuple[str, str, str, str]] = set()
"""Calendar days the CAL-1 lead-time warning has already been logged for.

Process-global by design -- one bot, one log -- exactly like
`tbot.data.news._FIRST_SEEN_BY_NEWS_ID` (see its docstring for the same
pattern). Without this, `_schedule_coverage` re-logged the identical sentence
on every call, and it is not called once per cycle: `earnings_coverage` is
read from `r17_no_premium_across_earnings`, and `evaluate()` runs every rule
for every candidate intent the engine proposes, every ~60-second cycle. That
re-triggered the warning once per candidate per cycle for the length of the
lead-time window -- this repository's own documented 'repeating wall of
warnings' (`tbot/storage/trades.py`, on 56,669 warnings that went unread here
for exactly this reason), just with a slower fuse.

The key includes the ET calendar date of `now`, not just the event, so the
warning still repeats once a day for as long as the window is open, rather
than firing exactly once and going silent for the remaining lead time -- an
operator checking the log on any given day of the window still finds today's
line.

`EarningsCoverage.lead_time_warning` is unaffected by this cache: it is
computed and returned on every call regardless of whether the line is logged,
so a caller that reads the field never sees a stale or suppressed value. Only
the log line is deduped. `/api/news` reads it, with ``quiet=True`` so a page
poll neither logs the line nor takes the loop's once-a-day slot for it.

Cleared between tests by `tests/conftest.py`'s
`_reset_lead_time_warning_dedup`, for the same reason `_reset_learned_state`
clears `_LEARNED_RELIABILITY`: a process-global that outlives a test makes
the next test's assertion depend on test order.
"""


def _trading_days_until(now: dt.datetime, when: dt.datetime) -> int | None:
    """Trading days from ``now`` up to and including ``when``'s date.

    ``None`` when the gap is wider than `_LEAD_TIME_SCAN_CAP_DAYS` calendar
    days -- comfortably past any distance the lead-time warning cares about,
    so the caller can treat it as "not within the window" without walking the
    whole range.
    """
    start = now.astimezone(ET).date()
    end = when.astimezone(ET).date()
    if end <= start:
        return 0
    if (end - start).days > _LEAD_TIME_SCAN_CAP_DAYS:
        return None
    count = 0
    day = start
    while day <= end:
        if is_trading_day(day):
            count += 1
        day += dt.timedelta(days=1)
    return count


def _source_head(source: str) -> str:
    """The page and the read date of a source string, without the sentence after it: the
    text up to the first colon, and without a parenthesis. ``bls.gov/schedule/news_release/
    cpi.htm, read 2026-09-15: every 2026 CPI release ...`` becomes ``bls.gov/schedule/
    news_release/cpi.htm, read 2026-09-15``."""
    return source.partition(":")[0].partition(" (")[0].strip()


def _schedule_coverage(now: dt.datetime, kind: str,
                       schedule: list[ScheduledEvent],
                       refresh_hint: str, *,
                       quiet: bool = False,
                       terse: bool = False) -> EarningsCoverage:
    """Shared by :func:`earnings_coverage`, :func:`deliveries_coverage` and
    :func:`macro_schedule_coverage`. Same three-way question -- is there an
    entry of this ``kind`` ahead of ``now``, has the list run out, or has an
    unconfirmed guess already passed -- with one answer for all three
    calendars, because a hand-written list that nobody notices running out is
    the same defect whichever half of it rotted.

    Before this existed only the earnings half asked it. Until
    ``deliveries_coverage`` and ``macro_schedule_coverage`` were added, a
    deliveries entry running out, or its unconfirmed date passing, or the
    macro calendar sailing past its last 2026 entry, was invisible in exactly
    the way the earnings half was before 2026-09-15: ``is_in_event_window``
    quietly returns ``None`` past the end of a hard-coded list, and nothing
    said the list itself had stopped covering the present.

    ``quiet`` is for a READER that is not the trading loop -- the dashboard's
    ``/api/news``. With it set the lead-time warning is still built and still
    returned (the sentence is the thing the page wants), but it is neither
    logged nor recorded in ``_LEAD_TIME_WARNING_SAID``. Without it, a page poll
    on the web thread could log the day's WARNING line and take the loop's
    once-a-day slot for it: a GET that changes state the loop reads. Every
    existing caller leaves it at its default and is unchanged.

    ``terse`` is for a caller that joins several of these gaps into one sentence
    (:func:`macro_schedule_coverage`): the ``gap`` is then only the clause that names the
    entry and its date, with the page it was read from in brief, and carries neither the
    ``CALENDAR_STALE`` prefix, the full source nor the refresh hint; the caller says those
    once. Every other caller leaves it False and gets the full sentence, unchanged.
    """
    events = sorted((e for e in schedule if e.kind == kind), key=lambda e: e.when)
    if not events:
        return EarningsCoverage(
            None, f"{_CALENDAR_STALE_PREFIX}the calendar holds no {kind} announcement at all")

    for event in events:
        if event.when > now:
            warning = ""
            if not event.confirmed:
                days_left = _trading_days_until(now, event.when)
                if days_left is not None and days_left <= _LEAD_TIME_TRADING_DAYS:
                    # This is the same event that will produce the `gap`
                    # sentence below the moment `now` passes it -- the warning
                    # is that cliff, read in advance rather than at the edge.
                    warning = (
                        f"{kind} calendar: {event.name} is pencilled in for "
                        f"{event.when.astimezone(ET):%Y-%m-%d} and still "
                        f"unconfirmed, with {days_left} trading day(s) left "
                        f"before the calendar goes blind if it is not "
                        f"confirmed or refreshed by then. Where that date "
                        f"came from: {event.source}. {refresh_hint}")
                    # Said once per ET calendar day, not once per candidate:
                    # `evaluate()` runs this rule for every candidate the
                    # engine proposes, every cycle, and without this key the
                    # identical sentence went to the log that many times over.
                    # See `_LEAD_TIME_WARNING_SAID`'s docstring.
                    dedup_key = (kind, event.name, event.when.isoformat(),
                                 now.astimezone(ET).date().isoformat())
                    if not quiet and dedup_key not in _LEAD_TIME_WARNING_SAID:
                        _LEAD_TIME_WARNING_SAID.add(dedup_key)
                        log.warning("%s", warning)
            return EarningsCoverage(event, lead_time_warning=warning)
        if not event.confirmed:
            # The provenance goes in the sentence rather than staying on the
            # event. This sentence is the only place `source` is ever read at
            # runtime for the earnings case -- R17 puts it straight into the
            # refusal the operator sees -- and without it the operator is
            # told the calendar has stopped working but not which of several
            # look-alike lines to replace.
            if terse:
                return EarningsCoverage(None, (
                    f"{event.name} was pencilled in for {event.when.astimezone(ET):%Y-%m-%d} "
                    f"and never confirmed, and that date has passed "
                    f"({_source_head(event.source)})"))
            return EarningsCoverage(None, (
                f"{_CALENDAR_STALE_PREFIX}{event.name} was pencilled in for "
                f"{event.when.astimezone(ET):%Y-%m-%d} and never confirmed, and "
                f"that date has passed, so whether the announcement is still ahead "
                f"is unknown. Where that date came from: {event.source}. "
                f"{refresh_hint}"))

    last = events[-1]
    if terse:
        return EarningsCoverage(None, (
            f"ends at {last.name} on {last.when.astimezone(ET):%Y-%m-%d} "
            f"({_source_head(last.source)})"))
    return EarningsCoverage(None, (
        f"{_CALENDAR_STALE_PREFIX}the calendar ends at {last.name} on "
        f"{last.when.astimezone(ET):%Y-%m-%d} and has not been refreshed since. "
        f"Where that date came from: {last.source}. {refresh_hint}"))


def earnings_coverage(now: dt.datetime,
                      schedule: list[ScheduledEvent] | None = None, *,
                      quiet: bool = False) -> EarningsCoverage:
    """The next earnings announcement this calendar can still be trusted about.

    Three outcomes, and the two that are not an event are the whole reason this
    function exists:

    * **An event ahead of ``now``.** The calendar covers the present and R17 can
      do its job.
    * **The list has run out.** It ended at a date in the past and nobody
      refreshed it. This is not "no earnings are coming" -- Tesla reports every
      quarter, forever -- it is the calendar having stopped working.
    * **An unconfirmed date has passed.** Worse than running out, and much
      easier to miss. A date nobody read off an announcement is a guess; once
      the guess is behind us we cannot tell whether the real announcement has
      happened or is still a week ahead. Stepping over it to the *next* entry
      would be treating a guess as an observation, which is how a November
      contract gets held through an announcement that never moved.

    A confirmed date in the past is different, and is stepped over: it was read
    off the company's own announcement, so it can be believed to have happened.

    Returns a sentinel that instructs the caller not to estimate, never a
    cheerful ``None`` that reads the same as "nothing is near".
    """
    schedule = TSLA_SCHEDULE if schedule is None else schedule
    return _schedule_coverage(now, "earnings", schedule, _REFRESH_IN_PLACE,
                              quiet=quiet)


def deliveries_coverage(now: dt.datetime,
                        schedule: list[ScheduledEvent] | None = None, *,
                        quiet: bool = False) -> EarningsCoverage:
    """The next deliveries release this calendar can still be trusted about.

    Mirrors :func:`earnings_coverage` exactly, for the other half of
    ``TSLA_SCHEDULE``. R17's spanning refusal (a contract whose life crosses
    the event) is deliberately earnings-only -- extending it to deliveries
    was tried and cost 11 of 13 otherwise-actionable candidates in a live
    session, see R17's own docstring -- so nothing consumes this half the way
    R17 consumes earnings. That is a reason to leave the *spanning* check
    alone, not a reason to leave the calendar itself unwatched: the day-window
    blackout (`is_in_event_window`, which does cover deliveries) goes quietly
    blind past the end of the list exactly like the earnings half used to, and
    before this function existed nothing said so. Two independent risks, one
    hand-written list, and only one of them had a guard.
    """
    schedule = TSLA_SCHEDULE if schedule is None else schedule
    return _schedule_coverage(now, "deliveries", schedule, _REFRESH_IN_PLACE,
                              quiet=quiet)


_MACRO_REFRESH = (
    "MACRO_SCHEDULE is built one calendar year at a time from the Fed and BLS "
    "release calendars (see its own comment); extend it with the next year's "
    "dates")
# What clears a family, said once in the alarm for however many ran out. The BLS pages
# refuse automated requests (HTTP 403, 2026-11-20), so a person reads them in a browser and
# writes the day they were read into each row's source.
_MACRO_REFRESH_WHAT = {"FOMC": "FOMC statements", "CPI": "CPI releases",
                       "jobs report": "jobs reports"}
_MACRO_REFRESH_WHERE = {
    "FOMC": "federalreserve.gov/monetarypolicy/fomccalendars.htm",
    "CPI": "bls.gov (it refuses automated requests; read it in a browser)",
    "jobs report": "bls.gov (it refuses automated requests; read it in a browser)",
}


def _and_join(parts: list[str]) -> str:
    return parts[0] if len(parts) == 1 else ", ".join(parts[:-1]) + " and " + parts[-1]


def _macro_refresh_hint(families: list[str]) -> str:
    """One sentence for the families named, each publisher said once."""
    what = [_MACRO_REFRESH_WHAT.get(f, "rows") for f in families]
    where = list(dict.fromkeys(
        _MACRO_REFRESH_WHERE.get(f, "the release calendar they came from") for f in families))
    return (f"To clear it, extend MACRO_SCHEDULE with next year's {_and_join(what)} "
            f"from {_and_join(where)}")


MACRO_FAMILIES: tuple[str, ...] = ("FOMC", "CPI", "jobs report")
"""The three release calendars inside ``MACRO_SCHEDULE``, named by the start of an entry's
name (``FOMC statement Oct 28``, ``CPI Oct``, ``jobs report Oct``): the same three prefixes
`tbot.research.event_study.existing_windows` reads."""

_OTHER_MACRO = "other macro"


def macro_family(event: ScheduledEvent) -> str:
    """Which release calendar a macro entry belongs to. A name that starts with none of
    `MACRO_FAMILIES` is ``"other macro"``: still judged, on its own, never skipped."""
    for family in MACRO_FAMILIES:
        if event.name.startswith(family):
            return family
    return _OTHER_MACRO


def macro_schedule_coverage(now: dt.datetime,
                            schedule: list[ScheduledEvent] | None = None, *,
                            quiet: bool = False) -> EarningsCoverage:
    """Whether every release calendar in ``MACRO_SCHEDULE`` still has an entry ahead of
    ``now``: the FOMC statements, the CPI releases and the jobs reports, each judged on
    its own (`MACRO_FAMILIES`, `macro_family`).

    ``MACRO_SCHEDULE`` is built one calendar year at a time, and the three families do
    not run out together: the FOMC rows can go on into a second year while the BLS rows
    have not been read yet. This asked "is there ANY macro entry ahead" of all three at
    once, so the eight 2027 FOMC statements, added alone, made the whole calendar read
    as covered to November 2027 and the alarm for the CPI and jobs calendars, which end
    in December 2026, never fired. Now one family at a time: the calendar is covered
    only while every family present in it has an entry ahead, the gap names each family
    that has run out and the entry it ended at, and the covered answer is the earliest
    release ahead, as before.

    A family is judged when it is IN the schedule handed in; the real calendar holds all
    three, and `test_every_family_of_the_real_calendar_is_one_the_alarm_names` fails the
    build if one is deleted. An entry whose name starts with none of the three is judged
    as ``"other macro"``, never skipped.

    Once ``now`` passes a family's last entry, ``is_in_event_window`` and
    ``classify_timing``'s macro branch both quietly stop finding that family's releases
    -- which reads exactly like a quiet macro calendar rather than an unrefreshed one,
    the same silent failure earnings had before ``earnings_coverage`` existed. This does
    not gate R17: the macro window is deliberately narrow rather than a full halt (a
    day-granularity blackout applied to FOMC/CPI/jobs blocks 41% of the trading year,
    see ``MACRO_NOTE``), so running this calendar dry must not, and does not, refuse a
    single order by itself. It exists to be checked, the same way the earnings alarm is:
    see ``test_the_macro_calendar_goes_red_before_it_runs_out``.
    """
    schedule = MACRO_SCHEDULE if schedule is None else schedule
    families: dict[str, list[ScheduledEvent]] = {}
    for e in schedule:
        if e.kind == "macro":
            families.setdefault(macro_family(e), []).append(e)
    if not families:
        # Nothing to split: the shared check says "holds no macro announcement at all".
        return _schedule_coverage(now, "macro", schedule, _MACRO_REFRESH, quiet=quiet)
    results = [
        (family, _schedule_coverage(
            now, "macro", families[family], _macro_refresh_hint([family]),
            quiet=quiet, terse=True))
        for family in (*MACRO_FAMILIES, _OTHER_MACRO) if family in families]
    stale = [(family, c) for family, c in results if not c.covered]
    if stale:
        # One CALENDAR_STALE prefix and one how-to-clear hint however many families ran out:
        # the refusal log files the line by the prefix (`app._refusal_code`), and the row is
        # the engine's `macro calendar: ...` line cut to a fixed length, so every family's
        # name and end date come first and the hint last.
        return EarningsCoverage(None, (
            _CALENDAR_STALE_PREFIX
            + "; ".join(f"[{family}] {c.gap}" for family, c in stale)
            + ". " + _macro_refresh_hint([family for family, _ in stale])))
    return EarningsCoverage(
        min((c.event for _, c in results), key=lambda e: e.when),
        lead_time_warning=" ".join(
            c.lead_time_warning for _, c in results if c.lead_time_warning))


SAME_DAY_ENTRY_CUTOFF = dt.time(14, 0)
"""R17-SAME-DAY: from this Eastern wall-clock time on the report's own trading day, until the
report, no new position is opened (the operator, 19 Oct 2026: "Tue and Wed until 14:00").

It is a margin, not the guard: the guard is the session-end flatten, which closes every lot the
same day (15:40, and 15:30 on the two calendar days before a release and on the day of an
after-the-close release). The cut-off leaves that flatten at least an hour and a half of cycles
to complete before the bell, on the one evening where a lot carried past the bell would be held
through the report. Not a dial: one more key is one more door that has to be pinned on a prod
profile.

**There is no end date (R17-EVERY-REPORT, 21 Nov 2026).** Until then ``SAME_DAY_AUTHORISED_THROUGH``
(22 Oct 2026) ended the allowance after the one report it was approved for (Tesla's Q3 2026 report
of 21 Oct), and a later report got the full blackout until the operator renewed it. He renewed it
for every report: "anyway we look at all the values right it shouldnt stop trading it have to
trade whateevr it is" (21 Nov 2026, 19:47:11 ET; a reading, in CLAUDE.md section 4). The constant
and its test are gone. The lever that remains is the key ``earnings_blackout_mode``: ``full`` is
the rollback, and a prod profile is pinned to it."""


def earnings_blackout_mode(config: Mapping[str, Any] | None) -> str:
    """The EFFECTIVE earnings-blackout mode of ``config``: ``"same_day"`` or ``"full"``.

    The one reader of ``earnings_blackout_mode`` (R17-SAME-DAY, 19 Oct 2026). ``same_day`` is
    returned only when ``config`` names the PAPER profile AND carries the exact string
    ``same_day``; everything else is ``full`` -- a missing key, a missing profile (a prod profile
    and a configuration that names none are the same thing here), a prod profile, a ``Same_Day``,
    a ``True``, ``None``. Unknown is not permission: a reader that cannot tell reads the wider
    blackout, which can only refuse more. ``enforce_profile`` pins a prod profile's KEY to
    ``full`` as well, so there are two locks on the same door. Never raises.
    """
    try:
        if config is None:
            return "full"
        if config.get("profile") != PAPER:
            return "full"
        mode = config.get("earnings_blackout_mode")
        if type(mode) is str and mode == "same_day" and mode in EARNINGS_BLACKOUT_MODES:
            return "same_day"
    except Exception:                                  # a reader of a mapping never raises
        log.exception("could not read earnings_blackout_mode; the full blackout applies")
    return "full"


R17_SPAN_LIFT_KEY = "long_term_r17_span_lift"
"""The settings key of the R17 spanning lift (R17-SPAN-LIFT, plan item L1, 7 Dec 2026). A test holds it equal to the key in ``tbot.config.DEFAULTS`` and in its pin."""


def r17_span_lift_on(config: Mapping[str, Any] | None) -> bool:
    """Is the R17 spanning lift switched on for ``config``? The one reader of ``long_term_r17_span_lift`` (R17-SPAN-LIFT, 7 Dec 2026).

    True only when ALL of: the profile is exactly ``paper``; the key is exactly ``True`` (a ``1``, ``"true"``, ``None`` and a missing key read False: unknown
    restrains, the lift only removes a refusal); ``long_term_same_day_only`` is exactly ``True`` (the lift rests on every lot being sold the day it is bought,
    so the overnight rollback brings the block back); and :func:`earnings_blackout_mode` says ``same_day`` (the full-blackout rollback brings it back too).
    A prod profile and a configuration that names no profile read False. Every key is asked with ``in`` first: a frozen rule-loop configuration RAISES on a
    missing key. Never raises: a reader that cannot tell answers False.
    """
    try:
        if config is None:
            return False
        for needed in ("profile", R17_SPAN_LIFT_KEY, "long_term_same_day_only", "earnings_blackout_mode"):
            if needed not in config:
                return False
        profile = config["profile"]
        if not (type(profile) is str and profile == PAPER):
            return False
        if config[R17_SPAN_LIFT_KEY] is not True or config["long_term_same_day_only"] is not True:
            return False
        return earnings_blackout_mode(config) == "same_day"
    except Exception:                                  # a reader of a mapping never raises
        log.exception("could not read %s; the spanning half of R17 applies", R17_SPAN_LIFT_KEY)
        return False


def same_day_cutoff(event: ScheduledEvent) -> dt.datetime | None:
    """The moment from which ``same_day`` mode refuses new positions for ``event``, or ``None``.

    ``None`` when the mode has no cut-off to offer, and ``None`` means *the full blackout
    applies*, not "nothing is refused": only an **earnings** report that lands at or after the
    close of its own day is a report that a session-end flatten has already beaten. A report
    inside the session (``event.when`` before that day's close) would be passed by a lot opened
    in the morning, and no cut-off at 14:00 describes it; so it gets none and the window stays
    shut. A report on a day with no session (a weekend) lands after the last flatten there is,
    so it has a cut-off like any other. Eastern throughout, and the close is the exchange
    calendar's, never a literal 16:00. Every earnings report that lands after the close has one,
    whatever its date and whether or not Tesla has confirmed it: the lot is flat by 15:30 or 15:40
    on any date, so the date of the report decides only where the cut-off falls.
    """
    if event.kind != "earnings":
        return None
    local = event.when.astimezone(ET)
    session = session_for(local.date())
    if session is not None and event.when < session.close:
        return None
    return dt.datetime.combine(local.date(), SAME_DAY_ENTRY_CUTOFF, tzinfo=ET)


def is_in_event_window(now: dt.datetime,
                       schedule: list[ScheduledEvent] | None = None, *,
                       deliveries_intraday: bool = True,
                       earnings_mode: str = "full"
                       ) -> ScheduledEvent | None:
    """The scheduled event whose blackout window contains ``now``, if any.

    ``deliveries_intraday`` is the config switch
    ``deliveries_blackout_intraday``: ``True`` (the default) uses the intraday
    deliveries window, ``False`` restores the two-days-before, one-day-after
    window. A caller that holds the configuration passes it, so no reader can
    disagree with R17 about whether a day is blacked out.

    ``earnings_mode`` is the effective ``earnings_blackout_mode`` of the caller's
    configuration (:func:`earnings_blackout_mode`; R17-SAME-DAY). ``"full"`` -- the
    default, so a caller that passes nothing sees today's window -- returns an earnings
    event for the whole of its window. ``"same_day"`` returns it only from
    :func:`same_day_cutoff` until the report: the rest of the window is open to a position
    the session-end flatten closes the same day, and the search goes on to the next event,
    so a deliveries or macro window that overlaps still answers. Anything but the exact
    string ``same_day`` is ``full``. Deliveries and macro events are never affected.
    """
    # Both calendars: the company's own events and the macro releases are
    # different risks refused by different rules, but "is now inside some
    # published event window" is one question with one answer.
    schedule = _legacy_deliveries(
        (TSLA_SCHEDULE + MACRO_SCHEDULE) if schedule is None else schedule,
        deliveries_intraday)
    same_day = earnings_mode == "same_day"
    for event in schedule:
        if not event.contains(now):
            continue
        if same_day and event.kind == "earnings":
            cutoff = same_day_cutoff(event)
            if cutoff is not None and not (cutoff <= now <= event.when):
                continue
        return event
    return None
