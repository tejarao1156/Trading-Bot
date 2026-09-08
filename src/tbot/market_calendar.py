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
    "can_submit_order",
    "expected_bar_count",
    "is_trading_day",
    "regular_bars_between",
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
