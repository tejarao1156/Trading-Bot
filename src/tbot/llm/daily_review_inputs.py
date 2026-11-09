"""What the daily review may read from the trading side, and how.

An exact mirror of :mod:`tbot.llm.jev_inputs` and :mod:`tbot.llm.param_council_inputs`'s
own pattern, for the same reasons: read-only by construction (``mode=ro``,
``PRAGMA query_only=1``, no other pragma), one short deferred-read transaction per poll,
never waits (a short connect timeout; a busy or unreadable file is :class:`Unreadable`
for this poll, never a retry and never an exception into the caller), and the columns
read with ``PRAGMA table_info`` rather than trusted.

It imports nothing from ``tbot.storage``, ``tbot.strategy_space`` or ``tbot.compute`` (the
model-layer import boundary, ``tests/test_model_layer_import_boundary.py``): every table
and JSON-log shape this module reads is duplicated here as local constants and a small,
read-only parser, the same choice ``jev_inputs.py`` and ``param_council_inputs.py``
already made for the ledger's own tables. Four strategies, four fire logs, read by their
OWN plain-JSON shape rather than by importing the class that writes them
(:class:`tbot.storage.macd_rsi_log.MacdRsiLog`, :class:`tbot.storage.long_term_log.
LongTermLog`, :class:`tbot.strategy_space.log.StrategySpaceLog`) -- :mod:`tbot.llm.
jev_inputs`'s own :func:`~tbot.llm.jev_inputs.read_drive_log` already covers the fourth
(opening_drive) and is reused directly, since it already lives inside this package.

**Counts only, never a dollar figure.** :class:`ChainHealthNote` and :class:`FunnelNote`
carry small bounded counts and WORD buckets derived from the day's own spot and gamma
exposure -- never the raw spot price, strike, premium or account figure a prompt built
from them could repeat (CLAUDE.md section 3). The bucketing arithmetic is plain floats,
computed here and never sent anywhere itself; only the word it produces travels into a
prompt.

WRITER / CYCLE: the live bot's own cycle writes ``chain_summary``, ``gex_levels`` and
``shadow_prediction`` (not this process's cycle); each strategy's own proposer writes its
fire log on its own fill.
READER / VISIBLE: :mod:`tbot.llm.shadow`'s ``_ask_daily_review`` step, once a trading day,
after the session's close.
RESTART: stateless; nothing is cached across polls.
"""

from __future__ import annotations

import contextlib
import datetime as dt
import json
import sqlite3
import time
from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path

from tbot.llm.jev_inputs import Unreadable

__all__ = [
    "CHAIN_REQUIRED_COLUMNS",
    "CONNECT_TIMEOUT_S",
    "FUNNEL_SIGNAL_TABLE",
    "FUNNEL_SIGNAL_TAGS",
    "GEX_REQUIRED_COLUMNS",
    "SNAPSHOT_BUDGET_S",
    "STRATEGY_SPACE_FIRES_SCHEMA",
    "UNREADABLE_FIRES",
    "ChainHealthNote",
    "FunnelNote",
    "ReviewInputsDoor",
    "Unreadable",
    "gex_regime_of",
    "move_bucket_of",
    "opening_drive_fires_on",
    "strategy_space_fires_on",
    "trades_today_for",
]

CONNECT_TIMEOUT_S = 0.2
SNAPSHOT_BUDGET_S = 1.0

CHAIN_SUMMARY_TABLE = "chain_summary"
GEX_LEVELS_TABLE = "gex_levels"
SHADOW_PREDICTION_TABLE = "shadow_prediction"

# Mirrored from tbot.storage.schema.sql -- see the module docstring for why this is a
# mirror and not an import. A parity test holds these equal to the real schema and fails
# the build on drift.
CHAIN_REQUIRED_COLUMNS = frozenset({
    "snapshot_ts", "source", "spot", "contracts_seen", "contracts_usable", "data_age_s"})
GEX_REQUIRED_COLUMNS = frozenset({"snapshot_ts", "total_gex", "zero_gamma_level"})
FUNNEL_REQUIRED_COLUMNS = frozenset(
    {"cycle_at", "market_date", "signal", "risk_allowed", "refusing_rule"})
FUNNEL_SIGNAL_TABLE = SHADOW_PREDICTION_TABLE

# The literal `shadow_prediction.signal` value each of these three proposers stamps,
# mirroring tbot.learning.tier_promotion.STRATEGY_TAGS's own mapping for the same three
# (confirmed 2026-11-09; a parity test holds this equal to that mapping and fails the
# build on drift). strategy_space is deliberately absent: its shadow mode never writes
# shadow_prediction at all (tier_promotion's own module docstring states this plainly) --
# its funnel is read from its own shadow book instead, by a caller of this module, not
# from this table.
FUNNEL_SIGNAL_TAGS: dict[str, str] = {
    "opening_drive": "opening_drive",
    "macd_rsi": "macd_rsi",
    "long_term": "long_term",
}

UNREADABLE_FIRES = 1 << 30
"""Mirrors `tbot.storage.macd_rsi_log._UNCOUNTABLE` / `tbot.storage.long_term_log.
_UNCOUNTABLE` / `tbot.strategy_space.selector.UNCOUNTABLE`'s own value: an unreadable
fire log counts as "do not guess zero", never as zero trades."""

STRATEGY_SPACE_FIRES_SCHEMA = 1
"""Mirrors `tbot.strategy_space.log.SCHEMA`'s own value."""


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
class ChainHealthNote:
    """Today's chain health, as word buckets only -- never a dollar figure.

    ``spot_open``/``spot_last`` are read to COMPUTE :attr:`move_bucket` and are not part
    of this dataclass's own public shape beyond that computation: nothing downstream
    reads a float off this type.
    """

    move_bucket: str
    gex_regime: str
    contracts_seen: int
    contracts_usable: int
    data_age_s: int


@dataclass(frozen=True, slots=True)
class FunnelNote:
    """One strategy's entry funnel for one day: counts only."""

    candidates_seen: int
    risk_passed: int
    top_refusing_rule: str | None


def move_bucket_of(spot_open: float | None, spot_last: float | None) -> str:
    """``"flat"``, ``"small"``, ``"moderate"`` or ``"large"``, from the day's own percent
    move -- never the spot prices themselves, which are not part of this function's
    return value. ``"unknown"`` when either price is missing (unknown is not zero)."""
    if spot_open is None or spot_last is None or spot_open == 0:
        return "unknown"
    pct = abs(spot_last - spot_open) / abs(spot_open)
    if pct < 0.002:
        return "flat"
    if pct < 0.01:
        return "small"
    if pct < 0.025:
        return "moderate"
    return "large"


def gex_regime_of(total_gex: float | None) -> str:
    """``"net_positive"``, ``"net_negative"`` or ``"unknown"`` -- never the raw number."""
    if total_gex is None:
        return "unknown"
    if total_gex > 0:
        return "net_positive"
    if total_gex < 0:
        return "net_negative"
    return "flat"


def opening_drive_fires_on(data_dir: str | Path, day: dt.date) -> int:
    """Real fills today for the opening drive. Reuses
    :func:`tbot.llm.jev_inputs.read_drive_log` directly (already inside this package, so
    importing it does not cross the model-layer boundary)."""
    from tbot.llm.jev_inputs import DRIVE_LOG_FILENAME, read_drive_log

    state = read_drive_log(Path(data_dir) / DRIVE_LOG_FILENAME, day)
    return state.fires if state.readable else UNREADABLE_FIRES


def _taken_style_fires_on(path: Path, day: dt.date, *, taken_key: str) -> int:
    """Real fills today for a `{"days": {iso: {"taken": <map or list>}}}`-shaped fire
    log -- the exact on-disk shape `tbot.storage.macd_rsi_log.MacdRsiLog` and
    `tbot.storage.long_term_log.LongTermLog` already use, read here by its own JSON
    shape rather than by importing either class (the model-layer import boundary)."""
    if not path.exists():
        return 0
    try:
        doc = json.loads(path.read_text())
    except (OSError, ValueError):
        return UNREADABLE_FIRES
    if not isinstance(doc, dict) or not isinstance(doc.get("days"), dict):
        return UNREADABLE_FIRES
    row = doc["days"].get(day.isoformat())
    if row is None:
        return 0
    if not isinstance(row, dict):
        return UNREADABLE_FIRES
    taken = row.get(taken_key)
    if not isinstance(taken, (dict, list)):
        return UNREADABLE_FIRES
    return len(taken)


def macd_rsi_fires_on(data_dir: str | Path, day: dt.date) -> int:
    return _taken_style_fires_on(Path(data_dir) / "macd_rsi.json", day, taken_key="taken")


def long_term_fires_on(data_dir: str | Path, day: dt.date) -> int:
    return _taken_style_fires_on(Path(data_dir) / "long_term.json", day, taken_key="taken")


def strategy_space_fires_on(data_dir: str | Path, day: dt.date) -> int:
    """Real fills today for strategy_space. Mirrors
    `tbot.strategy_space.log.StrategySpaceLog.fires_on`'s own `{"schema": 1, "fills":
    {key: {"market_date": iso, ...}}}` shape, read here rather than by importing that
    class (the model-layer import boundary excludes `tbot.strategy_space` entirely)."""
    path = Path(data_dir) / "strategy_space" / "fires.json"
    if not path.exists():
        return 0
    try:
        doc = json.loads(path.read_text())
    except (OSError, ValueError):
        return UNREADABLE_FIRES
    if (not isinstance(doc, dict) or doc.get("schema") != STRATEGY_SPACE_FIRES_SCHEMA
            or not isinstance(doc.get("fills"), dict)):
        return UNREADABLE_FIRES
    day_text = day.isoformat()
    count = 0
    for row in doc["fills"].values():
        if isinstance(row, dict) and row.get("market_date") == day_text:
            count += 1
    return count


_FIRES_READERS = {
    "opening_drive": opening_drive_fires_on,
    "macd_rsi": macd_rsi_fires_on,
    "long_term": long_term_fires_on,
    "strategy_space": strategy_space_fires_on,
}


def trades_today_for(strategy: str, data_dir: str | Path, day: dt.date) -> int:
    """Real fills today for ``strategy``, or :data:`UNREADABLE_FIRES` when its own log
    cannot be read -- never a guessed zero (CLAUDE.md section 2).

    Raises :class:`KeyError` for a strategy this module does not know; a caller must
    name one of :data:`tbot.llm.daily_review.ReviewQuestion`'s own four.
    """
    return _FIRES_READERS[strategy](data_dir, day)


class ReviewInputsDoor:
    """A read-only door to the trading ledger, for the daily review alone.

    Holds no connection between calls, exactly like
    :class:`tbot.llm.jev_inputs.Ledger` and :class:`tbot.llm.param_council_inputs.
    ProposalDoor`.
    """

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

    @staticmethod
    def _missing(conn: sqlite3.Connection, table: str, required: frozenset[str]) -> str | None:
        have = {r[1] for r in conn.execute(f"PRAGMA table_info({table})")}
        missing = sorted(required - have)
        return f"COLUMN_MISSING {table}.{missing[0]}" if missing else None

    def chain_health(self, day: dt.date) -> ChainHealthNote | Unreadable:
        """Today's chain/GEX health, bucketed into words only.

        The earliest and latest ``chain_summary`` rows recorded for ``day`` give the
        move bucket; the latest ``gex_levels`` row recorded for ``day`` gives the gamma
        regime. A day with no recorded rows at all is :class:`Unreadable`, never a
        fabricated "flat"/"unknown" pair presented as a real reading.
        """
        start = day.isoformat()
        end = (day + dt.timedelta(days=1)).isoformat()
        try:
            with self._snapshot() as conn:
                problem = self._missing(conn, CHAIN_SUMMARY_TABLE, CHAIN_REQUIRED_COLUMNS)
                if problem:
                    return Unreadable(problem)
                chain_rows = conn.execute(
                    f"SELECT snapshot_ts, spot, contracts_seen, contracts_usable, data_age_s "
                    f"FROM {CHAIN_SUMMARY_TABLE} "
                    f"WHERE snapshot_ts >= ? AND snapshot_ts < ? ORDER BY snapshot_ts ASC",
                    (start, end)).fetchall()
                gex_problem = self._missing(conn, GEX_LEVELS_TABLE, GEX_REQUIRED_COLUMNS)
                gex_rows = () if gex_problem else conn.execute(
                    f"SELECT snapshot_ts, total_gex FROM {GEX_LEVELS_TABLE} "
                    f"WHERE snapshot_ts >= ? AND snapshot_ts < ? ORDER BY snapshot_ts ASC",
                    (start, end)).fetchall()
        except sqlite3.Error as exc:
            return Unreadable(f"CHAIN_UNREADABLE {type(exc).__name__}")
        if not chain_rows:
            return Unreadable("NO_CHAIN_ROWS_TODAY")
        spots = [_finite(r[1]) for r in chain_rows]
        spot_open = next((s for s in spots if s is not None), None)
        spot_last = next((s for s in reversed(spots) if s is not None), None)
        last = chain_rows[-1]
        seen = last[2] if isinstance(last[2], int) else 0
        usable = last[3] if isinstance(last[3], int) else 0
        age = last[4] if isinstance(last[4], int) else 0
        total_gex = _finite(gex_rows[-1][1]) if gex_rows else None
        return ChainHealthNote(
            move_bucket=move_bucket_of(spot_open, spot_last),
            gex_regime=gex_regime_of(total_gex),
            contracts_seen=max(0, int(seen)), contracts_usable=max(0, int(usable)),
            data_age_s=max(0, int(age)))

    def funnel(self, day: dt.date, strategy: str) -> FunnelNote | Unreadable:
        """``strategy``'s entry funnel for ``day``, read from ``shadow_prediction``'s
        own ``signal`` tag. Every fire this strategy's own proposer made today lands
        there, traded or not (`tbot.learning.tier_promotion`'s own module docstring,
        confirmed by reading `engine.py`'s candidate loop, not assumed).

        Raises :class:`KeyError` for ``strategy_space``, whose shadow mode never writes
        this table -- a caller must read its funnel from its own shadow book instead.
        """
        signal = FUNNEL_SIGNAL_TAGS[strategy]
        market_date = day.isoformat()
        try:
            with self._snapshot() as conn:
                problem = self._missing(conn, FUNNEL_SIGNAL_TABLE, FUNNEL_REQUIRED_COLUMNS)
                if problem:
                    return Unreadable(problem)
                rows = conn.execute(
                    f"SELECT risk_allowed, refusing_rule FROM {FUNNEL_SIGNAL_TABLE} "
                    f"WHERE market_date = ? AND signal = ?", (market_date, signal)).fetchall()
        except sqlite3.Error as exc:
            return Unreadable(f"FUNNEL_UNREADABLE {type(exc).__name__}")
        seen = len(rows)
        passed = sum(1 for allowed, _ in rows if allowed)
        refusals: dict[str, int] = {}
        for allowed, rule in rows:
            if not allowed and isinstance(rule, str) and rule:
                refusals[rule] = refusals.get(rule, 0) + 1
        top_rule = max(refusals, key=refusals.get) if refusals else None
        return FunnelNote(candidates_seen=seen, risk_passed=passed, top_refusing_rule=top_rule)
