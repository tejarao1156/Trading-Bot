"""Storage for the standing VRP shadow arm (S4, 8 Nov 2026).

``tbot.shadow_learning.research.vrp_shadow`` computes everything; this module only reads and writes
``vrp_shadow_structure``, under the SAME ``write_lock()`` every other table in this package
uses, and never raises out of a write -- a database error is logged and reported as ``False``,
the same contract every other writer in ``tbot.storage`` already has. Local disk only, like
the table it describes; not on the Postgres mirror list (schema.sql's own comment on the
table says so).

Write-only infrastructure as of this commit: nothing outside this module and
``tbot.app`` reads ``vrp_shadow_structure``, and nothing here feeds a decision.
"""
from __future__ import annotations

import dataclasses
import datetime as dt
import json
import logging
import sqlite3

from tbot.data.chain import ChainSnapshot
from tbot.shadow_learning.research.vrp_shadow import (
    PRICING_BASIS,
    StructureLeg,
    StructurePlan,
    reprice,
)
from tbot.storage.db import write_lock

log = logging.getLogger(__name__)

__all__ = ["load_open_structure", "load_structures", "open_structure",
           "resolve_structure", "update_mark"]


def _require_aware(ts: dt.datetime, name: str) -> dt.datetime:
    if ts.tzinfo is None:
        raise ValueError(f"{name} must be timezone-aware")
    return ts.astimezone(dt.UTC)


def open_structure(conn: sqlite3.Connection, *, market_date_: str, plan: StructurePlan,
                   opened_at: dt.datetime) -> bool:
    """Open ``plan`` under ``(market_date_, plan.structure)``, idempotently.

    ``INSERT OR IGNORE``: a restart, or a cycle that calls this a second time the same
    session (the common case -- :mod:`tbot.app` calls it every cycle a structure is not
    already open), writes the row exactly once. The legs and the opening credit are fixed
    forever at that first write; no later call can change them.
    """
    now_iso = _require_aware(opened_at, "opened_at").isoformat()
    legs_json = json.dumps([dataclasses.asdict(leg) for leg in plan.legs])
    try:
        with write_lock():
            conn.execute(
                """INSERT OR IGNORE INTO vrp_shadow_structure
                    (market_date, structure, expiry, dte_at_open, opened_at, spot_at_open,
                     legs, credit_received, pricing_basis, resolved, recorded_at)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, 0, ?)""",
                (market_date_, plan.structure, plan.expiry.isoformat(), plan.dte,
                 now_iso, plan.spot_at_open, legs_json, plan.credit_received,
                 PRICING_BASIS, now_iso))
        return True
    except sqlite3.Error as exc:
        log.warning("vrp shadow structure %s/%s not opened: %s",
                   market_date_, plan.structure, exc)
        return False


def update_mark(conn: sqlite3.Connection, *, market_date_: str, structure: str,
                plan: StructurePlan, snapshot: ChainSnapshot,
                priced_at: dt.datetime) -> bool:
    """Mark-to-market an already-open structure against ``snapshot``.

    No-op (returns ``True``) if the row is already resolved -- the ``WHERE resolved = 0``
    guard means a late or re-ordered call can never overwrite a session's final numbers.
    """
    now_iso = _require_aware(priced_at, "priced_at").isoformat()
    debit = reprice(plan, snapshot)
    pnl = None if (debit is None or plan.credit_received is None) else plan.credit_received - debit
    try:
        with write_lock():
            conn.execute(
                """UPDATE vrp_shadow_structure
                     SET last_priced_at = ?, last_debit_to_close = ?, last_mtm_pnl = ?,
                         recorded_at = ?
                   WHERE market_date = ? AND structure = ? AND resolved = 0""",
                (now_iso, debit, pnl, now_iso, market_date_, structure))
        return True
    except sqlite3.Error as exc:
        log.warning("vrp shadow structure %s/%s not marked: %s", market_date_, structure, exc)
        return False


def resolve_structure(conn: sqlite3.Connection, *, market_date_: str, structure: str,
                      plan: StructurePlan, snapshot: ChainSnapshot,
                      resolved_at: dt.datetime) -> bool:
    """Resolve an open structure at this session's flatten cutoff.

    ``FLATTEN`` when every leg is still priceable; ``UNRESOLVABLE`` -- with every dollar
    figure NULL, never a fabricated number -- when a leg's contract can no longer be priced
    at all. ``WHERE resolved = 0`` makes this idempotent: a repeated call (a restart that
    lands after the cutoff, a second cycle before the previous write is observed) writes the
    identical verdict once and is a no-op after that.
    """
    now_iso = _require_aware(resolved_at, "resolved_at").isoformat()
    debit = reprice(plan, snapshot)
    if debit is None or plan.credit_received is None:
        resolution, pnl = "UNRESOLVABLE", None
    else:
        resolution, pnl = "FLATTEN", plan.credit_received - debit
    try:
        with write_lock():
            conn.execute(
                """UPDATE vrp_shadow_structure
                     SET resolved = 1, resolved_at = ?, resolution = ?,
                         realized_debit_to_close = ?, realized_pnl = ?,
                         last_priced_at = ?, last_debit_to_close = ?, last_mtm_pnl = ?,
                         recorded_at = ?
                   WHERE market_date = ? AND structure = ? AND resolved = 0""",
                (now_iso, resolution, debit, pnl, now_iso, debit, pnl, now_iso,
                 market_date_, structure))
        return True
    except sqlite3.Error as exc:
        log.warning("vrp shadow structure %s/%s not resolved: %s", market_date_, structure, exc)
        return False


def load_open_structure(conn: sqlite3.Connection, *, market_date_: str,
                        structure: str) -> StructurePlan | None:
    """Read back the still-open plan for ``(market_date_, structure)``, or ``None``.

    Reconstructs the EXACT legs and credit recorded at :func:`open_structure` time -- never
    rebuilds them from a fresh snapshot, which could legitimately pick different strikes on a
    later cycle and would then be marking a different structure under the same row.
    """
    try:
        row = conn.execute(
            """SELECT structure, expiry, dte_at_open, spot_at_open, legs, credit_received
                 FROM vrp_shadow_structure
                WHERE market_date = ? AND structure = ? AND resolved = 0""",
            (market_date_, structure)).fetchone()
    except sqlite3.Error as exc:
        log.warning("vrp shadow structure %s/%s not read: %s", market_date_, structure, exc)
        return None
    if row is None:
        return None
    legs = tuple(StructureLeg(**leg) for leg in json.loads(row["legs"]))
    return StructurePlan(
        structure=row["structure"],
        expiry=dt.date.fromisoformat(row["expiry"]),
        dte=row["dte_at_open"],
        legs=legs,
        credit_received=row["credit_received"],
        spot_at_open=row["spot_at_open"])


def load_structures(conn: sqlite3.Connection, *,
                    market_date_: str | None = None) -> dict[tuple[str, str], dict]:
    """Every row, keyed ``(market_date, structure)``, or only one session's rows.

    Not wired into any dashboard or decision yet -- a plain reader for a future one, the same
    status every sibling shadow table's own ``load_*`` function started in.
    """
    sql = "SELECT * FROM vrp_shadow_structure"
    params: tuple[str, ...] = ()
    if market_date_ is not None:
        sql += " WHERE market_date = ?"
        params = (market_date_,)
    try:
        rows = conn.execute(sql, params).fetchall()
    except sqlite3.Error as exc:
        log.warning("vrp shadow structures not loaded: %s", exc)
        return {}
    return {(row["market_date"], row["structure"]): dict(row) for row in rows}
