"""Broker interface.

One interface, three implementations: an internal simulator, an Alpaca paper
adapter, and later the operator's own paper account. The decision path above
this line is identical in all three, which is what the phrase "replica of a real
bot" has to mean if it is to mean anything.

Two behaviours are mandatory for every implementation, because they are what
make a crash recoverable:

* **Every submission carries a client-supplied idempotency key.** A retry after
  an unknown outcome must not create a second order.
* **``reconcile`` is authoritative.** After any crash, restart or network loss,
  the bot asks the venue what actually exists before it does anything else.
"""

from __future__ import annotations

import datetime as dt
from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from enum import StrEnum

from tbot.risk.order import OrderIntent

__all__ = ["Broker", "BrokerError", "Fill", "OrderStatus", "PlacedOrder"]


class BrokerError(RuntimeError):
    """A venue-side failure. Never swallowed, never retried blindly."""


class OrderStatus(StrEnum):
    CREATED = "created"
    SUBMITTED = "submitted"
    SUBMISSION_UNKNOWN = "submission_unknown"   # the state that prevents duplicates
    ACCEPTED = "accepted"
    PARTIALLY_FILLED = "partially_filled"
    FILLED = "filled"
    CANCELLED = "cancelled"
    REJECTED = "rejected"
    EXPIRED = "expired"


@dataclass(frozen=True, slots=True)
class Fill:
    occ_symbol: str
    quantity: int
    price: float
    fees: float
    filled_at: dt.datetime
    spread_at_fill: float | None = None
    repriced_estimate: float | None = None

    @property
    def divergence(self) -> float | None:
        """Fill against what the repricer expected.

        Tracked on every fill so simulator-versus-venue drift is measured
        continuously rather than discovered at graduation.
        """
        if self.repriced_estimate is None:
            return None
        return self.price - self.repriced_estimate


@dataclass(frozen=True, slots=True)
class PlacedOrder:
    order_id: str
    idempotency_key: str
    status: OrderStatus
    intent: OrderIntent
    submitted_at: dt.datetime
    fills: list[Fill] = field(default_factory=list)
    reject_reason: str | None = None

    @property
    def filled_quantity(self) -> int:
        return sum(f.quantity for f in self.fills)

    @property
    def leaves_quantity(self) -> int:
        return self.intent.quantity - self.filled_quantity

    @property
    def is_terminal(self) -> bool:
        return self.status in (
            OrderStatus.FILLED, OrderStatus.CANCELLED,
            OrderStatus.REJECTED, OrderStatus.EXPIRED,
        )

    @property
    def total_fees(self) -> float:
        return sum(f.fees for f in self.fills)


class Broker(ABC):
    """What every venue must provide."""

    @abstractmethod
    def submit(self, intent: OrderIntent, idempotency_key: str) -> PlacedOrder:
        """Place an order. Must be idempotent on ``idempotency_key``."""

    @abstractmethod
    def cancel(self, order_id: str) -> PlacedOrder: ...

    @abstractmethod
    def get_order(self, order_id: str) -> PlacedOrder | None: ...

    @abstractmethod
    def reconcile(self) -> list[PlacedOrder]:
        """Every order the venue believes exists.

        Called before the trading path is enabled after any restart. The bot
        trusts this over its own record, because the venue is authoritative
        about what was actually placed.
        """
