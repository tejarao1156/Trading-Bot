"""The sidecar's own read-only door onto ``run_now_request`` (RUN-NOW-TRIGGER, 15 Nov 2026,
``docs/RUN-COUNCIL-NOW-PLAN-2026-11-16.md`` Part B).

An exact mirror of :mod:`tbot.llm.param_council_inputs.ProposalDoor`'s own discipline:
read-only by construction (``mode=ro``, ``PRAGMA query_only=1``, no other pragma), one short
read per poll, never waits (a 0.2s connect timeout; an unreadable or missing table/file fails
open to ``None`` for this poll, never a retry and never an exception into the caller). It
imports nothing from ``tbot.storage`` -- the table and column names are duplicated here as
local constants, the same choice every other door `tbot.llm` has ever had already makes, so
this module stays provably incapable of writing to the ledger: no door this package has ever
held has been writable, and this one is not the first.

WRITER / CYCLE: the dashboard's own ``POST /api/run_now_request`` route, on an operator click.
READER / VISIBLE: :mod:`tbot.llm.shadow`'s ``_ask_council`` bypass, polled every cycle.
RESTART: stateless; nothing is cached across polls.
"""
from __future__ import annotations

import sqlite3
from pathlib import Path

__all__ = ["RunNowDoor"]

TABLE = "run_now_request"
CONNECT_TIMEOUT_S = 0.2


class RunNowDoor:
    """A read-only door to ``run_now_request``. Holds no connection between calls, exactly
    like :class:`tbot.llm.param_council_inputs.ProposalDoor`."""

    def __init__(self, path: str | Path) -> None:
        self.path = Path(path)

    def latest_request_id(self) -> int | None:
        """The highest ``run_now_request.id`` on record, or ``None`` -- for no request
        ever, a missing file, a missing table, or any read error. Fail open, never raise."""
        try:
            uri = self.path.resolve().as_uri() + "?mode=ro"
            conn = sqlite3.connect(uri, uri=True, timeout=CONNECT_TIMEOUT_S,
                                   isolation_level=None)
        except (sqlite3.Error, OSError):
            return None
        try:
            conn.execute("PRAGMA query_only=1")
            present = conn.execute(
                "SELECT 1 FROM sqlite_master WHERE type='table' AND name=?",
                (TABLE,)).fetchone()
            if present is None:
                return None
            row = conn.execute(f"SELECT MAX(id) FROM {TABLE}").fetchone()
            return None if row is None or row[0] is None else int(row[0])
        except sqlite3.Error:
            return None
        finally:
            conn.close()

    def strategy_for_request(self, request_id: int) -> str | None:
        """The ``strategy`` a specific request named, or ``None`` -- for an unscoped
        click, an unknown id, a missing file/table, or any read error
        (RUN-NOW-TRIGGER-PER-STRATEGY, 16 Nov 2026). Mirrors ``latest_request_id``'s own
        fail-open discipline exactly."""
        try:
            uri = self.path.resolve().as_uri() + "?mode=ro"
            conn = sqlite3.connect(uri, uri=True, timeout=CONNECT_TIMEOUT_S,
                                   isolation_level=None)
        except (sqlite3.Error, OSError):
            return None
        try:
            conn.execute("PRAGMA query_only=1")
            present = conn.execute(
                "SELECT 1 FROM sqlite_master WHERE type='table' AND name=?",
                (TABLE,)).fetchone()
            if present is None:
                return None
            row = conn.execute(f"SELECT strategy FROM {TABLE} WHERE id = ?",
                               (request_id,)).fetchone()
            return None if row is None else row[0]
        except sqlite3.Error:
            return None
        finally:
            conn.close()
