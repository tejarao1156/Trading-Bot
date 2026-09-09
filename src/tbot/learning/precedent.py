"""What happened last time news like this arrived.

The question the operator asked directly: when something breaks, look at past
incidents of that kind and see how the stock actually moved.

Two sources feed this, and they are kept separate because their quality differs:

* **Observed** precedent comes from events this bot saw and whose outcome it
  measured. It is the only kind that is really evidence.
* **Historical** precedent comes from labelling past price moves by size and
  direction. It says what a move of this shape has looked like, not what this
  news class does. It is a weak prior, and it is labelled as one.

The rule that governs use: **a precedent below its sample floor is reported with
its count and marked insufficient, never used to size a trade.** With one or two
events of a class per quarter, most cells will stay thin for a long time, and
acting on four observations is how a bot loses money confidently.
"""

from __future__ import annotations

import datetime as dt
import statistics
from dataclasses import dataclass, field

__all__ = [
    "DECAY_HALF_LIFE_DAYS",
    "MIN_PRECEDENT",
    "MoveObservation",
    "Precedent",
    "PrecedentBook",
]

# Below this, a precedent is shown but never acted on.
MIN_PRECEDENT = 8
# Below this, it is not even allowed to raise confidence.
TRUST_PRECEDENT = 30

# How fast an observation stops counting.
#
# Every row used to weigh the same forever, so a recall in 2016 -- a different
# product line, a different delivery cadence, a different company -- counted for
# exactly as much as one last week, and a class could be reported as moving up
# on the strength of a regime that ended years ago. The question this book
# answers is what happens when news like this arrives *now*, and an unweighted
# mean cannot answer it.
#
# Deliberately slow, because the standing rule is that one unusual month must
# not erase a prior built over years: decay running faster than the prior it
# corrects would do exactly that. At 180 days the last quarter still carries
# seven tenths of full weight, a year ago carries a quarter, and 2016 carries
# about a millionth. It is a choice, not a measurement -- there is nowhere near
# enough graded history here to fit a half-life, and pretending otherwise would
# be the kind of invented number this package exists to keep out.
DECAY_HALF_LIFE_DAYS = 180.0


@dataclass(frozen=True, slots=True)
class MoveObservation:
    """One past instance: news of a class, and what the stock did after."""

    at: dt.datetime
    event_class: str
    move: float                    # fractional return over the horizon
    horizon_minutes: int
    observed: bool = True          # False for a labelled historical prior
    note: str = ""


def _decay(at: dt.datetime, newest: dt.datetime) -> float:
    """How much an observation of ``at`` still counts, against the book's newest.

    One at the reference moment, halving every :data:`DECAY_HALF_LIFE_DAYS`.
    Anything stamped later than the reference -- which only happens if the book
    is fed out of order -- is clamped to full weight rather than boosted above
    it: a weight over one would let one row outvote the rest.
    """
    age_days = max(0.0, (newest - at).total_seconds() / 86400.0)
    return 0.5 ** (age_days / DECAY_HALF_LIFE_DAYS)


def _weighted_mean(values: list[float], weights: list[float]) -> float:
    total = sum(weights)
    if total <= 0:
        return statistics.fmean(values)
    return sum(v * w for v, w in zip(values, weights, strict=True)) / total


def _weighted_share(values: list[float], weights: list[float], pred) -> float:
    total = sum(weights)
    if total <= 0:
        return sum(1 for v in values if pred(v)) / len(values)
    return sum(w for v, w in zip(values, weights, strict=True) if pred(v)) / total


def _weighted_median(values: list[float], weights: list[float]) -> float:
    """The value where half the weight lies on either side.

    The plain median counts a decade-old row exactly as hard as yesterday's,
    which is the whole thing the decay exists to stop; a weighted mean alone
    would not do, because these are returns and one outlier move drags a mean
    where it does not drag a median.
    """
    total = sum(weights)
    if total <= 0:
        return statistics.median(values)
    ordered = sorted(zip(values, weights, strict=True))
    seen = 0.0
    for value, weight in ordered:
        seen += weight
        if seen >= total / 2.0:
            return value
    return ordered[-1][0]


def _weighted_stdev(values: list[float], weights: list[float],
                    mean: float) -> float:
    total = sum(weights)
    if total <= 0:
        return statistics.pstdev(values)
    var = sum(w * (v - mean) ** 2
              for v, w in zip(values, weights, strict=True)) / total
    return var ** 0.5


def _effective_n(weights: list[float]) -> float:
    """Kish's effective sample size: how many equally weighted rows this is worth.

    ``(sum w)^2 / sum w^2``. Equal weights give back the row count exactly, so a
    book taken over one week loses nothing to the decay, while a book whose
    weight sits on three recent rows reports three however many ancient rows sit
    behind them. That is the number the sample floors have to be measured
    against: a floor counting rows cannot tell a live class from a dead one.
    """
    total = sum(weights)
    if total <= 0:
        return 0.0
    return total * total / sum(w * w for w in weights)


@dataclass(frozen=True, slots=True)
class Precedent:
    """The summary for one event class."""

    event_class: str
    sample: int
    observed_sample: int
    median_move: float
    mean_move: float
    up_rate: float
    dispersion: float
    horizon_minutes: int
    effective_sample: float = 0.0
    """Rows weighted by age, in units of rows. Kish's effective sample size.

    ``sample`` says how many instances exist and is what gets shown; this says
    how much evidence they amount to today. Equal weights make the two
    identical, so a book taken over one week loses nothing, while forty rows
    half of which are a decade old are not forty rows of evidence and the floors
    below must not treat them as such.
    """
    observed_effective: float = 0.0
    """The same, over the rows that were actually observed rather than labelled."""

    @property
    def sufficient(self) -> bool:
        """Whether there is enough to say anything at all."""
        return self.effective_sample >= MIN_PRECEDENT

    @property
    def trustworthy(self) -> bool:
        """Whether this may adjust a confidence score.

        Deliberately stricter than :attr:`sufficient`. Showing a thin precedent
        informs the operator; acting on one loses money.

        Measured on the aged weight, not the row count. A class last seen in
        2016 has whatever rows it has and no current evidence at all, and the
        count alone cannot tell those apart. The effective sample never exceeds
        the row count, so this can only ever be stricter than the old test.
        """
        return self.observed_effective >= TRUST_PRECEDENT

    @property
    def direction(self) -> str:
        if not self.sufficient:
            return "unclear"
        if self.up_rate >= 0.65 and self.median_move > 0:
            return "up"
        if self.up_rate <= 0.35 and self.median_move < 0:
            return "down"
        return "unclear"

    @property
    def confidence_adjustment(self) -> float:
        """A multiplier on news confidence, from precedent alone.

        Bounded tightly on purpose. Even a strong historical tendency is weak
        evidence about the next instance, and the cost of being wrong is a real
        loss rather than a missed gain. Returns 1.0 whenever the sample is not
        trustworthy, so a thin record can never inflate a score.
        """
        if not self.trustworthy:
            return 1.0
        # A class that moved the same way 80% of the time earns at most +15%.
        edge = abs(self.up_rate - 0.5) * 2.0          # 0 to 1
        return round(1.0 + min(edge, 0.75) * 0.20, 3)

    def describe(self) -> str:
        if not self.sufficient:
            return (
                f"{self.event_class}: only {self.sample} past instances, "
                f"too few to draw on"
            )
        return (
            f"{self.event_class}: median move {self.median_move:+.1%} over "
            f"{self.horizon_minutes}m, up {self.up_rate:.0%} of "
            f"{self.sample} instances"
            + ("" if self.trustworthy else " (shown, not acted on)")
        )


@dataclass
class PrecedentBook:
    """Everything observed about how news classes have moved the stock."""

    observations: list[MoveObservation] = field(default_factory=list)
    horizon_minutes: int = 60

    def record(self, observation: MoveObservation) -> None:
        self.observations.append(observation)

    def record_many(self, observations: list[MoveObservation]) -> None:
        self.observations.extend(observations)

    def classes(self) -> list[str]:
        return sorted({o.event_class for o in self.observations})

    def lookup(self, event_class: str) -> Precedent | None:
        rows = [o for o in self.observations if o.event_class == event_class]
        if not rows:
            return None
        # Age is measured against the newest thing the book knows about rather
        # than against a clock, so a lookup is a pure function of the book and
        # gives the same answer in a backtest as it does live.
        newest = max(o.at for o in self.observations)
        weights = [_decay(o.at, newest) for o in rows]
        moves = [o.move for o in rows]
        mean = _weighted_mean(moves, weights)
        return Precedent(
            event_class=event_class,
            sample=len(rows),
            observed_sample=sum(1 for o in rows if o.observed),
            median_move=round(_weighted_median(moves, weights), 5),
            mean_move=round(mean, 5),
            up_rate=round(_weighted_share(moves, weights, lambda m: m > 0), 3),
            dispersion=(round(_weighted_stdev(moves, weights, mean), 5)
                        if len(moves) > 1 else 0.0),
            effective_sample=round(_effective_n(weights), 3),
            observed_effective=round(_effective_n(
                [w for o, w in zip(rows, weights, strict=True) if o.observed]), 3),
            # The window these rows measured, not the book's nominal one. Each
            # observation now carries the window it was actually taken over -- a
            # trade closed in twenty minutes measures twenty -- and a summary
            # that announced the nominal 60 would be describing a book it does
            # not have. The dashboard prints this figure verbatim.
            horizon_minutes=round(statistics.median(
                [o.horizon_minutes for o in rows])),
        )

    def all(self) -> list[Precedent]:
        out = [self.lookup(c) for c in self.classes()]
        return sorted(
            [p for p in out if p is not None],
            key=lambda p: (-p.sample, p.event_class),
        )

    def summary(self) -> str:
        classes = self.all()
        usable = [p for p in classes if p.trustworthy]
        return (
            f"{len(self.observations)} observations across {len(classes)} classes; "
            f"{len(usable)} have enough history to influence a decision"
        )
