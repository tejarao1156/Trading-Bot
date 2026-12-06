"""One before-and-after table per paper change, with the market of each session beside it (E4, W3, 27 Nov 2026).

THE MISTAKE. "What changes did we make on the previous trades and how did it respond" was answered from memory and from day totals: a sign that belongs to
the market (a day TSLA fell 3% reads as a stop day whatever the rule), a direction read off the bar stamped at the entry minute (its close comes up to 59 s after
the buy: the wrong sign in an earlier check), a money verdict on a build that cannot be replayed, and one restart that loaded two changes credited to one of them.

THE METHOD. Periods are restart groups (``paper_changes.group_periods``): the lots between two successive live instants, credited to the GROUP of changes that
start loaded. Per period: lots, sessions, independent windows, wins, net (the lots' own recorded net, after fees), the mean a lot, the stops, the loss a stop and
the share of lots stopped. Per change, when its dial can be replayed (``replay`` in the change table): the SAME lots replayed under the previous value, the effect
printed as (new) minus (old), with both fills. A build that cannot be replayed (the entry read, R22, the close sale) gets its aim measure only and NO money verdict.
A period touched by an UNLISTED PAPER CHANGE is shown and refused. The market of each session comes from the bot's final one-minute bars handed in; TSLA at a lot's
entry is the entry record's price known at the decision, never a bar stamped at the entry minute.

Pure: no I/O, no clock, no random numbers. Offline research code, not loaded by the bot. Not locked to paper in code: it reads and prints; it places no order and
writes no setting. Hindsight on recorded rows, one regime: a description, not a finding.
"""
from __future__ import annotations

import datetime as dt
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Any

from tbot.research.evening_arms import (
    P2_DIAL_KEYS,
    P2_HARD_KEY,
    P2_OFF_OVERRIDES,
    P2_SECOND_KEY,
    STOP_KEY,
    ArmLot,
    Replay,
    replay,
    windows_of,
)
from tbot.research.paper_changes import PaperChange

__all__ = [
    "ChangeResponse",
    "MarketDay",
    "PairedEffect",
    "PeriodStats",
    "before_period",
    "direction_right",
    "direction_share",
    "market_day",
    "market_line",
    "paired_effect",
    "period_stats",
    "render_change_lines",
]

MIN_WINDOWS = 30
MIN_SESSIONS = 15
STOP_REASON = "long_term_stop"
AIM_ONLY = "aim measure only: this change cannot be replayed on recorded rows, so it gets no dollar verdict"


# ------------------------------------------------------------------------------------------------------ the period
@dataclass(frozen=True, slots=True)
class PeriodStats:
    lots: int
    sessions: int
    windows: int
    wins: int
    stops: int
    net: float
    mean: float | None
    stop_share: float | None
    loss_per_stop: float | None
    lots_per_session: float | None
    firings: Mapping[str, int]
    floor_word: str


def period_stats(lots: Sequence[ArmLot]) -> PeriodStats:
    """The numbers of one period from the lots it holds: the lots' own recorded net (after fees), never a replay."""
    n = len(lots)
    days = {x.day for x in lots}
    stops = [x for x in lots if x.reason == STOP_REASON]
    firings: dict[str, int] = {}
    for x in lots:
        key = str(x.reason or "unknown")
        firings[key] = firings.get(key, 0) + 1
    windows = len(windows_of([(x.opened_at, x.closed_at) for x in lots]))
    total = round(sum(x.net for x in lots), 2)
    floor = "measured" if windows >= MIN_WINDOWS and len(days) >= MIN_SESSIONS else "insufficient"
    return PeriodStats(
        lots=n, sessions=len(days), windows=windows, wins=sum(1 for x in lots if x.net > 0), stops=len(stops), net=total,
        mean=(total / n) if n else None, stop_share=(len(stops) / n) if n else None,
        loss_per_stop=(round(sum(x.net for x in stops) / len(stops), 2) if stops else None),
        lots_per_session=(n / len(days)) if days else None, firings=firings, floor_word=floor)


# ------------------------------------------------------------------------------------------------------ the market
@dataclass(frozen=True, slots=True)
class MarketDay:
    day: dt.date
    open_px: float | None
    close: float | None
    gap_pct: float | None
    close_to_close_pct: float | None
    open_to_close_pct: float | None
    range_pct: float | None
    up_minutes: float | None

    @property
    def open(self) -> float | None:
        """The session's open (the first final bar's open). Stored as ``open_px``; this name is the reader's."""
        return self.open_px


def _pct(a: float | None, b: float | None) -> float | None:
    return None if a is None or b is None or b == 0 else 100.0 * (a / b - 1.0)


def market_day(day: dt.date, bars: Sequence[Sequence[Any]] | None, *, previous_close: float | None) -> MarketDay:
    """The market of one session from its final one-minute bars ``(at, open, high, low, close)``. No bar is an unknown market (``None``), never a flat one."""
    if not bars:
        return MarketDay(day, None, None, None, None, None, None, None)
    ordered = sorted(bars, key=lambda b: b[0])
    open_, close = float(ordered[0][1]), float(ordered[-1][4])
    high, low = max(float(b[2]) for b in ordered), min(float(b[3]) for b in ordered)
    up = sum(1 for b in ordered if float(b[4]) > float(b[1])) / len(ordered)
    return MarketDay(day, open_, close, _pct(open_, previous_close), _pct(close, previous_close), _pct(close, open_),
                     100.0 * (high - low) / open_ if open_ else None, up)


def market_line(m: MarketDay) -> str:
    if m.open_px is None or m.close is None:
        return f"{m.day:%a %d %b}: the market is unknown (no final bar of the session was recorded)"

    def one(label: str, value: float | None) -> str:
        return f"{label} unknown" if value is None else f"{label} {value:+.2f}%"

    up = "up-minute share unknown" if m.up_minutes is None else f"{100.0 * m.up_minutes:.0f}% of minutes up"
    return (f"{m.day:%a %d %b}: open {m.open_px:.2f}, close {m.close:.2f}; {one('gap', m.gap_pct)}; {one('close to close', m.close_to_close_pct)}; "
            f"{one('open to close', m.open_to_close_pct)}; range {m.range_pct:.2f}%; {up}")


def direction_right(lot: ArmLot, *, close: float | None) -> bool | None:
    """Was the lot's direction right by the session close? Judged from the price KNOWN at the decision (the entry record's spot) against the session's
    last final bar. A call is right when the close is above that price and a put when it is below; an unknown input is ``None``."""
    entry = lot.entry_spot
    if entry is None or close is None:
        return None
    side = lot.occ_symbol[-9:-8] if len(lot.occ_symbol) >= 9 else ""
    if side == "C":
        return close > entry
    if side == "P":
        return close < entry
    return None


def direction_share(lots: Sequence[ArmLot], closes: Mapping[dt.date, float | None]) -> tuple[int, int] | None:
    """``(right, judged)`` over the lots whose direction can be judged: the entry record's spot and the session's close are both known. ``None`` when no lot
    can be judged (unknown, never zero): a lot with no record of its price at the decision is left out, never counted as wrong."""
    right = judged = 0
    for lot in lots:
        verdict = direction_right(lot, close=closes.get(lot.day))
        if verdict is None:
            continue
        judged += 1
        right += 1 if verdict else 0
    return (right, judged) if judged else None


# ------------------------------------------------------------------------------------------------------ the paired replay
@dataclass(frozen=True, slots=True)
class PairedEffect:
    replayable: bool
    total: float | None
    lots: int
    why: str
    model: str = "next"


def _old_side(lot: ArmLot, change: PaperChange) -> Replay:
    """The lot replayed with the change's dials at their PREVIOUS values, on top of the dials of its entry. A change that switches the second reading itself (a key of
    ``P2_DIAL_KEYS``) is replayed without it, as the P2 arm does. A change of the stop under a live second reading whose previous stop is not below the hard line is the
    plain stop at that value (the live reader switches the rule off when the hard line is not above the stop, with an ERROR a boot), so the override says it."""
    previous = dict(change.replay or {})
    if not any(key in previous for key in P2_DIAL_KEYS):
        values = {**dict(getattr(lot.dials, "values", None) or {}), **previous}
        hard, stop = values.get(P2_HARD_KEY), values.get(STOP_KEY)
        numbers = all(isinstance(x, int | float) and not isinstance(x, bool) for x in (hard, stop))
        if values.get(P2_SECOND_KEY) is True and not (numbers and hard > stop):                  # type: ignore[operator]
            previous = {**previous, **P2_OFF_OVERRIDES}
    return replay(lot, overrides=previous)


def paired_effect(lots: Sequence[ArmLot], change: PaperChange, model: str) -> PairedEffect:
    """The same lots replayed under the previous value of the change's dial: (new) minus (old), ONE fill model on both sides. BOTH sides run the dials that
    were live at the lot's entry (the second reading under the line, when it was live, with the engine's memory of each lot), never the plain stop. A build that
    cannot be replayed has no money effect."""
    if change.replay is None:
        return PairedEffect(False, None, 0, AIM_ONLY, model)
    total, n, left = 0.0, 0, 0
    for lot in lots:
        new, old = replay(lot), _old_side(lot, change)
        a, b = new.dollars(lot, model), old.dollars(lot, model)
        if not (new.complete and old.complete) or a is None or b is None:
            left += 1
            continue
        total += a - b
        n += 1
    note = f"{left} lot(s) left out (a path that cannot be walked on both sides)" if left else "every lot has a complete path on both sides"
    return PairedEffect(True, round(total, 2), n, note, model)


def before_period(lots_by_period: Sequence[Sequence[ArmLot]], index: int) -> tuple[Sequence[ArmLot], int | None]:
    """The lots of the nearest EARLIER period that holds any, and its index: the period next door is often empty (a holiday, a weekend, an hour between two
    restarts). With no earlier period that has a lot there is nothing to compare with: ``((), None)``."""
    for j in range(index - 1, -1, -1):
        if lots_by_period[j]:
            return lots_by_period[j], j
    return (), None


# ------------------------------------------------------------------------------------------------------ text
@dataclass(frozen=True, slots=True)
class ChangeResponse:
    change: PaperChange
    before: PeriodStats
    after: PeriodStats
    paired: PairedEffect | None
    market_after: Sequence[MarketDay]
    unlisted: bool
    direction: tuple[int, int] | None = None
    before_label: str | None = None
    """Which earlier period ``before`` is, when it is not the one next door (the ids of its changes); ``None`` for the period next door."""


def _money(value: float | None) -> str:
    return "n/a" if value is None else f"{'-' if value < 0 else '+'}${abs(value):,.2f}"


def _stats_text(label: str, s: PeriodStats) -> str:
    if s.lots == 0:
        return f"{label}: no lot"
    stop = "no stop" if s.stops == 0 else f"{s.stops} stop(s), {_money(s.loss_per_stop)} a stop"
    share = "n/a" if s.stop_share is None else f"{100.0 * s.stop_share:.0f}%"
    return (f"{label}: {s.lots} lot(s) over {s.sessions} session(s), {s.windows} independent window(s), {s.wins} win(s), net {_money(s.net)} after fees, "
            f"mean {_money(s.mean)} a lot, {stop}, {share} of lots stopped ({s.floor_word})")


def render_change_lines(resp: ChangeResponse) -> list[str]:
    """One block for one change. An unlisted change refuses the period; a build that cannot be replayed prints its aim measure only."""
    change = resp.change
    ids = change.id.split("+")
    head = f"- {change.id}: {change.summary}. Aim: {change.aim or 'not stated'}; measured by {change.measure}."
    out = [head]
    if len(ids) > 1:
        out.append(f"  - one start loaded these changes ({', '.join(ids)}): the period is credited to the group, never to one of them.")
    if resp.unlisted:
        out.append("  - UNLISTED PAPER CHANGE touches this period: the figures are shown and refused, and nothing is credited to this change.")
        out.append("  - " + _stats_text("After", resp.after))
        return out
    if resp.before.lots == 0:
        out.append("  - Before: insufficient (no earlier period holds a lot, so there is nothing to compare with).")
    else:
        label = "Before" if not resp.before_label else f"Before (the nearest earlier period with a lot, {resp.before_label})"
        out.append("  - " + _stats_text(label, resp.before))
    out.append("  - " + _stats_text("After", resp.after))
    if resp.after.lots == 0:
        out.append("  - no lot was opened while this change was the newest loaded (an hour, a weekend or a holiday between two restarts): nothing to compare, and "
                   "nothing is credited to it; the next period holds the lots that ran under it.")
        return out
    if resp.paired is None or not resp.paired.replayable:
        out.append(f"  - {AIM_ONLY}.")
    else:
        pe = resp.paired
        out.append(f"  - The same {pe.lots} lot(s) replayed under the previous value ({pe.model} fill): {_money(pe.total)}, (new) minus (old). {pe.why}.")
    if resp.direction is not None:
        right, judged = resp.direction
        out.append(f"  - Direction by the close: {right} of {judged} lot(s) right (a call right when the close is above the price known at the decision, a put when "
                   "below; a lot with no recorded price at the decision is left out).")
    for day in resp.market_after:
        out.append("  - " + market_line(day))
    out.append("  - Hindsight on recorded rows, one regime: a description, not a finding.")
    return out
