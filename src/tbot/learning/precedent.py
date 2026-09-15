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
    "MAX_HORIZON_POOL_RATIO",
    "MIN_PRECEDENT",
    "MoveObservation",
    "Precedent",
    "PrecedentBook",
]

# Below this, a precedent is shown but never acted on.
MIN_PRECEDENT = 8
# Below this, it is not even allowed to raise confidence.
TRUST_PRECEDENT = 30

# How far apart two rows' windows may be and still describe the same thing.
#
# Every row in this book was written by `LearningLoop.settle` at
# `horizon_minutes=max(1, round(holding_s / 60.0))` -- the *realised* hold. The
# hold ends when the symmetric target or stop fires, so the window is chosen by
# the outcome: a large move exits fast and a flat tape runs to the two-hour cap.
# The live holds already span 301s to 6,639s, a factor of 22, and `lookup`
# pooled them and reported `statistics.median` of the horizons as though one
# number described them all. "median move -1.1% over 47m" was printed to the
# operator verbatim about rows that measured five minutes and an hour and a
# half.
#
# Three is a declared choice rather than a measurement -- there is nowhere near
# enough graded history here to fit one, and pretending otherwise would be the
# invented number this package exists to keep out. It is the factor at which a
# 20-minute window and an hour are still arguably the same question and a
# five-minute window and two hours plainly are not.
MAX_HORIZON_POOL_RATIO = 3.0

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
    traded: bool = False
    """Whether this instance is one the bot chose to trade.

    ``observed`` says the move was measured rather than labelled. This says
    something different and sharper: whether the instance was *selected* by the
    same score the precedent then feeds. `PrecedentBook.record` has exactly one
    caller -- the tail of `LearningLoop.settle`, after a FINAL grade -- so every
    row in the live book is one the scorer already believed in. An instance of a
    class the bot classified and declined, because the score missed the bar or
    the repricer refused or the cost gate rejected it, is never observed and
    cannot be.

    Default False because a row that does not claim to have been traded is not
    counted as one, and because the untraded rows are the ones this book needs.
    `settle` sets it True. `LearningLoop.load` reads an older row -- written
    before this field existed -- as ``True``, which is the honest reading: every
    such row came from `settle`, after a fill.
    """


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
    unselected_effective: float = 0.0
    """The same again, over the observed rows the bot did **not** trade.

    This is the only evidence in the book that was not chosen by the score it
    is about to adjust. Zero on the live book, and that is the finding, not an
    oversight: `PrecedentBook.record` has one caller and it runs after a fill.
    """
    horizon_low_minutes: int = 0
    horizon_high_minutes: int = 0
    """The shortest and longest window any pooled row actually measured.

    ``horizon_minutes`` is their median and is what gets printed. These two say
    whether that median describes anything: rows measuring 5m and 111m have a
    median of 60m that no row in the book ever observed.
    """

    @property
    def horizons_comparable(self) -> bool:
        """Whether these rows measured close enough to the same window to pool.

        See :data:`MAX_HORIZON_POOL_RATIO`. The rows are still counted, still
        shown and still allowed to *refuse* a trade -- dropping them would
        shrink the sample, and a smaller sample is a weaker refusal. What an
        incoherent book may not do is raise a score.
        """
        if self.horizon_low_minutes <= 0:
            return False
        return (self.horizon_high_minutes
                <= self.horizon_low_minutes * MAX_HORIZON_POOL_RATIO)

    @property
    def self_selected(self) -> bool:
        """Whether every instance here is one the bot itself chose to trade.

        The circularity this closes: class ``recall`` is traded four times, each
        time because the news scorer read "down" and the bot bought puts, and
        three of the four fell. The book records up_rate 0.25 and prints
        "down 75% of 4 instances". The eleven other recalls that session that
        the bot declined, several of which rose, are not in the book and never
        can be. The evidence that raises the next score was selected by the
        score.
        """
        return self.unselected_effective < TRUST_PRECEDENT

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

        Two further refusals, and both are one-directional by construction: this
        function's range is 1.0 to 1.15, so everything below can only withhold a
        boost. The *penalties* in `_precedent_factor` -- 0.95 for a mixed
        history and 0.70 for one that disagrees -- are computed from `direction`
        and are deliberately left alone, because a book that is too poor to
        raise a score is not thereby good enough to stop refusing one.

        **Evidence the score selected may not raise the score.** See
        :attr:`self_selected`. Measured: the six real trades scored 0.5264 to
        0.5500 against a 0.44 bar, so 15% of the confidence product is decisive
        -- it would admit contracts at a true 0.383.

        **A median over windows that differ by more than a declared factor
        describes none of them.** See :attr:`horizons_comparable`. The live
        holds span 301s to 6,639s, a factor of 22.

        Neither gate is reachable on the current book -- `trustworthy` needs
        thirty effective observed rows and there are six -- so this costs
        nothing today and stops the boost engaging silently the moment the
        thirtieth self-selected row lands.
        """
        if not self.trustworthy:
            return 1.0
        if self.self_selected or not self.horizons_comparable:
            return 1.0
        # A class that moved the same way 80% of the time earns at most +15%.
        edge = abs(self.up_rate - 0.5) * 2.0          # 0 to 1
        return round(1.0 + min(edge, 0.75) * 0.20, 3)

    def describe(self) -> str:
        """The sentence the dashboard prints verbatim, at ``/api/precedent``.

        It used to read "median move -1.1% over 47m, up 25% of 4 instances" and
        stop there, which states two things it has no right to: that 47m is the
        window the rows measured, and that four instances of the class are what
        happened rather than four instances the bot chose to trade. Both
        qualifications are now in the sentence, because the operator reads this
        one and not the fields behind it.
        """
        if not self.sufficient:
            return (
                f"{self.event_class}: only {self.sample} past instances, "
                f"too few to draw on"
            )
        if not self.horizons_comparable:
            window = (f"a median {self.horizon_minutes}m over windows spanning "
                      f"{self.horizon_low_minutes}m-{self.horizon_high_minutes}m, "
                      f"which no single row measured")
        else:
            window = f"{self.horizon_minutes}m"
        if not self.trustworthy:
            why = " (shown, not acted on)"
        elif self.self_selected:
            why = (" (shown, not acted on: every instance in it is one this bot "
                   "chose to trade, so it says what its own scorer selected "
                   "rather than what the class does)")
        elif not self.horizons_comparable:
            why = " (shown, not acted on: the windows are not comparable)"
        else:
            why = ""
        return (
            f"{self.event_class}: median move {self.median_move:+.1%} over "
            f"{window}, up {self.up_rate:.0%} of {self.sample} instances{why}"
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
            # The evidence that was not selected by the score it adjusts. Every
            # row is still pooled into the statistics above -- removing rows
            # would shrink the sample, and a smaller sample is a weaker refusal
            # -- so this is a gate on raising a score, never on lowering one.
            unselected_effective=round(_effective_n(
                [w for o, w in zip(rows, weights, strict=True)
                 if o.observed and not o.traded]), 3),
            # The window these rows measured, not the book's nominal one. Each
            # observation now carries the window it was actually taken over -- a
            # trade closed in twenty minutes measures twenty -- and a summary
            # that announced the nominal 60 would be describing a book it does
            # not have. The dashboard prints this figure verbatim.
            horizon_minutes=round(statistics.median(
                [o.horizon_minutes for o in rows])),
            # And the spread behind that median, because a median is only a
            # description when the rows agree. See `horizons_comparable`.
            horizon_low_minutes=min(o.horizon_minutes for o in rows),
            horizon_high_minutes=max(o.horizon_minutes for o in rows),
        )

    def all(self) -> list[Precedent]:
        out = [self.lookup(c) for c in self.classes()]
        return sorted(
            [p for p in out if p is not None],
            key=lambda p: (-p.sample, p.event_class),
        )

    def summary(self) -> str:
        """What the book holds, and how much of it may do anything.

        Two counts rather than one. A trustworthy class can still only ever
        *refuse* a trade if its evidence is all rows the bot selected or its
        windows are not comparable, and reporting those together as "enough
        history to influence a decision" read as though the book were pulling
        in both directions when it was pulling in one.
        """
        classes = self.all()
        usable = [p for p in classes if p.trustworthy]
        raising = [p for p in usable if p.confidence_adjustment > 1.0]
        return (
            f"{len(self.observations)} observations across {len(classes)} classes; "
            f"{len(usable)} have enough history to influence a decision, "
            f"{len(raising)} of them enough to raise one"
        )
