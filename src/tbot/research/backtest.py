"""Snapshot-driven options backtester.

Event driven over recorded chain snapshots rather than bar-driven, because an
option's price depends on the whole surface, not a single series.

Three rules are structural, not conventional, because each is a way backtests
routinely manufacture returns that do not exist:

* **Signals may only read snapshots at or before the decision time.** The
  snapshot feed is consumed strictly in order and a strategy is handed only what
  had already arrived.
* **Fills happen on the *next* snapshot, never the signal snapshot** (EC-41).
  Deciding and filling on the same observation is the most common way a backtest
  invents an edge.
* **Costs are always deducted.** Crossing the spread and paying fees are not
  optional refinements; at this account size they are the dominant term.

The engine reports the provenance of the data it ran on, so a modelled result can
never be quoted as if it were recorded (EC-48).
"""

from __future__ import annotations

import datetime as dt
from collections.abc import Callable, Iterable, Iterator
from dataclasses import dataclass, field

from tbot.broker.fees import round_trip_fees
from tbot.data.chain import ChainSnapshot, OptionQuote
from tbot.research.metrics import Metrics, TradeResult, compute_metrics
from tbot.research.strategy import StrategySpec

__all__ = ["BacktestResult", "Backtester", "LookAheadError", "OpenPosition", "Signal"]


class LookAheadError(RuntimeError):
    """Raised when a strategy asks for data it could not have had."""


@dataclass(frozen=True, slots=True)
class Signal:
    """A strategy's intent at one snapshot. Deliberately has no price."""

    occ_symbol: str
    action: str            # "open" | "close"
    reason: str = ""


@dataclass(slots=True)
class OpenPosition:
    occ_symbol: str
    entry_price: float
    entry_ts: dt.datetime
    entry_spread: float
    quantity: int = 1

    def unrealised(self, mark: float) -> float:
        return (mark - self.entry_price) * 100.0 * self.quantity


@dataclass(slots=True)
class BacktestResult:
    spec: StrategySpec
    trades: list[TradeResult] = field(default_factory=list)
    equity: list[float] = field(default_factory=list)
    skipped: dict[str, int] = field(default_factory=dict)
    snapshots_seen: int = 0
    provenance: str = "M"
    metrics: Metrics | None = None

    def note_skip(self, reason: str) -> None:
        self.skipped[reason] = self.skipped.get(reason, 0) + 1

    def summary(self) -> str:
        m = self.metrics.summary() if self.metrics else "no metrics"
        skips = ", ".join(f"{k}={v}" for k, v in sorted(self.skipped.items()))
        return f"{self.spec.strategy_id}: {m}" + (f"  [skipped {skips}]" if skips else "")


class Backtester:
    """Runs one strategy over an ordered stream of snapshots."""

    def __init__(
        self,
        *,
        crossing: float = 0.5,
        starting_equity: float = 2000.0,
        max_position_fraction: float = 0.25,
        provenance: str = "M",
        stress_spread_multiplier: float = 1.0,
    ):
        self.crossing = crossing
        self.starting_equity = starting_equity
        self.max_position_fraction = max_position_fraction
        self.provenance = provenance
        # Stress lever. The Arena guide sweeps fees; measured on TSLA, fees are
        # $0.09-0.12 per round trip against $20-45 of bid-ask, so widening the
        # spread is the stress that actually matters.
        self.stress_spread_multiplier = stress_spread_multiplier

    # ------------------------------------------------------------------ fills
    def _fill(self, quote: OptionQuote, side: str) -> tuple[float, float] | None:
        """Return ``(price, spread)`` or ``None`` when the quote is untradeable."""
        mid = quote.mid
        if mid is None:
            return None
        spread = (quote.ask - quote.bid) * self.stress_spread_multiplier
        half = spread / 2.0
        price = mid + half * self.crossing if side == "buy" else mid - half * self.crossing
        if price <= 0:
            return None
        return price, spread

    # -------------------------------------------------------------------- run
    def run(
        self,
        spec: StrategySpec,
        snapshots: Iterable[ChainSnapshot],
        strategy: Callable[[ChainSnapshot, dict[str, OpenPosition]], list[Signal]],
    ) -> BacktestResult:
        result = BacktestResult(spec=spec, provenance=self.provenance)
        equity = self.starting_equity
        result.equity.append(equity)

        open_positions: dict[str, OpenPosition] = {}
        pending: list[Signal] = []
        last_ts: dt.datetime | None = None

        for snap in _ordered(snapshots):
            if last_ts is not None and snap.snapshot_ts < last_ts:
                raise LookAheadError(
                    f"snapshots out of order: {snap.snapshot_ts} after {last_ts}"
                )
            last_ts = snap.snapshot_ts
            result.snapshots_seen += 1
            by_symbol = {q.occ_symbol: q for q in snap.quotes}

            # 1. Execute what was decided on the PREVIOUS snapshot (EC-41).
            for signal in pending:
                quote = by_symbol.get(signal.occ_symbol)
                if quote is None:
                    result.note_skip("contract absent at fill")
                    continue

                if signal.action == "open":
                    if signal.occ_symbol in open_positions:
                        result.note_skip("already open")
                        continue
                    fill = self._fill(quote, "buy")
                    if fill is None:
                        result.note_skip("no two-sided quote")
                        continue
                    price, spread = fill
                    cost = price * 100.0
                    if cost > equity * self.max_position_fraction:
                        result.note_skip("exceeds position cap")
                        continue
                    open_positions[signal.occ_symbol] = OpenPosition(
                        occ_symbol=signal.occ_symbol, entry_price=price,
                        entry_ts=snap.snapshot_ts, entry_spread=spread,
                    )
                elif signal.action == "close":
                    pos = open_positions.pop(signal.occ_symbol, None)
                    if pos is None:
                        result.note_skip("close without a position")
                        continue
                    fill = self._fill(quote, "sell")
                    if fill is None:
                        result.note_skip("no exit quote")
                        open_positions[signal.occ_symbol] = pos      # still held
                        continue
                    price, spread = fill
                    gross = (price - pos.entry_price) * 100.0 * pos.quantity
                    friction = (pos.entry_spread + spread) / 2.0 * 100.0 * pos.quantity
                    fees = round_trip_fees(
                        pos.quantity, 1, (pos.entry_price + price) / 2.0,
                        snap.snapshot_ts.date(),
                    )
                    net = gross - fees
                    equity += net
                    result.trades.append(TradeResult(
                        pnl=net,
                        gross_pnl=gross + friction,
                        friction=friction,
                        fees=fees,
                        held_s=(snap.snapshot_ts - pos.entry_ts).total_seconds(),
                        provenance=self.provenance,
                    ))
                    result.equity.append(equity)
            pending = []

            # 2. Decide on THIS snapshot. The strategy sees only what has arrived.
            pending = list(strategy(snap, dict(open_positions)))

        result.metrics = compute_metrics(
            result.trades, starting_equity=self.starting_equity
        )
        return result


def _ordered(snapshots: Iterable[ChainSnapshot]) -> Iterator[ChainSnapshot]:
    """Yield snapshots in time order, refusing to mix sources (EC-31)."""
    source: str | None = None
    for snap in snapshots:
        if source is None:
            source = snap.source
        elif snap.source != source:
            raise LookAheadError(
                f"cannot backtest across mixed sources: {source} and {snap.source}"
            )
        yield snap
