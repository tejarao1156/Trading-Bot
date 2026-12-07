"""The practice copy of "sell at the MACD gap's maximum": a watch-only exit, graded each evening beside the live exit (GAP-MAX-SHADOW, 7 Dec 2026).

THE QUESTION. He asked to see what would happen if the bot sold a ``long_term`` lot when the MACD histogram (the "gap") reaches its maximum and starts to shrink
("not just 1 minute graph, it has to look at 5, 10, 15, everything"). The research of 6 Dec 2026 (``docs/audit/research/gap-max-practice-copy-2026-12-06.md``, R-G,
family C) found that on 1 and 5 minutes the rung cuts winners and is worse than the live exit on every sample; on 15 and 30 minutes it seldom fires. That history is
in sample and is not his live exit. This module runs the rung as a PRACTICE COPY from Mon 7 Dec 2026: every evening, for every ``long_term`` lot, it replays the live
exit with ONE more exit (the earlier wins) and prints what the practice would have made beside what the live exit made. Nothing here sells anything.

WHAT THE RUNG IS. ``x_t = side x MACD histogram`` of the k-minute bar ``t`` (side +1 for a call, -1 for a put). **P1**, "the first peak": the first decision bar ``t``
with ``x_t < x_(t-1)`` and ``x_(t-1) >= x_(t-2)`` (a local peak at ``t-1``, confirmed by one lower bar). Only k-bars that END after the fill are decision bars; the
reference bar is the newest k-bar that had ended at the fill. A bar whose histogram is unknown (an indicator still in warm-up, or a bar the bot could not read) never
fires and is never read as zero. The rung's instant is the instant the bot HAD that reading (``known_at``), never the bar's end when the bar was final later.

THE FAMILY (fixed here, before any session it judges). ``GM_ALL``: the gap has peaked on ALL of 1, 5 and 15 minutes (the instant is the LATEST of the three first
peaks; no peak on one of them: no rung). ``GM_5``: the first peak on 5 minutes. These two are the family K = 2 and the only members that are judged. ``GM_1``,
``GM_10``, ``GM_15``, ``GM_30`` and ``GM_5P`` (the rung fires only when the lot is in profit at that point) are DESCRIPTIVE lines: never judged, never ranked.
Mode ADD only: every live exit stays and the earlier one wins. ALONE (the rung with no stop) is NOT built: its worst trade on the tape is -409 to -1,210 bp.
A later family of rungs (a custom target from the size of the gap, a sell-price enhancement) is a NEW family under its own tag; it never changes this tag.

THE PRE-REGISTERED JUDGING RULE (committed 7 Dec 2026 before the first session it judges; changing any constant is a new ``RULE_TAG``, a new ``gm_version()`` and a
new count). Unit: a ``long_term`` lot opened from Mon 7 Dec 2026 on the Webull venue, replayed completely, whose recomputed histogram equals the one the bot
wrote on the order (parity). Looks at 30 and 60 independent windows, which must lie on 15 clean sessions (not degraded, the host clock read ok). One-sided alpha 0.025
a look; Holm over K = 2 with p = 1 for a member that has no p-value. "Helps" needs: the mean paired difference past zero after Holm on the next fill; the same sign on
the deciding-bid fill; losses, the worst lot and the worst day no worse; the bound holds with each session left out, in each half, without the largest lot, and on the lots
the rules sold (his hand Sells apart). "Hurts" is the mirror. A pass is a PROPOSAL for his word and changes nothing live. Insufficient evidence prints "not read yet".

Offline research code: not loaded by the bot, no order, no setting, no schema, no write (the review script writes the day files). Reads: the bot's own bar files (each
final minute bar with the instant it became final) and a bounded tail of its log. Hindsight on recorded fresh bids, one a cycle: a replay is not a fill model.
Not claimed: any edge. The history says the rung loses money on 1 and 5 minutes and seldom fires on 15 and 30; the most likely result is "no pass" (R-G section 7).
"""
from __future__ import annotations

import datetime as dt
import hashlib
import json
from dataclasses import dataclass

__all__ = [
    "ALPHA",
    "DESCRIPTIVE",
    "FAMILY",
    "FIRST_COUNTED_DAY",
    "FRESH_AGE_S",
    "GATE_TIMEFRAMES",
    "LOOKS",
    "MIN_CLEAN_SESSIONS",
    "PARITY_TOLERANCE",
    "REASON_PREFIX",
    "RULE_TAG",
    "RUNGS",
    "TIMEFRAMES",
    "RungSpec",
    "gm_version",
    "rung",
]

RULE_TAG = "gm-rules-1"
"""The tag of this family of rungs and of its walk. Bumped by hand when the walk's own logic changes; a later family of rungs gets its own tag and never moves this one."""
TIMEFRAMES = (1, 5, 10, 15, 30)
"""The minutes of the bars the histogram is read on (the gate's ``DISPLAY_TIMEFRAMES``)."""
GATE_TIMEFRAMES = (1, 5, 15)
"""The three timeframes of the F2 gate: ``GM_ALL`` needs a peak on all of them."""
REASON_PREFIX = "gm_gap_peak_"
"""The exit reason of the practice rung is this prefix and the rung's name in lower case. It never starts with ``long_term_``, so no ledger view takes it for a real exit."""
FRESH_AGE_S = 30.0
"""A path point is fresh for the rung when its quote is at most this old (the exits' own bound)."""
PARITY_TOLERANCE = 1e-9
"""The recomputed histogram equals the one on the order when it differs by at most this, relative to ``max(1, |value|)``."""

LOOKS = (30, 60)
"""The two pre-registered looks, in independent windows."""
MIN_CLEAN_SESSIONS = 15
"""The judged windows must lie on this many clean sessions."""
ALPHA = 0.025
"""One-sided alpha at each look; Holm runs over the K = 2 family."""
FIRST_COUNTED_DAY = dt.date(2026, 12, 7)
"""Lots opened before this day are history: never counted."""


@dataclass(frozen=True, slots=True)
class RungSpec:
    """One practice rung. ``kind`` is ``one`` (the first peak on ``ks[0]``) or ``all`` (the latest of the first peaks on every k of ``ks``); ``require_profit`` makes the rung fire only when the bid is above the price paid."""

    name: str
    kind: str
    ks: tuple[int, ...]
    require_profit: bool = False
    judged: bool = False


RUNGS: tuple[RungSpec, ...] = (
    RungSpec("GM_ALL", "all", GATE_TIMEFRAMES, False, True),
    RungSpec("GM_5", "one", (5,), False, True),
    RungSpec("GM_1", "one", (1,)),
    RungSpec("GM_10", "one", (10,)),
    RungSpec("GM_15", "one", (15,)),
    RungSpec("GM_30", "one", (30,)),
    RungSpec("GM_5P", "one", (5,), True),
)
"""Every rung of the family ``gm-rules-1``. A new rung is a new family."""
FAMILY = tuple(r.name for r in RUNGS if r.judged)
"""The judged members (K = 2). ``('GM_ALL', 'GM_5')``."""
DESCRIPTIVE = tuple(r.name for r in RUNGS if not r.judged)


def rung(name: str) -> RungSpec:
    """The rung called ``name``; ``KeyError`` for a name that is not in the family."""
    for spec in RUNGS:
        if spec.name == name:
            return spec
    raise KeyError(name)


def gm_version() -> str:
    """``gm`` plus the first 8 hex of a hash of every constant that defines a rung and of the judging rule: a changed definition is a new version, and the count restarts."""
    parts = {
        "tag": RULE_TAG, "timeframes": list(TIMEFRAMES), "gate": list(GATE_TIMEFRAMES), "prefix": REASON_PREFIX, "fresh": FRESH_AGE_S,
        "parity": PARITY_TOLERANCE, "looks": list(LOOKS), "sessions": MIN_CLEAN_SESSIONS, "alpha": ALPHA, "first": FIRST_COUNTED_DAY.isoformat(),
        "rungs": [[r.name, r.kind, list(r.ks), r.require_profit, r.judged] for r in RUNGS],
    }
    return "gm" + hashlib.sha256(json.dumps(parts, sort_keys=True).encode()).hexdigest()[:8]
