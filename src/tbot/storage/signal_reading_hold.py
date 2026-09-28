"""The hold-horizon grade of a signal reading (PRD J5.4).

``signal_reading`` grades a claim on a 5-minute window. That window is not the
question that matters: on the contracts this bot actually buys, break-even
needs the direction right about 66-71% of the time at the *hold* (today 120
minutes), and the repo's own measurement is that even a perfect 5-minute call
is right only about 56.5% of the time at 2 hours (``config.py:873-878``). A
5-minute rate can neither admit a strategy nor retire one.

This module is the storage layer for a second, separate grade: the same claim,
graded over the actual hold, entered at the next cycle's fresh spot (never the
reading's own, which a trade could never have got) and resolved no later than
the exit ladder's own flatten. See
``docs/audit/DESIGN-learning-speedup-2026-09-27.md`` section 4.1, which this
module implements, for the full reasoning and the six-way inventory of how
overlapping and look-ahead windows have previously turned about fifteen real
observations into evidence for nothing.

**Kept a separate table and a separate module from ``signal_reading``**, for
the reason that module's own docstring gives: CLAUDE.md requires provenance to
travel with every result and tiers to never be blended. Nothing here ever
selects from ``signal_reading``, and nothing there selects from
``signal_reading_hold`` -- scoring the two together would silently pool a
5-minute claim with a 120-minute one.

**Not wired to a caller.** No cycle, proposer or reader calls anything in this
module yet -- that is build groups L2 (the prior), L4 (the writer, called from
``Application._record_signal_readings``) and L5 (the display) in the design's
section 7. Until then this file changes no behaviour: it is inert code with
its own tests, exercised directly rather than through the trading loop.

Every write here is idempotent on ``(cycle_at, tag, horizon_min)``, the same
natural key ``signal_reading`` uses (CLAUDE.md section 6).
"""

from __future__ import annotations

import datetime as dt
import logging
import sqlite3
from dataclasses import dataclass

from tbot.compute.timeto import market_date
from tbot.learning.shadow import DEFAULT_EXIT_TOLERANCE_S, exit_instant, hold_hours
from tbot.market_calendar import session_for
from tbot.risk.exits import ExitRules
from tbot.storage.db import utcnow_iso, write_lock

log = logging.getLogger(__name__)

__all__ = [
    "DEGRADED_LEVELS",
    "ENTRY_WINDOW_S",
    "LEVEL_GAP_S",
    "MAX_ENTRY_SPOT_AGE_CYCLES",
    "MAX_RECORD_SPOT_AGE_CYCLES",
    "REDUCED_LEVELS",
    "HoldReadingRow",
    "confirm_entry",
    "expire_stale_hold",
    "pending_rows",
    "record_reading_hold",
    "resolve_due_hold",
    "row_by_id",
    "update_level_tracking",
    "worse_level",
]


MAX_RECORD_SPOT_AGE_CYCLES = 2.0
"""How old the recording spot may be, in cycles, before the row is `stale_spot`.

This catches F8: a spot reused because the chain router had not fetched since
the previous cycle. On the live ledger every reading on 2026-09-23 (20 of 20)
was recorded on a spot from *hours* earlier, because nothing checked its age.
"""

MAX_ENTRY_SPOT_AGE_CYCLES = 2.0
"""How old a candidate entry spot may be, in cycles, and still count as fresh.

Kept equal to :data:`MAX_RECORD_SPOT_AGE_CYCLES` on purpose: an entry is itself
a small prediction that the spot handed to it is close to "now", and there is
no argument for holding it to a looser standard than the recording side.
"""

ENTRY_WINDOW_S = 300.0
"""How long a row may wait for a fresh, later, same-source spot before it is
`no_entry`. Five minutes: generous against a 60-second cycle, bounded so a row
does not wait all session for a source that has stopped answering."""

LEVEL_GAP_S = 300.0
"""How stale `level_seen_at` may be before a pending row is `gap`.

The capability level is system-wide and has no per-cycle table
(``ops/health.py``'s ``CapabilityLadder`` derives one *live* value; nothing
persists it every cycle). This module is the first thing that observes it
continuously for a row's own window, so a restart or a skipped recorder stage
leaves a hole nothing else can see -- five minutes past the last observation
means the hole is real, not just this cycle running a little late.
"""

_LEVEL_ORDER = {"L0": 0, "L1": 1, "L2": 2, "L3": 3, "L4": 4}
"""Numeric rank for the five :class:`tbot.ops.health.Level` values, worst
first. Not a dependency on `ops.health` itself -- this module tracks the level
as the plain string result.level already is on every other durable row
(`decision.capability_level`), and importing the enum would pull the whole
health module into a storage layer that has no other reason to know it."""

DEGRADED_LEVELS = frozenset({"L0", "L1", "L2"})
"""`worst_level` values below which a window is `degraded`, never counted."""

REDUCED_LEVELS = frozenset({"L3"})
"""`worst_level` values at which a window is `reduced`, never counted -- kept
separate from :data:`DEGRADED_LEVELS` so Phase A (design section 5) can measure
what each costs; 31 of the 65 live buys ran at L3, so it may be large."""


def worse_level(a: str | None, b: str | None) -> str | None:
    """The more degraded of two capability levels, ``L0`` < ... < ``L4``.

    ``None`` (never observed) loses to any real level, because an unknown level
    must never read as the best one -- "unknown is not zero" applied to a
    ladder instead of a size. Between two known levels this is a plain minimum
    by rank, so re-applying it with the same or a better level changes nothing:
    the update only ever moves one way, which is what makes
    :func:`update_level_tracking` idempotent under a retried cycle.
    """
    if a is None:
        return b
    if b is None:
        return a
    return a if _LEVEL_ORDER[a] <= _LEVEL_ORDER[b] else b


@dataclass(frozen=True, slots=True)
class HoldReadingRow:
    """One `signal_reading_hold` row, read back from disk."""

    id: int
    cycle_at: dt.datetime
    market_date: dt.date
    tag: str
    direction: str
    horizon_min: float
    spot_source: str | None
    capability_level: str | None
    worst_level: str | None
    level_seen_at: dt.datetime | None
    session_close: dt.datetime | None
    flatten_at: dt.datetime | None
    entry_at: dt.datetime | None
    entry_spot: float | None
    entry_source: str | None
    resolve_after: dt.datetime | None
    resolved: bool
    resolved_at: dt.datetime | None
    correct: int | None
    excluded_reason: str | None


def _parse_dt(value: object) -> dt.datetime | None:
    return None if value is None else dt.datetime.fromisoformat(str(value))


def _row_from_record(r: sqlite3.Row) -> HoldReadingRow:
    return HoldReadingRow(
        id=int(r["id"]),
        cycle_at=dt.datetime.fromisoformat(r["cycle_at"]),
        market_date=dt.date.fromisoformat(r["market_date"]),
        tag=str(r["tag"]),
        direction=str(r["direction"]),
        horizon_min=float(r["horizon_min"]),
        spot_source=r["spot_source"],
        capability_level=r["capability_level"],
        worst_level=r["worst_level"],
        level_seen_at=_parse_dt(r["level_seen_at"]),
        session_close=_parse_dt(r["session_close"]),
        flatten_at=_parse_dt(r["flatten_at"]),
        entry_at=_parse_dt(r["entry_at"]),
        entry_spot=None if r["entry_spot"] is None else float(r["entry_spot"]),
        entry_source=r["entry_source"],
        resolve_after=_parse_dt(r["resolve_after"]),
        resolved=bool(r["resolved"]),
        resolved_at=_parse_dt(r["resolved_at"]),
        correct=None if r["correct"] is None else int(r["correct"]),
        excluded_reason=r["excluded_reason"],
    )


_SELECT_COLUMNS = (
    "id, cycle_at, market_date, tag, direction, horizon_min, spot_source,"
    " capability_level, worst_level, level_seen_at, session_close, flatten_at,"
    " entry_at, entry_spot, entry_source, resolve_after, resolved,"
    " resolved_at, correct, excluded_reason"
)


def row_by_id(conn: sqlite3.Connection, row_id: int) -> HoldReadingRow | None:
    """One row, however it was written. Used by callers and by tests."""
    with write_lock():
        r = conn.execute(
            f"SELECT {_SELECT_COLUMNS} FROM signal_reading_hold WHERE id = ?",
            (int(row_id),)).fetchone()
    return None if r is None else _row_from_record(r)


def pending_rows(conn: sqlite3.Connection) -> list[HoldReadingRow]:
    """Rows with a confirmed entry, not yet resolved and not yet excluded.

    This is the set :func:`update_level_tracking` and :func:`resolve_due_hold`
    each iterate over -- entry confirmed (there is a window to track or
    resolve), unresolved, and not already excluded (an excluded row is never
    counted, so nothing further about it needs tracking).
    """
    with write_lock():
        rows = conn.execute(
            f"SELECT {_SELECT_COLUMNS} FROM signal_reading_hold"
            " WHERE entry_at IS NOT NULL AND resolved = 0"
            " AND excluded_reason IS NULL"
            " ORDER BY resolve_after").fetchall()
    return [_row_from_record(r) for r in rows]


def record_reading_hold(conn: sqlite3.Connection, *, cycle_at: dt.datetime,
                        tag: str, direction: str, spot_source: str | None,
                        underlying_realtime: bool | None,
                        spot_age_s: float | None,
                        capability_level: str | None, cycle_s: float,
                        config: dict) -> bool:
    """Write one claim, in every case -- see the module docstring.

    Returns ``False`` only for input this table structurally cannot represent
    (no direction, a naive timestamp): the same hard refusal
    ``signal_reading.record_reading`` makes, because an ungradeable row is
    worse than no row. Everything else is written, with `excluded_reason` set
    when the row can never count -- **never refused for being excluded**. A
    dropped row and an excluded one look identical from the outside unless the
    excluded one is actually there to be counted as held out.

    The checks run in the order the design lists them, and the first one that
    applies wins: delayed, then stale, then the capability level, then the
    provisional close check. This is a record-time ESTIMATE only for the close
    check -- :func:`confirm_entry` makes the authoritative one once the real
    entry instant is known, because the earliest-possible-entry estimate used
    here (`cycle_at` plus one cycle) understates how late an entry can actually
    land.
    """
    if direction not in ("up", "down"):
        return False
    if cycle_at.tzinfo is None:
        # A naive datetime is an error, not a default-to-UTC -- CLAUDE.md
        # section 1, and the exact mistake `signal_reading.record_reading`
        # already refuses for the same reason.
        return False

    cycle_utc = cycle_at.astimezone(dt.UTC)
    market_dt = market_date(cycle_at)
    horizon_min = float(hold_hours(config)) * 60.0

    session = session_for(market_dt)
    session_close = session.close if session is not None else None
    flatten_min = float(config.get("close_before_end_min",
                                   ExitRules().close_before_end_min))
    flatten_at = (session_close - dt.timedelta(minutes=flatten_min)
                 if session_close is not None else None)

    excluded_reason: str | None = None
    if underlying_realtime is not True:
        # "Unknown counts as not real-time" -- unknown is not zero, applied in
        # the conservative direction (design section 4.1).
        excluded_reason = "delayed"
    elif (spot_age_s is None
          or spot_age_s > MAX_RECORD_SPOT_AGE_CYCLES * float(cycle_s)):
        excluded_reason = "stale_spot"
    elif capability_level in REDUCED_LEVELS:
        excluded_reason = "reduced"
    elif capability_level in DEGRADED_LEVELS:
        excluded_reason = "degraded"
    elif capability_level is None:
        # NULL = unknown = never counted, same rule as `underlying_realtime`.
        excluded_reason = "degraded"
    elif flatten_at is not None:
        earliest_entry = cycle_utc + dt.timedelta(seconds=float(cycle_s))
        if earliest_entry + dt.timedelta(minutes=horizon_min) > flatten_at:
            excluded_reason = "crosses_close"

    with write_lock():
        conn.execute(
            "INSERT INTO signal_reading_hold (cycle_at, market_date, tag,"
            " direction, horizon_min, capability_level, spot_source,"
            " underlying_realtime, spot_age_s, session_close, flatten_at,"
            " resolved, excluded_reason, recorded_at)"
            " VALUES (?,?,?,?,?,?,?,?,?,?,?,0,?,?)"
            " ON CONFLICT (cycle_at, tag, horizon_min) DO UPDATE SET"
            " direction=excluded.direction,"
            " capability_level=excluded.capability_level,"
            " spot_source=excluded.spot_source,"
            " underlying_realtime=excluded.underlying_realtime,"
            " spot_age_s=excluded.spot_age_s,"
            " session_close=excluded.session_close,"
            " flatten_at=excluded.flatten_at,"
            " excluded_reason=excluded.excluded_reason",
            (cycle_utc.isoformat(), market_dt.isoformat(), tag, direction,
             horizon_min, capability_level, spot_source,
             None if underlying_realtime is None else (1 if underlying_realtime else 0),
             None if spot_age_s is None else float(spot_age_s),
             session_close.isoformat() if session_close is not None else None,
             flatten_at.isoformat() if flatten_at is not None else None,
             excluded_reason, utcnow_iso()))
    return True


def confirm_entry(conn: sqlite3.Connection, row_id: int, *, now: dt.datetime,
                  ingest_ts: dt.datetime, spot: float | None, source: str | None,
                  underlying_realtime: bool | None, spot_age_s: float | None,
                  cycle_s: float, config: dict) -> str:
    """Try to confirm one pending row's entry against one cycle's candidate spot.

    Returns ``"entered"``, ``"no_entry"`` or ``"waiting"``. Called once per
    cycle per row still missing an ``entry_at`` -- a row already excluded, or
    already entered, is left alone and this returns ``"waiting"`` without
    touching it, so a caller may call it unconditionally without checking
    state first.

    **The entry must be a LATER cycle's fresh spot, never the reading's own.**
    A trade could not have got the price the signal fired on; it could only
    get the next real fetch. ``ingest_ts`` must therefore be strictly after the
    row's own ``cycle_at`` -- handing this function the reading's own spot
    (``ingest_ts == cycle_at``) is refused exactly like a spot that never
    arrives, not treated as a valid entry.

    **The close check here is authoritative, unlike the one at record time.**
    It uses the REAL ``entry_at``, through ``shadow.exit_instant`` (imported,
    not re-derived), which already caps at the calendar's flatten. A row whose
    provisional check passed at record time can still become `crosses_close`
    here, because an entry delayed a few minutes can push the window's end
    past the flatten even though `cycle_at + 1 cycle` would not have.
    """
    row = row_by_id(conn, row_id)
    if row is None or row.excluded_reason is not None or row.entry_at is not None:
        return "waiting"

    fresh = (ingest_ts > row.cycle_at
             and (row.spot_source is None or source == row.spot_source)
             and underlying_realtime is True
             and spot is not None and spot > 0
             and spot_age_s is not None
             and spot_age_s <= MAX_ENTRY_SPOT_AGE_CYCLES * float(cycle_s))

    if not fresh:
        elapsed = (now.astimezone(dt.UTC) - row.cycle_at).total_seconds()
        if elapsed > ENTRY_WINDOW_S:
            with write_lock():
                conn.execute(
                    "UPDATE signal_reading_hold SET excluded_reason = 'no_entry'"
                    " WHERE id = ? AND entry_at IS NULL"
                    " AND excluded_reason IS NULL",
                    (row_id,))
            return "no_entry"
        return "waiting"

    entry_at = ingest_ts.astimezone(dt.UTC)
    due = exit_instant(entry_at, config)
    resolve_after = entry_at + dt.timedelta(minutes=row.horizon_min)
    if due < resolve_after:
        # The exit ladder would have sold before the full hold elapsed: the
        # window cannot be observed honestly. See `exit_instant`'s own
        # docstring for why 33 of 145 shadow rows were once graded past the
        # 15:40 flatten on a 16:00 assumption -- this is the fix applied here.
        with write_lock():
            conn.execute(
                "UPDATE signal_reading_hold SET excluded_reason = 'crosses_close',"
                " entry_at = ?, entry_spot = ?, entry_source = ?"
                " WHERE id = ? AND entry_at IS NULL",
                (entry_at.isoformat(), float(spot), source, row_id))
        return "no_entry"

    with write_lock():
        conn.execute(
            "UPDATE signal_reading_hold SET entry_at = ?, entry_spot = ?,"
            " entry_source = ?, resolve_after = ?,"
            " worst_level = capability_level, level_seen_at = ?"
            " WHERE id = ? AND entry_at IS NULL",
            (entry_at.isoformat(), float(spot), source,
             resolve_after.isoformat(), now.astimezone(dt.UTC).isoformat(),
             row_id))
    return "entered"


def update_level_tracking(conn: sqlite3.Connection, *, now: dt.datetime,
                          level: str | None, chain_gap: bool = False) -> int:
    """Update every pending row's `worst_level`/`level_seen_at` for one cycle.

    Runs before resolution, on every cycle, over every row :func:`pending_rows`
    returns (entry confirmed, unresolved, not yet excluded). Returns how many
    rows were updated.

    **Idempotent by construction.** `worst_level` only ever moves towards a
    worse rank (:func:`worse_level`), so applying the same or a better level
    twice changes nothing -- a retried cycle cannot un-degrade a row.

    A gap -- `level_seen_at` more than :data:`LEVEL_GAP_S` stale, or
    `chain_gap` passed as true -- means part of the window went unobserved,
    which is worse than knowing it was bad: a restart or a failed recorder
    stage could have hidden an arbitrarily bad stretch. It is checked BEFORE
    the level is folded in, on the previous `level_seen_at`, and it takes
    priority over a level-based `reduced`/`degraded` classification reached in
    the same cycle, matching the order the design lists both checks in.

    `chain_gap` applies uniformly to every row this call updates. A caller
    tracking more than one `spot_source` calls this once per source, over the
    rows entered on that source, rather than passing one gap flag for all of
    them -- this function does not itself filter `pending_rows` by source.
    """
    now_utc = now.astimezone(dt.UTC)
    updated = 0
    for row in pending_rows(conn):
        is_gap = chain_gap or (
            row.level_seen_at is not None
            and (now_utc - row.level_seen_at).total_seconds() > LEVEL_GAP_S)
        new_worst = worse_level(row.worst_level, level)
        reason = None
        if is_gap:
            reason = "gap"
        elif new_worst in REDUCED_LEVELS:
            reason = "reduced"
        elif new_worst in DEGRADED_LEVELS:
            reason = "degraded"
        with write_lock():
            conn.execute(
                "UPDATE signal_reading_hold SET worst_level = ?,"
                " level_seen_at = ?,"
                " excluded_reason = COALESCE(excluded_reason, ?)"
                " WHERE id = ? AND excluded_reason IS NULL",
                (new_worst, now_utc.isoformat(), reason, row.id))
        updated += 1
    return updated


def resolve_due_hold(conn: sqlite3.Connection, row: HoldReadingRow, *,
                     now: dt.datetime, spot: float | None, source: str | None,
                     ingest_ts: dt.datetime) -> bool:
    """Grade one confirmed-entry row against the underlying, at its hold.

    Mirrors ``signal_reading.resolve_reading``'s refusals -- a missing spot, a
    switched source or an unmoved price all leave the row unresolved rather
    than scored, and :func:`expire_stale_hold` is what eventually closes an
    unresolved row out unscored.

    Two checks that function does not need: `resolve_after` must actually have
    arrived, and the resolving spot must be at or before `session_close` --
    `resolve_after` is by construction at or before the flatten
    (:func:`confirm_entry`), which is before the close, so an after-close print
    can never settle a row here. Both guard the same invariant CLAUDE.md names
    for a backtest: a window resolves only after its own outcome, never on one
    that leaked past it.
    """
    if row.entry_at is None or row.resolve_after is None:
        return False
    if row.resolved or row.excluded_reason is not None:
        return False
    ingest_utc = ingest_ts.astimezone(dt.UTC)
    if ingest_utc < row.resolve_after:
        return False
    if (ingest_utc - row.resolve_after).total_seconds() > DEFAULT_EXIT_TOLERANCE_S:
        return False
    if row.session_close is not None and ingest_utc > row.session_close:
        return False
    if spot is None or spot <= 0 or row.entry_spot is None:
        return False
    if row.spot_source and source and row.spot_source != source:
        return False
    move = (float(spot) - row.entry_spot) / row.entry_spot
    if move == 0.0:
        return False
    correct = (move > 0) if row.direction == "up" else (move < 0)
    with write_lock():
        conn.execute(
            "UPDATE signal_reading_hold SET resolved = 1, resolved_at = ?,"
            " exit_spot = ?, realised_move = ?, correct = ?, resolve_source = ?"
            " WHERE id = ?",
            (now.astimezone(dt.UTC).isoformat(), float(spot), move,
             1 if correct else 0, source, row.id))
    return True


def expire_stale_hold(conn: sqlite3.Connection, now: dt.datetime) -> int:
    """Close out rows too old to grade honestly. Returns how many.

    Marked ``resolved = 1`` with ``correct = NULL`` and a stamped
    ``resolved_at`` -- scored so nothing re-checks them forever, carrying no
    verdict so they can never count as a win or a loss. Mirrors
    ``signal_reading.expire_stale_readings``, including doing the comparison in
    Python rather than as a SQL TEXT comparison against `datetime()`: that
    exact mismatch once resolved every pending five-minute reading in its own
    cycle (see that function's docstring).
    """
    now_utc = now.astimezone(dt.UTC)
    cutoff = now_utc - dt.timedelta(seconds=DEFAULT_EXIT_TOLERANCE_S)
    with write_lock():
        rows = conn.execute(
            "SELECT id, resolve_after FROM signal_reading_hold"
            " WHERE resolved = 0 AND entry_at IS NOT NULL"
            " AND excluded_reason IS NULL").fetchall()
    stale = [int(r["id"]) for r in rows
             if dt.datetime.fromisoformat(r["resolve_after"]) <= cutoff]
    if not stale:
        return 0
    with write_lock():
        conn.executemany(
            "UPDATE signal_reading_hold SET resolved = 1, correct = NULL,"
            " resolved_at = ?, resolve_source = 'stale' WHERE id = ?",
            [(now_utc.isoformat(), i) for i in stale])
    return len(stale)
