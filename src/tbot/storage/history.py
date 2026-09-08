"""Writing the market-structure history that nothing was writing.

``chain_summary``, ``gex_levels`` and ``flow_interval`` have been in
``schema.sql`` since the first commit with **no writer anywhere in the
repository**. The consequence is not a cosmetic gap: without this history there
is no way to ever ask whether gamma exposure or options flow predicted anything,
because there is nothing to ask the question of. The bot could display gamma
every cycle for a year and still know nothing about it.

This is the same failure the repository already has a rule for — a component
built, tested and never called is not a feature — applied to storage.

Every write is idempotent on a natural key, which here is the snapshot
timestamp. A restart mid-cycle, or a retried tick, cannot create a second row
for the same observation and quietly double-weight it in a later study.
"""

from __future__ import annotations

import datetime as dt
import logging
import sqlite3
import statistics as st

from tbot.compute.gex import compute_gex, gamma_profile, walls_for_expiry, zero_gamma_level
from tbot.data.chain import ChainSnapshot
from tbot.storage.db import utcnow_iso, write_lock

log = logging.getLogger(__name__)

__all__ = ["record_snapshot"]
"""One entry point, deliberately.

``record_chain_summary`` and ``record_gex`` were exported separately and, once
the pair became one transaction, nothing called either. A per-table writer is
also the shape that made the orphan possible, so it is gone rather than left
available: the two rows are one fact and there is one way to write them.
"""


def _atm_iv(snap: ChainSnapshot, near: float = 0.02) -> float | None:
    """Median implied volatility at the money, or ``None``.

    The median rather than the mean, so a single stale wing quote cannot move
    the recorded value. ``None`` rather than zero when nothing qualifies.
    """
    ivs = [
        q.iv for q in snap.quotable()
        if q.is_standard and q.iv and q.iv > 0 and snap.spot
        and abs(q.strike - snap.spot) / snap.spot <= near
    ]
    return st.median(ivs) if ivs else None


_CHAIN_SUMMARY_SQL = """INSERT INTO chain_summary
     (snapshot_ts, source, spot, contracts_seen, contracts_usable,
      atm_iv, put_call_oi_ratio, data_age_s, recorded_at)
   VALUES (?,?,?,?,?,?,?,?,?)
   ON CONFLICT(snapshot_ts) DO UPDATE SET
     spot=excluded.spot, contracts_usable=excluded.contracts_usable,
     atm_iv=excluded.atm_iv, data_age_s=excluded.data_age_s"""

_GEX_SQL = """INSERT INTO gex_levels
     (snapshot_ts, total_gex, call_gex, put_gex, zero_gamma_level,
      call_wall, put_wall, recorded_at)
   VALUES (?,?,?,?,?,?,?,?)
   ON CONFLICT(snapshot_ts) DO UPDATE SET
     total_gex=excluded.total_gex, call_gex=excluded.call_gex,
     put_gex=excluded.put_gex, zero_gamma_level=excluded.zero_gamma_level,
     call_wall=excluded.call_wall, put_wall=excluded.put_wall"""


def _chain_summary_row(snap: ChainSnapshot) -> tuple:
    """One row per snapshot. Raw per-contract rows belong in Parquet, not here.

    Measured: a full chain every minute is 221 MB a day, which fills the
    Postgres free tier in under two days. A summary row is a few hundred bytes.
    """
    call_oi = sum(q.open_interest for q in snap.quotes if q.right == "C")
    put_oi = sum(q.open_interest for q in snap.quotes if q.right == "P")
    return (snap.snapshot_ts.isoformat(), snap.source, snap.spot,
            len(snap.quotes), len(snap.quotable()), _atm_iv(snap),
            (put_oi / call_oi) if call_oi else None,
            int(snap.data_age_s or 0), utcnow_iso())


def _gex_row(snap: ChainSnapshot, asof: dt.date) -> tuple:
    """One gamma reading per snapshot.

    The walls stored are for the **front expiry**, not pooled across all of
    them. Measured 2026-09-04 at spot $353.25: pooled over 21 expiries the call
    wall and put wall were both $350, which carries no information, while the
    front expiry gave $360 and $350. Storing the pooled figure would fill the
    history with a number no study could use.
    """
    g = compute_gex(snap)
    expiries = sorted({q.expiry for q in snap.usable_for_gex()})
    front = walls_for_expiry(snap, expiries[0]) if expiries else None
    flip = zero_gamma_level(gamma_profile(snap, asof))
    return (snap.snapshot_ts.isoformat(), g.total, g.call_total, g.put_total,
            flip, front.call_wall if front else None,
            front.put_wall if front else None, utcnow_iso())


def record_snapshot(conn: sqlite3.Connection, snap: ChainSnapshot,
                    asof: dt.date) -> bool:
    """Record everything derivable from one snapshot, in one transaction.

    ``gex_levels`` has a FOREIGN KEY to ``chain_summary``, so the two rows are
    one fact, not two. Written in separate transactions -- the connection is in
    autocommit, so each statement was its own -- a failure between them left a
    summary row with no gamma reading, permanently. Nothing ever comes back to
    fill the gap, because the next cycle carries a new ``snapshot_ts``, and
    every later study joining the two tables silently drops that minute.

    Both rows are derived before the transaction opens, so a computation that
    fails cannot hold a write lock while it does, and so the same all-or-nothing
    rule covers it: a summary row whose gamma reading could not be computed is
    the same orphan, and is not written either.

    Never raises. A failure to record history must not stop a cycle trading, and
    a failure to trade must not stop history being recorded.
    """
    try:
        summary, gex = _chain_summary_row(snap), _gex_row(snap, asof)
    except Exception as exc:                          # never reaches the cycle
        log.warning("snapshot history not derivable: %s: %s",
                    type(exc).__name__, exc)
        return False

    try:
        with write_lock():
            conn.execute("BEGIN IMMEDIATE")
            try:
                conn.execute(_CHAIN_SUMMARY_SQL, summary)
                conn.execute(_GEX_SQL, gex)
                conn.execute("COMMIT")
            except Exception:
                if conn.in_transaction:
                    conn.execute("ROLLBACK")
                raise
        return True
    except Exception as exc:
        log.warning("snapshot history write failed, nothing committed: %s: %s",
                    type(exc).__name__, exc)
        return False
