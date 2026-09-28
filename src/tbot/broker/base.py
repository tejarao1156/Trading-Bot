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
import hashlib
import math
import re
from abc import ABC, abstractmethod
from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field
from enum import StrEnum
from typing import Any

from tbot.risk.order import OrderIntent

__all__ = [
    "SIMULATED_VENUES",
    "VENUE_UNKNOWN",
    "Broker",
    "BrokerError",
    "Fill",
    "OrderStatus",
    "PlacedOrder",
    "Protection",
    "ProtectionState",
    "VenueHealth",
    "number_of_row",
    "order_records",
    "protection_from_rows",
    "protection_state_for_word",
    "protective_client_order_id",
    "resting_sell_on",
    "state_of_row",
    "text_of_row",
]

VENUE_UNKNOWN = "unknown"
"""Provenance that was never recorded, stated rather than guessed.

Not a venue and never to be rendered as one. It is what a fill replayed off a
ledger written before the venue column existed reads as, and what a `Broker`
that has not named itself declares. The alternative -- defaulting an unlabelled
row to "simulator" -- is the exact failure this module's venue field exists to
prevent: a positive claim about where money moved, made on no evidence.
"""

SIMULATED_VENUES = frozenset({"simulator", "sim", "paper_sim", "backtest", "lab"})
"""Venues that were their own counterparty, in one place.

Defined here, beside :data:`VENUE_UNKNOWN`, because this module is a leaf for
the purpose: ``tbot.risk.portfolio`` (the live book) and
``tbot.storage.roundtrips`` (which imports the book) both need the list and
neither can import the other's home. ``roundtrips`` re-exports this very
object, so every existing ``from tbot.storage.roundtrips import
SIMULATED_VENUES`` still gets the *same* object, not an equal copy. There is no
second frozenset anywhere under ``src/`` and a test says so.

This set was once spelled out twice -- `web.api` held ``{"simulator"}`` and
`calibration.calibrate` held all five as a local -- so the API and the
calibrator could disagree about whether ``paper_sim`` was a real fill.

**Widening it is a money change.** It used to cost evidence only: a venue
wrongly called simulated lost a lesson, nothing more. Under Rule M (the $1,000
mandate counts real-venue fills only; DESIGN-webull-only-trades-2026-09-28
section 2) a fill whose venue is *positively* in this set is left out of the
book on a real desk's ledger. A real venue wrongly listed here would take real
money out of the mandate at the next restart. Add a name only for a venue that
is provably the bot's own counterparty, and pin the change with a test.

`test_the_simulator_venue_name_matches_the_broker` pins it against
`SimulatedBroker.venue` by EQUALITY as well as membership: membership alone was
satisfied by four names the broker has never used, so a rename could have
landed with the guard still green.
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

    spread_estimated: bool = False
    """Was ``spread_at_fill`` measured, or estimated after the fact?

    ``False`` on every fill this bot submitted, and that is the truth rather
    than a default: ``SimulatedBroker`` and ``WebullBroker._fills_from_row``
    both stamp the spread of the quote the decision was **priced against**,
    which is the book the order actually crossed.

    ``True`` only on a fill this process did not place and found at the venue.
    There is no way to recover the quote such a fill was priced against -- the
    order may have been worked by a process that is gone -- and
    ``Portfolio.apply_fill`` accumulates the day's friction only ``if
    fill.spread_at_fill``, so leaving it ``None`` silently zeroes R7's daily
    friction budget and the kill switch's friction term for that trade. Zero is
    the one answer that is certainly wrong and "unknown is not zero" forbids
    writing it, so the live chain's current quote for the same contract is used
    instead -- and this flag is what stops it ever being read back as the spread
    that was crossed. A modelled number must never be quoted as a recorded one.

    ``load_fills`` reads a NULL column as ``False``, and that is a proof rather
    than a default: no producer of an estimated spread existed before the column
    did, so every row written without it carries a measured spread.
    """

    fee_basis: str | None = None
    """Where ``fees`` came from: ``"venue_recorded"``, ``"modelled"`` or unset.

    Defaulted to ``None`` -- today's behaviour, unlabelled -- so every historical
    fill and every construction that predates this field stays valid. A producer
    that now distinguishes the two is expected to stamp one of the two strings
    explicitly; ``None`` after this field exists means the caller has not been
    updated to say which, not that the fee is unknown.

    A venue number and a modelled number are never blended inside one fill (see
    ``WebullBroker._fills_from_row``), and this is what lets a reader downstream
    tell the two apart without re-deriving which path priced the fee. CLAUDE.md
    §5: "Data provenance travels with every result and tiers are never blended."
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


def booked_delta(base: str, cumulative: float,
                 existing_keys: Iterable[str]) -> tuple[float, str] | None:
    """What a growing cumulative still owes, and the key to file it under.

    **One convention, three writers.** ``Portfolio.apply_order`` (the
    in-memory book), ``Engine._unbooked_deltas`` (venue rediscovery) and
    ``storage.trades.record_order`` (the ledger) each ask a different store
    "what is already booked under this base" -- ``Portfolio._seen_fills``, the
    live book's own keys, and the ``fill`` table's ``idempotency_key`` column
    respectively -- and must agree on the answer once they have it, or a
    fill applied under one qualifier and re-read under another either drops a
    remainder or books it twice (BLIND-RUN-REST2, survivor 101, and its
    review round's follow-on findings N1/N2). This owns only the part that
    must not drift between them.

    ``existing_keys`` is every key already recorded that starts with
    ``base`` -- a bare, pre-qualifier ``base`` itself, or a qualified
    ``"{base}:{n}"``. A bare key is read as the *whole* cumulative that was
    known when it was written, which is the conservative reading: it can
    only under-book a later, larger cumulative, never double-book one. This
    is what lets a ledger row written before this qualifier existed -- every
    fill on record before it did -- still count as "already booked" rather
    than being silently re-applied in full the next time its order is read.

    Returns ``None`` when there is nothing new (the ordinary case, and the
    one that must stay silent), otherwise ``(delta, key)`` where ``key`` is
    qualified by the cumulative this call brings the leg to -- so a further,
    larger cumulative is a different key again, and this same idempotency
    holds the next time too.
    """
    already = 0.0
    for key in existing_keys:
        if not (key == base or key.startswith(base + ":")):
            continue
        tail = key[len(base):]
        if tail == "":
            already = max(already, cumulative)
        else:
            try:
                already = max(already, abs(float(tail[1:])))
            except ValueError:
                continue
    delta = cumulative - already
    if delta <= 0:
        return None
    if float(delta).is_integer():
        delta = int(delta)
    return delta, f"{base}:{cumulative:g}"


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

    discovered: bool = False
    """Reconstructed from the venue's own record, not placed by this process.

    ``reconcile`` returns two kinds of order and the difference decides how a
    fill may be booked. An order this process placed comes back with the
    ``OrderIntent`` it was placed from and the engine's own idempotency key, so
    a fill off it collides with the submitted one by construction. An order the
    venue reports that this process has no record of -- everything, after a
    restart -- comes back with a **placeholder** intent: the contract and the
    filled quantity and the average price are the venue's and are real, and the
    limit price and the quantity on the intent were filled in so the dataclass
    could be built at all. Nothing may price off the intent of a discovered
    order.

    Its ``idempotency_key`` is synthetic too -- derived from the venue's client
    order id, not from the decision the order was made under -- so a discovered
    fill's book key has to be resolved through the ledger before it can be
    trusted to collide with the submitted one. See
    ``Engine._fill_key_base``.
    """

    @property
    def filled_quantity(self) -> int:
        """The **signed** sum of the fills: a sell that filled 3 reads ``-3``.

        Signed because :attr:`Fill.quantity` is -- the simulator and the Webull
        adapter both book a sell as ``-n`` -- and its readers in the adapter
        already take ``abs()``. It is not a count of the order filled: on a 1x1
        spread it sums ``+1`` and ``-1`` to zero. For "how much of the order
        filled" use :attr:`filled_units`, and for "how much is left"
        :attr:`leaves_quantity`; both count in units of the order.
        """
        return sum(f.quantity for f in self.fills)

    @property
    def filled_units(self) -> int:
        """Units of the order filled. Never negative; not capped at the order.

        Counted per leg, unsigned and divided by the leg's ratio, and a combo is
        filled only as far as its least-filled leg: part of a combo is not a
        whole one. A filled 1x1 spread is ``1`` and a SELL of 2 that filled one
        contract is ``1`` -- where :attr:`filled_quantity` reads ``0`` and
        ``-1`` (BLIND-RUN-REST #67). Not capped, so a venue that reports more
        than was ordered is visible here rather than rounded away.
        """
        traded: dict[str, int] = {}
        for f in self.fills:
            traded[f.occ_symbol] = traded.get(f.occ_symbol, 0) + abs(f.quantity)
        return min((traded.get(leg.quote.occ_symbol, 0) // max(leg.ratio, 1)
                    for leg in self.intent.legs), default=0)

    @property
    def leaves_quantity(self) -> int:
        """Units of the order not yet filled. Never negative, never above it.

        Was ``intent.quantity - filled_quantity`` over the signed sum, so a SELL
        for 3 that filled 1 reported 4 still working and a filled 1x1 spread
        reported all of itself still working (BLIND-RUN-A #29). Now the order
        less :attr:`filled_units`, floored at zero.
        """
        return max(self.intent.quantity - self.filled_units, 0)

    @property
    def is_terminal(self) -> bool:
        return self.status in (
            OrderStatus.FILLED, OrderStatus.CANCELLED,
            OrderStatus.REJECTED, OrderStatus.EXPIRED,
        )

    @property
    def total_fees(self) -> float:
        return sum(f.fees for f in self.fills)


class ProtectionState(StrEnum):
    """What the venue says about a position's standing sell, right now.

    Five words rather than a bool, because "there is no protective order" and
    "we could not find out whether there is one" license opposite actions and
    have already been confused once in this repository: ``reconcile`` had to be
    made to *raise* rather than return an empty list, because "returning an
    empty list on a network error would declare the venue empty, and on the
    first cycle of a process that opens the desk on no evidence".

    The protective order inverts the stakes of that mistake. Here the empty
    answer does not open a position, it says *this position is naked*, and the
    only sane response to that is to place a sell -- on top of the one that is
    very possibly already resting. One long contract with two sells against it
    is a naked short after the first one fills, which is the single worst
    outcome this feature can produce and is strictly worse than the unprotected
    position it was trying to fix. So ``NONE`` is a positive finding, reachable
    only from a read that actually answered, and everything else that could go
    wrong lands on ``UNKNOWN``.
    """

    NONE = "none"
    """The venue answered, and it is holding no order under this id.

    A claim, not a default. It is the one state that licenses placing an order.
    """

    WORKING = "working"
    """An order under this id is resting at the venue, or on its way to or from.

    Includes a partial fill -- the remainder is still long and still resting --
    and includes ``PENDING_CANCEL``, because an order being withdrawn is an
    order that can still fill and must not be joined by a second one.
    """

    FILLED = "filled"
    """The standing sell executed. The position is closed, or closing.

    Distinct from ``TERMINAL`` on purpose: this one means the shares are gone
    and the engine has a fill to book, while ``TERMINAL`` means the protection
    is gone and the shares are not.
    """

    TERMINAL = "terminal"
    """Cancelled, rejected or expired -- finished without selling anything.

    The dangerous state, and the reason it is not folded into ``FILLED``: a
    position whose stop was rejected at 09:31 looks exactly like a protected one
    to anything that only asks "was an order placed?".
    """

    UNKNOWN = "unknown"
    """The question could not be answered on this cycle.

    A timeout, a skipped read, a row whose status word this code has never seen.
    Never "no". Downstream may not place, amend or cancel on this state; it may
    only try again and say so.
    """


# The venue's own words for an order's state, as far as protection cares.
#
# **Deliberately a second copy** of ``webull._TERMINAL_STATUS`` and
# ``webull._WORKING_STATUS``, which this module cannot import: ``base`` is what
# every adapter imports, and an adapter import here would be a cycle. Two
# vocabularies for one venue is exactly how a status word quietly changes
# meaning, so the duplication is held in place by a test rather than by memory
# -- ``test_the_protection_words_never_drift_from_the_adapters`` fails the build
# the day the adapter learns a word this table does not know.
#
# A word that is *not* in this table is not an error and is not "working": see
# :func:`protection_state_for_word`.
_PROTECTION_STATE_BY_WORD: dict[str, ProtectionState] = {
    "FILLED": ProtectionState.FILLED,
    "CANCELLED": ProtectionState.TERMINAL,
    "CANCELED": ProtectionState.TERMINAL,
    "CANCELLED_ALL": ProtectionState.TERMINAL,
    "FAILED": ProtectionState.TERMINAL,
    "REJECTED": ProtectionState.TERMINAL,
    "EXPIRED": ProtectionState.TERMINAL,
    "SUBMITTED": ProtectionState.WORKING,
    "ACCEPTED": ProtectionState.WORKING,
    "PENDING": ProtectionState.WORKING,
    "PENDING_SUBMIT": ProtectionState.WORKING,
    "PENDING_CANCEL": ProtectionState.WORKING,
    "QUEUED": ProtectionState.WORKING,
    "NEW": ProtectionState.WORKING,
    "WORKING": ProtectionState.WORKING,
    "PARTIAL FILLED": ProtectionState.WORKING,
    "PARTIAL_FILLED": ProtectionState.WORKING,
    "PARTIALLY_FILLED": ProtectionState.WORKING,
}

_PROTECTION_ID_FIELDS = ("client_order_id", "clientOrderId")
_PROTECTION_STATUS_FIELDS = ("order_status", "status", "orderStatus")
_PROTECTION_STOP_FIELDS = ("stop_price", "stopPrice", "aux_price", "auxPrice")
_PROTECTION_LIMIT_FIELDS = ("limit_price", "limitPrice", "lmt_price", "lmtPrice")
_PROTECTION_QTY_FIELDS = ("quantity", "total_quantity", "totalQuantity",
                          "order_quantity", "orderQuantity", "qty")
"""Where a protective order's own numbers might be, in the venue's spelling.

Candidates rather than a field, and that is the honest shape of what is known:
**no order of any type has ever been placed through this repository's venue
adapter**, so the row a resting STOP_LOSS_LIMIT produces has never been seen.
The option order types are documented -- LIMIT, STOP_LOSS, STOP_LOSS_LIMIT,
with MARKET and TRAILING_STOP_LOSS unsupported and a sell restricted to DAY --
but *documented is not measured*, and the installed SDK is no help either: its
typed order-type enum sits on the deprecated v1 path while the v3 path this repo
uses is a dict passthrough that validates nothing.

The filled-quantity spellings are deliberately absent. This is the size of the
order the venue is working, not of what it has done, and reading one as the
other would say a resting stop protects zero contracts.
"""


@dataclass(frozen=True, slots=True)
class Protection:
    """One reading of a position's standing sell, taken at one moment.

    **Why a venue-resident order exists at all.** Every exit in
    ``tbot.risk.exits`` is a rule this process evaluates in memory, once a
    cycle. Nothing closes a position if the process is not running: not a crash,
    not a deploy, not a laptop that sleeps. The position simply stays open, and
    the affordable universe this bot trades decays 9% to 94% a day -- half the
    premium gone to time alone in 0.5 to 5.3 days, before any adverse move --
    towards an expiry that is worthless, because every contract under the $150
    cap is out of the money. The standing sell is the one exit that does not
    need us alive.

    **This is a reading, not a record.** It says what the venue reported at
    ``read_at`` and nothing about what it will report next. Nothing may be
    cached off it across cycles: the engine re-reads, every cycle, in the same
    breath as ``reconcile``, because the venue is authoritative about what
    exists.

    Absent numbers are ``None`` throughout. There is no field in here that
    reads zero for "not known" -- an unknown bid size read as zero once made
    every order in this system unfillable, and the same error against a stop
    price would be a claim that the position is to be sold at nothing.
    """

    client_order_id: str
    """The id this protection is asked about. See
    :func:`protective_client_order_id`; it is a function of the position, so the
    same position produces the same id on every cycle and after every restart.
    """

    state: ProtectionState

    stop_price: float | None = None
    """The stop the venue says is resting, or ``None`` for not read.

    ``None`` on every ``UNKNOWN`` reading by construction, and ``None`` whenever
    the row carried no parseable number. A zero read out of a row is treated as
    absent rather than as a price: no option stop is $0, and a venue that spells
    "no value" as "0" must not be able to hand a ratchet a number to compare
    against.
    """

    limit_price: float | None = None
    """The limit the stop converts to when it triggers, same rules as above.

    A STOP_LOSS_LIMIT and not a STOP_LOSS because this venue does not accept a
    market order on an option at all, and because an unbounded exit on a book
    whose options under $0.25 have a median spread of 100% of mid is not a
    protective order, it is a donation.
    """

    quantity: int | None = None
    """Contracts the resting order covers, or ``None`` for not read.

    ``None`` and never 0. Zero would say "this order protects nothing", which is
    indistinguishable from a partially-covered position and invites a second
    sell -- and it is the *quantity* comparison, not the existence check, that
    tells the engine whether a protection still covers the whole position after
    a partial exit.
    """

    venue: str = VENUE_UNKNOWN
    """Whose book this was read from. See :attr:`Fill.venue` for why not a
    default that names the simulator."""

    read_at: dt.datetime | None = None
    """When the venue answered. Timezone-aware; a naive stamp is an error.

    ``None`` only for a reading assembled by something with no clock, and such a
    reading is not evidence that anything is standing at the venue now -- the
    same rule :attr:`VenueHealth.checked_at` carries, for the same reason.
    """

    def __post_init__(self) -> None:
        if self.read_at is not None and self.read_at.tzinfo is None:
            raise ValueError(
                "Protection.read_at is naive; a reading with no zone cannot be "
                "shown to be current")
        for name in ("stop_price", "limit_price"):
            value = getattr(self, name)
            if value is None:
                continue
            if not math.isfinite(value) or value <= 0:
                raise ValueError(
                    f"Protection.{name}={value!r}: a price is a positive finite "
                    f"number or None. Unknown is not zero.")
        if self.quantity is not None and self.quantity <= 0:
            raise ValueError(
                f"Protection.quantity={self.quantity!r}: a protective order "
                f"covers contracts or is not known. Zero is neither.")

    @property
    def is_protected(self) -> bool:
        """Is a sell standing at the venue right now, on this evidence?

        ``True`` for ``WORKING`` alone. Not for ``UNKNOWN``, which is the whole
        point of having the state: an unreadable venue is not a protected
        position, it is an unanswered question, and the caller that wants to
        know whether it may *place* one must ask
        :attr:`may_place`, which is not this and is not its negation.
        """
        return self.state is ProtectionState.WORKING

    @property
    def may_place(self) -> bool:
        """May a protective order be placed for this position now?

        ``True`` for ``NONE`` and ``TERMINAL`` only -- the two states in which
        the venue has positively said that nothing is resting under this id.
        Deliberately **not** ``not is_protected``: ``UNKNOWN`` answers ``False``
        to both, because the action that follows "I could not tell" must be to
        ask again, never to add a second sell to a position that may already
        have one.
        """
        return self.state in (ProtectionState.NONE, ProtectionState.TERMINAL)


def protective_client_order_id(venue: str, occ_symbol: str,
                               opened_at: dt.datetime, gen: int = 0) -> str:
    """The id one **generation** of a position's standing sell is placed under.

    ``sha256("protect|{venue}|{occ_symbol}|{opened_at}|g{gen}")``, first 32 hex
    characters -- the shape :func:`tbot.broker.webull.client_order_id` already
    uses, and the shape the SDK's own samples use.

    **Why a generation, and why it was not here from the start.** ``gen`` starts
    at 0 and is meant to advance by exactly one on every *placement* of a new
    standing sell for this position -- never on a ratchet, which amends the
    order this same id already names (F4: a replace keeps the id). Before this
    parameter existed the id was one fixed digest for the position's whole
    life, and the only place that mattered was the one path that reuses it: an
    exit that cancels the resting stop and then, next cycle, places a fresh one
    to cover the position again computed the *same 32 characters* it had just
    asked the venue to forget -- reusing a client order id Webull's own
    documentation states "must be unique per account". Whether the venue
    actually refuses that reuse has never been observed (F3); this parameter
    removes the dependency on the answer, by giving every placement its own
    identity regardless. Test named after the mistake:
    ``test_a_cancelled_protective_id_was_reused_and_the_venue_refused_it``.

    Advancing ``gen`` is the caller's job, not this function's -- it stays a
    pure digest of its four arguments, with no counter, no clock and no state
    of its own, for the same reason the id had none of those before: a process
    that restarts and rebuilds its book from the ledger must compute the same
    32 characters for the generation it believes is resting, and a function
    that remembered its own last value could not survive that restart.

    What is *not* in it beyond the generation is the point of it:

    * **No price.** A protective stop ratchets as the position moves in our
      favour, and a ratchet must amend or replace this order rather than add to
      it. An id with the stop in it would compute a new value at every ratchet,
      find nothing resting under it, and place a second sell -- two sells
      against one long contract, the second naked the moment the first fills.
      This is why the ordinary order id, which digests an idempotency key that
      *does* embed the limit price, cannot be reused here.
    * **No uuid.** The SDK samples reach for ``uuid.uuid4().hex``, which cannot
      refuse a duplicate: a lost response on one cycle and the same position
      examined on the next places a second order. Everything else in this
      digest comes from the position, so a process that restarts and rebuilds
      its book from the ledger computes the same 32 characters for a given
      generation and finds its own order waiting.

    The restart path is what fixes the input spellings. ``opened_at`` reaches
    this function either from a live fill or from ``trades.py``, which writes
    ``filled_at.isoformat()`` and reads it back with ``fromisoformat`` -- a
    round trip that preserves the offset and the microseconds exactly, so the
    digest survives it. Two consequences follow and both are enforced here:

    * A naive ``opened_at`` **raises**. It is already an error under this
      repository's first rule, and it is a worse one here than usual: the digest
      is of the *spelling*, so a naive stamp that is later read back as Eastern
      hashes differently and the position silently acquires a second identity
      and a second sell.
    * An OCC symbol is stripped of the padding an older ledger row may still
      carry, because ``webull._resolve_contract`` already settled that padding
      is layout rather than part of a root (it compares against
      ``occ.replace(" ", "")``). One contract, one id.

    **The one representation this cannot defend against** is the same instant
    handed in spelled in two different zones: ``11:00-04:00`` and ``15:00+00:00``
    are one moment and two digests. Every caller must pass the position's own
    ``opened_at`` rather than a converted copy of it, and the standing-sell
    placement path additionally refuses to place when the venue is already
    holding *any* sell against the contract, which is the defence that does not
    depend on getting this right.

    ``gen`` must be a non-negative integer -- a negative one is not a
    generation that could ever have been placed, and letting it through would
    silently digest whatever ``str(gen)`` happens to produce.
    """
    if opened_at.tzinfo is None or opened_at.utcoffset() is None:
        raise ValueError(
            "protective_client_order_id: opened_at is naive. A protective "
            "order's identity is a digest of this stamp's spelling, so an "
            "unzoned one would give the same position two identities -- and "
            "two standing sells.")
    occ = "".join(occ_symbol.split()).upper()
    name = venue.strip()
    if not occ or not name:
        raise ValueError(
            f"protective_client_order_id: venue={venue!r} occ_symbol="
            f"{occ_symbol!r}; an id built from a blank would be shared by every "
            f"position that is also missing one")
    gen_i = int(gen)
    if gen_i < 0:
        raise ValueError(
            f"protective_client_order_id: gen={gen!r} is negative; a "
            f"generation counts placements and cannot go backwards")
    key = f"protect|{name}|{occ}|{opened_at.isoformat()}|g{gen_i}"
    return hashlib.sha256(key.encode()).hexdigest()[:32]


def protection_state_for_word(word: str | None) -> ProtectionState | None:
    """One venue status word, or ``None`` for a word this code has never seen.

    ``None`` rather than a guess. ``webull._TERMINAL_STATUS`` resolves an
    unfamiliar word to *working* and explains the asymmetry it is buying: the
    cost is one wasted cancel, and a word we do not know can never be turned
    into a fill. The protective path needs the same asymmetry pointed the same
    way -- never towards "nothing is there" -- but it cannot reuse the same
    answer, because "working" here would let a ratchet amend an order whose
    state is not actually understood. So the unseen word becomes
    :attr:`ProtectionState.UNKNOWN` at the call site, which neither places nor
    amends nor cancels anything.
    """
    if word is None:
        return None
    return _PROTECTION_STATE_BY_WORD.get(word.strip().upper().replace("-", "_"))


def _protection_text(row: Mapping[str, Any], fields: Iterable[str]) -> str | None:
    """The first field that holds a non-blank string, or ``None``.

    The same two readers as ``webull._text`` and ``webull._number``, written
    again because ``base`` may not import an adapter. When the adapter is next
    opened it should import these instead; two parsers for one venue's rows is
    the shape of a bug that only shows up on the row nobody tested.
    """
    for f in fields:
        v = row.get(f)
        if v is None:
            continue
        s = str(v).strip()
        if s:
            return s
    return None


def _protection_number(row: Mapping[str, Any],
                       fields: Iterable[str]) -> float | None:
    """A positive finite number, or ``None``. Never 0.0, and never negative.

    Zero is the reading this refuses hardest. The venue sends its numbers as
    strings; an empty one, an unparseable one and a literal ``"0"`` are all
    "this row does not tell you the stop", and the only one of the three that
    would slip past a naive parser is the one that then looks like a price.
    """
    for f in fields:
        v = row.get(f)
        if v is None or v == "":
            continue
        try:
            n = float(str(v).strip())
        except (TypeError, ValueError):
            continue
        if math.isfinite(n) and n > 0:
            return n
    return None


# Which finding wins when the venue reports the same id more than once.
#
# It should not happen -- one id, one order -- and the ordering is what this
# code does when it happens anyway rather than a design. A resting order
# outranks everything, because the answer that must never be produced from a
# list containing a live order is "nothing is standing there". An unreadable row
# outranks a finished one for the same reason: it *might* be resting. FILLED
# outranks TERMINAL because a fill is a fact about the position and a
# cancellation is only a fact about an order.
_PROTECTION_PRECEDENCE = (
    ProtectionState.WORKING,
    ProtectionState.UNKNOWN,
    ProtectionState.FILLED,
    ProtectionState.TERMINAL,
)



_PROTECTION_SIDE_FIELDS = ("side", "orderSide", "order_side", "action")
_PROTECTION_LEG_FIELDS = ("legs", "orders", "childOrders", "child_orders")
_PROTECTION_ROOT_FIELDS = ("symbol", "ticker", "underlying", "root")
_PROTECTION_STRIKE_FIELDS = ("strike_price", "strikePrice", "strike")
_PROTECTION_EXPIRY_FIELDS = ("option_expire_date", "optionExpireDate",
                             "expiry", "expiration_date")
_PROTECTION_RIGHT_FIELDS = ("option_type", "optionType", "right", "putCall")

_OPEN_WORDS = frozenset({
    ProtectionState.WORKING, ProtectionState.UNKNOWN})


def resting_sell_on(occ_symbol: str, rows: Any, *, ok: bool) -> bool | None:
    """Is the venue holding **any** sell against this contract?

    ``True`` yes, ``False`` read successfully and none, ``None`` not readable.

    This is the backstop :func:`protective_client_order_id` names, and it exists
    because matching on that id is matching on a *spelling*. Two things defeat
    a spelling, and the first is admitted in that docstring: one instant handed
    in as ``11:00-04:00`` and as ``15:00+00:00`` digests to two different ids;
    and a venue row carrying our own id under a field name outside
    ``_PROTECTION_ID_FIELDS`` reads as no match at all. Either yields
    ``state=NONE``, ``may_place=True``, and a second full-size sell against a
    position that can only be sold once.

    Two resting sells on a one-lot is a naked short this codebase cannot close:
    ``Portfolio.apply_fill`` refuses the second sale, so the venue and the book
    diverge permanently and silently. It is the failure that killed all four of
    the designs considered before this one, and it must not depend on getting a
    field name right.

    So this asks the cruder question no spelling can dodge, and it is
    deliberately **asymmetric**: a false positive costs one skipped protective
    order and is reported; a false negative is a naked short. When a row cannot
    be parsed at all it counts as a sell.

    ``ok`` is whether the open-order list was genuinely read. An unread book is
    not an empty one -- returning "nothing is resting" on a network error would
    declare the venue empty, which is the same rule ``reconcile`` and
    :func:`protection_from_rows` already hold.
    """
    if not ok or rows is None:
        return None
    want = (occ_symbol or "").replace(" ", "").strip().upper()
    if not want:
        raise ValueError("resting_sell_on: a blank contract would match "
                         "whatever the venue happens to be missing")

    for row in rows:
        if not isinstance(row, Mapping):
            return True          # unparseable is a sell, by the rule above
        state = state_of_row(row)
        if state is not None and state not in _OPEN_WORDS:
            continue             # filled, cancelled, rejected: not resting
        if not (_row_touches(row, want) or _contract_unknown(row, want)):
            continue
        if _row_is_sell(row):
            return True
    return False


_OCC_SHAPE = re.compile(r"[A-Z0-9]{1,6}\d{6}[CP]\d{8}")
_PROTECTION_INSTRUMENT_FIELDS = ("instrument_type", "instrumentType")
_NOT_AN_OPTION = frozenset({"EQUITY", "STOCK", "ETF"})


def _contract_unknown(row: Mapping[str, Any], want: str) -> bool:
    """Might this row be resting on ``want``, for want of reading its contract?

    The half of the docstring's rule -- "when a row cannot be parsed at all it
    counts as a sell" -- that was only ever kept for a row that was not a
    Mapping. A Mapping whose contract could not be rebuilt (an expiry spelled
    ``09/25/2026``, a leg with no strike, an ``orders`` that is not a list)
    failed :func:`_row_touches` and was skipped before its side was read: the
    false negative that licenses a second sell on the lot (BLIND-RUN-A #22).

    ``True`` when an option leg in the row could not be rebuilt, or when no
    contract could be read off the row at all. Two things still rule a row out,
    because each is a positive statement and not a failure to read: a root that
    is not this contract's root, and an instrument type that says the order is
    not an option. Without them one unreadable sell of shares, or of another
    underlying's options, would hold every exit on this book for as long as it
    rested -- a false positive with no bound, which the asymmetry was never a
    licence for.
    """
    records = order_records(row)
    named = False
    unbuilt = False
    for rec in records:
        if _leg_occ(rec) is not None or _OCC_SHAPE.fullmatch(
                _squeeze(_protection_text(rec, ("symbol",)))):
            named = True
        elif any(_protection_text(rec, f) is not None for f in (
                _PROTECTION_STRIKE_FIELDS, _PROTECTION_EXPIRY_FIELDS,
                _PROTECTION_RIGHT_FIELDS)):
            unbuilt = True       # an option leg this code could not rebuild
    if not unbuilt:
        if named:
            return False         # every contract in it was read, and not ours
        kinds = {_squeeze(_protection_text(r, _PROTECTION_INSTRUMENT_FIELDS))
                 for r in records} - {""}
        if kinds and kinds <= _NOT_AN_OPTION:
            return False         # the venue says it is not an option order
    if _OCC_SHAPE.fullmatch(want) is None:
        return True
    roots = {_squeeze(_protection_text(r, (f,)))
             for r in records for f in _PROTECTION_ROOT_FIELDS} - {""}
    roots = {r for r in roots if not _OCC_SHAPE.fullmatch(r)}
    return not roots or want[:-15] in roots


def _squeeze(text: str | None) -> str:
    """Upper case, spaces gone: the one spelling contract fields compare in."""
    return (text or "").replace(" ", "").strip().upper()


def _row_is_sell(row: Mapping[str, Any]) -> bool:
    """Does this row sell? Anything unreadable counts as yes.

    Every record the row nests is consulted, not the outermost one and its
    immediate children, because this venue puts ``side`` one level down and the
    contract two -- see :func:`order_records`. A row whose nesting was not
    walked named no side at all, which this function already read as "cannot
    rule it out"; the loss was upstream, in :func:`_row_touches`.
    """
    words = [(_protection_text(rec, _PROTECTION_SIDE_FIELDS) or "").upper()
             for rec in order_records(row)]
    if any("SELL" in w for w in words):
        return True
    # A buy wherever the side was named at all is a buy. A row that names no
    # side anywhere cannot be ruled out, so it counts as a sell.
    return not any("BUY" in w for w in words)


def _protection_legs(row: Mapping[str, Any]) -> list[Mapping[str, Any]]:
    """The order records this one record nests directly beneath it.

    Every leg-shaped field rather than the first list found, because a venue
    row can carry both the sub-order list it wraps and the legs under it, and
    stopping at the first container is how :func:`_row_touches` came to find no
    contract on a row that named one perfectly well.
    """
    out: list[Mapping[str, Any]] = []
    for name in _PROTECTION_LEG_FIELDS:
        raw = row.get(name)
        if isinstance(raw, list):
            out.extend(x for x in raw if isinstance(x, Mapping))
        elif isinstance(raw, Mapping):
            out.append(raw)
    return out


_PROTECTION_NEST_DEPTH = 3
"""How far into a venue row this module will look for an order's own fields.

Three levels of nesting below the row, because the shape measured against the
live account on 2026-09-21 is two -- ``row`` -> ``row["orders"][0]`` ->
``...["legs"][0]`` -- and one spare is the allowance for a venue that wraps a
combo one deeper.

**Bounded rather than walked to exhaustion.** A row is untrusted input off a
socket. A self-referential or pathologically deep payload must cost a fixed
number of dictionary lookups, not the cycle: this repository has already had
one stage eat a 60-second budget, and "a cycle never raises" means a payload
that hangs the walk is a stage that never records anything at all.
"""

_PROTECTION_MAX_RECORDS = 64
"""And a ceiling on how many records one row may contribute, for the same
reason. A single-leg option order produces three; a four-leg combo with two
sub-orders produces eleven. Sixty-four is far past anything this venue sends
and still a constant."""


def order_records(row: Mapping[str, Any]) -> list[Mapping[str, Any]]:
    """The row, then every order record nested under it. Outermost first.

    **This walker is the fix for the defect that blocked every exit on
    2026-09-21.** Read off the live paper account at 19:13 ET that evening,
    ``list_order_open``, ``list_order_history`` and ``get_order_detail`` all
    answer rows shaped::

        {"client_order_id": "2ed13b15e320720bb1151ee8980d6f54",
         "combo_type": "NORMAL",
         "orders": [{"symbol": "TSLA", "side": "SELL", "status": "SUBMITTED",
                     "order_type": "STOP_LOSS_LIMIT",
                     "limit_price": "0.38", "stop_price": "0.43",
                     "total_quantity": "1",
                     "legs": [{"symbol": "TSLA", "option_type": "CALL",
                               "strike_price": "402.50",
                               "option_expire_date": "2026-09-25",
                               "quantity": "1"}]}]}

    -- the client order id at the top and **every field that says what the order
    is one level down, with the contract itself two.** Every reader in this
    module and in the Webull adapter read the top level only. So
    :func:`protection_from_rows` matched the id, found no status word beside it
    and answered ``UNKNOWN`` for ever; :func:`resting_sell_on` found no
    contract, answered ``False``, and that answer is the one that licenses a
    second sell on a lot that can only be sold once.

    Two details of the shape are what defeated the earlier readers and are why
    this returns *records* rather than *legs*:

    * the intermediate ``orders`` record carries ``symbol: "TSLA"`` -- the bare
      root -- and **not one option field**. A reader that asked "does this
      record name part of a contract" got yes from the root and then failed the
      whole row on the missing strike.
    * the leg carries ``quantity`` while the order carries ``total_quantity``,
      so which level answers a question matters and cannot be flattened away.

    Hence the ordering: **the row first, then what is nested, breadth first.** A
    field the venue puts at the top level wins over the same field one level
    down, because the top level is the order and the nesting is how this one
    venue spells it. The walk is bounded by :data:`_PROTECTION_NEST_DEPTH` and
    :data:`_PROTECTION_MAX_RECORDS`, and de-duplicated by identity so a row that
    contains itself costs a fixed number of lookups.
    """
    return [rec for rec, _parent in _records_with_parents(row)]


def _records_with_parents(
        row: Mapping[str, Any]) -> list[tuple[Mapping[str, Any], int]]:
    """:func:`order_records`, each with the index of the record it sits under.

    The same walk -- same order, same bounds, same de-duplication -- because it
    *is* that walk; ``-1`` is the row's own parent. The parent is what lets
    :func:`protection_from_rows` read a record's numbers from its own lineage
    rather than from whichever sibling happened to be listed first.
    """
    out: list[tuple[Mapping[str, Any], int]] = [(row, -1)]
    seen = {id(row)}
    frontier = [0]
    for _ in range(_PROTECTION_NEST_DEPTH):
        nxt: list[int] = []
        for at in frontier:
            for child in _protection_legs(out[at][0]):
                if id(child) in seen:
                    continue
                seen.add(id(child))
                out.append((child, at))
                nxt.append(len(out) - 1)
                if len(out) >= _PROTECTION_MAX_RECORDS:
                    return out
        if not nxt:
            break
        frontier = nxt
    return out


def text_of_row(row: Mapping[str, Any], fields: Iterable[str]) -> str | None:
    """:func:`_protection_text`, reaching into the row's nested records."""
    names = tuple(fields)
    for rec in order_records(row):
        value = _protection_text(rec, names)
        if value is not None:
            return value
    return None


def number_of_row(row: Mapping[str, Any],
                  fields: Iterable[str]) -> float | None:
    """:func:`_protection_number`, reaching into the row's nested records."""
    names = tuple(fields)
    for rec in order_records(row):
        value = _protection_number(rec, names)
        if value is not None:
            return value
    return None


def state_of_row(row: Mapping[str, Any]) -> ProtectionState | None:
    """This row's state, read from the row and everything nested inside it.

    ``None`` only when **no** record anywhere in the row carries a status word
    at all. A word that was found and not recognised is ``UNKNOWN``, never
    ``None`` and never "working": a caller has to be able to tell "the venue
    said nothing" from "the venue said something this code has not seen", and
    neither of them may be read as "nothing is resting there".

    When records disagree -- which one order should never produce -- the answer
    is :data:`_PROTECTION_PRECEDENCE`, the same ordering
    :func:`protection_from_rows` uses for duplicate rows and for the same
    reason: the answer that must never come out of a structure containing a live
    order is "it is finished".
    """
    seen: list[ProtectionState] = []
    for rec in order_records(row):
        word = _protection_text(rec, _PROTECTION_STATUS_FIELDS)
        if word is None:
            continue
        seen.append(protection_state_for_word(word) or ProtectionState.UNKNOWN)
    if not seen:
        return None
    for state in _PROTECTION_PRECEDENCE:
        if state in seen:
            return state
    return ProtectionState.UNKNOWN


def _row_touches(row: Mapping[str, Any], want: str) -> bool:
    """Does this row name the contract ``want``, however it spells it?

    Every record the row nests, because the contract is two levels down in the
    shape this venue actually sends. Measured before the walk existed: all three
    live ``STOP_LOSS_LIMIT`` rows answered ``False`` here, so
    :func:`resting_sell_on` reported no sell resting against contracts that had
    one -- the false negative its own docstring calls a naked short.
    """
    for rec in order_records(row):
        text = _protection_text(rec, ("occ_symbol", "occSymbol", "symbol"))
        if text and text.replace(" ", "").strip().upper() == want:
            return True
        if _leg_occ(rec) == want:
            return True
    return False


def _leg_occ(leg: Mapping[str, Any]) -> str | None:
    """The OCC symbol a leg describes, rebuilt from its parts."""
    direct = _protection_text(leg, ("occ_symbol", "occSymbol"))
    if direct:
        return direct.replace(" ", "").strip().upper()
    root = _protection_text(leg, _PROTECTION_ROOT_FIELDS)
    strike = _protection_number(leg, _PROTECTION_STRIKE_FIELDS)
    expiry = _protection_text(leg, _PROTECTION_EXPIRY_FIELDS)
    right = (_protection_text(leg, _PROTECTION_RIGHT_FIELDS) or "").upper()
    if not (root and strike and expiry and right):
        return None
    letter = "C" if right.startswith("C") else "P" if right.startswith("P") else None
    if letter is None:
        return None
    day = _expiry_date(expiry)
    if day is None:
        return None
    return (f"{root.strip().upper()}{day:%y%m%d}{letter}"
            f"{round(float(strike) * 1000):08d}")


def _expiry_date(text: str) -> dt.date | None:
    """The one calendar date an expiry spelling names, or ``None``.

    Read: ``2026-09-25``, ``2026-9-25``, ``20260925``, and any of those followed
    by a time after ``T`` or a space. Each names exactly one date whoever wrote
    it. Not read, on purpose: ``09/25/2026`` (MM/DD or DD/MM depends on the
    writer) and an epoch (an instant, in a zone the row does not state). A guess
    there is a contract symbol that may be a *different* contract, and a wrong
    symbol rules a row out where ``None`` makes :func:`resting_sell_on` fail it
    closed. The old reader split on ``-`` and trusted the pieces, so
    ``2026-9-25`` came back as ``...26925C...`` -- no contract at all.
    """
    head = text.strip().split("T")[0].split(" ")[0]
    if head.isdigit() and len(head) == 8:
        parts = (head[:4], head[4:6], head[6:])
    else:
        parts = tuple(head.split("-"))
    if (len(parts) != 3 or not all(p.isdigit() for p in parts)
            or len(parts[0]) != 4 or not 1 <= len(parts[1]) <= 2
            or not 1 <= len(parts[2]) <= 2):
        return None
    try:
        return dt.date(int(parts[0]), int(parts[1]), int(parts[2]))
    except ValueError:
        return None

def protection_from_rows(coid: str,
                         rows: Iterable[Mapping[str, Any]] | None,
                         read_at: dt.datetime,
                         ok: bool,
                         *,
                         venue: str = VENUE_UNKNOWN) -> Protection:
    """What the venue's open-order rows say about one position's standing sell.

    Pure: no I/O, no clock, no state. ``rows`` is whatever the caller read,
    ``ok`` is whether that read actually succeeded, and ``read_at`` is when it
    answered.

    ``ok=False`` yields ``UNKNOWN`` and discards the rows entirely -- including
    any that were read before the failure, because a row seen halfway through a
    call that then died is not evidence about the venue's current book. A
    ``rows=None`` yields ``UNKNOWN`` too, whatever ``ok`` says: that is the
    shape of a read the cycle budget skipped, and ``reconcile`` already skips a
    venue call when the budget is short. A call that was not made is not an
    empty venue.

    ``NONE`` is returned only when a read genuinely succeeded and no row carries
    the id. That asymmetry is the whole function. Getting it backwards -- an
    unreadable venue reported as an unprotected position -- produces a second
    standing sell against a position that already has one, and after the first
    of them fills the account is short an option it does not own.
    """
    if not coid.strip():
        raise ValueError("protection_from_rows: a blank client order id would "
                         "match whatever the venue happens to be missing")
    unread = Protection(client_order_id=coid, state=ProtectionState.UNKNOWN,
                        venue=venue, read_at=read_at)
    if not ok or rows is None:
        return unread

    wanted = coid.strip().lower()
    found: dict[ProtectionState, Mapping[str, Any]] = {}
    for row in rows:
        row_id = text_of_row(row, _PROTECTION_ID_FIELDS)
        if row_id is None or row_id.strip().lower() != wanted:
            continue
        found.setdefault(state_of_row(row) or ProtectionState.UNKNOWN, row)

    for state in _PROTECTION_PRECEDENCE:
        row = found.get(state)
        if row is None:
            continue
        if state is ProtectionState.UNKNOWN:
            # The row exists but its state was not understood. Its numbers are
            # not published: a price handed out beside an unknown state is a
            # number something downstream will ratchet against, on no evidence
            # that the order it describes is still there.
            return unread
        stop, limit, quantity = _numbers_of(row, state)
        return Protection(
            client_order_id=coid,
            state=state,
            stop_price=stop,
            limit_price=limit,
            quantity=quantity,
            venue=venue,
            read_at=read_at,
        )
    return Protection(client_order_id=coid, state=ProtectionState.NONE,
                      venue=venue, read_at=read_at)


def _numbers_of(row: Mapping[str, Any], state: ProtectionState
                ) -> tuple[float | None, float | None, int | None]:
    """Stop, limit and size, read from the records that set ``state``.

    :func:`state_of_row` settles a row whose records disagree by precedence, and
    the numbers used to be read by :func:`number_of_row` from the first record
    that carried them, whatever *that* record's status said. A CANCELLED
    sub-order listed ahead of the SUBMITTED one therefore published its own
    dead stop, limit and size beside a WORKING state (BLIND-RUN-A #24): the
    ratchet gate compared against the dead stop, and ``reprice_protection``
    would have replaced with the dead size.

    So the numbers come from the **lineage** of each record whose own status
    word is ``state``: the records above it (the order that wraps it is the
    same order), the record itself, and the records beneath it that no status
    word of their own has taken out of that state. A sibling is never read.
    Outermost first within a lineage, which is what keeps the order's
    ``total_quantity`` ahead of a leg's ratio and a field on the row itself
    ahead of the same field one level down.

    Two sibling records both in ``state`` -- which one order should never
    produce -- publish a price only where they agree, and no size at all: two
    live sub-orders do not rest for one size, and every reader downstream
    already treats a missing stop as "do not reprice" and a missing size as "do
    not replace", which is the right thing to lose.
    """
    walk = _records_with_parents(row)
    own: list[ProtectionState | None] = []
    for rec, _parent in walk:
        word = _protection_text(rec, _PROTECTION_STATUS_FIELDS)
        own.append(None if word is None else
                   protection_state_for_word(word) or ProtectionState.UNKNOWN)
    effective: list[ProtectionState | None] = []
    for i, (_rec, parent) in enumerate(walk):
        effective.append(own[i] if own[i] is not None
                         else effective[parent] if parent >= 0 else None)

    def above(i: int) -> list[int]:
        chain: list[int] = []
        while walk[i][1] >= 0:
            i = walk[i][1]
            chain.append(i)
        return chain

    setters = {i for i, s in enumerate(own) if s is state}
    tops = [i for i in sorted(setters) if not setters.intersection(above(i))]
    if not tops:
        return None, None, None

    lineages = []
    for top in tops:
        keep = set(above(top)) | {top} | {
            i for i in range(len(walk))
            if effective[i] is state and top in above(i)}
        lineages.append([walk[i][0] for i in sorted(keep)])

    def agreed(values: list[float | None]) -> float | None:
        first = values[0]
        if first is None or any(v is None or abs(v - first) > 1e-9
                                for v in values[1:]):
            return None
        return first

    def first_number(records, fields) -> float | None:
        for rec in records:
            value = _protection_number(rec, fields)
            if value is not None:
                return value
        return None

    stop = agreed([first_number(lin, _PROTECTION_STOP_FIELDS)
                   for lin in lineages])
    limit = agreed([first_number(lin, _PROTECTION_LIMIT_FIELDS)
                    for lin in lineages])
    if len(lineages) > 1:
        return stop, limit, None
    return stop, limit, _whole(first_number(lineages[0], _PROTECTION_QTY_FIELDS))


def _whole(n: float | None) -> int | None:
    """Contracts on the resting order, or ``None``.

    A fractional quantity is refused rather than rounded: options trade in whole
    contracts, so a row that reports 1.5 of them is a row this code does not
    understand, and rounding it would invent the size of a position's
    protection.

    The caller, :func:`_numbers_of`, reads outermost-first, which is what keeps
    the *order's* ``total_quantity`` ahead of a *leg's* ``quantity``: on a combo
    the leg number is a ratio, not the size of the order, and reading one as the
    other would say a standing sell covers a different number of contracts than
    it does -- the comparison the engine uses to decide whether a protection
    still covers the whole position.
    """
    if n is None or abs(n - round(n)) > 1e-9:
        return None
    return round(n)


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

    balance_at: dt.datetime | None = None
    """When :attr:`balance` was itself last fetched. Timezone-aware, or ``None``.

    **Not the same instant as** :attr:`checked_at`. ``checked_at`` is stamped
    fresh on every reading; the balance behind an adapter such as Webull's is
    display-only and deliberately reused for up to several minutes to avoid a
    network round trip nothing decides on. Without this field a reading four
    minutes stale -- including one a fill has since moved -- sat beside a
    ``checked_at`` that said "now", with no way for a reader to tell the two
    apart. ``None`` when :attr:`balance` is ``None`` or the checker keeps no
    clock; a stamp with no corresponding balance would claim a freshness that
    was never measured.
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

        Called **before any decision, on every cycle** -- not once per process.
        The bot trusts this over its own record, because the venue is
        authoritative about what was actually placed.

        The return value is read. It used to be a bare expression statement in
        ``Engine.tick``, run once and thrown away, which made the rule this
        interface is built on -- "reconcile with the venue before any new
        decision" -- unenforceable from the day it was written: a fill the bot
        did not itself submit could never enter the book, and the one window
        where that matters is exactly the restart this method exists for.
        ``Engine._book_discovered`` now books what comes back, through the same
        ``Portfolio.apply_fill`` and ``record_order`` the submit path uses.

        An implementation must mark an order it reconstructed from the venue's
        own record with ``PlacedOrder.discovered``, because the key a fill is
        booked under is derived differently for the two cases.

        A failure **raises**. Returning an empty list on a network error would
        declare the venue empty, and on the first cycle of a process that opens
        the desk on no evidence.
        """
