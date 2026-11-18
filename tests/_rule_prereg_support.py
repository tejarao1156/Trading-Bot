"""Fixtures for the pre-registration tests (LEARNING-LOOP T2.3): a synthetic session frame.

No random-number generator and no clock: a session's volatility is a function of its date alone
(a SHA-256), so every test sees the same frame. The sessions are the weekdays of the window, which
is enough for a draw that only reads the frame's own order; the tape reader's tests use the real
exchange calendar.
"""
from __future__ import annotations

import datetime as dt
import hashlib
from collections.abc import Callable, Mapping

from tbot.shadow_learning.rules.research import prereg

FIRST = dt.date(2023, 4, 3)
LAST = dt.date(2026, 8, 31)
NOW = dt.datetime(2026, 11, 18, 3, 0, tzinfo=dt.UTC)


def weekdays(first: dt.date = FIRST, last: dt.date = LAST) -> list[dt.date]:
    out, day = [], first
    while day <= last:
        if day.weekday() < 5:
            out.append(day)
        day += dt.timedelta(days=1)
    return out


def rv_of(day: dt.date) -> float:
    """A volatility in [0.25, 1.00) that depends on the date only."""
    digest = hashlib.sha256(f"rv|{day.isoformat()}".encode()).digest()
    return 0.25 + 0.75 * (int.from_bytes(digest[:4], "big") / 2**32)


def frame(first: dt.date = FIRST, last: dt.date = LAST, *,
          excluded: Mapping[dt.date, str] | None = None,
          vol: Callable[[dt.date], float | None] = rv_of) -> list[prereg.FrameSession]:
    """Every weekday of the window as a frame session; ``excluded`` days carry their reason."""
    skip = dict(excluded or {})
    return [prereg.FrameSession(day, vol(day), skip.get(day)) for day in weekdays(first, last)]
