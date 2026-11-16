"""The ``run_now_request`` table: one operator click asking the council/tuner pipeline to
run on its next cycle instead of waiting for the once-a-trading-day cadence.

RUN-NOW-TRIGGER (15 Nov 2026, paper account only, ``docs/RUN-COUNCIL-NOW-PLAN-2026-11-16.md``
Part B). Append-only, unlike ``tbot.storage.manual_close``: no ``status`` column and no
``AlreadyPending``-style refusal. A single shared signal here is independently consumed by
THREE separate gates (``parameter_tuner.maybe_run_nightly``, ``shadow_auto_promotion.
maybe_run_nightly``, and ``Shadow._ask_council``, the last in a different OS process), each
tracking its own "have I acted on this id yet" cursor in its own existing nightly-state file.
A second click before the first is consumed simply produces a higher id to consume next; it
is never refused, because every downstream pass is already idempotent on its own natural key
(a candidate's ``current_value``/``proposed_value`` pair, a settings row, a council board
entry) -- there is no cost or safety reason to swallow a second click the way
``manual_close_request`` must swallow a second order on the same contract.
"""
from __future__ import annotations

import datetime as dt
import logging
import sqlite3
from dataclasses import dataclass

log = logging.getLogger(__name__)

__all__ = ["SOURCES", "RunNowRequest", "insert_run_now_request", "latest_request_id",
          "strategy_for_request", "table_present"]

SOURCES = ("cli", "test", "dashboard")
"""Where a click came from. Never a user name: CLAUDE.md's outbound-identity rule applies to
anything that could leave this process, and local disk is not exempt. Mirrors
``tbot.storage.manual_close.SOURCES`` exactly."""


@dataclass(frozen=True, slots=True)
class RunNowRequest:
    """One ``run_now_request`` row, as stored."""

    id: int
    requested_at: str
    source: str
    reason: str | None = None
    strategy: str | None = None


def table_present(conn: sqlite3.Connection) -> bool:
    """Does this ledger have a ``run_now_request`` table? Asked, never assumed."""
    row = conn.execute(
        "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'run_now_request'"
    ).fetchone()
    return row is not None


def insert_run_now_request(conn: sqlite3.Connection, *, requested_at: dt.datetime,
                           reason: str | None = None, source: str = "cli",
                           strategy: str | None = None) -> RunNowRequest:
    """Write one request row. Caller owns the transaction, matching ``manual_close.
    insert_request``'s own convention.

    Named distinctly from ``manual_close.insert_request`` -- not just this module's own
    style -- because the dead-table/writer reachability scanner
    (``scripts/validate_requirements.py``) resolves a call by its bare name within the
    calling function's own local imports; two functions sharing the literal name
    ``insert_request``, each imported locally into a different function of the same file
    (``tbot.web.api``), made the scanner misattribute ``manual_close``'s own call site and
    report its writer as unreached. Confirmed by reverting this rename and watching
    ``tests/test_every_table_the_schema_creates_has_a_writer_the_bot_reaches.py`` fail with
    exactly that false "NEW DEAD TABLE manual_close_request" verdict."""
    if requested_at.tzinfo is None:
        raise ValueError("requested_at must be timezone-aware")
    if source not in SOURCES:
        raise ValueError(f"unknown source {source!r}")
    cur = conn.execute(
        "INSERT INTO run_now_request (requested_at, reason, source, strategy) "
        "VALUES (?, ?, ?, ?)",
        (requested_at.astimezone(dt.UTC).isoformat(), reason, source, strategy))
    return RunNowRequest(id=cur.lastrowid, requested_at=requested_at.astimezone(dt.UTC).isoformat(),
                         source=source, reason=reason, strategy=strategy)


def latest_request_id(conn: sqlite3.Connection) -> int | None:
    """The highest ``run_now_request.id`` on record, or ``None`` if there has never been one
    (including a ledger too old to have the table at all -- fail open, never fail closed, the
    same choice every nightly-gate reader in this repo already makes on a missing state file).
    """
    try:
        if not table_present(conn):
            return None
        row = conn.execute("SELECT MAX(id) FROM run_now_request").fetchone()
    except sqlite3.Error:
        log.warning("could not read run_now_request", exc_info=True)
        return None
    return None if row is None or row[0] is None else int(row[0])


def strategy_for_request(conn: sqlite3.Connection, request_id: int) -> str | None:
    """The ``strategy`` a specific request named, or ``None`` -- for an unscoped click
    (every click before 16 Nov 2026, and any click since that named no strategy), for an
    unknown id, and for any read error (RUN-NOW-TRIGGER-PER-STRATEGY, 16 Nov 2026). A gate
    calls this with the SAME id :func:`latest_request_id` already gave it, to learn whether
    that one pending click should be scoped to a single strategy's own proposal or left
    unscoped (every `TUNABLE_KEYS` strategy, today's existing behaviour)."""
    try:
        if not table_present(conn):
            return None
        row = conn.execute("SELECT strategy FROM run_now_request WHERE id = ?",
                           (request_id,)).fetchone()
    except sqlite3.Error:
        log.warning("could not read run_now_request", exc_info=True)
        return None
    return None if row is None else row[0]
