"""A record-only per-cycle price snapshot of each held option position (``position_price_snapshot``).

**Why.** Before this table there was no stored price between a position's entry and its exit:
``Position`` (``tbot.risk.portfolio``) carries no bid/ask/mark field, and the only per-position
high-water-mark state (``Engine._trail_hwm``, ``_loser_peaks``, ``_giveback_states``) lived in
in-memory engine dicts, lost on every restart and never written anywhere. So "what if the exit
rule had been different" could never be answered with confidence -- only the entry, the exit and
the peak recorded at exit time existed, and a question about the path between them was a guess.
This table exists *solely* so a future replay/research question can be answered from real data
instead of that guess.

**Writer.** ``Engine._record_position_price_snapshot``, called once per open position from inside
``Engine._run_exits``'s own per-position loop, every cycle that position is held -- reusing the
exact ``quote``/``mark`` the real exit decision for that position already computed this cycle.
Never a second fetch, never a second source.

**Reader.** Nobody. Not the dashboard, not an exit rule, not an entry rule, not a risk rule. See
``tests/test_nothing_reads_the_position_price_snapshot.py``, which fails the build if that ever
stops being true.

**Restart.** The table is on disk; its natural key ``(venue, occ_symbol, opened_at, cycle_at)``
makes a replayed or retried cycle's write a no-op rather than a duplicate row -- section 6's rule.

**Degraded periods.** A cycle where the exit stage could not price a position still writes a row:
``bid``/``ask``/``mark``/``quote_age_s`` are ``NULL``, never an invented ``0.0`` or an estimate.

Every stamp is stored in UTC and a naive one is refused; every write holds ``write_lock()``
(``tbot.storage.db``).
"""

from __future__ import annotations

import datetime as dt
import logging
import sqlite3

from tbot.storage.db import utcnow_iso, write_lock

log = logging.getLogger(__name__)

__all__ = ["record_snapshot"]


def _utc(ts: dt.datetime, what: str) -> str:
    if not isinstance(ts, dt.datetime) or ts.tzinfo is None:
        raise ValueError(f"{what} must be a timezone-aware datetime")
    return ts.astimezone(dt.UTC).isoformat()


def _num(value: object) -> float | None:
    """Unknown is ``None``, never an invented ``0.0`` (CLAUDE.md §2)."""
    if value is None or isinstance(value, bool):
        return None
    try:
        out = float(value)
    except (TypeError, ValueError):
        return None
    return out if out == out and abs(out) != float("inf") else None


def record_snapshot(conn: sqlite3.Connection, *, cycle_at: dt.datetime, venue: str,
                     occ_symbol: str, opened_at: dt.datetime, bid: float | None,
                     ask: float | None, mark: float | None,
                     quote_age_s: float | None = None) -> bool:
    """Write one row: this lot's bid/ask/mark at this cycle.

    Idempotent on ``(venue, occ_symbol, opened_at, cycle_at)`` -- a retried or replayed cycle
    writes nothing twice; the first observation for a given cycle stands. Never raises: returns
    ``False`` (and logs) on a database error or a naive timestamp.
    """
    try:
        cycle_utc = _utc(cycle_at, "cycle_at")
        opened_utc = _utc(opened_at, "opened_at")
    except ValueError as exc:
        log.warning("position_price_snapshot: %s", exc)
        return False
    now = utcnow_iso()
    try:
        with write_lock():
            conn.execute(
                "INSERT INTO position_price_snapshot"
                " (cycle_at, venue, occ_symbol, opened_at, bid, ask, mark, quote_age_s,"
                "  recorded_at)"
                " VALUES (?,?,?,?,?,?,?,?,?)"
                " ON CONFLICT (venue, occ_symbol, opened_at, cycle_at) DO NOTHING",
                (cycle_utc, venue, occ_symbol, opened_utc, _num(bid), _num(ask), _num(mark),
                 _num(quote_age_s), now))
        return True
    except sqlite3.Error as exc:
        log.warning("position_price_snapshot: row not written: %s", exc)
        return False
