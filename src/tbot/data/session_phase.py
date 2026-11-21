"""Which part of the exchange's day an instant falls in (DATA-2, 21 Nov 2026; record only).

A chain read at 07:30 or at 21:15 is a different kind of book from one read at 10:30: the
Webull builder selects a smaller set out of session (the hot band and one 120-symbol warm slice,
with no carried copies), so the put/call ratio, the GEX and the walls stored for it swing between
reads of one closed market (put/call 0.48, 1.49, 0.40 and 1.48 across 19 Nov's close). The book
carries no word for it. This module gives the word:

``pre``      a trading day, from the exchange calendar's pre-market start up to the open
``session``  the regular session, ``[open, close)``
``post``     from the close to the calendar's post-market end
``closed``   everything else: overnight, a weekend, a holiday

All four times come from the exchange calendar (``pandas_market_calendars``' NYSE calendar: its
``pre`` and ``post`` market times, the regular ``market_open`` and ``market_close``), never from
a hard-coded list, so a half day closes at 13:00 and its post-market ends at 17:00 without this
file knowing. The DATE is the Eastern one, never the UTC one: at 19:30 Eastern the UTC date is
already tomorrow, and a Friday evening would read as a Saturday (CLAUDE.md section 1).

**Unknown is ``None``.** A naive stamp, a stamp that is not a ``datetime``, a year the calendar
cannot answer: ``None``, which the recorder writes as NULL. Never ``session`` and never ``closed``
by default. The function never raises: a failure to say what part of the day it was must not stop
the history row being recorded.

The instant to ask about is the one the bot RECEIVED the book (``ChainSnapshot.ingest_ts``), not
the vendor's stamp: a book read at 21:15 Eastern carries a vendor stamp of 16:00:00, and it is the
reading, not the last trade, that describes what the book holds.
"""

from __future__ import annotations

import datetime as dt
import logging
from functools import lru_cache

import pandas as pd
import pandas_market_calendars as mcal

from tbot.market_calendar import ET

log = logging.getLogger(__name__)

PRE = "pre"
SESSION = "session"
POST = "post"
CLOSED = "closed"

PHASES: tuple[str, ...] = (PRE, SESSION, POST, CLOSED)
"""Every word :func:`session_phase` can return, besides ``None`` for unknown."""

_CAL_NAME = "NYSE"
_warned: set[str] = set()


@lru_cache(maxsize=4)
def _extended_schedule(year: int) -> pd.DataFrame:
    """One year of the calendar with its extended-hours columns: pre, market_open,
    market_close, post. Cached: building it costs about 25 ms and a cycle asks three times."""
    cal = mcal.get_calendar(_CAL_NAME)
    return cal.schedule(start_date=f"{year}-01-01", end_date=f"{year}-12-31",
                        start="pre", end="post")


def _bounds(day: dt.date) -> tuple[dt.datetime, dt.datetime, dt.datetime, dt.datetime] | None:
    """``(pre, open, close, post)`` as aware datetimes for the trading day ``day``, or ``None``
    when the exchange is closed that day."""
    schedule = _extended_schedule(day.year)
    key = pd.Timestamp(day)
    if key not in schedule.index:
        return None
    row = schedule.loc[key]
    return (row["pre"].to_pydatetime(), row["market_open"].to_pydatetime(),
            row["market_close"].to_pydatetime(), row["post"].to_pydatetime())


def session_phase(ts: object) -> str | None:
    """The part of the exchange's day ``ts`` falls in, or ``None`` when that cannot be said.

    ``ts`` must be a timezone-aware ``datetime``; anything else is unknown (``None``), never a
    guess at a zone. The boundaries are half-open: the open belongs to ``session`` and the
    close to ``post``, as ``market_calendar.Session.contains`` has it.
    """
    if not isinstance(ts, dt.datetime) or ts.tzinfo is None or ts.utcoffset() is None:
        return None
    try:
        local = ts.astimezone(ET)
        bounds = _bounds(local.date())
    except Exception as exc:        # never reaches the recorder: unknown, said once
        key = type(exc).__name__
        if key not in _warned:
            _warned.add(key)
            log.warning("session_phase: the exchange calendar could not answer for %s "
                        "(%s: %s); the phase is recorded as unknown", ts, key, exc)
        return None
    if bounds is None:
        return CLOSED
    pre, open_, close, post = bounds
    if open_ <= ts < close:
        return SESSION
    if pre <= ts < open_:
        return PRE
    if close <= ts < post:
        return POST
    return CLOSED
