"""The gate every claimed edge must pass before it may change what the bot does.

**Every rule here was paid for by a mistake made on 2026-09-16, and each one
looked like a real finding at the time.** They are collected in one place
because they are not strategy knowledge -- they are the arithmetic of not
fooling yourself, and a system that has to remember them will eventually
forget.

    claim                     looked like        was actually
    ----------------------------------------------------------------------
    call credit spread        +6.1% expectancy   70% of it was sample drift
    "RSI>=55, go short"       81.6% accurate     the base rate was 62%
    "mornings rise"           z=5.36, Bonferroni 344 overlapping windows
                              survivor           were 15 independent ones

Three different families, one error: treating a sample that is not independent,
not drift-corrected and not correction-adjusted as if it were evidence.

The gate is deliberately hard to pass. The asymmetry justifies it: a false
negative costs some refused trades, and a false positive puts the operator's
money behind a number that was never there. `path_performance` already computes
a Wilson interval and has never had a reader; this is the reader, and it reads
the LOWER BOUND rather than the point estimate, because the point estimate is
what every one of the three mistakes above reported.
"""

from __future__ import annotations

import math
from dataclasses import dataclass

__all__ = ["Claim", "Verdict", "admits", "independent_windows"]

MIN_INDEPENDENT = 30
"""CLAUDE.md's sample floor, and it counts INDEPENDENT observations.

The floor was always thirty. What the 2026-09-16 mistake added is that
overlapping windows are not thirty of anything: 344 two-hour windows drawn from
374 five-minute bars share bars with one another, and the effective count is
374/24 = 15. A floor applied to the inflated number refuses nothing.
"""


def independent_windows(bars: int, hold_bars: int) -> int:
    """How many non-overlapping observations a series of ``bars`` can support.

    Overlapping windows are correlated by construction -- consecutive ones share
    all but one bar -- so counting them as independent inflates every z-score by
    roughly the square root of the overlap. Measured on 2026-09-16: a claim at
    z=5.36 on 344 overlapping windows was p=0.35 on the 15 independent ones.
    """
    if hold_bars <= 0:
        return max(bars, 0)
    return max(bars // hold_bars, 0)


@dataclass(frozen=True, slots=True)
class Claim:
    """An asserted edge, with everything needed to judge it.

    Every field is required because every one of them is a way the claim can be
    wrong, and an absent field would be read as "fine" -- which is how unknown
    becomes zero.
    """

    name: str
    wins: int
    n: int
    """**Independent** observations. See :func:`independent_windows`."""
    base_rate: float
    """The rate over the SAME windows, with no condition applied.

    Not 0.5. TSLA fell on 62% of the windows in the week this was written, so a
    rule that says "go short" starts at 62% before it knows anything. An edge is
    measured against what doing nothing would have achieved.
    """
    break_even: float
    """The hit rate at which this trade stops losing money, after all costs.

    Measured per contract from the recorded book: 70.0% on the best contract
    affordable at this float, 270.2% on the worst. Beating the base rate is not
    enough; it has to beat the toll.

    **It belongs to the PAYOFF SHAPE, not to the instrument, and a constant here
    will admit losing rules.** 52.9% is the break-even of the symmetric
    +50%/-50% option pair it was measured on -- win ``0.5P - c``, lose
    ``0.5P + c`` -- and it is correct only while wins and losses are that size.
    Any rule that changes the shape changes the number with it.

    Measured 2026-09-17 while sweeping 52 exit rules over 998 sessions:

        first green close after 30m   76.7% hit,  own break-even 77.8%  LOSES
        first green close after 60m   72.9% hit,  own break-even 72.4%  ~zero
        target 1% / stop 3%           65.2% hit,  own break-even 66.1%  LOSES
        target 1% / stop 2%           62.9% hit,  own break-even 63.0%  LOSES

    Handed ``break_even=0.529``, :func:`admits` **ADMITTED** the third of those
    at a lower bound of 60.1% -- a rule with a drift-adjusted expectancy of
    **-0.024% per trade**. Every one of them is the lottery-ticket-selling
    shape: win small, lose big, look wonderful on hit rate.

    So a caller testing an exit rule, a trailing stop, or any asymmetric
    target/stop pair must compute this from that rule's own measured win and
    loss magnitudes. Passing the symmetric constant is not conservative; it is
    the one direction that turns this gate from a filter into a rubber stamp.
    """
    hypotheses_tested: int
    """How many rules were tried to find this one.

    Twelve rules were tried on 2026-09-16 and the best came back at z=2.42 --
    which is significant alone and noise at twelve. Searching is fine; not
    saying how much you searched is not.
    """
    out_of_sample: bool
    """Was the outcome unknown when the prediction was made?

    A shadow prediction is out-of-sample by construction -- the future has not
    happened yet -- which is the whole reason for preferring it to a backtest.
    """
    drift_removed: bool
    """Was the sample's own mean return subtracted before measuring?

    A week in which the underlying fell makes every short look brilliant. 70% of
    the only positive expectancy found on 2026-09-16 was exactly this.
    """
    min_independent: int | None = None
    """The floor THIS claim is judged at; ``None`` means the module's :data:`MIN_INDEPENDENT`.

    DRIVE-LOCK (fix round, 22 Nov 2026): a judged record carries the floor it was judged at, and judging it again must
    use that floor, so that a later raise of the module floor does not turn a refusal into "insufficient". Every other
    caller leaves it ``None``. A value that is not a whole number of at least 1 (a ``bool`` is not one) is ignored.
    """


@dataclass(frozen=True, slots=True)
class Verdict:
    """May this claim change what the bot does, and if not, why not."""

    admitted: bool
    reason: str
    lower_bound: float | None = None
    """Wilson 95% lower bound on the hit rate, when one could be computed."""

    @property
    def refused(self) -> bool:
        return not self.admitted


def _wilson_lower(wins: int, n: int, z: float) -> float:
    """Wilson lower bound at ``z``. Falls to 0.0 on an empty sample."""
    if n <= 0:
        return 0.0
    p = wins / n
    d = 1.0 + z * z / n
    centre = p + z * z / (2 * n)
    half = z * math.sqrt(max(p * (1 - p) / n + z * z / (4 * n * n), 0.0))
    return max(0.0, (centre - half) / d)


def _z_for(hypotheses: int) -> float:
    """The two-sided critical value after a Bonferroni correction.

    `hypotheses` is how many independent rules were tried. At one rule this is
    1.96; at twelve it is 2.87, which is what turned the strongest condition
    measured on 2026-09-16 from a finding back into noise.
    """
    k = max(int(hypotheses), 1)
    alpha = 0.05 / k
    # Inverse normal CDF at 1 - alpha/2, by bisection: no scipy in this venv,
    # and an approximation that is wrong in the tail is wrong exactly where
    # this function is used.
    lo, hi = 0.0, 12.0
    target = 1.0 - alpha / 2.0
    for _ in range(200):
        mid = (lo + hi) / 2.0
        cdf = 0.5 * (1.0 + math.erf(mid / math.sqrt(2.0)))
        if cdf < target:
            lo = mid
        else:
            hi = mid
    return (lo + hi) / 2.0


def admits(claim: Claim) -> Verdict:
    """May this claim raise a strategy's confidence?

    Refusals are ordered cheapest-first so the reason returned is the most
    fundamental one, not whichever test happened to run last.
    """
    if not claim.out_of_sample:
        return Verdict(False, f"{claim.name}: measured in-sample. The outcome "
                              f"was already known when the rule was chosen, so "
                              f"this is a description of the past, not a "
                              f"prediction")
    if not claim.drift_removed:
        return Verdict(False, f"{claim.name}: the sample's own drift was not "
                              f"removed. A falling week makes every short look "
                              f"like an edge")
    own = claim.min_independent
    floor = own if isinstance(own, int) and not isinstance(own, bool) and own >= 1 else MIN_INDEPENDENT
    if claim.n < floor:
        return Verdict(False, f"{claim.name}: {claim.n} independent "
                              f"observations against a floor of "
                              f"{floor}. Insufficient, which is a "
                              f"finding and not a zero")

    z = _z_for(claim.hypotheses_tested)
    lower = _wilson_lower(claim.wins, claim.n, z)

    if lower <= claim.base_rate:
        return Verdict(False,
                       f"{claim.name}: lower bound {lower:.1%} does not clear "
                       f"the {claim.base_rate:.1%} base rate over the same "
                       f"windows -- this is the market, not the rule",
                       lower)
    if lower <= claim.break_even:
        return Verdict(False,
                       f"{claim.name}: lower bound {lower:.1%} beats the base "
                       f"rate but not the {claim.break_even:.1%} it costs to "
                       f"trade. A real edge that does not pay for itself",
                       lower)
    return Verdict(True,
                   f"{claim.name}: lower bound {lower:.1%} clears both the "
                   f"{claim.base_rate:.1%} base rate and the "
                   f"{claim.break_even:.1%} break-even, over {claim.n} "
                   f"independent observations at k={claim.hypotheses_tested}",
                   lower)
