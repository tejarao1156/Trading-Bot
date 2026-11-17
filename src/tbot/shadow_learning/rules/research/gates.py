"""The stage gates of the rule loop, as pure functions (LEARNING-LOOP T3.2, 17 Nov 2026).

Registers applied here: R3c-B1 (a rule's S5 and S6 clock starts the session after it fills a slot;
its watched record is shown and never pooled), R3c-B4 (an overnight holder has no list C: say so),
R3c-B5 (the safety net starts at the 30th exposure session, with a variance floor registered
beforehand), R3c-B6 (S6 reports the judged and the calendar mix by realised-volatility quartile and
a quartile-weighted mean that must be above zero for a rule flat by the close), R3c-B3 (a stage
whose input does not exist yet reports "not available: needs <task>", never a pass) and the
R3c-S rows (a look with under 30 closed lots waits and spends no judgement; each slot carries two
judgements; at most 14 judgements in the period by any route; S2 z = 1.83 one-sided).

The module reads nothing and writes nothing: it takes series of session nets and returns verdicts.
The statistics come from ``tbot.shadow_learning.rules.stats`` and nothing is re-derived here.
``nightly.py`` reads the loop database, calls these functions and writes the rows they describe.

**Words.** A *session of exposure* is a judged session with a lot held or entered. The *clock* of
a rule version starts at the instant it fills a slot (at registration for a candidate, at S3 for
a watched rule): only sessions that open after that instant count toward S5 and S6. The *watched
record* is every session before it; it is shown and never pooled. A *look* is one S6 evaluation
(look 1 at 100 exposure sessions, look 2 at 200); a look spends one of the period's 14
judgements.

**What is not claimed.** An S6 pass is an opinion at kind S (plan section 6), not the repository's
70 percent bar. S1 (tape screen) and S2 (history) need tasks T2.5 and T2.4 and say so.
"""
from __future__ import annotations

import bisect
import datetime as dt
import hashlib
import math
import statistics
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any

from tbot.market_calendar import session_for
from tbot.shadow_learning.rules import stats
from tbot.shadow_learning.rules.store import MAX_CANDIDATES

__all__ = [
    "CLOSED_LOT_FLOOR", "FUTILITY_AT", "INACTIVE_EXPOSURE", "INACTIVE_JUDGED", "JUDGEMENT_CAP",
    "LOOK_AT", "MAX_SLOTS", "NOT_AVAILABLE", "PERIOD_END", "S2_Z", "SAFETY_FROM",
    "SECOND_LOOK_T", "STRETCH_MIN_SESSIONS", "CalendarDay", "ListC", "ListCProvider", "Point",
    "S5Verdict", "S6Outcome", "SlotCandidate", "exposure_series", "list_c_applicable",
    "next_judgement_text", "quartile_of", "s5_check", "s6_evaluate", "second_look_t", "seed_for",
    "session_open_after", "slot_order", "stretch_label", "variance_floor_sd",
]

MAX_SLOTS = MAX_CANDIDATES
"""Candidate slots in the forward test (plan P12): 7."""
JUDGEMENT_CAP = stats.S6_JUDGEMENTS
"""Judgements in the period, by any route (plan T3.2): 14. A slot carries two looks."""
PERIOD_END = dt.date(2027, 12, 31)
"""After this session date nothing is judged: the period of the 14 judgements is over."""
LOOK_AT = {1: 100, 2: 200}
"""Exposure sessions at which look 1 and look 2 may be taken."""
CLOSED_LOT_FLOOR = stats.MIN_INDEPENDENT
"""A look with fewer closed lots than this waits and spends no judgement (30)."""
SAFETY_FROM = stats.CS_MIN_OBSERVATIONS
"""The safety net (S5) starts at the 30th exposure session (R3c-B5)."""
FUTILITY_AT = 50
INACTIVE_JUDGED = 60
INACTIVE_EXPOSURE = 15
STRETCH_WINDOW = 20
STRETCH_MIN_SESSIONS = 20
SECOND_LOOK_T = 1.28
"""The second look is taken only if the first did not pass and t is at least this."""
S2_Z = 1.83
"""S2 on list B is one-sided at this z (R3c-S). S2 does not exist until the lists are bought."""
LIST_C_BLOCK_SESSIONS = 10
MIN_QUARTILE_SESSIONS = 4
"""Fewer sessions than this cannot be cut into quartiles."""

NOT_AVAILABLE = {
    "S1": "not available: needs T2.5 (the cost surface, which sets the tape screen's hurdle)",
    "S2": "not available: needs T2.4 rows 1 and 3 (the bought lists A and B)",
    "S7": "not available: needs T5.4 and T5.6 (demotion after promotion)",
}
"""Stages whose inputs do not exist yet. They never pass (R3c-B3)."""

LIST_C_NOT_BOUGHT = "list C: not available: needs T2.4 row 2 (the bought list C)"
OVERNIGHT_NO_LIST_C = (
    "list C not applicable (the hold limit is over 10 sessions): no out-of-sample regime check; "
    "drift false proposal 1-2% a window")

_FLOOR_SD_OVERNIGHT = 850.0
_FLOOR_SD_FLAT = 250.0
"""Pre-registered upper bounds of the standard deviation of one session's net for one lot, in
dollars (plan section 6: a ``long_term``-type rule's one-lot session spread is about $400, range
$250-850; an ``opening_drive``-size rule about $64). They are bounds, not estimates: the safety
net's error guarantee holds only if the floor is not below the true spread (R3c-B5)."""
_STACKED_FACTOR = 2.0
"""Lots that stack double the spread (plan section 6)."""


# ----------------------------------------------------------------------------- the series
@dataclass(frozen=True)
class Point:
    """One session of one rule version, as the loop stored it."""

    session: dt.date
    judged: bool
    exposure: bool
    net: float | None
    closed_net: float | None = None
    carried_net: float | None = None
    paired_s: float | None = None
    paired_r: float | None = None


@dataclass(frozen=True)
class CalendarDay:
    """One session of the calendar and its realised volatility (``None`` when no bars)."""

    session: dt.date
    realised_vol: float | None


@dataclass(frozen=True)
class ListC:
    """A rule's result on the bought list C (T2.4 row 2): the mean net and the sessions."""

    mean: float
    sessions: int


def exposure_series(points: Sequence[Point]) -> list[float]:
    """The session nets of the exposure sessions, oldest first. A judged session with a lot has
    a net; a session without one never appears (its net would be a zero nobody measured)."""
    return [p.net for p in sorted(points, key=lambda p: p.session)
            if p.judged and p.exposure and p.net is not None]


def variance_floor_sd(*, overnight: bool, max_open_lots: int) -> float:
    """The pre-registered floor of the session-net standard deviation for a rule (dollars)."""
    base = _FLOOR_SD_OVERNIGHT if overnight else _FLOOR_SD_FLAT
    return base * (_STACKED_FACTOR if max_open_lots > 1 else 1.0)


def seed_for(rule_hash: str, look: int) -> int:
    """The bootstrap seed of one look: derived from the rule's hash and the look number, so the
    same series always gets the same p (the seed is part of the registration)."""
    digest = hashlib.sha256(f"{rule_hash}|{look}".encode()).digest()
    return int.from_bytes(digest[:4], "big")


# ------------------------------------------------------------------------------------ S5
@dataclass(frozen=True)
class S5Verdict:
    """The early-retire check for one rule version."""

    retire: bool
    reason: str | None
    exposure_sessions: int
    judged_sessions: int
    insufficient: bool
    figures: Mapping[str, Any] = field(default_factory=dict)


def s5_check(points: Sequence[Point], *, floor_sd: float) -> S5Verdict:
    """S5 on the rule's own sessions since its clock started.

    * Under 30 exposure sessions every figure reads "insufficient" (nothing is shown or used).
    * Inactive: 60 judged sessions with fewer than 15 of exposure.
    * Safety net, from the 30th exposure session: the confidence sequence's upper bound under
      zero (false retire at most 2.5 percent, with the variance floored at ``floor_sd`` squared:
      R3c-B5).
    * Futility, once the 50th exposure session is in: the mean of the first 50 at or below zero.
    """
    series = exposure_series(points)
    n = len(series)
    judged = sum(1 for p in points if p.judged)
    figures: dict[str, Any] = {"exposure_sessions": n, "judged_sessions": judged,
                               "variance_floor_sd": floor_sd}
    if judged >= INACTIVE_JUDGED and n < INACTIVE_EXPOSURE:
        return S5Verdict(
            True, f"S5 inactive: {judged} judged sessions and only {n} of exposure "
                  f"(under {INACTIVE_EXPOSURE})", n, judged, n < SAFETY_FROM, figures)
    if n < SAFETY_FROM:
        figures["note"] = f"insufficient: {n} exposure sessions, the floor is {SAFETY_FROM}"
        return S5Verdict(False, None, n, judged, True, figures)
    seq = stats.confidence_sequence(series, variance_floor=floor_sd * floor_sd)
    figures.update(mean=seq.mean, cs_lower=seq.lower, cs_upper=seq.upper,
                   variance_used=seq.variance_used)
    if seq.upper is not None and seq.upper < 0.0:
        return S5Verdict(
            True, f"S5 safety net: the any-time upper bound of the mean session net is "
                  f"${seq.upper:.2f}, under zero, after {n} exposure sessions", n, judged, False,
            figures)
    if stats.futility(series, at=FUTILITY_AT):
        first = sum(series[:FUTILITY_AT]) / FUTILITY_AT
        figures["futility_mean_first_50"] = first
        return S5Verdict(
            True, f"S5 futility: the mean session net of the first {FUTILITY_AT} exposure "
                  f"sessions is ${first:.2f}, at or below zero", n, judged, False, figures)
    return S5Verdict(False, None, n, judged, False, figures)


# ------------------------------------------------------------------------------------ S6
def list_c_applicable(*, overnight: bool, max_hold_minutes: int) -> bool:
    """False for a rule whose hold limit exceeds 10 sessions (calendar days, as the exit block
    states it): list C is three blocks of 10 consecutive sessions, so such a lot is still open at
    a block's end and "reads list C not applicable" (plan T2.3, R3c-B4)."""
    if not overnight:
        return True
    return max_hold_minutes <= LIST_C_BLOCK_SESSIONS * 1440


def quartile_of(value: float, cuts: Sequence[float]) -> int:
    """The quartile (0 to 3) a volatility falls in, given the three cut points."""
    return bisect.bisect_right(list(cuts), value)


def _cuts(vols: Sequence[float]) -> list[float] | None:
    if len(vols) < MIN_QUARTILE_SESSIONS:
        return None
    return list(statistics.quantiles(sorted(vols), n=4, method="inclusive"))


def _quartile_mix(nets_by_day: Mapping[dt.date, float], calendar: Sequence[CalendarDay]
                  ) -> dict[str, Any]:
    """The judged and the calendar mix by realised-volatility quartile, and the quartile-weighted
    mean of the exposure nets (calendar weights). ``weighted_mean`` is ``None`` when a quartile
    that has calendar days has no judged exposure session: unknown, never zero."""
    vols = {d.session: d.realised_vol for d in calendar if d.realised_vol is not None}
    cuts = _cuts(list(vols.values()))
    if cuts is None:
        return {"available": False, "reason": f"insufficient: {len(vols)} sessions with a "
                f"volatility reading, quartiles need {MIN_QUARTILE_SESSIONS}",
                "weighted_mean": None}
    calendar_counts = [0, 0, 0, 0]
    for vol in vols.values():
        calendar_counts[quartile_of(vol, cuts)] += 1
    sums, counts = [0.0] * 4, [0] * 4
    without_vol = 0
    for day, net in nets_by_day.items():
        vol = vols.get(day)
        if vol is None:
            without_vol += 1
            continue
        q = quartile_of(vol, cuts)
        sums[q] += net
        counts[q] += 1
    total = sum(calendar_counts)
    missing = [q for q in range(4) if calendar_counts[q] > 0 and counts[q] == 0]
    weighted: float | None = None
    if not missing:
        weighted = sum(calendar_counts[q] / total * (sums[q] / counts[q])
                       for q in range(4) if calendar_counts[q] > 0)
    return {"available": True, "cuts": cuts, "calendar": calendar_counts, "judged": counts,
            "quartile_means": [None if counts[q] == 0 else sums[q] / counts[q] for q in range(4)],
            "exposure_sessions_without_a_volatility": without_vol,
            "quartiles_without_a_judged_session": missing, "weighted_mean": weighted}


def stretch_label(closes: Mapping[dt.date, float], sessions: Sequence[dt.date],
                  day: dt.date) -> str | None:
    """``"rising"`` or ``"falling"``: the sign of TSLA's close-to-close return over the 20
    sessions ending the day before ``day``, or ``None`` when a close is missing or the return is
    exactly zero. ``sessions`` is the trading calendar, oldest first, and must hold ``day``."""
    try:
        i = list(sessions).index(day)
    except ValueError:
        return None
    if i < STRETCH_WINDOW + 1:
        return None
    end, start = sessions[i - 1], sessions[i - 1 - STRETCH_WINDOW]
    if end not in closes or start not in closes or closes[start] <= 0.0:
        return None
    change = closes[end] / closes[start] - 1.0
    if change > 0.0:
        return "rising"
    if change < 0.0:
        return "falling"
    return None


@dataclass(frozen=True)
class S6Outcome:
    """One S6 look.

    ``result``: ``pass``; ``fail``; ``stretch_insufficient`` or ``quartile_insufficient`` (not a
    pass, not final: goes to the second look); ``pending_list_c`` (everything else holds, list C is
    not bought yet: the look is spent, and is completed when list C arrives, without a new look).
    ``final`` is True when nothing more can come of the rule at S6 (a list C fail).
    """

    result: str
    p: float | None
    final: bool
    detail: Mapping[str, Any]

    @property
    def passed(self) -> bool:
        return self.result == "pass"


def s6_evaluate(*, points: Sequence[Point], closed_lots: int, look: int, rule_hash: str,
                overnight: bool, max_hold_minutes: int, closes: Mapping[dt.date, float],
                trading_days: Sequence[dt.date], calendar: Sequence[CalendarDay],
                list_c: ListC | None, resamples: int = stats.S6_RESAMPLES,
                trials_total: int | None = None, degraded_lots_net: float | None = None
                ) -> S6Outcome:
    """The S6 test of one look. The caller has checked the look is due, the closed lots reach 30,
    the judgement budget has room and the canary has passed. All of these must hold:

    * the one-sided bootstrap p (``stats.decision_p``) at or below 0.05/14;
    * mean above zero in the rising and in the falling stretches, 20 or more sessions each (fewer
      is "stretch insufficient": not a pass, goes to the second look);
    * for a rule flat by the close, the quartile-weighted mean above zero (R3c-B6);
    * list C with a mean above zero, or "not applicable" (a list C fail is final).

    The rule minus arm S and arm R are reported, not gates. The closed-lot-only net, the smallest
    detectable effect and the degraded-lot sensitivity are shown too.
    """
    exposure = sorted((p for p in points if p.judged and p.exposure and p.net is not None),
                      key=lambda p: p.session)
    series = [p.net for p in exposure]
    n = len(series)
    alpha = stats.S6_ALPHA_ONE_SIDED
    try:
        decision = stats.decision_p(series, resamples=resamples, seed=seed_for(rule_hash, look))
    except stats.StatsRefused as exc:
        # a series that cannot support the test (constant, or too short) is a look taken and not
        # passed, with the reason: never a pass and never a silent skip
        return S6Outcome("fail", None, False, {
            "look": look, "exposure_sessions": n, "closed_lots": closed_lots,
            "reasons": [f"the series cannot support the test: {exc}"]})
    mean = sum(series) / n
    sd = statistics.stdev(series) if n > 1 else float("nan")
    detail: dict[str, Any] = {
        "look": look, "exposure_sessions": n, "closed_lots": closed_lots, "alpha_one_sided": alpha,
        "mean_session_net": mean, "sd_session_net": sd,
        "p": decision.p, "p_rule": decision.rule, "lag1": decision.lag1,
        "p_iid": decision.p_iid, "p_block": decision.p_block,
        "newey_west_t": decision.newey_west_t, "resamples": resamples,
    }
    if math.isfinite(sd) and sd > 0.0:
        sde = stats.smallest_detectable_effect(sd, n, alpha_one_sided=alpha, power=0.8)
        detail["smallest_detectable_effect"] = {
            "effect": sde.effect, "power": sde.power, "t_alpha": sde.t_alpha,
            "t_power": sde.t_power, "note": "the mean net this test could just detect at 80% "
                                            "power; a smaller edge is neither shown nor excluded"}
        if trials_total is not None and trials_total >= 1 and n >= 2:
            sharpe = mean / sd
            deflated = stats.deflated_sharpe_shown(sharpe, trials_total, n)
            detail["deflated_sharpe"] = {"sharpe_per_session": sharpe,
                                         "probability": deflated.probability,
                                         "n_trials": deflated.n_trials, "role": deflated.role}
    closed = [p.closed_net for p in exposure if p.closed_net is not None]
    detail["closed_lot_only_mean_session_net"] = (sum(closed) / len(closed)) if closed else None
    detail["vs_arm_s"] = _mean_of([p.paired_s for p in exposure])
    detail["vs_arm_r"] = _mean_of([p.paired_r for p in exposure])
    detail["arm_note"] = "the rule minus arm S and minus arm R are reported, not gates"
    detail["degraded_day_sensitivity"] = {
        "net_of_lots_not_counted": degraded_lots_net,
        "note": "lots opened in a degraded session are not counted; their net is shown here"}

    # ------------------------------------------------ the stretches (rising and falling)
    days = [p.session for p in exposure]
    labels = {d: stretch_label(closes, trading_days, d) for d in days}
    stretch: dict[str, dict[str, Any]] = {}
    for name in ("rising", "falling"):
        nets = [p.net for p in exposure if labels[p.session] == name]
        stretch[name] = {"sessions": len(nets), "mean": _mean_of(nets)}
    stretch["unlabelled_sessions"] = sum(1 for d in days if labels[d] is None)
    detail["stretches"] = stretch
    stretch_short = [name for name in ("rising", "falling")
                     if stretch[name]["sessions"] < STRETCH_MIN_SESSIONS]
    stretch_fail = [name for name in ("rising", "falling")
                    if stretch[name]["sessions"] >= STRETCH_MIN_SESSIONS
                    and stretch[name]["mean"] is not None and stretch[name]["mean"] <= 0.0]

    # ------------------------------------------------ the volatility mix (R3c-B6)
    flat = not overnight
    mix = _quartile_mix({p.session: p.net for p in exposure}, calendar)
    detail["volatility_quartiles"] = mix
    detail["volatility_quartiles"]["gate"] = (
        "must be above zero (rule flat by the close)" if flat else
        "reported; not a gate for a rule that holds overnight")

    # ------------------------------------------------ list C (R3c-B3, R3c-B4)
    applicable = list_c_applicable(overnight=overnight, max_hold_minutes=max_hold_minutes)
    t_stat = second_look_t(series)
    detail["t"] = t_stat
    detail["list_c_purchase_due"] = bool(
        applicable and list_c is None
        and (decision.p <= alpha or (t_stat is not None and t_stat >= SECOND_LOOK_T)))
    detail["list_c_purchase_rule"] = (
        "buy list C only when p is at or below 0.05/14 or t is at least 1.28 (R3c-S)")
    if not applicable:
        detail["list_c"] = {"status": "not applicable", "statement": OVERNIGHT_NO_LIST_C}
    elif list_c is None:
        detail["list_c"] = {"status": "not available", "statement": LIST_C_NOT_BOUGHT}
    else:
        detail["list_c"] = {"status": "read", "mean": list_c.mean, "sessions": list_c.sessions}

    reasons: list[str] = []
    if decision.p > alpha:
        reasons.append(f"p {decision.p:.5f} is above {alpha:.5f}")
    if stretch_fail:
        reasons.append(f"the mean session net is at or below zero in the {', '.join(stretch_fail)}"
                       " stretch")
    if flat and mix["available"] and mix["weighted_mean"] is not None \
            and mix["weighted_mean"] <= 0.0:
        reasons.append("the quartile-weighted mean session net is at or below zero")
    if applicable and list_c is not None and list_c.mean <= 0.0:
        detail["reasons"] = [*reasons, f"list C mean is ${list_c.mean:.2f}, at or below zero "
                                       "(a list C fail is final)"]
        return S6Outcome("fail", decision.p, True, detail)
    if reasons:
        detail["reasons"] = reasons
        return S6Outcome("fail", decision.p, False, detail)
    if stretch_short:
        detail["reasons"] = [f"stretch insufficient: fewer than {STRETCH_MIN_SESSIONS} sessions "
                             f"in the {', '.join(stretch_short)} stretch"]
        return S6Outcome("stretch_insufficient", decision.p, False, detail)
    if flat and (not mix["available"] or mix["weighted_mean"] is None):
        detail["reasons"] = ["quartile mix insufficient: " + (
            mix.get("reason") or f"quartiles {mix['quartiles_without_a_judged_session']} have "
            "calendar sessions and no judged exposure session")]
        return S6Outcome("quartile_insufficient", decision.p, False, detail)
    if applicable and list_c is None:
        detail["reasons"] = [LIST_C_NOT_BOUGHT]
        return S6Outcome("pending_list_c", decision.p, False, detail)
    detail["reasons"] = []
    return S6Outcome("pass", decision.p, False, detail)


def _mean_of(values: Sequence[float | None]) -> float | None:
    known = [v for v in values if v is not None]
    return (sum(known) / len(known)) if known else None


def second_look_t(series: Sequence[float]) -> float | None:
    """The plain one-sample t of the series (mean over its standard error), or ``None`` for a
    constant or too-short series."""
    n = len(series)
    if n < 3:
        return None
    sd = statistics.stdev(series)
    if sd <= 0.0:
        return None
    return (sum(series) / n) / (sd / math.sqrt(n))


def next_judgement_text(*, exposure_sessions: int, closed_lots: int, looks_done: int,
                        last_result: str | None, spent: int, today: dt.date,
                        canary_ok: bool, in_slot: bool, retired: bool) -> str:
    """The plain-words answer to "when is this rule next judged"."""
    if retired:
        return "none: retired"
    if not in_slot:
        return "none: not in a forward slot (watched only)"
    if today > PERIOD_END:
        return "none: the period of 14 judgements ended on 31 Dec 2027"
    if spent >= JUDGEMENT_CAP and looks_done == 0:
        return f"none: {spent} of {JUDGEMENT_CAP} judgements are spent"
    if looks_done >= 2:
        return f"none: both looks taken (last: {last_result})"
    target = LOOK_AT[looks_done + 1]
    if exposure_sessions < target:
        return f"at {target} exposure sessions ({exposure_sessions} so far)"
    if closed_lots < CLOSED_LOT_FLOOR:
        return f"waiting: {closed_lots} closed lots, the floor is {CLOSED_LOT_FLOOR}"
    if not canary_ok:
        return "waiting: not available: needs the canary to have passed (rule_loop.py canary)"
    return f"look {looks_done + 1} is due"


# ------------------------------------------------------------------------------------ S3
@dataclass(frozen=True)
class SlotCandidate:
    """A rule version that may fill a forward slot."""

    rule_id: str
    version: int
    origin: str
    status_wanted: str
    registered_at: dt.datetime
    exposure_sessions: int
    p: float | None


def slot_order(candidates: Sequence[SlotCandidate]) -> list[SlotCandidate]:
    """The order in which free slots are filled (S3, R3b-S16):

    1. the operator's rules, by registration date;
    2. rules registered as candidates, by registration date;
    3. watched rules with at least 30 exposure sessions of record since registration, by the S6
       one-sided p (smallest first), then by registration date;
    4. every other watched rule, by registration date.

    A rule id breaks a final tie, so the order never depends on how the list arrived.
    """
    def key(c: SlotCandidate) -> tuple:
        if c.origin == "operator":
            group = 0
        elif c.status_wanted == "candidate":
            group = 1
        elif c.exposure_sessions >= SAFETY_FROM and c.p is not None:
            group = 2
        else:
            group = 3
        p = c.p if (group == 2 and c.p is not None) else 0.0
        return (group, p, c.registered_at, c.rule_id, c.version)
    return sorted(candidates, key=key)


def session_open_after(session: dt.date, instant: dt.datetime) -> bool:
    """Whether ``session`` opens after ``instant``: whether it counts for a clock started then."""
    when = session_for(session)
    return when is not None and when.open > instant


# the type of a list C provider, for callers
ListCProvider = Callable[[str, int], ListC | None]
