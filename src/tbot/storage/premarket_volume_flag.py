"""Owner of the ``premarket_volume_flag`` table (BACKLOG.md 5c.2, PRD A.2,
``docs/PRD-shock-detector.md`` section 3).

The one precursor out of 316 tested that survived an out-of-sample split:
pre-market volume >= 8x normal lifts shock-day probability from 9.8% to 42.8%.
It predicts THAT a large move happens, never WHICH WAY -- unlike
:func:`tbot.compute.shock.read_shock`'s ``shock_up``/``shock_down`` readings,
it cannot be graded against a future spot move, so it is **not** written into
``signal_reading``. It is recorded here instead: one row per Eastern market
date per symbol, beside the shock detector's existing record.

**Record-only.** Nothing here is read by any order, size, exit or risk
decision -- see
``test_premarket_volume_flag_has_no_reader_outside_app_storage_and_tests`` in
``tests/test_premarket_volume_flag.py``. The precursor predicts magnitude, not
direction, so even if it is one day believed it still could not drive a
directional trade; CLAUDE.md section 3's "a parse failure is never a trade"
sibling rule here is "a magnitude flag is never a direction".

Idempotent on ``(market_date, symbol)``, like every other write in this
ledger (CLAUDE.md section 6): a retried cycle or a restart replaces the one
row for that day rather than adding a second.

``ratio``/``flagged`` are passed in already computed, by
:func:`tbot.compute.shock.read_premarket_volume_flag` -- the one place that
arithmetic lives -- rather than re-derived here, so this module's writer
cannot drift from the pure function's own definition of "flagged".
"""

from __future__ import annotations

import datetime as dt
import sqlite3
from dataclasses import dataclass

from tbot.storage.db import utcnow_iso, write_lock

__all__ = ["VolumeFlagRow", "get_row", "history", "write_flag"]


@dataclass(frozen=True, slots=True)
class VolumeFlagRow:
    """One day's row, read back from disk."""

    market_date: str
    symbol: str
    premarket_volume: float | None
    baseline_volume: float | None
    baseline_window: int
    ratio: float | None
    threshold: float
    flagged: bool | None
    why: str | None
    source: str | None
    computed_at: str
    recorded_at: str


def _row_from(r: sqlite3.Row) -> VolumeFlagRow:
    return VolumeFlagRow(
        market_date=str(r["market_date"]), symbol=str(r["symbol"]),
        premarket_volume=(None if r["premarket_volume"] is None
                          else float(r["premarket_volume"])),
        baseline_volume=(None if r["baseline_volume"] is None
                         else float(r["baseline_volume"])),
        baseline_window=int(r["baseline_window"]),
        ratio=None if r["ratio"] is None else float(r["ratio"]),
        threshold=float(r["threshold"]),
        flagged=None if r["flagged"] is None else bool(r["flagged"]),
        why=r["why"], source=r["source"],
        computed_at=str(r["computed_at"]), recorded_at=str(r["recorded_at"]))


def get_row(conn: sqlite3.Connection, market_date: dt.date,
           symbol: str) -> VolumeFlagRow | None:
    """The row for one market date, or ``None``.

    Locked, like every reader of this shared connection: the trading loop
    writes this table from its worker thread while an API route could read it
    from a threadpool thread, and both share one connection opened
    ``check_same_thread=False``.
    """
    with write_lock():
        r = conn.execute(
            "SELECT * FROM premarket_volume_flag WHERE market_date = ? "
            "AND symbol = ?", (market_date.isoformat(), symbol)).fetchone()
    return None if r is None else _row_from(r)


def history(conn: sqlite3.Connection, symbol: str, *, before: dt.date,
           limit: int) -> list[float]:
    """Up to ``limit`` prior sessions' recorded ``premarket_volume``, for
    :func:`tbot.compute.shock.premarket_volume_baseline`.

    Strictly before ``before`` (today's own row, if one somehow already
    exists, is never its own baseline) and only rows that actually carry a
    number: a day this flag could not compute teaches nothing about what is
    "normal" and must not silently count as a zero.
    """
    with write_lock():
        rows = conn.execute(
            "SELECT premarket_volume FROM premarket_volume_flag WHERE symbol = ? "
            "AND market_date < ? AND premarket_volume IS NOT NULL "
            "ORDER BY market_date DESC LIMIT ?",
            (symbol, before.isoformat(), int(limit))).fetchall()
    return [float(r["premarket_volume"]) for r in rows]


def write_flag(conn: sqlite3.Connection, *, market_date: dt.date, symbol: str,
              premarket_volume: float | None, baseline_volume: float | None,
              baseline_window: int, ratio: float | None, threshold: float,
              flagged: bool | None, why: str | None, source: str | None,
              computed_at: dt.datetime) -> bool:
    """Write (or replace) the day's row.

    Idempotent on ``(market_date, symbol)``: a retried cycle or a restart
    overwrites the same row rather than adding a second one. Refuses a naive
    ``computed_at`` -- a naive timestamp is an error here, not a default to
    UTC, the same rule every other writer in this ledger follows.
    """
    if computed_at.tzinfo is None:
        return False
    with write_lock():
        conn.execute(
            "INSERT INTO premarket_volume_flag (market_date, symbol, "
            "premarket_volume, baseline_volume, baseline_window, ratio, "
            "threshold, flagged, why, source, computed_at, recorded_at) "
            "VALUES (?,?,?,?,?,?,?,?,?,?,?,?) "
            "ON CONFLICT (market_date, symbol) DO UPDATE SET "
            "premarket_volume=excluded.premarket_volume, "
            "baseline_volume=excluded.baseline_volume, "
            "baseline_window=excluded.baseline_window, "
            "ratio=excluded.ratio, threshold=excluded.threshold, "
            "flagged=excluded.flagged, why=excluded.why, "
            "source=excluded.source, computed_at=excluded.computed_at",
            (market_date.isoformat(), symbol,
             None if premarket_volume is None else float(premarket_volume),
             None if baseline_volume is None else float(baseline_volume),
             int(baseline_window),
             None if ratio is None else float(ratio), float(threshold),
             None if flagged is None else (1 if flagged else 0),
             why, source, computed_at.astimezone(dt.UTC).isoformat(),
             utcnow_iso()))
    return True
