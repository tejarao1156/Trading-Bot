"""The gate-first picker, in SHADOW (LONG-TERM-GATE-FIRST-SHADOW, wave 3, plan row 17, L-C3).

**The mistake it measures.** ``tbot.paper_trading.compute.long_term.pick_contract`` returns ONE contract:
the survivor of its own hard constraints closest to the target expiry and delta. It never applies R6, R9,
R14, R15, R16, R20, R21 or R2, so on 19 and 20 Nov 2026 287 of 302 and 290 of 315 cycles had that one pick
refused by a risk rule while a contract that passes may have sat one place down the list ("rank only what you
can buy", CLAUDE.md working practice). The operator's decision was "measured in shadow first": the live picker
is NOT changed. This module is the pure half of the measurement: what the bot would have picked had it taken
the first contract, in the live picker's OWN rank order, that passes every risk rule.

**What it is.** A walk over the alternatives to a refused live pick, judged by the same ``evaluate`` the live
decision used, on the live decision's own account state (the alternatives are alternatives to ONE decision, not
a sequence of orders, so one account state is the true basis). It is a fact about what the rules would allow,
not about what is good: the grade of the picked contract is a hindsight read of the option book, labelled so
(the end-of-day review).

**What it is not.** It places no order, builds no key and reads no venue. It never writes ``priced_candidates``,
``decisions``, ``errors``, a refusal row or a ``long_term_prediction`` row. It imports nothing that could place
or modify an order. ``tests/test_long_term_gate_first_cannot_reach_the_live_desk.py`` holds that, and holds
that the only module of the live desk that imports this one is ``tbot.engine`` (the one call) and
``tbot.app`` (the proposer's carrier and the recorder).

WRITER / CYCLE: ``app._long_term_intents`` builds the carrier (:class:`GateFirstAlternatives`) on the proposing
cycle; ``Engine._gate_first_look`` walks it after the entry loop and sets ``CycleResult.long_term_gate_first``;
``Application._record_shadow_loop`` writes it. READER / VISIBLE: the end-of-day review (L3-6) through
``tbot.paper_trading.learning.long_term_gate_first.gate_first_rows``; no page, no learner.
"""
from __future__ import annotations

import datetime as dt
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from typing import Any

__all__ = [
    "GATE_FIRST_DEADLINE_MARGIN_S",
    "GATE_FIRST_MAX_EXAMINED",
    "WALK_END_VALUES",
    "GateFirstAlternatives",
    "GateFirstLook",
    "WalkOutcome",
    "walk_alternatives",
]

GATE_FIRST_MAX_EXAMINED = 40
"""The most alternatives (after the live pick) one cycle evaluates. One ``evaluate`` is about 176 us, so the
cap bounds the work at a few milliseconds; the proposer ranks the live pick plus this many plus one more, to
tell the cap was the end of the list. A module constant, pinned by a test: not a setting."""

GATE_FIRST_DEADLINE_MARGIN_S = 1.0
"""The walk stops when less than this is left of the cycle's own deadline (``Engine.deadline_s``)."""

WALK_END_VALUES: tuple[str, ...] = ("skipped", "found", "exhausted", "cap", "deadline")
"""How a walk ended, and the only values the ``walk_end`` column holds. ``skipped``: the live pick was allowed,
so there was nothing to walk. ``found``: an alternative passed every rule. ``exhausted``: the ranked list ended.
``cap``: :data:`GATE_FIRST_MAX_EXAMINED` was reached and more survivors existed. ``deadline``: the cycle clock
stopped it. Without this a time stop would read as "nothing passed" (unknown is not zero)."""


@dataclass(frozen=True, slots=True)
class GateFirstAlternatives:
    """What the proposer hands the engine: the alternatives to this cycle's live ``long_term`` pick.

    ``intents`` are priced and tagged exactly as the live intent is (built with ``dataclasses.replace`` of it),
    best first, WITHOUT the live pick; at most :data:`GATE_FIRST_MAX_EXAMINED` + 1 of them (the extra one only
    says the cap was the end). ``ranked_total`` is how many contracts the picker ranked, the live pick included:
    a lower bound when the list was cut."""

    intents: tuple[Any, ...]
    ranked_total: int


@dataclass(frozen=True, slots=True)
class GateFirstLook:
    """One cycle's record: the live pick, and the first contract that would have passed every risk rule.

    Mirrors the columns of ``long_term_gate_first`` one for one. Every field that can be unknown IS ``None`` when
    it is: a quote age that was not measured is ``None`` and never 0, a flag the source never says is ``None``
    and never "not carried". ``first_allowed_occ`` ``None`` means no examined contract passed: read it with
    ``walk_end``."""

    cycle_at: dt.datetime
    market_date: dt.date
    direction: str | None
    live_occ: str
    live_allowed: bool
    live_refusing: str | None
    n_ranked: int | None
    n_examined: int
    first_allowed_occ: str | None
    first_allowed_rank: int | None
    first_allowed_ask: float | None
    first_allowed_quote_age_s: float | None
    walk_end: str
    first_allowed_book_tier: str | None = None
    first_allowed_carried: bool | None = None
    examined_blockers: dict[str, int] = field(default_factory=dict)


@dataclass(frozen=True, slots=True)
class WalkOutcome:
    """The result of :func:`walk_alternatives`. ``first`` is the index into the alternatives of the first one
    that passed, or ``None``; its rank is ``first + 2`` (the live pick is rank 1)."""

    first: int | None
    n_examined: int
    blockers: dict[str, int]
    walk_end: str


def walk_alternatives(alternatives: Sequence[Any], decide: Callable[[Any], Any], *,
                      may_continue: Callable[[], bool],
                      cap: int = GATE_FIRST_MAX_EXAMINED) -> WalkOutcome:
    """Evaluate ``alternatives`` in order until one is allowed, the cap, or the clock.

    ``decide(alt)`` returns an object with ``allowed`` and ``reason_codes`` (a ``RiskDecision``). It is the
    caller's ``evaluate`` bound to the live decision's context; this function owns no rule and no clock.
    ``may_continue()`` is asked before each evaluation. ``blockers`` counts, per rule code, the examined
    alternatives that rule refused (a contract refused by two rules counts for both).

    Pure apart from the two callables. A ``decide`` that raises propagates: the caller is the one place that
    catches (a fault writes no partial row)."""
    blockers: dict[str, int] = {}
    examined = 0
    for index, alt in enumerate(alternatives):
        if index >= cap:
            return WalkOutcome(None, examined, blockers, "cap")
        if not may_continue():
            return WalkOutcome(None, examined, blockers, "deadline")
        decision = decide(alt)
        examined += 1
        if decision.allowed:
            return WalkOutcome(index, examined, blockers, "found")
        for code in decision.reason_codes:
            blockers[code] = blockers.get(code, 0) + 1
    return WalkOutcome(None, examined, blockers, "exhausted")
