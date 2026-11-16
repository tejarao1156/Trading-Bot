"""The sidecar's own read-only door onto ``strategy_parameter_proposal_history``
(RUN-COUNCIL-NOW, Part C, 15 Nov 2026) -- the comparative-trend context for the council's
prompt, confirmed with the operator: "yes, add it."

An exact mirror of :mod:`tbot.llm.run_now_inputs.RunNowDoor`'s own discipline: read-only by
construction (``mode=ro``, ``PRAGMA query_only=1``), one short read per poll, fails open
(``[]``) on anything unreadable. Table and column names duplicated here as local constants,
never an import of ``tbot.storage``/``tbot.learning`` (the import boundary).

WRITER / CYCLE: ``tbot.learning.parameter_tuner.record_proposal``, the main bot's own cycle.
READER / VISIBLE: :mod:`tbot.llm.shadow`'s council review, which turns the last few rows
into a redacted (direction/% of range, never a raw value) trend sentence for the prompt.
RESTART: stateless; nothing is cached across polls.
"""
from __future__ import annotations

import sqlite3
from pathlib import Path

__all__ = ["ProposalHistoryDoor"]

TABLE = "strategy_parameter_proposal_history"
CONNECT_TIMEOUT_S = 0.2


class ProposalHistoryDoor:
    """A read-only door to ``strategy_parameter_proposal_history``. Holds no connection
    between calls, exactly like :class:`tbot.llm.run_now_inputs.RunNowDoor`."""

    def __init__(self, path: str | Path) -> None:
        self.path = Path(path)

    def recent(self, strategy: str, key: str, *, limit: int = 6) -> list[float]:
        """The last ``limit`` ``proposed_value``s on record for ``(strategy, key)``,
        newest first -- ``[]`` for none, a missing table, or any read error. Only the
        bare numbers: the caller redacts them to direction/% of range before any prompt
        text is built, this door does no formatting of its own."""
        try:
            uri = self.path.resolve().as_uri() + "?mode=ro"
            conn = sqlite3.connect(uri, uri=True, timeout=CONNECT_TIMEOUT_S,
                                   isolation_level=None)
        except (sqlite3.Error, OSError):
            return []
        try:
            conn.execute("PRAGMA query_only=1")
            present = conn.execute(
                "SELECT 1 FROM sqlite_master WHERE type='table' AND name=?",
                (TABLE,)).fetchone()
            if present is None:
                return []
            rows = conn.execute(
                f"SELECT proposed_value FROM {TABLE} WHERE strategy = ? AND key = ? "
                f"ORDER BY id DESC LIMIT ?", (strategy, key, limit)).fetchall()
            return [float(r[0]) for r in rows if r[0] is not None]
        except sqlite3.Error:
            return []
        finally:
            conn.close()
