"""The LLM council: concrete objections to a parameter-tuning nudge, never a verdict
that moves money.

``tbot.learning.parameter_tuner`` proposes a bounded nudge to one of a strategy's
own pre-approved settings and writes it to ``strategy_parameter_proposal`` with
``status='proposed'``. Before any such nudge is ever promoted, a small panel of
free models is asked, independently, whether it sees a concrete problem -- and,
since 8 Nov 2026 (the five-question build), four more purely informational
checks: how strong the evidence looks, whether it looks tied to one unusual
stretch, whether it could conflict with one of the strategy's own other active
limits, and whether the SIZE of the change looks proportionate to the evidence.
This module is the question and the answer's shape; it sends nothing and reads
no database (:mod:`tbot.llm.shadow` sends, through the sidecar's one gate;
:mod:`tbot.llm.param_council_inputs` reads).

**Five questions, one call, one verdict.** Every panel model is asked all five
questions in the SAME JSON reply, inside the ONE call
:mod:`tbot.llm.shadow`'s ``_post_council`` makes per model per proposal --
never a second round trip to get the other four. Only the first question's
``verdict``/``category`` feeds :func:`aggregate`'s :class:`AggregateVerdict`;
the other four (:attr:`ParamCouncilAnswer.evidence`, ``.overfit``,
``.conflict``, ``.magnitude``) are recorded on the board for a human to read
and are never read by :func:`aggregate`, never gate anything, and never reach
the trading path -- ``tests/test_param_council_aggregate.py`` proves the first
half of that claim by construction (the function's own body never names any
of the four) and ``tests/test_model_proposed_books_cannot_reach_the_live_desk.py``'s
sibling for this module proves the second.

What this module refuses to be, mirroring CLAUDE.md section 3 and
:mod:`tbot.risk.jev_hook`:

* **No numeric field anywhere in a reply.** :class:`ParamCouncilAnswer` and its
  four sub-answers (:class:`EvidenceAnswer`, :class:`OverfitAnswer`,
  :class:`ConflictAnswer`, :class:`MagnitudeAnswer`) hold only a closed enum, a
  :class:`Confidence` enum, and a reason capped at :data:`REASON_MAX_CHARS` --
  there is nowhere in any of them to write a price, a size, a threshold value or
  a confidence NUMBER (``Confidence`` is itself a closed three-way enum, LOW /
  MEDIUM / HIGH, never a float). Checkable by introspecting every dataclass's
  fields, never by hand-reading the source
  (``tests/test_param_council_cannot_originate_a_value.py``).
* **A malformed or missing-field reply is REVIEW, never NO_OBJECTION,** for the
  first question. :func:`parse_reply` defaults to REVIEW on anything it cannot
  read there: a parser bug must never look like agreement. The four
  informational questions have no equivalent REVIEW marker of their own --
  deliberately, because unlike the first question they never drive a verdict,
  so a model's own genuine "I can't tell" and this module's own "that field
  could not be read" are both honestly the same word, UNCLEAR, for each of
  them; the free-text ``reason`` still distinguishes the two for a human
  reading the board (a parse failure's reason always says so in words).
* **The setting's own current/proposed VALUE never leaves this process.** The
  prompt :func:`build_prompt` sends carries the strategy's name, the setting's
  name, the DIRECTION of the change, its SIZE as a percentage of the setting's
  own allowed range, an evidence-span hint (plain counts), and a short, fixed
  list of the strategy's OTHER active setting NAMES (never their values) --
  never the current or proposed float for THIS setting. ``current_value`` and
  ``proposed_value`` are echoed back only onto the LOCAL board
  (:mod:`tbot.llm.param_council_board`), for staleness matching, never onto
  the wire.
* **RUN-COUNCIL-NOW override (15 Nov 2026): real trade/market numbers, by
  explicit operator instruction, superseding this module's EARLIER, now-stale
  claim that no dollar amount or contract is ever involved.** Real per-strategy
  trade history (including P&L and options Greeks) and TSLA's real day
  performance are now part of the prompt, pre-formatted text the caller builds
  (never a database object this module imports). The one redaction nuance kept
  even under this override: an OCC symbol is always decomposed
  (:func:`decompose_occ`), never sent whole -- "a contract identifier is not
  information the panel's discussion needs," the same choice
  :mod:`tbot.llm.daily_review_discussion`'s own 9 Nov 2026 override already
  made for a different prompt. Account size, order size and position sizing
  are still never involved.

**The range mirror, and why it is not an import.** ``tests/
test_model_layer_import_boundary.py`` restricts every file in ``src/tbot/llm`` to
importing only ``tbot.market_calendar``, ``tbot.compute.timeto``,
``tbot.agents.schemas``, ``tbot.llm`` and the stdlib/``httpx`` -- never
``tbot.storage`` or ``tbot.learning``, where ``tbot.storage.config_table.BOUNDS``
and ``tbot.learning.tier_promotion.TUNABLE_KEYS`` actually live. So every key this
module knows a range for, and every strategy's "other active settings" list, is
mirrored here as plain floats and plain strings, exactly the pattern
:mod:`tbot.llm.jev_inputs` already uses for the ledger's column names and
:mod:`tbot.risk.jev_hook` uses for ``NAMED_STRATEGY``: a local, parity-tested
copy, never a cross-boundary import. A key with no mirrored range gets no
percentage in the prompt (CLAUDE.md section 2: unknown is not zero), never a
guessed one.

**``RELATED_SETTINGS_MIRROR`` is curated, not exhaustive, and not parity-tested.**
Unlike :data:`TUNABLE_BOUNDS_MIRROR` (which has a real counterpart,
``config_table.BOUNDS``, to check against), there is no single "this strategy's
settings relevant to a conflict of this shape" list anywhere else in the
codebase to hold this one to -- CLAUDE.md section 4's own DECAY-HORIZON entry is
the real precedent for the SHAPE of a cross-rule conflict (one strategy's entry
filter interacting with its own decay-horizon dial), not a registry this module
could check itself against. Every name below is a real, currently-shipped
settings key (confirmed in ``tbot.config.DEFAULTS``, 8 Nov 2026) and already
public on the dashboard's Switches page; the choice of WHICH few names are
"relevant to conflicts of this shape" for each strategy is this module's own
editorial judgement, stated here rather than hidden, and may need a human's
update if a strategy's own dials change shape later.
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
    "RELATED_SETTINGS_MIRROR",
    "TUNABLE_BOUNDS_MIRROR",
    "AggregateVerdict",
    "Category",
    "Confidence",
    "ConflictAnswer",
    "ConflictCheck",
    "EvidenceAnswer",
    "EvidenceStrength",
    "MagnitudeAnswer",
    "MagnitudeCheck",
    "OverfitAnswer",
    "OverfitRisk",
    "ParamCouncilAnswer",
    "Severity",
    "Verdict",
    "aggregate",
    "build_prompt",
    "decompose_occ",
    "direction_of",
    "format_trade_line",
    "objection_threshold_for",
    "parse_reply",
    "range_pct_of",
    "related_settings_for",
    "strategy_trade_summary",
]

REASON_MAX_CHARS = 160
MAX_PROMPT_CHARS = 5000
"""Raised from 3600 to 5000 (RUN-COUNCIL-NOW, 15 Nov 2026) for the full-context override's
real trade/market/trend text. **Measured, not guessed**: the true worst case -- 8 trades
(:func:`strategy_trade_summary`'s own bounded input, mirroring
:data:`tbot.llm.daily_review_discussion.MAX_TRADES_SHOWN`) across all 4 live strategies,
plus a market-performance line and a trend line -- ran to 4207 unclipped characters,
confirmed by actually building and measuring that exact prompt
(``tests/test_param_council_full_context_prompt.py::
test_the_fixed_json_schema_instructions_survive_at_worst_case_content_load``). Since every
piece of the new content is already bounded at its own source (8 trades is the real
ceiling, not a sample), 5000 is a real fix with margin, not a number chosen to look safe
today and fail later.

Still a hard truncation (``prompt[:MAX_PROMPT_CHARS]``) if ever reached, which corrects a
PREVIOUS, stale claim in this docstring that the fixed 16-key JSON-schema instruction block
was written first in the prompt so a truncation would only ever shorten context -- the
actual code has always built it LAST (checked directly, 15 Nov 2026); that claim had simply
never been tested, because the old, small context block (one evidence-span sentence) could
never approach the old 3600-char cap. The dedicated test above exists specifically because
this was found to be reachable, not theoretical, once the full-context override's content
could exceed the old budget."""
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
strategy."""

TUNABLE_BOUNDS_MIRROR: Mapping[str, tuple[float, float]] = MappingProxyType({
    # Mirrored from tbot.storage.config_table.BOUNDS / tbot.config's own range
    # dicts (confirmed 2026-11-08, all tbot.learning.tier_promotion.
    # TUNABLE_KEYS entries); see the module docstring for why this is a mirror
    # and not an import. A parity test (tests/test_param_council_bounds_mirror.py)
    # holds every key below equal to the real BOUNDS and fails the build on
    # drift. A key not listed here gets no percentage in the prompt (range_pct_of
    # returns None), never a guessed one.
    "opening_drive_move_threshold": (0.0005, 0.05),
    "macd_rsi_rsi_low": (10.0, 45.0),
    "macd_rsi_rsi_high": (55.0, 90.0),
    "macd_rsi_adx_flat": (5.0, 40.0),
    "long_term_stop_fraction": (0.10, 0.50),
    "long_term_take_profit_fraction": (0.05, 0.30),
    "long_term_target_dte": (14.0, 90.0),
    "signal_desk_mean_reversion_rsi_low": (10.0, 45.0),
    "signal_desk_mean_reversion_rsi_high": (55.0, 90.0),
    "signal_desk_macd_cross_floor": (0.0, 0.70),
})

RELATED_SETTINGS_MIRROR: Mapping[str, tuple[str, ...]] = MappingProxyType({
    # A short, fixed, curated list per strategy -- names only, never values; see
    # the module docstring for why this is editorial and not parity-tested.
    "opening_drive": ("opening_drive_max_fires_per_day", "entry_decay_horizon_hours",
                      "drive_refire_min_gap_min"),
    "macd_rsi": ("macd_rsi_max_fires_per_day", "macd_rsi_rsi_exit", "macd_rsi_cooloff_min"),
    "long_term": ("long_term_max_fires_per_day", "long_term_max_cost_per_contract",
                 "long_term_capital_dollars"),
})

_KEY_RE = re.compile(r"[a-z][a-z0-9_]{0,63}")
_OCC_RE = re.compile(r"^[A-Z]{1,6}(\d{6})([CP])(\d{8})$")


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


class Confidence(StrEnum):
    """Shared by all four informational sub-answers. A closed three-way word,
    never a number -- there is no numeric confidence anywhere in this module."""

    LOW = "LOW"
    MEDIUM = "MEDIUM"
    HIGH = "HIGH"


class EvidenceStrength(StrEnum):
    """Question 2: does the sample behind this proposal look genuinely strong,
    or borderline even though it technically cleared the trade-count floor?"""

    STRONG = "STRONG"
    BORDERLINE = "BORDERLINE"
    WEAK = "WEAK"
    UNCLEAR = "UNCLEAR"


class OverfitRisk(StrEnum):
    """Question 3: does this look tied to one unusual stretch rather than a
    durable pattern?"""

    LOOKS_DURABLE = "LOOKS_DURABLE"
    POSSIBLE_OVERFIT = "POSSIBLE_OVERFIT"
    UNCLEAR = "UNCLEAR"


class ConflictCheck(StrEnum):
    """Question 4: could this change interact badly with one of this strategy's
    OTHER active limits? (Real precedent: CLAUDE.md section 4's DECAY-HORIZON
    entry.)"""

    NO_CONFLICT_SEEN = "NO_CONFLICT_SEEN"
    POSSIBLE_CONFLICT = "POSSIBLE_CONFLICT"
    UNCLEAR = "UNCLEAR"


class MagnitudeCheck(StrEnum):
    """Question 5: does the SIZE of this change look proportionate to the
    evidence, or too aggressive for this sample?"""

    PROPORTIONATE = "PROPORTIONATE"
    TOO_AGGRESSIVE = "TOO_AGGRESSIVE"
    UNCLEAR = "UNCLEAR"


class AggregateVerdict(StrEnum):
    """What the panel concluded about one proposal, never a value.

    Driven ENTIRELY by question 1 (:attr:`ParamCouncilAnswer.verdict`/
    ``.category``) -- :func:`aggregate`'s own body is the proof: it never reads
    ``.evidence``, ``.overfit``, ``.conflict`` or ``.magnitude``.
    """

    NO_OBJECTION = "NO_OBJECTION"
    OBJECTS = "OBJECTS"
    INSUFFICIENT_PANEL = "INSUFFICIENT_PANEL"


def _check_enum(value: object, enum_cls: type[StrEnum], field_name: str) -> None:
    if not isinstance(value, enum_cls):
        raise TypeError(f"{field_name} must be a {enum_cls.__name__}")


def _check_reason(value: object, field_name: str) -> None:
    if not isinstance(value, str):
        raise TypeError(f"{field_name} must be text")
    if len(value) > REASON_MAX_CHARS:
        raise ValueError(f"{field_name} is {len(value)} characters; "
                         f"the limit is {REASON_MAX_CHARS}")


@dataclass(frozen=True, slots=True)
class EvidenceAnswer:
    """One model's answer to question 2. **No numeric field anywhere.**"""

    choice: EvidenceStrength
    confidence: Confidence
    reason: str = ""

    def __post_init__(self) -> None:
        _check_enum(self.choice, EvidenceStrength, "choice")
        _check_enum(self.confidence, Confidence, "confidence")
        _check_reason(self.reason, "reason")


@dataclass(frozen=True, slots=True)
class OverfitAnswer:
    """One model's answer to question 3. **No numeric field anywhere.**"""

    choice: OverfitRisk
    confidence: Confidence
    reason: str = ""

    def __post_init__(self) -> None:
        _check_enum(self.choice, OverfitRisk, "choice")
        _check_enum(self.confidence, Confidence, "confidence")
        _check_reason(self.reason, "reason")


@dataclass(frozen=True, slots=True)
class ConflictAnswer:
    """One model's answer to question 4. **No numeric field anywhere.**"""

    choice: ConflictCheck
    confidence: Confidence
    reason: str = ""

    def __post_init__(self) -> None:
        _check_enum(self.choice, ConflictCheck, "choice")
        _check_enum(self.confidence, Confidence, "confidence")
        _check_reason(self.reason, "reason")


@dataclass(frozen=True, slots=True)
class MagnitudeAnswer:
    """One model's answer to question 5. **No numeric field anywhere.**"""

    choice: MagnitudeCheck
    confidence: Confidence
    reason: str = ""

    def __post_init__(self) -> None:
        _check_enum(self.choice, MagnitudeCheck, "choice")
        _check_enum(self.confidence, Confidence, "confidence")
        _check_reason(self.reason, "reason")


_EVIDENCE_NOT_ANSWERED = EvidenceAnswer(EvidenceStrength.UNCLEAR, Confidence.LOW, "not answered")
_OVERFIT_NOT_ANSWERED = OverfitAnswer(OverfitRisk.UNCLEAR, Confidence.LOW, "not answered")
_CONFLICT_NOT_ANSWERED = ConflictAnswer(ConflictCheck.UNCLEAR, Confidence.LOW, "not answered")
_MAGNITUDE_NOT_ANSWERED = MagnitudeAnswer(MagnitudeCheck.UNCLEAR, Confidence.LOW, "not answered")


@dataclass(frozen=True, slots=True)
class ParamCouncilAnswer:
    """One model's answer to one proposal. **No numeric field anywhere.**

    ``verdict``/``category``/``severity``/``reason`` are question 1, unchanged
    since this module's first build: the ONLY fields :func:`aggregate` reads.
    ``evidence``/``overfit``/``conflict``/``magnitude`` (added 8 Nov 2026) are
    questions 2 through 5: purely informational, each a closed enum plus a
    closed :class:`Confidence` plus capped text, never read by :func:`aggregate`
    and never read by anything on the trading path. Every field across all five
    questions, introspected via :func:`dataclasses.fields` (never hand-copied
    from the source), is an enum, a sub-answer dataclass (itself enum-and-text
    only) or capped text -- there is nowhere here to write a price, a size, a
    threshold or a confidence NUMBER
    (``tests/test_param_council_cannot_originate_a_value.py``).
    """

    verdict: Verdict
    category: Category
    severity: Severity
    reason: str = ""
    evidence: EvidenceAnswer = _EVIDENCE_NOT_ANSWERED
    overfit: OverfitAnswer = _OVERFIT_NOT_ANSWERED
    conflict: ConflictAnswer = _CONFLICT_NOT_ANSWERED
    magnitude: MagnitudeAnswer = _MAGNITUDE_NOT_ANSWERED

    def __post_init__(self) -> None:
        if not isinstance(self.verdict, Verdict):
            raise TypeError("verdict must be a Verdict")
        if not isinstance(self.category, Category):
            raise TypeError("category must be a Category")
        if not isinstance(self.severity, Severity):
            raise TypeError("severity must be a Severity")
        _check_reason(self.reason, "reason")
        if not isinstance(self.evidence, EvidenceAnswer):
            raise TypeError("evidence must be an EvidenceAnswer")
        if not isinstance(self.overfit, OverfitAnswer):
            raise TypeError("overfit must be an OverfitAnswer")
        if not isinstance(self.conflict, ConflictAnswer):
            raise TypeError("conflict must be a ConflictAnswer")
        if not isinstance(self.magnitude, MagnitudeAnswer):
            raise TypeError("magnitude must be a MagnitudeAnswer")


def _enum_or_none(enum_cls: type[StrEnum], value: object) -> StrEnum | None:
    if not isinstance(value, str):
        return None
    try:
        return enum_cls(value)
    except ValueError:
        return None


def _parse_sub(payload: object, *, dataclass_cls, enum_cls: type[StrEnum],
               unclear_member: StrEnum, choice_key: str, confidence_key: str, reason_key: str):
    """One of the four informational sub-answers, from the SAME JSON object
    question 1 is parsed from. Never raises: anything unreadable (not a
    mapping, a missing or unrecognised ``choice``/``confidence``) is
    ``unclear_member`` at :attr:`Confidence.LOW`, with a reason that says so --
    the same "never silently agree, never silently invent" discipline
    :func:`parse_reply` already applies to question 1, except that there is no
    separate REVIEW marker here (see the module docstring: these four never
    drive a verdict, so a model's own genuine "unclear" and a parse failure are
    honestly the same enum value, distinguished for a human only by the reason
    text).
    """
    if not isinstance(payload, Mapping):
        return dataclass_cls(unclear_member, Confidence.LOW, "reply was not a JSON object")
    choice = _enum_or_none(enum_cls, payload.get(choice_key))
    confidence = _enum_or_none(Confidence, payload.get(confidence_key))
    raw_reason = payload.get(reason_key)
    reason = raw_reason[:REASON_MAX_CHARS] if isinstance(raw_reason, str) else ""
    if choice is None or confidence is None:
        return dataclass_cls(unclear_member, Confidence.LOW, reason or "missing or unrecognised field")
    return dataclass_cls(choice, confidence, reason)


def parse_reply(payload: object) -> ParamCouncilAnswer:
    """A model's raw (already-JSON-decoded) reply as a :class:`ParamCouncilAnswer`.

    Question 1 (``verdict``/``category``/``severity``/``reason``): anything that
    is not exactly the documented shape -- not a JSON object, a missing key, a
    value outside the closed vocabulary, a reason that is not text -- is
    :attr:`Verdict.REVIEW` with :attr:`Category.NONE` and :attr:`Severity.NONE`.
    Never a silent default to NO_OBJECTION: a parser bug must never look like
    agreement.

    Questions 2 through 5 are parsed independently from the SAME payload,
    regardless of how question 1 parsed -- a malformed ``verdict`` does not
    imply the other four keys are also unreadable, and a clean ``verdict`` does
    not imply they are readable either. Each falls back to its own UNCLEAR on
    anything it cannot read (see :func:`_parse_sub`).
    """
    if not isinstance(payload, Mapping):
        return ParamCouncilAnswer(Verdict.REVIEW, Category.NONE, Severity.NONE,
                                  reason="reply was not a JSON object")
    verdict = _enum_or_none(Verdict, payload.get("verdict"))
    category = _enum_or_none(Category, payload.get("category"))
    severity = _enum_or_none(Severity, payload.get("severity"))
    raw_reason = payload.get("reason")
    reason = raw_reason[:REASON_MAX_CHARS] if isinstance(raw_reason, str) else ""
    evidence = _parse_sub(payload, dataclass_cls=EvidenceAnswer, enum_cls=EvidenceStrength,
                          unclear_member=EvidenceStrength.UNCLEAR, choice_key="evidence_strength",
                          confidence_key="evidence_confidence", reason_key="evidence_reason")
    overfit = _parse_sub(payload, dataclass_cls=OverfitAnswer, enum_cls=OverfitRisk,
                         unclear_member=OverfitRisk.UNCLEAR, choice_key="overfit_risk",
                         confidence_key="overfit_confidence", reason_key="overfit_reason")
    conflict = _parse_sub(payload, dataclass_cls=ConflictAnswer, enum_cls=ConflictCheck,
                          unclear_member=ConflictCheck.UNCLEAR, choice_key="conflict_check",
                          confidence_key="conflict_confidence", reason_key="conflict_reason")
    magnitude = _parse_sub(payload, dataclass_cls=MagnitudeAnswer, enum_cls=MagnitudeCheck,
                           unclear_member=MagnitudeCheck.UNCLEAR, choice_key="magnitude_check",
                           confidence_key="magnitude_confidence", reason_key="magnitude_reason")
    # A model may not answer with REVIEW itself -- that word is this module's own
    # marker for "could not be read", not a verdict a panellist may claim.
    if verdict is None or verdict is Verdict.REVIEW or category is None or severity is None:
        return ParamCouncilAnswer(Verdict.REVIEW, Category.NONE, Severity.NONE,
                                  reason=reason or "missing or unrecognised field",
                                  evidence=evidence, overfit=overfit, conflict=conflict,
                                  magnitude=magnitude)
    return ParamCouncilAnswer(verdict, category, severity, reason, evidence=evidence,
                              overfit=overfit, conflict=conflict, magnitude=magnitude)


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


def related_settings_for(strategy: str, key: str) -> tuple[str, ...]:
    """The strategy's own other active setting NAMES, for the cross-rule-
    conflict question only -- never a value, and never including ``key`` itself
    (a setting cannot conflict with the very change being asked about). ``()``
    for a strategy with no mirrored list, exactly like :func:`range_pct_of`:
    unknown is not an invented empty list presented as "there are none"; a
    caller that wants to tell the two apart checks ``strategy in
    RELATED_SETTINGS_MIRROR`` directly.
    """
    return tuple(name for name in RELATED_SETTINGS_MIRROR.get(strategy, ()) if name != key)


def decompose_occ(occ_symbol: str) -> str:
    """One OCC symbol as plain text (``"11/06 390 call"``), never the symbol itself
    (RUN-COUNCIL-NOW override, 15 Nov 2026). The one redaction nuance this module keeps
    even under the operator's explicit full-context override: "a contract identifier is
    not information the panel's discussion needs" -- the same choice
    :mod:`tbot.llm.daily_review_discussion`'s own 9 Nov 2026 override already made, and
    this is a separate, local copy of its decomposition logic, not an import (this
    module's own cross-boundary discipline: a local, parity-tested copy, never a reach
    into another module's private name to save a few lines). ``"an option contract"`` for
    anything not in the exact OCC shape -- never the raw string, and never a crash.
    """
    match = _OCC_RE.match(occ_symbol)
    if match is None:
        return "an option contract"
    date_part, right, strike_part = match.groups()
    try:
        mm, dd = int(date_part[2:4]), int(date_part[4:6])
    except ValueError:
        return "an option contract"
    kind = "call" if right == "C" else "put"
    strike = int(strike_part) / 1000.0
    return f"{mm:02d}/{dd:02d} {strike:g} {kind}"


def format_trade_line(occ_symbol: str, net: float | None, won: bool | None) -> str:
    """One real, closed trade as plain text: a decomposed contract, its real P&L, and
    its outcome (RUN-COUNCIL-NOW override, 15 Nov 2026) -- the operator's own explicit
    instruction to stop bucketing and send the real number, by name, the same override
    :mod:`tbot.llm.daily_review_discussion` already carries for a different prompt."""
    contract = decompose_occ(occ_symbol)
    net_text = "unknown P&L" if net is None else f"{'+' if net >= 0 else ''}${net:.2f}"
    outcome = "win" if won else "loss" if won is False else "unresolved"
    return f"{contract}: {net_text} ({outcome})"


def strategy_trade_summary(
        strategy: str, trades: Sequence[tuple[str, float | None, bool | None]]) -> str:
    """One strategy's recent trade record as plain text: a count of wins/losses, then
    each trade's own line (:func:`format_trade_line`). ``trades`` is
    ``(occ_symbol, net, won)`` tuples, newest first -- the caller's own job to assemble
    from :meth:`tbot.llm.daily_review_inputs.ReviewInputsDoor.recent_closed_trades`,
    never this module's (which may not import ``tbot.storage``). An honest, stated empty
    state for a strategy with no recent trades, never a fabricated one."""
    if not trades:
        return f"{strategy}: no recent closed trades on record."
    wins = sum(1 for _, _, w in trades if w is True)
    losses = sum(1 for _, _, w in trades if w is False)
    lines = "; ".join(format_trade_line(occ, net, won) for occ, net, won in trades)
    return f"{strategy}: {len(trades)} recent trade(s), {wins} won, {losses} lost -- {lines}."


def build_prompt(strategy: str, key: str, current_value: float, proposed_value: float, *,
                 trading_days_spanned: int | None = None, independent_n: int | None = None,
                 related_settings: Sequence[str] = (),
                 strategy_trade_summaries: Mapping[str, str] = MappingProxyType({}),
                 market_summary: str | None = None,
                 recent_proposal_trend: str | None = None) -> str | None:
    """The prompt sent to each panel model, or ``None`` when ``strategy`` or ``key`` is
    not a plain lowercase identifier, or either value is not a finite number -- a defect
    in the caller, never forwarded.

    Carries the strategy's name, the setting's name, the direction of the change and its
    size as a percentage of the setting's own allowed range (or "an unknown share" when
    that range is not mirrored); optionally, how many distinct trading days the
    qualifying sample spans and how many independent trades the tuner itself counted;
    and optionally a short, fixed list of the strategy's own other active setting NAMES,
    for the cross-rule-conflict question only.

    **``strategy_trade_summaries``/``market_summary``/``recent_proposal_trend``
    (RUN-COUNCIL-NOW override, 15 Nov 2026): real numbers, by explicit operator
    instruction, superseding this module's own earlier "never the raw current/proposed
    values, never a price" claim.** Each is pre-formatted TEXT the caller builds (never a
    database object this module would have to import) -- real per-strategy trade detail
    including P&L and options Greeks, TSLA's real day performance, and this setting's own
    recent recommendation trend. The ONE redaction nuance kept even under this override:
    an OCC symbol is always decomposed (:func:`decompose_occ`), never sent whole. ``None``/
    empty reads as an honest "not available," never a guess -- CLAUDE.md section 2.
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
    span_text = ("not available for this review" if trading_days_spanned is None
                else f"{int(trading_days_spanned)} distinct trading day(s)")
    n_text = ("not available" if independent_n is None else f"{int(independent_n)}")
    related_text = (", ".join(str(s) for s in related_settings) if related_settings
                    else "none listed for this strategy")
    trades_text = ("\n".join(strategy_trade_summaries.values()) if strategy_trade_summaries
                  else "No recent trade history available for this review.")
    market_text = market_summary or "No TSLA market-performance data available for this review."
    trend_text = recent_proposal_trend or "No prior recommendation on record for this setting."
    prompt = (
        "A nightly parameter tuner for a paper-trading options bot proposes a "
        "small, bounded nudge to one setting of one strategy. It has not been "
        "applied; you are one of a panel asked independently, in one pass, for "
        "five short checks before it ever could be.\n"
        f"Strategy: {strategy}\n"
        f"Setting: {key}\n"
        f"Direction of the proposed change: {direction}\n"
        f"Size of the proposed change: {size_text}\n"
        f"Evidence span: the qualifying sample spans {span_text}; the tuner "
        f"counted {n_text} independent trade(s) in it.\n"
        f"This strategy's other currently-active settings (names only, no "
        f"values, for the conflict question only): {related_text}.\n"
        f"Recent real trade history across the live strategies (paper account; "
        f"a contract is always described, never its raw identifier):\n{trades_text}\n"
        f"TSLA's real market performance for the relevant trading day: "
        f"{market_text}\n"
        f"This setting's own recent recommendation trend: {trend_text} If a trend "
        f"is shown, your \"reason\" field should address whether this proposal "
        f"continues or reverses it, and why.\n"
        "Account size, order size and position sizing are never involved in "
        "this question, and none should appear in your answer.\n"
        "Reply with exactly one JSON object and nothing else, with exactly "
        "these 16 keys:\n"
        '"verdict": one of NO_OBJECTION, OBJECTS, UNCLEAR\n'
        '"category": one of SAMPLE_TOO_THIN, OVERFIT_TO_RECENT_REGIME, '
        "DIRECTION_QUESTIONABLE, CONFLICTS_WITH_RISK_PRINCIPLE, "
        "OTHER_CONCRETE_REASON, NONE\n"
        '"severity": one of LOW, MEDIUM, HIGH, NONE\n'
        '"reason": a plain string, at most 160 characters -- a concrete, '
        "falsifiable objection, or say why there is none\n"
        '"evidence_strength": one of STRONG, BORDERLINE, WEAK, UNCLEAR -- does '
        "the sample behind this proposal look genuinely strong, or borderline "
        "even though it technically cleared the trade-count floor?\n"
        '"evidence_confidence": one of LOW, MEDIUM, HIGH\n'
        '"evidence_reason": at most 160 characters\n'
        '"overfit_risk": one of LOOKS_DURABLE, POSSIBLE_OVERFIT, UNCLEAR -- '
        "does this look tied to one unusual stretch rather than a durable "
        "pattern?\n"
        '"overfit_confidence": one of LOW, MEDIUM, HIGH\n'
        '"overfit_reason": at most 160 characters\n'
        '"conflict_check": one of NO_CONFLICT_SEEN, POSSIBLE_CONFLICT, UNCLEAR '
        "-- could this change interact badly with one of this strategy's OTHER "
        "active limits listed above?\n"
        '"conflict_confidence": one of LOW, MEDIUM, HIGH\n'
        '"conflict_reason": at most 160 characters\n'
        '"magnitude_check": one of PROPORTIONATE, TOO_AGGRESSIVE, UNCLEAR -- '
        "does the SIZE of this change look proportionate to the evidence, or "
        "too aggressive for this sample?\n"
        '"magnitude_confidence": one of LOW, MEDIUM, HIGH\n'
        '"magnitude_reason": at most 160 characters\n'
        "Use category NONE and severity NONE only together with verdict "
        "NO_OBJECTION. Answer every key from its own closed list; never write a "
        "number, a price or a threshold in any field; do not restate this "
        "question.")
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

    Reads ONLY ``answer.verdict`` and ``answer.category`` -- never ``.evidence``,
    ``.overfit``, ``.conflict`` or ``.magnitude``. Those four questions are
    purely informational (the module docstring); this function's own body is
    the proof.
    """
    if len(all_answers) < MIN_PANEL_ANSWERED:
        return AggregateVerdict.INSUFFICIENT_PANEL
    threshold = objection_threshold_for(strategy)
    objections = sum(
        1 for _, answer in all_answers
        if answer.verdict is Verdict.OBJECTS and answer.category is not Category.NONE)
    return AggregateVerdict.OBJECTS if objections >= threshold else AggregateVerdict.NO_OBJECTION
