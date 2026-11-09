"""The Jev trade-advisory view: one closed opinion of one candidate, no number
a model emits that could be read as a price, a size or a contract.

TRADE-ADVISORY, 8 Nov 2026 (the operator's own words are in
:mod:`tbot.llm.jev_trade_inputs`'s docstring). This mirrors
:mod:`tbot.llm.jev_view`'s own pattern as closely as the two questions allow:

* **Pure.** It builds the redacted state and the two questions. It sends
  nothing, constructs no client and reads no reply: the only module that
  sends is :mod:`tbot.llm.shadow`, through the gate.
* **Two closed questions, no free text, no number that is read as anything
  but a model's own recorded hypothesis.** ``verdict`` is a
  :class:`~tbot.llm.decision.Choice` over :class:`~tbot.agents.schemas.YesNo`
  (favorable / unfavorable / unclear); ``conviction`` is a
  :class:`~tbot.llm.decision.Choice` over
  :class:`~tbot.agents.schemas.Conviction` (low / medium / high). Both option
  vocabularies already exist in :data:`tbot.llm.decision.VOCABULARY` and
  ``DecisionClient`` refuses any option outside it, so there is no wire
  surface here for a third, invented word.

  **Why there is no separate "reason category" field on the wire**, even
  though the task that asked for this build suggested one as an example: the
  model boundary's closed vocabulary (``Direction``/``Conviction``/
  ``Subject``/``YesNo``) has no word that means "why" -- every member is
  about a headline's direction, a story's subject or a plain yes/no, never
  about a rubric of trade-setup objections. Repurposing an unrelated member
  (``Subject``, built for "whom a story is about") to stand in for "why" would
  be exactly the kind of silent semantic mismatch CLAUDE.md's honesty section
  exists to catch, so this ships with the two questions above instead:
  ``verdict`` is the closed-form opinion, ``conviction`` is the closed-form
  "how strong a read", and each answer's own confidence figure (the model's
  own 0-1 number, recorded and shown, never read by anything structural --
  CLAUDE.md section 3; the field that carries it is named, and that name is
  used, only inside :mod:`tbot.llm.decision` and :mod:`tbot.llm.shadow` --
  ``tests/test_llm_decision_client.py``) is the "and a confidence" part. A
  richer reason taxonomy, if one is wanted later, is new work on the model
  boundary's own vocabulary, not something to fake here.
* **Blind.** :class:`TradeCandidateIn` carries a strategy name, which side,
  and two redacted/rounded metrics -- never an ``occ_symbol``, a strike, a
  spot, a quantity or any dollar figure. There is no field on this type for
  any of them to begin with (``tests/
  test_jev_trade_advisory_cannot_reach_the_live_desk.py`` checks this by
  introspecting the dataclass, not by trusting this docstring).
* **Sent on ``Use.DRIVE``, deliberately not a new ``Use``.** Extending
  :data:`tbot.llm.budget.USE_SPECS` with a dedicated bucket was considered
  and rejected for this build: ``tests/test_llm_gate_budget.py`` pins the
  exact three-use budget dict by value in four places, so a fourth use is not
  an additive change there, and this feature's own ask volume is small enough
  (a handful of candidates a day, across four strategies) that sharing the
  opening drive's own view budget is an honest, stated trade-off rather than
  a hidden one: on a day the drive's own view asks have already spent
  ``cap_drive``, a trade-advisory ask is refused ``USE_CAP`` right alongside
  them, with a note on ``report.errors``, and nothing more happens -- never a
  retry, never a wait, and never anything a real order depends on. A
  dedicated ``Use.TRADE`` remains the cleaner long-term shape if this feature
  grows into the multi-model panel version; building it was out of scope for
  the single-Jev-opinion version this module is.

WRITER / CYCLE: :mod:`tbot.llm.shadow`, in the sidecar process, inside the
same ``ARMED`` branch the real drive/news asks already run in.
READER / VISIBLE: the request built here is read by ``DecisionClient``
(through the gate); the answer is written, by the caller, onto
:mod:`tbot.llm.jev_trade_board`.
RESTART: nothing here holds state; the deterministic call key
(:func:`call_key_for`) makes a re-ask after a restart refused by the spend
ledger as ``ALREADY_ASKED`` rather than sent twice.
"""

from __future__ import annotations

import datetime as dt
import hashlib
import json
import math
from dataclasses import dataclass

from tbot.agents.schemas import Conviction, YesNo
from tbot.llm.decision import Choice, DecisionRequest
from tbot.llm.hours import Use
from tbot.llm.pinned import PINNED

__all__ = [
    "CONVICTION_KEY",
    "JEV_MODEL_ID",
    "MONEYNESS_ROUND_BP",
    "PROMPT_VERSION",
    "VERDICT_KEY",
    "TradeCandidateIn",
    "build_request",
    "build_state",
    "call_key_for",
    "confidence_pct_for",
    "conviction_question",
    "moneyness_bp_for",
    "subject_for",
    "verdict_question",
]

JEV_MODEL_ID = "typesafe/jev-1.13-20260917"
"""The pinned (dated) id; see :mod:`tbot.llm.pinned`."""

PROMPT_VERSION = "jev-trade-view-1"
"""Part of every call key. An edit to a question or to the state's shape is a
new version, so an old answer is never read as the new question's."""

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
    of them."""

    strategy: str
    right: str                    # "C" | "P"
    dte: int | None
    confidence_pct: int | None     # 0-100, rounded; None when not readable
    moneyness_bp: int | None       # rounded to MONEYNESS_ROUND_BP; +OTM / -ITM


def confidence_pct_for(confidence: float | None) -> int | None:
    """0-100, rounded and clamped. ``None`` stays ``None`` -- unknown is not
    zero (CLAUDE.md section 2)."""
    if (confidence is None or isinstance(confidence, bool)
            or not isinstance(confidence, (int, float)) or not math.isfinite(confidence)):
        return None
    return round(max(0.0, min(1.0, float(confidence))) * 100.0)


def moneyness_bp_for(right: str, strike: float | None, spot: float | None) -> int | None:
    """Basis points the strike sits from the spot, signed so positive always
    means out of the money and negative in the money, whichever side
    ``right`` is. ``None`` when either input is missing, not a finite number,
    or not strictly positive -- unknown is not zero."""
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
    fields :class:`TradeCandidateIn` actually has, and only when known."""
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


def call_key_for(subject: str) -> str:
    """Deterministic, so a restart that tries the same candidate again is
    refused by the spend ledger as ``ALREADY_ASKED`` instead of sent twice."""
    raw = f"jevtrade|{subject}|{PROMPT_VERSION}|1"
    return hashlib.sha256(raw.encode()).hexdigest()


def subject_for(strategy: str, occ_symbol: str, cycle_at: dt.datetime) -> str:
    """The LOCAL natural key: never sent on the wire (:func:`build_state`
    carries none of it), used only for the call key and the board's own entry
    id."""
    return f"trade|{strategy}|{occ_symbol}|{cycle_at.isoformat()}"


def build_request(subject: str, state: str) -> DecisionRequest:
    """The decision request for one candidate."""
    return DecisionRequest(
        model=PINNED[JEV_MODEL_ID], use=Use.DRIVE, call_key=call_key_for(subject),
        state=state, questions={VERDICT_KEY: verdict_question(),
                                CONVICTION_KEY: conviction_question()},
        prompt_version=PROMPT_VERSION, attempt=1)
