"""Internal simulator.

Built to be **conservative rather than flattering**. Every modelling choice that
could go either way goes against the bot, because a simulator that is kind
produces a strategy that dies on contact with a venue.

Specifically:

* Fills cross half the spread, never the mid: a buy pays the displayed ask and a
  sell receives the displayed bid, and nothing fills inside the quote.
* An order that would exceed the quoted size is capped, because a $2,000 account
  does not get to fill 500 contracts against a 3-lot offer.
* Partial fills happen, since the paper venue produces them and code that has
  never seen one will mishandle it.
* Fees are deducted even though a paper venue charges none, commission included.
* A limit that does not reach the market does not fill, in either direction.
  There is no "close enough".

``crossing`` multiplies the *half* spread, so 1.0 is one half spread of
concession per side and the docstring line above is literally true. It defaulted
to 0.5, a quarter spread, which on a 1.38/1.42 quote filled a buy at 1.41 and a
sell at 1.39: $1 a contract of unearned price improvement on each side, invented
by the one component whose job is to assume the worst. It also put the fill model
exactly 2x out of step with ``OptionQuote.round_trip_friction()``, which charges
the full $4.00 spread on that quote, so every cost gate was calibrated against a
cost the simulator half-rebated. At 1.0 the two agree. Above 1.0 is the stress
case where the displayed book is not the book that fills.
"""

from __future__ import annotations

import datetime as dt
import hashlib
import math
from dataclasses import replace

from tbot.broker.base import Broker, BrokerError, Fill, OrderStatus, PlacedOrder
from tbot.broker.fees import schedule_for
from tbot.compute.timeto import market_date
from tbot.risk.order import OrderIntent, Side

__all__ = ["SimulatedBroker"]


def _signed_net(values: list[float], intent: OrderIntent) -> float:
    """Combine per-leg prices the way the account experiences them.

    Positive is a debit the account pays, negative a credit it receives.
    """
    return sum(
        v * leg.ratio * (1 if leg.side is Side.BUY else -1)
        for v, leg in zip(values, intent.legs, strict=True)
    )


def _limit_is_reached(net: float, mid_net: float, limit: float) -> bool:
    """Does this net price satisfy the order's limit?

    ``limit_price`` is positive in both directions: a maximum debit on an order
    the account pays for, a minimum credit on one it is paid for. Comparing the
    signed net straight against it, as this did, filled every exit
    unconditionally: a lone sell leg on a 1.38/1.42 quote nets about -1.38, and
    -1.38 is never greater than a limit of 1.40, so the reject branch was
    unreachable for any single-leg sell. Exits are the only sells the engine
    builds, which made simulated exit fill probability 100% whatever limit was
    asked for, and every exit rule measured against it was measured against a
    number the simulator had invented.

    Direction is read from the net at the mids rather than at the fill prices,
    so widening the crossing concession cannot reclassify a debit order as a
    credit one at the boundary.
    """
    if mid_net < 0.0:
        return -net >= limit - 1e-9
    return net <= limit + 1e-9


class SimulatedBroker(Broker):
    """A deliberately pessimistic paper venue."""

    venue = "simulator"
    """Stamped onto every order and every fill this broker returns.

    Explicitly, at each construction site, never by relying on the dataclass
    default. The default exists so that historical fills replayed off the ledger
    stay valid; the stamp is a *claim* that this venue executed this fill. A
    fill whose provenance was never set must stay distinguishable from one that
    genuinely came from here, and leaning on the default erases exactly that
    difference -- it would also hand this venue's name to any future adapter
    that forgot to declare its own.
    """

    def __init__(
        self,
        *,
        crossing: float = 1.0,
        respect_quote_size: bool = True,
        partial_fill_ratio: float | None = None,
        assumed_size_when_unknown: int = 1,
        commission_per_contract: float | None = None,
        venue_fee_per_contract: float | None = None,
        clock: dt.datetime | None = None,
        corrected_marks: object = None,
    ):
        # Refused here, at construction, rather than at the first fill: a bad
        # knob must stop the broker being built, not surface mid-order. No
        # production caller passes any of these (``app.build`` and the lab
        # construct with defaults), so the check can only ever refuse a value
        # that would have made the simulator kinder than a venue or made cash
        # NaN. ``schedule_for`` enforces the same rule on the costs at fill
        # time, for every venue.
        for name, cost in (("commission_per_contract", commission_per_contract),
                           ("venue_fee_per_contract", venue_fee_per_contract)):
            if cost is not None and not (math.isfinite(cost) and cost >= 0.0):
                raise ValueError(
                    f"{name} must be a finite, non-negative number, got {cost}")
        # A ratio above one filled 6 contracts of a 3-lot order and left a
        # remainder of -3; NaN compares False with everything and slips any
        # range check written the other way round, so the range is stated as
        # the thing that must hold.
        if partial_fill_ratio is not None and not (
                math.isfinite(partial_fill_ratio) and 0.0 < partial_fill_ratio <= 1.0):
            raise ValueError(
                f"partial_fill_ratio must be in (0, 1], got {partial_fill_ratio}")
        self.crossing = crossing
        self.corrected_marks = corrected_marks
        """Optional ``() -> dict[occ, price]`` of freshness-corrected mids.

        The book is fifteen minutes old. When a decision is allowed to act on a
        *corrected* mark, the fill must be priced against the same view or the
        error becomes one-sided: an exit triggers precisely when
        ``delta * move`` is large and negative, which is exactly when the stale
        bid is most flattering. Measured end to end at the p90 fifteen-minute
        move, that flatters a paper result by **$99.59 per contract** ($25.82 at
        the median) while the limit sits $1.00 above the true live bid -- so on
        a real venue the order would not fill at all.

        Supplying this keeps the simulator pessimistic by construction: the fill
        is the **worse** of the recorded and corrected views, never the better.
        """
        self.respect_quote_size = respect_quote_size
        self.partial_fill_ratio = partial_fill_ratio
        self.assumed_size_when_unknown = assumed_size_when_unknown
        # ``None`` means this venue charges whatever config says. A number
        # prices one venue under its own agreement without moving the default.
        self.commission_per_contract = commission_per_contract
        # ``None`` means the venue charge measured on the one live account, not
        # nothing -- see `fees.MEASURED_VENUE_FEE_PER_CONTRACT`. The paper venue
        # debits nobody, but this simulator does not exist to model the paper
        # venue's costs: it exists so a paper result does not flatter a real
        # account, and the real account was charged a third more than these
        # schedules knew about. `0.0` is available to a caller who has measured
        # a venue that genuinely takes nothing, and says so.
        self.venue_fee_per_contract = venue_fee_per_contract
        self._clock = clock
        self._orders: dict[str, PlacedOrder] = {}
        self._by_key: dict[str, str] = {}
        self._seq = 0

    # ------------------------------------------------------------------ time
    def now(self) -> dt.datetime:
        return self._clock or dt.datetime.now(dt.UTC)

    # ----------------------------------------------------------------- fills
    def _fill_price(self, leg_quote, side: Side) -> float | None:
        """Price a single leg, crossing part of the spread against us.

        When a corrected mark is available the leg is priced twice -- once off
        the book's recorded mid and once off the correction -- and the **worse**
        of the two is taken. Worse means higher when buying and lower when
        selling, so neither view can ever improve a fill, only spoil one.

        That is what makes it safe for a decision to act on a modelled price:
        the model may say sell, and the money booked is still no better than the
        recorded book allows. A kind simulator produces a strategy that dies on
        contact with a venue, and this is the specific kindness that would
        otherwise creep in.
        """
        mid = leg_quote.mid
        if mid is None:
            return None
        half = (leg_quote.ask - leg_quote.bid) / 2.0

        def cross(m: float) -> float:
            return (m + half * self.crossing if side is Side.BUY
                    else m - half * self.crossing)

        recorded = cross(mid)
        corrected = self._corrected_mid(getattr(leg_quote, "occ_symbol", None))
        if corrected is None:
            return recorded
        adjusted = cross(corrected)
        return max(recorded, adjusted) if side is Side.BUY else min(recorded, adjusted)

    def _corrected_mid(self, occ: str | None) -> float | None:
        """The freshness-corrected mid for one contract, or ``None``.

        Never raises. A broken correction source must leave the simulator on the
        recorded book rather than take the fill path down with it.
        """
        if occ is None or self.corrected_marks is None:
            return None
        try:
            value = (self.corrected_marks() or {}).get(occ)
        except Exception:
            return None
        if value is None:
            return None
        try:
            value = float(value)
        except (TypeError, ValueError):
            return None
        return value if math.isfinite(value) and value > 0 else None

    def _available_size(self, intent: OrderIntent) -> int:
        """How many contracts the displayed market could absorb.

        When a source publishes no sizes, ``assumed_size_when_unknown`` applies
        rather than unlimited. Unknown liquidity must never become assumed
        liquidity: that is precisely the optimism this simulator exists to
        avoid. The default of one contract is deliberately pessimistic.

        A NaN or infinite size is as unknown as ``None`` and is treated the
        same. It was not: ``max(nan, 0.0)`` is NaN and ``min([qty, nan])``
        keeps ``qty``, so the value that most plainly means "unknown" filled the
        whole order -- ask_size=nan on a 5-lot filled 5 where ``None`` filled 1.

        The answer is in order units, and a displayed size is in contracts. A
        unit of a ratio-2 leg is two contracts, so the leg absorbs
        ``floor(size / ratio)`` units. Comparing units with contracts filled a
        ratio-2 leg for 6 contracts against a 3-lot offer. The assumed size is
        contracts too, so one assumed contract is no ratio-2 unit at all. Every
        leg production builds is ratio 1, where this is exactly the old cap.
        """
        if not self.respect_quote_size:
            return intent.quantity
        sizes: list[float] = []
        for leg in intent.legs:
            q = leg.quote
            size = q.ask_size if leg.side is Side.BUY else q.bid_size
            if size is None or not math.isfinite(size):
                size = float(self.assumed_size_when_unknown)
            sizes.append(math.floor(max(size, 0.0) / max(leg.ratio, 1)))
        return int(min([float(intent.quantity), *sizes]))

    # ---------------------------------------------------------------- broker
    def submit(self, intent: OrderIntent, idempotency_key: str) -> PlacedOrder:
        if idempotency_key in self._by_key:
            # A retry after an unknown outcome must return the original order,
            # not create a second one (EC-71).
            return self._orders[self._by_key[idempotency_key]]

        # Derived from the idempotency key, not from a per-process counter.
        #
        # `self._seq` restarts at zero in every new process, so the first order
        # after a restart was always "sim-000001" -- an id the ledger already
        # held from the previous session. Two things then broke, both silently:
        # `Portfolio.apply_order` keys its dedupe on the order id, so a genuinely
        # new fill was rejected as a duplicate; and `order_events` carries
        # `UNIQUE (order_id, seq)`, so `record_order` raised and the order and
        # every one of its fills never reached the ledger at all.
        #
        # Verified against a copy of the live database: a restarted process
        # bought four never-before-traded contracts, all filled at the venue,
        # and the book recorded two while the ledger recorded none. After the
        # following restart the book showed 3 positions and $3,973.89 while the
        # venue held 7 -- and `_run_exits` iterates the book, so the missing
        # positions would never have been exited.
        #
        # The standing rule is that every write is idempotent on a *deterministic*
        # natural key. A counter is not deterministic across processes; the
        # idempotency key is, so the id is a digest of it.
        self._seq += 1
        order_id = "sim-" + hashlib.sha256(
            idempotency_key.encode()).hexdigest()[:16]
        ts = intent.submitted_at or self.now()

        prices: list[float] = []
        mids: list[float] = []
        for leg in intent.legs:
            mid = leg.quote.mid
            px = None if mid is None else self._fill_price(leg.quote, leg.side)
            if px is None:
                order = PlacedOrder(
                    order_id=order_id, idempotency_key=idempotency_key,
                    status=OrderStatus.REJECTED, intent=intent, submitted_at=ts,
                    reject_reason=f"{leg.quote.occ_symbol} has no two-sided quote",
                    venue=self.venue,
                )
                self._record(order)
                return order
            prices.append(px)
            mids.append(mid)   # mid is not None here: _fill_price returned a price

        # Net the venue would charge, signed by side: positive is a debit the
        # account pays, negative a credit it receives.
        net = _signed_net(prices, intent)
        if not _limit_is_reached(net, _signed_net(mids, intent), intent.limit_price):
            order = PlacedOrder(
                order_id=order_id, idempotency_key=idempotency_key,
                status=OrderStatus.ACCEPTED, intent=intent, submitted_at=ts,
                reject_reason=None, venue=self.venue,
            )
            self._record(order)
            return order   # resting, unfilled: the limit did not reach the market

        qty = self._available_size(intent)
        if qty <= 0:
            order = PlacedOrder(
                order_id=order_id, idempotency_key=idempotency_key,
                status=OrderStatus.REJECTED, intent=intent, submitted_at=ts,
                reject_reason="no size available at the quote", venue=self.venue,
            )
            self._record(order)
            return order

        if self.partial_fill_ratio is not None and qty > 1:
            qty = max(1, int(qty * self.partial_fill_ratio))
        # A partial fill is never more than the order asked for, whatever the
        # ratio became after construction.
        qty = min(qty, intent.quantity)

        # `market_date`, never `ts.date()`. `ts` is UTC-aware and the UTC date
        # is already tomorrow from 20:00 Eastern, so an evening fill was priced
        # on the next session's schedule -- on 31 December that is next year's
        # FINRA rate, a day early, on a fill that moved money this year. The
        # market's date is Eastern, and a naive stamp raises rather than being
        # guessed at.
        sched = schedule_for(market_date(ts), commission=self.commission_per_contract,
                             venue_fee=self.venue_fee_per_contract)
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
                    venue=self.venue,
                )
            )

        status = (OrderStatus.FILLED if qty == intent.quantity
                  else OrderStatus.PARTIALLY_FILLED)
        order = PlacedOrder(
            order_id=order_id, idempotency_key=idempotency_key, status=status,
            intent=intent, submitted_at=ts, fills=fills, venue=self.venue,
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
