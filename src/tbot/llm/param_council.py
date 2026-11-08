"""The LLM council: concrete objections to a parameter-tuning nudge, never a verdict
that moves money.

``tbot.learning.parameter_tuner`` (a parallel build's module; not present in this
worktree at the time this file was written -- see the note below) proposes a
bounded nudge to one of a strategy's own pre-approved settings and writes it to
``strategy_parameter_proposal`` with ``status='proposed'``. Before any such nudge
is ever promoted, a small panel of free models is asked, independently, whether it
sees a concrete problem. This module is the question and the answer's shape; it
sends nothing and reads no database (:mod:`tbot.llm.shadow` sends, through the
sidecar's one gate; :mod:`tbot.llm.param_council_inputs` reads).

What this module refuses to be, mirroring CLAUDE.md section 3 and
:mod:`tbot.risk.jev_hook`:

* **No numeric field anywhere in a reply.** :class:`ParamCouncilAnswer` has a
  verdict, a category and a severity, each a closed enum, and a reason capped at
  :data:`REASON_MAX_CHARS`. There is nowhere in it to write a price, a size, a
  threshold value or a confidence number -- checkable by introspecting its fields,
  never by hand-reading the source (``tests/test_param_council_cannot_originate_a_value.py``).
* **A malformed or missing-field reply is REVIEW, never NO_OBJECTION.**
  :func:`parse_reply` defaults to REVIEW on anything it cannot read: a parser bug
  must never look like agreement.
* **The raw values never leave this process.** The prompt :func:`build_prompt`
  sends carries the strategy's name, the setting's name, the DIRECTION of the
  change and its SIZE as a percentage of the setting's own allowed range -- never
  the current or proposed float, and never an account figure. ``current_value``
  and ``proposed_value`` are echoed back only onto the LOCAL board
  (:mod:`tbot.llm.param_council_board`), for staleness matching, never onto the
  wire.

**The range mirror, and why it is not an import.** ``tests/
test_model_layer_import_boundary.py`` restricts every file in ``src/tbot/llm`` to
importing only ``tbot.market_calendar``, ``tbot.compute.timeto``,
``tbot.agents.schemas``, ``tbot.llm`` and the stdlib/``httpx`` -- never
``tbot.storage``, where ``tbot.storage.config_table.BOUNDS`` actually lives. So the
four keys this module currently knows a range for are mirrored here as plain
floats, exactly the pattern :mod:`tbot.llm.jev_inputs` already uses for the
ledger's column names and :mod:`tbot.risk.jev_hook` uses for ``NAMED_STRATEGY``: a
local, parity-tested copy, never a cross-boundary import. A key with no mirrored
range gets no percentage in the prompt (CLAUDE.md section 2: unknown is not zero),
never a guessed one.

**A worktree note, stated plainly rather than papered over.** As of this file's
writing, ``tbot.learning.parameter_tuner``, ``tbot.learning.tier_promotion``
(``TUNABLE_KEYS``, ``STRATEGY_TAGS``), the ``strategy_parameter_proposal`` table,
``tbot.compute.long_term`` and ``tbot.strategy_space`` do not exist anywhere in
this worktree -- confirmed by a repository-wide search, not assumed. They are a
parallel group's build, in a sibling worktree, landing by a separate merge. The
schema and the key names this module and :mod:`tbot.llm.param_council_inputs`
assume are the ones this task's own brief states; ``HIGHER_STAKES_STRATEGIES``'s
parity test and the bounds mirror's parity test both degrade to a documented
no-op (never a false pass) until that merge lands, and both re-check for real
once it has.
"""

from __future__ import annotations

import math
import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from enum import StrEnum
from types import MappingProxyType

__all__ = [
    "HIGHER_STAKES_STRATEGIES",
    "MAX_PROMPT_CHARS",
    "MIN_PANEL_ANSWERED",
    "REASON_MAX_CHARS",
    "TUNABLE_BOUNDS_MIRROR",
    "AggregateVerdict",
    "Category",
    "ParamCouncilAnswer",
    "Severity",
    "Verdict",
    "aggregate",
    "build_prompt",
    "direction_of",
    "objection_threshold_for",
    "parse_reply",
    "range_pct_of",
]

REASON_MAX_CHARS = 160
MAX_PROMPT_CHARS = 2000
MIN_PANEL_ANSWERED = 2
"""Fewer than this many models answering at all is INSUFFICIENT_PANEL, whatever
their verdicts: a panel of zero or one cannot be read as "no objection"."""

HIGHER_STAKES_STRATEGIES = frozenset({"long_term"})
"""The one strategy whose objection threshold is 1 rather than 2 (the task's own
instruction: the long-term strategy is the newest and the least evidenced of the
four -- CLAUDE.md section 4's LONG-TERM-FIRES-10 note makes the same point about
its daily fire cap). Pinned here as a local constant because this module may not
import ``tbot.learning.tier_promotion`` (the import boundary above); a parity test
holds it equal to ``tier_promotion.STRATEGY_TAGS``'s own naming of the same
strategy once that module exists in this worktree, and is a documented no-op
until then."""

TUNABLE_BOUNDS_MIRROR: Mapping[str, tuple[float, float]] = MappingProxyType({
    # Mirrored from tbot.storage.config_table.BOUNDS (confirmed 2026-11-08); see
    # the module docstring for why this is a mirror and not an import. A parity
    # test (tests/test_param_council_bounds_mirror.py) holds every key below
    # equal to the real BOUNDS and fails the build on drift.
    "macd_rsi_rsi_low": (10.0, 45.0),
    "macd_rsi_rsi_high": (55.0, 90.0),
    "macd_rsi_adx_flat": (5.0, 40.0),
    "opening_drive_move_threshold": (0.0005, 0.05),
    # strategy_space_bound_z, long_term_stop_fraction and
    # long_term_take_profit_fraction are deliberately absent: no part of this
    # worktree declares a bound for them today (tbot.compute.long_term and
    # tbot.strategy_space do not exist here yet). range_pct_of returns None for
    # any key not listed here, and the prompt says so rather than guessing.
})

_KEY_RE = re.compile(r"[a-z][a-z0-9_]{0,63}")


class Verdict(StrEnum):
    NO_OBJECTION = "NO_OBJECTION"
    OBJECTS = "OBJECTS"
    UNCLEAR = "UNCLEAR"
    REVIEW = "REVIEW"
    """Not a model's own verdict: a parse failure. Never produced by a model that
    answered cleanly, and never read as agreement."""


class Category(StrEnum):
    SAMPLE_TOO_THIN = "SAMPLE_TOO_THIN"
    OVERFIT_TO_RECENT_REGIME = "OVERFIT_TO_RECENT_REGIME"
    DIRECTION_QUESTIONABLE = "DIRECTION_QUESTIONABLE"
    CONFLICTS_WITH_RISK_PRINCIPLE = "CONFLICTS_WITH_RISK_PRINCIPLE"
    OTHER_CONCRETE_REASON = "OTHER_CONCRETE_REASON"
    NONE = "NONE"


class Severity(StrEnum):
    LOW = "LOW"
    MEDIUM = "MEDIUM"
    HIGH = "HIGH"
    NONE = "NONE"


class AggregateVerdict(StrEnum):
    """What the panel concluded about one proposal, never a value."""

    NO_OBJECTION = "NO_OBJECTION"
    OBJECTS = "OBJECTS"
    INSUFFICIENT_PANEL = "INSUFFICIENT_PANEL"


@dataclass(frozen=True, slots=True)
class ParamCouncilAnswer:
    """One model's answer to one proposal. **No numeric field anywhere.**

    Every attribute is a closed enum or capped text; there is nowhere here to
    write a price, a size, a threshold or a confidence number. Checked by
    introspecting :func:`dataclasses.fields` in
    ``tests/test_param_council_cannot_originate_a_value.py``, not by trusting this
    docstring.
    """

    verdict: Verdict
    category: Category
    severity: Severity
    reason: str = ""

    def __post_init__(self) -> None:
        if not isinstance(self.verdict, Verdict):
            raise TypeError("verdict must be a Verdict")
        if not isinstance(self.category, Category):
            raise TypeError("category must be a Category")
        if not isinstance(self.severity, Severity):
            raise TypeError("severity must be a Severity")
        if not isinstance(self.reason, str):
            raise TypeError("reason must be text")
        if len(self.reason) > REASON_MAX_CHARS:
            raise ValueError(f"reason is {len(self.reason)} characters; "
                             f"the limit is {REASON_MAX_CHARS}")


def _enum_or_none(enum_cls: type[StrEnum], value: object) -> StrEnum | None:
    if not isinstance(value, str):
        return None
    try:
        return enum_cls(value)
    except ValueError:
        return None


def parse_reply(payload: object) -> ParamCouncilAnswer:
    """A model's raw (already-JSON-decoded) reply as a :class:`ParamCouncilAnswer`.

    Anything that is not exactly the documented shape -- not a JSON object, a
    missing key, a value outside the closed vocabulary, a reason that is not text
    -- is :attr:`Verdict.REVIEW` with :attr:`Category.NONE` and
    :attr:`Severity.NONE`. Never a silent default to NO_OBJECTION: a parser bug
    must never look like agreement.
    """
    if not isinstance(payload, Mapping):
        return ParamCouncilAnswer(Verdict.REVIEW, Category.NONE, Severity.NONE,
                                  reason="reply was not a JSON object")
    verdict = _enum_or_none(Verdict, payload.get("verdict"))
    category = _enum_or_none(Category, payload.get("category"))
    severity = _enum_or_none(Severity, payload.get("severity"))
    raw_reason = payload.get("reason")
    reason = raw_reason[:REASON_MAX_CHARS] if isinstance(raw_reason, str) else ""
    # A model may not answer with REVIEW itself -- that word is this module's own
    # marker for "could not be read", not a verdict a panellist may claim.
    if verdict is None or verdict is Verdict.REVIEW or category is None or severity is None:
        return ParamCouncilAnswer(Verdict.REVIEW, Category.NONE, Severity.NONE,
                                  reason=reason or "missing or unrecognised field")
    return ParamCouncilAnswer(verdict, category, severity, reason)


def range_pct_of(key: str, current_value: float, proposed_value: float) -> int | None:
    """The size of the proposed change as a whole percentage of ``key``'s own
    mirrored range, or ``None`` when that range is not mirrored here.

    Pure arithmetic on plain floats; never sent anywhere itself (the caller sends
    only this percentage, in :func:`build_prompt`, never the floats it was
    computed from).
    """
    bounds = TUNABLE_BOUNDS_MIRROR.get(key)
    if bounds is None:
        return None
    lo, hi = bounds
    span = hi - lo
    if span <= 0:
        return None
    for value in (current_value, proposed_value):
        if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value):
            return None
    pct = abs(float(proposed_value) - float(current_value)) / span * 100.0
    return max(0, min(999, round(pct)))


def direction_of(current_value: float, proposed_value: float) -> str:
    """``"up"``, ``"down"`` or ``"unchanged"``. Never the floats themselves."""
    if proposed_value > current_value:
        return "up"
    if proposed_value < current_value:
        return "down"
    return "unchanged"


def objection_threshold_for(strategy: str) -> int:
    """How many OBJECTS verdicts (of those that answered) it takes to refuse a
    proposal: 1 for :data:`HIGHER_STAKES_STRATEGIES`, 2 otherwise."""
    return 1 if strategy in HIGHER_STAKES_STRATEGIES else 2


def build_prompt(strategy: str, key: str, current_value: float, proposed_value: float
                 ) -> str | None:
    """The redacted prompt sent to each panel model, or ``None`` when ``strategy``
    or ``key`` is not a plain lowercase identifier, or either value is not a
    finite number -- a defect in the caller, never forwarded.

    Carries the strategy's name, the setting's name, the direction of the change
    and its size as a percentage of the setting's own allowed range (or "an
    unknown share" when that range is not mirrored). Never the raw values, never
    an account figure, never a price or a contract: there is nothing in this text
    for a model to read as account state.
    """
    if (not isinstance(strategy, str) or not _KEY_RE.fullmatch(strategy)
            or not isinstance(key, str) or not _KEY_RE.fullmatch(key)):
        return None
    for value in (current_value, proposed_value):
        if (isinstance(value, bool) or not isinstance(value, (int, float))
                or not math.isfinite(value)):
            return None
    direction = direction_of(current_value, proposed_value)
    pct = range_pct_of(key, current_value, proposed_value)
    size_text = (f"about {pct}% of its allowed range" if pct is not None
                else "an unknown share of its allowed range (not mirrored here)")
    prompt = (
        "A nightly parameter tuner for a paper-trading options bot proposes a "
        "small, bounded nudge to one setting of one strategy. It has not been "
        "applied; you are one of a panel asked independently for concrete "
        "objections before it ever could be.\n"
        f"Strategy: {strategy}\n"
        f"Setting: {key}\n"
        f"Direction of the proposed change: {direction}\n"
        f"Size of the proposed change: {size_text}\n"
        "No dollar amount, account size, price or contract is involved in this "
        "question, and none should appear in your answer.\n"
        "Reply with exactly one JSON object and nothing else, with exactly these "
        "keys:\n"
        '"verdict": one of NO_OBJECTION, OBJECTS, UNCLEAR\n'
        '"category": one of SAMPLE_TOO_THIN, OVERFIT_TO_RECENT_REGIME, '
        "DIRECTION_QUESTIONABLE, CONFLICTS_WITH_RISK_PRINCIPLE, "
        "OTHER_CONCRETE_REASON, NONE\n"
        '"severity": one of LOW, MEDIUM, HIGH, NONE\n'
        '"reason": a plain string, at most 160 characters\n'
        "Use category NONE and severity NONE only together with verdict "
        "NO_OBJECTION. Give one concrete, falsifiable objection, or say "
        "NO_OBJECTION; do not restate this question.")
    return prompt[:MAX_PROMPT_CHARS]


def aggregate(strategy: str, all_answers: Sequence[tuple[str, ParamCouncilAnswer]]
             ) -> AggregateVerdict:
    """The panel's verdict for one proposal.

    ``all_answers`` is every model that ANSWERED (received a reply at all,
    however it parsed) -- never the count asked. Fewer than
    :data:`MIN_PANEL_ANSWERED` is :attr:`AggregateVerdict.INSUFFICIENT_PANEL`,
    whatever those answers said: a panel that small is never read as "no
    objection". Otherwise OBJECTS requires at least
    :func:`objection_threshold_for` answers of verdict OBJECTS with a concrete
    (non-NONE) category; a REVIEW or UNCLEAR answer never counts as an
    objection, and never counts as agreement either.
    """
    if len(all_answers) < MIN_PANEL_ANSWERED:
        return AggregateVerdict.INSUFFICIENT_PANEL
    threshold = objection_threshold_for(strategy)
    objections = sum(
        1 for _, answer in all_answers
        if answer.verdict is Verdict.OBJECTS and answer.category is not Category.NONE)
    return AggregateVerdict.OBJECTS if objections >= threshold else AggregateVerdict.NO_OBJECTION
