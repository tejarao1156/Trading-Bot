"""A shadow record of big fast moves of the underlying (PD-2, 21 Nov 2026). Record only.

The pump-and-dump study of 19 Nov 2026 (``docs/research/pump-and-dump-2026-11-19.md``, section 5 row PD-2) asked for a
record of "every 3-sigma 5-minute move and every 5% move within 30 minutes (the evidence's own trigger), with the next
30 minutes and what ``long_term`` did". The family it belongs to (direction filters on the tape) is dead until a new data
tier; PD-3 (a shadow rule) and PD-4 (a shadow exit arm) need the operator's word. This module builds none of them. It
writes down what the stored tape says, once a day after the close, so a later decision rests on a sample that grows on
its own.

**The two triggers, written once (pre-registered here, before any live row exists).**

* ``sigma5m``: the close-to-close log return of a 5-minute window of 1-minute bars is at least
  :data:`SIGMA_MULT` (3) times ``sigma5``. ``sigma5`` is :data:`WINDOW_MIN` ``** 0.5`` times the standard deviation of
  the 1-minute close-to-close log returns of the previous :data:`PRIOR_SESSIONS` sessions of THIS tape source: known
  before the open, so the trigger is causal (the study's own scale, P2-detect section 1.1). With fewer than
  :data:`MIN_PRIOR_RETURNS` prior returns the scale is unknown, no ``sigma5m`` move is recorded for the day (unknown is not
  zero; the day's note says so) and ``pct30m`` still runs.
* ``pct30m``: the close-to-close move over 30 minutes is at least :data:`PCT30_THRESHOLD` percent.

Every time here is a bar's OPEN stamp (``bars/webull-<date>.jsonl`` stamps a 1-minute bar by its start); the close it
stands for is one minute later. Distances are between bars of one tape, so a 5-minute or 30-minute window is exact.
A trigger fires at the FIRST minute the window crosses its line. A recorded move owns the following
:data:`FORWARD_MIN` minutes: a later crossing of the same trigger inside them is the same episode and is not a second
row (overlapping windows are not independent observations, CLAUDE.md section 5). A different trigger is its own row.

For each move the record keeps the spot at the trigger, the close :data:`FORWARD_MIN` minutes later (NULL when the tape
has no bar at that minute: past the close, or a hole), and ``long_term_action``: what the ``long_term`` strategy did
from the trigger to :data:`FORWARD_MIN` minutes after it, from the ledger's round trips (NULL when they could not be
read).

**Quality.** A move whose window or next 30 minutes touches a degraded window of the record (the desk could not act, or
the loop ran no cycle) or has more than :data:`MAX_TAPE_HOLES` missing minutes in it is ``degraded``; with the windows
unreadable it is ``unknown``. It is recorded and labelled, never counted as a market event (CLAUDE.md section 5: an
outage is not a market condition).

Read-only on the tape and the ledger apart from its own table; nothing here is read by anything that trades
(``tests/test_big_moves_cannot_reach_the_live_desk.py``). Not claimed: that a move predicts anything. Every figure is
one regime, post hoc.
"""

from __future__ import annotations

import datetime as dt
import itertools
import json
import logging
import math
import sqlite3
from collections import Counter
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from tbot.market_calendar import ET, Session, session_for
from tbot.storage import big_moves as store

log = logging.getLogger(__name__)

__all__ = [
    "BigMove",
    "TapeDay",
    "detect",
    "last_run_date",
    "load_final_closes",
    "long_term_action",
    "maybe_run_nightly",
    "minute_scale",
    "quality_of",
    "run_day",
]

SIGMA_MULT = 3.0
WINDOW_MIN = 5
PCT30_THRESHOLD = 5.0
"""Percent."""
LONG_WINDOW_MIN = 30
FORWARD_MIN = 30
PRIOR_SESSIONS = 5
MIN_PRIOR_RETURNS = 380
"""About one full session of 1-minute returns (a 390-bar session has 389 consecutive pairs): fewer is too little to say
what a normal 5 minutes is."""
MAX_TAPE_HOLES = 2
"""Missing minutes inside a move's window and next 30 minutes beyond which the tape is not trusted."""
STATE_FILE = "big_moves_nightly.json"


@dataclass(frozen=True, slots=True)
class BigMove:
    """One trigger fired on the tape. The plain facts of the move; what the ledger says is added by :func:`run_day`."""

    trigger: str
    started_at: dt.datetime
    triggered_at: dt.datetime
    direction: str
    move_pct: float
    sigma_mult: float | None
    spot_at_trigger: float
    spot_plus_30m: float | None
    spot_plus_30m_at: dt.datetime | None


@dataclass(frozen=True, slots=True)
class TapeDay:
    """One session's final 1-minute closes, oldest first, and where they came from."""

    closes: tuple[tuple[dt.datetime, float], ...]
    source: str | None
    unmatched: int
    path: str


class MixedTapeSources(ValueError):
    """The tape file holds more than one source or delay tier; one record never mixes them."""


def load_final_closes(path: str | Path, *, session: Session, symbol: str = "TSLA", interval: str = "1m") -> TapeDay:
    """The final 1-minute closes of ``session`` from a ``webull-<date>.jsonl`` file.

    The same rule as ``research.eod_review.load_final_bars`` (kept apart because the bot may not import the review; a
    test runs both on one file): a bar is used only when a ``final`` line names the ``content_hash`` of one of its
    ``version`` lines, and the LAST final for a bar time wins. One source and one delay tier only. A missing file is an
    empty day, never zero bars. Raises :class:`MixedTapeSources` for a file that mixes tiers."""
    versions: dict[tuple[str, str], dict[str, Any]] = {}
    finals: dict[str, str] = {}
    tiers: set[tuple[Any, Any]] = set()
    try:
        with open(path, encoding="utf-8") as handle:
            for line in handle:
                try:
                    rec = json.loads(line)
                except ValueError:
                    continue
                if not isinstance(rec, dict) or rec.get("symbol") != symbol or rec.get("interval") != interval:
                    continue
                kind, bar_ts = rec.get("kind"), rec.get("bar_ts")
                if not isinstance(bar_ts, str):
                    continue
                if kind == "version":
                    versions[(bar_ts, str(rec.get("content_hash")))] = rec
                    tiers.add((rec.get("source"), rec.get("delay_minutes")))
                elif kind == "final":
                    finals[bar_ts] = str(rec.get("content_hash"))
                    tiers.add((rec.get("source"), rec.get("delay_minutes")))
    except OSError:
        return TapeDay((), None, 0, str(path))
    if len(tiers) > 1:
        raise MixedTapeSources(f"{path}: more than one source or delay tier {sorted(map(str, tiers))}")
    closes: list[tuple[dt.datetime, float]] = []
    unmatched = 0
    for bar_ts, digest in finals.items():
        rec = versions.get((bar_ts, digest))
        try:
            when = dt.datetime.fromisoformat(bar_ts)
        except ValueError:
            when = None
        if rec is None or when is None or when.tzinfo is None:
            unmatched += 1
            continue
        if not (session.open <= when < session.close):
            continue
        try:
            close = float(rec["c"])
        except (KeyError, TypeError, ValueError):
            unmatched += 1
            continue
        if math.isfinite(close) and close > 0.0:
            closes.append((when, close))
    closes.sort(key=lambda c: c[0])
    source = next(iter(tiers))[0] if tiers else None
    return TapeDay(tuple(closes), None if source is None else str(source), unmatched, str(path))


def minute_scale(sessions: Sequence[Sequence[tuple[dt.datetime, float]]]) -> float | None:
    """The standard deviation of the 1-minute close-to-close log returns of ``sessions`` (each oldest first), as a plain
    fraction (not basis points), or ``None`` when there are fewer than :data:`MIN_PRIOR_RETURNS` returns. A return is
    taken only between two bars one minute apart: a hole is not bridged (a two-minute return is not a one-minute one)."""
    returns: list[float] = []
    for closes in sessions:
        for (t0, c0), (t1, c1) in itertools.pairwise(closes):
            if t1 - t0 == dt.timedelta(minutes=1):
                returns.append(math.log(c1 / c0))
    if len(returns) < MIN_PRIOR_RETURNS:
        return None
    mean = sum(returns) / len(returns)
    return math.sqrt(sum((r - mean) ** 2 for r in returns) / (len(returns) - 1))


def detect(closes: Sequence[tuple[dt.datetime, float]], *, scale: float | None) -> list[BigMove]:
    """The big fast moves of one session's closes (oldest first), under the two triggers in the module docstring.

    ``scale`` is the 1-minute return standard deviation of the previous sessions (:func:`minute_scale`), or ``None`` when
    unknown (no ``sigma5m`` move is then reported). A window needs bars at both its ends exactly :data:`WINDOW_MIN` or
    :data:`LONG_WINDOW_MIN` minutes apart: a hole at an end skips that window. Pure."""
    by_time = {t: c for t, c in closes}
    out: list[BigMove] = []
    owned_until: dict[str, dt.datetime] = {}
    for t, close in closes:
        for trigger, minutes in (("sigma5m", WINDOW_MIN), ("pct30m", LONG_WINDOW_MIN)):
            if trigger == "sigma5m" and scale is None:
                continue
            if t < owned_until.get(trigger, t):
                continue
            start = t - dt.timedelta(minutes=minutes)
            before = by_time.get(start)
            if before is None:
                continue
            ret = math.log(close / before)
            if trigger == "sigma5m":
                sigma5 = scale * math.sqrt(WINDOW_MIN)
                if sigma5 <= 0.0 or abs(ret) < SIGMA_MULT * sigma5:
                    continue
                mult: float | None = abs(ret) / sigma5
            else:
                if abs(close / before - 1.0) * 100.0 < PCT30_THRESHOLD:
                    continue
                mult = None
            end = t + dt.timedelta(minutes=FORWARD_MIN)
            after = by_time.get(end)
            out.append(BigMove(
                trigger=trigger, started_at=start, triggered_at=t, direction="up" if ret > 0 else "down",
                move_pct=(close / before - 1.0) * 100.0, sigma_mult=mult, spot_at_trigger=close,
                spot_plus_30m=after, spot_plus_30m_at=end if after is not None else None))
            owned_until[trigger] = end
    out.sort(key=lambda m: (m.triggered_at, m.trigger))
    return out


def quality_of(move: BigMove, windows: Sequence[Any] | None, tape_times: Sequence[dt.datetime]) -> str:
    """``clean``, ``degraded`` or ``unknown`` for one move. ``windows`` are the record's degraded windows
    (``DegradedWindow``: ``start``, ``end``); ``None`` says they could not be read, and nothing is then claimed. The
    span checked runs from the move's start to :data:`FORWARD_MIN` minutes after the trigger; more than
    :data:`MAX_TAPE_HOLES` minutes with no bar in it is a degraded tape."""
    if windows is None:
        return "unknown"
    end = move.triggered_at + dt.timedelta(minutes=FORWARD_MIN)
    if any(w.start < end and w.end > move.started_at for w in windows):
        return "degraded"
    # Bars exist only inside the session: a move late in the day has no bar 30 minutes later by design (that is
    # `spot_plus_30m` NULL, not a hole), so the tape is only expected up to the session's last bar.
    session = session_for(move.triggered_at.astimezone(ET).date())
    last_bar = end if session is None else min(end, session.close - dt.timedelta(minutes=1))
    present = sum(1 for t in tape_times if move.started_at <= t <= last_bar)
    expected = int((last_bar - move.started_at).total_seconds() // 60) + 1
    return "degraded" if expected - present > MAX_TAPE_HOLES else "clean"


def long_term_action(trips: Sequence[Any] | None, move: BigMove) -> str | None:
    """What ``long_term`` did from the move's trigger to :data:`FORWARD_MIN` minutes after it, from the ledger's round
    trips: a lot it opened (side, time, and whether that was with or against the move), one it closed, one it held
    through. ``None`` when the trips could not be read (unknown is not "did nothing")."""
    if trips is None:
        return None
    from tbot.data.chain import parse_occ_symbol

    start, end = move.triggered_at, move.triggered_at + dt.timedelta(minutes=FORWARD_MIN)
    notes: list[str] = []
    for trip in sorted(trips, key=lambda t: t.opened_at):
        if (getattr(trip, "why_bought", None) or {}).get("strategy") != "long_term":
            continue
        try:
            side = "call" if parse_occ_symbol(trip.occ_symbol)[2] == "C" else "put"
        except ValueError:
            side = "contract"
        with_move = (side == "call") == (move.direction == "up")
        opened_in, closed_in = start <= trip.opened_at <= end, start <= trip.closed_at <= end
        if opened_in:
            notes.append(f"opened a {side} at {trip.opened_at.astimezone(ET):%H:%M} "
                         f"({'with' if with_move else 'against'} the move)")
        if closed_in:
            notes.append(f"closed a {side} at {trip.closed_at.astimezone(ET):%H:%M}")
        if trip.opened_at < start and trip.closed_at > end:
            notes.append(f"held a {side} through ({'with' if with_move else 'against'} the move)")
    if not notes:
        return "no long_term lot opened, closed or held in the window"
    counted = Counter(notes)
    return "; ".join(note if n == 1 else f"{note} x{n}" for note, n in counted.items())


def run_day(conn: sqlite3.Connection, bars_dir: str | Path, day: dt.date, *, windows: Sequence[Any] | None,
            trips: Sequence[Any] | None) -> tuple[int, str]:
    """Detect and record one session's big moves. Returns ``(rows written, a one-line note)``. Never raises.

    The tape is ``bars_dir / f"webull-{day}.jsonl"``; the scale comes from the previous :data:`PRIOR_SESSIONS`
    sessions' files of the same source. A day with no tape, or a tape that mixes tiers, writes nothing and says so."""
    session = session_for(day)
    if session is None:
        return 0, f"{day}: not a session"
    folder = Path(bars_dir)
    try:
        today = load_final_closes(folder / f"webull-{day.isoformat()}.jsonl", session=session)
    except MixedTapeSources as exc:
        return 0, f"{day}: tape refused ({exc})"
    if not today.closes:
        return 0, f"{day}: no stored tape, so no move is read"
    prior: list[tuple[tuple[dt.datetime, float], ...]] = []
    cursor, looked = day, 0
    while len(prior) < PRIOR_SESSIONS and looked < 14:
        cursor -= dt.timedelta(days=1)
        looked += 1
        earlier = session_for(cursor)
        if earlier is None:
            continue
        try:
            tape = load_final_closes(folder / f"webull-{cursor.isoformat()}.jsonl", session=earlier)
        except MixedTapeSources:
            continue
        if tape.closes and tape.source == today.source:
            prior.append(tape.closes)
    scale = minute_scale(prior)
    moves = detect(today.closes, scale=scale)
    times = [t for t, _ in today.closes]
    rows = [store.BigMoveRow(
        day=day, trigger=m.trigger, started_at=m.started_at, triggered_at=m.triggered_at, direction=m.direction,
        move_pct=m.move_pct, sigma_mult=m.sigma_mult, spot_at_trigger=m.spot_at_trigger,
        spot_plus_30m=m.spot_plus_30m, spot_plus_30m_at=m.spot_plus_30m_at,
        quality=quality_of(m, windows, times), tape_source=today.source,
        long_term_action=long_term_action(trips, m)) for m in moves]
    written = store.record_moves(conn, rows)
    note = (f"{day}: {len(moves)} big move(s) on {len(today.closes)} bars"
            + ("" if scale is not None else "; the 1-minute scale is unknown (too few prior sessions), so no sigma5m move was read"))
    return written, note


def last_run_date(data_dir: str | Path) -> dt.date | None:
    """The market date this pass last ran for, from its own once-a-day marker, or ``None``."""
    try:
        raw = json.loads((Path(data_dir) / STATE_FILE).read_text(encoding="utf-8"))
        return dt.date.fromisoformat(str(raw.get("last_run_date")))
    except (OSError, ValueError, TypeError, AttributeError):
        return None


def _mark_run(data_dir: str | Path, day: dt.date) -> None:
    import contextlib
    import os
    import tempfile

    path = Path(data_dir) / STATE_FILE
    with contextlib.suppress(OSError):
        path.parent.mkdir(parents=True, exist_ok=True)
        fd, tmp = tempfile.mkstemp(dir=str(path.parent), prefix=STATE_FILE + ".")
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            json.dump({"last_run_date": day.isoformat()}, handle)
        os.replace(tmp, path)


def _latest_closed_session(now: dt.datetime) -> dt.date | None:
    """The date of the most recent session that has closed at ``now`` (within the last 10 days), or ``None``."""
    day = now.astimezone(ET).date()
    for _ in range(10):
        session = session_for(day)
        if session is not None and session.close <= now:
            return day
        day -= dt.timedelta(days=1)
    return None


def maybe_run_nightly(conn: sqlite3.Connection, config: Mapping[str, Any], *, now: dt.datetime) -> str | None:
    """Once per session, after its close, record that session's big moves. Returns the pass's one-line note, or ``None``
    when nothing is due (no session has closed yet that this pass has not covered). Never raises.

    The session is the most recent one whose close has passed: at 16:05 it is today's; at 07:05 the next morning, after a
    restart overnight, it is yesterday's (a pass missed at the close is made up, as the review is run for a missed day),
    and over a weekend it is Friday's, once. Called from ``Application._run_big_moves_nightly`` (hunk H9), which logs the
    note at INFO and does nothing else. The once-a-day marker (``big_moves_nightly.json`` in the data directory) is written
    only after the pass ran, so a pass that failed is tried again by the next cycle. Reads the ledger and the stored tape;
    writes only ``big_move_record`` and the marker."""
    if now.tzinfo is None:
        raise ValueError("maybe_run_nightly: now must be tz-aware")
    target = _latest_closed_session(now)
    if target is None:
        return None
    data_dir = config.get("data_dir") or str(Path.home() / ".trading-bot")
    done = last_run_date(data_dir)
    if done is not None and done >= target:
        return None
    try:
        from tbot.storage.roundtrips import read_round_trips
        from tbot.storage.shadow import all_degraded_windows

        try:
            windows: Sequence[Any] | None = all_degraded_windows(conn)
        except sqlite3.Error:
            windows = None
        read = read_round_trips(conn)
        trips = None if read is None else read[0]
        written, note = run_day(conn, Path(data_dir) / "bars", target, windows=windows, trips=trips)
    except Exception:
        log.exception("big moves: the nightly record failed; trading unaffected")
        return None
    _mark_run(data_dir, target)
    return f"{note}; {written} row(s) written"
