"""A daily table of the 15% stop against the 20% stop on the same lots (F14, 24 Nov 2026). Hindsight, before fees.

Since 26 Nov 2026 (LONG-TERM-STOP-10) the live stop is 10% from the Fri 27 Nov open: the two arms below are the two ALTERNATIVES to it (15%, which
was live on 24 and 25 Nov, and the shipped 20%), and ``stop_now`` prints the live value. The arms stay fixed values 0.15 and 0.20 and the
JSON keys keep their names (``sum_15`` and ``sum_20``): the running table reads them from earlier day files. A 10% arm needs a three-arm table
and new keys: not built (the research brief of 26 Nov 2026, question Q2).

THE REQUEST. His words, 24 Nov 2026, 03:04:26 ET: "Maybe let's have the stop loss of 15%, not 20%." and "I'm good with what all you
suggested." The stop was 15% for the sessions of 24 and 25 Nov (a one-week trial of 24 Nov; on 26 Nov he answered "10%" for the sessions from 27 Nov).
Each evening he wants to see what the same lots would have made at 20%.

THE MISTAKE THIS KEEPS OUT. The review's existing paper replay (``practice_splits.replay_exit``) scans only a lot's HELD path and returns the
lot's real exit ("actual") when nothing triggers. The held path ends at the real exit. So (1) a lot that really stopped at 15% has no bid after
the sale, the 20% arm finds no trigger and returns the 15% sale price: the table would show "no difference" for every lot that stopped, whatever
the price did next; (2) a lot sold by hand returns the hand sale in both arms (8 and 9 of the 19 lots did), so the 20% arm read $608 too low
over 19 lots. Both are wrong in the SIZE of the gap, and the sign of some days. This module never returns "actual": an arm continues on the
option book's bids after the real exit, and a path that ends before the same-day sale is INCOMPLETE and is left out of both sums and counted.

THE METHOD (reproduces the earlier hand replay to the dollar per day: -$240, -$275, +$135 on 19, 20 and 23 Nov). For each lot: the lot's
recorded bids while held (``position_price_snapshot``, one a cycle) PLUS the option-book bids after its real exit (rows of the same contract,
``carried`` not true, ``quote_age_s`` between 0 and 30 s), cut at the first fresh bid at or after the flatten time (the same-day sale). Walk the
fresh bids in time order: the first at or above ``paid x (1 + target)`` sells ("target"); at or below ``paid x (1 - stop)`` sells ("stop"); with
neither by the flatten time, the first fresh bid at or after it sells ("session_end"). The edge tolerance is the exits' (``EDGE_TOLERANCE``, 1e-9
of the fraction). Net = (sale bid - paid) x 100 x quantity, BEFORE fees.

Pure: no I/O, no clock, no random numbers. Not claimed: that 15% is better or worse than 20% (19 lots, 3 sessions, one trend day carries the +$275
of 20 Nov: insufficient); that the replay is what the bot would have done (no fill model, no concession, no fees, a sample of bids: a bid between
two cycles is invisible, as to the bot); that the book continuation equals the bot's own reads (the same chain; 959 of 959 equal where rows
coincide in the exit-band brief). No verdict word anywhere: a comparison, not a vote. Review script only (not loaded by the bot).
"""
from __future__ import annotations

import datetime as dt
import math
import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Any

from tbot.data.chain import parse_occ_symbol
from tbot.market_calendar import ET

__all__ = [
    "FRESH_AGE_S",
    "STOP_ARMS",
    "ArmResult",
    "LotPair",
    "PathPoint",
    "StopPairDay",
    "StopPairLot",
    "arm_result",
    "build_day",
    "real_stop",
    "render_lines",
    "to_json",
    "trend_lines",
]

STOP_ARMS: tuple[float, float] = (0.15, 0.20)
"""The two stops compared, as fixed VALUES: 15% (the live stop on 24 and 25 Nov) and the shipped 20%; since 26 Nov 2026 they are the two
alternatives to the live 10%. Not "live" and "old": a catch-up run after the trial (when the setting reads 0.10 or 0.20) prints the same pair
for the day, and ``stop_now`` says what the settings held when the record was written."""
FRESH_AGE_S = 30.0
"""The exits' own bound on a bid they sell off (``ExitRules.trail_max_quote_age_s``; ``eod_review.FRESH_QUOTE_AGE_S``; a test compares them)."""
HELD_WINS_WITHIN_S = 20.0
"""Where a held-path point and a book point are this close, the held path's is kept (the book and the held path agree in 959 of 959 such pairs)."""
START_GAP_S = 180.0
"""How long after the fill the first fresh bid of the path may come (three cycles). On the 19 real lots the first fresh point is 39 to 105 s
after the fill, so nothing real is left out. A path that starts later, or has no point at all before the real sale, is not a replay of the
hold: a stop or a target may have been crossed in the gap (the review of 24 Nov, F14 finding 1)."""
EDGE_TOLERANCE = 1e-9
"""The exits' tolerance on the fraction (``long_term_exits.EDGE_TOLERANCE``; a test compares them): a bid exactly on an edge sells."""
WEEK_START = dt.date(2026, 11, 24)
"""The first session with the 15% stop. The running table starts here."""
MIN_WINDOWS = 30

_STOP_DETAIL = re.compile(r"at or below the -(\d+(?:\.\d+)?)% stop")


# ------------------------------------------------------------------------------------------------ inputs and outputs
@dataclass(frozen=True, slots=True)
class PathPoint:
    """One recorded bid of the lot's contract: when, the bid, the age of its quote in seconds, and whether the row was a carried copy."""

    at: dt.datetime
    bid: float | None
    age_s: float | None
    carried: bool | None = None


@dataclass(frozen=True, slots=True)
class StopPairLot:
    """One closed paper lot with the two paths the replay walks."""

    occ_symbol: str
    quantity: int
    opened_at: dt.datetime
    closed_at: dt.datetime
    paid: float
    exit_price: float
    net: float
    reason: str | None
    detail: str | None
    held: tuple[PathPoint, ...] = ()
    continuation: tuple[PathPoint, ...] = ()
    path_why: str | None = None
    """Set when a path could not be read at all (the book): the lot is left out with this reason."""


@dataclass(frozen=True, slots=True)
class ArmResult:
    stop: float
    price: float | None
    reason: str
    at: dt.datetime | None
    complete: bool
    covered_to: dt.datetime | None = None
    starts_at: dt.datetime | None = None
    """The first fresh bid of the path, set when it came too late after the fill (``reason`` ``path_started_late``)."""

    def dollars(self, paid: float, quantity: int) -> float | None:
        return None if self.price is None else round((self.price - paid) * 100.0 * quantity, 2)


@dataclass(frozen=True, slots=True)
class LotPair:
    lot: StopPairLot
    arms: tuple[ArmResult, ArmResult]
    real_stop: float | None
    hand_sale: bool

    @property
    def complete(self) -> bool:
        return self.lot.path_why is None and all(a.complete for a in self.arms)

    def dollars(self, index: int) -> float | None:
        return self.arms[index].dollars(self.lot.paid, self.lot.quantity)

    @property
    def differs(self) -> bool:
        a, b = self.arms
        return self.complete and (a.price != b.price or a.reason != b.reason)

    @property
    def difference(self) -> float | None:
        a, b = self.dollars(0), self.dollars(1)
        return None if not self.complete or a is None or b is None else round(a - b, 2)

    @property
    def left_out_why(self) -> str | None:
        if self.lot.path_why:
            return self.lot.path_why
        for arm in self.arms:
            if not arm.complete and arm.reason == "path_started_late" and arm.starts_at is not None:
                minutes = (arm.starts_at - self.lot.opened_at).total_seconds() / 60.0
                return (f"the {arm.stop:.0%} path starts {minutes:.0f} min after the fill (the first fresh bid is at "
                        f"{arm.starts_at.astimezone(ET):%H:%M:%S} ET): a stop may have been crossed before it")
            if not arm.complete:
                last = "no fresh bid at all" if arm.covered_to is None else f"the last fresh bid is at {arm.covered_to.astimezone(ET):%H:%M:%S} ET"
                return f"the {arm.stop:.0%} path ends before the same-day sale ({last})"
        return None


@dataclass(frozen=True, slots=True)
class StopPairDay:
    day: dt.date
    pairs: tuple[LotPair, ...]
    target: float
    flatten_at: dt.datetime
    stop_now: float | None = None
    """The stop the settings hold when this record is written (``None``: not read)."""
    flatten_note: str | None = None
    notes: tuple[str, ...] = ()
    week: tuple[str, ...] = ()

    @property
    def counted(self) -> tuple[LotPair, ...]:
        return tuple(p for p in self.pairs if p.complete)

    def arm_sum(self, index: int) -> float:
        return round(sum(p.dollars(index) or 0.0 for p in self.counted), 2)

    @property
    def difference(self) -> float:
        return round(self.arm_sum(0) - self.arm_sum(1), 2)

    @property
    def differing(self) -> int:
        return sum(1 for p in self.counted if p.differs)

    @property
    def left_out(self) -> tuple[LotPair, ...]:
        return tuple(p for p in self.pairs if not p.complete)


# ------------------------------------------------------------------------------------------------ the replay
def _fresh(point: PathPoint) -> bool:
    bid, age = point.bid, point.age_s
    return (isinstance(bid, int | float) and not isinstance(bid, bool) and math.isfinite(bid) and bid > 0
            and isinstance(age, int | float) and not isinstance(age, bool) and math.isfinite(age) and 0.0 <= age <= FRESH_AGE_S
            and point.carried is not True and point.at.tzinfo is not None)


def merged_path(lot: StopPairLot) -> list[PathPoint]:
    """The fresh points of the held path from the fill on, and of the continuation after the real exit; where a book point sits within
    :data:`HELD_WINS_WITHIN_S` of a held point the held point is kept. Time order. Stale, unaged, carried and one-sided points are gone."""
    held = sorted((p for p in lot.held if _fresh(p) and p.at >= lot.opened_at), key=lambda p: p.at)
    after = [p for p in lot.continuation if _fresh(p) and p.at > lot.closed_at
             and all(abs((p.at - h.at).total_seconds()) > HELD_WINS_WITHIN_S for h in held)]
    return sorted([*held, *after], key=lambda p: p.at)


def arm_result(lot: StopPairLot, *, stop: float, target: float, flatten_at: dt.datetime) -> ArmResult:
    """What ONE stop would have done to the lot. Never "actual": a path that ends before the first fresh bid at or after ``flatten_at`` is
    ``complete=False`` with the last time it covers; **so is a path that starts more than :data:`START_GAP_S` after the fill** (or has no
    fresh bid before the real sale: a missing held path), which is ``path_started_late``. The first fresh bid at or after ``flatten_at`` is the same-day sale and ends the walk:
    a trigger after it never counts. At each bid the target is tested first, then the stop (the exit rule's order), then the same-day sale."""
    path = merged_path(lot)
    if path and (path[0].at - lot.opened_at).total_seconds() > START_GAP_S:
        return ArmResult(stop, None, "path_started_late", None, False, None, path[0].at)
    last: dt.datetime | None = None
    for point in path:
        last = point.at
        gain = (point.bid or 0.0) / lot.paid - 1.0                      # bid > 0 is a property of a fresh point
        if gain >= target - EDGE_TOLERANCE:
            return ArmResult(stop, point.bid, "target", point.at, True)
        if gain <= -stop + EDGE_TOLERANCE:
            return ArmResult(stop, point.bid, "stop", point.at, True)
        if point.at >= flatten_at:
            return ArmResult(stop, point.bid, "session_end", point.at, True)
    return ArmResult(stop, None, "path_ended", None, False, last)


def real_stop(detail: str | None) -> float | None:
    """The stop a lot REALLY ran under, from its own sale detail ("... at or below the -15% stop"), or ``None`` (not a stop sale, or unreadable)."""
    found = _STOP_DETAIL.search(detail or "")
    return None if found is None else float(found.group(1)) / 100.0


def build_day(day: dt.date, lots: Sequence[StopPairLot], *, target: float, flatten_at: dt.datetime, stop_now: float | None = None,
              flatten_note: str | None = None, notes: Sequence[str] = (), arms: tuple[float, float] = STOP_ARMS) -> StopPairDay:
    """The day's lots, each replayed under both stops. A lot's failure is its own: it is left out with the cause, never zero."""
    pairs: list[LotPair] = []
    for lot in sorted(lots, key=lambda x: (x.opened_at, x.occ_symbol)):
        hand = str(lot.reason or "") == "operator_manual"
        try:
            results = (arm_result(lot, stop=arms[0], target=target, flatten_at=flatten_at),
                       arm_result(lot, stop=arms[1], target=target, flatten_at=flatten_at))
            pairs.append(LotPair(lot, results, real_stop(lot.detail), hand))
        except Exception as exc:
            failed = ArmResult(arms[0], None, "failed", None, False)
            pairs.append(LotPair(_with_why(lot, f"the replay could not be computed ({type(exc).__name__})"), (failed, failed), None, hand))
    return StopPairDay(day, tuple(pairs), target, flatten_at, stop_now, flatten_note, tuple(notes))


def _with_why(lot: StopPairLot, why: str) -> StopPairLot:
    return StopPairLot(lot.occ_symbol, lot.quantity, lot.opened_at, lot.closed_at, lot.paid, lot.exit_price, lot.net, lot.reason,
                       lot.detail, lot.held, lot.continuation, why)


# ------------------------------------------------------------------------------------------------ the week
def trend_lines(day: dt.date, records: Mapping[dt.date, Mapping[str, Any] | None], first: dt.date = WEEK_START) -> tuple[str, ...]:
    """The running table of the week, from the day files already written (their ``stop_pair`` key; no recomputation, no book read): one line
    a session before ``day`` since ``first``, and the total. A day file without the key reads "no record"."""
    lines: list[str] = []
    total_a = total_b = 0.0
    lots = 0
    counted = 0
    for d in sorted(k for k in records if first <= k < day):
        entry = records[d]
        pair = entry.get("stop_pair") if isinstance(entry, Mapping) else None
        summary = pair.get("day") if isinstance(pair, Mapping) else None
        a = summary.get("sum_15") if isinstance(summary, Mapping) else None
        b = summary.get("sum_20") if isinstance(summary, Mapping) else None
        n = summary.get("lots") if isinstance(summary, Mapping) else None
        if not all(isinstance(v, int | float) and not isinstance(v, bool) for v in (a, b, n)):
            lines.append(f"{d:%a %d %b}: no record")
            continue
        counted += 1
        lots += int(n)
        total_a += a
        total_b += b
        lines.append(f"{d:%a %d %b}: {int(n)} lot(s), 15% {_money(a)}, 20% {_money(b)}, 15% minus 20% {_money(a - b)}")
    if counted:
        lines.append(f"total over {counted} day(s) with a record ({lots} lot(s)): 15% {_money(total_a)}, 20% {_money(total_b)}, "
                     f"15% minus 20% {_money(total_a - total_b)}")
    return tuple(lines)


# ------------------------------------------------------------------------------------------------ text
def _money(value: float) -> str:
    return f"{'-' if value < 0 else '+'}${abs(value):,.2f}"


def _side(occ_symbol: str) -> str:
    try:
        return "call" if str(parse_occ_symbol(occ_symbol)[2]).upper() == "C" else "put"
    except ValueError:
        return "?"


def _arm_cell(arm: ArmResult, paid: float, quantity: int) -> str:
    if not arm.complete or arm.price is None or arm.at is None:
        return "path ended"
    return f"{arm.reason} {arm.at.astimezone(ET):%H:%M:%S} ET @ {arm.price:.2f}: {_money(arm.dollars(paid, quantity) or 0.0)}"


def _row(p: LotPair) -> str:
    lot = p.lot
    side = _side(lot.occ_symbol)
    sold = "by hand (the rule's exit replaces it)" if p.hand_sale else (lot.reason or "unknown")
    stop_real = "" if p.real_stop is None else f" (the stop it really ran under: -{p.real_stop:.0%})"
    real = f"{sold} {lot.closed_at.astimezone(ET):%H:%M:%S} ET, net {_money(lot.net)} after fees{stop_real}"
    head = f"| `{lot.occ_symbol}` | {side} | {lot.paid:.2f} | {real} |"
    if not p.complete:
        return f"{head} left out: {p.left_out_why} | | |"
    diff = p.difference or 0.0
    return f"{head} {_arm_cell(p.arms[0], lot.paid, lot.quantity)} | {_arm_cell(p.arms[1], lot.paid, lot.quantity)} | {_money(diff)} |"


HEADER = ("Hindsight on recorded fresh bids, one a cycle, before fees. A replay is not a fill model. An operator Sell is replaced by the rule's "
          "exit. Under 30 independent windows: insufficient. This is a comparison, not a vote.")


def render_lines(day: StopPairDay) -> list[str]:
    out = [HEADER]
    now = "not read" if day.stop_now is None else f"{day.stop_now:.0%}"
    out.append(f"The arms are the fixed values 15% and 20%: the two alternatives to the live stop (15% was live on 24 and 25 Nov, 10% from 27 Nov), "
               f"with the target at +{day.target:.0%} in both. "
               f"The settings hold a stop of {now} when this record was written; a stopped lot's own stop is in its row. "
               "From Mon 30 Nov 2026 the live stop also waits for a second fresh reading at or under its line (at once at -15%); "
               "both arms here are the plain stop, sold at the first fresh reading at or under their line.")
    out.append("Each arm walks the lot's recorded fresh bids while held and the option book's fresh bids after its real exit, to the first fresh "
               f"bid at or after the same-day sale ({day.flatten_at:%H:%M} ET). A path that ends before that is left out of BOTH arms, never read "
               "as the lot's real sale.")
    if day.flatten_note:
        out.append(day.flatten_note)
    out.append("")
    if not day.pairs:
        out.append("No closed `long_term` lot today: nothing to replay.")
    else:
        out.append("| Lot | Side | Paid | Real exit | Stop 15% | Stop 20% | 15% minus 20% |")
        out.append("|---|---|---|---|---|---|---|")
        out.extend(_row(p) for p in day.pairs)
    out.append("")
    if day.counted:
        out.append(f"Over {len(day.counted)} lot(s): stop 15% {_money(day.arm_sum(0))}, stop 20% {_money(day.arm_sum(1))}, 15% minus 20% "
                   f"{_money(day.difference)}; the two arms differ on {day.differing} lot(s). Hindsight, before fees.")
    else:
        out.append("No lot has a complete path on both arms today, so there is no figure (unknown, not zero).")
    if day.left_out:
        out.append(f"{len(day.left_out)} lot(s) are left out of both sums, with the reason in their row.")
    if any(p.hand_sale for p in day.counted):
        out.append("A lot sold by hand is replaced by the rule's exit in both arms: the table does not judge the hand sale.")
    out.append("Under 30 independent windows and 3 sessions this is insufficient. Not an edge, not a finding.")
    for line in day.notes:
        out.append(line)
    if day.week:
        out.append("")
        out.append("This week, from the day files already written (a day written before this build has no record):")
        out.extend(f"- {line}" for line in day.week)
    return out


def to_json(day: StopPairDay) -> dict[str, Any]:
    """The ``stop_pair`` key of the day's JSON. Additive: no other key changes."""
    def arm(a: ArmResult, p: LotPair, i: int) -> dict[str, Any]:
        return {"stop": a.stop, "complete": a.complete, "reason": a.reason, "at": a.at.isoformat() if a.at else None,
                "bid": a.price, "dollars": p.dollars(i), "covered_to": a.covered_to.isoformat() if a.covered_to else None,
                "starts_at": a.starts_at.isoformat() if a.starts_at else None}

    return {
        "basis": "hindsight, before fees", "arms": list(STOP_ARMS), "target": day.target, "stop_now": day.stop_now,
        "flatten_at": day.flatten_at.isoformat(),
        "day": {"lots": len(day.counted), "lots_all": len(day.pairs), "sum_15": day.arm_sum(0), "sum_20": day.arm_sum(1),
                "difference": day.difference, "differing": day.differing, "left_out": len(day.left_out),
                "insufficient": "insufficient under 30 independent windows and 3 sessions"},
        "lots": [{"occ_symbol": p.lot.occ_symbol, "quantity": p.lot.quantity, "paid": p.lot.paid, "real_reason": p.lot.reason,
                  "hand_sale": p.hand_sale, "real_net_after_fees": p.lot.net, "real_stop": p.real_stop,
                  "complete": p.complete, "left_out_why": p.left_out_why,
                  "arm_15": arm(p.arms[0], p, 0), "arm_20": arm(p.arms[1], p, 1), "difference": p.difference} for p in day.pairs],
        "notes": list(day.notes), "flatten_note": day.flatten_note, "week": list(day.week),
    }
