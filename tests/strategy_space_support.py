"""Synthetic bars for the strategy-space tests. Support module; not a test file.

Everything here is deterministic (no clock, no randomness beyond a fixed-seed generator)
and uses the repository's exchange calendar for sessions, so the fixtures cannot disagree
with the code under test about holidays or early closes.

* `session_days(n, end)` the last `n` trading dates up to `end`.
* `minute_bars(day, closes)` the 1-minute `types.Bar` list of one regular session.
* `daily_bar(day, close)` one completed daily `types.Bar`.
* `path(n, ...)` a seeded wave-plus-shock close path used to make every signal fire.
* `barset_as_of(bars, t)` the bars a live cycle would hold at `t`: closed ones only.
"""

from __future__ import annotations

import datetime as dt
import math
import random
from collections.abc import Mapping, Sequence
from functools import lru_cache

from tbot.market_calendar import ET, session_for
from tbot.strategy_space.types import Bar

__all__ = [
    "ET",
    "barset_as_of",
    "daily_bar",
    "daily_bars",
    "minute_bars",
    "path",
    "session_days",
]

ONE_MINUTE = dt.timedelta(minutes=1)


@lru_cache(maxsize=64)
def session_days(n: int, end: dt.date = dt.date(2026, 10, 30)) -> tuple[dt.date, ...]:
    """The last `n` trading dates up to and including `end`, oldest first."""
    days: list[dt.date] = []
    d = end
    while len(days) < n:
        if session_for(d) is not None:
            days.append(d)
        d -= dt.timedelta(days=1)
    return tuple(reversed(days))


def minute_bars(day: dt.date, closes: Sequence[float] | None = None, *, start: float = 100.0,
                skip: Sequence[int] = ()) -> list[Bar]:
    """The 1-minute bars of one regular session. `skip` lists minute indexes left out."""
    s = session_for(day)
    assert s is not None, f"{day} is not a session"
    n = s.minutes
    if closes is None:
        closes = [start + 0.01 * i for i in range(n)]
    assert len(closes) == n, (len(closes), n)
    out: list[Bar] = []
    prev = closes[0]
    for i in range(n):
        if i not in skip:
            o, c = prev, closes[i]
            at = s.open + i * ONE_MINUTE
            out.append(Bar(start=at, end=at + ONE_MINUTE, open=o, high=max(o, c) + 0.01,
                           low=min(o, c) - 0.01, close=c, volume=100.0 + i))
        prev = closes[i]
    return out


def daily_bar(day: dt.date, close: float, *, spread: float = 0.004,
              open_: float | None = None) -> Bar:
    """One completed daily bar: opens at `open_` (default the close), closes at `close`."""
    s = session_for(day)
    assert s is not None, f"{day} is not a session"
    o = close if open_ is None else open_
    return Bar(start=s.open, end=s.close, open=o, high=max(o, close) * (1 + spread),
               low=min(o, close) * (1 - spread), close=close, volume=1_000_000.0)


def daily_bars(days: Sequence[dt.date], closes: Sequence[float], *,
               spread: float = 0.004) -> list[Bar]:
    return [daily_bar(d, c, spread=spread) for d, c in zip(days, closes, strict=True)]


def path(n: int, *, base: float = 100.0, waves: Sequence[tuple[float, float]] = ((0.2, 120.0),),
         shock: float = 0.0, seed: int = 7) -> list[float]:
    """`n` closes: `base` times (1 + sum of sine waves) with seeded shocks.

    `waves` is a list of (amplitude as a fraction, period in bars). `shock` is the
    standard deviation of a per-bar normal shock, as a fraction. Always positive.
    """
    rng = random.Random(seed)
    out: list[float] = []
    for i in range(n):
        level = sum(a * math.sin(2 * math.pi * i / p) for a, p in waves)
        noise = rng.gauss(0.0, shock) if shock else 0.0
        out.append(base * (1.0 + level + noise))
    assert min(out) > 0
    return out


def barset_as_of(bars: Mapping[str, Sequence[Bar]], t: dt.datetime) -> dict[str, list[Bar]]:
    """What a live cycle at `t` holds: only bars whose end is at or before `t`."""
    return {tf: [b for b in series if b.end <= t] for tf, series in bars.items()}
