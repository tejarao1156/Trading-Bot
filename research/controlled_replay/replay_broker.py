"""The paper venue for a controlled replay.

DESIGN-controlled-replay.md §3.7, §4.3: a `Broker` built, at runtime, as a
live subclass of *that arm's own* `tbot.broker.base.Broker`, so Python's own
ABC machinery enforces the interface for whichever SHA the arm happens to be
running (F11: the Broker ABC is a stable seam across all 27 SHAs checked).

This module never imports `tbot`, for the reason `fill_oracle`'s module
docstring gives: the harness that builds a `ReplayBroker` must not be pinned
to either arm's tree. The arm's own classes are handed in by the caller (the
arm runner, group G2, which has already imported that arm's own
`tbot.broker.base` on that arm's own `sys.path` -- H7) as an `ArmBrokerKit`.

Every fill actually comes from `fill_oracle.FillOracle`, which design §5 and
H8 both place in the orchestrator, never inside an arm process -- an arm must
never hold a byte stamped after its own clock. This broker's whole job is
translation: one arm's `OrderIntent` into a `fill_router` request, and the
`FillDecision` that comes back into that same arm's own `Fill` /
`PlacedOrder` shapes. Nothing here decides a price; `fill_router` is a
closure the caller builds, and in production it is the thing that talks to
the orchestrator over the pipe described in design §4.3 (`FILL?` / `FILL`).
"""

from __future__ import annotations

import datetime as dt
import hashlib
import math
from collections.abc import Callable
from dataclasses import dataclass
from dataclasses import replace as dataclass_replace

from research.controlled_replay.fill_oracle import (
    FillDecision,
    FillStatus,
    ReplayLeg,
    ReplayOrder,
    Side,
)

__all__ = ["REPLAY_VENUE", "ArmBrokerKit", "FillRouter", "build_replay_broker"]

REPLAY_VENUE = "replay"
"""The one venue name every replayed order and fill carries (design §3.7).

Never a real venue's name. `tbot.broker.base.Fill.venue` and `.PlacedOrder.venue`
both default to `"simulator"` for backward compatibility with rows written
before the field existed -- a Fill built here that forgot to stamp this
explicitly would silently claim the paper simulator executed a replayed
order, which is exactly what
`test_a_replayed_fill_carried_a_real_venues_name` exists to catch.
"""


@dataclass(frozen=True, slots=True)
class ArmBrokerKit:
    """The arm's own broker classes, handed in rather than imported.

    Every attribute is a class read out of *that arm's own*
    `tbot.broker.base` at the SHA it is running. Building `ReplayBroker` on a
    foreign class here -- HEAD's, say, while the arm runs an older SHA --
    would defeat the isolation group G2's seam probe exists to enforce; this
    dataclass is what makes "handed in, never imported" possible for this
    module specifically.
    """

    broker: type
    """`tbot.broker.base.Broker`. `ReplayBroker` is built as a live subclass
    of this class, so `isinstance(replay_broker, kit.broker)` holds inside
    the arm exactly as it would for any other adapter."""

    fill: type
    """`tbot.broker.base.Fill`."""

    placed_order: type
    """`tbot.broker.base.PlacedOrder`."""

    order_status: type
    """`tbot.broker.base.OrderStatus`: an enum with at least `ACCEPTED`,
    `FILLED`, `PARTIALLY_FILLED` and `CANCELLED` members."""

    broker_error: type
    """`tbot.broker.base.BrokerError`, raised on a venue-side failure."""

    venue_health: type | None = None
    """`tbot.broker.base.VenueHealth`, or `None` on an SHA that has none.
    `ReplayBroker.health` is defined only when this is supplied -- a broker
    with no `health` method is what `app._venue_status` already reads as
    "this process, not a socket that can go away" (see that class's own
    docstring), which is not true of a replay broker, so this is supplied
    whenever the arm's own module has it."""


FillRouter = Callable[[ReplayOrder], FillDecision]
"""What `ReplayBroker.submit` calls to get a fill decision.

Takes the already-translated `ReplayOrder` and returns a `FillDecision`.
Bound by the caller to whatever reaches the orchestrator's one shared
`FillOracle` -- in production, the pipe of design §4.3; in a test, the
oracle's own `decide` closed over a `market`."""


def _to_replay_order(order_id: str, intent, ts: dt.datetime) -> ReplayOrder:
    """One arm's `OrderIntent` -> this package's own `ReplayOrder`.

    Reads attributes only (`intent.legs`, `leg.quote.occ_symbol`, `leg.side`,
    `leg.ratio`, `intent.quantity`, `intent.limit_price`) -- it never imports
    the class those attributes belong to, which is what lets this module
    accept any arm's `OrderIntent` without being pinned to one.
    """
    legs = [
        ReplayLeg(
            occ_symbol=leg.quote.occ_symbol,
            side=Side.BUY if str(leg.side) == "buy" else Side.SELL,
            ratio=int(leg.ratio),
        )
        for leg in intent.legs
    ]
    meta = getattr(intent, "meta", None) or {}
    decision_source = meta.get("decision_source")
    return ReplayOrder(
        order_id=order_id,
        legs=legs,
        quantity=int(intent.quantity),
        limit_price=float(intent.limit_price),
        decided_at=ts,
        decision_source=decision_source,
    )


def build_replay_broker(
    kit: ArmBrokerKit,
    *,
    fill_router: FillRouter,
    starting_cash: float,
    clock: Callable[[], dt.datetime] | None = None,
    venue: str = REPLAY_VENUE,
):
    """Build one `ReplayBroker`, as a live subclass of `kit.broker`.

    `starting_cash` and every fill's cash effect (mirrors
    `SimulatedBroker.realised_cost`) are tracked so `health()` -- when
    `kit.venue_health` is supplied -- can answer with a real balance rather
    than an invented one (design §3.7: "`health()` answers connected, with
    the cash balance the `ReplayBroker` tracks").

    Deliberately has **no** `protect` or `resting_sell_on_contract` method,
    so a standing sell is inert here (design §3.7): those are not on the
    `Broker` ABC (`tbot.broker.base.Broker` only requires `submit`, `cancel`,
    `get_order` and `reconcile`), and `SimulatedBroker` -- the other
    in-process broker -- does not define them either.
    """
    if not (math.isfinite(starting_cash)):
        raise ValueError(
            f"build_replay_broker: starting_cash must be finite, got {starting_cash!r}")

    class ReplayBroker(kit.broker):
        def __init__(self) -> None:
            self.venue = venue
            self._kit = kit
            self._fill_router = fill_router
            self._clock = clock
            self._cash = float(starting_cash)
            self._orders: dict[str, object] = {}
            self._by_key: dict[str, str] = {}

        def _now(self) -> dt.datetime:
            return self._clock() if self._clock is not None else dt.datetime.now(dt.UTC)

        # ---------------------------------------------------------- broker
        def submit(self, intent, idempotency_key: str):
            if idempotency_key in self._by_key:
                # A retry after an unknown outcome returns the original
                # order, never a second one (mirrors `SimulatedBroker`,
                # CLAUDE.md §6 "every write is idempotent").
                return self._orders[self._by_key[idempotency_key]]

            order_id = "replay-" + hashlib.sha256(
                idempotency_key.encode()).hexdigest()[:16]
            ts = intent.submitted_at or self._now()
            if ts.tzinfo is None:
                raise ValueError(
                    "ReplayBroker.submit: intent.submitted_at is naive")

            replay_order = _to_replay_order(order_id, intent, ts)
            decision = self._fill_router(replay_order)

            fills = [
                self._kit.fill(
                    occ_symbol=f.occ_symbol,
                    quantity=f.quantity,
                    price=f.price,
                    fees=f.fees,
                    filled_at=f.filled_at,
                    spread_at_fill=f.spread_at_fill,
                    repriced_estimate=None,
                    venue=venue,
                    spread_estimated=False,
                )
                for f in decision.fills
            ]
            status = _status_for(self._kit.order_status, decision.status)
            order = self._kit.placed_order(
                order_id=order_id,
                idempotency_key=idempotency_key,
                status=status,
                intent=intent,
                submitted_at=ts,
                fills=fills,
                reject_reason=decision.reason,
                venue=venue,
            )
            self._record(order)
            self._cash += _cash_effect(order)
            return order

        def cancel(self, order_id: str):
            order = self._orders.get(order_id)
            if order is None:
                raise self._kit.broker_error(f"unknown order {order_id}")
            if order.is_terminal:
                return order
            cancelled = dataclass_replace(
                order, status=self._kit.order_status.CANCELLED)
            self._orders[order_id] = cancelled
            return cancelled

        def get_order(self, order_id: str):
            return self._orders.get(order_id)

        def reconcile(self):
            """Every order **this broker itself placed**, and nothing else.

            Design §3.7: "`reconcile()` returns only its own orders, so there
            is no discovery." A replay has no venue beyond this process to
            discover an order from.
            """
            return list(self._orders.values())

        # ------------------------------------------------------------ util
        def _record(self, order) -> None:
            self._orders[order.order_id] = order
            self._by_key[order.idempotency_key] = order.order_id

        if kit.venue_health is not None:
            def health(self):
                return kit.venue_health(
                    connected=True, detail="replay",
                    checked_at=self._now(), balance=self._cash,
                    account=REPLAY_VENUE,
                )

    return ReplayBroker()


def _status_for(order_status_cls, status: FillStatus):
    if status is FillStatus.CANCELLED:
        return order_status_cls.CANCELLED
    if status is FillStatus.PARTIALLY_FILLED:
        return order_status_cls.PARTIALLY_FILLED
    return order_status_cls.FILLED


def _cash_effect(order) -> float:
    """Total cash effect of an order, fees included, negative for a net debit.

    Mirrors `SimulatedBroker.realised_cost`, reimplemented locally (a few
    lines of arithmetic, not worth handing in through `ArmBrokerKit`) rather
    than imported, for the same reason as everything else in this module.
    """
    total = 0.0
    for f in order.fills:
        total -= f.price * 100.0 * f.quantity
        total -= f.fees
    return total
