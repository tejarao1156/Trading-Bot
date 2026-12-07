"""Helpers for the multi-timeframe rule tests (G-A, 6 Dec 2026): the recorded fixture as live ``Bar`` objects, and a point-in-time replay.

The fixture is ``tests/fixtures/multi_tf/bars_webull_1m.csv.gz``: the bot's own Webull 1-minute bars of 28 Sep to 4 Dec 2026, with the
``final_at`` of each. The mapping to a ``Bar`` is the bot's own (``tbot.storage.bar_book._bar_from``): ``ts`` is the bar's OPEN, aware, in
Eastern time as recorded. Nothing here reads the live folder.
"""
from __future__ import annotations

import csv
import datetime as dt
import gzip
import json
from functools import cache, lru_cache
from pathlib import Path

from tbot.data.bars import Bar
from tbot.paper_trading.compute import multi_tf_rule as rule

FIX = Path(__file__).resolve().parent / "fixtures" / "multi_tf"
MIN = dt.timedelta(minutes=1)


@lru_cache(maxsize=1)
def fixture():
    """({date: [(Bar, final_at datetime), ...] oldest first}, {date: (open, close)})."""
    sessions = {dt.date.fromisoformat(d): (dt.datetime.fromisoformat(v[0]), dt.datetime.fromisoformat(v[1]))
                for d, v in json.loads((FIX / "sessions.json").read_text()).items()}
    bars: dict[dt.date, list] = {d: [] for d in sessions}
    with gzip.open(FIX / "bars_webull_1m.csv.gz", "rt", newline="") as fh:
        rd = csv.reader(fh)
        next(rd)
        for ts, o, h, low, c, v, fin in rd:
            t = dt.datetime.fromisoformat(ts)
            bars[t.date()].append((Bar(ts=t, open=float(o), high=float(h), low=float(low), close=float(c), volume=float(v)),
                                   dt.datetime.fromisoformat(fin)))
    return bars, sessions


def days():
    return sorted(fixture()[1])


def final_bars(day: dt.date, as_of: dt.datetime | None = None) -> list[Bar]:
    """The bars of ``day`` that were final at ``as_of`` (all of them when None), oldest first."""
    return [b for b, fin in fixture()[0][day] if as_of is None or fin <= as_of]


@cache
def full_session(day: dt.date) -> rule.SessionBars:
    o, c = fixture()[1][day]
    return rule.SessionBars(o, c, tuple(final_bars(day)))


@cache
def _fmax(day: dt.date) -> dt.datetime:
    return max(fin for _, fin in fixture()[0][day])


def priors_at(day: dt.date, as_of: dt.datetime) -> list[rule.SessionBars]:
    """Every earlier session as the bot could have read it at ``as_of``. A session whose bars were all final by then is the
    shared full object (so the rule's memo of the prior sessions can hit); one with a late bar is rebuilt without it."""
    out = []
    for d in days():
        if d >= day:
            break
        full = full_session(d)
        if _fmax(d) <= as_of:
            out.append(full)
        else:
            o, c = fixture()[1][d]
            out.append(rule.SessionBars(o, c, tuple(final_bars(d, as_of))))
    return out


def replay_day(day: dt.date, d2="middle", cut_after_first=True):
    """The rule run point in time on one recorded day with D2 injected.

    For each minute bar from 09:50: the decision time is the bar's own ``final_at`` (an idealised cycle that runs the instant the bar
    is final). The decision uses only bars final by then. A bar that is not the newest final bar at that time (a later bar was
    already final: a backfill batch) is skipped: the bot decides on the newest. Returns [(t_end, Verdict), ...] of every PASS,
    or the first one when ``cut_after_first``.
    """
    o, c = fixture()[1][day]
    cycles = fixture()[0][day]
    passes = []
    for bar, fin in cycles:
        t_end = bar.ts + MIN
        if t_end < o + dt.timedelta(minutes=rule.ENTRY_AFTER_OPEN_MIN) or t_end >= c - dt.timedelta(minutes=rule.CUT_BEFORE_CLOSE_MIN):
            continue
        today = tuple(b for b, f in cycles if f <= fin)
        if max(b.ts for b in today) != bar.ts:
            continue
        v = rule.evaluate(today, priors_at(day, fin), o, c, fin, d2)
        if v.passed:
            passes.append((t_end, v))
            if cut_after_first:
                break
    return passes


def hhmm(t_end: dt.datetime) -> str:
    return t_end.strftime("%H:%M")


# ---------------------------------------------------------------------------------------------- synthetic days
def trading_days_before(day: dt.date, n: int) -> list[dt.date]:
    """The ``n`` NYSE sessions before ``day``, oldest first (from the exchange calendar)."""
    from tbot.market_calendar import session_for

    out = []
    d = day
    while len(out) < n:
        d -= dt.timedelta(days=1)
        if session_for(d) is not None:
            out.append(d)
    return out[::-1]


def synth_bars(session_open: dt.datetime, n: int, price, *, spread: float = 0.02, vol=1000.0, skip=()) -> list[Bar]:
    """``n`` minute bars. ``price(i)`` is bar i's CLOSE; its open is the previous close (the first bar opens at ``price(0)``).
    High and low sit ``spread`` outside the body. ``skip`` is a set of minute slots left out."""
    out = []
    prev = price(0)
    for i in range(n):
        c = price(i)
        o = prev
        prev = c
        if i in skip:
            continue
        v = vol(i) if callable(vol) else vol
        out.append(Bar(ts=session_open + i * MIN, open=o, high=max(o, c) + spread, low=min(o, c) - spread, close=c, volume=v))
    return out


def prior_price(i: int, k: float = 0) -> float:
    """A quiet, deterministic prior session: a small wave around 100."""
    import math

    return 100.0 + 0.03 * math.sin(i / 9.0 + k)


def synth_priors(day: dt.date, n: int = 21, *, hole_dates=(), early_hole_dates=(), r20_scale=None) -> list[rule.SessionBars]:
    """``n`` quiet prior sessions before ``day`` from the real calendar. A date in ``hole_dates`` gets 12 missing minutes after 09:49 (the day is
    unusable, its first twenty minutes are whole); a date in ``early_hole_dates`` loses the 09:35 minute only (usable, but 09:30-09:49
    is not all present)."""
    from tbot.market_calendar import session_for

    out = []
    for j, d in enumerate(trading_days_before(day, n)):
        s = session_for(d)
        skip = set(range(100, 112)) if d in hole_dates else {5} if d in early_hole_dates else set()
        scale = 1.0 if r20_scale is None else r20_scale(d)
        bars = synth_bars(s.open, rule._n_slots(s.open, s.close), lambda i, j=j: prior_price(i, j), spread=0.02 * scale, skip=skip)
        out.append(rule.SessionBars(s.open, s.close, tuple(bars)))
    return out


def bull_price(i: int) -> float:
    """Today, a call: flat for 20 minutes, then an accelerating climb (about +0.17% at minute 60)."""
    return 100.0 if i < 20 else 100.0 * (1.0 + 1e-6 * (i - 19) ** 2)


def bear_price(i: int) -> float:
    return 100.0 if i < 20 else 100.0 * (1.0 - 1e-6 * (i - 19) ** 2)


def today_up_to(day: dt.date, slot: int, price=bull_price, spread: float = 0.04, **kw):
    """(session_open, session_close, today's bars for slots 0..slot, now just after that bar closes)."""
    from tbot.market_calendar import session_for

    s = session_for(day)
    bars = synth_bars(s.open, slot + 1, price, spread=spread, **kw)
    return s.open, s.close, bars, s.open + (slot + 1) * MIN + dt.timedelta(seconds=20)
