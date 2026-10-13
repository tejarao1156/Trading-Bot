"""A parsed reply as one stored view: a word and an integer, or MISSED. Never a default.

This is the one place outside ``decision.py`` that names the model's own numbers
(``claimed_*``), and the only thing it does with one is turn the model's stated
confidence into the integer the view records. That integer is shown and graded and
is never read by anything that acts: the refusal rule (``tbot.risk.jev_hook``)
decides on the WORD alone (CLAUDE.md section 3: no number a model emits is a
measurement). ``tests/test_llm_decision_client.py`` pins that ``claimed_*`` appears
only in ``decision.py`` and in modules named ``shadow*``, which is why this module
is named as it is.

* **MISSED is not a word.** :func:`outcome_of` returns ``answer=None`` with a reason
  for every reply that is not a whole valid answer: an HTTP error, a choice outside
  the options, a missing or out-of-range confidence, a refusal at the gate. There is
  no branch that turns "could not read it" into ``yes``, ``no`` or ``unclear``
  (``test_a_jev_parse_failure_defaulted_to_yes``).
* **Two fields.** :class:`JevAnswer` is a word in {yes, no, unclear} and an integer
  0..100, validated at construction; it has no field for a price, a size, a limit
  or a contract, and ``tests/test_jev_view.py`` applies ``tradeable_field_names``.
* **A refusal is not always the subject's fault.** A breaker that is open, a busy
  file, a lost lock, the kill file: the view is not burned (``transient``); the
  caller withdraws the pending row and asks on a later pass. A closed window, a
  cap, a pause, a missing plan finalise the view MISSED with the reason.

WRITER / CYCLE: nothing is stored here; :mod:`tbot.llm.shadow` calls
:func:`outcome_of` once per request it sent, in the sidecar process.
READER / VISIBLE: the :class:`Outcome` is written to ``jev_view`` by
:class:`tbot.llm.jev_store.JevStore` and from there to the board file.
RESTART: stateless.
"""

from __future__ import annotations

from dataclasses import dataclass
from enum import StrEnum

from tbot.agents.schemas import YesNo
from tbot.llm.decision import DecisionReply, DecisionStatus
from tbot.llm.gate import Refusal
from tbot.llm.jev_view import QUESTION_KEY

__all__ = [
    "TRANSIENT_REFUSALS",
    "JevAnswer",
    "Outcome",
    "ViewStatus",
    "outcome_of",
]


class ViewStatus(StrEnum):
    PENDING = "PENDING"
    ANSWERED = "ANSWERED"
    MISSED = "MISSED"


TRANSIENT_REFUSALS = frozenset({
    Refusal.BREAKER_OPEN, Refusal.LEDGER_BUSY, Refusal.LEDGER_UNAVAILABLE,
    Refusal.NOT_OWNER, Refusal.KILL_FILE})
"""Refusals that say nothing about THIS subject and may clear within the day. A view
is not burned on one of them: its pending row is withdrawn and the next pass asks
again. Every other refusal (the window, a cap, a pause, the plan) finalises the view
MISSED with the reason, because asking a stale story late is the mistake."""


@dataclass(frozen=True, slots=True)
class JevAnswer:
    """Exactly two fields: a word and an integer 0..100. Nothing a trade could use."""

    word: YesNo
    confidence: int

    def __post_init__(self) -> None:
        if not isinstance(self.word, YesNo):
            raise ValueError("word must be a YesNo")
        if (isinstance(self.confidence, bool) or not isinstance(self.confidence, int)
                or not 0 <= self.confidence <= 100):
            raise ValueError(f"confidence must be an integer 0..100, got {self.confidence!r}")


@dataclass(frozen=True, slots=True)
class Outcome:
    """What one ask came to: an answer, or MISSED with a reason, never a default."""

    status: ViewStatus
    answer: JevAnswer | None = None
    reason: str = ""
    transient: bool = False
    served_model: str | None = None
    latency_ms: int | None = None


def _percent(value: object) -> int | None:
    """The model's stated confidence (0..1) as a whole number 0..100, or ``None``.

    ``None`` for an absent, boolean, string, non-finite or out-of-range value:
    unknown is never zero, and ``"0.8"`` is not 0.8.
    """
    if value is None or isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    number = float(value)
    if number != number or number in (float("inf"), float("-inf")) or not 0.0 <= number <= 1.0:
        return None
    return round(number * 100)


def outcome_of(reply: DecisionReply) -> Outcome:
    """A reply as an outcome. Anything that is not a whole valid answer is MISSED."""
    served, latency = reply.served_model, reply.latency_ms
    if reply.status is DecisionStatus.REFUSED:
        refusal = reply.refusal
        label = refusal.value if refusal is not None else (reply.detail or "REFUSED")[:60]
        return Outcome(ViewStatus.MISSED, None, f"NOT_SENT:{label}",
                       transient=refusal in TRANSIENT_REFUSALS, latency_ms=latency)
    if reply.status is DecisionStatus.REVIEW or not reply.is_answer:
        reason = reply.review.value if reply.review is not None else "REVIEW"
        return Outcome(ViewStatus.MISSED, None, reason, served_model=served,
                       latency_ms=latency)
    answer = reply.answers.get(QUESTION_KEY)
    if answer is None or answer.choice is None:
        return Outcome(ViewStatus.MISSED, None, "MISSING_ANSWER", served_model=served,
                       latency_ms=latency)
    try:
        word = YesNo(answer.choice)
    except ValueError:
        return Outcome(ViewStatus.MISSED, None, "CHOICE_OUTSIDE_OPTIONS",
                       served_model=served, latency_ms=latency)
    percent = _percent(answer.claimed_confidence)
    if percent is None:
        return Outcome(ViewStatus.MISSED, None, "BAD_CONFIDENCE", served_model=served,
                       latency_ms=latency)
    return Outcome(ViewStatus.ANSWERED, JevAnswer(word, percent), "",
                   served_model=served, latency_ms=latency)
