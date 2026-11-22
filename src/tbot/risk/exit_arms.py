"""The four pre-registered exit arms, as pure functions (EA-1).

**Built and not yet called, pending the engine step (EA-2).** Nothing under
``src/`` imports this module yet. It is the one implementation the engine's
shadow step, the replay script and the report will all call
(``docs/audit/research/exits-replay.md`` sections 4.2 and 5), written first so
that the live path and the replay cannot drift into two copies of a predicate.

The research's verdict was *not* to change the live exits: eleven real round
trips cannot tell any rule from the ladder (adjusted p = 0.48). So each real lot
is graded in shadow against four arms fixed in code now, paired with the real
exit. Changing an arm later is a new trial, not an edit.

==========  ====================================================================
HOLD60      sell at 60 trading minutes of the lot's OWN age (primary)
HOLD30      the same at 30
GB30C       sell when the sellable bid is at or below 0.70 x the CONFIRMED high,
            seeded at the lot's own first sellable, armed from the first
            evaluation and NOT gated at breakeven
MOM3        sell when the underlying's 3-minute change is against the lot, or
            the sellable is at or below 0.75 x the RAW high (information arm)
==========  ====================================================================

One more in the live shadow, added 5 Oct 2026 for the QUICK-PROFIT decision (shadow rows
only, no live effect; the live tier is the single fixed ``ExitRules.quick_profit_dollars``):

==========  ====================================================================
TP8         sell when the sellable BID is at least the lot's price paid + $8 a
            contract (a fixed take-profit, sold at the bid). It sits BELOW the
            live $12 tier, so it fires first and is observable while the tier is on
==========  ====================================================================

Three more in the live shadow, added 13 Oct 2026 for the DYN-LITE decision (STACK-1; shadow
rows only, no live effect). They are the evidence stream for the early cut of a lot that never
got into profit and for a price-only profit exit, both from
``docs/audit/research/wk-dynamic-exit-replay-2026-10-13.md``:

==========  ====================================================================
CUT5        the loser cut at 5 trading minutes: sell when the lot's own age is
            at least 5 minutes, the sellable bid is BELOW the price paid and no
            readable bid since the fill has reached paid + $5. No indicator
CUT10       the same at 10 trading minutes -- the live ``LOSER_CUT`` default
D7P5        price only: once a readable bid has been at or above paid + $5, sell
            at the first readable reading below the previous one (the replay's D7
            reference, built as worded in the DYN-LITE brief: the gate is LATCHED
            by an earlier peak, which the replay ran as its LATCH sensitivity;
            its primary convention also required the firing reading to still be
            at or above paid + $5)
==========  ====================================================================

All three lean on a high-water mark this process must have measured, so a lot opened before the
process started is ``ineligible_restart`` for them, exactly as for GB30C and MOM3. There is NO
MACD arm: the replay's D6a needs a multi-session indicator history chain that the shadow does
not have. They are new arms and are graded from their own first row.

**D7P5 is NOT the live ``ExitReason.GIVEBACK`` rung, and the two differ on purpose (PROFIT-TURN,
13 Oct 2026).** D7P5 is the arm as defined above -- the first reading below the PREVIOUS one once
a bid has touched paid + $5 -- designed and replayed on one reading a minute. The live rung is
:func:`giveback_fraction_trigger`: once the gate has latched, sell when the fresh bid is at least
``max(two ticks, giveback_fraction x the peak gain)`` below the HIGHEST readable fresh bid since
the fill. A one-cent flicker does not trip it at any read rate: a previous-reading rule sells
every gain at the first one-cent flicker the instant the gate latches once readings arrive every
two or three seconds. It is NOT invariant to the read rate -- it is judged on the peak the reads
have SEEN, so a faster read sees more peaks and sells more often (600 against 429 sales of 800
same-path hours read every second against every minute, in the independent verifier's run; the
live cycle is 60 s). The arm stays exactly as defined -- it is the evidence stream and must keep
meaning what it meant -- so it now measures the more sensitive alternative against the real
exit; the live rule has no shadow twin (an arm identical to the live exit is preempted by it and
would read "no difference" for ever), and its evidence is the real round trips.
``test_the_giveback_shadow_arm_was_redefined_to_match_the_live_rule`` holds the arm to its
pre-change decisions.

**Three arms are evaluated OFFLINE, not in the live shadow** (QUICK-PROFIT-2, 13 Oct 2026),
and are in :data:`OFFLINE_ARMS`, never in :data:`ARMS`:

==========  ====================================================================
TP15 TP25   sell at the BID >= the price paid + $15 or $25 a contract
LK12_6      a profit lock that drags with the price: nothing until the bid
            reaches paid + $12; then the larger of paid + $6 and (the highest bid
            since the fill - $6), only ever moving up; sells when the bid falls
            to it
==========  ====================================================================

The live shadow evaluates an arm only while the lot is in the book, and with the tier on
the live exit sells the lot at +$12. An arm whose trigger is above +$12 can therefore NEVER
fire in the live shadow, and the lock (armed at +$12, sold only after a fall) cannot get past
its arming: each would sit in the report as "compared, no difference" for ever and reach the
sample floor on a history of zeros (``test_an_arm_the_live_exit_always_preempted_read_as_no_
difference``). What cannot be observed is not evidence of no difference. They are studied
offline from the recorded book instead (``scripts/replay_exit_arms.py``, the exit-replay
study), which walks the whole recorded bid path of each lot, and never write a shadow row.

**What this module will not do.** It performs no I/O, reads no clock, and reads
no configuration at import or at construction: nothing here builds an
``ExitRules``, because ``ExitRules()`` resolves two defaults from ``load_config``
(the ``_default_trend_exit_fee`` lesson, ``tbot.risk.exits``). The caller hands
in the ``ExitRules`` it already holds. Every time is passed in and must be
timezone-aware; a naive one raises ``ValueError``.

**Unknown is not zero.** A bid that cannot be read, a quote older than the
trail's freshness gate, a missing look-back and a missing underlying all return
``None``, never ``False``: "it did not fire" and "nobody could tell" are
different claims, and the second is counted as an unevaluable cycle. A
look-back older than the lot's own fill is ignored for the same reason, since
it would describe a move the lot never held through.

**Per-lot, never per-position.** The engine times, trails and sizes a position
by its first lot (``portfolio.py``; the replay found 8 of 11 trades inside a
two-lot position). Every function here takes one lot's own fill time and price,
and the state for a lot is keyed by :class:`ArmKey` -- venue, contract, the
lot's own fill time and the arm. See
``test_a_second_lot_inherited_the_first_lots_clock`` and
``test_a_second_lot_inherited_the_first_lots_high_water_mark``.

**Pricing.** A verdict is decided on one observation and priced on the next
(the repository's convention; ``would_exit_price``). The firing observation's own
bid is kept beside it (``bid_at_signal``) so both conventions are stored and the
report judges on the pessimistic one. Fees are the ledger's $0.12 a round trip
per contract. The session-end flatten always wins: an observation at or after
the flatten moment is the flatten, whatever an arm says.
"""

from __future__ import annotations

import datetime as dt
import math
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from types import MappingProxyType
from typing import NamedTuple

from tbot.compute.timeto import market_date
from tbot.market_calendar import session_for
from tbot.risk.exits import (
    ExitRules,
    GivebackReading,
    event_aware_rules,
    fresh_printed_bid,
    trading_hours_between,
    update_high_water_mark,
)

__all__ = [
    "ALL_ARMS",
    "ARMS",
    "ELIGIBLE",
    "GIVEBACK_MIN_DROP",
    "INELIGIBLE_RESTART",
    "OFFLINE_ARMS",
    "ROUND_TRIP_FEES",
    "ArmKey",
    "ArmLot",
    "ArmObservation",
    "ArmOutcome",
    "ArmReport",
    "ArmSpec",
    "ArmState",
    "ArmStep",
    "PricedVerdict",
    "ReportRow",
    "arm_report",
    "cap_trigger",
    "downtick_trigger",
    "eligibility",
    "evaluate_arm",
    "evaluate_lots",
    "giveback_fraction_trigger",
    "giveback_step",
    "giveback_trigger",
    "independent_window_count",
    "lock_trigger",
    "loser_cut_trigger",
    "lot_net",
    "momentum_trigger",
    "pair_with_real",
    "price_verdict",
    "replay_arm",
    "session_flatten_at",
    "take_profit_trigger",
    "underlying_change",
]

ROUND_TRIP_FEES = 0.12
"""Dollars a round trip costs one contract: the ledger's $0.05 buy plus $0.07 sell."""

SHARES_PER_CONTRACT = 100

MOM_LOOKBACK_S = 180.0
"""MOM3 compares the underlying with its print this many seconds earlier."""

MOM_LOOKBACK_TOLERANCE_S = 40.0
"""How far from the 180 s target the earlier print may sit and still count."""

_BID_EPSILON = 1e-9
"""Absorbs binary rounding in ``bid <= (1 - g) * high`` so 0.70 x 1.00 fires at 0.70."""

_CAP_EPSILON_MIN = 1e-6

ELIGIBLE = "eligible"
INELIGIBLE_RESTART = "ineligible_restart"
"""A lot opened before this process started has no high-water mark this process
measured; the live trail ignores such lots for the same reason."""

FIRED = "fired"
NOT_FIRED = "not_fired"
UNEVALUABLE = "unevaluable"

KIND_CAP = "cap"
KIND_GIVEBACK = "giveback"
KIND_MOMENTUM = "momentum"
KIND_TAKE_PROFIT = "take_profit"
KIND_LOCK = "lock"
KIND_LOSER_CUT = "loser_cut"
KIND_DOWNTICK = "downtick"

DOWNTICK_MAX_GAP_S = 150.0
"""D7P5 compares a reading with the previous one only when they are a cycle or so apart.

The replay's D7 was a one-minute reading against the minute before. A previous reading ten
minutes old is not "the previous minute": a lower bid against it is a drift, not a down-tick,
and the arm answers ``None`` (unknown) rather than call it one. 150 s is two and a half 60-second
cycles, so one missed cycle is tolerated and two are not."""


# --------------------------------------------------------------------------- registry
@dataclass(frozen=True, slots=True)
class ArmSpec:
    """One pre-registered arm. Frozen: the parameters are code, not settings."""

    name: str
    kind: str
    param: float
    """Minutes (cap), the give-back fraction (GB30C), the bid give-back fraction of the
    raw high (MOM3), dollars a contract above the price paid (take-profit) or the same
    dollars at which a lock ARMS (lock)."""
    needs_high_water: bool
    """True when the arm leans on a high-water mark this process must have
    measured itself, so a restart makes the lot ineligible for it."""
    primary: bool = False
    note: str = ""
    floor: float = 0.0
    """Lock only: dollars a contract above the price paid that the lock never sits below."""
    drag: float = 0.0
    """Lock only: dollars a contract the lock trails the highest bid by."""
    reach: float = 0.0
    """Loser cut only: dollars a contract above the price paid that, once reached by a readable
    bid since the fill, takes the lot out of the cut's reach for good."""


ARMS: Mapping[str, ArmSpec] = MappingProxyType({
    "HOLD60": ArmSpec("HOLD60", KIND_CAP, 60.0, False, primary=True,
                      note="60 trading minutes of the lot's own age"),
    "HOLD30": ArmSpec("HOLD30", KIND_CAP, 30.0, False,
                      note="30 trading minutes of the lot's own age"),
    "GB30C": ArmSpec("GB30C", KIND_GIVEBACK, 0.30, True,
                     note="bid at or below 0.70 x the confirmed high; "
                          "armed from the first evaluation"),
    "MOM3": ArmSpec("MOM3", KIND_MOMENTUM, 0.25, True,
                    note="underlying 3-minute change against the lot, or bid at "
                         "or below 0.75 x the raw high; information arm"),
    # QUICK-PROFIT shadow arm (5 Oct 2026): a fixed take-profit at paid + $8 a contract, sold
    # at the bid. It derives from the recorded bid path alone, so (like the HOLD arms) it stays
    # valid for a lot opened before a restart. It is the one take-profit that sits BELOW the live
    # tier (`ExitRules.quick_profit_dollars`, $12), so it is the only one the live shadow can
    # ever see fire while the tier is on; the others are in OFFLINE_ARMS, below.
    "TP8": ArmSpec("TP8", KIND_TAKE_PROFIT, 8.0, False,
                   note="bid at or above the price paid + $8 a contract, sold at the bid"),
    # DYN-LITE shadow arms (13 Oct 2026, STACK-1). The loser cut at the two ages the replay
    # studied, with the live reach of $5 and no indicator; and the price-only profit exit.
    # Frozen like every arm: changing one later is a new trial, not an edit. High-water arms:
    # they need the whole path since the fill, so a lot opened before this process started is
    # ineligible for them and written as such.
    "CUT5": ArmSpec("CUT5", KIND_LOSER_CUT, 5.0, True, reach=5.0,
                    note="age >= 5 trading minutes, bid under the price paid, and no readable "
                         "bid since the fill has reached paid + $5; sold at the bid"),
    "CUT10": ArmSpec("CUT10", KIND_LOSER_CUT, 10.0, True, reach=5.0,
                     note="the same at 10 trading minutes (the live LOSER_CUT default)"),
    "D7P5": ArmSpec("D7P5", KIND_DOWNTICK, 5.0, True,
                    note="once a readable bid has been at or above paid + $5, the first "
                         "readable reading below the previous one; price only, no indicator"),
})
"""The eight arms the LIVE shadow evaluates, in the order they are reported. Read-only.

Only arms the live exit can leave standing are here. With the quick-profit tier on, the live
ladder sells a lot at +$12; arms evaluated "while the lot is in the book" never see a bid above
that, so a take-profit above +$12 or a lock armed at +$12 cannot fire and would read "no
difference" for ever. They are :data:`OFFLINE_ARMS`, evaluated from the recorded book by the
exit-replay study (``scripts/replay_exit_arms.py``), and nothing live iterates them."""

OFFLINE_ARMS: Mapping[str, ArmSpec] = MappingProxyType({
    "TP15": ArmSpec("TP15", KIND_TAKE_PROFIT, 15.0, False,
                    note="bid at or above the price paid + $15 a contract, sold at the bid"),
    "TP25": ArmSpec("TP25", KIND_TAKE_PROFIT, 25.0, False,
                    note="bid at or above the price paid + $25 a contract, sold at the bid"),
    "LK12_6": ArmSpec("LK12_6", KIND_LOCK, 12.0, True, floor=6.0, drag=6.0,
                      note="nothing until the bid reaches paid + $12; then a lock at the "
                           "larger of paid + $6 and the highest bid since the fill - $6, "
                           "only ever moving up; sells when the bid falls to it"),
})
"""Arms evaluated OFFLINE from the recorded book only; never in the live shadow, never written.

The live exit sells at +$12 while the tier is on, so none of these can be observed there (see
:data:`ARMS`). The replay script walks each lot's whole recorded bid path and so can."""

ALL_ARMS: Mapping[str, ArmSpec] = MappingProxyType({**ARMS, **OFFLINE_ARMS})
"""Every arm this module knows how to evaluate: the eight live ones, then the three offline.

For the offline replay and the unit tests. **Not** what the engine iterates (that is
:data:`ARMS`): a loop over this in the live path would write a row for an arm that cannot
be observed there."""



# --------------------------------------------------------------------------- inputs
@dataclass(frozen=True, slots=True)
class ArmLot:
    """One lot: its own fill time and price, never the position's."""

    venue: str
    occ: str
    right: str
    """``"P"`` or ``"C"``. Anything else makes the momentum leg unknown."""
    opened_at: dt.datetime
    price: float
    qty: int = 1


@dataclass(frozen=True, slots=True)
class ArmObservation:
    """What one venue's one contract looked like at one cycle.

    ``venue`` and ``occ`` travel with the observation so a lot is only ever
    graded against the book of its own venue (never mix sources in a snapshot).
    """

    venue: str
    occ: str
    at: dt.datetime
    sellable: float | None
    quote_age_s: float | None
    underlying: float | None = None
    spot_history: tuple[tuple[dt.datetime, float], ...] = ()
    """Earlier readings of the underlying, strictly before ``at``."""


@dataclass(frozen=True, slots=True)
class ArmKey:
    """The key per-lot arm state lives under: venue, contract, the lot's own
    fill time, and the arm. Two lots of one contract never share one."""

    venue: str
    occ: str
    opened_at: dt.datetime
    arm: str


@dataclass(frozen=True, slots=True)
class ArmState:
    """Per-lot, per-arm memory. Immutable; every step returns a new one."""

    high: float | None = None
    """GB30C: the confirmed high. MOM3: the raw high. Seeded at the lot's own
    first sellable."""
    prev: tuple[dt.datetime, float] | None = None
    prev_age_s: float | None = None
    unevaluable_cycles: int = 0


@dataclass(frozen=True, slots=True)
class ArmStep:
    arm: str
    state: ArmState
    status: str
    """``fired``, ``not_fired``, ``unevaluable`` or ``ineligible_restart``."""
    fired: bool | None
    bid_at_signal: float | None
    detail: str = ""


# --------------------------------------------------------------------------- helpers
def _require_aware(*stamps: dt.datetime) -> None:
    for s in stamps:
        if s.tzinfo is None or s.utcoffset() is None:
            raise ValueError("timestamps must be timezone-aware")


def _positive(x: float | None) -> bool:
    return x is not None and math.isfinite(x) and x > 0


def _readable(sellable: float | None, quote_age_s: float | None,
              rules: ExitRules) -> bool:
    """A sellable bid fresh enough to act on. Age unknown is stale, not fresh."""
    if not _positive(sellable):
        return False
    age = quote_age_s
    return (age is not None and math.isfinite(age) and age >= 0
            and age <= rules.trail_max_quote_age_s)


# --------------------------------------------------------------------------- triggers
def cap_trigger(*, opened_at: dt.datetime, now: dt.datetime, minutes: float) -> bool | None:
    """Whether the lot's OWN age has reached ``minutes`` trading minutes.

    Measured from the lot's fill, in exchange-calendar trading time, so an
    overnight hold is not charged for the night. ``None`` when ``now`` is before
    the fill: a clock running backwards is not a lot of age zero.
    """
    _require_aware(opened_at, now)
    if now < opened_at:
        return None
    held_min = trading_hours_between(opened_at, now) * 60.0
    return held_min + _CAP_EPSILON_MIN >= minutes


def giveback_trigger(
    state: ArmState | None, *, price_paid: float, now: dt.datetime,
    sellable: float | None, quote_age_s: float | None, giveback: float,
    rules: ExitRules,
) -> tuple[ArmState, bool | None]:
    """GB30C: the sellable at or below ``(1 - giveback)`` x the CONFIRMED high.

    The high is ``update_high_water_mark``'s: moved only by the lesser of two
    fresh consecutive readings, so a one-cycle flash never raises it. It is
    **seeded at the lot's own first sellable**, not at the price paid and not at
    a position's, and the arm is **armed from the first evaluation**. It is not
    gated at breakeven: ``desired_stop`` returns ``None`` for every lot that is
    still under water, and 9 of the 11 real lots were under water at their first
    post-fill bid, so reusing that gate would have been a switch that is off
    when it matters (``test_a_giveback_arm_reused_the_breakeven_gate_...``).

    ``None`` -- and the state untouched -- when the bid is unreadable or older
    than the trail's freshness gate.
    """
    _require_aware(now)
    prior = state or ArmState()
    if not _readable(sellable, quote_age_s, rules):
        return prior, None
    assert sellable is not None  # narrowed by _readable
    if prior.high is None:
        high = sellable
    else:
        high = update_high_water_mark(
            prior_hwm=prior.high, entry_price=price_paid, previous=prior.prev,
            current=(now, sellable), previous_quote_age_s=prior.prev_age_s,
            current_quote_age_s=quote_age_s, rules=rules)
    new = ArmState(high=high, prev=(now, sellable), prev_age_s=quote_age_s,
                   unevaluable_cycles=prior.unevaluable_cycles)
    return new, sellable <= (1.0 - giveback) * high + _BID_EPSILON


def take_profit_trigger(
    *, price_paid: float, sellable: float | None, quote_age_s: float | None,
    dollars: float, rules: ExitRules,
) -> bool | None:
    """TPn: whether the sellable BID is at least ``dollars`` a contract above the price paid.

    Judged on the bid and nothing else -- never the mid, never an ask, never a modelled
    price -- because the lot would be sold at the bid. ``None`` when that bid is unreadable
    or older than the trail's freshness gate (unknown age is stale, not fresh): "it did not
    reach" and "nobody could tell" are different claims. Compared in whole hundredths of a
    cent, so 1.07 - 0.95 is $12 and not $11.9999999.
    """
    if not _readable(sellable, quote_age_s, rules):
        return None
    assert sellable is not None  # narrowed by _readable
    return round((sellable - price_paid) * SHARES_PER_CONTRACT, 4) >= dollars


def lock_trigger(
    state: ArmState | None, *, price_paid: float, now: dt.datetime,
    sellable: float | None, quote_age_s: float | None, arm_gain: float,
    floor_gain: float, drag: float, rules: ExitRules,
) -> tuple[ArmState, bool | None]:
    """LK12_6: a profit lock that drags with the price.

    Nothing happens until the bid has reached ``price_paid + arm_gain`` dollars a contract.
    From then on the lock is the larger of ``price_paid + floor_gain`` and (the highest
    readable bid since the fill - ``drag``), and the arm fires when the bid is at or below
    it. The highest bid is the state, kept raw and monotone (the max of every readable
    sellable seen, seeded at the lot's first), so the lock only ever moves up and is
    re-derived from it every cycle: it is never computed from the CURRENT bid, which is how a
    lock falls with the price it was meant to protect. "Armed" is likewise derived from that
    high and never stored, so it cannot survive a restart the high did not.

    ``None`` -- state untouched -- when the bid is unreadable or older than the trail's
    freshness gate. With the pre-registered numbers (arm 12, drag 6, floor 6) the floor never
    binds once armed, since the high is then at least +$12 and the lock at least +$6; it is
    kept because the registration states it.
    """
    _require_aware(now)
    prior = state or ArmState()
    if not _readable(sellable, quote_age_s, rules):
        return prior, None
    assert sellable is not None  # narrowed by _readable
    high = sellable if prior.high is None else max(prior.high, sellable)
    new = ArmState(high=high, prev=(now, sellable), prev_age_s=quote_age_s,
                   unevaluable_cycles=prior.unevaluable_cycles)
    if round((high - price_paid) * SHARES_PER_CONTRACT, 4) < arm_gain:
        return new, False
    lock = max(price_paid + floor_gain / SHARES_PER_CONTRACT,
               high - drag / SHARES_PER_CONTRACT)
    return new, sellable <= lock + _BID_EPSILON


def loser_cut_trigger(
    state: ArmState | None, *, price_paid: float, opened_at: dt.datetime, now: dt.datetime,
    sellable: float | None, quote_age_s: float | None, minutes: float, reach: float,
    rules: ExitRules,
) -> tuple[ArmState, bool | None]:
    """CUT5 / CUT10: a lot ``minutes`` old, under its price paid, that never reached ``reach``.

    The lot's own age is in exchange-calendar trading minutes from its own fill. "Never reached"
    is the highest READABLE bid since the fill (the state's ``high``, raw and monotone, seeded at
    the lot's first readable bid) against paid + ``reach`` dollars, in whole hundredths of a
    cent. The lot is "under" when the bid is strictly below the price paid. It is the same rule
    as ``ExitReason.LOSER_CUT`` with this arm's own frozen numbers, and it is evaluated on every
    readable observation even before the age is reached so that the high is the whole path's.

    ``None`` -- state untouched -- when the bid is unreadable or older than the trail's freshness
    gate, or the clock ran backwards: "it did not fire" and "nobody could tell" differ.
    """
    _require_aware(now, opened_at)
    prior = state or ArmState()
    if not _readable(sellable, quote_age_s, rules):
        return prior, None
    assert sellable is not None  # narrowed by _readable
    high = sellable if prior.high is None else max(prior.high, sellable)
    new = ArmState(high=high, prev=(now, sellable), prev_age_s=quote_age_s,
                   unevaluable_cycles=prior.unevaluable_cycles)
    aged = cap_trigger(opened_at=opened_at, now=now, minutes=minutes)
    if aged is None:
        return prior, None
    if not aged:
        return new, False
    reached = round((high - price_paid) * SHARES_PER_CONTRACT, 4) >= reach
    under = round((price_paid - sellable) * SHARES_PER_CONTRACT, 4) > 0.0
    return new, bool(under and not reached)


def downtick_trigger(
    state: ArmState | None, *, price_paid: float, now: dt.datetime, sellable: float | None,
    quote_age_s: float | None, gate_dollars: float, rules: ExitRules,
) -> tuple[ArmState, bool | None]:
    """D7P5: once a readable bid has been at or above paid + ``gate_dollars``, the first
    readable reading below the previous readable reading. Price only; no indicator.

    **Latched, as the brief words it.** Armed by the highest readable bid seen BEFORE this
    reading (``state.high``), so the reading that first reaches the gate cannot itself be the
    sale, and a down-tick that falls back under the gate still is one. The replay's primary
    convention (D7) additionally required the firing reading to be at or above the gate; its
    LATCH sensitivity is this one. The two are different arms: this is the one built.

    The previous reading must be within :data:`DOWNTICK_MAX_GAP_S` for a comparison to be a
    one-cycle down-tick; a stale previous reading makes the answer ``None``, not ``False`` and
    never ``True``. The first readable reading has nothing to be below: ``False``.
    """
    _require_aware(now)
    prior = state or ArmState()
    if not _readable(sellable, quote_age_s, rules):
        return prior, None
    assert sellable is not None  # narrowed by _readable
    high = sellable if prior.high is None else max(prior.high, sellable)
    new = ArmState(high=high, prev=(now, sellable), prev_age_s=quote_age_s,
                   unevaluable_cycles=prior.unevaluable_cycles)
    armed = (prior.high is not None
             and round((prior.high - price_paid) * SHARES_PER_CONTRACT, 4) >= gate_dollars)
    if prior.prev is None:
        return new, False
    prev_at, prev_bid = prior.prev
    gap = (now - prev_at).total_seconds()
    if gap < 0.0 or gap > DOWNTICK_MAX_GAP_S:
        return new, None if armed else False
    return new, bool(armed and round((sellable - prev_bid) * SHARES_PER_CONTRACT, 4) < 0.0)


GIVEBACK_MIN_DROP = 0.02
"""Two ticks of $0.01, in price: the least a bid may fall from its peak to be a give-back.

A single tick is the quote's own flicker; the rung must not sell every gain on it. In dollars a
contract it is $2.00, which at the $5 gate is the whole threshold (25% of a $5 gain is $1.25).
"""


def giveback_fraction_trigger(
    state: ArmState | None, *, price_paid: float, now: dt.datetime, sellable: float | None,
    quote_age_s: float | None, gate_dollars: float, fraction: float, rules: ExitRules,
) -> tuple[ArmState, bool | None, float | None]:
    """The live GIVEBACK rule: latched at paid + the gate, sold ``fraction`` of the gain below the peak.

    PROFIT-TURN. The verdict is a function of the highest readable fresh bid since the fill and
    the current fresh bid, never of the previous reading, so a one-cent flicker is not a sale at
    any read rate. It is NOT invariant to the read rate: the peak is the peak the reads have
    SEEN, so a faster read sees more peaks and sells more often (the live cycle is 60 s).
    Returns ``(state, fired, sell_at)``:

    * the state's ``high`` is the raw, monotone maximum of every readable fresh bid since the fill
      (seeded at the first), the same memory :func:`loser_cut_trigger` keeps; a restart's
      eligibility is :func:`giveback_step`'s;
    * **armed** once ``round((high - paid) * 100, 4) >= gate_dollars`` -- whole hundredths of a
      cent, so 1.12 - 1.07 is $5 and not $4.9999999;
    * the rung sells when ``high - sellable >= max(GIVEBACK_MIN_DROP, fraction x (high - paid))``
      compared the same way. At the default 0.25 a $8 peak gain sells at +$6 or lower, a $20 peak
      at +$15 or lower, and the $5 gate at +$3 (two ticks);
    * ``sell_at`` is the bid at or below which it sells (``None`` before the gate latches).

    ``fired`` is ``None`` -- and the state untouched -- on an unreadable or stale bid: "it did not
    fire" and "nobody could tell" differ, and a single stale reading is never a turn.
    """
    _require_aware(now)
    prior = state or ArmState()
    if not _readable(sellable, quote_age_s, rules):
        return prior, None, _sell_at(prior.high, price_paid, gate_dollars, fraction)
    assert sellable is not None  # narrowed by _readable
    high = sellable if prior.high is None else max(prior.high, sellable)
    new = ArmState(high=high, prev=(now, sellable), prev_age_s=quote_age_s,
                   unevaluable_cycles=prior.unevaluable_cycles)
    sell_at = _sell_at(high, price_paid, gate_dollars, fraction)
    if sell_at is None:
        return new, False, None
    drop = round((high - sell_at) * SHARES_PER_CONTRACT, 4)
    fell = round((high - sellable) * SHARES_PER_CONTRACT, 4)
    return new, fell >= drop, sell_at


def _sell_at(high: float | None, price_paid: float, gate_dollars: float, fraction: float
             ) -> float | None:
    """The bid at or below which the rung sells, or ``None`` while the gate has not latched."""
    if not _gate_reached(high, price_paid, gate_dollars):
        return None
    if not (math.isfinite(fraction) and fraction > 0.0):
        return None
    assert high is not None
    return high - max(GIVEBACK_MIN_DROP, fraction * (high - price_paid))


def giveback_step(
    state: ArmState | None, *, price_paid: float, opened_at: dt.datetime, now: dt.datetime,
    sellable: float | None, printed_bid: float | None, quote_age_s: float | None,
    gate_dollars: float, fraction: float, process_started_at: dt.datetime, rules: ExitRules,
) -> tuple[ArmState, GivebackReading]:
    """The live GIVEBACK rung's per-cycle step, on a bid the book printed.

    PROFIT-TURN (13 Oct 2026). The rule is :func:`giveback_fraction_trigger`; what this adds is
    what a SALE needs that a measurement does not:

    * the bid is one the book printed -- :func:`tbot.risk.exits.fresh_printed_bid`, the lower of
      the corrected and the PRINTED bid, withheld on a stale or unknown age and on a non-finite
      price. A freshmark-shifted number the book never printed can neither arm the gate nor be
      the reading that turns UPWARD; a corrected bid that sits BELOW the printed one is the one
      used (the lower of the two) and so CAN fire a sale -- unreachable on the Webull real-time
      chain, where the mark is the mid and ``sellable`` is the bid, and reachable only with a
      corrected mark. Deliberately NOT rounded to the tick (``quick_profit_bid``'s last
      step): a rung that compares a bid with its own peak must not have 4.03 and 4.02 both read
      as 4.00;
    * eligibility is :func:`eligibility`'s: a lot opened before this process started has no bid
      path this process measured, so the latched gate cannot be known and the rung does not apply
      to it (every other rung still does).

    ``state`` is this lot's memory, returned updated -- one step per cycle per lot, whichever rung
    then sells. A reading that cannot be used leaves it untouched and says ``fired=None``.
    ``price_paid`` is the position's average cost, the same number every other rung measures a
    gain against. Raises only for a naive timestamp (``ValueError``); the engine wraps the call,
    because a failing stage is recorded and the cycle continues.
    """
    _require_aware(now, opened_at, process_started_at)
    prior = state or ArmState()
    if eligibility(ALL_ARMS["D7P5"], opened_at=opened_at,
                   process_started_at=process_started_at) == INELIGIBLE_RESTART:
        return prior, GivebackReading(
            fired=None, bid=None, previous_bid=None, peak_bid=None, armed=False, eligible=False,
            why="the lot was opened before this process started, so no bid path this process "
                "measured exists to arm the gate on; the other exit rules still apply")
    previous = None if prior.prev is None else prior.prev[1]
    if not _positive(price_paid):
        return prior, GivebackReading(
            fired=None, bid=None, previous_bid=previous, peak_bid=prior.high, armed=False,
            why="the price paid is not a usable number")
    bid = fresh_printed_bid(sellable, printed_bid, quote_age_s, rules)
    if bid is None:
        return prior, GivebackReading(
            fired=None, bid=None, previous_bid=previous, peak_bid=prior.high,
            armed=_gate_reached(prior.high, price_paid, gate_dollars),
            sell_at=_sell_at(prior.high, price_paid, gate_dollars, fraction),
            why="no fresh printed bid this cycle")
    new, fired, sell_at = giveback_fraction_trigger(
        prior, price_paid=price_paid, now=now, sellable=bid, quote_age_s=quote_age_s,
        gate_dollars=gate_dollars, fraction=fraction, rules=rules)
    why = ""
    if fired is False and sell_at is None and _gate_reached(new.high, price_paid, gate_dollars):
        # armed, and no sell level could be computed: the fraction is not a usable number.
        # Unknown is not "did not fire".
        fired, why = None, "the rung's fraction is not a usable number"
    if fired is True and round((bid - price_paid) * SHARES_PER_CONTRACT, 4) < 0.0:
        # The rung protects a GAIN. A bid that has already gone under the price paid has no
        # gain left to protect: selling there turns a drawdown into a realised loss at the
        # reading that may be its low, which is the stop's, the loser cut's and the clock's
        # decision and not this rung's. On the recorded real lots one such sale -- a put that
        # printed +$5, gapped to -$18 in two minutes and was back to -$2 at the hour -- is the
        # whole difference between the rung and the old ladder (docs/profit-turn.md).
        fired = False
        why = ("the bid is under the price paid: the gain this rung protects is gone, and the "
               "stop, the loser cut and the clock own the lot")
    return new, GivebackReading(
        fired=fired, bid=bid, previous_bid=previous, peak_bid=new.high,
        armed=_gate_reached(new.high, price_paid, gate_dollars), sell_at=sell_at, why=why)


def _gate_reached(high: float | None, price_paid: float, gate_dollars: float) -> bool:
    """Whether a readable bid has been at or above paid + the gate, in whole hundredths of a cent."""
    return (high is not None and _positive(high) and _positive(price_paid)
            and round((high - price_paid) * SHARES_PER_CONTRACT, 4) >= gate_dollars)


def underlying_change(
    *, now: dt.datetime, underlying: float | None,
    history: Sequence[tuple[dt.datetime, float]], opened_at: dt.datetime,
    lookback_s: float = MOM_LOOKBACK_S, tolerance_s: float = MOM_LOOKBACK_TOLERANCE_S,
) -> float | None:
    """The underlying's change over ~``lookback_s``, or ``None`` if unknowable.

    The earlier print is the reading nearest ``now - lookback_s`` among those
    strictly before ``now`` (of two equally near, the EARLIER, so the window is
    never shortened); it counts only within ``tolerance_s`` of the target
    and only if it was taken **at or after the lot's fill**. A window that began
    before the fill measures a move the lot never held through, and is ignored
    (``test_a_momentum_window_began_before_the_fill``).
    """
    _require_aware(now, opened_at)
    if not _positive(underlying):
        return None
    target = now - dt.timedelta(seconds=lookback_s)
    best: tuple[float, dt.datetime, float] | None = None
    for ts, px in sorted(history, key=lambda r: r[0]):
        _require_aware(ts)
        if ts >= now or not _positive(px):
            continue
        gap = abs((ts - target).total_seconds())
        if best is None or gap < best[0]:
            best = (gap, ts, px)
    if best is None or best[0] > tolerance_s or best[1] < opened_at:
        return None
    assert underlying is not None
    return underlying - best[2]


def _adverse(right: str, change: float) -> bool | None:
    """A put is hurt by a rising underlying, a call by a falling one; zero is not adverse."""
    if right == "P":
        return change > 0.0
    if right == "C":
        return change < 0.0
    return None


def momentum_trigger(
    state: ArmState | None, *, right: str, opened_at: dt.datetime, now: dt.datetime,
    sellable: float | None, quote_age_s: float | None, underlying: float | None,
    spot_history: Sequence[tuple[dt.datetime, float]], bid_giveback: float,
    rules: ExitRules,
) -> tuple[ArmState, bool | None]:
    """MOM3: the underlying's move is against the lot, or the bid is far off its raw high.

    Either leg firing is a fire. If neither fired but a leg could not be read,
    the answer is ``None``, not ``False``: the first three minutes of every lot
    have no valid look-back, and that is not the same as "momentum held".
    """
    _require_aware(now, opened_at)
    prior = state or ArmState()
    bid_ok = _readable(sellable, quote_age_s, rules)
    high = prior.high
    if bid_ok:
        assert sellable is not None
        high = sellable if high is None else max(high, sellable)
    new = ArmState(high=high, prev=prior.prev, prev_age_s=prior.prev_age_s,
                   unevaluable_cycles=prior.unevaluable_cycles)

    bid_leg: bool | None = None
    if bid_ok:
        assert sellable is not None and high is not None
        bid_leg = sellable <= (1.0 - bid_giveback) * high + _BID_EPSILON

    spot_leg: bool | None = None
    change = underlying_change(now=now, underlying=underlying, history=spot_history,
                               opened_at=opened_at)
    if change is not None:
        spot_leg = _adverse(right, change)

    if bid_leg or spot_leg:
        return new, True
    if bid_leg is None or spot_leg is None:
        return new, None
    return new, False


# --------------------------------------------------------------------------- eligibility
def eligibility(arm: ArmSpec, *, opened_at: dt.datetime,
                process_started_at: dt.datetime) -> str:
    """``ineligible_restart`` for an arm that needs a measured high-water mark
    on a lot opened before this process started; the HOLD arms stay valid,
    because they derive from the fill time alone.

    ``process_started_at`` is an input -- this module reads no clock. A lot
    opened exactly at the process start is eligible: its first sellable was
    seen by this process.
    """
    _require_aware(opened_at, process_started_at)
    if arm.needs_high_water and opened_at < process_started_at:
        return INELIGIBLE_RESTART
    return ELIGIBLE


# --------------------------------------------------------------------------- one step
def evaluate_arm(
    arm: ArmSpec, lot: ArmLot, obs: ArmObservation, state: ArmState | None, *,
    process_started_at: dt.datetime, rules: ExitRules,
) -> ArmStep:
    """Evaluate one arm for one lot on one observation. Never raises on missing data."""
    _require_aware(lot.opened_at, obs.at, process_started_at)
    prior = state or ArmState()
    if eligibility(arm, opened_at=lot.opened_at,
                   process_started_at=process_started_at) == INELIGIBLE_RESTART:
        return ArmStep(arm.name, prior, INELIGIBLE_RESTART, None, None,
                       "opened before this process started")
    if (obs.venue, obs.occ) != (lot.venue, lot.occ):
        # A different venue's or contract's book is not this lot's evidence.
        return ArmStep(arm.name, prior, UNEVALUABLE, None, None, "observation is not this lot's book")

    fired: bool | None
    new: ArmState
    if arm.kind == KIND_CAP:
        fired = cap_trigger(opened_at=lot.opened_at, now=obs.at, minutes=arm.param)
        new = prior
    elif arm.kind == KIND_GIVEBACK:
        new, fired = giveback_trigger(
            prior, price_paid=lot.price, now=obs.at, sellable=obs.sellable,
            quote_age_s=obs.quote_age_s, giveback=arm.param, rules=rules)
    elif arm.kind == KIND_MOMENTUM:
        new, fired = momentum_trigger(
            prior, right=lot.right, opened_at=lot.opened_at, now=obs.at,
            sellable=obs.sellable, quote_age_s=obs.quote_age_s,
            underlying=obs.underlying, spot_history=obs.spot_history,
            bid_giveback=arm.param, rules=rules)
    elif arm.kind == KIND_TAKE_PROFIT:
        fired = take_profit_trigger(
            price_paid=lot.price, sellable=obs.sellable, quote_age_s=obs.quote_age_s,
            dollars=arm.param, rules=rules)
        new = prior
    elif arm.kind == KIND_LOCK:
        new, fired = lock_trigger(
            prior, price_paid=lot.price, now=obs.at, sellable=obs.sellable,
            quote_age_s=obs.quote_age_s, arm_gain=arm.param, floor_gain=arm.floor,
            drag=arm.drag, rules=rules)
    elif arm.kind == KIND_LOSER_CUT:
        new, fired = loser_cut_trigger(
            prior, price_paid=lot.price, opened_at=lot.opened_at, now=obs.at,
            sellable=obs.sellable, quote_age_s=obs.quote_age_s, minutes=arm.param,
            reach=arm.reach, rules=rules)
    elif arm.kind == KIND_DOWNTICK:
        new, fired = downtick_trigger(
            prior, price_paid=lot.price, now=obs.at, sellable=obs.sellable,
            quote_age_s=obs.quote_age_s, gate_dollars=arm.param, rules=rules)
    else:  # pragma: no cover - the registry is frozen
        raise ValueError(f"unknown arm kind {arm.kind!r}")

    bid = obs.sellable if _positive(obs.sellable) else None
    if fired is None:
        new = ArmState(high=new.high, prev=new.prev, prev_age_s=new.prev_age_s,
                       unevaluable_cycles=new.unevaluable_cycles + 1)
        return ArmStep(arm.name, new, UNEVALUABLE, None, None, "an input was unreadable")
    if fired:
        return ArmStep(arm.name, new, FIRED, True, bid, "")
    return ArmStep(arm.name, new, NOT_FIRED, False, None, "")


def evaluate_lots(
    arms: Sequence[ArmSpec], lots: Sequence[ArmLot], obs: ArmObservation,
    states: Mapping[ArmKey, ArmState], *, process_started_at: dt.datetime,
    rules: ExitRules,
) -> tuple[dict[ArmKey, ArmState], list[tuple[ArmKey, ArmStep]]]:
    """Every arm for every lot of the observation's own venue and contract.

    State is keyed per lot (:class:`ArmKey`), so a second lot of a held contract
    starts with its own clock and its own high. A lot on another venue or
    another contract is skipped, not graded against this book.
    """
    out_states: dict[ArmKey, ArmState] = dict(states)
    steps: list[tuple[ArmKey, ArmStep]] = []
    for lot in lots:
        if (lot.venue, lot.occ) != (obs.venue, obs.occ):
            continue
        for arm in arms:
            key = ArmKey(lot.venue, lot.occ, lot.opened_at, arm.name)
            step = evaluate_arm(arm, lot, obs, out_states.get(key),
                                process_started_at=process_started_at, rules=rules)
            out_states[key] = step.state
            steps.append((key, step))
    return out_states, steps


# --------------------------------------------------------------------------- the flatten
def session_flatten_at(now: dt.datetime, rules: ExitRules,
                       schedule: list | None = None) -> dt.datetime | None:
    """The moment the session-end flatten begins for the session containing ``now``.

    Taken from ``tbot.risk.exits`` -- ``event_aware_rules`` for the earlier
    flatten on the two days before a release and on the day of an after-the-close release, and the exchange calendar for the
    close -- never retyped, so a half day flattens at 12:40 and 15:30 / 15:40 follow
    the ladder's own rules. ``None`` when the market is shut that date. The date
    is the market's (Eastern), never UTC.
    """
    _require_aware(now)
    session = session_for(market_date(now))
    if session is None:
        return None
    r = event_aware_rules(now, rules, schedule)
    return session.close - dt.timedelta(minutes=r.close_before_end_min)


# --------------------------------------------------------------------------- pricing
@dataclass(frozen=True, slots=True)
class PricedVerdict:
    bid_at_signal: float | None
    """S0: the firing observation's bid."""
    would_exit_price: float | None
    """S1, the verdict's price: the NEXT observation's bid. ``None`` until one exists."""
    net_at_signal: float | None
    net_at_next: float | None


def lot_net(lot_price: float, exit_price: float | None, qty: int = 1) -> float | None:
    """Net dollars for ``qty`` contracts bought at ``lot_price``, after round-trip fees.
    ``None`` if the exit price is unknown."""
    if not _positive(exit_price):
        return None
    assert exit_price is not None
    return (exit_price - lot_price) * SHARES_PER_CONTRACT * qty - ROUND_TRIP_FEES * qty


def price_verdict(*, lot_price: float, bid_at_signal: float | None,
                  next_bid: float | None, qty: int = 1) -> PricedVerdict:
    """Price a verdict on the next observation's bid, and keep the firing bid too."""
    sig = bid_at_signal if _positive(bid_at_signal) else None
    nxt = next_bid if _positive(next_bid) else None
    return PricedVerdict(sig, nxt, lot_net(lot_price, sig, qty), lot_net(lot_price, nxt, qty))


# --------------------------------------------------------------------------- replay of a path
@dataclass(frozen=True, slots=True)
class ArmOutcome:
    arm: str
    status: str
    """``fired``, ``session_end`` (the flatten won), ``open`` (the path ended
    first) or ``ineligible_restart``."""
    index: int | None
    at: dt.datetime | None
    verdict: PricedVerdict | None
    unevaluable_cycles: int


def replay_arm(
    arm: ArmSpec, lot: ArmLot, observations: Sequence[ArmObservation], *,
    flatten_at: dt.datetime | None, process_started_at: dt.datetime, rules: ExitRules,
) -> ArmOutcome:
    """Walk a recorded path in order, one observation at a time, until the arm
    or the flatten exits the lot.

    Causal by construction: observation ``k`` is the only one read when the
    verdict at ``k`` is made, and the price of that verdict is taken from
    ``k + 1`` afterwards. The flatten is checked first at every observation, so
    it always wins a tie.
    """
    state: ArmState | None = None
    for k, obs in enumerate(observations):
        if flatten_at is not None and obs.at >= flatten_at:
            return ArmOutcome(arm.name, "session_end", k, obs.at,
                              _priced(lot, observations, k), (state or ArmState()).unevaluable_cycles)
        step = evaluate_arm(arm, lot, obs, state, process_started_at=process_started_at,
                            rules=rules)
        if step.status == INELIGIBLE_RESTART:
            return ArmOutcome(arm.name, INELIGIBLE_RESTART, None, None, None, 0)
        state = step.state
        if step.fired:
            return ArmOutcome(arm.name, FIRED, k, obs.at, _priced(lot, observations, k),
                              state.unevaluable_cycles)
    return ArmOutcome(arm.name, "open", None, None, None, (state or ArmState()).unevaluable_cycles)


def _priced(lot: ArmLot, observations: Sequence[ArmObservation], k: int) -> PricedVerdict:
    nxt = observations[k + 1].sellable if k + 1 < len(observations) else None
    return price_verdict(lot_price=lot.price, bid_at_signal=observations[k].sellable,
                         next_bid=nxt, qty=lot.qty)


# --------------------------------------------------------------------------- the report
class ReportRow(NamedTuple):
    """One lot graded against one arm: the report's unit."""

    venue: str
    lot_key: str
    arm: str
    market_date: dt.date
    opened_at: dt.datetime
    closed_at: dt.datetime
    status: str
    """``compared`` or ``ineligible_restart``."""
    diff_s0: float | None
    diff_s1: float | None
    unevaluable_cycles: int


def pair_with_real(
    outcome: ArmOutcome, *, venue: str, lot_key: str, market_day: dt.date,
    opened_at: dt.datetime, closed_at: dt.datetime, real_decided_at: dt.datetime,
    real_net: float,
) -> ReportRow:
    """The counterfactual: the arm's P&L if it fired before the real exit,
    otherwise the real exit's, so the paired difference is zero. ``arm - real``,
    net of fees, at S0 (the firing bid) and at S1 (the next observation's bid;
    ``None`` while there is no next observation, never zero-filled)."""
    if outcome.status == INELIGIBLE_RESTART:
        return ReportRow(venue, lot_key, outcome.arm, market_day, opened_at, closed_at,
                         INELIGIBLE_RESTART, None, None, outcome.unevaluable_cycles)
    d0: float | None = 0.0
    d1: float | None = 0.0
    if (outcome.status == FIRED and outcome.at is not None and outcome.verdict is not None
            and outcome.at < real_decided_at):
        v = outcome.verdict
        # Rounded to a hundredth of a cent: both sides are whole cents, and a
        # 1e-15 float residue must not turn "no difference" into a win.
        d0 = None if v.net_at_signal is None else round(v.net_at_signal - real_net, 4) + 0.0
        d1 = None if v.net_at_next is None else round(v.net_at_next - real_net, 4) + 0.0
    return ReportRow(venue, lot_key, outcome.arm, market_day, opened_at, closed_at,
                     "compared", d0, d1, outcome.unevaluable_cycles)


def independent_window_count(windows: Sequence[tuple[dt.datetime, dt.datetime]]) -> int:
    """Independent holding windows: the sweep ``learning.calibration._independent``
    uses. Sort by end then start; keep a window only when it starts at or after
    the last KEPT window's end. Lots held concurrently are one window, not many."""
    kept = 0
    frontier: dt.datetime | None = None
    for start, end in sorted(windows, key=lambda w: (w[1], w[0])):
        if frontier is None or start >= frontier:
            kept += 1
            frontier = end
    return kept


@dataclass(frozen=True, slots=True)
class ArmReport:
    arm: str
    verdict: str
    """``INSUFFICIENT`` below the floors; ``AT_FLOOR`` at them (see ``note``)."""
    lots: int
    independent_windows: int
    trading_days: int
    min_windows: int
    min_days: int
    excluded_other_venue: int
    excluded_degraded: int
    ineligible_restart: int
    unevaluable_cycles: int
    mean_diff_s0: float | None
    mean_diff_s1: float | None
    better_s1: int
    worse_s1: int
    same_s1: int
    s1_unpriced: int
    note: str


def _overlaps(row: ReportRow, windows: Sequence[tuple[dt.datetime, dt.datetime]]) -> bool:
    return any(row.opened_at < end and row.closed_at > start for start, end in windows)


def arm_report(
    rows: Sequence[ReportRow], degraded: Sequence[tuple[dt.datetime, dt.datetime]], *,
    min_windows: int, min_days: int, venue: str = "webull",
) -> dict[str, ArmReport]:
    """Per arm, what the comparison supports.

    Only ``venue`` rows count (default ``webull``; a simulator lot is a different
    market). A lot whose holding window overlaps a degraded span is excluded:
    an outage is not a market condition. Concurrent lots are ONE independent
    window. Below ``min_windows`` independent windows or ``min_days`` trading
    days the verdict is ``INSUFFICIENT`` and nothing is promoted or rejected;
    at the floor this build only describes, because the decision rule belongs
    to a later group.
    """
    out: dict[str, ArmReport] = {}
    for arm in dict.fromkeys(r.arm for r in rows):
        mine = [r for r in rows if r.arm == arm]
        other = [r for r in mine if r.venue != venue]
        same = [r for r in mine if r.venue == venue]
        flags = [_overlaps(r, degraded) for r in same]
        degr = [r for r, bad in zip(same, flags, strict=True) if bad]
        live = [r for r, bad in zip(same, flags, strict=True) if not bad]
        inelig = [r for r in live if r.status == INELIGIBLE_RESTART]
        cmp_ = [r for r in live if r.status == "compared"]
        windows = [(r.opened_at, r.closed_at) for r in cmp_]
        n_win = independent_window_count(windows)
        days = len({r.market_date for r in cmp_})
        d0 = [r.diff_s0 for r in cmp_ if r.diff_s0 is not None]
        d1 = [r.diff_s1 for r in cmp_ if r.diff_s1 is not None]
        insufficient = n_win < min_windows or days < min_days
        out[arm] = ArmReport(
            arm=arm,
            verdict="INSUFFICIENT" if insufficient else "AT_FLOOR",
            lots=len(cmp_), independent_windows=n_win, trading_days=days,
            min_windows=min_windows, min_days=min_days,
            excluded_other_venue=len(other), excluded_degraded=len(degr),
            ineligible_restart=len(inelig),
            unevaluable_cycles=sum(r.unevaluable_cycles for r in cmp_),
            mean_diff_s0=sum(d0) / len(d0) if d0 else None,
            mean_diff_s1=sum(d1) / len(d1) if d1 else None,
            better_s1=sum(1 for x in d1 if x > 0), worse_s1=sum(1 for x in d1 if x < 0),
            same_s1=sum(1 for x in d1 if x == 0), s1_unpriced=len(cmp_) - len(d1),
            note=("below the floor: a description, not a finding" if insufficient else
                  "at the floor: the decision rule is not implemented in this build"))
    return out
