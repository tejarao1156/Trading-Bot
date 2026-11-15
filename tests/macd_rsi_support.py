"""Synthetic Webull-shaped one-minute tapes whose five-minute bars land a MACD/RSI signal where a test
wants it. Support for the MACD/RSI tests; not a test file.

``one_minute(sessions)`` turns a list of ``(day, five_minute_closes)`` into the FINAL one-minute bars a
book would serve: for the bucket that ends at close ``c`` the five minutes walk in a straight line from
the previous bucket's close to ``c`` (so the first minute opens where the last bucket closed and the
overnight gap is exactly zero), with a small high/low wiggle so ADX has a range to measure.

``signal_tape(side)`` searches a small deterministic family of price paths for one on which the
repository's own indicators say the operator's CALL (or PUT) rule holds on a bar inside the signal
window, with ADX above the flat line, and returns the sessions plus where it fires. It is searched, not
assumed, and then re-checked through the module under test by the callers.
"""

from __future__ import annotations

import dataclasses
import datetime as dt
import math
from dataclasses import dataclass
from functools import lru_cache

from tbot.compute.indicators import macd, rsi
from tbot.data.bars import Bar
from tbot.market_calendar import ET, session_for
from tbot.shadow_learning.compute.macd_rsi import adx

WARM_SESSIONS = (dt.date(2026, 10, 13), dt.date(2026, 10, 14), dt.date(2026, 10, 15))
SIGNAL_DAY = dt.date(2026, 10, 16)
BARS_PER_SESSION = 78


def bucket_close(day: dt.date, k: int) -> dt.datetime:
    """When the ``k``-th five-minute bucket (0-based) of ``day`` closes, Eastern."""
    session = session_for(day)
    assert session is not None
    return session.open.astimezone(ET) + dt.timedelta(minutes=5 * (k + 1))


def one_minute(sessions: list[tuple[dt.date, list[float]]], *, start_price: float | None = None,
               wiggle: float = 0.0006, utc: bool = False) -> list[Bar]:
    """Final one-minute bars for ``sessions`` (oldest first); ``utc`` re-stamps them in UTC."""
    bars: list[Bar] = []
    prev = sessions[0][1][0] if start_price is None else start_price
    for day, closes in sessions:
        session = session_for(day)
        assert session is not None
        open_at = session.open.astimezone(ET)
        for k, target in enumerate(closes):
            for i in range(5):
                a = prev + (target - prev) * i / 5.0
                b = prev + (target - prev) * (i + 1) / 5.0
                ts = open_at + dt.timedelta(minutes=5 * k + i)
                pad = max(a, b) * wiggle
                bars.append(Bar(ts=ts.astimezone(dt.UTC) if utc else ts, open=a,
                                high=max(a, b) + pad, low=min(a, b) - pad, close=b,
                                volume=100_000.0))
            prev = target
    return bars


def served_at(bars: list[Bar], now: dt.datetime) -> list[Bar]:
    """What the book serves at ``now``: a minute is final 5 s after it ends (the book's grace)."""
    cut = now - dt.timedelta(seconds=65)
    return [b for b in bars if b.ts <= cut]


def _warm_closes(n: int, base: float = 400.0) -> list[float]:
    return [base + 3.0 * math.sin(i / 7.0) + 0.4 * math.sin(i / 2.3) for i in range(n)]


@dataclass(frozen=True)
class Tape:
    sessions: list[tuple[dt.date, list[float]]]
    """Warm-up sessions, then the signal day truncated AFTER the bar the rule fires on."""
    fires_at: int
    """Index (0-based) of the five-minute bar of ``SIGNAL_DAY`` on which the rule fires."""
    adx_at_signal: float
    rsi_at_signal: float
    hist: tuple[float, float, float]
    full_today: tuple[float, ...] = ()
    """The signal day's closes for the WHOLE session (the bars after ``fires_at`` are what the path
    did next), so a test can serve the bar before, the bar itself and the bar after."""


def _scan(closes: list[float], first_idx: int, side: str) -> tuple[int, float, float, tuple] | None:
    r = rsi(closes, 14)
    h = macd(closes).histogram
    highs = [c * 1.0006 for c in closes]
    lows = [c * 0.9994 for c in closes]
    a = adx(highs, lows, closes, 14)
    for j in range(first_idx, len(closes)):
        if None in (r[j], h[j], h[j - 1], h[j - 2], a[j]):
            continue
        if side == "call":
            ok = r[j] <= 30 and h[j] < 0 and h[j] > h[j - 1] and h[j - 1] <= h[j - 2]
        else:
            ok = r[j] >= 70 and h[j] > 0 and h[j] < h[j - 1] and h[j - 1] >= h[j - 2]
        if ok and a[j] >= 30:
            return j, a[j], r[j], (h[j], h[j - 1], h[j - 2])
    return None


@lru_cache(maxsize=4)
def signal_tape(side: str = "call") -> Tape:
    """A tape on which the CALL (or PUT) rule fires inside the 09:35 to 15:00 window of ``SIGNAL_DAY``."""
    warm = _warm_closes(BARS_PER_SESSION * len(WARM_SESSIONS))
    for slope in (0.35, 0.5, 0.7, 1.0, 1.4):
        for flat in range(8, 30, 3):
            for decline in range(14, 44, 2):
                today: list[float] = [warm[-1]] * 1
                price = warm[-1]
                today = []
                for _ in range(flat):
                    price += 0.2 * math.sin(len(today))
                    today.append(price)
                for _ in range(decline):
                    price -= slope
                    today.append(price)
                for t in range(10):
                    price -= slope * max(0.0, 1.0 - t / 5.0) * 0.6
                    price += 0.15 * (1 if t > 5 else 0)
                    today.append(price)
                today = (today + [price] * BARS_PER_SESSION)[:BARS_PER_SESSION]
                series = warm + today
                found = _scan(series, len(warm) + 4, "call")
                if found is None:
                    continue
                j, a_val, r_val, hist = found
                idx = j - len(warm)
                if not 4 <= idx <= 64:
                    continue
                if side == "put":
                    pivot = 2.0 * warm[0]
                    series = [pivot - c for c in series]
                    warm_s, today_s = series[:len(warm)], series[len(warm):]
                    sessions = [(d, warm_s[i * BARS_PER_SESSION:(i + 1) * BARS_PER_SESSION])
                                for i, d in enumerate(WARM_SESSIONS)]
                    sessions.append((SIGNAL_DAY, today_s[:idx + 1]))
                    return Tape(sessions, idx, a_val, 100.0 - r_val, tuple(-x for x in hist),
                                tuple(today_s))
                sessions = [(d, warm[i * BARS_PER_SESSION:(i + 1) * BARS_PER_SESSION])
                            for i, d in enumerate(WARM_SESSIONS)]
                sessions.append((SIGNAL_DAY, today[:idx + 1]))
                return Tape(sessions, idx, a_val, r_val, hist, tuple(today))
    raise AssertionError("no synthetic path produced a MACD/RSI signal; the search family is wrong")


def tape_through(tape: Tape, k: int) -> list[tuple[dt.date, list[float]]]:
    """The tape's sessions with the signal day served through bar index ``k`` (0-based)."""
    *warm, (day, _today) = tape.sessions
    return [*warm, (day, list(tape.full_today[:k + 1]))]


def now_after_close(day: dt.date, k: int, seconds: float = 30.0) -> dt.datetime:
    """The cycle clock ``seconds`` after the ``k``-th bar of ``day`` closed."""
    return bucket_close(day, k) + dt.timedelta(seconds=seconds)


def retarget(tape: Tape, days: list[dt.date]) -> Tape:
    """The same price path on other trading days (warm-up days first, the signal day last)."""
    sessions = [(d, closes) for d, (_old, closes) in zip(days, tape.sessions, strict=True)]
    return dataclasses.replace(tape, sessions=sessions)
