"""Internal simulator.

Built to be **conservative rather than flattering**. Every modelling choice that
could go either way goes against the bot, because a simulator that is kind
produces a strategy that dies on contact with a venue.

Specifically:

* Fills cross half the spread by default, never the mid.
* An order that would exceed the quoted size is capped, because a $2,000 account
  does not get to fill 500 contracts against a 3-lot offer.
* Partial fills happen, since the paper venue produces them and code that has
  never seen one will mishandle it.
* Fees are deducted even though a paper venue charges none.
* A limit that does not reach the market does not fill. There is no "close
  enough".
"""

from __future__ import annotations

import datetime as dt
from dataclasses import replace

from tbot.broker.base import Broker, BrokerError, Fill, OrderStatus, PlacedOrder
from tbot.broker.fees import round_trip_fees, schedule_for
from tbot.risk.order import OrderIntent, Side

__all__ = ["SimulatedBroker"]


class SimulatedBroker(Broker):
    """A deliberately pessimistic paper venue."""

    def __init__(
        self,
        *,
        crossing: float = 0.5,
        respect_quote_size: bool = True,
        partial_fill_ratio: float | None = None,
        assumed_size_when_unknown: int = 1,
        clock: dt.datetime | None = None,
    ):
        self.crossing = crossing
        self.respect_quote_size = respect_quote_size
        self.partial_fill_ratio = partial_fill_ratio
        self.assumed_size_when_unknown = assumed_size_when_unknown
        self._clock = clock
        self._orders: dict[str, PlacedOrder] = {}
        self._by_key: dict[str, str] = {}
        self._seq = 0

    # ------------------------------------------------------------------ time
    def now(self) -> dt.datetime:
        return self._clock or dt.datetime.now(dt.UTC)

    def set_clock(self, ts: dt.datetime) -> None:
        self._clock = ts

    # ----------------------------------------------------------------- fills
    def _fill_price(self, leg_quote, side: Side) -> float | None:
        """Price a single leg, crossing part of the spread against us."""
        mid = leg_quote.mid
        if mid is None:
            return None
        half = (leg_quote.ask - leg_quote.bid) / 2.0
        return mid + half * self.crossing if side is Side.BUY else mid - half * self.crossing

    def _available_size(self, intent: OrderIntent) -> int:
        """How many contracts the displayed market could absorb.

        When a source publishes no sizes, ``assumed_size_when_unknown`` applies
        rather than unlimited. Unknown liquidity must never become assumed
        liquidity: that is precisely the optimism this simulator exists to
        avoid. The default of one contract is deliberately pessimistic.
        """
        if not self.respect_quote_size:
            return intent.quantity
        sizes: list[float] = []
        for leg in intent.legs:
            q = leg.quote
            size = q.ask_size if leg.side is Side.BUY else q.bid_size
            sizes.append(
                float(self.assumed_size_when_unknown) if size is None else max(size, 0.0)
            )
        return int(min([float(intent.quantity), *sizes]))

    # ---------------------------------------------------------------- broker
    def submit(self, intent: OrderIntent, idempotency_key: str) -> PlacedOrder:
        if idempotency_key in self._by_key:
            # A retry after an unknown outcome must return the original order,
            # not create a second one (EC-71).
            return self._orders[self._by_key[idempotency_key]]

        self._seq += 1
        order_id = f"sim-{self._seq:06d}"
        ts = intent.submitted_at or self.now()

        prices: list[float] = []
        for leg in intent.legs:
            px = self._fill_price(leg.quote, leg.side)
            if px is None:
                order = PlacedOrder(
                    order_id=order_id, idempotency_key=idempotency_key,
                    status=OrderStatus.REJECTED, intent=intent, submitted_at=ts,
                    reject_reason=f"{leg.quote.occ_symbol} has no two-sided quote",
                )
                self._record(order)
                return order
            prices.append(px)

        # Net debit the venue would charge, signed by side.
        net = sum(
            px * leg.ratio * (1 if leg.side is Side.BUY else -1)
            for px, leg in zip(prices, intent.legs, strict=True)
        )
        if net > intent.limit_price + 1e-9:
            order = PlacedOrder(
                order_id=order_id, idempotency_key=idempotency_key,
                status=OrderStatus.ACCEPTED, intent=intent, submitted_at=ts,
                reject_reason=None,
            )
            self._record(order)
            return order   # resting, unfilled: the limit did not reach the market

        qty = self._available_size(intent)
        if qty <= 0:
            order = PlacedOrder(
                order_id=order_id, idempotency_key=idempotency_key,
                status=OrderStatus.REJECTED, intent=intent, submitted_at=ts,
                reject_reason="no size available at the quote",
            )
            self._record(order)
            return order

        if self.partial_fill_ratio is not None and qty > 1:
            qty = max(1, int(qty * self.partial_fill_ratio))

        sched = schedule_for(ts.date())
        fills = []
        for px, leg in zip(prices, intent.legs, strict=True):
            n = qty * leg.ratio
            notional = px * 100.0 * n
            fees = (sched.buy_fees(n) if leg.side is Side.BUY
                    else sched.sell_fees(n, notional))
            fills.append(
                Fill(
                    occ_symbol=leg.quote.occ_symbol,
                    quantity=n if leg.side is Side.BUY else -n,
                    price=px,
                    fees=fees,
                    filled_at=ts,
                    spread_at_fill=leg.quote.spread,
                    repriced_estimate=intent.meta.get("repriced", {}).get(leg.quote.occ_symbol),
                )
            )

        status = (OrderStatus.FILLED if qty == intent.quantity
                  else OrderStatus.PARTIALLY_FILLED)
        order = PlacedOrder(
            order_id=order_id, idempotency_key=idempotency_key, status=status,
            intent=intent, submitted_at=ts, fills=fills,
        )
        self._record(order)
        return order

    def cancel(self, order_id: str) -> PlacedOrder:
        order = self._orders.get(order_id)
        if order is None:
            raise BrokerError(f"unknown order {order_id}")
        if order.is_terminal:
            return order
        cancelled = replace(order, status=OrderStatus.CANCELLED)
        self._orders[order_id] = cancelled
        return cancelled

    def get_order(self, order_id: str) -> PlacedOrder | None:
        return self._orders.get(order_id)

    def reconcile(self) -> list[PlacedOrder]:
        return list(self._orders.values())

    # ----------------------------------------------------------------- utils
    def _record(self, order: PlacedOrder) -> None:
        self._orders[order.order_id] = order
        self._by_key[order.idempotency_key] = order.order_id

    def realised_cost(self, order: PlacedOrder) -> float:
        """Total cash effect of an order, fees included, sign negative for a debit."""
        total = 0.0
        for f in order.fills:
            total -= f.price * 100.0 * f.quantity
            total -= f.fees
        return total

    @staticmethod
    def expected_round_trip_fees(intent: OrderIntent, trade_date: dt.date) -> float:
        avg_premium = sum(
            (leg.quote.mid or 0.0) for leg in intent.legs
        ) / max(len(intent.legs), 1)
        return round_trip_fees(intent.quantity, len(intent.legs), avg_premium, trade_date)
