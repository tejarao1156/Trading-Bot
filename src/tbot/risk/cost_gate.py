"""R6's friction line, written once.

**Why this module exists.** R6 (:func:`tbot.risk.rules.r6_profit_target`) refuses a trade whose
round-trip friction is more than ``1 / target_friction_multiple`` of the target the position
really aims at, and since the operator's 2026-10-05 override (CLAUDE.md section 4) that target
is the SMALLEST of the producer's stated target, the exit ladder's +50% of the premium and the
quick-profit tier. The line therefore binds on a real share of the contracts that pass R3 (the
reviewers measured 14 to 53 percent), and it was applied in exactly one place: the last one, the
risk engine. Everything that ranks contracts ahead of it -- the opening drive's
``select_contract``, the signal desk, the candidate funnel and the week table -- ranked first
and let R6 refuse afterwards, so the drive picked the widest dollar spread in the delta band,
R6 refused it, and the same refused pick was proposed again every cycle while a contract that
passes sat unexamined (21 percent of drive cycles at a $130 budget, 61 percent at $250).
CLAUDE.md: "Rank only what you can buy. Apply hard constraints before scoring, never after."

So the arithmetic lives here, and R6 and every pre-ranking site import it, so that they cannot
drift: a second copy of this line is exactly the parallel predicate this repository has been
bitten by twice (``test_the_cost_gate_line_was_computed_in_two_places``).

This module decides nothing about direction, size or price. It answers one question about one
contract: does the cost of crossing its spread clear the aim the position will be held to?
"""

from __future__ import annotations

import math
from collections.abc import Callable, Mapping
from dataclasses import dataclass, fields
from typing import Any

from tbot.compute.drive_next_best import (
    EXAMPLE_ASK,
    EXAMPLE_CALENDAR_DAYS,
    EXAMPLE_CLOCK,
    EXAMPLE_IMPLIED,
    EXAMPLE_SPOT,
    EXAMPLE_STRIKE,
    drive_rich_band,
    example_reprice,
)
from tbot.compute.volatility import FAIR_BAND
from tbot.config import (
    DEFAULTS,
    ENTRY_DECAY_PROD_HOURS,
    PRE_FRIDAY,
    PREVIOUS_CAPS,
    PROD,
    PROD_CEILINGS,
    RICH_BAND_KEY,
    RICH_BAND_PROD,
)
from tbot.risk.exits import (
    SESSION_HOURS,
    THETA_BUDGET_DEFAULT,
    ExitRules,
    entry_decay_ceiling,
    entry_decay_horizon_hours,
    quick_profit_target,
)
from tbot.risk.long_term_take_profit import take_profit_fraction

__all__ = [
    "BOOT_ERROR_CEILING_DOLLARS",
    "CAP_KEYS",
    "COST_GATE_KEYS",
    "ENTRY_DECAY_KEYS",
    "FRIDAY_KEYS",
    "LADDER_TARGET_FRACTION",
    "RICH_BAND_KEYS",
    "CostGate",
    "FrictionCeiling",
    "cost_gate",
    "cost_gate_reading",
    "friction_ceiling",
    "long_term_spread_line",
    "passes_cost_gate",
    "single_leg_target",
]

LADDER_TARGET_FRACTION: float = next(
    f.default for f in fields(ExitRules) if f.name == "target_fraction")
"""``ExitRules.target_fraction`` as declared: the rung the live exit ladder takes.

Read from the declaration rather than from ``ExitRules()``, whose other fields load the
configuration -- this runs once per candidate per cycle. ``rules._LADDER_TARGET_FRACTION`` is
this value, passed back in by R6 so the existing pin on it still holds.
"""

BOOT_ERROR_CEILING_DOLLARS = 2.00
"""Below this a boot says so at ERROR: a friction ceiling under $2.00 refuses most entries.

Measured on the 49 counted Webull entries (``docs/audit/research/entry-timing.md``): median
round-trip friction $3.00, and a $2.00 ceiling would have admitted 22 of 49. A stale settings
row that left ``target_friction_multiple`` at 10 under the $12 tier gives $1.20, which admits 3.
"""

_COMPARE_PLACES = 4
"""Compared to a hundredth of a cent. A three-cent spread is the commonest there is: its
friction is "$3.00" in dollars and 3.0000000000000027 in floats (ask - bid), and at multiple 4
against the $12 tier the line sits exactly on it. A raw ``<`` refused or admitted the same
contract on the last bit of a subtraction."""


@dataclass(frozen=True, slots=True)
class CostGate:
    """One contract's answer to R6, with the numbers it was reached on."""

    ok: bool
    target: float
    """Dollars per contract the position is held to: the smallest term that applies."""
    whose: str
    """Which term that was, in the words R6's refusal prints."""
    required: float
    """``friction x multiple``, dollars per contract. ``ok`` is ``target >= required``."""
    multiple: float
    friction: float
    """Round-trip friction, dollars per contract."""

    @property
    def friction_ceiling(self) -> float:
        """The most friction, per contract, this target would have admitted."""
        return self.target / self.multiple if self.multiple > 0 else math.inf


def _multiple(config: Mapping[str, Any]) -> float:
    """``target_friction_multiple``, with the shipped default for a hand-built configuration
    that lacks the key. Read, never assumed absent to mean "no gate"."""
    return float(config.get("target_friction_multiple",
                            DEFAULTS["target_friction_multiple"]))


def _tier_dollars(config: Mapping[str, Any]) -> float | None:
    """The quick-profit tier's FLOOR in dollars a contract, or ``None`` when the tier is off.

    Read with the shipped default when a hand-built configuration lacks the key, never as
    "off": the tier can only make the rule stricter. This is the flat figure; the target a
    given contract is held to is :func:`_tier_target`, which also reads the fraction.
    """
    if not config.get("quick_profit_enabled", DEFAULTS["quick_profit_enabled"]):
        return None
    return float(config.get("quick_profit_dollars", DEFAULTS["quick_profit_dollars"]))


def _tier_fraction(config: Mapping[str, Any]) -> float:
    """``quick_profit_fraction``: the share of the premium that sets the tier above its floor.

    **A hand-built configuration that lacks the key reads 0.0, NOT the shipped 0.04.** The
    fraction can only RAISE the target (loosen this gate), so an absent value takes the stated
    conservative answer, the flat tier of the pre-FRIDAY-MODE gate -- never the optimistic
    shipped default, silently (CLAUDE.md section 2: "absent data gets a conservative
    assumption that is stated"). Every real producer's configuration carries the key.
    """
    raw = config.get("quick_profit_fraction", 0.0)
    if isinstance(raw, bool) or not isinstance(raw, (int, float)) or not math.isfinite(raw):
        return 0.0
    return max(0.0, float(raw))


def _tier_target(config: Mapping[str, Any], limit_price: float) -> float | None:
    """The quick-profit tier for a contract bought at ``limit_price``, in dollars a contract.

    ``None`` with the tier off. Otherwise **the very function the exit ladder sells at**
    (:func:`tbot.risk.exits.quick_profit_target`): the larger of the flat dollars and the
    fraction of the premium. R6 must compare friction against the number the exit sells at, not a
    second formula (``test_the_cost_gate_and_the_exit_read_two_different_take_profits``).
    """
    floor = _tier_dollars(config)
    if floor is None:
        return None
    return quick_profit_target(floor, _tier_fraction(config), limit_price)


def single_leg_target(limit_price: float, config: Mapping[str, Any], *,
                      stated: float | None = None,
                      ladder_fraction: float = LADDER_TARGET_FRACTION,
                      ) -> tuple[float, str]:
    """The target a single bought contract is held to, and which term it is.

    The smallest of the producer's ``stated`` target (when it states one), the ladder's
    ``ladder_fraction`` of the premium paid, and -- with the quick-profit exit on -- the tier.
    A lower stated or ladder target still wins and is still named. ``stated=None`` is a
    pre-ranking caller that has no intent yet; the producers all state the target as
    ``friction x multiple``, which can never be the binding term against ``friction x multiple``.
    """
    target = math.inf if stated is None else stated
    whose = "stated"
    ladder = ladder_fraction * limit_price * 100.0
    if ladder < target:
        target, whose = ladder, (f"the exit ladder's +{ladder_fraction:.0%} "
                                 f"of a ${limit_price:.2f} premium")
    tier = _tier_target(config, limit_price)
    if tier is not None and tier < target:
        floor = _tier_dollars(config)
        scaled = floor is not None and tier > floor + 1e-9
        target, whose = tier, (
            f"the quick-profit tier of ${tier:.0f} ({_tier_fraction(config):.0%} of a "
            f"${limit_price:.2f} premium, above the ${floor:.0f} floor)" if scaled
            else f"the quick-profit tier of ${tier:.0f}")
    return target, whose


def cost_gate(per_contract_friction: float, limit_price: float,
              config: Mapping[str, Any], *, stated_target: float | None = None,
              single_long_leg: bool = True,
              ladder_fraction: float = LADDER_TARGET_FRACTION,
              long_term: bool = False) -> CostGate:
    """R6, as one function: does this contract's friction clear its aim at this multiple?

    ``per_contract_friction`` is the whole round trip for ONE contract, in dollars
    (``OptionQuote.round_trip_friction()``); the caller divides a multi-contract order's
    total by its quantity first, because the ratio is scale-free. ``limit_price`` is the buy
    limit, per share. ``stated_target`` is the intent's own ``profit_target`` (per contract).

    ``single_long_leg=False`` is a spread: the ladder exits each leg as its own position and
    has no spread target to read, so the stated target stands alone and is required.

    ``long_term=True`` (LONG-TERM, 27 Oct 2026) is the SAME shape of exception, for a different
    reason: the long-term strategy's own exit (``tbot.paper_trading.risk.long_term_exits.decide``) never sells
    off the ladder's own +50% rung or the quick-profit tier -- it has no notion of either -- so
    judging its friction against them would gate it on a promise its own exit does not make.
    Its target, like a spread's, stands alone and is required. Defaulted ``False``, so every
    EXISTING call site (R6 itself, every other proposer's pre-ranking check) is byte for byte
    unchanged; only the long-term proposer's own call passes it
    (``test_the_cost_gate_used_the_long_term_targets_own_fraction_not_the_dollar_tier``).
    """
    mult = _multiple(config)
    required = per_contract_friction * mult
    if long_term:
        if stated_target is None:
            raise ValueError("the long-term strategy's target is its stated target; none was "
                             "given")
        target, whose = stated_target, "the long-term strategy's own take-profit fraction"
    elif single_long_leg:
        target, whose = single_leg_target(limit_price, config, stated=stated_target,
                                          ladder_fraction=ladder_fraction)
    else:
        if stated_target is None:
            raise ValueError("a spread's target is its stated target; none was given")
        target, whose = stated_target, "stated"
    ok = round(target, _COMPARE_PLACES) >= round(required, _COMPARE_PLACES)
    return CostGate(ok=ok, target=target, whose=whose, required=required,
                    multiple=mult, friction=per_contract_friction)


def passes_cost_gate(friction: float | None, ask: float | None,
                     config: Mapping[str, Any], *,
                     limit_price: float | None = None,
                     floor_cost: float | None = None) -> bool:
    """Would R6 admit this single long contract? For a caller that ranks BEFORE an intent exists.

    One question, asked of the same arithmetic R6 runs (:func:`cost_gate`), so the opening
    drive, the signal desk, the candidate funnel, the watchlist and the week table refuse a
    contract on the line the risk engine will -- not after they have ranked it first.

    ``friction`` is the contract's round trip in dollars (``round_trip_friction()``) and
    ``ask`` its printed ask per share. **Unknown is not a pass**: no friction, or no positive
    ask, is refused, which is what R6 does with "friction not computable".

    The limit price R6 will see is not known yet, so it is bounded from BELOW: the ask rounded
    UP to the tick (``marketable_limit("buy")`` at the shipped crossing), or the caller's
    ``limit_price`` when it has already priced the contract exactly (the drive's ``offered``),
    and never under ``floor_cost / 100`` (the funnel's freshness-corrected cost). The ladder
    term grows with the limit, so a lower bound can only be stricter than R6, never looser:
    a contract this admits is a contract R6 admits on the same friction.

    **A configuration that states no cost gate is not judged.** The registered research
    protocols pin a picker configuration of their own precisely so that a live setting cannot
    move a frozen trial's picks (the FLIP-A replay's pinned picker settings: "a drive-config
    change must not move a registered trial's picks"), and theirs names no
    ``target_friction_multiple``.
    Judging them on the shipped default would be exactly that move. Every real producer's
    configuration -- the live drive, the desk, the dashboard, the lab books -- carries the key
    (R6 itself reads it with ``[]``), so for them the gate is always in force.
    """
    if "target_friction_multiple" not in config:
        return True
    if (friction is None or not math.isfinite(friction)
            or ask is None or not math.isfinite(ask) or ask <= 0.0):
        return False
    from tbot.compute.repricer import round_to_tick

    if limit_price is not None and math.isfinite(limit_price) and limit_price > 0.0:
        price = float(limit_price)
    else:
        price = round_to_tick(float(ask), "up")
        if floor_cost is not None and math.isfinite(floor_cost):
            price = max(price, floor_cost / 100.0)
    return cost_gate(friction, price, config).ok


@dataclass(frozen=True, slots=True)
class FrictionCeiling:
    """What the cost gate admits for a long single leg under one configuration."""

    multiple: float
    tier_on: bool
    tier_dollars: float
    dollars: float | None
    """The fixed ceiling, dollars of friction per contract, set by the quick-profit tier:
    ``tier / multiple``. ``None`` with the tier off, where only the premium-proportional
    ladder term applies."""
    per_premium_dollar: float
    """The ladder term: dollars of friction admitted per $1.00 of limit price,
    ``ladder_fraction x 100 / multiple``. It binds below the premium where it is the smaller."""
    fraction: float = 0.0
    """``quick_profit_fraction`` (FRIDAY-MODE): the share of the premium that sets the tier above
    its flat floor. Zero is the flat tier, which is what a prod profile and a hand-built
    configuration that lacks the key read."""
    max_contract_price: float | None = None
    """``max_cost_per_contract / 100``: the premium of the dearest contract the account may buy,
    for the sentence that says what that contract is held to. ``None`` when the cap is not a
    positive number (zero is no limit in R16, and has no premium to show)."""

    @property
    def crossover_premium(self) -> float | None:
        """The limit price (per share) below which the ladder term is the tighter one."""
        if self.dollars is None or self.per_premium_dollar <= 0:
            return None
        return self.dollars / self.per_premium_dollar

    @property
    def fraction_crossover_premium(self) -> float | None:
        """The limit price (per share) above which the take-profit is the FRACTION of the premium
        and not the flat floor: ``tier / (fraction x 100)``. ``None`` with the tier off or the
        fraction at zero, where the take-profit is flat at every price."""
        if not self.tier_on or self.fraction <= 0.0:
            return None
        return self.tier_dollars / (self.fraction * 100.0)

    def ceiling_at(self, limit_price: float) -> float | None:
        """The most friction, per contract, the gate admits for a contract bought at ``limit_price``.

        The smaller of the tier's term (the SAME :func:`tbot.risk.exits.quick_profit_target` the
        exit sells at) and the ladder's +50% term, over the multiple. ``None`` with the tier off
        (only the premium-proportional term applies, see ``per_premium_dollar``) or a multiple that
        is not positive.
        """
        if not self.tier_on or self.multiple <= 0:
            return None
        tier = quick_profit_target(self.tier_dollars, self.fraction, limit_price)
        return min(tier / self.multiple, self.per_premium_dollar * limit_price)

    def describe(self) -> str:
        if self.dollars is None:
            return (f"the cost gate admits friction up to ${self.per_premium_dollar:.2f} for "
                    f"every $1.00 of premium (the +{LADDER_TARGET_FRACTION:.0%} ladder over a "
                    f"multiple of {self.multiple:g}); the quick-profit tier is off")
        low = self.crossover_premium
        below = (f"; below a ${low:.2f} premium the ladder's +{LADDER_TARGET_FRACTION:.0%} is "
                 f"tighter, ${self.per_premium_dollar:.2f} for every $1.00 of premium"
                 if low is not None else "")
        text = (f"the cost gate refuses friction above ${self.dollars:.2f} a contract "
                f"(the ${self.tier_dollars:g} quick-profit tier over a multiple of "
                f"{self.multiple:g}){below}")
        high = self.fraction_crossover_premium
        if high is not None:
            text += (f"; above a ${high:.2f} premium the take-profit is {self.fraction:.0%} of the "
                     f"premium paid (quick_profit_fraction), so the ceiling rises with the price")
            if self.max_contract_price is not None and self.max_contract_price > high:
                at = self.ceiling_at(self.max_contract_price)
                if at is not None:
                    text += (f": a ${self.max_contract_price:.2f} premium (a "
                             f"${self.max_contract_price * 100:,.0f} contract, the per-contract "
                             f"cap) is admitted with friction up to ${at:.2f}")
        return text


def friction_ceiling(config: Mapping[str, Any], *,
                     ladder_fraction: float = LADDER_TARGET_FRACTION) -> FrictionCeiling:
    """The effective R6 friction ceiling for ``config``, for the boot log and the page.

    Pure arithmetic over the same terms :func:`single_leg_target` takes the minimum of.
    """
    mult = _multiple(config)
    tier = _tier_dollars(config)
    fixed = None if tier is None or mult <= 0 else tier / mult
    cap = config.get("max_cost_per_contract")
    return FrictionCeiling(
        multiple=mult, tier_on=tier is not None,
        tier_dollars=float(config.get("quick_profit_dollars",
                                      DEFAULTS["quick_profit_dollars"])),
        dollars=fixed,
        per_premium_dollar=(ladder_fraction * 100.0 / mult) if mult > 0 else math.inf,
        fraction=_tier_fraction(config),
        max_contract_price=(float(cap) / 100.0 if isinstance(cap, (int, float))
                            and not isinstance(cap, bool) and math.isfinite(cap) and cap > 0
                            else None))


COST_GATE_KEYS: tuple[str, ...] = (
    "target_friction_multiple", "quick_profit_enabled", "quick_profit_dollars",
    "max_hold_hours")
"""The four configuration keys the paper override is made of, and the order they are shown in.

``target_friction_multiple`` and ``quick_profit_dollars`` set the ceiling; ``quick_profit_enabled``
decides whether the tier term exists; ``max_hold_hours`` is the ladder's clock that travels
with them. Their sources (default, settings row, environment) are shown together because a
stale one of them is how the whole gate goes wrong without a word
(``test_a_stale_row_set_the_cost_ceiling_to_one_twenty_and_boot_said_nothing_loud``).
"""


_WHAT: dict[str, str] = {
    "target_friction_multiple": (
        "R6 refuses a trade whose round-trip friction is more than 1/N of the target the "
        "position is held to (the smallest of its stated target, the ladder's +50% and the "
        "quick-profit tier). 10 until 5 Oct 2026; 4 is the paper override. A prod profile "
        "never runs below 10."),
    "quick_profit_enabled": (
        "Sells a long lot once its fresh, printed bid is quick_profit_dollars above the price "
        "paid. Off restores the old exit ladder. Paper only: a prod profile runs it off."),
    "quick_profit_dollars": (
        "Dollars per contract, bid minus the price paid, at which the quick profit sells: the "
        "FLOOR of the take-profit, which is the larger of this and quick_profit_fraction of the "
        "price paid. Also the middle term of the cost gate's target while the tier is on."),
    "max_hold_hours": (
        "The exit ladder's clock in trading hours, one hour on paper and two on prod. It is a "
        "hold limit, not a hard cap: a position the underlying is trending with is carried "
        "past it to the 4-hour ceiling."),
}
"""One line on each of the four keys, for the panel (the numeric ones have no switch row)."""

CAP_KEYS: tuple[str, ...] = tuple(PREVIOUS_CAPS)
"""The three counts and fractions the operator moved on 13 Oct 2026, in the order they are shown.

``max_trades_per_day`` 20 -> 15 ("Max trades per day make it 15"), ``opening_drive_max_fires_per_day``
8 -> 15 and ``max_position_fraction`` 0.25 -> 0.40 ("you can increase the buying cap"). They are not
part of the cost gate's arithmetic, and are NOT in :data:`COST_GATE_KEYS` (a test pins that set);
they travel in this module because its reading is the one place the boot and the Switches page
already say, once, what a stale row costs and the command that clears it. The same mechanism,
extended -- not a second one: a row seeded from the old default outranks the new one and
nothing else says so.
"""

_CAP_WHAT: dict[str, str] = {
    "max_trades_per_day": (
        "R16's count of entries in one market day, across every strategy. 20 until 13 Oct "
        "2026, 15 until 19 Oct 2026, 1 until 27 Oct 2026 (FRIDAY-MODE: one new trade a day); "
        "15 again since (the operator reverted FRIDAY-MODE's one-trade cap: 'try multiple "
        "different strategies at a time'). R7's friction budget usually binds first."),
    "opening_drive_max_fires_per_day": (
        "How many times the opening drive may fire in one session. 8 until 13 Oct 2026, 15 until "
        "19 Oct 2026, 1 until 27 Oct 2026 (FRIDAY-MODE); 15 again since (reverted with "
        "max_trades_per_day), and always 1 on a prod profile."),
    "max_position_fraction": (
        "The share of the sizing base one position may cost (R2). 0.25 until 13 Oct 2026; 0.40 "
        "on paper only: a prod profile keeps 0.25."),
}
"""One line on each cap, for the panel."""


FRIDAY_KEYS: tuple[str, ...] = tuple(PRE_FRIDAY)
"""The six keys the operator's FRIDAY-MODE of 19 Oct 2026 moved, in the order they are shown.

``max_cost_per_contract`` 250 -> 1500, ``daily_trading_budget`` 900 -> 1500, ``max_dte`` 45 -> 90,
``chain_warm_max_dte`` 60 -> 90, ``option_book_max_dte`` 60 -> 90 and the new
``quick_profit_fraction`` 0 -> 0.04. Not part of the cost gate's arithmetic (and NOT in
:data:`COST_GATE_KEYS` or :data:`CAP_KEYS`, which tests pin) except the last; they travel in this
module for the reason the caps do: its reading is the one place the boot and the Switches page
already say, once, what a stale row costs and the command that clears it. A row seeded from an old
default outranks the new one and nothing else says so.

**``max_trades_per_day``, ``opening_drive_max_fires_per_day`` and ``macd_rsi_max_fires_per_day``
were here too, 15 -> 1, 15 -> 1 and 10 -> 1, until the operator's 27 Oct 2026 reversal of
FRIDAY-MODE's one-trade-a-day cap.** They are back at their 13/18 Oct 2026 defaults and have left
this tuple (see :data:`tbot.config.PRE_FRIDAY`). The first two are judged again by :data:`CAP_KEYS`
(a row seeded at the OLDER default, 20 or 8, is the certain relic there, as before 19 Oct 2026).
The third has no stale-row reading of its own: the live bot never ran FRIDAY-MODE's code, so no
settings row was ever seeded at its 1 to be stale.
"""

_FRIDAY_WHAT: dict[str, str] = {
    "max_cost_per_contract": (
        "The most one contract may cost (R2, R16, the drive's budget). 250 until 19 Oct 2026; "
        "1500 on paper only: a prod profile keeps 250. It admits nothing above about $500 unless "
        "quick_profit_fraction scales the cost gate with it."),
    "daily_trading_budget": (
        "R16's cap on the day's total premium. 900 until 19 Oct 2026; 1500 on paper (one "
        "contract at the cap); a prod profile keeps 900."),
    "max_dte": (
        "The furthest expiry, in days, the drive and the desk may buy and the volatility surface "
        "reads. 90 on paper since 19 Oct 2026 (45 before); a prod profile keeps 45."),
    "chain_warm_max_dte": (
        "The furthest expiry, in days, the chain fetch's WARM tier reads (the hot tier stays at "
        "45). 90 on paper since 19 Oct 2026 (a literal 60 before); a prod profile keeps 60. "
        "Warm quotes are minutes old."),
    "option_book_max_dte": (
        "The furthest expiry, in days, the recorded option book keeps. 105 on paper since 19 Oct "
        "2026 (60 before): the traded window of 90 and the 15 days of margin it always had; a "
        "prod profile keeps 60."),
    "quick_profit_fraction": (
        "The take-profit of a lot is the larger of quick_profit_dollars and this share of the "
        "price paid; the cost gate uses the same number. 0.04 on paper since 19 Oct 2026 (a "
        "$1,500 contract sells at +$60); 0 on a prod profile, which keeps the flat $12."),
}
"""One line on each FRIDAY-MODE key, for the panel."""

ENTRY_DECAY_KEYS: tuple[str, ...] = ("entry_decay_horizon_hours",)
"""The configuration key that sets the entry decay ceiling (DECAY-HORIZON, 13 Oct 2026).

Not in :data:`COST_GATE_KEYS` (a test pins that set) and not a cap: it is the third thing this
module's reading says once, at boot and on the Switches page. The source of its value is asked
for alongside the other keys', so a stale row or a prod clamp is named in the same place.
"""

_ENTRY_DECAY_WHAT = (
    "The hold, in trading hours, the opening drive and the signal desk price a contract's "
    "time decay against: they refuse a contract that decays faster than theta_budget x 6.5 "
    "session hours / this, of its premium a day. 1 hour (a 130% a day ceiling) on paper, "
    "2 hours (65%) on a prod profile and for any configuration that names none. It is not "
    "the exit ladder's hold limit, which has its own key.")


def _entry_decay_reading(config: Mapping[str, Any],
                         sources: Mapping[str, str] | None) -> dict[str, Any]:
    """The effective entry decay ceiling, in percent of premium a day, and where it came from.

    The sentence the boot logs and ``/api/switches`` serves, from the SAME arithmetic the drive
    and the desk apply (:func:`tbot.risk.exits.entry_decay_ceiling`), so a page and a log cannot
    state a ceiling the filters do not enforce. ``sources`` names ``default``, ``settings row``,
    ``environment`` (with a clamp note appended when a profile replaced the value); a key it
    does not name reads ``unknown``, never ``default``.

    ``problem`` is a sentence only when the configuration holds a horizon the filters REFUSE
    (outside the bounds, not a number) and are running at the two-hour fallback instead. The
    doors keep the shipped default for such a value, so this is a hand-built configuration; it
    is said anyway because an unread setting is exactly how this key would go wrong in silence.
    """
    key = ENTRY_DECAY_KEYS[0]
    src = {k: (sources or {}).get(k, "unknown") for k in ENTRY_DECAY_KEYS}
    if config.get("profile") == PROD:
        # The profile pins it AFTER the environment and the settings table, so a source that
        # says "settings row" or "default" for a number the profile replaced would be the lie
        # this reading exists to end. Said here, once, for the boot line and the page alike.
        src = {k: f"{v}; pinned at {ENTRY_DECAY_PROD_HOURS:g} h by the prod profile"
               for k, v in src.items()}
    configured = config.get(key)
    horizon = entry_decay_horizon_hours(config)
    ceiling = entry_decay_ceiling(config)
    theta_budget = (float(config["theta_budget"]) if config.get("theta_budget") is not None
                    else THETA_BUDGET_DEFAULT)
    ladder_hold = config.get("max_hold_hours")
    paper = config.get("profile") != PROD
    problem = None
    if configured is not None and not _same_number(configured, horizon):
        problem = (
            f"ENTRY DECAY HORIZON NOT OBEYED: {key}={configured!r} ({src[key]}) is not a "
            f"number from the allowed range, so the entry filters run at {horizon:g} hours, "
            f"the horizon they were derived on ({ceiling:.0%} of premium a day). Fix the value "
            f"where it is set ({src[key]}).")
    text = (
        f"the opening drive and the signal desk refuse a contract that decays faster than "
        f"{ceiling:.0%} of its premium a day (theta budget {theta_budget:g} x "
        f"{SESSION_HOURS:g} session hours / an entry decay horizon of {horizon:g} h"
        f"{'' if paper else ', the prod value'})")
    return {
        "keys": list(ENTRY_DECAY_KEYS),
        "values": {key: configured},
        "defaults": {key: DEFAULTS[key]},
        "prod_value": ENTRY_DECAY_PROD_HOURS,
        "sources": src,
        "horizon_hours": horizon,
        "theta_budget": theta_budget,
        "session_hours": SESSION_HOURS,
        "ceiling_fraction_per_day": ceiling,
        "ceiling_percent_per_day": round(ceiling * 100.0, 4),
        "ladder_hold_hours": ladder_hold,
        "text": text,
        "problem": problem,
        "what": {key: _ENTRY_DECAY_WHAT},
    }


RICH_BAND_KEYS: tuple[str, ...] = (RICH_BAND_KEY,)
"""The configuration key that sets how rich an expiry the opening drive may buy (DRIVE-NEXT-BEST).

Not in :data:`COST_GATE_KEYS` (a test pins that set) and not a cap: the fourth thing this
module's reading says once, at boot and on the Switches page, with the source of its value."""

_RICH_BAND_WHAT = (
    "How many volatility points over the stock's realised volatility an expiry may be priced "
    "before the OPENING DRIVE skips it as rich. 9 on paper by default (a decision to buy a "
    "richer expiry rather than sit out, not a measured gain); 5 (the shared fair-value line, "
    "the drive's own until 13 Oct 2026) on a prod profile and as the paper rollback; up to 25 "
    "on paper. Only the drive reads it: the signal desk and the scoring keep +5.")


def _rich_band_reading(config: Mapping[str, Any],
                       sources: Mapping[str, str] | None) -> dict[str, Any]:
    """The drive's rich-expiry band in points, where it came from, and what buying through it pays.

    The sentence the boot logs and ``/api/switches`` serves, from the SAME function the selection
    applies (:func:`tbot.compute.drive_next_best.drive_rich_band`), so a page and a log cannot
    state a band the drive does not run. Above the shared +5 line it says PLAINLY that the drive
    buys an expiry the volatility surface calls rich, with one worked example of the arithmetic
    (the funnel note's 390 call: a model price at the example's implied volatility and the same
    option re-priced that many points lower). The example is arithmetic on one contract, not a
    measurement of anything the bot will buy, and no profit or loss is promised.

    ``problem`` is a sentence only when the configuration holds a value the drive REFUSES to read
    (outside the bounds, not a number, or a prod profile asking for more than the line): the doors
    keep the default for such a value, so this is a hand-built configuration; said anyway because
    an unread setting is how this key would go wrong in silence.
    """
    key = RICH_BAND_KEY
    src = {k: (sources or {}).get(k, "unknown") for k in RICH_BAND_KEYS}
    prod = config.get("profile") == PROD
    if prod:
        src = {k: f"{v}; pinned at +{RICH_BAND_PROD * 100:g} points by the prod profile"
               for k, v in src.items()}
    configured = config.get(key)
    band = drive_rich_band(config)
    points = band * 100.0
    widened = band > FAIR_BAND
    problem = None
    if configured is not None and not _same_number(configured, band):
        problem = (
            f"RICH BAND NOT OBEYED: {key}={configured!r} ({src[key]}) is not a number from the "
            f"allowed range for this profile, so the opening drive runs +{points:g} points, "
            f"the shared fair-value line. Fix the value where it is set ({src[key]}).")
    example = None
    default_points = float(DEFAULTS[key]) * 100.0
    decision_note = ""
    rollback_note = ""
    if widened and not prod and abs(points - default_points) < 1e-9:
        # The paper default is a DECISION, said where it is read (the lead, 13 Oct 2026, after
        # the operator's "If it is not able to buy, then there's an issue with your thing,
        # right?"): paying the extra points rather than sitting out, not a measured gain.
        decision_note = (
            f". This is paper's default since 13 Oct 2026: with the shared +{FAIR_BAND * 100:g} "
            f"line the drive bought nothing on the recorded books (the nearest legal expiry read "
            f"over it on every cycle), so paper pays the extra points rather than sit out. A "
            f"decision to buy a richer expiry, not a measured gain: the RICH-FREQUENCY study put "
            f"the part above the +{FAIR_BAND * 100:g} line at about $10 to $16 of a $100 ask. "
            f"Rollback: set {key} to {RICH_BAND_PROD:g} and restart")
    if not prod and not widened and default_points > FAIR_BAND * 100.0:
        rollback_note = (
            f". This host is running the ROLLBACK: paper's default is +{default_points:g} "
            f"(a decision to buy a richer expiry rather than sit out), and +{points:g} comes "
            f"from {src[key]}")
    if widened:
        model, at_realised = example_reprice(band)
        example = {
            "spot": EXAMPLE_SPOT, "strike": EXAMPLE_STRIKE, "calendar_days": EXAMPLE_CALENDAR_DAYS,
            "implied": EXAMPLE_IMPLIED, "ask": EXAMPLE_ASK, "model_price": round(model, 4),
            "price_at_realised": round(at_realised, 4),
            "over_realised_dollars": round((model - at_realised) * 100.0, 2),
        }
        text = (
            f"the opening drive WILL BUY an expiry the volatility surface calls rich: up to "
            f"+{points:g} points of volatility over the stock's realised (the shared fair-value "
            f"line, which the signal desk and the scoring keep, is +{FAIR_BAND * 100:g}). That "
            f"is paying roughly that many points over realised. Worked on one contract, not a "
            f"measurement: a {EXAMPLE_STRIKE:g} call on a ${EXAMPLE_SPOT:g} spot, "
            f"{EXAMPLE_CALENDAR_DAYS:g} calendar days out, at {EXAMPLE_IMPLIED:.0%} implied "
            f"(ask ${EXAMPLE_ASK:.2f}) is worth ${model:.2f} a share in Black-Scholes and "
            f"${at_realised:.2f} with +{points:g} points of premium taken out "
            f"({points / EXAMPLE_CLOCK:.0f} points of published implied volatility: the premium "
            f"is struck on the {EXAMPLE_CLOCK:g} session clock), so about "
            f"${(model - at_realised) * 100.0:.0f} a contract of what it costs is that "
            f"difference. A relative-value reading, not a forecast of profit or loss"
            f"{decision_note}")
    else:
        text = (
            f"the opening drive skips an expiry priced more than +{points:g} points over the "
            f"stock's realised volatility (the shared fair-value line) and falls through to the "
            f"next; when every legal expiry reads over it the drive buys nothing"
            f"{' (the prod value)' if prod else ''}{rollback_note}")
    return {
        "keys": list(RICH_BAND_KEYS),
        "values": {key: configured},
        "defaults": {key: DEFAULTS[key]},
        "prod_value": RICH_BAND_PROD,
        "sources": src,
        "band": band,
        "band_points": round(points, 4),
        "shared_line_points": round(FAIR_BAND * 100.0, 4),
        "widened": widened,
        "example": example,
        "text": text,
        "problem": problem,
        "what": {key: _RICH_BAND_WHAT},
    }


def _same_number(a: Any, b: float) -> bool:
    return (not isinstance(a, bool) and isinstance(a, (int, float))
            and math.isfinite(a) and abs(float(a) - b) < 1e-12)


def _caps_reading(config: Mapping[str, Any], sources: Mapping[str, str] | None,
                  remedy: Callable[..., str] | None) -> dict[str, Any]:
    """The three caps: their values, where each came from, and which a row or a line has kept.

    A cap is **stale** when its value came from a settings row or the environment (or from a
    source nobody could name) and is not the built-in default. The row outranks the default, so
    the operator's instruction is not in force on this host and nothing else says so: the boot's
    ordinary drift line is one WARNING among others, per key, with no view of the three together.

    Severity is a fact, not a mood. A value that equals :data:`tbot.config.PREVIOUS_CAPS` is a
    row seeded from the old default, which is certainly not what the operator asked for: ERROR.
    Any other disagreement may be a tighter number somebody chose: WARNING, still named and
    still with the command, because an ERROR that is sometimes a decision is read as noise.

    On a prod profile a cap the profile's ceiling decides is never stale: whatever the row says,
    the host runs the ceiling, and a seeded 0.25 beside it would be a siren on every boot.
    """
    src = {k: (sources or {}).get(k, "unknown") for k in CAP_KEYS}
    values = {k: config.get(k) for k in CAP_KEYS}
    profile = config.get("profile")
    stale: list[str] = []
    for key in CAP_KEYS:
        origin = str(src[key])
        if not (origin.startswith(("settings row", "environment", "unknown"))):
            continue                    # the built-in default is, by definition, the instruction
        if values[key] == DEFAULTS[key]:
            continue
        if profile == PROD and key in PROD_CEILINGS and values[key] == PROD_CEILINGS[key]:
            continue                    # the profile decides this one, not the row
        if key in PRE_FRIDAY:
            continue    # FRIDAY-MODE moved this key after 13 Oct: its stale row is judged, with the
            #             right "it was ..." value and one command, by `_friday_reading`
        stale.append(key)

    problem: str | None = None
    severity: str | None = None
    if stale:
        seeded = [k for k in stale if values[k] == PREVIOUS_CAPS[k]]
        severity = "error" if seeded else "warning"
        head = ("OPERATOR CAPS NOT IN FORCE" if seeded else "OPERATOR CAPS DIFFER FROM THE "
                "OPERATOR'S INSTRUCTION")
        named = "; ".join(
            f"{k}={values[k]!r} ({src[k]}; the operator asked for {DEFAULTS[k]!r}, "
            f"it was {PREVIOUS_CAPS[k]!r} before 13 Oct 2026)" for k in stale)
        parts = []
        if remedy is not None:
            rows = [k for k in stale if not str(src[k]).startswith("environment")]
            envs = [f"TBOT_{k.upper()}" for k in stale if str(src[k]).startswith("environment")]
            if rows:
                parts.append("clear the stale settings rows by name: " + remedy(*rows))
            if envs:
                parts.append("remove from the host environment: " + ", ".join(envs))
        fix = (" To fix: " + " | ".join(parts) + ". Then restart.") if parts else ""
        problem = (f"{head}: {named}. A settings row or an environment line outranks the "
                   f"built-in default, so this host trades at the value shown, not the one "
                   f"asked for.{fix}")
    return {
        "keys": list(CAP_KEYS),
        "values": values,
        "defaults": {k: DEFAULTS[k] for k in CAP_KEYS},
        "previous": dict(PREVIOUS_CAPS),
        "sources": src,
        "stale": stale,
        "severity": severity,
        "problem": problem,
        "what": dict(_CAP_WHAT),
    }


def _friday_reading(config: Mapping[str, Any], sources: Mapping[str, str] | None,
                    remedy: Callable[..., str] | None) -> dict[str, Any]:
    """FRIDAY-MODE's six keys: their values, where each came from, and which a row has kept.

    A key is **stale** when its value came from a settings row or the environment (or from a
    source nobody could name) and is not the built-in default. The row outranks the default, so the
    operator's instruction is not in force on this host and nothing else says so. Severity is a
    fact: a value equal to the one before FRIDAY-MODE (:data:`tbot.config.PRE_FRIDAY`) is a row
    seeded from the old default, certainly unintended: ERROR; any other disagreement may be a
    tighter number somebody chose: WARNING, still named and still with the command.

    On a prod profile a value equal to the pre-Friday one is the profile's own (the mode is paper
    money; prod keeps those values), so it is never stale there.

    ``coverage_problem`` is a sentence when the drive's window is wider than the chain fetch's
    warm band: those expiries are in the window and are never fetched, which is the defect the
    wiring of ``chain_warm_max_dte`` exists to end, said again at every boot in case a row undoes it.
    """
    src = {k: (sources or {}).get(k, "unknown") for k in FRIDAY_KEYS}
    values = {k: config.get(k) for k in FRIDAY_KEYS}
    prod = config.get("profile") == PROD
    stale: list[str] = []
    for key in FRIDAY_KEYS:
        origin = str(src[key])
        if not origin.startswith(("settings row", "environment", "unknown")):
            continue                    # the built-in default is, by definition, the instruction
        if values[key] == DEFAULTS[key]:
            continue
        if prod and values[key] == PRE_FRIDAY[key]:
            continue                    # prod keeps the old value by design; a row at it is no siren
        stale.append(key)

    problem: str | None = None
    severity: str | None = None
    if stale:
        seeded = [k for k in stale if values[k] == PRE_FRIDAY[k]]
        severity = "error" if seeded else "warning"
        head = ("FRIDAY-MODE SETTINGS NOT IN FORCE" if seeded else
                "FRIDAY-MODE SETTINGS DIFFER FROM THE OPERATOR'S INSTRUCTION")
        named = "; ".join(
            f"{k}={values[k]!r} ({src[k]}; the operator asked for {DEFAULTS[k]!r}, it was "
            f"{PRE_FRIDAY[k]!r} before 19 Oct 2026)" for k in stale)
        parts = []
        if remedy is not None:
            rows = [k for k in stale if not str(src[k]).startswith("environment")]
            envs = [f"TBOT_{k.upper()}" for k in stale if str(src[k]).startswith("environment")]
            if rows:
                parts.append("clear the stale settings rows by name: " + remedy(*rows))
            if envs:
                parts.append("remove from the host environment: " + ", ".join(envs))
        fix = (" To fix: " + " | ".join(parts) + ". Then restart.") if parts else ""
        problem = (f"{head}: {named}. A settings row or an environment line outranks the "
                   f"built-in default, so this host trades at the value shown, not the one "
                   f"asked for.{fix}")

    coverage_problem: str | None = None
    window, warm = values["max_dte"], values["chain_warm_max_dte"]
    if (isinstance(window, (int, float)) and isinstance(warm, (int, float))
            and not isinstance(window, bool) and not isinstance(warm, bool) and window > warm):
        coverage_problem = (
            f"EXPIRY WINDOW WIDER THAN THE CHAIN FETCH: max_dte={window!r} ({src['max_dte']}) "
            f"but chain_warm_max_dte={warm!r} ({src['chain_warm_max_dte']}): expiries "
            f"{int(warm) + 1} to {int(window)} days out are inside the drive's window and the "
            f"chain builder never fetches them, so the drive can never buy one. Set "
            f"chain_warm_max_dte to at least {int(window)}, or max_dte to at most {int(warm)}.")

    ceiling = friction_ceiling(config)
    price = ceiling.max_contract_price
    fraction = {
        "key": "quick_profit_fraction",
        "value": values["quick_profit_fraction"],
        "source": src["quick_profit_fraction"],
        "prod_value": PRE_FRIDAY["quick_profit_fraction"],
        "crossover_premium": ceiling.fraction_crossover_premium,
        "contract_cost": None if price is None else round(price * 100.0, 2),
        "take_profit_dollars": (None if price is None or not ceiling.tier_on else
                                quick_profit_target(ceiling.tier_dollars, ceiling.fraction, price)),
        "friction_ceiling_dollars": None if price is None else ceiling.ceiling_at(price),
    }
    mode = "paper" if not prod else "prod (the pre-Friday values)"
    text = (f"FRIDAY-MODE ({mode}): contracts up to ${values['max_cost_per_contract']!r} "
            f"(day budget ${values['daily_trading_budget']!r}); "
            f"expiries to {values['max_dte']!r} days (chain warm band "
            f"{values['chain_warm_max_dte']!r}, recorder {values['option_book_max_dte']!r}); "
            f"take-profit the larger of ${config.get('quick_profit_dollars')!r} and "
            f"{_tier_fraction(config):.0%} of the price paid. Paper only: a prod profile keeps "
            f"the pre-Friday values. A hypothesis acted on by decision, not a measured edge")
    return {
        "keys": list(FRIDAY_KEYS),
        "values": values,
        "defaults": {k: DEFAULTS[k] for k in FRIDAY_KEYS},
        "previous": dict(PRE_FRIDAY),
        "sources": src,
        "stale": stale,
        "severity": severity,
        "problem": problem,
        "coverage_problem": coverage_problem,
        "fraction": fraction,
        "text": text,
        "what": dict(_FRIDAY_WHAT),
    }


def long_term_spread_line(config: Mapping[str, Any]) -> dict[str, Any]:
    """The effective R6 line for a ``long_term`` entry, as a share of the premium (L-C7; READING ONLY).

    R6 judges a ``long_term`` entry against its OWN target (``cost_gate(long_term=True)``): the take-profit
    fraction the entry is priced with, at ``target_friction_multiple``. A round trip clears when
    ``friction * multiple <= target``, that is, when ``friction / premium <= take_profit_fraction /
    multiple``: 3.75 percent of the premium at the shipped 15 percent and 4. The boot log and the Switches
    page said only the fixed dollar line ($3.00, the quick-profit tier over the multiple), which does not
    bind a ``long_term`` contract: the 20 Nov review found the percentage line was the one that refused
    $1,000 contracts.

    **The fraction is the profile's, never the raw setting (M4 of the G2 review).** The entry's target is
    ``profile_from_config(config).take_profit_fraction * ask * 100`` (``app._long_term_intents``), and that
    reader takes the value from :func:`tbot.risk.long_term_take_profit.take_profit_fraction`, the leaf function this
    display calls too (one source; ``cost_gate`` must not import ``tbot.paper_trading``: it is inside the import
    closure the shadow guards walk). It falls back to the shipped 15 percent for a value outside 0.05 to 0.30, for zero, negatives, None,
    strings and NaN, and logs the garbage value once. A raw 0.9 used to print a 22.50 percent line for a
    line R6 holds at 3.75. When the setting is not the value in use the sentence says so.

    This function decides nothing and is called by no rule: it is the same arithmetic as
    :func:`cost_gate`, written out for display, and ``tests/test_the_effective_r6_line_was_not_on_the_boot_line.py``
    holds it to that function at the line, on both sides. ``fraction`` is ``None`` (and the sentence says
    why) only when the multiple is not a positive number: unknown is not zero.
    """
    mult = _multiple(config)
    tp = take_profit_fraction(config)
    raw = config.get("long_term_take_profit_fraction", DEFAULTS["long_term_take_profit_fraction"])
    in_use = (isinstance(raw, (int, float)) and not isinstance(raw, bool) and math.isfinite(raw)
              and float(raw) == tp)
    if not math.isfinite(mult) or mult <= 0:
        return {"fraction": None, "take_profit_fraction": tp, "multiple": mult,
                "text": ("long_term R6 spread line: unknown (the friction multiple is not a positive "
                         "number)")}
    line = tp / mult
    note = ("" if in_use else
            f"; the setting {raw!r} is not used (outside 0.05 to 0.30 or not a number), the strategy "
            f"takes the shipped {tp * 100:g}%")
    return {"fraction": line, "take_profit_fraction": tp, "multiple": mult,
            "text": (f"long_term R6 spread line: a round trip may cost at most {line * 100:.2f}% of "
                     f"the premium ({tp * 100:g}% take-profit / multiple {mult:g}); on a $1,000 "
                     f"contract that is ${line * 1000:.2f} of friction{note}")}


def cost_gate_reading(config: Mapping[str, Any],
                      sources: Mapping[str, str] | None = None, *,
                      remedy: Callable[..., str] | None = None) -> dict[str, Any]:
    """The effective cost gate, in words and numbers, for the boot log and the dashboard.

    ``sources`` maps each of :data:`COST_GATE_KEYS` (and :data:`CAP_KEYS`, for the ``caps``
    entry) to ``default``, ``settings row`` or ``environment`` (see
    :func:`tbot.storage.config_sync.value_sources`); a key it does not name reads ``unknown``,
    never ``default``. ``remedy`` is an optional callable taking keys and returning the command
    that clears their settings rows, so this module stays below the storage layer.

    ``problem`` is a sentence when the fixed friction ceiling is under
    :data:`BOOT_ERROR_CEILING_DOLLARS` -- the state a stale ``target_friction_multiple`` row of
    10 leaves under the $12 tier ($1.20, which admitted 3 of the 49 entries the desk made) --
    and ``None`` otherwise. The caller logs it at ERROR: a refused trade is silent, and this is
    the one place the cause can be said once.

    ``caps`` is the same reading for the operator's three caps of 13 Oct 2026
    (:func:`_caps_reading`): its own ``problem``, ``severity`` and the stale keys.

    ``friday`` is FRIDAY-MODE's six keys (:func:`_friday_reading`): the values, where each came
    from, the stale rows with the one command that clears them, the take-profit and the friction
    ceiling the dearest contract is held to, and a coverage sentence when the drive's window is
    wider than the chain fetch's warm band.

    ``entry_decay`` is the entry decay ceiling (:func:`_entry_decay_reading`): the horizon, the
    ceiling in percent of premium a day, and the source of the horizon's value.

    ``rich_band`` is the opening drive's rich-expiry band (:func:`_rich_band_reading`): the
    points over realised an expiry may be priced before the drive skips it, the source of the
    value, and -- above the shared +5 line -- a plain sentence and one worked example.
    """
    ceiling = friction_ceiling(config)
    src = {k: (sources or {}).get(k, "unknown") for k in COST_GATE_KEYS}
    values = {k: config.get(k) for k in COST_GATE_KEYS}
    problem = None
    if ceiling.dollars is not None and ceiling.dollars < BOOT_ERROR_CEILING_DOLLARS:
        named = [k for k in ("target_friction_multiple", "quick_profit_dollars")
                 if not str(src[k]).startswith("default")]
        inputs = ", ".join(
            f"{k}={values[k]!r} ({src[k]})"
            for k in ("target_friction_multiple", "quick_profit_dollars",
                      "quick_profit_enabled"))
        fix = ""
        if remedy is not None and named:
            cmds = [remedy(k) for k in named if str(src[k]).startswith("settings row")]
            envs = [f"TBOT_{k.upper()}" for k in named if src[k] == "environment"]
            parts = []
            if cmds:
                parts.append("clear the stale settings row by name: " + "; ".join(cmds))
            if envs:
                parts.append("remove from the host environment: " + ", ".join(envs))
            fix = (" To fix: " + " | ".join(parts) + ".") if parts else ""
        problem = (
            f"COST GATE CEILING IS ${ceiling.dollars:.2f} a contract, under the "
            f"${BOOT_ERROR_CEILING_DOLLARS:.2f} that still admits a normal entry "
            f"({ceiling.tier_dollars:g} / {ceiling.multiple:g}): most entries will be refused "
            f"by R6. The inputs and where each came from: {inputs}.{fix}")
    return {
        "ceiling_dollars": ceiling.dollars,
        "per_premium_dollar": (None if not math.isfinite(ceiling.per_premium_dollar)
                               else ceiling.per_premium_dollar),
        "crossover_premium": ceiling.crossover_premium,
        "tier_enabled": ceiling.tier_on,
        "multiple": ceiling.multiple,
        "values": values,
        "sources": src,
        "text": ceiling.describe(),
        "problem": problem,
        "error_below_dollars": BOOT_ERROR_CEILING_DOLLARS,
        "what": dict(_WHAT),
        "long_term_spread_line": long_term_spread_line(config),
        "caps": _caps_reading(config, sources, remedy),
        "friday": _friday_reading(config, sources, remedy),
        "entry_decay": _entry_decay_reading(config, sources),
        "rich_band": _rich_band_reading(config, sources),
    }
