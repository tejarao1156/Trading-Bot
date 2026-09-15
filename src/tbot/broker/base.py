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
from abc import ABC, abstractmethod
from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field
from enum import StrEnum
from typing import Any

from tbot.risk.order import OrderIntent

__all__ = [
    "VENUE_UNKNOWN",
    "Broker",
    "BrokerError",
    "Fill",
    "OrderStatus",
    "PlacedOrder",
    "Protection",
    "ProtectionState",
    "VenueHealth",
    "protection_from_rows",
    "protection_state_for_word",
    "protective_client_order_id",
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
                               opened_at: dt.datetime) -> str:
    """The one id a position's standing sell is ever placed under.

    ``sha256("protect|{venue}|{occ_symbol}|{opened_at}")``, first 32 hex
    characters -- the shape :func:`tbot.broker.webull.client_order_id` already
    uses, and the shape the SDK's own samples use.

    What is *not* in it is the point of it:

    * **No price.** A protective stop ratchets as the position moves in our
      favour, and a ratchet must amend or replace this order rather than add to
      it. An id with the stop in it would compute a new value at every ratchet,
      find nothing resting under it, and place a second sell -- two sells
      against one long contract, the second naked the moment the first fills.
      This is why the ordinary order id, which digests an idempotency key that
      *does* embed the limit price, cannot be reused here.
    * **No counter, no clock, no uuid.** The SDK samples reach for
      ``uuid.uuid4().hex``, which cannot refuse a duplicate: a lost response on
      one cycle and the same position examined on the next places a second
      order. Everything in this digest comes from the position, so a process
      that restarts and rebuilds its book from the ledger computes the same 32
      characters and finds its own order waiting.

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
    key = f"protect|{name}|{occ}|{opened_at.isoformat()}"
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
        state = protection_state_for_word(
            _protection_text(row, _PROTECTION_STATUS_FIELDS))
        if state is not None and state not in _OPEN_WORDS:
            continue             # filled, cancelled, rejected: not resting
        if not _row_touches(row, want):
            continue
        if _row_is_sell(row):
            return True
    return False


def _row_is_sell(row: Mapping[str, Any]) -> bool:
    """Does this row sell? Anything unreadable counts as yes."""
    word = (_protection_text(row, _PROTECTION_SIDE_FIELDS) or "").upper()
    if "SELL" in word:
        return True
    if "BUY" in word:
        # A buy on the row itself is only the answer when no leg disagrees.
        legs = _protection_legs(row)
        return any("SELL" in (_protection_text(leg, _PROTECTION_SIDE_FIELDS)
                              or "").upper() for leg in legs)
    legs = _protection_legs(row)
    if not legs:
        return True              # no side anywhere: cannot rule it out
    return any("SELL" in (_protection_text(leg, _PROTECTION_SIDE_FIELDS)
                          or "").upper() for leg in legs)


def _protection_legs(row: Mapping[str, Any]) -> list[Mapping[str, Any]]:
    for name in _PROTECTION_LEG_FIELDS:
        raw = row.get(name)
        if isinstance(raw, list):
            return [x for x in raw if isinstance(x, Mapping)]
    return []


def _row_touches(row: Mapping[str, Any], want: str) -> bool:
    """Does this row name the contract ``want``, however it spells it?"""
    for text in (_protection_text(row, ("occ_symbol", "occSymbol", "symbol")),):
        if text and text.replace(" ", "").strip().upper() == want:
            return True
    return any(_leg_occ(leg) == want
               for leg in _protection_legs(row) or [row])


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
    try:
        y, m, d = expiry.split("T")[0].split("-")
    except ValueError:
        return None
    return (f"{root.strip().upper()}{y[2:]}{m}{d}{letter}"
            f"{round(float(strike) * 1000):08d}")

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
        row_id = _protection_text(row, _PROTECTION_ID_FIELDS)
        if row_id is None or row_id.strip().lower() != wanted:
            continue
        state = protection_state_for_word(
            _protection_text(row, _PROTECTION_STATUS_FIELDS))
        found.setdefault(state or ProtectionState.UNKNOWN, row)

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
        return Protection(
            client_order_id=coid,
            state=state,
            stop_price=_protection_number(row, _PROTECTION_STOP_FIELDS),
            limit_price=_protection_number(row, _PROTECTION_LIMIT_FIELDS),
            quantity=_protection_quantity(row),
            venue=venue,
            read_at=read_at,
        )
    return Protection(client_order_id=coid, state=ProtectionState.NONE,
                      venue=venue, read_at=read_at)


def _protection_quantity(row: Mapping[str, Any]) -> int | None:
    """Contracts on the resting order, or ``None``.

    A fractional quantity is refused rather than rounded: options trade in whole
    contracts, so a row that reports 1.5 of them is a row this code does not
    understand, and rounding it would invent the size of a position's
    protection.
    """
    n = _protection_number(row, _PROTECTION_QTY_FIELDS)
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
