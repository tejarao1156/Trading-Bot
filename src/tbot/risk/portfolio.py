"""Position and account state, rebuilt from an append-only event log.

Positions are a **projection**, never the source of truth. The truth is the
ordered sequence of fills. That choice is what makes a crash recoverable: after
any failure the state is rebuilt by replay, and replay is pure, so it cannot
re-submit an order or call a model (EC-86).

The daily friction counter lives here too, because the rule that limits trading
by cost needs somewhere authoritative to read from.
"""

from __future__ import annotations

import datetime as dt
import logging
import math
from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field, replace

from tbot.broker.base import (
    SIMULATED_VENUES,
    VENUE_UNKNOWN,
    Fill,
    PlacedOrder,
    booked_delta,
)
from tbot.compute.timeto import market_date

log = logging.getLogger(__name__)

__all__ = [
    "CAPITAL_KINDS",
    "Book",
    "CapitalApplied",
    "CapitalEventRefused",
    "Lot",
    "MandateExclusion",
    "Portfolio",
    "Position",
    "SimulatedFillRefused",
    "VenueMismatch",
    "affordable_cap",
    "is_positively_simulated",
    "per_contract_ceiling",
    "real_venues_named",
    "signed_usd",
    "venue_parts",
    "venues_disagree",
]


class VenueMismatch(RuntimeError):
    """A fill from one venue applied to a position held at another.

    Raised rather than returned, and that asymmetry is deliberate.
    :meth:`Portfolio.apply_fill` says "already applied" and "refused" with the
    same ``False``, so a third meaning cannot be carried in the return value
    without every caller having to learn the difference -- and the one caller
    that mattered on 2026-09-22 would not have. This is the failure that must
    stop a stage rather than be counted by it.

    **What it is for.** On 2026-09-22 a launchd edit dropped ``TBOT_ALLOW_WEBULL``
    from the environment, so from 19:17 the process ran the in-process
    ``SimulatedBroker`` while the book held three positions opened at Webull.
    At 09:32:41 the theta exit fired and the simulator filled all three. The
    book went flat; the venue never received a sell; six contracts were left
    orphaned at Webull with nothing watching them, and every cap afterwards
    sized against a book that was $586 light.

    Nothing raised, because nothing looked. ``apply_fill`` compared venues only
    on the *adding* branch and only to build a ``"webull+simulator"`` label; the
    closing branch did not look at the venue at all.

    The attributes are carried rather than only formatted into the message,
    because the engine renders both numbers into a cycle error and a caller
    that had to parse the sentence back out would be a second spelling of it.
    """

    def __init__(self, occ_symbol: str, held_at: str | None,
                 fill_venue: str | None, held: int, quantity: int) -> None:
        self.occ_symbol = occ_symbol
        self.held_at = held_at or VENUE_UNKNOWN
        self.fill_venue = fill_venue or VENUE_UNKNOWN
        self.held = held
        self.quantity = quantity
        super().__init__(
            f"refused a fill of {quantity:+g} {occ_symbol} reported by "
            f"{self.fill_venue} against a position of {held} held at "
            f"{self.held_at}. The venue is authoritative about what exists, "
            f"so the book is left describing {self.held_at} and the fill is "
            f"not absorbed into a hyphenated label. Reconcile by hand.")


def venue_parts(venue: str | None) -> list[str]:
    """Every venue named by a label, lower-cased, in the order written.

    A label is normally one name. It can be ``"a+b"`` on a book replayed off a
    ledger written before this refusal existed, when ``apply_fill`` still
    merged two venues into one string rather than refusing the second.

    ``tbot.web.api._venue_parts`` is the display-side twin of this and is
    deliberately not imported: ``tbot.web`` depends on ``tbot.risk`` and the
    dependency may not run the other way. The two agree on the separators, and
    ``test_the_two_spellings_of_a_venue_label_agree`` fails the build if they
    ever stop agreeing.
    """
    if not venue:
        return []
    return [part.strip().lower()
            for part in venue.replace("->", "+").split("+") if part.strip()]


def venues_disagree(held: str | None, other: str | None) -> bool:
    """Do these two labels name **different, known** venues?

    ``False`` whenever either side is absent or ``VENUE_UNKNOWN``, which is the
    rule this repository already settled on elsewhere: "``VENUE_UNKNOWN`` is not
    a disagreement: it is a reading that never recorded where it came from"
    (``web/api.py``), and "the alternative -- defaulting an unlabelled row to
    'simulator' -- is a positive claim about where money moved, made on no
    evidence" (``broker/base.py``). Unknown provenance is stated by the caller,
    never converted into a refusal here: a position replayed off a pre-venue
    ledger would otherwise become permanently unsellable, which is the failure
    this whole interlock exists to prevent, arriving by the other door.

    ``True`` only when both sides name something and the sets are disjoint. A
    legacy ``"webull+simulator"`` label overlaps both, so it disagrees with
    neither -- the label is already a recorded contradiction and re-refusing it
    would strand the position rather than surface it.
    """
    left, right = set(venue_parts(held)), set(venue_parts(other))
    left.discard(VENUE_UNKNOWN)
    right.discard(VENUE_UNKNOWN)
    if not left or not right:
        return False
    return left.isdisjoint(right)


# ------------------------------------------------------------ capital events
# The operator adds money, takes money out, or moves banked profit back into
# trading, after the close. `docs/audit/research/capital-ledger.md` is the design;
# `tbot.storage.capital` owns the table and the rules for which rows are
# acceptable, and this module owns what an accepted row does to the book.

CAPITAL_KINDS = ("deposit", "withdrawal", "reserve_release")
"""The three kinds of capital event, and the only ones the book understands.

===================  =====  =======  =====
kind                 cash   reserve  float
===================  =====  =======  =====
``deposit``          +X     0        +X
``withdrawal``       -X     0        -X
``reserve_release``  0      -X       +X
===================  =====  =======  =====

None of them touches realised P&L, the per-day tables, the positions or the
fill keys, so no profit-and-loss figure can see one: money added is never
profit, by construction rather than by filtering.
"""


class CapitalEventRefused(RuntimeError):
    """A capital event the book will not absorb: a release larger than the reserve.

    Raised, never returned, for the reason :class:`VenueMismatch` is:
    :meth:`Portfolio.apply_capital_event` answers "already applied" with
    ``False``, and a refusal is a third thing that must not be mistaken for it.
    A negative reserve would size every cap on money that does not exist, which
    is the direction that loosens them.
    """


@dataclass(frozen=True, slots=True)
class CapitalApplied:
    """One capital event as the book holds it: exact cents, and the date it counts from.

    Built by ``tbot.storage.capital`` from a row it has already judged
    acceptable; this module trusts the shape but not the arithmetic, so the
    constructor refuses an unknown kind and a non-positive amount.

    ``effective_date`` is the Eastern market date of the first session the event
    counts from. It never decides whether the cash moved -- the book applies an
    event when it is recorded, which is always outside a session -- it
    attributes the float to a day, for the losing-streak halt (``float_on``).
    """

    event_key: str
    kind: str
    amount_cents: int
    effective_date: dt.date
    recorded_at: dt.datetime

    def __post_init__(self) -> None:
        if self.kind not in CAPITAL_KINDS:
            raise ValueError(f"unknown capital event kind {self.kind!r}")
        if not isinstance(self.amount_cents, int) or self.amount_cents <= 0:
            raise ValueError("a capital event amount is a positive whole number of cents")

    @property
    def amount(self) -> float:
        return self.amount_cents / 100.0

    @property
    def cash_cents(self) -> int:
        """What the event does to cash: a deposit adds it, a withdrawal removes it."""
        return {"deposit": self.amount_cents, "withdrawal": -self.amount_cents}.get(
            self.kind, 0)

    @property
    def reserve_cents(self) -> int:
        """What the event does to the reserve: only a release moves it, downwards."""
        return -self.amount_cents if self.kind == "reserve_release" else 0

    @property
    def float_cents(self) -> int:
        """What the event does to the float. A release ADDS to it, never refills it."""
        return -self.amount_cents if self.kind == "withdrawal" else self.amount_cents


_RESERVE_TOLERANCE = 1e-9
"""Float noise allowed when a release is compared with the reserve. A reserve of
175.11000000000001 must not refuse a release of 175.11."""


# ------------------------------------------------------------------ Rule M
# The $1,000 mandate is the Webull desk's book (DESIGN-webull-only-trades-
# 2026-09-28, section 2). The two predicates below are the whole of "may this
# money be ignored?" and they live beside `venue_parts`, this codebase's venue-
# label algebra, because `storage` (which imports this module) and the live book
# both need them and neither can import the other's home.


def is_positively_simulated(venue: str | None) -> bool:
    """Is this fill label PROVEN to be the bot's own counterparty?

    ``True`` only when the label names at least one venue **and every part of it**
    is in :data:`~tbot.broker.base.SIMULATED_VENUES`. Positive evidence, never a
    whitelist of real venues: excluding a fill removes money from the book, so
    only a fill proven simulated may be dropped. ``None``, ``""``,
    ``VENUE_UNKNOWN``, a venue nobody recognises and a combined label such as
    ``"simulator+webull"`` are all **not** positively simulated, so they count.

    This is the opposite direction from execution, where only Webull is allowed.
    Accounting asks "may this money be ignored?" and needs proof; execution asks
    "may an order go here?" and needs permission.
    """
    parts = venue_parts(venue)
    return bool(parts) and all(part in SIMULATED_VENUES for part in parts)


def real_venues_named(venues: Iterable[str | None]) -> tuple[str, ...]:
    """The real venues a set of fill labels names, in first-seen order.

    Empty means "not a real desk's ledger". Each label is split with
    :func:`venue_parts`; :data:`SIMULATED_VENUES` members and ``VENUE_UNKNOWN``
    are dropped. This is the exact semantics of ``app._venues_of`` -- one
    spelling of "has this ledger ever recorded a fill at a real venue", and
    ``test_the_two_answers_to_is_this_a_real_desk_disagreed`` pins the two equal.
    """
    seen: list[str] = []
    for venue in venues:
        for name in venue_parts(venue):
            if (name not in SIMULATED_VENUES and name != VENUE_UNKNOWN
                    and name not in seen):
                seen.append(name)
    return tuple(seen)


def signed_usd(amount: float) -> str:
    """``+$65.08`` / ``-$65.08`` / ``+$0.00``. Never ``-$0.00``.

    Rounded to the cent first, so float noise around zero reads as the exact
    zero the mandate line's INFO/WARNING decision is made on.
    """
    cents = round(float(amount), 2) + 0.0
    return f"{'-' if cents < 0 else '+'}${abs(cents):.2f}"


class SimulatedFillRefused(VenueMismatch):
    """A simulated fill reached a book that belongs to a real desk.

    A :class:`VenueMismatch` on purpose: the engine's exit path already catches
    that class and records it durably (``_late_venue_findings``,
    ``last_exit_look``, ``log.error``), and the entry path's ``except Exception``
    records it as a cycle error, so no engine edit is needed to make this loud.

    Refused **flat or not**. The fact that makes a book a real desk's is set once
    at construction from the whole ledger (see :class:`Portfolio`) and is never
    derived from open positions, so a book that has gone flat is still refused.

    The message does not read "held at ..." -- against a flat book that would
    describe a position that does not exist. It names the fill's venue, says the
    ledger is a real venue's, and states the two consequences an operator needs:
    the engine books before it records, so the refused fill is **not written** to
    the ledger; and a real venue may hold a lot this book does not.
    """

    def __init__(self, occ_symbol: str, fill_venue: str | None,
                 quantity: int) -> None:
        # Deliberately not `VenueMismatch.__init__`: that message describes a
        # position "held at" another venue, which is false here.
        self.occ_symbol = occ_symbol
        self.held_at = "the real venue this desk's ledger records"
        self.fill_venue = fill_venue or VENUE_UNKNOWN
        self.held = 0
        self.quantity = quantity
        RuntimeError.__init__(
            self,
            f"refused a fill of {quantity:+g} {occ_symbol} reported by "
            f"{self.fill_venue}: this desk's ledger has recorded fills at a real "
            f"venue, so a simulated fill is never booked (the mandate counts "
            f"real-venue fills only). Nothing was booked, and the row is not "
            f"written to the ledger because the engine books before it records. "
            f"If the fill really came from a real venue its venue stamp was "
            f"lost, and that venue may hold a lot this book does not: reconcile "
            f"by hand.")


@dataclass(frozen=True, slots=True)
class MandateExclusion:
    """What Rule M left out of a real desk's book, computed once at replay.

    Immutable and never changed by a live fill: it describes the ledger as it
    stood at boot. ``shift_*`` is the counted book's figure minus the figure the
    same rows give under the old whole-book rule (a second pure replay), so the
    boot line and the page can say -- with a dollar amount, never silently --
    what excluding the simulated fills did to the basis every risk rule sizes
    from. ``shift_float_equity`` is the one that moves a cap.

    ``as_of`` is the boot time and the only field that differs between two
    replays of one ledger, so it is excluded from equality.
    """

    real_desk: bool
    fills: int = 0
    """Simulated fills recorded in the ledger and not counted."""
    fills_booked_by_whole_book: int = 0
    """Of those, how many the whole-book rule would have booked."""
    round_trips: int = 0
    """Round trips (under the whole-book rule) that a simulated fill was part of."""
    net: float = 0.0
    """Realised profit and loss less fees, on the simulated fills the
    whole-book rule would have booked. -65.08 on the live ledger."""
    cross_venue_sells: int = 0
    """Simulated fills the whole-book rule already refused as cross-venue."""
    real_fills_without_counted_lot: int = 0
    """Counted real-venue sells whose lot was a simulated buy, and so not counted."""
    shift_cash: float = 0.0
    shift_reserve: float = 0.0
    shift_float_equity: float = 0.0
    as_of: dt.datetime | None = field(default=None, compare=False)


@dataclass(frozen=True, slots=True)
class Lot:
    """One purchase inside a position: its own size, price, fill time and venue.

    A position used to remember only the first purchase's clock and the blended
    cost, so a second lot of the same contract inherited the first lot's age and
    the first lot's price (the replay found 4 of 11 real lots in that shape:
    ``docs/audit/research/exits-replay.md`` section 2.8). A lot is what the
    exit-arms shadow grades, one record at a time.

    **Derived from fills and from nothing else.** ``Portfolio.apply_fill``
    builds the tuple and reduces it first-in-first-out on a sell, so
    ``rebuild_portfolio`` restores every lot after a restart by replaying the
    ledger, and a duplicate fill (the idempotency key) adds nothing.

    ``filled_at`` is ``None`` when the fill time is not known -- a position that
    was constructed without lots and then added to, whose first lot has no
    recorded purchase moment of its own. Unknown is not a time: nothing here
    substitutes ``now`` or the position's clock for it, and a consumer that
    needs a clock skips the lot. ``quantity`` carries the position's sign.
    """

    quantity: int
    price: float
    filled_at: dt.datetime | None
    venue: str | None = None


def _lots_oldest_first(lots: tuple[Lot, ...]) -> tuple[Lot, ...]:
    """``lots`` ordered by when each was FILLED, not by when it was applied.

    A fill can reach the book out of time order (a late discovery from the venue, a
    replay of two sources), and the ledger replays by ``filled_at`` after a restart,
    so a live process that consumed lots in applied order disagreed with a restarted
    one about which lot a partial sell closed. A lot with no fill time is the
    oldest: it stands for contracts held before anything here recorded a time, and
    nothing is ever invented for it. The sort is stable, so equal times keep the
    order they were applied in.
    """
    return tuple(sorted(lots, key=lambda lot: (lot.filled_at is not None,
                                                lot.filled_at or dt.datetime.min.replace(
                                                    tzinfo=dt.UTC))))


def _lots_reduced_fifo(lots: tuple[Lot, ...], closing: int) -> tuple[Lot, ...]:
    """``lots`` after ``closing`` contracts are sold, oldest purchase first.

    ``closing`` is positive. A lot that is only partly sold stays, smaller, with
    its own price and clock: the contracts left are still the ones bought at that
    moment. Nothing here re-times, re-prices or merges a lot. "Oldest" is the
    tuple's own order, which ``apply_fill`` keeps by fill time
    (:func:`_lots_oldest_first`) whatever order the fills were applied in.
    """
    remaining = closing
    kept: list[Lot] = []
    for lot in lots:
        if remaining <= 0:
            kept.append(lot)
            continue
        size = abs(lot.quantity)
        if size <= remaining:
            remaining -= size
            continue
        sign = 1 if lot.quantity > 0 else -1
        kept.append(replace(lot, quantity=sign * (size - remaining)))
        remaining = 0
    return tuple(kept)


@dataclass(frozen=True, slots=True)
class Position:
    """One contract's holding. **Frozen, so a reader holding one is an instant.**

    It used to be mutated in place, which meant copying the positions dict was
    not enough to give the dashboard a consistent view: the objects inside the
    copy went on changing under it, and a read could catch ``quantity`` already
    updated while ``avg_cost`` still described the position before the fill. A
    fill now replaces the object rather than editing it.
    """

    occ_symbol: str
    quantity: int = 0
    avg_cost: float = 0.0          # per share, positive for a long
    realised: float = 0.0
    fees_paid: float = 0.0
    opened_at: dt.datetime | None = None
    closed_at: dt.datetime | None = None
    venue: str | None = None
    """Which venue this position is held at, from the fill that opened it.

    `None` until an opening fill sets it, and on a position replayed off a
    ledger written before the venue column existed -- rendered as unknown, never
    as the simulator, because that would be a claim about where money moved made
    on no evidence.

    Set by the fill that takes the quantity off zero and **never overwritten
    while the position is open**. A later fill naming a different known venue
    is refused by :meth:`Portfolio.apply_fill`, which raises
    :class:`VenueMismatch`. A position closed and opened again is a new
    position, and its venue is that of its own opening fill.

    It used to be recorded as `"<first>+<other>"` -- a label that cannot be
    mistaken for a venue name -- on the theory that naming both was more honest
    than choosing one. It was more honest and it was not enough: the label was
    only ever built on the branch that *adds* to a position, so the branch that
    *closes* one compared nothing at all. On 2026-09-22 the in-process
    simulator closed three positions held at Webull and the book recorded them
    under `venue="webull"`, because the closing branch never looked. A label is
    a description; what was needed was a refusal.
    """

    last_round_trip: float | None = None
    """Realised profit and loss of the most recent **completed** round trip.

    ``None`` until this contract has been opened and closed once. Not the same
    number as :attr:`realised`, which accumulates over every round trip this
    contract has ever had: on one underlying with a handful of affordable
    in-band contracts, buying the same one twice in a session is ordinary, and
    a contract that won $100 in the morning and lost $50 in the afternoon has
    ``realised`` +$50 while the last thing it did was lose money.

    It exists so the entry path can ask "what did this contract just do to
    us?" across a restart. The engine's own memory of an exit reason dies with
    the process and this bot has restarted twenty-two times in a fortnight,
    nine of them forced inside one session. This is a projection of the fill
    log like everything else here, so a replay reproduces it exactly.
    """
    _realised_at_open: float = 0.0
    """``realised`` as it stood when the current position was opened.

    Bookkeeping for the field above and nothing else: the round trip's result
    is the realised total minus whatever had already been booked under this
    contract before it was opened.
    """
    exit_half_per_contract: float = 0.0
    """Friction this position still owes its exit, per contract, in dollars.

    ``apply_fill`` books half the spread per fill, so an open position has paid
    its entry half and not its exit half, while R7 charges every candidate its
    **whole** round trip. Read against the paid counter alone, each open
    position's exit was never reserved, and on a $50 day two open $20 round
    trips left "$20 spent" and admitted a third $20 entry that the session-end
    flatten turned into a $60 day. This is the figure that closes the gap:
    the half-spread each entry fill booked, weighted across adds exactly as
    ``avg_cost`` is, so the reservation equals what the entry paid.

    An entry with no measured spread booked nothing and reserves nothing. That
    is the paid counter's own shortfall mirrored, not a new one: the discovery
    path already reports it as understated where it happens.
    """
    entry_day: dt.date | None = None
    """Eastern date of the most recent fill that opened or added to this
    position -- the session whose budget its unpaid exit is reserved against,
    because that is the session that flattens it. ``None`` while flat."""
    lots: tuple[Lot, ...] = ()
    """The purchases this position is made of, oldest first (see :class:`Lot`).

    Additive: ``opened_at``, ``avg_cost`` and every other field above keep the
    meaning they always had for the position as a whole, and the exit ladder
    still times and sizes a position by them. The sum of the lots' quantities is
    the position's quantity. Empty on a ``Position`` constructed directly rather
    than by :meth:`Portfolio.apply_fill` (a legacy caller); ``apply_fill``
    accounts for such a position's quantity as one lot of unknown fill time the
    first time it touches it.
    """

    def unpaid_exit_friction(self) -> float:
        """Dollars of exit half not yet paid. Zero once flat."""
        return abs(self.quantity) * self.exit_half_per_contract if self.quantity else 0.0

    @property
    def is_open(self) -> bool:
        return self.quantity != 0

    @property
    def is_long(self) -> bool:
        return self.quantity > 0

    def cost_basis(self) -> float:
        return abs(self.quantity) * self.avg_cost * 100.0

    def unrealised(self, mark: float | None) -> float | None:
        if mark is None or self.quantity == 0:
            return None
        return (mark - self.avg_cost) * 100.0 * self.quantity


@dataclass(frozen=True, slots=True)
class Book:
    """The whole account as one immutable value.

    Everything a reader combines is in here, and a fill publishes all of it with
    a **single rebind**. Applying a fill used to walk the account through states
    it was never actually in. Traced with ``sys.settrace`` over every state
    ``apply_fill`` passed through, on a $2,000 account:

        buying   a $500 contract was readable as $2,500 of equity, because the
                 position became visible before the cash that paid for it left
        selling  1 at $6.00 against a $6.00 mark, with true equity $2,100
                 throughout, was readable at $2,700 for three consecutive
                 statements -- ``qty`` is negative on a sell, so crediting cash
                 first adds the proceeds while the position is still on the book

    Ordering the two mutations by sign made the error always an *understatement*,
    which is the safe direction, but it only narrowed the window. This closes it:
    nothing a fill computes is reachable by a reader until the last statement of
    :meth:`Portfolio.apply_fill` rebinds this object.

    Copy-on-write, and cheap enough not to need a lock -- a fill replaces one
    :class:`Position` and rebuilds the dicts from references rather than from
    copies of what they hold. The reader wants a consistent snapshot, not a lock
    the writer would have to wait on.
    """

    cash: float
    positions: Mapping[str, Position] = field(default_factory=dict)
    realised_pnl: float = 0.0
    fees_paid: float = 0.0
    friction_by_day: Mapping[dt.date, float] = field(default_factory=dict)
    fees_by_day: Mapping[dt.date, float] = field(default_factory=dict)
    """Commission paid, per trading day.

    Separate from ``friction_by_day`` because the two are not interchangeable
    and one long-standing bug came from treating them as if they were. The
    **spread is already inside the fill price** -- the simulator buys at
    ``mid + half`` and sells at ``mid - half``, and a venue fill is whatever
    executed -- so subtracting ``friction_by_day`` from ``realised_by_day``
    charged the same dollars twice and made every daily-loss figure roughly
    double the real one. A **commission** is not in the price at all, so it
    must be subtracted or a desk paying $0.65 a contract reports a flat day on
    money it has spent.

    ``friction_by_day`` keeps its job unchanged: it is R7's churn budget, an
    answer to "how much bid-ask did the day burn", which is a different
    question from "how much did the account lose".
    """
    realised_by_day: Mapping[dt.date, float] = field(default_factory=dict)
    """Realised profit and loss, per trading day.

    Needed by the kill switch, which asks how much has been lost *today* rather
    than in total. Keyed by day for the same reason `friction_by_day` is: a
    running total cannot answer that question, and a loss carried from last week
    must not halt trading this morning.

    Both dicts are keyed by the **Eastern** date, which is the date every caller
    asks with. A day is a session, not a slice of UTC.
    """
    reserve: float = 0.0
    """Profit swept out of the float. No FILL ever lowers it.

    The ratchet is the whole point of the model. Once a dollar of realised
    profit has been swept it is no longer available to lose, so a losing trade
    comes out of the float and shows up immediately in ``float_equity`` rather
    than being cushioned by money the operator has already banked. Reserve that
    could fall would fund the loss, and the float would quietly grow.

    **One thing lowers it: the operator's own ``reserve_release`` capital event**
    (``python -m tbot.capital release-reserve``), a recorded act that moves banked
    profit back into the float -- adding to it, never refilling it, so the dollars
    already lost stay lost. Nothing the bot does can; ``swept`` only raises it.

    Maintained by :meth:`swept`, which runs on every fill, so this is a
    **projection of the fill log and the capital events** exactly as the
    positions are: replaying the same ledger reproduces the same reserve, because
    a running maximum over an ordered sequence is deterministic and an event
    commutes with it. Nothing has to persist it, and replay stays pure.
    """
    float_amount: float | None = None
    """The float in force: the opening mandate plus the capital events applied.

    **On the book, not on the holder**, so that one read of ``Portfolio.book``
    gives cash, reserve and float from the same instant. A deposit changes cash
    and float together, and a float kept on the holder would let a reader pair
    the new cash with the old float for the length of one statement. Published
    by the same single rebind as the cash and the reserve, exactly like them.

    ``None`` only on a book built bare (``Book(cash=...)``), which has no
    mandate of its own: :meth:`swept` then takes the one it is handed. A book
    that belongs to a :class:`Portfolio` always carries it.
    """
    capital: tuple[CapitalApplied, ...] = ()
    """The capital events applied, in the order they were applied.

    Empty on every book that has never been handed one, which is every book
    today: with no events the book is the book it was, field for field.
    """

    # --------------------------------------------------------------- the reads
    @property
    def open_positions(self) -> list[Position]:
        return [p for p in self.positions.values() if p.is_open]

    def friction_spent(self, day: dt.date) -> float:
        """Friction **paid** on one Eastern trading day: a half-spread per fill.

        Not what R7 should compare a new round trip against -- see
        :meth:`friction_committed`.
        """
        return self.friction_by_day.get(day, 0.0)

    def friction_reserved(self, day: dt.date) -> float:
        """Exit halves still owed by positions entered on ``day``.

        A projection of the fills like everything else here, so a replay at
        boot reproduces it and nothing has to persist it.
        """
        return sum(p.unpaid_exit_friction() for p in self.positions.values()
                   if p.is_open and p.entry_day == day)

    def friction_committed(self, day: dt.date) -> float:
        """What the day's friction budget is actually committed to.

        Paid, plus the exit halves of what is still open from that session.
        R7 adds a candidate's *whole* round trip, so the counter it adds to has
        to be in the same unit; the paid figure alone holds half of every open
        position and let entries through on exits never reserved. A round
        trip that has closed contributes its two paid halves and nothing
        reserved, so nothing is counted twice.
        """
        return self.friction_spent(day) + self.friction_reserved(day)

    def realised_on(self, day: dt.date) -> float:
        """Profit and loss closed out on one Eastern day. Negative is a loss.

        Built from **fill prices**, which already crossed the spread. Anything
        that subtracts bid-ask from this figure counts it twice.
        """
        return self.realised_by_day.get(day, 0.0)

    def fees_on(self, day: dt.date) -> float:
        """Commission paid on one Eastern trading day."""
        return self.fees_by_day.get(day, 0.0)

    def closed_at_a_loss_since(self, since: dt.datetime) -> list[str]:
        """Contracts whose last round trip closed at a loss at or after ``since``.

        The memory the entry path did not have. A stop closed a position and
        withdrew nothing: no rule and no proposer input read what had just been
        closed, ``max_concurrent_positions`` is 1 so the slot was free the
        moment the exit filled, and the chain refreshes every 120s -- so sixty
        seconds later ``rank_contracts`` ran on an unchanged chart, an
        unchanged news cluster and an unchanged chain, produced the same
        ranking, and the desk re-bought the same thesis slightly cheaper into
        the move that had just stopped it out. Measured sequence on a $500
        float: 10:05 buy $150, 10:40 stop -$75, 10:41 re-buy, 11:20 stop -$75,
        11:21 re-buy, 12:05 stop -- -$225, 45% of the float, from one thesis
        the market falsified three times in two hours, with the kill switch
        engaging only on the cycle *after* the third loss.

        **A loss rather than a reason.** The reason a position was closed lives
        in the exit decision, which dies with the process; what the book keeps
        is what the round trip did. A stop is the case that matters and a stop
        always realises a loss, so "closed down" is the durable half of the
        same question -- and it is durable precisely because the book is
        replayed from the ledger, so it survives the restart that forgets the
        reason. A profitable close is deliberately not counted: a target that
        paid out is not a falsified thesis.

        ``since`` must be timezone-aware; a naive one is an error here for the
        same reason it is on a fill.
        """
        if since.tzinfo is None:
            raise ValueError("timestamps must be timezone-aware")
        out = []
        for pos in list(self.positions.values()):
            if pos.is_open or pos.closed_at is None:
                continue
            if pos.closed_at.tzinfo is None:
                # A naive close stamp belongs to no session. Counted as recent
                # rather than dropped, which refuses an entry rather than
                # allowing one, and logged because the stamp upstream is the
                # thing to repair.
                log.error("position %s has a naive closed_at (%s); counted as "
                          "recent", pos.occ_symbol, pos.closed_at)
            elif pos.closed_at < since:
                continue
            if (pos.last_round_trip or 0.0) < 0.0:
                out.append(pos.occ_symbol)
        return sorted(out)


    def day_loss_fraction(self, day: dt.date, *, equity: float) -> float:
        """Today's realised loss as a share of equity. Zero when up.

        **Costs count, but each one only once.** This subtracted
        ``friction_spent(day)`` -- a whole round trip of bid-ask -- from a
        figure built out of fill prices that had already crossed that spread,
        so the same dollars were charged twice. Measured: a $500 book that buys
        at 1.20 and sells at 1.00 on a 0.20 spread, with the stock unmoved,
        reported an 8.3% day against a real 4.0%.

        It was not a cosmetic error. Both this and
        ``losing_streak.LossDay.lost`` used the arithmetic, so the kill switch
        and the losing-streak halt each fired at roughly half the loss they
        claimed -- while the drawdown halt, which reads realised float equity
        directly and was therefore correct, did not. The three were documented
        as an interlock and were measuring two different things. A session
        ending 34% down could halt for the day with ``breached`` False and no
        operator approval asked for.

        Commission is still subtracted, because a fee is real money leaving the
        account and is nowhere in the mid.
        """
        if equity <= 0:
            return 0.0
        lost = -(self.realised_on(day) - self.fees_on(day))
        return max(0.0, lost / equity)

    def equity(self, marks: Mapping[str, float] | None = None) -> float:
        """Cash plus the marked value of open positions.

        A position with no mark contributes at cost, and :meth:`unpriceable`
        reports it so the capability ladder can freeze rather than guess.
        """
        marks = marks or {}
        total = self.cash
        for pos in self.open_positions:
            mark = marks.get(pos.occ_symbol)
            total += (mark if mark is not None else pos.avg_cost) * 100.0 * pos.quantity
        return total

    def unpriceable(self, marks: Mapping[str, float] | None = None) -> list[str]:
        """Open positions with no current mark.

        Drives the frozen capability level: a bot that cannot price what it holds
        must not place orders.
        """
        marks = marks or {}
        return [p.occ_symbol for p in self.open_positions if marks.get(p.occ_symbol) is None]

    @property
    def float_cash(self) -> float:
        """Spendable cash with the reserve taken out of it. May go negative."""
        return self.cash - self.reserve

    def float_equity(self, marks: Mapping[str, float] | None = None) -> float:
        """Equity minus the reserve: the money the risk rules may size against."""
        return self.equity(marks) - self.reserve

    def swept(self, float_amount: float | None = None) -> Book:
        """This book with the reserve ratcheted. ``max(reserve, equity - float)``.

        **The float is the book's own.** ``float_amount`` is only for a book
        that carries none (built bare); a book that has one -- every book a
        :class:`Portfolio` publishes -- ratchets against the float in force,
        which moves with capital events. An argument that disagrees with the
        book's own is ignored, because two floats in one expression is exactly
        the pairing this field exists to prevent.

        **Realised equity, not marked equity, and that is the load-bearing
        choice.** :meth:`equity` with no marks prices every open position at
        what was paid for it, so this figure moves only when money is actually
        closed out or a fee is actually paid. It is identical to
        ``starting_cash + realised_pnl - fees_paid``.

        Sweeping a *marked* gain would be a ratchet on noise. A position $100 up
        on the screen and back to flat an hour later would move $100 into a
        reserve that cannot give it back, and the float would be $100 smaller
        for ever, having earned nothing. Four ordinary round trips like that
        reach a 50% drawdown halt with no money lost at all. The same reasoning
        already keeps the daily kill switch on realised losses only: an
        unrealised swing on an option is normal and reverses routinely.

        The consequence in the other direction is stated rather than hidden: a
        profit that is up on the screen is not swept, so it is still at risk,
        which is what "not yet realised" means.

        Returns ``self`` when the ratchet does not move, so the common case
        allocates nothing.
        """
        mandate = self.float_amount if self.float_amount is not None else float_amount
        if mandate is None:
            raise ValueError("a book with no float of its own was swept without one")
        reserve = max(self.reserve, self.equity() - float(mandate))
        return self if reserve == self.reserve else replace(self, reserve=reserve)


class _FloatInForce:
    """``Portfolio.float_amount``: written as the opening mandate, read as the float in force.

    A data descriptor, and a dataclass default, so the constructor keeps its
    signature -- ``Portfolio(starting_cash=..., float_amount=...)`` is used by
    the lab, the research replays and a dozen tests -- while every READ goes
    through the published :class:`Book`. That is what makes one read of
    ``Portfolio.book`` give cash, reserve and float from one instant, and what
    makes every existing reader of ``float_amount`` (the drawdown halt, the
    losing-streak halt, ``/api/account``) see the float in force with no edit.

    * Construction (and any assignment before a book exists) records the
      **opening mandate**: where the replay began, before any capital event.
    * Assigning later declares "the float in force is this": the opening
      mandate is moved so that opening plus the applied events equals it, and a
      new book is published with it.

    ``None`` means ``starting_cash``, resolved in ``__post_init__``.
    """

    _SLOT = "_opening_float_amount"

    def __get__(self, obj, objtype=None):
        if obj is None:
            return None                           # the dataclass default
        book = obj.__dict__.get("_book")
        if book is not None and book.float_amount is not None:
            return book.float_amount
        return obj.__dict__.get(self._SLOT)

    def __set__(self, obj, value) -> None:
        value = None if value is None else float(value)
        book = obj.__dict__.get("_book")
        if book is None or value is None:
            obj.__dict__[self._SLOT] = value
            return
        net = sum(c.float_cents for c in book.capital)
        obj.__dict__[self._SLOT] = value - net / 100.0
        obj.__dict__["_book"] = replace(book, float_amount=value)


@dataclass
class Portfolio:
    """Account state derived from fills.

    ``starting_cash`` is the only input that is not an event. Everything else is
    replayed, so two portfolios fed the same fills are identical.

    A thin holder over one immutable :class:`Book`. Every number a reader wants
    lives on the book, and a fill publishes a whole new one in a single rebind,
    so no reader can observe a state the account was never in.
    """

    starting_cash: float
    float_amount: float | None = _FloatInForce()
    """The only money that ever trades. ``None`` means ``starting_cash``.

    **Written as the opening mandate, read as the float in force** (see
    :class:`_FloatInForce`): the constructor argument is where the replay began,
    and the value read back is that plus every capital event applied since,
    taken from the published book. Capital events are the only thing that moves
    it; a fill never does.

    The operator's model has three quantities and this book previously held one.

        float         what may be put at risk, and it never grows
        reserve       profit swept out of the float, ratcheting upwards
        float_equity  ``equity - reserve``, what every risk rule sizes off

    ``starting_cash`` and the float come from the same place -- ``capital`` in
    configuration, by way of ``rebuild_portfolio`` -- so the default keeps every
    existing construction correct without a second config key that could drift
    away from the first. It is named separately because the two mean different
    things: ``starting_cash`` is where the replay began, and the float is the
    mandate. A book seeded from a broker balance would have them differ.

    A **mandate, not an observation**: it comes from configuration and from the
    operator's capital events, never from a fill, and no replay of fills can
    change it. It used to live on this holder because it never moved. A capital
    event moves it together with the cash, so it now lives on the book -- the
    value the holder hands out is the book's -- and the old claim that "it never
    grows" is replaced by the narrower one that only the operator's recorded act
    can make it grow or shrink.
    """
    _book: Book | None = None
    _seen_fills: set[str] = field(default_factory=set)
    real_desk: bool = False
    """Is this the book of a desk whose ledger has ever recorded a real-venue fill?

    **Rule M.** ``True`` means the $1,000 mandate is a real venue's book: a fill
    labelled with a positively simulated venue is REFUSED, flat book or not, by
    :class:`SimulatedFillRefused`. ``False`` -- the default, and what the
    Strategy Lab, the research replays and every test that constructs a
    ``Portfolio`` directly get -- is today's behaviour, byte for byte.

    It is a fact about the *ledger*, set once at construction by
    ``storage.trades.rebuild_portfolio`` from the whole list of fills it replays
    (:func:`real_venues_named`). Three things it is deliberately not:

    * **Not derived from open positions.** A real desk that has gone flat is
      still a real desk; ``/api/account`` reads ``open_positions: 0`` today.
    * **Never changed by a live fill.** One process has one broker
      (``app.py``: a broker cannot be swapped under a running engine), so a
      production book never sees two venues; a book that rewrote its own rules
      at its first real fill would change eight test files that book both.
      :meth:`_track_venue_history` reports the one mid-process transition
      instead, and the next restart applies it.
    * **Not read from the environment.** An armed and an unarmed restart build
      the same book: the environment is what failed on 21 Sep.
    """
    mandate_exclusion: MandateExclusion | None = field(
        default=None, compare=False, repr=False)
    """Set by ``rebuild_portfolio`` and only there. ``None`` on a book that never
    measured it -- unknown is not zero, so no reader is handed invented zeros."""
    _simulated_fills_counted: int = field(default=0, repr=False, compare=False)
    _simulated_net_counted: float = field(default=0.0, repr=False, compare=False)
    _first_real_fill_reported: bool = field(default=False, repr=False, compare=False)
    capital_refusals: dict[str, str] = field(
        default_factory=dict, repr=False, compare=False)
    """Capital events the replay or the live pickup read and did NOT apply, with the
    reason, by event key. Written by ``rebuild_portfolio`` and by
    ``Application._apply_capital_events`` and read by the timeline, so a recorded
    row that never reached the book is listed as such (``applied: false`` with a
    ``why``) instead of vanishing. Display only: nothing here is read by a rule."""

    def __post_init__(self) -> None:
        opening = self.__dict__.get(_FloatInForce._SLOT)
        if opening is None:
            opening = float(self.starting_cash)
            self.__dict__[_FloatInForce._SLOT] = opening
        if self._book is None:
            self._book = Book(cash=self.starting_cash)
        if self._book.float_amount is None:
            # The mandate joins the book here, so that from now on one read of
            # the book gives cash, reserve and float from the same instant.
            self._book = replace(self._book, float_amount=opening)
        # A book handed a reserve at construction still has to satisfy the
        # ratchet against what it actually holds, and the first fill would do
        # it anyway; doing it here means a portfolio that never trades still
        # reports the right split.
        self._book = self._book.swept()

    # ------------------------------------------------------------------ views
    @property
    def book(self) -> Book:
        """The account at one instant.

        A reader that needs more than one number takes this **once** and reads
        it, rather than asking the portfolio several questions and getting
        answers from either side of a fill. The per-attribute properties below
        are for readers that want exactly one number; they are each a single
        consistent read, but two of them in a row are two instants.
        """
        return self._book

    @property
    def cash(self) -> float:
        return self._book.cash

    @property
    def positions(self) -> Mapping[str, Position]:
        return self._book.positions

    @property
    def realised_pnl(self) -> float:
        return self._book.realised_pnl

    @property
    def fees_paid(self) -> float:
        return self._book.fees_paid

    @property
    def reserve(self) -> float:
        return self._book.reserve

    @property
    def friction_by_day(self) -> Mapping[dt.date, float]:
        return self._book.friction_by_day

    @property
    def fees_by_day(self) -> Mapping[dt.date, float]:
        return self._book.fees_by_day

    @property
    def realised_by_day(self) -> Mapping[dt.date, float]:
        return self._book.realised_by_day

    # ------------------------------------------------------------- ingestion
    def has_fill(self, fill_key: str) -> bool:
        """Has this exact fill already been applied?

        Public because :meth:`apply_fill` answers "already applied" and
        "refused" with the same ``False``, and the venue-discovery stage has to
        tell them apart. The first is the idempotency this whole book is built
        on and is silence; the second is a fill the venue reports and this book
        will not accept, which is a finding that has to reach an operator.

        A read, never a write: asking does not mark the fill as seen.
        """
        return fill_key in self._seen_fills

    def booked_under(self, prefix: str) -> list[str]:
        """Every fill key already applied that starts with ``prefix``.

        The venue reports a **cumulative** filled quantity per leg, so "have I
        seen this leg" is the wrong question: a later, larger cumulative on the
        same leg is a *new* execution and collides with the key the first one
        was booked under. The discovery path needs to know how much of that leg
        is already in the book, which means reading the keys rather than asking
        a yes/no about one of them.

        A list rather than the set, because the caller parses a quantity out of
        each key and the set is this book's private bookkeeping.
        """
        return [k for k in self._seen_fills if k.startswith(prefix)]

    def apply_fill(self, fill: Fill, *, fill_key: str | None = None) -> bool:
        """Apply one fill. Returns ``False`` if it was already applied.

        Idempotency is on the key, so replaying the log after a crash cannot
        double-count a position (EC-71, EC-86).

        Raises :class:`VenueMismatch` when the fill names a venue the open
        position is not held at. Nothing is mutated and the key is not
        retained, so the refusal is not a silent drop and a retry after the
        environment is repaired still books. See that class for the morning
        that bought it.
        """
        if fill.filled_at.tzinfo is None:
            # A naive timestamp has no day. `astimezone` on one assumes the
            # *host's* zone, so the same fill would be booked to a different
            # trading day depending on where the process runs, and the two
            # per-day counters the kill switch reads would be attributed to a
            # day that was never measured. Refused before anything is mutated,
            # so the book is never left half-written, and logged as an error
            # because the timestamp upstream is the thing to repair.
            log.error("refused a fill on %s with a naive timestamp: %s",
                      fill.occ_symbol, fill.filled_at.isoformat())
            return False
        if self.real_desk and is_positively_simulated(fill.venue):
            # Rule M, live half. Before the key is retained and before anything
            # is mutated, so a retry after the label is repaired still books.
            # Raised, never returned: `False` already means "already applied".
            raise SimulatedFillRefused(fill.occ_symbol, fill.venue, fill.quantity)
        key = fill_key or f"{fill.occ_symbol}:{fill.filled_at.isoformat()}:{fill.quantity}:{fill.price}"
        if key in self._seen_fills:
            return False
        self._seen_fills.add(key)

        book = self._book
        pos = book.positions.get(fill.occ_symbol) or Position(occ_symbol=fill.occ_symbol)
        qty, price = fill.quantity, fill.price

        if pos.quantity == 0 and qty < 0:
            # Selling something not held. This bot only ever buys to open and
            # sells to close, so it means a duplicate exit or a bug upstream --
            # and taking the "opening" branch would credit the proceeds to cash
            # and record an uncovered short, which is the exact position R12
            # exists to forbid and which has unbounded loss.
            #
            # Refused rather than recorded, so the book keeps agreeing with what
            # the risk engine approved, and logged as an error because a silent
            # version of this is indistinguishable from a normal exit.
            log.error("refused a sell of %s with no position open: %d @ %.2f",
                      fill.occ_symbol, qty, price)
            self._seen_fills.discard(key)
            return False

        if pos.quantity != 0 and venues_disagree(pos.venue, fill.venue):
            # **The second line, and on 2026-09-22 there was no first.**
            #
            # A fill reported by one venue against a position held at another.
            # Every branch below is wrong for it: the adding branch would
            # weighted-average a cost across two books and file the result
            # under a hyphenated label, and the closing branch -- which is the
            # one that actually ran that morning -- would realise a gain, empty
            # the position and leave the contract sitting at the venue that
            # still holds it, with the book believing it is flat.
            #
            # Refused before anything is mutated, and **raised** rather than
            # returned: `False` here already means "already applied", which is
            # silence by design, and a caller that could not tell the two apart
            # is exactly how three phantom closes were written at 09:32:41 with
            # nothing in the cycle record saying so.
            #
            # The key is discarded first, so a retry after the environment is
            # repaired is not swallowed as a duplicate.
            self._seen_fills.discard(key)
            raise VenueMismatch(fill.occ_symbol, pos.venue, fill.venue,
                                pos.quantity, qty)

        # Every branch below computes **locals**. Nothing the account holds is
        # touched until the single rebind at the end of the method, which is
        # what stops a dashboard read landing inside here from seeing a state
        # the account was never in.
        avg_cost, venue = pos.avg_cost, pos.venue
        opened_at, closed_at = pos.opened_at, pos.closed_at
        realised, realised_at_open = pos.realised, pos._realised_at_open
        last_round_trip = pos.last_round_trip
        exit_half, entry_day = pos.exit_half_per_contract, pos.entry_day
        lots = self._lots_before(pos)
        # What this fill's contracts will owe their exit: the same half-spread
        # the friction counter books for the fill below.
        fill_half = (abs(fill.spread_at_fill) * 100.0 / 2.0
                     if fill.spread_at_fill else 0.0)
        realised_pnl = book.realised_pnl
        realised_by_day = book.realised_by_day

        if pos.quantity == 0:
            # Opening a new position, at whichever venue filled it. Reset rather
            # than kept: a contract closed at one venue and bought again at
            # another is a new position, and inheriting the old label would
            # outlive the position it described.
            avg_cost = price
            opened_at = fill.filled_at
            closed_at = None
            venue = fill.venue
            # Where this round trip starts counting from. See
            # `Position.last_round_trip`: `realised` is cumulative over every
            # round trip this contract has had, and the question the entry path
            # asks is about the last one.
            realised_at_open = realised
            exit_half = fill_half
            entry_day = market_date(fill.filled_at)
            # A zero-quantity fill opens nothing: no zero-size lot is recorded.
            lots = (Lot(qty, price, fill.filled_at, fill.venue),) if qty else ()
        elif (pos.quantity > 0) == (qty > 0):
            # Adding to the same side: weighted-average the cost.
            avg_cost = (
                (avg_cost * pos.quantity + price * qty) / (pos.quantity + qty)
            )
            # The added contracts owe their own exit, at their own spread.
            exit_half = ((exit_half * abs(pos.quantity) + fill_half * abs(qty))
                         / (abs(pos.quantity) + abs(qty)))
            entry_day = market_date(fill.filled_at)
            # A second purchase is a second lot: its own size, price and clock.
            # `opened_at` stays the first purchase's, exactly as before.
            # Kept oldest-first by FILL time, not applied order: a fill that
            # arrives late must not be the first sold. (`qty` is never zero
            # here: a zero-quantity fill on a held position takes the branch
            # below, and on a flat one the opening branch above.)
            lots = _lots_oldest_first(
                (*lots, Lot(qty, price, fill.filled_at, fill.venue)))
            # The venue is not re-derived here. A fill naming a different known
            # venue never reaches this branch -- the interlock above refused it
            # -- and one naming the same venue, or naming none, leaves the
            # label exactly as the opening fill wrote it. This used to build
            # `"<first>+<other>"`, which described the contradiction instead of
            # stopping it; see `Position.venue`.
        else:
            # Reducing or closing: realise the part that closes.
            closing = min(abs(qty), abs(pos.quantity))
            direction = 1 if pos.quantity > 0 else -1
            gain = (price - avg_cost) * 100.0 * closing * direction
            realised += gain
            realised_pnl += gain
            # Eastern, like `friction_by_day` below and like the date
            # `Engine._kill_switch` asks with. This read `filled_at.date()` --
            # the UTC date on a UTC-stamped fill -- so every fill after 20:00
            # Eastern was booked to tomorrow, and the kill switch read a day
            # missing its whole evening: the losses that should have halted
            # trading were filed under a date nobody asks about.
            day = market_date(fill.filled_at)
            realised_by_day = {**realised_by_day,
                               day: realised_by_day.get(day, 0.0) + gain}
            if abs(qty) > abs(pos.quantity):
                # The fill closed the position and kept going, so what remains
                # is a *new* position on the other side, opened at this fill's
                # price. Leaving `avg_cost` at the old side's figure priced the
                # new position at the cost of the one it replaced -- long 2 at
                # $3.00 sold 5 at $1.00 became short 3 still marked at $3.00,
                # and every later close computed its gain from a number that
                # described a position no longer held.
                avg_cost = price
                opened_at = fill.filled_at
                realised_at_open = realised
                exit_half = fill_half
                entry_day = market_date(fill.filled_at)
                lots = (Lot(qty + pos.quantity, price, fill.filled_at, fill.venue),)
            else:
                # Oldest purchase first. The whole position is still sold by
                # one decision today, but which lot a partial sell consumed is
                # a fact of the fills, not of the ladder.
                lots = _lots_reduced_fifo(lots, closing)

        # The cash and the position used to move in two separate statements,
        # and the order of the two decided what a read landing between them saw.
        #
        # Buying, position-first made the contract visible while the money that
        # bought it was still counted as cash, so `equity()` briefly returned
        # cash plus a position paid for out of that same cash -- on a $2,000
        # account with a $500 contract, $2,500 of equity that never existed.
        # Selling, cash-first is the mirror: `qty` is negative on a sell, so
        # `cash -= price * 100 * qty` *credits* the account while the position
        # is still on the book at its mark. Traced with `sys.settrace` on a
        # $2,000 account -- buy 1 at $5.00, then sell 1 at $6.00 against a $6.00
        # mark, true equity $2,100 throughout -- three consecutive statements
        # were readable at **$2,700**. A $600 overstatement, in the direction
        # that loosens every gate sized against equity.
        #
        # Ordering the pair by sign made the error always an understatement,
        # which is the safe direction, but a window that only leans the right
        # way is still a window. There is now no order to get right: the cash
        # and the contract become visible in the same statement or not at all.
        quantity = pos.quantity + qty
        if quantity == 0:
            closed_at = fill.filled_at
            avg_cost = 0.0
            # The round trip that has just finished, as its own number. A
            # partial close followed by a final one is one round trip, so this
            # is the difference against where it started rather than the gain
            # on the last fill.
            last_round_trip = realised - realised_at_open
            # Flat owes no exit. A reduction keeps the per-contract figure and
            # `unpaid_exit_friction` shrinks with the quantity.
            exit_half, entry_day = 0.0, None

        fees_by_day = book.fees_by_day
        if fill.fees:
            fee_day = market_date(fill.filled_at)
            fees_by_day = {**fees_by_day,
                           fee_day: fees_by_day.get(fee_day, 0.0) + fill.fees}

        friction_by_day = book.friction_by_day
        if fill.spread_at_fill:
            # An estimated spread counts, and it is stated rather than hidden.
            # `Fill.spread_estimated` marks a figure taken from a later quote
            # because the fill was discovered at the venue rather than
            # submitted, and the alternative to counting it is counting zero --
            # which understates the day's friction in the direction that
            # loosens R7's budget and the kill switch. The provenance travels
            # on the fill and into the ledger; what must never happen is the
            # estimate being read back as a measurement.
            day = market_date(fill.filled_at)
            friction_by_day = {
                **friction_by_day,
                day: (friction_by_day.get(day, 0.0)
                      + abs(fill.spread_at_fill) * 100.0 * abs(qty) / 2.0),
            }

        position = Position(
            occ_symbol=fill.occ_symbol, quantity=quantity, avg_cost=avg_cost,
            realised=realised, fees_paid=pos.fees_paid + fill.fees,
            opened_at=opened_at, closed_at=closed_at, venue=venue,
            last_round_trip=last_round_trip, _realised_at_open=realised_at_open,
            exit_half_per_contract=exit_half, entry_day=entry_day,
            lots=lots,
        )
        # The whole fill, published at once. `swept` is applied to the finished
        # book before it is published, not to the account after -- sweeping a
        # state that existed for three statements and never described the
        # account is exactly the bug this method no longer has.
        self._book = Book(
            cash=book.cash - price * 100.0 * qty - fill.fees,
            positions={**book.positions, fill.occ_symbol: position},
            realised_pnl=realised_pnl,
            fees_paid=book.fees_paid + fill.fees,
            friction_by_day=friction_by_day,
            fees_by_day=fees_by_day,
            realised_by_day=realised_by_day,
            reserve=book.reserve,
            # **The two fields a capital event owns, carried across the fill.**
            # This is a fresh `Book(...)` built by keyword (a test pins the text
            # of the rebind, so `replace()` cannot be used), and a field left
            # out here is silently reset to its default by the NEXT FILL: the float falls back to its
            # opening value, the sweep then sees `equity - float` equal to the
            # deposit, and a deposit becomes banked profit. A direct unit test
            # (`test_a_fill_after_a_deposit_banked_the_deposit_as_profit`) fails
            # the build if either line goes.
            float_amount=book.float_amount,
            capital=book.capital,
        ).swept()
        if not self.real_desk:
            self._track_venue_history(fill, realised_pnl - book.realised_pnl)
        return True

    @staticmethod
    def _lots_before(pos: Position) -> tuple[Lot, ...]:
        """``pos``'s lots, made to account for every contract it holds.

        A position built by ``apply_fill`` always does. One constructed directly
        (a legacy caller, a test) has quantity and no lots; its contracts are
        carried as one lot priced at the position's cost and timed at its
        ``opened_at`` -- which is ``None`` when that is not known, and then the
        lot says so rather than being given a time.
        """
        if pos.quantity == 0:
            return ()
        covered = sum(lot.quantity for lot in pos.lots)
        if covered == pos.quantity:
            return pos.lots
        return (Lot(pos.quantity - covered, pos.avg_cost, pos.opened_at, pos.venue),
                *pos.lots)

    def _track_venue_history(self, fill: Fill, realised_delta: float) -> None:
        """Remember what simulated fills this (not-real-desk) book has counted.

        CM7 of the design: a store with no real-venue fill at boot records its
        first one mid-process. The book's rules do not change (``real_desk`` is
        set once), but the transition is never silent: **one ERROR**, at the
        first real-venue fill, names the net dollar amount of simulated fills
        this book has counted and says they stop counting at the next restart.
        Bookkeeping only -- it never refuses, books or writes anything.
        """
        if is_positively_simulated(fill.venue):
            self._simulated_fills_counted += 1
            self._simulated_net_counted += realised_delta - fill.fees
        elif (self._simulated_fills_counted and not self._first_real_fill_reported
                and real_venues_named([fill.venue])):
            self._first_real_fill_reported = True
            log.error(
                "the first real-venue fill (%s) has been booked on a book that "
                "has counted %d simulated fill(s), net %s. From the next restart "
                "the mandate counts real-venue fills only, so they stop counting "
                "and cash and reserve will shift by their amount (Rule M); this "
                "process keeps its book until then",
                fill.venue, self._simulated_fills_counted,
                signed_usd(self._simulated_net_counted))

    # ------------------------------------------------------- the float split
    @property
    def float_cash(self) -> float:
        """Spendable cash with the reserve taken out of it.

        Realised profit lands in ``cash``, so a reserve carved out of equity has
        to come out of cash as well or the money would be counted as swept and
        still be available to spend. Keeping the two in step is also what keeps
        ``float_equity - float_cash`` equal to the marked value of the open
        positions, which is the quantity R15 and R16 measure exposure with.

        May go negative when open positions are worth less than the swept
        profit. Reported with its sign; the clamp belongs at the one caller that
        needs it (buying power, where no power is not negative power).
        """
        return self._book.float_cash

    def float_equity(self, marks: Mapping[str, float] | None = None) -> float:
        """Equity minus the reserve: the money the risk rules may size against.

        This is what ``AccountState.equity`` carries. Every rule that sizes a
        position reads that field -- R2's per-position cap, R7's friction
        budget, R15's exposure ceiling -- so if swept profit reached it the
        float would silently grow by exactly the amount the sweep was supposed
        to remove, and the model would be defeated rather than merely bent.

        Marked, unlike the sweep above. Sizing against the value the book
        actually has is the point of marking, and an unrealised gain that
        loosens a gate is temporary by construction: the moment it is realised
        the sweep takes it, and the moment it evaporates it was never there.
        An unrealised loss tightens every gate immediately, which is the
        conservative direction and is the one that matters.
        """
        return self._book.float_equity(marks)

    # ---------------------------------------------------------- capital events
    def has_capital_event(self, event_key: str) -> bool:
        """Has this exact event already been applied? A read; it marks nothing."""
        return any(c.event_key == event_key for c in self._book.capital)

    def apply_capital_event(self, ev: CapitalApplied, *,
                            enforce_reserve: bool = True) -> bool:
        """Apply one capital event. ``False`` if it was already applied.

        Idempotent on ``ev.event_key``: a restart replays the table and the live
        pickup reads it every cycle, and the two must not both add a deposit.

        Publishes **one** new :class:`Book` (cash, reserve, float and the applied
        record together), so no reader can pair the new cash with the old float.
        Nothing the event touches is a profit-and-loss figure; the sweep is not
        run, because every kind moves ``equity`` and ``float`` (or ``reserve``)
        by the same amount and ``equity - float`` is unchanged -- which is also
        why an event commutes with fills: the final cash, reserve and float do
        not depend on where in the fill stream the event falls.

        Raises :class:`CapitalEventRefused` when a release is larger than the
        reserve, because a negative reserve sizes every cap on money that does
        not exist. ``enforce_reserve=False`` is for the one caller that is a
        measuring instrument rather than the mandate, the Rule M whole-book
        replay: its reserve is a different number from the counted book's
        (it has the simulated loss before the peak), and a release the counted
        book legitimately made can exceed it. There the reserve is allowed to go
        negative and nothing is refused.
        """
        book = self._book
        if any(c.event_key == ev.event_key for c in book.capital):
            return False
        reserve = book.reserve + ev.reserve_cents / 100.0
        if ev.kind == "reserve_release" and enforce_reserve:
            if ev.amount > book.reserve + _RESERVE_TOLERANCE:
                raise CapitalEventRefused(
                    f"refused a reserve release of ${ev.amount:,.2f}: the reserve is "
                    f"${book.reserve:,.2f}, and a negative reserve would size every "
                    f"cap on money that does not exist")
            reserve = max(reserve, 0.0)
        capital = (*book.capital, ev)
        # The float is recomputed from the opening mandate and exact cents, never
        # accumulated, so it carries no rounding noise from the order of events.
        float_amount = (self.__dict__[_FloatInForce._SLOT]
                        + sum(c.float_cents for c in capital) / 100.0)
        self._book = replace(
            book, cash=book.cash + ev.cash_cents / 100.0, reserve=reserve,
            float_amount=float_amount, capital=capital)
        return True

    def float_on(self, day: dt.date) -> float:
        """The float that was in force on one Eastern trading day.

        The opening mandate plus every applied event whose ``effective_date`` is
        on or before ``day``. The losing-streak halt measures each past day's
        loss against THIS, never against the current float: a day that lost $60
        on a $1,000 float was a 6% day, and a deposit made since must not turn it
        into a 4.6% one that stops counting toward a streak.
        """
        cents = sum(c.float_cents for c in self._book.capital
                    if c.effective_date <= day)
        return self.__dict__[_FloatInForce._SLOT] + cents / 100.0

    @property
    def contributed(self) -> float:
        """What has been put in: ``starting_cash`` + deposits - withdrawals.

        A release moves money inside the account and contributes nothing. This is
        what the account's equity is measured against: on a flat book
        ``equity - contributed`` is exactly the realised profit less fees, i.e.
        the sum of the round trips' net -- the invariant ``book_total`` is built
        to satisfy now that the float is no longer constant.
        """
        return self.starting_cash + sum(c.cash_cents for c in self._book.capital) / 100.0

    def apply_order(self, order: PlacedOrder) -> int:
        """Apply every fill on an order. All of them, or none of them.

        Raises :class:`VenueMismatch` **before applying anything** when any
        fill names a venue one of the positions it touches is not held at. The
        check is a separate pass on purpose: raising from inside the loop would
        leave an order half-booked, and "a partially booked order would leave
        the ledger and the book disagreeing about an order that is one row in
        ``order_events``" is a rule this repository already holds on the
        discovery path.

        **The key carries the leg's cumulative fill quantity**, qualified
        exactly the way ``Engine._book_discovered`` qualifies a
        venue-discovered delta: ``"{idempotency_key}:{i}:{cumulative:g}"``.
        It used to be the bare ``"{idempotency_key}:{i}"``, which books once
        and then answers every later question about that leg as "fully
        booked" regardless of size -- ``Engine._unbooked_deltas`` reads an
        unqualified key as covering *whatever cumulative it is asked about*,
        because a key written before this qualifier existed carried no
        quantity to compare against. A partial fill (1 of 2) booked this
        way, followed by the same order later reporting FILLED 2 of 2
        through reconcile -- which quotes this process's own decision back,
        since ``reconcile`` returns this process's live orders under their
        original idempotency key -- read ``delta = cumulative - cumulative
        == 0`` every time, and the second contract was never booked: the
        venue held 2, this book held 1, and the exit stage sold only the one
        it knew about, for ever (BLIND-RUN-REST2, survivor 101).

        **Only the delta is applied, never the raw fill.** A venue's fill
        carries the *cumulative* filled quantity for its leg
        (``WebullBroker._fills_from_row`` reads ``cumulative_quantity``), so
        qualifying the key by that cumulative and then applying the fill
        as-is books the **whole new cumulative on every call**, not the
        amount that is actually new: 1 of 2 applied, then the same order
        reporting 2 of 2 applied again in full, leaves the book holding 3.
        ``broker.base.booked_delta`` is asked the same question
        ``Engine._unbooked_deltas`` asks of the live book -- what, of this
        leg's existing keys, is already covered -- against this portfolio's
        own ``booked_under``, so a bare pre-qualifier key from a replayed
        ledger is read as the whole cumulative then known (conservative: it
        can only under-book, never double-book) and a genuinely larger
        cumulative books only its difference.
        """
        for fill in order.fills:
            if self.real_desk and is_positively_simulated(fill.venue):
                raise SimulatedFillRefused(fill.occ_symbol, fill.venue,
                                           fill.quantity)
            pos = self._book.positions.get(fill.occ_symbol)
            if (pos is not None and pos.quantity != 0
                    and venues_disagree(pos.venue, fill.venue)):
                raise VenueMismatch(fill.occ_symbol, pos.venue, fill.venue,
                                    pos.quantity, fill.quantity)
        applied = 0
        for i, fill in enumerate(order.fills):
            # The idempotency key, not the order id. The order id came from a
            # per-process counter that restarted at zero, so after a restart a
            # genuinely new fill collided with a replayed one and was dropped
            # from the book without a word. The idempotency key is deterministic
            # and is what the ledger stores, so the two agree by construction.
            base = f"{order.idempotency_key}:{i}"
            cumulative = abs(fill.quantity)
            existing = self.booked_under(base)
            result = booked_delta(base, cumulative, existing)
            if result is None:
                continue
            delta, key = result
            sign = 1 if fill.quantity > 0 else -1
            delta_fill = replace(fill, quantity=sign * delta)
            if self.apply_fill(delta_fill, fill_key=key):
                applied += 1
        return applied

    # ------------------------------------------------------------------ views
    #
    # One line each, and every one of them a single read of the published book.
    # The bodies live on :class:`Book`, which is the object that actually holds
    # a consistent account; these exist so the hundred or so existing callers
    # that ask the portfolio a question keep working unchanged. A caller that
    # needs *two* of these numbers to agree with each other must take
    # :attr:`book` once instead -- two calls here are two instants.
    @property
    def open_positions(self) -> list[Position]:
        return self._book.open_positions

    def closed_at_a_loss_since(self, since: dt.datetime) -> list[str]:
        return self._book.closed_at_a_loss_since(since)

    def friction_spent(self, day: dt.date) -> float:
        return self._book.friction_spent(day)

    def friction_reserved(self, day: dt.date) -> float:
        return self._book.friction_reserved(day)

    def friction_committed(self, day: dt.date) -> float:
        return self._book.friction_committed(day)

    def realised_on(self, day: dt.date) -> float:
        return self._book.realised_on(day)

    def fees_on(self, day: dt.date) -> float:
        return self._book.fees_on(day)

    def day_loss_fraction(self, day: dt.date, *, equity: float) -> float:
        return self._book.day_loss_fraction(day, equity=equity)

    def equity(self, marks: Mapping[str, float] | None = None) -> float:
        return self._book.equity(marks)

    def unpriceable(self, marks: Mapping[str, float] | None = None) -> list[str]:
        return self._book.unpriceable(marks)

    # There is deliberately no `replay` here. The one rebuild path is
    # `storage.trades.rebuild_portfolio`, which boot runs and which records and
    # skips a cross-venue fill. A `Portfolio.replay` over `apply_order` raised
    # `VenueMismatch` on the live ledger's own shape, had no production caller,
    # and let restart tests prove a method no process ran.


def per_contract_ceiling(config: dict, *, key: str = "max_cost_per_contract") -> float:
    """The operator's dollar ceiling on one contract AND on one position, or ``inf``.

    ``max_cost_per_contract`` (the operator's "max $250"). **Zero, absent and
    anything that is not a positive finite number mean NO ceiling**, exactly as
    R16 reads it (``if max_contract:``) and as ``config.py`` documents for the key.
    A bare ``min(cap, max_cost_per_contract)`` turned a ceiling of ``0`` into a cap
    of $0 and refused every entry at R2 while R16 would have allowed them, and
    made the proposer rank nothing -- the "rank only what you can buy" mistake
    from the other side.

    One definition for the three places that apply it: R2's per-position cap,
    the proposer's ``affordable_cap`` and the candidate filter that mirrors R2.

    ``key`` (4 Nov 2026, R2-LONG-TERM-CAP): R2 calls this with
    ``key="long_term_max_cost_per_contract"`` for a long-term intent, the
    operator's own dollar figure for that strategy (LONG-TERM, 27 Oct 2026:
    "$2,000 at place... maximum of $1,000" per contract), rather than the
    general key every other proposer's contracts are small enough to clear.
    Same zero/absent/non-finite-means-no-ceiling semantics either way.
    """
    try:
        value = float(config.get(key))
    except (TypeError, ValueError):
        return math.inf
    return value if math.isfinite(value) and value > 0 else math.inf


def affordable_cap(config: dict, portfolio: object | None = None,
                   marks: dict[str, float] | None = None) -> float:
    """What **this** account can pay for one contract, not what a fresh one could.

    "Rank only what you can buy" is a standing rule here, and it was written
    after ranking-then-filtering left the engine proposing nothing for a full
    session while 23 affordable contracts sat in the delta band unexamined. The
    cap that enforced it was computed from ``config["capital"]`` -- the float as
    declared, not the float as it stands.

    Those are the same number only on a book that has never traded. R2 sizes off
    ``AccountState.equity``, which is live float equity, so a drawn-down account
    ranks contracts it will then reject: at a $500 float down to $434.92 the
    proposer offered $250 and R2 allowed $217.46. The gap widens with every
    loss, which is precisely when proposing things that cannot be bought is
    least affordable.

    Falls back to the declared capital when there is no **book** yet -- the
    first cycle of a fresh process, and every test that builds a proposer
    without one. That is different from a book with nothing left in it, which
    is the case immediately below.

    **The basis is the same one R2 sizes the position cap on, never more than
    it.** Until 2026-09-24 this read ``float_equity(marks)`` alone -- marked --
    while R2 was moved to ``min(equity, cash + held cost)`` on 2026-09-23 to
    stop an unrealised gain from loosening the per-position cap. Left
    unmatched, the two drifted: with one winner marked up, this function still
    offered the marked cap, the desk's one ranked candidate for a signal spent
    itself on a contract R2 then refused every cycle, and the cheaper
    affordable contract behind it was never proposed -- "rank only what you can
    buy" again, this time from the cap side rather than the ranking side.
    Measured: an $847.72 float holding one $200 contract marked to $400 offered
    a $250 cap while R2's basis was $212 (25% of $847.72 at cost). The lesser of
    the two, so a drawn-down book is unaffected -- an unrealised *loss* already
    tightens both sides immediately, which is the case the function above this
    exists to fix.

    **The dollar ceiling is the position cap's too** (capital ledger, design 4.8).
    ``min(base * fraction, max_cost_per_contract)`` is what R2 allows one POSITION
    to cost, and the candidate filter that mirrors R2 now takes it from here
    instead of removing the ceiling. Money added to the float buys more
    positions, never a bigger one: raising trade size is one explicit setting,
    not a side effect of a deposit. A ceiling of zero means no ceiling
    (:func:`per_contract_ceiling`).
    """
    frac = float(config["max_position_fraction"])
    hard = per_contract_ceiling(config)
    base = float(config["capital"])
    if portfolio is not None:
        try:
            live = float(portfolio.float_equity(marks or None))
            live = min(live, float(portfolio.float_equity(None)))
        except Exception:
            live = base                      # never raises: a cap is not a place to fail
        else:
            # A book that has grown past its float is already swept, so this is
            # the float. A book below it is what we actually have.
            #
            # **And a book at or below zero ranks nothing.** This fell back to
            # the declared capital, which inverts the rule the whole function
            # exists to enforce: an account with no float equity left was
            # offered contracts at the full $250 cap that R2 would then reject
            # at $0. It is not hypothetical. Lowering `TBOT_CAPITAL` after a
            # drawdown replays the same ledger onto a smaller opening balance
            # and recharges every historical loss -- measured, a $500 float
            # that had lost $250 reopened at TBOT_CAPITAL=250 with cash
            # **-$130.40** -- and this branch then ranked at a $125 cap while
            # R2 sized off a negative equity. Zero is the honest answer: a book
            # that can buy nothing must propose nothing, and the refusal is
            # then visible as "no candidates" rather than as a rule rejection
            # of something that should never have been offered.
            base = live if live > 0 else 0.0
    return min(base * frac, hard)
