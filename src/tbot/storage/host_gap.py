"""Writing and reading the stretches of a session in which the loop did not run.

**Why this exists.** CLAUDE.md 5: "periods when the system was degraded are
excluded. An outage is not a market condition." The repository's existing
detector for that, :func:`tbot.storage.shadow.degraded_windows`, finds a window
from the engine's own words in the ``rejection`` table ("EXIT NOT SENT"). A host
that slept left nothing there: no cycle ran, so no cycle wrote a row. Six of the
ten sessions to 16 Oct 2026 are exactly that blind spot. The gap is therefore
written down by the one thing that can see it, the cycle that ends it, and read
back by ``shadow.all_degraded_windows`` beside the windows it already finds.

Two tables, both existing or created by ``migrate`` with no version bump:

* ``host_gap`` -- one row per closed gap, keyed on the previous cycle's instant.
  Idempotent: a retry, a restart or a re-record rewrites the same row.
* ``heartbeat`` -- one row, ``component = 'cycle_loop'``, whose ``last_seen`` is
  the instant of the latest cycle start. It is what lets a *restarted* process
  measure its first cycle against the previous process's last one, so a long
  wall-clock gap across a restart is a recorded gap and not a clean slate. The
  table has been in the schema since the first commit with no writer.

Display and learning only: nothing on the decision path reads either table.
(``test_nothing_in_the_trading_path_reads_the_host_gap_tables`` fails the build
if the engine, the risk rules or the exits ever do.) Every function is total:
a failure to record must not stop a cycle, so it is logged and returned as
``False``/``None``, never raised.

Every timestamp is UTC and timezone-aware, spelled with microseconds so the text
is a deterministic natural key. A stored stamp that names no instant (naive, not
ISO) is skipped and counted by the reader, never guessed at.
"""

from __future__ import annotations

import datetime as dt
import json
import logging
import sqlite3

from tbot.ops.cadence import Gap
from tbot.storage.db import stamp_instant, write_lock

log = logging.getLogger(__name__)

__all__ = [
    "CYCLE_LOOP_COMPONENT",
    "host_gaps",
    "last_cycle_instant",
    "note_cycle_instant",
    "record_host_gap",
]

CYCLE_LOOP_COMPONENT = "cycle_loop"
"""The ``heartbeat`` row that holds the latest cycle start."""

_NOTE_SQL = """INSERT INTO heartbeat (component, last_seen, status, detail)
   VALUES (?, ?, 'cycle', ?)
   ON CONFLICT(component) DO UPDATE SET
     last_seen=excluded.last_seen, status=excluded.status, detail=excluded.detail"""

_GAP_SQL = """INSERT INTO host_gap
     (start_utc, end_utc, wall_s, in_session_s, state, after_restart, evidence,
      recorded_at)
   VALUES (?,?,?,?,?,?,?,?)
   ON CONFLICT(start_utc) DO UPDATE SET
     end_utc=excluded.end_utc, wall_s=excluded.wall_s,
     in_session_s=excluded.in_session_s, state=excluded.state,
     after_restart=excluded.after_restart, evidence=excluded.evidence,
     recorded_at=excluded.recorded_at"""


def _iso(when: dt.datetime) -> str:
    """UTC, with microseconds always present, so equal instants are equal text.
    A naive datetime is an error: guessing a zone is how sessions end up an hour
    wrong."""
    if when.tzinfo is None:
        raise ValueError(f"timestamp must be timezone-aware: {when!r}")
    return when.astimezone(dt.UTC).isoformat(timespec="microseconds")


def note_cycle_instant(conn: sqlite3.Connection, wall: dt.datetime) -> bool:
    """Record the instant a cycle began. One upsert; never raises."""
    try:
        with write_lock():
            conn.execute(_NOTE_SQL, (CYCLE_LOOP_COMPONENT, _iso(wall),
                                     "latest cycle start (tbot.ops.cadence)"))
        return True
    except Exception as exc:
        log.warning("the cycle instant was not recorded: %s: %s",
                    type(exc).__name__, exc)
        return False


def last_cycle_instant(conn: sqlite3.Connection) -> dt.datetime | None:
    """The previous process's last cycle start, or ``None`` when unknown.

    ``None`` is also the answer for a stamp that names no instant: the first
    cycle of this process then has nothing to measure against, which is the
    honest reading, and it is not turned into a gap by guesswork.
    """
    try:
        with write_lock():
            row = conn.execute("SELECT last_seen FROM heartbeat WHERE component = ?",
                               (CYCLE_LOOP_COMPONENT,)).fetchone()
    except Exception as exc:
        log.warning("the last cycle instant could not be read: %s: %s",
                    type(exc).__name__, exc)
        return None
    if row is None:
        return None
    parsed = stamp_instant(row[0])
    return None if parsed is None else parsed.astimezone(dt.UTC)


def record_host_gap(conn: sqlite3.Connection, gap: Gap,
                    evidence: dict[str, object] | None = None, *,
                    now: dt.datetime | None = None) -> bool:
    """Write one closed gap as a degraded window. Idempotent; never raises.

    The evidence is a small JSON document -- the thresholds the gap was judged
    against, the power state when it closed, the open positions it left
    unwatched -- so a reader of the record can see why it was written and
    ``tbot --status`` can say so. It is provenance, not a measurement.
    """
    try:
        recorded = dt.datetime.now(dt.UTC) if now is None else now
        with write_lock():
            conn.execute(_GAP_SQL, (
                _iso(gap.start), _iso(gap.end), float(gap.wall_s),
                float(gap.in_session_s), gap.state, 1 if gap.after_restart else 0,
                json.dumps(evidence or {}, sort_keys=True, default=str),
                _iso(recorded)))
        return True
    except Exception as exc:
        log.warning("the host gap was not recorded: %s: %s",
                    type(exc).__name__, exc)
        return False


def host_gaps(conn: sqlite3.Connection, *, limit: int | None = None) -> list[Gap]:
    """Every recorded gap, oldest first (or the newest ``limit`` of them).

    A row whose stamps do not name instants is skipped and logged once per call;
    an unreadable table reads as no gaps, never as an exception, because the
    callers are the learning exclusions and the dashboard, and neither may be
    taken down by this. (The scope line of the shadow record still says which
    detectors ran.)
    """
    try:
        with write_lock():
            if limit is None:
                rows = conn.execute(
                    "SELECT start_utc, end_utc, wall_s, in_session_s, state, "
                    "after_restart FROM host_gap ORDER BY end_utc").fetchall()
            else:
                rows = conn.execute(
                    "SELECT start_utc, end_utc, wall_s, in_session_s, state, "
                    "after_restart FROM host_gap ORDER BY end_utc DESC LIMIT ?",
                    (int(limit),)).fetchall()[::-1]
    except Exception as exc:
        log.warning("the host gaps could not be read: %s: %s", type(exc).__name__, exc)
        return []
    out: list[Gap] = []
    skipped = 0
    for r in rows:
        start, end = stamp_instant(r[0]), stamp_instant(r[1])
        if start is None or end is None or r[4] not in ("late", "act", "asleep"):
            skipped += 1
            continue
        out.append(Gap(start=start.astimezone(dt.UTC), end=end.astimezone(dt.UTC),
                       wall_s=float(r[2]), in_session_s=float(r[3]), state=str(r[4]),
                       after_restart=bool(r[5])))
    if skipped:
        log.warning("%d host_gap row(s) name no instant and were left out", skipped)
    out.sort(key=lambda g: g.end)
    return out
