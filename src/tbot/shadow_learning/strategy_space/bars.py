"""Closed bars for the strategy space (docs/strategy-space.md sections 2 and 13).

The bot's own bars are 1-minute and carry the bar's OPEN stamp. A signal needs 5-, 15-,
30- and 60-minute, daily and weekly bars, and it may read a bar only after the bar has
closed. This module builds them, and it is deliberately severe:

* **A bucket is returned only when every one of its minutes is present and closed.** A
  missing minute drops the bucket. It is never filled, interpolated or carried forward:
  a bar made of 14 minutes is a different bar, and a signal read off it is a guess.
* **Buckets are anchored at 09:30 Eastern**, regular session only. A 15-minute bar is
  09:30-09:45, never 09:00-09:15 or 09:45-10:00 counted from some other origin. The last
  bucket of a session ends at the close, so the 60-minute grid has a 30-minute tail
  (15:30-16:00) and an early-close session (13:00) ends its last bucket at 13:00.
* **Sessions and early closes come from the exchange calendar** (`tbot.market_calendar`),
  never from a list written here.
* **A daily bar exists only for a completed session** with every minute present, and a
  weekly bar only for a completed Monday-Friday week with every session of that week
  present. A holiday-short week is still a week; a week with a hole in it is no week.
* **A daily bar from outside must carry its own session's open and close** (the exchange
  calendar's). The session of a bar is the Eastern date of its start, so a vendor row
  stamped at 00:00 UTC would be dated one session early and the Monday row lost. A row that
  is not stamped so is dropped, never re-dated by a guess; the hole it leaves is visible
  downstream (`signals` refuses a window that spans a missing session).
* **A bar is dropped unless its prices are prices** (`price_ok`): finite, above zero, not
  above the sentinel ceiling, low not above high. A zero divides, and a vendor's "undefined
  price" (9.2e9 once scaled to dollars) is read as real and fabricates a cross.
* **Every timestamp is timezone-aware and a naive one is an error.** Output is stamped in
  Eastern, so a bar's end time has one spelling and `signal_key` (which embeds it) is the
  same string before and after a restart.

`tbot.data.bar_aggregate` is not used: it supports 3, 5 and 10 minutes only and its
imports are pinned by a test.
"""

from __future__ import annotations

import dataclasses
import datetime as dt
import math
from collections.abc import Iterable, Sequence
from functools import lru_cache

from tbot.compute.timeto import market_date
from tbot.data.bars import Bar as BotBar
from tbot.data.bars import BarSeries
from tbot.market_calendar import ET, Session, session_for
from tbot.shadow_learning.strategy_space.types import Bar, BarSet

__all__ = [
    "BUCKET_MINUTES",
    "SENTINEL_CEILING_DOLLARS",
    "aggregate",
    "build_barset",
    "daily_from_minutes",
    "from_bot_bars",
    "price_ok",
    "weekly_from_daily",
]

BUCKET_MINUTES: tuple[int, ...] = (5, 15, 30, 60)
_ONE_MINUTE = dt.timedelta(minutes=1)

SENTINEL_CEILING_DOLLARS = 1e6
"""A price above this is a vendor's sentinel (an "undefined price" such as 9223372036854775807,
9.2e9 once scaled to dollars), not a trade. The backtest's tape reader draws the same line
(`backtest.SENTINEL_CEILING_DOLLARS`, group G2): the backtest and the live path must agree on
what a price is, so a test pins this value."""


def _aware(ts: dt.datetime, what: str) -> dt.datetime:
    """A naive timestamp is an error, never a default-to-UTC (CLAUDE.md section 1)."""
    if ts.tzinfo is None:
        raise ValueError(f"{what} must be timezone-aware")
    return ts


@lru_cache(maxsize=8192)
def _session(day: dt.date) -> Session | None:
    return session_for(day)


def price_ok(open_: float, high: float, low: float, close: float) -> bool:
    """Whether a candle carries prices that can be read as prices. The one rule.

    All four are finite, all are above zero, none is above `SENTINEL_CEILING_DOLLARS`, and
    the low is not above the high. A bar that fails does not exist: it is dropped, never
    repaired, never carried. Finite is not enough. A zero print reached a division in three
    signals (`ZeroDivisionError` out of `evaluate` and `history_fires`), and one 9.2e9
    sentinel close was read as a real price and fabricated an EMA cross that never happened.
    """
    # One chain per price, no separate test for "finite": a NaN fails every comparison and
    # an infinity fails the ceiling. This runs on every bar of every history, so it is plain.
    ceiling = SENTINEL_CEILING_DOLLARS
    return (0 < open_ <= ceiling and 0 < high <= ceiling and 0 < low <= ceiling
            and 0 < close <= ceiling and low <= high)


def from_bot_bars(minutes: Iterable[BotBar] | BarSeries | None) -> list[Bar]:
    """Adapt `tbot.data.bars.Bar` (its `ts` is the bar's OPEN stamp) to `types.Bar`.

    `start` is `ts` and `end` is `ts` plus one minute, so a bar stamped 09:30 closes at
    09:31. Reading the open stamp as the close shifted every bar one minute early and let
    a signal see a minute that had not finished. Both times are stamped in Eastern.

    Takes what `BarStage.trading_series("1m", at)` returns: a `BarSeries`, or `None` when
    the feed has no usable series (read as no bars, never as an error and never as a guess).
    A `BarSeries` must be a ONE-MINUTE series (`ValueError` otherwise): every bar is read as
    one minute long, so a 5-minute bar stamped 09:30 would be called closed at 09:31, four
    minutes of look-ahead. A plain iterable of bot bars carries no interval to check; the
    caller vouches that it is one-minute.
    """
    if minutes is None:
        return []
    if isinstance(minutes, BarSeries) and minutes.interval_s() != 60.0:
        raise ValueError(f"from_bot_bars reads 1-minute bars; this series is "
                         f"{minutes.interval!r}")
    out: list[Bar] = []
    for m in (minutes.bars if isinstance(minutes, BarSeries) else minutes):
        start = _aware(m.ts, "bar timestamp").astimezone(ET)
        out.append(Bar(
            start=start, end=start + _ONE_MINUTE,
            open=m.open, high=m.high, low=m.low, close=m.close,
            volume=m.volume if m.volume is not None and math.isfinite(m.volume) else None))
    return out


def _closed_minutes(minutes: Iterable[Bar], now: dt.datetime) -> dict[dt.datetime, Bar]:
    """Closed, well-formed 1-minute bars keyed by their start instant (UTC).

    A bar whose end is after `now` is still forming and is dropped. A bar that is not
    exactly one minute long, or whose prices are not prices (`price_ok`), is dropped too:
    its bucket then has a missing minute and is dropped rather than patched.
    """
    out: dict[dt.datetime, Bar] = {}
    for m in minutes:
        _aware(m.start, "bar start")
        _aware(m.end, "bar end")
        if m.end > now or (m.end - m.start) != _ONE_MINUTE:
            continue
        if not price_ok(m.open, m.high, m.low, m.close):
            continue
        out[m.start.astimezone(dt.UTC)] = m
    return out


def _merge(group: Sequence[Bar], start: dt.datetime, end: dt.datetime) -> Bar:
    volumes = [g.volume for g in group]
    volume = None if any(v is None for v in volumes) else float(sum(volumes))  # type: ignore[arg-type]
    return Bar(
        start=start.astimezone(ET), end=end.astimezone(ET),
        open=group[0].open, high=max(g.high for g in group),
        low=min(g.low for g in group), close=group[-1].close, volume=volume)


def _days_of(bars: Iterable[Bar]) -> list[dt.date]:
    return sorted({b.start.astimezone(ET).date() for b in bars})


def aggregate(minutes: Sequence[Bar], minutes_per_bar: int, *, now: dt.datetime) -> list[Bar]:
    """5-, 15-, 30- or 60-minute bars from closed 1-minute bars, oldest first.

    Anchored at 09:30 Eastern, regular session only. A bucket is returned only when all of
    its minutes are present and closed at `now`; the last bucket of a session ends at the
    close (so on an early-close day it ends at 13:00).
    """
    _aware(now, "now")
    if minutes_per_bar not in BUCKET_MINUTES:
        raise ValueError(f"minutes_per_bar must be one of {BUCKET_MINUTES}, got {minutes_per_bar}")
    by_start = _closed_minutes(minutes, now)
    out: list[Bar] = []
    for day in _days_of(by_start.values()):
        s = _session(day)
        if s is None:
            continue
        open_utc = s.open.astimezone(dt.UTC)
        total = s.minutes
        for k in range(0, total, minutes_per_bar):
            span = min(minutes_per_bar, total - k)
            group = [by_start.get(open_utc + (k + i) * _ONE_MINUTE) for i in range(span)]
            if any(g is None for g in group):
                continue
            start = s.open + k * _ONE_MINUTE
            out.append(_merge(group, start, start + span * _ONE_MINUTE))  # type: ignore[arg-type]
    return out


def daily_from_minutes(minutes: Sequence[Bar], *, now: dt.datetime) -> list[Bar]:
    """Daily bars of COMPLETED regular sessions, built from closed 1-minute bars.

    A session still in progress has no daily bar: today's bar does not exist until the
    bell. A completed session with any minute missing has none either.
    """
    _aware(now, "now")
    by_start = _closed_minutes(minutes, now)
    out: list[Bar] = []
    for day in _days_of(by_start.values()):
        s = _session(day)
        if s is None:
            continue
        # All of the session's minutes must be present AND closed, so the last one has
        # ended: a session still in progress can never pass.
        open_utc = s.open.astimezone(dt.UTC)
        group = [by_start.get(open_utc + i * _ONE_MINUTE) for i in range(s.minutes)]
        if any(g is None for g in group):
            continue
        out.append(_merge(group, s.open, s.close))  # type: ignore[arg-type]
    return out


def _completed_daily(daily: Iterable[Bar], now: dt.datetime) -> dict[dt.date, Bar]:
    """Daily bars of sessions that are over at `now`, keyed by Eastern session date.

    A bar is kept only when it is stamped with its own session's open and close (the
    calendar's), the session is over by the calendar, and its prices are prices. The date of
    a bar is the Eastern date of its start, so a stamp that is not the session's would be
    dated to a different session; such a row is dropped and the missing session shows.
    """
    out: dict[dt.date, Bar] = {}
    for b in sorted(daily, key=lambda x: x.start):
        _aware(b.start, "daily bar start")
        _aware(b.end, "daily bar end")
        day = b.start.astimezone(ET).date()
        s = _session(day)
        if s is None or b.start != s.open or b.end != s.close or now < s.close:
            continue
        if not price_ok(b.open, b.high, b.low, b.close):
            continue
        out[day] = dataclasses.replace(b, start=b.start.astimezone(ET), end=b.end.astimezone(ET))
    return out


def weekly_from_daily(daily: Sequence[Bar], *, now: dt.datetime) -> list[Bar]:
    """Weekly bars of completed Monday-Friday weeks, oldest first.

    A week is complete when its last session (from the calendar) has closed and the daily
    bar of EVERY session in the week is present. A holiday-short week (Labor Day Monday,
    Good Friday) is still a week; a week with a missing session is dropped, not patched.
    """
    _aware(now, "now")
    by_day = _completed_daily(daily, now)
    mondays = sorted({d - dt.timedelta(days=d.weekday()) for d in by_day})
    out: list[Bar] = []
    for monday in mondays:
        sessions = [d for d in (monday + dt.timedelta(days=i) for i in range(5))
                    if _session(d) is not None]
        if not sessions or any(d not in by_day for d in sessions):
            continue
        week = [by_day[d] for d in sessions]
        out.append(_merge(week, week[0].start, week[-1].end))
    return out


def _regular(m: Bar) -> bool:
    s = _session(m.start.astimezone(ET).date())
    return s is not None and s.open <= m.start and m.end <= s.close


def build_barset(minutes: Sequence[Bar], daily: Sequence[Bar], *, now: dt.datetime,
                 stale: str | None = None) -> BarSet:
    """Every timeframe the signals read, as known at `now`; only closed bars appear.

    `minutes` are `types.Bar` 1-minute bars (see `from_bot_bars`); `daily` are completed
    daily bars from one source. A daily bar of a session that has not ended is dropped
    here even if the caller passed it. `stale` is the caller's reason the bars cannot be
    trusted now (None when they can); `signals.evaluate` refuses every side on it.

    **A daily bar must be stamped with its own session's open and close** (the calendar's:
    `session_for(day).open` and `.close`). The session a bar belongs to is the Eastern date
    of its `start`, so a vendor row stamped at UTC midnight would be dated the day before.
    A row that is not stamped so is DROPPED (never re-dated by a guess): the daily series
    then has a missing session, which `signals` refuses to read across. The adapter that
    builds `daily` from a vendor's rows owns the stamping.
    """
    _aware(now, "now")
    one = sorted((m for m in _closed_minutes(minutes, now).values() if _regular(m)),
                 key=lambda b: b.start)
    done = sorted(_completed_daily(daily, now).values(), key=lambda b: b.start)
    bars: dict[str, Sequence[Bar]] = {
        "1m": [dataclasses.replace(m, start=m.start.astimezone(ET), end=m.end.astimezone(ET))
               for m in one],
        "5m": aggregate(one, 5, now=now),
        "15m": aggregate(one, 15, now=now),
        "30m": aggregate(one, 30, now=now),
        "60m": aggregate(one, 60, now=now),
        "1d": done,
        "1w": weekly_from_daily(done, now=now),
    }
    return BarSet(as_of=now, market_date=market_date(now), bars=bars, stale=stale)
