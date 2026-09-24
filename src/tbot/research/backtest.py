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

**Known gap, stated rather than left silent (finding 27, 2026-09-22 blind
audit).** ``Backtester.run`` has no caller outside ``tests/test_backtest.py``.
It is not wired into :mod:`tbot.research.option_book_replay`, which replays
the bot's own recorded book against a real fill history, because that module
already reuses :class:`tbot.research.intraday_exit_replay.ExitLadder` for
exactly that job and says so explicitly: "It reuses the ladder rather than
re-implementing it... Two exit replays that drift apart is exactly the
two-copies defect this repository keeps paying for." Wiring ``Backtester`` in
as a second decide/fill engine over the same recorded snapshots would
recreate that defect rather than fix a different one. The correctness rules
this class encodes and tests still guard something real -- a general,
snapshot-driven reference simulator worth keeping for other strategies that
are not yet ladder-shaped -- so it is neither wired in nor deleted here.
This is not counted as fixed; a caller (or an explicit decision to delete it)
is still owed.
"""

from __future__ import annotations

import dataclasses
import datetime as dt
from collections.abc import Callable, Iterable, Iterator
from dataclasses import dataclass, field

from tbot.broker.fees import round_trip_fees
from tbot.compute.timeto import expiry_moment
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
    # Contract terms, taken from the quote that filled. Needed to settle a
    # position the strategy never closed: an option left to expire is a loss
    # of its whole debit when out of the money, and a backtest that forgets it
    # reports the premium as if it had never been paid.
    expiry: dt.date | None = None
    right: str | None = None
    strike: float | None = None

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
        crossing: float = 1.0,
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
        # The last underlying price seen before each position's expiration
        # moment: what an expired position settles against.
        settle_spot: dict[str, float] = {}
        pending: list[Signal] = []
        last_ts: dt.datetime | None = None

        for snap in _ordered(snapshots):
            # `<=`, not `<`: two snapshots at one instant would let a signal
            # decided on the first fill on the second at its own decision time,
            # which is the same-bar fill EC-41 exists to forbid.
            if last_ts is not None and snap.snapshot_ts <= last_ts:
                raise LookAheadError(
                    f"snapshots out of order: {snap.snapshot_ts} after {last_ts}"
                )
            last_ts = snap.snapshot_ts
            result.snapshots_seen += 1
            by_symbol = {q.occ_symbol: q for q in snap.quotes}

            # 0. Settle what expired before this snapshot. A contract past its
            # expiration moment no longer trades, so no close signal can reach
            # it; left alone it would sit open forever and its premium would
            # never be booked.
            for sym in [s for s, p in open_positions.items()
                        if p.expiry is not None
                        and snap.snapshot_ts >= expiry_moment(p.expiry)]:
                equity = self._settle(result, open_positions.pop(sym),
                                      settle_spot.pop(sym, None), equity)
            for sym, pos in open_positions.items():
                if pos.expiry is None or snap.snapshot_ts < expiry_moment(pos.expiry):
                    settle_spot[sym] = snap.spot

            # 1. Execute what was decided on the PREVIOUS snapshot (EC-41).
            for signal in pending:
                if signal.action not in ("open", "close"):
                    # A strategy typo must be visible, not read as "no trades".
                    result.note_skip(f"unknown action {signal.action!r}")
                    continue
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
                    # A per-position cap says nothing about the portfolio: ten
                    # positions each inside it held $4,175 of premium against a
                    # $2,000 account. Premium already committed is not cash.
                    committed = sum(p.entry_price * 100.0 * p.quantity
                                    for p in open_positions.values())
                    if committed + cost > equity:
                        result.note_skip("exceeds cash")
                        continue
                    open_positions[signal.occ_symbol] = OpenPosition(
                        occ_symbol=signal.occ_symbol, entry_price=price,
                        entry_ts=snap.snapshot_ts, entry_spread=spread,
                        expiry=quote.expiry, right=quote.right,
                        strike=quote.strike,
                    )
                    settle_spot[signal.occ_symbol] = snap.spot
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
                    settle_spot.pop(signal.occ_symbol, None)
                    price, spread = fill
                    gross = (price - pos.entry_price) * 100.0 * pos.quantity
                    # The spread actually paid: `crossing` half-spreads a leg.
                    # Booking a full half-spread whatever the crossing showed a
                    # flat mid as a +$20 gross gain with $40 of friction, when
                    # the move was zero and the spread paid was $20.
                    friction = ((pos.entry_spread + spread) / 2.0 * self.crossing
                                * 100.0 * pos.quantity)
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
        # Positions still open when the stream ends and not yet expired have no
        # observed exit. Inventing one would be missing data become invented
        # data, so they are counted, and the result says its numbers exclude
        # them rather than letting an unbooked loss read as a clean record.
        if open_positions:
            for _ in open_positions:
                result.note_skip("unrealised at end")
            m = result.metrics
            why = f"{len(open_positions)} open positions unmarked"
            result.metrics = dataclasses.replace(
                m, insufficient=True,
                reason=f"{m.reason}; {why}" if m.reason else why,
            )
        return result

    def _settle(self, result: BacktestResult, pos: OpenPosition,
                spot: float | None, equity: float) -> float:
        """Book an expired position at intrinsic value; return the new equity.

        Intrinsic is taken from the last underlying price seen before the
        expiration moment. When none was seen the settlement is zero -- the
        conservative assumption for a long option, stated here rather than
        silent. Only the entry leg crossed a spread; no exit was sold.
        """
        if spot is None or pos.strike is None:
            value = 0.0
        elif pos.right == "C":
            value = max(0.0, spot - pos.strike)
        else:
            value = max(0.0, pos.strike - spot)
        gross = (value - pos.entry_price) * 100.0 * pos.quantity
        friction = pos.entry_spread / 2.0 * self.crossing * 100.0 * pos.quantity
        fees = round_trip_fees(
            pos.quantity, 1, (pos.entry_price + value) / 2.0, pos.expiry,
        )
        net = gross - fees
        equity += net
        result.trades.append(TradeResult(
            pnl=net,
            gross_pnl=gross + friction,
            friction=friction,
            fees=fees,
            held_s=(expiry_moment(pos.expiry) - pos.entry_ts).total_seconds(),
            provenance=self.provenance,
        ))
        result.equity.append(equity)
        return equity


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
