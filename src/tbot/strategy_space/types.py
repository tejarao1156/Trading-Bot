"""Shared types for the strategy space (STRATEGY-SPACE).

Every build group codes against these types, so the signal library, the
backtest, the live selector and the page agree without seeing each other's
code. The rules they implement are pre-registered in docs/strategy-space.md;
a change here is a change to that contract and must say so there.
"""

from __future__ import annotations

import datetime as dt
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from typing import Literal

Side = Literal["call", "put"]
SIDES: tuple[Side, ...] = ("call", "put")

Timeframe = Literal["1m", "5m", "15m", "30m", "60m", "1d", "1w"]
INTRADAY: frozenset[str] = frozenset({"1m", "5m", "15m", "30m", "60m"})

Decision = Literal["ADAPT", "SAME_AS", "NA", "METHOD"]
Tier = Literal["option", "underlying"]
Status = Literal["ELIGIBLE", "INSUFFICIENT", "NEGATIVE", "NO_EVIDENCE"]

# The pre-registered gate (docs/strategy-space.md section 5). Config may move
# z and the fold fraction inside their bounds; the floor can never go below 30.
MIN_TRADES_FLOOR = 30
DEFAULT_BOUND_Z = 2.77
DEFAULT_MIN_FOLD_FRACTION = 0.6
MIN_FOLD_FIRES = 5
HOLD_MINUTES = 60
SESSION_CUTOFF = dt.time(15, 40)
# How long a fire stays actionable (docs/strategy-space.md section 2, rule 7).
# Live entries must match what the backtest assumes, so a fire the selector
# could not take in its window expires; the shadow book still records it.
DAILY_ACT_AFTER = dt.time(9, 45)
DAILY_ACT_UNTIL = dt.time(10, 0)
INTRADAY_ACT_WINDOW = dt.timedelta(minutes=2)


@dataclass(frozen=True)
class Bar:
    """One closed bar. Times are timezone-aware; the bar closed at `end`."""

    start: dt.datetime
    end: dt.datetime
    open: float
    high: float
    low: float
    close: float
    volume: float | None = None


@dataclass(frozen=True)
class BarSet:
    """Closed bars by timeframe, oldest first, as known at `as_of`.

    Only closed bars appear. Today's daily bar is absent until the session
    has ended. `market_date` is the Eastern market date of `as_of`.
    """

    as_of: dt.datetime
    market_date: dt.date
    bars: Mapping[str, Sequence[Bar]]
    stale: str | None = None  # None, or why the bars cannot be trusted now


@dataclass(frozen=True)
class SignalSpec:
    """One adapted strategy, exactly as pre-registered."""

    strategy_id: str
    from_ids: tuple[str, ...]
    timeframe: Timeframe
    call_rule: str
    put_rule: str
    params: Mapping[str, float]
    warmup_bars: int


@dataclass(frozen=True)
class Fire:
    """A strategy side's entry event on one closed bar (edge-triggered)."""

    strategy_id: str
    side: Side
    bar_end: dt.datetime
    strength: float | None = None
    note: str = ""


@dataclass(frozen=True)
class Reading:
    """One strategy side's state on the latest closed bar of its timeframe."""

    strategy_id: str
    side: Side
    timeframe: Timeframe
    bar_end: dt.datetime | None
    fired: bool
    refused: str | None
    values: Mapping[str, float | None] = field(default_factory=dict)
    strength: float | None = None
    note: str = ""


@dataclass(frozen=True)
class CatalogEntry:
    """One file of the quantjourney-bt example gallery, and what we did with it."""

    id: str
    source_file: str
    source_url: str
    title: str
    gallery_logic: str
    gallery_bars: str
    gallery_instrument: str
    real_signal: bool
    relevance: int
    decision: Decision
    strategy_id: str | None
    reason: str
    source_lines: str


@dataclass(frozen=True)
class BotStrategy:
    """One of the bot's own strategies, shown beside the gallery (display only).

    The page fills its live state from the strategy's existing endpoint; the
    strategy space neither reads nor changes how it trades.
    """

    id: str
    title: str
    logic: str
    endpoint: str
    tab: str


@dataclass(frozen=True)
class SideEvidence:
    """The gate's verdict for one strategy side, in its decisive tier."""

    strategy_id: str
    side: Side
    status: Status
    tier: Tier | None
    units: str
    n: int
    mean: float | None = None
    sd: float | None = None
    bound: float | None = None
    score: float | None = None
    folds_positive: int | None = None
    folds_counted: int | None = None
    window_first: dt.date | None = None
    window_last: dt.date | None = None
    note: str = ""


@dataclass(frozen=True)
class ShadowTrade:
    """A hypothetical trade the selector would have made for one fire.

    Natural key: (strategy_id, side, bar_end). Prices are recorded quotes:
    entry at the ask, exit at the bid, fees charged.
    """

    strategy_id: str
    side: Side
    bar_end: dt.datetime
    contract: str
    entry_at: dt.datetime
    entry_ask: float
    exit_at: dt.datetime | None = None
    exit_bid: float | None = None
    exit_reason: str | None = None
    pnl_dollars: float | None = None
    would_be_blocked_by: str | None = None
    stale_quotes: bool = False

    @property
    def closed(self) -> bool:
        return self.exit_at is not None


SideKey = tuple[str, Side]
EvidenceTable = Mapping[SideKey, SideEvidence]
