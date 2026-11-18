"""The pre-registration: rules, tests, error rates and session lists, hashed before any data is
bought (LEARNING-LOOP T2.3, 18 Nov 2026; plan sections 3-4, registers R3c-B3, R3c-B4 and R3c-S).

**What is registered.** One record, in canonical JSON, with one SHA-256 over it:

* the registered rule versions and their hashes, and for each rule which evidence lists apply to
  it (R3c-B4: a rule that holds overnight longer than 10 sessions reads "list C not applicable",
  in the plain words of ``gates.OVERNIGHT_NO_LIST_C``);
* the tests and their error rates, read from the constants the stage gates run on (S2 Holm 0.10
  across at most 3 frozen rules, S6 at 0.05/14 with at most 14 judgements, the S5 futility rule and
  safety net, the canary), never typed a second time: :func:`drift_from_code` says when the code
  has moved from what was registered;
* the session lists. Lists A and B are single sessions of April 2023 - August 2026, list C is three
  blocks of 10 consecutive sessions.

**How the lists are drawn.** No random-number generator. A session's key is the SHA-256 of
``salt|kind|date|cell`` read as an integer, and a cell is ``year|quartile``. The quartile is that of
the session's own prior-20-session realised volatility against the cuts of the whole eligible frame.

* *Eligible* sessions are the exchange sessions of the window that are not held, not studied, not
  seen data, not known unusable, and have a volatility reading. A held or studied session is never
  drawn, and the reason is counted by name.
* *List C is drawn first* (a block has no overlap with another list): the three blocks are placed
  over the years in proportion to months (Hamilton's largest remainder), each in a different
  volatility quartile (the order of the quartiles is a hash), each a run of 10 consecutive eligible
  sessions starting in its cell, at least 30 sessions from another block (its own 10 and the 20
  sessions whose volatility is its stratum).
* *Lists A and B* take what list C left. The list size is apportioned over the years in proportion to
  months, then over the four quartiles of each year in equal shares, each by the same capped
  largest-remainder method (a cell cannot give more than half of what it holds, so both lists can
  have it). Within a cell the sessions are sorted by key; positions 0, 2, 4 ... go to list A and
  1, 3, 5 ... to list B, so the lists are disjoint and each is a random subset of the cell.
* *Replacement* is outcome-blind: the next ``quota`` sessions of the same cell and half, in the same
  order, are registered as a reserve. A session that cannot be bought or read is replaced by the
  next one of its cell and half, never by one chosen after looking at any result.

**What is not claimed.** This module decides nothing about any rule. A pre-registration makes a later
result readable; it does not make a rule better. The tape (Nasdaq prints) is used only to place
sessions in volatility cells and no outcome is computed from it. The record proves the ORDER of
registrations and purchases (``prereg_store``); a wall-clock time written on it is this machine's
word, and no clock outside the machine vouches for it.
"""
from __future__ import annotations

import datetime as dt
import hashlib
import math
import statistics
from collections import defaultdict
from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass
from fractions import Fraction
from itertools import pairwise
from typing import Any

from tbot.shadow_learning.rules import schema as sc
from tbot.shadow_learning.rules import stats
from tbot.shadow_learning.rules.research import gates, stage_engine

__all__ = [
    "C_BLOCKS", "C_BLOCK_SESSIONS", "C_GAP_SESSIONS", "FORMAT", "FRAME_FIRST", "FRAME_LAST",
    "KNOWN_UNUSABLE", "LIST_SIZE_AB", "NO_VOLATILITY", "RV_WINDOW", "SALT", "SEEN_FIRST",
    "SEEN_LAST", "SEEN_REASON", "SPLIT_SUSPECT", "SUSPECT_RETURN", "DrawError", "FrameSession",
    "apportion", "build_content", "content_sha256", "drift_from_code", "list_members",
    "list_sessions", "lists_sha256", "months_by_year", "purchase_order", "rule_entries",
    "rule_entry", "tests_block", "tests_sha256",
]

FORMAT = 1
TASK = "LEARNING-LOOP T2.3"

FRAME_FIRST = dt.date(2023, 4, 1)
FRAME_LAST = dt.date(2026, 8, 31)
"""The window of lists A, B and C: April 2023 to August 2026 (plan T2.3)."""
SEEN_FIRST = dt.date(2026, 8, 24)
SEEN_LAST = dt.date(2026, 11, 13)
"""The 59 consecutive sessions the plan labels seen data (24 Aug - 13 Nov 2026). It reaches into the
window's last week, and those sessions are never drawn."""
SEEN_REASON = "seen data: one of the 59 consecutive sessions 24 Aug - 13 Nov 2026 (plan T2.3)"
KNOWN_UNUSABLE = {
    dt.date(2024, 1, 16): "unusable: the vendor's definition file for the day is header-only (T2.1)",
    dt.date(2024, 8, 5): "unusable: the vendor's definition file for the day is header-only (T2.1)",
}
"""Days whose definition files hold no rows: no contract can be named, so no session can be bought
(plan T2.1). They are left out of the frame, by name."""

LIST_SIZE_AB = 80
"""Sessions in each of lists A and B: "80 or more a list" (plan T2.4 row 3)."""
C_BLOCKS = 3
C_BLOCK_SESSIONS = gates.LIST_C_BLOCK_SESSIONS
C_GAP_SESSIONS = 20
"""Blocks start at least ``C_BLOCK_SESSIONS + C_GAP_SESSIONS`` sessions apart: the 20 sessions that
give a block's volatility cell are never part of another block."""
RV_WINDOW = 20
SPLIT_SUSPECT = 0.45
"""A close-to-close log return larger than this in a session's window is read as an unadjusted split
(TSLA's largest real day is about 0.2; a 3-for-1 split is 1.1): the session gets no reading."""
RV_DECIMALS = 10
"""Volatilities are rounded to this many places before any cut, so a change in the 14th place moves
no session between quartiles and the hash does not depend on a platform's last float bit."""

SALT = "learning-loop|T2.3|pre-registration|2026-11-18"
"""Fixed in this file before any list was drawn. A second registration with another salt is a second
draw: it can only be written while nothing has been bought (``prereg_store``)."""

NO_VOLATILITY = ("no volatility reading: a close is missing or in conflict in the 21 sessions "
                 "before it")
SUSPECT_RETURN = ("no volatility reading: a one-day return over 45% in the prior 20 sessions "
                  "(an unadjusted split?)")

RV_DEFINITION = (
    "RV20(t) = sqrt(252 x mean of the squared close-to-close log returns of the 20 sessions ending "
    "at the close of session t-1). A session's close is the last regular-session 1-minute print of "
    "the Nasdaq tape, at most 5 minutes before the exchange close. A missing close, two tape files "
    "that disagree on it, or a return over 45% in the window gives no reading. The tape places "
    "sessions in cells only; no outcome is computed from it.")
DRAW_RULES = (
    "key = SHA-256 of salt|kind|date|cell read as an integer, no random-number generator; cell = "
    "year|quartile; list C is drawn first (three blocks of 10 consecutive eligible sessions, years "
    "by months, a different volatility quartile each, 30 sessions apart); lists A and B take what "
    "is left, apportioned over years by months and over the quartiles of a year in equal shares; "
    "within a cell positions 0, 2, 4 ... of the key order are list A and 1, 3, 5 ... list B")
REPLACEMENT_RULE = (
    "A session that cannot be bought or read is replaced by the next unused session of the same "
    "cell and half in key order (the reserve), never by a session chosen after any result. A list "
    "C block that cannot be bought whole is not replaced by part of another.")
NOT_CLAIMED = (
    "No edge is claimed for any rule. A pre-registration makes a later result readable; it does "
    "not make a rule better.",
    "The record proves the order of registrations and purchases. Its wall-clock times are this "
    "machine's word.",
    "Plan section 6 figures are quoted as written (simulated), not measured here.",
)
QUOTED_FROM_PLAN = (
    "S6 power (plan section 6, simulated): a real edge at a Sharpe of 0.1 / 0.2 / 0.3 a session "
    "passes in 7% / 45% / 87% of runs if both judgements happen, 3% / 17% / 48% with the first "
    "only",
    "S6 false proposal (plan section 6, simulated): about 0.3% a rule, about 2.2% for 7 rules with "
    "normal nets, up to about 4.7% with left-skewed nets",
    "list C (plan section 6, simulated): with it the drift false proposal is 0.03-0.43% a rule",
    "no list C (plan R3c-B4): no out-of-sample regime check; drift false proposal 1-2% a window",
    "a history-screen pass means about 5-35% that the rule is real (plan T2.6, opinion kind S)",
)


def purchase_order() -> list[dict[str, str]]:
    """The purchase order and its rules, quoted from plan T2.4 and register R3c-S (counted dollars).

    Registered so the order is fixed before the first purchase. The guard in ``prereg_store`` enforces
    only that a registration exists before a purchase and that the sessions are on the named list;
    the conditions below (a price, a trigger) are checked by the purchase task, which reads the loop's
    own state, and a purchase path that skips them is not stopped by this record."""
    cap = stats.S6_JUDGEMENTS
    return [
        {"row": "1", "what": "the recent block, 12 Oct - 13 Nov 2026 (25 sessions)",
         "counted_cost": "about $8.80",
         "rule": "gives 59 sessions in a row; seen data, it cannot pass any gate"},
        {"row": "2", "what": "list C (30 sessions in 3 blocks)", "counted_cost": "about $7.80-10.50",
         "rule": (f"bought only when a candidate has its first S6 look with p at or below 0.05/{cap} "
                  f"or t at least {gates.SECOND_LOOK_T}; a rule with no list C does not trigger it")},
        {"row": "3", "what": "lists A and B", "counted_cost": "about $20",
         "rule": ("only if the counted price is $0.12 a session or less (80 or more a list); not at "
                  "the full price, where a list holds 26 sessions, under the 30 floor")},
        {"row": "4", "what": "the drift check and degraded days",
         "counted_cost": "about $14.70, plus row 3's money if unused", "rule": "plan T3.8"},
        {"row": "all", "what": "every purchase",
         "counted_cost": "inside the $100 guard ($33.00 counted, $67.00 left on 17 Nov 2026)",
         "rule": ("one session a request, no automatic retry, downloads 16:05-09:00 ET, the operator "
                  "arms each; a refused or failed request is not retried by this record")},
    ]


class DrawError(ValueError):
    """The lists cannot be drawn from this frame, with the reason. Nothing is drawn by guesswork."""


@dataclass(frozen=True)
class FrameSession:
    """One exchange session of the window. ``exclusion`` is the reason it is not to be drawn (held,
    studied, seen, unusable), ``None`` when it may be. ``rv20`` is its prior-20-session realised
    volatility, ``None`` when it has no reading."""

    session: dt.date
    rv20: float | None
    exclusion: str | None = None

    @property
    def eligible(self) -> bool:
        return self.exclusion is None and self.rv20 is not None

    @property
    def reason(self) -> str | None:
        """Why it is not eligible, or ``None``."""
        if self.exclusion is not None:
            return self.exclusion
        return None if self.rv20 is not None else NO_VOLATILITY


# ---------------------------------------------------------------------------- small pieces
def months_by_year(first: dt.date, last: dt.date) -> dict[int, int]:
    """Calendar months of each year in ``first`` .. ``last`` (whole months, by month number)."""
    out: dict[int, int] = {}
    year, month = first.year, first.month
    while (year, month) <= (last.year, last.month):
        out[year] = out.get(year, 0) + 1
        year, month = (year + 1, 1) if month == 12 else (year, month + 1)
    return out


def _digest_int(text: str) -> int:
    return int(hashlib.sha256(text.encode("utf-8")).hexdigest(), 16)


def _session_key(salt: str, kind: str, iso: str, cell: str) -> int:
    return _digest_int(f"{salt}|{kind}|{iso}|{cell}")


def _tie_key(salt: str, kind: str) -> Callable[[str], int]:
    return lambda key: _digest_int(f"{salt}|apportion|{kind}|{key}")


def apportion(total: int, weights: Mapping[str, int], caps: Mapping[str, int], *,
              tie_key: Callable[[str], Any]) -> dict[str, int]:
    """Hamilton's largest-remainder method with a cap on every key.

    ``total`` is shared in proportion to ``weights``; no key gets more than its cap; what a capped
    key cannot take is shared by the others in the same proportion. A tie in the remainders goes to
    the lower ``tie_key``, never to whichever key the caller listed first. Exact: the shares are
    fractions. Raises :class:`DrawError` when the caps together hold less than ``total``."""
    if total < 0:
        raise ValueError("total cannot be negative")
    keys = sorted(weights)
    room = {k: max(0, int(caps.get(k, 0))) for k in keys}
    capacity = sum(room[k] for k in keys if weights[k] > 0)
    if total > capacity:
        raise DrawError(f"the frame holds only {capacity} sessions where {total} are needed")
    alloc = dict.fromkeys(keys, 0)
    open_keys = [k for k in keys if weights[k] > 0 and room[k] > 0]
    remaining = total
    while remaining > 0:
        if not open_keys:                             # not reachable: the capacity check above
            raise DrawError("no cell is left to take the rest")
        weight_sum = sum(weights[k] for k in open_keys)
        ideal = {k: Fraction(remaining * weights[k], weight_sum) for k in open_keys}
        full = [k for k in open_keys if ideal[k] >= room[k] - alloc[k]]
        if full:
            for k in full:
                take = room[k] - alloc[k]
                alloc[k] += take
                remaining -= take
            open_keys = [k for k in open_keys if k not in full]
            continue
        base = {k: math.floor(ideal[k]) for k in open_keys}
        spare = remaining - sum(base.values())
        for k in sorted(open_keys, key=lambda k: (-(ideal[k] - base[k]), tie_key(k)))[:spare]:
            base[k] += 1
        for k in open_keys:
            alloc[k] += base[k]
        remaining = 0
    return alloc


def _validated(frame: Iterable[FrameSession]) -> list[FrameSession]:
    ordered = sorted(frame, key=lambda s: s.session)
    for a, b in pairwise(ordered):
        if a.session == b.session:
            raise DrawError(f"session {a.session.isoformat()} appears twice in the frame")
    outside = [s.session.isoformat() for s in ordered
               if not FRAME_FIRST <= s.session <= FRAME_LAST]
    if outside:
        raise DrawError(f"{len(outside)} session(s) lie outside {FRAME_FIRST.isoformat()} - "
                        f"{FRAME_LAST.isoformat()}: {', '.join(outside[:3])}")
    out = []
    for s in ordered:
        reading = s.rv20
        if reading is not None:
            if not math.isfinite(reading):
                raise DrawError(f"{s.session.isoformat()}: the volatility {reading!r} is not a number")
            reading = round(float(reading), RV_DECIMALS)
        out.append(FrameSession(s.session, reading, s.exclusion))
    return out


def _cuts(frame: Sequence[FrameSession]) -> list[float]:
    vols = sorted(s.rv20 for s in frame if s.eligible and s.rv20 is not None)
    if len(vols) < gates.MIN_QUARTILE_SESSIONS:
        raise DrawError(f"only {len(vols)} eligible session(s) have a volatility: quartiles need "
                        f"{gates.MIN_QUARTILE_SESSIONS}")
    return list(statistics.quantiles(vols, n=4, method="inclusive"))


def _cell(session: FrameSession, cuts: Sequence[float]) -> str:
    assert session.rv20 is not None
    return f"{session.session.year}|Q{gates.quartile_of(session.rv20, cuts) + 1}"


# ------------------------------------------------------------------------------- the draw
def _draw_blocks(frame: Sequence[FrameSession], cuts: Sequence[float], salt: str
                 ) -> list[dict[str, Any]]:
    span, gap = C_BLOCK_SESSIONS, C_GAP_SESSIONS
    n = len(frame)
    starts = [i for i in range(n - span + 1) if all(s.eligible for s in frame[i:i + span])]
    if not starts:
        raise DrawError(f"no run of {span} consecutive eligible sessions exists in the frame")
    by_year: dict[int, list[int]] = defaultdict(list)
    for i in starts:
        by_year[frame[i].session.year].append(i)
    months = months_by_year(FRAME_FIRST, FRAME_LAST)
    weights = {str(y): m for y, m in months.items()}
    caps = {str(y): min(len(by_year.get(y, [])), C_BLOCKS) for y in months}
    per_year = apportion(C_BLOCKS, weights, caps, tie_key=_tie_key(salt, "block-year"))
    quartiles = sorted((1, 2, 3, 4), key=lambda q: _session_key(salt, "blocks", f"Q{q}", "quartile"))
    chosen: list[int] = []
    used: list[int] = []
    for year in sorted(per_year, key=int):
        for _ in range(per_year[year]):
            turn = len(chosen) % 4
            rotated = quartiles[turn:] + quartiles[:turn]
            preferred = [q for q in rotated if q not in used] + [q for q in rotated if q in used]
            placed = False
            for q in preferred:
                label = f"{year}|Q{q}"
                options = sorted(
                    (i for i in by_year[int(year)] if _cell(frame[i], cuts) == label
                     and all(abs(i - j) >= span + gap for j in chosen)),
                    key=lambda i: _session_key(salt, "blocks", frame[i].session.isoformat(), label))
                if options:
                    chosen.append(options[0])
                    used.append(q)
                    placed = True
                    break
            if not placed:
                raise DrawError(f"no list C block of {span} sessions could be placed in {year} "
                                f"at least {span + gap} sessions from the others")
    blocks = [{"cell": _cell(frame[i], cuts),
               "sessions": [s.session.isoformat() for s in frame[i:i + span]]}
              for i in sorted(chosen)]
    return blocks


def _draw_ab(frame: Sequence[FrameSession], cuts: Sequence[float], taken: set[str],
             list_size: int, salt: str) -> tuple[dict[str, int], dict[str, dict[str, Any]]]:
    pool: dict[str, list[str]] = defaultdict(list)
    for s in frame:
        iso = s.session.isoformat()
        if s.eligible and iso not in taken:
            pool[_cell(s, cuts)].append(iso)
    ordered = {cell: sorted(days, key=lambda d: _session_key(salt, "sessions", d, cell))
               for cell, days in pool.items()}
    half = {cell: len(days) // 2 for cell, days in ordered.items()}
    months = months_by_year(FRAME_FIRST, FRAME_LAST)
    year_caps = {str(y): sum(n for cell, n in half.items() if cell.startswith(f"{y}|"))
                 for y in months}
    per_year = apportion(list_size, {str(y): m for y, m in months.items()}, year_caps,
                         tie_key=_tie_key(salt, "year"))
    quotas: dict[str, int] = {}
    for year in sorted(per_year, key=int):
        cells = [f"{year}|Q{q}" for q in (1, 2, 3, 4)]
        share = apportion(per_year[year], dict.fromkeys(cells, 1),
                          {c: half.get(c, 0) for c in cells}, tie_key=_tie_key(salt, f"cell|{year}"))
        quotas.update({c: n for c, n in share.items() if n > 0})
    lists: dict[str, dict[str, Any]] = {"A": {"by_cell": {}, "reserve": {}},
                                        "B": {"by_cell": {}, "reserve": {}}}
    for cell in sorted(quotas):
        q = quotas[cell]
        for name, offset in (("A", 0), ("B", 1)):
            order = ordered[cell][offset::2]
            lists[name]["by_cell"][cell] = order[:q]
            lists[name]["reserve"][cell] = order[q:2 * q]
    return quotas, lists


def _frame_summary(frame: Sequence[FrameSession], cuts: Sequence[float],
                   source: Mapping[str, Any] | None) -> dict[str, Any]:
    excluded: dict[str, int] = {}
    for s in frame:
        why = s.reason
        if why is not None:
            excluded[why] = excluded.get(why, 0) + 1
    rows = [[s.session.isoformat(), s.rv20, s.reason] for s in frame]
    return {
        "first": FRAME_FIRST.isoformat(), "last": FRAME_LAST.isoformat(),
        "months": {str(y): m for y, m in months_by_year(FRAME_FIRST, FRAME_LAST).items()},
        "sessions": len(frame), "eligible": sum(1 for s in frame if s.eligible),
        "excluded": dict(sorted(excluded.items())), "quartile_cuts": list(cuts),
        "rv_window": RV_WINDOW, "volatility": RV_DEFINITION,
        "digest": hashlib.sha256(sc.canonical_json(rows).encode("utf-8")).hexdigest(),
        "source": None if source is None else dict(source),
    }


def tests_block() -> dict[str, Any]:
    """The tests and their error rates, read from the constants the stage gates run on.

    Nothing here is typed a second time. :func:`drift_from_code` builds this again from the code as
    it is and compares it with a registered copy."""
    floors = {
        "flat_by_close": gates.variance_floor_sd(overnight=False, max_open_lots=1),
        "flat_by_close_stacked": gates.variance_floor_sd(overnight=False, max_open_lots=2),
        "overnight_holder": gates.variance_floor_sd(overnight=True, max_open_lots=1),
        "overnight_holder_stacked": gates.variance_floor_sd(overnight=True, max_open_lots=2),
    }
    cap = stats.S6_JUDGEMENTS
    return {
        "s2": {
            "stage": "S2 history", "needs": "lists A and B bought (T2.4 row 3)",
            "explore_on": "list A, at most 6 cells a rule group", "judge_on": "list B, run once",
            "correction": "Holm", "family_alpha": 0.10, "sided": "one-sided",
            "max_frozen_rules": 3, "one_sided_z": gates.S2_Z,
            "z_meaning": "the first Holm step for 3 frozen rules: z of 0.10/3, one-sided",
            "a_fail_retires": "that rule group only",
        },
        "s5": {
            "stage": "S5 early retire",
            "futility_at_exposure_sessions": gates.FUTILITY_AT,
            "futility": (f"at {gates.FUTILITY_AT} exposure sessions the mean session net is at "
                         "or below zero"),
            "safety_net": "the confidence sequence's upper bound is under zero, any time",
            "safety_net_from_exposure_session": stats.CS_MIN_OBSERVATIONS,
            "confidence_sequence": "normal mixture, two-sided",
            "confidence_sequence_alpha_total": stats.CS_ALPHA_TOTAL,
            "confidence_sequence_rho_session_variances": stats.CS_RHO_VARIANCES,
            "variance": "the larger of the plug-in variance and the registered floor",
            "variance_floor_sd_dollars": floors,
            "inactive": (f"{gates.INACTIVE_JUDGED} judged sessions with fewer than "
                         f"{gates.INACTIVE_EXPOSURE} of exposure"),
        },
        "s6": {
            "stage": "S6 promotion proposal",
            "statistic": "studentised bootstrap-t, one-sided",
            "alpha_one_sided": stats.S6_ALPHA_ONE_SIDED, "alpha_text": f"0.05/{cap}",
            "judgements_cap": cap, "period_end": gates.PERIOD_END.isoformat(),
            "resamples": stats.S6_RESAMPLES,
            "look_at_exposure_sessions": {str(k): v for k, v in gates.LOOK_AT.items()},
            "closed_lot_floor": gates.CLOSED_LOT_FLOOR,
            "second_look_t": gates.SECOND_LOOK_T,
            "stretch_min_sessions": gates.STRETCH_MIN_SESSIONS,
            "block_bootstrap_when_lag1_above": stats.AUTOCORRELATION_THRESHOLD,
            "block": stats.DEFAULT_BLOCK,
            "list_c_purchase_when": f"p at or below 0.05/{cap} or t at least {gates.SECOND_LOOK_T}",
            "list_c": "a mean above zero on list C, or not applicable; a list C fail is final",
            "flat_by_close": ("the quartile-weighted mean session net by realised volatility must "
                              "be above zero"),
        },
        "canary": {
            "series_per_shape": stats.CANARY_SERIES,
            "max_false_passes_per_shape": stats.CANARY_MAX_FALSE_PASSES,
            "shapes": list(stats.CANARY_SHAPES), "seed": stage_engine.REGISTERED_CANARY_SEED,
        },
        "multiplicity": {"judgements_by_any_route": cap, "slots": gates.MAX_SLOTS,
                         "looks_per_slot": stage_engine.LOOKS_PER_SLOT},
    }


# --------------------------------------------------------------------------- rule entries
def rule_entry(rule: sc.Rule) -> dict[str, Any]:
    """What the registration says of one registered rule version (R3c-B4).

    A rule flat by the close is tested on single stratified sessions (lists A and B) and on list C.
    An overnight holder is never tested on lists A and B (they test rules flat by 15:40 only); it has
    list C only when its hold limit is 10 sessions or fewer, and otherwise reads the plain statement
    that there is no out-of-sample regime check. A control is not a trial and has no registered test."""
    if rule.rule_hash is None:
        raise ValueError(f"{rule.rule_id} has no hash: only a frozen, registered rule is registered")
    exit_block = rule.data["exit"]
    risk = rule.data.get("risk") or {}
    overnight = bool(exit_block["overnight"])
    hold = int(exit_block["max_hold_minutes"])
    lots = int(risk.get("max_open_lots", 1))
    control = rule.status_wanted == "control"
    if control:
        evidence = {"lists_a_b": "none: a control is not a trial and has no registered test",
                    "list_c": "none: a control is not a trial and has no registered test"}
    else:
        if overnight:
            a_b = "not applicable: lists A and B test rules flat by 15:40 only"
        else:
            a_b = "applicable: single sessions, stratified, flat by 15:40 (S2 on list B)"
        if gates.list_c_applicable(overnight=overnight, max_hold_minutes=hold):
            c = (f"applicable: three blocks of {C_BLOCK_SESSIONS} consecutive sessions; a lot open "
                 "at a block's end is marked at the last bid and labelled block end")
        else:
            c = gates.OVERNIGHT_NO_LIST_C
        evidence = {"lists_a_b": a_b, "list_c": c}
    return {
        "rule_id": rule.rule_id, "version": rule.version, "hash": rule.rule_hash,
        "origin": rule.origin, "status_wanted": rule.status_wanted, "base": rule.base,
        "rule_type": "overnight_holder" if overnight else "flat_by_close",
        "overnight": overnight, "max_hold_minutes": hold, "max_open_lots": lots,
        "counted_as_trial": not control,
        "variance_floor_sd": gates.variance_floor_sd(overnight=overnight, max_open_lots=lots),
        "evidence": evidence,
    }


def rule_entries(registered: Iterable[Any]) -> list[dict[str, Any]]:
    """An entry for each registered rule version (``store.Registered`` items), oldest id first."""
    return sorted((rule_entry(item.rule) for item in registered),
                  key=lambda e: (e["rule_id"], e["version"]))


# ----------------------------------------------------------------------------- the record
def build_content(frame: Iterable[FrameSession], rules: Sequence[Mapping[str, Any]], *,
                  list_size: int = LIST_SIZE_AB, salt: str = SALT,
                  source: Mapping[str, Any] | None = None) -> dict[str, Any]:
    """The pre-registration record: everything that is hashed, and nothing else.

    It holds no time (the log line has it), so the same frame, rules and salt give the same record
    and the same hash on any day. Raises :class:`DrawError` when the lists cannot be drawn."""
    if list_size < 1:
        raise ValueError("a list holds at least one session")
    ordered = _validated(frame)
    cuts = _cuts(ordered)
    blocks = _draw_blocks(ordered, cuts, salt)
    taken = {iso for block in blocks for iso in block["sessions"]}
    quotas, ab = _draw_ab(ordered, cuts, taken, list_size, salt)
    return {
        "format": FORMAT, "task": TASK,
        "what": ("rules, tests, error rates and session lists, hashed before any purchase row "
                 "(plan T2.3)"),
        "draw": {
            "salt": salt, "list_size": list_size, "c_blocks": C_BLOCKS,
            "c_block_sessions": C_BLOCK_SESSIONS, "c_gap_sessions": C_GAP_SESSIONS,
            "rules": DRAW_RULES, "replacement": REPLACEMENT_RULE,
        },
        "frame": _frame_summary(ordered, cuts, source),
        "rules": sorted((dict(r) for r in rules), key=lambda r: (r["rule_id"], r["version"])),
        "tests": tests_block(),
        "purchase_order": purchase_order(),
        "lists": {"A": ab["A"], "B": ab["B"], "C": {"blocks": blocks}, "quotas": quotas},
        "quoted_from_plan": list(QUOTED_FROM_PLAN),
        "not_claimed": list(NOT_CLAIMED),
    }


def _sha(part: Any) -> str:
    return hashlib.sha256(sc.canonical_json(part).encode("utf-8")).hexdigest()


def content_sha256(content: Mapping[str, Any]) -> str:
    """The one SHA-256 over the canonical JSON of the whole record."""
    return _sha(content)


def lists_sha256(content: Mapping[str, Any]) -> str:
    """The SHA-256 of the session lists alone (what a purchase locks)."""
    return _sha(content["lists"])


def tests_sha256(content: Mapping[str, Any]) -> str:
    """The SHA-256 of the registered tests and error rates alone."""
    return _sha(content["tests"])


def list_sessions(content: Mapping[str, Any], name: str) -> list[dt.date]:
    """The sessions of list ``name`` (``A``, ``B`` or ``C``), oldest first. A reserve is not in it."""
    return sorted(_members(content, name, include_reserve=False))


def list_members(content: Mapping[str, Any], name: str, *, include_reserve: bool = False
                 ) -> frozenset[dt.date]:
    """The sessions of a list as a set. With ``include_reserve`` a list A or B also holds the
    sessions registered as its replacements."""
    return frozenset(_members(content, name, include_reserve=include_reserve))


def _members(content: Mapping[str, Any], name: str, *, include_reserve: bool) -> set[dt.date]:
    if name not in ("A", "B", "C"):
        raise ValueError(f"a list is A, B or C, not {name!r}")
    lists = content["lists"]
    if name == "C":
        return {dt.date.fromisoformat(iso) for block in lists["C"]["blocks"]
                for iso in block["sessions"]}
    out = {dt.date.fromisoformat(iso) for days in lists[name]["by_cell"].values() for iso in days}
    if include_reserve:
        out |= {dt.date.fromisoformat(iso) for days in lists[name]["reserve"].values()
                for iso in days}
    return out


def _leaf_diffs(registered: Any, now: Any, path: str) -> list[str]:
    if isinstance(registered, Mapping) and isinstance(now, Mapping):
        out: list[str] = []
        for key in sorted(set(registered) | set(now)):
            if key not in registered:
                out.append(f"{path}.{key}: not registered; the code now says {now[key]!r}")
            elif key not in now:
                out.append(f"{path}.{key}: registered as {registered[key]!r}; the code no longer "
                           "has it")
            else:
                out.extend(_leaf_diffs(registered[key], now[key], f"{path}.{key}"))
        return out
    if registered != now:
        return [f"{path}: registered {registered!r}, the code now says {now!r}"]
    return []


def drift_from_code(content: Mapping[str, Any]) -> list[str]:
    """Where the tests registered in ``content`` differ from the constants the code runs on now.

    The registered record keeps what was registered; a change to a stage gate's number is a new rule
    of the test, and this says so instead of letting it pass unseen. An empty list means none."""
    return _leaf_diffs(content["tests"], tests_block(), "tests")
