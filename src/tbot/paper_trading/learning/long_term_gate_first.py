"""The writer and the reader of ``long_term_gate_first``: the gate-first picker's shadow record
(LONG-TERM-GATE-FIRST-SHADOW, wave 3, plan row 17). See
:mod:`tbot.paper_trading.risk.long_term_gate_first` for what the record is and is not.

**One row a cycle that had a live ``long_term`` pick**, keyed ``(cycle_at, live_occ)``, so a replay of the
same cycle is idempotent (CLAUDE.md section 6). ``cycle_at`` is the exact text ``long_term_prediction.cycle_at``
uses (the UTC ISO of the engine's aware clock, :func:`cycle_at_text`), so the two tables join. ``market_date``
is the Eastern date. A naive timestamp is an error, not a default-to-UTC.

**Record only.** This module writes its own table and nothing else, and no learner, nothing in the live desk
and no page reads the table: the reader of record is the end-of-day review (L3-6, a script), through
:func:`gate_first_rows`. ``tests/test_long_term_gate_first_cannot_reach_the_live_desk.py`` holds that.

**The table.** The DDL belongs to schema v24 (W3-SCHEMA, ``storage/schema.sql``); it is local to the data
folder and held from the shared Postgres. Until it merges, a writer on a ledger without the table raises
``sqlite3.OperationalError`` at the first write: the caller (``Application._record_shadow_loop``) catches it,
says so once and goes on. This module never creates the table.

Never raises into a cycle by itself: the caller wraps it. It does not commit unless asked to: the caller holds
``write_lock()`` and commits (:func:`record_gate_first` with ``commit=True`` is the one-call form).
"""
from __future__ import annotations

import datetime as dt
import json
import sqlite3

from tbot.paper_trading.risk.long_term_gate_first import WALK_END_VALUES, GateFirstLook

__all__ = ["cycle_at_text", "gate_first_rows", "record_gate_first"]


def cycle_at_text(cycle_at: dt.datetime) -> str:
    """The cycle's clock as ``long_term_prediction.cycle_at`` writes it: the UTC ISO text. Raises ``ValueError``
    on a naive datetime (a guessed zone is how sessions end up an hour wrong)."""
    if not isinstance(cycle_at, dt.datetime) or cycle_at.tzinfo is None:
        raise ValueError("a gate-first record's cycle time must be timezone-aware")
    return cycle_at.astimezone(dt.UTC).isoformat()


def record_gate_first(conn: sqlite3.Connection, look: GateFirstLook, *, now: dt.datetime,
                      commit: bool = True) -> None:
    """Upsert one cycle's record. Raises ``ValueError`` on a naive time or a ``walk_end`` that is not one of
    :data:`WALK_END_VALUES`, and lets ``sqlite3`` errors through for the caller to catch."""
    if look.walk_end not in WALK_END_VALUES:
        raise ValueError(f"walk_end {look.walk_end!r} is not one of {WALK_END_VALUES}")
    if not isinstance(now, dt.datetime) or now.tzinfo is None:
        raise ValueError("record_gate_first: now must be timezone-aware")
    conn.execute(
        """
        INSERT OR REPLACE INTO long_term_gate_first
            (cycle_at, market_date, direction, live_occ, live_allowed, live_refusing, n_ranked,
             n_examined, first_allowed_occ, first_allowed_rank, first_allowed_ask,
             first_allowed_quote_age_s, walk_end, first_allowed_book_tier, first_allowed_carried,
             examined_blockers, recorded_at)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (cycle_at_text(look.cycle_at), look.market_date.isoformat(), look.direction, look.live_occ,
         1 if look.live_allowed else 0, look.live_refusing, look.n_ranked, look.n_examined,
         look.first_allowed_occ, look.first_allowed_rank, look.first_allowed_ask,
         look.first_allowed_quote_age_s, look.walk_end, look.first_allowed_book_tier,
         None if look.first_allowed_carried is None else (1 if look.first_allowed_carried else 0),
         json.dumps(look.examined_blockers, sort_keys=True), now.astimezone(dt.UTC).isoformat()))
    if commit:
        conn.commit()


def gate_first_rows(conn: sqlite3.Connection, *, market_date: dt.date | None = None
                    ) -> list[dict[str, object]]:
    """The records, oldest first, optionally for one Eastern market date. Read-only; for the end-of-day
    review. ``examined_blockers`` is returned as the JSON text it is stored as."""
    sql = ("SELECT cycle_at, market_date, direction, live_occ, live_allowed, live_refusing, n_ranked, "
           "n_examined, first_allowed_occ, first_allowed_rank, first_allowed_ask, "
           "first_allowed_quote_age_s, walk_end, first_allowed_book_tier, first_allowed_carried, "
           "examined_blockers, recorded_at FROM long_term_gate_first")
    args: tuple[str, ...] = ()
    if market_date is not None:
        sql += " WHERE market_date = ?"
        args = (market_date.isoformat(),)
    rows = conn.execute(sql + " ORDER BY cycle_at, live_occ", args).fetchall()
    return [dict(row) for row in rows]
