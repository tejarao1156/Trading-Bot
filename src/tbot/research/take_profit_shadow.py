"""The offline shadow of the take-profit rules: seven rules graded each evening on the same entries, a decision rule fixed before any data judges it (option A, 26 Nov 2026).

**Not bot-loaded. It changes no order, no limit, no setting and no risk rule.** It reads recorded rows and prices and returns text and a record; the end-of-day
review script (``scripts/eod_review.py``) writes the report block and one side file per session. Research brief:
``docs/audit/research/take-profit-shadow-A-2026-11-26.md`` (local only), whose section numbers this docstring quotes.

**The mistake it answers.** The take-profit is one setting, 0.15, for every lot. Thirteen exit variants were tried on the same four days of hindsight and "the
day decides": a high target or a trail earned more on 19 and 20 Nov, a low target on 23 and 24 Nov. Section 5.7 of the research: a $20 a trade effect needs about 30
to 150 independent trades. So the answer is a shadow with a rule written BEFORE the data: the family below is fixed now, each evening the same entries are
graded under all seven rules, and a rule is adopted (option C: a live per-contract target, which needs his explicit word and his word on R6) only if, after at
least 15 counted sessions that include 5 trend and 5 choppy days, it beats 15% in both kinds of day and its 90% lower bound (a block bootstrap by session) is above zero.

**The family** (``tp-shadow-A1``; section 4.1): ``control_15`` (the live 15%), ``spread_x4`` (4 x the entry spread), ``time_left`` (the target shrinks with the minutes
to the same-day sale), ``reachable`` (the gain at the median of TSLA's largest move over the time left), ``fixed_10``, ``fixed_20`` and ``trail_after_15``
(post hoc: a 30% cap and a trail that sells at 90% of the peak once +15% was seen). **Any change to a rule, a constant or a definition after the first counted
session takes a new family id**, and side files of two family ids are never pooled. Every target is a fraction of the price paid inside the setting's range
0.05 to 0.30 (a value outside it is silently replaced by 0.15, so a rule that handed the exit 0.31 would be graded at 15%: :func:`rule_dials` refuses it).

**A rule is the control's dials with ONE key replaced** (``long_term_take_profit_fraction``), plus the trail rung for ``trail_after_15``. The exit is the LIVE
:func:`tbot.paper_trading.risk.long_term_exits.decide`, imported and never re-written, under the dials of the entry's own instant (the what-if grader's dated table).
Nothing here assigns to an attribute of an imported module or patches a live function: the trail is an argument (``extra_rung``) of the grader.

**Two samples, never added.** (1) The candidate entries (``long_term_prediction`` rows, thinned to one entry a 30 minutes BEFORE grading so no rule chooses its own
sample): the what-if grader's walk, the sale at the bid of the NEXT observation. (2) The real ``long_term`` lots: the live ``decide`` driven over each lot's own
recorded bids (``stop_pair.merged_path``: the held path and the book after the sale), the profit floor's memory updated BEFORE the decision and the stop's second-reading
memory (a fresh one for each lot, moved on AFTER the decision) as the engine keeps them, the sale at the bid of the SAME point that decided it. A path that starts late or ends with no decision is left out of EVERY rule (paired), never read as the lot's real sale.

**The unit is the session.** ``g`` of a rule on a session is the mean over the thinned rows paired for it of (net under the rule) - (net under the control), after the
grader's modelled fees. The 90% lower bound is the 5th percentile of 10,000 resamples of the sessions (seed fixed per rule). The sessions of 19 to 25 Nov are in
sample: the family was chosen on them, so they are shown and never counted. A session counts only if it is a trading day from Fri 27 Nov, not degraded, has a known
day type, has a thinned row paired under every rule, and its dials are not stale.

**Said plainly.** Every money figure is hindsight on recorded bids, after modelled fees, a replay and not a fill model; a candidate figure is a what-if (a fill at the
row's ask that no order may have had, and candidates favour winners); the day type is hindsight (a whole-session label that no live rule can read) and never an input
of a rule. A rule that meets the rule is a hypothesis, not a finding. Not claimed: that any rule makes money, that the replay is the truth for a lot, that the
candidates are an unbiased sample, that 15 sessions are enough.

Not locked to paper in code: the module has no setting and no profile check; it reads rows and returns values. What keeps it off an order is structural and pinned by
``tests/test_take_profit_shadow_cannot_reach_the_live_desk.py``.
"""
from __future__ import annotations

import datetime as dt
import hashlib
import itertools
import json
import logging
import math
import random
import statistics
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from tbot.compute.timeto import market_date
from tbot.data.chain import parse_occ_symbol
from tbot.market_calendar import ET, is_trading_day, session_for
from tbot.paper_trading.compute.long_term import profile_from_config
from tbot.paper_trading.risk import long_term_exits
from tbot.research import eod_review as er
from tbot.research import pnl_summary as pnl
from tbot.research import stop_pair as sp
from tbot.research import what_if_ladder as wl
from tbot.research.intraday_exit_replay import round_trip_fees
from tbot.risk.exits import ExitDecision, ExitRules, event_aware_rules
from tbot.storage import shadow as shadow_db

log = logging.getLogger(__name__)

__all__ = [
    "COUNTED_FROM",
    "FAMILY",
    "REACH_QUANTILE",
    "RULES",
    "SCHEMA",
    "TRAIL_REASON",
    "CandidateGrade",
    "DayType",
    "Decision",
    "Fidelity",
    "FinalTimes",
    "LotCase",
    "LotDay",
    "LotResult",
    "RealStats",
    "Rule",
    "RuleCandidates",
    "RuleInputs",
    "ShadowDay",
    "SigmaReading",
    "TrailRung",
    "bootstrap_bound",
    "build_day",
    "day_section",
    "day_type",
    "decision",
    "final_times",
    "grade_candidate",
    "inputs_for_row",
    "load_records",
    "make_lot",
    "minutes_left",
    "read_lot_book",
    "render_lines",
    "rule_dials",
    "sigma_before",
    "target_for",
    "thinned",
    "to_json",
    "walk_lot",
]

# ---------------------------------------------------------------------------------------------------- the family (fixed)
FAMILY = "tp-shadow-A1"
"""The family id. Any change to a rule, a constant or a definition below after the first counted session takes a new family id."""
SCHEMA = 1
"""The side file's schema. A file of another schema is "no record", never pooled."""
COUNTED_FROM = dt.date(2026, 11, 27)
"""The first session the decision rule may count (Fri 27 Nov 2026, the first half day). Earlier sessions are in sample: the family was chosen on them."""
FIRST_SESSION = wl.SAME_DAY_REGIME_START.astimezone(ET).date()
"""The first session of the same-day regime (19 Nov 2026): a ``long_term`` row before it is an overnight hold, another strategy."""

CONTROL_TARGET = 0.15
TARGET_RANGE = (0.05, 0.30)
"""The setting's range, inclusive (``tbot.risk.long_term_take_profit.TAKE_PROFIT_RANGE``); a value outside it is silently replaced by 0.15 by the live reader."""
SPREAD_MULTIPLE = 4.0
SPREAD_BOUNDS = (0.10, 0.30)
TIME_LEFT_BASE = 0.15
TIME_LEFT_REF_MIN = 330.0
TIME_LEFT_BOUNDS = (0.06, 0.15)
REACH_BOUNDS = (0.06, 0.30)
REACH_QUANTILE = statistics.NormalDist().inv_cdf(0.75)
"""The median of the largest move of a driftless price over the time left (the reflection principle): option B's constant, defined here (a test holds them equal)."""
TRAIL_ARM = 0.15
TRAIL_KEEP = 0.90
TRAIL_CAP = 0.30
TRAIL_REASON = "tp_shadow_trail"
"""The trail's sale reason: its own, never ``long_term_target`` and never a name that starts ``long_term_`` (the ledger views find live exit orders by that prefix)."""
THIN_GAP_MIN = 30.0
MIN_RETURNS = 5
MIN_SESSIONS = 15
MIN_TREND = 5
MIN_CHOPPY = 5
BOOTSTRAP_N = 10000
BOUND_INDEX = int(0.05 * BOOTSTRAP_N) - 1
"""The 500th smallest of 10,000 resampled means: the 5th percentile, the lower end of a two-sided 90% interval."""
DAY_TYPE_CUT = 0.5
BAR_COVERAGE = 0.95
FLIP_LINE = 0.0015
PASS_USD = 15.0
FRESH_S = ExitRules().trail_max_quote_age_s
"""The exits' bound on a quote they sell off (30 s)."""
EDGE_TOLERANCE = long_term_exits.EDGE_TOLERANCE
RIVAL_COUNT = 6
FAMILY_SENTENCE = "6 rules against one control; the bound is not corrected for the 6."
LABEL = ("hindsight on recorded bids; after modelled fees (the grader's round_trip_fees); a replay is not a fill model")
SIDE_DIR = "take-profit-shadow"
OPERATOR_SELL = "operator_manual"


@dataclass(frozen=True, slots=True)
class Rule:
    """One rule of the family: its id, its name in the report, its kind, whether it was added after the first run (post hoc) and its fixed target (``None``: it reads inputs)."""

    id: str
    name: str
    kind: str
    post_hoc: bool = False
    fixed: float | None = None


RULES: tuple[Rule, ...] = (
    Rule("control_15", "15% (control)", "fixed", False, CONTROL_TARGET),
    Rule("spread_x4", "4 x spread", "spread"),
    Rule("time_left", "time left", "time_left"),
    Rule("reachable", "reachable (median of the largest move)", "reachable"),
    Rule("fixed_10", "fixed 10%", "fixed", False, 0.10),
    Rule("fixed_20", "fixed 20%", "fixed", False, 0.20),
    Rule("trail_after_15", "trail after +15% (post hoc)", "trail", True, TRAIL_CAP),
)
CONTROL = RULES[0]
RIVALS = RULES[1:]


# ------------------------------------------------------------------------------------------------------------ small helpers
def _num(value: object) -> float | None:
    """A finite number, or ``None``: a boolean, text, NaN and infinity are all "unknown", never zero."""
    if isinstance(value, bool) or not isinstance(value, int | float):
        return None
    number = float(value)
    return number if math.isfinite(number) else None


def _flag(value: object) -> bool | None:
    return value if isinstance(value, bool) else None


def _aware(raw: object) -> dt.datetime | None:
    try:
        parsed = dt.datetime.fromisoformat(str(raw))
    except (TypeError, ValueError):
        return None
    return parsed if parsed.tzinfo is not None else None


def _clamp(x: float, lo: float, hi: float) -> float:
    return min(hi, max(lo, x))


def _round(value: object, digits: int = 6) -> float | None:
    number = _num(value)
    return None if number is None else round(number, digits)


def _calendar(schedule: Sequence[object] | None) -> list:
    """The Tesla event calendar the engine reads for the flatten window and the next event date; ``None`` is the real one, a list (empty too) is used as given."""
    if schedule is not None:
        return list(schedule)
    from tbot.data.events import TSLA_SCHEDULE

    return list(TSLA_SCHEDULE)


def _next_event_date(now: dt.datetime, schedule: list) -> dt.date | None:
    from tbot.data.events import next_scheduled

    event = next_scheduled(now, schedule=schedule)
    return event.when.astimezone(ET).date() if event is not None else None


# -------------------------------------------------------------------------------------------------------------- the targets
@dataclass(frozen=True, slots=True)
class RuleInputs:
    """What a rule may read, all known BEFORE the entry: the entry quote, the Greeks, the spot, the price paid, the entry instant, the day's one-minute volatility so far
    and the minutes to the same-day sale. ``None`` is unknown."""

    bid: float | None
    ask: float | None
    delta: float | None
    gamma: float | None
    spot: float | None
    paid: float | None
    entry: dt.datetime
    sigma: float | None
    minutes: float | None


def target_for(rule: Rule, inputs: RuleInputs) -> tuple[float, bool]:
    """``(target, fell_back)``: the rule's take-profit as a fraction of the price paid (section 4.1), always inside the setting's range. ``fell_back`` is True when an
    input a rule needs is unknown and the rule took 0.15: counted, never silent."""
    if rule.kind == "fixed" or rule.kind == "trail":
        return float(rule.fixed if rule.fixed is not None else CONTROL_TARGET), False
    if rule.kind == "spread":
        bid, ask = _num(inputs.bid), _num(inputs.ask)
        if bid is None or ask is None or not ask >= bid > 0.0:
            return CONTROL_TARGET, True
        spread = (ask - bid) / ((ask + bid) / 2.0)
        return _clamp(SPREAD_MULTIPLE * spread, *SPREAD_BOUNDS), False
    if rule.kind == "time_left":
        minutes = _num(inputs.minutes)
        if minutes is None:
            return CONTROL_TARGET, True
        return _clamp(TIME_LEFT_BASE * math.sqrt(max(1.0, minutes) / TIME_LEFT_REF_MIN), *TIME_LEFT_BOUNDS), False
    if rule.kind == "reachable":
        sigma, delta, spot, paid, minutes = (_num(inputs.sigma), _num(inputs.delta), _num(inputs.spot), _num(inputs.paid),
                                             _num(inputs.minutes))
        if (sigma is None or sigma < 0.0 or delta is None or spot is None or spot <= 0.0 or paid is None or paid <= 0.0
                or minutes is None or minutes <= 0.0):
            return CONTROL_TARGET, True
        gamma = _num(inputs.gamma) or 0.0                 # a missing gamma is 0 in the formula, as in the research: known, not a fallback
        move = REACH_QUANTILE * sigma * math.sqrt(minutes) * spot
        gain = abs(delta) * move + 0.5 * abs(gamma) * move * move
        return _clamp(gain / paid, *REACH_BOUNDS), False
    raise ValueError(f"unknown rule kind {rule.kind!r}")


def rule_dials(base: wl.Dials, target: float, rule_id: str) -> wl.Dials:
    """The control's dials with ONE key replaced: the take-profit. Refuses a target outside the setting's range (the live reader would silently use 0.15). The
    result carries its own hash (the family, the rule and the values)."""
    value = _num(target)
    if value is None or not TARGET_RANGE[0] <= value <= TARGET_RANGE[1]:
        raise ValueError(f"a take-profit of {target!r} is outside the setting's range {TARGET_RANGE}: the live reader would use 0.15")
    values = dict(base.values)
    values["long_term_take_profit_fraction"] = value
    digest = hashlib.sha256(json.dumps({"family": FAMILY, "rule": rule_id, "ladder": base.ladder, "values": values},
                                       sort_keys=True, default=str).encode()).hexdigest()[:12]
    return wl.Dials(ladder=base.ladder, effective_from=base.effective_from,
                    source=f"{FAMILY} {rule_id}: {base.source}", values=values, hash=digest)


def _profile_mismatch(dials: wl.Dials) -> str | None:
    """A sentence when the profile the live reader builds from ``dials`` does not read the rule's take-profit back (it would grade at a silent 15%), else ``None``."""
    target = float(dials.values["long_term_take_profit_fraction"])                    # type: ignore[arg-type]
    read = profile_from_config(dials.values).take_profit_fraction
    if abs(read - target) > 1e-12:
        return f"the live reader built a take-profit of {read} from the rule's {target}: it would have graded at a silent {read}"
    return None


def _control_hash(dials: wl.Dials) -> str:
    """The hash of the control's dials WITHOUT the take-profit: a change of any other key is a break of the count (open question Q6)."""
    values = {k: v for k, v in dials.values.items() if k != "long_term_take_profit_fraction"}
    return hashlib.sha256(json.dumps({"ladder": dials.ladder, "values": values}, sort_keys=True, default=str).encode()).hexdigest()[:12]


# ------------------------------------------------------------------------------------------------------ minutes and sigma
def minutes_left(entry: dt.datetime, *, dials: wl.Dials, schedule: Sequence[object] | None = None) -> float | None:
    """Minutes from ``entry`` to the day's same-day sale: the exchange calendar's close of the entry's Eastern session less the release-aware flatten window
    (20 minutes, 30 around a release: 15:40, 15:30 or 12:40 on a 13:00 close; never a typed 15:40). Negative once the sale is due. ``None`` on a closed day."""
    if entry.tzinfo is None:
        raise ValueError("entry must be timezone-aware")
    session = session_for(market_date(entry))
    if session is None:
        return None
    flat = ExitRules(close_before_end_min=float(dials.values["close_before_end_min"]),              # type: ignore[arg-type]
                     pre_release_extra_flatten_min=float(dials.values["pre_release_extra_flatten_min"]))   # type: ignore[arg-type]
    window = event_aware_rules(entry, flat, _calendar(schedule)).close_before_end_min
    return ((session.close - dt.timedelta(minutes=window)) - entry).total_seconds() / 60.0


@dataclass(frozen=True, slots=True)
class FinalTimes:
    """``{bar open: the instant the bar book made it final}`` for the day's TSLA one-minute bars, and the lines of the file that did not parse."""

    times: dict[dt.datetime, dt.datetime]
    skipped: int


def final_times(path: str | Path) -> FinalTimes:
    """The stamp on the LAST ``final`` line of each TSLA one-minute bar of a ``bars/webull-<day>.jsonl`` file (the bar book's own cycle clock: 37 s after the bar's
    close at the median). Read only. A line that does not parse is skipped and counted; a bar whose last final line has no stamp has none (it is not used by
    :func:`sigma_before`); a missing file is an empty answer."""
    times: dict[dt.datetime, dt.datetime] = {}
    skipped = 0
    try:
        with open(path, encoding="utf-8") as handle:
            for line in handle:
                text = line.strip()
                if not text:
                    continue
                try:
                    rec = json.loads(text)
                except ValueError:
                    skipped += 1
                    continue
                if not isinstance(rec, dict) or rec.get("kind") != "final" or rec.get("symbol") != "TSLA" or rec.get("interval") != "1m":
                    continue
                bar = _aware(rec.get("bar_ts"))
                if bar is None:
                    skipped += 1
                    continue
                final = _aware(rec.get("final_at"))
                if final is None:
                    times.pop(bar, None)                     # the LAST final line wins: one with no stamp leaves the bar unstamped
                else:
                    times[bar] = final
    except OSError:
        return FinalTimes({}, 0)
    return FinalTimes(times, skipped)


@dataclass(frozen=True, slots=True)
class SigmaReading:
    sigma: float | None
    returns: int
    holes: int
    bad: int
    bars_used: int


def sigma_before(entry: dt.datetime, bars: Iterable[er.Bar], finals: FinalTimes | Mapping[dt.datetime, dt.datetime]) -> SigmaReading:
    """Option B's ``sigma_1m`` over the bars FINAL AT THE ENTRY (point in time): the population standard deviation of ``ln(close_i / close_(i-1))`` over the day's
    regular-session one-minute bars, a pair used only when its two stamps are exactly 60 s apart (a pair across a hole is skipped and counted), a close that is not a
    finite number above zero skipping its pairs (counted), at least :data:`MIN_RETURNS` returns else ``None``.

    A bar is used only when ``bar.ts + 60 s <= entry`` AND the bar book had made it final at or before the entry (its ``final_at``): a bar with no ``final_at`` is out.
    The research used ``bar.ts + 1 min <= entry`` on the after-close file, which sometimes read a bar that was not final yet (the bar book makes a bar final some seconds
    after its close)."""
    if entry.tzinfo is None:
        raise ValueError("entry must be timezone-aware")
    stamps = finals.times if isinstance(finals, FinalTimes) else finals
    day = market_date(entry)
    session = session_for(day)
    one_minute = dt.timedelta(seconds=60)
    used = []
    for bar in bars:
        final = stamps.get(bar.ts)
        if (market_date(bar.ts) == day and (session is None or session.open <= bar.ts < session.close)
                and bar.ts + one_minute <= entry and final is not None and final <= entry):
            used.append(bar)
    used.sort(key=lambda b: b.ts)
    returns: list[float] = []
    holes = bad = 0
    for prev, cur in itertools.pairwise(used):
        if cur.ts - prev.ts != one_minute:
            holes += 1
            continue
        a, b = _num(prev.c), _num(cur.c)
        if a is None or b is None or a <= 0.0 or b <= 0.0:
            bad += 1
            continue
        returns.append(math.log(b / a))
    sigma = statistics.pstdev(returns) if len(returns) >= MIN_RETURNS else None
    return SigmaReading(sigma, len(returns), holes, bad, len(used))


# ------------------------------------------------------------------------------------------------------------ the trail rung
class TrailRung:
    """The trail of ``trail_after_15`` for ONE walk (fresh state each time): ``peak`` is the highest fresh printed bid since the fill, ``armed`` is True once a fresh printed
    bid reached +15% of the price paid. Called AFTER the live exit's own decision, and only when that held: it sells when ``armed`` and a fresh printed bid is at or under
    90% of the peak. A bid is fresh when it is a finite number above zero on a quote 0 to 30 s old; a stale, unaged or one-sided bid neither arms nor raises the peak."""

    __slots__ = ("armed", "peak")

    def __init__(self) -> None:
        self.peak: float | None = None
        self.armed = False

    def __call__(self, *, now: dt.datetime, entry_price: float, printed_bid: float | None, quote_age_s: float | None) -> ExitDecision | None:
        bid, age, paid = _num(printed_bid), _num(quote_age_s), _num(entry_price)
        if bid is None or bid <= 0.0 or age is None or not 0.0 <= age <= FRESH_S or paid is None or paid <= 0.0:
            return None
        self.peak = bid if self.peak is None else max(self.peak, bid)
        if bid / paid - 1.0 >= TRAIL_ARM - EDGE_TOLERANCE:
            self.armed = True
        if self.armed and bid <= TRAIL_KEEP * self.peak + EDGE_TOLERANCE:
            return ExitDecision(reason=TRAIL_REASON,                                              # type: ignore[arg-type]
                                detail=f"trail: a fresh printed bid ${bid:.2f} is at or under {TRAIL_KEEP:.0%} of the peak ${self.peak:.2f} "
                                       f"after +{TRAIL_ARM:.0%} was seen", urgency="immediate")
        return None


# -------------------------------------------------------------------------------------------------------------- the real-lot walk
@dataclass(frozen=True, slots=True)
class LotResult:
    """One rule's replay of one real lot. ``status`` is ``sold`` (``at``, ``price``, ``reason`` and ``net`` after modelled fees are set), ``path_started_late``,
    ``path_ended`` (no closing decision on the recorded path), ``no_path`` (a path that could not be read) or ``failed``. Never a sale that did not happen."""

    rule_id: str
    status: str
    at: dt.datetime | None = None
    price: float | None = None
    reason: str | None = None
    net: float | None = None
    why: str | None = None


def _stop_memory_applies(values: Mapping[str, object], profile: Any) -> bool:
    """The engine's gate for the stop's memory (``Engine._stop_reading``): the switch exactly ``True`` AND the profile exactly ``paper`` AND the reader of the dials says the
    rule is on (a hard line above the stop line). Anything else is the plain stop, and ``decide`` is then handed no memory. ``long_term_stop_second_reading`` and
    ``profile`` are pinned in every dials row (``what_if_ladder``), so a row before Mon 30 Nov 2026 is the plain stop."""
    return values.get("long_term_stop_second_reading") is True and values.get("profile") == "paper" and bool(getattr(profile, "stop_second_reading", False))


def walk_lot(lot: sp.StopPairLot, *, dials: wl.Dials, rule: Rule, schedule: Sequence[object] | None = None) -> LotResult:
    """The LIVE ``long_term_exits.decide`` driven over ``stop_pair.merged_path(lot)`` under ``dials`` (the rule's: the control's with the take-profit replaced).

    At each fresh point after the fill: the profit floor's memory is updated BEFORE the decision (as the engine does), ``decide`` is asked with the point's bid as the
    mark, the sellable price and the printed bid, the point's age, the release-aware flatten window of the point's day and the next event date; when it holds and the rule
    is the trail, the trail is asked. The first closing decision sells at the bid of the SAME point. A path whose first fresh point is more than ``START_GAP_S`` after the
    fill (or that has none) is ``path_started_late``; a path with no closing decision is ``path_ended``: neither is ever read as the lot's real sale.

    **The stop's second reading (LONG-TERM-STOP-2READINGS, 27 Nov 2026).** From Mon 30 Nov the live stop sells at the second fresh printed bid in a row at or under its line (or
    at once at the hard line), and the engine keeps the previous fresh bid of each lot for it. The walk keeps the same memory, as the engine does: ONE memory for each walk
    (a fresh one for each lot and each rule, the engine's key being the lot), handed to ``decide`` as ``stop_previous_bid`` with ``stop_memory`` only where the engine's own
    gate holds (:func:`_stop_memory_applies`), and moved on AFTER the decision by :func:`long_term_exits.next_stop_reading` with the point's own bid and age: a fresh bid
    above the line is the previous reading of the next one (the count starts again), a stale point neither counts nor resets (``merged_path`` leaves such points out, and
    the age is still handed on). Without it the real-lot control replayed the plain stop while the live bot and ``grade_row`` ran two readings."""
    rid = rule.id
    if lot.path_why:
        return LotResult(rid, "no_path", why=lot.path_why)
    try:
        mismatch = _profile_mismatch(dials)
        if mismatch is not None:
            return LotResult(rid, "failed", why=f"take-profit mismatch: {mismatch}")
        profile = profile_from_config(dials.values)
        path = sp.merged_path(lot)
        if not path:
            return LotResult(rid, "path_started_late", why="no fresh recorded bid of the lot's contract after the fill")
        if (path[0].at - lot.opened_at).total_seconds() > sp.START_GAP_S:
            return LotResult(rid, "path_started_late", why=f"the first fresh bid is {(path[0].at - lot.opened_at).total_seconds():.0f} s after the fill "
                                                           f"(over {sp.START_GAP_S:.0f} s): a stop or a target may have been crossed before it")
        expiry = parse_occ_symbol(lot.occ_symbol)[1]
        flat = ExitRules(close_before_end_min=float(dials.values["close_before_end_min"]),         # type: ignore[arg-type]
                         pre_release_extra_flatten_min=float(dials.values["pre_release_extra_flatten_min"]))   # type: ignore[arg-type]
        calendar = _calendar(schedule)
        trail = TrailRung() if rule.kind == "trail" else None
        peak: float | None = None
        memory = _stop_memory_applies(dials.values, profile)
        stop_prev: float | None = None                         # a fresh memory for each lot and each rule: the engine keys it by the lot
        for point in path:
            if point.at <= lot.opened_at:
                continue
            peak = long_term_exits.next_floor_peak(peak, point.bid, point.bid, point.age_s)
            decision_ = long_term_exits.decide(
                now=point.at, entry_price=lot.paid, mark=point.bid, sellable=point.bid, opened_at=lot.opened_at, expiry=expiry,
                config=dials.values, next_event_date=_next_event_date(point.at, calendar), printed_bid=point.bid, quote_age_s=point.age_s,
                profile=profile, close_before_end_min=event_aware_rules(point.at, flat, calendar).close_before_end_min, floor_peak=peak,
                stop_previous_bid=stop_prev if memory else None, stop_memory=memory)
            # The stop's memory moves on AFTER the decision, with the very bid and age `decide` read: `decide` is never judged against its own reading.
            stop_prev = long_term_exits.next_stop_reading(stop_prev, point.bid, point.bid, point.age_s)
            if not decision_.should_close and trail is not None:
                extra = trail(now=point.at, entry_price=lot.paid, printed_bid=point.bid, quote_age_s=point.age_s)
                if extra is not None:
                    decision_ = extra
            if decision_.should_close:
                price = float(point.bid)                                                                # type: ignore[arg-type]
                fees = sum(round_trip_fees(market_date(point.at), lot.quantity, price))
                return LotResult(rid, "sold", at=point.at, price=price, reason=str(decision_.reason),
                                 net=(price - lot.paid) * 100.0 * lot.quantity - fees)
        last = path[-1].at.astimezone(ET)
        return LotResult(rid, "path_ended", why=f"the recorded path ends at {last:%H:%M:%S} ET with no closing decision under this rule")
    except Exception as exc:                                                    # one lot must not take the others down
        log.warning("take-profit shadow: lot %s rule %s raised %s", lot.occ_symbol, rid, type(exc).__name__, exc_info=True)
        return LotResult(rid, "failed", why=f"the walk raised {type(exc).__name__}: {exc}")


def make_lot(trip: Any, path: Any, rows: Sequence[Mapping[str, Any]] | None, *, rows_note: str | None = None) -> sp.StopPairLot:
    """A ``stop_pair`` lot from a closed round trip, its recorded held path (``None``: none was recorded) and the option book's rows of its contract (``None``: the book
    could not be read). The continuation after the real exit takes the Webull source only (a row with no source reads Webull, as the F14 reader does); a carried copy is
    dropped later by the path's own freshness rule. No held path and no book are a lot LEFT OUT with the reason, never a path with no bid."""
    held = tuple(sp.PathPoint(at, _num(bid), _num(age)) for at, bid, age in (path.samples if path is not None else ()))
    why = None
    if path is None:
        why = "no held path was recorded for this lot (the position-price record has no entry for it)"
    elif rows is None:
        why = rows_note or "the option book could not be read, so there is no path after the sale"
    after = () if rows is None else tuple(
        sp.PathPoint(r["snapshot_ts"], _num(r.get("bid")), _num(r.get("quote_age_s")), _flag(r.get("carried"))) for r in rows
        if str(r.get("source") or "webull").startswith("webull"))
    sold = trip.why_sold or {}
    return sp.StopPairLot(trip.occ_symbol, int(trip.quantity), trip.opened_at, trip.closed_at, float(trip.entry_price), float(trip.exit_price),
                          float(trip.net), str(sold.get("reason") or "") or None, str(sold.get("detail") or "") or None, held, after, why)


BOOK_COLUMNS = ["bid", "ask", "quote_age_s", "carried", "source"]


def read_lot_book(book_root: str | Path, day: dt.date, occ_symbols: Sequence[str]) -> tuple[dict[str, list[dict]] | None, str | None]:
    """The recorded book rows of ``day`` for ``occ_symbols``, by contract, oldest first: ONE filtered read (the F14 reader's shape). ``(None, why)`` when it cannot be
    read: unknown is not "no rows". Read only."""
    wanted = sorted(set(occ_symbols))
    if not wanted:
        return {}, None
    try:
        from tbot.storage.option_book import load_option_book

        frame = load_option_book(Path(book_root), day, day, columns=BOOK_COLUMNS, occ_symbols=wanted)
    except Exception as exc:
        return None, f"the option book of {day} could not be read ({type(exc).__name__}: {str(exc)[:120]})"
    out: dict[str, list[dict]] = {occ: [] for occ in wanted}
    skipped = frame.attrs.get("skipped_files") if hasattr(frame, "attrs") else None
    for record in frame.to_dict("records"):
        stamp = record.get("snapshot_ts")
        if stamp is None or not hasattr(stamp, "to_pydatetime"):
            continue
        record = dict(record)
        record["snapshot_ts"] = stamp.to_pydatetime()
        out.setdefault(str(record.get("occ_symbol")), []).append(record)
    for rows in out.values():
        rows.sort(key=lambda r: r["snapshot_ts"])
    return out, (f"{len(skipped)} option-book file(s) were unreadable and skipped" if skipped else None)


# ----------------------------------------------------------------------------------------------------- the candidate grade
@dataclass(frozen=True, slots=True)
class CandidateGrade:
    """One candidate row graded under one rule: the target it got, whether that was the counted fallback, and the what-if grader's grade (``None`` with ``why`` when the
    rule's dials could not be built: never a grade at a silent 15%)."""

    rule_id: str
    row_id: int
    target: float
    fell_back: bool
    grade: wl.LadderGrade | None
    why: str | None = None

    @property
    def net(self) -> float | None:
        return None if self.grade is None else self.grade.net


def inputs_for_row(row: shadow_db.PredictionRow, *, bars: Iterable[er.Bar] | None, finals: FinalTimes | Mapping | None,
                   schedule: Sequence[object] | None = None) -> RuleInputs:
    """The inputs of the rules for one candidate row: its quote, Greeks, spot and price paid, the minutes to the same-day sale and sigma from the bars final at its instant."""
    base = wl.dials_at(wl.LONG_TERM_LADDER, row.cycle_at)
    minutes = None if base is None else minutes_left(row.cycle_at, dials=base, schedule=schedule)
    sigma = sigma_before(row.cycle_at, bars, finals).sigma if bars and finals is not None else None
    return RuleInputs(bid=row.bid, ask=row.ask, delta=row.delta, gamma=row.gamma, spot=row.spot, paid=row.entry_price, entry=row.cycle_at,
                      sigma=sigma, minutes=minutes)


def grade_candidate(row: shadow_db.PredictionRow, observations: Sequence[wl.Observation], *, rule: Rule, inputs: RuleInputs,
                    schedule: Sequence[object] | None = None) -> CandidateGrade:
    """``wl.grade_row`` under the rule's dials (the control's with the take-profit replaced) and, for the trail, a fresh :class:`TrailRung` as ``extra_rung``."""
    target, fell_back = target_for(rule, inputs)
    base = wl.dials_at(wl.LONG_TERM_LADDER, row.cycle_at)
    if base is None:
        return CandidateGrade(rule.id, row.id, target, fell_back, wl.grade_row(row, observations, schedule=schedule))
    dials = rule_dials(base, target, rule.id)
    mismatch = _profile_mismatch(dials)
    if mismatch is not None:
        return CandidateGrade(rule.id, row.id, target, fell_back, None, mismatch)
    rung = TrailRung() if rule.kind == "trail" else None
    return CandidateGrade(rule.id, row.id, target, fell_back,
                          wl.grade_row(row, observations, dials=dials, schedule=schedule, extra_rung=rung))


def thinned(rows: Iterable[shadow_db.PredictionRow]) -> list[shadow_db.PredictionRow]:
    """One entry every :data:`THIN_GAP_MIN` minutes a session, chosen BEFORE any grade (so no rule can choose its own sample): sort by ``(cycle_at, id)``, keep the first, keep
    each next row at least 30 minutes after the last KEPT row of its session."""
    kept: list[shadow_db.PredictionRow] = []
    last: dict[dt.date, dt.datetime] = {}
    gap = dt.timedelta(minutes=THIN_GAP_MIN)
    for row in sorted(rows, key=lambda r: (r.cycle_at, r.id)):
        key = row.market_date
        if key in last and row.cycle_at - last[key] < gap:
            continue
        kept.append(row)
        last[key] = row.cycle_at
    return kept


# ---------------------------------------------------------------------------------------------------------------- the day type
@dataclass(frozen=True, slots=True)
class DayType:
    """The session's hindsight label: ``trend`` when ``abs(close - open) >= 0.5 x (high - low)`` of its final bars, else ``choppy``; ``unknown`` with ``why`` when fewer than
    95% of its minutes have a final bar or the range is zero. ``flips`` and ``flip_label`` are the direction line's, printed as information only."""

    label: str
    ratio: float | None
    open: float | None
    close: float | None
    high: float | None
    low: float | None
    bars: int
    expected: int
    flips: int | None
    flip_label: str | None
    why: str | None = None


def day_type(bars: Iterable[er.Bar] | None, session: Any) -> DayType:
    """The day type from the session's FINAL one-minute bars (section 4.6): a whole-session HINDSIGHT label, a stratum for the decision rule and never an input of a rule."""
    inside = sorted((b for b in (bars or ()) if session.open <= b.ts < session.close), key=lambda b: b.ts)
    expected = round((session.close - session.open).total_seconds() / 60.0)
    need = round(BAR_COVERAGE * expected)
    if not inside:
        return DayType("unknown", None, None, None, None, None, 0, expected, None, None, "no final one-minute bar of the session was read")
    if len(inside) < need:
        return DayType("unknown", None, None, None, None, None, len(inside), expected, None, None,
                       f"{len(inside)} of {expected} minutes have a final bar (under 95%: {need} are needed)")
    o, c = inside[0].o, inside[-1].c
    hi, lo = max(b.hi for b in inside), min(b.lo for b in inside)
    if not all(math.isfinite(x) for x in (o, c, hi, lo)) or o <= 0.0:
        return DayType("unknown", None, None, None, None, None, len(inside), expected, None, None, "a price of the session is not a finite number")
    if hi == lo:
        return DayType("unknown", None, o, c, hi, lo, len(inside), expected, None, None, "the session's high equals its low: a range of zero has no body to range")
    ratio = abs(c - o) / (hi - lo)
    last_sign: int | None = None
    flips = 0
    for b in inside:
        move = (b.c - o) / o
        if abs(move) >= FLIP_LINE:
            sign = 1 if move > 0 else -1
            flips += last_sign is not None and sign != last_sign
            last_sign = sign
    return DayType("trend" if ratio >= DAY_TYPE_CUT else "choppy", ratio, o, c, hi, lo, len(inside), expected, flips,
                   "choppy" if flips >= 2 else "trend")


# ------------------------------------------------------------------------------------------------------------------- the day
@dataclass(frozen=True, slots=True)
class LotCase:
    """A closed real lot (as a ``stop_pair`` lot with its recorded paths) and the candidate row it was bought from (``None``: no row matched)."""

    lot: sp.StopPairLot
    row: shadow_db.PredictionRow | None = None

    @property
    def manual(self) -> bool:
        return str(self.lot.reason or "") == OPERATOR_SELL


@dataclass(frozen=True, slots=True)
class LotDay:
    occ_symbol: str
    opened_at: dt.datetime
    matched: bool
    manual: bool
    complete: bool
    left_out_why: str | None
    targets: dict[str, float]
    fallbacks: dict[str, bool]
    results: dict[str, LotResult]
    real_net: float
    real_reason: str | None


@dataclass(frozen=True, slots=True)
class RuleCandidates:
    """One rule's candidate sample of the session. ``paired`` rows have a net under the rule AND under the control; ``g`` is the mean paired difference over them (``None``
    when none). ``all_*`` is over EVERY row of the session, overlapping rows: a count and a sum that overstate, never a decision input."""

    rule_id: str
    targets: tuple[float, ...]
    fallbacks: int
    graded: int
    paired: int
    unpaired: int
    g: float | None
    nets: dict[int, float | None]
    all_paired: int
    all_sum: float | None
    diffs: tuple[float, ...] = ()
    """The paired differences of the thinned rows (net under the rule - net under the control), in row order: what ``g`` is the mean of. Empty for the control."""


@dataclass(frozen=True, slots=True)
class RealStats:
    """A rule on the real lots that every rule could replay: ``n`` lots, the sum and the mean of the paired differences against the control (for the control itself, of its own nets)."""

    n: int
    total: float | None
    mean: float | None
    values: tuple[float, ...] = ()
    """The per-lot paired differences (for the control: its own nets), in lot order: what ``total`` is the sum of."""


@dataclass(frozen=True, slots=True)
class Fidelity:
    """The control's replay against the real exit of the lots whose exit was the rule's own (hand sales left out)."""

    lots: int
    manual: int
    within_15: int
    same_reason: int
    mean_abs: float | None
    max_abs: float | None


@dataclass(frozen=True, slots=True)
class ShadowDay:
    day: dt.date
    close_label: str
    rows: int
    thinned_ids: tuple[int, ...]
    candidates: dict[str, RuleCandidates]
    lots: tuple[LotDay, ...]
    lots_read: bool
    real: dict[str, RealStats]
    real_left_out: int
    real_manual: int
    real_unmatched: int
    fidelity: Fidelity
    day_type: DayType
    degraded: bool | None
    drift: tuple[str, ...]
    control_hash: str | None
    control_hashes: tuple[str, ...]
    counted: bool
    not_counted: tuple[str, ...]
    notes: tuple[str, ...] = ()


def _mean(values: Sequence[float]) -> float | None:
    return statistics.fmean(values) if values else None


def build_day(day: dt.date, *, rows: Sequence[shadow_db.PredictionRow], observations: Mapping[tuple[str, dt.date], Sequence[wl.Observation]],
              bars: Sequence[er.Bar] | None, finals: FinalTimes | Mapping | None, lots: Sequence[LotCase] | None, degraded: bool | None,
              drift: Sequence[str] = (), schedule: Sequence[object] | None = None, notes: Sequence[str] = ()) -> ShadowDay:
    """The session's record: both samples under every rule, with every count and reason. Pure (no I/O).

    ``rows`` are the session's candidate rows (a row before the 19 Nov regime, without a price or of another day is dropped); ``observations`` the recorded book by
    ``(contract, date)``; ``bars`` and ``finals`` the final one-minute bars and their ``final_at`` stamps; ``lots`` the real lots (``None``: they could not be read);
    ``degraded`` the review's verdict on the day (``None``: not read, and an unread quality is not "not degraded"); ``drift`` the grader's dials-table drift lines
    (non-empty is STALE)."""
    session = session_for(day)
    close_label = "13:00 close" if session is not None and session.is_early_close else "normal close"
    bars_t = tuple(bars or ())
    finals_o = finals if finals is not None else FinalTimes({}, 0)
    all_rows = [r for r in rows if r.market_date == day and r.cycle_at is not None and r.cycle_at.tzinfo is not None
                and r.cycle_at >= wl.SAME_DAY_REGIME_START and _num(r.entry_price) is not None and r.entry_price > 0.0]
    thin = thinned(all_rows)
    thin_ids = tuple(r.id for r in thin)
    inputs = {r.id: inputs_for_row(r, bars=bars_t, finals=finals_o, schedule=schedule) for r in all_rows}
    grades: dict[tuple[str, int], CandidateGrade] = {}
    for r in all_rows:
        obs = observations.get((r.occ_symbol, r.market_date), ())
        for rule in RULES:
            try:
                grades[(rule.id, r.id)] = grade_candidate(r, obs, rule=rule, inputs=inputs[r.id], schedule=schedule)
            except Exception as exc:                                            # one row must not take the day down
                log.warning("take-profit shadow: row %s rule %s raised %s", r.id, rule.id, type(exc).__name__, exc_info=True)
                target, fell = target_for(rule, inputs[r.id])
                grades[(rule.id, r.id)] = CandidateGrade(rule.id, r.id, target, fell, None, f"raised {type(exc).__name__}: {exc}")
    candidates: dict[str, RuleCandidates] = {}
    for rule in RULES:
        nets = {rid: grades[(rule.id, rid)].net for rid in thin_ids}
        if rule is CONTROL:
            pairs = [v for v in nets.values() if v is not None]
            all_pairs = [grades[(rule.id, r.id)].net for r in all_rows if grades[(rule.id, r.id)].net is not None]
            g, total, thin_diffs = None, None, ()
            paired, all_paired = len(pairs), len(all_pairs)
        else:
            diffs = [nets[rid] - grades[(CONTROL.id, rid)].net for rid in thin_ids                       # type: ignore[operator]
                     if nets[rid] is not None and grades[(CONTROL.id, rid)].net is not None]
            all_diffs = [grades[(rule.id, r.id)].net - grades[(CONTROL.id, r.id)].net for r in all_rows          # type: ignore[operator]
                         if grades[(rule.id, r.id)].net is not None and grades[(CONTROL.id, r.id)].net is not None]
            g, total, thin_diffs = _mean(diffs), (sum(all_diffs) if all_diffs else None), tuple(diffs)
            paired, all_paired = len(diffs), len(all_diffs)
        candidates[rule.id] = RuleCandidates(
            rule.id, tuple(grades[(rule.id, r.id)].target for r in all_rows), sum(1 for r in all_rows if grades[(rule.id, r.id)].fell_back),
            sum(1 for v in nets.values() if v is not None), paired, len(thin_ids) - paired, g, nets, all_paired, total, thin_diffs)
    lot_days = [] if lots is None else [_walk_case(case, bars=bars_t, finals=finals_o, schedule=schedule) for case in lots]
    real, left_out, manual, unmatched, fidelity = _real_stats(lot_days)
    dtype = day_type(bars_t, session) if session is not None else DayType("unknown", None, None, None, None, None, 0, 0, None, None, "no session")
    hashes = sorted({_control_hash(d) for d in (wl.dials_at(wl.LONG_TERM_LADDER, r.cycle_at) for r in thin) if d is not None}
                    | {_control_hash(d) for d in (wl.dials_at(wl.LONG_TERM_LADDER, c.lot.opened_at) for c in (lots or ())) if d is not None})
    reasons: list[str] = []
    if day < COUNTED_FROM:
        reasons.append(f"in sample (before {COUNTED_FROM:%a %d %b %Y}): shown, never counted; the family was chosen on these days")
    if degraded is None:
        reasons.append("the day's quality was not read: an unread quality is not 'not degraded'")
    elif degraded:
        reasons.append("the review marks the day degraded (under half of its minutes usable)")
    if dtype.label == "unknown":
        reasons.append(f"the day type is unknown: {dtype.why}")
    no_pair = [rule.id for rule in RIVALS if candidates[rule.id].paired == 0]
    if no_pair:
        reasons.append("no thinned candidate row is paired under: " + ", ".join(no_pair))
    if drift:
        reasons.append("STALE: the grader's dials table no longer says the live rules (" + "; ".join(drift) + "): add a dated row and run the session again")
    if len(hashes) > 1:
        reasons.append("the control's dials changed inside the session")
    return ShadowDay(day, close_label, len(all_rows), thin_ids, candidates, tuple(lot_days), lots is not None, real, left_out, manual, unmatched,
                     fidelity, dtype, degraded, tuple(drift), hashes[0] if len(hashes) == 1 else None, tuple(hashes), not reasons, tuple(reasons),
                     tuple(notes))


def _walk_case(case: LotCase, *, bars: Sequence[er.Bar], finals: FinalTimes | Mapping, schedule: Sequence[object] | None) -> LotDay:
    lot = case.lot
    base = wl.dials_at(wl.LONG_TERM_LADDER, lot.opened_at)
    if case.row is not None:
        inputs = inputs_for_row(case.row, bars=bars, finals=finals, schedule=schedule)
    else:
        minutes = None if base is None else minutes_left(lot.opened_at, dials=base, schedule=schedule)
        sigma = sigma_before(lot.opened_at, bars, finals).sigma if bars else None
        inputs = RuleInputs(None, None, None, None, None, lot.paid, lot.opened_at, sigma, minutes)
    targets: dict[str, float] = {}
    fallbacks: dict[str, bool] = {}
    results: dict[str, LotResult] = {}
    for rule in RULES:
        target, fell = target_for(rule, inputs)
        targets[rule.id], fallbacks[rule.id] = target, fell
        if base is None:
            results[rule.id] = LotResult(rule.id, "failed", why="the grader's dials table has no row at the lot's entry")
        else:
            results[rule.id] = walk_lot(lot, dials=rule_dials(base, target, rule.id), rule=rule, schedule=schedule)
    bad = [results[r.id] for r in RULES if results[r.id].status != "sold"]
    complete = not bad
    why = None if complete else f"{bad[0].rule_id}: {bad[0].status}: {bad[0].why}"
    return LotDay(lot.occ_symbol, lot.opened_at, case.row is not None, case.manual, complete, why, targets, fallbacks, results, lot.net, lot.reason)


def _real_stats(lot_days: Sequence[LotDay]) -> tuple[dict[str, RealStats], int, int, int, Fidelity]:
    complete = [d for d in lot_days if d.complete]
    real: dict[str, RealStats] = {}
    for rule in RULES:
        if rule is CONTROL:
            vals = [d.results[rule.id].net for d in complete]
        else:
            vals = [d.results[rule.id].net - d.results[CONTROL.id].net for d in complete]       # type: ignore[operator]
        real[rule.id] = RealStats(len(vals), sum(vals) if vals else None, _mean(vals), tuple(vals))   # type: ignore[arg-type]
    own = [d for d in complete if not d.manual]
    errors = [abs(d.results[CONTROL.id].net - d.real_net) for d in own]                         # type: ignore[operator]
    fidelity = Fidelity(len(own), sum(1 for d in lot_days if d.manual), sum(1 for e in errors if e <= PASS_USD),
                        sum(1 for d in own if d.results[CONTROL.id].reason == d.real_reason), _mean(errors), max(errors) if errors else None)
    return (real, sum(1 for d in lot_days if not d.complete), sum(1 for d in lot_days if d.manual), sum(1 for d in lot_days if not d.matched),
            fidelity)


# --------------------------------------------------------------------------------------------------------- the record (JSON)
def to_json(day: ShadowDay) -> dict[str, Any]:
    """The side file: plain values only, no NaN and no infinity (``json.dumps(..., allow_nan=False)`` passes). The decision rule on later evenings reads it."""
    dtp = day.day_type
    rules: dict[str, Any] = {}
    for rule in RULES:
        c = day.candidates[rule.id]
        ts = sorted(c.targets)
        rules[rule.id] = {
            "g": _round(c.g), "paired": c.paired, "unpaired": c.unpaired, "graded": c.graded, "fallbacks": c.fallbacks,
            "target_min": _round(ts[0]) if ts else None, "target_median": _round(statistics.median(ts)) if ts else None,
            "target_max": _round(ts[-1]) if ts else None, "all_paired": c.all_paired, "all_sum": _round(c.all_sum, 2)}
    real_rules = {rid: {"n": s.n, "sum": _round(s.total, 2), "mean": _round(s.mean, 4)} for rid, s in day.real.items()}
    fid = day.fidelity
    return {
        "family": FAMILY, "schema": SCHEMA, "day": day.day.isoformat(), "close": day.close_label, "counted": day.counted,
        "not_counted": list(day.not_counted), "in_sample": day.day < COUNTED_FROM, "degraded": day.degraded,
        "day_type": {"label": dtp.label, "ratio": _round(dtp.ratio), "open": _round(dtp.open), "close": _round(dtp.close), "high": _round(dtp.high),
                     "low": _round(dtp.low), "bars": dtp.bars, "expected": dtp.expected, "flips": dtp.flips, "flip_label": dtp.flip_label,
                     "why": dtp.why},
        "control_hash": day.control_hash, "control_hashes": list(day.control_hashes), "stale": list(day.drift),
        "candidates": {"rows": day.rows, "thinned": len(day.thinned_ids), "rules": rules},
        "real": {"read": day.lots_read, "lots": len(day.lots), "complete": sum(1 for d in day.lots if d.complete), "left_out": day.real_left_out,
                 "manual": day.real_manual, "unmatched": day.real_unmatched, "rules": real_rules,
                 "left_out_why": [{"occ": d.occ_symbol, "why": d.left_out_why} for d in day.lots if not d.complete],
                 "fidelity": {"lots": fid.lots, "manual": fid.manual, "within_15": fid.within_15, "same_reason": fid.same_reason,
                              "mean_abs": _round(fid.mean_abs, 2), "max_abs": _round(fid.max_abs, 2)}},
        "notes": list(day.notes),
    }


def _valid_record(rec: object, day: dt.date) -> bool:
    return isinstance(rec, dict) and rec.get("family") == FAMILY and rec.get("schema") == SCHEMA and rec.get("day") == day.isoformat()


def load_records(out_dir: str | Path, day: dt.date) -> dict[dt.date, dict | None]:
    """The side files of EARLIER sessions of this family, read only: every trading day from the first session of the regime to the day before ``day``. A missing file, one that
    does not parse, one of another family or schema and one that names another day are ``None`` ("no record"): never pooled, never a zero session."""
    found: dict[dt.date, dict | None] = {}
    cursor = FIRST_SESSION
    while cursor < day:
        if is_trading_day(cursor):
            record = None
            try:
                loaded = json.loads((Path(out_dir) / SIDE_DIR / f"{cursor.isoformat()}.json").read_text(encoding="utf-8"))
                record = loaded if _valid_record(loaded, cursor) else None
            except (OSError, ValueError):
                record = None
            found[cursor] = record
        cursor += dt.timedelta(days=1)
    return found


# ------------------------------------------------------------------------------------------------------------ the decision
def bootstrap_bound(values: Sequence[float], rule_id: str) -> float | None:
    """The 90% lower bound: resample the SESSIONS (one number each) with replacement as many times as there are, :data:`BOOTSTRAP_N` times, and take the 500th smallest mean
    (the 5th percentile: the lower end of a two-sided 90% percentile interval). The seed is fixed per rule (the first 4 bytes of ``sha256(f"{FAMILY}|{rule_id}")``), so the
    same files give the same bound. ``None`` with no session."""
    vals = [float(v) for v in values]
    if not vals:
        return None
    seed = int.from_bytes(hashlib.sha256(f"{FAMILY}|{rule_id}".encode()).digest()[:4], "big")
    rng = random.Random(seed)
    n = len(vals)
    means = sorted(statistics.fmean(vals[rng.randrange(n)] for _ in range(n)) for _ in range(BOOTSTRAP_N))
    return means[BOUND_INDEX]


@dataclass(frozen=True, slots=True)
class Decision:
    rule_id: str
    status: str
    """``not_yet`` (condition a is not met), ``meets`` or ``fails``."""
    failed: tuple[str, ...]
    counted: int
    trend: int
    choppy: int
    mean_trend: float | None
    mean_choppy: float | None
    bound: float | None
    real_mean: float | None
    break_day: dt.date | None
    words: str


def decision(records: Mapping[dt.date, Mapping | None], rule: Rule) -> Decision:
    """The pre-registered rule (section 4.8) for one rule over the counted sessions since the last change of the control's dials. The family's own records only: a missing,
    foreign or in-sample record is not counted. ``ValueError`` for the control (it is the yardstick)."""
    if rule.id == CONTROL.id:
        raise ValueError("the control is the yardstick, not a rule under test")
    items = [(d, rec) for d, rec in sorted(records.items()) if d >= COUNTED_FROM and _valid_record(rec, d)]
    break_day: dt.date | None = None
    last_hash: str | None = None
    for d, rec in items:
        h = rec.get("control_hash")                                                 # type: ignore[union-attr]
        if h is None:
            continue
        if last_hash is not None and h != last_hash:
            break_day = d
        last_hash = h
    since = [(d, rec) for d, rec in items if break_day is None or d >= break_day]
    sessions: list[tuple[str, float, float | None]] = []
    for _d, rec in since:
        if rec.get("counted") is not True:                                          # type: ignore[union-attr]
            continue
        label = (rec.get("day_type") or {}).get("label")                           # type: ignore[union-attr]
        g = _num(((rec.get("candidates") or {}).get("rules") or {}).get(rule.id, {}).get("g"))     # type: ignore[union-attr]
        real = ((rec.get("real") or {}).get("rules") or {}).get(rule.id, {})       # type: ignore[union-attr]
        if label in ("trend", "choppy") and g is not None:
            sessions.append((label, g, _num(real.get("mean")) if real.get("n") else None))
    trend = [g for label, g, _ in sessions if label == "trend"]
    choppy = [g for label, g, _ in sessions if label == "choppy"]
    n = len(sessions)
    broke = f" The dials of the control changed on {break_day:%d %b %Y}; the count restarted there." if break_day is not None else ""
    if n < MIN_SESSIONS or len(trend) < MIN_TREND or len(choppy) < MIN_CHOPPY:
        words = f"not yet: {n} of {MIN_SESSIONS} counted sessions ({len(trend)} of {MIN_TREND} trend, {len(choppy)} of {MIN_CHOPPY} choppy).{broke}"
        return Decision(rule.id, "not_yet", (), n, len(trend), len(choppy), _mean(trend), _mean(choppy), None, None, break_day, words)
    bound = bootstrap_bound([g for _, g, _ in sessions], rule.id)
    reals = [r for _, _, r in sessions if r is not None]
    real_mean = _mean(reals)
    mean_trend, mean_choppy = _mean(trend), _mean(choppy)
    failed = []
    if not mean_trend > 0.0:                                                        # type: ignore[operator]
        failed.append("b")
    if not mean_choppy > 0.0:                                                       # type: ignore[operator]
        failed.append("c")
    if bound is None or not bound > 0.0:
        failed.append("d")
    if real_mean is None or real_mean < 0.0:
        failed.append("e")
    detail = (f" (mean on trend days ${mean_trend:+.2f}, on choppy days ${mean_choppy:+.2f}; 90% lower bound ${bound:+.2f}; "
              f"real lots {'no real lot in any counted session, so (e) is not met' if real_mean is None else f'mean ${real_mean:+.2f}'})")
    if failed:
        words = f"does not meet it (fails {', '.join(failed)}){detail}.{broke}"
        return Decision(rule.id, "fails", tuple(failed), n, len(trend), len(choppy), mean_trend, mean_choppy, bound, real_mean, break_day, words)
    words = ("meets the pre-registered rule" + detail + ". A hypothesis, not a finding: adopting it is option C and needs his explicit word and his word "
             f"on row 46 (R6).{broke}")
    return Decision(rule.id, "meets", (), n, len(trend), len(choppy), mean_trend, mean_choppy, bound, real_mean, break_day, words)


# -------------------------------------------------------------------------------------------------------------------- the report
def _usd(value: float | None, digits: int = 2) -> str:
    return "n/a" if value is None else f"${value:+,.{digits}f}"


THIN_CAVEAT = "the thinned rows overlap in time, so n is an upper bound on the independent windows"


def _reading(values: Sequence[float], day: dt.date, unit: str, caveat: str | None) -> str:
    """One sentence with the sample size, the net, the mean, the standard error (or why there is none: one session has none, its rows are not independent) and
    ``insufficient`` under the repository's floor of 30 (:mod:`tbot.research.pnl_summary`, the sentence the review's other money figures use)."""
    s = pnl.summarize(values, session_keys=[day] * len(values), unit=unit)
    text = pnl.summary_text(s, fees="after modelled fees")
    return f"{text} ({caveat})" if caveat else text


def render_lines(day: ShadowDay, decisions: Mapping[str, Decision], records: Mapping[dt.date, Mapping | None]) -> tuple[str, ...]:
    """The report block: full lines (none empty: the renderer prefixes each with '- ' unless it starts with two spaces). Every figure carries its label."""
    out = [f"Take-profit shadow (family {FAMILY}; offline: it changes nothing the bot does). Every figure is {LABEL}."]
    dtp = day.day_type
    if dtp.label == "unknown":
        kind = f"day type unknown ({dtp.why})"
    else:
        kind = (f"day type {dtp.label} (body to range {dtp.ratio:.2f}; the direction line's flips say {dtp.flip_label}, {dtp.flips} flip(s), information only; "
                "hindsight of the whole session, never an input of a rule)")
    status = "counted" if day.counted else "NOT counted: " + "; ".join(day.not_counted)
    out.append(f"  - Session {day.day} ({day.close_label}): {status}. {kind}.")
    out.append(f"  - Candidates (what-if: a fill at the row's ask that no order may have had; candidates favour winners): {day.rows} row(s), "
               f"{len(day.thinned_ids)} thinned to one entry a {THIN_GAP_MIN:.0f} minutes. Mean paired difference against 15% per entry, over the thinned rows "
               "paired for the rule:")
    for rule in RULES[1:]:
        c = day.candidates[rule.id]
        ts = sorted(c.targets)
        span = f"target {ts[0]:.1%} to {ts[-1]:.1%} (median {statistics.median(ts):.1%})" if ts else "no row"
        out.append(f"  - {rule.name}: {span}; {c.fallbacks} row(s) fell back to 15%; paired {c.paired} of {len(day.thinned_ids)} thinned (unpaired {c.unpaired}, "
                   f"never a zero); g {_usd(c.g)} a trade; {_reading(c.diffs, day.day, 'window', THIN_CAVEAT)}; all {day.rows} rows, overlapping, overstates: sum {_usd(c.all_sum, 0)} over {c.all_paired}.")
    control = day.candidates[CONTROL.id]
    out.append(f"  - The control (15%) graded {control.graded} of {len(day.thinned_ids)} thinned rows (the others are unknown, never zero).")
    if not day.lots_read:
        out.append("  - Real lots: not read (the round trips could not be read); the real-lot sample is empty for this session, not zero.")
    else:
        f = day.fidelity
        out.append(f"  - Real lots (Webull, same-day; the live exit walked over each lot's recorded bids, the sale at the bid of the point that decided; a hand sale is "
                   f"replaced by the rule's exit): {len(day.lots)} lot(s), {len(day.lots) - day.real_left_out} complete under every rule, {day.real_left_out} left out "
                   f"of every rule, {day.real_manual} hand sale(s), {day.real_unmatched} not matched to a candidate row (0.15 for the two rules that need the row).")
        for d in day.lots:
            if not d.complete:
                out.append(f"  - Left out: {d.occ_symbol} opened {d.opened_at.astimezone(ET):%H:%M} ET: {d.left_out_why}.")
        if day.lots:
            err = "n/a" if f.mean_abs is None else f"${f.mean_abs:.2f}"
            out.append(f"  - Fidelity: the control's replay against the real exit of {f.lots} rule-exit lot(s): {f.within_15} within $15 of the real net, the same exit "
                       f"reason on {f.same_reason}, mean difference {err} ({f.manual} hand sale(s) left out).")
        out.append("  - Real lots, one line for each rule, the paired differences against the control (net is the SUM over the lots that are complete under every "
                   "rule; the mean, the standard error and the bound are per lot; the lots of one session are not independent):")
        for r in RIVALS:
            out.append(f"  - Real lots, {r.name}: {_reading(day.real[r.id].values, day.day, 'lot', None)}.")
    counted = sorted(d for d, rec in records.items() if d >= COUNTED_FROM and _valid_record(rec, d) and rec.get("counted") is True)     # type: ignore[union-attr]
    if day.counted:
        counted = sorted({*counted, day.day})
    out.append(f"  - Sessions counted so far: {len(counted)} ({', '.join(f'{d:%d %b}' for d in counted[-6:]) or 'none'}"
               f"{', ...' if len(counted) > 6 else ''}). Sessions of 19 to 25 Nov are in sample: shown, never counted.")
    out.append("  - Decision rule, fixed before any session it judges: at least 15 counted sessions with 5 trend and 5 choppy days; the rule beats 15% on trend days and on "
               "choppy days; its 90% lower bound (5th percentile of 10,000 resamples of the sessions) is above zero; the real lots do not point the other way.")
    for rule in RIVALS:
        out.append(f"  - {rule.name}: {decisions[rule.id].words} {FAMILY_SENTENCE}")
    out.append("  - Not claimed: that any rule makes money, that the replay is the truth for a lot, that the candidates are an unbiased sample or that 15 sessions are enough. "
               "A rule that meets the rule is a hypothesis; a live per-contract target is a paper change and needs his word.")
    return tuple(out)


# ----------------------------------------------------------------------------------------------------- the review's one entry
def _day_trips(round_trips: Sequence[Any] | None, day: dt.date) -> list[Any]:
    return [t for t in (round_trips or ()) if getattr(t, "venue", None) == "webull" and str((t.why_bought or {}).get("strategy") or "") == "long_term"
            and t.closed_on == day and t.closed_on >= FIRST_SESSION]


def day_section(conn: Any, day: dt.date, *, round_trips: Sequence[Any] | None, bar_set: Any, bars_path: str | Path, quality: Any, settings: Mapping[str, object],
                book_root: str | Path, out_dir: str | Path, now: dt.datetime) -> tuple[tuple[str, ...], dict[str, Any] | None]:
    """The one entry the review script calls: ``(lines, side_json)``. ``side_json`` is ``None`` for a session before 19 Nov 2026 (another regime: nothing is graded and no
    file is written). Read only: the ledger connection is the review's ``mode=ro`` one, the book and the bar file are read in place, nothing is written."""
    if day < FIRST_SESSION:
        return (f"Take-profit shadow: not computed: {day} is before the same-day regime ({FIRST_SESSION:%d %b %Y}); an overnight hold is another strategy.",), None
    notes: list[str] = []
    try:
        rows = shadow_db.load_shadow_predictions(conn, start=day, end=day, table=shadow_db.LONG_TERM_PREDICTION_TABLE)
    except Exception as exc:
        rows = []
        notes.append(f"the candidate rows could not be read ({type(exc).__name__}): nothing was graded")
    rows = [r for r in rows if r.cycle_at is not None and r.cycle_at.tzinfo is not None and r.cycle_at >= wl.SAME_DAY_REGIME_START
            and _num(r.entry_price) is not None and r.entry_price > 0.0]
    try:
        observations = wl.load_observations(book_root, rows)
    except Exception as exc:
        observations = {}
        notes.append(f"the option book could not be read ({type(exc).__name__}: {str(exc)[:120]}): every candidate grade is unknown")
    finals = final_times(bars_path)
    if finals.skipped:
        notes.append(f"{finals.skipped} line(s) of the bar file did not parse and were skipped")
    bars = tuple(getattr(bar_set, "bars", ()) or ()) if bar_set is not None else ()
    if not bars:
        notes.append("no final one-minute bar was read for the session: the day type is unknown and sigma is unknown")
    degraded = getattr(quality, "degraded", None)
    drift = wl.dials_drift(wl.LONG_TERM_LADDER, settings, now) if settings is not None else []
    cases: list[LotCase] | None = None
    if round_trips is not None:
        try:
            cases = _lot_cases(conn, day, round_trips, rows, book_root, notes)
        except Exception as exc:
            notes.append(f"the real lots could not be built ({type(exc).__name__}): the real-lot sample is empty, not zero")
    built = build_day(day, rows=rows, observations=observations, bars=bars, finals=finals, lots=cases, degraded=degraded if isinstance(degraded, bool) else None,
                      drift=drift, notes=notes)
    record = to_json(built)
    records = load_records(out_dir, day)
    records[day] = record
    decisions = {r.id: decision(records, r) for r in RIVALS}
    lines = list(render_lines(built, decisions, records))
    for note in notes:
        lines.append(f"  - Note: {note}.")
    return tuple(lines), record


def _lot_cases(conn: Any, day: dt.date, round_trips: Sequence[Any], rows: Sequence[shadow_db.PredictionRow], book_root: str | Path,
               notes: list[str]) -> list[LotCase]:
    trips = _day_trips(round_trips, day)
    if not trips:
        return []
    paths = er.load_lot_paths(conn, trips)
    book, book_note = read_lot_book(book_root, day, [t.occ_symbol for t in trips])
    if book_note:
        notes.append(book_note)
    reals = wl.real_lots(conn, since=day)
    matched = {(lot.occ_symbol, lot.closed_at): row for lot, row in wl.match_lots(reals, rows)}
    cases = []
    for trip in sorted(trips, key=lambda t: (t.opened_at, t.occ_symbol)):
        path = None if paths is None else paths.get((trip.occ_symbol, trip.closed_at))
        rows_of = None if book is None else book.get(trip.occ_symbol, [])
        row = None
        for (occ, closed), candidate in matched.items():
            if occ == trip.occ_symbol and abs((closed - trip.closed_at).total_seconds()) <= wl.ENTRY_MATCH_TOLERANCE_S:
                row = candidate
        cases.append(LotCase(make_lot(trip, path, rows_of, rows_note=book_note if rows_of is None else None), row))
    return cases
