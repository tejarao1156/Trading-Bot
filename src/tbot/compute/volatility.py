"""Is the option expensive or cheap, relative to how much the stock actually moves?

This is the first question a premium *buyer* should ask and the one the bot was
not asking. Every other signal is about direction. This one is about whether the
trade is worth making at all, because a long option can be directionally right
and still lose when the move it needed was already in the price.

Measured on TSLA, 2026-09-04, spot $353.75, against 21-day realised volatility
of 43.1%:

| Expiry | Days | Implied | vs realised |
|---|---|---|---|
| 2026-09-04 | 0 | **62.5%** | **+19.4%** |
| 2026-09-09 | 5 | 34.3% | -8.8% |
| 2026-09-11 | 7 | 38.5% | -4.6% |
| 2026-09-18 | 14 | 39.1% | -4.0% |
| 2026-10-02 | 28 | 39.6% | -3.4% |

The zero-day contract carried a 19-point volatility premium while everything
from a week out was priced *below* recent realised movement. That is a large,
actionable difference, and it points the opposite way to intuition: the cheapest
contracts in dollars are the most expensive in volatility.

This matters especially here because the $150 per-contract cap pushes the
affordable set toward short-dated contracts, which is exactly where the premium
is richest.

**Where the reading is taken, and why it moved.** The implied figure used to be
drawn from contracts within 2.0% of spot alone, "because that is where the
surface is best behaved and where the number a buyer actually pays lives". The
second half of that sentence was false for this account, and measurably so.
Executed on the 2026-09-03 Cboe capture (4,720 contracts, spot $372.805)
against the live $500 float, whose per-contract ceiling is
``min(max_cost_per_contract, capital x max_position_fraction)`` = $250: the
funnel leaves **17** buyable contracts, the nearest **2.76%** out of the money,
the median 5.45% and the furthest 12.66%. **None of the 17 is inside the 2.0%
window.** The set the penalty was computed on and the set the desk can trade
did not intersect at all.

Skew makes that one-directional. Each of those 17 contracts is priced above its
own expiry's at-the-money median by a median of **5.45 volatility points** and
by as much as **13.98** -- TSLA260904C00400000 at 86.55% against an ATM median
of 72.58%. So the penalty ``buyer_factor`` charged was always *smaller* than the
premium actually being paid, and 5.45 points is exactly the width of
:data:`FAIR_BAND`: the whole difference between "fair, charge nothing" and
"rich, charge for it".

So two readings are taken per expiry. :attr:`VolReading.implied` is still the
at-the-money median -- it is the right summary for the term-structure panel and
it is what R10's kink is measured on, and neither of those changed.
:attr:`VolReading.buyer_implied` is the median over the wider band the account
can actually reach, and :attr:`VolReading.paid` -- **the richer of the two,
never the cheaper** -- is what the premium, the richness verdict and the buyer's
multiplier are drawn from. Taking the maximum rather than the wing outright is
what makes the correction incapable of becoming a discount on any chain: it can
only ever charge more than the old reading did, never less.

It is a partial correction and says so. The honest form prices richness at the
*contract in hand* rather than at a band -- ``score_contract`` and
``_opening_drive_intents`` both hold the ``OptionQuote`` with its own ``iv`` --
and that is a change to ``decision.apply_volatility``'s call site rather than to
this module, which is handed one dictionary keyed by expiry and has no contract
to read. Measured on the same capture, the band moves the reading by **+8.25,
+3.52 and +2.23 points** on the three expiries the desk can actually buy in, and
by +0.41 to +1.57 on the seven it cannot -- against a 5.45-point median
per-contract understatement. It is a correction in the right direction, of about
the right size, and it is not the whole of it.

**Both numbers on one clock.** A published implied volatility is solved on the
calendar clock -- measured on that same capture, Cboe's ``iv`` reproduces from
the mid on :func:`~tbot.compute.timeto.years_to_expiry` to a median ratio of
0.991-0.999 at each of the eight nearest expiries, and the Nasdaq path solves
its own on that clock -- while :func:`realised_vol` is annualised on 252
close-to-close sessions. Subtracting one from the other made a 0-DTE priced at
exactly the stock's per-session variance read RICH (+0.40 at 10:00 on a
43%-realised stock, the full 0.70 penalty) and a contract spanning a weekend
read CHEAP. :attr:`VolReading.clock` converts the implied figure to the session
clock before the two are compared; see :attr:`VolReading.richness` for why a
CHEAP verdict must hold on both clocks.

**What this is not.** Trailing realised volatility does not predict future
realised volatility. Volatility clusters and mean-reverts, so this is a relative
value reading, not a forecast, and it is treated as a size-and-selection input
rather than a directional signal.
"""

from __future__ import annotations

import datetime as dt
import math
import statistics as st
from dataclasses import dataclass
from enum import StrEnum

from tbot.compute.timeto import sessions_to_expiry, years_to_expiry
from tbot.data.chain import ChainSnapshot

__all__ = [
    "BUYER_NEAR_SPOT",
    "CHEAP_FACTOR",
    "DEFAULT_READING_DTE",
    "NEAR_SPOT",
    "RICH_FLOOR",
    "Richness",
    "VolReading",
    "assess_volatility",
    "reading_dte",
    "realised_vol",
]

TRADING_DAYS = 252

# A contract inside this band of realised volatility is fairly priced. Outside
# it, the difference is large enough to act on. Deliberately wide: the estimate
# on both sides is noisy, and a tight band would manufacture signals.
FAIR_BAND = 0.05

CHEAP_FACTOR = 1.10
"""What :attr:`VolReading.buyer_factor` answers to a CHEAP reading.

The only volatility multiplier above 1.0. ``web.buystate`` scales CLOSE by it
and ``marketview.structural_reading`` normalises by it, so both import this
name rather than retyping the number: a copy is how the page comes to tell a
different story from the gate. Pinned at 1.10 by
`test_the_cheap_factor_is_pinned_and_nothing_retypes_it`.
"""

RICH_FLOOR = 0.70
"""The lowest :attr:`VolReading.buyer_factor` can go on a RICH reading."""

NEAR_SPOT = 0.02
"""The at-the-money window, for the term-structure reading.

Narrow on purpose: this is where the surface is best behaved, and it is the
number R10's kink and the dashboard's term-structure panel are measured on. It
is **not** the number the buyer's penalty is drawn from -- see
:data:`BUYER_NEAR_SPOT` and the module docstring for what that cost.
"""

BUYER_NEAR_SPOT = 0.15
"""The window a buyer at this account's per-contract ceiling actually reaches.

Measured on the 2026-09-03 capture at the live $250 ceiling: the 17 buyable
contracts run from 2.76% to **12.66%** out of the money, so 0.15 contains every
one of them with about a fifth again in headroom, and 0.02 contained none. The
headroom is the point -- a band set exactly at the measured furthest contract
would go red on the first session spot or volatility moved -- and it costs
nothing on the reading, because the median over the band is what is taken and a
median does not chase its own tail.

A moneyness fraction rather than a dollar figure, so it scales with spot instead
of going stale the way a strike distance would -- and
`test_the_volatility_reading_and_the_buyable_set_are_never_disjoint` fails the
build if a future chain puts the buyable set outside it, rather than asking
anyone to remember.
"""


class Richness(StrEnum):
    """How the option is priced against how the stock has actually moved."""

    RICH = "rich"          # implied well above realised: a buyer overpays
    FAIR = "fair"
    CHEAP = "cheap"        # implied below realised: favourable for a buyer
    UNKNOWN = "unknown"    # not enough data to say, which is not "fair"


@dataclass(frozen=True, slots=True)
class VolReading:
    """Implied against realised for one expiry."""

    expiry: dt.date
    dte: int
    implied: float | None
    """The at-the-money median, within :data:`NEAR_SPOT` of spot.

    The term-structure number. R10's kink is measured on it and the dashboard
    prints it, and neither changed when the buyer's reading was added beside
    it."""

    realised: float | None
    contracts: int

    buyer_implied: float | None = None
    """The median over :data:`BUYER_NEAR_SPOT`, the band this account can reach.

    ``None`` on a reading built before this field existed, or where the wider
    band found nothing -- and ``None`` means the at-the-money figure stands
    alone, which is exactly the behaviour that preceded it. Unknown is never
    read as a discount."""

    buyer_contracts: int = 0

    clock: float | None = 1.0
    """``sqrt(calendar years / session years)`` to expiry, from the reading's
    own snapshot instant: the factor that puts the published calendar-clock
    implied on the 252-session clock realised is measured on.

    ``1.0`` on a reading built by hand, which asserts its two numbers already
    share a clock. ``None`` when :func:`assess_volatility` could not place the
    snapshot on either clock, and then the premium is unknown -- never the
    calendar-clock subtraction this field exists to end."""

    @property
    def paid(self) -> float | None:
        """The implied volatility a buyer at this account's cap actually pays.

        **The richer of the two readings, never the cheaper.** The at-the-money
        median is what the surface is best behaved at; the buyer's band is where
        the $250 ceiling puts the account, and on the 2026-09-03 capture those
        two sets did not intersect at all. Taking the maximum rather than
        replacing one with the other is what makes this incapable of loosening
        anything: on a chain with no skew the two agree and nothing moves, and
        on a chain with skew the penalty can only grow.
        """
        if self.buyer_implied is None:
            return self.implied
        if self.implied is None:
            return self.buyer_implied
        return max(self.implied, self.buyer_implied)

    @property
    def paid_on_session_clock(self) -> float | None:
        """:attr:`paid`, converted to the clock realised volatility is on."""
        paid = self.paid
        if paid is None or self.clock is None:
            return None
        return paid * self.clock

    @property
    def premium(self) -> float | None:
        """Volatility points the buyer pays over recent realised movement.

        Measured against :attr:`paid`, not :attr:`implied`: the question this
        answers is what the contract being bought costs, and the contract being
        bought is not at the money on a $500 float. On the session clock, not
        the calendar one, because that is the clock ``realised`` is on.
        """
        paid = self.paid_on_session_clock
        if paid is None or self.realised is None:
            return None
        return paid - self.realised

    @property
    def calendar_premium(self) -> float | None:
        """The old subtraction, calendar implied minus session realised.

        Kept only as the second witness a CHEAP verdict needs; never a premium
        on its own."""
        paid = self.paid
        if paid is None or self.realised is None or self.clock is None:
            return None
        return paid - self.realised

    @property
    def cheap_on_session_clock_only(self) -> bool:
        p, c = self.premium, self.calendar_premium
        return p is not None and c is not None and p < -FAIR_BAND <= c

    @property
    def richness(self) -> Richness:
        """RICH and FAIR on the session clock; CHEAP only on both clocks.

        CHEAP is the one verdict that lifts a score (:data:`CHEAP_FACTOR`) and
        the sole volatility precondition of ``structural_reading``. The session
        clock's two approximations -- a constant
        :data:`~tbot.compute.timeto.OVERNIGHT_SHARE` and intraday variance
        spread evenly through the session -- both overstate what is left before
        noon, which is the optimistic side for a buyer. So a CHEAP the session
        clock produces and the calendar clock does not reads FAIR: the unit
        error's penalty is lifted, and no new lift is manufactured. Every CHEAP
        this returns was CHEAP before the clock was corrected.
        """
        p = self.premium
        if p is None:
            return Richness.UNKNOWN
        if p > FAIR_BAND:
            return Richness.RICH
        if p < -FAIR_BAND and not self.cheap_on_session_clock_only:
            return Richness.CHEAP
        return Richness.FAIR

    @property
    def buyer_factor(self) -> float:
        """Multiplier for a long-premium trade, :data:`RICH_FLOOR` to
        :data:`CHEAP_FACTOR` (0.70 to 1.10).

        Bounded because the input is a noisy relative-value estimate, not a
        measured edge. It may discourage or mildly encourage; it must never
        carry a trade on its own. ``UNKNOWN`` returns 1.0, the neutral value,
        because an absent reading is not evidence against the trade — the rule
        is that unknown is not zero.
        """
        r = self.richness
        if r is Richness.UNKNOWN or r is Richness.FAIR:
            return 1.0
        if r is Richness.CHEAP:
            return CHEAP_FACTOR
        # Rich: scale the penalty with how rich, floored at 0.70.
        return max(RICH_FLOOR, 1.0 - (self.premium or 0.0))

    def describe(self) -> str:
        if self.implied is None and self.buyer_implied is None:
            return f"{self.expiry} ({self.dte}d): no implied volatility"
        # Both numbers when they differ, because the verdict is drawn from the
        # second and a line quoting only the first would have the reader doing
        # arithmetic that does not come out. A sentence whose numbers argue with
        # each other is the defect, not the silence around it.
        head = f"{self.expiry} ({self.dte}d): implied {self.implied:.1%}" \
            if self.implied is not None else f"{self.expiry} ({self.dte}d)"
        if self.paid is not None and self.paid != self.implied:
            head += (f" at the money, {self.paid:.1%} over the band this "
                     f"account can buy in")
        if self.realised is None:
            return f"{head}, no realised baseline"
        if self.premium is None:
            return (f"{head} vs realised {self.realised:.1%}, not comparable: "
                    f"the snapshot's instant could not be placed on a clock")
        # The premium is on the session clock, so the line names that figure
        # when it differs from the published one -- otherwise implied minus
        # realised on the page would not come to the premium beside it.
        session = self.paid_on_session_clock
        if session is not None and abs(session - (self.paid or 0.0)) >= 0.0005:
            head += f" ({session:.1%} on the trading-session clock)"
        tail = f"{self.premium:+.1%} — {self.richness}"
        if self.cheap_on_session_clock_only:
            tail += (" (cheap on the session clock only, which leans optimistic "
                     "for a buyer; not counted as cheap)")
        return f"{head} vs realised {self.realised:.1%}, {tail}"


def realised_vol(closes: list[float], window: int = 21) -> float | None:
    """Annualised close-to-close volatility over the trailing ``window`` bars.

    Returns ``None`` rather than a number when there is not enough history. A
    volatility computed from four observations is not a small sample, it is a
    different quantity, and reporting it as though it were the same is how a
    thin estimate becomes a confident trade.
    """
    if len(closes) < window + 1:
        return None
    rets = [
        math.log(closes[i] / closes[i - 1])
        for i in range(len(closes) - window, len(closes))
        if closes[i - 1] > 0 and closes[i] > 0
    ]
    if len(rets) < window // 2:
        return None
    return st.pstdev(rets) * math.sqrt(TRADING_DAYS)


DEFAULT_READING_DTE = 45
"""How many days out :func:`assess_volatility` reads an expiry when the caller says nothing.

It was the only window the surface ever had, and the market view and R10 called the function
without the configured ``max_dte``. With the traded window at 90 days (FRIDAY-MODE, 19 Oct
2026) an expiry past 45 days had NO reading, and the drive's rich-expiry skip read an absent
reading as "not rich": an expiry nobody measured passed as fair
(``test_an_expiry_past_45_days_had_no_volatility_reading_and_passed_as_not_rich``).
"""


def reading_dte(max_dte: object) -> int:
    """The window the surface must be read to, given the configured ``max_dte``.

    **Never narrower than 45.** The desk's ``apply_volatility``, R10's curve and the
    front-expiry test have always read a surface to 45 days; a ``max_dte`` of 14 must not
    shrink what they see. Wider when the traded window is wider, so every expiry the drive may
    buy has a reading. A value that is not a finite number is the default: the function that
    asks never raises, and "no opinion" is the old window, not a narrower one.
    """
    if (isinstance(max_dte, bool) or not isinstance(max_dte, (int, float))
            or not math.isfinite(max_dte)):
        return DEFAULT_READING_DTE
    return max(DEFAULT_READING_DTE, int(max_dte))


def assess_volatility(
    snap: ChainSnapshot,
    asof: dt.date,
    *,
    daily_closes: list[float] | None = None,
    window: int = 21,
    near_spot: float = NEAR_SPOT,
    buyer_near_spot: float = BUYER_NEAR_SPOT,
    max_dte: int = DEFAULT_READING_DTE,
) -> dict[dt.date, VolReading]:
    """Implied against realised, per expiry, on two bands rather than one.

    ``near_spot`` is the at-the-money window and produces
    :attr:`VolReading.implied` -- the term-structure number, unchanged, because
    that is where the surface is best behaved. ``buyer_near_spot`` is the wider
    window this account's per-contract ceiling actually reaches and produces
    :attr:`VolReading.buyer_implied`; :attr:`VolReading.paid`, the richer of the
    two, is what the premium and the buyer's multiplier are drawn from.

    The median rather than the mean on both, so one stale wing quote cannot move
    a reading -- which matters more on the wider band, where there are more
    wings to be stale.

    One pass over the book for both. ``quotable()`` walks ~4,500 quotes and the
    surface fit already dominates ``build_view`` at 175 ms end to end; a second
    walk would be a second reason for the two readings to disagree about which
    contracts exist, which is the cost that would actually matter.
    """
    rv = realised_vol(daily_closes or [], window)
    # The instant the book's implied volatilities were solved at. A stamp that
    # cannot be placed on a clock gives `clock=None` -- an unknown premium --
    # rather than a raise: every caller is a live cycle or a page, and a cycle
    # never raises.
    stamp = snap.snapshot_ts
    atm: dict[dt.date, list[float]] = {}
    buyer: dict[dt.date, list[float]] = {}
    wide = max(near_spot, buyer_near_spot)
    for q in snap.quotable():
        if not q.is_standard or q.iv is None or q.iv <= 0:
            continue
        if not snap.spot:
            continue
        away = abs(q.strike - snap.spot) / snap.spot
        if away > wide:
            continue
        dte = (q.expiry - asof).days
        if dte < 0 or dte > max_dte:
            continue
        if away <= near_spot:
            atm.setdefault(q.expiry, []).append(q.iv)
        if away <= buyer_near_spot:
            buyer.setdefault(q.expiry, []).append(q.iv)

    # Keyed on the at-the-money buckets alone, exactly as before. An expiry with
    # a buyable wing and no at-the-money quote produces no reading, and that is
    # deliberate: every consumer treats a missing expiry as "no opinion", while
    # a newly-present one would reach `apply_volatility`, `structural_reading`'s
    # "front expiry" and `_cheap_survives_trimming` as a reading that did not
    # exist before -- and a *new* CHEAP verdict is the one path in this module
    # that lifts a score rather than cutting it. This correction may only ever
    # charge more.
    return {
        e: VolReading(
            expiry=e, dte=(e - asof).days,
            implied=st.median(ivs), realised=rv, contracts=len(ivs),
            # `None` where the wider band found nothing, never a copy of the
            # at-the-money figure: a reading that quietly repeats its neighbour
            # cannot be told from one that was measured, and `paid` already
            # falls back to `implied` when it has nothing else.
            buyer_implied=st.median(buyer[e]) if buyer.get(e) else None,
            buyer_contracts=len(buyer.get(e, ())),
            clock=session_clock(stamp, e))
        for e, ivs in sorted(atm.items())
    }


def session_clock(now: dt.datetime | None, expiry: dt.date) -> float | None:
    """``sqrt(calendar years / session years)`` from ``now`` to ``expiry``.

    Multiplying a calendar-clock implied volatility by this gives the one with
    the same variance to expiry on the 252-session clock. Near 1 a month out,
    about 0.52 at 10:00 on an expiry day, about 1.3 across a weekend. ``None``
    for a stamp that is missing or naive: no raise, see the caller.
    """
    if now is None or now.tzinfo is None:
        return None
    sessions = sessions_to_expiry(now, expiry)
    return math.sqrt(years_to_expiry(now, expiry) / (sessions / TRADING_DAYS))
