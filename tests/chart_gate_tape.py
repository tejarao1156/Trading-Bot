"""Synthetic five-minute tapes for the chart gate's tests, and an independent statement of its rule.

Two jobs, kept apart from the tests so every test file reads the same chart:

* **A tape** laid on the real session calendar (``session_for``), oldest bar first, ending at the
  last bar that had closed at a given clock. Every bar opens at the previous close, so the
  overnight step between sessions is zero and ``BarSeries.gap_adjusted`` is the identity: the
  closes a test names are the closes the gate reads. ``gapped`` puts a real overnight jump in.
* **``spec``**, the lead's rule as the brief states it, written out from the raw indicators and
  nothing else: (a) the MACD(12,26,9) histogram has the sign of the move and has not shrunk
  against the previous closed bar, (b) the last closed close is on the move's side of its 20-bar
  EMA, (c) RSI(14) is not exhausted (under 75 for up, over 25 for down). It never imports the
  gate, so a test that compares the two is comparing the code to the brief.
"""
from __future__ import annotations

import datetime as dt
import math

from tbot.compute.indicators import ema, macd, rsi
from tbot.data.bars import Bar, BarSeries
from tbot.market_calendar import ET, session_for

STEP = dt.timedelta(minutes=5)
NOW = dt.datetime(2026, 9, 8, 10, 5, 30, tzinfo=ET)
"""A Tuesday cycle clock. The newest bar that has closed opens 09:55 (it ended 10:00:00)."""

OPEN_ET = dt.datetime(2026, 9, 8, 9, 30, tzinfo=ET)


def slots(until: dt.datetime, n: int) -> list[dt.datetime]:
    """The ``n`` five-minute bar opens whose bars had closed at ``until``, oldest first."""
    out: list[dt.datetime] = []
    day = until.astimezone(ET).date()
    while len(out) < n:
        session = session_for(day)
        if session is not None:
            t = session.open
            todays = []
            while t + STEP <= session.close:
                if t + STEP <= until:
                    todays.append(t)
                t += STEP
            out = todays + out
        day -= dt.timedelta(days=1)
    return out[-n:]


def tape(closes: list[float], until: dt.datetime = NOW, *, interval: str = "5m",
         gapped: float = 0.0) -> BarSeries:
    """A five-minute series whose bars carry ``closes``, the newest having closed by ``until``.

    ``gapped`` adds an overnight jump of that many dollars at every session boundary, applied to
    the OPEN of the day's first bar only (a real gap): the closes are exactly the ones given.
    """
    opens = slots(until, len(closes))
    bars: list[Bar] = []
    prev = closes[0]
    for i, (ts, c) in enumerate(zip(opens, closes, strict=True)):
        new_day = i > 0 and ts.date() != opens[i - 1].date()
        o = prev + (gapped if new_day else 0.0)
        bars.append(Bar(ts=ts, open=o, high=max(o, c) + 0.05, low=min(o, c) - 0.05,
                        close=c, volume=100_000.0))
        prev = c
    return BarSeries("TSLA", interval, bars)


def wave(n: int, *, period: float = 57.0, amp: float = 2.0, drift: float = 0.0,
         phase: float = 0.0, base: float = 360.0) -> list[float]:
    return [base + drift * i + amp * math.sin(2 * math.pi * i / period + phase)
            for i in range(n)]


def spec(closes: list[float], direction: str, *, ema_period: int = 20,
         ceiling: float = 75.0, floor: float = 25.0):
    """``(failed terms, (hist, hist_prev, ema, rsi))`` straight from the brief, or ``None`` when
    a number is not there to be read."""
    hist = macd(closes).histogram
    h1, h0 = hist[-1], hist[-2]
    e = ema(closes, ema_period)[-1]
    r = rsi(closes, 14)[-1]
    if None in (h1, h0, e, r):
        return None
    up = direction == "up"
    a = (h1 > 0 and h1 >= h0) if up else (h1 < 0 and h1 <= h0)
    b = closes[-1] > e if up else closes[-1] < e
    c = r < ceiling if up else r > floor
    failed = tuple(t for t, ok in zip("abc", (a, b, c), strict=True) if not ok)
    return failed, (h1, h0, e, r)


def find_cut(direction: str, failed: tuple[str, ...], *, lo: int = 210, hi: int = 470,
             **wave_kw) -> list[float]:
    """The first prefix of a wave (``lo`` to ``hi`` bars) whose rule outcome is ``failed``.

    Raises AssertionError rather than returning something near it: a fixture that does not hold
    the case would make the test about it pass for the wrong reason.
    """
    series = wave(hi, **wave_kw)
    for n in range(lo, hi + 1):
        got = spec(series[:n], direction)
        if got is not None and got[0] == failed:
            return series[:n]
    raise AssertionError(f"no prefix of this wave fails exactly {failed} for {direction}")
