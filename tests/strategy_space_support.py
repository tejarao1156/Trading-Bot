"""Synthetic bars for the strategy-space tests. Support module; not a test file.

Everything here is deterministic (no clock, no randomness beyond a fixed-seed generator)
and uses the repository's exchange calendar for sessions, so the fixtures cannot disagree
with the code under test about holidays or early closes.

* `session_days(n, end)` the last `n` trading dates up to `end`.
* `minute_bars(day, closes)` the 1-minute `types.Bar` list of one regular session.
* `daily_bar(day, close)` one completed daily `types.Bar`.
* `path(n, ...)` a seeded wave-plus-shock close path used to make every signal fire.
* `barset_as_of(bars, t)` the bars a live cycle would hold at `t`: closed ones only.
* `drop(series, *indexes)` the series without the bars at those positions: a hole.
"""

from __future__ import annotations

import datetime as dt
import math
import random
from collections.abc import Mapping, Sequence
from functools import lru_cache

from tbot.market_calendar import ET, session_for
from tbot.shadow_learning.strategy_space.types import Bar

__all__ = [
    "ET",
    "barset_as_of",
    "daily_bar",
    "daily_bars",
    "daily_fixture",
    "drop",
    "intraday_fixture",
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


def drop(series: Sequence[Bar], *indexes: int) -> list[Bar]:
    """`series` without the bars at `indexes` (negative positions count from the end)."""
    gone = {i % len(series) for i in indexes}
    return [b for i, b in enumerate(series) if i not in gone]


NOW_EOD = dt.datetime(2026, 10, 30, 20, 0, tzinfo=ET)


@lru_cache(maxsize=2)
def daily_fixture(n: int = 1800) -> dict[str, list[Bar]]:
    """`n` completed daily sessions of a seeded wave-plus-shock path, with weekly bars.

    Three waves (periods 520, 170 and 55 sessions) and 1.2% shocks make every daily spec
    fire on both sides several times: the slow averages cross at least three times each way.
    """
    from tbot.shadow_learning.strategy_space.bars import weekly_from_daily

    days = session_days(n)
    closes = path(n, base=200.0, waves=((0.25, 520.0), (0.12, 170.0), (0.05, 55.0)),
                  shock=0.012, seed=11)
    daily = daily_bars(days, closes)
    return {"1d": daily, "1w": weekly_from_daily(daily, now=NOW_EOD)}


@lru_cache(maxsize=4)
def intraday_fixture(seed: int = 5, sessions: int = 40, history: int = 120,
                     ) -> dict[str, list[Bar]]:
    """1m/5m/15m/30m/60m bars for `sessions` sessions, daily bars for `history` before them.

    The minute path is four waves (periods 3000, 240, 61 and 17 minutes) plus noise, so the
    1-minute EMAs, the 5- and 15-minute RSIs, the hourly SMAs and the 30-minute levels all
    cross both ways several times; the daily history rises into the window so the first
    minute sessions open above their SMA50, and the slow wave takes it below later on.
    """
    from tbot.shadow_learning.strategy_space.bars import (
        aggregate,
        daily_from_minutes,
        weekly_from_daily,
    )

    days = session_days(history + sessions)
    hist_days, win_days = days[:history], days[history:]
    hist_closes = path(history, base=300.0, waves=((0.12, 4.0 * history),), shock=0.004,
                       seed=seed)
    daily = daily_bars(hist_days, hist_closes)
    rng = random.Random(seed)
    level = hist_closes[-1]
    minutes: list[Bar] = []
    t = 0
    for day in win_days:
        s = session_for(day)
        assert s is not None
        closes = []
        for _ in range(s.minutes):
            drift = -0.0005 * (t / 390.0)
            wave = (0.04 * math.sin(2 * math.pi * t / 3000.0)
                    + 0.012 * math.sin(2 * math.pi * t / 240.0)
                    + 0.006 * math.sin(2 * math.pi * t / 61.0)
                    + 0.0025 * math.sin(2 * math.pi * t / 17.0))
            closes.append(level * (1.0 + drift + wave + rng.gauss(0.0, 0.0004)))
            t += 1
        minutes += minute_bars(day, closes)
    daily += daily_from_minutes(minutes, now=NOW_EOD)
    bars: dict[str, list[Bar]] = {"1m": minutes, "1d": daily,
                                  "1w": weekly_from_daily(daily, now=NOW_EOD)}
    for n in (5, 15, 30, 60):
        bars[f"{n}m"] = aggregate(minutes, n, now=NOW_EOD)
    return bars
