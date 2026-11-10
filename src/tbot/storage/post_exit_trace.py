"""The ``post_exit_price_trace`` table: what a contract's book did after it was sold.

OPERATOR-MANUAL-CLOSE part B (9 Nov 2026, record-only). The operator asked for bookkeeping on
whether a sale's timing was good: did the price keep going the way the sale bet it would, or
against it, in the minutes after. This applies to EVERY closed position, not only a manual
close -- the question "was selling there a good call, in hindsight" is the same one whatever
rung actually fired.

**What this is not.** It never re-quotes, re-requests or re-prices anything the exit stage would
not already be asking for: the sample is read from the SAME chain snapshot the cycle already
fetched (``Engine.last_snapshot``), at the SAME ~60s cadence, for a BOUNDED window after the
position left the book. A sample with no quote in that snapshot is recorded with ``bid``/``ask``/
``mark`` all ``NULL`` -- never invented -- rather than skipped, so the trace's own timeline stays
unbroken and a reader can tell "no book" from "not sampled yet".

Local disk only, like ``manual_close_request``; not on the Postgres mirror list.
"""
from __future__ import annotations

import datetime as dt
import logging
import sqlite3
from dataclasses import dataclass

from tbot.storage.db import write_lock

log = logging.getLogger(__name__)

__all__ = ["Sample", "insert_sample", "table_present", "trace_for"]


def table_present(conn: sqlite3.Connection) -> bool:
    """Does this ledger have a ``post_exit_price_trace`` table? Asked, never assumed."""
    with write_lock():
        row = conn.execute(
            "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'post_exit_price_trace'"
        ).fetchone()
    return row is not None


def insert_sample(conn: sqlite3.Connection, *, occ_symbol: str, sampled_at: dt.datetime,
                  closed_at: dt.datetime, minutes_since_exit: float,
                  bid: float | None, ask: float | None, mark: float | None,
                  exit_price: float | None, exit_reason: str | None) -> bool:
    """Write one sample. ``True`` if a new row was written, ``False`` if it already existed.

    Idempotent on the natural key ``(occ_symbol, closed_at, sampled_at)``: a retried cycle
    writes the same row and never a second (``INSERT OR IGNORE``).
    """
    if sampled_at.tzinfo is None or closed_at.tzinfo is None:
        raise ValueError("sampled_at and closed_at must be timezone-aware")
    cur = conn.execute(
        """INSERT OR IGNORE INTO post_exit_price_trace
             (occ_symbol, sampled_at, closed_at, minutes_since_exit, bid, ask, mark,
              exit_price, exit_reason)
           VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)""",
        (occ_symbol, sampled_at.astimezone(dt.UTC).isoformat(),
         closed_at.astimezone(dt.UTC).isoformat(), minutes_since_exit, bid, ask, mark,
         exit_price, exit_reason))
    return cur.rowcount == 1


@dataclass(frozen=True, slots=True)
class Sample:
    sampled_at: str
    minutes_since_exit: float
    bid: float | None
    ask: float | None
    mark: float | None
    exit_price: float | None
    exit_reason: str | None


def trace_for(conn: sqlite3.Connection, *, occ_symbol: str,
             closed_at: dt.datetime, strict: bool = False) -> list[Sample]:
    """Every sample recorded for one contract's one close, oldest first.

    ``closed_at`` disambiguates a contract traded, closed and reopened: each close has its own
    trace, never pooled with another's. ``strict`` re-raises a failed read; the default is
    lenient, matching every other display-only reader in this tree (``[]`` then means "nothing
    recorded yet", not "the table could not be read" -- a caller that needs to tell the two
    apart passes ``strict=True``).
    """
    if closed_at.tzinfo is None:
        raise ValueError("closed_at must be timezone-aware")
    try:
        with write_lock():
            if not table_present(conn):
                if strict:
                    raise sqlite3.OperationalError("no such table: post_exit_price_trace")
                return []
            rows = conn.execute(
                """SELECT sampled_at, minutes_since_exit, bid, ask, mark, exit_price, exit_reason
                     FROM post_exit_price_trace
                    WHERE occ_symbol = ? AND closed_at = ?
                 ORDER BY sampled_at ASC""",
                (occ_symbol, closed_at.astimezone(dt.UTC).isoformat())).fetchall()
    except sqlite3.Error:
        if strict:
            raise
        log.warning("could not read the post-exit price trace for %s", occ_symbol,
                    exc_info=True)
        return []
    return [Sample(*r) for r in rows]
