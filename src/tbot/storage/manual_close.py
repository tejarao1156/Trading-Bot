"""The ``manual_close_request`` table: one operator-initiated close, read by the bot.

OPERATOR-MANUAL-CLOSE (9 Nov 2026, paper account only, ``docs/CLAUDE.md`` section 4). The
operator asked for a "Sell" button on the dashboard; the dashboard stays read-only (CLAUDE.md
section 7, enforced by ``tests/test_no_control_exists_anywhere_on_the_page.py``), so the chosen
resolution is a one-step manual trigger via ``python -m tbot.ops.manual_close`` -- the same
pattern ``python -m tbot.capital`` already uses for money the operator moves by hand.

**What lives here, and why it is separate from ``risk.exits``.** This module owns the TABLE and
the rows that are acceptable to write or resolve -- pure functions of the row, so the CLI and the
live pickup agree on what a row means. It does not decide whether a position SHOULD be closed;
it only records that the operator asked for one to be, by occ_symbol. ``Engine._run_exits`` (via
``Engine.manual_close_requested``, set by ``Application`` once a cycle and, since N16 on 20 Nov
2026, about once a second while a lot is held and the market is open, for the exit-only pass
``Engine.run_requested_exits``) is the only reader that turns a pending row into a real order, and
it does so through the exact same order-submission code path every other exit reason already
uses -- never a second, parallel way to sell.

* **The natural key is ``occ_symbol``, for 'pending' rows.** A second manual-close request for a
  contract that already has one pending is refused by :func:`insert_request` before it ever
  reaches the table, with the unique partial index (``ux_manual_close_pending_symbol``) as the
  structural backstop against two writers racing.
* **Unknown is not zero.** A resolved request whose real closing price cannot be found is left
  with ``applied_price`` and ``fill_id`` as ``NULL`` and a reason recorded in the log line that
  resolved it -- never a guessed or modelled price.
* **Every timestamp is timezone-aware**, stored as ISO-8601 WITH a UTC offset, matching
  ``capital_event.recorded_at``'s own convention (``tbot.storage.capital``): a naive stamp is
  refused rather than read as UTC by assumption.
"""
from __future__ import annotations

import datetime as dt
import logging
import sqlite3
from collections.abc import Sequence
from dataclasses import dataclass, replace

from tbot.storage.db import write_lock

log = logging.getLogger(__name__)

__all__ = [
    "SOURCES",
    "STATUSES",
    "AlreadyPending",
    "ManualCloseRequest",
    "find_closing_fill",
    "insert_request",
    "load_requests",
    "mark_applied",
    "mark_expired",
    "pending_by_symbol",
    "table_present",
]

STATUSES = ("pending", "applied", "cancelled", "expired")
SOURCES = ("cli", "test", "dashboard")
"""Where a row came from. Never a user name: CLAUDE.md's outbound-identity rule applies to
anything that could leave this process, and local disk is not exempt from the discipline.
``"dashboard"`` (LLM-CONSOLE Feature 7b, 14 Nov 2026) is the dashboard's own Sell button --
the SAME write this module already provided for ``"cli"``, never a second, divergent path."""

_COLUMNS = (
    "occ_symbol", "requested_at", "reason", "status", "applied_at",
    "applied_price", "fill_id", "source",
)


class AlreadyPending(Exception):
    """A manual-close request for this ``occ_symbol`` is already pending. The message says so."""


@dataclass(frozen=True, slots=True)
class ManualCloseRequest:
    """One ``manual_close_request`` row, as stored. Text fields stay text."""

    occ_symbol: str
    requested_at: str
    status: str
    source: str = "cli"
    reason: str | None = None
    applied_at: str | None = None
    applied_price: float | None = None
    fill_id: str | None = None
    id: int | None = None

    @property
    def instant(self) -> dt.datetime | None:
        """``requested_at`` as an aware instant, or ``None`` if it is not one."""
        try:
            parsed = dt.datetime.fromisoformat(str(self.requested_at))
        except (TypeError, ValueError):
            return None
        return parsed if parsed.tzinfo is not None else None


def table_present(conn: sqlite3.Connection) -> bool:
    """Does this ledger have a ``manual_close_request`` table? Asked, never assumed."""
    with write_lock():
        row = conn.execute(
            "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'manual_close_request'"
        ).fetchone()
    return row is not None


def _row_to_request(r: Sequence) -> ManualCloseRequest:
    return ManualCloseRequest(
        id=r[0], occ_symbol=r[1], requested_at=r[2], reason=r[3], status=r[4],
        applied_at=r[5], applied_price=r[6], fill_id=r[7], source=r[8])


def load_requests(conn: sqlite3.Connection, *, status: str | None = None,
                  strict: bool = False) -> list[ManualCloseRequest]:
    """Every recorded manual-close request, newest first, optionally filtered by ``status``.

    ``strict`` re-raises a failed read instead of answering ``[]``. A caller that DECIDES
    something from the answer (the per-cycle pickup) asks strictly: ``[]`` must mean "no
    requests", never "the table could not be read".
    """
    try:
        with write_lock():
            if not table_present(conn):
                if strict:
                    raise sqlite3.OperationalError("no such table: manual_close_request")
                return []
            sql = ("SELECT id, occ_symbol, requested_at, reason, status, applied_at, "
                  "applied_price, fill_id, source FROM manual_close_request")
            params: tuple = ()
            if status is not None:
                sql += " WHERE status = ?"
                params = (status,)
            sql += " ORDER BY id DESC"
            rows = conn.execute(sql, params).fetchall()
    except sqlite3.Error:
        if strict:
            raise
        log.warning("could not read manual-close requests", exc_info=True)
        return []
    return [_row_to_request(r) for r in rows]


def pending_by_symbol(conn: sqlite3.Connection, *,
                      strict: bool = True) -> dict[str, ManualCloseRequest]:
    """``{occ_symbol: request}`` for every ``pending`` row.

    The unique partial index on ``(occ_symbol) WHERE status='pending'`` means this dict has at
    most one row per symbol by construction; a duplicate here would mean the index itself did
    not hold, which this function does not attempt to repair.
    """
    return {r.occ_symbol: r for r in load_requests(conn, status="pending", strict=strict)}


def insert_request(conn: sqlite3.Connection, *, occ_symbol: str, requested_at: dt.datetime,
                   reason: str | None = None, source: str = "cli") -> ManualCloseRequest:
    """Write one ``pending`` request. Refuses a second pending request for the same contract.

    Caller owns the transaction (``BEGIN``/``COMMIT``), matching ``tbot.capital``'s own
    convention: the operator command validates against the live book and inserts inside one
    ``BEGIN IMMEDIATE`` so two commands at once cannot both pass the same check. Raises
    :class:`AlreadyPending` rather than silently replacing an existing row -- a second request
    while the first has not resolved most likely means the first has not been picked up yet, and
    overwriting it would lose the operator's own first reason and timestamp.
    """
    if requested_at.tzinfo is None:
        raise ValueError("requested_at must be timezone-aware")
    if source not in SOURCES:
        raise ValueError(f"unknown source {source!r}")
    existing = pending_by_symbol(conn, strict=True)
    if occ_symbol in existing:
        prior = existing[occ_symbol]
        raise AlreadyPending(
            f"a manual-close request for {occ_symbol} is already pending (requested "
            f"{prior.requested_at}); nothing written. Use --list to see it, or wait for it "
            f"to resolve.")
    row = ManualCloseRequest(
        occ_symbol=occ_symbol, requested_at=requested_at.astimezone(dt.UTC).isoformat(),
        reason=reason, status="pending", source=source)
    cur = conn.execute(
        f"INSERT INTO manual_close_request ({', '.join(_COLUMNS)}) "
        f"VALUES ({', '.join('?' for _ in _COLUMNS)})",
        [getattr(row, c) for c in _COLUMNS])
    return replace(row, id=cur.lastrowid)


def mark_applied(conn: sqlite3.Connection, *, request_id: int, applied_at: dt.datetime,
                 applied_price: float | None, fill_id: str | None) -> bool:
    """Resolve one ``pending`` row as ``applied``. Returns whether a row was actually changed.

    ``applied_price``/``fill_id`` are ``None`` when no matching fill/post-mortem record was
    found this cycle -- unknown is not zero, and a ``NULL`` here is the honest answer rather
    than an invented one. Idempotent: resolving an already-resolved row changes nothing (the
    ``WHERE status='pending'`` guard), so a retried cycle cannot flip a row back.
    """
    if applied_at.tzinfo is None:
        raise ValueError("applied_at must be timezone-aware")
    cur = conn.execute(
        "UPDATE manual_close_request SET status='applied', applied_at=?, applied_price=?, "
        "fill_id=? WHERE id=? AND status='pending'",
        (applied_at.astimezone(dt.UTC).isoformat(), applied_price, fill_id, request_id))
    return cur.rowcount > 0


def mark_expired(conn: sqlite3.Connection, *, request_id: int, expired_at: dt.datetime) -> bool:
    """Resolve one ``pending`` row as ``expired``: no resolution was recorded for it and none will be.

    Returns whether a row was actually changed. ``expired_at`` is stored in ``applied_at`` (the column
    that says when the row was resolved); ``applied_price`` and ``fill_id`` stay ``NULL`` (unknown is
    not zero: a lot that WAS sold for the request has its sale in the ledger's fills, and the request
    was simply never resolved). Idempotent and one-way, like :func:`mark_applied`: only a ``pending``
    row changes, so a resolved row can never be flipped. Caller owns the transaction.

    N16 slice 2a (20 Nov 2026). The status ``expired`` existed from the first schema and nothing wrote
    it. A row left ``pending`` for a lot that is gone would be handed to the engine the day the same
    contract is bought again, and the new lot would be sold for a request made about an older one
    (``Application._apply_manual_close_requests`` is the caller and says which rows).
    """
    if expired_at.tzinfo is None:
        raise ValueError("expired_at must be timezone-aware")
    cur = conn.execute(
        "UPDATE manual_close_request SET status='expired', applied_at=? "
        "WHERE id=? AND status='pending'",
        (expired_at.astimezone(dt.UTC).isoformat(), request_id))
    return cur.rowcount > 0


def find_closing_fill(conn: sqlite3.Connection, *, occ_symbol: str,
                      since: dt.datetime) -> tuple[float, str] | None:
    """The most recent SELL fill of ``occ_symbol`` at or after ``since``, or ``None``.

    Read directly from the ``fill``/``option_contract`` tables -- the same ones
    :func:`tbot.storage.trades.load_fills` reads -- never the engine's in-memory book,
    so this answers from the durable record a restart would also see. A sell books a
    negative ``qty`` (``tbot.risk.portfolio.Portfolio.apply_order``'s own convention).
    ``None`` when nothing matches: the exit may not have filled yet this cycle, or it
    closed by some route that left no fill row -- either way, unknown is not zero, and
    the caller leaves ``applied_price``/``fill_id`` NULL rather than guess.
    """
    if since.tzinfo is None:
        raise ValueError("since must be timezone-aware")
    try:
        with write_lock():
            rows = conn.execute(
                """SELECT f.fill_id, f.price, f.filled_at FROM fill f
                     JOIN option_contract c ON c.contract_id = f.contract_id
                    WHERE c.occ_symbol = ? AND f.qty < 0
                 ORDER BY f.fill_id DESC""",
                (occ_symbol,)).fetchall()
    except sqlite3.Error:
        log.warning("could not read fills for %s while resolving a manual close",
                    occ_symbol, exc_info=True)
        return None
    for fill_id, price, filled_at in rows:
        try:
            when = dt.datetime.fromisoformat(str(filled_at))
        except (TypeError, ValueError):
            continue
        if when.tzinfo is None:
            continue
        if when >= since:
            return float(price), str(fill_id)
    return None


