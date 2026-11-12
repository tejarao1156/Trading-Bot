"""What the trade-advisory ask may read from the trading side, and how.

TRADE-ADVISORY, 8 Nov 2026. The operator's own words: "Try using Jev model for
most of it... just try using Jev model for decision making... once in a
while, just ask Jev model on how the parameters are... before you trade it,
you can ask decision model on how good it is doing depending upon the context
you are giving." This module is the read side of that ask: it never decides,
never writes, and never calls anything.

An exact mirror of :mod:`tbot.llm.jev_inputs` and
:mod:`tbot.llm.param_council_inputs`' own pattern, for the same reasons:
read-only by construction (``mode=ro``, ``PRAGMA query_only=1``, no other
pragma), one short deferred-read transaction per poll, never waits (a 0.2s
connect timeout, never retried; a busy or unreadable file is
:class:`~tbot.llm.jev_inputs.Unreadable` for this poll, never an exception
into the caller), and the columns read with ``PRAGMA table_info`` rather than
trusted, so an additive migration never switches this reader off and a
renamed column is caught rather than silently misread.

**What is read.** ``shadow_prediction`` -- the SAME table
:mod:`tbot.learning.shadow`'s ``record_forward_cycle`` already writes for
every strategy's own shadow-tracked candidates, traded or not (CLAUDE.md's
working-practice section, "rank only what you can buy": this reads the
ALREADY RANKED rows, never re-derives a candidate of its own). Only
``rank = 1`` rows -- the single contract each strategy actually put forward
that cycle -- for the four real proposers this feature was asked to cover.

**Honestly, about timing.** ``record_forward_cycle`` is called from
``Application._record_shadow_loop``, AFTER ``Engine.tick`` has already
returned for that cycle (CLAUDE.md's own working-practice section: nothing
here races the trading loop, because it cannot even start until the trading
loop has finished the very cycle it describes). So by the time this reader,
or the sidecar pass that calls it, can see a row, the real decision for THAT
row's own cycle has already been made and, if the risk rules allowed it,
possibly already filled. This is read and asked anyway, because CLAUDE.md
section 3 only requires that the opinion never gate, delay or alter a real
order -- never that it structurally precede one in wall-clock time -- and
because a strategy's signal routinely persists for several cycles (a fresh
``shadow_prediction`` row roughly every 60s while it keeps proposing), so an
opinion that arrives one cycle late for THIS row is still informative ahead
of the NEXT one. Nothing here is dressed up as a pre-trade gate; it is not
one and is never wired as one.

It imports nothing from ``tbot.storage`` or ``tbot.learning`` (the import
boundary, ``tests/test_model_layer_import_boundary.py``): the table name, the
column names and the four known strategy tags are duplicated here as local
constants -- the same choice ``jev_inputs.py`` and ``param_council_inputs.py``
already made for their own mirrored names. :data:`KNOWN_STRATEGIES` is held
equal to the real ``tbot.learning.tier_promotion.STRATEGY_TAGS`` keys (minus
``signal_desk``, which names several signals rather than one proposer) by a
parity test, ``tests/test_jev_trade_known_strategies_mirror.py``.

WRITER / CYCLE: ``tbot.learning.shadow.record_forward_cycle``, on its own
cycle (not this process's).
READER / VISIBLE: :mod:`tbot.llm.shadow`'s ``_ask_trade_advisory`` step, every
pass; the board it writes (:mod:`tbot.llm.jev_trade_board`).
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
    "KNOWN_STRATEGIES",
    "LONG_TERM_TABLE",
    "REQUIRED_COLUMNS",
    "SNAPSHOT_BUDGET_S",
    "TABLE",
    "JevTradeDoor",
    "TradeCandidateRow",
    "Unreadable",
]

CONNECT_TIMEOUT_S = 0.2
SNAPSHOT_BUDGET_S = 1.0

TABLE = "shadow_prediction"
LONG_TERM_TABLE = "long_term_prediction"
"""``long_term``'s own prediction table since SEGREGATION Group E (11 Nov 2026): every
``long_term`` row left :data:`TABLE` for it. Mirrors
``tbot.storage.shadow.LONG_TERM_PREDICTION_TABLE`` (``tbot.llm`` may not import
``tbot.storage``); ``tests/test_long_term_prediction_readers.py`` holds the two equal. Read
beside :data:`TABLE` when the ledger has it; a ledger not yet migrated simply lacks it."""
REQUIRED_COLUMNS = frozenset({
    "cycle_at", "rank", "occ_symbol", "right", "dte", "signal", "confidence",
    "strike", "spot"})

KNOWN_STRATEGIES: frozenset[str] = frozenset({
    "opening_drive", "macd_rsi", "long_term", "strategy_space"})
"""Mirrored from ``tbot.learning.tier_promotion.STRATEGY_TAGS``'s own keys,
minus ``"signal_desk"`` (which tags several signal names, not one proposer,
and is not one of the four real proposers this feature names). ``tbot.llm``
may not import ``tbot.learning`` (the import boundary above), so this is a
local copy; ``tests/test_jev_trade_known_strategies_mirror.py`` holds it equal
to the real set and fails the build on drift."""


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


def _whole(value: object) -> int | None:
    if isinstance(value, bool) or not isinstance(value, int):
        return None
    return value


@dataclass(frozen=True, slots=True)
class TradeCandidateRow:
    """One ``rank = 1`` ``shadow_prediction`` row for a known strategy, as this
    reader may see it. Carries exactly what the proposer itself produced that
    cycle -- a quantity, a dollar figure or anything else the account holds is
    never read here, let alone carried onward."""

    strategy: str
    occ_symbol: str
    right: str
    dte: int | None
    confidence: float | None
    strike: float | None
    spot: float | None
    cycle_at: dt.datetime


class JevTradeDoor:
    """A read-only door to the trading ledger's ``shadow_prediction`` table.
    Holds no connection between calls, exactly like
    :class:`tbot.llm.jev_inputs.Ledger` and
    :class:`tbot.llm.param_council_inputs.ProposalDoor`."""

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

    def candidates(self, *, as_of: dt.datetime, limit: int = 100
                   ) -> list[TradeCandidateRow] | Unreadable:
        """Up to ``limit`` of the most recent ``rank = 1`` rows for a known
        strategy, whose ``cycle_at`` is at or before ``as_of``, oldest first.

        Point in time, on ``cycle_at``: unlike ``recorded_at`` (always the
        real wall clock at the moment the row was written, never a caller-
        supplied instant -- ``tbot.learning.shadow.record_shadow_candidate``
        stamps it with ``utcnow_iso()`` and takes no override), ``cycle_at``
        is the row's own defining business instant -- the engine's own
        cycle clock -- and nothing about a row's content changes after it is
        written with a newer ``recorded_at``, so filtering on ``cycle_at``
        alone is both sufficient and correct, and does not depend on the
        reader's clock agreeing with the trading process's real wall clock
        (which only a test's fictional clock can ever disagree with). A row
        whose ``cycle_at`` cannot be read as a timezone-aware instant is
        skipped rather than guessed at.
        """
        if as_of.tzinfo is None:
            return Unreadable("NAIVE_TIMESTAMP")
        if limit <= 0:
            return []
        placeholders = ",".join("?" * len(KNOWN_STRATEGIES))
        try:
            with self._snapshot() as conn:
                tables = [TABLE]
                if conn.execute("SELECT 1 FROM sqlite_master WHERE type = 'table' "
                                "AND name = ?", (LONG_TERM_TABLE,)).fetchone() is not None:
                    tables.append(LONG_TERM_TABLE)
                for table in tables:
                    have = {r[1] for r in conn.execute(f"PRAGMA table_info({table})")}
                    missing = sorted(REQUIRED_COLUMNS - have)
                    if missing:
                        return Unreadable(
                            f"SHADOW_PREDICTION_COLUMN_MISSING {table}.{missing[0]}")
                rows = []
                for table in tables:
                    rows.extend(conn.execute(
                        f"SELECT signal, occ_symbol, right, dte, confidence, strike, spot,"
                        f" cycle_at FROM {table}"
                        f" WHERE rank = 1 AND signal IN ({placeholders})"
                        f" ORDER BY cycle_at DESC LIMIT ?",
                        (*KNOWN_STRATEGIES, int(limit) * 4)).fetchall())
        except sqlite3.Error as exc:
            return Unreadable(f"SHADOW_PREDICTION_UNREADABLE {type(exc).__name__}")
        out: list[TradeCandidateRow] = []
        for strategy, occ_symbol, right, dte, confidence, strike, spot, cycle_at in rows:
            at = _aware(cycle_at)
            if (at is None or at > as_of
                    or not isinstance(strategy, str) or strategy not in KNOWN_STRATEGIES
                    or not isinstance(occ_symbol, str) or not occ_symbol
                    or not isinstance(right, str) or not right):
                continue
            out.append(TradeCandidateRow(
                strategy=strategy, occ_symbol=occ_symbol, right=right, dte=_whole(dte),
                confidence=_finite(confidence), strike=_finite(strike), spot=_finite(spot),
                cycle_at=at))
        out.sort(key=lambda r: r.cycle_at)
        return out[-limit:]
