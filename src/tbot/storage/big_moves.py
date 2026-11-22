"""The ``big_move_record`` table: a shadow record of big fast moves of the underlying (PD-2, 21 Nov 2026). Record only.

**What it is for.** The pump-and-dump study of 19 Nov 2026 found, post hoc and on one regime, that after a 3-sigma
5-minute move or a 5% move in 30 minutes TSLA partly reversed (about 19 bp, 15% of the move). It built nothing on that:
the family is dead until a new data tier, and every rule from it (PD-3, PD-4) needs the operator's word. PD-2 only
RECORDS the moves as they happen, with the next 30 minutes and what ``long_term`` did, so that a later decision rests
on a sample that grows by itself and not on a story. It is a measurement toward that decision, never a finding.

**Writer / cycle.** ``tbot.research.big_moves.maybe_run_nightly``, once a trading day after the close, from the stored
1-minute tape (``bars/webull-<date>.jsonl``). Never a per-cycle step and never on the loop thread's hot path.
**Reader / visible.** ``research.eod_review.big_move_lines``, one line per day in the end-of-day review. Nothing on the
trading path reads it (``tests/test_big_moves_cannot_reach_the_live_desk.py``).
**Restart.** The table is on disk; the key is ``(day, trigger, started_at)``, so a re-run of a day writes nothing twice.
A column that was NULL when the row was written (``spot_plus_30m``, ``long_term_action``) is filled by a later run that
knows it and never overwritten once known.
**Degraded periods.** A move inside a degraded window is recorded and LABELLED (``quality``): an outage is not a market
condition, so it is never counted as a market event, and it is not dropped either (the record of what the tape said is
kept). Unknown is NULL, never 0.0.

Local disk only: not on the Postgres mirror list. Never raises: a failed write is logged and returns ``None``.
"""

from __future__ import annotations

import datetime as dt
import logging
import sqlite3
from collections.abc import Iterable
from dataclasses import dataclass

from tbot.storage.db import utcnow_iso, write_lock

log = logging.getLogger(__name__)

__all__ = ["COVERAGE_STATUSES", "QUALITIES", "TRIGGERS", "BigMoveRow", "CoverageRow", "load_coverage", "load_day",
           "record_coverage", "record_moves"]

TRIGGERS = ("sigma5m", "pct30m")
"""``sigma5m``: a 5-minute move of 3 sigma or more. ``pct30m``: a move of 5% or more in 30 minutes."""

COVERAGE_STATUSES = ("ran", "no_tape", "write_failed")
"""``big_move_coverage.status``: ``ran`` (the pass read the tape and wrote what it found, possibly nothing), ``no_tape`` (the
stored tape was missing or too short to judge: no move is claimed either way), ``write_failed`` (the pass found moves and
could not write them)."""

QUALITIES = ("clean", "degraded", "unknown")
"""``clean``: no degraded window touches the move or its next 30 minutes and the tape has no hole there. ``degraded``:
one does. ``unknown``: the windows could not be read, so nothing is claimed."""


@dataclass(frozen=True, slots=True)
class BigMoveRow:
    """One recorded move. Every stamp is timezone-aware."""

    day: dt.date
    trigger: str
    started_at: dt.datetime
    triggered_at: dt.datetime
    direction: str
    move_pct: float
    sigma_mult: float | None
    spot_at_trigger: float
    spot_plus_30m: float | None
    spot_plus_30m_at: dt.datetime | None
    quality: str
    tape_source: str | None
    long_term_action: str | None


def _utc(at: dt.datetime | None) -> str | None:
    if at is None:
        return None
    if at.tzinfo is None:
        raise ValueError("a big-move stamp must be timezone-aware")
    return at.astimezone(dt.UTC).isoformat()


def record_moves(conn: sqlite3.Connection, rows: Iterable[BigMoveRow]) -> int | None:
    """Write the moves of one pass. Returns the rows written or completed, or ``None`` when the ledger could not be written
    (logged): an empty replay is 0, a failure is not. Idempotent on ``(day, trigger, started_at)``.

    A row already there is left as it is except that a column that was NULL is filled when this pass knows it
    (``spot_plus_30m`` and its stamp, ``long_term_action``, ``sigma_mult``): a move recorded before the tape reached 30
    minutes after it is completed, and a known figure is never replaced. A naive stamp or a trigger/quality outside
    the documented words is refused (a defect in the producer, not a row). Never raises."""
    counted = 0
    try:
        with write_lock():
            for row in rows:
                if row.trigger not in TRIGGERS or row.quality not in QUALITIES or row.direction not in ("up", "down"):
                    log.warning("big_move_record: a row with trigger %r, quality %r, direction %r was refused",
                                row.trigger, row.quality, row.direction)
                    continue
                try:
                    stamps = (_utc(row.started_at), _utc(row.triggered_at), _utc(row.spot_plus_30m_at))
                except ValueError as exc:
                    log.warning("big_move_record: %s", exc)
                    continue
                cur = conn.execute(
                    """INSERT INTO big_move_record
                         (day, trigger, started_at, triggered_at, direction, move_pct, sigma_mult, spot_at_trigger,
                          spot_plus_30m, spot_plus_30m_at, quality, tape_source, long_term_action, recorded_at)
                       VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)
                       ON CONFLICT(day, trigger, started_at) DO UPDATE SET
                         spot_plus_30m    = COALESCE(big_move_record.spot_plus_30m, excluded.spot_plus_30m),
                         spot_plus_30m_at = COALESCE(big_move_record.spot_plus_30m_at, excluded.spot_plus_30m_at),
                         long_term_action = COALESCE(big_move_record.long_term_action, excluded.long_term_action),
                         sigma_mult       = COALESCE(big_move_record.sigma_mult, excluded.sigma_mult)
                       WHERE (big_move_record.spot_plus_30m IS NULL AND excluded.spot_plus_30m IS NOT NULL)
                          OR (big_move_record.long_term_action IS NULL AND excluded.long_term_action IS NOT NULL)
                          OR (big_move_record.sigma_mult IS NULL AND excluded.sigma_mult IS NOT NULL)""",
                    (row.day.isoformat(), row.trigger, stamps[0], stamps[1], row.direction, float(row.move_pct),
                     row.sigma_mult, float(row.spot_at_trigger), row.spot_plus_30m, stamps[2], row.quality,
                     row.tape_source, row.long_term_action, utcnow_iso()))
                counted += max(cur.rowcount, 0)
    except sqlite3.Error as exc:
        log.warning("big_move_record: the moves were not written: %s", exc)
        return None
    return counted


def load_day(conn: sqlite3.Connection, day: dt.date) -> list[BigMoveRow]:
    """Every move of the Eastern ``day``, oldest first. Raises ``sqlite3.Error`` when the table cannot be read (the
    caller says "could not be read", never an empty day). A row whose stamps cannot be placed is left out."""
    out: list[BigMoveRow] = []
    for (trigger, started, triggered, direction, move_pct, sigma, spot, plus, plus_at, quality, source,
         action) in conn.execute(
            "SELECT trigger, started_at, triggered_at, direction, move_pct, sigma_mult, spot_at_trigger, spot_plus_30m, "
            "spot_plus_30m_at, quality, tape_source, long_term_action FROM big_move_record WHERE day = ? "
            "ORDER BY triggered_at, trigger", (day.isoformat(),)).fetchall():
        try:
            started_at, triggered_at = dt.datetime.fromisoformat(started), dt.datetime.fromisoformat(triggered)
            plus_stamp = None if plus_at is None else dt.datetime.fromisoformat(plus_at)
        except (TypeError, ValueError):
            continue
        if started_at.tzinfo is None or triggered_at.tzinfo is None or (plus_stamp is not None and plus_stamp.tzinfo is None):
            continue
        out.append(BigMoveRow(day=day, trigger=str(trigger), started_at=started_at, triggered_at=triggered_at,
                              direction=str(direction), move_pct=float(move_pct),
                              sigma_mult=None if sigma is None else float(sigma), spot_at_trigger=float(spot),
                              spot_plus_30m=None if plus is None else float(plus), spot_plus_30m_at=plus_stamp,
                              quality=str(quality), tape_source=source, long_term_action=action))
    return out


@dataclass(frozen=True, slots=True)
class CoverageRow:
    """One session's coverage (R2 of the wave-2 review): which sessions the pass covered, so an empty day in
    ``big_move_record`` can be told from a day it did not run."""

    day: dt.date
    ran_at: dt.datetime
    status: str
    moves: int | None
    tape_rows: int | None
    detail: str | None


COVERAGE_DETAIL_CHARS = 200


def record_coverage(conn: sqlite3.Connection, day: dt.date, *, status: str, moves: int | None, tape_rows: int | None,
                    detail: str | None, ran_at: dt.datetime) -> bool:
    """Write (or replace) the coverage row of one session; the latest pass wins (a ``ran`` replaces an earlier
    ``write_failed`` or ``no_tape``). ``moves`` and ``tape_rows`` are NULL when not known (unknown is not zero). Returns
    whether the row is on disk. A word outside :data:`COVERAGE_STATUSES` or a naive stamp is refused. Never raises."""
    if status not in COVERAGE_STATUSES:
        log.warning("big_move_coverage: a row with status %r was refused", status)
        return False
    try:
        stamp = _utc(ran_at)
    except ValueError as exc:
        log.warning("big_move_coverage: %s", exc)
        return False
    try:
        with write_lock():
            conn.execute(
                """INSERT INTO big_move_coverage (session_date, ran_at, status, moves, tape_rows, detail)
                   VALUES (?,?,?,?,?,?)
                   ON CONFLICT(session_date) DO UPDATE SET
                     ran_at = excluded.ran_at, status = excluded.status, moves = excluded.moves,
                     tape_rows = excluded.tape_rows, detail = excluded.detail""",
                (day.isoformat(), stamp, status, moves, tape_rows,
                 None if detail is None else str(detail)[:COVERAGE_DETAIL_CHARS]))
    except sqlite3.Error as exc:
        log.warning("big_move_coverage: the coverage row was not written: %s", exc)
        return False
    return True


def load_coverage(conn: sqlite3.Connection, day: dt.date) -> CoverageRow | None:
    """The coverage row of the Eastern ``day``, or ``None`` when the pass left none (it did not run for that day, or the
    day is from before PD-2). Raises ``sqlite3.Error`` when the table cannot be read."""
    row = conn.execute(
        "SELECT ran_at, status, moves, tape_rows, detail FROM big_move_coverage WHERE session_date = ?",
        (day.isoformat(),)).fetchone()
    if row is None:
        return None
    ran_at, status, moves, tape_rows, detail = row
    try:
        stamp = dt.datetime.fromisoformat(ran_at)
    except (TypeError, ValueError):
        return None
    if stamp.tzinfo is None:
        return None
    return CoverageRow(day=day, ran_at=stamp, status=str(status), moves=None if moves is None else int(moves),
                       tape_rows=None if tape_rows is None else int(tape_rows), detail=detail)
