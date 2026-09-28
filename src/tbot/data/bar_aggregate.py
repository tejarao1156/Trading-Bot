"""3-, 5- and 10-minute bars, built exactly from 1-minute bars (design 2.3).

Webull serves 1-minute and 5-minute bars natively and nothing at 3 or 10. Every
interval is therefore built here from ONE 1-minute tape, so the four series
cannot disagree with each other, and a missing minute is visible to us in a way
it never is inside a vendor-built bar.

This module is a pure function of the minutes it is handed, the exchange
calendar and the clock it is given. It touches no network and no disk, and it
never reads the wall clock.

The rules, each of them a mistake that would otherwise be easy to make:

* **Anchor on the session open, never on the oldest fetched minute.** A window
  of 1,200 minutes starts mid-session; chunking from its first row would
  misalign every bucket after it. Bucket ``k`` covers
  ``[open + k*m, open + (k+1)*m)``.
* **A bucket is served only when all four hold:** it ends inside the session;
  every one of its ``m`` minutes is present; every one of those minutes is
  final (the caller decides what final means); and the bucket ended at least
  ``FINAL_GRACE_S`` before ``now``. Otherwise it is withheld and counted.
* **A missing minute makes a hole, never an interpolation.** No forward fill,
  no averaging of neighbours.
* **Unknown stays unknown.** ``max`` and ``min`` with a ``nan`` depend on the
  order of their arguments and would silently return a partial high, so each
  field is checked explicitly: any non-finite constituent makes the aggregate's
  field ``nan``. A minute with no usable close is treated as absent, since a bar
  without a close cannot stand for its minute.
* **Holidays and early closes come from the exchange calendar.** A minute on a
  closed day, or outside ``[open, close)``, never enters a bucket. A trailing
  partial bucket (a session whose length the interval does not divide) is never
  served.
* **Timestamps are the bucket's OPEN**, the repository's convention, as
  Eastern-aware datetimes. A naive timestamp is an error, not a default to UTC.
"""

from __future__ import annotations

import datetime as dt
import math
from collections.abc import Callable, Iterable
from dataclasses import dataclass

from tbot.data.bars import Bar
from tbot.market_calendar import ET, Session, session_for

__all__ = [
    "FINAL_GRACE_S",
    "SUPPORTED_MINUTES",
    "Aggregation",
    "aggregate_bars",
]

FINAL_GRACE_S = 5.0
"""Seconds after a minute ends before it may be called final.

A starting guess, stated as one: the design replaces it with the measured p99 of
the vendor's roll latency (M-B3) once a shadow session has recorded enough to
compute it.
"""

SUPPORTED_MINUTES = (3, 5, 10)


@dataclass(frozen=True, slots=True)
class Aggregation:
    """The buckets that could be served, and the ones that could not.

    ``withheld`` counts buckets that were due (they ended at least the grace
    period ago) and could not be served. ``withheld_starts`` names them, so a
    hole is shown rather than merely counted.
    """

    minutes: int
    bars: list[Bar]
    withheld: int
    withheld_starts: tuple[dt.datetime, ...] = ()


def _finite(x: float) -> bool:
    return isinstance(x, (int, float)) and math.isfinite(x)


def _same_bar(a: Bar, b: Bar) -> bool:
    """Equality that treats two ``nan`` fields as the same unknown."""
    for x, y in ((a.open, b.open), (a.high, b.high), (a.low, b.low),
                 (a.close, b.close), (a.volume, b.volume)):
        if x == y:
            continue
        if isinstance(x, float) and isinstance(y, float) \
                and math.isnan(x) and math.isnan(y):
            continue
        return False
    return True


def _combine(bars: list[Bar], m: int) -> Bar:
    """One aggregate bar from ``m`` consecutive minutes, oldest first."""
    highs = [b.high for b in bars]
    lows = [b.low for b in bars]
    vols = [b.volume for b in bars]
    return Bar(
        ts=bars[0].ts,
        open=bars[0].open if _finite(bars[0].open) else math.nan,
        high=max(highs) if all(_finite(h) for h in highs) else math.nan,
        low=min(lows) if all(_finite(x) for x in lows) else math.nan,
        close=bars[-1].close,
        volume=math.fsum(vols) if all(_finite(v) for v in vols) else math.nan,
    )


def aggregate_bars(
    minutes: Iterable[Bar],
    m: int,
    *,
    now: dt.datetime,
    is_final: Callable[[dt.datetime], bool],
    grace_s: float = FINAL_GRACE_S,
    sessions: Callable[[dt.date], Session | None] = session_for,
) -> Aggregation:
    """Build the ``m``-minute bars that can be served at ``now``.

    ``is_final(ts)`` says whether the minute stamped ``ts`` (an aware open;
    compare by instant, not by zone) may be relied on. The book owns what final means; a replay passes the
    versions that were final at its clock. ``sessions`` is the calendar lookup,
    injectable so a session length the real calendar never produces can be
    tested.
    """
    if now.tzinfo is None:
        raise ValueError("timestamp must be timezone-aware")
    if m not in SUPPORTED_MINUTES:
        raise ValueError(f"cannot aggregate {m}-minute bars; supported: "
                         f"{SUPPORTED_MINUTES}")

    # The calendar lookup is a pandas row fetch: once per date, not per minute.
    memo: dict[dt.date, Session | None] = {}

    def session_of(day: dt.date) -> Session | None:
        if day not in memo:
            memo[day] = sessions(day)
        return memo[day]

    # Minutes that can belong to a bucket at all, keyed by their open.
    by_ts: dict[dt.datetime, Bar] = {}
    conflicted: set[dt.datetime] = set()
    for b in minutes:
        if b.ts.tzinfo is None:
            raise ValueError("timestamp must be timezone-aware")
        local = b.ts.astimezone(ET)
        if local.second or local.microsecond:
            continue                      # not on a minute boundary: no slot
        if not _finite(b.close):
            continue                      # a bar with no close is not a minute
        session = session_of(local.date())
        if session is None or not (session.open <= local < session.close):
            continue                      # closed day, or outside [open, close)
        prior = by_ts.get(local)
        if prior is None:
            by_ts[local] = b
        elif not _same_bar(prior, b):
            conflicted.add(local)         # two answers to one question: neither
    for ts in conflicted:
        del by_ts[ts]
    # A conflicted minute is still a hole in the bucket it belonged to.
    seen_ts = list(by_ts) + list(conflicted)
    if not seen_ts:
        return Aggregation(m, [], 0)

    first_ts = min(seen_ts)
    last_ts = max(seen_ts)
    last_date = last_ts.date()
    grace = dt.timedelta(seconds=grace_s)
    step = dt.timedelta(minutes=1)

    out: list[Bar] = []
    holes: list[dt.datetime] = []
    day = first_ts.date()
    while day <= last_date:
        session = session_of(day)
        day += dt.timedelta(days=1)
        if session is None:
            continue
        open_utc = session.open.astimezone(dt.UTC)
        n_buckets = session.minutes // m           # a trailing partial is never one
        first_k = 0
        if session.date == first_ts.date():
            first_k = int((first_ts - session.open).total_seconds() // 60) // m
        stop_k = n_buckets
        if session.date == last_date:
            # Holes are counted up to the newest minute held. A tape that simply
            # ends early is a staleness question, answered by the newest bar's
            # age; it is not a hundred missing buckets.
            stop_k = min(n_buckets,
                         int((last_ts - session.open).total_seconds() // 60) // m + 1)
        for k in range(first_k, stop_k):
            # Instants, in UTC: aware datetimes hash and compare by instant, so
            # the lookups below need no per-minute zone conversion.
            start_utc = open_utc + dt.timedelta(minutes=k * m)
            if start_utc + dt.timedelta(minutes=m) + grace > now:
                break                              # not due yet: not a hole
            slots = [start_utc + i * step for i in range(m)]
            present = [by_ts.get(s) for s in slots]
            if any(p is None for p in present) or not all(is_final(s) for s in slots):
                holes.append(start_utc.astimezone(ET))
                continue
            start = start_utc.astimezone(ET)
            bucket = _combine([p for p in present if p is not None], m)
            out.append(Bar(ts=start, open=bucket.open, high=bucket.high,
                           low=bucket.low, close=bucket.close,
                           volume=bucket.volume))
    return Aggregation(m, out, len(holes), tuple(holes))
