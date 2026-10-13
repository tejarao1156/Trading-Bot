"""LOSER_CUT's memory: the highest readable bid a lot has printed since its fill.

**Why this module exists.** The loser cut (``ExitReason.LOSER_CUT``, STACK-1 / DYN-LITE) sells a
long lot that is under its price paid ``loser_cut_minutes`` after its own fill AND has never
printed a readable bid at or above paid + ``loser_cut_reach_dollars`` since. The second half is a
fact about the PAST, and the engine is a process that restarts (twenty-two times in a fortnight,
nine of them forced inside one session): a peak held only in memory is forgotten at the first
restart, and a forgotten peak reads as "never reached" -- the rule would then sell, as a loser, a
lot that had been up $6 and is the very lot the +$12 tier is waiting for. The research it rests
on (``docs/audit/research/wk-dynamic-exit-replay-2026-10-13.md``) cut only lots that never got
into profit; this is what keeps that true across a restart.

So the peak has two sources and one definition of "readable":

* **While the process watches the lot** (:func:`observe`): one reading per cycle, the bid the
  book PRINTED, fresh (age at most ``ExitRules.trail_max_quote_age_s``, an unknown age counts as
  stale -- the same gate as ``exits.quick_profit_bid`` and ``exit_arms._readable``), never a
  freshness-corrected or modelled price.
* **After a restart** (:func:`derive_peak_from_book`): the same readings re-read from the
  recorded option book (``storage.option_book``), the only durable per-contract bid record this
  repository has, written by ``Application._record_history`` after every cycle. No table and no
  writer are added; the loader is injected so this module stays below the storage layer.

**A path with a hole is not a path.** Unknown is not zero, and an unread stretch is not "no bid
reached +$5". Both sources therefore say whether the path is *established*: no stretch longer
than :data:`MAX_GAP_S` (five one-minute cycles) between the fill, each readable reading and the
present. An unestablished path returns no peak, and ``should_exit`` does not cut on it (the stop
is the backstop). A gap cannot be healed once seen: the unread stretch is gone.

Pure: no clock, no configuration, no I/O of its own. Every time is passed in and must be
timezone-aware.
"""

from __future__ import annotations

import datetime as dt
import itertools
import logging
import math
from collections.abc import Callable, Iterable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from tbot.compute.timeto import market_date

log = logging.getLogger(__name__)

__all__ = [
    "BOOK_COLUMNS",
    "MAX_GAP_S",
    "PeakState",
    "derive_peak_from_book",
    "fresh_state",
    "observe",
    "peak_from_rows",
    "readable_bid",
]

MAX_GAP_S = 300.0
"""The longest stretch of the path that may go unread: five one-minute cycles.

Longer than one cycle on purpose: a single stale or one-sided cycle is ordinary, and a cut that
a missed minute disabled for the life of the lot would almost never run. Not longer than five:
the replay that motivated the cut read one-minute bars, and a half-hour hole is a half hour in
which the lot may have printed the reach and fallen back."""

BOOK_COLUMNS = ["snapshot_ts", "bid", "data_age_s", "quote_age_s"]
"""The recorded-book columns the re-derivation reads (``option_book.SCHEMA`` names)."""


def _require_aware(*stamps: dt.datetime) -> None:
    for s in stamps:
        if s.tzinfo is None or s.utcoffset() is None:
            raise ValueError("timestamps must be timezone-aware")


@dataclass(frozen=True, slots=True)
class PeakState:
    """What is known about one lot's bids since its fill. Immutable; every step returns a new one."""

    peak: float | None
    """The highest readable printed bid seen since the fill, or ``None`` before the first."""
    last_at: dt.datetime
    """When the newest readable bid was seen -- the fill itself before any."""
    established: bool
    """No stretch longer than :data:`MAX_GAP_S` has gone unread since the fill."""
    why: str = ""
    """Why it is not established, in words, for the log and the exit look. Empty when it is."""


def readable_bid(bid: float | None, age_s: float | None, *, max_age_s: float) -> float | None:
    """``bid`` when it is a printed, positive, finite price on a fresh quote; else ``None``.

    The age is the worse of what is known (the caller passes the book's age and the contract's
    own stamp through :func:`_worse`); ``None`` is unknown and unknown counts as stale.
    """
    if bid is None or not isinstance(bid, (int, float)) or isinstance(bid, bool):
        return None
    if not math.isfinite(bid) or bid <= 0.0:
        return None
    if (age_s is None or not isinstance(age_s, (int, float)) or not math.isfinite(age_s)
            or age_s < 0.0 or age_s > max_age_s):
        return None
    return float(bid)


def fresh_state(opened_at: dt.datetime) -> PeakState:
    """A lot this process watched from its fill: nothing read yet, and nothing missed."""
    _require_aware(opened_at)
    return PeakState(peak=None, last_at=opened_at, established=True)


def observe(state: PeakState, *, now: dt.datetime, bid: float | None, age_s: float | None,
            max_age_s: float) -> PeakState:
    """This cycle's reading folded into ``state``. Never raises on a bad price.

    An unreadable bid changes nothing: it teaches nothing about the peak and the clock of the
    last readable reading keeps running, so the hole shows at the NEXT readable reading. A
    readable one raises the peak (never lowers it) and, if more than :data:`MAX_GAP_S` has
    passed since the last, ends the path's being established for good.
    """
    _require_aware(now)
    read = readable_bid(bid, age_s, max_age_s=max_age_s)
    if read is None:
        return state
    gap = (now - state.last_at).total_seconds()
    established, why = state.established, state.why
    if established and gap < 0.0:
        established, why = False, "the clock ran backwards between two readings"
    elif established and gap > MAX_GAP_S:
        established = False
        why = (f"{gap:.0f} s passed between readable bids (more than {MAX_GAP_S:.0f} s); "
               "what the lot printed in between is unknown")
    peak = read if state.peak is None else max(state.peak, read)
    return PeakState(peak=peak, last_at=max(now, state.last_at), established=established, why=why)


def _worse(*ages: float | None) -> float | None:
    """The oldest of the ages known; ``None`` when none is, because unknown is not fresh."""
    known = [a for a in ages if isinstance(a, (int, float)) and not isinstance(a, bool)
             and math.isfinite(a)]
    return max(known) if known else None


def peak_from_rows(rows: Iterable[tuple[dt.datetime, float | None, float | None, float | None]],
                   *, since: dt.datetime, until: dt.datetime, max_age_s: float) -> PeakState:
    """The peak, and whether the path is established, from recorded ``(ts, bid, data_age_s,
    quote_age_s)`` rows of ONE contract. Pure.

    Only rows at or after ``since`` and before ``until`` count. Established means: at least one
    readable row; the first within :data:`MAX_GAP_S` of ``since``; no two consecutive readable
    rows further apart; and the last within that of ``until``. A row whose bid or age cannot be
    read is not evidence and is not counted, which is what makes it a hole.
    """
    _require_aware(since, until)
    readable: list[tuple[dt.datetime, float]] = []
    for ts, bid, data_age, quote_age in rows:
        if ts is None or ts.tzinfo is None or ts < since or ts >= until:
            continue
        read = readable_bid(bid, _worse(data_age, quote_age), max_age_s=max_age_s)
        if read is not None:
            readable.append((ts, read))
    if not readable:
        return PeakState(peak=None, last_at=since, established=False,
                         why="the recorded book holds no readable bid for this contract "
                             "since the fill")
    readable.sort(key=lambda r: r[0])
    marks = [since, *[ts for ts, _ in readable], until]
    for a, b in itertools.pairwise(marks):
        if (b - a).total_seconds() > MAX_GAP_S:
            return PeakState(
                peak=max(p for _, p in readable), last_at=readable[-1][0], established=False,
                why=(f"the recorded book has no readable bid between {a.isoformat()} and "
                     f"{b.isoformat()} (more than {MAX_GAP_S:.0f} s); what the lot printed "
                     "in between is unknown"))
    return PeakState(peak=max(p for _, p in readable), last_at=readable[-1][0], established=True)


def derive_peak_from_book(root: str | Path | None, occ: str, *, since: dt.datetime,
                          until: dt.datetime, max_age_s: float,
                          loader: Callable[..., Any]) -> PeakState:
    """Re-derive a lot's peak from the recorded option book. Never raises.

    ``loader`` is ``storage.option_book.load_option_book`` (injected: this module stays below the
    storage layer and imports no parquet reader). ``since`` is the lot's own fill time and
    ``until`` the present. A book that cannot be read, a file the reader had to skip, an
    unconfigured directory or no rows at all is an unestablished path, never an empty one.
    """
    _require_aware(since, until)
    if root is None or str(root) in ("", "."):
        return PeakState(None, since, False, "no parquet_dir is configured, so there is no "
                                              "recorded book to re-derive the peak from")
    try:
        frame = loader(root, start=market_date(since), end=market_date(until),
                       columns=list(BOOK_COLUMNS), occ_symbols=[occ])
    except Exception as exc:
        log.warning("loser cut: the recorded book could not be read for %s (%s)",
                    occ, type(exc).__name__)
        return PeakState(None, since, False,
                         f"the recorded book could not be read ({type(exc).__name__})")
    skipped = list(getattr(frame, "attrs", {}).get("skipped_files", []) or [])
    if skipped:
        return PeakState(None, since, False,
                         f"{len(skipped)} recorded book file(s) could not be read, so the "
                         "path since the fill is incomplete")
    try:
        rows = []
        for rec in frame.to_dict("records"):
            ts = rec.get("snapshot_ts")
            ts = ts.to_pydatetime() if hasattr(ts, "to_pydatetime") else ts
            rows.append((ts, _num(rec.get("bid")), _num(rec.get("data_age_s")),
                         _num(rec.get("quote_age_s"))))
    except Exception as exc:
        return PeakState(None, since, False,
                         f"the recorded book's rows could not be read ({type(exc).__name__})")
    return peak_from_rows(rows, since=since, until=until, max_age_s=max_age_s)


def _num(value: Any) -> float | None:
    """A finite float or ``None``: a null, a NaN and a non-number all mean unknown."""
    try:
        out = float(value)
    except (TypeError, ValueError):
        return None
    return out if math.isfinite(out) else None
