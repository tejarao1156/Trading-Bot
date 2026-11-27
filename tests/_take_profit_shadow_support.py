"""Builders for the take-profit shadow's tests: prediction rows, recorded observations, final bars, a real lot with its paths.

Nothing here reads the live data directory. Every stamp is timezone-aware. The sessions used are Mon 30 Nov 2026 (a full session:
the same-day sale is at 15:40 ET) and Fri 27 Nov 2026 (a 13:00 close: 12:40 ET), both with the dials of the boot of Wed 25 Nov 19:00:02
ET (target 0.15, stop 0.15, profit floor arm 0.10 and level 0.05).
"""
from __future__ import annotations

import datetime as dt
import math

from tbot.market_calendar import ET
from tbot.research import eod_review as er
from tbot.research import stop_pair as sp
from tbot.research import what_if_ladder as wl
from tbot.storage import shadow as shadow_db

LT = shadow_db.LONG_TERM_PREDICTION_TABLE
OCC = "TSLA261218C00400000"
FULL = dt.date(2026, 11, 30)                                  # a full session; the same-day sale is at 15:40 ET
HALF = dt.date(2026, 11, 27)                                  # a 13:00 close; the same-day sale is at 12:40 ET


def at(day: dt.date, hh: int, mm: int, ss: int = 0) -> dt.datetime:
    return dt.datetime(day.year, day.month, day.day, hh, mm, ss, tzinfo=ET)


def row(*, when: dt.datetime, occ: str = OCC, entry: float = 10.00, bid: float | None = 9.70, ask: float | None = 10.00,
        delta: float | None = 0.40, gamma: float | None = 0.010, spot: float | None = 400.0, pid: int = 1,
        qty: int = 1, risk_allowed: bool = True) -> shadow_db.PredictionRow:
    """One ``long_term_prediction`` row as the ledger holds it (its quote, its Greeks and its spot are the inputs of the rules)."""
    return shadow_db.PredictionRow(
        id=pid, cycle_at=when, market_date=when.astimezone(ET).date(), rank=1,
        occ_symbol=occ, right="C", strike=400.0, expiry=dt.date(2026, 12, 18),
        dte=(dt.date(2026, 12, 18) - when.astimezone(ET).date()).days,
        entry_price=entry, bid=bid, ask=ask, mid=None if bid is None or ask is None else (bid + ask) / 2.0,
        delta=delta, gamma=gamma, theta=-0.30, vega=0.3, iv=0.5, spot=spot, spot_source="webull_chain", signal="long_term",
        confidence=0.5, hold_hours=1.0, risk_allowed=risk_allowed, refusing_rule=None if risk_allowed else "R6",
        quantity=qty, resolve_after=when + dt.timedelta(hours=1), resolved=False, resolution=None, exit_at=None,
        exit_price=None, exit_source=None, pnl_dollars=None, pnl_pct=None, table=LT)


def observations(start: dt.datetime, bids: list[float | None], *, step_s: float = 60.0, age: float | None = 2.0,
                 ages: dict[int, float | None] | None = None, spread: float = 0.30, entry_age: float | None = 2.0
                 ) -> list[wl.Observation]:
    """The entry's own snapshot at ``start`` (it is skipped by the walk and read for the entry quote age), then one observation every
    ``step_s`` seconds: k = 1 first."""
    out = []
    if bids:
        first = next((b for b in bids if b is not None), 10.0)
        out.append(wl.Observation(at=start.astimezone(dt.UTC), bid=first, ask=round(first + spread, 2),
                                  mid=round(first + spread / 2.0, 3), quote_age_s=entry_age, theta=None, carried=False))
    for k, bid in enumerate(bids, start=1):
        when = start + dt.timedelta(seconds=step_s * k)
        out.append(wl.Observation(at=when.astimezone(dt.UTC), bid=bid,
                                  ask=None if bid is None else round(bid + spread, 2),
                                  mid=None if bid is None else round(bid + spread / 2.0, 3),
                                  quote_age_s=(ages or {}).get(k, age), theta=None, carried=False))
    return out


def path_points(start: dt.datetime, bids: list[float], *, step_s: float = 60.0, age: float | None = 2.0,
                ages: dict[int, float | None] | None = None, first_s: float | None = None) -> tuple[sp.PathPoint, ...]:
    """One recorded bid of a real lot's contract every ``step_s`` seconds after ``start`` (k = 1 first)."""
    out = []
    for k, bid in enumerate(bids, start=1):
        when = start + dt.timedelta(seconds=(first_s if (k == 1 and first_s is not None) else step_s * k))
        out.append(sp.PathPoint(when, bid, (ages or {}).get(k, age), False))
    return tuple(out)


def lot(*, opened: dt.datetime, bids: list[float], paid: float = 10.00, qty: int = 1, occ: str = OCC,
        reason: str | None = None, closed_after_s: float | None = None, exit_price: float | None = None,
        net: float = 0.0, held_count: int | None = None, **path_kw) -> sp.StopPairLot:
    """A closed paper lot whose recorded bids are ``bids`` (one a minute from its fill). The first ``held_count`` are the held path
    and the rest the option book after its real exit; with ``held_count`` None all are held."""
    pts = path_points(opened, bids, **path_kw)
    cut = len(pts) if held_count is None else held_count
    closed = opened + dt.timedelta(seconds=closed_after_s if closed_after_s is not None else 60.0 * max(cut, 1))
    return sp.StopPairLot(occ, qty, opened, closed, paid, exit_price if exit_price is not None else paid, net, reason, None,
                          pts[:cut], pts[cut:], None)


def bars_with(day: dt.date, *, o: float, c: float, hi: float, lo: float, n: int = 390, start_hour: int = 9,
              start_min: int = 30, step_min: int = 1) -> tuple[er.Bar, ...]:
    """A session of ``n`` one-minute bars: the first opens at ``o``, the last closes at ``c``, one bar prints the high ``hi`` and one the
    low ``lo``, and every close in between walks in a straight line from ``o`` to ``c`` (so the series is smooth and known)."""
    first = at(day, start_hour, start_min)
    bars: list[er.Bar] = []
    prev = o
    for i in range(n):
        close = o + (c - o) * (i + 1) / n
        bars.append(er.Bar(first + dt.timedelta(minutes=step_min * i), prev, max(prev, close), min(prev, close), close))
        prev = close
    mid = n // 3
    bars[mid] = er.Bar(bars[mid].ts, bars[mid].o, hi, bars[mid].lo, bars[mid].c)
    bars[2 * mid] = er.Bar(bars[2 * mid].ts, bars[2 * mid].o, bars[2 * mid].hi, lo, bars[2 * mid].c)
    return tuple(bars)


def finals_for(bars, *, lag_s: float = 37.0) -> dict[dt.datetime, dt.datetime]:
    """``{bar open: the instant the bar book made it final}``: ``lag_s`` after the bar's close, as the bar book does (37 s at the median)."""
    return {b.ts: b.ts + dt.timedelta(seconds=60.0 + lag_s) for b in bars}


def closes_bars(day: dt.date, closes: list[float], *, skip: set[int] | None = None, first_hour: int = 9, first_min: int = 30
                ) -> tuple[er.Bar, ...]:
    """Bars with the given closes, one a minute from ``first_hour:first_min``; the indexes in ``skip`` are left out (a hole)."""
    first = at(day, first_hour, first_min)
    return tuple(er.Bar(first + dt.timedelta(minutes=i), c, c, c, c) for i, c in enumerate(closes) if i not in (skip or set()))


def sigma_of(closes: list[float]) -> float:
    """The estimator, as the spec says it: the population standard deviation of the log returns of adjacent closes."""
    import statistics

    return statistics.pstdev([math.log(closes[i] / closes[i - 1]) for i in range(1, len(closes))])
