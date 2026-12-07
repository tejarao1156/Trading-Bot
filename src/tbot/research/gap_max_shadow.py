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

PART E, HIS CUSTOM SELL PRICE (family ``tp-gap-E1``, 7 Dec 2026; design: ``docs/audit/research/gap-max-part-e-2026-12-06.md`` section 8). He asked, 6 Dec 2026, 23:37:41 ET:
"it knows how big the gap is so that it can understand how good the swing is, right? Depending upon it, we can have a custom sell price." The practice copy sets, at
the buy, a take-profit target T from the size of the MACD gap (``HG_k`` = side x histogram / ATR14 of the same k-bars) and from RSI's distance from 50 (``RG_k`` = side x
(RSI14 - 50)) on the newest k-bar the bot HAD at the buy. The stop, the profit floor and the same-day sale are the live ones; only the target changes
(``evening_arms.replay(lot, overrides={"long_term_take_profit_fraction": T})``). Judged, K = 2: ``TG_HG5`` (the tercile of HG5, map UP: 10 / 15 / 20%) and ``TG_BOTH5`` (HG5
and RG5 together: 20% when both are high, 10% when both are low, else 15%). The other forms are descriptive: never judged, never ranked. An unknown reading sets the control's
15% and is counted. This family has its OWN count: it is never pooled with ``GM_*`` (a target arm and a peak-rung arm answer two questions; a combined arm would be a new
pre-registered test) and never with ``tp-shadow-A1``. The cut points were fitted by the research (R-G part E, ``out/E_cuts.json`` and ``out/E1b_hp_cuts.json``) on the TRAIN tape
F2 entries (4 Sep 2018 to 31 Dec 2022) on Sun 6 Dec 2026; they are pinned here and never refitted on live lots (a refit is a new tag). ATR14 is R-D's ``rd_lib.atr14``: the mean true
range of the last 14 k-bars of one continuous k-bar series (prior sessions then today); a test holds it equal to that formula. A changed cut point, map or tag is a new
``tp_version()`` and a new count. E3 (the fill-quality line) is descriptive only: what the spread cost on the real fills, never a saving.
"""
from __future__ import annotations

import datetime as dt
import hashlib
import json
from dataclasses import dataclass

__all__ = [
    "ALPHA",
    "BOTH_HIGH_T",
    "BOTH_LOW_T",
    "CONTROL_T",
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
    "TP_CUTS",
    "TP_DESCRIPTIVE",
    "TP_FAMILY",
    "TP_MAPS",
    "TP_TAG",
    "TP_TARGETS",
    "TP_T_MAX",
    "TP_T_MIN",
    "RungSpec",
    "TargetSpec",
    "gm_version",
    "rung",
    "target_spec",
    "tp_version",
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


# ----------------------------------------------------------------------------------------------------------------- Part E: his custom sell price
TP_TAG = "tp-gap-E1"
"""The tag of the target family. A changed cut point, map or form is a NEW tag (``tp-gap-E2``): it never moves this one."""
CONTROL_T = 0.15
"""The live take-profit (``long_term_take_profit_fraction``): the control, and the target an unknown reading sets."""
TP_T_MIN = 0.05
TP_T_MAX = 0.30
"""The setting's range. The live reader (``profile_from_config``) silently reads a value outside it as 0.15, so a target outside it is refused here."""
BOTH_HIGH_T = 0.20
BOTH_LOW_T = 0.10
"""``BOTH``: 20% when the gap and RSI are both in the high tercile, 10% when both are in the low tercile, else 15%."""

TP_MAPS: dict[str, tuple[float, float, float]] = {
    "UP": (0.10, 0.15, 0.20),
    "UPW": (0.05, 0.15, 0.30),
    "DOWN": (0.20, 0.15, 0.10),
}
"""The target for the (low, mid, high) tercile of a measure, as a fraction of the premium. UP is his reading (a bigger gap, a higher target); UPW is the wide one; DOWN is the sign check."""

TP_CUTS: dict[str, tuple[float, float]] = {
    "HG1": (0.059018177880196386, 0.20213444072240458),
    "HG5": (0.1453445252994383, 0.31449565586893),
    "HG10": (0.14837682757753054, 0.30218417648999585),
    "HG15": (0.10429214643009156, 0.2844826784231214),
    "HG30": (0.005244510004232578, 0.19851384803152325),
    "RG1": (13.187242834296976, 19.230396187020972),
    "RG5": (13.494084639506305, 20.483502947579556),
    "RG10": (9.969775058292, 18.950261445236777),
    "RG15": (7.375655785664977, 18.23941733110698),
    "RG30": (-0.82586314022955, 13.813498265874113),
    "HP1": (0.00018993323416308165, 0.0006118737359913476),
    "HP5": (0.0008859424241683535, 0.0024709056517866197),
    "HP15": (0.0011276514889620023, 0.0031714168080412414),
}
"""The 33rd and 67th percentiles of each measure over the TRAIN F2 entries (tape, 4 Sep 2018 to 31 Dec 2022), fitted by the research of 6 Dec 2026: ``HG*`` and ``RG*`` from
``out/E_cuts.json`` (``rg_e.py``), ``HP*`` from ``out/E1b_hp_cuts.json`` (``rg_e2.py``). A value at or under the first cut is the LOW tercile, at or under the second the MID, above it the HIGH one
(the research's ``<=``). Never refitted on live lots."""


@dataclass(frozen=True, slots=True)
class TargetSpec:
    """One target form. ``measure`` is ``HG``, ``RG``, ``HP`` (a map of one measure on ``k``), ``BOTH`` (HG and RG on ``k`` together) or ``FIXED`` (the constant ``fixed``)."""

    name: str
    measure: str
    k: int | None
    map: str | None
    judged: bool = False
    fixed: float | None = None


TP_TARGETS: tuple[TargetSpec, ...] = (
    TargetSpec("TG_HG5", "HG", 5, "UP", True),
    TargetSpec("TG_BOTH5", "BOTH", 5, "UP", True),
    TargetSpec("TG_HG1", "HG", 1, "UP"),
    TargetSpec("TG_HG10", "HG", 10, "UP"),
    TargetSpec("TG_HG15", "HG", 15, "UP"),
    TargetSpec("TG_HG30", "HG", 30, "UP"),
    TargetSpec("TG_RG1", "RG", 1, "UP"),
    TargetSpec("TG_RG5", "RG", 5, "UP"),
    TargetSpec("TG_RG10", "RG", 10, "UP"),
    TargetSpec("TG_RG15", "RG", 15, "UP"),
    TargetSpec("TG_RG30", "RG", 30, "UP"),
    TargetSpec("TG_HP1", "HP", 1, "UP"),
    TargetSpec("TG_HP5", "HP", 5, "UP"),
    TargetSpec("TG_HP15", "HP", 15, "UP"),
    TargetSpec("TG_BOTH1", "BOTH", 1, "UP"),
    TargetSpec("TG_BOTH15", "BOTH", 15, "UP"),
    TargetSpec("TG_HG5_UPW", "HG", 5, "UPW"),
    TargetSpec("TG_HG5_DOWN", "HG", 5, "DOWN"),
    TargetSpec("TG_T30", "FIXED", None, None, False, 0.30),
)
"""Every target form of the family ``tp-gap-E1``. ``TG_T30`` is one line, "not in tp-shadow-A1"; a fixed 10% and 20% are not repeated (A1 grades them)."""
TP_FAMILY = tuple(t.name for t in TP_TARGETS if t.judged)
"""The judged members (K = 2): ``('TG_HG5', 'TG_BOTH5')``. The 5-minute timeframe is chosen by rule (the middle of the gate's three), not by the results."""
TP_DESCRIPTIVE = tuple(t.name for t in TP_TARGETS if not t.judged)


def target_spec(name: str) -> TargetSpec:
    """The target form called ``name``; ``KeyError`` for a name that is not in the family."""
    for spec in TP_TARGETS:
        if spec.name == name:
            return spec
    raise KeyError(name)


def tp_version() -> str:
    """``tp`` plus the first 8 hex of a hash of every constant of the target family (tag, cut points, maps, forms, range) and of the judging rule: a changed one is a new version."""
    parts = {
        "tag": TP_TAG, "control": CONTROL_T, "range": [TP_T_MIN, TP_T_MAX], "both": [BOTH_LOW_T, BOTH_HIGH_T],
        "maps": {k: list(v) for k, v in TP_MAPS.items()}, "cuts": {k: list(v) for k, v in TP_CUTS.items()},
        "targets": [[t.name, t.measure, t.k, t.map, t.judged, t.fixed] for t in TP_TARGETS],
        "looks": list(LOOKS), "sessions": MIN_CLEAN_SESSIONS, "alpha": ALPHA, "first": FIRST_COUNTED_DAY.isoformat(),
    }
    return "tp" + hashlib.sha256(json.dumps(parts, sort_keys=True).encode()).hexdigest()[:8]
