"""Grade a Jev view against the recorded price, in code, and never from story time.

A view is a word about the next hour. Whether it was right is a fact about prices,
and this module is the only place that fact is computed. It is pure: it takes the
answered view, the recorded price points and the session, and it returns a grade or
"not yet". It imports no client, no gate, no sqlite and no network, so replaying a
ledger can never call a model (CLAUDE.md section 6: replay is pure).

The rules, each from a mistake paid for elsewhere in this repository:

* **Entry is the first FRESH price at or after the anchor, never the story's own
  time.** Every view is anchored no earlier than 09:31 ET: the open's first print is
  the earliest price a view could have been acted on, and the headline's timestamp
  says nothing about when anything could be bought. A session view asked after
  09:31 is anchored at the instant the answer arrived and the entry is strictly
  AFTER it: a view is never filled on the bar it was asked about.
* **Fresh means measured and young.** A row whose age was assumed, whose age is
  over 60 seconds, or that carries no spot is not a price. Unknown is not fresh.
* **One source.** Every point is the bot's own chain spot (``webull_chain``); the
  caller never mixes another source into the list.
* **A window is graded only after it closes.** A grade needs a fresh point at or
  after the exit instant; until then the answer is ``PENDING`` (a lucky first
  minute is not a finding).
* **A window that would cross the flatten is not scored.** The bot is flat 30
  minutes before the close, so a hold that reaches past it is not what the view was
  asked about: it is UNRESOLVED / CROSSES_FLATTEN, counted and never dropped.
* **A zero move is neither right nor wrong.** |return| of 1e-9 or less is FLAT: not
  scored for the word and not for its mirror.
* **``unclear`` and anything unanswered are not scored.** An abstention is not a
  call, and a missed view is not a wrong one.
* **Instants are instants.** Every timestamp is timezone-aware and compared as an
  instant, never as text; a naive one is UNRESOLVED / NAIVE_TIMESTAMP.

WRITER / CYCLE: nothing writes here; :mod:`tbot.llm.shadow` calls :func:`grade` for
every answered, ungraded view on each pass and stores the result through
:mod:`tbot.llm.jev_store` (written once).
READER / VISIBLE: the stored grade is read by ``JevStore.record`` and shown on the
dashboard's model readout as ``insufficient (n of 30)`` until it is a finding.
RESTART: a pure function of disk; a restart regrades nothing and re-asks nothing.
"""

from __future__ import annotations

import datetime as dt
from collections.abc import Sequence
from dataclasses import dataclass
from enum import StrEnum

from tbot.agents.schemas import YesNo
from tbot.llm.hours import Phase
from tbot.market_calendar import Session

__all__ = [
    "ENTRY_TOLERANCE_S",
    "EXIT_TOLERANCE_S",
    "FLATTEN_BEFORE_CLOSE_MIN",
    "FLAT_EPSILON",
    "FRESH_MAX_AGE_S",
    "HORIZON_MIN",
    "Grade",
    "GradeState",
    "SpotPoint",
    "anchor_for",
    "grade",
    "is_fresh",
]

FRESH_MAX_AGE_S = 60
"""A price older than this at the moment it was recorded is not a price."""

ENTRY_TOLERANCE_S = 180
EXIT_TOLERANCE_S = 180
HORIZON_MIN = 60
FLATTEN_BEFORE_CLOSE_MIN = 30
"""The close_before_end (20) plus the pre-release extra (10) of the exit rules. A
parity test imports ``ExitRules`` and compares: this module may not."""

FLAT_EPSILON = 1e-9


class GradeState(StrEnum):
    PENDING = "PENDING"
    GRADED = "GRADED"


@dataclass(frozen=True, slots=True)
class SpotPoint:
    """One recorded spot reading of the bot's own chain feed."""

    at: dt.datetime
    spot: float | None
    data_age_s: float | None
    age_is_measured: bool | None


@dataclass(frozen=True, slots=True)
class Grade:
    state: GradeState
    outcome: str = ""
    """``UP``, ``DOWN``, ``FLAT`` or ``UNRESOLVED``; empty while pending."""
    reason: str = ""
    entry_at: dt.datetime | None = None
    entry_spot: float | None = None
    exit_at: dt.datetime | None = None
    exit_spot: float | None = None
    ret_bp: float | None = None
    scored: int | None = None
    """1 right, 0 wrong, ``None`` when not scored (unclear, flat, unresolved)."""


def _aware(ts: object) -> bool:
    return isinstance(ts, dt.datetime) and ts.tzinfo is not None


def is_fresh(point: SpotPoint) -> bool:
    """Measured, young and priced. Anything unknown is not fresh."""
    if not _aware(point.at) or point.spot is None:
        return False
    if not point.spot > 0 or point.spot != point.spot:
        return False
    if point.age_is_measured is not True:
        return False
    return point.data_age_s is not None and 0 <= point.data_age_s <= FRESH_MAX_AGE_S


def anchor_for(phase: Phase, answered_at: dt.datetime, session: Session) -> dt.datetime:
    """The earliest instant the entry may be struck at.

    Never before 09:31 ET (the first minute after the open): the opening print is
    not an entry for any view. A pre-open view is anchored there, at or after. A
    session view asked after 09:31 is anchored at the instant the answer arrived
    and the caller takes the first price STRICTLY after it.
    """
    floor = session.open + dt.timedelta(minutes=1)
    if phase is Phase.PREOPEN or answered_at < floor:
        return floor
    return answered_at


def _unresolved(reason: str, **kw) -> Grade:
    return Grade(GradeState.GRADED, "UNRESOLVED", reason, **kw)


def grade(*, word: YesNo, phase: Phase, answered_at: dt.datetime,
          points: Sequence[SpotPoint], session: Session | None,
          now: dt.datetime) -> Grade:
    """The grade of one answered view, or ``PENDING`` when its window is still open.

    ``points`` are the recorded readings of ONE source; the caller passes only that
    source's. ``now`` is the wall clock (aware): a window that has not closed is
    pending, and a window whose market date is over with no later price is
    UNRESOLVED / NO_LATER_DATA rather than pending forever.
    """
    if not (_aware(answered_at) and _aware(now)):
        return _unresolved("NAIVE_TIMESTAMP")
    if session is None:
        return _unresolved("NO_SESSION")
    anchor = anchor_for(phase, answered_at, session)
    fresh = sorted((p for p in points if is_fresh(p)), key=lambda p: p.at)
    if anchor > answered_at:           # held back to the 09:31 floor: at or after it
        entries = [p for p in fresh if p.at >= anchor]
    else:                              # asked after the floor: strictly after the answer
        entries = [p for p in fresh if p.at > anchor]
    session_over = now >= session.close
    if not entries:
        if session_over:
            return _unresolved("NO_LATER_DATA")
        return Grade(GradeState.PENDING)
    entry = entries[0]
    if (entry.at - anchor).total_seconds() > ENTRY_TOLERANCE_S:
        return _unresolved("ENTRY_GAP", entry_at=entry.at, entry_spot=entry.spot)

    flatten = session.close - dt.timedelta(minutes=FLATTEN_BEFORE_CLOSE_MIN)
    exit_instant = entry.at + dt.timedelta(minutes=HORIZON_MIN)
    if exit_instant > flatten:
        return _unresolved("CROSSES_FLATTEN", entry_at=entry.at, entry_spot=entry.spot)

    later = [p for p in fresh if p.at >= exit_instant]
    if not later:
        if session_over:
            return _unresolved("NO_LATER_DATA", entry_at=entry.at, entry_spot=entry.spot)
        return Grade(GradeState.PENDING)
    window = [p for p in fresh
              if exit_instant - dt.timedelta(seconds=EXIT_TOLERANCE_S) <= p.at <= exit_instant]
    if not window:
        return _unresolved("EXIT_GAP", entry_at=entry.at, entry_spot=entry.spot)
    exit_point = window[-1]

    ret = exit_point.spot / entry.spot - 1.0
    ret_bp = ret * 10_000.0
    if abs(ret) <= FLAT_EPSILON:
        outcome, scored = "FLAT", None
    elif ret > 0:
        outcome = "UP"
        scored = {YesNo.YES: 1, YesNo.NO: 0}.get(word)
    else:
        outcome = "DOWN"
        scored = {YesNo.NO: 1, YesNo.YES: 0}.get(word)
    return Grade(GradeState.GRADED, outcome, "", entry.at, entry.spot, exit_point.at,
                 exit_point.spot, ret_bp, scored)

