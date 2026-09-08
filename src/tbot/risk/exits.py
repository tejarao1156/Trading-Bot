"""When to get out. There was no answer to this, and that is fatal.

The engine opened positions and never closed them. ``Side.SELL`` appears
nowhere in the live path — no take-profit, no stop, no time limit, nothing. A
position was bought and held to expiry, and since every affordable contract
under the $150 cap is out of the money, expiry means zero.

That is not a strategy with a missing feature. It is a guaranteed total loss on
every trade, and it is made faster by the second measurement:

**Theta burn on the affordable universe, TSLA at $353 on 2026-09-04**

| Days to expiry | Contracts | Median theta per day | Days to lose half the premium |
|---|---|---|---|
| 0 | 3 | **94%** | 0.5 |
| 1-7 | 14 | 27% | 1.8 |
| 8-14 | 5 | 15% | 3.3 |
| 15-30 | 1 | 9% | 5.3 |

Not one affordable contract decays slower than 9% a day. Half the premium is
gone to time alone within 0.5 to 5.3 days, with no adverse price move at all.

The same measurement says what *does* work. Over a **one-hour** hold, decay plus
friction costs $5 to $19 on these contracts, which needs only a $0.45 to $0.72
move in TSLA — between 0.04 and 0.23 of a one-hour sigma, against a one-sigma
hourly move of $3.49. Short holds are viable; multi-day holds on this universe
are not.

So the exit rules below are built around time first and price second, which is
the opposite of the usual ordering and follows directly from the numbers.
"""

from __future__ import annotations

import datetime as dt
from dataclasses import dataclass
from enum import StrEnum

from tbot.market_calendar import ET, session_for

__all__ = ["ExitDecision", "ExitReason", "ExitRules", "should_exit"]

SESSION_HOURS = 6.5


class ExitReason(StrEnum):
    TARGET = "target"                 # the profit target was reached
    STOP = "stop"                     # the loss limit was reached
    THETA = "theta"                   # decay is outrunning the remaining upside
    TIME = "time"                     # the holding window expired
    SESSION_END = "session_end"       # never hold this universe overnight
    EXPIRY = "expiry"                 # never let a contract expire in the book
    UNPRICEABLE = "unpriceable"       # no mark: exit rather than fly blind
    HOLD = "hold"


@dataclass(frozen=True, slots=True)
class ExitRules:
    """Thresholds, every one of them derived from a measurement above."""

    target_fraction: float = 0.50
    """Take profit at +50% of premium.

    Paired deliberately with the stop below. With a 50% stop and a 50% target
    the break-even win rate is 50%, a fair coin. The previous arrangement —
    target of ten times friction against a stop of half the premium — produced a
    measured break-even of **64% to 87%**, median 76%, because the $150 cap
    forces contracts whose friction is only $1-$5 while their premium is $70-150.
    A rule calibrated for $15-46 friction was being applied to a population
    where it inverts the risk and reward.
    """

    stop_fraction: float = 0.50
    """Cut at -50% of premium."""

    max_hold_hours: float = 2.0
    """Hard time limit, in trading hours.

    Measured: a one-hour hold costs $5-$19 in decay and friction against a
    one-sigma hourly move of $3.49, so the trade has a real chance. By the
    second day, decay alone has taken half the premium on most of this universe.
    """

    theta_budget: float = 0.35
    """Abandon once cumulative decay has eaten this share of the premium.

    A position that has lost a third of its value to time has to make that back
    before it makes anything, and on a decaying asset the odds only worsen.
    """

    close_before_end_min: float = 20.0
    """Flatten this many minutes before the close.

    Nothing in this universe is held overnight. A 0DTE contract expires
    worthless and a short-dated one gaps.
    """

    min_dte_to_hold: int = 1
    """Never hold a contract into its expiry day beyond the session cutoff."""


@dataclass(frozen=True, slots=True)
class ExitDecision:
    reason: ExitReason
    detail: str
    urgency: str = "normal"           # "normal" | "immediate"

    @property
    def should_close(self) -> bool:
        return self.reason is not ExitReason.HOLD

    def describe(self) -> str:
        return f"{self.reason}: {self.detail}"


def _hours_until_close(now: dt.datetime) -> float | None:
    local = now.astimezone(ET)
    session = session_for(local.date())
    if session is None:
        return None
    return (session.close - local).total_seconds() / 3600.0


def should_exit(
    *,
    now: dt.datetime,
    entry_price: float,
    mark: float | None,
    opened_at: dt.datetime,
    expiry: dt.date,
    theta: float | None = None,
    rules: ExitRules | None = None,
) -> ExitDecision:
    """Decide whether to close one position.

    Checked in order of severity: the reasons that lose the whole position come
    before the ones that lose part of it.
    """
    r = rules or ExitRules()

    # 1. No mark. Exiting blind is bad; holding blind is worse, because the
    #    position cannot be risk-managed and the ladder freezes on it.
    if mark is None or entry_price <= 0:
        return ExitDecision(ExitReason.UNPRICEABLE, "no mark available",
                            urgency="immediate")

    # 2. Expiry. A contract must never be allowed to expire in the book.
    days_left = (expiry - now.astimezone(ET).date()).days
    to_close = _hours_until_close(now)
    if days_left < 0:
        return ExitDecision(ExitReason.EXPIRY, "already expired", urgency="immediate")
    if days_left == 0 and to_close is not None and to_close * 60 <= r.close_before_end_min:
        return ExitDecision(ExitReason.EXPIRY,
                            f"expires today, {to_close * 60:.0f} min to close",
                            urgency="immediate")

    # 3. Session end. Nothing in this universe is carried overnight.
    if to_close is not None and to_close * 60 <= r.close_before_end_min:
        return ExitDecision(ExitReason.SESSION_END,
                            f"{to_close * 60:.0f} min to close", urgency="immediate")

    # 4. Price limits.
    change = (mark - entry_price) / entry_price
    if change >= r.target_fraction:
        return ExitDecision(ExitReason.TARGET, f"{change:+.0%} against a "
                                               f"{r.target_fraction:+.0%} target")
    if change <= -r.stop_fraction:
        return ExitDecision(ExitReason.STOP, f"{change:+.0%} against a "
                                             f"-{r.stop_fraction:.0%} stop")

    # 5. Decay. The reason this module leads with time rather than price.
    held_h = (now - opened_at).total_seconds() / 3600.0
    if theta:
        spent = abs(theta) * (held_h / SESSION_HOURS) / entry_price
        if spent >= r.theta_budget:
            return ExitDecision(
                ExitReason.THETA,
                f"decay has taken {spent:.0%} of the premium in {held_h:.1f}h")

    # 6. The hard clock.
    if held_h >= r.max_hold_hours:
        return ExitDecision(ExitReason.TIME,
                            f"held {held_h:.1f}h against a {r.max_hold_hours:.1f}h limit")

    return ExitDecision(ExitReason.HOLD,
                        f"{change:+.0%}, held {held_h:.1f}h")
