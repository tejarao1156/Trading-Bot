"""Shared fixtures for the MACD/RSI watcher tests: a local FAKE of the core's entry point, a fake
Webull reader that records every request, and a minute-bar builder.

The core (``tbot.shadow_learning.compute.macd_rsi``) is built by another hand and is not in this tree's base. The
watcher reaches it only through ``tbot.shadow_learning.compute.macd_rsi_watch.core`` and the names this fake
mirrors (``evaluate_bars``, ``exit_reading``, ``read_five``, ``closed_five_minute_bars``,
``window_bounds``, ``profile_from_config``), so a test hands the watcher this fake and the same
test can later be run against the real module.
"""
from __future__ import annotations

import datetime as dt
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from tbot.data.bar_aggregate import aggregate_bars
from tbot.data.bars import Bar, BarSeries
from tbot.market_calendar import ET, session_for

# A real session day with three real sessions before it (Mon 19, Fri 16, Thu 15, Wed 14 Oct 2026).
MON = dt.date(2026, 10, 19)
PREV = [dt.date(2026, 10, 14), dt.date(2026, 10, 15), dt.date(2026, 10, 16)]


def et(day: dt.date, h: int, m: int, s: int = 0) -> dt.datetime:
    return dt.datetime(day.year, day.month, day.day, h, m, s, tzinfo=ET)


def minutes(day: dt.date, start: tuple[int, int], end: tuple[int, int],
            price: Callable[[dt.datetime], float], *, spread: float = 0.05,
            opens: dict[dt.datetime, float] | None = None) -> list[Bar]:
    """One-minute bars stamped from ``start`` up to (not including) ``end`` Eastern.

    ``price(ts)`` is the CLOSE; the open is the previous minute's close (or the close itself for
    the first), unless ``opens`` names a different open for that minute (a gap).
    """
    out: list[Bar] = []
    ts = et(day, *start)
    stop = et(day, *end)
    prev: float | None = None
    while ts < stop:
        close = price(ts)
        open_ = close if prev is None else prev
        if opens and ts in opens:
            open_ = opens[ts]
        out.append(Bar(ts, open_, max(open_, close) + spread, min(open_, close) - spread,
                       close, 1000.0))
        prev = close
        ts += dt.timedelta(minutes=1)
    return out


def full_session(day: dt.date, price: Callable[[dt.datetime], float], *,
                 opens: dict[dt.datetime, float] | None = None) -> list[Bar]:
    s = session_for(day)
    assert s is not None
    return minutes(day, (9, 30), (s.close.hour, s.close.minute), price, opens=opens)


def history(price: Callable[[dt.datetime], float]) -> list[Bar]:
    """Three full previous sessions."""
    out: list[Bar] = []
    for d in PREV:
        out += full_session(d, price)
    return out


# ----------------------------------------------------------------------- the fake core
@dataclass(frozen=True)
class FProfile:
    symbol: str
    rsi_low: float = 30.0
    rsi_high: float = 70.0
    rsi_exit: float = 50.0
    adx_flat: float = 20.0
    window_start_min: float = 20.0
    window_end_min: float = 330.0
    take_profit_dollars: float = 30.0
    max_fires_per_day: int = 4


@dataclass(frozen=True)
class FReading:
    state: str = "ok"
    why: str = ""
    bar_ts: dt.datetime | None = None
    closes_at: dt.datetime | None = None
    age_s: float | None = None
    n_bars: int = 0
    holes: int = 0
    close: float | None = None
    rsi: float | None = None
    rsi_prev: float | None = None
    macd: float | None = None
    signal: float | None = None
    hist: float | None = None
    hist_prev: float | None = None
    hist_prev2: float | None = None
    adx: float | None = None
    move_pct: float | None = None
    move_mult: float | None = None


@dataclass(frozen=True)
class FDecision:
    at: dt.datetime
    status: str
    reason: str
    reading: FReading
    side: str | None = None
    in_window: bool = False
    slot_ts: dt.datetime | None = None

    @property
    def is_signal(self) -> bool:
        return self.status == "signal"

    @property
    def signal_key(self) -> str | None:
        if self.side is None or self.reading.bar_ts is None:
            return None
        return f"{self.reading.bar_ts.astimezone(ET).isoformat()}|{self.side}"

    def record(self) -> dict:
        if self.slot_ts is None:
            return {}
        r = self.reading
        return {"bar_ts": self.slot_ts, "closes_at": self.slot_ts + dt.timedelta(minutes=5),
                "status": self.status, "side": self.side, "reason": self.reason,
                "n_bars": r.n_bars, "holes": r.holes, "rsi": r.rsi, "macd": r.macd,
                "signal": r.signal, "hist": r.hist, "hist_prev": r.hist_prev, "adx": r.adx,
                "close": r.close, "move_pct": r.move_pct, "move_mult": r.move_mult}


@dataclass(frozen=True)
class FExit:
    fired: bool | None
    why: str = "fake"


def slot_close(now: dt.datetime) -> dt.datetime | None:
    """The newest five-minute boundary at least 5 s behind ``now`` (the core's own rule)."""
    local = now.astimezone(ET)
    session = session_for(local.date())
    if session is None or not session.open <= local < session.close:
        return None
    slots = int((local - session.open - dt.timedelta(seconds=5)).total_seconds() // 300)
    return session.open + dt.timedelta(seconds=300 * slots) if slots >= 1 else None


class FakeCore:
    """The core's entry points, scripted. ``signals`` maps a slot's CLOSE to a side; the fake
    reports that signal on every cycle for the next five minutes (as the real rule does)."""

    def __init__(self, signals: dict[dt.datetime, str] | None = None,
                 exit_fires: Callable[..., bool | None] | None = None,
                 status_for_other: str = "no-signal") -> None:
        self.signals = dict(signals or {})
        self.exit_fires = exit_fires or (lambda *a, **k: False)
        self.other = status_for_other
        self.evaluations = 0
        self.exit_calls: list[dt.datetime] = []

    def profile_from_config(self, config, symbol):
        keys = {"rsi_low": "macd_rsi_rsi_low", "rsi_high": "macd_rsi_rsi_high",
                "rsi_exit": "macd_rsi_rsi_exit", "adx_flat": "macd_rsi_adx_flat",
                "window_start_min": "macd_rsi_first_signal_min",
                "window_end_min": "macd_rsi_last_signal_min",
                "take_profit_dollars": "macd_rsi_take_profit_dollars",
                "max_fires_per_day": "macd_rsi_max_fires_per_day"}
        values = {f: config[k] for f, k in keys.items() if k in config}
        return FProfile(symbol=symbol, **values)

    def closed_five_minute_bars(self, one_minute, now):
        agg = aggregate_bars(one_minute, 5, now=now, is_final=lambda _ts: True)
        return sorted(agg.bars, key=lambda b: b.ts)

    def read_five(self, five, now, profile):
        if not five:
            return FReading(state="no-bars", why="no closed five-minute bar")
        newest = five[-1]
        closes_at = newest.ts + dt.timedelta(minutes=5)
        base = dict(bar_ts=newest.ts, closes_at=closes_at,
                    age_s=(now - closes_at).total_seconds(), n_bars=len(five))
        if len(five) < 30:
            return FReading(state="warming", why=f"{len(five)} bars", **base)
        return FReading(state="ok", close=newest.close, rsi=47.3, rsi_prev=46.1, macd=0.12,
                        signal=0.10, hist=0.02, hist_prev=0.01, hist_prev2=0.0, adx=24.0,
                        **base)

    def window_bounds(self, session, profile):
        first = session.open + dt.timedelta(minutes=profile.window_start_min)
        last = min(session.open + dt.timedelta(minutes=profile.window_end_min), session.close)
        return first, last

    def evaluate_bars(self, one_minute, profile, now):
        self.evaluations += 1
        sc = slot_close(now)
        five = self.closed_five_minute_bars(one_minute, now)
        if sc is None:
            return FDecision(now, "out-of-window", "not in session", FReading(state="no-bars"))
        first, last = self.window_bounds(session_for(now.astimezone(ET).date()), profile)
        if not first <= sc <= last:
            return FDecision(now, "out-of-window", "outside the window",
                             self.read_five(five, now, profile))
        slot_ts = sc - dt.timedelta(minutes=5)
        reading = self.read_five(five, now, profile)
        if reading.closes_at != sc:
            return FDecision(now, "stale", "the slot bar was not served", reading,
                             in_window=True, slot_ts=slot_ts)
        if reading.state != "ok":
            return FDecision(now, reading.state, reading.why, reading, in_window=True,
                             slot_ts=slot_ts)
        side = self.signals.get(sc)
        if side is None:
            return FDecision(now, self.other, "no condition held", reading, in_window=True,
                             slot_ts=slot_ts)
        if (now - sc).total_seconds() > 300:
            return FDecision(now, "stale", "older than one bar", reading, side=side,
                             in_window=True, slot_ts=slot_ts)
        return FDecision(now, "signal", f"scripted {side}", reading, side=side,
                         in_window=True, slot_ts=slot_ts)

    def exit_reading(self, side, one_minute, *, opened_at, now, profile):
        self.exit_calls.append(now)
        return FExit(self.exit_fires(side, one_minute, opened_at, now))


# --------------------------------------------------------------------- the fake venue reader
class FakeQuotes:
    """What the watcher needs of ``WebullQuotes``: ``shadow_bars_fetch`` and the breaker reason.

    Serves every minute in ``bars[symbol]`` whose last second is not after ``now`` (a real feed
    never serves the future) and records each request. ``fail`` makes it answer ``None``.
    """

    def __init__(self, bars: dict[str, list[Bar]], *, delay: float | None = 0.0) -> None:
        self.bars = bars
        self.delay = delay
        self.calls: list[dict[str, Any]] = []
        self.fail = False
        self.breaker: str | None = None

    def shadow_bars_fetch(self, symbol, count=200, *, now, category="US_STOCK", sessions="RTH"):
        from tbot.data.webull_quotes import BarFetch

        self.calls.append({"symbol": symbol, "count": count, "now": now, "category": category,
                           "sessions": sessions})
        if self.fail:
            return None
        rows = [b for b in self.bars.get(symbol, []) if b.ts + dt.timedelta(minutes=1) <= now]
        if sessions == "RTH":
            opens: dict[dt.date, Any] = {}

            def regular(b: Bar) -> bool:
                day = b.ts.astimezone(ET).date()
                if day not in opens:
                    opens[day] = session_for(day)
                s = opens[day]
                return s is not None and s.open <= b.ts < s.close

            rows = [b for b in rows if regular(b)]
        rows = rows[-max(1, int(count)):]                  # the venue returns the last `count`
        series = BarSeries(symbol, "1m", rows) if rows else None
        return BarFetch(series=series, delay_minutes=self.delay, endpoint="fake.endpoint",
                        requested_at=now.astimezone(dt.UTC), count=count)

    def shadow_bars_breaker_reason(self):
        return self.breaker
