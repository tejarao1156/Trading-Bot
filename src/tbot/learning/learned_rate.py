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

    signal_reading    a handful of INDEPENDENT observations per tag per day
    path_performance  ~3 observations per day, from round trips only

**The count this docstring used to give here was wrong by a factor of 20 to
45.** It said the busiest tag produces roughly eighty independent readings a
day -- a theoretical ceiling, 390 cycles divided by a 5-minute horizon,
never a measurement. Measured live (`docs/audit/DESIGN-learning-speedup-
2026-09-27.md` F4-F5): the busiest tag produced 21 independent 5-minute
readings across 5 graded sessions, about 4-5 a day. `earned_confidence`
reads `path_performance`, so its 30-observation floor takes ten trading days
per strategy; this record still crosses the same floor faster, just nowhere
near as fast as the old figure claimed.

**This module is display only, and always has been -- it gates nothing.**
:func:`tag_eligibility` below has no caller (`learning_tag_eligibility_
enabled` is not in :data:`tbot.config.DEFAULTS`, so there is no path by
which it can even be armed), and that was true before this correction and
remains true after it. A five-minute direction call cannot honestly gate a
trade either way: even a PERFECT 5-minute call is only about 56.5% right two
hours later, against a 65.6-71.3% break-even on the contracts this bot
actually buys -- the arithmetic is in the design doc above, section 3. The
per-tag decision that MAY actually hold a signal-desk proposal, graded at the
hold horizon instead of five minutes, lives in
:mod:`tbot.learning.reading_prior` -- a bounded, refute-only study over a
separate table, never this one. Nothing here reads that module, and nothing
there reads this one; they are kept apart on purpose, the same way
`path_performance` and this record already are, two paragraphs down.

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
from collections.abc import Mapping
from dataclasses import dataclass

from tbot.learning.earned import MIN_INDEPENDENT
from tbot.learning.evidence import _wilson_lower, _z_for
from tbot.storage.signal_reading import score_by_tag

__all__ = [
    "DIRECTION_BASE_RATE",
    "EVIDENCE",
    "TAG_ELIGIBILITY_KEY",
    "LearnedRate",
    "TagEligibility",
    "learned_rates",
    "tag_eligibility",
    "verdict_for",
]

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
    """True only at or above the sample floor AND over exactly one horizon."""
    upper: float | None = None
    """Wilson UPPER bound -- the number that may REFUTE, and only refute.

    The lower bound admits a claim; the upper bound is the other end of the
    same interval and its only honest use is the opposite one: if even the
    upper bound sits at or below a coin, this tag's record has *ruled out*
    beating a coin. It is deliberately not capped at `CEILING` -- the ceiling
    exists so nothing may CLAIM certainty, and nothing ever claims this.
    """
    horizons: tuple[float, ...] = ()
    """The horizons the counted readings were graded at, from `score_by_tag`.

    A 5-minute and a 60-minute direction call are two claims, and one rate
    over both describes neither. This used to be absent: `score_by_tag` grouped
    by tag alone, so moving ``signal_grading_horizon_min`` pooled two horizons
    into one ``ready`` rate on the dashboard -- sixteen readings at each, both
    below the floor, came back as "89% learned" -- while `tag_eligibility`
    refused exactly that shape as "more than one claim".
    """

    @property
    def horizon_min(self) -> float | None:
        """The one horizon this rate measures, or ``None`` when it pools more."""
        return self.horizons[0] if len(self.horizons) == 1 else None

    @property
    def needs(self) -> int:
        return max(0, MIN_INDEPENDENT - self.independent)

    def describe(self) -> str:
        if len(self.horizons) > 1:
            spans = ", ".join(f"{h:g}" for h in self.horizons)
            return (f"no rate — {self.independent} readings span {spans} min, "
                    f"which is more than one claim")
        if not self.ready:
            return f"learning — {self.independent} of {MIN_INDEPENDENT}"
        # `ready` implies one horizon when `learned_rates` builds this, but
        # describe() feeds a dashboard panel outside its try: a hand-built
        # rate with no horizons must print without one, never raise.
        h = self.horizon_min
        over = f" over {h:g} min" if h is not None else ""
        return (f"{self.lower:.0%} learned{over} "
                f"({self.wins}/{self.independent} observed {self.observed:.0%})")


def learned_rates(conn: sqlite3.Connection, *,
                  market_date: dt.date | None = None,
                  hypotheses_tested: int = 1,
                  horizon_window: int = MIN_INDEPENDENT) -> dict[str, LearnedRate]:
    """Every tag's graded directional rate, keyed by tag.

    ``hypotheses_tested`` widens the interval for the number of tags being
    compared at once. Ten signals graded together and the best one reported is
    the multiple-comparisons trap, and the honest correction is to pay for it
    here rather than to notice it later.

    ``horizon_window`` is passed straight to :func:`score_by_tag`, which is
    where the recovery it enables is implemented and explained. Defaulted to
    the sample floor itself -- the same ``horizon_window`` many INDEPENDENT
    readings that ``ready`` already requires -- rather than a second, unrelated
    constant: a tag needs exactly that much recent single-horizon evidence to
    ever be `ready` at all, so it is also exactly how much recent evidence
    decides whether an old, retired horizon still counts against it.
    """
    out: dict[str, LearnedRate] = {}
    z = _z_for(max(1, int(hypotheses_tested)))
    for s in score_by_tag(conn, market_date=market_date,
                          horizon_window=horizon_window):
        n, wins = s.independent, s.independent_wins
        # One horizon or no rate. The floor alone let two sub-floor claims at
        # different horizons pool their way past it.
        ready = n >= MIN_INDEPENDENT and len(s.horizons) == 1
        out[s.tag] = LearnedRate(
            tag=s.tag, independent=n, wins=wins,
            observed=(wins / n) if n else None,
            # Below the floor the bound is still computed but never surfaced as
            # a rate: `ready` is what gates display, so a caller cannot show a
            # number the sample has not earned by reading `lower` directly.
            lower=(min(_wilson_lower(wins, n, z), CEILING) if n else None),
            ready=ready,
            # The Wilson interval is symmetric under p -> 1-p, so the upper
            # bound IS the lower bound of the mirrored sample. Written this way
            # rather than as a second formula: two hand-written bounds are two
            # things that can disagree, and this repository has already paid
            # for one number computed in two places.
            upper=(1.0 - _wilson_lower(n - wins, n, z) if n else None),
            horizons=s.horizons)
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
    if len(rate.horizons) > 1:
        return rate.describe()
    if not rate.ready:
        return f"learning — {rate.independent} of {MIN_INDEPENDENT}"
    if break_even is None:
        return f"{rate.lower:.0%} learned, no break-even to compare"
    if rate.lower > break_even:
        return f"clears — {rate.lower:.0%} learned vs {break_even:.0%} needed"
    return f"short — {rate.lower:.0%} learned vs {break_even:.0%} needed"


# =========================================================================
# The gate. One switch, per tag, and nothing else.
# =========================================================================

TAG_ELIGIBILITY_KEY = "learning_tag_eligibility_enabled"
"""The config key this gate is armed by, and it is OFF.

**It takes effect at boot only, and today it cannot be set at all.** Two
separate facts, both checked rather than assumed:

* ``settings.load(config)`` is called once, inside ``tbot.app.build`` and
  before the cycle loop starts -- cited by function rather than by line,
  because the line it once cited here had drifted by more than 800 lines onto
  unrelated code. Nothing re-reads the configuration per cycle. So even once
  this key exists, flipping it needs a **restart** -- it is not a live switch,
  and saying otherwise would be exactly the sort of "it is wired in" claim
  this repository keeps finding to be false.
* The key is not in ``tbot.config.DEFAULTS``. ``config.py`` is outside this
  change, :func:`tbot.storage.config_sync.apply_overlay` feeds off a settings
  table that "refuses an unknown key on the way in", and ``ENV_OVERRIDES`` maps
  only declared keys. So there is presently **no path by which this key can
  become true** -- the gate is not merely defaulted off, it is unreachable.
  Arming it is a deliberate, separate, reviewed step: declare the key in
  ``DEFAULTS``, then give :func:`tag_eligibility` a caller.

Until that step, calling this function is inert by construction, and that is
the point. An order was placed today against a parser that could not read it
back, because building and wiring happened in one move.
"""

DIRECTION_BASE_RATE = 0.50
"""A coin. The bar this gate measures against, and it is NOT a break-even.

A break-even is the hit rate at which an OPTION trade stops losing money after
the spread and the decay. This gate reads a rate about the UNDERLYING's
direction, so comparing it to a break-even would be precisely the tier blend
CLAUDE.md section 5 forbids. The only question a direction rate can answer is
"does this tag beat a coin", and that is the only question asked here.

`verdict_for` above does compare this rate to a contract's break-even, and that
pairing is argued for in this module's own docstring. It is a display verdict
with a human reading it. This is a gate, and a gate gets the narrower bar.
"""

EVIDENCE = "underlying-direction"
"""The tier every number this gate returns belongs to. Carried, never inferred."""


def _measures(horizon_min: float | None, horizons: tuple[float, ...]) -> str:
    """The provenance sentence that travels with every verdict."""
    if horizon_min is None:
        spans = ", ".join(f"{h:g}" for h in horizons) or "no"
        return (f"{EVIDENCE} readings taken over more than one horizon "
                f"({spans} min), which is more than one claim")
    return (f"P(the UNDERLYING's direction is correct) over {horizon_min:g} "
            f"minutes -- NOT P(an option trade on this tag made money)")


@dataclass(frozen=True, slots=True)
class TagEligibility:
    """Whether one signal TAG may propose at all, and on what evidence.

    **This is the only thing a learned rate is allowed to gate.** Not the
    price, not the size, not the limit, not the exit, not the contract: those
    are computed, and a rate about a few minutes of underlying direction has
    nothing to say about any of them. This dataclass carries no field in which
    such a thing could be expressed, which is structural rather than a
    convention -- the same enforcement the model boundary uses.

    Every numeric field is named for the tier it came from, because the whole
    risk of this feature is a caller reading
    ``underlying_direction_lower = 0.62`` as "this tag wins 62% of its trades".
    It does not. It means: of the times this tag called the underlying's
    direction, measured ``underlying_direction_horizon_min`` minutes later, at
    least 62% were right at the stated confidence. A direction that was right
    still loses money if it never clears the spread.
    """

    tag: str
    verdict: str
    """``disarmed`` | ``insufficient`` | ``unsettled`` | ``eligible`` | ``retired``."""
    eligible: bool
    """What a caller must act on. Equal to ``was_eligible`` unless the record
    was allowed to decide, which is only ``eligible`` and ``retired``."""
    was_eligible: bool
    """The eligibility this tag already had when it was asked."""
    underlying_direction_observations: int
    """INDEPENDENT readings of the underlying's direction. Never a trade count."""
    underlying_direction_horizon_min: float | None
    """The horizon those readings were measured over, read from the rows
    themselves. ``None`` when the graded rows do not agree on one."""
    underlying_direction_lower: float | None
    underlying_direction_upper: float | None
    """Both ``None`` below the floor and while disarmed: a statistic below its
    sample floor is reported as insufficient, never as a finding."""
    evidence: str
    measures: str
    reason: str

    @property
    def changed(self) -> bool:
        return self.eligible != self.was_eligible

    @property
    def spoke(self) -> bool:
        """True only when the graded record itself decided this tag."""
        return self.verdict in ("eligible", "retired")

    def describe(self) -> str:
        h = self.underlying_direction_horizon_min
        at = f"at {h:g} min" if h is not None else "at no single horizon"
        return (f"{self.tag}: {self.verdict} — "
                f"{self.underlying_direction_observations} independent "
                f"{EVIDENCE} readings {at}; {self.reason}")


def _decide(rate: LearnedRate, *, was: bool, horizons: tuple[float, ...],
            armed: bool, base_rate: float) -> TagEligibility:
    """One tag's verdict, from that tag's rows and nothing else."""
    one = horizons[0] if len(horizons) == 1 else None
    measures = _measures(one, horizons)

    def verdict(kind: str, eligible: bool, reason: str) -> TagEligibility:
        # The bounds are surfaced only by the three verdicts that reached the
        # floor. Below it, and while disarmed, they are absent rather than
        # small: an insufficient statistic that is still printed is an
        # insufficient statistic somebody will act on.
        show = kind in ("unsettled", "eligible", "retired")
        return TagEligibility(
            tag=rate.tag, verdict=kind, eligible=eligible, was_eligible=was,
            underlying_direction_observations=rate.independent,
            underlying_direction_horizon_min=one,
            underlying_direction_lower=rate.lower if show else None,
            underlying_direction_upper=rate.upper if show else None,
            evidence=EVIDENCE, measures=measures, reason=reason)

    if not armed:
        return verdict(
            "disarmed", was,
            f"{TAG_ELIGIBILITY_KEY} is not set, so this gate decides nothing "
            f"and the tag keeps the eligibility it had")
    if one is None:
        return verdict(
            "insufficient", was,
            f"its graded readings span {len(horizons)} horizons, so there is "
            f"no single claim to test and the tag keeps the eligibility it had")
    if not rate.ready:
        return verdict(
            "insufficient", was,
            f"{rate.independent} of {MIN_INDEPENDENT} independent readings, "
            f"so nothing moves")
    lower, upper = rate.lower, rate.upper
    if lower is not None and lower > base_rate:
        return verdict(
            "eligible", True,
            f"{lower:.0%} lower bound beats a {base_rate:.0%} coin over "
            f"{one:g} minutes of underlying direction")
    if upper is not None and upper <= base_rate:
        return verdict(
            "retired", False,
            f"{upper:.0%} upper bound does not reach a {base_rate:.0%} coin "
            f"over {one:g} minutes of underlying direction")
    return verdict(
        "unsettled", was,
        f"[{lower:.0%}, {upper:.0%}] straddles a {base_rate:.0%} coin, so the "
        f"record settles nothing and the tag keeps the eligibility it had")


def tag_eligibility(conn: sqlite3.Connection, *,
                    config: Mapping[str, object] | None = None,
                    current: Mapping[str, bool] | None = None,
                    default_eligible: bool = True,
                    market_date: dt.date | None = None,
                    hypotheses_tested: int = 1,
                    base_rate: float = DIRECTION_BASE_RATE
                    ) -> dict[str, TagEligibility]:
    """Per-tag: may this signal propose at all, on its own graded record.

    **Per strategy and never global.** Each tag is decided from its own rows
    and nothing else, so one tag crossing the floor cannot move another. The
    operator was explicit: a new strategy runs beside the existing one, it does
    not overtake it.

    ``current`` is the eligibility each tag already has. A tag absent from it
    gets ``default_eligible``, which is ``True`` -- the status quo, since
    nothing gates a tag today. This gate is only ever asked to CHANGE that.

    Five verdicts, and three of them move nothing:

    ``disarmed``
        `TAG_ELIGIBILITY_KEY` is absent or false. No rate is surfaced and
        nothing moves, whatever the record says.
    ``insufficient``
        Fewer than :data:`tbot.learning.earned.MIN_INDEPENDENT` independent
        readings, or graded readings that do not agree on one horizon. The tag
        keeps the eligibility it had -- **not nudged, not "conservatively"
        disabled, unchanged.** A tag disabled below its floor could never
        gather the evidence the floor demands, which is the deadlock
        `earned_confidence` already names.
    ``unsettled``
        At the floor, but the interval straddles the coin: the record has
        neither shown this tag beats a coin nor ruled it out. Refusing to
        conclude is a valid outcome and usually the right one at this sample.
    ``eligible``
        The lower bound is above a coin. The tag may propose.
    ``retired``
        Even the upper bound is at or below a coin: the record has ruled out
        this tag beating a coin at this horizon. It may not propose.

    ``retired`` is a statement about DIRECTION AT THIS HORIZON and nothing
    else. It does not mean the tag loses money -- no rate here has ever seen a
    spread -- and ``eligible`` does not mean it makes any.

    MEASURED on the live store read-only, 2026-09-21 20:20 ET: 92 readings
    across 8 tags, every one on a 5-minute horizon, and the independent counts
    are 2, 2, 2, 2, 2, 2, 6, 6. Armed today this gate would return
    ``insufficient`` for all eight tags and change nothing at all, which is the
    correct behaviour and worth stating plainly rather than discovering later.
    """
    armed = bool((config or {}).get(TAG_ELIGIBILITY_KEY, False))
    have = dict(current or {})
    rates = learned_rates(conn, market_date=market_date,
                          hypotheses_tested=hypotheses_tested)
    return {
        tag: _decide(rate, was=bool(have.get(tag, default_eligible)),
                     # The horizons come from the rows that were COUNTED,
                     # in the same query: a separate read of the table once
                     # had to copy `score_by_tag`'s filter clause for clause
                     # so an expired, unscored 60-minute row could not rename
                     # a 5-minute rate.
                     horizons=rate.horizons, armed=armed,
                     base_rate=base_rate)
        for tag, rate in rates.items()
    }
