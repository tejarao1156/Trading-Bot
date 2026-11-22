"""What the council may read from the trading side, and how.

An exact mirror of :mod:`tbot.llm.jev_inputs`'s own pattern, for the same
reasons: read-only by construction (``mode=ro``, ``PRAGMA query_only=1``, no other
pragma), one short deferred-read transaction per poll, never waits (a 0.2s connect
timeout; a busy or unreadable file is :class:`~tbot.llm.jev_inputs.Unreadable` for
this poll, never a retry and never an exception into the caller), and the columns
read with ``PRAGMA table_info`` rather than trusted, so an additive migration never
switches this reader off and a renamed column is caught rather than silently misread.

``strategy_parameter_proposal`` (``tbot.learning.parameter_tuner``'s own table,
``src/tbot/storage/schema.sql``) is read for ``strategy``, ``key``,
``current_value``, ``proposed_value``, ``proposed_at``, ``status`` and
``independent_n`` -- the last one the tuner's own count of independent trades
behind the proposal, echoed here unchanged, never recomputed. It imports nothing
from ``tbot.storage`` or ``tbot.learning`` (the import boundary,
``tests/test_model_layer_import_boundary.py``): the table and column names are
duplicated here as local constants, the same choice ``jev_inputs.py`` already
made for the ledger's news and chain tables.

**``trading_days_spanned`` (added 8 Nov 2026, the five-question build) is an
honest approximation, not an exact replay of ``tbot.learning.tier_promotion``'s
own eligibility window.** This module may not import that module (the same
boundary), so it cannot reuse its point-in-time parameter-version cut or its
degraded-period exclusion. What it reads instead, directly off
``shadow_prediction`` (also duplicated here as local constants): every row whose
``signal`` equals the proposal's own ``strategy`` (every ``TUNABLE_KEYS`` strategy
maps its tag onto its own name one-for-one; there is no second tag to mirror),
``resolved = 1`` and ``risk_allowed = 1``, with ``cycle_at`` at or before this
proposal's own ``proposed_at`` (point-in-time: CLAUDE.md section 5) -- the count
of DISTINCT ``market_date`` values among those rows. Apart from ``long_term``
(below), it does not cut at the strategy's current parameter-version start, and it
does not exclude degraded periods, so on a strategy that has been tuned before this number can run a
little wide of the tuner's own window. It is informational only (CLAUDE.md
section 3/5: a council verdict here never applies anything), so this gap is
disclosed rather than closed by re-deriving logic this module is not allowed to
import. ``None`` -- never a guessed 0 -- when ``shadow_prediction`` or its
required columns cannot be read; a true zero (the table reads fine and finds no
matching row) is reported as ``0``, never folded into "unknown" (CLAUDE.md
section 2).

**``long_term`` is the one strategy read more narrowly (L-5 (b), 21 Nov 2026).** Its rows
count only when a filled entry order of that strategy exists for the same contract within
:data:`ENTRY_MATCH_TOLERANCE_S` of the row's ``cycle_at`` (LEARN-3: the tuner's own sample from
Mon 23 Nov 2026 16:00 ET, the first tuner pass after the 20/21 Nov go-live restart, as
``tbot.learning.tier_promotion`` dates it; this reader's own cut starts at the sidecar restart that loads
it, which is a different instant), and only from the strategy's current ``strategy_parameter_version`` start
when it has one (the cut ``strategy_outcomes_since_version`` makes, and the one the
19 Nov 2026 break rests on, GR-5). Both cuts are this module's own read-only SQL, written
beside the tuner's rather than imported from it. Rows exist but the order ledger cannot be
read: ``None``, never a count (unknown is not zero). A missing version table is no cut.

WRITER / CYCLE: ``tbot.learning.parameter_tuner``, on its own nightly cycle (not
this process's); ``shadow_prediction`` is written by every live/shadow proposer's
own cycle.
READER / VISIBLE: :mod:`tbot.llm.shadow`'s ``_ask_council`` step, once per trading
day; the council board it writes (:mod:`tbot.llm.param_council_board`).
RESTART: stateless; nothing is cached across polls.
"""

from __future__ import annotations

import contextlib
import dataclasses
import datetime as dt
import sqlite3
import time
from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path

from tbot.llm.jev_inputs import Unreadable

__all__ = [
    "ENTRY_MATCH_TOLERANCE_S",
    "LONG_TERM_SHADOW_TABLE",
    "PARAMETER_VERSION_TABLE",
    "PROPOSED_STATUS",
    "REQUIRED_COLUMNS",
    "SHADOW_REQUIRED_COLUMNS",
    "SHADOW_TABLE",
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
    "strategy", "key", "current_value", "proposed_value", "proposed_at", "status",
    "independent_n"})

SHADOW_TABLE = "shadow_prediction"
SHADOW_REQUIRED_COLUMNS = frozenset({"signal", "resolved", "risk_allowed", "cycle_at",
                                     "market_date"})
LONG_TERM_SHADOW_TABLE = "long_term_prediction"
"""Where ``long_term``'s own prediction rows live since SEGREGATION Group E (11 Nov 2026),
identically shaped to :data:`SHADOW_TABLE`. Mirrors
``tbot.storage.shadow.LONG_TERM_PREDICTION_TABLE`` (``tbot.llm`` may not import
``tbot.storage``); ``tests/test_long_term_prediction_readers.py`` holds the two equal."""
_LONG_TERM = "long_term"
PARAMETER_VERSION_TABLE = "strategy_parameter_version"
ENTRY_MATCH_TOLERANCE_S = 2.0
"""How far apart, in seconds, a ``long_term`` row and its entry order may be and still be one fire.
Mirrors ``tbot.learning.tier_promotion.ENTRY_MATCH_TOLERANCE_S`` (``tbot.llm`` may not import
``tbot.learning``); ``tests/test_the_council_counted_a_day_with_only_unfilled_rows_as_evidence.py``
holds the two equal."""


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
    """One ``status='proposed'`` row, as the council may read it.

    ``independent_n`` and ``trading_days_spanned`` default to ``None`` -- never
    guessed -- so existing callers that build a :class:`ProposedRow` by hand
    (tests, mainly) keep working unchanged; :meth:`ProposalDoor.proposed` is the
    only place that fills them from a real read.
    """

    strategy: str
    key: str
    current_value: float
    proposed_value: float
    proposed_at: dt.datetime
    independent_n: int | None = None
    trading_days_spanned: int | None = None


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
        skipped rather than guessed at.

        ``trading_days_spanned`` is filled in a second, separate read-only
        snapshot against ``shadow_prediction`` (see the module docstring for
        exactly what it counts and why it is an honest approximation, not an
        exact replay of the tuner's own window). A failure there -- the table or
        a required column missing, or any ``sqlite3.Error`` -- leaves it
        ``None`` on every row; it never fails the whole read, since the
        proposal rows themselves are still fully readable without it.
        """
        if as_of.tzinfo is None:
            return Unreadable("NAIVE_TIMESTAMP")
        try:
            with self._snapshot() as conn:
                have = {r[1] for r in conn.execute(f"PRAGMA table_info({TABLE})")}
                missing = sorted(REQUIRED_COLUMNS - have)
                if missing:
                    return Unreadable(f"PROPOSAL_COLUMN_MISSING {TABLE}.{missing[0]}")
                rows = conn.execute(
                    f"SELECT strategy, key, current_value, proposed_value, proposed_at,"
                    f" independent_n FROM {TABLE} WHERE status = ?",
                    (PROPOSED_STATUS,)).fetchall()
        except sqlite3.Error as exc:
            return Unreadable(f"PROPOSAL_UNREADABLE {type(exc).__name__}")
        out: list[ProposedRow] = []
        for strategy, key, current_value, proposed_value, proposed_at, independent_n_raw in rows:
            at = _aware(proposed_at)
            current = _finite(current_value)
            proposed = _finite(proposed_value)
            if (at is None or at > as_of or current is None or proposed is None
                    or not isinstance(strategy, str) or not strategy
                    or not isinstance(key, str) or not key):
                continue
            independent_n = (int(independent_n_raw)
                             if isinstance(independent_n_raw, int)
                             and not isinstance(independent_n_raw, bool) else None)
            out.append(ProposedRow(strategy, key, current, proposed, at, independent_n))
        out.sort(key=lambda r: r.proposed_at)
        raw_by_strategy = self._shadow_rows_by_strategy({r.strategy for r in out})
        return [dataclasses.replace(
                   row, trading_days_spanned=self._count_distinct_days(
                       raw_by_strategy.get(row.strategy), cutoff=row.proposed_at))
               for row in out]

    def _shadow_rows_by_strategy(self, distinct_strategies: set[str]
                                 ) -> dict[str, list[tuple[object, object]]]:
        """``{strategy: [(market_date, cycle_at), ...]}``, every ``resolved``,
        ``risk_allowed`` ``shadow_prediction`` row for each strategy that has a
        pending proposal -- UNFILTERED by any cutoff, so the same fetch serves
        every row of that strategy regardless of its own ``proposed_at``; the
        point-in-time cut happens per-row, in :meth:`proposed`, in
        :func:`_count_distinct_days`, never here. A strategy absent from the
        returned dict means ``shadow_prediction`` or a required column could not
        be read (never that it has no rows -- an empty list IS a real "found the
        table, found nothing" answer and is never returned as absent).

        ``long_term``'s rows are read from :data:`LONG_TERM_SHADOW_TABLE`, every other
        strategy's from :data:`SHADOW_TABLE` (SEGREGATION Group E, 11 Nov 2026); a table that
        cannot be read leaves only ITS strategies absent."""
        if not distinct_strategies:
            return {}
        by_table: dict[str, list[str]] = {}
        for strategy in distinct_strategies:
            table = LONG_TERM_SHADOW_TABLE if strategy == _LONG_TERM else SHADOW_TABLE
            by_table.setdefault(table, []).append(strategy)
        out: dict[str, list[tuple[object, object]]] = {}
        try:
            with self._snapshot() as conn:
                for table, strategies in sorted(by_table.items()):
                    have = {r[1] for r in conn.execute(f"PRAGMA table_info({table})")}
                    if not have >= SHADOW_REQUIRED_COLUMNS:
                        continue
                    long_term = table == LONG_TERM_SHADOW_TABLE
                    has_contract = "occ_symbol" in have
                    placeholders = ",".join("?" for _ in strategies)
                    columns = "signal, market_date, cycle_at" + (
                        ", occ_symbol" if long_term and has_contract else "")
                    shadow_rows = conn.execute(
                        f"SELECT {columns} FROM {table} "
                        f"WHERE resolved = 1 AND risk_allowed = 1 "
                        f"AND signal IN ({placeholders})", tuple(strategies)).fetchall()
                    out.update({s: [] for s in strategies})
                    if long_term and shadow_rows:
                        # Rows exist: they count only as trades. With no contract column to match an
                        # order to, or an unreadable order ledger, the answer is unknown, not a count.
                        kept = (self._long_term_trades(conn, shadow_rows) if has_contract
                                else None)
                        if kept is None:
                            for s in strategies:
                                out.pop(s, None)        # the order ledger is unreadable: unknown
                            continue
                        shadow_rows = kept
                    for signal, market_date_text, cycle_at_text, *_ in shadow_rows:
                        if signal in out:
                            out[signal].append((market_date_text, cycle_at_text))
        except sqlite3.Error:
            return {}
        return out

    @staticmethod
    def _long_term_trades(conn: sqlite3.Connection, rows: list[tuple]) -> list[tuple] | None:
        """The ``long_term`` rows (``signal, market_date, cycle_at, occ_symbol``) that are TRADES, from
        the strategy's current parameter version on (L-5 (b)): a row whose entry order filled, as
        ``tbot.learning.tier_promotion`` counts one (same contract, within
        :data:`ENTRY_MATCH_TOLERANCE_S`, one order the entry of one row, the nearest first). ``None``
        when the order ledger cannot be read."""
        try:
            found = conn.execute(
                "SELECT e.order_id, c.occ_symbol, e.occurred_at "
                "  FROM fill f "
                "  JOIN order_events e ON e.order_id = f.order_id AND e.seq = 0 "
                "  JOIN option_contract c ON c.contract_id = f.contract_id "
                " WHERE f.qty > 0 AND json_valid(e.payload_json) "
                "   AND json_extract(e.payload_json, '$.meta.strategy') = ?",
                (_LONG_TERM,)).fetchall()
        except sqlite3.Error:
            return None
        orders: dict[str, list[dt.datetime]] = {}
        seen: set[object] = set()
        for order_id, occ, occurred_at in found:
            if order_id in seen:
                continue
            seen.add(order_id)
            at = _aware(occurred_at)
            if at is not None:
                orders.setdefault(occ, []).append(at)
        started_at: dt.datetime | None = None
        try:
            version = conn.execute(
                f"SELECT started_at FROM {PARAMETER_VERSION_TABLE} WHERE strategy = ? "
                "ORDER BY version DESC LIMIT 1", (_LONG_TERM,)).fetchone()
            started_at = _aware(version[0]) if version is not None else None
        except sqlite3.Error:
            started_at = None           # no version table: no cut, as a ledger never bumped reads
        dated = [(row, _aware(row[2])) for row in rows]
        kept: list[tuple] = []
        for row, at in sorted((d for d in dated if d[1] is not None), key=lambda d: d[1]):
            if started_at is not None and at < started_at:
                continue
            candidates = orders.get(row[3], [])
            best: tuple[float, int] | None = None
            for index, order_at in enumerate(candidates):
                gap = abs((order_at - at).total_seconds())
                if gap <= ENTRY_MATCH_TOLERANCE_S and (best is None or gap < best[0]):
                    best = (gap, index)
            if best is not None:
                del candidates[best[1]]
                kept.append(row)
        return kept

    @staticmethod
    def _count_distinct_days(raw_rows: list[tuple[object, object]] | None, *,
                             cutoff: dt.datetime) -> int | None:
        """Distinct ``market_date`` values among ``raw_rows`` whose own
        ``cycle_at`` is at or before ``cutoff`` -- THIS row's own
        ``proposed_at``, never a different row's or a later instant (point in
        time, CLAUDE.md section 5). ``None`` when ``raw_rows`` itself is
        ``None`` (the strategy's shadow history could not be read at all); a
        true, measured zero is returned as ``0``."""
        if raw_rows is None:
            return None
        days: set[str] = set()
        for market_date_text, cycle_at_text in raw_rows:
            at = _aware(cycle_at_text)
            if at is None or at > cutoff:
                continue
            if isinstance(market_date_text, str) and market_date_text:
                days.add(market_date_text)
        return len(days)
