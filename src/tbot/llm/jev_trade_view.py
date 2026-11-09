"""The Jev trade-advisory view: a small panel's closed opinion of one candidate,
no number a model emits that could be read as a price, a size or a contract.

TRADE-ADVISORY-PANEL, 9 Nov 2026. The operator approved a single-Jev-opinion
version first ("start at 3, dial to 10 later"), then, that same night,
explicitly revised it: "3 or 4 models, not 5 or 6." This module is that
revision: the single pinned ``typesafe/jev-1.13`` model (asked through
``DecisionClient``/``LiveGate``'s dated-pin budget) is replaced by a small
panel of free models, picked the SAME way the parameter-tuning council
already picks its own panel (:mod:`tbot.llm.catalog.ModelCatalog`/
:class:`tbot.llm.router.FreeFirstRouter`, mirrored at
:meth:`tbot.llm.shadow.Shadow._trade_resolve_panel` against
``_council_resolve_panel``'s own line) and asked through the SAME lighter
admission path the council already uses
(:meth:`tbot.llm.gate.LiveGate.admit_council_call`,
:func:`tbot.llm.council_client.post_council`) rather than through
``DecisionClient`` -- which is built entirely around a single, hand-reviewed,
dated pin (:func:`tbot.llm.pinned.lookup`) and cannot address a rotating
free-model roster, exactly the reasoning ``admit_council_call``'s own
docstring already gives for the parameter council.

**What stayed exactly the same.** The two closed questions and the redacted
state the single-opinion version asked are reused unchanged -- no new field,
no new vocabulary word:

* **Two closed questions, no free text, no number that is read as anything
  but a model's own recorded hypothesis.** ``verdict`` is a closed word from
  :class:`~tbot.agents.schemas.YesNo` (favorable / unfavorable / unclear);
  ``conviction`` is a closed word from
  :class:`~tbot.agents.schemas.Conviction` (low / medium / high).
  :func:`verdict_question`/:func:`conviction_question` still build the exact
  :class:`~tbot.llm.decision.Choice` objects the single-opinion version built
  (so their own instructions and options text is defined once, not
  duplicated): :func:`build_panel_prompt` below reads that text to build the
  panel's raw chat prompt, rather than constructing a
  :class:`~tbot.llm.decision.DecisionRequest` from them, because the panel
  path sends a plain chat-completion prompt through
  :mod:`tbot.llm.council_client`, never through ``DecisionClient``.
* **Blind.** :class:`TradeCandidateIn` is unchanged: a strategy name, which
  side, and two redacted/rounded metrics -- never an ``occ_symbol``, a
  strike, a spot, a quantity or any dollar figure. There is no field on this
  type for any of them to begin with (``tests/
  test_jev_trade_advisory_cannot_reach_the_live_desk.py`` checks this by
  introspecting the dataclass, not by trusting this docstring).

**What is new: aggregating more than one answer.** A single opinion needed no
aggregation rule; a panel does. :func:`aggregate_panel`'s rule, stated
plainly rather than silently picked (CLAUDE.md's "state the decision, not a
validated finding" discipline): fewer than
:data:`tbot.llm.param_council.MIN_PANEL_ANSWERED` models answering at all
(received a reply, however it parsed) is :attr:`PanelVerdict.
INSUFFICIENT_PANEL`, whatever they said -- the exact threshold, and the exact
honest third state, the parameter council already uses for this situation
(``AggregateVerdict.INSUFFICIENT_PANEL``), reused BY VALUE rather than by
sharing that enum's own members, because ``NO_OBJECTION``/``OBJECTS`` name a
different question (an objection to a parameter nudge) and giving them a
second, unrelated meaning here would be exactly the kind of silent semantic
mismatch this module already refuses for a borrowed vocabulary word (see the
note below). Otherwise it is a plain majority vote of the ``verdict`` answers
among the models that answered: a strict majority of YES is
:attr:`PanelVerdict.FAVORABLE`, a strict majority of NO is :attr:`PanelVerdict.
UNFAVORABLE`, and anything else -- a tie, a plurality short of a majority,
every answer UNCLEAR or unparseable -- is :attr:`PanelVerdict.NO_MAJORITY`,
never silently read as agreement either way. ``conviction`` is never
aggregated into one number: each model's own word is kept on the board,
per model (:mod:`tbot.llm.jev_trade_board`).

**Why there is still no separate "reason category" field on the wire** -- the
single-opinion version's own reasoning, unchanged by this revision: the model
boundary's closed vocabulary (``Direction``/``Conviction``/``Subject``/
``YesNo``) has no word that means "why", so repurposing an unrelated member to
stand in for one would be a silent semantic mismatch. ``verdict`` is the
closed-form opinion, ``conviction`` is the closed-form "how strong a read",
and nothing more rides on the wire.

WRITER / CYCLE: :mod:`tbot.llm.shadow`, in the sidecar process, inside the
same ``ARMED`` branch the real drive/news asks already run in, every pass.
READER / VISIBLE: the prompt built here is sent by
:func:`tbot.llm.council_client.post_council` (through the gate); the answer
is written, by the caller, onto :mod:`tbot.llm.jev_trade_board`.
RESTART: nothing here holds state. What actually stops a restart from
re-asking: :mod:`tbot.llm.jev_trade_board`'s own ``seen`` set of subjects
already on the board, read back and checked BEFORE any model is contacted
for a candidate -- the same mechanism the parameter council's own board
already relies on for its restart safety (``prior_by_key`` in
``Shadow._run_council``), not a call-key-based ledger dedup: the lighter
admission path council-style calls use (``gate.admit_council_call``) builds
its own ticket with an empty call key and never touches the spend ledger at
all (free models have no price to reserve against). :func:`panel_call_key_for`
still gives each (candidate, model) pair its own distinct key, mirroring
``Shadow._post_council``'s own call-key shape for consistency and
traceability in logs, but it is the board's ``seen`` check, not this key,
that this module relies on to make a restart safe.
"""

from __future__ import annotations

import datetime as dt
import hashlib
import json
import math
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from enum import StrEnum

from tbot.agents.schemas import Conviction, YesNo
from tbot.llm.decision import Choice
from tbot.llm.param_council import MIN_PANEL_ANSWERED

__all__ = [
    "CONVICTION_KEY",
    "MONEYNESS_ROUND_BP",
    "PROMPT_VERSION",
    "VERDICT_KEY",
    "PanelAnswer",
    "PanelVerdict",
    "TradeCandidateIn",
    "aggregate_panel",
    "build_panel_prompt",
    "build_state",
    "confidence_pct_for",
    "conviction_question",
    "moneyness_bp_for",
    "panel_call_key_for",
    "parse_panel_reply",
    "subject_for",
    "verdict_question",
]

PROMPT_VERSION = "jev-trade-panel-view-1"
"""Part of every call key. An edit to a question or to the state's shape is a
new version, so an old answer is never read as the new question's. Bumped
from the single-opinion version's ``"jev-trade-view-1"``: the questions and
the state are byte-identical, but the call path (a raw chat prompt through
the council's own lighter admission, never a ``DecisionRequest``) is not, and
a dated version string is cheap insurance against conflating the two eras of
this feature."""

MONEYNESS_ROUND_BP = 25
"""The distance from spot a candidate's strike sits at is rounded to this many
basis points before it is ever sent -- a redacted/rounded metric, never the
raw strike or spot (CLAUDE.md section 2's "what to send" list)."""

VERDICT_KEY = "verdict"
CONVICTION_KEY = "conviction"

_VERDICT_OPTIONS = {
    YesNo.YES.value: "the setup looks favorable to enter now",
    YesNo.NO.value: "the setup looks unfavorable to enter now",
    YesNo.UNCLEAR.value: "the metrics do not point one way",
}
_CONVICTION_OPTIONS = {
    Conviction.LOW.value: "a weak read, little separates this from noise",
    Conviction.MEDIUM.value: "a moderate read",
    Conviction.HIGH.value: "a strong, clear-cut read",
}


@dataclass(frozen=True, slots=True)
class TradeCandidateIn:
    """One candidate as the prompt may carry it: a strategy name, which side,
    and redacted/rounded metrics. No ``occ_symbol``, no strike, no spot, no
    quantity, no dollar figure of any kind -- there is no field here for any
    of them. Unchanged from the single-opinion version."""

    strategy: str
    right: str                    # "C" | "P"
    dte: int | None
    confidence_pct: int | None     # 0-100, rounded; None when not readable
    moneyness_bp: int | None       # rounded to MONEYNESS_ROUND_BP; +OTM / -ITM


@dataclass(frozen=True, slots=True)
class PanelAnswer:
    """One model's answer to one candidate on the panel path. ``verdict`` and
    ``conviction`` are ``None`` when that field could not be read from the
    reply -- never a guessed word, and never read as agreement.

    Mirrors :class:`tbot.llm.param_council.ParamCouncilAnswer`'s own
    "a parser bug must never look like agreement" discipline, represented as
    ``None`` rather than a borrowed REVIEW word: ``YesNo``/``Conviction`` --
    the CLAUDE.md section 3 closed vocabulary this feature was asked to reuse
    unchanged -- have no REVIEW member, and this module does not give them
    one just to carry a parse failure.
    """

    verdict: YesNo | None
    conviction: Conviction | None


class PanelVerdict(StrEnum):
    """What the panel concluded about one candidate, never a value a real
    order could read. See this module's own docstring for the full
    aggregation rule and why it is a new, locally-named enum rather than a
    reuse of ``tbot.llm.param_council.AggregateVerdict``'s own members."""

    FAVORABLE = "FAVORABLE"
    UNFAVORABLE = "UNFAVORABLE"
    NO_MAJORITY = "NO_MAJORITY"
    INSUFFICIENT_PANEL = "INSUFFICIENT_PANEL"
    """The same honest third state the parameter council already has for a
    panel too small to read either way -- fewer than
    ``tbot.llm.param_council.MIN_PANEL_ANSWERED`` answered, whatever they
    said."""


def confidence_pct_for(confidence: float | None) -> int | None:
    """0-100, rounded and clamped. ``None`` stays ``None`` -- unknown is not
    zero (CLAUDE.md section 2). Unchanged from the single-opinion version."""
    if (confidence is None or isinstance(confidence, bool)
            or not isinstance(confidence, (int, float)) or not math.isfinite(confidence)):
        return None
    return round(max(0.0, min(1.0, float(confidence))) * 100.0)


def moneyness_bp_for(right: str, strike: float | None, spot: float | None) -> int | None:
    """Basis points the strike sits from the spot, signed so positive always
    means out of the money and negative in the money, whichever side
    ``right`` is. ``None`` when either input is missing, not a finite number,
    or not strictly positive -- unknown is not zero. Unchanged from the
    single-opinion version."""
    if (strike is None or spot is None or isinstance(strike, bool) or isinstance(spot, bool)
            or not isinstance(strike, (int, float)) or not isinstance(spot, (int, float))
            or not math.isfinite(strike) or not math.isfinite(spot)
            or strike <= 0 or spot <= 0 or not isinstance(right, str) or not right):
        return None
    raw_bp = (float(strike) - float(spot)) / float(spot) * 10_000.0
    signed = raw_bp if right.strip().upper().startswith("C") else -raw_bp
    return round(signed / MONEYNESS_ROUND_BP) * MONEYNESS_ROUND_BP


def build_state(candidate: TradeCandidateIn) -> str:
    """The redacted state, as compact JSON data -- never prose, so a strategy
    name cannot open a new section or carry an instruction. Only the four
    fields :class:`TradeCandidateIn` actually has, and only when known.
    Unchanged from the single-opinion version."""
    doc: dict[str, object] = {
        "strategy": str(candidate.strategy)[:40],
        "right": "call" if str(candidate.right).strip().upper().startswith("C") else "put",
    }
    if candidate.dte is not None:
        doc["dte"] = int(candidate.dte)
    if candidate.confidence_pct is not None:
        doc["confidence_pct"] = int(candidate.confidence_pct)
    if candidate.moneyness_bp is not None:
        doc["moneyness_bp"] = int(candidate.moneyness_bp)
    return json.dumps(doc, ensure_ascii=True, separators=(",", ":"), sort_keys=True)


def verdict_question() -> Choice:
    return Choice(
        "Using only the metrics in the state -- there is no price, size, contract "
        "or account figure anywhere in it -- does this option trade's setup look "
        "favorable to enter now, unfavorable, or is there no clear read? Answer "
        "unclear if the metrics do not point one way.",
        dict(_VERDICT_OPTIONS))


def conviction_question() -> Choice:
    return Choice("How strong is that read: low, medium or high?", dict(_CONVICTION_OPTIONS))


def _enum_or_none(enum_cls: type[StrEnum], value: object) -> StrEnum | None:
    if not isinstance(value, str):
        return None
    try:
        return enum_cls(value)
    except ValueError:
        return None


def build_panel_prompt(candidate: TradeCandidateIn) -> str:
    """The redacted prompt sent to each panel model: the SAME state
    (:func:`build_state`) and the SAME two questions
    (:func:`verdict_question`, :func:`conviction_question`) the single-Jev-
    opinion version asked -- only the call path is new. Mirrors
    :func:`tbot.llm.param_council.build_prompt`'s shape (a redacted state, a
    plain instruction, an explicit closed-word list, "reply with exactly one
    JSON object and nothing else") because this prompt travels as a raw chat
    completion through :mod:`tbot.llm.council_client`, never as a
    :class:`~tbot.llm.decision.DecisionRequest`.
    """
    state = build_state(candidate)
    verdict = verdict_question()
    conviction = conviction_question()
    verdict_words = ", ".join(sorted(verdict.options))
    conviction_words = ", ".join(sorted(conviction.options))
    return (
        "A paper-trading options bot's own strategy put forward one option-trade "
        "candidate this cycle. You are one of a panel of free models asked "
        "independently for a read of it; your answer is logged only and can never "
        "place, size or alter any order.\n"
        f"State: {state}\n"
        "No price, strike, spot, account size or contract identifier is in the "
        "state above, and none should appear in your answer.\n"
        f"{verdict.instructions}\n"
        f"{conviction.instructions}\n"
        "Reply with exactly one JSON object and nothing else, with exactly these "
        "keys:\n"
        f'"{VERDICT_KEY}": one of {verdict_words}\n'
        f'"{CONVICTION_KEY}": one of {conviction_words}\n'
        "Use the single word only, nothing else, for each; do not restate this "
        "question.")


def parse_panel_reply(payload: object) -> PanelAnswer:
    """One model's raw (already-JSON-decoded) reply as a :class:`PanelAnswer`.

    Anything that is not exactly the documented shape -- not a JSON object, a
    missing key, a value outside the closed vocabulary -- leaves that field
    ``None``: never a guessed word, and never read as agreement. Mirrors
    :func:`tbot.llm.param_council.parse_reply`'s own per-field discipline.

    **A model may answer only a word this prompt actually offered it.**
    ``Conviction.NONE`` is a real member of the shared ``Conviction`` enum,
    but it is a sentinel this codebase's model layer uses elsewhere
    (``tbot.agents.schemas``' own ``NewsView``/``PanelView``/``DriveView``
    REVIEW paths) for "no conviction was read" -- never one of the three
    words :func:`conviction_question` actually offers (low/medium/high), so
    a panellist claiming it is read exactly like an unparseable answer, the
    same way :func:`tbot.llm.param_council.parse_reply` refuses a model that
    claims its own ``REVIEW`` word.
    """
    if not isinstance(payload, Mapping):
        return PanelAnswer(None, None)
    verdict = _enum_or_none(YesNo, payload.get(VERDICT_KEY))
    conviction = _enum_or_none(Conviction, payload.get(CONVICTION_KEY))
    if conviction is Conviction.NONE:
        conviction = None
    return PanelAnswer(
        verdict if isinstance(verdict, YesNo) else None,
        conviction if isinstance(conviction, Conviction) else None)


def aggregate_panel(answers: Sequence[tuple[str, PanelAnswer]]) -> PanelVerdict:
    """The panel's verdict for one candidate. See this module's own docstring
    for the full, stated reasoning; summarized here:

    ``answers`` is every model that ANSWERED (received a reply at all,
    however it parsed) -- never the count asked. Fewer than
    :data:`tbot.llm.param_council.MIN_PANEL_ANSWERED` is
    :attr:`PanelVerdict.INSUFFICIENT_PANEL`, whatever those answers said.
    Otherwise a strict majority (more than half of those who answered) of
    ``YesNo.YES`` verdicts is :attr:`PanelVerdict.FAVORABLE`, a strict
    majority of ``YesNo.NO`` is :attr:`PanelVerdict.UNFAVORABLE`; anything
    else -- a tie, a plurality short of a majority, every answer UNCLEAR or
    unparseable -- is :attr:`PanelVerdict.NO_MAJORITY`. A model whose verdict
    could not be read (``None``) counts toward "answered" but toward neither
    side's majority: it dilutes a majority exactly as an UNCLEAR answer does,
    and never manufactures one.
    """
    if len(answers) < MIN_PANEL_ANSWERED:
        return PanelVerdict.INSUFFICIENT_PANEL
    threshold = len(answers) // 2 + 1
    yes = sum(1 for _, answer in answers if answer.verdict is YesNo.YES)
    no = sum(1 for _, answer in answers if answer.verdict is YesNo.NO)
    if yes >= threshold:
        return PanelVerdict.FAVORABLE
    if no >= threshold:
        return PanelVerdict.UNFAVORABLE
    return PanelVerdict.NO_MAJORITY


def panel_call_key_for(subject: str, model_id: str) -> str:
    """Deterministic per (candidate, model) -- mirrors
    ``tbot.llm.shadow.Shadow._post_council``'s own
    ``f"council|...|{model.model_id}|..."`` call-key shape, for consistency
    and traceability in logs. **Not itself what makes a restart safe**: the
    council-style admission path (``gate.admit_council_call``) these calls go
    through builds its own ticket with an empty call key and never reserves
    against the spend ledger (see this module's own docstring, RESTART); the
    actual restart protection is the board's own ``seen`` set of subjects
    already asked about, checked before any model is contacted."""
    raw = f"jevtradepanel|{subject}|{model_id}|{PROMPT_VERSION}|1"
    return hashlib.sha256(raw.encode()).hexdigest()


def subject_for(strategy: str, occ_symbol: str, cycle_at: dt.datetime) -> str:
    """The LOCAL natural key: never sent on the wire (:func:`build_state`
    carries none of it), used only for the call key and the board's own entry
    id. Unchanged from the single-opinion version."""
    return f"trade|{strategy}|{occ_symbol}|{cycle_at.isoformat()}"
