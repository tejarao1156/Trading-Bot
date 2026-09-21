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
    "expected_bar_count",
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
            return (local - bounds[1]).total_seconds()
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
    bot has. Measured on the live store, read-only **at 2026-09-21T01:07Z**:
    ``age_is_measured`` is 0 on all **6,155** rows of ``chain_summary`` and
    ``nasdaq_chain.data_age_s`` is exactly 900 on all **5,413** of its own. At
    22:21 ET on 2026-09-18 that made the dashboard read "TSLA $364.37 (15m
    old)" while the price had been frozen since the 16:00 close -- **6.4
    hours**, understated by a factor of 25.

    **Those two counts are a running total of a live store and they are stamped
    for that reason.** They read 6,080 and 5,339 when this paragraph was
    written at 2026-09-19T19:35Z and they will read higher than 6,155 and
    5,413 after Monday's first cycle. What is load-bearing is the *share* -- 0 measured
    ages out of all of them, 900 seconds claimed on every Nasdaq row -- and
    that is invariant. A count from an open-ended record is only a measurement
    with the instant attached; see
    ``test_a_figure_from_the_live_store_carries_the_instant_it_was_measured``.

    Three callers must read the same number or they are not the same gate:
    ``risk.rules.r9_quote_freshness`` (what may be traded),
    ``data.chain_router.ChainRouter.max_age_s`` (what may be *preferred*), and
    the dashboard header (what the operator is told). A ceiling that differs
    from the gate it claims to mirror is a silent divergence, so the arithmetic
    lives here once rather than three times.

    ``measured=True`` returns the claim untouched: a real venue stamp is the
    thing itself and needs no floor.

    Never raises. A gate that throws is worse than a gate reading an assumed
    age, so on any failure the claim is returned unchanged -- which is the
    behaviour that was there before this existed.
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
    return max(claimed, float(since))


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
