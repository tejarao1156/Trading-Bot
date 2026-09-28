"""Owner of the ``premarket_call`` table (DESIGN-premarket-predictor
2026-09-28, section 6).

One row per Eastern market date per symbol. **Every read and every write goes
through** :func:`tbot.storage.db.write_lock` -- the trading loop writes on its
worker thread while an API route reads on a threadpool thread, and both share
one connection object (``check_same_thread=False``). An unlocked reader is the
defect ``test_the_premarket_store_read_the_shared_connection_outside_the_write_
lock`` pins.

**The guards sit in the SQL, not only in the caller.**

* A call's fields are written only while the row is provisional
  (``final = 0``), not yet graded, still under the same ``rule_version``, and
  only by an evaluation stamped strictly before ``session_open`` (P3). After the
  open nothing about the call may change, whatever the caller believes.
* Outcome fields are written only while ``graded = 0`` (section 5.5). A graded
  row is never rewritten by a retried cycle, a restart or a new rule version.

Timestamps are stored as UTC ISO-8601 with microseconds and an explicit offset,
so a SQL string comparison is a time comparison; a naive datetime is refused
(``ValueError``), not defaulted to UTC.

**Failure contract.** Writers return ``bool``: ``True`` when the row changed,
``False`` when a guard in the SQL refused the write. A ``sqlite3.Error`` is
**not** swallowed -- "the disk failed" must never look like "a guard said no",
because the recorder keeps the error text on the morning's ``missed`` row. The
callers of these writers are the recorder (``learning/premarket.py``), which
catches everything per stage and so never raises into the cycle, and tests.
Readers let ``sqlite3.Error`` propagate for the same reason: "the ledger could
not be read" must never look like "no rows"; the report and the view catch it and
say so.

**Writes only this table.** It reads ``gex_levels`` (the GEX input) and nothing
else, and writes no other table.
"""

from __future__ import annotations

import datetime as dt
import sqlite3
from collections.abc import Mapping
from typing import Any

from tbot.storage.db import write_lock

__all__ = [
    "CALL_FIELDS",
    "OUTCOME_FIELDS",
    "finalize_row",
    "get_row",
    "gex_candidates",
    "iso_utc",
    "note_grade_attempt",
    "open_rows",
    "parse_iso",
    "rows_for",
    "write_call",
    "write_exclusion",
    "write_grade",
    "write_missed",
]

CALL_FIELDS: tuple[str, ...] = (
    "call", "reason", "reason_detail", "last_error",
    "gap", "gap_price", "gap_price_at", "gap_age_s", "prior_close",
    "gap_source", "gap_usable", "gap_why",
    "news_ok", "news_net", "news_up", "news_down", "news_unclear", "news_why",
    "news_clusters_json",
    "social_up", "social_down", "social_unclear",
    "social_up_conf", "social_down_conf", "social_unclear_conf",
    "gex_snapshot_ts", "gex_source", "gex_oi_asof", "gex_age_s", "gex_usable",
    "gex_why", "zero_gamma_level", "call_wall", "put_wall", "total_gex",
    "events_json",
)
"""Columns a pre-open evaluation may set or replace while the row is provisional."""

OUTCOME_FIELDS: tuple[str, ...] = (
    "outcome_source", "open_price", "first_close", "end_price", "move",
    "move_tradeable", "cost_frac", "outcome", "result",
)
"""Columns a successful grade sets, once."""


def iso_utc(ts: dt.datetime) -> str:
    """UTC ISO-8601, microseconds, explicit offset. Naive is an error."""
    if ts.tzinfo is None:
        raise ValueError(f"timestamp must be timezone-aware, got {ts!r}")
    return ts.astimezone(dt.UTC).isoformat(timespec="microseconds")


def parse_iso(text: str | None) -> dt.datetime | None:
    """An aware datetime from a stored stamp, or ``None`` when absent or naive.

    A stamp without an offset is unreadable, not UTC: guessing a zone is how
    sessions end up an hour wrong.
    """
    if not text:
        return None
    try:
        parsed = dt.datetime.fromisoformat(str(text).replace("Z", "+00:00"))
    except ValueError:
        return None
    return parsed if parsed.tzinfo is not None else None


def _check_fields(fields: Mapping[str, Any], allowed: tuple[str, ...]) -> None:
    unknown = set(fields) - set(allowed)
    if unknown:
        raise ValueError(f"not a premarket_call column to set here: {sorted(unknown)}")


def write_call(conn: sqlite3.Connection, *, market_date: dt.date, symbol: str,
               rule_version: str, params_json: str,
               session_open: dt.datetime, session_close: dt.datetime,
               called_at: dt.datetime, lead_s: float, final: bool,
               fields: Mapping[str, Any]) -> bool:
    """Insert the morning's row, or replace a **provisional** row's call.

    Idempotent on ``(market_date, symbol)``. ``True`` when the row was written;
    ``False`` when a guard refused it: the evaluation is not strictly before
    the open (the guard is the ``WHERE`` on the ``SELECT``: a call stamped at or
    after the open selects no row, so neither the insert nor the update runs), the
    row is already final or graded, or it belongs to another
    ``rule_version`` (rows of two versions are never merged).

    A replacement increments ``attempts`` and keeps ``first_attempt_at`` and
    ``recorded_at``; the call, its reason, every input and ``called_at`` are
    replaced together, so a row is always one coherent evaluation.
    """
    _check_fields(fields, CALL_FIELDS)
    # One coherent evaluation: a field the caller did not supply is absent
    # (NULL), never carried over from the evaluation this one replaces.
    fields = {c: fields.get(c) for c in CALL_FIELDS}
    called_iso = iso_utc(called_at)
    open_iso = iso_utc(session_open)
    cols = ("market_date", "symbol", "rule_version", "params_json",
            "session_open", "session_close", "recorded_at", "called_at",
            "first_attempt_at", "lead_s", "final", "attempts", *fields)
    values = [market_date.isoformat(), symbol, rule_version, params_json,
              open_iso, iso_utc(session_close), called_iso, called_iso,
              called_iso, float(lead_s), 1 if final else 0, 1, *fields.values()]
    marks = ", ".join(f":{c}" for c in cols)
    replaced = ["called_at", "lead_s", "final", *fields]
    sets = ", ".join(f"{c} = excluded.{c}" for c in replaced)
    sql = (f"INSERT INTO premarket_call ({', '.join(cols)}) "
           f"SELECT {marks} WHERE :called_at < :session_open "
           f"ON CONFLICT(market_date, symbol) DO UPDATE SET {sets}, "
           f"attempts = premarket_call.attempts + 1 "
           f"WHERE premarket_call.final = 0 AND premarket_call.graded = 0 "
           f"AND premarket_call.rule_version = excluded.rule_version")
    with write_lock():
        cur = conn.execute(sql, dict(zip(cols, values, strict=True)))
    return cur.rowcount > 0


def finalize_row(conn: sqlite3.Connection, *, market_date: dt.date, symbol: str,
                 at: dt.datetime) -> bool:
    """Make a provisional row final, as it stands, at or after the open.

    ``False`` when there is nothing to finalize, or ``at`` is still before the
    open -- the guard is in the SQL: finalizing early would freeze a NO CALL
    that a later pre-open cycle was entitled to improve.
    """
    at_iso = iso_utc(at)
    with write_lock():
        cur = conn.execute(
            "UPDATE premarket_call SET final = 1 "
            "WHERE market_date = ? AND symbol = ? AND final = 0 "
            "AND graded = 0 AND ? >= session_open",
            (market_date.isoformat(), symbol, at_iso))
    return cur.rowcount > 0


def write_missed(conn: sqlite3.Connection, *, market_date: dt.date, symbol: str,
                 rule_version: str, params_json: str,
                 session_open: dt.datetime, session_close: dt.datetime,
                 at: dt.datetime, last_error: str | None) -> bool:
    """A trading morning nobody called: ``call = missed``, at or after the open.

    Keeps silence visible -- a morning the bot slept through is shown, not
    skipped -- and carries the recorder's last error when it raised during the
    window. Never overwrites an existing row (``DO NOTHING``), and refuses to
    write before the open.
    """
    at_iso = iso_utc(at)
    open_iso = iso_utc(session_open)
    with write_lock():
        cur = conn.execute(
            "INSERT INTO premarket_call (market_date, symbol, rule_version, "
            "params_json, session_open, session_close, recorded_at, call, "
            "reason, reason_detail, final, attempts, last_error) "
            "SELECT ?, ?, ?, ?, ?, ?, ?, 'missed', 'no_cycle_in_window', "
            "?, 1, 0, ? WHERE ? >= ? "
            "ON CONFLICT(market_date, symbol) DO NOTHING",
            (market_date.isoformat(), symbol, rule_version, params_json,
             open_iso, iso_utc(session_close), at_iso,
             "no cycle evaluated the rule before the open",
             last_error, at_iso, open_iso))
    return cur.rowcount > 0


def note_grade_attempt(conn: sqlite3.Connection, *, market_date: dt.date,
                       symbol: str, next_grade_after: dt.datetime,
                       why: str) -> bool:
    """Record a grading attempt that did not produce a grade (backoff, section 5.4)."""
    with write_lock():
        cur = conn.execute(
            "UPDATE premarket_call SET grade_attempts = grade_attempts + 1, "
            "next_grade_after = ?, grade_why = ? "
            "WHERE market_date = ? AND symbol = ? AND graded = 0",
            (iso_utc(next_grade_after), why, market_date.isoformat(), symbol))
    return cur.rowcount > 0


def write_grade(conn: sqlite3.Connection, *, market_date: dt.date, symbol: str,
                at: dt.datetime, fields: Mapping[str, Any]) -> bool:
    """Grade a final row, once. ``WHERE graded = 0`` is in the SQL (CC19)."""
    _check_fields(fields, OUTCOME_FIELDS)
    sets = ", ".join(f"{c} = ?" for c in fields)
    with write_lock():
        cur = conn.execute(
            f"UPDATE premarket_call SET {sets}"
            f"{', ' if fields else ''}graded = 1, graded_at = ?, "
            f"grade_attempts = grade_attempts + 1, next_grade_after = NULL, "
            f"grade_why = NULL "
            f"WHERE market_date = ? AND symbol = ? AND graded = 0 AND final = 1",
            (*fields.values(), iso_utc(at), market_date.isoformat(), symbol))
    return cur.rowcount > 0


def write_exclusion(conn: sqlite3.Connection, *, market_date: dt.date, symbol: str,
                    at: dt.datetime, reason: str) -> bool:
    """Close a row with no outcome: it will never be graded (section 5.4).

    ``graded = 1`` with ``excluded_reason`` set, so it is immutable like any
    other closed row and drops out of the sample. Refused on a row already closed.
    """
    with write_lock():
        cur = conn.execute(
            "UPDATE premarket_call SET graded = 1, graded_at = ?, "
            "excluded_reason = ?, next_grade_after = NULL "
            "WHERE market_date = ? AND symbol = ? AND graded = 0",
            (iso_utc(at), reason, market_date.isoformat(), symbol))
    return cur.rowcount > 0


# --------------------------------------------------------------------- reads

def get_row(conn: sqlite3.Connection, market_date: dt.date, symbol: str) -> dict | None:
    with write_lock():
        row = conn.execute(
            "SELECT * FROM premarket_call WHERE market_date = ? AND symbol = ?",
            (market_date.isoformat(), symbol)).fetchone()
    return None if row is None else dict(row)


def rows_for(conn: sqlite3.Connection, symbol: str, *,
             rule_version: str | None = None) -> list[dict]:
    """Every row for ``symbol``, oldest first; one version's when named."""
    sql = "SELECT * FROM premarket_call WHERE symbol = ?"
    params: tuple = (symbol,)
    if rule_version is not None:
        sql += " AND rule_version = ?"
        params = (symbol, rule_version)
    sql += " ORDER BY market_date ASC"
    with write_lock():
        rows = conn.execute(sql, params).fetchall()
    return [dict(r) for r in rows]


def open_rows(conn: sqlite3.Connection, symbol: str, *, rule_version: str) -> list[dict]:
    """Final rows not yet closed, oldest first: the grader's worklist."""
    with write_lock():
        rows = conn.execute(
            "SELECT * FROM premarket_call WHERE symbol = ? AND rule_version = ? "
            "AND final = 1 AND graded = 0 ORDER BY market_date ASC",
            (symbol, rule_version)).fetchall()
    return [dict(r) for r in rows]


def gex_candidates(conn: sqlite3.Connection, source: str, *,
                   limit: int = 200) -> list[dict]:
    """The newest ``gex_levels`` rows of exactly one ``source``, newest first.

    A row from any other source is never returned: two sources put zero gamma
    $6.22 apart on one book. ``snapshot_ts`` is the publisher's time and the only
    honest age -- ``recorded_at`` is rewritten on every upsert. Read-only; the
    caller (``compute.premarket.read_gex``) does the point-in-time judging.
    """
    with write_lock():
        rows = conn.execute(
            "SELECT snapshot_ts, source, oi_asof, zero_gamma_level, call_wall, "
            "put_wall, total_gex FROM gex_levels WHERE source = ? "
            "ORDER BY snapshot_ts DESC LIMIT ?", (source, int(limit))).fetchall()
    return [dict(r) for r in rows]
