"""The strategy-space backtest: both evidence tiers, the friction hurdle and the folds.

Pre-registered in ``docs/strategy-space.md`` sections 4, 5, 13 and 14.2. How to run it and what each
number means: ``docs/strategy-space-backtest.md``. Nothing here is an edge claim. It answers one
question per strategy side: did the direction hold on the data this repository owns, net of what it
costs to trade?

**Two tiers, never pooled.**

*Underlying tier.* TSLA's price only, the full history. Every fire of every signal on the regular-session
tape is entered at the OPEN of the first one-minute bar at or after ``signals.actionable_at`` and left at
the CLOSE of the one-minute bar stamped ``min(entry + 60 min, 15:40 ET, the session's last minute)``. The
outcome is in basis points, signed (a call gains when the price rose, a put when it fell), MINUS the
friction hurdle ``h``. ``h`` is measured, never typed: :func:`measure_hurdle_bp`.

*Option tier.* The recorded ``webull_chain`` books. The contract is the one
``opening_drive.select_contract`` picks at the first snapshot after the fire is actionable, bought at that
snapshot's ASK, sold by the live ``should_exit`` at later BIDS (decide on one observation, fill on the
next), fees charged. Dollars per contract. A fire with no contract through the cost gate is counted and
never scored.

**What the data taught the build** (measured on the operator's disk on 3 Nov 2026, written into the
build brief). The tape is a Databento ohlcv-1m CSV named ``.bin``, nanosecond bar-START stamps, prices
as integers times 1e-9, extended hours included, four rows at 9223372036854775807, a renumbered
``instrument_id`` every day (never a key), about 123 missing regular-session minutes (never filled) and NOT
split adjusted (TSLA 5:1 on 31 Aug 2020 and 3:1 on 25 Aug 2022). Each has a test named after the mistake.

**Honest limits, stated once.** Fires are scored one by one, so a signal that fires every few minutes
yields overlapping 60-minute holds; ``n_non_overlapping`` says how many a one-position-at-a-time book
could have taken, and the pre-registered gate does not use it (on a driftless random walk the bound with
n = every fire of a 1-minute EMA cross calls it eligible about 3% of the time, not 0.28%: the fires are
not independent). The option tier has only the recorded window. The RICH-expiry skip is not replicated (no
volatility surface offline) and the account's held and cooled-off contracts are empty. The per-contract
budget is ``lab_budget`` of the paper defaults sized from the float in force or from the declared
capital, as the run says (``hurdle.budget_basis``); on the paper defaults that is $1,500 against $400. Both tiers
enter at the signal's own close (the underlying) or the first book at or after it (the option), while the
live selector acts once per 60-second cycle: a live entry is up to about a cycle plus the bar-finality
wait later, on average about half a cycle, and neither tier is charged for that. A fire is not scored
where the live engine would not trade it (the session-end flatten window), and a lot is not scored when
its recording was silent for more than three cycles.
"""

from __future__ import annotations

import contextlib
import datetime as dt
import itertools
import json
import logging
import math
import os
import subprocess
import tempfile
from collections import Counter, defaultdict
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from functools import cache
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd

from tbot.market_calendar import ET, session_for
from tbot.shadow_learning.strategy_space.types import (
    DAILY_ACT_UNTIL,
    DEFAULT_BOUND_Z,
    DEFAULT_MIN_FOLD_FRACTION,
    HOLD_MINUTES,
    INTRADAY,
    INTRADAY_ACT_WINDOW,
    MIN_FOLD_FIRES,
    MIN_TRADES_FLOOR,
    SESSION_CUTOFF,
    SIDES,
    Bar,
    Fire,
    Side,
    SignalSpec,
)

log = logging.getLogger(__name__)

SCHEMA_VERSION = 1
"""The ``schema`` of ``evidence/backtest.json`` (section 14.2). A reader that sees another number refuses."""

TAPE_HEADER = "ts_event,rtype,publisher_id,instrument_id,open,high,low,close,volume"
"""The header line of a tape file. Files are chosen by THIS, never by name: the OPRA definitions and
quotes beside them are named alike and have other headers."""

TAPE_GLOB = "timeseries.get_range.*.bin"
DAILY_FILE_PARTS = ("replay_captures", "20260925T000740Z", "history_daily.json")
PRICE_SCALE = 1e-9
"""A tape price is an integer count of 1e-9 dollars (227610000000 is 227.61)."""

SENTINEL_CEILING_DOLLARS = 1e6
"""A row with any price above this is a sentinel (9223372036854775807), not a trade."""

SPLIT_RATIOS: tuple[float, ...] = (5.0, 3.0)
"""TSLA's splits since the tape starts, oldest first: 5:1 (31 Aug 2020) then 3:1 (25 Aug 2022). They are
what the data is ASSERTED to show, within :data:`SPLIT_TOLERANCE`. Their DATES are read from the data."""

SPLIT_TOLERANCE = 0.01
SPLIT_CLASS_TOLERANCE = 0.25
"""A session whose tape/daily close ratio is within 25% of a known price regime belongs to it. Looser than
the tolerance above on purpose: the tape's last print and the daily file's official close differ a
little, and the 1% assertion is made on the MEDIAN ratio of a whole regime, not on one session."""

MIN_SESSIONS_FOR_SPLITS = 10
MINUTE_NS = 60 * 10**9
EXIT_MAX_GAP_NS = 2 * MINUTE_NS
"""The exit bar may be at most this far before the exit moment. A longer silence is not a price."""

MAX_PICK_ERROR_FRACTION = 0.01
"""The share of the hurdle's snapshot reads (two per snapshot, a call and a put) that may fail before the
hurdle is refused. A few unreadable snapshots are counted (``hurdle.pick_errors``); more than this and the
median is taken over a subset nobody chose, and no number is better than that one."""

_EPOCH = dt.datetime(1970, 1, 1, tzinfo=dt.UTC)


class BacktestError(RuntimeError):
    """The data cannot be used, and the message says why. The CLI prints it and writes nothing."""


class HurdleUnavailable(BacktestError):
    """The friction hurdle could not be measured. It is never replaced by a typed number."""


# ------------------------------------------------------------------ time
def to_ns(ts: dt.datetime) -> int:
    """Nanoseconds since the epoch, UTC. A naive time is an error, not a guess."""
    if ts.tzinfo is None:
        raise ValueError("a naive timestamp is an error, not a default-to-UTC")
    delta = ts.astimezone(dt.UTC) - _EPOCH
    return (delta.days * 86_400 + delta.seconds) * 1_000_000_000 + delta.microseconds * 1_000


def from_ns(ns: int) -> dt.datetime:
    """The Eastern, timezone-aware time of a nanosecond UTC stamp."""
    return (_EPOCH + dt.timedelta(microseconds=int(ns) // 1_000)).astimezone(ET)


@cache
def _session(day: dt.date):
    """``session_for``, remembered by date. The calendar keeps eight years of schedules and this run
    walks nine, so asking it afresh for each fire re-built a year's schedule on every sweep."""
    return session_for(day)


def calendar_next_session_open(day: dt.date) -> dt.datetime | None:
    """The open of the first session STRICTLY AFTER ``day``, from the exchange calendar.

    ``None`` when none exists within ten days (never a weekday guess). This is the callable
    ``signals.actionable_at`` is handed, so a Friday fire is actionable on Monday and a fire before a
    holiday on the first session after it.
    """
    probe = day
    for _ in range(10):
        probe += dt.timedelta(days=1)
        session = _session(probe)
        if session is not None:
            return session.open
    return None


@cache
def default_exit_rules() -> Any:
    """The paper account's exit rules from the paper defaults alone (``load_config({})``: no environment)."""
    return paper_exit_rules(paper_config())


@cache
def flatten_limit_ns(day: dt.date, rules: Any) -> int | None:
    """The first one-minute bar start of ``day`` (ns UTC) at which the live engine opens nothing.

    ``Engine.step`` returns before it proposes when ``tbot.risk.exits.too_late_to_open`` is true: a
    position bought inside the session-end flatten window is sold by the very next cycle, a round trip paid
    to hold a contract for minutes. That is 21 minutes before the close on the paper rules (the 20-minute
    flatten plus one 60-second cycle): 15:39 on an ordinary day, 12:39 on a 13:00 early close.

    Found by ASKING that function, bar start by bar start, and never by arithmetic on its two numbers: a
    second copy of the predicate is the parallel predicate this repository has been bitten by
    (``test_the_entry_limit_was_not_the_live_predicate`` runs both over every bar). A binary search is
    enough because the window is one stretch that runs to the close. ``None`` on a day with no session.
    """
    from tbot.risk.exits import too_late_to_open

    session = _session(day)
    if session is None:
        return None
    one = dt.timedelta(minutes=1)
    lo, hi = 0, int((session.close - session.open) // one)       # hi is the close itself: always too late
    while lo < hi:
        mid = (lo + hi) // 2
        if too_late_to_open(session.open + mid * one, rules):
            hi = mid
        else:
            lo = mid + 1
    return to_ns(session.open + lo * one)


def _iso(d: dt.date | None) -> str | None:
    return None if d is None else d.isoformat()


# ------------------------------------------------------------------ the daily file
@dataclass(frozen=True, eq=False)
class DailyFile:
    """The split-adjusted daily bars, oldest first, and what was found in the file."""

    bars: tuple[Bar, ...]
    closes: dict[dt.date, float]
    info: dict[str, Any]


def load_daily(data_dir: Path | str) -> DailyFile:
    """Read ``history_daily.json`` (NEWEST FIRST in the file) into oldest-first daily bars.

    Each bar spans its session's open to its close, from the exchange calendar. A row that is not a
    number, or that falls on a day the exchange was shut, is counted and left out; nothing is invented.
    """
    path = Path(data_dir).joinpath(*DAILY_FILE_PARTS)
    try:
        raw = json.loads(path.read_text())
    except (OSError, ValueError) as exc:
        raise BacktestError(f"the daily file {'/'.join(DAILY_FILE_PARTS)} cannot be read under the "
                            f"data directory ({type(exc).__name__}: {exc})") from exc
    if not isinstance(raw, dict) or raw.get("status") != 200 or not isinstance(raw.get("data"), list):
        raise BacktestError("the daily file is not {'status': 200, 'data': [...]}; refusing to guess")
    parsed: dict[dt.date, dict[str, Any]] = {}
    invalid = 0
    for row in raw["data"]:
        try:
            day = dt.date.fromisoformat(str(row["t"]))
            o, h, lo, c = (float(row[k]) for k in ("o", "h", "l", "c"))
        except (KeyError, TypeError, ValueError):
            invalid += 1
            continue
        if not all(math.isfinite(x) and x > 0 for x in (o, h, lo, c)):
            invalid += 1
            continue
        if day in parsed:
            raise BacktestError(f"the daily file lists {day} twice")
        vol = row.get("v")
        parsed[day] = {"o": o, "h": h, "l": lo, "c": c,
                       "v": float(vol) if isinstance(vol, (int, float)) and math.isfinite(vol) else None}
    bars: list[Bar] = []
    closes: dict[dt.date, float] = {}
    not_a_session = 0
    for day in sorted(parsed):
        session = _session(day)
        if session is None:
            not_a_session += 1
            continue
        r = parsed[day]
        bars.append(Bar(start=session.open, end=session.close, open=r["o"], high=r["h"], low=r["l"],
                        close=r["c"], volume=r["v"]))
        closes[day] = r["c"]
    if not bars:
        raise BacktestError("the daily file holds no usable session")
    info = {"source": "<data_dir>/" + "/".join(DAILY_FILE_PARTS) + " (split-adjusted daily bars)",
            "first": bars[0].start.date().isoformat(), "last": bars[-1].start.date().isoformat(),
            "sessions": len(bars), "rows_unusable": invalid, "rows_not_a_session": not_a_session}
    return DailyFile(bars=tuple(bars), closes=closes, info=info)


# ------------------------------------------------------------------ the underlying tape
@dataclass(frozen=True)
class Split:
    """A split the data showed: the first session on the new price basis, and its ratio."""

    date: dt.date
    ratio: float
    measured: float


@dataclass(frozen=True, eq=False)
class MinuteTape:
    """Regular-session, split-adjusted one-minute bars as parallel arrays (nothing filled)."""

    start_ns: np.ndarray
    open: np.ndarray
    high: np.ndarray
    low: np.ndarray
    close: np.ndarray
    volume: np.ndarray
    session: np.ndarray
    sessions: tuple[dt.date, ...]
    open_ns: np.ndarray
    close_ns: np.ndarray
    cutoff_ns: np.ndarray
    day_index: dict[dt.date, int]
    info: dict[str, Any]

    def __len__(self) -> int:
        return int(self.start_ns.shape[0])


def tape_files(cache_dir: Path) -> list[Path]:
    """The files of ``cache_dir`` whose FIRST LINE is the tape header. Binary decoys are skipped."""
    found: list[Path] = []
    for path in sorted(cache_dir.glob(TAPE_GLOB)):
        try:
            with path.open("rb") as fh:
                first = fh.readline(4096)
        except OSError:
            continue
        if first.decode("ascii", errors="replace").strip() == TAPE_HEADER:
            found.append(path)
    return found


def detect_splits(dates: Sequence[dt.date], tape_closes: Sequence[float],
                  daily_closes: Mapping[dt.date, float], *,
                  expected: Sequence[float] = SPLIT_RATIOS) -> list[Split]:
    """Find each split in the data and assert its ratio. Never a typed date.

    The tape is NOT split adjusted and the daily file is. So the ratio ``tape close / daily close`` of a
    session is the product of the splits still to come: 15 before the 5:1, 3 between the two, 1 after
    (for ``expected=(5, 3)``). Each session is placed in the nearest of those regimes, the regimes must
    appear in that order, and the MEDIAN ratio of each regime divided by the next must match the stated
    split within :data:`SPLIT_TOLERANCE`. Anything else is a data problem and is named, not smoothed over.
    """
    pairs = [(d, float(c) / daily_closes[d]) for d, c in zip(dates, tape_closes, strict=True)
             if d in daily_closes and daily_closes[d] > 0 and c > 0]
    if len(pairs) < MIN_SESSIONS_FOR_SPLITS:
        raise BacktestError(f"only {len(pairs)} sessions are in both the tape and the daily file; "
                            f"a split cannot be checked on fewer than {MIN_SESSIONS_FOR_SPLITS}")
    levels = [math.prod(expected[k:]) for k in range(len(expected) + 1)]
    log_levels = np.log(np.asarray(levels, dtype=float))
    ratios = np.asarray([r for _, r in pairs], dtype=float)
    distance = np.abs(np.log(ratios)[:, None] - log_levels[None, :])
    nearest = distance.argmin(axis=1)
    fits = distance[np.arange(len(pairs)), nearest] <= math.log1p(SPLIT_CLASS_TOLERANCE)
    stray = int((~fits).sum())
    if stray > max(2, len(pairs) // 100):
        bad = [d.isoformat() for (d, _), ok in zip(pairs, fits, strict=True) if not ok][:5]
        raise BacktestError(
            f"{stray} of {len(pairs)} sessions match none of the price regimes {levels} (tape close / "
            f"daily close), e.g. {bad}: the tape is not the daily file's price series times the "
            f"expected splits {list(expected)}")
    kept = [(d, k, r) for (d, r), k, ok in zip(pairs, nearest, fits, strict=True) if ok]
    seq = np.asarray([k for _, k, _ in kept])
    if np.any(np.diff(seq) < 0):
        raise BacktestError("the tape/daily price ratio steps UP over time, which no split does")
    if sorted(set(int(k) for k in seq)) != list(range(len(levels))):
        raise BacktestError(f"the tape shows price regimes {sorted(set(int(k) for k in seq))} of "
                            f"{list(range(len(levels)))}: not every expected split {list(expected)} "
                            f"is in the data")
    medians = [float(np.median([r for _, k, r in kept if k == regime])) for regime in range(len(levels))]
    splits: list[Split] = []
    for i, want in enumerate(expected):
        measured = medians[i] / medians[i + 1]
        if abs(measured / want - 1.0) > SPLIT_TOLERANCE:
            raise BacktestError(f"split {i + 1} measures {measured:.4f}:1 in the data, not {want:g}:1 "
                                f"within {SPLIT_TOLERANCE:.0%}")
        first_new = next(d for d, k, _ in kept if k >= i + 1)
        splits.append(Split(date=first_new, ratio=float(want), measured=round(measured, 4)))
    return splits


def split_divisors(sessions: Sequence[dt.date], splits: Sequence[Split]) -> np.ndarray:
    """The cumulative ratio each session's raw price must be DIVIDED by (1 once every split is behind)."""
    ratios = [s.ratio for s in splits]
    suffix = [math.prod(ratios[k:]) for k in range(len(ratios) + 1)]
    when = [s.date for s in splits]
    out = np.ones(len(sessions), dtype=float)
    for i, day in enumerate(sessions):
        behind = sum(1 for w in when if w <= day)
        out[i] = suffix[behind]
    return out


def assemble_tape(ts_ns: np.ndarray, o: np.ndarray, h: np.ndarray, lo: np.ndarray, c: np.ndarray,
                  v: np.ndarray, *, daily_closes: Mapping[dt.date, float],
                  expected_splits: Sequence[float] = SPLIT_RATIOS, source: str = "tape",
                  files: Sequence[str] = ()) -> MinuteTape:
    """Raw tape arrays (prices already in dollars, NOT split adjusted) to a :class:`MinuteTape`.

    In this order, each step counted: drop sentinel and unusable prices, sort and reject two different
    rows at one bar start, keep the regular session only (early closes from the exchange calendar), find
    the splits against the daily file and divide the earlier prices by them, count the missing minutes
    and leave them missing.
    """
    n_in = int(ts_ns.shape[0])
    if not all(a.shape[0] == n_in for a in (o, h, lo, c, v)):
        raise BacktestError("tape columns have different lengths")
    prices = np.vstack([o, h, lo, c])
    sentinel = (prices > SENTINEL_CEILING_DOLLARS).any(axis=0)
    unusable = ~sentinel & ~(np.isfinite(prices) & (prices > 0)).all(axis=0)
    keep = ~(sentinel | unusable)
    ts_ns, o, h, lo, c, v = (a[keep] for a in (ts_ns, o, h, lo, c, v))
    order = np.argsort(ts_ns, kind="stable")
    ts_ns, o, h, lo, c, v = (a[order] for a in (ts_ns, o, h, lo, c, v))
    same = np.flatnonzero(np.diff(ts_ns) == 0)
    if same.size:
        for i in same:
            if not (o[i] == o[i + 1] and h[i] == h[i + 1] and lo[i] == lo[i + 1] and c[i] == c[i + 1]):
                raise BacktestError(f"two different rows share the bar start {from_ns(int(ts_ns[i]))}")
        dup = np.ones(ts_ns.shape[0], dtype=bool)
        dup[same + 1] = False
        ts_ns, o, h, lo, c, v = (a[dup] for a in (ts_ns, o, h, lo, c, v))

    wall = pd.DatetimeIndex(ts_ns.astype("datetime64[ns]")).tz_localize("UTC").tz_convert(ET)
    local_day = wall.tz_localize(None).values.astype("datetime64[D]")
    days, inverse = np.unique(local_day, return_inverse=True)
    open_ns = np.zeros(days.shape[0], dtype=np.int64)
    close_ns = np.zeros(days.shape[0], dtype=np.int64)
    is_day = np.zeros(days.shape[0], dtype=bool)
    for k, d64 in enumerate(days):
        session = _session(d64.astype(object))
        if session is not None:
            open_ns[k], close_ns[k], is_day[k] = to_ns(session.open), to_ns(session.close), True
    inside = (ts_ns >= open_ns[inverse]) & (ts_ns < close_ns[inverse])
    out_of_hours = int(((~inside) & is_day[inverse]).sum())
    non_session_day = int((~is_day[inverse]).sum())
    ts_ns, o, h, lo, c, v, inverse = (a[inside] for a in (ts_ns, o, h, lo, c, v, inverse))
    if ts_ns.shape[0] == 0:
        raise BacktestError("no regular-session minute in the tape")
    if np.any(ts_ns % MINUTE_NS != 0):
        raise BacktestError("a regular-session bar does not start on a minute boundary")
    used = np.unique(inverse)
    session = np.searchsorted(used, inverse).astype(np.int32)
    sessions = tuple(days[k].astype(object) for k in used)
    s_open, s_close = open_ns[used], close_ns[used]
    s_cutoff = np.asarray([to_ns(dt.datetime.combine(d, SESSION_CUTOFF, tzinfo=ET)) for d in sessions],
                          dtype=np.int64)

    last = np.append(np.flatnonzero(np.diff(session)), session.shape[0] - 1)
    splits = detect_splits(sessions, c[last], daily_closes, expected=expected_splits)
    divisor = split_divisors(sessions, splits)[session]
    o, h, lo, c = o / divisor, h / divisor, lo / divisor, c / divisor

    expected_minutes = int(((s_close - s_open) // MINUTE_NS).sum())
    info = {"source": source, "files": list(files), "first": sessions[0].isoformat(),
            "last": sessions[-1].isoformat(), "sessions": len(sessions), "minutes": int(ts_ns.shape[0]),
            "missing_minutes": expected_minutes - int(ts_ns.shape[0]),
            "rows_read": n_in, "dropped_sentinel_rows": int(sentinel.sum()),
            "dropped_unusable_rows": int(unusable.sum()), "dropped_extended_hours_rows": out_of_hours,
            "dropped_non_session_day_rows": non_session_day,
            "splits": [{"date": s.date.isoformat(), "ratio": s.ratio, "measured": s.measured}
                       for s in splits]}
    return MinuteTape(start_ns=ts_ns.astype(np.int64), open=o, high=h, low=lo, close=c,
                      volume=v.astype(float), session=session, sessions=sessions, open_ns=s_open,
                      close_ns=s_close, cutoff_ns=s_cutoff,
                      day_index={d: i for i, d in enumerate(sessions)}, info=info)


def load_tape(data_dir: Path | str, daily_closes: Mapping[dt.date, float], *,
              expected_splits: Sequence[float] = SPLIT_RATIOS,
              progress: Callable[[str], None] | None = None) -> MinuteTape:
    """Read every tape file under ``<data_dir>/databento_cache`` (by header line) read-only."""
    cache = Path(data_dir) / "databento_cache"
    files = tape_files(cache)
    if not files:
        raise BacktestError(f"no file under databento_cache has the header {TAPE_HEADER!r}")
    frames = []
    for path in files:
        if progress:
            progress(f"reading {path.name}")
        try:
            frames.append(pd.read_csv(
                path, usecols=["ts_event", "open", "high", "low", "close", "volume"],
                dtype={"ts_event": "int64", "open": "float64", "high": "float64", "low": "float64",
                       "close": "float64", "volume": "float64"}))
        except (OSError, ValueError) as exc:       # a ParserError is a ValueError
            raise BacktestError(f"the tape file {path.name} has the right header but cannot be read "
                                f"({type(exc).__name__}: {exc})") from exc
    frame = pd.concat(frames, ignore_index=True)
    return assemble_tape(
        frame["ts_event"].to_numpy(), frame["open"].to_numpy() * PRICE_SCALE,
        frame["high"].to_numpy() * PRICE_SCALE, frame["low"].to_numpy() * PRICE_SCALE,
        frame["close"].to_numpy() * PRICE_SCALE, frame["volume"].to_numpy(),
        daily_closes=daily_closes, expected_splits=expected_splits,
        source="Databento XNAS.ITCH ohlcv-1m, regular session, split-adjusted against the daily file",
        files=[p.name for p in files])


def minute_bars(tape: MinuteTape) -> list[Bar]:
    """The tape as ``types.Bar`` one-minute bars, Eastern, end = start + 1 minute (what G1's builders read)."""
    one = dt.timedelta(minutes=1)
    starts = [from_ns(int(x)) for x in tape.start_ns]
    return [Bar(start=s, end=s + one, open=float(a), high=float(b), low=float(c), close=float(d),
                volume=float(v) if math.isfinite(v) else None)
            for s, a, b, c, d, v in zip(starts, tape.open, tape.high, tape.low, tape.close,
                                        tape.volume, strict=True)]


# ------------------------------------------------------------------ the underlying tier
@dataclass
class UnderlyingScore:
    """One strategy side's fires, entered and left on the tape. ``skipped`` says why a fire was not scored."""

    samples_bp: list[float] = field(default_factory=list)
    entry_dates: list[dt.date] = field(default_factory=list)
    entry_ns: list[int] = field(default_factory=list)
    exit_ns: list[int] = field(default_factory=list)
    skipped: Counter = field(default_factory=Counter)


def _bar_after(tape: MinuteTape, ns: int) -> int:
    return int(np.searchsorted(tape.start_ns, ns, side="left"))


def score_underlying(fires: Sequence[Fire], *, tape: MinuteTape, side: Side, intraday: bool,
                     actionable: Callable[[Fire], dt.datetime | None],
                     hurdle_bp: float, rules: Any = None) -> UnderlyingScore:
    """Enter and leave each fire on the tape; the outcome is signed basis points MINUS the hurdle.

    *Entry* is the OPEN of the first one-minute bar at or after ``actionable(fire)`` on the same
    session: an intraday fire enters on the NEXT minute (the signal bar's own close is not a price it can
    trade at), a daily or weekly fire on the next session's 09:45 bar. The fire expires when that bar is
    later than the pre-registered window (2 minutes intraday, before 10:00 daily), exactly as a live
    entry would, and when the live engine would not open it: inside the session-end flatten window
    (:func:`flatten_limit_ns`, from 15:39, or 12:39 on a 13:00 close; the option tier refuses the same
    entries, so one fire is the same trade or no trade in both). ``rules`` are the exit rules that window
    is read from (default: the paper account's).

    *Exit* is the CLOSE of the bar stamped ``min(entry + 60 min, 15:40 ET, the session's last minute)``,
    or the last bar before that moment when it is missing (never filled; a gap of more than 2 minutes is
    not a price and the fire is skipped). Sessions the tape does not cover score nothing.

    *Outcome* is ``+(exit/entry - 1)`` in basis points for a call and ``-(exit/entry - 1)`` for a put,
    minus ``hurdle_bp`` (:func:`measure_hurdle_bp`) -- a fire that merely beats the spread is not a win.
    """
    out = UnderlyingScore()
    sign = 1.0 if side == "call" else -1.0
    hold_ns = HOLD_MINUTES * MINUTE_NS
    window_ns = int(INTRADAY_ACT_WINDOW.total_seconds() * 1_000_000_000)
    n = len(tape)
    rules = rules if rules is not None else default_exit_rules()
    limits: dict[int, int] = {}
    for fire in fires:
        when = actionable(fire)
        if when is None:
            out.skipped["no_actionable_time"] += 1
            continue
        want = when.astimezone(ET).date()
        a_ns = to_ns(when)
        i = _bar_after(tape, a_ns)
        if i >= n:
            out.skipped["outside_the_tape"] += 1
            continue
        s = int(tape.session[i])
        if tape.sessions[s] != want:
            out.skipped["no_bar_in_that_session"] += 1
            continue
        start = int(tape.start_ns[i])
        late = start > a_ns + window_ns if intraday else start >= to_ns(
            dt.datetime.combine(want, DAILY_ACT_UNTIL, tzinfo=ET))
        if late:
            out.skipped["no_bar_inside_the_action_window"] += 1
            continue
        cutoff = int(tape.cutoff_ns[s])
        if s not in limits:
            flatten = flatten_limit_ns(tape.sessions[s], rules)
            limits[s] = cutoff if flatten is None else min(flatten, cutoff)
        if start >= limits[s]:
            out.skipped["entry_inside_flatten_window"] += 1
            continue
        target = min(start + hold_ns, cutoff, int(tape.close_ns[s]) - MINUTE_NS)
        if target <= start:
            out.skipped["no_time_to_hold"] += 1
            continue
        j = int(np.searchsorted(tape.start_ns, target, side="right")) - 1
        if j < i or int(tape.session[j]) != s or target - int(tape.start_ns[j]) > EXIT_MAX_GAP_NS:
            out.skipped["no_exit_bar"] += 1
            continue
        entry, leave = float(tape.open[i]), float(tape.close[j])
        out.samples_bp.append(sign * (leave / entry - 1.0) * 1e4 - hurdle_bp)
        out.entry_dates.append(want)
        out.entry_ns.append(start)
        out.exit_ns.append(int(tape.start_ns[j]) + MINUTE_NS)
    return out


def fold_label(day: dt.date, *, intraday: bool) -> str:
    """``2026`` for a daily or weekly strategy, ``2026-W45`` (a Monday-Friday week) for an intraday one."""
    if intraday:
        year, week, _ = day.isocalendar()
        return f"{year}-W{week:02d}"
    return str(day.year)


def fold_stats(entry_dates: Sequence[dt.date], samples: Sequence[float], *, intraday: bool,
               min_fires: int = MIN_FOLD_FIRES) -> dict[str, Any]:
    """Per-fold means of the QUALIFYING folds only: those with at least ``min_fires`` fires.

    A fold with four fires is a coin and not a period, so it is neither counted nor averaged; the
    ones left out are summed in ``folds_below_min`` so nothing disappears silently. The gate reads
    ``fold_means`` as given (docs/strategy-space.md section 5), so the filter has to happen here.
    """
    groups: dict[str, list[float]] = defaultdict(list)
    for day, x in zip(entry_dates, samples, strict=True):
        groups[fold_label(day, intraday=intraday)].append(float(x))
    labels = sorted(groups)
    keep = [lab for lab in labels if len(groups[lab]) >= min_fires]
    below = [lab for lab in labels if len(groups[lab]) < min_fires]
    return {"fold_labels": keep,
            "fold_means": [float(np.mean(groups[lab])) for lab in keep],
            "fold_counts": [len(groups[lab]) for lab in keep],
            "folds_below_min": {"folds": len(below), "fires": sum(len(groups[lab]) for lab in below)}}


def n_non_overlapping(entry_ns: Sequence[int], exit_ns: Sequence[int]) -> int:
    """How many fires a book that holds one position at a time could have taken (greedy, by entry)."""
    taken, free_at = 0, -1
    for start, leave in sorted(zip(entry_ns, exit_ns, strict=True)):
        if start >= free_at:
            taken += 1
            free_at = leave
    return taken


def underlying_block(score: UnderlyingScore, *, intraday: bool) -> dict[str, Any]:
    """The ``underlying`` object of one side in ``backtest.json`` (section 14.2)."""
    block: dict[str, Any] = {
        "samples_bp": [round(x, 4) for x in score.samples_bp],
        **fold_stats(score.entry_dates, score.samples_bp, intraday=intraday),
        "first": _iso(min(score.entry_dates, default=None)),
        "last": _iso(max(score.entry_dates, default=None)),
        "n_non_overlapping": n_non_overlapping(score.entry_ns, score.exit_ns),
        "skipped": dict(sorted(score.skipped.items())),
    }
    return block


# ------------------------------------------------------------------ the recorded option book
WEBULL_CHAIN = "webull_chain"
"""The ONLY source used. One source per session; the others are delayed or lack displayed sizes, and
tiers are never blended (CLAUDE.md section 2)."""

BOOK_COLUMNS = [
    "root", "right", "strike", "expiry", "bid", "ask", "bid_size", "ask_size", "mid", "open_interest",
    "iv", "delta", "gamma", "theta", "vega", "ingest_ts", "source", "spot", "underlying_last",
    "underlying_realtime", "data_age_s", "age_is_measured", "assumed_delay_s", "greeks_source",
    "quote_age_s", "field_sources",
]
"""What the replay reads of a recorded row (``snapshot_key``, ``occ_symbol``, ``snapshot_ts`` and
``recorded_at`` come with them): the quote, its greeks, and its provenance."""


def paper_config() -> dict[str, Any]:
    """The paper defaults of ``tbot.config`` and nothing else: ``load_config({})``, no environment.

    The same rule runs on every machine on every night. A credential in the shell that would make the
    process read as a prod profile cannot change what this backtest measures.
    """
    from tbot.config import load_config

    return dict(load_config({}))


def selection_config(config: Mapping[str, Any], float_in_force: float | None = None) -> dict[str, Any]:
    """``config`` with the sizing capital raised to ``float_in_force`` when that is larger.

    ``opening_drive.lab_budget`` takes the larger of the configured capital and the float in force, so
    this is the same number the live selector sizes the per-contract budget from. ``None`` is the
    declared capital alone, which is what a paper-defaults run means.
    """
    out = dict(config)
    if float_in_force is not None and math.isfinite(float_in_force) and float_in_force > float(out["capital"]):
        out["capital"] = float(float_in_force)
    return out


def budget_basis(config: Mapping[str, Any], float_in_force: float | None = None) -> str:
    """What the per-contract budget was sized from, in words: ``float in force $5,000`` or ``declared capital $1,000``.

    The two give very different budgets ($1,500 and $400 on the paper defaults) and so very different
    hurdles; the file and the console both say which one a run used.
    """
    capital = float(config["capital"])
    sized = float(selection_config(config, float_in_force)["capital"])
    if sized > capital:
        return f"float in force ${sized:,.0f}"
    note = "" if float_in_force is None else f" (the float in force given, ${float_in_force:,.0f}, is not above it)"
    return f"declared capital ${capital:,.0f}{note}"


@dataclass(frozen=True, eq=False)
class OptionBooks:
    """Where the recorded books are, which sessions have ``webull_chain`` rows, and their Webull bars."""

    root: Path
    sessions: tuple[dt.date, ...]
    bars: dict[dt.date, tuple[Any, ...]]
    info: dict[str, Any]

    @property
    def option_sessions(self) -> tuple[dt.date, ...]:
        """Sessions with both a ``webull_chain`` book AND Webull one-minute bars: the option tier's."""
        return tuple(d for d in self.sessions if self.bars.get(d))


def _has_source(parquet_root: Path, day: dt.date, source: str) -> bool:
    """Does the day's partition hold a row of ``source``? Reads the one column, read-only."""
    import pyarrow.parquet as pq

    from tbot.storage.option_book import DIR_NAME

    directory = parquet_root / DIR_NAME / f"date={day.isoformat()}"
    for path in sorted(directory.glob("*.parquet")):
        try:
            if source in pq.read_table(path, columns=["source"]).column(0).unique().to_pylist():
                return True
        except Exception:            # an unreadable file is not evidence of a source
            continue
    return False


def discover_option_books(data_dir: Path | str, *, symbol: str = "TSLA") -> OptionBooks:
    """Find the ``webull_chain`` sessions under ``<data_dir>/parquet`` and load their Webull minute bars.

    Everything is opened read-only: the bar book is asked for finalised bars only (``load_bars``), and
    a session with no Webull bars simply has no option tier.
    """
    from tbot.research.option_book_replay import book_dates_on_disk
    from tbot.storage.bar_book import BarBook

    root = Path(data_dir) / "parquet"
    on_disk = book_dates_on_disk(root)
    sessions = tuple(d for d in on_disk if _has_source(root, d, WEBULL_CHAIN))
    book = BarBook(data_dir)
    bars: dict[dt.date, tuple[Any, ...]] = {}
    for day in sessions:
        session = _session(day)
        if session is None:
            continue
        as_of = dt.datetime.combine(day, dt.time(23, 59, 59), tzinfo=ET)
        got = [b for b in book.load_bars(symbol, "1m", "webull", as_of=as_of, sessions=1)
               if session.open <= b.ts < session.close]
        if got:
            bars[day] = tuple(got)
    info = {"source": "<data_dir>/parquet/option_book, source == webull_chain",
            "first": _iso(sessions[0] if sessions else None),
            "last": _iso(sessions[-1] if sessions else None), "sessions": len(sessions),
            "sessions_with_webull_bars": len(bars), "other_sessions_on_disk": len(on_disk) - len(sessions)}
    return OptionBooks(root=root, sessions=sessions, bars=bars, info=info)


def _floats(frame: Any, name: str) -> np.ndarray:
    return frame[name].to_numpy(dtype="float64", na_value=np.nan)


def _stamps_ns(frame: Any, name: str) -> tuple[np.ndarray, np.ndarray]:
    """A tz-aware timestamp column as UTC nanoseconds, and whether each is present."""
    idx = pd.DatetimeIndex(frame[name])
    if idx.tz is not None:
        idx = idx.tz_convert("UTC").tz_localize(None)
    arr = idx.to_numpy(dtype="datetime64[ns]")
    return arr.astype("int64"), ~np.isnat(arr)


def _num(x: Any) -> float | None:
    return None if x is None or not math.isfinite(float(x)) else float(x)


class OptionDay:
    """One session of the recorded ``webull_chain`` book, indexed for point-in-time lookups.

    A snapshot is placed at the instant its quotes were TRUE (``ingest_ts - data_age_s``), never at
    capture time (``option_book_replay.BookQuote.effective_at``: placing a row at capture time put every
    price fifteen minutes in the past and manufactured a $37 edge). Contracts are picked by the live
    ``select_contract``, called on a ``ChainSnapshot`` rebuilt from the recorded rows with the adapter
    ``research.cost_alternatives`` already tests; only the hard constraints that are pure per-row tests
    (side, expiry window, delta band, a two-sided quote) are applied FIRST, on arrays, to keep a
    2,000-row book from being rebuilt as objects 20,000 times. They are a subset of
    ``select_contract``'s own stages, so they cannot change its answer
    (``test_the_selection_prefilter_changed_the_pick``).
    """

    def __init__(self, day: dt.date, frame: Any) -> None:
        self.day = day
        n = len(frame)
        self.n_rows = n
        self._extras = {name: frame[name].to_numpy(dtype=object) for name in (
            "greeks_source", "field_sources", "underlying_realtime", "age_is_measured")}
        self.occ = frame["occ_symbol"].to_numpy(dtype=object)
        self.keys = frame["snapshot_key"].to_numpy(dtype=object)
        self.root = frame["root"].to_numpy(dtype=object)
        self.is_call = frame["right"].to_numpy(dtype=object) == "C"
        self.f = {name: _floats(frame, name) for name in (
            "strike", "bid", "ask", "bid_size", "ask_size", "mid", "open_interest", "iv", "delta",
            "gamma", "theta", "vega", "spot", "underlying_last", "data_age_s", "assumed_delay_s",
            "quote_age_s")}
        self.expiry = frame["expiry"].to_numpy(dtype=object)
        # A row with no expiry can never be in the window: -1e6 days, never a guess at a date.
        self.dte = np.asarray([(e - day).days if isinstance(e, dt.date) else -10**6
                               for e in self.expiry], dtype=np.int64)
        self.snap_ns, snap_ok = _stamps_ns(frame, "snapshot_ts")
        self.ingest_ns, ingest_ok = _stamps_ns(frame, "ingest_ts")
        codes, _uniques = pd.factorize(frame["snapshot_key"])
        order = np.argsort(codes, kind="stable")
        counts = np.bincount(codes[codes >= 0]) if n else np.zeros(0, dtype=int)
        groups = np.split(order, np.cumsum(counts)[:-1]) if counts.size else []
        eff: list[int] = []
        kept: list[np.ndarray] = []
        self.undateable = 0
        for rows in groups:
            first = int(rows[0])
            age = self.f["data_age_s"][first]
            if not (ingest_ok[first] and snap_ok[first] and math.isfinite(age)):
                self.undateable += 1
                continue
            eff.append(int(self.ingest_ns[first]) - round(age * 1e9))
            kept.append(rows)
        position = np.argsort(np.asarray(eff, dtype=np.int64), kind="stable") if eff else np.zeros(0, int)
        self.snap_eff = np.asarray(eff, dtype=np.int64)[position]
        self.snap_rows = [kept[int(p)] for p in position]
        # Rows of a snapshot that cannot be dated are never read back as quotes (their stamps are NaT).
        self._dated = np.zeros(n, dtype=bool)
        for rows in kept:
            self._dated[rows] = True
        session = _session(day)
        self._open = to_ns(session.open) if session else 0
        self._close = to_ns(session.close) if session else 0
        self._by_occ: dict[str, np.ndarray] | None = None

    def __len__(self) -> int:
        return len(self.snap_rows)

    def in_session(self, i: int) -> bool:
        """Were snapshot ``i``'s quotes true inside the regular session (calendar open to close)?"""
        return self._open <= int(self.snap_eff[i]) < self._close

    def regular_indices(self) -> list[int]:
        """Snapshots whose quotes were true inside the regular session."""
        return [i for i in range(len(self)) if self.in_session(i)]

    def effective_at(self, i: int) -> dt.datetime:
        return from_ns(int(self.snap_eff[i]))

    def rows_of(self, occ: str) -> np.ndarray:
        """Every row of one contract on this day (row numbers), in file order."""
        if self._by_occ is None:
            self._by_occ = pd.Series(np.arange(self.n_rows)).groupby(self.occ).indices
        rows = self._by_occ.get(occ, np.zeros(0, dtype=np.int64))
        return rows[self._dated[rows]]

    def first_at_or_after(self, ns: int) -> int | None:
        """The first snapshot whose quotes were true at or after ``ns``, or ``None``."""
        i = int(np.searchsorted(self.snap_eff, ns, side="left"))
        return i if i < len(self) else None

    # ---- rows to the repository's own types
    def book_quote(self, r: int) -> Any:
        from tbot.research.option_book_replay import BookQuote

        f, x = self.f, self._extras

        def flag(v: Any) -> bool | None:
            return None if v is None or v is pd.NA or (isinstance(v, float) and math.isnan(v)) else bool(v)

        def text(v: Any) -> str | None:
            return v if isinstance(v, str) and v else None

        return BookQuote(
            occ_symbol=str(self.occ[r]), snapshot_key=str(self.keys[r]),
            taken_at=from_ns(int(self.snap_ns[r])).astimezone(dt.UTC), source=WEBULL_CHAIN,
            expiry=self.expiry[r], right="C" if self.is_call[r] else "P", strike=float(f["strike"][r]),
            bid=_num(f["bid"][r]), ask=_num(f["ask"][r]), bid_size=_num(f["bid_size"][r]),
            ask_size=_num(f["ask_size"][r]), recorded_mid=_num(f["mid"][r]), theta=_num(f["theta"][r]),
            delta=_num(f["delta"][r]), greeks_source=text(x["greeks_source"][r]), spot=_num(f["spot"][r]),
            underlying_realtime=flag(x["underlying_realtime"][r]), data_age_s=_num(f["data_age_s"][r]),
            age_is_measured=flag(x["age_is_measured"][r]), assumed_delay_s=_num(f["assumed_delay_s"][r]),
            quote_age_s=_num(f["quote_age_s"][r]), field_sources=text(x["field_sources"][r]),
            ingest_ts=from_ns(int(self.ingest_ns[r])).astimezone(dt.UTC))

    def extra(self, r: int) -> dict[str, Any]:
        f = self.f
        root = self.root[r]
        return {"root": root if isinstance(root, str) and root else None,
                "open_interest": _num(f["open_interest"][r]),
                "iv": _num(f["iv"][r]), "gamma": _num(f["gamma"][r]), "vega": _num(f["vega"][r]),
                "underlying_last": _num(f["underlying_last"][r])}

    # ---- the pick
    def candidates(self, i: int, right: str, config: Mapping[str, Any]) -> np.ndarray:
        """Row numbers of snapshot ``i`` that can possibly be picked for ``right``: the per-row tests only."""
        from tbot.compute.contract_selection import MIN_DTE

        rows = self.snap_rows[i]
        absd = np.abs(self.f["delta"][rows])
        with np.errstate(invalid="ignore"):
            m = ((self.is_call[rows] == (right == "C"))
                 & (absd >= float(config["single_leg_delta_min"]))
                 & (absd <= float(config["single_leg_delta_max"]))
                 & (self.dte[rows] >= MIN_DTE) & (self.dte[rows] <= int(config.get("max_dte", 45)))
                 & np.isfinite(self.f["bid"][rows]) & np.isfinite(self.f["ask"][rows]))
        return rows[m]

    def pick(self, i: int, right: str, config: Mapping[str, Any], budget: float) -> tuple[Any, int] | None:
        """``(leg, row)`` of the contract ``select_contract`` picks for ``right`` at snapshot ``i``, or ``None``.

        ``None`` is every way of having no contract: none in the delta band, none through liquidity, the
        decay ceiling, the budget or the COST GATE. Counted by the caller, never scored.

        This is ``research.cost_alternatives.pick_at_budget`` with one addition. Each quote carries the
        instant its own venue stamp says it was true (``quoted_at = ingest_ts - quote_age_s``), so the
        live "quoted since the open" stage refuses a row stamped before the bell exactly as it does live.
        ``pick_at_budget`` builds quotes without it, and the warm cache of ``webull_chain`` holds rows up
        to 15 minutes old, so for the first minutes of a session it would buy a quote from before the open.
        A row with no stamp is judged by its book, as live does.
        """
        import dataclasses

        from tbot.compute.contract_selection import DriveReading, select_contract
        from tbot.data.chain import ChainSnapshot
        from tbot.research import cost_alternatives as ca

        cand = self.candidates(i, right, config)
        if cand.size == 0:
            return None
        legs = [ca.leg_from_book(self.book_quote(int(r)), self.extra(int(r))) for r in cand]
        row_of = {leg.occ_symbol: int(r) for leg, r in zip(legs, cand, strict=True)}
        by_occ = {leg.occ_symbol: leg for leg in legs}
        chain = ca.chain_view(legs)
        quotes = []
        for leg in legs:
            stamp = (None if leg.quote_age_s is None or leg.ingest_ts is None
                     else leg.ingest_ts - dt.timedelta(seconds=leg.quote_age_s))
            quotes.append(dataclasses.replace(ca.option_quote(leg), quoted_at=stamp))
        snapshot = ChainSnapshot(source=chain.source, snapshot_ts=chain.taken_at, ingest_ts=chain.ingest_ts,
                                 spot=math.nan if chain.spot is None else chain.spot, quotes=quotes)
        reading = DriveReading(at=chain.ingest_ts, fires=True, in_window=True,
                               direction="up" if right == "C" else "down", move=None, session_open=None,
                               last=chain.spot, why="strategy-space backtest")
        chosen = select_contract(snapshot, reading, asof=self.day, config=dict(config), budget=budget)
        return None if chosen is None else (by_occ[chosen.occ_symbol], row_of[chosen.occ_symbol])


def load_option_day(books: OptionBooks, day: dt.date) -> OptionDay | None:
    """The day's ``webull_chain`` rows (de-duplicated by the repository's own reader), or ``None``."""
    from tbot.storage.option_book import load_option_book

    frame = load_option_book(books.root, day, day, columns=BOOK_COLUMNS)
    frame = frame[frame["source"] == WEBULL_CHAIN].reset_index(drop=True)
    return OptionDay(day, frame) if len(frame) else None


# ------------------------------------------------------------------ the hurdle
def hurdle_value_bp(ask: float, bid: float, abs_delta: float, spot: float, fees_per_share: float) -> float:
    """``(ask - bid + round-trip fees per share) / (|delta| x spot)`` in basis points."""
    return (ask - bid + fees_per_share) / (abs_delta * spot) * 1e4


def fees_per_share(day: dt.date, ask: float) -> float:
    """One contract's round-trip fees on ``day`` from ``tbot.broker.fees`` (it raises before 2025), per share."""
    return _round_trip_fees(day, ask) / 100.0


def measure_hurdle_bp(books: OptionBooks | None, *, config: Mapping[str, Any] | None = None,
                      float_in_force: float | None = None,
                      progress: Callable[[str], None] | None = None) -> tuple[float, dict[str, Any]]:
    """The friction hurdle ``h`` in basis points, MEASURED from the recorded ``webull_chain`` books.

    For every regular-session snapshot and each direction, the contract ``select_contract`` picks under
    the paper defaults; ``h`` is the MEDIAN over those picks of ``(ask - bid + round-trip fees per share)
    / (|delta| x spot) x 1e4``: what crossing the spread and paying the fees costs, in the units of the
    underlying move that would earn it back. Returns ``(h, provenance)`` where the provenance is the
    ``hurdle`` object of ``backtest.json``.

    **Never a guessed constant.** No book, no ``webull_chain`` session, or no pick raises
    :class:`HurdleUnavailable` with the reason, and so does a book from which more than
    :data:`MAX_PICK_ERROR_FRACTION` of the snapshot reads failed (fewer are counted in ``pick_errors``).
    Delta is the vendor's, ``spot`` the recorded one.

    ``float_in_force`` sizes the per-contract budget as the live selector does (:func:`selection_config`);
    ``None`` is the declared capital alone. The provenance says which (``budget_basis``), because the
    two budgets give very different hurdles.
    """
    from tbot.compute.contract_selection import lab_budget

    if books is None or not books.sessions:
        raise HurdleUnavailable("no recorded webull_chain option book was found, so the friction hurdle "
                                "cannot be measured; it is never replaced by a typed number")
    base = config if config is not None else paper_config()
    cfg = selection_config(base, float_in_force)
    budget = lab_budget(cfg)
    values: list[float] = []
    picked = {"C": 0, "P": 0}
    refused = {"C": 0, "P": 0}
    unusable = snapshots = pick_errors = attempts = 0
    days_with_picks: list[dt.date] = []
    for day in books.sessions:
        od = load_option_day(books, day)
        if od is None:
            continue
        before = len(values)
        for i in od.regular_indices():
            snapshots += 1
            for right in ("C", "P"):
                attempts += 1
                try:
                    got = od.pick(i, right, cfg, budget)
                except Exception as exc:       # a malformed snapshot is counted, never silently skipped
                    pick_errors += 1
                    log.warning("hurdle: %s snapshot %d %s could not be read (%s: %s)",
                                day, i, right, type(exc).__name__, exc)
                    continue
                if got is None:
                    refused[right] += 1
                    continue
                leg, r = got
                spot, delta = float(od.f["spot"][r]), float(od.f["delta"][r])
                if not (math.isfinite(spot) and spot > 0 and math.isfinite(delta) and delta != 0
                        and leg.ask is not None and leg.bid is not None):
                    unusable += 1
                    continue
                values.append(hurdle_value_bp(leg.ask, leg.bid, abs(delta), spot,
                                              fees_per_share(day, leg.ask)))
                picked[right] += 1
        if len(values) > before:
            days_with_picks.append(day)
        if progress:
            progress(f"hurdle: {day} {len(values) - before} picks")
    if pick_errors > MAX_PICK_ERROR_FRACTION * attempts:
        raise HurdleUnavailable(
            f"{pick_errors} of {attempts} snapshot reads failed ({pick_errors / attempts:.1%}), over the "
            f"{MAX_PICK_ERROR_FRACTION:.0%} the hurdle tolerates: its median would be taken over a subset "
            f"nobody chose, and it is never replaced by a typed number (each failure is a log line above)")
    if not values:
        raise HurdleUnavailable(
            f"{snapshots} regular-session webull_chain snapshots on {len(books.sessions)} sessions held no "
            f"contract that select_contract would pick under the paper defaults, so the friction hurdle "
            f"cannot be measured; it is never replaced by a typed number")
    arr = np.asarray(values, dtype=float)
    h = float(np.median(arr))
    basis = budget_basis(base, float_in_force)
    how = ("median over every regular-session webull_chain snapshot and direction of (ask - bid + "
           "round-trip fees per share) / (|delta| x spot) x 1e4, for the contract "
           "opening_drive.select_contract picks under the paper defaults of tbot.config "
           f"(per-contract budget ${budget:,.0f} from the {basis}, delta {cfg['single_leg_delta_min']}-"
           f"{cfg['single_leg_delta_max']}, cost-gate multiple {cfg['target_friction_multiple']:g}, "
           "no volatility surface, nothing held); fees from tbot.broker.fees")
    return h, {"bp": round(h, 4), "how": how, "budget_dollars": round(budget, 2),
               "float_in_force": None if float_in_force is None else float(float_in_force),
               "budget_basis": basis, "window_first": _iso(days_with_picks[0]),
               "window_last": _iso(days_with_picks[-1]), "n": len(values),
               "p25_bp": round(float(np.percentile(arr, 25)), 4),
               "p75_bp": round(float(np.percentile(arr, 75)), 4), "snapshots": snapshots,
               "picks_call": picked["C"], "picks_put": picked["P"],
               "no_pick_call": refused["C"], "no_pick_put": refused["P"], "unusable_picks": unusable,
               "pick_errors": pick_errors}


# ------------------------------------------------------------------ the option tier: one lot
def paper_exit_rules(config: Mapping[str, Any]) -> Any:
    """The paper account's ``ExitRules``, built from ``config`` the way ``app.build`` builds them.

    One construction in the repository reaches the engine (``app.py``); this repeats its arguments
    because ``app`` cannot be imported here. A bare ``ExitRules()`` is the OLD ladder (take-profit tier,
    give-back and trailing stop all off), which is what the research replays run and is not what a
    strategy-space lot is sold by.
    """
    from tbot.risk.exits import ExitRules

    return ExitRules(
        expiry_close_before_end_min=float(config["expiry_close_before_end_min"]),
        cycle_seconds=float(config["cycle_seconds"]),
        trailing_enabled=bool(config["exit_trailing_enabled"]),
        quick_profit_enabled=bool(config["quick_profit_enabled"]),
        quick_profit_dollars=float(config["quick_profit_dollars"]),
        quick_profit_fraction=float(config["quick_profit_fraction"]),
        max_hold_hours=float(config["max_hold_hours"]),
        stop_fraction=float(config["stop_fraction"]),
        loser_cut_enabled=bool(config["loser_cut_enabled"]),
        loser_cut_minutes=float(config["loser_cut_minutes"]),
        loser_cut_reach_dollars=float(config["loser_cut_reach_dollars"]),
        giveback_enabled=bool(config["giveback_enabled"]),
        giveback_gate_dollars=float(config["giveback_gate_dollars"]),
        giveback_fraction=float(config["giveback_fraction"]),
        trend_mode=str(config["exit_trend_mode"]),
        first_concession_ticks=int(config["exit_first_concession_ticks"]),
        retry_max_in_cycle=int(config["exit_retry_max_in_cycle"]))


def live_quote_age_s(quote: Any) -> float | None:
    """The age the live engine hands the exit ladder for this contract: the WORSE of two.

    ``Engine._run_exits`` reads ``ChainSnapshot.quote_age_for``, which takes the worse of the book's own
    ``data_age_s`` and the row's venue stamp: "the measurement may raise the age and may never lower it".
    On ``webull_chain`` ``data_age_s`` is the MEDIAN stamp of the book, so a row stamped fresher than its
    book is aged as the book. Reading the row's stamp alone sold a quick profit off a quote the live ladder
    withholds it from (``test_a_fresh_row_on_an_old_book_sold_a_quick_profit``).

    ``None`` when the row carries no stamp of its own: unknown is not fresh, and the rungs that need a fresh
    bid (the quick profit, the give-back, the trail's ratchet) are withheld, which is the conservative side.
    (Live ages such a row at the oldest stamp in its book; the replay withholds it outright.) The age of
    the greeks' solve time (``priced_age_s``) is not read: ``greeks_solved_at`` is not in the replay's columns.
    """
    own = quote.quote_age_s
    if own is None or not math.isfinite(own):
        return None
    book = quote.data_age_s
    if book is None or not math.isfinite(book):
        return float(own)
    return max(float(own), float(book))


@dataclass(frozen=True)
class LotStep:
    """What one observation did to one lot: sold into it, decided to sell, or held."""

    filled: bool
    decided: bool
    reason: str | None = None
    detail: str | None = None


class Lot:
    """One bought contract, managed observation by observation the way the live engine manages it.

    ``tbot.research.intraday_exit_replay.ExitLadder`` is the repository's decide-here, fill-next state
    machine and this follows it step for step: a decision taken on an observation is sold into the NEXT
    one at that observation's BID, a lot is not managed on the observation it was bought on, and a
    decision the next book cannot fill is withdrawn and taken again. It differs in one way, on purpose.
    ``ExitLadder`` hands ``should_exit`` 12 of the 18 arguments ``Engine._run_exits`` hands it. Three of
    the six it leaves out (``quote_age_s``, ``printed_bid`` and the give-back verdict) are the ones the
    QUICK_PROFIT and GIVEBACK rungs read, so through it neither can ever sell. Both are ON at the paper
    defaults, and the quick profit is the rung the paper account's cost gate is built around. This class
    feeds those three and ``trail_sized_this_cycle`` too (``test_the_option_replay_never_sold_a_quick_
    profit``); the live shadow book does the same, so their trades can be pooled. ``peak_bid`` (the loser
    cut, OFF at the paper defaults) and the MACD/RSI verdict (another strategy's lots) stay unfed.

    The age every one of those rungs reads is :func:`live_quote_age_s`, the live engine's worse-of, not the
    row's own stamp alone. Each argument ``Lot`` hands ``should_exit`` has a test that fails when it is
    dropped (``test_the_option_replay_never_*``), because ``ExitLadder`` leaves six of eighteen out and a
    rung that cannot be fed is a rung that cannot sell.
    """

    def __init__(self, *, occ_symbol: str, expiry: dt.date, entry_price: float, opened_at: dt.datetime,
                 rules: Any) -> None:
        self.occ_symbol, self.expiry = occ_symbol, expiry
        self.entry_price, self.opened_at, self.rules = float(entry_price), opened_at, rules
        self.pending: tuple[str, str] | None = None
        self.closed = False
        self._hwm: float | None = None
        self._last_stop: float | None = None
        self._prev: tuple[dt.datetime, float, float | None] | None = None
        self._giveback: Any = None

    def _trail(self, now: dt.datetime, quote: Any, mark: float | None, sellable: float | None,
               closes: Sequence[tuple[dt.datetime, float]], age: float | None) -> tuple[float | None, bool]:
        """``Engine._trail_step``, line for line: the high-water mark, its distance, the ratcheting stop."""
        from tbot.research.option_book_replay import _rolling_sigma_1m
        from tbot.risk.exits import desired_stop, trail_distance, update_high_water_mark

        r = self.rules
        if not r.trailing_enabled:
            return None, False
        if not (sellable is not None and math.isfinite(sellable) and sellable > 0):
            return self._last_stop, False
        prior = self._hwm if self._hwm is not None else self.entry_price
        prev = self._prev
        self._hwm = update_high_water_mark(
            prior_hwm=prior, entry_price=self.entry_price,
            previous=None if prev is None else (prev[0], prev[1]), current=(now, sellable),
            previous_quote_age_s=None if prev is None else prev[2],
            current_quote_age_s=age, rules=r)
        self._prev = (now, sellable, age)
        sigma, sample = _rolling_sigma_1m(closes, now, window=r.trail_min_sample)
        distance = trail_distance(
            abs_delta=None if quote.delta is None else abs(quote.delta), spot=quote.spot,
            sigma_1m=sigma, sigma_1m_sample_count=sample or 0, spread=quote.spread, mid=mark,
            hwm=self._hwm, quote_age_s=age, one_sided=not quote.two_sided, rules=r)
        desired = desired_stop(hwm=self._hwm, entry_price=self.entry_price,
                               base_stop=self.entry_price * (1.0 - r.stop_fraction),
                               last_confirmed_stop=self._last_stop, distance=distance)
        if desired is not None:
            self._last_stop = desired
        return self._last_stop, distance is not None

    def observe(self, now: dt.datetime, quote: Any, *, closes: Sequence[tuple[dt.datetime, float]],
                spot_trail: Any) -> LotStep:
        """Advance the lot by one recorded observation. Raises only on a closed lot or a naive clock."""
        from tbot.research.option_book_replay import _closed_before
        from tbot.risk.exit_arms import giveback_step
        from tbot.risk.exits import donchian_trend_verdict, sellable_mark, should_exit

        if self.closed:
            raise RuntimeError(f"{self.occ_symbol} was already sold; it must not be observed again")
        mark = quote.mid
        if self.pending is not None:
            reason, detail = self.pending
            self.pending = None
            if quote.bid is not None and mark is not None:
                self.closed = True
                return LotStep(filled=True, decided=False, reason=reason, detail=detail)
            # Nothing to sell into: the decision is withdrawn and taken again on this book.
        if self.opened_at >= now:
            return LotStep(filled=False, decided=False)
        r = self.rules
        sellable = sellable_mark(mark, quote)
        age = live_quote_age_s(quote)
        trail_stop, trail_sized = self._trail(now, quote, mark, sellable, closes, age)
        giveback = None
        if r.giveback_enabled:
            self._giveback, giveback = giveback_step(
                self._giveback, price_paid=self.entry_price, opened_at=self.opened_at, now=now,
                sellable=sellable, printed_bid=quote.bid, quote_age_s=age,
                gate_dollars=r.giveback_gate_dollars, fraction=r.giveback_fraction,
                process_started_at=self.opened_at, rules=r)
        verdict = None
        if r.trend_mode != "off":
            verdict = donchian_trend_verdict(
                occ_symbol=self.occ_symbol, closes=_closed_before(closes, now),
                opened_at=self.opened_at, n=r.trend_donchian_n, rules=r)
        decision = should_exit(
            now=now, entry_price=self.entry_price, mark=mark, sellable=sellable,
            opened_at=self.opened_at, expiry=self.expiry, theta=quote.theta,
            occ_symbol=self.occ_symbol, trend=spot_trail.trend(now), trail_stop=trail_stop,
            trail_sized_this_cycle=trail_sized, quote_age_s=age, printed_bid=quote.bid,
            giveback=giveback, trend_verdict=verdict, rules=r)
        if decision.should_close:
            self.pending = (str(decision.reason), decision.detail)
            return LotStep(filled=False, decided=True, reason=str(decision.reason), detail=decision.detail)
        return LotStep(filled=False, decided=False, reason=str(decision.reason), detail=decision.detail)


@dataclass(frozen=True)
class LotResult:
    """A lot that was bought and sold, or the reason it was not scored. Dollars are per contract."""

    pnl_dollars: float | None
    exit_reason: str
    entry_at: dt.datetime
    entry_ask: float
    exit_at: dt.datetime | None = None
    exit_bid: float | None = None
    fees: float | None = None
    scored: bool = True


def replay_lot(od: OptionDay, entry_i: int, leg: Any, *, rules: Any, config: Mapping[str, Any],
               closes: Sequence[tuple[dt.datetime, float]]) -> LotResult:
    """Buy ``leg`` at the ASK of snapshot ``entry_i`` and sell it by the live exit rules at later BIDS.

    Observations are the contract's own rows placed at the instant their quotes were true, sorted and
    strictly advancing (``option_book_replay.observations_for``), inside the entry session and the
    regular session only. ``fees`` are ``tbot.broker.fees.round_trip_fees`` on the exit date. A lot the
    recording never lets the rules finish is NOT scored (``scored=False``, reason ``data_end``): the
    recording stopping is not a decision the ladder made, and counting it would turn a gap into a win
    or a loss.

    **A lot whose recording went silent is NOT scored either** (``recording_gap``). CLAUDE.md section 5
    excludes degraded periods, and ``option_book_replay`` measures one the same way: the longest silence
    from the buy, through every observation the exit rules were handed, to the one the lot was sold into,
    over three cycles (:data:`~tbot.research.option_book_replay._DEGRADED_CYCLE_MULTIPLE` x
    ``cycle_seconds``, 180 s at the paper defaults, strictly more than). The live bot would have decided
    inside the hole, on books this tier never had; the sale priced at the first book after it is not the
    strategy's outcome. Counted in ``skipped``, never scored.
    """
    from tbot.compute.timeto import market_date
    from tbot.market_calendar import can_submit_order
    from tbot.research.option_book_replay import (
        _DEGRADED_CYCLE_MULTIPLE,
        BookSnapshot,
        observations_for,
    )
    from tbot.risk.exits import SpotTrail

    entry = float(leg.ask)
    opened_at = od.effective_at(entry_i)
    session = market_date(opened_at)
    snaps = []
    for r in od.rows_of(leg.occ_symbol):
        q = od.book_quote(int(r))
        snaps.append(BookSnapshot(taken_at=q.taken_at, snapshot_key=q.snapshot_key, source=q.source,
                                  session_date=od.day, quotes={leg.occ_symbol: q}))
    placed = observations_for(snaps, leg.occ_symbol)
    lot = Lot(occ_symbol=leg.occ_symbol, expiry=leg.expiry, entry_price=entry, opened_at=opened_at,
              rules=rules)
    spot_trail = SpotTrail()
    seed_from = opened_at - dt.timedelta(minutes=SpotTrail.WINDOW_MIN * 2)
    last_two_sided: tuple[dt.datetime, float] | None = None
    sold: tuple[dt.datetime, float, str] | None = None
    observed_at: list[dt.datetime] = []
    for obs in placed.observations:
        at, quote = obs.at, obs.quote
        if at >= seed_from:
            spot_trail.note(quote.spot, at)
        if sold is not None or at <= opened_at or market_date(at) != session:
            continue
        if not can_submit_order(at)[0]:
            continue                                 # outside the session there is no fill
        observed_at.append(at)
        if quote.mid is not None and quote.bid is not None:
            last_two_sided = (at, quote.bid)
        step = lot.observe(at, quote, closes=closes, spot_trail=spot_trail)
        if step.filled:
            sold = (at, float(quote.bid), str(step.reason))
    if sold is None:
        why = "data_end" if last_two_sided is not None else "no_observation_after_the_buy"
        return LotResult(pnl_dollars=None, exit_reason=why, entry_at=opened_at, entry_ask=entry,
                         scored=False)
    stamps = [opened_at, *observed_at]                # measured from the BUY, through the observation sold into
    longest = max((b - a).total_seconds() for a, b in itertools.pairwise(stamps))
    if longest > float(config["cycle_seconds"]) * _DEGRADED_CYCLE_MULTIPLE:
        return LotResult(pnl_dollars=None, exit_reason="recording_gap", entry_at=opened_at, entry_ask=entry,
                         scored=False)
    at, bid, reason = sold
    fees = _round_trip_fees(market_date(at), bid)
    pnl = (bid - entry) * 100.0 - fees
    return LotResult(pnl_dollars=pnl, exit_reason=reason, entry_at=opened_at, entry_ask=entry,
                     exit_at=at, exit_bid=bid, fees=fees)


def _round_trip_fees(day: dt.date, exit_bid: float) -> float:
    """One contract's round trip on ``day`` in dollars, from ``tbot.broker.fees``.

    ``commission_per_contract`` is host-only (``tests/test_a_settings_row_the_reader_cannot_use_was_accepted.py``):
    only ``broker/fees.py`` may read it from config. Leaving ``commission`` at its default (``None``) routes this
    through ``fees.commission_per_contract()``, the one cached accessor, instead of re-reading the config value
    here -- which is also the value that accessor would return, since both read the same ``load_config()``.
    """
    from tbot.broker.fees import round_trip_fees

    return float(round_trip_fees(1, 1, exit_bid, day))


# ------------------------------------------------------------------ the option tier: every fire
@dataclass
class OptionScore:
    """One strategy side's fires replayed on the recorded book, in dollars per contract."""

    samples_dollars: list[float] = field(default_factory=list)
    dates: list[dt.date] = field(default_factory=list)
    skipped: Counter = field(default_factory=Counter)
    exit_reasons: Counter = field(default_factory=Counter)


def score_option_fires(fires_by_side: Mapping[tuple[str, str], Sequence[tuple[Fire, dt.datetime | None]]],
                       intraday_by_id: Mapping[str, bool], books: OptionBooks, *,
                       config: Mapping[str, Any] | None = None, float_in_force: float | None = None,
                       progress: Callable[[str], None] | None = None,
                       ) -> dict[tuple[str, str], OptionScore]:
    """Replay each fire on the recorded ``webull_chain`` book: the contract, the ask, the live exits, the fees.

    ``fires_by_side`` maps ``(strategy_id, side)`` to ``(fire, actionable_at)`` pairs. A fire is
    entered on the FIRST snapshot whose quotes were true at or after ``actionable_at`` and inside the
    pre-registered action window (2 minutes intraday, before 10:00 daily); later than that it expires,
    exactly as a live entry would. The contract is ``select_contract``'s pick for the fire's side, bought
    at that snapshot's ASK. No contract through every stage (the cost gate included) is counted as
    ``no_contract`` and never scored, and a lot the recording ends on is ``data_end`` and not scored
    either. Two fires on one snapshot buy the same contract at the same price and are replayed
    once, so strategies that fire together are not independent evidence of each other.

    A fire whose entry snapshot falls inside the session-end flatten window is no trade
    (``entry_inside_flatten_window``): the live engine returns before it proposes, so scoring it would
    count a guaranteed round trip the selector never takes. The underlying tier refuses the same entries.
    """
    from tbot.compute.contract_selection import lab_budget
    from tbot.risk.exits import too_late_to_open

    cfg = selection_config(config if config is not None else paper_config(), float_in_force)
    budget = lab_budget(cfg)
    rules = paper_exit_rules(cfg)
    window_ns = int(INTRADAY_ACT_WINDOW.total_seconds() * 1_000_000_000)
    scores = {key: OptionScore() for key in fires_by_side}
    recorded = set(books.option_sessions)
    by_day: dict[dt.date, list[tuple[tuple[str, str], Fire, dt.datetime]]] = defaultdict(list)
    for key, items in fires_by_side.items():
        for fire, when in items:
            if when is None:
                scores[key].skipped["no_actionable_time"] += 1
                continue
            day = when.astimezone(ET).date()
            if day not in recorded:
                scores[key].skipped["session_not_recorded"] += 1
                continue
            by_day[day].append((key, fire, when))
    for day in sorted(by_day):
        od = load_option_day(books, day)
        closes = [(b.ts, float(b.close)) for b in books.bars.get(day, ())]
        done: dict[tuple[int, str], LotResult | None] = {}
        for key, fire, when in sorted(by_day[day], key=lambda t: t[2]):
            score = scores[key]
            if od is None:
                score.skipped["book_unreadable"] += 1
                continue
            a_ns = to_ns(when)
            i = od.first_at_or_after(a_ns)
            if i is None:
                score.skipped["no_snapshot_after_the_signal"] += 1
                continue
            eff = int(od.snap_eff[i])
            if intraday_by_id[fire.strategy_id]:
                late = eff > a_ns + window_ns
            else:
                late = eff >= to_ns(dt.datetime.combine(day, DAILY_ACT_UNTIL, tzinfo=ET))
            if late or not od.in_session(i):
                score.skipped["no_snapshot_inside_the_action_window"] += 1
                continue
            if too_late_to_open(od.effective_at(i), rules):
                score.skipped["entry_inside_flatten_window"] += 1
                continue
            right = "C" if fire.side == "call" else "P"
            if (i, right) not in done:
                try:
                    got = od.pick(i, right, cfg, budget)
                    done[(i, right)] = None if got is None else replay_lot(
                        od, i, got[0], rules=rules, config=cfg, closes=closes)
                except Exception as exc:       # one unreadable lot must not end the whole run; it is counted
                    log.warning("option tier: %s %s at snapshot %d could not be replayed (%s: %s)",
                                day, right, i, type(exc).__name__, exc)
                    done[(i, right)] = LotResult(pnl_dollars=None, exit_reason="replay_error",
                                                 entry_at=od.effective_at(i), entry_ask=math.nan,
                                                 scored=False)
            result = done[(i, right)]
            if result is None:
                score.skipped["no_contract"] += 1
            elif not result.scored:
                score.skipped[result.exit_reason] += 1
            else:
                score.samples_dollars.append(float(result.pnl_dollars))
                score.dates.append(day)
                score.exit_reasons[result.exit_reason] += 1
        if progress:
            progress(f"option tier: {day} {sum(len(s.samples_dollars) for s in scores.values())} lots so far")
    return scores


def option_block(score: OptionScore) -> dict[str, Any]:
    """The ``option`` object of one side in ``backtest.json`` (section 14.2), dollars per contract."""
    return {"samples_dollars": [round(x, 4) for x in score.samples_dollars],
            "first": _iso(min(score.dates, default=None)), "last": _iso(max(score.dates, default=None)),
            "skipped": dict(sorted(score.skipped.items())),
            "exit_reasons": dict(sorted(score.exit_reasons.items()))}


# ------------------------------------------------------------------ the whole run
@dataclass(frozen=True, eq=False)
class BacktestData:
    """Everything :func:`run` reads, loaded once and read-only."""

    tape: MinuteTape
    daily: DailyFile
    books: OptionBooks | None
    config: dict[str, Any]
    float_in_force: float | None = None


@dataclass(frozen=True)
class SignalLibrary:
    """The signal library's functions, so ``run`` reaches them through ONE seam (and a test can fake it)."""

    history_fires: Callable[..., list[Fire]]
    actionable_at: Callable[..., dt.datetime | None]
    build_barset: Callable[..., Any]
    daily_from_minutes: Callable[..., list[Bar]]
    from_bot_bars: Callable[..., list[Bar]]
    specs: Sequence[SignalSpec]


REFERENCE_FROM_MINUTES = frozenset({"S-PULLBACK", "S-BRK20D"})
"""Specs whose price reference levels (the prior close, the prior 20 sessions' high and low) come from
daily bars built from the SAME one-minute tape, so a price is only ever compared with its own source."""

TAPE_DAILY_KEY = "1d"
"""The key under which those tape-built daily bars are handed to the signal library (see ``bars_for_spec``)."""


def load_data(data_dir: Path | str, *, float_in_force: float | None = None,
              expected_splits: Sequence[float] = SPLIT_RATIOS,
              progress: Callable[[str], None] | None = None) -> BacktestData:
    """Load the daily file, the tape and the recorded books under ``data_dir``, read-only.

    ``expected_splits`` is what the tape is asserted to show against the daily file: TSLA's real 5:1 and
    3:1. A caller with another tape (a test) says so; nothing else changes it.
    """
    say = progress or (lambda _msg: None)
    say("daily file")
    daily = load_daily(data_dir)
    say("tape (this reads about 1.7 million rows)")
    tape = load_tape(data_dir, daily.closes, expected_splits=expected_splits, progress=say)
    say("option books")
    books = discover_option_books(data_dir)
    return BacktestData(tape=tape, daily=daily, books=books, config=paper_config(),
                        float_in_force=float_in_force)


def bars_for_spec(spec: SignalSpec, bars: Mapping[str, Sequence[Bar]],
                  tape_daily: Sequence[Bar]) -> Mapping[str, Sequence[Bar]]:
    """The bars one spec reads. Every spec reads the shared set, except the two whose reference
    levels come from the tape's own daily bars (:data:`REFERENCE_FROM_MINUTES`)."""
    if spec.strategy_id in REFERENCE_FROM_MINUTES:
        return {**bars, TAPE_DAILY_KEY: tape_daily}
    return bars


def _clean(obj: Any) -> Any:
    """JSON-safe: numpy scalars to Python, NaN and infinity to ``null`` (never to a number)."""
    if isinstance(obj, dict):
        return {str(k): _clean(v) for k, v in obj.items()}
    if isinstance(obj, (list, tuple)):
        return [_clean(v) for v in obj]
    if isinstance(obj, (np.floating, float)):
        x = float(obj)
        return x if math.isfinite(x) else None
    if isinstance(obj, np.integer):
        return int(obj)
    if isinstance(obj, (np.bool_, bool)):
        return bool(obj)
    if isinstance(obj, dt.datetime):
        return obj.isoformat()
    if isinstance(obj, dt.date):
        return obj.isoformat()
    return obj


def git_sha(repo: Path | None = None) -> str:
    """``git rev-parse HEAD`` of the checkout this module runs from, or ``"unknown"`` (said, not guessed)."""
    # The repository root: src/tbot/shadow_learning/strategy_space/backtest.py is four folders
    # below it (one more since the move under shadow_learning, segregation G).
    where = repo or Path(__file__).resolve().parents[4]
    try:
        done = subprocess.run(["git", "-C", str(where), "rev-parse", "HEAD"], capture_output=True,
                              text=True, timeout=10, check=True)
    except (OSError, subprocess.SubprocessError):
        return "unknown"
    return done.stdout.strip() or "unknown"


def run(data: BacktestData, *, specs: Sequence[SignalSpec] | None = None, z: float = DEFAULT_BOUND_Z,
        min_trades: int = MIN_TRADES_FLOOR, min_fold_fraction: float = DEFAULT_MIN_FOLD_FRACTION,
        library: SignalLibrary | None = None,
        progress: Callable[[str], None] | None = None) -> dict[str, Any]:
    """The whole backtest: the section 14.2 JSON, with raw samples and the folds of both tiers.

    ``z``, ``min_trades`` and ``min_fold_fraction`` are the gate's settings; they are carried into the
    file for the reader and are not applied here (``evidence.gate`` is the one place that judges).
    ``min_trades`` cannot go below the sample floor of 30.

    The signal library (``tbot.shadow_learning.strategy_space.signals`` and ``.bars``, group G1) is imported HERE, on
    first use, so this module imports without it.
    """
    if min_trades < MIN_TRADES_FLOOR:
        raise ValueError(f"min_trades {min_trades} is under the sample floor of {MIN_TRADES_FLOOR}")
    say = progress or (lambda _msg: None)
    if library is None:
        from tbot.shadow_learning.strategy_space import bars as ss_bars
        from tbot.shadow_learning.strategy_space import catalog as ss_catalog
        from tbot.shadow_learning.strategy_space import signals as ss_signals

        library = SignalLibrary(
            history_fires=ss_signals.history_fires, actionable_at=ss_signals.actionable_at,
            build_barset=ss_bars.build_barset, daily_from_minutes=ss_bars.daily_from_minutes,
            from_bot_bars=ss_bars.from_bot_bars, specs=ss_catalog.SPECS)
    chosen = tuple(specs if specs is not None else library.specs)
    intraday_by_id = {s.strategy_id: s.timeframe in INTRADAY for s in chosen}
    rules = paper_exit_rules(data.config)                  # the flatten window both tiers refuse entries in

    say("friction hurdle")
    hurdle_bp, hurdle = measure_hurdle_bp(data.books, config=data.config,
                                          float_in_force=data.float_in_force, progress=say)
    say(f"hurdle {hurdle_bp:.3f} bp over {hurdle['n']} picks")

    def actionable(spec: SignalSpec) -> Callable[[Fire], dt.datetime | None]:
        return lambda fire: library.actionable_at(spec, fire, next_session_open=calendar_next_session_open)

    say("underlying tier: building bars from the tape")
    minutes = minute_bars(data.tape)
    tape_now = from_ns(int(data.tape.close_ns[-1])) + dt.timedelta(minutes=1)
    tape_bars = library.build_barset(minutes, list(data.daily.bars), now=tape_now).bars
    tape_daily = library.daily_from_minutes(minutes, now=tape_now)
    underlying: dict[tuple[str, str], UnderlyingScore] = {}
    for spec in chosen:
        fires = library.history_fires(spec, bars_for_spec(spec, tape_bars, tape_daily))
        for side in SIDES:
            underlying[(spec.strategy_id, side)] = score_underlying(
                [f for f in fires if f.side == side], tape=data.tape, side=side,
                intraday=intraday_by_id[spec.strategy_id], actionable=actionable(spec),
                hurdle_bp=hurdle_bp, rules=rules)
        say(f"underlying tier: {spec.strategy_id} {len(fires)} fires")
    del minutes, tape_bars, tape_daily

    option: dict[tuple[str, str], OptionScore] = {}
    books = data.books
    if books is not None and books.option_sessions:
        say("option tier: building bars from the Webull minutes")
        webull = sorted((b for day in books.option_sessions for b in books.bars[day]), key=lambda b: b.ts)
        w_minutes = library.from_bot_bars(webull)
        w_now = w_minutes[-1].end + dt.timedelta(hours=1)
        w_bars = library.build_barset(w_minutes, list(data.daily.bars), now=w_now).bars
        w_daily = library.daily_from_minutes(w_minutes, now=w_now)
        pairs: dict[tuple[str, str], list[tuple[Fire, dt.datetime | None]]] = {}
        for spec in chosen:
            fires = library.history_fires(spec, bars_for_spec(spec, w_bars, w_daily))
            when = actionable(spec)
            for side in SIDES:
                pairs[(spec.strategy_id, side)] = [(f, when(f)) for f in fires if f.side == side]
        option = score_option_fires(pairs, intraday_by_id, books, config=data.config,
                                    float_in_force=data.float_in_force, progress=say)
    else:
        say("option tier: no session has both a webull_chain book and Webull minute bars")

    sides = []
    for spec in chosen:
        for side in SIDES:
            key = (spec.strategy_id, side)
            sides.append({
                "strategy_id": spec.strategy_id, "side": side,
                "underlying": underlying_block(underlying[key], intraday=intraday_by_id[spec.strategy_id]),
                "option": option_block(option.get(key, OptionScore()))})
    payload = {
        "schema": SCHEMA_VERSION, "generated_at": dt.datetime.now(dt.UTC).isoformat(),
        "git_sha": git_sha(), "z": z, "min_trades": min_trades, "min_fold_fraction": min_fold_fraction,
        "hurdle": hurdle,
        "data": {"minutes": data.tape.info, "daily": data.daily.info,
                 "option_books": data.books.info if data.books is not None else {
                     "source": None, "first": None, "last": None, "sessions": 0}},
        "method": METHOD,
        "sides": sides}
    return _clean(payload)


METHOD = {
    "underlying": ("TSLA only. Entry: the open of the first one-minute bar at or after signals.actionable_at "
                   "inside the action window (intraday: the next minute; daily and weekly: the next "
                   "session's 09:45 bar), and not inside the session-end flatten window "
                   "(tbot.risk.exits.too_late_to_open: from 15:39, from 12:39 on a 13:00 close). Exit: the "
                   "close of the bar stamped min(entry + 60 minutes, 15:40 ET, the session's last minute). "
                   "Outcome in basis points, signed, MINUS the measured hurdle. Folds: calendar years "
                   "(daily, weekly) or Monday-Friday weeks (intraday), folds with fewer than 5 fires left "
                   "out of fold_means. Not charged: the live selector acts once per 60-second cycle, so a "
                   "live entry is up to about a cycle later than this one (on average about half a cycle)."),
    "option": ("Recorded webull_chain books only. The contract opening_drive.select_contract picks at the "
               "first snapshot after the fire is actionable, bought at the ASK; sold by the live "
               "should_exit at later BIDS (decide on one observation, fill on the next); fees from "
               "tbot.broker.fees. Dollars per contract. The exit rules read the worse of a row's own age "
               "and its book's, as the live engine does. Counted and never scored: no contract through the "
               "cost gate (skipped.no_contract), an entry inside the session-end flatten window "
               "(skipped.entry_inside_flatten_window), a recording silent for more than three cycles "
               "between the buy and the sale (skipped.recording_gap)."),
    "tiers": "never pooled: underlying is basis points on TSLA, option is dollars on a contract",
}


def write_atomically(path: Path, payload: Mapping[str, Any]) -> None:
    """Write JSON beside ``path`` and rename it into place: a reader sees the old file or the new, never half."""
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(prefix=path.name + ".", suffix=".tmp", dir=path.parent)
    try:
        with os.fdopen(fd, "w") as fh:
            json.dump(payload, fh, separators=(",", ":"), allow_nan=False)
            fh.write("\n")
            fh.flush()
            os.fsync(fh.fileno())
        os.chmod(tmp, 0o644)                  # mkstemp makes a private file; this one is committed
        os.replace(tmp, path)
    except BaseException:
        with contextlib.suppress(OSError):
            os.unlink(tmp)
        raise


def is_under(path: Path, directory: Path) -> bool:
    """Is ``path`` inside ``directory`` once both are resolved (symbolic links followed)?"""
    return path.resolve().is_relative_to(directory.resolve())


def summary_lines(payload: Mapping[str, Any]) -> list[str]:
    """One line per strategy side, for the CLI: the two tiers side by side but never merged."""
    lines = []
    for row in payload["sides"]:
        u, o = row["underlying"], row["option"]
        xs = u["samples_bp"]
        mean = f"{sum(xs) / len(xs):+.2f}bp" if xs else "n/a"
        positive = sum(1 for m in u["fold_means"] if m > 0)
        opt = o["samples_dollars"]
        omean = f"{sum(opt) / len(opt):+.2f}$" if opt else "n/a"
        lines.append(f"{row['strategy_id']:<12} {row['side']:<4} underlying n={len(xs):>6} "
                     f"(non-overlapping {u['n_non_overlapping']:>5}) mean={mean:>10} "
                     f"folds+ {positive}/{len(u['fold_means'])}   option n={len(opt):>4} mean={omean:>9}")
    return lines


def warnings_of(payload: Mapping[str, Any]) -> list[str]:
    """What a reader must see before trusting the file: lots or snapshots that could not be replayed, and
    the lots left out for a recording gap."""
    out = []
    bad_lots = sum(row["option"]["skipped"].get("replay_error", 0) for row in payload["sides"])
    if bad_lots:
        out.append(f"WARNING: {bad_lots} option-tier fire(s) could not be replayed (skipped.replay_error); "
                   "see the log lines above")
    gaps = sum(row["option"]["skipped"].get("recording_gap", 0) for row in payload["sides"])
    if gaps:
        out.append(f"NOTE: {gaps} option-tier fire(s) were left out because the recording was silent for more "
                   "than three cycles between the buy and the sale (skipped.recording_gap)")
    if payload["hurdle"].get("pick_errors"):
        out.append(f"WARNING: {payload['hurdle']['pick_errors']} snapshot(s) could not be read for the hurdle "
                   "(hurdle.pick_errors)")
    return out
