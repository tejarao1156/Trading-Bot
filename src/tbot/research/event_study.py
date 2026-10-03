"""The historical event study: how far, and for how long, TSLA moves on a dated event.

**Read-only research on the underlying, off the trading path.** It reads the cached
one-minute TSLA tape (Nasdaq prints, XNAS.ITCH ``ohlcv-1m``, extended hours
included) through :mod:`tbot.research.opra_cache`, and the tracked calendar in
:mod:`tbot.research.event_calendar`. It opens no socket, reads no credential,
touches no ledger, calls no model, prices no option and places, previews and
cancels nothing. Its only I/O is the tape loader and an atomic writer. Nothing
here is a recommendation, and no result is a recipe: ``measured; not a
recommendation`` is printed next to every comparison with the bot's existing
windows.

**The questions** (``docs/audit/research/event-study-build.md`` section 2): A, how
far TSLA moves in the 1, 2, 5, 10, 15, 30 and 60 minutes after each kind of event
against the same clock minutes on ordinary days; B, how long the excess lasts
(a decay curve in 5-minute steps to +120); C, whether the first five minutes
continue or fade; D, the after-hours reaction, the opening gap and what follows
it for earnings; E, the first five minutes' Nasdaq volume.

**Conventions, each one paid for elsewhere in this repository.**

* *Time.* Every event time is a timezone-aware Eastern datetime; a naive one is an
  error. The market date is the Eastern date. A control day is mapped to the same
  Eastern wall-clock minute, so a clock change cannot shift it by an hour.
* *Point in time.* For an event at minute ``T``, ``P0`` is the close of the bar
  that **started** at ``T-1`` (so it holds only prints up to ``T``) and ``P(k)`` is
  the close of the bar that started at ``T+k-1`` (prints up to ``T+k``, nothing
  later). ``r(k) = ln(P(k)/P0)`` in basis points. The release minute is known only
  to the minute, so the first bar holds some pre-release prints: a blur of up to
  60 seconds, stated and not corrected.
* *Controls.* The previous 40 sessions before the event's session that carry no
  listed event of any kind, no expected-but-absent release, no non-rate Fed
  announcement, are not early closes, and have a measurable window at the same
  clock minutes. Previous, never later. Fewer than 20 makes the event
  ``UNMATCHED``. Day-level statistics match on the length of the night before the
  session (one night or more), walking back until 40 clean sessions.
* *A reacting session of the events themselves is not an ordinary day either*:
  the session after a Tesla earnings release, or after a weekend delivery, is
  kept out of every control pool (a stated extension of "no listed event on that
  date").
* *Collisions.* An event sharing its release date or its reacting session with
  another listed event, or within 24 hours of it, is a ``COLLISION``: both are
  excluded and both are listed.
* *Measurable.* A window is measurable only if the last print before ``T`` is no
  more than 15 minutes old, every minute from ``T`` to ``T+5`` has a print, and at
  most 10% of the minutes to ``T+60`` are carried. A carried minute repeats the
  last price; it is counted, never invented as a move. A step after +60 needs the
  same of minutes 60 to 120.
* *Splits.* The tape is not split-adjusted (5-for-1 on 31 Aug 2020, 3-for-1 on
  25 Aug 2022). A session whose open is more than double or less than half the
  previous close is a ``SPLIT_NIGHT``: counted, and never in a gap statistic.
* *Independence.* The unit is the event. Horizons of one event are not independent
  samples and are never pooled. Controls are shared between neighbouring events,
  so the tests below are approximate, and the sample floor is the guard.
* *Provenance.* Recorded, Nasdaq prints only, underlying only. Volumes are
  Nasdaq's share. Extended-hours prints are thin. No option price appears anywhere.

**The pre-registered family** (written before any number was looked at, pinned by
``test_fifteen_tests_were_each_judged_at_point_oh_five`` against the family this
module computes). For each of the five kinds:

* ``P1`` the event premium of ``|r(15)|`` is above 1;
* ``P2`` the event premium of the 30-minute range is above 1;
* ``P3`` the continuation share differs from the controls' share.

The fifteen ids are ``deliveries.P1 deliveries.P2 deliveries.P3 earnings.P1
earnings.P2 earnings.P3 fomc.P1 fomc.P2 fomc.P3 cpi.P1 cpi.P2 cpi.P3 jobs.P1 jobs.P2
jobs.P3``. They are adjusted together with Holm at 0.05; a test that cannot be
run (a cell below the floor) stays in the family as a p of 1. **A statistic is a
``FINDING`` only if** n is at least the floor (:data:`tbot.research.metrics.MIN_SAMPLE`,
imported, never retyped), its Holm-adjusted p is below 0.05, and the effect has the
same sign in both halves of the events split at their median date, each half with
at least half the floor. **Everything else is a ``DESCRIPTION``**, and a cell
below the floor is ``INSUFFICIENT``: it shows its n and the floor and no number.
Any other cut is printed with the line ``not pre-registered: description only``.

**How the p-values are made.** P1 and P2 use each event's rank among its own
controls: ``u`` is the share of that event's controls below the event's value (ties
count half). Under "the event is an ordinary day" ``u`` has mean 1/2 and variance
``(m+2)/(12 m)`` for ``m`` controls, so ``z = sum(u - 1/2) / sqrt(sum var)`` is
approximately standard normal and P1 and P2 are one-sided (above 1). P3 compares
each event's indicator with its controls' share ``q``: ``z = sum(c - q) /
sqrt(sum q (1-q))``, two-sided. The premium itself is the ratio of the median
``|r|`` of the events to the median of the events' control medians, with a 90%
interval from a bootstrap that resamples events (not minutes).

**The four things (CLAUDE.md).** *Writer*: ``scripts/historical_event_study.py``,
one run when the calendar or the tape changes. *Reader*: group EV-2 (the
``/api/event_study`` route and the Learning-tab panel); until it lands this file
has a writer and no reader, which the repository's rule calls not-yet-a-feature,
built in the order the board serialises the shared files. *Across a restart*:
nothing is held in memory; the JSON is the state, recomputable from the tape and
the calendar. *Venue*: none; no venue is touched.
"""

from __future__ import annotations

import array
import bisect
import contextlib
import datetime as dt
import functools
import hashlib
import importlib.metadata
import importlib.util
import json
import math
import os
import tempfile
import zlib
from collections import Counter
from collections.abc import Callable, Iterable, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import numpy as np

from tbot.compute.timeto import market_date
from tbot.market_calendar import ET, Session, session_for
from tbot.research.event_calendar import (
    ABSENT_EXPECTED,
    EVENTS,
    HELD,
    KINDS,
    OTHER_ANNOUNCEMENTS,
    AbsentExpected,
    CalendarEvent,
    OtherAnnouncement,
    calendar_digest,
    next_session,
    reacting_session,
)
from tbot.research.metrics import MIN_SAMPLE, wilson_interval
from tbot.research.opra_cache import CachedSlice, iter_underlying_bars, underlying_slices

__all__ = [
    "ANCHORS",
    "CONTROL_LOOKBACK",
    "CONTROL_MIN",
    "FAMILY",
    "HORIZONS",
    "MIN_SAMPLE",
    "PROVENANCE",
    "InputsMissing",
    "Tape",
    "TapeLoad",
    "build_tape",
    "close_to_close_pct",
    "dependency_digest",
    "describe_slices",
    "existing_windows",
    "find_collisions",
    "fingerprint",
    "holm_adjust",
    "label_for",
    "load_tape",
    "measure_window",
    "render_markdown",
    "run_study",
    "study_code_digest",
    "write_text_atomically",
]

SCHEMA = 1
PROVENANCE = "recorded, Nasdaq prints only, underlying only; no option price anywhere"
NOT_A_RECOMMENDATION = "measured; not a recommendation"
NOT_PREREGISTERED = "not pre-registered: description only"

HORIZONS = (1, 2, 5, 10, 15, 30, 60)
"""Minutes after the event at which ``r(k)`` is reported."""
DECAY_STEP = 5
DECAY_MAX = 120
DECAY_STEPS = tuple(range(DECAY_STEP, DECAY_MAX + 1, DECAY_STEP))
CONTROL_LOOKBACK = 40
CONTROL_MIN = 20
DAY_LOOKBACK_MAX = 300
"""How far back a day-level control search walks to find 40 clean sessions of one class."""
CARRY_LIMIT = 0.10
STALE_START_MINUTES = 15
FIRST_PRINTS = 5
RANGE_MINUTES = 30
CONT_FIRST = 5
CONT_NEXT = 30
SETTLED_PREMIUM = 1.25
ALPHA = 0.05
BOOTSTRAP_B = 2000
BOOTSTRAP_SEED = 20261003
INTERVAL = (5.0, 95.0)
"""The 90% bootstrap interval, as percentiles."""
SPLIT_RATIO = 2.0

# Why an event is left out of a statistic. Each event gets exactly one, the first that applies.
R_NOT_YET_HELD = "NOT_YET_HELD"
R_OUTSIDE_TAPE = "OUTSIDE_TAPE"
R_DELAYED = "DELAYED"
R_COLLISION = "COLLISION"
R_TIME_UNKNOWN = "TIME_UNKNOWN"
R_NO_SESSION = "NO_SESSION_AT_RELEASE"
R_REACTION_UNKNOWN = "REACTION_SESSION_UNKNOWN"
R_SPLIT = "SPLIT_NIGHT"
R_UNMEASURABLE = "UNMEASURABLE"
R_UNMATCHED = "UNMATCHED"

INSUFFICIENT = "INSUFFICIENT"
DESCRIPTION = "DESCRIPTION"
FINDING = "FINDING"

FAMILY = tuple(f"{kind}.P{i}" for kind in KINDS for i in (1, 2, 3))
"""The fifteen pre-registered tests, in the order the docstring lists them."""
_TEST_TEXT = {
    1: "the event premium of |r(15)| is above 1",
    2: "the event premium of the 30-minute range is above 1",
    3: "the continuation share differs from the controls' share",
}

ANCHORS = (
    (dt.date(2025, 10, 2), -5.11),
    (dt.date(2026, 1, 2), -2.57),
    (dt.date(2026, 4, 2), -5.43),
    (dt.date(2026, 7, 2), -7.63),
)
"""Close-to-close percent on the four verified deliveries days, from the 1 Oct 2026
study (``open-and-events.md`` T1/T7): the 15:59 print against the previous 15:59
print, checked there against public reports. The new code must reproduce them to
within one basis point, or one of the two is wrong."""


class InputsMissing(Exception):
    """The tape is not on this machine. Nothing is inferred from an absent file."""


# ============================================================ tape
@dataclass(frozen=True)
class Tape:
    """One-minute bars as parallel arrays, sorted by minute, one row per minute.

    ``minute`` is the bar's START as whole minutes since the UNIX epoch (UTC).
    """

    minute: np.ndarray
    open: np.ndarray
    high: np.ndarray
    low: np.ndarray
    close: np.ndarray
    volume: np.ndarray

    def __len__(self) -> int:
        return int(self.minute.shape[0])

    @property
    def first_date(self) -> dt.date:
        """The Eastern date of the first bar, never its UTC date."""
        return market_date(_minute_utc(int(self.minute[0])))

    @property
    def last_date(self) -> dt.date:
        """The Eastern date of the last bar. A 21:34 ET print is not tomorrow's."""
        return market_date(_minute_utc(int(self.minute[-1])))

    def index_of(self, minute: int) -> int:
        """Row of the bar that started at ``minute``, or -1 when there is none."""
        i = int(np.searchsorted(self.minute, minute))
        if i < len(self) and int(self.minute[i]) == minute:
            return i
        return -1


@dataclass(frozen=True)
class TapeLoad:
    tape: Tape
    slices: list[dict[str, Any]]
    rows_read: int
    undecodable: int
    duplicate_minutes: int
    conflicting_duplicates: int


def _minute_utc(minute: int) -> dt.datetime:
    return dt.datetime.fromtimestamp(minute * 60, dt.UTC)


def et_minute(day: dt.date, hour: int, minute: int) -> int:
    """Whole minutes since the epoch of an Eastern wall-clock time on ``day``."""
    return int(dt.datetime.combine(day, dt.time(hour, minute), tzinfo=ET).timestamp()) // 60


def minute_of(when: dt.datetime) -> int:
    if when.tzinfo is None:
        raise ValueError("timestamp must be timezone-aware")
    return int(when.timestamp()) // 60


def build_tape(minute: Sequence[int] | np.ndarray, open_: Sequence[float] | np.ndarray,
               high: Sequence[float] | np.ndarray, low: Sequence[float] | np.ndarray,
               close: Sequence[float] | np.ndarray, volume: Sequence[float] | np.ndarray
               ) -> tuple[Tape, int, int]:
    """Sort, de-duplicate and freeze bars. Returns ``(tape, duplicates, conflicting)``.

    Where two slices both hold a minute the first is kept and the pair is counted;
    ``conflicting`` counts the pairs whose prices or volume differ.
    """
    m = np.asarray(minute, dtype=np.int64)
    cols = [np.asarray(a, dtype=np.float64) for a in (open_, high, low, close, volume)]
    order = np.argsort(m, kind="stable")
    m = m[order]
    cols = [c[order] for c in cols]
    keep = np.ones(m.shape[0], dtype=bool)
    keep[1:] = m[1:] != m[:-1]
    duplicates = int((~keep).sum())
    conflicting = 0
    if duplicates:
        first_of = np.maximum.accumulate(np.where(keep, np.arange(m.shape[0]), 0))
        dup_idx = np.nonzero(~keep)[0]
        differ = np.zeros(dup_idx.shape[0], dtype=bool)
        for c in cols:
            differ |= c[dup_idx] != c[first_of[dup_idx]]
        conflicting = int(differ.sum())
    o, h, lo, c, v = (col[keep] for col in cols)
    return Tape(m[keep], o, h, lo, c, v), duplicates, conflicting


def describe_slices(slices: Iterable[CachedSlice]) -> list[dict[str, Any]]:
    """Name, size and bounds of each cached slice: what the fingerprint is made of."""
    return [{"name": s.path.name, "size_bytes": s.size_bytes,
             "first": s.first_ts.astimezone(dt.UTC).isoformat(),
             "last": s.last_ts.astimezone(dt.UTC).isoformat()} for s in slices]


def load_tape(directory: Path | str | None = None) -> TapeLoad:
    """Read every cached ohlcv-1m slice with :func:`opra_cache.iter_underlying_bars`.

    There is no second reader. A bar with a missing price or volume is counted and
    skipped, never filled. Raises :class:`InputsMissing` when no slice exists.
    """
    slices = underlying_slices(directory)
    if not slices:
        raise InputsMissing("no ohlcv-1m slice in the cache directory")
    minutes = array.array("q")
    cols = [array.array("d") for _ in range(5)]
    read = skipped = 0
    for sl in slices:
        for bar in iter_underlying_bars(sl.path):
            read += 1
            if (bar.open is None or bar.high is None or bar.low is None or bar.close is None
                    or bar.volume is None):
                skipped += 1
                continue
            minutes.append(int(bar.minute_open.timestamp()) // 60)
            cols[0].append(bar.open)
            cols[1].append(bar.high)
            cols[2].append(bar.low)
            cols[3].append(bar.close)
            cols[4].append(float(bar.volume))
    if not len(minutes):
        raise InputsMissing("the ohlcv-1m slices hold no usable bar")
    tape, dups, conflicts = build_tape(
        np.frombuffer(minutes, dtype=np.int64), *(np.frombuffer(c, dtype=np.float64)
                                                  for c in cols))
    return TapeLoad(tape, describe_slices(slices), read, skipped, dups, conflicts)


# ============================================================ sessions
@functools.cache
def _session(day: dt.date) -> Session | None:
    return session_for(day)


class Sessions:
    """The exchange calendar's trading days over a span, with the walk-back helpers."""

    def __init__(self, first: dt.date, last: dt.date) -> None:
        self.days: list[dt.date] = []
        cursor = first
        while cursor <= last:
            if _session(cursor) is not None:
                self.days.append(cursor)
            cursor += dt.timedelta(days=1)

    def before(self, day: dt.date, n: int) -> list[dt.date]:
        """The ``n`` sessions strictly before ``day``, latest first."""
        i = bisect.bisect_left(self.days, day)
        return list(reversed(self.days[max(0, i - n):i]))

    def previous(self, day: dt.date) -> dt.date | None:
        got = self.before(day, 1)
        return got[0] if got else None


@functools.lru_cache(maxsize=8)
def _sessions_over(first: dt.date, last: dt.date) -> Sessions:
    return Sessions(first, last)


def sessions_for(tape: Tape) -> Sessions:
    return _sessions_over(tape.first_date - dt.timedelta(days=500),
                          tape.last_date + dt.timedelta(days=14))


def _last_regular_minute(day: dt.date) -> int:
    session = _session(day)
    assert session is not None
    return int(session.close.timestamp()) // 60 - 1


# ============================================================ windows
@dataclass(frozen=True, slots=True)
class Window:
    """What the tape shows from ``T-1`` to ``T+119`` around one start minute.

    ``logp[k]`` is ``ln P(k)`` for k = 0..120. ``status`` is ``OK`` or the reason the
    window cannot be measured.
    """

    start: int
    status: str
    logp: np.ndarray | None = None
    late_ok: bool = False
    range_bp: float | None = None
    volume5: float | None = None
    carried60: int = 0

    @property
    def ok(self) -> bool:
        return self.status == "OK"

    def r(self, k: int) -> float:
        """``r(k)`` in basis points: ``ln(P(k)/P0)``."""
        assert self.logp is not None
        return float(1e4 * (self.logp[k] - self.logp[0]))

    def step(self, k: int) -> float:
        """The move inside the slice ``(k - 5, k]``, in basis points."""
        assert self.logp is not None
        return float(1e4 * (self.logp[k] - self.logp[k - DECAY_STEP]))


def measure_window(tape: Tape, start: int) -> Window:
    """Measure the window whose event minute is ``start`` (whole epoch minutes).

    ``P(k)`` is the close of the bar that STARTED at ``T+k-1``, so it holds prints
    up to ``T+k`` and none later (``test_the_reaction_used_a_bar_that_closed_after_the_horizon``).
    """
    grid = start + np.arange(-1, DECAY_MAX)          # bar starts T-1 .. T+119
    if int(grid[-1]) > int(tape.minute[-1]):
        return Window(start, "TAPE_ENDS")
    pos = np.searchsorted(tape.minute, grid, side="right") - 1
    if pos[0] < 0:
        return Window(start, "NO_PRINT_BEFORE")
    exists = tape.minute[pos] == grid
    if int(grid[0] - tape.minute[pos[0]]) > STALE_START_MINUTES:
        return Window(start, "STALE_START")
    if not bool(exists[1:1 + FIRST_PRINTS].all()):
        return Window(start, "NO_PRINT_IN_FIRST_5")
    carried60 = int((~exists[1:61]).sum())
    if carried60 > CARRY_LIMIT * 60:
        return Window(start, "TOO_MANY_CARRIED", carried60=carried60)
    late_ok = int((~exists[61:121]).sum()) <= CARRY_LIMIT * 60
    logp = np.log(tape.close[pos])
    sel = pos[1:1 + RANGE_MINUTES][exists[1:1 + RANGE_MINUTES]]
    p0 = float(tape.close[pos[0]])
    rng = float((tape.high[sel].max() - tape.low[sel].min()) / p0 * 1e4)
    vol5 = float(tape.volume[pos[1:1 + FIRST_PRINTS]].sum())
    return Window(start, "OK", logp, late_ok, rng, vol5, carried60)


class WindowCache:
    """Windows memoised by start minute: neighbouring events share control days."""

    def __init__(self, tape: Tape) -> None:
        self.tape = tape
        self._cache: dict[int, Window] = {}

    def at(self, start: int) -> Window:
        got = self._cache.get(start)
        if got is None:
            got = self._cache[start] = measure_window(self.tape, start)
        return got


# ============================================================ days
@dataclass(frozen=True, slots=True)
class Day:
    """One session against the previous one. ``status`` is ``OK`` or why not."""

    day: dt.date
    status: str
    gap_bp: float | None = None
    oc_bp: float | None = None
    cc_bp: float | None = None
    open30_bp: float | None = None
    multi_night: bool = False

    @property
    def ok(self) -> bool:
        return self.status == "OK"


def measure_day(tape: Tape, sessions: Sessions, day: dt.date) -> Day:
    """Gap, open-to-close and close-to-close of ``day`` in basis points of ln.

    The close is the close of the last regular bar (15:59 on a full day), the open
    is the open of the 09:30 bar. All three bars must exist exactly; a missing one
    is ``UNMEASURABLE``, never carried. A session whose open is more than double
    or under half the previous close is a split night and carries no statistic.
    """
    prev = sessions.previous(day)
    if prev is None or _session(day) is None:
        return Day(day, "NO_SESSION")
    i_open = tape.index_of(et_minute(day, 9, 30))
    i_close = tape.index_of(_last_regular_minute(day))
    i_prev = tape.index_of(_last_regular_minute(prev))
    if min(i_open, i_close, i_prev) < 0:
        return Day(day, R_UNMEASURABLE)
    o, c, pc = (float(tape.open[i_open]), float(tape.close[i_close]),
                float(tape.close[i_prev]))
    if not (1.0 / SPLIT_RATIO <= o / pc <= SPLIT_RATIO):
        return Day(day, R_SPLIT)
    i30 = tape.index_of(et_minute(day, 9, 59))
    open30 = float(1e4 * math.log(float(tape.close[i30]) / o)) if i30 >= 0 else None
    return Day(day, "OK", float(1e4 * math.log(o / pc)), float(1e4 * math.log(c / o)),
               float(1e4 * math.log(c / pc)), open30, (day - prev).days > 1)


def close_to_close_pct(tape: Tape, day: dt.date) -> float | None:
    """Percent change from the previous session's last regular print to ``day``'s.

    The same two bars as the 1 Oct 2026 study's "15:59 print against the previous
    15:59 print". ``None`` when either bar is missing.
    """
    sessions = sessions_for(tape)
    prev = sessions.previous(day)
    if prev is None or _session(day) is None:
        return None
    i_c = tape.index_of(_last_regular_minute(day))
    i_p = tape.index_of(_last_regular_minute(prev))
    if i_c < 0 or i_p < 0:
        return None
    return float((tape.close[i_c] / tape.close[i_p] - 1.0) * 100.0)


# ============================================================ calendar helpers
@dataclass(frozen=True)
class _Marker:
    label: str
    release_date: dt.date
    session: dt.date | None
    when: dt.datetime | None


def _markers(events: Iterable[CalendarEvent],
             others: Iterable[OtherAnnouncement]) -> list[tuple[Any, _Marker]]:
    out: list[tuple[Any, _Marker]] = []
    for e in events:
        out.append((e, _Marker(f"{e.label} ({e.release_date})", e.release_date,
                               reacting_session(e), e.when if e.time_known else None)))
    for o in others:
        d = o.when.date()
        out.append((o, _Marker(f"{o.label} ({d})", d, _announcement_session(o), o.when)))
    return out


def _announcement_session(o: OtherAnnouncement) -> dt.date:
    session = _session(o.when.date())
    if session is not None and o.when < session.close:
        return o.when.date()
    return next_session(o.when.date())


def find_collisions(events: Sequence[CalendarEvent],
                    others: Sequence[OtherAnnouncement] = ()) -> dict[CalendarEvent, list[str]]:
    """Events that share a release date, a reacting session, or 24 hours with another.

    A collision is mutual: both members are returned. Another event's own label is
    listed so the report can name it (two of the four deliveries mornings in the
    1 Oct study fell on a jobs-report day).
    """
    marks = _markers(events, others)
    out: dict[CalendarEvent, list[str]] = {}
    for i, (a, ma) in enumerate(marks):
        if not isinstance(a, CalendarEvent):
            continue
        hits: list[str] = []
        for j, (_, mb) in enumerate(marks):
            if i == j:
                continue
            if (ma.release_date == mb.release_date
                    or (ma.session is not None and ma.session == mb.session)
                    or (ma.when is not None and mb.when is not None
                        and abs(ma.when - mb.when) < dt.timedelta(hours=24))):
                hits.append(mb.label)
        if hits:
            out[a] = sorted(hits)
    return out


def dirty_dates(events: Iterable[CalendarEvent], absent: Iterable[AbsentExpected],
                others: Iterable[OtherAnnouncement]) -> frozenset[dt.date]:
    """Sessions that are not ordinary days: every listed event's date and reacting
    session, every expected-but-absent release and its actual date, every non-rate
    announcement. A control pool contains none of them."""
    dirty: set[dt.date] = set()
    for e in events:
        dirty.add(e.release_date)
        session = reacting_session(e)
        if session is not None:
            dirty.add(session)
    for a in absent:
        dirty.add(a.expected_date)
        if a.actual_date is not None:
            dirty.add(a.actual_date)
    for o in others:
        dirty.add(o.when.date())
        dirty.add(_announcement_session(o))
    return frozenset(dirty)


def existing_windows() -> dict[str, dict[str, Any]]:
    """The no-new-position window each kind has today, read from ``tbot.data.events``.

    Imported, never retyped. ``before_minutes`` and ``after_minutes`` are measured
    from the event's own minute.
    """
    from tbot.data.events import MACRO_SCHEDULE, TSLA_SCHEDULE  # lazy: pulls the news module

    wanted = {
        "fomc": ("MACRO_SCHEDULE", [e for e in MACRO_SCHEDULE if e.name.startswith("FOMC")]),
        "cpi": ("MACRO_SCHEDULE", [e for e in MACRO_SCHEDULE if e.name.startswith("CPI")]),
        "jobs": ("MACRO_SCHEDULE", [e for e in MACRO_SCHEDULE
                                    if e.name.startswith("jobs report")]),
        "deliveries": ("TSLA_SCHEDULE", [e for e in TSLA_SCHEDULE if e.kind == "deliveries"]),
        "earnings": ("TSLA_SCHEDULE", [e for e in TSLA_SCHEDULE if e.kind == "earnings"]),
    }
    out: dict[str, dict[str, Any]] = {}
    for kind, (table, entries) in wanted.items():
        spans = set()
        for e in entries:
            start, end = e.window()
            spans.add(((e.when - start).total_seconds() / 60.0,
                       (end - e.when).total_seconds() / 60.0))
        if not spans:
            out[kind] = {"before_minutes": None, "after_minutes": None,
                         "source": f"tbot.data.events.{table}: no entry"}
            continue
        before, after = sorted(spans)[0]
        out[kind] = {"before_minutes": before, "after_minutes": after,
                     "source": f"tbot.data.events.{table} ({len(entries)} entries"
                               + ("" if len(spans) == 1 else ", windows differ: first shown")
                               + ")"}
    return out


# ============================================================ statistics
def label_for(n: int) -> str:
    """``INSUFFICIENT`` below the floor, else ``DESCRIPTION``. Only a pre-registered
    test that passes every gate is ever upgraded to ``FINDING``."""
    return INSUFFICIENT if n < MIN_SAMPLE else DESCRIPTION


def _half_floor() -> int:
    return MIN_SAMPLE // 2


def _rng(name: str) -> np.random.Generator:
    return np.random.default_rng([BOOTSTRAP_SEED, zlib.crc32(name.encode())])


def _num(x: float | None, digits: int = 4) -> float | None:
    if x is None or not math.isfinite(x):
        return None
    return round(float(x), digits)


def _p(x: float | None) -> float | None:
    if x is None or not math.isfinite(x):
        return None
    return float(f"{x:.6g}")


def _normal_sf(z: float) -> float:
    return 0.5 * math.erfc(z / math.sqrt(2.0))


def holm_adjust(pvalues: dict[str, float | None]) -> dict[str, float | None]:
    """Holm's step-down adjustment over the whole family.

    A ``None`` (a test that could not be run) stays in the family as a p of 1, so
    the family size is never reduced, and gets no adjusted value.
    """
    m = len(pvalues)
    ranked = sorted(pvalues.items(), key=lambda kv: (1.0 if kv[1] is None else kv[1], kv[0]))
    out: dict[str, float | None] = {}
    running = 0.0
    for rank, (key, p) in enumerate(ranked):
        if p is None:
            out[key] = None
            continue
        running = max(running, min(1.0, (m - rank) * p))
        out[key] = running
    return out


@dataclass
class Paired:
    """Per-event values with their controls, for one measure."""

    x: np.ndarray
    m: np.ndarray                       # median of the event's own controls
    u: np.ndarray                       # rank of the event among its controls, in [0, 1]
    k: np.ndarray                       # number of controls behind each event
    dates: list[dt.date]
    ids: list[int] = field(default_factory=list)    # position of each event in the input

    @property
    def n(self) -> int:
        return int(self.x.shape[0])

    def only(self, keep: set[int]) -> Paired:
        """The same measure restricted to the events whose input position is in ``keep``."""
        sel = [i for i, pos in enumerate(self.ids) if pos in keep]
        return Paired(self.x[sel], self.m[sel], self.u[sel], self.k[sel],
                      [self.dates[i] for i in sel], [self.ids[i] for i in sel])


def _paired(obs: Sequence[MinuteObs], fn: Callable[[Window], float | None]) -> Paired:
    xs: list[float] = []
    ms: list[float] = []
    us: list[float] = []
    ks: list[int] = []
    dates: list[dt.date] = []
    ids: list[int] = []
    for pos, o in enumerate(obs):
        x = fn(o.window)
        if x is None or not math.isfinite(x):
            continue
        cs_raw = [fn(c) for c in o.controls]
        cs = np.array([c for c in cs_raw if c is not None and math.isfinite(c)], dtype=float)
        if cs.shape[0] < CONTROL_MIN:
            continue
        xs.append(x)
        ms.append(float(np.median(cs)))
        us.append(float(((cs < x).sum() + 0.5 * (cs == x).sum()) / cs.shape[0]))
        ks.append(int(cs.shape[0]))
        dates.append(o.event.release_date)
        ids.append(pos)
    return Paired(np.array(xs), np.array(ms), np.array(us), np.array(ks), dates, ids)


def _premium(x: np.ndarray, m: np.ndarray, name: str) -> dict[str, Any]:
    """Ratio of the events' median to the median of their controls' medians."""
    n = int(x.shape[0])
    med_x, med_m = float(np.median(x)), float(np.median(m))
    out: dict[str, Any] = {"median": _num(med_x), "controls_median": _num(med_m),
                           "premium": None, "interval90": None,
                           "multiple_of_controls_median": None}
    if med_m > 0:
        out["premium"] = _num(med_x / med_m)
    with np.errstate(divide="ignore", invalid="ignore"):
        mult = x / m
    mult = mult[np.isfinite(mult)]
    if mult.shape[0]:
        out["multiple_of_controls_median"] = _num(float(np.median(mult)))
    if n >= 2 and med_m > 0:
        idx = _rng(name).integers(0, n, size=(BOOTSTRAP_B, n))
        mx, mm = np.median(x[idx], axis=1), np.median(m[idx], axis=1)
        with np.errstate(divide="ignore", invalid="ignore"):
            ratio = np.where(mm > 0, mx / mm, np.nan)
        ratio = ratio[np.isfinite(ratio)]
        if ratio.shape[0]:
            lo, hi = np.percentile(ratio, INTERVAL)
            out["interval90"] = [_num(float(lo)), _num(float(hi))]
    return out


def _insufficient(n: int) -> dict[str, Any]:
    return {"n": n, "label": INSUFFICIENT, "floor": MIN_SAMPLE}


def _abs_cell(paired: Paired, name: str) -> dict[str, Any]:
    """A premium cell on an absolute value. Below the floor it shows n and nothing else."""
    n = paired.n
    if n < MIN_SAMPLE:
        return _insufficient(n)
    return {"n": n, "label": DESCRIPTION, **_premium(paired.x, paired.m, name)}


def _signed_cell(values: list[float]) -> dict[str, Any]:
    n = len(values)
    if n < MIN_SAMPLE:
        return _insufficient(n)
    a = np.array(values)
    return {"n": n, "label": DESCRIPTION, "median_bp": _num(float(np.median(a))),
            "mean_bp": _num(float(a.mean())), "median_abs_bp": _num(float(np.median(np.abs(a))))}


# ------------------------------------------------------------ per-event observations
@dataclass
class MinuteObs:
    event: CalendarEvent
    window: Window
    controls: list[Window]


@dataclass
class DayObs:
    event: CalendarEvent
    session: dt.date
    day: Day
    controls: list[Day]
    group: str


@dataclass
class Rec:
    """What the study decided about one calendar event."""

    event: CalendarEvent
    collision: list[str] = field(default_factory=list)
    minute_reason: str | None = None
    day_reason: str | None = None
    minute: MinuteObs | None = None
    day: DayObs | None = None


def _day_group(event: CalendarEvent) -> str:
    if event.kind == "deliveries":
        return ("released_on_a_non_trading_day" if event.session_closed
                else "released_on_a_trading_day")
    return "all"


def _minute_controls(cache: WindowCache, sessions: Sessions, event_day: dt.date, hh: int,
                     mm: int, dirty: frozenset[dt.date]) -> list[Window]:
    """Previous 40 sessions, minus dirty days and early closes, measured at the same clock."""
    out: list[Window] = []
    for d in sessions.before(event_day, CONTROL_LOOKBACK):
        session = _session(d)
        if d in dirty or session is None or session.is_early_close:
            continue
        w = cache.at(et_minute(d, hh, mm))
        if w.ok:
            out.append(w)
    return out


def _day_controls(tape: Tape, sessions: Sessions, target: Day, dirty: frozenset[dt.date],
                  memo: dict[dt.date, Day]) -> list[Day]:
    """Walk back to 40 clean sessions of the same night class (one night, or more)."""
    out: list[Day] = []
    for d in sessions.before(target.day, DAY_LOOKBACK_MAX):
        session = _session(d)
        if d in dirty or session is None or session.is_early_close:
            continue
        got = memo.get(d)
        if got is None:
            got = memo[d] = measure_day(tape, sessions, d)
        if got.ok and got.multi_night == target.multi_night:
            out.append(got)
            if len(out) == CONTROL_LOOKBACK:
                break
    return out


# ------------------------------------------------------------ the pre-registered tests
def _rank_test(paired: Paired) -> tuple[float, float, np.ndarray]:
    """``(z, one-sided p of 'above', per-event contribution)`` for the rank statistic."""
    contrib = paired.u - 0.5
    var = (paired.k + 2.0) / (12.0 * paired.k)
    z = float(contrib.sum() / math.sqrt(float(var.sum())))
    return z, _normal_sf(z), contrib


def _cont_flags(w: Window) -> float | None:
    """1.0 if sign r(5) equals sign (P(35) - P(5)), 0.0 if not, None if either is flat."""
    assert w.logp is not None
    a = w.logp[CONT_FIRST] - w.logp[0]
    b = w.logp[CONT_FIRST + CONT_NEXT] - w.logp[CONT_FIRST]
    if a == 0 or b == 0:
        return None
    return 1.0 if (a > 0) == (b > 0) else 0.0


def _cont_test(obs: Sequence[MinuteObs]) -> tuple[int, float | None, float | None,
                                                   list[tuple[dt.date, float, float]]]:
    """``(n, z, two-sided p, per-event (date, c, q))``.

    ``c`` is the event's indicator and ``q`` its controls' share, so under "the event
    is an ordinary day" ``c - q`` has mean 0 and variance ``q (1 - q)``.
    """
    rows: list[tuple[dt.date, float, float]] = []
    for o in obs:
        c = _cont_flags(o.window)
        if c is None:
            continue
        flags = [f for f in (_cont_flags(w) for w in o.controls) if f is not None]
        if len(flags) < CONTROL_MIN:
            continue
        rows.append((o.event.release_date, c, sum(flags) / len(flags)))
    n = len(rows)
    var = sum(q * (1.0 - q) for _, _, q in rows)
    if n == 0 or var <= 0:
        return n, None, None, rows
    z = sum(c - q for _, c, q in rows) / math.sqrt(var)
    return n, z, min(1.0, 2.0 * _normal_sf(abs(z))), rows


def _halves(dates: list[dt.date], contrib: np.ndarray) -> list[dict[str, Any]]:
    """The effect's sign in each half of the events split at their median date."""
    order = sorted(range(len(dates)), key=lambda i: dates[i])
    cut = len(order) // 2
    out = []
    for part in (order[:cut], order[cut:]):
        s = float(sum(contrib[i] for i in part))
        out.append({"n": len(part), "sign": (s > 0) - (s < 0),
                    "first": dates[part[0]].isoformat() if part else None,
                    "last": dates[part[-1]].isoformat() if part else None})
    return out


def _family_entry(kind: str, number: int, n: int, z: float | None, p: float | None,
                  dates: list[dt.date], contrib: np.ndarray) -> dict[str, Any]:
    entry: dict[str, Any] = {"id": f"{kind}.P{number}", "kind": kind, "test": f"P{number}",
                             "description": _TEST_TEXT[number], "n": n,
                             "floor": MIN_SAMPLE, "z": None, "raw_p": None,
                             "adjusted_p": None, "halves": None, "label": INSUFFICIENT}
    if n < MIN_SAMPLE or z is None or p is None:
        return entry
    total = float(contrib.sum())
    entry.update(z=_num(z), raw_p=_p(p), halves=_halves(dates, contrib),
                 direction=(total > 0) - (total < 0), label=DESCRIPTION)
    return entry


def _finalize_family(entries: list[dict[str, Any]]) -> None:
    """Holm over the whole family, then the FINDING gate. Mutates ``entries``."""
    adjusted = holm_adjust({e["id"]: e["raw_p"] for e in entries})
    for e in entries:
        adj = adjusted[e["id"]]
        e["adjusted_p"] = _p(adj)
        if e["label"] == INSUFFICIENT or adj is None:
            continue
        halves = e["halves"] or []
        e["halves_ok"] = (len(halves) == 2 and all(h["n"] >= _half_floor() for h in halves)
                          and all(h["sign"] == e["direction"] and h["sign"] != 0
                                  for h in halves))
        e["label"] = FINDING if (adj < ALPHA and e["halves_ok"]) else DESCRIPTION
        if adj < ALPHA and not e["halves_ok"]:
            e["note"] = "adjusted p below 0.05 but not the same sign in both halves: not a finding"


def _prereg(kind: str, obs: Sequence[MinuteObs]) -> list[dict[str, Any]]:
    out = []
    for number, fn in ((1, lambda w: abs(w.r(15))), (2, lambda w: w.range_bp)):
        pr = _paired(obs, fn)
        if pr.n:                    # the floor is enforced once, in _family_entry
            z, p, contrib = _rank_test(pr)
            out.append(_family_entry(kind, number, pr.n, z, p, pr.dates, contrib))
        else:
            out.append(_family_entry(kind, number, pr.n, None, None, [], np.array([])))
    n, z, p, rows = _cont_test(obs)
    contrib = np.array([c - q for _, c, q in rows])
    out.append(_family_entry(kind, 3, n, z, p, [d for d, _, _ in rows], contrib))
    return out


# ------------------------------------------------------------ per-kind tables
def _horizon_table(obs: Sequence[MinuteObs], kind: str) -> dict[str, Any]:
    table: dict[str, Any] = {}
    for k in HORIZONS:
        pr = _paired(obs, lambda w, k=k: abs(w.r(k)))
        cell = _abs_cell(pr, f"{kind}.abs_r{k}")
        if cell["label"] != INSUFFICIENT:
            signed = np.array([obs[i].window.r(k) for i in pr.ids])
            cell["median_signed_bp"] = _num(float(np.median(signed)))
            cell["mean_signed_bp"] = _num(float(signed.mean()))
        table[str(k)] = cell
    return table


def _volume_cell(obs: Sequence[MinuteObs], kind: str) -> dict[str, Any]:
    pr = _paired(obs, lambda w: w.volume5)
    return _abs_cell(pr, f"{kind}.volume5")


def _range_cell(obs: Sequence[MinuteObs], kind: str) -> dict[str, Any]:
    return _abs_cell(_paired(obs, lambda w: w.range_bp), f"{kind}.range30")


def _continuation_cell(obs: Sequence[MinuteObs]) -> dict[str, Any]:
    n, _, _, rows = _cont_test(obs)
    if n < MIN_SAMPLE:
        return _insufficient(n)
    return {"n": n, "label": DESCRIPTION, "share": _num(sum(c for _, c, _ in rows) / n),
            "controls_share": _num(sum(q for _, _, q in rows) / n)}


def _decay(obs: Sequence[MinuteObs], kind: str,
           after_minutes: float | None = None) -> dict[str, Any]:
    """The premium of the move inside each 5-minute slice, +5 to +120.

    One sample for the whole curve: only events measurable at every slice (and whose
    window is clean to +120) are used, so the curve is not 24 different samples.
    ``after_minutes`` is the bot's window after the event; the excess inside it is
    measured on the same sample (:func:`_excess_inside`).
    """
    usable = [o for o in obs if o.window.late_ok]
    per_step = {k: _paired(usable, lambda w, k=k: abs(w.step(k)) if w.late_ok or k <= 60
                           else None) for k in DECAY_STEPS}
    common: set[int] | None = None
    for pr in per_step.values():
        common = set(pr.ids) if common is None else common & set(pr.ids)
    per_step = {k: pr.only(common or set()) for k, pr in per_step.items()}
    n = per_step[DECAY_STEPS[0]].n
    out: dict[str, Any] = {
        "n": n, "label": label_for(n),
        "basis": "premium of the absolute move inside each 5-minute slice",
        "steps": [], "settled_at_minute": None, "settled_interval90": None}
    if n < MIN_SAMPLE:
        out["floor"] = MIN_SAMPLE
        return out
    prem: list[float | None] = []
    for k in DECAY_STEPS:
        pr = per_step[k]
        cell = _abs_cell(pr, f"{kind}.step{k}")
        out["steps"].append({"minute": k, "n": pr.n, "premium": cell.get("premium"),
                             "interval90": cell.get("interval90"),
                             "median_bp": cell.get("median"),
                             "controls_median_bp": cell.get("controls_median")})
        prem.append(cell.get("premium"))
    out["settled_at_minute"] = _settled_at(prem)
    out["first_at_or_below_minute"] = _first_at_or_below(prem)
    out["settled_interval90"] = _settled_interval(per_step, kind)
    out["excess"] = _excess_inside(per_step, after_minutes, kind)
    return out


def _first_at_or_below(prem: Sequence[float | None]) -> int | None:
    """The first slice end whose premium is at or below 1.25, whether or not it stays."""
    for k, v in zip(DECAY_STEPS, prem, strict=True):
        if v is not None and v <= SETTLED_PREMIUM:
            return k
    return None


def _settled_at(prem: Sequence[float | None]) -> int | None:
    """First slice end after which every premium is at or below 1.25 (None: not by +120)."""
    settled: int | None = None
    for k, v in zip(DECAY_STEPS, prem, strict=True):
        if v is None or v > SETTLED_PREMIUM:
            settled = None
        elif settled is None:
            settled = k
    return settled


def _settled_interval(per_step: dict[int, Paired], kind: str) -> list[int | None] | None:
    """90% bootstrap interval of the settling minute, resampling events. ``None``
    entries mean the premium had not settled by +120 in that share of replicates."""
    sizes = {pr.n for pr in per_step.values()}
    if len(sizes) != 1:
        return None
    n = sizes.pop()
    if n < 2:
        return None
    idx = _rng(f"{kind}.settle").integers(0, n, size=(min(BOOTSTRAP_B, 1000), n))
    ratios = []
    for k in DECAY_STEPS:
        pr = per_step[k]
        mx, mm = np.median(pr.x[idx], axis=1), np.median(pr.m[idx], axis=1)
        with np.errstate(divide="ignore", invalid="ignore"):
            ratios.append(np.where(mm > 0, mx / mm, np.nan))
    grid = np.vstack(ratios).T
    times = []
    for row in grid:
        times.append(_settled_at([None if not math.isfinite(v) else float(v) for v in row]))
    reached = sorted(t for t in times if t is not None)
    if len(reached) < 0.9 * len(times):
        return [None if len(reached) < 0.05 * len(times) else reached[0], None]
    lo = int(np.percentile(reached, INTERVAL[0]))
    hi = int(np.percentile(reached, INTERVAL[1]))
    return [lo, hi]


def _replicate_shares(boot: np.ndarray, inside: np.ndarray) -> np.ndarray:
    """The inside-the-window share of each bootstrap replicate whose total excess is
    positive. A replicate with no excess has no share; dividing by its near-zero or
    negative total would put a wild value in the interval's tail."""
    totals = boot.sum(axis=0)
    valid = totals > 0
    return boot[inside].sum(axis=0)[valid] / totals[valid]


def _excess_inside(per_step: dict[int, Paired], after_minutes: float | None,
                   kind: str) -> dict[str, Any]:
    """The share of the excess movement that lies inside the bot's window, with an interval.

    The excess of a 5-minute slice is the events' median ``|move|`` less the median of
    their controls', in basis points. It is SIGNED: a slice where the events moved
    less than the controls counts negative. Truncating each slice at zero (what this
    function once did) turned the noise of the quiet slices after the window into
    positive excess and read 70 percent for a CPI share that is nearer 88: see
    ``test_the_noise_after_the_window_was_counted_as_excess_after_it``.

    The share is quoted only when the TOTAL excess is positive at the 5th percentile of
    a bootstrap that resamples events (the same resample for every slice); otherwise
    there is no excess to apportion and the share is ``None``, never a ratio of noise.
    The share's own 90% interval comes from the same replicates.
    """
    out: dict[str, Any] = {
        "basis": "signed: events' median |move| less controls' median, summed over the "
                 "5-minute slices; share = inside the bot's window / all slices to +120",
        "total_bp": None, "total_interval90": None,
        "share_inside_window": None, "share_interval90": None}
    sizes = {pr.n for pr in per_step.values()}
    if after_minutes is None or len(sizes) != 1:
        return out
    n = sizes.pop()
    if n < 2:
        return out
    inside = np.array([k <= after_minutes for k in DECAY_STEPS])
    excess = np.array([float(np.median(per_step[k].x) - np.median(per_step[k].m))
                       for k in DECAY_STEPS])
    total = float(excess.sum())
    idx = _rng(f"{kind}.excess").integers(0, n, size=(BOOTSTRAP_B, n))
    boot = np.vstack([np.median(per_step[k].x[idx], axis=1)
                      - np.median(per_step[k].m[idx], axis=1) for k in DECAY_STEPS])
    boot_total = boot.sum(axis=0)                                # steps by replicates
    lo, hi = np.percentile(boot_total, INTERVAL)
    out["total_bp"] = _num(total, 2)
    out["total_interval90"] = [_num(float(lo), 2), _num(float(hi), 2)]
    if total <= 0 or lo <= 0:
        return out
    out["share_inside_window"] = _num(float(excess[inside].sum()) / total)
    s_lo, s_hi = np.percentile(_replicate_shares(boot, inside), INTERVAL)
    out["share_interval90"] = [_num(float(s_lo)), _num(float(s_hi))]
    return out


def _facing(decay: dict[str, Any], window: dict[str, Any]) -> dict[str, Any]:
    """The measured decay beside the window the bot has today. Fact beside fact."""
    excess = decay.get("excess") or {}
    return {"existing_window": window, "settled_at_minute": decay.get("settled_at_minute"),
            "settled_interval90": decay.get("settled_interval90"),
            "first_at_or_below_minute": decay.get("first_at_or_below_minute"),
            "excess_share_inside_window": excess.get("share_inside_window"),
            "excess_share_interval90": excess.get("share_interval90"),
            "excess_total_bp": excess.get("total_bp"),
            "excess_total_interval90": excess.get("total_interval90"),
            "sentence": NOT_A_RECOMMENDATION}


def _legs(kind_recs: Sequence[Rec]) -> dict[str, Any]:
    """Earnings: the after-hours reaction, the opening gap, and what follows it."""
    minute_obs = [r.minute for r in kind_recs if r.minute is not None]
    day_obs = [r.day for r in kind_recs if r.day is not None]
    legs: dict[str, Any] = {}
    for k in (5, 30, 60):
        legs[f"after_hours_r{k}"] = _signed_cell([o.window.r(k) for o in minute_obs])
    legs["gap_last_regular_print_to_next_open"] = _signed_cell([d.day.gap_bp for d in day_obs])
    legs["open_to_plus_30_minutes"] = _signed_cell(
        [d.day.open30_bp for d in day_obs if d.day.open30_bp is not None])
    legs["open_to_close"] = _signed_cell([d.day.oc_bp for d in day_obs])
    ah = {o.event.label: o.window.r(30) for o in minute_obs}
    pairs = [(ah[d.event.label], d.day.gap_bp) for d in day_obs if d.event.label in ah]
    n = len(pairs)
    cont: dict[str, Any] = _insufficient(n)
    if n >= MIN_SAMPLE:
        hits = sum(1 for a, g in pairs if a != 0 and g != 0 and (a > 0) == (g > 0))
        lo, hi = wilson_interval(hits, n)
        cont = {"n": n, "label": DESCRIPTION, "share": _num(hits / n),
                "wilson95": [_num(lo), _num(hi)]}
    legs["gap_continues_the_after_hours_direction"] = {
        "definition": "sign of the after-hours r(30) equals the sign of the gap",
        **cont}
    legs["note"] = NOT_PREREGISTERED
    return legs


def _day_tables(obs: Sequence[DayObs], kind: str) -> dict[str, Any]:
    """Day-level cells by group. Not pre-registered."""
    groups: dict[str, list[DayObs]] = {"all": list(obs)}
    for o in obs:
        if o.group != "all":
            groups.setdefault(o.group, []).append(o)
    out: dict[str, Any] = {}
    for name, members in groups.items():
        cells: dict[str, Any] = {}
        for measure, getter in (("gap_bp", lambda d: d.gap_bp), ("open_to_close_bp",
                                                                  lambda d: d.oc_bp),
                                ("close_to_close_bp", lambda d: d.cc_bp)):
            xs, ms = [], []
            for o in members:
                x = getter(o.day)
                cs = np.array([getter(c) for c in o.controls if getter(c) is not None])
                if x is None or cs.shape[0] < CONTROL_MIN:
                    continue
                xs.append(abs(x))
                ms.append(float(np.median(np.abs(cs))))
            cells[measure] = _abs_cell(
                Paired(np.array(xs), np.array(ms), np.array([]), np.array([]), []),
                f"{kind}.{name}.{measure}")
        out[name] = {"n_events": len(members), "cells": cells, "note": NOT_PREREGISTERED}
    return out


# ============================================================ the run
def _classify(events: Sequence[CalendarEvent], others: Sequence[OtherAnnouncement],
              absent: Sequence[AbsentExpected], tape: Tape, cache: WindowCache,
              sessions: Sessions) -> list[Rec]:
    collisions = find_collisions(events, others)
    dirty = dirty_dates(events, absent, others)
    day_memo: dict[dt.date, Day] = {}
    recs: list[Rec] = []
    for e in events:
        rec = Rec(e, collision=collisions.get(e, []))
        structural = None
        if e.status != HELD:
            structural = R_NOT_YET_HELD
        elif (e.outside_tape or not (tape.first_date <= e.release_date <= tape.last_date)):
            structural = R_OUTSIDE_TAPE
        elif e.delayed_from is not None:
            structural = R_DELAYED
        elif rec.collision:
            structural = R_COLLISION
        rec.minute_reason = rec.day_reason = structural
        if structural is None:
            _minute_level(rec, cache, sessions, dirty)
            _day_level(rec, tape, sessions, dirty, day_memo)
        recs.append(rec)
    return recs


def _minute_level(rec: Rec, cache: WindowCache, sessions: Sessions,
                  dirty: frozenset[dt.date]) -> None:
    e = rec.event
    if not e.time_known:
        rec.minute_reason = R_TIME_UNKNOWN
        return
    if e.session_closed:
        rec.minute_reason = R_NO_SESSION
        return
    window = cache.at(minute_of(e.when))
    if not window.ok:
        rec.minute_reason = R_UNMEASURABLE
        return
    controls = _minute_controls(cache, sessions, e.release_date, e.when.hour, e.when.minute,
                                dirty)
    if len(controls) < CONTROL_MIN:
        rec.minute_reason = R_UNMATCHED
        return
    rec.minute = MinuteObs(e, window, controls)


def _day_level(rec: Rec, tape: Tape, sessions: Sessions, dirty: frozenset[dt.date],
               memo: dict[dt.date, Day]) -> None:
    e = rec.event
    session = reacting_session(e)
    if session is None:
        rec.day_reason = R_REACTION_UNKNOWN
        return
    day = memo.get(session)
    if day is None:
        day = memo[session] = measure_day(tape, sessions, session)
    if day.status == R_SPLIT:
        rec.day_reason = R_SPLIT
        return
    if not day.ok:
        rec.day_reason = R_UNMEASURABLE
        return
    controls = _day_controls(tape, sessions, day, dirty, memo)
    if len(controls) < CONTROL_MIN:
        rec.day_reason = R_UNMATCHED
        return
    rec.day = DayObs(e, session, day, controls, _day_group(e))


def _counts(recs: Sequence[Rec], level: str) -> dict[str, Any]:
    """Eligible and left-out counts. Each event is counted once, under its first reason;
    ``excluded_by_year`` says WHEN they were lost (thin pre-markets cluster in 2018-19)."""
    reasons = Counter(getattr(r, f"{level}_reason") for r in recs)
    eligible = reasons.pop(None, 0)
    by_year: dict[str, dict[str, int]] = {}
    for r in recs:
        why = getattr(r, f"{level}_reason")
        if why is not None:
            year = str(r.event.release_date.year)
            by_year.setdefault(why, {})[year] = by_year.setdefault(why, {}).get(year, 0) + 1
    return {"calendar_rows": len(recs), "eligible": eligible,
            "excluded": dict(sorted(reasons.items())),
            "excluded_by_year": {k: dict(sorted(v.items())) for k, v in sorted(by_year.items())}}


def _tape_quality(tape: Tape, sessions: Sessions) -> tuple[dict[str, Any], list[str]]:
    expected = missing = 0
    splits: list[str] = []
    for d in sessions.days:
        if d < tape.first_date or d > tape.last_date:
            continue
        session = _session(d)
        assert session is not None
        lo = int(session.open.timestamp()) // 60
        hi = int(session.close.timestamp()) // 60
        have = int(np.searchsorted(tape.minute, hi) - np.searchsorted(tape.minute, lo))
        expected += hi - lo
        missing += (hi - lo) - have
        if measure_day(tape, sessions, d).status == R_SPLIT:
            splits.append(d.isoformat())
    return ({"regular_minutes_expected": expected, "regular_minutes_missing": missing,
             "missing_share": _num(missing / expected if expected else None, 6)}, splits)


def _anchors(tape: Tape) -> list[dict[str, Any]]:
    out = []
    for day, reference in ANCHORS:
        got = close_to_close_pct(tape, day)
        if got is None:
            continue
        out.append({"date": day.isoformat(), "close_to_close_pct": _num(got, 4),
                    "published_reference_pct": reference,
                    "difference_bp": _num((got - reference) * 100.0, 2)})
    return out


def run_study(tape: Tape, events: Sequence[CalendarEvent] = EVENTS,
              absent: Sequence[AbsentExpected] = ABSENT_EXPECTED,
              others: Sequence[OtherAnnouncement] = OTHER_ANNOUNCEMENTS, *,
              as_of: dt.datetime, inputs: dict[str, Any] | None = None) -> dict[str, Any]:
    """The whole study as a JSON-ready dict. Pure: it reads only its arguments."""
    if as_of.tzinfo is None:
        raise ValueError("as_of must be timezone-aware")
    sessions = sessions_for(tape)
    cache = WindowCache(tape)
    recs = _classify(events, others, absent, tape, cache, sessions)
    windows = existing_windows()
    quality, splits = _tape_quality(tape, sessions)

    kinds_out: dict[str, Any] = {}
    family: list[dict[str, Any]] = []
    for kind in KINDS:
        krecs = [r for r in recs if r.event.kind == kind]
        mobs = [r.minute for r in krecs if r.minute is not None]
        dobs = [r.day for r in krecs if r.day is not None]
        block: dict[str, Any] = {
            "calendar_rows": len(krecs),
            "counts": {"minute_level": _counts(krecs, "minute"),
                       "day_level": _counts(krecs, "day")},
            "collisions": [{"event": f"{r.event.label} ({r.event.release_date})",
                            "with": r.collision} for r in krecs if r.collision],
            "minute_level": {"n": len(mobs), "label": label_for(len(mobs)),
                             "horizons": _horizon_table(mobs, kind),
                             "range_30_minutes": _range_cell(mobs, kind),
                             "continuation": _continuation_cell(mobs),
                             "volume_first_5_minutes": _volume_cell(mobs, kind),
                             "decay": _decay(mobs, kind, windows[kind]["after_minutes"]),
                             "note": NOT_PREREGISTERED + " (the pre-registered cells are "
                                     "marked in 'preregistered')"},
            "day_level": _day_tables(dobs, kind),
        }
        block["facing_existing_window"] = _facing(block["minute_level"]["decay"],
                                                  windows[kind])
        if kind == "earnings":
            block["earnings_legs"] = _legs(krecs)
        entries = _prereg(kind, mobs)
        family.extend(entries)
        kinds_out[kind] = block
    _finalize_family(family)
    by_id = {e["id"]: e for e in family}
    for kind in KINDS:
        ml = kinds_out[kind]["minute_level"]
        for number, cell in ((1, ml["horizons"]["15"]), (2, ml["range_30_minutes"]),
                             (3, ml["continuation"])):
            entry = by_id[f"{kind}.P{number}"]
            cell["preregistered"] = entry["id"]
            cell["label"] = entry["label"]
            if entry["label"] == INSUFFICIENT:
                for key in [k for k in cell if k not in ("n", "label", "floor",
                                                         "preregistered")]:
                    del cell[key]
                cell["floor"] = MIN_SAMPLE
    return {
        "schema": SCHEMA,
        "as_of": as_of.astimezone(ET).isoformat(),
        "provenance": PROVENANCE,
        "not_a_recommendation": NOT_A_RECOMMENDATION,
        "inputs": inputs or {},
        "tape": {"first_date": tape.first_date.isoformat(),
                 "last_date": tape.last_date.isoformat(), "bars": len(tape),
                 **quality, "split_nights": splits},
        "parameters": {
            "horizons": list(HORIZONS), "decay_step": DECAY_STEP, "decay_max": DECAY_MAX,
            "control_lookback_sessions": CONTROL_LOOKBACK, "control_min": CONTROL_MIN,
            "carry_limit": CARRY_LIMIT, "sample_floor": MIN_SAMPLE,
            "half_floor": _half_floor(), "alpha": ALPHA, "bootstrap_resamples": BOOTSTRAP_B,
            "bootstrap_seed": BOOTSTRAP_SEED, "interval": "90% (5th to 95th percentile)",
            "settled_premium": SETTLED_PREMIUM},
        "reconciliation_with_1_october_study": _anchors(tape),
        "preregistered": {"method": "Holm", "alpha": ALPHA, "family_size": len(family),
                          "tests": family},
        "kinds": kinds_out,
    }


# ============================================================ fingerprint, writer
def study_code_digest() -> str:
    """SHA-256 of this file: new code recomputes the study even on unchanged inputs."""
    return hashlib.sha256(Path(__file__).read_bytes()).hexdigest()


DEPENDENCY_MODULES = ("tbot.market_calendar", "tbot.research.opra_cache",
                      "tbot.research.metrics", "tbot.research.event_calendar",
                      "tbot.compute.timeto")
"""Modules whose source decides a result without being this file: the exchange
sessions, the tape reader, the sample floor's home, the calendar's session helpers and
the market date."""
DEPENDENCY_PACKAGES = ("pandas_market_calendars", "numpy")
"""Libraries whose version decides a result: the exchange holidays and early closes."""


def _source_sha256(module: str) -> str:
    """SHA-256 of a module's source, found without importing it. An unreadable module
    gets a fresh random marker: an unknown input is never equal to a recorded one, so
    the study recomputes rather than call itself up to date on a guess."""
    try:
        spec = importlib.util.find_spec(module)
        if spec is not None and spec.origin:
            return hashlib.sha256(Path(spec.origin).read_bytes()).hexdigest()
    except (ImportError, ValueError, OSError):
        pass
    return "UNREADABLE-" + os.urandom(8).hex()


def _package_version(name: str) -> str:
    try:
        return importlib.metadata.version(name)
    except importlib.metadata.PackageNotFoundError:
        return "UNKNOWN-" + os.urandom(8).hex()


def dependency_digest() -> str:
    """One hash over the source of every module in :data:`DEPENDENCY_MODULES` and the
    version of every package in :data:`DEPENDENCY_PACKAGES`."""
    payload = {"modules": {m: _source_sha256(m) for m in DEPENDENCY_MODULES},
               "packages": {p: _package_version(p) for p in DEPENDENCY_PACKAGES}}
    return hashlib.sha256(json.dumps(payload, sort_keys=True).encode()).hexdigest()


def fingerprint(slices: Sequence[dict[str, Any]], calendar_hash: str | None = None,
                code_hash: str | None = None, *, windows: dict[str, Any] | None = None,
                floor: int | None = None, dependency_hash: str | None = None) -> str:
    """One hash over everything the result depends on: the tape files, the calendar,
    this code, the windows the bot has today (:func:`existing_windows`), the sample
    floor and the code and libraries this study leans on. Equal fingerprint, same
    result, nothing to recompute. A window edited in ``tbot.data.events`` changes the
    result's "beside the window the bot has today" comparison, so it changes this."""
    payload = {
        "schema": SCHEMA,
        "slices": sorted((s["name"], s["size_bytes"], s["first"], s["last"]) for s in slices),
        "calendar": calendar_hash or calendar_digest(),
        "code": code_hash or study_code_digest(),
        "bot_windows": existing_windows() if windows is None else windows,
        "sample_floor": MIN_SAMPLE if floor is None else floor,
        "dependencies": dependency_hash or dependency_digest(),
    }
    return hashlib.sha256(json.dumps(payload, sort_keys=True).encode()).hexdigest()


def write_text_atomically(path: Path | str, text: str) -> None:
    """Temp file in the same directory, flushed, then renamed over the target.

    A reader sees the old file or the new one, never half of either; a failure
    leaves the old file untouched and no temp file behind.
    """
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(prefix=target.name + ".", suffix=".tmp", dir=target.parent)
    try:
        with os.fdopen(fd, "w") as fh:
            fh.write(text)
            fh.flush()
            os.fsync(fh.fileno())
        os.chmod(tmp, 0o644)
        os.replace(tmp, target)
    except BaseException:
        with contextlib.suppress(OSError):
            os.unlink(tmp)
        raise


# ============================================================ rendering
_KIND_TITLE = {"deliveries": "Tesla deliveries", "earnings": "Tesla earnings",
               "fomc": "FOMC decisions", "cpi": "CPI (BLS)", "jobs": "Jobs report (BLS)"}


def _fmt(v: Any, digits: int = 2) -> str:
    if v is None:
        return "n/a"
    if isinstance(v, float):
        return f"{v:.{digits}f}"
    return str(v)


def _interval(v: Any) -> str:
    return "n/a" if not v else f"{_fmt(v[0])} to {_fmt(v[1])}"


def _esc(cell: Any) -> str:
    """A table cell with its pipes escaped, so ``|r(15)|`` cannot split a column."""
    return str(cell).replace("|", "\\|")


def _table(lines: list[str], header: Sequence[str], rows: Sequence[Sequence[Any]],
           *, preregistered: bool = False, note: str = NOT_PREREGISTERED) -> None:
    lines.append(f"> Provenance: {PROVENANCE}.")
    if not preregistered:
        lines.append(f"> {note}.")
    lines.append("")
    lines.append("| " + " | ".join(_esc(h) for h in header) + " |")
    lines.append("|" + "|".join("---" for _ in header) + "|")
    for row in rows:
        lines.append("| " + " | ".join(_esc(c) for c in row) + " |")
    lines.append("")


def _years(counts: dict[str, Any], reason: str) -> str:
    """``" (2018 3, 2019 10)"`` for the reasons that are about the tape, else nothing."""
    if reason not in (R_UNMEASURABLE, R_UNMATCHED):
        return ""
    by_year = counts.get("excluded_by_year", {}).get(reason, {})
    return " (" + ", ".join(f"{y} {n}" for y, n in by_year.items()) + ")" if by_year else ""


def _marked(name: str, cell: dict[str, Any]) -> str:
    return f"{name} [{cell['preregistered']}]" if cell.get("preregistered") else name


def _cell_row(name: str, cell: dict[str, Any]) -> list[Any]:
    if cell.get("label") == INSUFFICIENT:
        floor = cell.get("floor", MIN_SAMPLE)
        why = (f"n {cell['n']} is below the floor of {floor}" if cell["n"] < floor
               else "the test could not be run (no variation)")
        return [name, cell["n"], INSUFFICIENT, why, "", "", ""]
    return [name, cell.get("n"), cell.get("label"), _fmt(cell.get("median")),
            _fmt(cell.get("controls_median")),
            _fmt(cell.get("premium")), _interval(cell.get("interval90"))]


def _excess_sentence(fw: dict[str, Any]) -> str:
    """The share of the excess movement inside the bot's window, with its interval, or
    the reason there is none to quote."""
    share = fw.get("excess_share_inside_window")
    if share is not None:
        return (f"; share of the excess movement inside that window {_fmt(share, 2)} "
                f"(90% interval {_interval(fw.get('excess_share_interval90'))})")
    total = fw.get("excess_total_interval90")
    if total is None:
        return ""
    return ("; no share of the excess movement is quoted: the total excess over the "
            f"controls, 90% interval {_interval(total)} bp, does not stay above zero")


def render_markdown(result: dict[str, Any]) -> str:
    """The result as Markdown. Tables only from the JSON; fixed headings and sentences."""
    L: list[str] = []
    L.append("# Historical event study")
    L.append("")
    L.append(f"Provenance: {result['provenance']}. As of {result['as_of']}. "
             f"Result: {result['not_a_recommendation']}.")
    L.append("")
    L.append("**Descriptions are not findings.** A finding needs a pre-registered test, "
             "a sample at the floor, a Holm-adjusted p below 0.05 and the same sign in "
             "both halves. A cell below the floor shows its n and no number.")
    L.append("")
    tape = result["tape"]
    L.append("## Inputs")
    L.append("")
    _table(L, ["what", "value"], [
        ["tape", f"{tape['first_date']} to {tape['last_date']}, {tape['bars']:,} one-minute bars"],
        ["regular-session minutes without a print",
         f"{tape['regular_minutes_missing']:,} of {tape['regular_minutes_expected']:,} "
         f"({_fmt((tape['missing_share'] or 0) * 100, 3)}%), carried and counted"],
        ["split nights left out", ", ".join(tape["split_nights"]) or "none"],
        ["sample floor", result["parameters"]["sample_floor"]],
        ["controls", f"previous {result['parameters']['control_lookback_sessions']} clean "
                     f"sessions, at least {result['parameters']['control_min']}"],
    ])
    recon = result.get("reconciliation_with_1_october_study") or []
    if recon:
        L.append("### Reconciliation with the 1 October study")
        L.append("")
        _table(L, ["date", "close to close %", "reference %", "difference bp"],
               [[r["date"], _fmt(r["close_to_close_pct"]), _fmt(r["published_reference_pct"]),
                 _fmt(r["difference_bp"])] for r in recon])
    pre = result["preregistered"]
    L.append("## The pre-registered family")
    L.append("")
    L.append(f"{pre['family_size']} tests, {pre['method']} at {pre['alpha']}. A test below the "
             "floor stays in the family and is INSUFFICIENT.")
    L.append("")
    _table(L, ["id", "test", "n", "z", "raw p", "adjusted p", "halves", "label"],
           [[t["id"], t["description"], t["n"], _fmt(t["z"]), _fmt(t["raw_p"], 4),
             _fmt(t["adjusted_p"], 4),
             "n/a" if not t["halves"] else " / ".join(
                 f"{h['n']} ({'+' if h['sign'] > 0 else '-' if h['sign'] < 0 else '0'})"
                 for h in t["halves"]), t["label"]] for t in pre["tests"]],
           preregistered=True)
    for kind in KINDS:
        b = result["kinds"][kind]
        L.append(f"## {_KIND_TITLE[kind]}")
        L.append("")
        c = b["counts"]
        _table(L, ["level", "calendar rows", "eligible", "left out, by reason"],
               [[lvl.replace("_", " "), c[lvl]["calendar_rows"], c[lvl]["eligible"],
                 ", ".join(f"{k} {v}" + _years(c[lvl], k) for k, v in c[lvl]["excluded"].items())
                 or "none"]
                for lvl in ("minute_level", "day_level")])
        ml = b["minute_level"]
        L.append("### Minute level, bp of the underlying (the premium is the events' median "
                 "absolute move over the controls')")
        L.append("")
        rows = [_cell_row(_marked(f"|r({k})|", ml["horizons"][str(k)]), ml["horizons"][str(k)])
                for k in HORIZONS]
        rows.append(_cell_row(_marked("30-minute range", ml["range_30_minutes"]),
                              ml["range_30_minutes"]))
        rows.append(_cell_row("volume, first 5 minutes (shares)", ml["volume_first_5_minutes"]))
        _table(L, ["measure", "n", "label", "events' median", "controls' median", "premium",
                   "90% interval"], rows,
               note="rows marked [id] belong to the pre-registered family above. Every other "
                    "row: " + NOT_PREREGISTERED)
        cont = ml["continuation"]
        L.append(f"Continuation of the first 5 minutes over the next 30 [{cont['preregistered']}]: "
                 f"label {cont['label']}, "
                 + (f"n {cont['n']} is below the floor of {cont.get('floor', MIN_SAMPLE)}."
                    if cont["label"] == INSUFFICIENT else
                    f"share {_fmt(cont['share'], 3)} against the controls' "
                    f"{_fmt(cont['controls_share'], 3)} (n {cont['n']})."))
        L.append("")
        dec = ml["decay"]
        if dec["label"] == INSUFFICIENT:
            L.append(f"Decay curve: INSUFFICIENT, n {dec['n']} is below the floor of "
                     f"{dec.get('floor', MIN_SAMPLE)}.")
            L.append("")
        else:
            _table(L, ["minute", "n", "premium", "90% interval"],
                   [[s["minute"], s["n"], _fmt(s["premium"]), _interval(s["interval90"])]
                    for s in dec["steps"]])
        fw = b["facing_existing_window"]
        w = fw["existing_window"]
        settled = fw["settled_at_minute"]
        L.append(f"Beside the window the bot has today ({_fmt(w['before_minutes'], 0)} minutes "
                 f"before to {_fmt(w['after_minutes'], 0)} after; {w['source']}): the premium "
                 + ("is not measured (INSUFFICIENT)" if dec["label"] == INSUFFICIENT else
                    (f"stays at or below {SETTLED_PREMIUM} from minute {_fmt(settled, 0)}"
                     if settled is not None else
                     f"does not stay at or below {SETTLED_PREMIUM} through +120")
                    + (f" (first at or below it at minute "
                       f"{_fmt(fw['first_at_or_below_minute'], 0)})"
                       if fw["first_at_or_below_minute"] is not None else "")
                    + _excess_sentence(fw))
                 + f". {fw['sentence']}.")
        L.append("")
        if "earnings_legs" in b:
            legs = b["earnings_legs"]
            L.append("### After-close legs")
            L.append("")
            rows = []
            for name, cell in legs.items():
                if not isinstance(cell, dict) or "label" not in cell:
                    continue
                if cell["label"] == INSUFFICIENT:
                    rows.append([name, cell["n"], INSUFFICIENT, "", "", ""])
                elif "share" in cell:
                    rows.append([name, cell["n"], cell["label"], "", "",
                                 f"share {_fmt(cell['share'], 3)}"])
                else:
                    rows.append([name, cell["n"], cell["label"], _fmt(cell["median_bp"]),
                                 _fmt(cell["mean_bp"]), _fmt(cell["median_abs_bp"])])
            _table(L, ["leg", "n", "label", "median bp", "mean bp", "median abs bp / share"],
                   rows)
        L.append("### Day level")
        L.append("")
        rows = []
        for gname, g in b["day_level"].items():
            for mname, cell in g["cells"].items():
                rows.append([gname.replace("_", " "), mname, *_cell_row("", cell)[1:]])
        if rows:
            _table(L, ["group", "measure", "n", "label", "events' median", "controls' median",
                       "premium", "90% interval"], rows)
        else:
            L.append("No day-level group has an event.")
            L.append("")
        if b["collisions"]:
            L.append("### Collisions (left out of this kind's statistics)")
            L.append("")
            for col in b["collisions"]:
                L.append(f"- {col['event']}: with {'; '.join(col['with'])}")
            L.append("")
    return "\n".join(L).rstrip() + "\n"
