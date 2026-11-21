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
from tbot.storage.db import write_lock

log = logging.getLogger(__name__)

__all__ = [
    "BigMove",
    "DayPass",
    "OpenLot",
    "TapeDay",
    "detect",
    "last_run_date",
    "load_final_closes",
    "long_term_action",
    "maybe_run_nightly",
    "minute_scale",
    "quality_of",
    "read_open_long_term_lots",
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
MIN_TAPE_BARS = 60
"""Fewer stored bars than this is "too short to judge" (``no_tape`` in the coverage record): a 30-minute window and the next
30 minutes need an hour of tape before any move can be read."""
MAX_ATTEMPTS = 3
"""Attempts the pass makes at one session before it gives up on it (a pass that fails is retried by the next cycle; a
deterministic fault must not be retried, and logged, every minute for ever)."""
MAX_CATCH_UP_SESSIONS = 5
"""How many missed closed sessions a restart makes up. Older ones are left (and said)."""
BAR_MIN = 1
"""A bar's close is this many minutes after its open stamp: a move is knowable then, not at its stamp."""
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


@dataclass(frozen=True, slots=True)
class OpenLot:
    """A ``long_term`` lot that is still open: its contract and when it was opened (``None`` when the ledger's stamp could
    not be placed)."""

    occ_symbol: str
    opened_at: dt.datetime | None


def read_open_long_term_lots(conn: sqlite3.Connection) -> list[OpenLot] | None:
    """The ``long_term`` lots still open in the ledger, from its ``long_term_fills`` view (``read_round_trips`` returns
    CLOSED trips only, so a lot still open when the pass runs, for example a same-day sale that did not fill, is read here).
    A contract is open while its entry fills exceed its exit fills; its open time is the first entry fill after the last
    moment it was flat. ``None`` when the ledger could not be read (unknown is not "none open"). Read only."""
    try:
        with write_lock():          # the shared connection: a page request on it at the same time returns torn rows
            rows = conn.execute(
                "SELECT c.occ_symbol, f.qty, f.filled_at FROM long_term_fills f "
                "JOIN option_contract c ON c.contract_id = f.contract_id ORDER BY f.fill_id").fetchall()
    except sqlite3.Error as exc:
        log.warning("big moves: the open long_term lots could not be read: %s", exc)
        return None
    held: dict[str, int] = {}
    opened: dict[str, dt.datetime | None] = {}
    for occ_symbol, qty, filled_at in rows:
        try:
            when: dt.datetime | None = dt.datetime.fromisoformat(filled_at)
        except (TypeError, ValueError):
            when = None
        if when is not None and when.tzinfo is None:
            when = None                                    # a naive stamp is not placed by guessing a zone
        before = held.get(occ_symbol, 0)
        held[occ_symbol] = before + int(qty or 0)
        if before <= 0 < held[occ_symbol]:
            opened[occ_symbol] = when
    return [OpenLot(occ, opened.get(occ)) for occ, n in sorted(held.items()) if n > 0]


def long_term_action(trips: Sequence[Any] | None, move: BigMove, *, open_lots: Sequence[OpenLot] | None) -> str | None:
    """What ``long_term`` did in the 30 minutes after the move was KNOWABLE, from the ledger.

    The window opens at the bar's close (:data:`BAR_MIN` minute after the trigger's open stamp: a lot opened inside that
    minute was opened before the move could be seen) and runs :data:`FORWARD_MIN` minutes. Closed trips say a lot it opened
    (side, time, with or against the move), one it closed, one it held through; ``open_lots`` (from
    :func:`read_open_long_term_lots`) says the same of a lot that is still open, as an open lot. ``None`` when the trips
    could not be read (unknown is not "did nothing"); with ``open_lots`` unread the text says so instead of claiming no lot."""
    if trips is None:
        return None
    from tbot.data.chain import parse_occ_symbol

    start = move.triggered_at + dt.timedelta(minutes=BAR_MIN)
    end = start + dt.timedelta(minutes=FORWARD_MIN)

    def side_of(occ_symbol: str) -> str:
        try:
            return "call" if parse_occ_symbol(occ_symbol)[2] == "C" else "put"
        except ValueError:
            return "contract"

    def with_move(side: str) -> str:
        return "with" if (side == "call") == (move.direction == "up") else "against"

    notes: list[str] = []
    for trip in sorted(trips, key=lambda t: t.opened_at):
        if (getattr(trip, "why_bought", None) or {}).get("strategy") != "long_term":
            continue
        side = side_of(trip.occ_symbol)
        if start <= trip.opened_at <= end:
            notes.append(f"opened a {side} at {trip.opened_at.astimezone(ET):%H:%M} ({with_move(side)} the move)")
        if start <= trip.closed_at <= end:
            notes.append(f"closed a {side} at {trip.closed_at.astimezone(ET):%H:%M}")
        if trip.opened_at < start and trip.closed_at > end:
            notes.append(f"held a {side} through ({with_move(side)} the move)")
    for lot in open_lots or ():
        side = side_of(lot.occ_symbol)
        if lot.opened_at is None:
            notes.append(f"an open {side} lot of unknown open time")
        elif lot.opened_at > end:
            continue
        elif lot.opened_at >= start:
            notes.append(f"opened a {side} at {lot.opened_at.astimezone(ET):%H:%M} ({with_move(side)} the move), still open")
        else:
            notes.append(f"held a {side} through ({with_move(side)} the move), still open")
    unread = "" if open_lots is not None else "; open lots were not read"
    if not notes:
        if open_lots is None:
            return "no closed long_term lot opened, closed or held in the window; open lots were not read"
        return "no long_term lot opened, closed or held in the window"
    counted = Counter(notes)
    return "; ".join(note if n == 1 else f"{note} x{n}" for note, n in counted.items()) + unread


@dataclass(frozen=True, slots=True)
class DayPass:
    """What one session's pass did: the status written to ``big_move_coverage`` (``ran``, ``no_tape``, ``write_failed``),
    the moves found, the rows written (``None`` when the ledger could not be written), the stored bars read and a one-line
    note."""

    day: dt.date
    status: str
    found: int | None
    written: int | None
    tape_rows: int | None
    note: str


def run_day(conn: sqlite3.Connection, bars_dir: str | Path, day: dt.date, *, windows: Sequence[Any] | None,
            trips: Sequence[Any] | None, open_lots: Sequence[OpenLot] | None = None,
            now: dt.datetime | None = None) -> DayPass:
    """Detect and record one session's big moves, and leave its coverage row (``ran``, ``no_tape`` or ``write_failed``:
    R2 of the wave-2 review, so an empty day in ``big_move_record`` can be told from a day the pass did not cover). Never
    raises (the ledger writes log their own failures).

    The tape is ``bars_dir / f"webull-{day}.jsonl"``; the scale comes from the previous :data:`PRIOR_SESSIONS`
    sessions' files of the same source. A session with no tape, a tape that mixes tiers or one shorter than
    :data:`MIN_TAPE_BARS` is ``no_tape``: no move is claimed either way."""
    stamp = now if now is not None and now.tzinfo is not None else dt.datetime.now(dt.UTC)
    session = session_for(day)
    if session is None:
        return DayPass(day, "no_tape", None, None, None, f"{day}: not a session")
    folder = Path(bars_dir)

    def no_tape(why: str, rows: int | None) -> DayPass:
        store.record_coverage(conn, day, status="no_tape", moves=None, tape_rows=rows, detail=why, ran_at=stamp)
        return DayPass(day, "no_tape", None, None, rows, f"{day}: {why}")

    try:
        today = load_final_closes(folder / f"webull-{day.isoformat()}.jsonl", session=session)
    except MixedTapeSources as exc:
        return no_tape(f"tape refused ({exc})", None)
    if not today.closes:
        return no_tape("no stored tape, so no move is read", 0)
    if len(today.closes) < MIN_TAPE_BARS:
        return no_tape(f"the stored tape has {len(today.closes)} bars, too few to judge (at least {MIN_TAPE_BARS})",
                       len(today.closes))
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
        long_term_action=long_term_action(trips, m, open_lots=open_lots)) for m in moves]
    written = store.record_moves(conn, rows)
    note = (f"{day}: {len(moves)} big move(s) on {len(today.closes)} bars"
            + ("" if scale is not None else
               "; the 1-minute scale is unknown (too few prior sessions), so no sigma5m move was read"))
    if written is None:
        store.record_coverage(conn, day, status="write_failed", moves=len(moves), tape_rows=len(today.closes),
                              detail=f"{len(moves)} move(s) found and not written", ran_at=stamp)
        return DayPass(day, "write_failed", len(moves), None, len(today.closes), note + "; the write failed")
    store.record_coverage(conn, day, status="ran", moves=len(moves), tape_rows=len(today.closes),
                          detail=None if scale is not None else "the 1-minute scale was unknown: no sigma5m move was read",
                          ran_at=stamp)
    return DayPass(day, "ran", len(moves), written, len(today.closes), note)


# ------------------------------------------------------------------------------------------ the once-a-session pass
_MEMORY: dict[str, dict[str, Any]] = {}
"""The pass's state as this process knows it, by data directory. The marker file is the record that survives a restart; this
keeps a marker that could not be written from being retried every cycle for the rest of the process's life."""


def _empty_state() -> dict[str, Any]:
    return {"last_run_date": None, "attempts": {}}


def _read_state(data_dir: str | Path) -> dict[str, Any]:
    """The pass's state: the marker file and this process's memory, whichever is further on (the later ``last_run_date``,
    the larger attempt count per session)."""
    state = _empty_state()
    sources: list[Mapping[str, Any]] = []
    try:
        raw = json.loads((Path(data_dir) / STATE_FILE).read_text(encoding="utf-8"))
        if isinstance(raw, dict):
            sources.append(raw)
    except (OSError, ValueError, TypeError):
        pass
    sources.append(_MEMORY.get(str(data_dir), {}))
    for raw in sources:
        try:
            when = dt.date.fromisoformat(str(raw.get("last_run_date")))
        except (ValueError, TypeError):
            when = None
        if when is not None and (state["last_run_date"] is None or when > state["last_run_date"]):
            state["last_run_date"] = when
        attempts = raw.get("attempts")
        if isinstance(attempts, dict):
            for day, n in attempts.items():
                if isinstance(day, str) and isinstance(n, int) and n > state["attempts"].get(day, 0):
                    state["attempts"][day] = n
    return state


def _write_state(data_dir: str | Path, state: Mapping[str, Any]) -> bool:
    """Keep the state in memory and write the marker file. A write error is REPORTED (logged), not swallowed; the memory
    copy still stops the pass from being repeated in this process."""
    import os
    import tempfile

    payload = {"last_run_date": None if state["last_run_date"] is None else state["last_run_date"].isoformat(),
               "attempts": dict(state["attempts"])}
    _MEMORY[str(data_dir)] = payload
    path = Path(data_dir) / STATE_FILE
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        fd, tmp = tempfile.mkstemp(dir=str(path.parent), prefix=STATE_FILE + ".")
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            json.dump(payload, handle)
        os.replace(tmp, path)
    except OSError as exc:
        log.warning("big moves: the once-a-day marker %s could not be written (%s); this process will not repeat the "
                    "pass, a restart may", path, exc)
        return False
    return True


def last_run_date(data_dir: str | Path) -> dt.date | None:
    """The market date the pass has covered up to (the marker file or this process's memory, the later), or ``None``."""
    return _read_state(data_dir)["last_run_date"]


MAX_SPAN_DAYS = 366
"""How far back from now the closed sessions after a marker are counted (a marker older than this is counted from here)."""


def _closed_sessions(after: dt.date | None, now: dt.datetime) -> list[dt.date]:
    """The sessions that have closed at ``now`` and come after ``after``, oldest first: every one since the marker (counted
    from the marker, up to :data:`MAX_SPAN_DAYS` days back), or, with no marker, those of the last 14 days."""
    today = now.astimezone(ET).date()
    first = today - dt.timedelta(days=14 if after is None else MAX_SPAN_DAYS)
    if after is not None and after > first:
        first = after + dt.timedelta(days=1)
    out: list[dt.date] = []
    day = first
    while day <= today:
        session = session_for(day)
        if session is not None and session.close <= now and (after is None or day > after):
            out.append(day)
        day += dt.timedelta(days=1)
    return out


_SAID: set[str] = set()


def _say_once(key: str, text: str) -> None:
    """Log an error the first time this process meets it, never again: the pass is called every cycle and a standing fault must
    not write a line (or a traceback) a minute."""
    if key not in _SAID:
        _SAID.add(key)
        log.error("%s", text)


def maybe_run_nightly(conn: sqlite3.Connection, config: Mapping[str, Any], *, now: dt.datetime) -> str | None:
    """Cover the next closed session this pass has not covered. Returns the pass's one-line note, or ``None`` when nothing
    is due. Never raises: a naive ``now`` is an error that is logged and covers nothing (never read as UTC), and any other
    fault is logged and leaves the session to be retried.

    **Every missed closed session is covered, oldest first, one per call** (at most the last
    :data:`MAX_CATCH_UP_SESSIONS`; with no marker yet, only the latest): at 16:05 the session is today's; after a restart
    that lost one or more closes, each later call covers the next, so a pass missed at a close is made up and no call costs
    more than one session's tape. Older sessions than the last five are left, and the note says so. **Attempts are capped:**
    a pass that fails (an exception, or the moves could not be written) leaves the marker where it was and is retried by the
    next cycle, at most :data:`MAX_ATTEMPTS` times per session; then it is given up (logged at ERROR once) and the marker
    moves on, so a deterministic fault is not retried every minute. A marker that cannot be written is logged, and the memory
    copy keeps this process from repeating a covered session. Called from ``Application._run_big_moves_nightly`` (hunk H9),
    which logs the note at INFO and does nothing else. Reads the ledger and the stored tape; writes only ``big_move_record``,
    ``big_move_coverage`` and the marker."""
    target: dt.date | None = None
    try:
        if now.tzinfo is None or now.utcoffset() is None:
            _say_once("naive", "big moves: the pass was called with a naive clock (no UTC offset); nothing is covered (a naive "
                      "time is never read as UTC)")
            return None
        data_dir = config.get("data_dir")
        if not isinstance(data_dir, str) or not data_dir:
            _say_once("no-data-dir", "big moves: the configuration has no data_dir; nothing is covered and nothing is written "
                      "(there is no fallback to a default folder: the marker follows the configured data directory only)")
            return None
        state = _read_state(data_dir)
        done = last_run_date(data_dir)
        pending = _closed_sessions(done, now)
        if not pending:
            return None
        skipped = 0
        if done is None:
            pending = pending[-1:]
        elif len(pending) > MAX_CATCH_UP_SESSIONS:
            skipped = len(pending) - MAX_CATCH_UP_SESSIONS
            pending = pending[-MAX_CATCH_UP_SESSIONS:]
        target = pending[0]
        from tbot.storage.roundtrips import read_round_trips
        from tbot.storage.shadow import all_degraded_windows

        try:
            with write_lock():      # shared connection, like every other reader of it
                windows: Sequence[Any] | None = all_degraded_windows(conn)
        except sqlite3.Error:
            windows = None
        read = read_round_trips(conn)
        trips = None if read is None else read[0]
        result = run_day(conn, Path(data_dir) / "bars", target, windows=windows, trips=trips,
                         open_lots=read_open_long_term_lots(conn), now=now)
    except Exception:
        log.exception("big moves: the nightly record failed; trading unaffected")
        return _count_failed_attempt(config, "the pass raised", target=target)
    if result.status == "write_failed":
        return _count_failed_attempt(config, result.note, target=target)
    state["last_run_date"] = target
    state["attempts"].pop(target.isoformat(), None)
    _write_state(data_dir, state)
    tail = f"; {skipped} older missed session(s) not covered" if skipped else ""
    return f"{result.note}; {result.written or 0} row(s) written{tail}"


def _count_failed_attempt(config: Mapping[str, Any], why: str, *, target: dt.date | None) -> str | None:
    """One failed attempt at ``target``: counted (marker file and memory), and given up after :data:`MAX_ATTEMPTS`, when the
    marker moves past the session so the pass is not retried every cycle. ``None`` when no session was chosen yet. Never
    raises."""
    if target is None:
        return None
    try:
        data_dir = config.get("data_dir")
        if not isinstance(data_dir, str) or not data_dir:
            return None
        state = _read_state(data_dir)
        key = target.isoformat()
        n = state["attempts"].get(key, 0) + 1
        state["attempts"][key] = n
        if n >= MAX_ATTEMPTS:
            log.error("big moves: gave up on %s after %d attempts (%s); the session has no big-move record", key, n, why)
            state["last_run_date"] = target
            _write_state(data_dir, state)
            return f"{key}: gave up after {n} attempts ({why})"
        _write_state(data_dir, state)
        return f"{key}: attempt {n} of {MAX_ATTEMPTS} failed ({why}); the next cycle tries again"
    except Exception:
        log.exception("big moves: could not count a failed attempt")
        return None
