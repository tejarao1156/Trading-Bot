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
    PREVIOUS_CAPS,
    PROD,
    PROD_CEILINGS,
    RICH_BAND_KEY,
    RICH_BAND_PREVIOUS,
    RICH_BAND_PROD,
    RICH_BAND_ROLLBACK,
    SEEDED_OR_ROLLBACK_WORDS,
    rich_band_row_is_below_default,
)
from tbot.risk.exits import (
    SESSION_HOURS,
    THETA_BUDGET_DEFAULT,
    ExitRules,
    entry_decay_ceiling,
    entry_decay_horizon_hours,
)

__all__ = [
    "BOOT_ERROR_CEILING_DOLLARS",
    "CAP_KEYS",
    "COST_GATE_KEYS",
    "ENTRY_DECAY_KEYS",
    "LADDER_TARGET_FRACTION",
    "RICH_BAND_KEYS",
    "CostGate",
    "FrictionCeiling",
    "cost_gate",
    "cost_gate_reading",
    "friction_ceiling",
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
    """The quick-profit tier in dollars a contract, or ``None`` when the tier is off.

    Read with the shipped default when a hand-built configuration lacks the key, never as
    "off": the tier can only make the rule stricter.
    """
    if not config.get("quick_profit_enabled", DEFAULTS["quick_profit_enabled"]):
        return None
    return float(config.get("quick_profit_dollars", DEFAULTS["quick_profit_dollars"]))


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
    tier = _tier_dollars(config)
    if tier is not None and tier < target:
        target, whose = tier, f"the quick-profit tier of ${tier:.0f}"
    return target, whose


def cost_gate(per_contract_friction: float, limit_price: float,
              config: Mapping[str, Any], *, stated_target: float | None = None,
              single_long_leg: bool = True,
              ladder_fraction: float = LADDER_TARGET_FRACTION) -> CostGate:
    """R6, as one function: does this contract's friction clear its aim at this multiple?

    ``per_contract_friction`` is the whole round trip for ONE contract, in dollars
    (``OptionQuote.round_trip_friction()``); the caller divides a multi-contract order's
    total by its quantity first, because the ratio is scale-free. ``limit_price`` is the buy
    limit, per share. ``stated_target`` is the intent's own ``profit_target`` (per contract).

    ``single_long_leg=False`` is a spread: the ladder exits each leg as its own position and
    has no spread target to read, so the stated target stands alone and is required.
    """
    mult = _multiple(config)
    required = per_contract_friction * mult
    if single_long_leg:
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

    @property
    def crossover_premium(self) -> float | None:
        """The limit price (per share) below which the ladder term is the tighter one."""
        if self.dollars is None or self.per_premium_dollar <= 0:
            return None
        return self.dollars / self.per_premium_dollar

    def describe(self) -> str:
        if self.dollars is None:
            return (f"the cost gate admits friction up to ${self.per_premium_dollar:.2f} for "
                    f"every $1.00 of premium (the +{LADDER_TARGET_FRACTION:.0%} ladder over a "
                    f"multiple of {self.multiple:g}); the quick-profit tier is off")
        low = self.crossover_premium
        below = (f"; below a ${low:.2f} premium the ladder's +{LADDER_TARGET_FRACTION:.0%} is "
                 f"tighter, ${self.per_premium_dollar:.2f} for every $1.00 of premium"
                 if low is not None else "")
        return (f"the cost gate refuses friction above ${self.dollars:.2f} a contract "
                f"(the ${self.tier_dollars:g} quick-profit tier over a multiple of "
                f"{self.multiple:g}){below}")


def friction_ceiling(config: Mapping[str, Any], *,
                     ladder_fraction: float = LADDER_TARGET_FRACTION) -> FrictionCeiling:
    """The effective R6 friction ceiling for ``config``, for the boot log and the page.

    Pure arithmetic over the same terms :func:`single_leg_target` takes the minimum of.
    """
    mult = _multiple(config)
    tier = _tier_dollars(config)
    fixed = None if tier is None or mult <= 0 else tier / mult
    return FrictionCeiling(
        multiple=mult, tier_on=tier is not None,
        tier_dollars=float(config.get("quick_profit_dollars",
                                      DEFAULTS["quick_profit_dollars"])),
        dollars=fixed,
        per_premium_dollar=(ladder_fraction * 100.0 / mult) if mult > 0 else math.inf)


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
        "Dollars per contract, bid minus the price paid, at which the quick profit sells. "
        "Also the middle term of the cost gate's target while the tier is on."),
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
        "2026; 15 is the operator's cap. R7's friction budget usually binds first."),
    "opening_drive_max_fires_per_day": (
        "How many times the opening drive may fire in one session. 8 until 13 Oct 2026; 15 on "
        "paper, and always 1 on a prod profile."),
    "max_position_fraction": (
        "The share of the sizing base one position may cost (R2). 0.25 until 13 Oct 2026; 0.40 "
        "on paper only: a prod profile keeps 0.25."),
}
"""One line on each cap, for the panel."""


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
    "before the OPENING DRIVE skips it as rich. 25 on paper by default (a decision to buy a "
    "richer expiry rather than sit out, not a measured gain; the top of the range); 5 (the "
    "shared fair-value line, the drive's own until 13 Oct 2026) on a prod profile and as the "
    "shortest paper rollback, 9 the paper default of 13 to 16 Oct 2026. Only the drive reads "
    "it: the signal desk and the scoring keep +5.")


def _rollback_values_text() -> str:
    """The documented rollback values as the boot and the page say them: ``0.09 or 0.05``."""
    return " or ".join(f"{v:g}" for v in RICH_BAND_ROLLBACK)


def _rich_band_reading(config: Mapping[str, Any],
                       sources: Mapping[str, str] | None,
                       remedy: Callable[..., str] | None = None) -> dict[str, Any]:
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

    ``stale_row`` (DEFAULT-BAND) is a sentence only on a paper host whose SETTINGS ROW holds a legal
    band below the built-in default. The key is OLD: every table seeded before the default moved
    from 0.09 to 0.25 holds a copy of 0.09, a row outranks a default, and a value cannot say
    whether the row was chosen or seeded. So the sentence says both readings, in the words the
    drive trigger's rows use (:data:`tbot.config.SEEDED_OR_ROLLBACK_WORDS`), what the running band
    is while it stands, and the command that clears it by name (``remedy``, when given). The caller
    logs it at WARNING and the page draws it; it is not an error, because it may be the operator.
    """
    key = RICH_BAND_KEY
    raw_src = {k: str((sources or {}).get(k, "unknown")) for k in RICH_BAND_KEYS}
    src = dict(raw_src)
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
    below_default = (not prod and configured is not None and _same_number(configured, band)
                     and rich_band_row_is_below_default(band))
    decision_note = ""
    rollback_note = ""
    below_note = ""
    stale_row = None
    if widened and not prod and abs(points - default_points) < 1e-9:
        # The paper default is a DECISION, said where it is read (the operator, 13 and 14 Oct
        # 2026: "If it is not able to buy, then there's an issue with your thing, right?" and
        # "...so that we find all the different dogs [deals]."): paying up to this many points
        # rather than sitting out, not a measured gain, and a cost per point that is the
        # RICH-FREQUENCY study's figure and was not re-measured for twenty-five.
        decision_note = (
            f". This is paper's default since the operator's 14 Oct 2026 decision: with the "
            f"shared +{FAIR_BAND * 100:g} line the drive bought nothing on the recorded books "
            f"(the nearest legal expiry read over it on every cycle), and with round 2's "
            f"+{RICH_BAND_PREVIOUS * 100:g} it bought nothing on 14 Oct (75+ cycles, no order; "
            f"the least rich expiry read +9.3 to +11.5) or on 16 Oct (least rich +14.5), so "
            f"paper pays up to +{default_points:g} points rather than sit out. A decision to buy "
            f"a richer expiry, not a measured gain: the RICH-FREQUENCY study put the part above "
            f"the +{FAIR_BAND * 100:g} line at about $10 to $16 of a $100 ask, a figure "
            f"taken from that study and not re-measured for +{default_points:g}, and a "
            f"read-only replay found richer contracts did not lose more over an hour (confounded "
            f"with days to expiry and delta, seven clusters, below the thirty-observation "
            f"floor), which is not evidence that they win. "
            f"Rollback: set {key} to {_rollback_values_text()} and restart")
    if not prod and not widened and default_points > FAIR_BAND * 100.0:
        rollback_note = (
            f". This host is running the ROLLBACK: paper's default is +{default_points:g} "
            f"(a decision to buy a richer expiry rather than sit out), and +{points:g} comes "
            f"from {src[key]}")
    if below_default and widened:
        # Between the shared line and the default: a rollback to round 2's +9, an intermediate
        # row, or a copy an earlier boot seeded. Said in the reading whatever its source is.
        below_note = (
            f". This host is running +{points:g}, BELOW paper's default of +{default_points:g} "
            f"(the operator's 14 Oct 2026 decision), and +{points:g} comes from {src[key]}")
    if below_default and raw_src[key].startswith("settings row"):
        fix = f" Clear it by name: {remedy(key)}. Then restart." if remedy is not None else ""
        stale_row = (
            f"RICH BAND ROW BELOW THE NEW DEFAULT: settings row {key} holds {configured!r} "
            f"(+{points:g} points) and the built-in paper default is {DEFAULTS[key]!r} "
            f"(+{default_points:g} points); a settings row outranks a default. This row is "
            f"{SEEDED_OR_ROLLBACK_WORDS}. While it stands this process skips an expiry more than "
            f"+{points:g} points over realised, where +{default_points:g} was decided. A bare "
            f"--apply keeps it.{fix}")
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
            f"{decision_note}{below_note}")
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
        "previous_default": RICH_BAND_PREVIOUS,
        "sources": src,
        "band": band,
        "band_points": round(points, 4),
        "default_points": round(default_points, 4),
        "shared_line_points": round(FAIR_BAND * 100.0, 4),
        "widened": widened,
        "below_default": below_default,
        "example": example,
        "text": text,
        "problem": problem,
        "stale_row": stale_row,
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
        "caps": _caps_reading(config, sources, remedy),
        "entry_decay": _entry_decay_reading(config, sources),
        "rich_band": _rich_band_reading(config, sources, remedy),
    }
