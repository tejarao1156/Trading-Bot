"""The one confidence number in this system that was earned rather than asserted.

Every other score here is a construction: news confidence is reliability x
corroboration x recency, conviction is a noisy-OR over evidence paths, and a
signal's reading is whatever its own formula produced. None is a probability of
anything, and measured against outcomes they are about **five times
overconfident** -- a reliability slope of 0.208, and at a predicted 0.4415 the
realised frequency was 0.5200, the wrong side of even.

This module answers a different question: **of the times this tag said "up",
how often did the price actually go up?** That is a rate with a denominator,
and it can be checked.

**Why it reads the reading record rather than the fill record.** Two graded
records exist and only one of them can move fast enough to be useful:

    signal_reading    ~78 INDEPENDENT observations per tag per day
    path_performance  ~3 observations per day, from round trips only

`earned_confidence` reads `path_performance`, so its 30-observation floor takes
ten trading days per strategy. The reading record crosses the same floor inside
one session, and until this module existed it graded itself every minute and
gated nothing.

**What this number is NOT.** It is P(direction correct) over the grading
horizon. It is **not** P(the trade makes money): a direction that was right
still loses if it does not clear the spread. The two are paired deliberately --
this rate is compared against the *contract's own break-even*, which is exactly
the hurdle the spread imposes. That is why the rate is per strategy and the bar
is per contract, and why the two must never be averaged into one figure.

**Tiers are never blended.** This record and `path_performance` measure
different things and are carried separately, all the way to the page.
"""

from __future__ import annotations

import datetime as dt
import sqlite3
from dataclasses import dataclass

from tbot.learning.earned import MIN_INDEPENDENT
from tbot.learning.evidence import _wilson_lower, _z_for
from tbot.storage.signal_reading import score_by_tag

__all__ = ["LearnedRate", "learned_rates", "verdict_for"]

CEILING = 0.95
"""No tag may report certainty. Matches `earned_confidence`'s own cap."""


@dataclass(frozen=True, slots=True)
class LearnedRate:
    """One tag's graded directional record, and what may be said about it."""

    tag: str
    independent: int
    """Non-overlapping observations only -- the only count that may be used.

    390 readings a day on a five-minute horizon are about 78 independent facts.
    Counting them naively is the error that turned roughly fifteen real
    observations into an apparent z of 5.36, which is the third false edge this
    repository paid for.
    """
    wins: int
    observed: float | None
    """The raw hit rate. Reported for transparency, never used as the estimate."""
    lower: float | None
    """Wilson LOWER bound -- the number that may be acted on.

    All three of this project's false edges reported point estimates. A lower
    bound is what remains after admitting the sample is finite.
    """
    ready: bool
    """True only at or above the sample floor."""

    @property
    def needs(self) -> int:
        return max(0, MIN_INDEPENDENT - self.independent)

    def describe(self) -> str:
        if not self.ready:
            return f"learning — {self.independent} of {MIN_INDEPENDENT}"
        return (f"{self.lower:.0%} learned "
                f"({self.wins}/{self.independent} observed {self.observed:.0%})")


def learned_rates(conn: sqlite3.Connection, *,
                  market_date: dt.date | None = None,
                  hypotheses_tested: int = 1) -> dict[str, LearnedRate]:
    """Every tag's graded directional rate, keyed by tag.

    ``hypotheses_tested`` widens the interval for the number of tags being
    compared at once. Ten signals graded together and the best one reported is
    the multiple-comparisons trap, and the honest correction is to pay for it
    here rather than to notice it later.
    """
    out: dict[str, LearnedRate] = {}
    z = _z_for(max(1, int(hypotheses_tested)))
    for s in score_by_tag(conn, market_date=market_date):
        n, wins = s.independent, s.independent_wins
        ready = n >= MIN_INDEPENDENT
        out[s.tag] = LearnedRate(
            tag=s.tag, independent=n, wins=wins,
            observed=(wins / n) if n else None,
            # Below the floor the bound is still computed but never surfaced as
            # a rate: `ready` is what gates display, so a caller cannot show a
            # number the sample has not earned by reading `lower` directly.
            lower=(min(_wilson_lower(wins, n, z), CEILING) if n else None),
            ready=ready)
    return out


def verdict_for(rate: LearnedRate | None, break_even: float | None) -> str:
    """Whether this tag's learned rate clears this contract's own bar.

    The bar is per CONTRACT because the spread is per contract -- measured live,
    break-even ranges 51.3% to 54.2% across one watchlist at one instant. A
    single global threshold cannot express that, which is why the acting
    threshold and a break-even were never comparable quantities however they
    were displayed side by side.

    Returns a short phrase, never a number on its own, so a caller cannot render
    an unearned rate by accident.
    """
    if rate is None:
        return "no graded record"
    if not rate.ready:
        return f"learning — {rate.independent} of {MIN_INDEPENDENT}"
    if break_even is None:
        return f"{rate.lower:.0%} learned, no break-even to compare"
    if rate.lower > break_even:
        return f"clears — {rate.lower:.0%} learned vs {break_even:.0%} needed"
    return f"short — {rate.lower:.0%} learned vs {break_even:.0%} needed"
