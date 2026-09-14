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

__all__ = [
    "VENUE_UNKNOWN",
    "Broker",
    "BrokerError",
    "Fill",
    "OrderStatus",
    "PlacedOrder",
    "VenueHealth",
]

VENUE_UNKNOWN = "unknown"
"""Provenance that was never recorded, stated rather than guessed.

Not a venue and never to be rendered as one. It is what a fill replayed off a
ledger written before the venue column existed reads as, and what a `Broker`
that has not named itself declares. The alternative -- defaulting an unlabelled
row to "simulator" -- is the exact failure this module's venue field exists to
prevent: a positive claim about where money moved, made on no evidence.
"""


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
    venue: str = "simulator"
    """Which venue executed this fill.

    Defaulted so that every historical fill replayed out of the ledger and every
    construction that predates a second venue stays valid -- the simulator was
    the only `Broker` when those were written, so "simulator" is the truth for
    them rather than a convenience.

    The default is compatibility. It is **not** a licence to omit the stamp: a
    venue that never names itself would silently inherit the paper venue's, and
    a fill whose provenance was never set must stay distinguishable from one
    that genuinely came from the simulator. Every implementation stamps this
    explicitly, and `VENUE_UNKNOWN` is what an unrecorded provenance reads as.
    """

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
    venue: str = "simulator"
    """Which venue this order was placed at. See `Fill.venue`."""
    venue_order_id: str | None = None
    """The venue's **own** identifier for this order, as it returned it.

    `order_id` is ours: deterministic, derived from the idempotency key, and
    meaningless to anybody else. Webull cancels and queries by its identifier,
    not ours, and a mapping held only in process memory dies with the process --
    which is precisely the moment `reconcile` needs it, because a restart is the
    one event that makes the venue's view and ours disagree.

    `None` while the venue has not issued one (a rejection before submission,
    the simulator, a replayed historical order). `None` means not known, never
    "there isn't one".
    """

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


@dataclass(frozen=True, slots=True)
class VenueHealth:
    """One liveness reading, taken by a real round trip against the venue.

    Deliberately **not** on the :class:`Broker` ABC. ``app._venue_status``
    decides what a venue is by asking whether it has a ``health`` method at all:
    a broker that has one is on the far side of a socket and can go away; a
    broker that has none *is this process*, and is reachable exactly when the
    loop asking the question is running. Putting ``health`` on the base class
    would erase that distinction and force the simulator to invent an answer --
    and the answer it would have to invent is "connected", which is the one
    claim that must never be made without evidence.

    This dataclass exists so the shape the loop already duck-types is written
    down in one place rather than agreed by three call sites, and so the halt in
    :func:`tbot.ops.health.venue_halt_reason` reads a type rather than a bag of
    attributes.

    ``connected`` is a claim and is only ever true on evidence of a completed
    round trip. A hostname that resolves, a socket that opens and an HTTP 200
    are none of them evidence: this repository has already paid for reading a
    200 as health, twice, on feeds whose newest content was a year old.
    """

    connected: bool
    """Did a real, non-mutating request complete and parse? Nothing weaker."""

    detail: str = ""
    """What the check saw, in the checker's own words."""

    checked_at: dt.datetime | None = None
    """When the round trip finished. Timezone-aware; a naive stamp is an error.

    ``None`` is possible only for a reading assembled by something that does not
    keep a clock, and a reading with no time on it is treated as **not evidence
    of reachability** by :func:`tbot.ops.health.venue_halt_reason`, because an
    undateable reading cannot be shown to be current.
    """

    balance: float | None = None
    """The venue's own reported balance, or ``None`` for not known.

    Never the mandate, and never zero-for-unknown. See
    :class:`tbot.web.api.VenueStatus`, which carries the same field and the same
    warning: the paper account holds about $1,000,000 against a $1,000 mandate.
    """

    account: str | None = None
    """The venue's account identifier, when it names one. Display only."""


class Broker(ABC):
    """What every venue must provide."""

    venue: str = VENUE_UNKNOWN
    """This venue's name, stamped onto every order and fill it produces.

    `VENUE_UNKNOWN` on the base class on purpose. An adapter that forgets to
    name itself then produces fills that say "unknown", which is true and
    visible, rather than inheriting the simulator's name and quietly filing live
    executions under the paper venue.
    """

    def set_cycle_budget(self, seconds: float) -> None:
        """How much of this cycle is left for the next ``submit``.

        Ignored by default, which is exactly right for a broker that does no
        I/O: the simulator answers in microseconds and has nothing to budget.

        It exists because a *remote* venue does. One submit against Webull is a
        place, some polls and a cancel, and at that SDK's own default timeouts
        that is about forty seconds -- against a 30-second engine deadline, a
        60-second cadence and a watchdog that declares a stall at 300. A constant
        ceiling inside the adapter would be the same mistake as a single account
        snapshot per tick: the quantity being budgeted moves *within* the tick,
        as each candidate is priced, gated and sent. So the engine tells the
        broker what is actually left, immediately before every submission, and
        an adapter that cannot finish inside it refuses before placing anything
        rather than running the cycle over.
        """
        return None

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
