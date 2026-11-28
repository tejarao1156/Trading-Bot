"""His target in the evening table: paper winning days against losing days, with an exact interval, next to the net money, the worst lot and the worst day;
and the rules-only record apart from his hand Sells (W3 addition, 27 Nov 2026, gap report items 2 and 3, register box #44 C8).

THE MISTAKE. The table answered "which stop is better" in dollars of lots and never said what he asked for: how many PAPER DAYS won and how many lost, with the
uncertainty that six days carry (2 of 6, an exact 95% interval of 4% to 78%). And a figure for "the strategy" that pooled the lots the rules sold (-$571 on 30
lots, 19 to 27 Nov) with the lots he sold by hand (+$349 on 6 lots) read as a different strategy from either.

THE METHOD. A day is the Eastern date a lot closed; it WINS when the day's net (after the lots' real fees) is above zero, LOSES when below, and is FLAT when it is
exactly zero (a flat day is in the days, in neither count). The share is won days over all days, and the interval is the exact (Clopper-Pearson) two-sided 95% interval
of that share: the edges 0 of n and n of n are one-sided, never negative or over 1. Three records are printed and kept apart: the account as it traded (rules and
hand Sells together: the real days), the lots the rules sold, and the lots he sold by hand. The last two are never added into one figure for "the strategy".

Pure: no I/O, no clock, no random numbers, no scipy (the interval is found by bisection on the exact binomial tail). Offline research code, not loaded by the bot.
Not locked to paper in code: it reads and prints; it places no order and writes no setting. Hindsight, one regime, a handful of days: a description, not a finding.
"""
from __future__ import annotations

import datetime as dt
import math
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from typing import Any

from tbot.market_calendar import ET

__all__ = [
    "BASIS",
    "METHOD",
    "DayRecord",
    "RealLot",
    "TargetRecord",
    "clopper_pearson",
    "real_lot_from",
    "render_target_lines",
    "target_json",
    "target_record",
]

CONFIDENCE = 0.95
METHOD = "Clopper-Pearson exact 95% interval of the share of winning days"
BASIS = "net after fees of the lots' real round trips, grouped by the Eastern day each lot closed; hindsight, one regime, a handful of days"
_EPS = 1e-9


@dataclass(frozen=True, slots=True)
class RealLot:
    """One closed paper lot of the real record: the Eastern day it closed, its net after fees, and whether he sold it by hand."""

    day: dt.date
    net: float
    hand_sale: bool = False


def real_lot_from(closed_at: dt.datetime, *, net: float, hand_sale: bool) -> RealLot:
    """A lot from an aware close time: its day is the EASTERN date (a 21:30 ET close is that day, though its UTC date is the next). A naive time is an error."""
    if closed_at.tzinfo is None or closed_at.utcoffset() is None:
        raise ValueError("timestamp must be timezone-aware")
    return RealLot(closed_at.astimezone(ET).date(), float(net), bool(hand_sale))


@dataclass(frozen=True, slots=True)
class DayRecord:
    """The record of one set of lots: how many lots and days, the net, the worst lot and the worst day, and the won, lost and flat days with an interval."""

    lots: int
    net: float
    days: int
    won: int
    lost: int
    flat: int
    share: float | None
    interval: tuple[float, float] | None
    worst_lot: float | None
    worst_day: float | None


@dataclass(frozen=True, slots=True)
class TargetRecord:
    account: DayRecord
    rules: DayRecord
    hand: DayRecord


# ------------------------------------------------------------------------------------------------------ the interval
def _binom_cdf(k: int, n: int, p: float) -> float:
    """P(X <= k) for X ~ Binomial(n, p), summed term by term in LOG space: ``math.comb(n, i)`` times a float overflows near n = 1,030 (about 4 years of
    sessions), where the exact form raised ``OverflowError``."""
    if k < 0:
        return 0.0
    if k >= n:
        return 1.0
    if p <= 0.0:
        return 1.0
    if p >= 1.0:
        return 0.0
    log_p, log_q = math.log(p), math.log1p(-p)
    log_n = math.lgamma(n + 1)
    total = 0.0
    for i in range(k + 1):
        total += math.exp(log_n - math.lgamma(i + 1) - math.lgamma(n - i + 1) + i * log_p + (n - i) * log_q)
    return min(1.0, total)


def _root(f: Any, *, decreasing: bool) -> float:
    """The p in [0, 1] where the monotone function ``f(p)`` crosses zero."""
    lo, hi = 0.0, 1.0
    for _ in range(80):
        mid = (lo + hi) / 2.0
        if (f(mid) > 0.0) == decreasing:
            lo = mid
        else:
            hi = mid
    return (lo + hi) / 2.0


def clopper_pearson(k: int, n: int, confidence: float = CONFIDENCE) -> tuple[float, float] | None:
    """The exact two-sided interval for ``k`` wins in ``n`` days; ``None`` for no days. ``0 of n`` has a lower edge of 0 and ``n of n`` an upper edge of 1."""
    if n < 0 or k < 0 or k > n:
        raise ValueError("k must be between 0 and n")
    if n == 0:
        return None
    tail = (1.0 - confidence) / 2.0
    lower = 0.0 if k == 0 else _root(lambda p: (1.0 - _binom_cdf(k - 1, n, p)) - tail, decreasing=False)
    upper = 1.0 if k == n else _root(lambda p: _binom_cdf(k, n, p) - tail, decreasing=True)
    return lower, upper


# ------------------------------------------------------------------------------------------------------ the record
def _record(lots: Sequence[RealLot]) -> DayRecord:
    by_day: dict[dt.date, float] = {}
    for lot in lots:
        by_day[lot.day] = by_day.get(lot.day, 0.0) + lot.net
    days = len(by_day)
    won = sum(1 for v in by_day.values() if v > _EPS)
    lost = sum(1 for v in by_day.values() if v < -_EPS)
    flat = days - won - lost
    return DayRecord(
        lots=len(lots), net=round(sum(lot.net for lot in lots), 2), days=days, won=won, lost=lost, flat=flat,
        share=(won / days) if days else None, interval=clopper_pearson(won, days),
        worst_lot=min((lot.net for lot in lots), default=None), worst_day=min(by_day.values(), default=None))


def target_record(lots: Iterable[RealLot]) -> TargetRecord:
    """The three records of a set of real lots: the account as it traded, the lots the rules sold and the lots he sold by hand."""
    every = list(lots)
    return TargetRecord(_record(every), _record([x for x in every if not x.hand_sale]), _record([x for x in every if x.hand_sale]))


# ------------------------------------------------------------------------------------------------------ text
def _money(value: float | None) -> str:
    if value is None:
        return "n/a"
    return f"{'-' if value < 0 else '+'}${abs(value):,.2f}"


def _pct(value: float) -> str:
    return f"{100.0 * value:.0f}%"


def _share_text(rec: DayRecord) -> str:
    if rec.days == 0 or rec.interval is None or rec.share is None:
        return "no days"
    lo, hi = rec.interval
    return f"{rec.won} of {rec.days} days won ({_pct(rec.share)}, 95% interval {_pct(lo)} to {_pct(hi)}, exact)"


def _row(name: str, rec: DayRecord, *, none: str) -> str:
    if rec.lots == 0:
        return f"| {name} | {none} | | | | | |"
    flat = f", {rec.flat} flat" if rec.flat else ""
    return (f"| {name} | {rec.lots} | {_money(rec.net)} | {_share_text(rec)}{flat} | {rec.lost} lost | {_money(rec.worst_lot)} | {_money(rec.worst_day)} |")


def render_target_lines(rec: TargetRecord) -> list[str]:
    """His target as the evening table's first block: winning days against losing days with the interval, beside the net money, the worst lot and the worst
    day; then the same lots apart, the rules-only record and the hand Sells, never added into one."""
    a = rec.account
    out = ["His target: paper winning days against losing days.", ""]
    if a.days == 0:
        out.append("No closed paper lot in the record: nothing to count (unknown, not zero).")
        return out
    flat = f"; {a.flat} flat" if a.flat else ""
    out.append(f"Paper days: {_share_text(a)}{flat}; net {_money(a.net)} on {a.lots} lot(s); worst lot {_money(a.worst_lot)}; worst day {_money(a.worst_day)}. "
               f"{METHOD}; {BASIS}. A handful of days carry a wide interval: a description, not a finding.")
    out.append("")
    out.append("| Record | Lots | Net after fees | Days | Lost | Worst lot | Worst day |")
    out.append("|---|---|---|---|---|---|---|")
    out.append(_row("The account as it traded (rules and hand Sells together)", a, none="none"))
    out.append(_row("Lots the rules sold", rec.rules, none="none"))
    out.append(_row("Lots he sold by hand", rec.hand, none="none"))
    out.append("")
    out.append("The last two rows are the same lots, apart: the rules-only record is the strategy's own; his hand Sells are his decisions. They are never added into one "
               "figure for the strategy.")
    return out


def _part_json(rec: DayRecord) -> dict[str, Any]:
    return {"lots": rec.lots, "net": rec.net, "days": rec.days, "won": rec.won, "lost": rec.lost, "flat": rec.flat, "share": rec.share,
            "interval": list(rec.interval) if rec.interval else None, "worst_lot": rec.worst_lot, "worst_day": rec.worst_day}


def target_json(rec: TargetRecord) -> dict[str, Any]:
    return {"method": METHOD, "basis": BASIS, "account": _part_json(rec.account), "rules": _part_json(rec.rules), "hand": _part_json(rec.hand)}
