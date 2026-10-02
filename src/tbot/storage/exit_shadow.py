"""Owner for the ``exit_shadow`` table (DESIGN-exits-v2.md §3.5, EX-D N2).

The table itself was created by G-D (``schema.sql``, ``exit_shadow``) and its
shape is guarded by ``tests/test_exit_shadow_schema.py``. Nothing wrote to it
and nothing read it back: the trend exit rule that will decide *when* to write
a shadow verdict, and the settle path that will decide *when* one resolves,
are both G-C's (DESIGN-exits-v2-prereqs-2026-09-24.md, "EXV-2"). This module
is the part CLAUDE.md calls a component that must not stay "built, tested and
never called" a day longer than it has to: three primitives, each idempotent
and each never-raising the way every other writer in this package is, so that
when G-C wires the trend rule to them there is one correct place to call.

**EA-2 gives them a caller.** ``Engine._exit_arms_step`` (switched off by default,
``exit_arms_enabled``) writes one row per ``(lot, arm)`` through
:func:`record_exit_shadow_verdict`, prices it at the next observation's bid through
:func:`price_exit_shadow_verdict` and resolves it when the lot closes through
:func:`resolve_exit_shadow_verdict`; ``tests/test_exit_shadow_had_no_writer.py`` holds
the wiring test the paragraph below demanded. For the exit arms the row's key is
``(venue, occ_symbol, opened_at = the lot's fill time, rule = the arm, bar_ts =
the lot's fill time again)``: a constant ``bar_ts`` per lot is what makes the table's
own UNIQUE write-once per ``(lot, rule)``. A naive writer that put each cycle's
clock in ``bar_ts`` would write a row a cycle for as long as an arm stayed true
(about 60 rows a lot). ``avg_cost`` is the LOT's price, never the position's
blended one, and ``bid_at_signal`` is the firing observation's own bid (S0) beside
``would_exit_price`` (S1, the next observation's bid).

*The history of this module, before EA-2:* nothing called these yet.
``record_exit_shadow_verdict``,
``resolve_exit_shadow_verdict`` and ``count_resolved_exit_shadows`` have no
caller anywhere in ``src`` as of this module's introduction -- G-C is what
gives them one, wiring the trend exit's ``should_exit(trend=...)`` verdict to
the write and the settle path's close to the resolve. G-C must extend
``test_exit_shadow_had_no_writer`` (which currently proves these functions
work in isolation) into a wiring test showing an actual caller exists, the
same discipline ``test_every_endpoint_the_api_serves_has_a_reader_in_the_page``
already applies elsewhere in this repository: a component with passing tests
and zero callers is not a feature.

**The natural key is the table's own UNIQUE constraint**:
``(venue, occ_symbol, opened_at, rule, bar_ts)`` -- see schema.sql's comment on
``exit_shadow`` for why venue and the rule's variant are both in it rather than
decoration. ``record_exit_shadow_verdict`` is idempotent on exactly that key,
``ON CONFLICT DO NOTHING``, the same contract ``order_events`` and
``trades.record_protective_event`` already use: a cycle that re-evaluates the
same closed bar for a lot that has not yet resolved writes nothing a second
time, and the first observation is never overwritten by a retry.

**Resolution is idempotent too, on the same key, guarded by ``resolved = 0``.**
A shadow verdict is graded exactly once, when the real position actually
closes (DESIGN-exits-v2.md §3.5: "The row resolves when the position closes,
with the shadow P&L priced at the next observation's bid") -- a retried settle
path finds the row already resolved and changes nothing, rather than
overwriting a graded outcome with whatever the retry recomputed.
"""

from __future__ import annotations

import datetime as dt
import logging
import sqlite3
from dataclasses import dataclass

from tbot.storage.db import utcnow_iso, write_lock

log = logging.getLogger(__name__)

__all__ = [
    "INELIGIBLE_RESTART_REASON",
    "ExitShadowRow",
    "count_resolved_exit_shadows",
    "load_exit_shadow",
    "price_exit_shadow_verdict",
    "record_exit_shadow_ineligible",
    "record_exit_shadow_verdict",
    "resolve_exit_shadow_verdict",
]

INELIGIBLE_RESTART_REASON = "ineligible_restart"
"""``exit_reason`` of a row that records NOT a verdict but a lot an arm could not
grade: the lot was opened before this process started, so no high-water mark of
this process's own exists for it. Written already resolved (``resolved = 1``) so
the resolve path, which acts only on ``resolved = 0``, can never overwrite it, and
excluded from :func:`count_resolved_exit_shadows`: it is a statement that nothing
was measured, and counting it toward a sample floor would be the opposite. Equals
``tbot.risk.exit_arms.INELIGIBLE_RESTART`` (pinned by test; this module does not
import the risk layer)."""


def _iso(value: dt.datetime, *, label: str) -> str:
    if value.tzinfo is None:
        raise ValueError(f"{label} must be timezone-aware, got {value!r}")
    return value.isoformat()


def record_exit_shadow_verdict(conn: sqlite3.Connection, *, venue: str,
                               occ_symbol: str, opened_at: dt.datetime,
                               rule: str, bar_ts: dt.datetime,
                               signal_at: dt.datetime, avg_cost: float,
                               qty: int,
                               bid_at_signal: float | None = None) -> bool:
    """Write one would-fire verdict. Idempotent; never raises.

    ``bid_at_signal`` is the firing observation's own bid (the exit arms' S0);
    ``None`` -- never ``0`` -- when there is none or the caller predates the
    column (the trend rule). The verdict's price is ``would_exit_price``, set
    later from the NEXT observation.

    ``False`` (logged, not raised -- a cycle never raises) when any of
    ``opened_at``, ``bar_ts`` or ``signal_at`` is naive: a naive datetime is an
    error, not a default-to-UTC, and guessing a zone here is exactly how the
    natural key -- which is spelled from ``opened_at`` and ``bar_ts`` -- would
    silently name a second, wrong generation of the same observation on the
    next run once the guess and the real zone disagree.

    ``True`` whether this call inserted the row or found it already there:
    from the caller's point of view -- the trend rule re-evaluating a closed
    bar it may have already seen this cycle or on a retried cycle -- both are
    "recorded", and the ``ON CONFLICT DO NOTHING`` on the table's own
    ``UNIQUE (venue, occ_symbol, opened_at, rule, bar_ts)`` is what makes the
    second call a no-op rather than a duplicate.
    """
    try:
        opened_iso = _iso(opened_at, label="opened_at")
        bar_iso = _iso(bar_ts, label="bar_ts")
        signal_iso = _iso(signal_at, label="signal_at")
    except ValueError as exc:
        log.warning("exit shadow verdict for %s not recorded: %s",
                    occ_symbol, exc)
        return False
    now = utcnow_iso()
    try:
        with write_lock():
            conn.execute(
                """INSERT INTO exit_shadow
                     (venue, occ_symbol, opened_at, rule, bar_ts, signal_at,
                      avg_cost, qty, bid_at_signal, resolved, recorded_at)
                   VALUES (?,?,?,?,?,?,?,?,?,0,?)
                   ON CONFLICT(venue, occ_symbol, opened_at, rule, bar_ts)
                   DO NOTHING""",
                (venue, occ_symbol, opened_iso, rule, bar_iso, signal_iso,
                 avg_cost, int(qty), bid_at_signal, now),
            )
        return True
    except sqlite3.Error as exc:
        log.warning("exit shadow verdict for %s/%s not recorded: %s",
                    occ_symbol, rule, exc)
        return False


def record_exit_shadow_ineligible(conn: sqlite3.Connection, *, venue: str,
                                  occ_symbol: str, opened_at: dt.datetime,
                                  rule: str, recorded_for: dt.datetime,
                                  avg_cost: float, qty: int) -> bool:
    """Record that ``rule`` could not grade this lot (opened before the process
    started). Idempotent on the lot's key, never raises.

    Written already resolved with ``exit_reason`` :data:`INELIGIBLE_RESTART_REASON`,
    under the same key a verdict for the lot would use, so a lot that already has
    a real verdict keeps it (``DO NOTHING``) and a marker can never be turned
    into one. Carries no price and no P&L: it says nothing was measured.
    """
    try:
        opened_iso = _iso(opened_at, label="opened_at")
        stamp_iso = _iso(recorded_for, label="recorded_for")
    except ValueError as exc:
        log.warning("exit shadow marker for %s not recorded: %s", occ_symbol, exc)
        return False
    try:
        with write_lock():
            conn.execute(
                """INSERT INTO exit_shadow
                     (venue, occ_symbol, opened_at, rule, bar_ts, signal_at,
                      avg_cost, qty, resolved, resolved_at, exit_reason,
                      recorded_at)
                   VALUES (?,?,?,?,?,?,?,?,1,?,?,?)
                   ON CONFLICT(venue, occ_symbol, opened_at, rule, bar_ts)
                   DO NOTHING""",
                (venue, occ_symbol, opened_iso, rule, opened_iso, stamp_iso,
                 avg_cost, int(qty), stamp_iso, INELIGIBLE_RESTART_REASON,
                 utcnow_iso()),
            )
        return True
    except sqlite3.Error as exc:
        log.warning("exit shadow marker for %s/%s not recorded: %s",
                    occ_symbol, rule, exc)
        return False


def price_exit_shadow_verdict(conn: sqlite3.Connection, *, venue: str,
                              occ_symbol: str, opened_at: dt.datetime,
                              rule: str, bar_ts: dt.datetime,
                              would_exit_at: dt.datetime,
                              would_exit_price: float) -> bool:
    """Set the verdict's price from the NEXT observation, once. Never raises.

    ``False`` (logged, not raised) on a naive timestamp, on a key with no
    unresolved row, or on a row that is already priced: the guard
    ``would_exit_price IS NULL`` is part of the ``WHERE``, so the first price
    stands and a retry (or a restarted process that re-fired the same arm) can
    never move it. The price is written the moment it is known rather than held
    in memory until the lot closes, so a restart in between cannot lose it.
    """
    try:
        opened_iso = _iso(opened_at, label="opened_at")
        bar_iso = _iso(bar_ts, label="bar_ts")
        at_iso = _iso(would_exit_at, label="would_exit_at")
    except ValueError as exc:
        log.warning("exit shadow verdict for %s/%s not priced: %s",
                    occ_symbol, rule, exc)
        return False
    try:
        with write_lock():
            cur = conn.execute(
                """UPDATE exit_shadow
                     SET would_exit_at = ?, would_exit_price = ?
                   WHERE venue = ? AND occ_symbol = ? AND opened_at = ?
                     AND rule = ? AND bar_ts = ? AND resolved = 0
                     AND would_exit_price IS NULL""",
                (at_iso, would_exit_price, venue, occ_symbol, opened_iso, rule,
                 bar_iso),
            )
        return cur.rowcount > 0
    except sqlite3.Error as exc:
        log.warning("exit shadow verdict for %s/%s not priced: %s",
                    occ_symbol, rule, exc)
        return False


def resolve_exit_shadow_verdict(conn: sqlite3.Connection, *, venue: str,
                                occ_symbol: str, opened_at: dt.datetime,
                                rule: str, bar_ts: dt.datetime,
                                resolved_at: dt.datetime, exit_reason: str,
                                would_exit_at: dt.datetime | None = None,
                                would_exit_price: float | None = None,
                                pnl_dollars: float | None = None,
                                pnl_pct: float | None = None) -> bool:
    """Grade one shadow verdict once the real position has actually closed.

    Matched on the same natural key the row was written under. ``False``
    (logged, never raised) when:

    * ``opened_at``, ``bar_ts``, ``resolved_at`` or a supplied ``would_exit_at``
      is naive -- the same "never guess a zone" contract as the write side;
    * no row exists for that key (the trend rule never fired this bar, or the
      caller has the wrong key) -- reported rather than silently creating one,
      since a resolve is a grade on an observation that must already exist;
    * the row is already resolved -- ``resolved = 0`` is part of the ``WHERE``,
      so a retried settle path (a restart mid-write, a re-run of the same
      close) can never overwrite a graded outcome with a second, possibly
      different, computation. This is the same "restarts and retries cannot
      duplicate" guarantee CLAUDE.md asks of every write, read the other way:
      here duplication would mean *overwriting* the one row that exists,
      because the table's own idempotency already stopped a second row from
      ever being created.

    ``would_exit_price`` is priced at the next observation after the firing
    bar, never the firing bar's own close (DESIGN-exits-v2.md §3.5), which is
    why it travels with the resolution rather than the write: the shadow rule
    "would have" gotten this price, but that fact is only known once graded.
    A price already set by :func:`price_exit_shadow_verdict` is kept when the
    caller passes ``None`` here (``COALESCE``): a resolve that does not know the
    price must not erase one that was measured.
    """
    try:
        opened_iso = _iso(opened_at, label="opened_at")
        bar_iso = _iso(bar_ts, label="bar_ts")
        resolved_iso = _iso(resolved_at, label="resolved_at")
        would_exit_iso = (
            _iso(would_exit_at, label="would_exit_at")
            if would_exit_at is not None else None)
    except ValueError as exc:
        log.warning("exit shadow verdict for %s/%s not resolved: %s",
                    occ_symbol, rule, exc)
        return False
    try:
        with write_lock():
            cur = conn.execute(
                """UPDATE exit_shadow
                     SET resolved = 1, resolved_at = ?, exit_reason = ?,
                         would_exit_at = COALESCE(?, would_exit_at),
                         would_exit_price = COALESCE(?, would_exit_price),
                         pnl_dollars = ?, pnl_pct = ?
                   WHERE venue = ? AND occ_symbol = ? AND opened_at = ?
                     AND rule = ? AND bar_ts = ? AND resolved = 0""",
                (resolved_iso, exit_reason, would_exit_iso, would_exit_price,
                 pnl_dollars, pnl_pct,
                 venue, occ_symbol, opened_iso, rule, bar_iso),
            )
        if cur.rowcount == 0:
            log.info("exit shadow verdict %s/%s/%s/%s not resolved: no "
                     "unresolved row under that key", venue, occ_symbol, rule,
                     bar_iso)
            return False
        return True
    except sqlite3.Error as exc:
        log.warning("exit shadow verdict for %s/%s not resolved: %s",
                    occ_symbol, rule, exc)
        return False


def count_resolved_exit_shadows(conn: sqlite3.Connection, *,
                                rule: str | None = None) -> int | None:
    """How many shadow verdicts have resolved -- the ``act`` gate's own count.

    ``None`` on a read failure, never ``0``: DESIGN-exits-v2.md §3.5 has
    ``act`` refuse to arm below 30 resolved rows, and ``0`` is indistinguishable
    from "no shadow rows have resolved yet" while ``None`` is not -- unknown is
    not zero, and a caller that cannot tell "0 observed" from "could not ask"
    must not arm on either, but only the second is a plumbing fact rather than
    a measurement of the record.

    ``rule=None`` counts every resolved row, whatever rule fired it; passed, it
    narrows to one rule's own resolved count, since the sample floor is a
    property of the population a caller is about to act on, not of the table
    as a whole.
    """
    try:
        with write_lock():
            if rule is None:
                row = conn.execute(
                    "SELECT COUNT(*) FROM exit_shadow WHERE resolved = 1 "
                    "AND COALESCE(exit_reason, '') <> ?",
                    (INELIGIBLE_RESTART_REASON,)
                ).fetchone()
            else:
                row = conn.execute(
                    "SELECT COUNT(*) FROM exit_shadow "
                    "WHERE resolved = 1 AND rule = ? "
                    "AND COALESCE(exit_reason, '') <> ?",
                    (rule, INELIGIBLE_RESTART_REASON)
                ).fetchone()
    except sqlite3.Error as exc:
        log.warning("could not count resolved exit shadow rows: %s", exc)
        return None
    return int(row[0])


@dataclass(frozen=True, slots=True)
class ExitShadowRow:
    """One recorded shadow verdict, read back from disk. Test-facing."""

    id: int
    venue: str
    occ_symbol: str
    opened_at: str
    rule: str
    bar_ts: str
    signal_at: str
    avg_cost: float
    qty: int
    would_exit_at: str | None
    would_exit_price: float | None
    resolved: bool
    resolved_at: str | None
    exit_reason: str | None
    pnl_dollars: float | None
    pnl_pct: float | None
    recorded_at: str
    bid_at_signal: float | None = None


def load_exit_shadow(conn: sqlite3.Connection, *,
                     occ_symbol: str | None = None) -> list[ExitShadowRow]:
    """Every recorded shadow verdict, oldest first. A read, for tests and the
    dashboard read the schema itself already promises (§7: read-only).

    Not used by :func:`record_exit_shadow_verdict` or
    :func:`resolve_exit_shadow_verdict`, which act on the natural key
    directly; this exists so a caller does not have to hand-write SQL against
    a table this module owns.
    """
    sql = "SELECT * FROM exit_shadow"
    params: tuple = ()
    if occ_symbol is not None:
        sql += " WHERE occ_symbol = ?"
        params = (occ_symbol,)
    sql += " ORDER BY id ASC"
    with write_lock():
        rows = conn.execute(sql, params).fetchall()
    return [
        ExitShadowRow(
            id=int(r["id"]), venue=r["venue"], occ_symbol=r["occ_symbol"],
            opened_at=r["opened_at"], rule=r["rule"], bar_ts=r["bar_ts"],
            signal_at=r["signal_at"], avg_cost=float(r["avg_cost"]),
            qty=int(r["qty"]), would_exit_at=r["would_exit_at"],
            would_exit_price=r["would_exit_price"],
            resolved=bool(r["resolved"]), resolved_at=r["resolved_at"],
            exit_reason=r["exit_reason"], pnl_dollars=r["pnl_dollars"],
            pnl_pct=r["pnl_pct"], recorded_at=r["recorded_at"],
            bid_at_signal=r["bid_at_signal"])
        for r in rows
    ]
