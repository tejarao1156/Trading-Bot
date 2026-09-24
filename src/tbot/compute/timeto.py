"""Time to expiry, done once and correctly.

Two mistakes this exists to prevent, both caught in live testing:

* **Using the UTC date as the market date.** At 21:35 Eastern the UTC date is
  already tomorrow, so an option five sessions out was priced as four. That
  single day of missing time made every contract look 4 to 8 percent cheap, and
  the bot refused every trade as overpriced. Mean absolute pricing error fell
  from $0.47 to $0.27 simply by using the Eastern date.

* **Counting whole days.** An option expiring at 16:00 Eastern on Friday has a
  different value at Monday's open than at Monday's close. Integer days cannot
  express that, and the residual error after the date fix was exactly this.

Time is therefore measured continuously from the current instant to the actual
expiration moment.
"""

from __future__ import annotations

import datetime as dt
from functools import lru_cache

from tbot.market_calendar import ET, session_for

__all__ = [
    "EXPIRY_HOUR_ET",
    "OVERNIGHT_SHARE",
    "expiry_moment",
    "market_date",
    "sessions_to_expiry",
    "years_to_expiry",
]

# US equity options cease trading at 16:00 Eastern on the expiration date.
EXPIRY_HOUR_ET = 16

_YEAR_SECONDS = 365.0 * 24.0 * 3600.0
_MIN_SECONDS = 3600.0          # one hour: a division guard, not a model choice

OVERNIGHT_SHARE = 0.30
"""The share of a close-to-close session's variance that arrives overnight.

Realised volatility here is close-to-close, so its unit -- one of 252 a year --
is a whole interval from one close to the next, gap included. Once the bell has
rung that interval's overnight gap has already happened, and only the intraday
remainder is still ahead. Counting the remaining clock time of the session as
if it carried the whole interval's variance is the optimistic reading for a
buyer, and zero is not the unknown value.

Measured 2026-09-23 on the stockanalysis.com daily TSLA bars the bot already
uses (2,513 sessions, open and close), the gap's share of
``gap^2 + intraday^2``: **0.27** over the last 252 sessions, **0.37** over the
last 756 and over ten years, and across every 21-session window of the last
three years p10 **0.17**, median **0.30**, p90 **0.63**. The median of the
21-session windows, because 21 sessions is the window realised volatility is
measured on. Not re-estimated live: the daily client returns closes alone.
"""


def market_date(ts: dt.datetime) -> dt.date:
    """The market's date for a timestamp.

    Always Eastern. Never the UTC date, which is a different day for several
    hours every evening.
    """
    if ts.tzinfo is None:
        raise ValueError("timestamp must be timezone-aware")
    return ts.astimezone(ET).date()


@lru_cache(maxsize=256)
def expiry_moment(expiry: dt.date) -> dt.datetime:
    """The instant an option stops trading: that session's close, in Eastern.

    Usually 16:00, and on a half day it is not. This read 16:00 unconditionally,
    and 2026 has exactly two 13:00 closes -- 27 November and 24 December -- so on
    those days a contract expiring that session was handed three hours of life it
    did not have.

    The error runs one way. Overstating time to expiry overstates fair value, so
    the repricer reads an expensive contract as cheap and the marketable limit
    clears. Measured on a 0-DTE at-the-money call at 45% implied volatility, the
    model price is overstated by 62% at 10:00 ET and 176% by 12:30 -- the bot
    would buy a wasting asset because its clock was wrong, on the two days of the
    year when it wastes fastest.

    The close comes from the exchange calendar rather than a list written here,
    which is the standing rule: the half days move, and a hard-coded pair would
    be wrong the first year they did. A date the market never opened falls back
    to 16:00 and does not raise -- an expiry on a non-trading day is a data error
    upstream, and one malformed row must not take the cycle down.

    Cached because it is called once per contract per cycle over a chain of
    around 2,200, and reading the schedule costs about 53 microseconds. There
    are a dozen distinct expiries in a chain, so the cache makes it free.
    """
    session = session_for(expiry)
    if session is not None:
        return session.close
    return dt.datetime.combine(expiry, dt.time(EXPIRY_HOUR_ET), tzinfo=ET)


def years_to_expiry(now: dt.datetime, expiry: dt.date) -> float:
    """Continuous time to expiry in years.

    Floored at one hour so a contract in its final minutes cannot divide by
    zero. Already-expired contracts return the floor rather than a negative,
    because a negative time silently produces nonsense greeks.
    """
    if now.tzinfo is None:
        raise ValueError("timestamp must be timezone-aware")
    seconds = (expiry_moment(expiry) - now).total_seconds()
    return max(seconds, _MIN_SECONDS) / _YEAR_SECONDS


_SESSION_SECONDS_FLOOR = 3600.0   # one hour of trading, mirroring _MIN_SECONDS


@lru_cache(maxsize=512)
def _whole_sessions_after(day: dt.date, expiry: dt.date) -> int:
    """Sessions strictly after ``day`` up to and including ``expiry``.

    From the exchange calendar, so a holiday counts nothing and a half day
    counts one whole close-to-close interval. Cached: a chain has a dozen
    expiries and the same ``day`` all session.
    """
    n = 0
    d = day + dt.timedelta(days=1)
    while d <= expiry:
        if session_for(d) is not None:
            n += 1
        d += dt.timedelta(days=1)
    return n


def sessions_to_expiry(now: dt.datetime, expiry: dt.date, *,
                       overnight_share: float = OVERNIGHT_SHARE) -> float:
    """Close-to-close sessions of variance left before the expiration moment.

    The clock realised volatility is annualised on (252 a year), where
    :func:`years_to_expiry` is the calendar clock a published implied
    volatility is solved on. Every whole session between today and the expiry
    counts one. Today counts one before the open, because its overnight gap is
    still ahead; in session it counts the intraday share of the clock time
    left, ``(1 - overnight_share) x remaining / session length``; after the
    close it counts nothing.

    Intraday variance is taken as uniform through the session. It is not --
    the first half hour carries more than its share -- so before noon this
    overstates what is left, which is the optimistic side for a buyer and is
    why ``VolReading`` refuses a CHEAP verdict this clock alone produces.

    Floored at one trading hour, mirroring :func:`years_to_expiry`'s one-hour
    floor, so an expiring contract cannot divide by zero.
    """
    if now.tzinfo is None:
        raise ValueError("timestamp must be timezone-aware")
    intraday = 1.0 - overnight_share
    today = market_date(now)
    total = 0.0
    if today <= expiry:
        session = session_for(today)
        if session is not None:
            length = (session.close - session.open).total_seconds()
            if now < session.open:
                total += 1.0
            elif now < session.close:
                total += intraday * (session.close - now).total_seconds() / length
        total += _whole_sessions_after(today, expiry)
    floor = intraday * _SESSION_SECONDS_FLOOR / (6.5 * 3600.0)
    return max(total, floor)
