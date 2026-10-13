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
    "DriveView",
    "NewsView",
    "NewsView2",
    "PanelView",
    "Subject",
    "YesNo",
    "parse_drive_view",
    "parse_news_view",
    "parse_news_view2",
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


class Subject(StrEnum):
    """Whom a story is about. Closed words, like every other field here."""

    TESLA = "tesla"
    THIRD_PARTY = "third_party"
    UNCLEAR = "unclear"
    REVIEW = "review"          # unparseable: never an answer


class YesNo(StrEnum):
    """A closed yes/no/unclear answer, for the Jev view's one question.

    Three answerable words and no sentinel: a view that could not be answered is
    a status (``MISSED``) in the view's own table, never a fourth word here, so a
    parser bug can never be read as a considered "unclear". There is no number
    in this module's schemas and none is added: the integer the Jev view stores
    lives with the view, not in a closed-word schema.
    """

    YES = "yes"
    NO = "no"
    UNCLEAR = "unclear"


REVIEW = Direction.REVIEW

_DIRECTIONS = {d.value: d for d in Direction}
_CONVICTIONS = {c.value: c for c in Conviction}
_SUBJECTS = {s.value: s for s in Subject}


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


@dataclass(frozen=True, slots=True)
class NewsView2:
    """A model's shadow read of one story: three closed words and nothing else.

    No rationale, no raw text, no event class, no number. A sentence from a model
    is a field in which it could write "buy the 400C", and a number is a price
    with a different label; the shadow records a word and grades it later against
    prices, so a word is all it asks for.
    """

    direction: Direction
    conviction: Conviction
    subject: Subject

    @property
    def needs_review(self) -> bool:
        return self.direction is Direction.REVIEW


@dataclass(frozen=True, slots=True)
class DriveView:
    """A model's blind read of the opening drive: which way, how sure. It is never
    told the drive's own side."""

    direction: Direction
    conviction: Conviction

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
    # `dissent` must be a JSON boolean. `bool(payload.get("dissent", False))` read
    # a missing field, null and 0 as "no dissent", and the string "false" as True:
    # a panel reply that said nothing about disagreement was tradeable.
    dissent = payload.get("dissent")
    if not isinstance(dissent, bool):
        return PanelView(direction=Direction.REVIEW, conviction=Conviction.NONE)
    return PanelView(
        direction=direction,
        conviction=_conviction(payload.get("conviction")),
        bull_case=str(payload.get("bull_case") or "")[:500],
        bear_case=str(payload.get("bear_case") or "")[:500],
        key_risk=str(payload.get("key_risk") or "")[:300],
        rationale=str(payload.get("rationale") or "")[:500],
        dissent=dissent,
    )


# ------------------------------------------------------------- strict views
# The shadow views accept only the words a model was asked for. `review` is the
# sentinel and `none` is "no conviction given", so neither is something a model
# can *answer*; a missing or odd field is REVIEW, never a default.
_ANSWERABLE_DIRECTIONS = (Direction.UP, Direction.DOWN, Direction.UNCLEAR)
_ANSWERABLE_CONVICTIONS = (Conviction.LOW, Conviction.MEDIUM, Conviction.HIGH)
_ANSWERABLE_SUBJECTS = (Subject.TESLA, Subject.THIRD_PARTY, Subject.UNCLEAR)


def _word(value: object, table: dict, allowed: tuple):
    """``value`` as one of ``allowed``, or ``None``. No normalisation beyond case:
    a full-width or zero-width look-alike is not the word it resembles."""
    if not isinstance(value, str):
        return None
    found = table.get(value.strip().lower())
    return found if found in allowed else None


def parse_news_view2(payload: dict | None) -> NewsView2:
    """Build a shadow news view, or REVIEW if any of its three words is missing or odd."""
    review = NewsView2(direction=Direction.REVIEW, conviction=Conviction.NONE,
                       subject=Subject.REVIEW)
    if not isinstance(payload, dict):
        return review
    direction = _word(payload.get("direction"), _DIRECTIONS, _ANSWERABLE_DIRECTIONS)
    conviction = _word(payload.get("conviction"), _CONVICTIONS, _ANSWERABLE_CONVICTIONS)
    subject = _word(payload.get("subject"), _SUBJECTS, _ANSWERABLE_SUBJECTS)
    if direction is None or conviction is None or subject is None:
        return review
    return NewsView2(direction=direction, conviction=conviction, subject=subject)


def parse_drive_view(payload: dict | None) -> DriveView:
    """Build a shadow drive view, or REVIEW if either word is missing or odd."""
    review = DriveView(direction=Direction.REVIEW, conviction=Conviction.NONE)
    if not isinstance(payload, dict):
        return review
    direction = _word(payload.get("direction"), _DIRECTIONS, _ANSWERABLE_DIRECTIONS)
    conviction = _word(payload.get("conviction"), _CONVICTIONS, _ANSWERABLE_CONVICTIONS)
    if direction is None or conviction is None:
        return review
    return DriveView(direction=direction, conviction=conviction)
