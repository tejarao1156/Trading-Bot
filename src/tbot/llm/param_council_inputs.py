"""What the council may read from the trading side, and how.

An exact mirror of :mod:`tbot.llm.jev_inputs`'s own pattern, for the same
reasons: read-only by construction (``mode=ro``, ``PRAGMA query_only=1``, no other
pragma), one short deferred-read transaction per poll, never waits (a 0.2s connect
timeout; a busy or unreadable file is :class:`~tbot.llm.jev_inputs.Unreadable` for
this poll, never a retry and never an exception into the caller), and the columns
read with ``PRAGMA table_info`` rather than trusted, so an additive migration never
switches this reader off and a renamed column is caught rather than silently misread.

**A worktree note, stated plainly.** ``strategy_parameter_proposal`` -- and the
module that writes it, ``tbot.learning.parameter_tuner`` -- does not exist
anywhere in this worktree at the time this file was written (confirmed by a
repository-wide search). It is a parallel build's table, landing by a separate
merge. The column names below (``strategy``, ``key``, ``current_value``,
``proposed_value``, ``proposed_at``, ``status``) are exactly the ones this task's
own brief names; they are not read off a real migration because none exists here
yet. If the merged schema uses different names, :data:`REQUIRED_COLUMNS` is
checked against ``PRAGMA table_info`` before any row is read, so this reader fails
safe with a named reason -- never a silent misread of the wrong column.

It imports nothing from ``tbot.storage`` (the import boundary,
``tests/test_model_layer_import_boundary.py``): the table and column names are
duplicated here as local constants, the same choice ``jev_inputs.py`` already
made for the ledger's news and chain tables.

WRITER / CYCLE: ``tbot.learning.parameter_tuner``, on its own nightly cycle (not
this process's).
READER / VISIBLE: :mod:`tbot.llm.shadow`'s ``_ask_council`` step, once per trading
day; the council board it writes (:mod:`tbot.llm.param_council_board`).
RESTART: stateless; nothing is cached across polls.
"""

from __future__ import annotations

import contextlib
import datetime as dt
import sqlite3
import time
from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path

from tbot.llm.jev_inputs import Unreadable

__all__ = [
    "PROPOSED_STATUS",
    "REQUIRED_COLUMNS",
    "SNAPSHOT_BUDGET_S",
    "TABLE",
    "ProposalDoor",
    "ProposedRow",
    "Unreadable",
]

CONNECT_TIMEOUT_S = 0.2
SNAPSHOT_BUDGET_S = 1.0

TABLE = "strategy_parameter_proposal"
PROPOSED_STATUS = "proposed"
REQUIRED_COLUMNS = frozenset({
    "strategy", "key", "current_value", "proposed_value", "proposed_at", "status"})


def _aware(text: object) -> dt.datetime | None:
    if not isinstance(text, str):
        return None
    try:
        parsed = dt.datetime.fromisoformat(text)
    except ValueError:
        return None
    return parsed if parsed.tzinfo is not None else None


def _finite(value: object) -> float | None:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    number = float(value)
    return number if number == number and abs(number) != float("inf") else None


@dataclass(frozen=True, slots=True)
class ProposedRow:
    """One ``status='proposed'`` row, as the council may read it."""

    strategy: str
    key: str
    current_value: float
    proposed_value: float
    proposed_at: dt.datetime


class ProposalDoor:
    """A read-only door to the trading ledger's proposal table. Holds no
    connection between calls, exactly like :class:`tbot.llm.jev_inputs.Ledger`."""

    def __init__(self, path: str | Path) -> None:
        self.path = Path(path)
        self.long_reads = 0
        self.last_read_s = 0.0

    @contextlib.contextmanager
    def _snapshot(self) -> Iterator[sqlite3.Connection]:
        started = time.monotonic()
        uri = self.path.resolve().as_uri() + "?mode=ro"
        conn = sqlite3.connect(uri, uri=True, timeout=CONNECT_TIMEOUT_S, isolation_level=None)
        try:
            conn.execute("PRAGMA query_only=1")
            conn.execute("BEGIN")
            try:
                yield conn
            finally:
                with contextlib.suppress(sqlite3.Error):
                    conn.execute("COMMIT")
        finally:
            conn.close()
            self.last_read_s = time.monotonic() - started
            if self.last_read_s > SNAPSHOT_BUDGET_S:
                self.long_reads += 1

    def proposed(self, *, as_of: dt.datetime) -> list[ProposedRow] | Unreadable:
        """Every ``status='proposed'`` row recorded at or before ``as_of``, oldest
        first. Point in time: a row proposed after ``as_of`` is not returned, and a
        row whose ``proposed_at`` cannot be read as a timezone-aware instant is
        skipped rather than guessed at."""
        if as_of.tzinfo is None:
            return Unreadable("NAIVE_TIMESTAMP")
        try:
            with self._snapshot() as conn:
                have = {r[1] for r in conn.execute(f"PRAGMA table_info({TABLE})")}
                missing = sorted(REQUIRED_COLUMNS - have)
                if missing:
                    return Unreadable(f"PROPOSAL_COLUMN_MISSING {TABLE}.{missing[0]}")
                rows = conn.execute(
                    f"SELECT strategy, key, current_value, proposed_value, proposed_at"
                    f" FROM {TABLE} WHERE status = ?", (PROPOSED_STATUS,)).fetchall()
        except sqlite3.Error as exc:
            return Unreadable(f"PROPOSAL_UNREADABLE {type(exc).__name__}")
        out: list[ProposedRow] = []
        for strategy, key, current_value, proposed_value, proposed_at in rows:
            at = _aware(proposed_at)
            current = _finite(current_value)
            proposed = _finite(proposed_value)
            if (at is None or at > as_of or current is None or proposed is None
                    or not isinstance(strategy, str) or not strategy
                    or not isinstance(key, str) or not key):
                continue
            out.append(ProposedRow(strategy, key, current, proposed, at))
        out.sort(key=lambda r: r.proposed_at)
        return out
