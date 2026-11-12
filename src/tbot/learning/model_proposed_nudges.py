"""A model's own parameter-tuning nudge -- propose, validate, never apply directly
(CLAUDE.md section 3/5, MODEL-SOURCED-NUDGE, 9 Nov 2026).

The operator's own confirmed scope, this session: a model may propose a new value ONLY for
an existing, already-whitelisted tunable key (``tbot.learning.tier_promotion.TUNABLE_KEYS``)
-- it may never invent a new parameter and never propose removing a safety check, and its
proposed value must clear two gates before it counts for anything: a bounds check (the exact
``tbot.storage.config_table.BOUNDS`` table every other door already uses) and a real sandbox
test against real market data (``tbot.learning.parameter_candidates``'s own counterfactual
testing) -- never applied on the model's reasoning alone. Shadow strategies auto-apply once
real evidence clears the EXISTING 5-trade floor (``tbot.shadow_learning.learning.shadow_auto_promotion``); the
only thing this module changes is that a proposal's *source* can now be a model instead of
only ``tbot.learning.parameter_tuner.propose_nudge``'s own statistical method. ``long_term``
(the one strategy placing real paper orders) never auto-applies, regardless of evidence or
source -- see "The long_term exclusion" below.

**This module is the exact template `tbot.shadow_learning.learning.model_proposed_books` already
established, adapted for a parameter nudge instead of a Strategy Lab book.** That module's
own docstring states the principle this one follows identically: "the model writes rules, the
engine computes results, and the two must not blur" -- here, "the model proposes a NUMBER for
an already-approved knob, the engine (the bounds check, the evidence floor, the dead zone, and
later the real sandbox test) decides whether it counts for anything." :func:`validate_model_
nudge` never clamps a value into range and never guesses a missing one -- it returns either
the SAME :class:`tbot.learning.parameter_tuner.Proposal` type a measured nudge already
produces, or a :class:`RejectedNudge` with a stated reason, mirroring :class:`tbot.learning.
model_proposed_books.RejectedProposal` exactly.

**This module imports no part of the model layer.** :class:`NudgeProposal` below is a plain,
frozen dataclass of built-in types (str/float) -- not a ``tbot.llm`` answer type or anything
else sealed to ``tbot.llm``/``tbot.agents`` (``tests/test_model_layer_import_boundary.py``'s
``MODEL_ONLY_NAMES``). Whatever process actually asks a model (the natural seam is ``tbot.llm.
param_council``'s own per-proposal review pass, per the research that preceded this build;
NOT wired up by this build -- see "What this build does not wire" below) extracts plain values
from its own typed answer and calls :func:`validate_model_nudge` with them; the extraction
happens entirely on the model-layer side of that boundary, never here. Proven, not just
claimed: ``tests/test_model_proposed_nudges_cannot_reach_the_live_desk.py``.

**The evidence floor is the SAME 20 trades a measured nudge already has to clear
(``parameter_tuner.MIN_TRADES_TO_PROPOSE``), not a lower number.** The research that preceded
this build flagged this as an open question for the operator ("should a model-sourced
proposal need a HIGHER bar precisely because nothing computed it from the data the way
``propose_nudge`` does?") and did not resolve it. This build resolves it conservatively,
pending an explicit operator decision: a model is not exempt from the evidence requirement a
measured nudge already has to clear, and the safe default when a question is genuinely open
is the number already reviewed and shipped, not a new, unreviewed one. Reported explicitly in
this build's own report as a judgement call, not asserted as settled.

**One write path, not two.** :func:`record_model_nudge` calls
:func:`tbot.learning.parameter_tuner.record_proposal` -- the SAME function
``run_nightly_proposals`` already calls for a measured nudge -- with ``source="model"``,
rather than writing its own row against ``strategy_parameter_proposal``. A model-sourced
proposal therefore lands in the IDENTICAL table, in the IDENTICAL shape, as a measured one (one
new nullable column, ``source``, distinguishes the two -- see ``tbot.storage.db._migrate_v13``)
and flows through :mod:`tbot.learning.parameter_candidates`'s real sandbox test and
:mod:`tbot.shadow_learning.learning.shadow_auto_promotion`'s nightly evaluation completely unchanged: neither
of those two modules reads or cares about ``source`` at all. This is the actual extension
seam the research identified, applied directly rather than re-derived: "a model-sourced
proposal that lands in this same table, in this same shape, flows through candidate testing
and auto-promotion completely unchanged."

**The long_term exclusion.** This module does not special-case ``long_term`` at all --
deliberately, because the exclusion belongs entirely to :mod:`tbot.learning.
shadow_auto_promotion`, which already enforces it three independent ways for EVERY proposal
in ``strategy_parameter_proposal`` regardless of how it got there: (1) :data:`tbot.learning.
shadow_auto_promotion.SHADOW_STRATEGIES` is computed as ``frozenset(TUNABLE_KEYS) -
{"long_term"}``, so its evaluation loop never once considers a ``long_term`` row, model-sourced
or not; (2) a runtime ``AssertionError`` immediately before any settings write, checking the
exact strategy name; (3) that module's own source never imports anything under
``tbot.paper_trading.compute.long_term`` et al., checked by an AST import-closure test. A model MAY propose
a nudge for one of ``long_term``'s own three tunable keys (``long_term_stop_fraction``,
``long_term_take_profit_fraction``, ``long_term_target_dte``) through THIS module -- that is
in scope, per the operator's own confirmed words ("a model may propose a new value ONLY for an
existing, already-whitelisted tunable key") -- and :mod:`tbot.learning.parameter_candidates`'s
own ``long_term`` candidate handler will test it exactly as it tests any other ``long_term``
proposal (see the separate ``_run_parameter_candidates`` wiring fix, same build). What a
model-sourced ``long_term`` proposal can NEVER do, structurally, is auto-apply: it still needs
the operator's explicit approval (Phase 4 of the already-approved, not-yet-built plan in
``docs/SESSION-STATUS-2026-11-06.md``), the same as a measured ``long_term`` proposal already
does, because the exclusion lives downstream of THIS module and does not know or care where a
proposal came from.
``tests/test_model_sourced_long_term_nudge_cannot_auto_apply.py`` proves this end to end: a
model-sourced ``long_term`` proposal is written through this module, ``shadow_auto_promotion.
evaluate_candidates`` is run against it, and the outcome is confirmed to never apply it.

**What this build does not wire.** Per the research that preceded this build, the natural
seam for actually ASKING a model is ``tbot.llm.param_council``'s existing per-proposal review
pass: ask the same 5-angle panel to also optionally propose its own alternative value, as one
more closed-vocabulary field alongside the existing ``verdict``/``category``/``severity``/
``reason``. That wiring -- which model to ask, how its structured reply is extracted into a
:class:`NudgeProposal` -- is NOT built here, the same honest "ships real, tested infrastructure
that produces nothing actionable yet, because what it needs is not ready" pattern
``tbot.shadow_learning.learning.model_proposed_books`` (zero live proposals, no sidecar credential) and
``tbot.learning.parameter_tuner`` (four of nine keys still ``Insufficient`` by design) already
established in this repository. This module is complete and fully tested on its own terms --
every one of its code paths is exercised directly by its own test suite -- it simply has no
live caller yet.
"""
from __future__ import annotations

import datetime as dt
import sqlite3
from dataclasses import dataclass

from tbot.learning import parameter_tuner
from tbot.learning.parameter_tuner import DEAD_ZONE_FRACTION, Insufficient, Proposal
from tbot.learning.shadow import independent_rows
from tbot.learning.tier_promotion import TUNABLE_KEYS, strategy_outcomes_since_version
from tbot.storage.config_table import BOUNDS

__all__ = [
    "MIN_TRADES_TO_PROPOSE",
    "NudgeProposal",
    "RejectedNudge",
    "record_model_nudge",
    "validate_model_nudge",
]

MIN_TRADES_TO_PROPOSE = parameter_tuner.MIN_TRADES_TO_PROPOSE
"""The SAME floor a measured nudge already has to clear (20 -- see
``parameter_tuner.MIN_TRADES_TO_PROPOSE``'s own docstring for the noise-band numbers behind
it), re-exported rather than re-declared so the two can never silently drift apart. See this
module's own docstring for why this is the conservative default pending an explicit operator
decision, not a settled answer."""


@dataclass(frozen=True, slots=True)
class NudgeProposal:
    """A model's answer, already extracted to plain values by its caller.

    Every field is a built-in type -- the same closed shape
    ``tbot.shadow_learning.learning.model_proposed_books.BookProposal`` has, for the same reason: no field
    here can hold a price, a size, a contract symbol or a fill.
    """

    strategy: str
    key: str
    proposed_value: float
    reasoning: str
    """The model's own stated justification. Logged (by whatever records a
    :class:`RejectedNudge` or a :class:`tbot.learning.parameter_tuner.Proposal`'s own
    row -- this module itself does not persist ``reasoning`` anywhere, since
    ``strategy_parameter_proposal`` has no column for it), never parsed for a number."""


@dataclass(frozen=True, slots=True)
class RejectedNudge:
    """Why a model's proposal was refused, stated rather than discarded -- mirrors
    ``tbot.shadow_learning.learning.model_proposed_books.RejectedProposal`` exactly."""

    strategy: str
    key: str
    reason: str


def _dead_zone_floor(key: str) -> float:
    lo, hi = BOUNDS[key]
    return DEAD_ZONE_FRACTION * (hi - lo)


def validate_model_nudge(conn: sqlite3.Connection, proposal: NudgeProposal, *,
                         current_value: float) -> Proposal | RejectedNudge:
    """Turn ``proposal`` into a real :class:`tbot.learning.parameter_tuner.Proposal`, or
    refuse it with a stated reason. Never clamps a value into range and never guesses a
    missing one -- CLAUDE.md section 3: "a parse failure is never a trade."

    Checked in order, each one a reason this module's docstring explains in full:

    1. ``strategy`` must be in :data:`tbot.learning.tier_promotion.TUNABLE_KEYS`, and
       ``key`` must be one of that strategy's own whitelisted keys. A key or strategy outside
       it is rejected, never coerced to the nearest valid one.
    2. The evidence floor: at least :data:`MIN_TRADES_TO_PROPOSE` independent,
       point-in-time-gated trades for this strategy since its current parameter version
       began -- the EXACT same cut :func:`tbot.learning.parameter_tuner.propose_nudge` uses,
       never re-derived.
    3. ``proposed_value`` must be inside ``tbot.storage.config_table.BOUNDS[key]`` -- the
       exact same bounds a measured nudge's own clamp already respects.
    4. The dead zone: a nudge smaller than :data:`tbot.learning.parameter_tuner.
       DEAD_ZONE_FRACTION` of the key's own allowed range is rejected the same way a measured
       nudge inside the dead zone already is -- a model proposing a change too small to
       matter is not more informative than a statistic proposing one.

    On success, ``measured_target`` is set equal to ``proposed_value`` -- there is no
    separate "measured" number for a model-sourced proposal, stated plainly here rather than
    inventing a fake one (mirrors this build's own research note on the same point).
    """
    if proposal.strategy not in TUNABLE_KEYS:
        return RejectedNudge(
            proposal.strategy, proposal.key,
            f"strategy {proposal.strategy!r} is not one of {sorted(TUNABLE_KEYS)}")
    if proposal.key not in TUNABLE_KEYS[proposal.strategy]:
        return RejectedNudge(
            proposal.strategy, proposal.key,
            f"key {proposal.key!r} is not one of {proposal.strategy}'s own whitelisted keys "
            f"({TUNABLE_KEYS[proposal.strategy]})")

    rows = strategy_outcomes_since_version(conn, proposal.strategy)
    graded = [r for r in rows if r.resolution in ("WIN", "LOSS")]
    independent = independent_rows(graded)
    n = len(independent)
    if n < MIN_TRADES_TO_PROPOSE:
        return RejectedNudge(
            proposal.strategy, proposal.key,
            f"only {n} independent trade(s); needs {MIN_TRADES_TO_PROPOSE} -- a model's own "
            f"proposal is not exempt from the evidence floor a measured nudge already has "
            f"to clear")

    lo, hi = BOUNDS[proposal.key]
    if not lo <= proposal.proposed_value <= hi:
        return RejectedNudge(
            proposal.strategy, proposal.key,
            f"proposed_value={proposal.proposed_value!r} is outside the bound [{lo}, {hi}] "
            f"for {proposal.key!r} -- a model may propose inside the reviewed range, never "
            f"a wider one, and this is refused rather than clamped into it")

    if abs(proposal.proposed_value - current_value) < _dead_zone_floor(proposal.key):
        return RejectedNudge(
            proposal.strategy, proposal.key,
            f"the proposed change ({proposal.proposed_value - current_value:+.4f}) is "
            f"smaller than the dead zone ({_dead_zone_floor(proposal.key):.4f}); not "
            f"proposing a change too small to matter")

    return Proposal(strategy=proposal.strategy, key=proposal.key,
                    current_value=current_value, proposed_value=proposal.proposed_value,
                    measured_target=proposal.proposed_value, independent_n=n)


def record_model_nudge(conn: sqlite3.Connection, proposal: NudgeProposal, *,
                       current_value: float, now: dt.datetime) -> Proposal | RejectedNudge:
    """Validate ``proposal`` and write the outcome through
    :func:`tbot.learning.parameter_tuner.record_proposal` with ``source="model"`` --
    the ONE write path this module ever uses, never a second, divergent one (module
    docstring, "one write path, not two").

    A refused proposal is still recorded, as an :class:`tbot.learning.parameter_tuner.
    Insufficient` row with the rejection's own reason -- CLAUDE.md section 2: unknown is not
    zero, and a refusal is not a non-event. ``independent_n`` on a refused row is ``0`` when
    the refusal happened before the evidence count was known (an invalid strategy/key or an
    out-of-bounds value); the real count when the refusal was the evidence floor itself.
    """
    if now.tzinfo is None:
        raise ValueError("record_model_nudge: now must be tz-aware")
    outcome = validate_model_nudge(conn, proposal, current_value=current_value)
    if isinstance(outcome, Proposal):
        parameter_tuner.record_proposal(conn, outcome, now=now, source="model")
        return outcome
    independent_n = 0
    if (proposal.strategy in TUNABLE_KEYS
            and proposal.key in TUNABLE_KEYS.get(proposal.strategy, ())):
        rows = strategy_outcomes_since_version(conn, proposal.strategy)
        graded = [r for r in rows if r.resolution in ("WIN", "LOSS")]
        independent_n = len(independent_rows(graded))
    insufficient = Insufficient(proposal.strategy, proposal.key, independent_n, outcome.reason)
    parameter_tuner.record_proposal(conn, insufficient, now=now, source="model")
    return outcome
