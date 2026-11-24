"""Writing the market-structure history that nothing was writing.

``chain_summary``, ``gex_levels`` and ``flow_interval`` have been in
``schema.sql`` since the first commit with **no writer anywhere in the
repository**. The consequence is not a cosmetic gap: without this history there
is no way to ever ask whether gamma exposure or options flow predicted anything,
because there is nothing to ask the question of. The bot could display gamma
every cycle for a year and still know nothing about it.

This is the same failure the repository already has a rule for — a component
built, tested and never called is not a feature — applied to storage.

Every write is idempotent on a natural key. That key used to be the snapshot
timestamp, and it stopped being deterministic the moment `nasdaq_chain`
correctly gave up dating the option book by the underlying's clock: with no
publisher stamp to use, `snapshot_ts` became `now()` at microsecond precision,
which no restart and no retry can reproduce. The guarantee was gone rather than
merely unexercised, and the live ledger shows it -- 22 pairs of `chain_summary`
rows written inside one 60-second cycle, measured 2026-09-10.

`snapshot_key` is what replaces it: the publisher's own stamp where there is
one, the cycle the fetch landed in where there is not, and the source in both.
"""

from __future__ import annotations

import datetime as dt
import logging
import sqlite3
import statistics as st

from tbot.compute.gex import compute_gex, gamma_profile, walls_for_expiry, zero_gamma_level
from tbot.data.chain import ChainSnapshot
from tbot.storage.db import chain_snapshot_key, utcnow_iso, write_lock

log = logging.getLogger(__name__)

__all__ = ["record_snapshot", "snapshot_key"]
"""One entry point, deliberately.

``record_chain_summary`` and ``record_gex`` were exported separately and, once
the pair became one transaction, nothing called either. A per-table writer is
also the shape that made the orphan possible, so it is gone rather than left
available: the two rows are one fact and there is one way to write them.
"""


def atm_iv(snap: ChainSnapshot, near: float = 0.02) -> float | None:
    """Median implied volatility at the money, or ``None``.

    Public since 24 Nov 2026 (LONG-TERM-ENTRY-RECORD): the entry record of a ``long_term`` buy ranks THIS value, the
    recorder's own, against earlier sessions, so the rank compares like with like. The body is unchanged.

    The median rather than the mean, so a single stale wing quote cannot move
    the recorded value. ``None`` rather than zero when nothing qualifies.
    """
    ivs = [
        q.iv for q in snap.quotable()
        if q.is_standard and q.iv and q.iv > 0 and snap.spot
        and abs(q.strike - snap.spot) / snap.spot <= near
    ]
    return st.median(ivs) if ivs else None


# Every column the upsert can change is refreshed, `source` and the provenance
# of the age included. Refreshing the numbers while leaving the label was how
# one row came to hold Nasdaq's spot under `source='cboe_delayed'` — two feeds
# blended inside one snapshot, which is the one thing a snapshot promises never
# to be, and disagreements of 3x on the same day's volume are what that rule
# was written for.
_CHAIN_SUMMARY_SQL = """INSERT INTO chain_summary
     (snapshot_key, snapshot_ts, source, spot, contracts_seen, contracts_usable,
      atm_iv, put_call_oi_ratio, data_age_s, age_is_measured, assumed_delay_s,
      recorded_at, session_phase, book_scope)
   VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)
   ON CONFLICT(snapshot_key) DO UPDATE SET
     snapshot_ts=excluded.snapshot_ts,
     source=excluded.source, spot=excluded.spot,
     contracts_seen=excluded.contracts_seen,
     contracts_usable=excluded.contracts_usable,
     atm_iv=excluded.atm_iv, put_call_oi_ratio=excluded.put_call_oi_ratio,
     data_age_s=excluded.data_age_s,
     age_is_measured=excluded.age_is_measured,
     assumed_delay_s=excluded.assumed_delay_s,
     recorded_at=excluded.recorded_at,
     session_phase=excluded.session_phase, book_scope=excluded.book_scope"""

_GEX_SQL = """INSERT INTO gex_levels
     (snapshot_key, snapshot_ts, total_gex, call_gex, put_gex, zero_gamma_level,
      call_wall, put_wall, source, oi_asof, recorded_at, session_phase, book_scope)
   VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)
   ON CONFLICT(snapshot_key) DO UPDATE SET
     snapshot_ts=excluded.snapshot_ts,
     total_gex=excluded.total_gex, call_gex=excluded.call_gex,
     put_gex=excluded.put_gex, zero_gamma_level=excluded.zero_gamma_level,
     call_wall=excluded.call_wall, put_wall=excluded.put_wall,
     source=excluded.source, oi_asof=excluded.oi_asof,
     recorded_at=excluded.recorded_at,
     session_phase=excluded.session_phase, book_scope=excluded.book_scope"""


def snapshot_key(snap: ChainSnapshot, *, cycle_s: float | None = None) -> str:
    """The natural key of this snapshot: deterministic, and never `now()`.

    The whole question is whether the *publisher* dated the book, and the
    answer is in the snapshot itself rather than in a list of source names:
    `snapshot_ts is ingest_ts` is what a parser writes when the payload carried
    no time of its own. `nasdaq_chain` and `yahoo_chain` do exactly that, on
    purpose and with a comment saying so; `parse_cboe` cannot, because its
    stamp is a header field parsed out of the file. A source that starts or
    stops dating its book therefore changes branch by itself, which a hard-coded
    list would not.

    Deliberately not `publisher_stamped`. That field answers a different
    question -- whether the stamp dates the *prices* -- and Cboe answers False
    to it while still publishing a perfectly good key: the header stamp is
    honest about when the file was written, which is all a key needs.

    `cycle_s` defaults to the cadence the loop declared at start-up. It is an
    argument rather than a constant because `cycle_seconds` is a row the
    operator can tune, with a range of (5, 3_600): a bucket frozen wider than
    the cycle discards the extra cycles in silence, and at the configured
    minimum that is eleven snapshots in twelve.
    """
    return chain_snapshot_key(
        snap.source, snap.snapshot_ts,
        source_stamped=snap.snapshot_ts != snap.ingest_ts, cycle_s=cycle_s)


def _chain_summary_row(snap: ChainSnapshot, cycle_s: float | None) -> tuple:
    """One row per snapshot. Raw per-contract rows belong in Parquet, not here.

    Measured: a full chain every minute is 221 MB a day, which fills the
    Postgres free tier in under two days. A summary row is a few hundred bytes.
    """
    # Only open interest the source published. Nasdaq prints `--` on about 29%
    # of rows and the parser substitutes 0.0 with `open_interest_known=False`
    # beside it; summing the stand-in stored a ratio of 0.0 for a book whose
    # every put was unpublished, byte-identical to one where the exchange
    # printed zero. A side with no published row is unknown, so the ratio is
    # NULL -- the same answer the call side already gave. A published zero
    # still counts: that one is a measurement.
    calls = [q.open_interest for q in snap.quotes
             if q.right == "C" and q.open_interest_known]
    puts = [q.open_interest for q in snap.quotes
            if q.right == "P" and q.open_interest_known]
    call_oi, put_oi = sum(calls), sum(puts)
    # How the age was arrived at, recorded beside the age. Every chain source
    # here stamps `publisher_stamped=False` at least sometimes — Cboe and Yahoo
    # always, Nasdaq whenever the payload carries no `lastTrade` — so the age is
    # routinely an assumed 900 or 1800 seconds rather than a measurement. All
    # 3,057 rows of the live history read as measured freshness, and a study of
    # how staleness affected fills would have been drawn from a constant nobody
    # observed. The assumed delay is NULL when the age *was* measured: an
    # assumption that was not made is not an assumption of zero.
    return (snapshot_key(snap, cycle_s=cycle_s), snap.snapshot_ts.isoformat(),
            snap.source,
            snap.spot,
            len(snap.quotes), len(snap.quotable()), atm_iv(snap),
            (put_oi / call_oi) if puts and call_oi else None,
            int(snap.data_age_s), int(snap.age_is_measured),
            None if snap.age_is_measured else float(snap.assumed_delay_s),
            utcnow_iso(),
            # DATA-2 (v23, record only): which part of the day the bot received the book, and how much
            # of what its producer selected the book holds. NULL = unknown (a source that never says,
            # a calendar that could not answer): never 'session', never 'full'.
            getattr(snap, "session_phase", None), getattr(snap, "book_scope", None))


def _gex_row(snap: ChainSnapshot, asof: dt.date,
             cycle_s: float | None) -> tuple:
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
    # `now=snap.snapshot_ts`, not the whole-calendar-day fallback: time to
    # expiry is continuous, never whole days (CLAUDE.md 1). Without a clock
    # `gamma_profile` reports one flip for the entire session, so the stored
    # history read $343.77 at the open and the same figure at 15:55 ET on a
    # book that actually drifted 76 cents. `read_gamma_regime` -- the read the
    # trading loop consumes -- already supplies this; the history writer did
    # not, so every recorded `gex_levels.zero_gamma_level` was up to six hours
    # stale by the close. See `test_gex_history_flip_used_whole_calendar_days`.
    flip = zero_gamma_level(gamma_profile(snap, asof, now=snap.snapshot_ts))
    # The source travels with the gamma reading. Nasdaq publishes no greeks and
    # this repository solves them from the quoted mid; Cboe publishes the
    # vendor's. Both were landing in one column with no way to tell a modelled
    # number from a recorded one — 3,059 live rows of blended tiers — and the
    # join back to `chain_summary` cannot recover it, because that row is
    # overwritten by whichever feed last carried the timestamp.
    # The vintage of the open interest these dollars are computed from, from
    # the same `GexResult` the API serves it off, so the stored row and the
    # panel can never disagree. `None` when the exchange calendar could not
    # answer: unknown is not a date, and a column that guessed would be worse
    # than one that admits it. Open interest is T-1 by OPRA's design -- this
    # records WHICH session, not a claim that it is current.
    return (snapshot_key(snap, cycle_s=cycle_s), snap.snapshot_ts.isoformat(),
            g.total, g.call_total, g.put_total,
            flip, front.call_wall if front else None,
            front.put_wall if front else None, snap.source,
            g.oi_asof.isoformat() if g.oi_asof else None, utcnow_iso(),
            getattr(snap, "session_phase", None), getattr(snap, "book_scope", None))


def record_snapshot(conn: sqlite3.Connection, snap: ChainSnapshot,
                    asof: dt.date, *, cycle_s: float | None = None) -> bool:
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
        summary = _chain_summary_row(snap, cycle_s)
        gex = _gex_row(snap, asof, cycle_s)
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
