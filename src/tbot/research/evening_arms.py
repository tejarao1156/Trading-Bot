"""The evening comparison table: one exit engine (the live ``long_term_exits.decide``), two fill models, the baseline read from the rules in force at each
lot's entry, the effect of each rule printed as (with it) minus (without it), watch-only arms for what is not live, and the judging rule (W3, 27 Nov 2026).

THE MISTAKE. The day's comparison of the 10% stop against other stops lived in a script outside the repository (a second copy of the exit rule, a hard-coded
day, a summary that typed "its live 15% stop" on a 10% day), and the repository's own F14 table compared 15% against 20% with a deciding-bid fill and no floor.
Each evening he asks "what changed, and how did it respond" and "what would the other rule have made on the same lots".

THE ENGINE. :func:`replay` walks a lot's recorded fresh bids (the held path, then the option book after the real exit) and asks the LIVE function
``long_term_exits.decide`` at each one, with the profile and the dials of the lot's OWN entry instant (``what_if_ladder.dials_at``): never a copy of the rule.
P2, the second reading under the line, is the sibling build's own rule (LONG-TERM-STOP-2READINGS): the walk keeps the engine's memory of each lot (the previous
fresh printed bid, ``next_stop_reading``, a fresh one for each lot, forgotten at a ``process start`` inside the hold as the engine forgets it) and hands it to
``decide`` as ``stop_previous_bid`` with ``stop_memory``: there is no copy of the rule in this file. One soft layer is left on top of ``decide``, for the rule that is not
built: P4, the stock-confirmed stop; it acts only when ``decide`` says HOLD and it is a WATCH-ONLY arm. A fill is priced two ways: the next fresh reading within 130 s
of the decision (``next``), and the deciding bid itself (``same``); the same-day sale fills at its deciding bid in both. An arm's dollars are after the lot's own recorded fee.

THE ARMS. LIVE (the rules in force at the entry: no override, the dials of the entry as they are), REF15 and REF20 (the plain stops, second reading off, printed for
his 4 Dec look and judged by nobody), P2 (the second reading under the line: watch-only before the dials row that makes it live, "without P2" after it) and P4 (a
watch-only stop) and CUTOFF (no new long_term buy in the first minutes of the session: removes real lots, or, when the rule is live, adds the candidates it refused,
priced on the option book alone and labelled so). An unread input prints ``not computable`` with the reason, never zero.

THE JUDGING RULE (pre-registered here, before any session it judges): the family is K = 3 (P2, CUTOFF, P4); only same-day-era lots opened from Mon 30 Nov
2026 on clean sessions count; the unit is the paired difference per lot summed per independent window of the live lots, clustered by session; two looks (30
and 60 windows, with 15 clean sessions), one-sided alpha 0.025 each, Holm over K; "helps" needs six conditions (a to f). Insufficient evidence is printed as
"not read yet", and a pass is a PROPOSAL for his word, never a change.

Pure: no I/O, no clock, no random numbers, no bar loader (a bar stamped at the entry minute closes up to 59 s after the buy: the entry price is the entry
record's), no file read. Offline research code, not loaded by the bot. Not locked to paper in code: it reads and prints; it places no order and writes no
setting. Hindsight on recorded fresh bids, one a cycle: a replay is not a fill model.
"""
from __future__ import annotations

import bisect
import datetime as dt
import hashlib
import json
import math
from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass, field, replace
from typing import Any

from tbot.data.chain import parse_occ_symbol
from tbot.data.events import TSLA_SCHEDULE, next_scheduled
from tbot.market_calendar import ET, session_for
from tbot.paper_trading.risk import long_term_exits as lte
from tbot.research import pnl_summary
from tbot.research.stop_pair import (
    EDGE_TOLERANCE,
    FRESH_AGE_S,
    START_GAP_S,
    PathPoint,
    _fresh,
    merged_path,
)
from tbot.risk.exits import ExitRules, event_aware_rules

__all__ = [
    "ArmLot",
    "ArmOutcome",
    "ArmsDay",
    "ChainRow",
    "Effect",
    "ExitEvent",
    "Judgement",
    "Limits",
    "LotRow",
    "PairedLot",
    "RankKey",
    "Replay",
    "Totals",
    "WatchRecord",
    "arms_version",
    "blocked_later_entries",
    "build_day",
    "counted_days",
    "cutoff_at",
    "cycle_spots_from_rows",
    "eastern_day",
    "effect",
    "evaluate_lot",
    "holm_reject",
    "judge_family",
    "paired_lots",
    "rank_arms",
    "refused_only_by_the_cutoff",
    "render_judging_lines",
    "render_lines",
    "replay",
    "to_json",
    "totals",
    "windows_of",
]

NEXT_FILL_MAX_GAP_S = 130.0
"""The next reading prices a fill only when it is at most this long after the decision (two cycles and a little): else the deciding bid."""
HOLE_S = 300.0
"""A hole in the walk longer than this is named, and the day prints a sensitivity total without the lots that have one."""
P2_STOP_FRACTION = 0.10
"""P2 (the second reading under the line): the line. The live ``decide`` sells at the SECOND fresh printed bid in a row at or under this loss, or at once at the hard line."""
P2_HARD_FRACTION = 0.15
"""P2's hard line: a reading at or under this loss sells at once (``long_term_stop_hard_fraction``)."""
P4_SOFT_LINE = 0.10
"""P4 (watch-only): the first reading at or under this loss is judged against the stock; the hard line is :data:`P2_HARD_FRACTION`."""
P4_EXPLAIN_FRACTION = 0.5
"""P4: the drop is explained when the stock move times the entry delta covers at least this share of the drop from the entry bid. Unknown sells."""
P2_SECOND_KEY = "long_term_stop_second_reading"
P2_DIAL_KEYS: tuple[str, ...] = (P2_SECOND_KEY,)
"""The dials keys that say P2 is LIVE at an entry (the sibling build RL pins them in every row: off in the old rows). A key the row lacks reads as not live."""
P2_HARD_KEY = "long_term_stop_hard_fraction"
P2_OFF_OVERRIDES: Mapping[str, Any] = {P2_SECOND_KEY: False}
"""The dials override that switches P2 off in a replay: the plain stop of the dials, and no ERROR from the sibling's reader about a hard line that is not above the stop."""
CUTOFF_DIAL_KEYS: tuple[str, ...] = ("long_term_first_entry_min",)
"""The dials key whose value above :data:`CUTOFF_OFF_VALUE` says the first-entry cutoff is LIVE at an entry (the rollback value is the off value)."""
CUTOFF_OFF_VALUE = 1.0
CUTOFF_RULE_CODE = "R23"
"""The risk rule of the sibling build RL (``r23_long_term_first_entry``) whose refusal code a candidate carries when the cutoff alone refused it."""
CUTOFF_MINUTES = 20.0
"""The cutoff the arm tests: no long_term buy decided before the open plus this many minutes."""
REF_STOPS: Mapping[str, float] = {"REF15": 0.15, "REF20": 0.20}
STOP_KEY = "long_term_stop_fraction"
P2_ON_OVERRIDES: Mapping[str, Any] = {STOP_KEY: P2_STOP_FRACTION, P2_SECOND_KEY: True, P2_HARD_KEY: P2_HARD_FRACTION}
"""The dials that make a lot's replay the live second-reading rule, whatever the stop of its own entry was (the rule's own line and hard line)."""
LOOKS = (30, 60)
"""The two pre-registered looks, in independent windows."""
MIN_CLEAN_SESSIONS = 15
ALPHA = 0.025
FIRST_COUNTED_DAY = dt.date(2026, 11, 30)
"""Lots opened before this day are in-sample history: printed, never counted."""
BOOK_ONLY_BIAS_USD = 395
"""The known bias of a book-only replay: enh-CHECK 1.3 measured one pair, held path -$109 against book-only +$286, a difference of $395."""
SPOT_WINDOW_S = 30.0
"""A chain row belongs to a cycle when it was recorded within this long after the cycle clock."""
SNAPSHOT_LAG_MAX_S = 120.0
"""A row recorded longer than this after its own snapshot stamp is a late write for an older snapshot, not this cycle's price."""
ARM_NAMES = ("LIVE", "REF15", "REF20", "P2", "P4", "CUTOFF")
FAMILY = ("P2", "CUTOFF", "P4")
SESSION_END_REASONS = frozenset({"long_term_session_end", "long_term_session_end_stale"})
RULES_TAG = "wa-rules-3"
"""Bumped by hand when the walk's own logic changes (the constants above are hashed into the version by themselves)."""

_SIGN = {"next": "next", "same": "same"}


# ---------------------------------------------------------------------------------------------------------- the data
@dataclass(frozen=True, slots=True)
class ArmLot:
    """One closed paper lot with everything the replay needs. ``dials`` is the table row in force at the entry (``None``: unknown: the lot is left out)."""

    day: dt.date
    occ_symbol: str
    quantity: int
    opened_at: dt.datetime
    closed_at: dt.datetime
    paid: float
    exit_price: float | None
    net: float
    fees: float
    reason: str | None
    detail: str | None
    decided_at: dt.datetime | None
    held: tuple[PathPoint, ...]
    continuation: tuple[PathPoint, ...]
    spots: Mapping[dt.datetime, float]
    entry_spot: float | None
    entry_delta: float | None
    entry_bid: float | None
    dials: Any
    restarts: tuple[dt.datetime, ...] = ()
    path_why: str | None = None
    modelled: bool = False
    """A candidate the bot did NOT buy, priced on the option book alone (case A of the entry arm)."""

    @property
    def hand_sale(self) -> bool:
        return str(self.reason or "") == "operator_manual"


@dataclass(frozen=True, slots=True)
class ChainRow:
    """One ``chain_summary`` row: the vendor snapshot stamp, when the bot wrote the row, the spot, the data age and whether the age was measured."""

    snapshot_ts: dt.datetime
    recorded_at: dt.datetime
    spot: float | None
    data_age_s: float | None
    age_is_measured: bool


@dataclass(frozen=True, slots=True)
class ExitEvent:
    reason: str
    decided_at: dt.datetime
    decided_bid: float
    fill_next: float
    fill_next_at: dt.datetime

    @property
    def fill_same(self) -> float:
        return self.decided_bid


@dataclass(frozen=True, slots=True)
class Replay:
    """What one walk did. ``complete`` False: no exit was decided (the path ends before the same-day sale, or starts late): the lot is left out of every arm."""

    exit: ExitEvent | None
    complete: bool
    why: str | None
    largest_hole_s: float | None = None
    spans_restart: bool = False
    restart_resets: int = 0

    def gross(self, lot: ArmLot, model: str = "next") -> float | None:
        if self.exit is None:
            return None
        price = self.exit.fill_next if model == "next" else self.exit.fill_same
        return round((price - lot.paid) * 100.0 * lot.quantity, 2)

    def dollars(self, lot: ArmLot, model: str = "next") -> float | None:
        gross = self.gross(lot, model)
        return None if gross is None else round(gross - lot.fees, 2)


@dataclass(frozen=True, slots=True)
class ArmOutcome:
    name: str
    label: str
    replay: Replay | None
    removed: bool = False
    not_computable: str | None = None

    def dollars(self, lot: ArmLot, model: str = "next") -> float | None:
        if self.not_computable:
            return None
        if self.removed:
            return 0.0
        return None if self.replay is None else self.replay.dollars(lot, model)


@dataclass(frozen=True, slots=True)
class LotRow:
    lot: ArmLot
    arms: Mapping[str, ArmOutcome]
    included: bool
    left_out_why: str | None
    model_ok: bool | None
    p2_live: bool
    cutoff_live: bool

    @property
    def live(self) -> ArmOutcome:
        return self.arms["LIVE"]

    @property
    def largest_hole_s(self) -> float | None:
        rep = self.arms["LIVE"].replay
        return None if rep is None else rep.largest_hole_s


# ----------------------------------------------------------------------------------------------------- small helpers
def eastern_day(stamp: dt.datetime) -> dt.date:
    """The Eastern (market) date of an aware instant. A naive time is an error, never a default to UTC."""
    if stamp.tzinfo is None or stamp.utcoffset() is None:
        raise ValueError("timestamp must be timezone-aware")
    return stamp.astimezone(ET).date()


def cutoff_at(day: dt.date, minutes: float | None = None) -> dt.datetime:
    """The instant before which a long_term buy is refused by the cutoff: the exchange calendar's open plus :data:`CUTOFF_MINUTES` (never a typed clock)."""
    session = session_for(day)
    if session is None:
        raise ValueError(f"{day} is not a trading day")
    return session.open + dt.timedelta(minutes=CUTOFF_MINUTES if minutes is None else minutes)


def _calendar() -> list:
    return list(TSLA_SCHEDULE)


def _is_hold(reason: object) -> bool:
    return str(getattr(reason, "value", reason)).lower() == "hold"


def _reason_text(reason: object) -> str:
    return str(getattr(reason, "value", reason))


def _right(occ_symbol: str) -> str | None:
    try:
        return str(parse_occ_symbol(occ_symbol)[2]).upper()
    except ValueError:
        return None


def _num(value: object) -> float | None:
    if isinstance(value, bool) or not isinstance(value, int | float) or not math.isfinite(value):
        return None
    return float(value)


def refused_only_by_the_cutoff(refusing_rule: str | None) -> bool:
    """Was a candidate refused by the first-entry cutoff ALONE? The recorded ``refusing_rule`` is the refusing codes joined by ``;``. A candidate that
    other rules refused too (a full slot, the day's budget) would not have been bought without the cutoff either, so the 09:31 arm never counts it.
    No record, or an empty one, is not a cutoff refusal."""
    if not refusing_rule:
        return False
    codes = [c.strip() for c in str(refusing_rule).split(";") if c.strip()]
    return codes == [CUTOFF_RULE_CODE]


def _p2_live(dials: Any) -> bool:
    values = getattr(dials, "values", None) or {}
    return any(bool(values.get(k)) for k in P2_DIAL_KEYS if k in values)


def _cutoff_live(dials: Any) -> bool:
    values = getattr(dials, "values", None) or {}
    for key in CUTOFF_DIAL_KEYS:
        value = _num(values.get(key))
        if value is not None and value > CUTOFF_OFF_VALUE:
            return True
    return False


def _money(value: float | None, *, signed: bool = True) -> str:
    if value is None:
        return "n/a"
    sign = "-" if value < 0 else ("+" if signed else "")
    return f"{sign}${abs(value):,.2f}"


# ------------------------------------------------------------------------------------------------------ cycle spots
def cycle_spots_from_rows(rows: Iterable[ChainRow]) -> Callable[[dt.datetime], float | None]:
    """A function from a cycle clock to the TSLA price the chain row THAT CYCLE wrote: the first row recorded within :data:`SPOT_WINDOW_S` after the cycle,
    whose own data age is measured and at most :data:`FRESH_AGE_S`, and that was not a late write for an older snapshot. Anything else is ``None``
    (unknown): never the nearest row, never a row of another cycle."""
    kept = sorted((r for r in rows if r.recorded_at.tzinfo is not None), key=lambda r: r.recorded_at)
    stamps = [r.recorded_at for r in kept]

    def spot_at(cycle: dt.datetime) -> float | None:
        if cycle.tzinfo is None:
            raise ValueError("timestamp must be timezone-aware")
        i = bisect.bisect_left(stamps, cycle)
        if i >= len(kept):
            return None
        row = kept[i]
        if (row.recorded_at - cycle).total_seconds() > SPOT_WINDOW_S:
            return None
        if not row.age_is_measured or _num(row.data_age_s) is None or row.data_age_s > FRESH_AGE_S or row.data_age_s < 0:
            return None
        if (row.recorded_at - row.snapshot_ts).total_seconds() > SNAPSHOT_LAG_MAX_S:
            return None
        spot = _num(row.spot)
        return spot if spot is not None and spot > 0 else None

    return spot_at


# ------------------------------------------------------------------------------------------------------ the walk
def _path(lot: ArmLot) -> list[PathPoint]:
    if lot.modelled:
        pts = [p for p in (*lot.held, *lot.continuation) if _fresh(p) and p.at > lot.opened_at]
        return sorted(pts, key=lambda p: p.at)
    return merged_path(lot)                          # type: ignore[arg-type]


def _incomplete(why: str, **fields: Any) -> Replay:
    return Replay(None, False, why, **fields)


def _soft_p4(lot: ArmLot, point: PathPoint) -> str | None:
    """P4 at the first reading under the soft line: ``None`` (hold), ``p4_soft`` (the stock explains the drop) or ``p4_soft_unknown`` (an input is unknown)."""
    entry_bid = _num(lot.entry_bid)
    delta = _num(lot.entry_delta)
    entry_spot = _num(lot.entry_spot)
    spot = _num(lot.spots.get(point.at))
    bid = _num(point.bid)
    if entry_bid is None or delta is None or entry_spot is None or spot is None or bid is None or _right(lot.occ_symbol) is None:
        return "p4_soft_unknown"
    drop = entry_bid - bid
    if drop <= 0.0:
        return None                                  # the bid is not under the bid the lot was bought at: nothing to explain
    adverse = (entry_spot - spot) if _right(lot.occ_symbol) == "C" else (spot - entry_spot)
    explained = abs(delta) * adverse
    return "p4_soft" if explained >= P4_EXPLAIN_FRACTION * drop else None


def _stop_memory_applies(values: Mapping[str, Any], profile: Any) -> bool:
    """The engine's gate for the stop's memory (``Engine._stop_reading``): the switch exactly ``True`` AND the profile exactly ``paper`` AND the reader of the dials says
    the rule is on (a hard line above the stop line). Anything else is the plain stop, and ``decide`` is then handed no memory. ``long_term_stop_second_reading`` and
    ``profile`` are pinned in every dials row (``what_if_ladder``), so a row before Mon 30 Nov 2026 is the plain stop."""
    return values.get(P2_SECOND_KEY) is True and values.get("profile") == "paper" and bool(getattr(profile, "stop_second_reading", False))


def replay(lot: ArmLot, *, overrides: Mapping[str, Any] | None = None, soft: str | None = None, soft_line: float | None = None,
           extra_rung: Callable[..., Any] | None = None) -> Replay:
    """Walk the lot's fresh bids through the live ``decide`` with the dials of its entry (plus ``overrides``), and, when ``soft`` is ``p4``, the watch-only soft layer.

    **The stop's second reading is the live rule, not a copy (LONG-TERM-STOP-2READINGS).** The walk keeps the engine's memory of the lot: ``stop_prev`` is the
    previous fresh printed bid (a fresh memory for each lot and each arm; ``None`` at the fill), handed to ``decide`` as ``stop_previous_bid`` with ``stop_memory`` only
    where the engine's own gate holds (:func:`_stop_memory_applies`), and moved on AFTER the decision by :func:`long_term_exits.next_stop_reading` with the point's own bid
    and age: a stale point neither counts nor resets. At a ``process start`` inside the hold the engine forgets the lot's memory and the lot, opened before that process, has
    no reading path: the plain stop for the rest of its hold (``Engine._stop_reading``), and so has the walk. The floor's memory and P4's zone reset there too.

    ``extra_rung`` (7 Dec 2026, the gap-max practice copy): ``None`` is the replay exactly as it was. A callable ``extra_rung(now=, entry_price=, printed_bid=, quote_age_s=)`` is asked
    AFTER the live ``decide`` and ONLY when it holds (mode ADD: every live exit stays and the earlier one wins); it returns an object with a ``reason`` (a text that never starts
    ``long_term_``) or ``None``. The evening arms table never passes one: ``arms_version()`` is unmoved."""
    if soft not in (None, "p4"):
        raise ValueError(f"soft must be None or 'p4', not {soft!r}: the second reading is the live rule (decide with the stop's memory), not a soft layer")
    if lot.path_why:
        return _incomplete(lot.path_why)
    if lot.dials is None or not getattr(lot.dials, "values", None):
        return _incomplete("the grader's dials table has no row at the entry instant")
    values = {**dict(lot.dials.values), **dict(overrides or {})}
    from tbot.paper_trading.compute.long_term import profile_from_config

    profile = profile_from_config(values)
    flatten_rules = ExitRules(close_before_end_min=float(values.get("close_before_end_min", 20.0)),
                              pre_release_extra_flatten_min=float(values.get("pre_release_extra_flatten_min", 10.0)))
    calendar = _calendar()
    path = _path(lot)
    if not path:
        return _incomplete("no fresh bid of the contract is on record after the fill")
    first_gap = (path[0].at - lot.opened_at).total_seconds()
    if first_gap > START_GAP_S:
        return _incomplete(f"the path starts {first_gap / 60.0:.0f} min after the fill (the first fresh bid is at "
                           f"{path[0].at.astimezone(ET):%H:%M:%S} ET): a stop may have been crossed before it")
    line = P4_SOFT_LINE if soft_line is None else soft_line
    restarts = sorted(r for r in lot.restarts if r > lot.opened_at)
    resets = 0
    peak: float | None = None
    memory = _stop_memory_applies(values, profile)
    stop_prev: float | None = None
    in_zone = False
    last_at = lot.opened_at
    largest = 0.0
    decided: tuple[PathPoint, str] | None = None
    decided_index = -1
    for index, point in enumerate(path):
        decided_index = index
        largest = max(largest, (point.at - last_at).total_seconds())
        last_at = point.at
        while restarts and restarts[0] <= point.at:
            restarts.pop(0)
            peak, in_zone = None, False
            stop_prev, memory = None, False               # the engine forgot the lot's reading: the plain stop for the rest of the hold
            resets += 1
        bid = float(point.bid or 0.0)
        peak = lte.next_floor_peak(peak, bid, bid, point.age_s)
        decision = lte.decide(
            now=point.at, entry_price=lot.paid, mark=bid, sellable=bid, opened_at=lot.opened_at, expiry=None, config=values,
            next_event_date=_next_event(point.at, calendar), printed_bid=bid, quote_age_s=point.age_s, profile=profile,
            close_before_end_min=event_aware_rules(point.at, flatten_rules, calendar).close_before_end_min, floor_peak=peak,
            stop_previous_bid=stop_prev if memory else None, stop_memory=memory)
        # The stop's memory moves on AFTER the decision, with the very bid and age `decide` read: `decide` is never judged against its own reading.
        stop_prev = lte.next_stop_reading(stop_prev, bid, bid, point.age_s)
        if not _is_hold(decision.reason):
            decided = (point, _reason_text(decision.reason))
            break
        if extra_rung is not None:
            extra = extra_rung(now=point.at, entry_price=lot.paid, printed_bid=bid, quote_age_s=point.age_s)
            if extra is not None and not _is_hold(extra.reason):
                decided = (point, _reason_text(extra.reason))
                break
        gain = bid / lot.paid - 1.0
        under = gain <= -line + EDGE_TOLERANCE
        if soft == "p4":
            if under and not in_zone:
                in_zone = True
                verdict = _soft_p4(lot, point)
                if verdict is not None:
                    decided = (point, verdict)
                    break
            elif not under:
                in_zone = False
    if decided is None:
        last = path[-1].at.astimezone(ET)
        return _incomplete(f"the path ends before the same-day sale (the last fresh bid is at {last:%H:%M:%S} ET)",
                           largest_hole_s=largest, spans_restart=resets > 0, restart_resets=resets)
    point, reason = decided
    decided_bid = float(point.bid or 0.0)
    fill_price, fill_at = decided_bid, point.at
    if reason not in SESSION_END_REASONS and decided_index + 1 < len(path):
        following = path[decided_index + 1]
        if (following.at - point.at).total_seconds() <= NEXT_FILL_MAX_GAP_S:
            fill_price, fill_at = float(following.bid or 0.0), following.at
    event = ExitEvent(reason, point.at, decided_bid, fill_price, fill_at)
    return Replay(event, True, None, largest_hole_s=largest, spans_restart=resets > 0, restart_resets=resets)


def _next_event(now: dt.datetime, calendar: list) -> dt.date | None:
    event = next_scheduled(now, schedule=calendar)
    return event.when.astimezone(ET).date() if event is not None else None


# ------------------------------------------------------------------------------------------------------ the lot rows
def evaluate_lot(lot: ArmLot, *, has_cutoff_record: bool = False) -> LotRow:
    """Every arm for one lot. A lot whose path cannot be walked (or ends before the same-day sale) is left out of EVERY arm, with the reason."""
    p2_live, cutoff_live = _p2_live(lot.dials), _cutoff_live(lot.dials)
    if lot.modelled:
        return _modelled_row(lot, p2_live, cutoff_live)
    # LIVE has no overrides: it is the dials of the entry, the second reading included from the Mon 30 Nov row on, and `decide` is asked with the engine's memory.
    live = replay(lot)
    arms: dict[str, ArmOutcome] = {"LIVE": ArmOutcome("LIVE", "the rules in force at the entry", live)}
    for name, stop in REF_STOPS.items():
        # a plain stop: the second reading is switched off explicitly (the sibling's reader would say "the hard line is not above the stop" at 0.15 and 0.20)
        arms[name] = ArmOutcome(name, f"a plain {stop:.0%} stop", replay(lot, overrides={STOP_KEY: stop, **P2_OFF_OVERRIDES}))
    if p2_live:
        arms["P2"] = ArmOutcome("P2", "without P2 (a plain stop)", replay(lot, overrides=dict(P2_OFF_OVERRIDES)))
    else:
        arms["P2"] = ArmOutcome("P2", "with P2 (the second reading under the line: the live rule)", replay(lot, overrides=dict(P2_ON_OVERRIDES)))
    arms["P4"] = ArmOutcome("P4", "with P4 (stock-confirmed stop, watch-only)",
                            replay(lot, overrides={STOP_KEY: P2_HARD_FRACTION, **P2_OFF_OVERRIDES}, soft="p4", soft_line=P4_SOFT_LINE))
    decided = lot.decided_at or lot.opened_at
    if cutoff_live:
        arms["CUTOFF"] = ArmOutcome(
            "CUTOFF", "without the cutoff (adds the candidates it refused)", live,
            not_computable=None if has_cutoff_record else
            "no record of the candidates the cutoff refused (the refusal record is not recorded yet): the arm is not computable")
    elif decided < cutoff_at(lot.day):
        arms["CUTOFF"] = ArmOutcome("CUTOFF", "with the cutoff (this buy is refused)", None, removed=True)
    else:
        arms["CUTOFF"] = ArmOutcome("CUTOFF", "with the cutoff (this buy is allowed)", live)
    included, why = True, None
    for outcome in arms.values():
        if outcome.replay is not None and not outcome.replay.complete:
            included, why = False, outcome.replay.why
            break
    model_ok: bool | None = None
    if included and not lot.hand_sale and live.exit is not None and lot.reason:
        model_ok = live.exit.reason == lot.reason
    return LotRow(lot, arms, included, why, model_ok, p2_live, cutoff_live)


def _modelled_row(lot: ArmLot, p2_live: bool, cutoff_live: bool) -> LotRow:
    """A candidate the bot did not buy: only the CUTOFF arm holds it (the live arm has no such lot), priced on the option book alone."""
    rep = replay(lot)
    arms = {name: ArmOutcome(name, "not held by the bot", None, removed=True) for name in ARM_NAMES}
    arms["CUTOFF"] = ArmOutcome("CUTOFF", "modelled (book path only)", rep)
    return LotRow(lot, arms, rep.complete, None if rep.complete else rep.why, None, p2_live, cutoff_live)


# ------------------------------------------------------------------------------------------------------ totals
@dataclass(frozen=True, slots=True)
class Totals:
    arm: str
    model: str
    lots: int
    sessions: int
    net: float
    wins: int
    windows: int
    worst_lot: float | None
    worst_day: float | None
    days: int
    days_won: int
    share: float | None
    loss_total: float


def _selected(rows: Sequence[LotRow], hand: str) -> list[LotRow]:
    chosen = [r for r in rows if r.included and not r.lot.modelled]
    if hand == "rule":
        return [r for r in chosen if not r.lot.hand_sale]
    if hand == "hand":
        return [r for r in chosen if r.lot.hand_sale]
    return chosen


def windows_of(spans: Sequence[tuple[dt.datetime, dt.datetime]]) -> list[list[int]]:
    """Independent windows: the indices of the spans, grouped so that no two groups overlap (a span joins the open group while it starts before the
    group's latest end)."""
    order = sorted(range(len(spans)), key=lambda i: (spans[i][0], spans[i][1]))
    groups: list[list[int]] = []
    group_end: dt.datetime | None = None
    for i in order:
        start, end = spans[i]
        if groups and group_end is not None and start < group_end:
            groups[-1].append(i)
            group_end = max(group_end, end)
        else:
            groups.append([i])
            group_end = end
    return groups


def totals(rows: Sequence[LotRow], arm: str, model: str, *, hand: str = "all") -> Totals:
    chosen = [r for r in _selected(rows, hand) if r.arms[arm].dollars(r.lot, model) is not None and not r.arms[arm].removed]
    values = [r.arms[arm].dollars(r.lot, model) or 0.0 for r in chosen]
    by_day: dict[dt.date, float] = {}
    for r, v in zip(chosen, values, strict=True):
        by_day[r.lot.day] = by_day.get(r.lot.day, 0.0) + v
    spans = [(r.lot.opened_at, r.lot.closed_at) for r in chosen]
    won = sum(1 for v in by_day.values() if v > 0)
    return Totals(
        arm=arm, model=model, lots=len(chosen), sessions=len(by_day), net=round(sum(values), 2), wins=sum(1 for v in values if v > 0),
        windows=len(windows_of(spans)), worst_lot=min(values) if values else None, worst_day=min(by_day.values()) if by_day else None,
        days=len(by_day), days_won=won, share=(won / len(by_day)) if by_day else None,
        loss_total=round(sum(v for v in values if v < 0), 2))


def counted_days(rows: Sequence[LotRow]) -> list[dt.date]:
    return sorted({r.lot.day for r in rows if r.included and not r.lot.modelled})


# ------------------------------------------------------------------------------------------------------ the effect
@dataclass(frozen=True, slots=True)
class Effect:
    arm: str
    model: str
    total: float | None
    lots: int
    live_side: str
    computable: bool
    why: str | None = None


def _sides(arm: str, row: LotRow) -> tuple[str, str]:
    """``(with-rule outcome name, without-rule outcome name)`` for a rule arm; the arm is the alternative for the rest. The effect is with minus without."""
    return arm, "LIVE"


def _live_side_text(arm: str, rows: Sequence[LotRow]) -> str:
    live = any((r.p2_live if arm == "P2" else r.cutoff_live if arm == "CUTOFF" else False) for r in rows if not r.lot.modelled)
    names = {"P2": "P2", "CUTOFF": "the cutoff", "P4": "P4"}
    name = names.get(arm)
    if name is None:
        return f"a plain stop of {REF_STOPS.get(arm, 0):.0%} against the rules in force"
    return f"with {name}" if live else f"without {name}"


def _pair(row: LotRow, arm: str, model: str) -> tuple[float, float] | None:
    """``(without, with)`` dollars of one lot for the arm, or ``None`` when it cannot be computed."""
    live, alt = row.arms["LIVE"].dollars(row.lot, model), row.arms[arm].dollars(row.lot, model)
    if live is None or alt is None:
        return None
    rule_live = (arm == "P2" and row.p2_live) or (arm == "CUTOFF" and row.cutoff_live)
    return (alt, live) if rule_live else (live, alt)


def effect(rows: Sequence[LotRow], arm: str, model: str, *, hand: str = "all") -> Effect:
    """(with the rule) minus (without it), summed over the included lots, ONE fill model on both sides. For a rule that is live the sides swap, so
    "helps" keeps its sign. An arm that cannot be computed for any row has no total."""
    chosen = _selected(rows, hand)
    chosen += [r for r in rows if r.included and r.lot.modelled and arm == "CUTOFF"]
    why = next((r.arms[arm].not_computable for r in chosen if r.arms[arm].not_computable), None)
    side = _live_side_text(arm, rows)
    if why:
        return Effect(arm, model, None, 0, side, False, why)
    total, n = 0.0, 0
    for r in chosen:
        pair = _pair(r, arm, model)
        if pair is None:
            continue
        total += pair[1] - pair[0]
        n += 1
    return Effect(arm, model, round(total, 2), n, side, True)


# ------------------------------------------------------------------------------------------------------ later entries
@dataclass(frozen=True, slots=True)
class Limits:
    max_open: int
    capital: float


def _exit_time(row: LotRow, arm: str, model: str) -> dt.datetime | None:
    outcome = row.arms[arm]
    if outcome.removed or outcome.replay is None or outcome.replay.exit is None:
        return None
    return outcome.replay.exit.fill_next_at if model == "next" else outcome.replay.exit.decided_at


def blocked_later_entries(rows: Sequence[LotRow], arm: str, model: str, limits: Limits) -> int:
    """How many later REAL entries an arm that holds a lot longer than LIVE did would have refused (R22 the opposite side, R15 the open slots, R21 the
    capital): a count, never dollars. An arm that sells earlier blocks nothing."""
    real = [r for r in _selected(rows, "all")]
    blocked: set[int] = set()
    for i, held in enumerate(real):
        live_exit, arm_exit = _exit_time(held, "LIVE", model), _exit_time(held, arm, model)
        if live_exit is None or arm_exit is None or arm_exit <= live_exit:
            continue
        for j, later in enumerate(real):
            if j == i or not (live_exit <= later.lot.opened_at < arm_exit) or later.lot.opened_at <= held.lot.opened_at:
                continue
            holding = [h for h in real if h is not later and h.lot.opened_at <= later.lot.opened_at
                       and (_exit_time(h, arm, model) or h.lot.closed_at) > later.lot.opened_at]
            cost = sum(h.lot.paid * 100.0 * h.lot.quantity for h in holding) + later.lot.paid * 100.0 * later.lot.quantity
            if (_right(held.lot.occ_symbol) != _right(later.lot.occ_symbol) or len(holding) >= limits.max_open
                    or (limits.capital > 0 and cost > limits.capital)):
                blocked.add(j)
    return len(blocked)


# ------------------------------------------------------------------------------------------------------ ranking
@dataclass(frozen=True, slots=True)
class RankKey:
    name: str
    net: float
    worst_lot: float
    worst_day: float
    share: float


def rank_arms(keys: Sequence[RankKey]) -> list[RankKey]:
    """Net money first, then the worst lot, then the worst day, then the share of winning days; a tie keeps the order given."""
    order = sorted(range(len(keys)), key=lambda i: (-round(keys[i].net, 2), -round(keys[i].worst_lot, 2), -round(keys[i].worst_day, 2),
                                                    -round(keys[i].share, 6), i))
    return [keys[i] for i in order]


# ------------------------------------------------------------------------------------------------------ judging
@dataclass(frozen=True, slots=True)
class PairedLot:
    """One lot's paired figures: ``live_*`` is the side WITHOUT the rule and ``arm_*`` the side WITH it, under each fill model."""

    day: dt.date
    opened_at: dt.datetime
    closed_at: dt.datetime
    live_next: float
    arm_next: float
    live_same: float
    arm_same: float
    hand_sale: bool = False


@dataclass(frozen=True, slots=True)
class Judgement:
    name: str
    verdict: str
    windows: int
    sessions: int
    excluded_sessions: int
    read: int | None
    conditions: Mapping[str, tuple[bool, str]]
    mean: float | None = None
    t: float | None = None
    p_help: float | None = None
    p_hurt: float | None = None
    holm_help: bool = False
    holm_hurt: bool = False
    note: str = ""


def holm_reject(pvalues: Mapping[str, float], *, alpha: float) -> set[str]:
    """Holm's step-down: the names whose p-value is rejected at family-wise ``alpha``."""
    order = sorted(pvalues, key=lambda k: pvalues[k])
    m = len(order)
    out: set[str] = set()
    for i, name in enumerate(order):
        if pvalues[name] <= alpha / (m - i):
            out.add(name)
        else:
            break
    return out


def _t_sf(t: float, df: int) -> float | None:
    if df < 1 or not math.isfinite(t):
        return None
    try:
        from scipy import stats

        value = float(stats.t.sf(t, df))
    except Exception:
        return None
    return value if math.isfinite(value) else None


def _windows(lots: Sequence[PairedLot]) -> list[list[PairedLot]]:
    return [[lots[i] for i in g] for g in windows_of([(x.opened_at, x.closed_at) for x in lots])]


def _window_effects(lots: Sequence[PairedLot], model: str) -> list[tuple[dt.date, float]]:
    out: list[tuple[dt.date, float]] = []
    for group in _windows(lots):
        effect_sum = sum((x.arm_next - x.live_next) if model == "next" else (x.arm_same - x.live_same) for x in group)
        out.append((min(x.day for x in group), round(effect_sum, 6)))
    return out


def _stats(values: Sequence[tuple[dt.date, float]]) -> tuple[float | None, float | None, int]:
    """``(mean, session-clustered SE, sessions)`` of the window effects."""
    if not values:
        return None, None, 0
    by_session: dict[dt.date, list[float]] = {}
    for day, v in values:
        by_session.setdefault(day, []).append(v)
    mean = sum(v for _, v in values) / len(values)
    return mean, pnl_summary.clustered_se(by_session), len(by_session)


def _bound_above_zero(values: Sequence[tuple[dt.date, float]], sign: int) -> bool:
    mean, se, sessions = _stats(values)
    if mean is None or se is None or sessions < 2:
        return False
    crit = pnl_summary._t_crit(sessions - 1)
    if crit is None:
        return False
    return (mean - crit * se > 0) if sign > 0 else (mean + crit * se < 0)


def _conditions(lots: Sequence[PairedLot], sign: int, holm_ok: bool) -> dict[str, tuple[bool, str]]:
    word = "helps" if sign > 0 else "hurts"
    nxt = [(x.day, x.arm_next - x.live_next) for x in lots]
    total_next = sum(v for _, v in nxt)
    total_same = sum(x.arm_same - x.live_same for x in lots)
    cond: dict[str, tuple[bool, str]] = {}
    same_ok = total_same * sign > 0
    cond["a"] = (holm_ok and same_ok, ("the one-sided bound is " + ("" if holm_ok else "not ") + "past zero at the Holm level on the next fill; "
                                       f"the deciding-bid fill gives {_money(total_same)} ({'same sign' if same_ok else 'the opposite sign: deciding bid does not agree'})"))
    live_vals, arm_vals = [x.live_next for x in lots], [x.arm_next for x in lots]
    loss_live, loss_arm = sum(v for v in live_vals if v < 0), sum(v for v in arm_vals if v < 0)
    worst_live, worst_arm = min(live_vals, default=0.0), min(arm_vals, default=0.0)
    day_live: dict[dt.date, float] = {}
    day_arm: dict[dt.date, float] = {}
    for x in lots:
        day_live[x.day] = day_live.get(x.day, 0.0) + x.live_next
        day_arm[x.day] = day_arm.get(x.day, 0.0) + x.arm_next
    wd_live, wd_arm = min(day_live.values(), default=0.0), min(day_arm.values(), default=0.0)
    if sign > 0:
        ok_total, ok_lot, ok_day = abs(loss_arm) <= abs(loss_live) + 1e-9, worst_arm >= worst_live - 1e-9, wd_arm >= wd_live - 1e-9
    else:
        ok_total, ok_lot, ok_day = abs(loss_arm) >= abs(loss_live) - 1e-9, worst_arm <= worst_live + 1e-9, wd_arm <= wd_live + 1e-9
    parts = []
    if not ok_total:
        parts.append(f"total of losing lots {_money(loss_arm)} against {_money(loss_live)}")
    if not ok_lot:
        parts.append(f"worst lot {_money(worst_arm)} against {_money(worst_live)}")
    if not ok_day:
        parts.append(f"worst day {_money(wd_arm)} against {_money(wd_live)}")
    cond["b"] = (ok_total and ok_lot and ok_day, "; ".join(parts) or f"losses, worst lot ({_money(worst_arm)}) and worst day ({_money(wd_arm)}) are no worse")
    sessions = sorted({d for d, _ in nxt})
    loo_ok = True
    for s in sessions:
        left = _window_effects([x for x in lots if x.day != s], "next")
        if not _bound_above_zero(left, sign):
            loo_ok = False
            break
    cond["c"] = (loo_ok and len(sessions) >= 2, "the bound holds with any one session left out" if loo_ok else "the bound does not hold with one session left out")
    half = len(sessions) // 2
    first, second = set(sessions[:half]), set(sessions[half:])
    h1 = sum(v for d, v in nxt if d in first)
    h2 = sum(v for d, v in nxt if d in second)
    halves_ok = h1 * sign > 0 and h2 * sign > 0
    cond["d"] = (halves_ok, f"first half {_money(h1)}, second half {_money(h2)}")
    largest = max(range(len(lots)), key=lambda i: abs(nxt[i][1]), default=None)
    rest = total_next - (nxt[largest][1] if largest is not None else 0.0)
    cond["e"] = (rest * sign >= 0, f"without the largest changed lot the effect is {_money(rest)}")
    by_hand_off = sum(x.arm_next - x.live_next for x in lots if not x.hand_sale)
    cond["f"] = (total_next * sign > 0 and by_hand_off * sign > 0,
                 f"all lots {_money(total_next)}, lots not sold by hand {_money(by_hand_off)} ({word})")
    return cond


def judge_family(lots_by_effect: Mapping[str, Sequence[PairedLot]], *, clean_days: set[dt.date], first_day: dt.date | None = None) -> dict[str, Judgement]:
    """The pre-registered read of the family. Only lots opened on or after the LATER of ``first_day`` (the first day the current arms version ran) and
    Mon 30 Nov 2026 count; days outside ``clean_days`` are excluded and counted. The read is made on the first 30 independent windows (look 1) or the
    first 60 (look 2), and those windows must lie on 15 clean sessions; before that the verdict is "not read yet". Holm runs over the whole family
    (K = 3): a member that has no p-value is counted at p = 1."""
    cutoff = max(first_day, FIRST_COUNTED_DAY) if first_day is not None else FIRST_COUNTED_DAY
    prepared: dict[str, tuple[list[PairedLot], int]] = {}
    for name, lots in lots_by_effect.items():
        eligible = [x for x in lots if x.day >= cutoff]
        excluded = len({x.day for x in eligible if x.day not in clean_days})
        prepared[name] = ([x for x in eligible if x.day in clean_days], excluded)
    stats: dict[str, dict[str, Any]] = {}
    p_help: dict[str, float] = {}
    p_hurt: dict[str, float] = {}
    for name, (lots, _) in prepared.items():
        wins = _windows(lots)
        windows_n = len(wins)
        sessions = len({x.day for x in lots})
        read = 2 if windows_n >= LOOKS[1] else 1 if windows_n >= LOOKS[0] else None
        stats[name] = {"windows": windows_n, "sessions": sessions, "read": read}
        if read is None:
            continue
        keep = LOOKS[read - 1]
        ordered = sorted(wins, key=lambda g: min(x.opened_at for x in g))[:keep]
        judged = [x for g in ordered for x in g]
        judged_sessions = len({x.day for x in judged})
        if judged_sessions < MIN_CLEAN_SESSIONS:
            stats[name].update(read=None, judged_sessions=judged_sessions, judged_windows=keep)
            continue
        stats[name]["judged"] = judged
        mean, se, sess = _stats(_window_effects(judged, "next"))
        if mean is not None and se is not None and se > 0 and sess >= 2:
            t = mean / se
            stats[name].update(mean=mean, t=t)
            ph, pu = _t_sf(t, sess - 1), _t_sf(-t, sess - 1)
            if ph is not None and pu is not None:
                p_help[name], p_hurt[name] = ph, pu
                stats[name].update(p_help=ph, p_hurt=pu)
        elif mean is not None and (se == 0 or se is None):
            stats[name].update(mean=mean)
    family = set(FAMILY) | set(prepared)
    rej_help = holm_reject({n: p_help.get(n, 1.0) for n in family}, alpha=ALPHA)
    rej_hurt = holm_reject({n: p_hurt.get(n, 1.0) for n in family}, alpha=ALPHA)
    out: dict[str, Judgement] = {}
    for name, (_, excluded) in prepared.items():
        s = stats[name]
        if s["read"] is None:
            if "judged_sessions" in s:
                note = (f"the first {s['judged_windows']} windows lie on only {s['judged_sessions']} clean session(s) ({s['windows']} window(s) and "
                        f"{s['sessions']} clean session(s) in all); a read needs those windows on {MIN_CLEAN_SESSIONS} sessions")
            else:
                note = f"{s['windows']} window(s) and {s['sessions']} clean session(s); a read needs {LOOKS[0]} windows and {MIN_CLEAN_SESSIONS} sessions"
            out[name] = Judgement(name, "not read yet", s["windows"], s["sessions"], excluded, None, {}, note=note)
            continue
        verdict, conds = "no pass", {}
        for sign, rejected, word in ((1, rej_help, "helps"), (-1, rej_hurt, "hurts")):
            conds_try = _conditions(s["judged"], sign, name in rejected)
            if name in rejected and all(ok for ok, _ in conds_try.values()):
                verdict, conds = word, conds_try
                break
            if not conds:
                conds = conds_try if sign > 0 else conds
        if verdict == "no pass" and not conds:
            conds = _conditions(s["judged"], 1, False)
        out[name] = Judgement(name, verdict, s["windows"], s["sessions"], excluded, s["read"], conds, mean=s.get("mean"), t=s.get("t"),
                              p_help=s.get("p_help"), p_hurt=s.get("p_hurt"), holm_help=name in rej_help, holm_hurt=name in rej_hurt)
    return out


def paired_lots(rows: Sequence[LotRow], arm: str) -> list[PairedLot]:
    """The paired figures of every included, computable lot for ``arm`` (``live_*`` without the rule, ``arm_*`` with it); a lot one side does not hold is $0 there."""
    out: list[PairedLot] = []
    for r in rows:
        if not r.included:
            continue
        a, b = _pair(r, arm, "next"), _pair(r, arm, "same")
        if a is None or b is None:
            continue
        if r.lot.modelled:
            # A candidate the live cutoff refused: ``a`` and ``b`` are ``(without the rule, with it)`` for each fill model (the cutoff is live, so the
            # sides were swapped by ``_pair``). The first build wrote 0.0 on the without side, so the judging read of the cutoff was always 0.
            out.append(PairedLot(r.lot.day, r.lot.opened_at, r.lot.closed_at, a[0], a[1], b[0], b[1], False))
            continue
        out.append(PairedLot(r.lot.day, r.lot.opened_at, r.lot.closed_at, a[0], a[1], b[0], b[1], r.lot.hand_sale))
    return out


# ------------------------------------------------------------------------------------------------------ the day
@dataclass(frozen=True, slots=True)
class WatchRecord:
    """A pre-rendered WATCH-ONLY record handed to the table (the seam for a later arm): printed under its own heading, never a dollar of any arm."""

    name: str
    title: str
    lines: tuple[str, ...]
    json: Mapping[str, Any] = field(default_factory=dict)


@dataclass(frozen=True, slots=True)
class ArmsDay:
    day: dt.date
    rows: tuple[LotRow, ...]
    version: str
    previous_version: str | None
    version_changed: bool
    label_conflict: str | None
    slot_refusals: int | None
    cutoff_record: bool
    records: tuple[WatchRecord, ...] = ()
    settings_stop: float | None = None

    @property
    def left_out(self) -> tuple[LotRow, ...]:
        return tuple(r for r in self.rows if not r.included)


def arms_version() -> str:
    """``wa`` plus the first 8 hex of a hash of every constant that defines an arm and of the walk's rules tag: a changed definition is a new version."""
    parts = {
        "tag": RULES_TAG, "p2_stop": P2_STOP_FRACTION, "p2_hard": P2_HARD_FRACTION, "p2_on": dict(P2_ON_OVERRIDES), "p4_soft": P4_SOFT_LINE,
        "p4_explain": P4_EXPLAIN_FRACTION, "next_gap": NEXT_FILL_MAX_GAP_S, "start_gap": START_GAP_S, "fresh": FRESH_AGE_S, "hole": HOLE_S,
        "cutoff": CUTOFF_MINUTES, "refs": dict(REF_STOPS), "p2_keys": list(P2_DIAL_KEYS), "p2_off": dict(P2_OFF_OVERRIDES),
        "cutoff_keys": list(CUTOFF_DIAL_KEYS), "arms": list(ARM_NAMES), "looks": list(LOOKS), "alpha": ALPHA, "sessions": MIN_CLEAN_SESSIONS,
    }
    return "wa" + hashlib.sha256(json.dumps(parts, sort_keys=True, default=str).encode()).hexdigest()[:8]


def _g(value: float) -> str:
    return f"{value:g}"


def _label_conflict(day: dt.date, lots: Sequence[ArmLot], settings: Mapping[str, Any] | None, entry_stops: Mapping[str, float] | None) -> str | None:
    """The stop the bot ran is read from three places that must agree: the lot's entry record, the dials of its entry, and (for today's run) the settings."""
    dials_stops = {_num(x.dials.values.get(STOP_KEY)) for x in lots if x.dials is not None and not x.modelled} - {None}
    seen: list[str] = []
    if settings is not None and _num(settings.get(STOP_KEY)) is not None:
        seen.append(f"the settings say a stop of {_g(float(settings[STOP_KEY]))}")
    if dials_stops:
        seen.append("the grader's dials of the entry say " + " and ".join(_g(v) for v in sorted(dials_stops)))
    recorded = {_num(v) for k, v in (entry_stops or {}).items() if any(x.occ_symbol == k for x in lots)} - {None}
    if recorded:
        seen.append("the entry record says " + " and ".join(_g(v) for v in sorted(recorded)))
    values = set(dials_stops) | recorded | ({float(settings[STOP_KEY])} if settings is not None and _num(settings.get(STOP_KEY)) is not None else set())
    if len(values) > 1:
        return f"LABEL CONFLICT on {day:%a %d %b}: {'; '.join(seen)}. The three must agree: no arm is called live on this day."
    return None


def build_day(day: dt.date, lots: Sequence[ArmLot], *, settings: Mapping[str, Any] | None = None, entry_stops: Mapping[str, float] | None = None,
              slot_refusals: int | None = None, cutoff_candidates: Sequence[ArmLot] | None = None, previous_version: str | None = None,
              records: Sequence[WatchRecord] = ()) -> ArmsDay:
    """The day's lots, each through every arm. A lot's failure is its own: it is left out with the cause, never zero."""
    has_record = cutoff_candidates is not None
    rows: list[LotRow] = []
    for lot in sorted(lots, key=lambda x: (x.opened_at, x.occ_symbol)):
        try:
            rows.append(evaluate_lot(lot, has_cutoff_record=has_record))
        except Exception as exc:
            failed = ArmOutcome("LIVE", "the replay failed", Replay(None, False, f"the replay could not be computed ({type(exc).__name__})"))
            rows.append(LotRow(lot, {n: replace(failed, name=n) for n in ARM_NAMES}, False, f"the replay could not be computed ({type(exc).__name__})",
                               None, False, False))
    for cand in cutoff_candidates or ():
        rows.append(evaluate_lot(replace(cand, modelled=True)))
    version = arms_version()
    return ArmsDay(day=day, rows=tuple(rows), version=version, previous_version=previous_version,
                   version_changed=previous_version is not None and previous_version != version,
                   label_conflict=_label_conflict(day, [r.lot for r in rows], settings, entry_stops), slot_refusals=slot_refusals,
                   cutoff_record=has_record, records=tuple(records),
                   settings_stop=_num((settings or {}).get(STOP_KEY)))


# ------------------------------------------------------------------------------------------------------ text
HEADER = ("Hindsight on recorded fresh bids, one a cycle. A replay is not a fill model. Each lot is replayed by the live exit function with the rules in "
          "force at its entry; an arm's dollars are after the lot's real fee, and the real record beside them is after fees too. An operator Sell is "
          "replaced by the rule's exit. Under 30 independent windows and 15 sessions: insufficient. This is a comparison, not a vote.")


def _side(occ_symbol: str) -> str:
    return {"C": "call", "P": "put"}.get(_right(occ_symbol) or "", "?")


def _cell(outcome: ArmOutcome, lot: ArmLot) -> str:
    if outcome.not_computable:
        return "not computable"
    if outcome.removed:
        return "not bought: $0.00"
    rep = outcome.replay
    if rep is None or rep.exit is None:
        return "path ended"
    ev = rep.exit
    return f"{ev.reason.replace('long_term_', '')} {ev.decided_at.astimezone(ET):%H:%M:%S} @ {ev.decided_bid:.2f}: {_money(outcome.dollars(lot, 'next'))}"


def _hole_text(row: LotRow) -> str:
    hole = row.largest_hole_s
    return "unknown" if hole is None else f"largest hole {hole / 60.0:.0f} min"


def _row_line(row: LotRow) -> str:
    lot = row.lot
    sold = "by hand (the rule's exit replaces it)" if lot.hand_sale else (lot.reason or "unknown")
    real = f"{sold} {lot.closed_at.astimezone(ET):%H:%M:%S} ET, net {_money(lot.net)} after fees"
    head = f"| `{lot.occ_symbol}` | {_side(lot.occ_symbol)} | {lot.paid:.2f} | {real} |"
    if lot.modelled:
        return f"{head} modelled (book path only) | {_cell(row.arms['CUTOFF'], lot)} | | | | | {_hole_text(row)} |"
    if not row.included:
        return f"{head} left out: {row.left_out_why} | | | | | |"
    cells = " | ".join(_cell(row.arms[n], lot) for n in ("LIVE", "REF15", "REF20", "P2", "P4", "CUTOFF"))
    return f"{head} {cells} | {_hole_text(row)} |"


def _rank_lines(day: ArmsDay, model: str, *, hand: str) -> list[str]:
    keys: list[RankKey] = []
    figures: dict[str, Totals] = {}
    skipped: dict[str, str] = {}
    for name in ARM_NAMES:
        eff = effect(day.rows, name, model, hand=hand) if name != "LIVE" else None
        if eff is not None and not eff.computable:
            skipped[name] = eff.why or "not computable"
            continue
        t = totals(day.rows, name, model, hand=hand)
        figures[name] = t
        if t.lots:
            keys.append(RankKey(name, t.net, t.worst_lot or 0.0, t.worst_day or 0.0, t.share or 0.0))
    ranked = rank_arms(keys)
    out = ["| Rank | Arm | Lots | Net | Worst lot | Worst day | Winning days |", "|---|---|---|---|---|---|---|"]
    for i, k in enumerate(ranked, 1):
        t = figures[k.name]
        out.append(f"| {i} | {k.name} | {t.lots} | {_money(t.net)} | {_money(t.worst_lot)} | {_money(t.worst_day)} | {t.days_won} of {t.days} |")
    for name, why in skipped.items():
        out.append(f"| - | {name} | not computable | | | | {why} |")
    return out


def render_lines(day: ArmsDay) -> list[str]:
    """The day's section: the version, the label check, the per-lot table, the totals (every figure ranked by net money, then the worst lot, the worst
    day and the share of winning days), the effects, what the arms would have blocked, the entry arm and the watch-only records."""
    out = [f"Arms version {day.version}. {HEADER}"]
    if day.version_changed:
        out.append(f"ARMS VERSION CHANGED: {day.previous_version} to {day.version}. An arm's definition moved, so its judged count restarts from {day.day:%a %d %b}.")
    if day.label_conflict:
        out.append(day.label_conflict)
    out.append("")
    if not day.rows:
        out.append("No closed `long_term` lot today: nothing to replay.")
        out.extend(_record_lines(day))
        return out
    out.append("Each arm walks the lot's recorded fresh bids while held and the option book's fresh bids after its real exit, to the first fresh bid at or "
               "after the same-day sale. A path that ends before that is left out of EVERY arm, never read as the lot's real sale. The next-fill figure "
               "prices a stop or a target at the next fresh reading within 130 s; the deciding-bid figure at the bid that decided it.")
    out.append("")
    out.append("| Lot | Side | Paid | Real exit | Replayed baseline | Plain 15% | Plain 20% | With P2 | With P4 | Cutoff | Hole |")
    out.append("|---|---|---|---|---|---|---|---|---|---|---|")
    out.extend(_row_line(r) for r in day.rows)
    out.append("")
    real = [r for r in day.rows if r.included and not r.lot.modelled]
    out.append(f"Dollars in each arm are after the lot's real fee. {len(real)} lot(s) have a complete path.")
    if any(r.largest_hole_s is not None and r.largest_hole_s > HOLE_S for r in real):
        kept = [r for r in real if (r.largest_hole_s or 0.0) <= HOLE_S]
        base = sum(r.live.dollars(r.lot, "next") or 0.0 for r in kept)
        out.append(f"Sensitivity: the baseline net without lots with a hole over 300 s is {_money(base)} on {len(kept)} lot(s).")
    left = day.left_out
    if left:
        out.append(f"{len(left)} lot(s) are left out of every arm, with the reason in their row: left out of the figures, never zero.")
    bad = [r for r in real if r.model_ok is False]
    if bad:
        names = ", ".join(r.lot.occ_symbol for r in bad)
        out.append(f"The replay of the baseline does not match the bot on {len(bad)} lot(s): {names}. The model is not the bot there; read no arm for them.")
    if any(r.lot.hand_sale for r in real):
        out.append("A lot sold by hand is replaced by the rule's exit in every arm: the table does not judge the hand sale.")
    if not day.label_conflict:
        for model, title in (("next", "next fresh reading"), ("same", "deciding bid")):
            for hand, who in (("all", "for all lots"), ("rule", "for lots the bot sold itself")):
                out.append("")
                out.append(f"Ranked {who}, {title} fill (net money, then the worst lot, the worst day, the share of winning days):")
                out.append("")
                out.extend(_rank_lines(day, model, hand=hand))
        out.append("")
        for arm in ("P2", "CUTOFF", "P4", "REF15", "REF20"):
            for model in ("next", "same"):
                eff = effect(day.rows, arm, model)
                label = "next fill" if model == "next" else "deciding bid"
                if eff.computable:
                    out.append(f"Effect of {arm} ({label}): {_money(eff.total)} on {eff.lots} lot(s), (with it) minus (without it); the live side is {eff.live_side}.")
                else:
                    out.append(f"Effect of {arm} ({label}): not computable: {eff.why}")
    else:
        out.append("No ranking is printed on a day with a label conflict.")
    limits = Limits(max_open=5, capital=2000.0)
    for arm in ("REF15", "REF20", "P2", "P4"):
        n = blocked_later_entries(day.rows, arm, "next", limits)
        if n:
            out.append(f"{arm} would have blocked {n} later real entr{'y' if n == 1 else 'ies'} (the opposite side, the open slots or the capital): a count, never dollars.")
    out.extend(_cutoff_lines(day))
    out.extend(_record_lines(day))
    out.append("Under 30 independent windows and 15 sessions this is insufficient. Not an edge, not a finding.")
    return out


def _cutoff_lines(day: ArmsDay) -> list[str]:
    out: list[str] = []
    cutoff_live = any(r.cutoff_live for r in day.rows if not r.lot.modelled)
    if any(r.arms["CUTOFF"].not_computable for r in day.rows):
        out.append("The cutoff arm is not computable: no record of the candidates the cutoff refused.")
    elif cutoff_live:
        out.append("The cutoff arm adds the candidates the cutoff refused, priced on the option book alone: modelled (book path only). "
                   f"A book-only replay differed from the held-path replay by ${BOOK_ONLY_BIAS_USD} on the one pair measured (enh-CHECK 1.3: a held path -$109 "
                   "against a book path +$286), so its dollars are a model.")
    if day.slot_refusals is None:
        out.append("Candidates refused for a full slot: not read (the count of refusals could not be read).")
    else:
        out.append(f"{day.slot_refusals} candidate(s) were refused for a full slot (R15) the day the cutoff arm frees room: a count of candidates, never dollars.")
    return out


def _record_lines(day: ArmsDay) -> list[str]:
    out: list[str] = []
    for rec in day.records:
        out.append("")
        out.append(f"{rec.title}")
        out.extend(rec.lines)
    return out


def render_judging_lines(judgements: Mapping[str, Judgement]) -> list[str]:
    out = ["| Effect | Verdict | Read | Windows | Clean sessions | Excluded sessions |", "|---|---|---|---|---|---|"]
    for name, j in judgements.items():
        out.append(f"| {name} | {j.verdict} | {j.read if j.read else 'not yet'} | {j.windows} | {j.sessions} | {j.excluded_sessions} |")
        if j.note:
            out.append(f"|  | {j.note} | | | | |")
        for letter, (ok, text) in sorted(j.conditions.items()):
            out.append(f"|  | condition {letter}: {'passes' if ok else 'FAILS'}: {text} | | | | |")
    out.append("A pass is a proposal for his word, one setting at a time: it changes nothing. The most likely result at the first read is no pass.")
    return out


def _arm_json(outcome: ArmOutcome, lot: ArmLot) -> dict[str, Any]:
    rep = outcome.replay
    ev = rep.exit if rep is not None else None
    return {
        "label": outcome.label, "removed": outcome.removed, "not_computable": outcome.not_computable,
        "complete": bool(rep.complete) if rep is not None else False, "why": rep.why if rep is not None else None,
        "reason": ev.reason if ev else None, "decided_at": ev.decided_at.isoformat() if ev else None,
        "decided_bid": ev.decided_bid if ev else None, "fill_next": ev.fill_next if ev else None,
        "fill_same": ev.fill_same if ev else None, "dollars_next": outcome.dollars(lot, "next"), "dollars_same": outcome.dollars(lot, "same"),
    }


def to_json(day: ArmsDay) -> dict[str, Any]:
    """The day's JSON: additive keys; every figure is the table's."""
    real = [r for r in day.rows if not r.lot.modelled]
    summary = {}
    for name in ARM_NAMES:
        t = totals(day.rows, name, "next")
        summary[name] = {"lots": t.lots, "net": t.net, "worst_lot": t.worst_lot, "worst_day": t.worst_day, "days_won": t.days_won, "days": t.days}
    return {
        "version": day.version, "previous_version": day.previous_version, "version_changed": day.version_changed, "label_conflict": day.label_conflict,
        "basis": "hindsight on recorded fresh bids; after the lot's real fee", "slot_refusals": day.slot_refusals, "cutoff_record": day.cutoff_record,
        "totals": summary,
        "lots": [{"occ_symbol": r.lot.occ_symbol, "quantity": r.lot.quantity, "paid": r.lot.paid, "real_reason": r.lot.reason,
                  "hand_sale": r.lot.hand_sale, "real_net_after_fees": r.lot.net, "included": r.included, "left_out_why": r.left_out_why,
                  "model_ok": r.model_ok, "modelled": r.lot.modelled, "largest_hole_s": r.largest_hole_s,
                  "arms": {n: _arm_json(o, r.lot) for n, o in r.arms.items()}} for r in day.rows],
        "left_out": len(day.left_out), "real_lots": len(real),
        "records": {rec.name: {"title": rec.title, "watch_only": True, "lines": list(rec.lines), "json": dict(rec.json)} for rec in day.records},
    }
