"""Persisting a promotion verdict, frozen for the Eastern market date it was
computed on.

DESIGN-real-money-switch.md sec 3.5: "Table `promotion_verdict`, one per desk,
in its own SQLite. The natural key is `(market_date, path, fingerprint)`,
written with an idempotent upsert... The first verdict of a date is FROZEN for
that date, and a restart re-reads it."

Those two sentences are two different guarantees, and this module keeps them
separate on purpose:

* **The write is idempotent on the exact triple.** A retried write of the
  SAME `(market_date, path, fingerprint)` changes nothing -- `ON CONFLICT DO
  NOTHING`, the same contract every other writer in this package uses (see
  `storage/exit_shadow.py`). Two cycles that evaluate the same evidence twice
  in one day never produce two rows.
* **The read is frozen on `(market_date, path)` alone, by recording order.**
  A path's fingerprint is a hash of config plus learned adjustments (sec 3.4),
  and neither is guaranteed constant across a whole session -- a restart with
  a changed `.env`, or a calibration file rewritten mid-day, changes it. If
  that happened and a SECOND, different-fingerprint verdict were written for
  the same date, reading "whatever is newest" would let a promotion flip
  mid-session on a change nothing about the account actually earned.
  :func:`load_promotion_verdict` instead returns the EARLIEST row recorded for
  that `(market_date, path)`, whatever its fingerprint, so the day's first
  computed verdict is what every later cycle -- and a restart -- reads back.
  `test_a_promotion_flipped_mid_session` is the regression test for exactly
  this.

This module owns the table outright: it is new, has no reader anywhere else
yet, and its schema is applied here rather than in the shared `schema.sql`,
so a caller only has to hold this module's own connection and call
:func:`ensure_schema` once. It is not wired to anything -- RM-H is what will
call :func:`record_promotion_verdict` on a boot and on the first cycle of a
new Eastern market date, and give the real desk's money gate
:func:`load_promotion_verdict`'s result to compare its own running
fingerprint against.
"""

from __future__ import annotations

import datetime as dt
import json
import logging
import sqlite3
from dataclasses import dataclass, field

from tbot.research.readiness import Readiness
from tbot.storage.db import write_lock

log = logging.getLogger(__name__)

__all__ = [
    "PromotionRecord",
    "ensure_schema",
    "fingerprint_first_seen",
    "load_promotion_verdict",
    "record_promotion_verdict",
]

_DDL = """
    CREATE TABLE IF NOT EXISTS promotion_verdict (
        id                  INTEGER PRIMARY KEY AUTOINCREMENT,
        market_date         TEXT NOT NULL,
        path                TEXT NOT NULL,
        fingerprint         TEXT NOT NULL,
        ready               INTEGER NOT NULL,
        summary             TEXT NOT NULL,
        trades              INTEGER NOT NULL,
        independent_windows INTEGER,
        net_after_costs     REAL,
        failures_json       TEXT NOT NULL,
        notes_json          TEXT NOT NULL,
        evaluated_at        TEXT NOT NULL,
        UNIQUE (market_date, path, fingerprint)
    )
"""
"""``id`` is what makes "the first row recorded" a well-defined, monotonic
order even when two writes land in the same second -- `evaluated_at` alone
cannot break that tie, and SQLite's `AUTOINCREMENT` guarantees it never reuses
a deleted row's id, which a plain `ROWID` does not promise once a row is
deleted. Nothing in this module deletes a row, but a table whose ordering
guarantee depends on that never happening is a guarantee that a future
migration could break without knowing it had.

``independent_windows`` is nullable because a verdict computed by an older
build of :func:`tbot.learning.promotion.evaluate` might not have measured it
-- unknown is not zero, and a restored row that has always meant "not
recorded" must not start meaning "zero independent windows" the day a reader
is added that treats the column as required.
"""


def ensure_schema(conn: sqlite3.Connection) -> None:
    """Create the table if it is not already there. Idempotent; safe on every
    boot, and safe to call from a thread other than the one that opened
    ``conn`` -- serialised the same way every other writer in this package
    is, through :func:`tbot.storage.db.write_lock`.
    """
    with write_lock():
        conn.execute(_DDL)


@dataclass(frozen=True, slots=True)
class PromotionRecord:
    """One frozen verdict, as it was read back from the store."""

    market_date: dt.date
    path: str
    fingerprint: str
    ready: bool
    summary: str
    trades: int
    independent_windows: int | None
    net_after_costs: float | None
    failures: list[str] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)
    evaluated_at: str = ""


def record_promotion_verdict(conn: sqlite3.Connection, *,
                             market_date: dt.date, path: str,
                             fingerprint: str, verdict: Readiness,
                             independent_windows: int | None = None,
                             evaluated_at: dt.datetime | None = None,
                             ) -> bool:
    """Write one path's verdict for one Eastern market date. Never raises.

    Idempotent on ``(market_date, path, fingerprint)`` -- a retried or
    re-evaluated write of evidence that hashes to the same fingerprint is a
    no-op, never a second row and never an overwrite of the first. A
    DIFFERENT fingerprint for the same date is a NEW row, on purpose: see the
    module docstring for why the day's first-recorded row, not the newest
    one, is what :func:`load_promotion_verdict` returns regardless.

    ``evaluated_at`` defaults to now (UTC, as every ingest timestamp in this
    store is). Passed explicitly only by a test that needs to control
    ordering; a live caller never has a reason to backdate a verdict.

    Returns ``True`` whether this call inserted the row or found the exact
    triple already there -- both mean "this evidence is recorded" from the
    caller's point of view. ``False``, logged rather than raised, only on a
    genuine SQLite failure: a cycle never raises, and a promotion write that
    failed must never look indistinguishable from "no verdict for today",
    which B9 in DESIGN-real-money-switch.md treats as an entries-halted
    condition -- exactly the safe direction for this to fail in.

    **Commits explicitly** (round-2 review, N4). `storage.db.connect` opens
    with ``isolation_level=None`` (autocommit), so this used to be a no-op on
    every connection this module was ever tested against -- but nothing
    stated that as a REQUIREMENT of the connection rather than an accident of
    which one every test happened to use. A caller that instead hands in a
    plain ``sqlite3.connect(path)`` file connection (the default
    ``isolation_level=""``, an implicit transaction) would have the row
    silently discarded the moment the connection closed, indistinguishable
    from "recorded" until the next boot found no verdict at all. Committing
    here costs nothing on an autocommit connection and fixes the other one.
    """
    at = (evaluated_at or dt.datetime.now(dt.UTC))
    if at.tzinfo is None:
        log.warning("promotion verdict for %s/%s not recorded: evaluated_at "
                    "must be timezone-aware", path, market_date)
        return False
    try:
        with write_lock():
            ensure_schema(conn)
            conn.execute(
                """INSERT INTO promotion_verdict
                     (market_date, path, fingerprint, ready, summary, trades,
                      independent_windows, net_after_costs, failures_json,
                      notes_json, evaluated_at)
                   VALUES (?,?,?,?,?,?,?,?,?,?,?)
                   ON CONFLICT(market_date, path, fingerprint) DO NOTHING""",
                (market_date.isoformat(), path, fingerprint,
                 1 if verdict.ready else 0, verdict.summary(), verdict.trades,
                 independent_windows, verdict.net_after_costs,
                 json.dumps(list(verdict.failures)),
                 json.dumps(list(verdict.notes)), at.isoformat()),
            )
            conn.commit()
        return True
    except sqlite3.Error as exc:
        log.warning("promotion verdict for %s/%s not recorded: %s",
                    path, market_date, exc)
        return False


def fingerprint_first_seen(conn: sqlite3.Connection, *, path: str,
                           fingerprint: str) -> dt.date | None:
    """The earliest Eastern market date ``(path, fingerprint)`` was ever
    recorded under, or ``None`` if it never was.

    This is what lets a per-path point-in-time evidence cutoff (sec 3.2,
    "opened after the path's fingerprint froze") survive a restart: it is
    read back from rows this table already holds, never re-derived from
    "today" -- a restart on an unchanged fingerprint must not silently move
    the cutoff forward and start excluding evidence that already qualified,
    which re-deriving "first seen" as "now" would do every time the process
    restarted.

    ``MIN(market_date)`` over every row recorded for this exact fingerprint
    is well-defined regardless of how many times the SAME evidence was
    re-evaluated and re-written (idempotent on the full triple, see the
    module docstring) -- every one of those rows carries the identical
    ``fingerprint`` value, so the earliest ``market_date`` among them is,
    exactly, the day this fingerprint first came into force.
    """
    try:
        with write_lock():
            ensure_schema(conn)
            row = conn.execute(
                """SELECT MIN(market_date) FROM promotion_verdict
                    WHERE path = ? AND fingerprint = ?""",
                (path, fingerprint),
            ).fetchone()
    except sqlite3.Error as exc:
        log.warning("fingerprint first-seen date for %s/%s not readable: %s",
                    path, fingerprint, exc)
        return None
    if row is None or row[0] is None:
        return None
    return dt.date.fromisoformat(row[0])


def load_promotion_verdict(conn: sqlite3.Connection, *, market_date: dt.date,
                           path: str) -> PromotionRecord | None:
    """The FROZEN verdict for ``(market_date, path)``, or ``None`` if none was
    ever recorded.

    "Frozen" means the row with the lowest ``id`` for this ``(market_date,
    path)`` -- the first one this process, or an earlier one, ever wrote --
    whatever its fingerprint and whatever a later evaluation that same day
    concluded. See the module docstring.
    """
    try:
        with write_lock():
            ensure_schema(conn)
            row = conn.execute(
                """SELECT market_date, path, fingerprint, ready, summary,
                          trades, independent_windows, net_after_costs,
                          failures_json, notes_json, evaluated_at
                     FROM promotion_verdict
                    WHERE market_date = ? AND path = ?
                    ORDER BY id ASC
                    LIMIT 1""",
                (market_date.isoformat(), path),
            ).fetchone()
    except sqlite3.Error as exc:
        log.warning("promotion verdict for %s/%s not readable: %s",
                    path, market_date, exc)
        return None
    if row is None:
        return None
    return PromotionRecord(
        market_date=dt.date.fromisoformat(row[0]),
        path=row[1],
        fingerprint=row[2],
        ready=bool(row[3]),
        summary=row[4],
        trades=row[5],
        independent_windows=row[6],
        net_after_costs=row[7],
        failures=json.loads(row[8]),
        notes=json.loads(row[9]),
        evaluated_at=row[10],
    )
