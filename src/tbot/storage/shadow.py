"""Storage for the forward shadow loop's predictions (tbot.learning.shadow).

One row per (cycle instant, occ_symbol): what the bot would have done, whether
the risk rules allowed it, and -- once the hold has elapsed and the
option-book recorder (``tbot.storage.option_book``) has a snapshot near the
exit instant -- what actually happened.

Idempotent on the natural key ``(cycle_at, occ_symbol)``, the same way every
other write in this repository is: a retried cycle or a restart replaces the
row rather than duplicating it (``INSERT ... ON CONFLICT DO UPDATE``, not
``DO NOTHING``, because a resolved row must be able to record its outcome on
a second pass).

Local disk (SQLite) is the primary store, matching the rest of this module's
package. Nothing here reaches Postgres; the mirror is a separate, optional
concern and this table is small enough (a double handful of rows a session)
that it does not need one to be useful.
"""

from __future__ import annotations

import datetime as dt
import logging
import sqlite3
from dataclasses import dataclass

from tbot.storage.db import utcnow_iso, write_lock

log = logging.getLogger(__name__)

__all__ = [
    "PredictionRow",
    "load_shadow_predictions",
    "pending_predictions",
    "record_shadow_candidate",
    "resolve_prediction",
]


@dataclass(frozen=True, slots=True)
class PredictionRow:
    """One recorded shadow prediction, read back from disk."""

    id: int
    cycle_at: dt.datetime
    market_date: dt.date
    rank: int
    occ_symbol: str
    right: str
    strike: float
    expiry: dt.date
    dte: int | None
    entry_price: float | None
    bid: float | None
    ask: float | None
    mid: float | None
    delta: float | None
    gamma: float | None
    theta: float | None
    vega: float | None
    iv: float | None
    spot: float | None
    spot_source: str | None
    signal: str | None
    confidence: float | None
    hold_hours: float | None
    risk_allowed: bool
    refusing_rule: str | None
    quantity: int
    resolve_after: dt.datetime
    resolved: bool
    resolution: str | None
    exit_at: dt.datetime | None
    exit_price: float | None
    exit_source: str | None
    pnl_dollars: float | None
    pnl_pct: float | None


def _parse_dt(raw: str | None) -> dt.datetime | None:
    if not raw:
        return None
    try:
        return dt.datetime.fromisoformat(raw)
    except ValueError:
        return None


def _row_to_prediction(row: sqlite3.Row) -> PredictionRow:
    return PredictionRow(
        id=int(row["id"]),
        cycle_at=_parse_dt(row["cycle_at"]),
        market_date=dt.date.fromisoformat(row["market_date"]),
        rank=int(row["rank"]),
        occ_symbol=row["occ_symbol"],
        right=row["right"],
        strike=float(row["strike"]),
        expiry=dt.date.fromisoformat(row["expiry"]),
        dte=row["dte"],
        entry_price=row["entry_price"],
        bid=row["bid"], ask=row["ask"], mid=row["mid"],
        delta=row["delta"], gamma=row["gamma"], theta=row["theta"],
        vega=row["vega"], iv=row["iv"],
        spot=row["spot"], spot_source=row["spot_source"],
        signal=row["signal"], confidence=row["confidence"],
        hold_hours=row["hold_hours"],
        risk_allowed=bool(row["risk_allowed"]),
        refusing_rule=row["refusing_rule"],
        quantity=int(row["quantity"]),
        resolve_after=_parse_dt(row["resolve_after"]),
        resolved=bool(row["resolved"]),
        resolution=row["resolution"],
        exit_at=_parse_dt(row["exit_at"]),
        exit_price=row["exit_price"],
        exit_source=row["exit_source"],
        pnl_dollars=row["pnl_dollars"],
        pnl_pct=row["pnl_pct"],
    )


def record_shadow_candidate(conn: sqlite3.Connection, *,
                            cycle_at: dt.datetime, market_date: dt.date,
                            rank: int, occ_symbol: str, root: str | None,
                            right: str, strike: float, expiry: dt.date,
                            dte: int | None, entry_price: float | None,
                            bid: float | None, ask: float | None,
                            mid: float | None, delta: float | None,
                            gamma: float | None, theta: float | None,
                            vega: float | None, iv: float | None,
                            spot: float | None, spot_source: str | None,
                            signal: str | None, confidence: float | None,
                            hold_hours: float, risk_allowed: bool,
                            refusing_rule: str | None, quantity: int,
                            resolve_after: dt.datetime) -> bool:
    """Write one ranked candidate. Idempotent on ``(cycle_at, occ_symbol)``.

    ``ON CONFLICT ... DO UPDATE`` rather than ``DO NOTHING``: a cycle retried
    before this row's own resolution touches nothing new, but the columns
    themselves (what the candidate looked like) must be free to be rewritten
    by a cleaner replay without ever duplicating the row or disturbing a
    resolution already written by :func:`resolve_prediction`.
    """
    now = utcnow_iso()
    # STORED IN UTC. These columns are compared as TEXT by SQLite, and an ISO
    # string does not sort by instant across offsets: the engine's clock is
    # Eastern, so `2026-09-18T11:54:00-04:00` sorted before a UTC
    # `2026-09-18T14:40:00+00:00` although it is 15:54 UTC and therefore later.
    # Every prediction read as due the moment it was written and resolved inside
    # its own cycle. Found 2026-09-18 in the sibling `signal_reading` table,
    # where the same defect scored a signal and its own mirror both wrong --
    # an impossibility, which is what made it visible.
    if cycle_at.tzinfo is not None:
        cycle_at = cycle_at.astimezone(dt.UTC)
    if resolve_after.tzinfo is not None:
        resolve_after = resolve_after.astimezone(dt.UTC)
    try:
        with write_lock():
            conn.execute(
                """INSERT INTO shadow_prediction
                     (cycle_at, market_date, rank, occ_symbol, root, right,
                      strike, expiry, dte, entry_price, bid, ask, mid, delta,
                      gamma, theta, vega, iv, spot, spot_source, signal,
                      confidence, hold_hours, risk_allowed, refusing_rule,
                      quantity, resolve_after, resolved, recorded_at)
                   VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,0,?)
                   ON CONFLICT(cycle_at, occ_symbol) DO UPDATE SET
                     rank=excluded.rank, root=excluded.root,
                     right=excluded.right, strike=excluded.strike,
                     expiry=excluded.expiry, dte=excluded.dte,
                     entry_price=excluded.entry_price, bid=excluded.bid,
                     ask=excluded.ask, mid=excluded.mid, delta=excluded.delta,
                     gamma=excluded.gamma, theta=excluded.theta,
                     vega=excluded.vega, iv=excluded.iv, spot=excluded.spot,
                     spot_source=excluded.spot_source, signal=excluded.signal,
                     confidence=excluded.confidence,
                     hold_hours=excluded.hold_hours,
                     risk_allowed=excluded.risk_allowed,
                     refusing_rule=excluded.refusing_rule,
                     quantity=excluded.quantity,
                     resolve_after=excluded.resolve_after""",
                (cycle_at.isoformat(), market_date.isoformat(), rank,
                 occ_symbol, root, right, strike, expiry.isoformat(), dte,
                 entry_price, bid, ask, mid, delta, gamma, theta, vega, iv,
                 spot, spot_source, signal, confidence, hold_hours,
                 int(bool(risk_allowed)), refusing_rule, quantity,
                 resolve_after.isoformat(), now),
            )
        return True
    except sqlite3.Error as exc:
        log.warning("shadow prediction not recorded: %s", exc)
        return False


def pending_predictions(conn: sqlite3.Connection, now: dt.datetime,
                        *, limit: int = 500) -> list[PredictionRow]:
    """Predictions whose hold has elapsed and that have not yet been scored."""
    rows = conn.execute(
        """SELECT * FROM shadow_prediction
             WHERE resolved = 0 AND resolve_after <= ?
             ORDER BY resolve_after ASC LIMIT ?""",
        # Compared in UTC against UTC; see `record_shadow_candidate`.
        ((now.astimezone(dt.UTC) if now.tzinfo else now).isoformat(), limit),
    ).fetchall()
    return [_row_to_prediction(r) for r in rows]


def resolve_prediction(conn: sqlite3.Connection, prediction_id: int, *,
                       exit_at: dt.datetime, exit_price: float | None,
                       exit_source: str | None, pnl_dollars: float | None,
                       pnl_pct: float | None, resolution: str) -> bool:
    """Score one prediction. ``resolution`` is ``WIN``, ``LOSS`` or ``UNKNOWN``.

    ``UNKNOWN`` is a real, kept outcome -- no option-book snapshot was found
    near the exit instant -- and is written exactly like a scored one rather
    than left pending forever or silently dropped, which would be
    survivorship bias applied to the predictor's own track record.
    """
    try:
        with write_lock():
            conn.execute(
                """UPDATE shadow_prediction
                     SET resolved = 1, resolution = ?, exit_at = ?,
                         exit_price = ?, exit_source = ?, pnl_dollars = ?,
                         pnl_pct = ?
                     WHERE id = ?""",
                (resolution, exit_at.isoformat(), exit_price, exit_source,
                 pnl_dollars, pnl_pct, prediction_id),
            )
        return True
    except sqlite3.Error as exc:
        log.warning("shadow prediction %s not resolved: %s", prediction_id, exc)
        return False


def load_shadow_predictions(conn: sqlite3.Connection, *,
                            start: dt.date | None = None,
                            end: dt.date | None = None) -> list[PredictionRow]:
    """Every recorded prediction in ``[start, end]`` (Eastern market dates)."""
    clauses = []
    params: list[object] = []
    if start is not None:
        clauses.append("market_date >= ?")
        params.append(start.isoformat())
    if end is not None:
        clauses.append("market_date <= ?")
        params.append(end.isoformat())
    where = f"WHERE {' AND '.join(clauses)}" if clauses else ""
    rows = conn.execute(
        f"SELECT * FROM shadow_prediction {where} "
        f"ORDER BY cycle_at ASC, rank ASC",
        params,
    ).fetchall()
    return [_row_to_prediction(r) for r in rows]
