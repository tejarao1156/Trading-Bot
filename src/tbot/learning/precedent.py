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

__all__ = ["MIN_PRECEDENT", "MoveObservation", "Precedent", "PrecedentBook"]

# Below this, a precedent is shown but never acted on.
MIN_PRECEDENT = 8
# Below this, it is not even allowed to raise confidence.
TRUST_PRECEDENT = 30


@dataclass(frozen=True, slots=True)
class MoveObservation:
    """One past instance: news of a class, and what the stock did after."""

    at: dt.datetime
    event_class: str
    move: float                    # fractional return over the horizon
    horizon_minutes: int
    observed: bool = True          # False for a labelled historical prior
    note: str = ""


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

    @property
    def sufficient(self) -> bool:
        """Whether there is enough to say anything at all."""
        return self.sample >= MIN_PRECEDENT

    @property
    def trustworthy(self) -> bool:
        """Whether this may adjust a confidence score.

        Deliberately stricter than :attr:`sufficient`. Showing a thin precedent
        informs the operator; acting on one loses money.
        """
        return self.observed_sample >= TRUST_PRECEDENT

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
        moves = [o.move for o in rows]
        return Precedent(
            event_class=event_class,
            sample=len(rows),
            observed_sample=sum(1 for o in rows if o.observed),
            median_move=round(statistics.median(moves), 5),
            mean_move=round(statistics.fmean(moves), 5),
            up_rate=round(sum(1 for m in moves if m > 0) / len(moves), 3),
            dispersion=round(statistics.pstdev(moves), 5) if len(moves) > 1 else 0.0,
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
