"""Market calendar and session gating.

Holidays and early closes are never hard-coded. They come from the exchange
calendar, because a hard-coded list silently rots: the 2026 schedule alone has
ten holidays and two 13:00 ET early closes, and July 3 is a full closure rather
than the half day a casual reading assumes.

All comparisons are timezone-aware in America/New_York. A fixed UTC offset is
wrong twice a year (EC-04): 09:30 ET is 14:30Z under EST and 13:30Z under EDT.
"""

from __future__ import annotations

import datetime as dt
from dataclasses import dataclass
from functools import lru_cache
from zoneinfo import ZoneInfo

import pandas as pd
import pandas_market_calendars as mcal

__all__ = [
    "ET",
    "RejectReason",
    "Session",
    "age_at_least_s",
    "can_submit_order",
    "days_to_monthly_opex",
    "expected_bar_count",
    "expiry_is_monthly",
    "is_monthly_opex",
    "is_quad_witching",
    "is_trading_day",
    "market_seconds_between",
    "regular_bars_between",
    "regular_session_seconds",
    "seconds_since_last_close",
    "session_for",
]

ET = ZoneInfo("America/New_York")
_CAL_NAME = "NYSE"
# Equity options trade the regular session only; there is no extended-hours
# options market, so the equity session bounds are the options session bounds.
_BAR_MINUTES = 5


class RejectReason:
    MARKET_CLOSED = "MARKET_CLOSED"
    BEFORE_OPEN = "BEFORE_OPEN"
    AFTER_CLOSE = "AFTER_CLOSE"
    HOLIDAY = "HOLIDAY"
    WEEKEND = "WEEKEND"


@dataclass(frozen=True)
class Session:
    """One trading session, with timezone-aware bounds in America/New_York."""

    date: dt.date
    open: dt.datetime
    close: dt.datetime

    @property
    def is_early_close(self) -> bool:
        return self.close.astimezone(ET).hour < 16

    @property
    def minutes(self) -> int:
        return int((self.close - self.open).total_seconds() // 60)

    def contains(self, ts: dt.datetime) -> bool:
        """Half-open ``[open, close)``.

        An order stamped exactly at the close is rejected: it cannot be matched
        (EC-01).
        """
        if ts.tzinfo is None:
            raise ValueError("timestamp must be timezone-aware")
        return self.open <= ts < self.close


@lru_cache(maxsize=8)
def _schedule(year: int) -> pd.DataFrame:
    cal = mcal.get_calendar(_CAL_NAME)
    return cal.schedule(start_date=f"{year}-01-01", end_date=f"{year}-12-31")


def session_for(day: dt.date) -> Session | None:
    """The session on ``day``, or ``None`` if the market is closed."""
    sched = _schedule(day.year)
    key = pd.Timestamp(day)
    if key not in sched.index:
        return None
    row = sched.loc[key]
    return Session(
        date=day,
        open=row["market_open"].tz_convert(ET).to_pydatetime(),
        close=row["market_close"].tz_convert(ET).to_pydatetime(),
    )


def is_trading_day(day: dt.date) -> bool:
    return session_for(day) is not None


def can_submit_order(ts: dt.datetime) -> tuple[bool, str | None]:
    """Whether an order stamped ``ts`` may be submitted.

    Returns ``(allowed, reason)``. ``ts`` must be timezone-aware; a naive value
    is a programming error, not a default-to-UTC situation, because guessing the
    zone is how sessions end up an hour wrong.
    """
    if ts.tzinfo is None:
        raise ValueError("timestamp must be timezone-aware")
    local = ts.astimezone(ET)
    session = session_for(local.date())
    if session is None:
        if local.weekday() >= 5:
            return False, RejectReason.WEEKEND
        return False, RejectReason.HOLIDAY
    if local < session.open:
        return False, RejectReason.BEFORE_OPEN
    if local >= session.close:
        return False, RejectReason.AFTER_CLOSE
    return True, None


def expected_bar_count(day: dt.date, minutes: int = _BAR_MINUTES) -> int:
    """Bars in the regular session on ``day``; 0 when closed.

    78 on a normal day, 42 on a 13:00 early close (EC-06). Time-of-day baselines
    and relative-volume calculations depend on this being right.
    """
    session = session_for(day)
    if session is None:
        return 0
    return session.minutes // minutes


def regular_bars_between(start: dt.date, end: dt.date, minutes: int = _BAR_MINUTES) -> int:
    """Total regular-session bars across an inclusive date range."""
    total = 0
    day = start
    while day <= end:
        total += expected_bar_count(day, minutes)
        day += dt.timedelta(days=1)
    return total


# --------------------------------------------------------------- closed time
#
# Everything below answers one question three ways: **how much of the wall
# clock that has passed was time in which the thing being measured could have
# happened at all?**
#
# It exists because two separate checks were counting a shut market against the
# thing they were judging. The capability ladder read `marketwatch` DEAD at
# 05:20 UTC on a Sunday -- 12,916 seconds of content age against a *weekday*
# cadence of 1,440 -- and `cboe_delayed` DEAD beside it at 13,681 against 900.
# `cboe_delayed` is marked critical, and a dead critical source routes the
# ladder to L2_DEFENSIVE, whose `may_open` is False and whose `size_multiplier`
# is 0.0. That is no entries at all, not half size.
#
# This repository already has the rule and has paid for it once: "Using the
# median marked a healthy feed dead during a normal quiet spell." A weekend is a
# normal quiet spell.

_MAX_CLOSED_LOOKBACK_DAYS = 10
"""How far back a close is searched for before the question is abandoned.

Ten days covers the longest closure this calendar produces -- Good Friday into
a Monday is three days, and Christmas against a weekend is four. Past it the
answer is ``None`` rather than a guess: absent data gets a stated refusal, never
an invented number.
"""

_MAX_SPAN_DAYS = 10
"""How long a span may be before the session correction is not applied at all.

A feed that has published nothing for ten days is dead on any reading, and
subtracting closed hours from a ten-day silence could only make it look
healthier. Past this the wall clock is returned unchanged, which is the strict
direction, and the walk below stays bounded so a health check cannot grow into
the cycle budget.
"""


@lru_cache(maxsize=4096)
def _session_bounds(day: dt.date) -> tuple[dt.datetime, dt.datetime] | None:
    """``(open, close)`` for ``day``, cached. ``None`` when the market was shut.

    Cached because the walk below asks about the same handful of dates on every
    health check, for every source, on every five-second dashboard poll.
    """
    session = session_for(day)
    if session is None:
        return None
    return session.open, session.close


def seconds_since_last_close(
        now: dt.datetime,
        *, lookback_days: int = _MAX_CLOSED_LOOKBACK_DAYS) -> float | None:
    """How long the market has been shut. ``0.0`` in session, ``None`` if unknown.

    **One meaning per return value, and this function used to have two in one.**
    It returned ``None`` both for "the market is open right now, so the
    calendar imposes no floor" and for "no close could be found within
    ``lookback_days``, so I do not know". Those are opposite facts -- a
    measured zero and an absence of measurement -- and the sentinel could not
    tell them apart.

    That was survivable only because the single caller below collapses them
    deliberately. It is not survivable at the next caller. PRD 4.3 gives
    ``risk.rules.r9_quote_freshness`` this same floor, and a gate that reads
    ``None`` as "nothing to add" would wave through exactly the case where the
    calendar failed -- the one case where the honest answer is that the age is
    unknown and unknown is not zero. **Two meanings in one sentinel is how a
    gate silently changes meaning**, and the change is invisible because both
    readings return the claim unchanged today.

    So the contract is now:

    ==========================  ========  ====================================
    state                       returns   what a caller must do
    ==========================  ========  ====================================
    inside a regular session    ``0.0``   nothing; the floor is a measured zero
    market shut                 seconds   floor the claimed age at this
    calendar cannot answer      ``None``  **do not estimate**; the floor is
                                          unknown, and a caller that needs one
                                          must say so rather than assume zero
    ==========================  ========  ====================================

    Test ``test_two_meanings_in_one_sentinel_is_how_a_gate_silently_changes_meaning``
    fails the build if the in-session branch returns ``None`` again, and fails
    it again if any caller in ``src`` tests this result for truthiness rather
    than with ``is None`` -- because ``0.0`` and ``None`` are both falsy, and a
    bare ``if since:`` re-creates the conflation in the caller after the
    function stopped having it.

    ``now`` must be timezone-aware. A naive value is an error rather than a
    default-to-UTC, because guessing the zone is how sessions end up an hour
    wrong -- and an hour wrong here is the difference between "the book is
    fifteen minutes old" and "the book is from Friday".
    """
    if now.tzinfo is None:
        raise ValueError("timestamp must be timezone-aware")
    local = now.astimezone(ET)
    today = _session_bounds(local.date())
    if today is not None and today[0] <= local <= today[1]:
        # A measured zero, not an absence: the market is open, so the calendar
        # says nothing about this quote being old, and that IS the answer.
        return 0.0
    probe = local
    for _ in range(max(1, int(lookback_days))):
        bounds = _session_bounds(probe.date())
        if bounds is not None and bounds[1] <= local:
            # Instants, not wall clocks. Both operands carry the same ET
            # ZoneInfo, and Python subtracts two such values on their naive
            # wall clocks: across a DST weekend that was 3,600s wrong -- 158,400
            # for a real 162,000 on 2026-11-01. Converting through UTC is the
            # only subtraction that counts the hour DST adds or removes. See
            # test_wall_clock_subtraction_across_a_dst_weekend_is_an_hour_wrong.
            return (local.astimezone(dt.UTC)
                    - bounds[1].astimezone(dt.UTC)).total_seconds()
        probe -= dt.timedelta(days=1)
    # The calendar could not reach a close inside the lookback. Unknown, and
    # the only value in this function's range that means unknown.
    return None


def market_seconds_between(start: dt.datetime, end: dt.datetime,
                           *, max_span_days: int = _MAX_SPAN_DAYS) -> float:
    """Seconds between ``start`` and ``end`` that fell inside a regular session.

    The publishing clock, in other words: Friday 15:00 ET to Monday 09:35 ET is
    sixty-six hours of wall clock and **3,900 seconds** of this, because the
    exchange was shut for every second in between.

    The regular session and nothing wider, because the exchange session is the
    only window this calendar defines. Premarket is real publishing time for a
    newswire, and counting it would add seconds to every age.

    **That makes the narrow window the LENIENT choice, not the strict one, and
    an earlier draft of this docstring had it exactly backwards.** It claimed
    the narrow reading "can only ever *find* staleness that a wall clock would
    also have found, never hide staleness from it." The first half is true and
    the second is false, and they contradict each other: this function returns
    no more than the wall clock, so every second it removes is a second of
    staleness hidden from it. Counting *more* window is the stricter reading.

    MEASURED, so the cost of the lenient choice is on the record rather than
    inferred. A feed silent since Friday's 16:00 close, judged against a 900s
    cadence::

        Mon 09:00 ET (pre-open)   wall 234,000s   effective       0s   HEALTHY
        Mon 09:29 ET (pre-open)   wall 235,740s   effective       0s   HEALTHY
        Mon 09:35 ET (in session) wall 236,100s   effective     300s   HEALTHY
        Mon 10:45 ET (in session) wall 240,300s   effective   4,500s   DEGRADED

    So before the opening bell every intrasession-cadence feed reports zero
    effective staleness however long it has actually been silent, and a
    genuinely dead feed is not called dead until roughly 75 minutes into the
    session. That is deliberate -- it is the whole point of not judging a
    weekday cadence against a weekend -- but it is a real loss of cover and it
    replaced an accidental safeguard that used to catch a feed that died on the
    Friday. :meth:`SourceHealth.staleness_basis` states the substitution in
    words on the row, and the dashboard renders it, so it is visible rather than
    silent. The remaining gap is written up in
    ``docs/MISSING-block-c-staleness-health-dashboard.md``.

    Returns the plain wall-clock elapsed -- uncorrected -- when the span is
    longer than ``max_span_days``. That is the strict direction: the correction
    is withheld rather than extrapolated.
    """
    if start.tzinfo is None or end.tzinfo is None:
        raise ValueError("timestamps must be timezone-aware")
    wall = (end - start).total_seconds()
    if wall <= 0:
        return 0.0
    if wall > max_span_days * 86_400:
        return wall
    a, b = start.astimezone(ET), end.astimezone(ET)
    total = 0.0
    day = a.date()
    while day <= b.date():
        bounds = _session_bounds(day)
        if bounds is not None:
            lo = max(bounds[0], a)
            hi = min(bounds[1], b)
            if hi > lo:
                total += (hi - lo).total_seconds()
        day += dt.timedelta(days=1)
    return total


def age_at_least_s(claimed_age_s: float | None, now: dt.datetime,
                   *, measured: bool = False) -> float | None:
    """A **floor** on how old a quote really is, from the calendar alone.

    No credential, no vendor, no second request: just the larger of what the
    source claims and the time since the exchange last closed. ``None`` when
    there is nothing to reason about.

    It exists because ``data_age_s`` is a stamped constant on every source this
    bot has. Measured on the live store, read-only **at 2026-09-21T02:32Z**:
    ``age_is_measured`` is 0 on all **6,159** rows of ``chain_summary`` and
    ``nasdaq_chain.data_age_s`` is exactly 900 on all **5,417** of its own. At
    22:21 ET on 2026-09-18 that made the dashboard read "TSLA $364.37 (15m
    old)" while the price had been frozen since the 16:00 close -- **6.4
    hours**, understated by a factor of 25.

    **Those two counts are a running total of a live store and they are stamped
    for that reason.** They read 6,080 and 5,339 when this paragraph was
    written at 2026-09-19T19:35Z and they will read higher than 6,159 and
    5,417 after Monday's first cycle. What is load-bearing is the *share* -- 0 measured
    ages out of all of them, 900 seconds claimed on every Nasdaq row -- and
    that is invariant. A count from an open-ended record is only a measurement
    with the instant attached; see
    ``test_a_figure_from_the_live_store_carries_the_instant_it_was_measured``.

    **Read by:** ``data.chain_router.ChainRouter._ceiling_age`` (what may be
    *preferred*, against the router's 1,200s ceiling) and
    ``web.api._age_at_least_s`` (what the operator is told).

    That list is parsed and held to the code in both directions by
    ``test_a_book_struck_before_the_bell_is_not_fifteen_minutes_old_at_the_open``.
    It used to open with ``risk.rules.r9_quote_freshness``, as the first of
    "three callers [that] must read the same number or they are not the same
    gate". **R9 does not call this** -- it reads ``OrderIntent.quote_age_s``,
    unfloored -- and ``ChainRouter.max_age_s`` states that divergence in its
    own docstring. PRD 4.3 gives R9 this floor on the risk branch; when it
    lands, add it here and the test will insist. The arithmetic still lives
    here once, so the ceiling and the page cannot drift apart.

    **The floor is judged at the instant the book was struck, not the instant
    it was read.** The claim says the book is ``claimed`` seconds old, so it
    was struck at ``now - claimed``; if the market was shut at that instant,
    nothing in the book can be younger than the close before it. So the floor
    is ``claimed + seconds_since_last_close(now - claimed)``.

    It used to be judged at ``now`` alone, and ``now`` in session is a measured
    ``0.0``. From 09:30 to 09:45 ET a 900s claim was therefore struck before
    the bell -- for options, the previous session's book -- and the floor fell
    from **62,940s at 09:29 to 900s at 09:30** on an ordinary Tuesday. The
    page called yesterday's book fifteen minutes old and the router's 1,200s
    ceiling admitted it. ``nasdaq_chain.quotes_struck_at`` already clamps the
    same pre-bell instant back to the prior close when it prices the book; the
    age and the pricing clock now agree about it. Measured on the live store
    read-only at 2026-09-23T11:20Z: 51 of 2,462 in-session ``chain_summary``
    rows had an unmeasured claim struck before that day's bell, 38 of them
    inside the 1,200s ceiling under the old floor and outside it now.

    Where it changes nothing, by construction: a book struck inside a session
    reads ``claimed + 0.0`` -- every in-session cycle from 09:45 on, exactly as
    before -- and when ``now`` and the stamp sit in the same closure the sum is
    the old ``since(now)`` term. It rises above the old answer only when the
    stamp lands in an *earlier* closure than ``now``: the first fifteen
    minutes, or a claim reaching back past a whole session.

    ``measured=True`` returns the claim untouched: a real venue stamp is the
    thing itself and needs no floor.

    Never raises. A gate that throws is worse than a gate reading an assumed
    age, so on any failure the claim is returned unchanged -- which is the
    behaviour that was there before this existed -- and a failure on the
    struck-at term alone keeps the ``since(now)`` floor it already had.
    """
    if claimed_age_s is None:
        return None
    claimed = float(claimed_age_s)
    if measured:
        return claimed
    try:
        since = seconds_since_last_close(now)
    except Exception:
        return claimed
    if since is None:
        # The calendar could not answer. NOT the in-session case -- that
        # returns a measured 0.0 and falls through to the `max` below, where it
        # is inert by construction rather than by a branch that also catches
        # "unknown". `is None` and not a truthiness test, because 0.0 is falsy
        # too and `if not since` would silently merge the two again.
        return claimed
    floor = max(claimed, float(since))
    if not claimed > 0:
        # Zero, negative or NaN: no instant before `now` to judge.
        return floor
    try:
        struck = seconds_since_last_close(now - dt.timedelta(seconds=claimed))
    except Exception:
        # `timedelta(seconds=inf)` and a stamp before year 1 both raise here.
        # The floor from `now` stands; nothing is invented past it.
        return floor
    if struck is None:
        # The calendar could not reach a close behind the stamp. Unknown, so
        # no addition -- the floor already earned is kept.
        return floor
    return max(floor, claimed + float(struck))


def regular_session_seconds(
        on_or_before: dt.date,
        *, lookback_days: int = _MAX_CLOSED_LOOKBACK_DAYS) -> float | None:
    """Length of the most recent session on or before ``on_or_before``.

    23,400 on an ordinary day and 12,600 on a 13:00 ET early close, read from
    the exchange calendar rather than written down here -- 2026 has exactly two
    of those closes and a hard-coded list is how that rots.

    Used as a **basis test**, not as a limit: a cadence measured at less than
    one session cannot have been measured across a night or a weekend, because
    a feed whose ninetieth-percentile inter-item gap is twenty-four minutes
    publishes many times inside a single session. A cadence longer than a
    session necessarily already spans closed hours, so it is a wall-clock figure
    and correcting it would count the same closure twice.
    """
    probe = on_or_before
    for _ in range(max(1, int(lookback_days))):
        bounds = _session_bounds(probe)
        if bounds is not None:
            return (bounds[1] - bounds[0]).total_seconds()
        probe -= dt.timedelta(days=1)
    return None


# ------------------------------------------------------- the monthly expiry label (DATA-7)
#
# Four pure labels, computed from the exchange calendar and from nothing else. They exist so a
# look-back can ask "was this an expiry day" and "does this contract expire on one" without a
# typed list of dates, which is how a holiday rots (the module docstring). **Record only.** No
# column stores them, no rule reads them, and nothing on the trading path imports them: a label is
# a function of the date, so a look-back recomputes it, and any decision that used it (refuse,
# size or exit differently on an expiry day, avoid or prefer monthly contracts) would need the
# operator's word and its own entry in CLAUDE.md.
# `tests/test_the_expiry_tag_cannot_reach_the_live_desk.py` fixes the list of modules that may
# read them. The evidence is n = 3 third Fridays against a floor of 30: insufficient
# (docs/audit/research/calendar-refresh-2026-11-21.md, section 3).
#
# The rule: monthly options expire on the third Friday of the month, and when that Friday is a
# closed day, on the trading day before it. Fri 19 Jun 2026 and Fri 18 Jun 2027 are Juneteenth
# and Juneteenth observed, so those months expire on the Thursday; Good Friday 15 Apr 2022 moved
# April 2022 to Thu 14 Apr. A weekly that expires on the Thursday before a closed Friday (Thu 25
# Mar 2027 before Good Friday, Thu 23 Dec 2027 before Christmas observed) is a weekly, not a
# monthly. Basis: the OCC and Cboe rule for an expiry that falls on a holiday. The official 2027
# OCC and Cboe calendars were not fetched; the dates agree with the exchange calendar here and
# with one secondary page.

_OPEX_LOOKBACK_DAYS = 5
"""How many days before a closed third Friday the expiry is searched for. One is the rule; a few
more cover a closure that spans days, and a month with none of them is an error, not a guess."""


def _eastern_date(day: dt.date | dt.datetime) -> dt.date:
    """The date a label is asked about. A ``datetime`` is read by its EASTERN date (at 21:34 ET
    the UTC date is already tomorrow) and a naive one is an error, not a default-to-UTC. A string
    or a number is not coerced."""
    if isinstance(day, dt.datetime):
        if day.tzinfo is None:
            raise ValueError("a datetime must be timezone-aware; a naive one is an error, "
                             "not a default-to-UTC")
        return day.astimezone(ET).date()
    if isinstance(day, dt.date):
        return day
    raise TypeError(f"expected a date or an aware datetime, got {type(day).__name__}")


def _third_friday(year: int, month: int) -> dt.date:
    first = dt.date(year, month, 1)
    first_friday = first + dt.timedelta(days=(4 - first.weekday()) % 7)
    return first_friday + dt.timedelta(days=14)


@lru_cache(maxsize=256)
def _monthly_opex_of(year: int, month: int) -> dt.date:
    """The day monthly options expire in ``year``-``month``: the third Friday, or the trading day
    before it when that Friday is closed. Read from the exchange calendar through
    :func:`is_trading_day`."""
    day = _third_friday(year, month)
    for _ in range(_OPEX_LOOKBACK_DAYS):
        if is_trading_day(day):
            return day
        day -= dt.timedelta(days=1)
    raise RuntimeError(f"no trading day within {_OPEX_LOOKBACK_DAYS} days before the third "
                       f"Friday of {year}-{month:02d}: the exchange calendar cannot answer")


def is_monthly_opex(day: dt.date | dt.datetime) -> bool:
    """Whether ``day`` is the day monthly options expire: the third Friday of its month, or the
    trading day before it when that Friday is closed. A closed day is never one (so the closed
    Friday 18 Jun 2027 is not, and Thu 17 Jun 2027 is). Record only."""
    d = _eastern_date(day)
    return d == _monthly_opex_of(d.year, d.month)


def is_quad_witching(day: dt.date | dt.datetime) -> bool:
    """Whether ``day`` is a monthly-opex day in March, June, September or December. It follows
    the expiry day, not the third Friday: Thu 17 Jun 2027 counts. Record only."""
    d = _eastern_date(day)
    return d.month % 3 == 0 and is_monthly_opex(d)


def days_to_monthly_opex(day: dt.date | dt.datetime) -> int:
    """CALENDAR days from ``day`` to the next monthly-opex day on or after it: 0 on the day
    itself, and from a closed day too (Sat 19 Dec 2026 is 27 days from Fri 15 Jan 2027). Record
    only. Trading days are a different count; this one is the label's own."""
    d = _eastern_date(day)
    opex = _monthly_opex_of(d.year, d.month)
    if opex < d:
        year, month = (d.year + 1, 1) if d.month == 12 else (d.year, d.month + 1)
        opex = _monthly_opex_of(year, month)
    return (opex - d).days


def expiry_is_monthly(expiry: dt.date) -> bool:
    """Whether a contract that expires on ``expiry`` is a monthly: the date is a monthly-opex
    day. A weekly on the Thursday before a closed Friday (Thu 25 Mar 2027, Thu 23 Dec 2027) is
    not. Record only.

    ``expiry`` is a DATE (``OptionQuote.expiry`` is one) and a ``datetime`` of any kind is a
    ``TypeError``. A moment has an Eastern day, so the three labels of a day read it; an expiry
    is already a day, and a ``datetime`` built at 00:00 UTC for 18 Dec 2026 is 19:00 ET on 17
    Dec, so reading its Eastern date would answer for the day before the contract's expiry.
    """
    if isinstance(expiry, dt.datetime):
        raise TypeError("an expiry is a date, not a datetime: pass the contract's expiry date "
                        "(a datetime would be read as the Eastern day before it at 00:00 UTC)")
    return is_monthly_opex(expiry)
