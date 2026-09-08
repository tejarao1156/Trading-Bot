"""Typed outputs a model is allowed to produce.

The boundary this file draws is the most important one in the system: a model
may express a **view**, and it may never express a **number that becomes a
trade**. There is deliberately no field here for a price, a quantity, a limit or
a position size. Those come from the chain, the repricer and the risk engine.

Every schema carries a ``REVIEW`` path. When a response cannot be parsed the
result is an explicit non-tradeable sentinel rather than a neutral default,
because a silent "hold" makes a parser bug indistinguishable from a considered
decision.
"""

from __future__ import annotations

from dataclasses import dataclass
from enum import StrEnum

__all__ = [
    "REVIEW",
    "Conviction",
    "Direction",
    "NewsView",
    "PanelView",
    "parse_news_view",
    "parse_panel_view",
]


class Direction(StrEnum):
    UP = "up"
    DOWN = "down"
    UNCLEAR = "unclear"
    REVIEW = "review"          # unparseable: never tradeable


class Conviction(StrEnum):
    LOW = "low"
    MEDIUM = "medium"
    HIGH = "high"
    NONE = "none"


REVIEW = Direction.REVIEW

_DIRECTIONS = {d.value: d for d in Direction}
_CONVICTIONS = {c.value: c for c in Conviction}


@dataclass(frozen=True, slots=True)
class NewsView:
    """A model's read of one news cluster."""

    direction: Direction
    conviction: Conviction
    event_class: str = ""
    rationale: str = ""
    raw: str = ""

    @property
    def is_tradeable(self) -> bool:
        """Only a parsed, directional, convicted view may inform a trade."""
        return (
            self.direction in (Direction.UP, Direction.DOWN)
            and self.conviction in (Conviction.MEDIUM, Conviction.HIGH)
        )

    @property
    def needs_review(self) -> bool:
        return self.direction is Direction.REVIEW


@dataclass(frozen=True, slots=True)
class PanelView:
    """The panel's collective read, after bull, bear and risk have spoken."""

    direction: Direction
    conviction: Conviction
    bull_case: str = ""
    bear_case: str = ""
    key_risk: str = ""
    rationale: str = ""
    dissent: bool = False

    @property
    def is_tradeable(self) -> bool:
        return (
            self.direction in (Direction.UP, Direction.DOWN)
            and self.conviction is Conviction.HIGH
            and not self.dissent
        )

    @property
    def needs_review(self) -> bool:
        return self.direction is Direction.REVIEW


def _direction(value: object) -> Direction:
    if not isinstance(value, str):
        return Direction.REVIEW
    return _DIRECTIONS.get(value.strip().lower(), Direction.REVIEW)


def _conviction(value: object) -> Conviction:
    if not isinstance(value, str):
        return Conviction.NONE
    return _CONVICTIONS.get(value.strip().lower(), Conviction.NONE)


def parse_news_view(payload: dict | None, raw: str = "") -> NewsView:
    """Build a view from a parsed response, or a REVIEW sentinel.

    A missing or malformed field yields REVIEW, never a default direction. A
    parse failure must be visible, not silently neutral.
    """
    if not payload:
        return NewsView(direction=Direction.REVIEW, conviction=Conviction.NONE, raw=raw)
    direction = _direction(payload.get("direction"))
    if direction is Direction.REVIEW:
        return NewsView(direction=Direction.REVIEW, conviction=Conviction.NONE, raw=raw)
    return NewsView(
        direction=direction,
        conviction=_conviction(payload.get("conviction")),
        event_class=str(payload.get("event_class") or "")[:64],
        rationale=str(payload.get("rationale") or "")[:500],
        raw=raw,
    )


def parse_panel_view(payload: dict | None, raw: str = "") -> PanelView:
    if not payload:
        return PanelView(direction=Direction.REVIEW, conviction=Conviction.NONE)
    direction = _direction(payload.get("direction"))
    if direction is Direction.REVIEW:
        return PanelView(direction=Direction.REVIEW, conviction=Conviction.NONE)
    return PanelView(
        direction=direction,
        conviction=_conviction(payload.get("conviction")),
        bull_case=str(payload.get("bull_case") or "")[:500],
        bear_case=str(payload.get("bear_case") or "")[:500],
        key_risk=str(payload.get("key_risk") or "")[:300],
        rationale=str(payload.get("rationale") or "")[:500],
        dissent=bool(payload.get("dissent", False)),
    )
