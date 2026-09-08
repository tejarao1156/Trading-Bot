"""What the confidence rate means, and what it tells you to buy.

A number between 0 and 1 is useless unless it says what to do. This module turns
the news confidence score into a **stated recommendation** and, separately,
reports how much the underlying data can be trusted.

The two are deliberately kept apart:

* **Confidence** answers "how sure are we of the direction?" It comes from the
  news: who reported it, how many independent outlets agree, how fresh it is.
* **Data accuracy** answers "how sure are we of the numbers?" It comes from the
  feeds: how stale the chain is, whether independent sources agree on open
  interest and volume, how much of the book carries usable greeks.

A high confidence on bad data is not a trade. Both must clear their thresholds,
and the recommendation says which one is holding it back.
"""

from __future__ import annotations

import datetime as dt
from dataclasses import dataclass, field
from enum import StrEnum

from tbot.data.chain import ChainSnapshot, OptionQuote
from tbot.data.events import Timing

__all__ = [
    "BANDS",
    "Action",
    "Band",
    "ConfidenceReading",
    "DataAccuracy",
    "assess_data",
    "band_for",
    "explain",
    "recommend_contract",
]


class Band(StrEnum):
    NONE = "none"           # below 0.40
    WATCH = "watch"         # 0.40 - 0.60
    LEAN = "lean"           # 0.60 - 0.75
    ACT = "act"             # 0.75 - 0.90
    STRONG = "strong"       # 0.90 and above


class Action(StrEnum):
    IGNORE = "ignore"
    WATCH = "watch"
    SMALL = "small"         # half size, tighter delta
    NORMAL = "normal"
    BLOCKED = "blocked"     # something else is stopping it


@dataclass(frozen=True, slots=True)
class BandSpec:
    band: Band
    floor: float
    action: Action
    size_multiplier: float
    delta_min: float
    delta_max: float
    meaning: str


# The thresholds are conventions, chosen so the language is consistent, not
# discoveries. What makes them meaningful is that each carries a stated action.
BANDS: list[BandSpec] = [
    BandSpec(Band.STRONG, 0.90, Action.NORMAL, 1.00, 0.45, 0.65,
             "A tier-one source, corroborated and fresh. Act at full size."),
    BandSpec(Band.ACT, 0.75, Action.NORMAL, 1.00, 0.40, 0.60,
             "Multiple independent outlets agree and the news is recent. Act."),
    BandSpec(Band.LEAN, 0.60, Action.SMALL, 0.50, 0.40, 0.55,
             "Enough to lean on at half size. One more source would settle it."),
    BandSpec(Band.WATCH, 0.40, Action.WATCH, 0.0, 0.0, 0.0,
             "Real but thin. Watch for corroboration; do not trade it."),
    BandSpec(Band.NONE, 0.0, Action.IGNORE, 0.0, 0.0, 0.0,
             "Not enough to act on. Usually a single low-reliability source."),
]


def band_for(confidence: float) -> BandSpec:
    for spec in BANDS:
        if confidence >= spec.floor:
            return spec
    return BANDS[-1]


@dataclass(frozen=True, slots=True)
class DataAccuracy:
    """How much the numbers behind a decision can be trusted."""

    score: float                     # 0 to 1
    staleness_s: float
    greek_coverage: float            # share of the book with usable greeks
    quotable_share: float            # share with a two-sided market
    sources_agreeing: int = 1
    cross_source_error: float | None = None    # relative disagreement, if measured
    notes: list[str] = field(default_factory=list)

    @property
    def is_tradeable(self) -> bool:
        return self.score >= 0.60

    @property
    def label(self) -> str:
        if self.score >= 0.85:
            return "good"
        if self.score >= 0.60:
            return "usable"
        return "poor"


def assess_data(snap: ChainSnapshot, *, max_staleness_s: float = 1200.0,
                cross_source_error: float | None = None,
                sources_agreeing: int = 1) -> DataAccuracy:
    """Score the quality of one chain snapshot.

    Four things degrade it, each measured rather than assumed: age, how much of
    the book has usable greeks, how much has a two-sided market, and whether an
    independent source agrees.
    """
    notes: list[str] = []
    total = max(len(snap.quotes), 1)
    quotable = len(snap.quotable()) / total
    greeks = len(snap.usable_for_gex()) / total

    freshness = max(0.0, 1.0 - snap.data_age_s / max(max_staleness_s, 1.0))
    if snap.data_age_s > max_staleness_s:
        notes.append(f"snapshot is {snap.data_age_s / 60:.0f} minutes old")
    if greeks < 0.5:
        notes.append(f"only {greeks:.0%} of the book has usable greeks")
    if quotable < 0.7:
        notes.append(f"only {quotable:.0%} has a two-sided quote")

    agreement = 1.0
    if cross_source_error is not None:
        agreement = max(0.0, 1.0 - cross_source_error / 0.10)   # 10% error -> zero
        if cross_source_error > 0.05:
            notes.append(
                f"independent sources disagree by {cross_source_error:.0%}"
            )
    elif sources_agreeing < 2:
        notes.append("only one source; no cross-check available")
        agreement = 0.85

    score = 0.35 * freshness + 0.25 * greeks + 0.20 * quotable + 0.20 * agreement
    return DataAccuracy(
        score=round(min(max(score, 0.0), 1.0), 3),
        staleness_s=snap.data_age_s,
        greek_coverage=round(greeks, 3),
        quotable_share=round(quotable, 3),
        sources_agreeing=sources_agreeing,
        cross_source_error=cross_source_error,
        notes=notes,
    )


@dataclass(frozen=True, slots=True)
class ConfidenceReading:
    """The full answer: how sure, why, and what to do about it."""

    confidence: float
    band: Band
    action: Action
    direction: str
    timing: Timing
    size_multiplier: float
    meaning: str
    reasons: list[str] = field(default_factory=list)
    blockers: list[str] = field(default_factory=list)
    data: DataAccuracy | None = None
    suggestion: dict | None = None

    @property
    def is_actionable(self) -> bool:
        return self.action in (Action.SMALL, Action.NORMAL) and not self.blockers


def explain(
    confidence: float,
    *,
    direction: str,
    timing: Timing,
    components: dict[str, float] | None = None,
    sources: list[str] | None = None,
    data: DataAccuracy | None = None,
    in_event_window: str | None = None,
) -> ConfidenceReading:
    """Turn a score into a stated recommendation, with its reasoning visible."""
    spec = band_for(confidence)
    reasons: list[str] = []
    blockers: list[str] = []

    if components:
        r, c, d = components.get("R"), components.get("C"), components.get("D")
        if r is not None:
            reasons.append(f"best source reliability {r:.2f}")
        if c is not None:
            reasons.append(
                f"corroboration {c:.2f}"
                + (f" across {len(sources)} independent sources" if sources else "")
            )
        if d is not None:
            reasons.append(f"recency {d:.2f}")

    action = spec.action
    size = spec.size_multiplier

    # Scheduled news is already priced. Acting into it means paying a premium
    # that collapses whatever happens.
    if timing is Timing.SCHEDULED and action in (Action.SMALL, Action.NORMAL):
        blockers.append(
            "scheduled event: the market has already priced the uncertainty"
        )
        action, size = Action.WATCH, 0.0
    if in_event_window:
        blockers.append(f"inside the blackout window for {in_event_window}")
        action, size = Action.BLOCKED, 0.0
    if data is not None and not data.is_tradeable:
        blockers.append(f"data accuracy {data.score:.2f} is too low to price a trade")
        action, size = Action.BLOCKED, 0.0
    if direction not in ("up", "down"):
        blockers.append("no clear direction")
        action, size = Action.WATCH, 0.0

    return ConfidenceReading(
        confidence=round(confidence, 3),
        band=spec.band,
        action=action,
        direction=direction,
        timing=timing,
        size_multiplier=size,
        meaning=spec.meaning,
        reasons=reasons,
        blockers=blockers,
        data=data,
    )


def recommend_contract(
    reading: ConfidenceReading,
    snap: ChainSnapshot,
    *,
    asof: dt.date,
    capital: float,
    max_position_fraction: float = 0.25,
    min_open_interest: int = 200,
    max_spread_fraction: float = 0.05,
    dte_min: int = 2,
    dte_max: int = 21,
) -> OptionQuote | None:
    """The single contract this reading implies buying, or ``None``.

    This is the concrete answer to "what does the confidence rate tell me to
    buy". The band sets the delta range, because a stronger signal justifies a
    more expensive, more responsive contract; a weaker one takes less delta and
    less money.

    ``None`` is a normal and frequent answer.
    """
    if not reading.is_actionable:
        return None
    spec = band_for(reading.confidence)
    right = "C" if reading.direction == "up" else "P"
    budget = capital * max_position_fraction * reading.size_multiplier

    candidates = [
        q for q in snap.quotable()
        if q.right == right
        and q.is_standard
        and q.open_interest >= min_open_interest
        and (q.spread_fraction or 1.0) <= max_spread_fraction
        and spec.delta_min <= abs(q.delta) <= spec.delta_max
        and dte_min <= (q.expiry - asof).days <= dte_max
        and q.ask * 100 <= budget
    ]
    if not candidates:
        return None
    # Cheapest friction wins: at this account size the bid-ask decides more
    # outcomes than the direction does.
    return min(candidates, key=lambda q: q.round_trip_friction() or float("inf"))
