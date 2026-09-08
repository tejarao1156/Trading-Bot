"""The trade ledger: the event log the portfolio is rebuilt from.

`Portfolio`'s own docstring promises *"Account state derived from fills…
everything else is replayed, so two portfolios fed the same fills are
identical."* Nothing replayed them. `Portfolio(starting_cash=…)` was constructed
fresh on every start, no fill was ever written to disk, `Portfolio.replay` had no
caller, and the simulator's `reconcile()` returned its own in-memory dict — empty
after a process restart, and discarded by the engine anyway.

So **every restart silently reset the book to its starting cash and zero
positions.** The service log shows six real process restarts across four days
while `checkpoint.json` reported `"restarts": 0`, because the checkpoint stored a
*count* of open positions rather than the positions. For a run whose product is
the collected data, one crash erased the evidence.

This module closes that. Every fill is written as an event, and the portfolio is
replayed from those events at startup. Two properties make it safe:

**Idempotent on a natural key.** Each fill carries `"{order idempotency key}:{leg
index}"`, so a retried cycle, a duplicate submit, or a replay running twice
cannot produce a second position. This is the same discipline `storage/history.py`
already uses for chain snapshots.

**Replay is pure.** Rebuilding state re-applies fills to a `Portfolio` and does
nothing else — it submits no order and calls no model. That is a standing rule
here, and it is what makes restart recovery safe to run unconditionally at boot.

Writes never raise. A ledger failure is recorded and the cycle continues, because
a cycle that dies on a bookkeeping error is worse than one that trades with an
incomplete log — but note the asymmetry deliberately: the write is best-effort,
while the *read* at startup is authoritative.
"""

from __future__ import annotations

import datetime as dt
import json
import logging
import sqlite3

from tbot.broker.base import Fill, PlacedOrder
from tbot.storage.db import utcnow_iso, write_lock

log = logging.getLogger(__name__)

__all__ = [
    "load_fills",
    "rebuild_portfolio",
    "record_decision",
    "record_order",
    "record_rejection",
]


def _parse_occ(occ: str) -> tuple[str, dt.date, str, float]:
    """Split an OCC symbol into root, expiry, right and strike.

    The layout is fixed width from the right: 8 digits of strike in thousandths,
    one character for the right, six for the date. Parsing from the right rather
    than the left is what makes it safe for roots of differing length.
    """
    body = occ[-15:]
    root = occ[: len(occ) - 15] or "TSLA"
    expiry = dt.datetime.strptime(body[:6], "%y%m%d").date()
    right = body[6]
    strike = int(body[7:]) / 1000.0
    return root, expiry, right, strike


def _contract_id(conn: sqlite3.Connection, occ: str, underlying: str,
                 now: str) -> int | None:
    """Upsert the contract dimension row and return its id.

    The `fill` table references `option_contract`, so the dimension has to exist
    before a fill can be written. `last_seen` is refreshed on every touch, which
    makes the table double as a record of which contracts the bot has actually
    dealt in.
    """
    try:
        root, expiry, right, strike = _parse_occ(occ)
    except (ValueError, IndexError):
        log.warning("unparseable OCC symbol, fill not recorded: %s", occ)
        return None
    conn.execute(
        """INSERT INTO option_contract
             (occ_symbol, underlying, expiry, strike, right, multiplier,
              root_symbol, first_seen, last_seen)
           VALUES (?,?,?,?,?,?,?,?,?)
           ON CONFLICT(occ_symbol) DO UPDATE SET last_seen=excluded.last_seen""",
        (occ, underlying, expiry.isoformat(), strike, right, 100, root, now, now),
    )
    row = conn.execute(
        "SELECT contract_id FROM option_contract WHERE occ_symbol = ?", (occ,)
    ).fetchone()
    return int(row["contract_id"]) if row else None


def record_order(conn: sqlite3.Connection, order: PlacedOrder, *,
                 underlying: str = "TSLA") -> bool:
    """Write one order and its fills. Idempotent; never raises.

    The order event and every fill go in under a single lock so a reader can
    never see fills belonging to an order that is not there yet.
    """
    now = utcnow_iso()
    try:
        with write_lock():
            conn.execute(
                """INSERT INTO order_events
                     (order_id, seq, event_type, payload_json, occurred_at,
                      recorded_at, idempotency_key)
                   VALUES (?,?,?,?,?,?,?)
                   ON CONFLICT(idempotency_key) DO NOTHING""",
                (order.order_id, 0, _event_type(order),
                 json.dumps({
                     "quantity": order.intent.quantity,
                     "limit_price": order.intent.limit_price,
                     "reject_reason": order.reject_reason,
                     "meta": order.intent.meta,
                 }, default=str),
                 order.submitted_at.isoformat(), now, order.idempotency_key),
            )
            for i, fill in enumerate(order.fills):
                cid = _contract_id(conn, fill.occ_symbol, underlying, now)
                if cid is None:
                    continue
                conn.execute(
                    """INSERT INTO fill
                         (order_id, contract_id, qty, price, fees, spread_at_fill,
                          repriced_estimate, filled_at, idempotency_key)
                       VALUES (?,?,?,?,?,?,?,?,?)
                       ON CONFLICT(idempotency_key) DO NOTHING""",
                    (order.order_id, cid, fill.quantity, fill.price, fill.fees,
                     fill.spread_at_fill, fill.repriced_estimate,
                     fill.filled_at.isoformat(),
                     f"{order.idempotency_key}:{i}"),
                )
        return True
    except sqlite3.Error as exc:
        log.warning("order not recorded: %s", exc)
        return False


def _event_type(order: PlacedOrder) -> str:
    status = str(order.status).lower()
    if "partial" in status:
        return "partially_filled"
    if "fill" in status:
        return "filled"
    if "reject" in status:
        return "rejected"
    if "cancel" in status:
        return "cancelled"
    return "accepted"


def record_decision(conn: sqlite3.Connection, *, decision_id: str,
                    as_of: dt.datetime, action: str, capability_level: str,
                    occ_symbol: str | None = None, qty: int | None = None,
                    limit_price: float | None = None,
                    confidence: float | None = None,
                    rationale: str = "", underlying: str = "TSLA") -> bool:
    """Record what was decided and why, whether or not it became an order.

    The refusals matter as much as the trades. A dry run's most informative
    artefact is the record of what it *would* have done and what stopped it, and
    that record has been living in a 200-deep in-memory ring that dies with the
    process — six times so far.
    """
    now = utcnow_iso()
    try:
        with write_lock():
            cid = (_contract_id(conn, occ_symbol, underlying, now)
                   if occ_symbol else None)
            conn.execute(
                """INSERT INTO decision
                     (decision_id, as_of, action, contract_id, qty, limit_price,
                      confidence, capability_level, rationale, recorded_at)
                   VALUES (?,?,?,?,?,?,?,?,?,?)
                   ON CONFLICT(decision_id) DO NOTHING""",
                (decision_id, as_of.isoformat(), action, cid, qty, limit_price,
                 confidence, capability_level, rationale, now),
            )
        return True
    except sqlite3.Error as exc:
        log.warning("decision not recorded: %s", exc)
        return False


def record_rejection(conn: sqlite3.Connection, *, as_of: dt.datetime,
                     rule_code: str, detail: str = "",
                     occ_symbol: str | None = None,
                     underlying: str = "TSLA") -> bool:
    """One rule refusal. Cheap to write and the densest signal a dry run has."""
    now = utcnow_iso()
    try:
        with write_lock():
            cid = (_contract_id(conn, occ_symbol, underlying, now)
                   if occ_symbol else None)
            conn.execute(
                """INSERT INTO rejection (as_of, rule_code, detail, contract_id,
                                          recorded_at)
                   VALUES (?,?,?,?,?)""",
                (as_of.isoformat(), rule_code, detail, cid, now),
            )
        return True
    except sqlite3.Error as exc:
        log.warning("rejection not recorded: %s", exc)
        return False


def load_fills(conn: sqlite3.Connection) -> list[tuple[str, str, Fill]]:
    """Every recorded fill, oldest first, with its order id and leg index.

    Ordered by `filled_at` then `fill_id`, so a replay is deterministic even when
    several fills share a timestamp — which they do, because the engine stamps
    one submission time across a cycle.
    """
    try:
        rows = conn.execute(
            """SELECT f.order_id, f.qty, f.price, f.fees, f.spread_at_fill,
                      f.repriced_estimate, f.filled_at, f.idempotency_key,
                      c.occ_symbol
                 FROM fill f
                 JOIN option_contract c ON c.contract_id = f.contract_id
             ORDER BY f.filled_at, f.fill_id"""
        ).fetchall()
    except sqlite3.Error as exc:
        log.warning("could not read the trade ledger: %s", exc)
        return []

    out: list[tuple[str, int, Fill]] = []
    for r in rows:
        key = r["idempotency_key"]
        out.append((
            r["order_id"], key,
            Fill(
                occ_symbol=r["occ_symbol"], quantity=int(r["qty"]),
                price=float(r["price"]), fees=float(r["fees"]),
                filled_at=dt.datetime.fromisoformat(r["filled_at"]),
                spread_at_fill=r["spread_at_fill"],
                repriced_estimate=r["repriced_estimate"],
            ),
        ))
    return out


def rebuild_portfolio(conn: sqlite3.Connection, starting_cash: float):
    """Replay the ledger into a fresh Portfolio.

    Pure: it applies fills and does nothing else — no order is submitted, no
    model is called. That is what makes it safe to run unconditionally at boot.

    Fill keys are the same `"{order}:{leg}"` the live path uses, so replaying a
    ledger that already contains a fill the portfolio has seen is a no-op rather
    than a double count.
    """
    from tbot.risk.portfolio import Portfolio

    pf = Portfolio(starting_cash=starting_cash)
    applied = 0
    for _order_id, key, fill in load_fills(conn):
        # The stored key itself, which is already "{idempotency_key}:{leg}".
        # Rebuilding it from the order id would reintroduce the per-process
        # counter the live path no longer uses, and the two sides would then
        # disagree about what has already been applied.
        if pf.apply_fill(fill, fill_key=key):
            applied += 1
    if applied:
        log.info("replayed %d fills from the ledger: cash $%.2f, %d open",
                 applied, pf.cash, len(pf.open_positions))
    return pf
