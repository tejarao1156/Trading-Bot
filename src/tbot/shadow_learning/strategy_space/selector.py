"""The strategy-space selector: which one strategy side, if any, is bought this cycle.

Docs/strategy-space.md section 5 (the ranking) and section 7 steps 3 to 5 (when to stop). A pure
function of this cycle's fires, the evidence table and four facts about the account:

* nothing is bought unless the strategy space is enabled, its mode is ``act``, no strategy-space lot
  is open and the day's cap is not reached (a day's fires that could not be counted, because the fire
  log is unreadable, is said as that and never as a reached cap);
* of this cycle's fires only ELIGIBLE sides are kept. Option-tier eligibility outranks underlying-tier
  eligibility (money evidence beats direction evidence); within a tier the unit-free score
  ``mean/sd - z/sqrt(n)`` decides; a tie breaks on the signal's own strength (a fire with no strength
  is last), then on the strategy id and the side, so the same inputs always give the same pick;
* every refusal is a :class:`NoPick` with a plain reason, because a silent "no trade" makes a wiring
  fault look like a considered decision (CLAUDE.md section 3).

**Writer / cycle.** ``live.py``'s intents stage (group G3b) calls :func:`pick` once per cycle with the
fires ``evidence.table`` has a verdict for. **Reader / visible.** The pick becomes one order intent; the
reason of a :class:`NoPick` is published as ``selector.last_no_pick`` in ``view.json`` for the page.
**Restart.** Nothing is kept here; the caller passes the day's fire count from ``log.StrategySpaceLog``.
"""

from __future__ import annotations

import math
from collections.abc import Mapping, Sequence
from dataclasses import dataclass

from tbot.shadow_learning.strategy_space.types import Fire, SideEvidence, SideKey

__all__ = ["UNCOUNTABLE", "NoPick", "Pick", "pick", "rank"]

_TIER_ORDER = {"option": 0, "underlying": 1}

UNCOUNTABLE = 1 << 30
"""The day's fire count a caller passes when it could not count: the fire log's file is unreadable
(``log.StrategySpaceLog.fires_on``). Larger than any cap, so a caller that only compares it with the cap
still refuses; :func:`pick` says what it means instead of printing it as a count."""


@dataclass(frozen=True)
class Pick:
    """The one side to buy, with the evidence that earned it. ``rank`` is 1."""

    fire: Fire
    evidence: SideEvidence
    rank: int


@dataclass(frozen=True)
class NoPick:
    """No side is bought this cycle, and why, in a sentence a person can read."""

    reason: str


def _number(x: float | None) -> float | None:
    return float(x) if isinstance(x, (int, float)) and not isinstance(x, bool) \
        and math.isfinite(x) else None


def _sort_key(pair: tuple[Fire, SideEvidence]) -> tuple:
    fire, evidence = pair
    tier = _TIER_ORDER.get(evidence.tier or "", len(_TIER_ORDER))
    score = _number(evidence.score)
    strength = _number(fire.strength)
    return (tier,
            0 if score is not None else 1, -(score or 0.0),     # an ELIGIBLE row with no score is last
            0 if strength is not None else 1, -(strength or 0.0),
            fire.strategy_id, fire.side)


def rank(fires: Sequence[Fire], evidence: Mapping[SideKey, SideEvidence]
         ) -> list[tuple[Fire, SideEvidence]]:
    """This cycle's ELIGIBLE fires, best first. Everything else is dropped.

    Option tier before underlying tier, then score descending, then the fire's strength descending
    (``None`` last), then strategy id and side ascending. Neither argument is modified.
    """
    eligible = []
    for fire in fires:
        row = evidence.get((fire.strategy_id, fire.side))
        if row is not None and row.status == "ELIGIBLE":
            eligible.append((fire, row))
    return sorted(eligible, key=_sort_key)


def _best_refusal(fires: Sequence[Fire], evidence: Mapping[SideKey, SideEvidence]) -> str:
    """The non-eligible side closest to the sample floor, for the reason: the most trades first, then
    the better score, then the name."""
    rows = []
    for fire in fires:
        row = evidence.get((fire.strategy_id, fire.side))
        if row is None:
            row = SideEvidence(strategy_id=fire.strategy_id, side=fire.side, status="NO_EVIDENCE",
                               tier=None, units="", n=0, note="no evidence row for this side")
        rows.append(row)
    best = min(rows, key=lambda r: (-r.n, 0 if _number(r.score) is not None else 1,
                                    -(_number(r.score) or 0.0), r.strategy_id, r.side))
    detail = f": {best.note}" if best.note else ""
    return (f"{len(fires)} fire(s) this cycle, none eligible; best is {best.strategy_id} {best.side} "
            f"({best.status}, n={best.n}){detail}")


def pick(fires: Sequence[Fire], evidence: Mapping[SideKey, SideEvidence], *, enabled: bool,
         mode: str, open_lot: bool, fires_today: int, cap: int) -> Pick | NoPick:
    """Section 7 steps 3 to 5: the one side to buy this cycle, or why none.

    Refusals, in this order: not enabled; mode is ``shadow`` (or anything but ``act``); a
    strategy-space lot is open; the day's fires cannot be counted (``fires_today`` is
    :data:`UNCOUNTABLE`: the fire log is unreadable); the day's cap is reached; no fire this cycle;
    fires but none eligible (the reason names the best non-eligible side and its status). Otherwise the
    top of :func:`rank`.
    """
    if enabled is not True:
        return NoPick("the strategy space is not enabled (strategy_space_enabled is not true)")
    if mode == "shadow":
        return NoPick("mode is shadow: fires are tracked in the shadow book and never ordered")
    if mode != "act":
        return NoPick(f"mode is {mode!r}, not 'act': nothing is ordered")
    if open_lot:
        return NoPick("a strategy-space position is already open; one at a time")
    if fires_today >= UNCOUNTABLE:
        return NoPick("the strategy-space fire log is unreadable, so today's fires cannot be counted; "
                      "nothing is ordered until it is repaired")
    if fires_today >= cap:
        return NoPick(f"the day's strategy-space cap is reached ({fires_today} of {cap})")
    if not fires:
        return NoPick("no strategy fired this cycle")
    ranked = rank(fires, evidence)
    if not ranked:
        return NoPick(_best_refusal(fires, evidence))
    top_fire, top_evidence = ranked[0]
    return Pick(fire=top_fire, evidence=top_evidence, rank=1)
