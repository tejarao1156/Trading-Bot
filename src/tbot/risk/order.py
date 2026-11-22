"""Order intent — what the risk manager inspects before anything reaches a broker."""

from __future__ import annotations

import datetime as dt
from collections.abc import Mapping
from dataclasses import dataclass, field
from enum import StrEnum

from tbot.data.chain import OptionQuote

__all__ = ["UNKNOWN_RIGHT", "AccountState", "Leg", "OrderIntent", "OrderType", "Side"]

UNKNOWN_RIGHT = "?"
"""The member of :attr:`AccountState.long_term_open_rights` for an open ``long_term`` lot whose option right
could not be read from its OCC symbol (LONG-TERM-ONE-SIDE, wave 3). Unknown is not "no lot": R22 refuses
every ``long_term`` buy while one is held. One literal for the producer (``Engine._account_state``), the
rule and the replays."""


class Side(StrEnum):
    BUY = "buy"
    SELL = "sell"


class OrderType(StrEnum):
    LIMIT = "limit"
    MARKET = "market"     # defined so it can be rejected explicitly, never used


@dataclass(frozen=True, slots=True)
class Leg:
    quote: OptionQuote
    side: Side
    ratio: int = 1

    @property
    def is_short(self) -> bool:
        return self.side is Side.SELL


@dataclass(frozen=True, slots=True)
class OrderIntent:
    """A proposed trade, before any gate has run."""

    legs: list[Leg]
    quantity: int
    limit_price: float                # net debit per contract, in dollars per share
    order_type: OrderType = OrderType.LIMIT
    submitted_at: dt.datetime | None = None
    profit_target: float | None = None   # dollars per contract
    horizon: str = "swing"               # "intraday" | "swing"
    quote_age_s: float = 0.0
    underlying_age_s: float = 0.0
    meta: dict = field(default_factory=dict)

    @property
    def is_spread(self) -> bool:
        return len(self.legs) > 1

    @property
    def net_debit(self) -> float:
        """Cost of the **whole order** in dollars, size included.

        Named per-contract in its own docstring until 2026-09-09 while
        multiplying by quantity, next to a `profit_target` that really is per
        contract. R6 compared the two and rejected every order above one
        contract; the docstring was the reason nobody saw it.
        """
        return self.limit_price * 100.0 * self.quantity

    @property
    def has_uncovered_short(self) -> bool:
        """A short contract with no long contract of the same right and expiry.

        **Counted, not matched.** Until 2026-09-23 each short leg asked only
        whether *some* long of its right and expiry had a ratio at least its
        own, and never consumed it, so ``[BUY C380, SELL C390, SELL C400]``
        found the one C380 twice and passed R12 with its second short naked.
        Per (right, expiry) the long ratios must now sum to at least the short
        ratios. A long call bounds any short call of its expiry whatever the
        strikes, and likewise for puts, so the count is the whole question.

        A short leg whose ratio is below one is malformed and is read as
        uncovered: summing it would let it subtract from the other shorts. A
        long whose ratio is below one covers nothing.

        Guarded by ``test_one_long_leg_was_counted_as_covering_two_short_legs``.
        """
        net: dict[tuple[str, dt.date], int] = {}
        for leg in self.legs:
            key = (leg.quote.right, leg.quote.expiry)
            if leg.is_short:
                if leg.ratio < 1:
                    return True
                net[key] = net.get(key, 0) - leg.ratio
            else:
                # A malformed long covers nothing, and cannot turn an order
                # with no short in it into one R12 refuses.
                net[key] = net.get(key, 0) + max(leg.ratio, 0)
        return any(v < 0 for v in net.values())

    @property
    def spread_width(self) -> float | None:
        if not self.is_spread:
            return None
        strikes = [leg.quote.strike for leg in self.legs]
        return max(strikes) - min(strikes)

    def round_trip_friction(self) -> float | None:
        """Total dollars of bid-ask crossed to enter and exit this position.

        A spread crosses two markets, which is why narrow spreads lose to
        friction and wide ones do not.
        """
        total = 0.0
        for leg in self.legs:
            f = leg.quote.round_trip_friction()
            if f is None:
                return None
            total += f * leg.ratio
        return total * self.quantity


@dataclass(frozen=True, slots=True)
class AccountState:
    """What the risk manager needs to know about the account right now."""

    equity: float
    """**Float equity, never the book's total.** ``equity - reserve``.

    The name is the one every rule already reads and is kept for that reason;
    what it carries is not. The operator's model has a float that never grows, a
    reserve of swept profit that ratchets upwards and never comes back, and
    ``float_equity = equity - reserve`` as the only figure anything is sized
    against. R1's margin floor, R2's per-position cap, R7's friction budget and
    R15's exposure ceiling all read this field, so swept profit arriving here
    would grow the float by exactly what the sweep removed -- silently, and in
    the direction that loosens every gate at once.

    Producers: :meth:`tbot.engine.Engine._account_state` passes
    ``Portfolio.float_equity(marks)``. ``LabRunner._account_state`` passes its
    book's plain equity, deliberately: the lab's money is invented, its broker
    is the internal simulator, and it has no float to protect.

    Guarded by ``test_a_swept_profit_never_reaches_account_state_equity``.
    """
    cash: float
    """**Float cash**: ``cash - reserve``, on the same reasoning.

    Realised profit lands in cash, so a reserve taken out of equity and left in
    cash would be swept and spendable at once. It also has to move with equity
    because R15 and R16 measure deployed exposure as ``equity - cash``, and that
    difference is the marked value of the open positions only while both sides
    carry the same reserve.
    """
    buying_power: float
    account_type: str = "margin"            # "margin" | "cash"
    friction_spent_today: float = 0.0
    open_positions: int = 0
    maintenance_excess: float = 0.0
    trades_today: int = 0
    long_term_trades_today: int = 0
    """Entries the long-term strategy filled on today's Eastern market date (LONG-TERM, 27 Oct
    2026). R20's own input, counted separately from :attr:`trades_today` (which Friday-mode
    capped at 1 for every OTHER proposer): a long-term fill must not consume, or be blocked by,
    the other proposers' one-trade cap, and vice versa. Defaulted to 0 so every EXISTING
    ``AccountState`` construction (the lab, every test fixture that does not name it) is
    unaffected -- additive, like :attr:`trades_today` itself. Producer: ``Engine._account_state``,
    from ``tbot.paper_trading.storage.long_term_log.LongTermLog.fires_on`` the same way ``trades_today`` reads
    the book."""
    long_term_open_cost: float = 0.0
    """Cost basis of every currently-OPEN long-term lot, summed, in dollars (B3, 28 Oct 2026).

    R21's own input: the operator's "we can have 2,000 dollars at place" (``long_term_capital_
    dollars``) is an envelope on money the strategy has IN PLACE, not on one order, so a single
    per-contract field (:attr:`held_cost_by_occ`, keyed on one OCC symbol) cannot answer it --
    five different $500 contracts are five different keys there, and the dial would have to sum
    them all itself. This field does that summing once, in the one place account state is already
    built.

    Read fresh for every candidate exactly as :attr:`long_term_trades_today` already is -- never
    a count cached at the top of the cycle (CLAUDE.md section 4: "account state is recomputed for
    every candidate, never once per tick"); a lot that fills mid-cycle is in this sum before the
    next candidate is judged. Defaulted to 0.0 so every EXISTING ``AccountState`` construction is
    unaffected -- additive, like :attr:`long_term_trades_today` itself. Producer:
    ``Engine._account_state``, summing ``Position.cost_basis()`` over every open position
    ``Engine._is_long_term_lot`` reads as this strategy's own -- the same hook the exit dispatch
    already uses, so "is this lot long-term" has exactly one answer in the engine, not two that
    could disagree. ``0.0`` with no hook wired (the strategy off, or a hand-built engine), the
    same default every other long-term producer falls back to.

    Before this field existed, nothing read ``long_term_capital_dollars`` at all: it was parsed
    into ``LongTermProfile.capital_dollars`` and never consulted by any rule. A run of five $500
    long-term lots filled $2,500 of open cost with the dial set to $2,000; only R20's unrelated
    5-fires-a-day cap, not this dial, stopped a sixth.
    """
    spent_today: float | None = None
    """Premium paid to open positions on the Eastern market date, in dollars.

    What the operator's ``daily_trading_budget`` is actually about. R16 was
    reading ``equity - cash`` for it, which is mark-to-market exposure: it
    counts positions opened on earlier days and it moves with the mark rather
    than with anything the account spent, so a position bought last week and
    marked at the budget exhausted "today's" budget before the opening bell.

    ``None`` rather than ``0.0`` because unknown is not zero and a zero here
    would silently hand back a whole budget nobody measured. Neither producer
    supplies it yet -- ``Engine._account_state`` and ``LabRunner._account_state``
    both have to sum the day's entry debits from the book -- and until one does,
    R16 keeps enforcing the exposure figure and says in its rejection that that
    is what it measured.
    """

    held_cost_by_occ: Mapping[str, float] | None = None
    """Cost basis already committed to each held contract, in dollars, by OCC.

    **What ``open_positions`` above cannot say.** That field is a bare count,
    and a count cannot see concentration: ``Portfolio.positions`` is keyed on
    the contract, so buying the same OCC symbol three times is *one* position
    and the count stays at one. R2 read nothing else about the book, so it
    tested each arriving order's ``net_debit`` against ``equity x 0.25`` in
    isolation and three separate one-lot orders for the same contract each
    passed it, and passed all eighteen rules with it.

    Measured by execution on a $1,000 float with the $142 contract the suite
    uses: lots 1-6 were all ALLOWED and one contract reached **$852.00 = 3.41x
    the $250 cap = 85.2% of the float** before anything refused -- and what
    refused was R15's portfolio ceiling, not the per-position cap that exists
    for exactly this. Two lots on the live book had already done it for real:
    ``TSLA260925C00397500`` at a $294.00 basis was 126% of the cap then in
    force, and ``TSLA260928C00390000`` at $466.00 was 200% of it.

    ``None`` means **not supplied**, never "holds nothing". Unknown is not zero,
    and a zero here would be the optimistic reading -- it says the account is
    flat in every contract, which is precisely the false belief the defect was
    made of. R2 falls back to measuring the arriving order alone when it is
    ``None`` and says so in its verdict rather than implying it checked the
    book. A *supplied* mapping is complete, so a symbol absent from it really is
    held at zero.

    Producers. :meth:`tbot.engine.Engine._account_state` -- the only one on the
    trading path -- supplies it from ``Position.cost_basis()`` over
    ``Portfolio.open_positions``, read from the same single list its
    ``maintenance_excess`` and ``open_positions`` come from so the three cannot
    describe different instants. ``LabRunner._account_state``
    (``tbot/shadow_learning/research/lab.py``) and ``ExitReplay.account_state``
    (``tbot/research/intraday_exit_replay.py``) do not supply it and so keep the
    old per-order reading; both are research paths that cannot reach a venue.

    Guarded by
    ``test_no_account_state_producer_on_the_trading_path_leaves_r2_blind``.
    """

    long_term_open_rights: frozenset[str] = frozenset()
    """The option rights, ``"C"`` and ``"P"``, of every currently-OPEN long-term lot, and :data:`UNKNOWN_RIGHT`
    for a lot whose right could not be read (LONG-TERM-ONE-SIDE, wave 3, row 18).

    R22's own input: "no opposite-side lot while one is held". A set of sides, because R22 asks which sides are
    held and not how much: how much is :attr:`long_term_open_cost`'s question (R21). Filled in the same pass
    over the book as that sum, by ``Engine._account_state``, so the two always describe the same lots: a lot
    counts in both or in neither, and the one hook that says which lots are long-term's own
    (``Engine._counts_in_the_long_term_envelope``) is asked once per lot. The right is read from the lot's OCC
    symbol, never from the log's own ``side`` string, so a lot the hook cannot classify (it raised) still has a
    side; an unreadable OCC symbol is :data:`UNKNOWN_RIGHT`, not nothing.

    Read fresh for every candidate, never once per tick (CLAUDE.md section 4): a lot sold or filled earlier in
    the same cycle is in or out of this set before the next candidate is judged.

    Defaulted to the empty set so every EXISTING ``AccountState`` construction (the Lab, the replays, every test
    fixture that does not name it) is unchanged: empty means "no long-term lot is held", which is true of every
    producer that has no long-term lots. Producers: ``Engine._account_state`` (the trading path) and, for the
    rule loop's replay of a ``long_term`` rule, ``tbot.research.intraday_exit_replay._ReplayBook.account_state``
    (given the rights of the rule's own open lots by ``shadow_learning.rules.research.replay._account``)."""

    def held_cost(self, occ: str) -> float | None:
        """Dollars of cost basis already committed to ``occ``.

        ``None`` when the producer did not supply the mapping at all -- which is
        a different fact from holding none of it, and the caller has to tell
        them apart.
        """
        if self.held_cost_by_occ is None:
            return None
        return float(self.held_cost_by_occ.get(occ, 0.0))
