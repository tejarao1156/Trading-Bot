"""The end-of-session daily review: two closed questions per strategy, never a verdict
that moves money.

The operator's own words, 9 Nov 2026: "Once everything is done by the end of the day, it
has to go to each and every strategy, use LLM council to decide... why did it do just
these trades? Compare that with... today's data... and gex data... to the LLM council.
And all data, whatever is required... if it doesn't do trades or if it does trades, send
everything. It has to decide on why did it do less trades, what is wrong." This module is
the question and the answer's shape for that daily pass -- it sends nothing and reads no
database (:mod:`tbot.llm.daily_review_inputs` reads; :mod:`tbot.llm.shadow` sends, through
the sidecar's one gate, once a trading day, after the session's own close).

**Two vocabularies, reused, never a third.** CLAUDE.md section 3 and the existing
council (:mod:`tbot.llm.param_council`) already settled what a model-facing closed
question looks like here, twice: a council-style verdict/category/severity triple (no
numeric field anywhere), and the per-trade advisory's closed yes/no/unclear word
(:class:`tbot.agents.schemas.YesNo`). This module reuses both exactly rather than
inventing a third shape:

* **Question 1, asked only when the strategy traded today:** did today's trades look
  reasonable given today's own data? Answered with :mod:`tbot.llm.param_council`'s own
  :class:`~tbot.llm.param_council.Verdict`/:class:`~tbot.llm.param_council.Category`/
  :class:`~tbot.llm.param_council.Severity` triple and parsed by that module's own
  :func:`~tbot.llm.param_council.parse_reply` and :func:`~tbot.llm.param_council.aggregate`
  -- imported, never re-implemented, so a malformed reply is REVIEW there exactly as it
  already is for a parameter-tuning proposal.
* **Question 2, asked only when FEW or ZERO trades happened:** does today's own funnel
  (candidates seen vs. risk-passed) point at an entry condition that was too strict?
  Answered with the SAME :class:`~tbot.agents.schemas.YesNo` word the per-trade advisory
  already uses. ``YesNo`` carries no sentinel for "could not be read" by its own
  docstring's own rule ("a parser bug can never be read as a considered 'unclear'"), so a
  malformed or missing reply here is never turned into a :class:`TooStrictAnswer` at all --
  it simply does not count as answered, exactly like a non-200 HTTP status already does not
  count in :mod:`tbot.llm.param_council`'s own panel loop.

**No numeric field anywhere a model's own words land.** :class:`TooStrictAnswer` has a
``verdict`` (a closed enum) and a ``reason`` capped at :data:`REASON_MAX_CHARS` characters
-- nowhere to write a price, a size, a threshold or a confidence number, checked the same
way ``tests/test_param_council_cannot_originate_a_value.py`` already checks
``ParamCouncilAnswer``.

**This never applies anything.** Nothing here writes a settings row, reads a broker, or
is imported by any module on the real/paper order path
(``tests/test_daily_review_cannot_reach_the_live_desk.py``, mirroring
``tests/test_parameter_tuner_cannot_reach_the_live_desk.py``'s own pattern exactly). The
only thing a caller does with an :class:`AggregateVerdict` or a :class:`FunnelCheck` here
is write it to :mod:`tbot.llm.daily_review_board`, read by nothing on the trading path.

**Why "trades today" is a fire count, never a closed-trade count.** The natural-looking
alternative -- counting rows from the closed-trade description table for the day -- is
wrong for this question: that table's own ``market_date`` is documented as "the Eastern
date of the CLOSE", so a multi-week ``long_term`` position opened today and still open
would count as zero trades today, silently misreporting the one thing the operator
actually asked about. This module never reads that closed-trade description table at
all -- an existing repository-wide guard forbids it anywhere under ``tbot.llm``, which
is why this explanation deliberately avoids naming the table.
:mod:`tbot.llm.daily_review_inputs` instead reads each strategy's own fire log -- the
exact same counter each strategy's own daily-fire cap (R16/R20/``opening_drive_max_fires_
per_day``) already enforces against, so "trades today" here can never disagree with what
the risk engine itself believes happened today.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from enum import StrEnum

from tbot.agents.schemas import YesNo
from tbot.llm.param_council import (
    HIGHER_STAKES_STRATEGIES,
    AggregateVerdict,
    Category,
    ParamCouncilAnswer,
    Severity,
    Verdict,
)
from tbot.llm.param_council import (
    aggregate as aggregate_trades,
)
from tbot.llm.param_council import (
    parse_reply as parse_trades_reply,
)

__all__ = [
    "FEW_TRADES_THRESHOLD",
    "MAX_PROMPT_CHARS",
    "MIN_PANEL_ANSWERED",
    "REASON_MAX_CHARS",
    "REVIEW_MAX_OUT_TOKENS",
    "REVIEW_PANEL_SIZE",
    "AggregateVerdict",
    "Category",
    "FunnelCheck",
    "ParamCouncilAnswer",
    "ReviewQuestion",
    "Severity",
    "TooStrictAnswer",
    "Verdict",
    "aggregate_too_strict",
    "aggregate_trades",
    "build_funnel_prompt",
    "build_trades_prompt",
    "parse_too_strict_reply",
    "parse_trades_reply",
    "questions_for",
    "too_strict_threshold_for",
]

REASON_MAX_CHARS = 160
MAX_PROMPT_CHARS = 2000
MIN_PANEL_ANSWERED = 2
"""Fewer than this many models answering at all is INSUFFICIENT_PANEL for either
question, whatever their verdicts -- the same floor :mod:`tbot.llm.param_council` already
uses, mirrored here as a local constant rather than imported: this module's panel is a
different question on a different cadence (once a trading day, after the close, not once
per pending proposal), and the two floors are free to diverge later without either
module's test suite silently moving the other."""

REVIEW_PANEL_SIZE = 4
"""The panel size: the top this many usable free models, mirroring
:data:`tbot.llm.shadow.COUNCIL_SIZE`'s own value as a local constant for the same reason
:data:`MIN_PANEL_ANSWERED` is local."""

REVIEW_MAX_OUT_TOKENS = 300
"""Enough room for a short JSON verdict, mirroring
:data:`tbot.llm.shadow.COUNCIL_MAX_OUT_TOKENS`."""

FEW_TRADES_THRESHOLD = 2
"""At or below this many real fills today counts as "few" for :func:`questions_for`'s
own purpose: whether the funnel question is also worth asking beside the
trades-reasonable one. The operator's own words named exactly this case ("why did it do
just one or two trades... we can enhance it"), so 1 and 2 both ask the funnel question
alongside the reasonableness one. A day with exactly zero trades asks ONLY the funnel
question (there is nothing to judge for reasonableness); a day with one or two trades
asks BOTH; a day with three or more trades asks only the reasonableness question."""


class ReviewQuestion(StrEnum):
    TRADES_REASONABLE = "trades_reasonable"
    FUNNEL_TOO_STRICT = "funnel_too_strict"


def questions_for(trades_today: int) -> frozenset[ReviewQuestion]:
    """Which of the two closed questions apply today, from the day's own real trade
    count alone.

    ``trades_today`` must already be a real, successfully-read count (CLAUDE.md
    section 2: unknown is not zero) -- a caller that could not read a strategy's own
    fire log must never call this with a guessed zero.
    """
    if trades_today < 0:
        raise ValueError("trades_today must not be negative")
    out: set[ReviewQuestion] = set()
    if trades_today > 0:
        out.add(ReviewQuestion.TRADES_REASONABLE)
    if trades_today <= FEW_TRADES_THRESHOLD:
        out.add(ReviewQuestion.FUNNEL_TOO_STRICT)
    return frozenset(out)


class FunnelCheck(StrEnum):
    """What the panel concluded about today's funnel, never a value."""

    TOO_STRICT = "TOO_STRICT"
    NOT_TOO_STRICT = "NOT_TOO_STRICT"
    INSUFFICIENT_PANEL = "INSUFFICIENT_PANEL"


@dataclass(frozen=True, slots=True)
class TooStrictAnswer:
    """One model's answer to the funnel question. **No numeric field anywhere.**

    Only ever constructed from a cleanly-parsed reply (see the module docstring: a
    malformed reply never becomes one of these, by :class:`~tbot.agents.schemas.YesNo`'s
    own rule). Checked by introspecting :func:`dataclasses.fields`, not by trusting this
    docstring, in ``tests/test_daily_review_cannot_originate_a_value.py``.
    """

    verdict: YesNo
    reason: str = ""

    def __post_init__(self) -> None:
        if not isinstance(self.verdict, YesNo):
            raise TypeError("verdict must be a YesNo")
        if not isinstance(self.reason, str):
            raise TypeError("reason must be text")
        if len(self.reason) > REASON_MAX_CHARS:
            raise ValueError(f"reason is {len(self.reason)} characters; "
                             f"the limit is {REASON_MAX_CHARS}")


def parse_too_strict_reply(payload: object) -> TooStrictAnswer | None:
    """A model's raw (already-JSON-decoded) reply to the funnel question, or ``None``
    for anything that is not exactly the documented shape.

    ``None`` here means "does not count as answered" -- the same treatment a failed
    HTTP call already gets in the panel loop, never a fourth word folded into
    :class:`~tbot.agents.schemas.YesNo` (that enum's own docstring forbids reading a
    parser bug as a considered "unclear").
    """
    if not isinstance(payload, dict):
        return None
    raw_verdict = payload.get("verdict")
    if not isinstance(raw_verdict, str):
        return None
    try:
        verdict = YesNo(raw_verdict)
    except ValueError:
        return None
    raw_reason = payload.get("reason")
    reason = raw_reason[:REASON_MAX_CHARS] if isinstance(raw_reason, str) else ""
    try:
        return TooStrictAnswer(verdict, reason)
    except (TypeError, ValueError):
        return None


def too_strict_threshold_for(strategy: str) -> int:
    """How many YES answers (of those that answered) it takes to conclude TOO_STRICT:
    1 for :data:`tbot.llm.param_council.HIGHER_STAKES_STRATEGIES`, 2 otherwise -- the
    exact rule :func:`tbot.llm.param_council.objection_threshold_for` already applies to
    an objection, reused here for the same reason (the long-term strategy is the newest
    and least evidenced of the four)."""
    return 1 if strategy in HIGHER_STAKES_STRATEGIES else 2


def aggregate_too_strict(strategy: str, all_answers: Sequence[tuple[str, TooStrictAnswer]]
                        ) -> FunnelCheck:
    """The panel's verdict on today's funnel, mirroring
    :func:`tbot.llm.param_council.aggregate`'s own structure exactly, on
    :class:`TooStrictAnswer` instead of :class:`~tbot.llm.param_council.ParamCouncilAnswer`.

    ``all_answers`` is every model that answered cleanly (never the count asked, and
    never a model whose reply did not parse -- see :func:`parse_too_strict_reply`).

    **"Unclear" is not "no"** (GA-D17 / UI-17, gap hunt of 20 Nov 2026). ``NOT_TOO_STRICT`` is a
    conclusion and needs :data:`MIN_PANEL_ANSWERED` models that actually decided (said yes or no).
    This counted only the yes answers, so a panel of two "unclear" replies read as
    ``NOT_TOO_STRICT`` (5 of 5 unclear answers gave two such verdicts on 19 and 20 Nov): unknown
    read as no. An answer of "unclear" counts toward whether the panel answered at all and toward
    nothing else; a panel with fewer than the floor of decided answers, and not enough yes answers
    to reach the threshold, is ``INSUFFICIENT_PANEL``. Enough yes answers still reach
    ``TOO_STRICT`` whatever else the panel said.
    """
    if len(all_answers) < MIN_PANEL_ANSWERED:
        return FunnelCheck.INSUFFICIENT_PANEL
    threshold = too_strict_threshold_for(strategy)
    yes_count = sum(1 for _, answer in all_answers if answer.verdict is YesNo.YES)
    if yes_count >= threshold:
        return FunnelCheck.TOO_STRICT
    decided = sum(1 for _, answer in all_answers if answer.verdict is not YesNo.UNCLEAR)
    if decided < MIN_PANEL_ANSWERED:
        return FunnelCheck.INSUFFICIENT_PANEL
    return FunnelCheck.NOT_TOO_STRICT


_KEY_RE_CHARS = frozenset("abcdefghijklmnopqrstuvwxyz0123456789_")


def _plain_key(value: str) -> bool:
    return bool(value) and value[0].isalpha() and all(c in _KEY_RE_CHARS for c in value)


def build_trades_prompt(strategy: str, trades_today: int, move_bucket: str,
                        gex_regime: str) -> str | None:
    """The redacted prompt for question 1, or ``None`` when ``strategy`` is not a plain
    lowercase identifier or ``trades_today`` is not a positive integer.

    Carries the strategy's name, how many trades it made today, and two WORD-BUCKETED
    descriptors of today's own market data -- never a spot price, a strike, an account
    figure or a raw trade row (CLAUDE.md section 3: every prompt is public).
    """
    if not isinstance(strategy, str) or not _plain_key(strategy):
        return None
    if isinstance(trades_today, bool) or not isinstance(trades_today, int) or trades_today <= 0:
        return None
    if not _plain_key(move_bucket) or not _plain_key(gex_regime):
        return None
    prompt = (
        "A paper-trading options bot's end-of-day review looks back at one strategy's "
        "own trades today. It has not been applied; you are one of a panel asked "
        "independently for concrete objections.\n"
        f"Strategy: {strategy}\n"
        f"Trades made today: {trades_today}\n"
        f"Today's underlying move, bucketed: {move_bucket}\n"
        f"Today's gamma-exposure regime, bucketed: {gex_regime}\n"
        "No dollar amount, account size, price or contract is involved in this question, "
        "and none should appear in your answer.\n"
        "Reply with exactly one JSON object and nothing else, with exactly these keys:\n"
        '"verdict": one of NO_OBJECTION, OBJECTS, UNCLEAR\n'
        '"category": one of SAMPLE_TOO_THIN, OVERFIT_TO_RECENT_REGIME, '
        "DIRECTION_QUESTIONABLE, CONFLICTS_WITH_RISK_PRINCIPLE, OTHER_CONCRETE_REASON, "
        "NONE\n"
        '"severity": one of LOW, MEDIUM, HIGH, NONE\n'
        '"reason": a plain string, at most 160 characters\n'
        "Use category NONE and severity NONE only together with verdict NO_OBJECTION. "
        "Give one concrete, falsifiable objection to today's trading pattern, or say "
        "NO_OBJECTION; do not restate this question.")
    return prompt[:MAX_PROMPT_CHARS]


def build_funnel_prompt(strategy: str, trades_today: int, candidates_seen: int,
                        risk_passed: int, top_refusing_rule: str | None, *,
                        refused_by_confidence: int | None = None) -> str | None:
    """The redacted prompt for question 2, or ``None`` on the same validation failures
    as :func:`build_trades_prompt`, plus a negative or inconsistent funnel count.

    Carries counts only (never a dollar figure, never a contract): how many candidates
    the strategy looked at today, how many passed the risk checks, and the single most
    common rule that refused the rest, if any.

    ``refused_by_confidence`` (DAILY-REVIEW-CONFIDENCE-COUNT, 10 Nov 2026) is a SEPARATE,
    labelled count: how many checks the strategy's own confidence gate refused before any
    candidate reached the risk checks (:meth:`tbot.llm.daily_review_inputs.ReviewInputsDoor.
    confidence_refusals`). Context only: it is not added to the counts above. ``None`` (a
    strategy with no such count) leaves the prompt exactly as it was.
    """
    if not isinstance(strategy, str) or not _plain_key(strategy):
        return None
    for value in (trades_today, candidates_seen, risk_passed):
        if isinstance(value, bool) or not isinstance(value, int) or value < 0:
            return None
    if risk_passed > candidates_seen:
        return None
    if top_refusing_rule is not None and not _plain_key(top_refusing_rule.lower()):
        return None
    if refused_by_confidence is not None and (
            isinstance(refused_by_confidence, bool)
            or not isinstance(refused_by_confidence, int) or refused_by_confidence < 0):
        return None
    rule_line = (f"Most common refusal reason: {top_refusing_rule}\n"
                if top_refusing_rule else "Most common refusal reason: none recorded\n")
    confidence_line = (
        "" if refused_by_confidence is None else
        f"Separately, refused by the strategy's own confidence gate before any risk check "
        f"(not counted above; a lower bound, since only a capped sample is recorded): "
        f"{refused_by_confidence}\n")
    prompt = (
        "A paper-trading options bot's end-of-day review looks back at one strategy that "
        "made few or no trades today. It has not been applied; you are one of a panel "
        "asked independently a closed question about its own entry funnel.\n"
        f"Strategy: {strategy}\n"
        f"Trades made today: {trades_today}\n"
        f"Candidates the strategy looked at today: {candidates_seen}\n"
        f"Of those, how many passed every risk check: {risk_passed}\n"
        f"{rule_line}"
        f"{confidence_line}"
        "No dollar amount, account size, price or contract is involved in this question, "
        "and none should appear in your answer.\n"
        "Question: does this funnel point at an entry condition that was too strict "
        "today?\n"
        "Reply with exactly one JSON object and nothing else, with exactly these keys:\n"
        '"verdict": one of yes, no, unclear\n'
        '"reason": a plain string, at most 160 characters\n'
        "Do not suggest a number or a threshold; say only yes, no or unclear and give one "
        "concrete reason.")
    return prompt[:MAX_PROMPT_CHARS]
