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

from tbot.market_calendar import ET

__all__ = ["EXPIRY_HOUR_ET", "expiry_moment", "market_date", "years_to_expiry"]

# US equity options cease trading at 16:00 Eastern on the expiration date.
EXPIRY_HOUR_ET = 16

_YEAR_SECONDS = 365.0 * 24.0 * 3600.0
_MIN_SECONDS = 3600.0          # one hour: a division guard, not a model choice


def market_date(ts: dt.datetime) -> dt.date:
    """The market's date for a timestamp.

    Always Eastern. Never the UTC date, which is a different day for several
    hours every evening.
    """
    if ts.tzinfo is None:
        raise ValueError("timestamp must be timezone-aware")
    return ts.astimezone(ET).date()


def expiry_moment(expiry: dt.date) -> dt.datetime:
    """The instant an option stops trading: 16:00 Eastern on its expiry date."""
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
