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

Every hold in this module is measured in **trading** hours, summed from the
exchange calendar. Wall-clock time was used for both the decay charge and the
hard clock, and the two agree only while a position opens and closes inside one
session, which today's session-end flatten happens to guarantee. The first hold
that spans a night would have been charged 24/6.5 = 3.7 sessions of decay for
one night, and a Friday-to-Monday hold 10.5 for a weekend.

**Hardening the exit against a wrong mark.** The book this bot prices from is
exactly 900 seconds old, measured four ways, and on 2026-09-10 the correction in
``compute/freshmark`` is *refused* for the whole session -- the running service
reports ``correction_available: false``, because Cboe's underlying print is as
delayed as its own book. Both of the incidents this repository has had were
exit-path failures on that stale book: on 2026-09-09 a stop fired at a true
-33%, and on 2026-09-10 a position sat six minutes at a true +32% while the bot
showed -2.4%. Three defences were measured against 139,000 replayed positions
(139 contracts from the live 2026-09-10 book, carried along the running bot's
own recorded spot path for 2026-09-08, 09 and 10, with marks lagged the measured
900s). One was adopted and two were rejected, and the rejections are recorded
here because a defence that was considered and measured is worth more than one
that was never thought of:

*Adopted -- the stop is measured on a price the position can be sold at.* See
:func:`sellable_mark` and ``ExitRules.stop_fraction``.

*Rejected -- requiring a breach to persist across N cycles.* Every N in 2..4
lost money: -$6,598 at N=2, -$4,243 at N=3, -$10,390 at N=4 over the 139,000
positions, against N=1. At N=2 it prevented 165 stops, only 55 of which the true
path never justified, and even those 55 came back a median **$3.49 worse**,
because a delayed mark is *lagged, not noisy*: a breach that appears in it
happened fifteen minutes ago and has usually continued. Persistence is a defence
against flicker, and the failure here is not flicker. The stops it did not
prevent it merely delayed, at a median cost of $0.25 (N=2) to $2.29 (N=4) each.
The book itself was checked rather than assumed, because the answer would have
been different if it refreshed only every fifteen minutes -- a rule that asks
the same frozen book the same question four times learns nothing from the
repetition. It does not: thirteen consecutive live polls 62 seconds apart on
2026-09-10 regenerated the vendor file on 12 of 12 cycles, and the mid moved on
**28.8% to 98.6% of cycles** for the 139 contracts that pass every risk filter
(42.9% to 100% inside the 0.30-0.65 delta band), against 5.7% to 35.6% across
the whole 4,858-quote book. A held contract's mark really can un-breach between
two cycles. Persistence is not structurally impossible here; it is measurably
unprofitable, which is the stronger reason to leave it out.

*Rejected -- refusing to act on a mark that fails a freshness check.* Every mark
here fails one: the book is 900s old on its best day. Priced over the same
139,000 positions, holding instead of stopping costs **-$54,470**, which is
$10.55 for every one of the 5,161 positions that would have stopped, and the
tail gets worse rather than better -- p01 from -$202 to -$210 and the worst
single position from -$481 to -$504. The asymmetry is real but it points the
other way: the stop *is* the bound. Refusing to stop does not make the loss
bounded-and-known, it removes the only thing bounding it. What freshness may do
here is add an exit -- ``UNPRICEABLE`` already does exactly that -- and never
take one away.
"""

from __future__ import annotations

import datetime as dt
import logging
import math
from collections.abc import Mapping
from dataclasses import dataclass, field, fields, replace
from enum import StrEnum
from typing import Any

from tbot.compute.timeto import market_date
from tbot.config import ENTRY_DECAY_RANGES, load_config
from tbot.market_calendar import ET, session_for

log = logging.getLogger(__name__)

__all__ = [
    "COOLOFF_AFTER_PROFIT",
    "COOLOFF_NEEDS_A_GAIN",
    "ENTRY_DECAY_HORIZON_HOURS",
    "EXIT_CONCESSION_CAP",
    "EXIT_CONCESSION_FLOOR_FRACTION",
    "EXIT_CONCESSION_PER_UNFILLED",
    "GAIN_REASONS",
    "LONG_TERM_SESSION_END",
    "LONG_TERM_SESSION_END_STALE",
    "MIN_TICK",
    "MUST_FILL_REASONS",
    "THETA_BUDGET_DEFAULT",
    "ExitDecision",
    "ExitReason",
    "ExitRules",
    "GivebackReading",
    "MacdRsiExitVerdict",
    "SpotTrail",
    "TrendVerdict",
    "daily_decay_fraction",
    "desired_stop",
    "donchian_trend_verdict",
    "entry_decay_ceiling",
    "entry_decay_horizon_hours",
    "exit_concession_ticks",
    "exit_limit",
    "exit_retry_limit",
    "fresh_printed_bid",
    "giveback_look_text",
    "profit_target_rules",
    "quick_profit_bid",
    "quick_profit_target",
    "sellable_mark",
    "should_exit",
    "too_late_to_open",
    "trading_hours_between",
    "trail_distance",
    "trend_favours",
    "trend_look_text",
    "update_high_water_mark",
]

MIN_TICK = 0.01
"""The smallest price an option order can carry.

Used as the exit limit of last resort, where a bid is absent or unreadable. It
is not a valuation -- see ``exit_limit``.
"""

SESSION_HOURS = 6.5
"""The nominal regular session, 09:30 to 16:00 Eastern.

Theta is quoted per calendar day, so this is only the divisor that turns hours
held into a fraction of a day's decay. It is deliberately not the length of the
session in progress: a 13:00 early close shortens the hold without slowing the
decay, and the shorter hold is already counted by ``trading_hours_between``.
"""

_WALK_LIMIT_DAYS = 400
"""How far back ``trading_hours_between`` will walk the calendar.

A reconcile that hands back a garbage ``opened_at`` must not make the exit stage
iterate over years of sessions inside a 60-second cycle budget. 400 calendar
days is about 275 sessions, roughly 1,790 trading hours, and every caller here
compares the result against a threshold of two.
"""


def _default_trend_exit_fee(trade_date: dt.date) -> float:
    """The conservative default for the fee-netted TREND profit check, resolved
    lazily and never at import or at :class:`ExitRules` construction time.

    A single sell leg's regulatory, commission and venue charge from
    ``tbot.broker.fees`` -- the schedule in force on ``trade_date``, at zero
    premium notional so the (negligible) SEC term cannot make this look
    larger than it is. **Deliberately not the CLAUDE.md section 4 $15-46
    bid-ask *round-trip* figure**: the profit check this feeds already
    prices the sale at ``sellable`` (the bid), so that spread cost is
    already inside ``fire_price - entry_price``, and subtracting a second,
    spread-derived number there would charge it twice. See
    ``test_the_trend_profit_check_counted_the_spread_twice`` and
    :attr:`ExitRules.trend_exit_fees_assumed`.

    ``trade_date`` is the caller's, from :func:`tbot.compute.timeto.market_date`
    applied to the cycle's own ``now`` -- **never** ``dt.date.today()``
    (CLAUDE.md section 1: the market's date is Eastern, never a guess from the
    host clock). A schedule keyed on the wrong date is a schedule keyed on the
    wrong day's rates for a few hours around every midnight and every session
    boundary. See ``test_the_trend_fee_used_the_host_date_not_the_market_date``.

    **Called only from inside the TREND branch of :func:`should_exit`, only
    when a mode of ``"act"`` actually needs a number** -- never from a
    dataclass default. ``fees.py``'s ``commission_per_contract()`` latches the
    configured commission into a module-level cache on its *first* call and
    never re-reads it; :class:`ExitRules` used to call this (via
    ``field(default_factory=...)``) the moment any ``ExitRules()`` was
    constructed, and ``tbot.compute.watchlist``'s ``Watch`` dataclass has
    ``ExitRules()`` sitting as one of its own field defaults
    (``horizon_hours: float = ExitRules().max_hold_hours``) -- evaluated the
    moment the ``class Watch:`` body executes, which is the moment that
    module is imported, which happens transitively from ``import tbot.app``,
    **before** ``app.build()`` calls ``load_dotenv()``.
    The commission therefore latched at whatever ``os.environ`` held pre-dotenv
    (typically the config default of 0.0) and stayed there for the life of the
    process, however the account's real commission was configured. Imported
    lazily inside this function, matching this module's existing pattern for
    ``tbot.compute.repricer`` in :func:`desired_stop`: ``tbot.broker.fees`` is
    not a dependency the rest of this module needs, only this one fallback
    constant, resolved only when it is about to be spent. See
    ``test_importing_the_exit_rules_latched_the_commission_before_dotenv``.

    Can raise -- a NaN or negative configured commission is refused by
    ``fees.py`` rather than silently priced. The caller (``should_exit``)
    catches this and withholds TREND rather than let an unresolvable fee
    become a free one: unknown is not zero. See
    ``test_a_nan_commission_stopped_the_bot_from_importing``.
    """
    from tbot.broker.fees import schedule_for
    sched = schedule_for(trade_date)
    return sched.sell_fees(1, 0.0)


class ExitReason(StrEnum):
    TARGET = "target"                 # the profit target was reached
    QUICK_PROFIT = "quick_profit"     # a long lot is up the operator's small take-profit
    GIVEBACK = "giveback"             # a gain of the gate's size was given back from its peak
    MACD_RSI = "macd_rsi_exit"        # the MACD/RSI strategy's own lot, IN PROFIT, read as topping
    STOP = "stop"                     # the loss limit was reached
    TRAIL = "trail"                   # the volatility-scaled trailing stop was reached
    TREND = "trend"                   # a profitable position's trend turned adverse
    LOSER_CUT = "loser_cut"           # a long lot under its price paid that never got into profit
    OPERATOR_MANUAL = "operator_manual"  # the operator asked for this exact lot to close, now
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

    Paired deliberately with the stop below. This used to claim that a 50% stop
    against a 50% target puts the break-even win rate at 50%. It does not, and
    the omission was the round trip: a win pays ``0.5P - c`` and a loss costs
    ``0.5P + c`` for premium P and friction c, so the break-even is
    ``0.5 + c/P`` and reaches 0.5 only where the spread and the fees are zero.
    ``stop / (stop + target)`` is an identity that returns 0.50 for any
    symmetric pair, which is why it looked like a measurement.

    Measured on the 2026-09-03 Cboe capture over the ten contracts that pass
    every risk filter under the $150 cap: one full spread of $1.08-$5.08 plus
    $0.08 of round-trip fees against premiums of $79.50-$148.00 gives a
    break-even of **51.4% to 54.9%, median 52.9%**. Costs deciding the trade is
    this module's premise, so the one number that describes the geometry cannot
    be the one that leaves them out.

    The geometry is still the right one. The previous arrangement — target of
    ten times friction against a stop of half the premium — measured **64% to
    87%**, median 76%, because the $150 cap forces contracts whose friction is
    only $1-$5 while their premium is $70-150. A rule calibrated for $15-46
    friction was being applied to a population where it inverts risk and reward.

    0.50 is also exactly where the cost gate binds: R6 wants a target of ten
    times friction and friction is one full spread, so ``0.5P >= 10 * s * 100``
    is the same inequality as ``s/mid <= 0.05``, which is ``max_spread_fraction``.
    Every contract inside the spread cap clears R6 -- P is the buy limit, the
    ask rounded up, so never below the mid -- and none has much headroom, so
    lowering this field rejects the widest permitted contracts, with R6's
    refusal naming this rung.

    That sentence was false until 2026-09-23. R6 read only
    ``OrderIntent.profit_target``, which every live producer writes as
    ``friction * target_friction_multiple``, so it compared a number with
    itself and never read this field at all; a lower target here would have
    left R6 passing everything. R6 now takes the lesser of the stated target
    and this fraction of the limit (``rules._LADDER_TARGET_FRACTION``, read from
    this declaration), and ``test_r6_reads_the_exit_ladders_own_target_fraction``
    holds the claim to it.
    """

    stop_fraction: float = 0.50
    """Cut at -50% of premium, measured on a price the position can be sold at.

    The threshold is unchanged; what changed is what it is measured against. A
    stop is a sell, so the money that comes back is the bid, and a stop
    measured on the mid is realised half a spread below the number the rule
    quotes. Measured on the live 2026-09-10 Cboe book over the 139 contracts
    that pass every risk filter under the $800 cap: the half spread is a median
    0.88% of entry (p90 1.39%), so the mid rule cut at a realised -50.9% and
    the p90 contract at -51.4%. See :func:`sellable_mark`.

    Deliberately *not* re-tuned to compensate. Over 139,000 replayed positions
    the switch moved 231 decisions of 139,000 (0.166%), every one of them
    towards stopping rather than away from it, and cost **$0.02 a position** --
    +$2,947 in total, which on this sample is a wash. It is adopted because the
    rule now means what it says, not because it earns anything.

    **A dial since 13 Oct 2026 (STACK-1 / DYN-LITE).** The value reaches the engine from
    ``config["stop_fraction"]`` -- default 0.50, the value it has always had, bounded 0.10 to
    0.50 for a settings row and for a ``TBOT_STOP_FRACTION`` line alike -- in ``app.build``'s one
    ``ExitRules(...)`` construction, and every reader (the trail's base stop, the standing
    sell's price, the Positions page) takes it from this object so none can disagree. What it
    is measured on is unchanged: the SELLABLE bid, firing on any quote.

    The operator asked for minus 20 or 25 percent. The replay
    (``docs/audit/research/wk-dynamic-exit-replay-2026-10-13.md``, section 4.8) found no robust
    stop level without an early cut: with no target, no clock and no cut a 20% stop was worth
    -$171 / -$104 against no stop at all (sets A and B; the whipsawed lots cost $244 / $183),
    and with the cut it was never worse (+$6 / +$6 / +$26 at 20%, sets A / A20 / B; in-sample,
    below the floor of 30 windows, so a description). Tighten it together with
    ``loser_cut_enabled``, not before; the boot says so when it is not.
    """

    max_hold_hours: float = 2.0
    """Hard time limit, in trading hours.

    Measured: a one-hour hold costs $5-$19 in decay and friction against a
    one-sigma hourly move of $3.49, so the trade has a real chance. By the
    second day, decay alone has taken half the premium on most of this universe.
    """

    max_hold_hours_ceiling: float = 4.0
    """The hold can never pass this, however good the trend looks.

    The operator's instruction was to stop selling on a stopwatch: "intelligently
    decide instead of having 2hrs hard limit look at trend and market to see when
    it can sell." Past ``max_hold_hours`` a position is held only on a cycle
    whose measured trend still favours it, re-earned every cycle, and never at
    or past this. The moment the trend stops favouring the position -- or cannot
    be read -- the ordinary TIME exit fires on that pass. Set it to
    ``max_hold_hours`` or below to switch the extension off.

    **There used to be a step, and it was never a control.** A field
    ``hold_extension_hours = 0.5`` fed an allowance of
    ``M + e*(1 + floor((h - M)/e))``, which is greater than ``h`` for every
    ``h >= M`` because ``floor(x) > x - 1``. So "held < allowance" reduced to
    "held < this ceiling", the field changed nothing but the printed detail --
    a call held 2.01h was told "extended to 2.5h" while the only bound ever
    applied was this one -- and the test named for step-wise granting asserted
    two holds both formulas give. A step cannot bind while the hold is re-earned
    every cycle: it could only refuse a hold the trend grants. So the field is
    gone and the detail names this bound. See
    ``test_the_hold_detail_does_not_promise_a_step_that_never_binds``.

    Without a ceiling a position that keeps ticking the right way is never sold,
    which is not a strategy but the absence of one.

    Four trading hours, not six, because a cap that never binds is not a limit.
    At six the `SESSION_END` flatten arrived first for all but the earliest
    entries -- a position has to open before 09:40 to reach six trading hours
    before 15:40. This was written when the bot's first entry was 09:46, so no
    entry could; the opening drive may now enter from 09:31 (the key
    `opening_drive_first_entry_min`, 1.0 minute by default), which makes six
    reachable only for entries in the first nine minutes and leaves the ceiling
    almost never the rule that fires. Four is reachable by every entry before
    11:40: a 09:31 entry meets it at 13:31, inside the session, with the
    flatten still behind it as the backstop.

    It is the outermost of three, and the loosest: the decay budget
    (`theta_budget`, 20% of premium) and the stop both bind earlier on any
    position actually going wrong. This one only catches the position that is
    neither winning enough to hit the target nor losing enough to be stopped.
    """

    trend_min_move: float = 0.002
    """How far the underlying must have moved *the position's way* to earn more time.

    0.2%. Below this a reading is noise, and extending a hold on noise is how a
    time limit becomes decorative. Deliberately larger than a tick and smaller
    than `opening_drive_move_threshold` (0.3% when this was written; 0.15% on paper since
    13 Oct 2026, so the two are now independent and nothing compares them), which is a
    signal to open on -- a weaker condition is right for continuing to hold something
    already owned than for taking a new position.
    """

    theta_budget: float = 0.20
    """Abandon once cumulative decay has eaten this share of the premium.

    A position that has lost a fifth of its value to time has to make that back
    before it makes anything, and on a decaying asset the odds only worsen.

    The number is 0.20 rather than the 0.35 it started at because 0.35 could not
    be reached, and the arithmetic says so in one line. Decay is charged as
    ``|theta| / entry_price`` per day scaled by the share of a session held, and
    the hold is capped at ``max_hold_hours`` of 2.0 against a 6.5-hour session,
    so the most any position can ever spend is ``2.0 / 6.5 = 30.77%`` of one
    day's decay. Clearing 0.35 therefore required a rate of
    ``0.35 * 6.5 / 2.0 = 113.75%`` a day. The fastest bucket this repository has
    measured is the 0DTE median at 94%, which spends at most
    ``0.94 * 0.3077 = 28.9%``. THETA had never fired and could not.

    Checked against the captured Cboe chain rather than against those figures
    alone, because they disagree: the 2026-09-03 capture holds 918 affordable
    contracts publishing a theta, its fastest is 118.8% a day rather than 94%,
    and exactly one of the 918 could have cleared 0.35 — in the final seconds of
    the window, where TIME was about to close it anyway. "Unreachable" is
    therefore one contract in 918, which is the same thing in practice. At 0.20
    it is 64 of the 918.

    0.20 needs ``0.20 * 6.5 / 2.0 = 65%`` a day. The 0DTE bucket at 94% clears
    it and reaches the budget after ``0.20 * 6.5 / 0.94 = 1.38`` trading hours,
    37 minutes inside the hard clock, so the guard does real work rather than
    being pre-empted by TIME. The 1-7 day bucket at a 27% median spends at most
    ``0.27 * 0.3077 = 8.3%`` over a full window and is left to the clock and the
    price limits, which is the intent: this guard exists to cut short the
    contracts that decay faster than the window was sized for, not to become a
    second time limit for the whole book.
    """

    assumed_daily_decay: float = 1.188
    """Decay charged per day when the source publishes no theta at all.

    Unknown is never zero, and it was: the guard read ``if theta:``, which
    cannot tell an absent theta from a published zero, so a missing field turned
    the decay guard off in silence. The engine passes
    ``quote.theta if quote else None``, so this is not hypothetical — every
    position whose contract has dropped out of the cycle's snapshot arrives
    here with no theta, and a contract that has dropped out of the chain is the
    one most in need of managing.

    Measured on the 2026-09-03 Cboe capture, over the 918 affordable contracts
    that publish a theta: median 11.3% of premium a day, p90 52.1%, p99 103.8%,
    worst 118.8%, slowest 0.18%. "No decay at all" is not in that distribution.
    (Percentiles by nearest rank, which is what the guarding test computes.)

    The worst case rather than the p90 this repository usually reaches for,
    because an assumption standing in for a measurement must not be able to
    under-charge: at the p90 a position spends ``0.521 * 2.0 / 6.5 = 16.0%``
    over a full window and never reaches the 20% budget, which is the guard
    being off again by a politer route. At 118.8% the budget is reached after
    ``0.20 * 6.5 / 1.188 = 1.09`` trading hours, so a position whose decay
    cannot be measured is held on a shorter leash than one whose decay can. It
    is a bound, not an estimate: it can only ever shorten a hold, never extend
    one past the clock.

    The charge says it is assumed, in the exit detail, so an operator reading
    the log can tell a measured THETA exit from one that stood in for a gap.
    """

    close_before_end_min: float = 20.0
    """Flatten this many minutes before the close.

    Nothing in this universe is held overnight. A 0DTE contract expires
    worthless and a short-dated one gaps.
    """

    pre_release_extra_flatten_min: float = 10.0
    """How much earlier the session-end flatten starts before a release.

    R17D-B. In the two calendar days before a Tesla deliveries or earnings
    release the bot may trade, and the bot is flat at the bell every day, so a
    position cannot be carried through the release -- provided the flatten
    completes. A slow or partial fill at the normal start leaves it open into
    the one night where that is worst. :func:`event_aware_rules` adds this many
    minutes to ``close_before_end_min`` (20 -> 30, 15:40 -> 15:30) on those two
    days and returns the rules untouched on every other.

    ``0.0`` switches it off and reproduces the previous behaviour exactly. It
    is not read from configuration: ``config.py`` belongs to another group and
    the value is a safety margin, not a tuning knob.
    """

    expiry_close_before_end_min: float = field(
        default_factory=lambda: float(load_config()["expiry_close_before_end_min"])
    )
    """How early a contract at or below the DTE floor is flattened.

    The operator's rule is that a same-day expiry is closed at **15:30 ET**,
    half an hour before the bell, and it was not being followed. The config key
    ``expiry_force_close_at`` said "15:30" and was read nowhere; the expiry
    branch used the general ``close_before_end_min`` instead, so a contract
    expiring today was carried to 15:40 — ten minutes past the rule, with
    assignment risk rising the whole way. That key is now
    ``expiry_close_before_end_min`` and this field reads it, so changing the
    policy in config changes the behaviour rather than only the documentation.

    Expressed as minutes before the close rather than a wall-clock time so it
    stays correct on a half day: 16:00 minus 30 is 15:30, and 13:00 minus 30 is
    12:30. A fixed "15:30" would be half an hour *after* an early close, which is
    the kind of rule that looks right in config and is wrong twice a year.

    It is deliberately earlier than ``close_before_end_min``: a contract about to
    expire has to be out before the book generally does, because the risk it
    carries into the bell is different in kind, not just in degree.
    """

    cycle_seconds: float = field(
        default_factory=lambda: float(load_config()["cycle_seconds"])
    )
    """How long one decision cycle is, for the entry side of the flatten window.

    Read from configuration for the same reason ``expiry_close_before_end_min``
    is: the cadence is the operator's and a second copy of it here would drift
    away from the loop's own.

    It exists because ``too_late_to_open`` measures its window in **minutes**
    while the loop advances in **cycles**, and nothing subtracted one. At
    15:39:30 ET there are 20.5 minutes to the bell, which is outside a 20.0
    minute window, so the entry was allowed -- and the very next tick sixty
    seconds later is inside it and returns SESSION_END. Verified by execution
    against the real functions: the position lives 60 seconds and pays a full
    round trip, measured at $10.00 on the one real fill this bot has inside the
    $250 cap -- 8.2% of a $122 position and 2% of the float, spent on a hold
    whose outcome was decided by the clock.

    It widens **only** the entry gate. ``close_before_end_min`` still says when
    a position is flattened, so the exit side is untouched: this loosens
    nothing and refuses a little more, which is the direction a churn guard is
    allowed to move in.
    """

    min_dte_to_hold: int = 1
    """Days to expiry a contract must still have to be carried past the cutoff.

    Read by the expiry guard in ``should_exit``, which is the point of the
    field: it was declared with this docstring and never referenced, so the
    policy it describes had no effect on any decision. At the default floor of
    one day the set below the floor is exactly the contracts expiring today,
    which is the behaviour that was hard-coded as ``days_left == 0``. Raising it
    is how a configuration refuses to carry anything short-dated into the last
    minutes of a session, and the exit is then recorded as EXPIRY rather than
    the generic SESSION_END, so the log says which policy closed the position.

    It is checked only at the cutoff, never mid-session. Round-trip friction is
    $15-46, so closing a fresh position because it can no longer complete a full
    two-hour hold before the bell pays that friction twice for nothing; R11
    already refuses to open a 0DTE after 15:00 ET.
    """

    # ---------------------------------------------------------------- exits v2
    # DESIGN-exits-v2.md sections 2 and 3. Every field below is off, or has no
    # effect while its switch is off, by construction: `trailing_enabled` and
    # `trend_mode` default to the values that reproduce the pre-v2 decision on
    # every input, and `should_exit` checks them independently of whatever a
    # caller passes in `trail_stop` or `trend` -- see
    # `test_a_trail_stop_supplied_with_the_switch_off_changed_nothing` and
    # `test_a_trend_verdict_supplied_with_the_mode_off_changed_nothing`
    # (tests/test_exits_v2_switch_off.py). This is Requirement Zero: nothing
    # here may degrade the app with the switch off.

    trailing_enabled: bool = False
    """Master switch for the volatility-scaled trailing stop (section 2).

    Off by default. While off, ``should_exit`` never returns
    ``ExitReason.TRAIL`` however a caller computed ``trail_stop``.
    """

    trail_k: float = 2.0
    """How many ``sigma_opt(15)`` the trail sits below the high-water mark.

    Measured (design F8): the 15-minute noise drawdown's p95 across the two
    quiet sessions sampled is 1.46-1.52 sigma_opt. k=2.0 sits beyond that,
    on a check against two sessions, not a fit -- see the design's section
    2.2 for the arithmetic and its stated limits.
    """

    trail_window_min: float = 15.0
    """The volatility look-back, ``h`` in ``sigma_opt(h) = |delta|*S*sigma_1m*sqrt(h)``.

    Minutes, matching the per-minute unit of ``sigma_1m``.
    """

    trail_min_spread_multiple: float = 2.0
    """Distance floor: the trail is never closer than this many spreads.

    Without it, a quiet, wide-spread quote can shrink the volatility term to
    almost nothing and rest the trail stop inside the bid/ask band instead
    of clear below it -- see
    ``test_the_trail_sat_inside_the_spread``.
    """

    trail_min_hwm_fraction: float = 0.10
    """Distance floor as a fraction of the high-water mark.

    A pure-volatility distance can be too tight relative to the price level
    itself on a contract whose measured volatility happens to be unusually
    low; this floor keeps a minimum percentage buffer regardless.
    """

    trail_min_sample: int = 30
    """The sample floor (CLAUDE.md section 5) below which ``sigma_1m`` is not
    trusted to size anything.

    Thirty one-minute returns, never fewer. ``trail_distance`` freezes
    (returns ``None``) rather than size a trail on a thinner distribution --
    see ``test_a_trail_was_sized_on_a_volatility_from_eleven_bars``.
    """

    trail_max_quote_age_s: float = 30.0
    """How old a quote may be and still be trusted to *ratchet* the trail.

    30 seconds, matching ``webull_chain.MAX_STOCK_PRINT_REALTIME_AGE_S`` (once
    ``MAX_PYTH_STAMP_AGE_S``) and the real-time gate M1 in
    DESIGN-webull-primary-chain section 7. This governs only whether the
    stop may move (freeze rather than guess, section 2.5); it has no effect
    on whether the trail *fires* -- see F11 at the top of this module and
    ``test_a_stale_trail_quote_stopped_the_trail_exit_from_firing``, which
    holds the two apart.
    """

    trail_hwm_max_gap_s: float = 90.0
    """The high-water mark moves only on the lesser of the last two fresh
    sellables, taken no more than this many seconds apart (section 2.3).

    A single reading -- a one-cycle bid flash, or a phantom high from a
    delayed book -- can never pull the stop up on its own; two agreeing
    readings, paired at the lesser of them, can. See
    ``test_a_trail_ratcheted_on_a_phantom_high_from_a_delayed_book`` and
    ``test_a_one_cycle_bid_flash_pulled_the_stop_up``.
    """

    trail_max_spread_fraction: float = 0.05
    """Section 2.5's other freeze condition: the trail must freeze, not
    size a distance, once the spread is above this fraction of the quote's
    own mid.

    5%, matching ``max_spread_fraction`` (config.py), the same ceiling the
    entry side already refuses a contract past. This is a separate field
    rather than a shared import, because a position can cross this line
    after entry -- the book widening while it is held is exactly the case
    this freeze exists for -- and ``risk/exits.py`` owns its own thresholds
    (design section 2.6, "one copy"; ``ExitRules`` is that copy) rather than
    reaching into the entry filter's module for one that happens to share a
    name and a number today.

    Measured against the quote's own ``mid`` -- **not** the high-water
    mark. The HWM is at or above the bid, so measuring the fraction against
    it instead of the mid reads every wide spread as narrower than it
    actually is and can let one slip past this ceiling unfrozen: a bid
    1.50 / ask 1.62 quote is 7.7% of its own $1.56 mid but only 4% of an
    HWM of $3.00. A prior version of this docstring called that a
    "conservative (larger)" denominator; it is the opposite -- a larger,
    unrelated denominator shrinks the computed fraction and *loosens* the
    freeze, which is why ``trail_distance`` now takes ``mid`` as its own
    required input rather than reusing ``hwm`` for this term. See
    ``test_a_trail_was_sized_on_a_spread_above_the_freeze_threshold`` and
    ``test_a_wide_spread_did_not_freeze_the_trail_because_it_was_measured_against_the_high``.
    """

    trend_exit_fees_assumed: float | None = None
    """The exit (sell-leg) cost assumed for the fee-netted profit check
    (section 3.3 point 3, fees.py:278) when a caller does not supply the
    position's actual exit fees.

    **``None`` by construction, and resolved lazily -- never here.** This used
    to be ``field(default_factory=_default_trend_exit_fee)``, which reads
    configuration (``tbot.broker.fees.commission_per_contract()``, itself a
    module-level cache latched on its *first* call and never refreshed) the
    instant **any** ``ExitRules()`` is constructed -- and
    ``tbot.compute.watchlist``'s ``Watch`` dataclass has ``ExitRules()`` as
    one of its own field defaults, evaluated the moment the ``class Watch:``
    body executes, which is the moment that module is imported.
    That import happens transitively from ``import tbot.app``, before
    ``app.build()`` calls ``load_dotenv()``, so the commission latched at
    whatever the pre-dotenv environment held (the config default, 0.0) and
    never moved again for the life of the process, whatever the account was
    actually configured to pay. A dataclass default must never reach for
    configuration; ``should_exit`` now resolves this, once, only inside its
    own TREND branch, only when ``trend_mode == "act"`` and only when a
    caller has not already supplied ``exit_fees`` -- see
    ``_default_trend_exit_fee`` and
    ``test_importing_the_exit_rules_latched_the_commission_before_dotenv``.

    Set explicitly here to skip that lazy resolution (a fixed, known-good
    number for a backtest or a test, for instance). Computed, either way, from
    ``tbot.broker.fees`` -- regulatory, commission and venue charges for one
    sell -- **not** CLAUDE.md section 4's $15-46 *bid-ask round-trip spread*
    figure. That figure was this field's original default, and it
    double-charged the spread: the profit check nets against ``sellable``
    (the bid), so the sale's own half of the spread is already inside
    ``fire_price - entry_price`` before this fee is subtracted. At the old
    default, TREND could not fire before TARGET for any entry under $0.92 --
    it needed more than +92% at a $0.50 entry -- which withheld an
    *optional, profit-only* exit almost everywhere it could have fired, not
    because the trade was a net loser but because the same real cost was
    being paid twice on paper. See
    ``test_the_trend_profit_check_counted_the_spread_twice``.

    Treating a missing fee figure as free would still be wrong -- unknown
    is not zero, and an assumption standing in for a measurement must not
    be able to under-charge, the same pattern ``assumed_daily_decay``
    follows for theta -- so the resolved fee stays a real, nonzero (if
    small) number rather than 0.0, and if it cannot be resolved at all (a
    NaN or negative configured commission), TREND is withheld rather than
    priced at a guessed fee. See
    ``test_a_trend_exit_fired_on_a_gross_profit_that_was_a_net_loss_after_fees``
    and ``test_a_nan_commission_stopped_the_bot_from_importing``.
    """

    trend_mode: str = "off"
    """``"off"`` | ``"shadow"`` | ``"act"`` -- the trend exit (section 3).

    ``off``: no verdict is acted on. ``shadow``: a caller may still compute
    and log a verdict (``donchian_trend_verdict``), but ``should_exit`` never
    returns ``ExitReason.TREND``. ``act``: it may. Defaults to ``off`` --
    Requirement Zero again, and per D2 the loss-cut variant is never armed
    by this field at all; see ``should_exit``'s profit-only check.
    """

    trend_donchian_n: int = 10
    """The default Donchian window for TR-DON(N) (section 3.2): the
    pre-registered default, not a fitted value; the replay (G-R) may only
    reject it in favour of a wider pre-registered N.
    """

    trend_bar_interval_s: float = 60.0
    """The bar interval the trend exit is built on (TSLA 1-minute bars).

    A bar stamped T is usable at T+60s or later (section 3.1): acting on it
    sooner is the same-bar fill CLAUDE.md section 5 warns against, worn as a
    live decision. ``should_exit`` checks this against ``trend.bar_ts``
    independently of whatever bar-closing logic produced the verdict, as a
    defence in depth -- see
    ``test_a_trend_exit_fired_on_a_bar_that_had_not_closed``.
    """

    # ------------------------------------------------------------ quick profit
    # QUICK-PROFIT (operator override of CLAUDE.md section 4, 5 Oct 2026). Same
    # Requirement Zero as exits v2: the switch's own dataclass default is OFF, so
    # every bare ``ExitRules()`` -- every existing test, the research replays, the
    # Strategy Lab -- decides exactly as before. The operator's "ships ON" lives in
    # ``config.DEFAULTS["quick_profit_enabled"]`` and reaches the live engine through
    # exactly one place, ``app.build``'s ``ExitRules(...)`` construction.

    quick_profit_enabled: bool = False
    """Master switch for the small take-profit (``ExitReason.QUICK_PROFIT``).

    Off here by construction; on in the live engine by config. While off,
    ``should_exit`` never returns ``QUICK_PROFIT`` however the dollar figure is set.
    """

    quick_profit_dollars: float = 12.0
    """Sell a long lot once the BID is this many dollars a contract above the price paid.

    Dollars per contract (one contract is 100 shares), measured on the sellable price --
    the bid, the price the position can actually be sold at -- never on the mid, which is
    a price nobody is offering (:func:`sellable_mark`). Evidence and its limits:
    ``docs/audit/research/entry-timing.md`` ("RESULT of the third look"): of 49 counted
    Webull trades only 5 reached the +50% target, and on the 11 lots with a recorded bid
    path a take-profit of +$8 to +$15 turned -$56 into +$10 to +$24. In sample, five
    independent windows, puts only; a hypothesis and an operator decision, not a finding.
    """

    quick_profit_fraction: float = 0.0
    """The share of the price paid that sets the take-profit when it is more than the flat dollars.

    FRIDAY-MODE (the operator, 19 Oct 2026, on paper money: "Take-profit scales with price"). The
    take-profit of a lot is :func:`quick_profit_target`: the larger of ``quick_profit_dollars``
    and this fraction of the price paid, in dollars a contract. A $1,500 contract at 0.04 sells at
    +$60, a contract under $300 keeps the flat $12. **Zero here, by construction:** every bare
    ``ExitRules()`` (every test, the research replays, the Strategy Lab) takes the flat tier
    exactly as before; the paper default (0.04) reaches the engine through ``app.build``'s one
    ``ExitRules(...)`` construction, and a prod profile is pinned to 0.0
    (``config.PROD_PINNED``). The cost gate (:func:`tbot.risk.cost_gate.cost_gate`) reads the
    SAME function with the same two numbers, so R6 compares the figure this rung sells at
    (``test_the_cost_gate_and_the_exit_read_two_different_take_profits``).
    """

    # ----------------------------------------------------------------- loser cut
    # STACK-1 / DYN-LITE (operator, 13 Oct 2026: not to wait for 50% either way, a stop of
    # minus 20 or 25 percent, and to do it intelligently; his words are quoted whole in
    # docs/profit-turn.md section 1). The switch's own dataclass default is OFF and its
    # numbers are the shipped ones, so every bare ``ExitRules()`` -- every test, the research
    # replays, the Strategy Lab -- decides exactly as before; the live engine reads the three
    # keys from configuration in ``app.build``'s one ``ExitRules(...)`` construction. The stop
    # dial is the existing ``stop_fraction`` field above: its value now reaches the engine from
    # ``config["stop_fraction"]`` (default 0.50, the value it always had).

    loser_cut_enabled: bool = False
    """Master switch for the early cut of a lot that never got into profit (``LOSER_CUT``).

    Off here by construction and off in ``config.DEFAULTS``: **a hypothesis recorded and not yet
    a finding.** The replay behind it (``docs/audit/research/wk-dynamic-exit-replay-2026-10-13
    .md``) priced a cut of lots that never reached +$5 at +$55 / +$35 / +$42 against the 1-hour
    clock on three sets of 20-26 real lots -- 6 to 7 session dates, 11 to 17 independent windows
    against a floor of 30, every set in-sample -- and the repository's own 2,014-session study
    found no robust exit rule. It is built so that the shadow arms (``exit_arms``: CUT5, CUT10)
    can collect the evidence that decides whether to turn it on. While off, ``should_exit``
    never returns ``LOSER_CUT`` however the peak is supplied.
    """

    loser_cut_minutes: float = 10.0
    """Trading minutes after the lot's OWN fill before the cut may fire (3 to 60 as a setting).

    Trading minutes from the exchange calendar, never wall-clock: a lot filled at 15:55 and read
    the next morning has had a handful of minutes, not eighteen hours.
    """

    loser_cut_reach_dollars: float = 5.0
    """Dollars a contract above the price paid that, once printed, protects a lot from the cut.

    A lot whose readable printed bid has EVER been at or above paid + this is not a loser the
    cut may sell: it is the lot the +$12 tier is waiting for (1 to 20 as a setting).
    """

    # ------------------------------------------------------------------- give-back
    # PROFIT-TURN (operator, 13 Oct 2026, about 13:16 ET: "Whenever you think that, whenever
    # you see profits and or whenever you think it goes down, you have to exit it. Whatever
    # gains you got."). The switch's own dataclass
    # default is OFF, so every bare ``ExitRules()`` -- every test, the research replays, the
    # Strategy Lab -- decides exactly as before; ``app.build`` reads the two keys from
    # configuration, where the paper default is ON and a prod profile is pinned OFF.

    giveback_enabled: bool = False
    """Master switch for the give-back rung (``ExitReason.GIVEBACK``).

    A long lot whose fresh, printed bid has been at or above paid + ``giveback_gate_dollars`` is
    sold once that bid is at least ``max(two ticks, giveback_fraction x the peak gain)`` below the
    highest fresh printed bid since the fill: the price turned, and the gain is taken as it
    stands. The rule is :func:`tbot.risk.exit_arms.giveback_fraction_trigger`, reached by the
    live step :func:`tbot.risk.exit_arms.giveback_step`; this module only applies the verdict, in
    its place in the precedence. A one-cent flicker does not trip it at any read rate (a rule on
    "the previous reading" sells every gain at the first one-cent flicker once readings come
    every second or two); it is NOT invariant to the read rate -- a faster read sees more peaks
    and sells more often (600 against 429 sales of 800 same-path hours read every second against
    every minute) and the live cycle is 60 s -- and it is NOT the D7P5 shadow arm, which keeps
    its own definition as the evidence stream. **A hypothesis acted on by the operator's
    decision, not a finding:** no exit design in
    ``docs/audit/research/wk-dynamic-exit-replay-2026-10-13.md`` made money (the best, -$24 /
    -$18 / -$92 against -$88 / -$100 / -$167 for the ladder as it ran then, that study's BASE arm
    at the 50% stop, is in-sample on 20-26 lots and below the 30-window floor), and a give-back
    sells on noise and cuts some winners that would have run, each round trip costing the
    spread plus about $0.12 in fees.
    """

    giveback_gate_dollars: float = 5.0
    """Dollars a contract above the price paid that a printed bid must have reached to arm the rung.

    $5 is the D7P5 arm's frozen value and the loser cut's reach: a lot that has been up this much
    is the rung's, a lot that never was is the cut's, and no lot is both. Bounded 3 to 12 as a
    setting: under $3 the rung sells on spread noise, and at $12 it is the quick-profit tier's
    job.
    """

    giveback_fraction: float = 0.25
    """The share of the peak gain a bid must give back from its peak for the rung to sell.

    The threshold is ``max(two ticks of $0.01, this x (peak - price paid))`` below the highest
    fresh printed bid: at 0.25 a $8 peak gain sells at +$6 or lower, a $20 peak at +$15 or lower,
    and the $5 gate at +$3 (the two-tick floor binds under a $8 peak). Bounded 0.10 to 0.50 as a
    setting: under a tenth it is the one-cent flicker again, over a half it is a stop, not a
    profit lock.
    """

    # --------------------------------------------------------------- MACD/RSI indicator exit
    # MACD-RSI (operator, 18 Oct 2026: "when macd and rsi at lowest and buy it will go up and
    # sell max money and when macd and rsi in top it iwll come down"; docs/macd-rsi.md). The
    # switch's own dataclass default is OFF, so every bare ``ExitRules()`` -- every test, the
    # research replays, the Strategy Lab -- decides exactly as before; ``app.build`` reads the
    # configuration key (paper ON, a prod profile pinned OFF).

    macd_rsi_exit_enabled: bool = False
    """Master switch for the MACD/RSI indicator exit (``ExitReason.MACD_RSI``, ``macd_rsi_exit``).

    The rung sells a lot the MACD/RSI strategy opened, only when the lot is IN PROFIT, when the
    closed five-minute bars read as the reversal against it (``tbot.shadow_learning.compute.macd_rsi.
    exit_reading``, handed in by the engine as a :class:`MacdRsiExitVerdict`). It holds no copy of
    that reading: ``should_exit`` places the verdict in the precedence and re-checks the three
    things a price-side rung must (a closed bar that closed after the fill, a fresh PRINTED bid,
    a gain strictly over the price paid). The engine does not know a lot's origin: the app's
    producer hook returns ``None`` for a lot another strategy opened, and ``None`` sells nothing.

    **Off here by construction.** **A hypothesis acted on by the operator's decision, not a
    finding:** the repository's own 2,014-session study (``docs/audit/research/entry-timing.md``)
    found a "sell when RSI/MACD reverse" exit at -4.77 bp (t -1.68), worse than a plain hold, and
    no MACD or RSI exit was robust in ``wk-dynamic-exit-replay-2026-10-13.md``. The rung sells a
    gain early on a five-minute read; whether that beats holding is what the graded rows measure.
    """

    # EXIT-FILL (13 Oct 2026): how an exit the rules have already decided is OFFERED to the venue.
    # Not a rung and not a threshold: no decision of `should_exit` reads either field. They are
    # read by `Engine._run_exits` only (the first offer's limit and the in-cycle retry), and each
    # default is 0 -- the limit at the printed bid, no retry -- so every bare `ExitRules()` (the
    # tests, the research replays, the Strategy Lab) prices and sends exactly as before.
    # `app.build` reads the two keys from configuration, where the paper default is on and a prod
    # profile is pinned at 0 (`config.EXIT_FILL_PINNED`). See docs/exit-fill.md.

    first_concession_ticks: int = 0
    """Ticks UNDER the printed bid the first offer of an exit is placed, on a profit or clock rung.

    A must-fill rung (:data:`MUST_FILL_REASONS`) is offered twice this, and the in-cycle retry
    adds this much again per attempt (:func:`exit_concession_ticks`). Never under
    :data:`EXIT_CONCESSION_FLOOR_FRACTION` of the bid and never above it: the concession is the
    margin by which a bid that ticked down between the book and the venue still sees a marketable
    order. It does not lower the price the lot sells at -- on the paper venue a limit under the
    bid filled at the venue's own bid in every recorded case (docs/exit-fill.md)."""

    retry_max_in_cycle: int = 0
    """Extra offers of an exit the venue declined at the deadline, inside the same cycle (0 to 2).

    Each one waits for the previous order to be CONFIRMED terminal and for the venue to say
    nothing rests on the contract, re-reads the freshest printed bid where a reader exists, and
    is priced a further concession down. Zero is the cycle as it was: one offer, and the next
    cycle re-proposes it a minute later."""


ENTRY_DECAY_HORIZON_HOURS: float = next(
    f.default for f in fields(ExitRules) if f.name == "max_hold_hours")
"""The hold, in trading hours, the ENTRY-side decay filters were DERIVED for: 2.0.

Since 13 Oct 2026 (DECAY-HORIZON) this is no longer what the paper bot's filters run on --
that is the ``entry_decay_horizon_hours`` configuration key, read by :func:`entry_decay_horizon_
hours`, one hour by default. This is what that function falls back to, and what a prod profile
is pinned at (``config.PROD_PINNED``):

* a configuration that names no horizon (a registered research protocol's pinned picker, a
  hand-built test config) reads the two hours, so a frozen trial's picks cannot be moved by a
  live setting (the rule ``passes_cost_gate`` states for the friction line);
* prod keeps the horizon the filters were measured on (seven of nine real entries had been
  struck at 95-97% a day; 1-DTE expectancy replayed at -$7.75 a trade against -$0.56 at 6-8
  DTE on the five-session tape, a two-hour hold).

History, kept because it is why the key is separate from the ladder's own: on 2026-10-05 the
operator shortened the LADDER's hold to one hour (QUICK-PROFIT, ``config["max_hold_hours"]``);
following it would have doubled both entry ceilings from 65% to 130% of premium a day, a change
to which contracts are BOUGHT that nobody had asked for, so the filters were held here. The
operator then asked for it on 13 Oct 2026 ("Even short trades with profits are good"), as a
setting of its own, so that an exit setting still cannot move entries as a side effect. Read
from the declaration (not from ``ExitRules()``, whose other fields load the config), exactly as
``rules._LADDER_TARGET_FRACTION`` is.
"""

THETA_BUDGET_DEFAULT: float = next(
    f.default for f in fields(ExitRules) if f.name == "theta_budget")
"""``ExitRules.theta_budget`` as declared: the share of premium a position may spend on time."""

_refused_horizons: set[str] = set()
"""Values already reported by :func:`entry_decay_horizon_hours`, so a bad one is one line."""


def entry_decay_horizon_hours(config: Mapping[str, Any] | None = None) -> float:
    """The hold, in trading hours, the entry-side decay filters price a contract against.

    The one reader of ``config["entry_decay_horizon_hours"]`` for both entry filters -- the
    opening drive's ``select_contract`` and the signal desk's candidate universe -- so the two
    cannot disagree about it (``test_the_signal_desk_kept_the_pinned_horizon``). The ceiling
    they refuse above is ``theta_budget x SESSION_HOURS / this`` of premium a day.

    * **Absent** -- no key, ``None``, or no configuration at all -- reads
      :data:`ENTRY_DECAY_HORIZON_HOURS`, the horizon the filters were derived on (and so the
      pre-change 65% a day). Unknown is not the optimistic value, and a protocol that pins its
      own picker configuration is not moved by a live setting.
    * **A value outside** :data:`tbot.config.ENTRY_DECAY_RANGES`, non-finite or not a number
      reads the same two hours, said once at ERROR. The loud refusal belongs to the doors
      (``load_config`` for a ``TBOT_*`` line, ``validate_overlay`` for a settings row), which
      keep the shipped default; this is the last guard for a hand-built configuration, and the
      two-hour answer is the tighter of the two (a smaller ceiling refuses more, never less).

    A prod profile never reaches this with 1.0: ``config.PROD_PINNED`` pins the key at 2.0
    after the environment and again after the settings table.
    """
    raw = None if config is None else config.get("entry_decay_horizon_hours")
    if raw is None:
        return ENTRY_DECAY_HORIZON_HOURS
    low, high = ENTRY_DECAY_RANGES["entry_decay_horizon_hours"]
    if (not isinstance(raw, bool) and isinstance(raw, (int, float))
            and math.isfinite(raw) and low <= raw <= high):
        return float(raw)
    marker = repr(raw)
    if marker not in _refused_horizons:
        _refused_horizons.add(marker)
        log.error("entry_decay_horizon_hours=%r is not a number from %s to %s; the entry "
                  "decay filters use %s hours, the horizon they were derived on",
                  raw, low, high, ENTRY_DECAY_HORIZON_HOURS)
    return ENTRY_DECAY_HORIZON_HOURS


def daily_decay_fraction(theta: float | None, mid: float | None) -> float | None:
    """A contract's decay as a share of its premium per day, or ``None`` when it is unreadable.

    The one place the two entry filters (the opening drive's decay stage and the desk's
    candidate universe) turn a vendor's theta and mid into a rate, and the one place "unknown
    counts as too fast" is decided. A reading is usable only when BOTH are finite numbers, the
    theta is negative (a long option does not decay at nothing or gain from time) and the mid is
    positive. Anything else is ``None``, which the callers refuse at any ceiling.

    **NaN is unreadable, not "not over".** Every comparison with NaN is False: ``theta >= 0.0``
    passed it as negative, ``abs(nan) / mid > ceiling`` passed it as slow, and a contract with a
    NaN theta was PICKED at 96% a day (found 13 Oct 2026). The same holds for a NaN mid under a
    finite theta, and ``inf`` is no reading. Named test: ``test_a_nan_theta_passed_the_decay_
    ceiling`` (in ``tests/test_entry_decay_horizon.py``).
    """
    if theta is None or mid is None:
        return None
    if not (math.isfinite(theta) and math.isfinite(mid)):
        return None
    if theta >= 0.0 or mid <= 0.0:
        return None
    return abs(theta) / mid


def entry_decay_ceiling(config: Mapping[str, Any] | None = None) -> float:
    """The fastest daily decay, as a share of premium, an entry filter admits: 1.3 means 130%.

    ``theta_budget x SESSION_HOURS / entry_decay_horizon_hours`` -- the arithmetic the drive
    and the desk apply, written once for what *says* the ceiling (the boot line and
    ``/api/switches``). ``theta_budget`` is the configuration's when it carries one and the
    ladder's declared 0.20 otherwise, exactly as ``select_contract`` reads it.
    """
    budget = THETA_BUDGET_DEFAULT
    if config is not None and config.get("theta_budget") is not None:
        budget = float(config["theta_budget"])
    return budget * SESSION_HOURS / max(entry_decay_horizon_hours(config), 1e-9)


COOLOFF_AFTER_PROFIT: frozenset[ExitReason] = frozenset(
    {ExitReason.QUICK_PROFIT, ExitReason.TARGET, ExitReason.GIVEBACK, ExitReason.TREND,
     ExitReason.MACD_RSI})
"""Exit reasons after which the contract is not bought straight back (QUICK-PROFIT-2, F10).

A loss has a cooling-off (``Engine._cooling_off``: a stop is a thesis the market falsified), and
a profitable close had none. After a quick-profit sale the desk could, in the SAME tick -- exits
run before entries -- buy the identical contract at the ask and pay the spread a second time for
one thesis (traced: sold at the bid 1.32, bought back at 1.34, position open again). The engine
holds a contract sold for one of these reasons out of the entry loop for
``reentry_after_profit_cooloff_minutes``. A set, not a flag on the reason, so the engine names no
reason: it asks whether the reason is in here.

``GIVEBACK``, ``TREND`` and ``TARGET`` joined on 13 Oct 2026 (PROFIT-TURN): a gain sold as it
turns, a gain sold because the chart broke, and a +50% target are all profit sales, and buying
the contract back at the ask the same tick pays the spread twice for one thesis -- the operator
wants more trades, not the same contract churned at the bid. ``TARGET`` was the omission: with
the $12 tier on it almost never fires first on paper, but on a prod profile (tier off) it is the
profit rung, and the next drive fire could buy the contract straight back. That prod effect is
real and stated: a refusal to RE-BUY the same contract for 15 trading minutes after a +50% sale,
an entry-side withholding; no exit changes.

``MACD_RSI`` joined with the MACD-RSI feature (18 Oct 2026): a lot sold because the indicators read
as topping is a profit sale, and the strategy's own proposer could otherwise buy the same contract
back the next bar at the ask. It is in :data:`COOLOFF_NEEDS_A_GAIN` too, which is also what stops
the in-cycle retry (:data:`GAIN_REASONS`) from turning the rung into a sale under the price paid.
"""

COOLOFF_NEEDS_A_GAIN: frozenset[ExitReason] = frozenset(
    {ExitReason.TARGET, ExitReason.GIVEBACK, ExitReason.TREND, ExitReason.MACD_RSI})
"""Reasons in :data:`COOLOFF_AFTER_PROFIT` that are remembered as a profit sale ONLY when the
round trip realised no loss.

``QUICK_PROFIT`` is a gain by construction (the bid is $12 over the price paid) and is
unconditional, as it has always been. ``GIVEBACK`` is not: a bid that gaps from +$6 to under the
price paid between two readings is sold at a loss, and filing that as "sold for a profit" would
put the wrong words on the refusal. ``TARGET`` and ``TREND`` are gains by their own rules, but
the fill is struck at the bid and can land a cent under the price paid. A loss is the loss
cooling-off's (``Engine._cooling_off``, which keys on the realised result and so holds it for
its longer window), so such a sale is not added to the profit memory. ``MACD_RSI`` is a gain by
its own rule (strictly over the price paid on a fresh printed bid) and is filed the same way as
``GIVEBACK``. See ``test_a_gap_down_giveback_sale_was_remembered_as_a_profit_sale``.
"""


@dataclass(frozen=True, slots=True)
class GivebackReading:
    """What the live give-back step saw on one cycle: the verdict and the numbers behind it.

    Built by :func:`tbot.risk.exit_arms.giveback_step` (the one function that applies the
    rule) and handed to :func:`should_exit` the way a :class:`TrendVerdict` is: ``should_exit``
    holds no copy of the rule, it only places the verdict in the ladder and re-checks that the
    bid it fires on is still a fresh, printed one.

    ``fired`` is **tri-state**: ``True`` sell, ``False`` no turn, ``None`` unknown -- a stale or
    unreadable bid, a gap in the readings, a lot this process did not watch from its fill. "It
    did not fire" and "nobody could tell" are different claims and the second is never a sale.
    """

    fired: bool | None
    bid: float | None
    """The fresh, printed bid this reading was judged on (the lower of the corrected and the
    printed bid, :func:`fresh_printed_bid`), or ``None`` when there was none this cycle."""
    previous_bid: float | None
    """The readable bid BEFORE this one (for the look; the rule does not read it)."""
    peak_bid: float | None
    """The highest readable fresh bid since the lot's fill that this process measured, this
    reading included."""
    armed: bool
    """The peak has reached paid + the gate: from here a bid ``sell_at`` or lower is a sale."""
    eligible: bool = True
    """``False`` for a lot opened before this process started: it has no measured bid path."""
    why: str = ""
    """In words, when the verdict is unknown or the lot is not eligible."""
    sell_at: float | None = None
    """The bid at or below which the rung sells (the peak less its threshold), or ``None``
    while the gate has not latched."""


def giveback_look_text(reading: GivebackReading, *, paid: float, gate_dollars: float) -> str:
    """One sentence for the operator: is the gate armed, how far up has the lot been, and what a
    sale waits for. The text ``/api/positions`` serves as ``exit_detail`` after the exit's own
    detail. Pure; never raises on a missing number (it says it is unknown)."""
    def money(x: float) -> str:
        return f"{'+' if x >= 0 else '-'}${abs(x):.2f}"

    if not reading.eligible:
        return f"giveback: not eligible ({reading.why})"
    peak = reading.peak_bid
    if peak is None or not math.isfinite(peak) or not math.isfinite(paid):
        return f"giveback: waiting for a fresh printed bid ({reading.why or 'none read yet'})"
    gain = (peak - paid) * 100.0
    gate = f"gate {money(gate_dollars)}"
    if not reading.armed:
        return (f"giveback: not armed (peak bid ${peak:.2f} is {money(gain)} a contract; {gate})"
                + (f"; {reading.why}" if reading.why else ""))
    below = (f"; sells at the first fresh printed bid at or below ${reading.sell_at:.2f}"
             if reading.sell_at is not None else "")
    return (f"giveback: armed (peak bid ${peak:.2f} is {money(gain)} a contract; {gate})"
            + below + (f"; {reading.why}" if reading.why else ""))


def trend_look_text(verdict: TrendVerdict, *, mode: str) -> str:
    """One sentence for the operator on the chart-reading exit: what the closed 1-minute bars say.

    The text ``/api/positions`` serves as ``exit_detail`` after the exit's own detail. ``shadow``
    says it is not acted on, so a verdict that would have sold is not mistaken for one that did.
    Pure; never raises.
    """
    mode_text = "shadow, not acted on" if mode == "shadow" else mode
    verdict_text = verdict.reason or ("adverse edge holding" if verdict.fired else "no adverse edge")
    return f"trend ({mode_text}): {verdict_text}"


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


def trading_hours_between(start: dt.datetime, end: dt.datetime) -> float:
    """Regular-session hours from ``start`` to ``end``, summed across sessions.

    The hold used to be ``(now - opened_at).total_seconds() / 3600``, which is
    calendar time, and it was then divided by ``SESSION_HOURS`` as though it
    were trading time. The two coincide only inside one session. A position
    opened 15:00 Monday and marked 10:00 Tuesday is 1.5 trading hours old — one
    hour to Monday's close plus half an hour from Tuesday's open — and the old
    arithmetic called it 19, charged it 2.9 sessions of decay and put it 9.5x
    past a two-hour clock it had barely started. Friday to Monday is the same
    1.5 hours against 67 on a wall clock, and across Labor Day 2026 the same 1.5
    against 91.

    Weekends, holidays and the two 13:00 early closes in 2026 all come from the
    exchange calendar, never a nominal day length. Time never runs backwards: an
    ``end`` at or before ``start`` is zero, not a negative hold.
    """
    if start.tzinfo is None or end.tzinfo is None:
        raise ValueError("timestamps must be timezone-aware")
    a, b = start.astimezone(ET), end.astimezone(ET)
    if b <= a:
        return 0.0

    total = 0.0
    day, last = a.date(), b.date()
    walked = 0
    while day <= last and walked < _WALK_LIMIT_DAYS:
        session = session_for(day)
        if session is not None:
            lo, hi = max(session.open, a), min(session.close, b)
            if hi > lo:
                total += (hi - lo).total_seconds() / 3600.0
        day += dt.timedelta(days=1)
        walked += 1
    return total


def _require_aware(now: dt.datetime) -> None:
    """Refuse a naive clock rather than let ``astimezone`` guess the host's zone."""
    if now.tzinfo is None or now.utcoffset() is None:
        raise ValueError("timestamps must be timezone-aware")


EDGE_TOLERANCE = 1e-9
"""How far short of its edge a gain fraction may land and still count as AT the edge.

``(mark - entry) / entry`` is binary floating point, and a price that is exactly +50% of the price
paid is not exactly 0.5: 2.52 paid and a 3.78 mark give 0.4999999999999999, so ``>= 0.50`` held a
lot the rule says to sell, and a bid at exactly -25% (0.60 paid, 0.45 bid) gave -0.2499999999999999
against ``<= -0.25``. Found for ``long_term`` first (M-1, 21 Nov 2026,
``tbot.paper_trading.risk.long_term_exits.EDGE_TOLERANCE``, the same number, pinned equal by
``tests/test_a_mark_at_exactly_the_ladder_target_missed_the_target.py``); this is the shared
ladder's own copy, so that no import cycle is needed and either change reverts alone.

Why 1e-9: the arithmetic's own error is about 1e-16, so 1e-9 is ten million times it. And it is far
below any real price step: one cent on the dearest premium the bot may buy ($50) is 2e-4 of the
price paid, so 1e-9 is about five millionths of one tick. No price on the tick grid can fall inside
the margin without being exactly at the edge. A module constant, not a setting: it is a numeric
margin and moves no edge by a tick."""


def _reached_target(change: float, target_fraction: float) -> bool:
    """Is the gain at or above the target, to within :data:`EDGE_TOLERANCE`?"""
    return change >= target_fraction - EDGE_TOLERANCE


def _reached_stop(change: float, stop_fraction: float) -> bool:
    """Is the gain at or below the stop (``-stop_fraction``), to within :data:`EDGE_TOLERANCE`?"""
    return change <= -stop_fraction + EDGE_TOLERANCE


PRE_RELEASE_DAYS = (1, 2)
"""Calendar days before a release on which the earlier flatten applies."""

_RELEASE_KINDS = ("deliveries", "earnings")


def event_aware_rules(now: dt.datetime, rules: ExitRules,
                      schedule: list | None = None) -> ExitRules:
    """The rules for the session containing ``now``, with the release-aware flatten.

    On a market date one or two calendar days before a deliveries or earnings
    release, ``close_before_end_min`` is lengthened by
    ``pre_release_extra_flatten_min`` so a slow or partial fill still closes the
    position before the bell and nothing is carried through the release. The
    release day itself gets the same lead when the release comes at or after that
    day's close (an after-the-close earnings report): it is the last session before
    the release, the one evening a lot carried past the bell is held through it
    (19 Oct 2026: it had 20 one-minute tries where the day before had 30). On every
    other day -- a release day whose release is before the open or inside the
    session, three or more days out, and after it -- ``rules`` is returned
    *unchanged* (the same object), so the default is provably today's behaviour.

    The date is the market's (Eastern), never UTC, and a naive clock is an
    error. Only the entries in ``schedule`` of kind ``deliveries`` or
    ``earnings`` count; macro and product events do not. Minutes, not a wall-clock
    time, so a half day flattens at 12:30 rather than 15:30.
    """
    _require_aware(now)
    if rules.pre_release_extra_flatten_min <= 0.0:
        return rules
    if schedule is None:
        from tbot.data.events import TSLA_SCHEDULE  # lazy: events imports news
        schedule = TSLA_SCHEDULE
    today = market_date(now)
    for event in schedule:
        if event.kind not in _RELEASE_KINDS:
            continue
        days = (event.when.astimezone(ET).date() - today).days
        if days in PRE_RELEASE_DAYS or (days == 0 and _released_after_the_close(event.when)):
            return replace(
                rules,
                close_before_end_min=(rules.close_before_end_min
                                      + rules.pre_release_extra_flatten_min))
    return rules


def _released_after_the_close(when: dt.datetime) -> bool:
    """Is a release at ``when`` at or after its own Eastern day's close (so still ahead at the bell)?

    The close is the exchange calendar's (a half day closes at 13:00), never a literal 16:00. A
    day with no session has no bell to flatten before, so it is False."""
    session = session_for(when.astimezone(ET).date())
    return session is not None and when >= session.close


def _hours_until_close(now: dt.datetime) -> float | None:
    local = now.astimezone(ET)
    session = session_for(local.date())
    if session is None:
        return None
    return (session.close - local).total_seconds() / 3600.0


class SpotTrail:
    """Recent readings of the underlying, and the direction they imply.

    One implementation, used by both the live engine and the Strategy Lab. They
    are kept in step by ``test_the_lab_and_the_desk_close_on_the_same_predicate``
    for the same reason the stop's price basis is: two copies of the predicate an
    exit fires on is a discrepancy nobody investigates, because each side looks
    right on its own. That test has already caught this once, when the trend was
    wired into the engine and not the lab.

    In memory only, which is the safe way round. A restart empties it,
    :meth:`trend` then returns ``None``, :func:`trend_favours` reads ``None`` as
    "not favourable", and every position falls back to the plain
    ``max_hold_hours`` limit. The degraded mode of a feature that *lengthens*
    holds has to be the shorter hold.
    """

    WINDOW_MIN = 15.0
    """How far back the trend looks.

    Fifteen minutes: short enough to describe the market a position is being
    held *into* rather than the one it was opened in, and long enough that a
    single 60-second cycle's tick cannot flip it.
    """

    MIN_READINGS = 3
    """Below this the window has not been sampled enough to have a direction.

    Two points are a line through noise, and a trend built from them would
    extend a hold on the strength of one cycle.
    """

    STALE_AFTER_S = 120.0
    """How old the newest reading may be before the trail has no direction.

    **A trail nobody fed this cycle kept voting for the hold.** The engine notes
    a reading only when a chain is actually fetched, and in session a fetch is
    attempted every cycle, so a trail that has gone quiet means the fetch
    failed. ``trend`` checked only that three readings fell inside the window,
    never how old the newest was, so a chain outage went on answering from the
    last readings until they aged out of the window: measured on the audit's
    probe (nine readings a minute apart, then none), a move was still reported
    13 minutes after the last reading, and a call past the 2h limit was HELD
    "the underlying is still moving this position's way" on a direction nobody
    had measured since.

    Two 60-second cycles. The engine and the lab both note and read on the same
    ``now``, so on a cycle whose fetch succeeded the newest reading is zero
    seconds old and this cannot bind. One failed fetch leaves it one cycle old
    plus that cycle's overrun, which is tolerated -- selling a working position
    on a single timed-out request would pay a round trip of spread on a
    transient. A second consecutive miss is an outage, and the fallback is the
    plain ``max_hold_hours`` limit, which is the shorter hold. A slower
    configured cadence makes this bind sooner, which is the same direction.
    """

    __slots__ = ("_pending_tag", "_points", "_sources")

    def __init__(self) -> None:
        self._points: list[tuple[dt.datetime, float]] = []
        self._sources: list[str | None] = []
        """One tag per entry in ``_points``, same index, same length.

        A **parallel** list rather than a third element on each tuple in
        ``_points``, deliberately: ``tbot.compute.shock.read_shock`` reads
        ``getattr(trail, "_points", ())`` from outside this class and
        destructures every entry as ``for at, px in points`` -- widening the
        tuple would raise ``ValueError: too many values to unpack`` there on
        the very next cycle, in a caller this fix does not own and must not
        change the shape of. See VAL-3 survivor 4.
        """
        self._pending_tag: bool = False
        """Whether the most recent :meth:`note` call actually appended.

        VAL-3 review round 2 (survivor 4 recheck): ``tag_last`` used to decide
        whether it had anything to tag by asking ``if self._sources:`` alone,
        which is true the moment *any* reading has ever been kept -- not only
        when the ``note`` call immediately before it was the one that kept
        one. ``note`` rejects a NaN, zero, negative or unparseable spot by
        returning before it appends, so a caller that always pairs ``note()``
        with ``tag_last(source)`` (the live engine does, at
        ``Engine.tick``) retagged whatever the *previous* successful reading
        was with the new cycle's source on the very cycle its own reading was
        rejected -- silently laundering an older, unrelated point's
        provenance. This flag is the pairing: set the moment ``note`` keeps a
        reading, cleared the moment ``tag_last`` consumes it (or ``note``
        rejects the next one before it is consumed), so ``tag_last`` can
        never reach past the reading its own paired ``note`` call just kept.
        """

    def note(self, spot: object, now: dt.datetime, *,
            source: str | None = None) -> None:
        """Record one reading, and forget those well outside the window.

        ``source`` is ``ChainSnapshot.source``, for a caller that has one in
        hand at the call site; it defaults to ``None``, which reads as "no
        clock stated" rather than as a distinct source of its own -- see
        :meth:`trend`. ``shadow_learning/research/lab.py``'s own trail always takes the
        default. The live engine cannot pass it here without widening
        ``self.spot_trail.note(snapshot.spot, now)`` -- the exact text
        ``test_both_call_sites_measure_a_trend_and_hand_it_to_the_exit``
        greps the engine's source for, as proof the trail is fed at all -- so
        it calls :meth:`tag_last` immediately afterwards instead. See VAL-3
        survivor 4.
        """
        # Cleared unconditionally, before the validity check: whatever the
        # previous `note` left pending is no longer this call's to answer
        # for, whether this reading is kept or rejected. See `_pending_tag`.
        self._pending_tag = False
        try:
            price = float(spot)                     # type: ignore[arg-type]
        except (TypeError, ValueError):
            return
        if price != price or price <= 0:            # NaN, zero, negative
            return
        self._points.append((now, price))
        self._sources.append(source)
        # The reading just appended is always the newest, so it is always
        # kept by the cutoff below (`now >= cutoff` is immediate from
        # `cutoff = now - ...`) -- pruning only ever removes from the front.
        # `tag_last` is therefore safe to retag index -1 for exactly this
        # reading until the next `note` call clears the flag again.
        self._pending_tag = True
        cutoff = now - dt.timedelta(minutes=self.WINDOW_MIN * 2)
        if self._points[0][0] < cutoff:
            keep = [i for i, (at, _) in enumerate(self._points)
                    if at >= cutoff]
            self._points = [self._points[i] for i in keep]
            self._sources = [self._sources[i] for i in keep]

    def tag_last(self, source: str | None) -> None:
        """Attach a source to the reading the most recent :meth:`note` kept.

        A no-op unless the *immediately preceding* call to :meth:`note` is
        the one that appended the trail's newest entry -- tracked by
        :attr:`_pending_tag`, which ``note`` sets the instant it keeps a
        reading and clears the instant it rejects one, and which this method
        consumes (clears) the moment it acts. Calling this before the first
        ``note``, after a ``note`` that rejected its reading, or twice in a
        row with no ``note`` in between, is a true no-op every time -- there
        is no way to tag the wrong entry, including the one this class used
        to get wrong: a rejected reading (NaN, zero, negative or unparseable
        spot) leaves ``_sources`` exactly as long as ``_points`` -- ``note``
        never appends to either on rejection -- so checking only
        ``if self._sources:`` could not tell "the last reading was just kept"
        apart from "some earlier, unrelated reading is the last one on file",
        and silently mislabeled that earlier point's provenance instead. See
        VAL-3 survivor 4 and
        ``tests/test_a_trend_straddling_a_webull_cboe_flip_extended_a_hold.py``.
        """
        if self._pending_tag and self._sources:
            self._sources[-1] = source
        self._pending_tag = False

    def trend(self, now: dt.datetime) -> float | None:
        """The signed move across the window, or ``None`` rather than a guess.

        ``None`` whenever the answer would be invented: an empty trail after a
        restart, a window sampled too thinly, a first reading of zero, a
        trail that has not been fed for longer than :attr:`STALE_AFTER_S`, or
        -- VAL-3 survivor 4 -- **a window whose readings do not all come from
        the same book.**

        Before this, a window straddling a Webull-armed cycle and a Cboe
        fallback cycle (or the reverse) silently differenced a real-time print
        against a 900-second-old one as though the two were one continuous
        clock. Measured consequence: a hold-extension gate reading that
        manufactured cross-clock difference as a genuine 15-minute move could
        extend a decaying hold by up to the full 2-hour ``max_hold_hours`` on
        an artifact of the source flip, not of the underlying actually moving.

        The fix reads every point in the window, not only the first and the
        last: a flip anywhere inside the window, not only at its edges, is
        still a discontinuity the two endpoints cannot be safely differenced
        across. Readings with no source stated (``None`` -- the lab's trail,
        and any live reading recorded before this field existed) are excluded
        from the mixed-source check rather than counted as their own source:
        a trail that has only ever recorded ``None`` must keep behaving
        exactly as it always did, and a live trail transitioning from
        unstamped history to stamped readings must not refuse on that
        transition alone.
        """
        if not self._points:
            return None
        # `_sources` is written only by `note()`, in lockstep with `_points`.
        # Several existing tests (`test_the_trail_refuses_to_invent_a_
        # direction`, `test_readings_outside_the_window_do_not_count`,
        # `test_shock_detector.py`) reach past `note()` and assign `_points`
        # directly to build a fixture, which leaves `_sources` at whatever it
        # was -- `[]` on a fresh trail. `zip` over mismatched lengths would
        # silently truncate the window to nothing, so length is checked
        # first and a mismatch reads as "no source stated for any of these",
        # not as "these points do not exist": exactly the behaviour every
        # point had before this field existed.
        sources = (self._sources if len(self._sources) == len(self._points)
                  else [None] * len(self._points))
        cutoff = now - dt.timedelta(minutes=self.WINDOW_MIN)
        window = [(at, px, src) for (at, px), src
                 in zip(self._points, sources, strict=True) if at >= cutoff]
        if len(window) < self.MIN_READINGS:
            return None
        if (now - window[-1][0]).total_seconds() > self.STALE_AFTER_S:
            return None
        stated_sources = {src for _, _, src in window if src is not None}
        if len(stated_sources) > 1:
            # A book identity changed inside the window this trend is about
            # to difference across. Reporting a move here would be comparing
            # two clocks and calling it one; no extension is the safe
            # reading, exactly as an empty or too-thin trail already is.
            return None
        first, last = window[0][1], window[-1][1]
        if first <= 0:
            return None
        return (last - first) / first

    def earlier_reading(
        self, now: dt.datetime, seconds: float = 180.0, tolerance: float = 40.0,
    ) -> tuple[dt.datetime, float] | None:
        """The print about ``seconds`` before ``now``: the reading nearest
        ``now - seconds`` among those older than the newest one, if it sits within
        ``tolerance`` seconds of that target; otherwise ``None``.

        Geometry only. It does **not** vouch that the stretch between that print
        and the newest one is trustworthy -- :meth:`change_over` does, and a
        caller that wants a *measurement* asks that, not this.
        """
        if not self._points:
            return None
        newest_at = self._points[-1][0]
        target = now - dt.timedelta(seconds=seconds)
        best: tuple[float, int] | None = None
        for i, (at, _px) in enumerate(self._points[:-1]):
            if at >= newest_at:
                continue
            gap = abs((at - target).total_seconds())
            if best is None or gap < best[0]:
                best = (gap, i)
        if best is None or best[0] > tolerance:
            return None
        return self._points[best[1]]

    def change_over(
        self, now: dt.datetime, seconds: float = 180.0, tolerance: float = 40.0,
    ) -> float | None:
        """The underlying's move over the last ``seconds``, in dollars, or ``None``.

        The newest reading minus :meth:`earlier_reading`, and ``None`` -- never
        ``0.0`` -- whenever the move cannot be vouched for: an empty trail (a
        restart), a newest reading older than :attr:`STALE_AFTER_S` (a feed
        outage), no print near ``now - seconds``, or readings between the two
        that do not come from one book (a source flip, which :meth:`trend`
        refuses the same way). A flat market and an unread one are different
        claims; a consumer that cannot tell them apart would grade the first
        three minutes of every lot as "momentum held".
        """
        earlier = self.earlier_reading(now, seconds, tolerance)
        if earlier is None:
            return None
        newest_at, newest_px = self._points[-1]
        if newest_at > now or (now - newest_at).total_seconds() > self.STALE_AFTER_S:
            return None
        sources = (self._sources if len(self._sources) == len(self._points)
                  else [None] * len(self._points))
        first = next(i for i, p in enumerate(self._points) if p == earlier)
        if len({src for src in sources[first:] if src is not None}) > 1:
            return None
        return newest_px - earlier[1]


def trend_favours(occ_symbol: str, trend: float | None, *,
                  min_move: float) -> bool:
    """Is the underlying moving the way this position needs it to?

    ``trend`` is a signed fraction of the underlying -- ``+0.004`` for 0.4% up
    over the window the caller measured. A call needs up, a put needs down.

    ``None`` is **not** favourable. An unreadable trend is the one case where
    the conservative answer and the silent one differ: treating unknown as
    permission would extend every hold on every feed outage, which is exactly
    when a position should not be getting extra rope. Unknown is not zero and it
    is not yes either.
    """
    if trend is None:
        return False
    try:
        move = float(trend)
    except (TypeError, ValueError):
        return False
    if move != move:                        # NaN
        return False
    right = occ_symbol[-9:-8].upper() if len(occ_symbol) >= 9 else ""
    if right == "C":
        return move >= min_move
    if right == "P":
        return move <= -min_move
    return False


def trail_distance(
    *,
    abs_delta: float | None,
    spot: float | None,
    sigma_1m: float | None,
    sigma_1m_sample_count: int,
    spread: float | None,
    mid: float | None,
    hwm: float | None,
    quote_age_s: float | None,
    one_sided: bool | None,
    rules: ExitRules | None = None,
) -> float | None:
    """``D`` in DESIGN-exits-v2.md section 2.2, or ``None`` when the trail must
    freeze rather than guess.

    ``D = max(k * sigma_opt(15), 2 * spread, 0.10 * HWM)`` where
    ``sigma_opt(h) = |delta| * spot * sigma_1m * sqrt(h)``, ``h`` in minutes
    (:attr:`ExitRules.trail_window_min`), matching the per-minute unit of
    ``sigma_1m``.

    Every input this needs to be sized safely is checked, and a missing or
    stale one freezes the whole computation -- never a partial, optimistic
    answer:

    * ``abs_delta`` absent -- unknown is not zero (CLAUDE.md section 2). A
      missing delta must never be read as delta=0, which would silently
      drop the volatility term and let the floors alone decide, a materially
      different policy behind the same return value. See
      ``test_an_unknown_delta_became_a_zero_width_trail``.
    * ``sigma_1m_sample_count`` below :attr:`ExitRules.trail_min_sample` --
      the sample floor (CLAUDE.md section 5): thirty 1-minute returns
      minimum, and a trail sized on fewer is reporting a different, thinner
      quantity as though it were the real one. See
      ``test_a_trail_was_sized_on_a_volatility_from_eleven_bars``.
    * ``quote_age_s`` absent or older than
      :attr:`ExitRules.trail_max_quote_age_s` -- the stop stays exactly
      where it is on a stale quote (section 2.5); this governs only
      *ratcheting*, never firing (F11). See
      ``test_a_trailing_stop_was_lowered_on_a_stale_quote``.
    * ``one_sided`` true, or ``None`` (unknown, and unknown is not "known
      two-sided") -- section 2.5's other pure-input freeze condition. A
      one-sided book is exactly the kind of print a stale or unstamped
      quote already freezes on, and a caller that has not checked must get
      the same conservative answer as one that checked and found it
      one-sided. See ``test_a_trail_ratcheted_from_a_one_sided_quote``.
    * the spread, as a fraction of the quote's own ``mid``, above
      :attr:`ExitRules.trail_max_spread_fraction` -- section 2.5's spread
      condition. A numerically valid but very wide spread (CLAUDE.md
      section 4: options under $0.25 median 100% of mid) must freeze
      outright rather than only widen the ``trail_min_spread_multiple``
      floor below, which is a materially looser policy than "freeze, never
      guess". Measured against ``mid`` rather than ``hwm``: the high-water
      mark is at or above the bid, so a fraction taken against it instead of
      the mid reads a wide spread as narrower than it is -- a bid 1.50 /
      ask 1.62 quote (7.7% of its own $1.56 mid) against an HWM of 3.00
      computes to 4% against the HWM and would slip past this exact 5%
      ceiling unfrozen. See
      ``test_a_trail_was_sized_on_a_spread_above_the_freeze_threshold`` and
      ``test_a_wide_spread_did_not_freeze_the_trail_because_it_was_measured_against_the_high``.
    * ``spot``, ``sigma_1m``, ``spread``, ``mid`` or ``hwm`` missing,
      non-finite or out of range -- the same "unknown is not zero"
      reasoning, one field at a time.
    """
    r = rules or ExitRules()
    if abs_delta is None or not math.isfinite(abs_delta):
        return None
    if spot is None or not math.isfinite(spot) or spot <= 0:
        return None
    if sigma_1m is None or not math.isfinite(sigma_1m) or sigma_1m < 0:
        return None
    if sigma_1m_sample_count < r.trail_min_sample:
        return None
    if spread is None or not math.isfinite(spread) or spread < 0:
        return None
    if mid is None or not math.isfinite(mid) or mid <= 0:
        return None
    if hwm is None or not math.isfinite(hwm) or hwm <= 0:
        return None
    if (quote_age_s is None or not math.isfinite(quote_age_s)
            or quote_age_s < 0 or quote_age_s > r.trail_max_quote_age_s):
        return None
    if one_sided is None or one_sided:
        return None
    if spread / mid > r.trail_max_spread_fraction:
        return None
    sigma_opt = abs_delta * spot * sigma_1m * math.sqrt(r.trail_window_min)
    return max(
        r.trail_k * sigma_opt,
        r.trail_min_spread_multiple * spread,
        r.trail_min_hwm_fraction * hwm,
    )


def desired_stop(
    *,
    hwm: float,
    entry_price: float,
    base_stop: float,
    last_confirmed_stop: float | None,
    distance: float | None,
) -> float | None:
    """The stop the trail wants resting, or ``None`` while it is not (yet)
    active.

    ``stop = max(base_stop, last_confirmed_stop, hwm - distance)``, rounded
    up to the tick so it fires sooner rather than resting a cent below a
    fillable level -- the same rounding direction :func:`exit_limit` and the
    venue adapter use for a stop (design section 1.3).

    Returns ``None`` -- never a number below what is already resting --
    whenever:

    * ``distance`` is ``None`` (the trail is frozen, :func:`trail_distance`
      had nothing safe to size it from); or
    * the trail would sit below ``entry_price``. The trail activates only
      once it can lock in breakeven or better (section 2.2); sending it
      below entry turns a rule meant to protect an unrealised gain into a
      second, tighter loss cut on the downside -- the exact leak this
      design's F10 measured. See
      ``test_a_trail_armed_before_it_could_lock_in_breakeven``.

    The caller keeps sending whatever stop was last confirmed while this
    returns ``None``; nothing here ever constructs a value smaller than
    that, so a stale or frozen trail cannot lower the resting stop (section
    2.3: only up, ever). See
    ``test_a_trailing_stop_was_lowered_on_a_stale_quote``.
    """
    from tbot.compute.repricer import round_to_tick

    if distance is None or not math.isfinite(distance) or distance < 0:
        return None
    if hwm is None or not math.isfinite(hwm):
        return None
    trail = hwm - distance
    if trail < entry_price:
        return None
    floor_stop = base_stop
    if last_confirmed_stop is not None and math.isfinite(last_confirmed_stop):
        floor_stop = max(floor_stop, last_confirmed_stop)
    return round_to_tick(max(floor_stop, trail), "up")


def update_high_water_mark(
    *,
    prior_hwm: float,
    entry_price: float,
    previous: tuple[dt.datetime, float] | None,
    current: tuple[dt.datetime, float],
    previous_quote_age_s: float | None = None,
    current_quote_age_s: float | None = None,
    rules: ExitRules | None = None,
) -> float:
    """The high-water mark, moved only on evidence two *fresh* readings agree
    on.

    **A single reading can never raise it.** ``current`` is paired with the
    last reading before it (``previous``), and the *lesser* of the pair is
    the candidate -- so a one-cycle bid flash that reverts is discounted
    rather than trusted (design section 2.3). This is the opposite direction
    from the persistence rule this module's own header rejected for *firing*
    a stop (F11): raising a mark that can only ever ratchet the stop up is a
    one-way ratchet with no urgency behind it, so it can afford to wait for
    the second reading. A breach that must be sold on cannot.

    **Agreement between two readings is not evidence of a real price unless
    both readings are independently known to be fresh.** A delayed book
    (F1: 900s old on its best day) can repeat the exact same phantom-high
    print on every cycle it is asked, so two 60-second-apart *wallclock*
    readings agreeing with each other proves nothing about the *price* --
    it can just as easily prove the book has not moved. Trusting agreement
    alone let a single stale print, printed twice, manufacture the "second
    reading" this pairing rule exists to require. ``previous_quote_age_s``
    and ``current_quote_age_s`` are therefore checked against
    :attr:`ExitRules.trail_max_quote_age_s`, the same 30s freshness gate
    :func:`trail_distance` uses to freeze *sizing* -- this is the matching
    guard for the *mark* the sizing is measured from, because freezing one
    without the other lets the polluted mark survive the freeze and be used
    the moment a fresh quote finally unfreezes it. Unknown is not zero
    (CLAUDE.md section 2): an unsupplied age is treated exactly like a stale
    one, never like a fresh one. See
    ``test_a_trail_ratcheted_on_a_phantom_high_from_a_delayed_book`` and
    ``test_two_identical_stale_prints_moved_the_high_water_mark``.

    The candidate counts only when the two readings are also within
    :attr:`ExitRules.trail_hwm_max_gap_s` (default 90s) of each other; wider
    apart than that they no longer describe the same moment and neither
    proves the other was not itself a flash.

    **``current`` must not be older than ``previous``.** The two are meant to
    be consecutive readings in arrival order, ``previous`` taken first and
    ``current`` next; a ``current`` stamped *before* ``previous`` is a reading
    that arrived out of order (a retried or reordered request, a stale row
    replayed after a fresher one already updated this call), and pairing it
    as though it were the newer of the two invents an ordering nobody
    observed. The old check took the *absolute* gap between the two stamps,
    which is symmetric and does not notice this at all -- a `previous` stamped
    30s after `current` passed the same freshness-and-gap test a genuine
    `current`-after-`previous` pair would, and its lesser price still moved
    the mark. This freezes instead, exactly as it does for any other
    unusable pairing. See
    ``test_an_out_of_order_reading_raised_the_high_water_mark``.

    Never returns a value below ``prior_hwm`` -- there is no direction in
    which this function may lower the mark, only decline to raise it.

    ``previous`` is ``None`` on the very first reading (a restart, or a lot
    just opened): with nothing to pair against, the mark is left unmoved
    rather than trusted on one number.

    **Every timestamp must be timezone-aware** (CLAUDE.md section 1): a naive
    stamp on either ``previous`` or ``current`` raises ``ValueError`` rather
    than being silently read as the host's zone or compared against an aware
    stamp with a wrong-by-hours result. See
    ``test_a_naive_stamp_moved_the_high_water_mark``.

    See also ``test_a_one_cycle_bid_flash_pulled_the_stop_up``.
    """
    _require_aware(current[0])
    if previous is not None:
        _require_aware(previous[0])
    r = rules or ExitRules()
    _, px = current
    if px is None or not math.isfinite(px) or px <= 0:
        return prior_hwm
    if previous is None:
        return prior_hwm
    prev_ts, prev_px = previous
    curr_ts, _ = current
    if prev_px is None or not math.isfinite(prev_px) or prev_px <= 0:
        return prior_hwm
    for age in (previous_quote_age_s, current_quote_age_s):
        if (age is None or not math.isfinite(age) or age < 0
                or age > r.trail_max_quote_age_s):
            return prior_hwm
    gap = (curr_ts - prev_ts).total_seconds()
    if gap < 0:
        # `current` arrived stamped earlier than `previous` -- readings out
        # of order. Freeze rather than pair them as though `current` were
        # genuinely the newer of the two.
        return prior_hwm
    if gap > r.trail_hwm_max_gap_s:
        return prior_hwm
    candidate = min(px, prev_px)
    return max(prior_hwm, candidate)


@dataclass(frozen=True, slots=True)
class TrendVerdict:
    """The TR-DON(N) verdict for one position on the newest closed bar.

    ``fired`` is true only when an adverse edge has occurred on a closed bar
    since the position opened **and** the adverse state still holds on the
    newest closed bar (design section 3.3, points 1-2): an unfilled trend
    exit persists while the state holds and withdraws the moment it
    recovers, which is why this is recomputed fresh every cycle rather than
    latched once true.

    **``bar_ts``, if given, must be timezone-aware** (CLAUDE.md section 1: a
    naive datetime is an error, not a default-to-UTC guess). Refused at
    construction rather than left to fail confusingly deep inside
    ``should_exit``, which compares it against an aware ``now`` and
    ``opened_at`` -- a naive value there would either raise a bare
    ``TypeError`` far from its cause or, worse, be silently read as the
    host's zone by an intervening ``.astimezone()`` call and mis-time a bar
    by up to several hours, exactly the risk G-C's callers are relied on to
    guard against and must not have to remember to. See
    ``test_a_naive_trend_bar_stamp_raised_inside_should_exit``.
    """

    fired: bool
    bar_ts: dt.datetime | None = None
    reason: str = ""

    def __post_init__(self) -> None:
        if self.bar_ts is not None:
            _require_aware(self.bar_ts)


@dataclass(frozen=True, slots=True)
class MacdRsiExitVerdict:
    """The MACD/RSI strategy's reading of one of its OWN lots on the newest closed five-minute bar.

    Built by the app's producer (``tbot.shadow_learning.compute.macd_rsi.exit_reading`` on the closed bars, handed
    to the engine as ``Engine.macd_rsi_exit``) and applied by :func:`should_exit` at the
    ``MACD_RSI`` rung. ``should_exit`` holds no copy of the reading: it places the verdict in the
    precedence and re-checks what only it can (the bar had closed by ``now`` and closed after the
    fill, the bid it would sell at is fresh and PRINTED, and the gain is strictly positive).

    ``fired`` is **tri-state**: ``True`` the closed bars read as the reversal against the lot,
    ``False`` they were read and do not, ``None`` they could not be read (no chart, stale, warming,
    holes). Unknown is never a sale. ``bar_closes_at`` is when the bar the verdict read CLOSED;
    ``reason`` is the words for the operator (the exit detail and the exit look).

    **``bar_closes_at``, if given, must be timezone-aware** (CLAUDE.md section 1: a naive datetime
    is an error, not a default-to-UTC guess), refused at construction for the reason
    :class:`TrendVerdict` states: ``should_exit`` compares it with an aware ``now`` and
    ``opened_at``. See ``test_a_naive_indicator_bar_stamp_was_accepted``.
    """

    fired: bool | None
    bar_closes_at: dt.datetime | None = None
    reason: str = ""

    def __post_init__(self) -> None:
        if self.bar_closes_at is not None:
            _require_aware(self.bar_closes_at)


def donchian_trend_verdict(
    *,
    occ_symbol: str,
    closes: list[tuple[dt.datetime, float]],
    opened_at: dt.datetime,
    n: int | None = None,
    rules: ExitRules | None = None,
) -> TrendVerdict:
    """TR-DON(N): a call's adverse edge is a new N-bar low, a put's a new
    N-bar high, checked only on bars at or after the position opened.

    ``closes`` is a list of ``(bar_ts, close)`` pairs for **closed** bars
    only, oldest first -- whether a bar has finished printing is a fact
    about the bar feed (``BarSeries.closed_only``, owned elsewhere in this
    design) and this function trusts what it is given. ``should_exit``
    still re-checks bar age as a defence in depth (section 3.1;
    :attr:`ExitRules.trend_bar_interval_s`), because trusting a single
    caller to always filter correctly is exactly how a same-bar fill gets
    in.

    **A cross before the entry is not a signal on this position.** Only bars
    with ``bar_ts >= opened_at`` are ever looked at -- a position must not
    be sold on a trend that reversed before it existed. See
    ``test_a_cross_before_the_entry_was_read_as_a_new_trend_signal``.

    **The verdict persists until the trend recovers, and re-arms on any
    later edge (design section 3.3, points 1-2).** An adverse edge is a
    closed bar whose close breaks below (call) or above (put) its own
    rolling N-bar window. The **most recent** such edge since entry sets the
    level, the verdict fires while the newest closed bar's close stays
    beyond that level, it withdraws when the close recovers back inside it,
    and it arms again on any *later* edge -- so the state is walked forward
    bar by bar rather than settled once at the first edge found.

    A round-2 fix pinned the level to the **first** edge found walking
    forward from entry and never updated it again. That wording was wrong:
    once the trend recovered past that first edge and then made a *new*,
    later high or low with its own fresh breakdown, this kept comparing the
    newest close against the stale first-edge level -- which the recovery
    and the new rally had left far behind -- and read every later close as
    "inside" that level, permanently. Measured: an edge at 399 that recovers
    to 401, a rally to 475, then a 470->445 breakdown -- a second, entirely
    independent adverse move -- read against the first level (~400) as
    "recovered" forever and never fired again. See
    ``test_an_early_wobble_blinded_the_trend_exit_for_the_rest_of_the_position``.

    The walk therefore tracks state explicitly, one bar at a time: at each
    bar with a full N-bar window behind it, check whether *this* bar breaks
    *its own* rolling window (a fresh edge, which replaces the level and
    (re)arms the state regardless of what the state already was) and,
    failing that, whether the state is currently armed and the close has
    recovered back inside the level currently on record (which disarms it).
    A flat run at 400 for 12 bars, an edge at 390, and the very next bar at
    391 -- still 9 points below the level the edge was recorded at, and not
    itself a fresh edge against its own window -- stays armed rather than
    withdrawing after one bar, because 391 has not recovered past 400. See
    ``test_the_trend_exit_withdrew_while_the_close_was_still_below_the_level``
    and, for the recovery half,
    ``test_trend_withdraws_once_the_state_recovers``. This is recomputed
    fresh from the full history every call rather than latched in a field
    somewhere -- there is nowhere else it could live that a restart would
    not lose.

    Returns ``TrendVerdict(False, ...)`` -- never an exit -- when the contract
    side cannot be read from ``occ_symbol``, fewer than ``n`` usable bars
    since entry exist to measure a first window against, or no adverse edge
    has occurred on any closed bar since entry at all.
    """
    r = rules or ExitRules()
    window_n = n if n is not None else r.trend_donchian_n
    right = occ_symbol[-9:-8].upper() if len(occ_symbol) >= 9 else ""
    if right not in ("C", "P"):
        return TrendVerdict(False, reason="unreadable contract side")

    usable = [(ts, px) for ts, px in closes if ts >= opened_at]
    if len(usable) <= window_n:
        return TrendVerdict(
            False, reason=f"only {len(usable)} bars since entry, "
                          f"need more than {window_n}")

    # Walk every bar that has a full N-bar window behind it. `level`/`edge_ts`
    # always hold the MOST RECENT edge seen so far (for the reason string,
    # even once recovered); `active` is the current armed/disarmed state.
    level: float | None = None
    edge_ts: dt.datetime | None = None
    active = False
    for i in range(window_n, len(usable)):
        window = [px for _, px in usable[i - window_n:i]]
        window_level = min(window) if right == "C" else max(window)
        ts_i, close_i = usable[i]
        is_new_edge = (close_i < window_level if right == "C"
                       else close_i > window_level)
        if is_new_edge:
            level, edge_ts = window_level, ts_i
            active = True
        elif active:
            still_beyond = (close_i < level if right == "C"
                            else close_i > level)
            if not still_beyond:
                active = False

    newest_ts, _ = usable[-1]
    if level is None:
        return TrendVerdict(
            False, bar_ts=newest_ts,
            reason="no adverse edge on any closed bar since entry")

    if not active:
        return TrendVerdict(
            False, bar_ts=newest_ts,
            reason=f"TR-DON({window_n}) adverse edge at {level:.4f} "
                   f"on {edge_ts}, recovered")
    return TrendVerdict(
        True, bar_ts=newest_ts,
        reason=f"TR-DON({window_n}) adverse edge at {level:.4f} "
               f"on {edge_ts}, still holding")


def fresh_printed_bid(sellable: float | None, printed_bid: float | None,
                      quote_age_s: float | None, rules: ExitRules) -> float | None:
    """The bid an OPTIONAL rung may be measured on, un-rounded, or ``None`` when it is withheld.

    The three conditions of :func:`quick_profit_bid` and nothing else (that function is this one
    followed by the tick rounding): a readable bid, a FRESH quote, a PRINTED bid -- the lower of
    ``sellable`` and the printed bid, so a freshmark-shifted number the book never printed can
    neither trigger nor arm anything UPWARD. **The other direction is real:** a corrected bid
    that sits BELOW the printed one is the one returned, so it can fire a sale (the independent
    verifier's oracle sold 187 of 800 one-second paths on a modelled-lower bid). On the Webull
    real-time chain the mark is the mid and ``sellable`` is the bid, so that case is unreachable
    there; it needs a corrected mark. It sells early at a bid the venue would still pay, never
    at a price nobody offers. Split out for the give-back rung (PROFIT-TURN), which
    compares a bid with its own peak and must not have the tick rounding invent or hide a fall:
    rounding 4.03 and 4.02 both to 4.00 reads a falling bid as flat. On a real print (already
    on its tick) the two functions agree to the cent.
    """
    if sellable is None or not math.isfinite(sellable) or sellable <= 0.0:
        return None
    age = quote_age_s
    if (age is None or not math.isfinite(age) or age < 0.0
            or age > rules.trail_max_quote_age_s):
        return None
    bid = float(sellable)
    if printed_bid is not None:
        if not math.isfinite(printed_bid) or printed_bid <= 0.0:
            return None
        bid = min(bid, float(printed_bid))
    return bid


def quick_profit_bid(sellable: float | None, printed_bid: float | None,
                     quote_age_s: float | None, rules: ExitRules) -> float | None:
    """The bid the quick-profit tier may be measured on, or ``None`` when it is withheld.

    Three conditions, each the mistake a reviewer found in the first build:

    * **A readable bid.** ``sellable`` must be a finite positive number. No bid, no fire: an
      optional profit tier that fires on a mid nobody bid is the TREND mistake again.
    * **A fresh quote.** ``quote_age_s`` must be finite, non-negative and at most
      :attr:`ExitRules.trail_max_quote_age_s`; ``None`` is unknown and unknown counts as
      stale. The live build computed the age and never passed it, so a $12 "profit" was
      sold off a bid nobody had seen in forty minutes.
    * **A printed bid.** ``sellable`` is the corrected mark less the half spread, which after a
      freshmark shift is a modelled price the book never printed, while the order is struck at
      the worse of that and the PRINTED bid. Reviewer reproduction: recorded 1.14/1.18, paid
      1.20, shifted mid 1.36 -> sellable 1.34 fired "+$14", the order went out at 1.14 and
      booked -$6.00 labelled ``quick_profit``. The price returned is the lower of the two,
      rounded DOWN to the tick the way :func:`exit_limit` rounds the limit, so the trigger
      can never exceed what the order can book. ``printed_bid=None`` is "none supplied" and
      leaves ``sellable``; a non-finite or non-positive one is a bid the order cannot be
      struck at, and withholds the tier.

    The three conditions are :func:`fresh_printed_bid`'s; this adds only the tick rounding.
    """
    bid = fresh_printed_bid(sellable, printed_bid, quote_age_s, rules)
    if bid is None:
        return None
    from tbot.compute.repricer import round_to_tick

    bid = round_to_tick(bid, "down")
    return bid if bid > 0.0 else None


def quick_profit_target(dollars: float, fraction: float, price_paid: float | None) -> float:
    """A lot's take-profit in dollars a contract: ``max(dollars, fraction x price paid x 100)``.

    **The ONE function** (FRIDAY-MODE, 19 Oct 2026). The exit ladder's quick-profit rung
    (:func:`should_exit`) sells a lot once its fresh printed bid is this far above the price paid,
    and R6, the opening drive, the signal desk, the candidate funnel and the page
    (:mod:`tbot.risk.cost_gate`) ask whether a contract's friction clears one quarter of THIS
    number. Two copies of it is exactly the parallel predicate this repository has been bitten by
    (``test_the_cost_gate_line_was_computed_in_two_places``): R6 would compare a target the exit
    never sells at.

    ``price_paid`` is the per-share price (the fill for the exit, the buy limit for the gate).
    **Unknown is not zero, and here the conservative answer is the flat floor:** a price that is
    missing, not a number, not finite or not positive, and a fraction that is not a finite
    positive number, return ``dollars`` unchanged -- the pre-FRIDAY-MODE tier. The fraction can
    only RAISE the target, never lower it below the floor. Rounded to a hundredth of a cent so a
    product like 0.04 x 15.00 x 100 is 60.0 and not 60.00000000000001. Never raises.
    """
    floor = float(dollars)
    if (price_paid is None or isinstance(price_paid, bool)
            or not isinstance(price_paid, (int, float)) or not math.isfinite(price_paid)
            or price_paid <= 0.0):
        return floor
    if (isinstance(fraction, bool) or not isinstance(fraction, (int, float))
            or not math.isfinite(fraction) or fraction <= 0.0):
        return floor
    return round(max(floor, float(fraction) * float(price_paid) * 100.0), 4)


def profit_target_rules(rules: ExitRules, target: Any, ask: Any) -> ExitRules:
    """``rules`` for ONE lot that has a profit target of its own, in dollars a contract.

    MACD-RSI (18 Oct 2026; the operator, about the MACD/RSI strategy's lots only: "if it sees $30 or
    $40, it has to sell it"). The existing quick-profit tier (:func:`quick_profit_bid`, with every
    safeguard it carries: a fresh quote, a PRINTED bid, the tick rounding) is the one rung that
    sells a gain at paid + N dollars, so a lot with a target of its own is given THAT tier at ITS
    number, in place of the global one -- no new rung, no new reason. Pure; never raises. The engine
    (``Engine._rules_for_position``) calls it with the answer of the app's hook and the lot's quote:

    * ``target`` that is not a finite number over zero (``None``, zero, a negative, NaN, infinity, a
      bool, a string): the lot has no target of its own and ``rules`` is returned UNCHANGED -- the
      same object, so a lot the hook did not name is decided on exactly the rules it always was;
    * a target on a TWO-SIDED book (``ask`` a finite number over zero): the tier switched ON at
      ``target`` dollars (the global tier's own number, and whether it was on, are replaced for
      this lot only);
    * a target on a book with no ask (missing, NaN, zero, negative): the tier switched OFF for this
      lot -- no target sale on a one-sided book, and the global tier must not sell a lot whose
      target is higher. (The tier already withholds on a quote with no mid, because the engine's
      ``sellable`` is then ``None``; this says it here as well, where the target is applied.)

    See ``test_the_twelve_dollar_tier_sold_a_macd_rsi_lot_before_its_thirty_dollar_target``.
    """
    if (target is None or isinstance(target, bool) or not isinstance(target, (int, float))
            or not math.isfinite(target) or target <= 0.0):
        return rules
    if (ask is None or isinstance(ask, bool) or not isinstance(ask, (int, float))
            or not math.isfinite(ask) or ask <= 0.0):
        return replace(rules, quick_profit_enabled=False)
    return replace(rules, quick_profit_enabled=True, quick_profit_dollars=float(target))


def should_exit(
    *,
    now: dt.datetime,
    entry_price: float,
    mark: float | None,
    opened_at: dt.datetime,
    expiry: dt.date,
    theta: float | None = None,
    sellable: float | None = None,
    rules: ExitRules | None = None,
    occ_symbol: str = "",
    trend: float | None = None,
    trail_stop: float | None = None,
    trail_sized_this_cycle: bool = False,
    trend_verdict: TrendVerdict | None = None,
    qty: int = 1,
    exit_fees: float | None = None,
    quote_age_s: float | None = None,
    printed_bid: float | None = None,
    peak_bid: float | None = None,
    giveback: GivebackReading | None = None,
    macd_rsi_exit: MacdRsiExitVerdict | None = None,
) -> ExitDecision:
    """Decide whether to close one position.

    Checked in order of severity: the reasons that lose the whole position come
    before the ones that lose part of it.

    ``sellable`` is the price this position can actually be sold at *now*, on
    the same basis as ``mark`` -- see :func:`sellable_mark`. The stop is
    measured against it, because a stop is a sell and the mid is a price nobody
    is offering. It is optional and falls back to ``mark``: an unreadable spread
    must never be the reason a stop does not fire.

    ``trend`` (a signed fractional move of the underlying, from
    :class:`SpotTrail`) is unrelated to ``trend_verdict`` below, despite the
    name: it only ever *extends* a hold already past ``max_hold_hours`` (step
    10) and predates this design. It is kept exactly as it was --
    DESIGN-exits-v2.md section 3.4 leaves TIME and the hold extension
    unchanged.

    ``trail_stop`` and ``trend_verdict`` are DESIGN-exits-v2.md sections 2 and
    3, both off by default and both gated a second time inside this function
    regardless of what a caller passes:

    * ``trail_stop`` is the trailing stop's current desired level (from
      :func:`desired_stop`), an absolute dollar price. While
      ``rules.trailing_enabled`` is ``True``, ``ExitReason.TRAIL`` fires the
      moment the sellable price (or the mark, on the same fallback as STOP)
      is at or within one tick of it -- on *whatever* quote there is, stale
      or not, the same rule STOP already follows and F11 (module header)
      explains: a firing rule is never gated on freshness, only a raising
      one is (see :func:`desired_stop`, :func:`trail_distance`). The
      one-tick widening is design section 1.3, "never send a stop that is
      already marketable": a stop within a tick of the bid would either be
      rejected by the venue as already marketable or fill immediately
      anyway, so it is never worth resting -- this function exits on it
      directly instead. See
      ``test_a_desired_stop_above_the_bid_was_sent_instead_of_exiting``.
    * ``trail_sized_this_cycle`` (DESIGN-live-trail-2026-09-28.md section
      S4) says whether *this* call's own ``trail_distance`` accepted every
      one of its inputs, as opposed to freezing -- the caller knows this
      because it is the one that called ``trail_distance``; ``trail_stop``
      alone cannot say it, because a frozen trail still carries forward
      whatever stop was last confirmed. ``False`` by default, so an old
      caller (the research replay, or any caller written before this
      parameter existed) gets exactly today's TARGET behaviour. While it is
      ``True``, and ``rules.trailing_enabled`` is ``True``, and
      ``trail_stop`` is a real level at or above ``entry_price`` (the one
      ``desired_stop`` itself ever constructs -- refused here the same way
      an impossible one would be, as a second, independent check of what
      the caller should already have ensured), ``ExitReason.TARGET`` is
      suppressed for this cycle: the position keeps running under the
      trail rather than being sold at the fixed +50%, and it exits instead
      when the sellable price falls back to the trailing stop (``TRAIL``,
      below) or to whatever other rule fires first. Every other
      combination -- the switch off, no trail yet active, or an active
      trail that could not be sized this cycle (a feed gap, a stale quote,
      a spread gone wide) -- fires TARGET exactly as it always has: design
      section S4's own invariant is "there must never be a state in which
      a position above +target has neither a firing target nor an active
      trail." See ``test_a_winner_with_no_sizable_trail_lost_its_target``,
      ``test_the_fixed_target_sold_a_winner_the_trail_was_holding`` and
      ``test_a_frozen_trail_suppressed_the_target``.
    * ``trend_verdict`` is a :class:`TrendVerdict` from
      :func:`donchian_trend_verdict` (or an equivalent rule). While
      ``rules.trend_mode == "act"``, ``ExitReason.TREND`` fires only when the
      verdict's bar is both closed (at least
      ``rules.trend_bar_interval_s`` seconds old -- a second, independent
      check of what the caller should already have ensured) and at or after
      ``opened_at``, **and** the position is presently in profit **net of
      its own sale**: ``(sellable - entry_price) * 100 * qty - exit_fees >
      0`` (design section 3.3 point 3, fees.py:278's ``round_trip_fees``).
      This is a dollar check, not the fractional ``stop_change`` STOP and
      TRAIL use, because a raw price change cannot answer "is this actually
      worth closing" on its own: round-trip friction runs $15-46 a contract
      (CLAUDE.md section 4), so a gross cent of profit can be a net loss the
      moment it is realised, and firing TREND there would be a disguised
      second stop wearing a profit-only label -- exactly the harm this gate
      exists to rule out (F10). ``qty`` defaults to 1 (one contract) and
      ``exit_fees`` to ``None``; unknown is not zero (CLAUDE.md section 2),
      so an unsupplied ``exit_fees`` is never read as free -- it falls back
      to :attr:`ExitRules.trend_exit_fees_assumed` scaled by ``qty``, the
      conservative (worst measured) end of the round-trip range, the same
      pattern ``assumed_daily_decay`` follows for theta. A losing position
      is never closed under ``ExitReason.TREND`` (design D2; F10's measured
      record on the loss side is 0 wins in 6 stops). In ``"shadow"`` or
      ``"off"`` mode this parameter changes nothing about the returned
      decision. See
      ``test_a_trend_exit_fired_on_a_gross_profit_that_was_a_net_loss_after_fees``.

    ``quote_age_s`` and ``printed_bid`` are read by ``QUICK_PROFIT`` and by nothing else, and
    each answers a different way the tier could fire on a price the position cannot sell at
    (QUICK-PROFIT-2, 2026-10-13; see :func:`quick_profit_bid`):

    * ``quote_age_s`` is how old the quote behind ``sellable`` is. The tier is an OPTIONAL
      profit-taking rung, so unlike STOP it is withheld on a quote that is stale or of
      unknown age -- ``None`` is unknown, and unknown counts as stale, exactly as
      ``exit_arms._readable`` and the trail's raise gate read it. A caller that does not
      pass it gets no quick profit, which is the safe direction for a rung that can only
      sell a winner early. See
      ``test_a_quick_profit_was_sold_off_a_bid_nobody_had_seen_in_forty_minutes``.
    * ``printed_bid`` is the bid the book printed for this contract, the price the sell
      order is struck at (:func:`exit_limit` takes the worse of it and ``sellable``, and the
      fill is priced at the worse of the recorded and corrected views). ``sellable`` can be
      a freshmark-SHIFTED modelled mark the book never printed; the gain is therefore
      measured on the lower of the two, so the trigger can never exceed what the order can
      book. ``None`` means "no printed bid supplied" (a replay, a test) and leaves
      ``sellable`` alone; a NON-FINITE or non-positive one withholds the tier, because the
      order would then be struck at the minimum tick. See
      ``test_a_quick_profit_fired_on_a_modelled_bid_the_book_never_printed``.

    ``peak_bid`` is read by ``LOSER_CUT`` and by nothing else (STACK-1 / DYN-LITE): the highest
    readable PRINTED bid this lot has had since its own fill, from
    :mod:`tbot.risk.loser_cut`, or ``None`` when the path since the fill is not established (a
    restart the recorded book could not bridge, an unread stretch, another venue's lot). It is
    **unknown, never zero**: with ``None`` the cut does not fire, because "never reached +$5" is a
    claim about the whole path and a hole in the path cannot support it. The stop is the backstop
    for every lot the cut declines. See ``test_a_loser_cut_forgot_the_peak_after_a_restart``.

    ``giveback`` is read by ``GIVEBACK`` and by nothing else (PROFIT-TURN): the verdict of
    :func:`tbot.risk.exit_arms.giveback_step` for this cycle -- once a fresh printed bid has been
    at or above paid + ``giveback_gate_dollars``, a fresh printed bid at least
    ``max(two ticks, giveback_fraction x the peak gain)`` below the highest one since the fill.
    This function holds no copy of that rule: it applies the verdict at its place in the
    precedence and re-checks, as the quick-profit tier does, that the bid it would sell at is
    still a fresh, PRINTED one (:func:`fresh_printed_bid`). ``None``, an unknown verdict
    (``fired`` None), a lot not eligible after a restart and a switch that is off sell nothing.
    See ``test_a_gain_that_turned_was_held_to_the_clock``.

    ``macd_rsi_exit`` is read by ``MACD_RSI`` and by nothing else (MACD-RSI, 18 Oct 2026): the
    :class:`MacdRsiExitVerdict` the engine's producer built for a lot the MACD/RSI strategy
    opened. The rung sells only when ALL of these hold: ``rules.macd_rsi_exit_enabled``, a long
    lot (``qty > 0``), a verdict with ``fired is True``, a ``bar_closes_at`` that is at or before
    ``now`` (the bar it read had closed) and after ``opened_at`` (a bar that closed after the
    fill), a fresh PRINTED bid (:func:`fresh_printed_bid`) and a gain over the price paid that is
    STRICTLY positive -- a bid at exactly the price paid, under it, stale, of unknown age or only
    modelled sells nothing here (the stop and the clock are the loss side's); and unlike the
    give-back, a ``printed_bid`` of ``None`` ("none supplied") is no sale too. ``None``, an
    unknown verdict (``fired`` None) and a verdict that did not fire change nothing: with the
    switch off, or any of those, the function returns exactly what it returned without the
    argument. See ``test_the_exit_ladder_changed_when_the_indicator_exit_was_added``.

    Precedence (section 3.4): expired, UNPRICEABLE, DTE floor, SESSION_END,
    TARGET, **QUICK_PROFIT**, STOP, **GIVEBACK**, **MACD_RSI**, **TRAIL**, **TREND**,
    **LOSER_CUT**, THETA, TIME/hold-extension.
    """
    r = rules or ExitRules()

    # 0. A naive clock is an error, before anything reads it. Steps 1, 3 and 4
    #    call `now.astimezone(ET)`, which on a naive value does not raise -- it
    #    silently reads it as the *host's* zone -- and only step 6 refused one,
    #    after expiry, the DTE floor, the flatten and the price limits had
    #    already decided on the guessed zone. No live caller passes one: the
    #    engine's `tick` raises in `market_date` first, and the lab and both
    #    replays stamp in UTC. See `test_naive_exit_clock_is_refused.py`.
    _require_aware(now)

    # 1. Already expired, and this is checked **before** the mark, because the
    #    two guards raced and the pricing one always won.
    #
    #    An expired contract is unmarkable by construction: it has dropped out
    #    of the chain, both mark producers skip a quote with no mid, and no
    #    snapshot on any later cycle will ever carry it again. So the mark was
    #    always None by the time this was reached, guard 2 below returned
    #    UNPRICEABLE first, and ``EXPIRY`` "already expired" -- the branch
    #    written for exactly this -- was dead code that could not be reached by
    #    any input.
    #
    #    The reason recorded is not cosmetic. UNPRICEABLE says "the feed did
    #    not price something", which is a transient whose remedy is to wait;
    #    ``Portfolio.unpriceable`` then names the position, the ladder returns
    #    L1_FROZEN and ``may_open`` is False for the life of the process,
    #    because no cycle can ever clear a condition that is a permanent fact
    #    about the contract rather than about the feed. Two facts with opposite
    #    remedies were being reported as one, and the desk was shut on the
    #    wrong one. See ``Engine._mark_the_expired`` for the other half.
    #
    #    It needs no mark, no entry price and no spread -- only a date -- so
    #    nothing below it can be reached in a worse state by this ordering.
    days_left = (expiry - now.astimezone(ET).date()).days
    if days_left < 0:
        return ExitDecision(ExitReason.EXPIRY, "already expired", urgency="immediate")

    # 2. No usable mark. Exiting blind is bad; holding blind is worse, because
    #    the position cannot be risk-managed and the ladder freezes on it.
    #
    #    Non-finite is checked, not just None, and this is the harder half. A
    #    NaN mark defeats every guard below it -- `nan >= 0.50`, `nan <= -0.50`
    #    and `nan < 0` are all False -- so it fell past TARGET and past STOP and
    #    landed on HOLD, describing the position as "nan%, held 0.4 trading
    #    hours". The one input that means "this price is broken" produced the
    #    one answer that means "this position is fine", silently, on every
    #    cycle. Python's json module parses a bare `NaN` token by default and
    #    chain.py already carries that incident for `mid`; the exit path must
    #    not assume its caller filtered it. Zero and negative go the same way:
    #    a mark at or below zero is not a cheap option, it is a broken field,
    #    and it divides into a -100% that would fire STOP for the wrong reason.
    if (mark is None or not math.isfinite(mark) or mark <= 0.0
            or not math.isfinite(entry_price) or entry_price <= 0):
        return ExitDecision(ExitReason.UNPRICEABLE, "no mark available",
                            urgency="immediate")

    # 3. The DTE floor. A contract must never be allowed to expire in the book,
    #    and ``min_dte_to_hold`` says how many days one must still have to be
    #    carried past the cutoff at all. This is the same guard as step 1, at a
    #    different distance: at the default floor of one day, "below the floor"
    #    is exactly the set that used to be hard-coded there as
    #    ``days_left == 0``. The field had been declared and never read, so a
    #    configuration that wanted to refuse anything shorter-dated had no way
    #    to say so.
    to_close = _hours_until_close(now)
    if (days_left < r.min_dte_to_hold and to_close is not None
            and to_close * 60 <= r.expiry_close_before_end_min):
        return ExitDecision(ExitReason.EXPIRY,
                            f"{days_left}d to expiry is under the "
                            f"{r.min_dte_to_hold}d floor, "
                            f"{to_close * 60:.0f} min to close",
                            urgency="immediate")

    # 4. Session end. Nothing in this universe is carried overnight.
    if to_close is not None and to_close * 60 <= r.close_before_end_min:
        return ExitDecision(ExitReason.SESSION_END,
                            f"{to_close * 60:.0f} min to close", urgency="immediate")

    # 5. Price limits.
    #
    #    The target is measured on the mark and the stop on the *sellable*
    #    price, and the asymmetry is deliberate rather than an oversight.
    #
    #    A stop that fires half a spread late books a loss deeper than the rule
    #    says, and nothing later takes it back: the position is gone at that
    #    price. A target that fires half a spread late books nothing at all --
    #    the position simply keeps running under the same stop, clock and decay
    #    guards, so the error is bounded and self-correcting.
    #
    #    Measured, over 139,000 replayed positions (139 contracts from the live
    #    2026-09-10 Cboe book carried along the running bot's own recorded spot
    #    path for 2026-09-08, 09 and 10, marks lagged the measured 900s):
    #
    #        stop mid / target mid   the rule as it stood        $0
    #        stop bid / target mid   this module now             +$2,947
    #        stop bid / target bid   both moved                    +$684
    #
    #    Moving the target as well gives back $2,263 of the $2,947, because a
    #    target reached and then missed is a winner turned into a two-hour hold
    #    on a decaying asset. So the stop moves and the target does not, and the
    #    reason is in the numbers rather than in the symmetry.
    change = (mark - entry_price) / entry_price
    # TARGET is suppressed only while a live trailing stop is holding this
    # position open in its place -- DESIGN-live-trail-2026-09-28.md section
    # S4 -- and only under every one of these, independently re-checked here
    # rather than trusted from the caller (the same defence in depth this
    # module already applies to TREND's own bar-closed check below):
    #   * `r.trailing_enabled` -- the switch itself;
    #   * `trail_stop` is a real, positive, at-or-above-entry level -- the
    #     trail has actually activated for this position. `desired_stop`
    #     only ever returns a value at or above `entry_price` (design
    #     section 2.2: it activates only once it can lock in breakeven or
    #     better), so a `trail_stop` below it is not one `desired_stop`
    #     itself would ever construct, and it is refused here exactly as an
    #     unknown one would be;
    #   * `trail_sized_this_cycle` -- this cycle's own `trail_distance` call
    #     accepted every one of its inputs, rather than freezing. An active
    #     trail that is *frozen this cycle* (a feed gap, a stale quote, a
    #     spread gone wide) must give TARGET back: an un-raisable trail must
    #     not be what keeps a spiking winner open with no exit able to act
    #     on new information. See `test_a_frozen_trail_suppressed_the_target`.
    # Every other state -- the switch off, no trail yet active, or an active
    # trail that cannot be sized this cycle -- fires TARGET exactly as it
    # always has: section S4's own invariant is that a position above
    # +target must never be left with neither a firing target nor an active
    # trail. See `test_a_winner_with_no_sizable_trail_lost_its_target` and
    # `test_the_fixed_target_sold_a_winner_the_trail_was_holding`.
    trail_is_holding_this_position_open = (
        r.trailing_enabled
        and trail_stop is not None
        and math.isfinite(trail_stop)
        and trail_stop >= entry_price
        and trail_sized_this_cycle
    )
    if _reached_target(change, r.target_fraction) and not trail_is_holding_this_position_open:
        return ExitDecision(ExitReason.TARGET, f"{change:+.0%} against a "
                                               f"{r.target_fraction:+.0%} target")
    # QUICK_PROFIT: where TARGET sits in the precedence list, and checked after it, so
    # a position the old ladder would have sold is sold, and named, exactly as before.
    #
    # Three things about the number it fires on. (1) The BID (`sellable`), not the mark:
    # the sale happens at the bid, so a trigger on the mid books a profit smaller than the
    # one the rule quotes by half a spread plus the fees. (2) No bid, no fire -- an
    # unreadable spread falls back to the mark for the STOP, because a stop that does not
    # fire loses money; an optional profit tier that fires on a mid nobody bid is the
    # TREND mistake again (unknown is not zero), so it is withheld. (3) A long, bought lot
    # only: `qty` must be positive. A short is a leg this bot never closes by selling, and
    # the engine refuses to evaluate one at all (BOOK SHORT); this is the function's own
    # second gate. (4) A quote that is FRESH and a bid that was PRINTED: see
    # `quick_profit_bid`. The stop is never gated on either, because a stop that does not
    # fire loses money; this rung can only sell a winner early, so doubt withholds it.
    #
    # Deliberately NOT suppressed by an active trail, unlike the +50% target (S4). The
    # target is the rung the trail exists to run past; this tier is the opposite instruction
    # -- a position that is up a little is SOLD -- and an active trail needs the bid to have
    # risen by its own distance first, which is exactly the position this tier is for.
    if (r.quick_profit_enabled and qty > 0
            and math.isfinite(r.quick_profit_dollars) and r.quick_profit_dollars > 0.0):
        qp_bid = quick_profit_bid(sellable, printed_bid, quote_age_s, r)
        if qp_bid is not None:
            # Whole hundredths of a cent, not raw floats: 1.07 - 0.95 is not exactly 0.12.
            gain = round((qp_bid - entry_price) * 100.0, 4)
            # The lot's take-profit: the larger of the flat dollars and `quick_profit_fraction`
            # of the price paid (FRIDAY-MODE). The very function R6 compares friction against.
            qp_target = quick_profit_target(
                r.quick_profit_dollars, r.quick_profit_fraction, entry_price)
            if gain >= qp_target:
                return ExitDecision(
                    ExitReason.QUICK_PROFIT,
                    f"the bid ${qp_bid:.2f} is ${gain:.2f} a contract above the "
                    f"${entry_price:.2f} paid, against a ${qp_target:.2f} "
                    f"quick profit")
    # Unknown is not zero: with no readable spread the stop falls back to the
    # mark, which is exactly the behaviour that stood before. What must never
    # happen is a stop that does not fire because a quote could not be read.
    if sellable is not None and math.isfinite(sellable) and sellable > 0.0:
        stop_change, basis = (sellable - entry_price) / entry_price, "bid"
    else:
        stop_change, basis = change, "mark"
    if _reached_stop(stop_change, r.stop_fraction):
        detail = (f"{stop_change:+.0%} on the {basis} against a "
                  f"-{r.stop_fraction:.0%} stop")
        if basis == "bid":
            # Provenance travels: the operator reading this has to be able to
            # tell a stop the mid would also have fired from one the spread
            # alone brought forward.
            detail += f" (the mark shows {change:+.0%})"
        return ExitDecision(ExitReason.STOP, detail)

    # 5b. GIVEBACK (PROFIT-TURN, 13 Oct 2026). The operator, about 13:16 ET: "Whenever you
    #     think that, whenever you see profits and or whenever you think it goes down, you have
    #     to exit it. Whatever gains you got."
    #
    #     Placed after TARGET, QUICK_PROFIT and STOP -- every rule that already sells keeps its
    #     own name and its own price -- and before TRAIL, TREND and LOSER_CUT, so it only
    #     converts what would have been one of those, THETA, TIME or a hold. It cannot sell a
    #     lot that never printed paid + the gate (that is the loser cut's lot), and a lot cannot
    #     be both.
    #
    #     **Never under the price paid.** The rung protects a GAIN: a bid that has gapped from
    #     the peak to under what was paid has no gain left, and selling there would turn a
    #     drawdown into a realised loss at the reading that may be its low. That lot is the
    #     stop's (25% on paper, which comes first), the loser cut's and the clock's. One recorded
    #     real lot (a put that printed +$5, gapped to -$18 in two minutes and was back to -$2 at
    #     the hour) is the entire difference this made in the replay: one lot, a description.
    #
    #     No copy of the rule lives here. ``giveback`` is the verdict of
    #     `exit_arms.giveback_step`, which a one-cent flicker does not trip at any read rate
    #     (it is not invariant to the read rate: a faster read sells more often); what
    #     this block adds is the gate that the rung is on, a long lot, and -- the same defence
    #     in depth TREND applies to its bar -- that the bid it sells at is STILL fresh and
    #     printed on this call. An optional rung that can only sell early is withheld on doubt
    #     (unknown is not zero), unlike STOP.
    if (r.giveback_enabled and qty > 0 and giveback is not None and giveback.eligible
            and giveback.fired is True and math.isfinite(r.giveback_gate_dollars)
            and r.giveback_gate_dollars > 0.0):
        gb_bid = fresh_printed_bid(sellable, printed_bid, quote_age_s, r)
        # Never under the price paid (the verdict says so too; re-checked here like the bid is):
        # the rung protects a gain, and a bid already under what was paid is the stop's lot.
        if gb_bid is not None and round((gb_bid - entry_price) * 100.0, 2) >= 0.0:
            gain = round((gb_bid - entry_price) * 100.0, 2)
            peak = giveback.peak_bid
            if peak is not None and math.isfinite(peak):
                peak_gain = round((peak - entry_price) * 100.0, 2)
                was = (f"the peak bid ${peak:.2f} "
                       f"({'+' if peak_gain >= 0 else '-'}${abs(peak_gain):.2f} a contract, "
                       f"gate +${r.giveback_gate_dollars:.2f}) less {r.giveback_fraction:.0%} of "
                       f"its gain, and at least two ticks")
            else:
                was = "the lot's peak bid"
            sold = f"sold at +${gain:.2f} a contract against the ${entry_price:.2f} paid"
            return ExitDecision(
                ExitReason.GIVEBACK,
                f"the bid ${gb_bid:.2f} is at or below {was}; {sold}")

    # 5c. MACD_RSI (MACD-RSI, 18 Oct 2026). The operator, 18 Oct 2026, about the MACD/RSI
    #     strategy only: "when macd and rsi at lowest and buy it will go up and sell max money
    #     and when macd and rsi in top it iwll come down" -- a lot the strategy opened is sold
    #     into profit when the closed five-minute bars read as the reversal against it.
    #
    #     Placed after TARGET, QUICK_PROFIT, STOP and GIVEBACK -- every rule that already sells
    #     keeps its own name and its own price -- and before TRAIL, TREND, LOSER_CUT, THETA and
    #     the clock, so it only converts what would have been one of those, or a hold. With the
    #     switch off, or with no verdict, or a verdict that did not fire (or could not be read),
    #     nothing below the guard runs and the function returns what it returned before.
    #
    #     No copy of the reading lives here (``macd_rsi.exit_reading`` is the one place that
    #     reads the bars); this block adds the gate that the rung is on, a long lot, and the
    #     three defences every optional sell-early rung carries, re-checked on this call rather
    #     than trusted from the producer:
    #       (a) the bar the verdict read had CLOSED (``now >= bar_closes_at``) and closed AFTER the
    #           fill (``bar_closes_at > opened_at``): a reversal that happened before the lot
    #           existed, or on a bar still forming, is the same-bar fill in another costume
    #           (CLAUDE.md section 5);
    #       (b) the bid it sells at is fresh and PRINTED (:func:`fresh_printed_bid`): an optional
    #           rung that can only sell early is withheld on doubt (unknown is not zero), unlike
    #           STOP, and a modelled bid is a price nobody offered. Stricter than the give-back
    #           and the quick-profit tier on one point: ``printed_bid=None`` ("none supplied", a
    #           replay or a test) leaves ``sellable`` standing for them, but a sale "at the top"
    #           of a gain is never struck on a price whose print is unknown, so here no printed
    #           bid supplied is no sale. The engine always supplies the quote's own bid;
    #       (c) **never at or under the price paid.** The gain is measured in whole cents on that
    #           bid and must be STRICTLY positive: a reversal read on a lot that is not in profit
    #           is the stop's and the clock's, and selling at the paid price is a round trip that
    #           paid the spread for nothing.
    if (r.macd_rsi_exit_enabled and qty > 0 and macd_rsi_exit is not None
            and macd_rsi_exit.fired is True and macd_rsi_exit.bar_closes_at is not None
            and now >= macd_rsi_exit.bar_closes_at and macd_rsi_exit.bar_closes_at > opened_at
            and printed_bid is not None):
        mr_bid = fresh_printed_bid(sellable, printed_bid, quote_age_s, r)
        if mr_bid is not None:
            mr_gain = round((mr_bid - entry_price) * 100.0, 2)
            if mr_gain > 0.0:
                return ExitDecision(
                    ExitReason.MACD_RSI,
                    f"{macd_rsi_exit.reason or 'the closed five-minute bars read as the reversal'}"
                    f"; sold at the bid ${mr_bid:.2f}, +${mr_gain:.2f} a contract against the "
                    f"${entry_price:.2f} paid")

    # `basis`/`stop_change` computed for STOP above are reused for TRAIL and
    # TREND below: both measure the same sellable-first, mark-fallback price
    # STOP already settled on, so the three price rules never disagree about
    # what "the position's change" means. `fire_price` is that same price as
    # an absolute dollar figure rather than a fraction of entry -- TRAIL
    # compares it to an absolute stop level and TREND's fee-netted profit
    # check needs a dollar amount, not a percentage.
    fire_price = sellable if (sellable is not None and math.isfinite(sellable)
                              and sellable > 0.0) else mark

    # 6. The trailing stop (DESIGN-exits-v2.md section 2), off unless
    #    `rules.trailing_enabled` is True. `trail_stop` is an absolute dollar
    #    price -- the level `desired_stop` last computed -- and this fires the
    #    moment the position could only be sold at or below it, OR the moment
    #    the stop is close enough to the sellable price that sending it to
    #    the venue would be pointless or harmful (design section 1.3, "never
    #    send a stop that is already marketable"): a stop within one tick of
    #    the bid would either be rejected as already-marketable or fill at
    #    once anyway, so resting it is never the right move -- the in-process
    #    exit fires this cycle instead. The comparison is therefore
    #    `trail_stop >= fire_price - MIN_TICK` (in whole cents, see below),
    #    not `fire_price <= trail_stop`: the two agree everywhere except that
    #    one-tick band, and a stop one tick *below* the bid used to return
    #    HOLD there -- measured, stop 2.34 against bid 2.35 gave HOLD --
    #    exactly the case section 1.3 exists for. See
    #    `test_a_desired_stop_above_the_bid_was_sent_instead_of_exiting`.
    #
    #    Deliberately on the same basis as STOP (`stop_change`'s numerator),
    #    and deliberately with **no** freshness check of any kind: F11 (this
    #    module's own header) measured that refusing to act on a stale mark
    #    costs $54,470 over 139,000 replayed positions, because freshness may
    #    only ever *add* an exit, never take one away. `trail_stop` was itself
    #    computed from a fresh quote when it was set (`trail_distance`'s
    #    `quote_age_s` gate) -- that gate belongs to *raising* the stop, not to
    #    firing it, and conflating the two was exactly the mistake
    #    `test_a_stale_trail_quote_stopped_the_trail_exit_from_firing` is
    #    named after.
    if (r.trailing_enabled and trail_stop is not None
            and math.isfinite(trail_stop) and trail_stop > 0
            # Compared in whole cents, not raw floats: `2.35 - 0.01` does not
            # land on exactly `2.34` in binary floating point (it lands on
            # 2.3400000000000003), and a stop priced at precisely the
            # one-tick boundary must not miss this guard -- or, the other
            # direction, be let through one that is not actually there --
            # by a rounding error far smaller than a cent. MIN_TICK is
            # exactly one cent, so this is exact for any tick-aligned price.
            and round(trail_stop * 100) >= round(fire_price * 100) - round(MIN_TICK * 100)):
        return ExitDecision(
            ExitReason.TRAIL,
            f"{basis} {fire_price:.2f} at or within one tick of the "
            f"trailing stop {trail_stop:.2f} -- marketable, exiting rather "
            f"than resting an order (design section 1.3)")

    # 7. The trend exit (DESIGN-exits-v2.md section 3), off unless
    #    `rules.trend_mode == "act"`. `"shadow"` computes the same verdict for
    #    measurement elsewhere and never reaches here with an effect.
    #
    #    Four independent conditions, all required, because this is the one
    #    exit in the module that is allowed to give a position more time
    #    implicitly (by not firing) as well as less:
    #      (a) the bar is closed -- at least `trend_bar_interval_s` seconds
    #          old -- checked again here even though `donchian_trend_verdict`
    #          already filters on `opened_at`, because trusting a single
    #          caller to have filtered correctly is how a same-bar fill gets
    #          in (CLAUDE.md section 5);
    #      (b) the bar is at or after this position's own entry -- a cross
    #          before the position existed is not a signal on it;
    #      (c) `sellable` -- the price this position can actually be sold at
    #          -- is present and usable. Design section 3.3 point 3 defines
    #          the profit check on `sellable`, not on `mark`/`fire_price`:
    #          unlike STOP and TRAIL (which fall back to the mark rather than
    #          refuse to fire at all, because firing late on a stale mark is
    #          worse than firing on it), TREND is optional and profit-only,
    #          so there is no case where it must fire on a price nobody bid.
    #          A caller with no sellable price gets TREND withheld, never
    #          priced at the mid -- unknown is not zero (CLAUDE.md section
    #          2). See ``test_the_trend_exit_priced_the_sale_at_a_mid_nobody_bid``.
    #      (d) the position is presently in profit **net of its own sale**
    #          (design section 3.3 point 3): `(sellable - entry_price) *
    #          100 * qty - exit_fees > 0`, not the raw `stop_change`
    #          fraction STOP and TRAIL use. Round-trip friction runs $15-46
    #          a contract (CLAUDE.md section 4), so a gross cent of profit
    #          is not necessarily a real one; a missing `exit_fees` is never
    #          read as free (unknown is not zero). It falls back to
    #          `trend_exit_fees_assumed` if a caller set that explicitly, or
    #          otherwise is resolved here, lazily, from `tbot.broker.fees`,
    #          keyed on **this cycle's own market date**
    #          (`tbot.compute.timeto.market_date(now)`, CLAUDE.md section 1
    #          -- never `dt.date.today()`, which is the host clock's date
    #          and can be a different calendar day from the market's for
    #          hours around every UTC midnight). If that resolution raises
    #          (a NaN or negative configured commission), the fee is unknown
    #          and TREND is withheld rather than priced at a guessed number
    #          -- see `_default_trend_exit_fee`,
    #          `test_the_trend_fee_used_the_host_date_not_the_market_date`
    #          and `test_a_nan_commission_stopped_the_bot_from_importing`.
    #          The measured record on the loss side is 0 wins in 6 stops
    #          (F10); a trend exit there -- gross or net -- would be a
    #          second stop on the same noise, which design decision D2
    #          explicitly rules out for `act` mode.
    if (r.trend_mode == "act" and trend_verdict is not None
            and trend_verdict.fired and trend_verdict.bar_ts is not None
            and now >= trend_verdict.bar_ts
                + dt.timedelta(seconds=r.trend_bar_interval_s)
            and trend_verdict.bar_ts >= opened_at
            and sellable is not None and math.isfinite(sellable)
            and sellable > 0.0):
        if exit_fees is not None and math.isfinite(exit_fees) and exit_fees >= 0:
            fees: float | None = exit_fees
        elif r.trend_exit_fees_assumed is not None:
            fees = r.trend_exit_fees_assumed * max(qty, 1)
        else:
            try:
                fees = _default_trend_exit_fee(market_date(now)) * max(qty, 1)
            except Exception:
                # Unresolvable -- a NaN or negative configured commission,
                # or any other failure inside fees.py. Unknown is not zero:
                # this must withhold TREND, never price it at a guessed
                # (possibly free) fee.
                fees = None
        if fees is not None:
            net_profit = (sellable - entry_price) * 100.0 * qty - fees
            if net_profit > 0:
                return ExitDecision(
                    ExitReason.TREND,
                    f"{trend_verdict.reason}, net ${net_profit:,.2f} after "
                    f"${fees:,.2f} assumed exit fees "
                    f"({stop_change:+.0%} gross on the {basis})")

    # 7b. The loser cut (STACK-1 / DYN-LITE), off unless `rules.loser_cut_enabled`.
    #
    #    A LONG lot, at least `loser_cut_minutes` TRADING minutes after its own fill, whose bid
    #    is BELOW the price paid and has never printed at or above paid + `loser_cut_reach_
    #    dollars` since the fill, is sold -- through the same marketable limit, confirmation and
    #    idempotent key as every other reason (the engine has one sell path and names no reason).
    #
    #    Placed after STOP, TRAIL and TREND on purpose: every rule that already decides keeps its
    #    own name and its own price, and this one only converts what would have been THETA, TIME
    #    or a hold. It therefore cannot move a decision the old ladder would have made as a stop
    #    or a profit -- the equivalence ``test_loser_cut_off_changed_the_old_ladder`` pins on a
    #    grid, and with the switch off nothing below this line runs at all.
    #
    #    Preconditions, exactly as QUICK_PROFIT's and for the same reasons (it is an OPTIONAL
    #    rung that sells early): a readable, FRESH, PRINTED bid (:func:`quick_profit_bid`: the
    #    lower of the corrected and the printed bid, rounded down to the tick, withheld on a
    #    stale or unknown age and on a non-finite printed bid) and a ``peak_bid`` the caller
    #    established. Neither: no cut. Unknown is not zero -- an unread bid is not "under the
    #    price paid", and an unestablished peak is not "never reached"; the stop is the backstop.
    #
    #    `qty > 0`: a short is a leg this bot never closes by selling (the engine refuses to
    #    evaluate one at all, BOOK SHORT) and the engine withholds the peak from every lot of a
    #    book that holds one, so a spread leg is not cut on its own.
    if (r.loser_cut_enabled and qty > 0 and peak_bid is not None
            and math.isfinite(peak_bid) and peak_bid > 0.0
            and math.isfinite(r.loser_cut_minutes) and r.loser_cut_minutes > 0.0
            and math.isfinite(r.loser_cut_reach_dollars) and r.loser_cut_reach_dollars > 0.0):
        cut_bid = quick_profit_bid(sellable, printed_bid, quote_age_s, r)
        if cut_bid is not None:
            # Whole hundredths of a cent, not raw floats (1.07 - 0.95 is not exactly 0.12), and
            # the same epsilon `exit_arms.cap_trigger` uses on a clock that lands on the minute.
            under_by = round((entry_price - cut_bid) * 100.0, 4)
            reached = round((peak_bid - entry_price) * 100.0, 4) >= r.loser_cut_reach_dollars
            if under_by > 0.0 and not reached:
                held_min = trading_hours_between(opened_at, now) * 60.0
                if held_min + 1e-6 >= r.loser_cut_minutes:
                    return ExitDecision(
                        ExitReason.LOSER_CUT,
                        f"the bid ${cut_bid:.2f} is ${under_by:.2f} a contract under the "
                        f"${entry_price:.2f} paid, {held_min:.0f} trading minutes after the "
                        f"fill (limit {r.loser_cut_minutes:.0f}), and no printed bid since has "
                        f"reached +${r.loser_cut_reach_dollars:.2f} (highest ${peak_bid:.2f})")

    # 8. Decay. The reason this module leads with time rather than price.
    #
    #    ``held_h`` counts sessions, not nights: a position is only decaying
    #    while the market is open to it, and theta is quoted per day, so the
    #    charge is the day's decay scaled by the share of a session held.
    #    An absent theta is charged at the measured worst case rather than
    #    skipped. The guard used to read ``if theta:``, which is False for None
    #    and for 0.0 alike, so a source that published no theta bought the
    #    position an unmanaged hold: unknown was read as no decay, and no decay
    #    is the one rate the measured distribution does not contain. See
    #    ``ExitRules.assumed_daily_decay``.
    #
    #    The fix handled ``None`` and nothing else: a placeholder ``0.0`` theta and a NaN
    #    still bought the unmanaged hold (entry 2.00, held 1.5 h on a 2 h clock: None gave
    #    THETA, 0.0 and NaN gave HOLD). "Readable" is now the entry filters' own definition,
    #    ``daily_decay_fraction``: finite, negative (a long option does not decay at nothing),
    #    over a positive premium. Anything else is charged at ``assumed_daily_decay`` exactly
    #    as an absent theta is -- unknown is not zero (CLAUDE.md section 2). A readable theta
    #    is charged by the unchanged arithmetic below. See
    #    ``test_a_nan_or_zero_theta_was_read_as_no_decay_and_the_theta_exit_never_fired``.
    held_h = trading_hours_between(opened_at, now)
    if daily_decay_fraction(theta, entry_price) is None:
        daily = r.assumed_daily_decay * entry_price
        provenance = (" (no theta published; assumed at the measured worst "
                      f"case of {r.assumed_daily_decay:.0%} a day)" if theta is None else
                      f" (the published theta {theta!r} is not a decay rate; assumed at the "
                      f"measured worst case of {r.assumed_daily_decay:.0%} a day)")
    else:
        daily, provenance = abs(theta), ""
    spent = daily * (held_h / SESSION_HOURS) / entry_price
    if spent >= r.theta_budget:
        return ExitDecision(
            ExitReason.THETA,
            f"decay has taken {spent:.0%} of the premium in "
            f"{held_h:.1f} trading hours{provenance}")

    # 9. The hard clock.
    if held_h >= r.max_hold_hours:
        # The stopwatch is where the decision *starts*, not where it ends. Every
        # rule that protects money has already been checked above and none of
        # them fired: not the stop, not the target, not the decay budget, not
        # the session-end flatten, not expiry. So the only question left is
        # whether a position that is behaving should be sold for no reason other
        # than that two hours passed.
        #
        # It is held only while the underlying is still moving the position's
        # way, and never at or past `max_hold_hours_ceiling`. The test is re-run
        # every cycle, so the hold is re-earned rather than granted once -- and
        # that per-cycle re-earning is the whole control. There is no step: see
        # the ceiling's docstring for the one that was printed and never bound.
        if (held_h < r.max_hold_hours_ceiling
                and trend_favours(occ_symbol, trend,
                                  min_move=r.trend_min_move)):
            return ExitDecision(
                ExitReason.HOLD,
                f"{change:+.0%}, held {held_h:.1f} trading hours past the "
                f"{r.max_hold_hours:.1f}h limit: the underlying is still "
                f"moving this position's way ({trend:+.2%}), re-checked every "
                f"cycle, sold at the {r.max_hold_hours_ceiling:.1f}h ceiling")
        return ExitDecision(ExitReason.TIME,
                            f"held {held_h:.1f} trading hours against a "
                            f"{r.max_hold_hours:.1f}h limit")

    return ExitDecision(ExitReason.HOLD,
                        f"{change:+.0%}, held {held_h:.1f} trading hours")


EXIT_CONCESSION_PER_UNFILLED = 0.05
"""How far below the book an exit is offered, per cycle the venue declined it.

The book is ``cboe_delayed``, measured at ``data_age_s`` 923.6 on 2026-09-22,
and the only correction applied to it is delta x spot-move. When the contract's
own bid drifts below the delayed print, the limit rests above the market, is
cancelled, and was rebuilt next cycle from the same book as though the venue had
not just declined it: 22 consecutive cancelled exits on TSLA260925C00397500
(1.03 down to 0.95) before one filled at 0.93, $5.00 a contract.

Five percent because the step has to outrun a contract that is falling. The
2026-09-15 STOP on the same path was offered 0.54 and filled at 0.42 ten
cycles later -- 2.2% a cycle -- so a step at or below that rate never catches
the market, and 5% reaches the 2026-09-22 live bid (0.93 against a 1.03 book)
on the second retry, inside :data:`tbot.engine.UNFILLED_EXIT_CYCLES`.
"""

EXIT_CONCESSION_CAP = 0.50
"""The most an exit is ever conceded below the book, whatever the run length.

Lowering a sell limit does not lower the price it executes at -- a marketable
sell fills at the best bid, and 16 of the 22 exits Webull has filled did so
*above* their limit, by up to $0.92 -- so the concession is a question of
whether the exit executes, not of what it books. The cap bounds the one case
where that is not so: a book with a transient lowball bid. Past half the book's
own price the venue and the book disagree by more than fifteen minutes of
staleness explains, and that is the ``EXIT NOT FILLING`` alarm's to report, not
a reason to offer the contract for whatever is bid.
"""

EXIT_CONCESSION_FLOOR_FRACTION = 0.85
"""The least a TICK concession ever leaves of the printed bid: 85%.

The first offer's concession (:func:`exit_concession_ticks`) is counted in ticks, and a tick is a
very different share of a $0.15 contract than of a $1.40 one -- three ticks is 20% of the first
and 2% of the second. The floor is what keeps the dial from becoming a discount on a cheap
contract: the tick term is raised to 85% of the printed bid (rounded UP to the grid) and never
below. It binds the tick term only. The per-unfilled ladder above
(:data:`EXIT_CONCESSION_PER_UNFILLED`, capped at :data:`EXIT_CONCESSION_CAP`) is the venue's
evidence of a falling contract and keeps its own, deeper cap.
"""

LONG_TERM_SESSION_END = "long_term_session_end"
"""The value of ``tbot.paper_trading.risk.long_term_exits.LongTermExitReason.SESSION_END``, the
``long_term`` strategy's own same-day sale (LONG-TERM-SAME-DAY, 18 Nov 2026).

Declared HERE, as a plain string, because :data:`MUST_FILL_REASONS` must name it and this module
may not import ``long_term_exits`` (that module already imports from this one, and the reverse
import would cycle). ``long_term_exits`` builds its enum member from THIS constant, so the two
cannot drift apart (``test_the_session_end_value_in_must_fill_is_the_enums``). Both reason enums are
``StrEnum``, so ``LongTermExitReason.SESSION_END in MUST_FILL_REASONS`` is a plain string match."""

LONG_TERM_SESSION_END_STALE = "long_term_session_end_stale"
"""The value of ``tbot.paper_trading.risk.long_term_exits.LongTermExitReason.SESSION_END_STALE``: ``long_term``'s same-day sale
struck from the LAST KNOWN printed bid when no fresh one exists in the last ten minutes before the close
(LONG-TERM-SESSION-END-STALE, 24 Nov 2026). Declared HERE for the reason :data:`LONG_TERM_SESSION_END` is: :data:`MUST_FILL_REASONS`
must name it and this module may not import ``long_term_exits``. ``long_term_exits`` builds its enum member from THIS constant, so
the two cannot drift apart. It starts with ``long_term_`` (the ledger views find an exit order by that prefix) and is a member of
no re-buy set: it fires on the calendar, not on the price."""

MUST_FILL_REASONS: frozenset[ExitReason | str] = frozenset(
    {ExitReason.STOP, ExitReason.TRAIL, ExitReason.SESSION_END, ExitReason.EXPIRY,
     ExitReason.UNPRICEABLE, LONG_TERM_SESSION_END, LONG_TERM_SESSION_END_STALE})
"""The rungs whose offer is conceded twice as far: the ones that exist to be out.

``long_term``'s own same-day sale (:data:`LONG_TERM_SESSION_END`) is the one member that is not an
:class:`ExitReason`: like the shared session-end flatten it has no better cycle, because its lot
is carried overnight if the sale does not fill. Its stop (``long_term_stop``) is NOT a member and
keeps its own concession, so no other paper exit changed. The same sale struck from an old print
(:data:`LONG_TERM_SESSION_END_STALE`, 24 Nov 2026) is the second member of that kind, for the same reason.

A stop fires because the contract is falling, so the bid at the venue is more likely a tick or
two under the printed one than on any other rung; the session-end flatten, an expiry and an
unpriceable lot have no later cycle that is better. They are offered twice
``first_concession_ticks``. The profit rungs and the clock rungs are offered once that. Whether
two is the right factor is not measured (three real-time stops and six session-end exits is not a
sample); it is a decision, said so in docs/exit-fill.md.
"""

GAIN_REASONS: frozenset[ExitReason] = COOLOFF_AFTER_PROFIT
"""The rungs that sell a GAIN (target, quick profit, give-back, chart-reading exit).

One definition, :data:`COOLOFF_AFTER_PROFIT`'s: a retry of one of these is made only while the
fresh printed bid is still at or above the price paid (the give-back's own condition), so a
re-offer into a falling book never turns a gain rung into a loss sale."""


def _one_tick_below(price: float) -> float:
    """The next price DOWN the option tick grid ($0.01 under $3.00, $0.05 from it), never under the
    minimum tick. ``3.00`` steps to ``2.99`` and ``3.05`` to ``3.00``: the grid is read at the price
    the step lands on, not the one it leaves."""
    from tbot.compute.repricer import round_to_tick, tick_size

    step = tick_size(max(price - 1e-6, MIN_TICK))
    return max(MIN_TICK, round_to_tick(price - step, "down"))


def exit_concession_ticks(reason, first_ticks: int, attempt: int = 0) -> int:
    """Ticks under the printed bid an offer of this rung and attempt is placed.

    ``first_ticks`` is the configured ``exit_first_concession_ticks``. ``attempt`` is 0 for the
    first offer of a cycle and 1, 2 for the in-cycle retries: each attempt concedes
    ``first_ticks`` more than the one before (the retry is what the next cycle would send, sent
    now, and the venue has just declined the last). A must-fill rung is doubled. A count that is
    not a positive whole number -- ``None``, a bool, a float, a negative -- is **zero**: no
    concession is the safe reading of a value that cannot be read, and unknown is never a
    discount.
    """
    if (isinstance(first_ticks, bool) or not isinstance(first_ticks, int)
            or first_ticks <= 0):
        return 0
    if isinstance(attempt, bool) or not isinstance(attempt, int) or attempt < 0:
        attempt = 0
    multiple = 2 if reason in MUST_FILL_REASONS else 1
    return first_ticks * multiple * (attempt + 1)


def exit_limit(quote, urgency: str = "normal", *,
               sellable: float | None = None, unfilled: int = 0,
               concession_ticks: int = 0) -> float:
    """A sell limit that actually fills.

    **Three numbers, two clocks, and the exit fell into the gap.** This
    returned ``round_to_tick(quote.bid, "down")`` -- the bid printed in a book
    this repository has measured at 900 seconds old, four ways. The *trigger*
    had already moved to the freshness-corrected mark, and so had the *fill*:
    ``SimulatedBroker._fill_price`` takes ``min(recorded, adjusted)`` on a
    sell. With ``crossing=1.0`` the recorded sell price is exactly
    ``mid - half`` = the bid = the old limit, and ``_limit_is_reached``
    requires ``price >= limit``, so the exit filled only when
    ``corrected_mid >= recorded_mid`` -- only when the underlying had **not**
    fallen since the book was captured. A stop fires precisely when it has.
    The two conditions are exact complements, so a stop could not fill, by
    construction, on the cycles it exists for.

    Reproduced on the contract this desk actually bought: 2026-09-11,
    TSLA260914C00370000 entered at $2.28, book mid 2.20 / bid 2.15 / ask 2.25,
    delta 0.30071118, TSLA $4.50 lower than the book was captured at. The
    shifted mark is $1.059, ``should_exit`` returns STOP at -56% on the bid,
    the limit was offered at $2.15, the fill priced at $1.009 -- ACCEPTED, zero
    fills. Cancelled, re-placed identically next cycle, for as long as the
    underlying kept falling. Swept over a 0.50-delta contract, every move of
    -$0.25, -$0.50, -$1.00, -$2.00 and -$3.00 gave the same result and every
    move >= 0 filled. **Every** exit reason hands over this limit -- STOP,
    THETA, TIME, SESSION_END and EXPIRY alike -- so a down-corrected position
    could not be closed by any rule, the session-end flatten included, and it
    was then carried overnight into the zero-bid freeze.

    ``sellable`` is the corrected bid -- ``Mark.value - (mid - bid)``, which is
    what :func:`sellable_mark` already builds for the trigger -- and the limit
    is the **worse** of it and the printed bid. Never the better of the two, in
    either direction:

    * Corrected down, the limit follows and the order is reachable at the price
      the decision was taken on. The trigger, the limit and the fill are then
      on one clock.
    * Corrected up, the printed bid still wins. The simulator prices the fill
      at the worse view, so a limit at the higher corrected bid would rest
      above a market that can only reach the recorded one -- the same non-fill,
      reintroduced on the other side.

    **Lowering a sell limit cannot book a worse price.** A marketable sell fills
    at the best *bid*, not at the limit: on a venue the limit only decides
    whether the order executes, and in the simulator ``_fill_price`` is
    ``min(recorded, corrected)`` whatever the limit says. So this changes
    nothing about the money that comes back and everything about whether the
    position can be closed at all.

    Rounded **down** to the tick, because a sell rounded to nearest can land a
    cent above the bid and rest there.

    Rounded **down** to the tick, because a sell rounded to nearest can land a
    cent above the bid and rest there. The bid is taken on every exit, urgent or
    not. Offering the mid to split the spread landed a cent above the bid on
    both positions in the end-to-end fixture, 0.71 against a 0.70 bid and 0.91
    against a 0.90 bid, and a limit inside the quote does not fill: once the
    simulator stopped filling every sell unconditionally, two exits of two
    rested while the positions rode on, which is the failure exits exist to
    prevent. ``urgency`` is kept because the caller still distinguishes the
    cases and a venue model may one day sweep below the bid to get out.

    **A limit the venue just declined is not offered again.** ``unfilled`` is
    the number of consecutive cycles this position's exit has been placed and
    cancelled with nothing sold, and each one lowers the limit by
    :data:`EXIT_CONCESSION_PER_UNFILLED` of the book's price, up to
    :data:`EXIT_CONCESSION_CAP`, never below the tick. Without it the limit was
    rebuilt every cycle from the same 900-second-old book as though the last
    offer had not been refused: 22 consecutive cancelled exits on 2026-09-22
    (PREMORTEM 2026-09-23 #3). The count is the only evidence this function
    gets that the book is above the market, and it is evidence the venue gave.
    Zero -- the default, and what the Strategy Lab passes -- is the limit above,
    unchanged.

    **A bid that ticked down is not a reason to be refused (EXIT-FILL, 13 Oct 2026).**
    ``concession_ticks`` places the offer that many ticks under the printed bid from the FIRST
    attempt, not only after the venue has declined one. On 13 Oct the +$12 tier fired twice on a
    fresh printed bid ($1.40, then $1.38), both sells were struck AT that bid and both were
    cancelled at the 5.5 s deadline; the lot was sold at $1.12 by the clock, $14 under what it
    cost. The bid the order is priced from is 10 to 20 s old at the venue (a vendor quote a median
    7 s old when the chain lands, 5 to 10 s after the cycle began, plus the stages before the
    order; on 13 Oct at least 15 s and 9 s), and a limit AT a bid that has ticked down one tick
    rests above the best bid and is not marketable. A limit under the bid is: a
    marketable sell executes at the venue's best bid, so the tick term changes what is
    *refused*, not what comes back -- on the paper venue 13 of 13 sells that filled with a limit
    under the printed bid filled above that limit, and 6 of 6 (real-time book) within two cents
    of the printed bid. The result is the LOWER of the per-unfilled ladder and the tick term, so
    the ladder still deepens a run of declines exactly as it did; the tick term is raised to
    :data:`EXIT_CONCESSION_FLOOR_FRACTION` of the printed bid and is never above it. A count
    that is not a positive whole number is no concession. Docs: ``docs/exit-fill.md``.

    **A bid that cannot be read is not a reason to stay in.** A non-finite bid
    is exactly what makes ``mid`` None, and ``mid`` being None is what fires
    ``UNPRICEABLE`` -- so the one decision written for a quote this bad handed
    that same quote straight back here, where ``math.floor(nan)`` raised
    ValueError. The engine catches that per position and records "exit check
    raised", so the exit the rules had just demanded was never submitted, the
    position rode on, and the ladder stayed frozen on it: UNPRICEABLE fired and
    closed nothing, on every cycle, for as long as the quote stayed bad. One
    malformed vendor field is enough, because Python's json module parses a bare
    ``NaN`` token by default.

    With no readable bid the limit is the minimum tick. That is not a price
    anyone invented -- it is the one sell limit that is marketable against any
    real bid, so the venue decides the fill and the book stops carrying a
    position it has already decided to be out of. The simulator will fill it at
    the tick, which is the pessimistic reading and the right one to plan on.

    It lives beside ``should_exit`` rather than in the engine because the
    Strategy Lab closes its books through the same rules. Two copies of the
    price an exit is offered at is exactly the parallel predicate this
    repository has already paid for once.
    """
    from tbot.compute.repricer import round_to_tick

    if not math.isfinite(quote.bid):
        return MIN_TICK
    printed = round_to_tick(max(quote.bid, MIN_TICK), "down")
    # Unknown is not zero, and here it is not a price either: an unreadable or
    # non-positive corrected bid leaves the limit exactly where it has always
    # been, on the book's own print. A correction that cannot be read must
    # never be the reason an exit is offered at a cent.
    if sellable is None or not math.isfinite(sellable) or sellable <= 0.0:
        base = printed
    else:
        base = min(printed, round_to_tick(max(sellable, MIN_TICK), "down"))
    # Nothing is conceded before the venue has declined anything, so every
    # exit that fills first time is priced exactly as it always was. A count
    # that is not a positive whole number is no history, never a discount.
    #
    # EXIT-FILL: unless the caller asked for a TICK concession (`concession_ticks`, zero by
    # default and for the lab), which is the only thing that moves a first offer. It is applied
    # AFTER the ladder and takes the lower of the two, so a run of declines still deepens exactly
    # as it did and the tick term only ever adds to it.
    ladder = base
    if isinstance(unfilled, int) and not isinstance(unfilled, bool) and unfilled > 0:
        concession = min(unfilled * EXIT_CONCESSION_PER_UNFILLED, EXIT_CONCESSION_CAP)
        ladder = max(MIN_TICK, round_to_tick(base * (1.0 - concession), "down"))
    if (not isinstance(concession_ticks, int) or isinstance(concession_ticks, bool)
            or concession_ticks <= 0):
        return ladder
    stepped = base
    for _ in range(concession_ticks):
        stepped = _one_tick_below(stepped)
        if stepped <= MIN_TICK:
            break
    # Raised to the floor, rounded UP so the floor is never undershot. Never above the base, and
    # that needs no `min`: the walk above only goes down from it and the floor, 85% of a base that
    # is already on the grid, rounds up to at most that base.
    floor = round_to_tick(base * EXIT_CONCESSION_FLOOR_FRACTION, "up")
    stepped = max(stepped, floor, MIN_TICK)
    return min(ladder, stepped)


def exit_retry_limit(quote, urgency: str = "normal", *, declined: float,
                     sellable: float | None = None, unfilled: int = 0,
                     concession_ticks: int = 0) -> float | None:
    """The offer that follows a DECLINED one inside the same cycle, or ``None`` (EXIT-FILL).

    :func:`exit_limit` on the freshest book, and then never the offer the venue just declined and
    never above it: the result is at most one tick under ``declined``, so a bid that has risen
    since the first offer cannot turn the retry into a HIGHER limit than the one that was
    refused (two of the eight recorded real-time declines were limits at or under the next
    book's bid, which no concession explains; a re-offer one tick deeper is the only move left
    that is different and at least as marketable). The tick term's 85% floor still holds against
    the book the retry is priced on, unless the per-unfilled ladder itself went deeper.

    ``None`` when there is nothing lower to offer (``declined`` is already at the minimum tick or
    is not a price) or the bid cannot be read: the exit then waits for the next cycle's book,
    exactly as it always did.
    """
    from tbot.compute.repricer import round_to_tick

    if not (isinstance(declined, (int, float)) and math.isfinite(declined) and declined > 0.0):
        return None
    if not math.isfinite(quote.bid):
        return None
    computed = exit_limit(quote, urgency, sellable=sellable, unfilled=unfilled,
                          concession_ticks=concession_ticks)
    printed = round_to_tick(max(quote.bid, MIN_TICK), "down")
    lowest = min(computed, round_to_tick(printed * EXIT_CONCESSION_FLOOR_FRACTION, "up"))
    limit = max(min(computed, _one_tick_below(declined)), lowest, MIN_TICK)
    return limit if limit < declined - 1e-9 else None


def sellable_mark(mark: float | None, quote) -> float | None:
    """``mark`` moved down to the price the position can actually be sold at.

    **A stop is a sell, and the mid is a price nobody is offering.** The stop
    says "cut at -50% of premium"; the money that comes back is the *bid*, so a
    stop measured on the mid is realised half a spread lower than the rule
    claims. Measured on today's live Cboe book (2026-09-10 18:24 UTC, 4,858
    contracts, 139 passing every risk filter under the $800 cap): the half
    spread is a median **0.88% of the entry price** -- p10 0.58%, p90 1.39%,
    median **$2.50 per contract** and p90 $5.00 -- so the mid rule cuts at a
    realised -50.9% and the p90 contract at -51.4%. That is the rule missing its
    own number, every time, in the same direction.

    ``mark - (mid - bid)``, deliberately, rather than ``quote.bid``:

    * When the mark is the book's own recorded mid, the two are **identical** --
      ``mid - (mid - bid)`` is the bid -- so nothing is modelled that was not
      modelled before.
    * When the mark has been corrected by :mod:`tbot.compute.freshmark`, the
      half spread is still the book's own recorded one and the *level* is the
      corrected one. Taking ``quote.bid`` instead would throw the correction
      away on the one decision it is measured to improve 13x (wrong stop
      decisions 4.36% -> 0.33%), and would reintroduce exactly the one-sided
      error freshmark's ``Mark.recorded`` exists to prevent: a trigger on one
      basis and a price on another.

    Provenance travels: the result is exactly as modelled as ``mark`` was and no
    more, because the only thing added to it is a spread the book printed.

    It is a *trigger* **and** the ceiling on the limit, and it used to be only
    the first. :func:`exit_limit` priced the order off the recorded bid alone,
    so a stop that fired on a corrected mark rested above a market the fill was
    priced against on the other clock -- ACCEPTED with zero fills, cancelled,
    re-placed identically every cycle. ``exit_limit`` now takes the worse of
    this and the printed bid, so the trigger, the limit and the fill are on one
    clock. It is still never a fill price: the simulator fills at the worse of
    the two views whatever the limit says, and a marketable sell on a venue
    fills at the best bid rather than at its own limit.

    **Not a blend of sources.** What is taken from the quote is a *spread*, and
    never a level. The engine's exit stage can hand this a fallback quote from
    an older snapshot when the winning source does not carry a held contract --
    that is the gap ``_safe_held_quotes`` exists to fill -- and the never-mix
    rule is there because two providers disagreed about the same day's volume by
    a factor of three, which is a disagreement about a *number*. A spread taken
    from the same book the sell order is priced against, applied to a level from
    the book the decision is taken on, is the same pairing ``exit_limit`` has
    always used one line later. If it ever needs to become one book for both,
    that is a change to what the engine hands in, not to this arithmetic.

    Returns ``None`` when the quote cannot say what a spread is: a one-sided,
    crossed or non-finite quote has no ``mid``, and unknown is not zero. The
    caller then falls back to the mark, because an unreadable spread must never
    be the reason a stop does not fire.
    """
    if mark is None or quote is None or not math.isfinite(mark):
        return None
    mid = getattr(quote, "mid", None)
    bid = getattr(quote, "bid", None)
    if mid is None or bid is None or not math.isfinite(bid):
        return None
    half = mid - bid
    if not math.isfinite(half) or half < 0.0:
        return None
    # Floored at the tick rather than allowed to go negative: a mark under half
    # a spread is a position at the bottom of its range, and the stop should
    # fire on it, not divide a negative price into a percentage.
    return max(mark - half, MIN_TICK)


def too_late_to_open(now: dt.datetime, rules: ExitRules | None = None) -> bool:
    """Whether a new position would be flattened before it could do anything.

    Exits run before entries in the same cycle, so a position opened inside the
    session-end window is closed by the very next tick for ``SESSION_END``: a
    full round trip -- $9 to $15 of spread on this chain, and $20 to $45 on the
    wider one the rules were calibrated against -- paid to hold a contract for
    under twenty minutes. That is not a strategy taking a short-horizon view, it
    is churn, and in the Strategy Lab it would fill the learning data with round
    trips whose outcome is decided by the clock rather than by the thesis.

    Deliberately *only* the flatten window, and not "enough time for a full
    hold". Refusing to open at 14:00 because a two-hour hold no longer fits
    before the bell would give up most of the afternoon, and the exit rules
    already handle a position the bell arrives on. The claim here is narrower
    and is arithmetic rather than judgement: inside this window the position
    cannot survive to the next cycle.

    **The window is one cycle wider than the flatten itself**, and it has to
    be. The claim above is arithmetic, and the arithmetic was right inside the
    window and wrong immediately outside it: the flatten is measured in minutes
    and the loop advances in cycles, so at 15:39:30 -- 20.5 minutes out,
    outside a 20.0 minute window -- the entry was allowed and the next tick
    sixty seconds later returned SESSION_END. Verified by execution against
    these functions. The position lived one cycle and paid a full round trip,
    $10.00 measured on the one real fill inside the $250 cap, 8.2% of a $122
    position.

    The record consequence is the sharper one and is worth stating here, since
    this is the only guard against it: ``LearningLoop.settle`` stamps the
    precedent book with ``horizon_minutes=max(1, round(holding_s / 60.0))``, so
    such a round trip enters the book whose purpose is "counting how often a
    class of news preceded a move" as a **1-minute** observation of its news
    class, sitting beside genuine 60-minute ones, and counts towards the 30
    observations ``MIN_SAMPLE`` is waiting for. The move it observed is one
    cycle of noise.

    ``cycle_seconds`` comes from configuration rather than being assumed to be
    60: the function already knows the exit will run on the *next* tick, so the
    cycle length is part of its arithmetic and not an outside concern.

    Outside a session there is nothing to be late for; R13 refuses those orders
    on its own and this returns ``False`` rather than duplicating it.
    """
    _require_aware(now)
    r = rules or ExitRules()
    to_close = _hours_until_close(now)
    if to_close is None:
        return False
    return 0.0 <= to_close * 60.0 <= r.close_before_end_min + r.cycle_seconds / 60.0
