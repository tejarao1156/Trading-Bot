"""The G1 ``floor_ride`` exit of a ``long_term`` lot, as a pure function (L3-3, 21 Nov 2026).

The intelligent-sell brief (``docs/audit/research/intelligent-sell-2026-11-18.md``, section 5.1) names the rule.
Per lot the **peak** is the highest FRESH PRINTED bid since the fill. Each observation:

* **Floor.** Once the peak has been +12% of the price paid, a bid at +8% or less sells (``long_term_floor``).
* **Ride.** At +15% (the take-profit) the fixed target does not sell: the ride arms. Once the peak has been +15%
  a ridden lot sells (``long_term_ride``) when the bid falls to +10% or less, or when the newest closed
  5-minute bar of the stock breaks the three bars before it (below the lowest low for a call; above the highest
  high for a put).
* Everything else stays the live ``long_term`` exit's: the stop, the event flatten, the max hold and the 15:40
  same-day sale, which is last and must-fill. The ride never passes 15:40 (the caller checks the flatten).

**Unknown falls back to the fixed +15% target.** With no peak (a lot carried from an earlier night, or no fresh
printed bid since the fill) :func:`decide` returns ``None`` and the base target stands. A lot above the target is
therefore never in the gap "no target and no ride". The 5-minute turn is unknown (and the rung uses the +10% price
line alone) when the newest closed bar is older than three bars, ended before the fill, or has fewer than three
bars before it. No feature reads a forming bar: a bar that has not ended by ``now`` is not a closed bar.

**A trigger is not a fill.** "+8% or less" sells on a bid at that level or below; the replay books the real fill
bid on the next observation, which a fast fall can put below the trigger, even below the price paid.

This module reads nothing, writes nothing and places no order: values in, a verdict out. It replays a rule; it is
not the live exit. Not claimed: any edge. G1 was built after reading the brief's tables (post hoc, in-sample).
"""
from __future__ import annotations

import datetime as dt
import math
from collections.abc import Sequence
from dataclasses import dataclass

from tbot.data.bars import Bar

__all__ = ["PROFILES", "TARGET_FRACTION", "FloorRideProfile", "Verdict", "decide", "next_peak"]

TARGET_FRACTION = 0.15
"""The take-profit G1 rides past: the ride arms at +15%. A frozen take-profit of any other value makes the profile's
numbers another rule, and the interpreter refuses it (``interpret.plan_for``)."""

_EPS = 1e-9
"""A tolerance on a gain read from two floats: 10.8 / 10 - 1 is 0.08000000000000007, and "+8% or less" must hold."""
_BAR_MINUTES = 5


@dataclass(frozen=True)
class FloorRideProfile:
    """One named set of numbers. A second set is a new profile: a code change, a test and a new trial."""

    name: str
    floor_arm: float
    """The peak gain that arms the floor."""
    floor: float
    """A bid at or below this gain sells once the floor is armed."""
    ride_arm: float
    """The peak gain that arms the ride (the take-profit)."""
    ride_floor: float
    """A ridden lot sells at or below this gain."""
    turn_bars: int
    """Closed 5-minute bars before the newest that the newest must break."""

    @property
    def max_bar_age_minutes(self) -> int:
        return self.turn_bars * _BAR_MINUTES


PROFILES: dict[str, FloorRideProfile] = {
    "g1": FloorRideProfile("g1", floor_arm=0.12, floor=0.08, ride_arm=0.15, ride_floor=0.10, turn_bars=3),
}


@dataclass(frozen=True)
class Verdict:
    """What the rung says. ``action`` is ``"sell"`` (``reason`` is ``long_term_floor`` or ``long_term_ride``) or
    ``"hold"`` (the base's target is withheld because the ride is armed)."""

    action: str
    reason: str | None
    detail: str


def _finite(value: object) -> bool:
    return isinstance(value, int | float) and not isinstance(value, bool) and math.isfinite(value)


def next_peak(peak: float | None, bid: float | None) -> float | None:
    """The peak after one observation. ``bid`` must be the FRESH PRINTED bid (``fresh_printed_bid``): the
    caller passes ``None`` for a stale, modelled or unprinted price, and a non-finite or non-positive bid is
    ignored here too. The peak never falls."""
    if not _finite(bid) or bid <= 0.0:
        return peak
    return float(bid) if peak is None or not _finite(peak) else max(float(peak), float(bid))


def _require_aware(*stamps: dt.datetime) -> None:
    for stamp in stamps:
        if stamp.tzinfo is None or stamp.utcoffset() is None:
            raise ValueError("a timestamp must be timezone-aware")


def _turned(profile: FloorRideProfile, bars5: Sequence[Bar], opened_at: dt.datetime, now: dt.datetime,
            right: str) -> bool:
    """Whether the newest CLOSED 5-minute bar broke the ``turn_bars`` bars before it. Unknown is False."""
    span = dt.timedelta(minutes=_BAR_MINUTES)
    closed = sorted((b for b in bars5 if b.ts + span <= now), key=lambda b: b.ts)
    if len(closed) < profile.turn_bars + 1:
        return False
    newest, before = closed[-1], closed[-1 - profile.turn_bars:-1]
    if newest.ts + span <= opened_at:                           # ended before the fill
        return False
    if now - (newest.ts + span) > dt.timedelta(minutes=profile.max_bar_age_minutes):
        return False                                            # older than three bars: unknown
    if right == "C":
        return newest.close < min(b.low for b in before) - _EPS
    if right == "P":
        return newest.close > max(b.high for b in before) + _EPS
    return False


def decide(profile: FloorRideProfile, *, entry_price: float, bid: float | None, peak: float | None,
           target_hit: bool, bars5: Sequence[Bar], opened_at: dt.datetime, now: dt.datetime,
           right: str) -> Verdict | None:
    """The rung's verdict for one lot at one observation, or ``None`` for "no opinion: the base's decision
    stands". ``bid`` is the fresh printed bid, ``peak`` the highest of them since the fill INCLUDING this one
    (``None`` when unknown), ``target_hit`` whether the base's decision is its +15% target."""
    _require_aware(opened_at, now)
    if not _finite(entry_price) or entry_price <= 0.0 or not _finite(bid) or bid <= 0.0:
        return None
    if peak is None or not _finite(peak) or peak <= 0.0:
        return None                                             # unknown peak: the fixed target stands
    gain = bid / entry_price - 1.0
    peak_gain = max(peak, bid) / entry_price - 1.0
    if peak_gain + _EPS >= profile.floor_arm and gain <= profile.floor + _EPS:
        return Verdict("sell", "long_term_floor",
                       f"the peak was {peak_gain:+.1%} and the bid fell to {gain:+.1%}, at or under the "
                       f"{profile.floor:+.0%} floor")
    if peak_gain + _EPS >= profile.ride_arm:
        if gain <= profile.ride_floor + _EPS:
            return Verdict("sell", "long_term_ride",
                           f"the ride was armed (peak {peak_gain:+.1%}) and the bid fell to {gain:+.1%}, at or "
                           f"under {profile.ride_floor:+.0%}")
        if _turned(profile, bars5, opened_at, now, right):
            return Verdict("sell", "long_term_ride",
                           f"the ride was armed (peak {peak_gain:+.1%}) and the newest closed 5-minute bar "
                           f"broke the {profile.turn_bars} bars before it: a turn")
        if target_hit:
            return Verdict("hold", None,
                           f"the fixed target is withheld: the ride is armed (peak {peak_gain:+.1%}, bid "
                           f"{gain:+.1%}); it sells at {profile.ride_floor:+.0%} or on a 5-minute turn")
    return None
