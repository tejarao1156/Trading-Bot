"""The interpreter: one rule file read as one decision procedure (LEARNING-LOOP T1.3).

A rule says WHEN to enter (a base reading, a direction, a window, up to three conditions), WHAT
to buy (an instrument block), HOW MANY it may hold (a risk block) and HOW to leave (an exit
block). This module turns that into the same calls the live strategies make, on a frozen
configuration, and says in words which live gates it did not replay.

**What is here and what is not.** Pure decisions only: an entry reading, a contract pick, the
rule's own risk block, the exit rules for a lot and the hold condition. The session loop (rows
in, fills, carried lots) is ``research/replay.py``: it imports the replay engine, which this
package may import only from a directory named ``research``.

**The frozen config is passed everywhere, never the live one** (:class:`Plan` holds it). Where a
live function wants a plain ``dict`` (``read_drive``, ``select_contract``) it gets a copy of the
frozen values, so a key the freeze did not record falls to that function's own default, exactly
as the live ``dict`` does for a key outside ``DEFAULTS``.

**Rules with the same base share the entry reading only** (register R2b-S15). The reading is
cached on the :class:`View` under ``(base, frozen-config hash)``; the picker, the risk block and
the virtual book are per rule.

**What a rule cannot say yet is refused with a reason** (:class:`NotReplayable`), never run on a
guess: an exit that needs several rungs to agree (``agree`` above 1), a decay-budget rung, and an
overnight hold on any base but ``long_term`` (``should_exit`` flattens at the close, and only
``long_term``'s own exit is built to carry a lot overnight).

**The ``long_term`` guard** (``tests/test_long_term_cannot_read_a_shadow_strategys_decision.py``)
reads every call into ``long_term`` code and fails when an argument is a shadow strategy's
reading. Those calls therefore live in three small functions below (:func:`_long_term_reading`,
:func:`_long_term_pick`, :func:`long_term_profile_for`) whose arguments come only from the frozen
config, plain lot values and ``long_term``'s own results.
"""
from __future__ import annotations

import datetime as dt
import math
import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field, replace
from typing import Any

from tbot.compute.confidence import ConfidenceReading, DataAccuracy
from tbot.compute.contract_selection import DriveReading, drive_budget, select_contract
from tbot.compute.regime import Regime
from tbot.data.bars import Bar, BarSeries
from tbot.data.chain import ChainSnapshot, OptionQuote
from tbot.market_calendar import ET, session_for
from tbot.paper_trading.compute.long_term import (
    LongTermProfile,
)
from tbot.paper_trading.compute.long_term import pick_contract as long_term_pick_contract
from tbot.paper_trading.compute.long_term import profile_from_config as long_term_profile
from tbot.paper_trading.compute.long_term import read_direction as long_term_read_direction
from tbot.risk.exits import ExitRules
from tbot.shadow_learning.compute import macd_rsi as macd_rsi_strategy
from tbot.shadow_learning.compute import opening_drive as opening_drive_strategy
from tbot.shadow_learning.research import lab_signals
from tbot.shadow_learning.rules import bases
from tbot.shadow_learning.rules import features as feat
from tbot.shadow_learning.rules.exit_rules import (
    LotFields,
    exit_rules_at,
    exit_rules_for_position,
)
from tbot.shadow_learning.rules.frozen import VENUE_IS_REMOTE, FrozenConfig
from tbot.shadow_learning.rules.schema import Rule, canonical_json

__all__ = [
    "DESK_ACCURACY_SCORE", "GATE_TABLES", "BaseReading", "EntryDecision", "ExitSpec", "GateNote",
    "HoldCondition", "NotReplayable", "Plan", "RuleBook", "View", "apply_exit_block",
    "build_view", "decide_entry", "desk_signal_reading", "exit_rules_for_plan", "flatten_at",
    "gate_table",
    "hold_while_holds", "is_target_reason", "long_term_profile_for", "pick_for_bet", "plan_for",
    "target_fraction_for", "unsupported_reason",
]

DESK_ACCURACY_SCORE = 0.60
"""The data accuracy the signal desk's bar-only signals are given: a DECLARED constant.

The live desk scores the chain's quality every cycle (``assess_data``) and a signal is dropped
below 0.60 (``DataAccuracy.is_tradeable``). That score is not recorded, so the replay declares
the lowest value that clears the gate. It says nothing about the book; ``signal_desk@base`` is
labelled ``not as live`` on this account."""

R17_APPLIED_FROM = dt.date(2026, 10, 2)
"""The first session the live earnings calendar can answer R17 for. Before it, R17 is not
applied and every result for such a session says so (plan T1.4)."""


class NotReplayable(ValueError):
    """A rule this interpreter cannot run as written; the message is the reason."""


# ------------------------------------------------------------------------ gate tables
@dataclass(frozen=True)
class GateNote:
    """One live gate and what the replay does with it (register R2b-S7)."""

    gate: str
    status: str                        # "replayed", "dropped" or "approximated"
    note: str


def _g(gate: str, status: str, note: str) -> GateNote:
    return GateNote(gate, status, note)


_COMMON_GATES = (
    _g("R1-R23 risk engine", "replayed",
       "the live rule list, run by tbot.risk.rules.evaluate on the rule's own virtual book, "
       "an account recomputed for every candidate"),
    _g("R9 quote freshness", "replayed",
       "on the row's own quote age; an unknown age is refused, never read as fresh"),
    _g("R17 earnings blackout", "approximated",
       f"applied only from {R17_APPLIED_FROM} (the live calendar cannot answer before it); "
       "every earlier session says 'R17 not applied'"),
    _g("UNPRICEABLE exit (no mark: sell)", "approximated",
       "a held contract the snapshot does not list, or lists with no two-sided market, takes no "
       "decision at that observation and a decided exit is withdrawn: the recorded book is a band "
       "of the chain, so an absent row is unknown, and the ladder's sell-blind exit would book a "
       "loss on the recorder's gap"),
    _g("capability ceiling", "dropped", "the replay runs at full capability, one contract a lot"),
    _g("kill switch", "dropped", "the day's realised-loss halt is not replayed"),
    _g("drawdown gate", "dropped", "not replayed"),
    _g("losing-streak halt", "dropped", "not replayed (it stops the whole bot live)"),
    _g("R14 buying power", "approximated",
       "against the rule's own virtual book, reset each session to the declared float less the "
       "cost of the lots carried in"),
    _g("cooling-off", "approximated",
       "per rule book: a sale at a profit holds its contract for reentry_after_profit_cooloff_"
       "minutes, a loss for max_hold_hours, same session only; the engine's own book is whole-bot"),
)

GATE_TABLES: Mapping[str, tuple[GateNote, ...]] = {
    "long_term": (
        _g("direction", "replayed", "long_term's own read_direction on the closed one-minute "
                                    "bars, venue_is_remote True, the frozen config"),
        _g("picker", "replayed", "long_term's pick_contract per rule book (held, cooled_off)"),
        _g("exit", "replayed", "long_term_exits.decide through the ladder's decision hook; an "
                               "overnight false flatten and rule rungs are added in rule code"),
        _g("earned confidence", "replayed", "long_term has no confidence gate"),
        _g("accuracy", "replayed", "long_term has no data-accuracy gate"),
        _g("R20/R21/R22", "replayed",
           "daily fires, capital envelope and one side (no opposite-side lot while one is held), from the "
           "book across nights"),
        _g("R23 first entry (long_term)", "replayed",
           "no long_term buy before the exchange's open plus long_term_first_entry_min (20 minutes: 09:50 ET) when the rule's frozen config "
           "holds the key; a rule frozen before it has none and buys from 09:31 as before (LONG-TERM-FIRST-ENTRY, 27 Nov 2026)"),
        _g("R17 spanning lift (long_term)", "dropped",
           "the live engine lifts R17's spanning half (a contract that lives through the next Tesla report) for a long_term buy that passed the F2 gate on a paper "
           "profile while the same-day sale is on (long_term_r17_span_lift, 7 Dec 2026); the replay cannot see the F2 record and never sets the flag, so it keeps "
           "the block: a replayed rule is refused on the sessions from Tue 29 Dec 2026 to Fri 22 Jan 2027 where the live bot buys"),
        _g("R7 friction budget", "replayed",
           "not enforced for a long_term buy when the rule's frozen config says profile paper, "
           "paper_friction_budget_enabled false and long_term_mode act (as the live engine, "
           "PAPER-LOSS-HALTS-OFF); enforced in every other case, and for every other base"),
        _g("profit floor and its pause", "dropped",
           "the live strategy sells a lot armed at +10% at the first later fresh printed bid at or under its price paid "
           "plus long_term_profit_floor_level (the built-in level 0.0 is the price paid itself; a settings row can set "
           "it higher), and makes no new entry for 15 trading minutes after such a sale; the replay has no floor memory "
           "(the profile's flag is off), so neither happens"),
        _g("stop on a second fresh reading", "dropped",
           "the live strategy (from Mon 30 Nov 2026, LONG-TERM-STOP-2READINGS) sells at the stop only at the SECOND fresh printed bid in a row "
           "at or under the line, or at once at the hard line (15%); the replay keeps no reading memory (decide is called with "
           "stop_memory False, the plain stop), so it sells at the first fresh reading at or under the line"),
        _g("entry read and re-send", "dropped",
           "the live bot reads one fresh price before a long_term buy and re-sends once after a cancel; the "
           "replay fills at the next snapshot's ask if it is at or under the limit"),
        _g("last-entry buffer, 10 minutes", "dropped",
           "live, no new long_term entry from 10 minutes before the session-end flatten (15:29 on a normal "
           "day) while the same-day sale is on; the replay stops entries only for a same-day rule, with the "
           "whole-tick gate (the flatten window, one cycle wider), from about 15:39; an overnight rule has no such stop"),
        *_COMMON_GATES,
    ),
    "opening_drive": (
        _g("direction", "replayed", "read_drive on the final one-minute bars, source webull, "
                                    "chart gate as the frozen config says, drive_log None"),
        _g("fire log per-day block", "approximated",
           "reimplemented: the rule's entries_per_day, then the refire gap and move change of "
           "the frozen config; the chart-agrees speed-up is not replayed"),
        _g("picker", "approximated", "select_contract with vols=None and offered=None: no "
                                     "repricing and no volatility surface"),
        _g("earned confidence", "dropped", "the confidence gate is not replayed"),
        _g("accuracy", "dropped", "not replayed"),
        *_COMMON_GATES,
    ),
    "macd_rsi": (
        _g("direction", "replayed", "evaluate_bars on the closed one-minute bars, the profile "
                                    "of the frozen config"),
        _g("signal already taken", "replayed", "per rule book, by the signal's own key"),
        _g("picker", "approximated", "select_contract with a synthetic DriveReading as the app "
                                     "builds one; no repricing"),
        _g("accuracy", "dropped", "not replayed"),
        *_COMMON_GATES,
    ),
    "signal_desk": (
        _g("direction", "approximated",
           "the three bar-only signals (momentum, mean_reversion, macd_cross) on a view that holds "
           "a chart and an accuracy and nothing else, which is all lab_signals reads: the chart is "
           "read_regime on the closed five-minute bars (source webull), as the desk reads it"),
        _g("inverted mirror", "replayed",
           "each signal also runs as the desk's own _inverted mirror: entry direction inverse takes "
           "the other side of the parent's reading, and nothing where the parent has no view"),
        _g("accuracy", "approximated",
           f"a declared constant, {DESK_ACCURACY_SCORE}, the lowest score that clears the desk's "
           "own bar (DataAccuracy.is_tradeable). The live score is assess_data on a ChainSnapshot "
           "and is not recorded, so it is not measured here: accuracy approximated"),
        _g("picker", "approximated",
           "select_contract with a synthetic DriveReading, vols None and offered None: not the "
           "desk's own picker (rank_contracts, apply_volatility, the repricer), so not as live"),
        _g("candidate universe", "approximated",
           "the frozen delta band, a one-day tenor floor (R18), the cost cap and the spread cap, "
           "with R6 run by the risk rules. The volatility surface is not rebuilt, so the "
           "front-expiry event kink and the room left in a held contract are dropped. The decay "
           "ceiling uses entry_decay_horizon_hours, the key the desk's own universe uses"),
        _g("refire gap", "replayed",
           "a same-direction re-entry of one stream waits signal_desk_refire_min_gap_min after the "
           "stream's own last fill, as signal_desk._refire_held holds one tag; a change of "
           "direction is never held. The live hold reads the whole ledger; this one is held within "
           "the session, which is equal because the gap's bound (375 minutes) is shorter than any "
           "overnight gap"),
        _g("acting threshold", "dropped",
           "the desk's confidence bar (learning_act_threshold), the chart cap and the capability "
           "ceiling on a reading are not replayed: a stream buys on any reading its signal gives"),
        _g("per-signal switch", "dropped",
           "signal_desk_<signal>_enabled is not read: the control measures the signal, not the "
           "switch"),
        _g("desk switch and mode", "dropped",
           "signal_desk_enabled and signal_desk_mode are not read: the replay is virtual"),
        _g("money gate", "dropped", "real_money_refusal is not replayed: a replay places no order"),
        _g("one account for six tags", "approximated",
           "each stream has a book of its own. The live desk's six tags share one account, rotate "
           "by the minute and the engine keeps the first of two intents that agree: not replayed"),
        _g("signal_desk:conviction and :negative_gamma", "dropped",
           "they need news and gamma readings the bot does not record; refused as bases"),
        *_COMMON_GATES,
    ),
    "none": (
        _g("direction", "replayed", "the rule's own direction; its conditions are the signal"),
        _g("picker", "approximated", "long_term's pick_contract with a profile built from the "
                                     "rule's instrument block"),
        *_COMMON_GATES,
    ),
    "clock": (
        _g("direction", "replayed", "the rule's own direction, taken when its window opens"),
        _g("picker", "approximated", "long_term's pick_contract with a profile built from the "
                                     "rule's instrument block"),
        *_COMMON_GATES,
    ),
}


def gate_table(base: str) -> tuple[GateNote, ...]:
    """The live gates this base replays, drops or approximates. Every base has a table."""
    key = base.split(":")[0]
    return GATE_TABLES[key]


# ------------------------------------------------------------------------- the plan
@dataclass(frozen=True)
class HoldCondition:
    """``hold_while(<feature> <op> <value>)`` parsed once."""

    feature: str
    op: str
    value: Any

    def as_condition(self) -> dict[str, Any]:
        return {"feature": self.feature, "op": self.op, "value": self.value}


@dataclass(frozen=True)
class ExitSpec:
    """The exit block read into the numbers the exit machinery takes."""

    stop_fraction: float
    max_hold_minutes: int
    overnight: bool
    trend_turn_bars: int | None
    give_back_fraction: float | None
    target: float | str | None          # "base", a fraction, or None when there is no target rung
    hold_while: HoldCondition | None
    floor_ride: str | None = None       # the profile name of a floor_ride rung (vocabulary 2), or None


_HOLD = re.compile(r"^hold_while\(\s*([a-z0-9_]+)\s*(<=|>=|==|!=|<|>)\s*([^\s()]+)\s*\)$")


def _parse_hold(text: str) -> HoldCondition:
    match = _HOLD.match(text)
    if match is None:
        raise NotReplayable(f"on_target {text!r} is not hold_while(<feature> <op> <value>)")
    name, op, token = match.groups()
    if token.lower() in ("true", "false"):
        value: Any = token.lower() == "true"
    else:
        try:
            value = float(token)
        except ValueError:
            value = token
    return HoldCondition(name, op, value)


def _exit_spec(exit_block: Mapping[str, Any]) -> ExitSpec:
    rungs = {r["kind"]: r for r in exit_block["rungs"]}
    if exit_block["agree"] > 1:
        raise NotReplayable(
            f"exit.agree is {exit_block['agree']}: several rungs must agree, which needs each "
            "rung's own verdict at the same observation; the ladder returns the first rung that "
            "fires. Only agree 1 (or 0) is replayed")
    if "decay_budget" in rungs:
        raise NotReplayable(
            "a decay_budget rung is not replayed: the ladder's decay rung spends a share of the "
            "premium over the hold, which is not a per-day ceiling; mapping one onto the other "
            "would run a different rule")
    target = rungs.get("target")
    on_target = exit_block["on_target"]
    return ExitSpec(
        stop_fraction=float(exit_block["stop_fraction"]),
        max_hold_minutes=int(exit_block["max_hold_minutes"]),
        overnight=bool(exit_block["overnight"]),
        trend_turn_bars=(int(rungs["trend_turn"]["bars"]) if "trend_turn" in rungs else None),
        give_back_fraction=(float(rungs["give_back"]["fraction"]) if "give_back" in rungs
                            else None),
        target=(None if target is None else target["fraction"]),
        hold_while=None if on_target == "sell" else _parse_hold(on_target),
        floor_ride=(rungs["floor_ride"]["profile"] if "floor_ride" in rungs else None))


@dataclass(frozen=True)
class Plan:
    """A rule made ready to run: the rule, its frozen config and every block resolved."""

    rule: Rule
    base: str
    signal: str | None
    frozen: FrozenConfig
    plain: dict[str, Any]
    frozen_key: str
    direction: str
    window: dict[str, int] | None
    conditions: tuple[dict[str, Any], ...]
    instrument: dict[str, Any]
    risk: dict[str, Any]
    exit: ExitSpec
    not_as_live: tuple[str, ...]

    @property
    def rule_id(self) -> str:
        return self.rule.rule_id

    @property
    def is_long_term(self) -> bool:
        return self.base == "long_term"

    @property
    def order_tag(self) -> dict[str, str]:
        """The order's ``meta``: R16's carve-out, R20, R21, R22 and R23 act only on a long_term order."""
        return {"strategy": "long_term"} if self.is_long_term else {}


def unsupported_reason(rule: Rule) -> str | None:
    """Why the interpreter cannot run ``rule``, or ``None``. The same test :func:`plan_for` makes."""
    try:
        plan_for(rule)
    except NotReplayable as exc:
        return str(exc)
    return None


def _check_floor_ride(spec: ExitSpec, base: str, plain: Mapping[str, Any]) -> None:
    """A ``floor_ride`` rule the replay can run as written, or :class:`NotReplayable` with the reason (the
    validator already refuses most of these; this is the interpreter's own lock). The profile's numbers ride
    past a +15% take-profit, the base's own, so the frozen take-profit must be 15%."""
    from tbot.shadow_learning.rules.research import floor_ride

    if spec.floor_ride not in floor_ride.PROFILES:
        raise NotReplayable(f"floor_ride profile {spec.floor_ride!r} is not one this code holds "
                            f"({sorted(floor_ride.PROFILES)})")
    if base != "long_term":
        raise NotReplayable(f"floor_ride is a rung of the long_term exit; this rule's base is {base!r}")
    if spec.overnight or spec.hold_while is not None or spec.target != "base":
        raise NotReplayable("floor_ride needs overnight false, no hold_while and a target rung of 'base'")
    for name, rung in (("trend_turn", spec.trend_turn_bars), ("give_back", spec.give_back_fraction)):
        if rung is not None:
            raise NotReplayable(f"a {name} rung beside floor_ride is not replayed: the ride's hold is decided "
                                "before the trend and give-back code, so the rung would act in ways nobody "
                                "specified (the rule has only a target rung and the floor_ride rung)")
    take_profit = long_term_profile(plain).take_profit_fraction
    if abs(take_profit - floor_ride.TARGET_FRACTION) > 1e-9:
        raise NotReplayable(
            f"the frozen long_term take-profit is {take_profit:.0%}, and floor_ride's profile rides past "
            f"{floor_ride.TARGET_FRACTION:.0%} (the 15% target of its numbers): another take-profit makes "
            "the profile another rule")


def _float_words(value: object) -> str:
    """The run's virtual float for a label: ``$5,000``, or ``unknown`` when the frozen setting is not a number."""
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value):
        return "unknown"
    return f"${float(value):,.0f}"


def plan_for(rule: Rule, *, float_dollars: float | None = None) -> Plan:
    """Resolve ``rule`` against its own frozen config, or raise :class:`NotReplayable`.

    ``float_dollars`` is the virtual book's float. The frozen config's ``capital`` is the
    declared setting, and the bot re-bases the real float from its capital ledger (which a freeze
    does not hold, see ``frozen.py``), so a replay says its float out loud. ``None`` keeps the
    frozen setting."""
    frozen = rule.frozen
    if not isinstance(frozen, FrozenConfig):
        raise NotReplayable(f"rule {rule.rule_id} carries no frozen config, so it has no "
                            "configuration to run on")
    data = rule.data
    entry = data["entry"]
    base_full = entry["base"]
    base, _, signal = base_full.partition(":")
    plain = dict(frozen)
    if float_dollars is not None:
        if not math.isfinite(float_dollars) or float_dollars <= 0.0:
            raise NotReplayable(f"the virtual float {float_dollars!r} is not a positive number")
        plain["capital"] = float(float_dollars)
    instrument, risk = data.get("instrument"), data.get("risk")
    if instrument is None or risk is None:
        # A rule made by a model or the council has neither block: code fills them from the
        # base's own values (bases.base_blocks). A base with no values of its own to derive
        # from (the desk's signals, none, clock) cannot be filled, and is refused: unknown is
        # never read as equal.
        derived = bases.base_blocks(base_full, plain)
        if derived is None:
            raise NotReplayable(
                f"a {base_full} rule with no instrument or risk block cannot be filled from the "
                "base's own values: that base has none to derive them from")
        instrument = instrument if instrument is not None else derived["instrument"]
        risk = risk if risk is not None else derived["risk"]
    instrument, risk = dict(instrument), dict(risk)
    spec = _exit_spec(data["exit"])
    if spec.floor_ride is not None:
        _check_floor_ride(spec, base, plain)
    if spec.overnight and base != "long_term":
        raise NotReplayable(
            f"exit.overnight is true on a {base_full} rule: the exit ladder flattens at the close "
            "and only long_term's own exit carries a lot overnight")
    labels: list[str] = []
    if base in ("opening_drive", "macd_rsi", "signal_desk"):
        labels.append(f"{base_full}: not as live (see the gate table)")
    if base == "long_term":
        labels.append("long_term: not as live: no profit floor or its pause, no entry read or re-send, no "
                      "10-minute last-entry buffer (see the gate table)")
        labels.append(f"long_term: virtual float {_float_words(plain.get('capital'))} for this run (the nightly's "
                      "default is $5,000; the live float was $2,000 on 24 Nov 2026); R14 and R15 are judged against "
                      "the float, and R21 against the fixed long_term_capital_dollars, so a result at another "
                      "float is not comparable")
    if base == "signal_desk":
        labels.append("signal_desk: 3 bar-only signals, accuracy approximated (a declared "
                      f"{DESK_ACCURACY_SCORE}, not measured); the picker is select_contract, "
                      "not the desk's own")
    if plain.get("loser_cut_enabled") is True:
        labels.append("the loser cut is ON in the frozen config and is NOT replayed (it needs "
                      "the bid peak and the 300 s gap rule): not as live")
    frozen_key = canonical_json(frozen.hashed_part())
    return Plan(rule=rule, base=base, signal=signal or None, frozen=frozen, plain=plain,
                frozen_key=frozen_key, direction=entry["direction"], window=entry["window"],
                conditions=tuple(entry["conditions"]), instrument=instrument, risk=risk,
                exit=spec, not_as_live=tuple(labels))


# ---------------------------------------------------------------------------- the view
@dataclass
class View:
    """Everything one rule may read at one instant, built once and shared by every rule.

    ``readings`` caches the entry reading per ``(base, frozen-config)``: rules with the same
    base share it (and nothing else).
    """

    now: dt.datetime
    asof: dt.date
    features: feat.FeatureSet
    snapshot: ChainSnapshot
    series1: BarSeries
    readings: dict[tuple[str, str], BaseReading] = field(default_factory=dict)
    _closes: list[tuple[dt.datetime, float]] | None = field(default=None, repr=False)

    def closes(self) -> list[tuple[dt.datetime, float]]:
        """``(bar open, close)`` of every closed one-minute bar, built once per instant: every
        lot and every control reads the same list."""
        if self._closes is None:
            self._closes = [(b.ts, b.close) for b in self.features.closed_one_minute]
        return self._closes

    @property
    def spot(self) -> float:
        return self.snapshot.spot


def build_view(*, now: dt.datetime, one_minute: Sequence[Bar], snapshot: ChainSnapshot,
               frozen: Mapping[str, Any], symbol: str = "TSLA",
               features: feat.FeatureSet | None = None) -> View:
    """The view at ``now``: features from the closed bars, the chain as the pickers read it.

    ``features`` lets a session loop compute the bar features once for an instant and share them
    with every rule (they depend on the bars and on the RSI/ADX periods, which no rule sets)."""
    fs = features or feat.compute_bar_features(one_minute, now=now, config=frozen, symbol=symbol)
    return View(now=now, asof=now.astimezone(ET).date(), features=fs, snapshot=snapshot,
                series1=BarSeries(symbol, "1m", list(fs.closed_one_minute)))


# ---------------------------------------------------------------- the rule book (state in)
@dataclass(frozen=True)
class RuleBook:
    """What the interpreter reads of one rule's own book. The replay owns and updates it."""

    open_occ: frozenset[str] = frozenset()
    open_lots: int = 0
    fires_today: int = 0
    last_sale_at: dt.datetime | None = None
    cooled: Mapping[str, dt.datetime] = field(default_factory=dict)
    taken_signals: frozenset[str] = frozenset()
    last_fire: tuple[dt.datetime, float | None] | None = None
    """The rule's latest entry today: when, and the move from the open it was taken on."""
    last_fire_bet: str | None = None
    """The side (``up`` or ``down``) of that entry, for the signal desk's same-direction refire
    gap. ``None`` is unknown, and an unknown side holds nothing."""

    def cooled_at(self, now: dt.datetime) -> dict[str, dt.datetime]:
        return {occ: until for occ, until in self.cooled.items() if until > now}


# ------------------------------------------------------------------ the entry readings
@dataclass(frozen=True)
class BaseReading:
    """A base's reading at one instant: a side to bet, or why not."""

    base: str
    direction: str | None
    why: str
    drive: DriveReading | None = None
    signal_key: str | None = None
    move: float | None = None


def _no(base: str, why: str, **extra: Any) -> BaseReading:
    return BaseReading(base=base, direction=None, why=why, **extra)


def _long_term_reading(series: BarSeries, now: dt.datetime, plain: Mapping[str, Any]
                       ) -> BaseReading:
    """long_term's own direction. Arguments: the bars, the clock, the frozen values, the declared
    venue flag; nothing of another strategy (the guard names this function's shape)."""
    got = long_term_read_direction(series, now=now, config=plain,
                                   venue_is_remote=VENUE_IS_REMOTE)
    return BaseReading(base="long_term", direction=got.direction, why=got.why, move=got.move)


def _drive_chart(view: View) -> opening_drive_strategy.ChartInput:
    series5 = BarSeries(view.series1.symbol, "5m", list(view.features.closed_five_minute))
    return opening_drive_strategy.ChartInput(series5, "webull", None)


def _opening_drive_reading(view: View, plan: Plan) -> BaseReading:
    reading = opening_drive_strategy.read_drive(
        now=view.now, series=view.series1, config=plan.plain, drive_log=None,
        venue_is_remote=VENUE_IS_REMOTE, final_only=True, source="webull",
        chart=_drive_chart(view))
    direction = reading.direction if reading.fires and reading.direction in ("up", "down") \
        else None
    return BaseReading(base="opening_drive", direction=direction, why=reading.why,
                       drive=reading, move=reading.move)


def _macd_rsi_reading(view: View, plan: Plan) -> BaseReading:
    profile = macd_rsi_strategy.profile_from_config(plan.plain, view.series1.symbol)
    decision = macd_rsi_strategy.evaluate_bars(list(view.features.closed_one_minute), profile,
                                               view.now)
    if not decision.is_signal:
        return _no("macd_rsi", f"{decision.status}: {decision.reason}")
    drive = DriveReading(
        at=view.now.astimezone(ET), fires=True, in_window=True, direction=decision.direction,
        move=None, session_open=None, last=decision.reading.close, why=decision.reason,
        bar_age_s=decision.reading.age_s)
    return BaseReading(base="macd_rsi", direction=decision.direction, why=decision.reason,
                       drive=drive, signal_key=decision.signal_key)


@dataclass(frozen=True)
class _DeskView:
    """The two attributes the bar-only desk signals read (``lab_signals`` reads nothing else)."""

    chart: Regime
    accuracy: DataAccuracy


def _desk_accuracy() -> DataAccuracy:
    return DataAccuracy(score=DESK_ACCURACY_SCORE, staleness_s=0.0, greek_coverage=1.0,
                        quotable_share=1.0, notes=["declared constant, not measured"])


def desk_signal_reading(signal: str, chart: Regime, plain: Mapping[str, Any]
                        ) -> ConfidenceReading | None:
    """One of the desk's three bar-only signals (:data:`bases.DESK_SIGNALS`) on ``chart`` and the
    declared accuracy, as the live desk's own ``reading_for`` gives it, or ``None`` for no view.

    The one place the replay builds the desk's view: the ``signal_desk@base`` control reads it, and
    so does the MACD-cross hit-rate record (``research.macd_cross_record``). A signal that needs
    anything but the chart and the accuracy (``conviction``, ``negative_gamma``) is refused, never
    given an invented input."""
    if signal not in bases.DESK_SIGNALS:
        raise ValueError(f"{signal!r} is not a bar-only desk signal ({bases.DESK_SIGNALS}): the "
                         "others need readings the bot does not record")
    desk = _DeskView(chart=chart, accuracy=_desk_accuracy())
    return lab_signals.reading_for(
        desk, signal,                                            # type: ignore[arg-type]
        mean_reversion_rsi_low=float(plain["signal_desk_mean_reversion_rsi_low"]),
        mean_reversion_rsi_high=float(plain["signal_desk_mean_reversion_rsi_high"]),
        macd_cross_floor=float(plain["signal_desk_macd_cross_floor"]))


def _signal_desk_reading(view: View, plan: Plan) -> BaseReading:
    base = f"signal_desk:{plan.signal}"
    reading = desk_signal_reading(plan.signal or "", view.features.regime, plan.plain)
    if reading is None or reading.direction not in ("up", "down"):
        return _no(base, f"{plan.signal} has no view on the closed five-minute chart")
    drive = DriveReading(
        at=view.now.astimezone(ET), fires=True, in_window=True, direction=reading.direction,
        move=None, session_open=None, last=view.features.last_close,
        why=f"{plan.signal}: {'; '.join(reading.reasons) or 'chart reading'}")
    return BaseReading(base=base, direction=reading.direction, why=drive.why, drive=drive)


def read_base(plan: Plan, view: View) -> BaseReading:
    """The base's reading at ``view``, shared by every rule of the same base and frozen config."""
    key = (f"{plan.base}:{plan.signal}", plan.frozen_key)
    cached = view.readings.get(key)
    if cached is not None:
        return cached
    if plan.base == "long_term":
        got = _long_term_reading(view.series1, view.now, plan.plain)
    elif plan.base == "opening_drive":
        got = _opening_drive_reading(view, plan)
    elif plan.base == "macd_rsi":
        got = _macd_rsi_reading(view, plan)
    elif plan.base == "signal_desk":
        got = _signal_desk_reading(view, plan)
    else:                                    # none, clock: the rule's own conditions decide
        got = BaseReading(base=plan.base, direction=plan.direction
                          if plan.direction in ("up", "down") else None,
                          why="the rule's own conditions are its signal")
    view.readings[key] = got
    return got


# --------------------------------------------------------------------- the entry decision
@dataclass(frozen=True)
class EntryDecision:
    """What the interpreter says at one instant: a contract to buy, or the reason it does not.

    ``stage`` names the first thing that stopped it (``window``, ``signal``, ``side``,
    ``conditions``, ``risk``, ``no_contract``, ``book_conditions``) or ``ok``.
    """

    stage: str
    reason: str
    quote: OptionQuote | None = None
    bet: str | None = None
    right: str | None = None
    reading: BaseReading | None = None
    signal_key: str | None = None
    fire_move: float | None = None

    @property
    def enters(self) -> bool:
        return self.stage == "ok" and self.quote is not None


def _bet(plan: Plan, reading: BaseReading) -> str | None:
    if plan.direction in ("up", "down"):
        return plan.direction if (plan.base in ("none", "clock") or reading.direction) else None
    if reading.direction is None:
        return None
    if plan.direction == "base":
        return reading.direction
    return "down" if reading.direction == "up" else "up"          # inverse


def _right_for(plan: Plan, bet: str) -> tuple[str | None, str]:
    side = plan.instrument["side"]
    natural = "C" if bet == "up" else "P"
    if side == "follow":
        return natural, ""
    wanted = "C" if side == "call" else "P"
    if wanted != natural:
        return None, f"the rule buys only {side}s and the bet is {bet}"
    return natural, ""


def _window_stage(plan: Plan, view: View) -> str | None:
    if plan.window is None:
        return None
    minute = view.features.values.get("minute_of_day")
    if minute is None:
        return "minute of the day is unknown"
    lo, hi = plan.window["start_minute"], plan.window["end_minute"]
    if not lo <= minute < hi:
        return f"minute {minute:.1f} is outside the rule's window {lo}-{hi}"
    return None


def _risk_stage(plan: Plan, view: View, book: RuleBook, reading: BaseReading,
                bet: str | None = None) -> str | None:
    r = plan.risk
    if book.open_lots >= r["max_open_lots"]:
        return f"{book.open_lots} lot(s) open, the rule's limit is {r['max_open_lots']}"
    if book.fires_today >= r["entries_per_day"]:
        return f"{book.fires_today} entries today, the rule's limit is {r['entries_per_day']}"
    if r["cooloff_minutes"] > 0 and book.last_sale_at is not None:
        waited = (view.now - book.last_sale_at).total_seconds() / 60.0
        if waited < r["cooloff_minutes"]:
            return (f"{waited:.0f} minutes since the rule's last sale, its cool-off is "
                    f"{r['cooloff_minutes']}")
    if plan.base == "macd_rsi" and reading.signal_key in book.taken_signals:
        return f"the signal {reading.signal_key} was already taken"
    if plan.base == "clock" and book.fires_today >= 1:
        return "the clock rule enters once, when its window opens"
    if plan.base == "signal_desk" and book.last_fire is not None and bet is not None \
            and book.last_fire_bet == bet:
        # signal_desk._refire_held: one tag's same-direction re-entry waits; another side is new
        # information and is never held
        gap = float(plan.plain["signal_desk_refire_min_gap_min"])
        waited = (view.now - book.last_fire[0]).total_seconds() / 60.0
        if gap > 0 and waited < gap:
            return (f"the last {bet} entry was {waited:.0f} minutes ago, the desk's refire gap "
                    f"is {gap:g}")
    if plan.base == "opening_drive" and book.last_fire is not None:
        at, move = book.last_fire
        gap = float(plan.plain["drive_refire_min_gap_min"])
        change = float(plan.plain["drive_refire_min_move_change"])
        waited = (view.now - at).total_seconds() / 60.0
        if gap > 0 and waited < gap:
            return f"the last fire was {waited:.0f} minutes ago, the refire gap is {gap:g}"
        if move is not None and reading.move is not None and abs(reading.move - move) < change:
            return (f"the move has changed by {abs(reading.move - move):.4f} since the last "
                    f"fire, a refire needs {change:g}")
    return None


def _instrument_config(plan: Plan) -> dict[str, Any]:
    """A copy of the frozen values with the rule's instrument block laid over them."""
    ins = plan.instrument
    cfg = dict(plan.plain)
    cfg["single_leg_delta_min"] = float(ins["delta_min"])
    cfg["single_leg_delta_max"] = float(ins["delta_max"])
    cfg["max_spread_fraction"] = float(ins["max_spread_share"])
    cfg["max_dte"] = int(ins["dte_max"])
    cfg["max_cost_per_contract"] = float(ins["cost_cap"])
    cfg["long_term_max_cost_per_contract"] = float(ins["cost_cap"])
    return cfg


def long_term_profile_for(plan: Plan) -> LongTermProfile:
    """The picker's and the exit's profile for ``plan``: the frozen config's, with the rule's
    instrument and exit blocks laid over it. Built directly, never through the config reader,
    whose range lock would silently replace an out-of-range value with the shipped default."""
    base = long_term_profile(plan.plain)
    take_profit = base.take_profit_fraction
    if plan.exit.target is None:
        take_profit = math.inf
    elif plan.exit.target != "base":
        take_profit = float(plan.exit.target)
    return replace(
        base, min_dte=int(plan.instrument["dte_min"]), max_dte=int(plan.instrument["dte_max"]),
        max_cost_per_contract=float(plan.instrument["cost_cap"]),
        stop_fraction=plan.exit.stop_fraction, take_profit_fraction=take_profit,
        max_hold_days=plan.exit.max_hold_minutes / 1440.0,
        # LONG-TERM-SAME-DAY (18 Nov 2026): the rule's own exit block decides whether a lot is
        # sold the day it is bought, NOT the frozen config's `long_term_same_day_only`: a rule with
        # `overnight: true` (long_term@overnight, long_term@trendhold) must still replay overnight
        # whatever paper runs, and a rule with `overnight: false` is the same-day rule.
        same_day_only=not plan.exit.overnight,
        # LONG-TERM-PROFIT-FLOOR (24 Nov 2026): a rule's exit block is its whole exit, and a replay keeps no floor memory (no
        # `floor_peak` is ever handed to `decide` there), so the profile says so: the frozen paper configuration has the
        # floor ON and a rule that is judged against the live strategy must not read as if it carried one. A rule cannot say
        # a floor (a new vocabulary version would be needed; not built).
        profit_floor_enabled=False,
        # LONG-TERM-STOP-2READINGS (27 Nov 2026): the same for the stop's second reading. The replay keeps no reading memory (`decide` is called
        # with `stop_memory` False), so the profile says the plain stop; a rule's own `stop_fraction` may also be at or above the hard line.
        stop_second_reading=False)


def _long_term_pick(plan: Plan, quotes: Sequence[OptionQuote], bet: str, asof: dt.date,
                    held: frozenset[str], cooled: Mapping[str, dt.datetime]
                    ) -> OptionQuote | None:
    """long_term's own picker on the rule's book. Arguments: quotes, the bet, the date, the
    frozen values with the rule's instrument over them, the rule's held and cooled sets."""
    return long_term_pick_contract(
        quotes, bet, asof=asof, config=_instrument_config(plan),
        profile=long_term_profile_for(plan), held=held, cooled_off=cooled)


def _drive_pick(plan: Plan, view: View, reading: BaseReading, bet: str, book: RuleBook
                ) -> OptionQuote | None:
    """The drive's picker (``select_contract``) with the rule's instrument over the config."""
    cfg = _instrument_config(plan)
    floor = int(plan.instrument["dte_min"])
    quotes = [q for q in view.snapshot.quotes if (q.expiry - view.asof).days >= floor]
    if not quotes:
        return None
    snapshot = replace(view.snapshot, quotes=quotes)
    base_reading = reading.drive
    assert base_reading is not None
    fires = replace(base_reading, direction=bet, fires=True)
    float_dollars = float(plan.plain["capital"])
    return select_contract(
        snapshot, fires, asof=view.asof, config=cfg, vols=None,
        budget=drive_budget(cfg, None, float_dollars), offered=None, held=book.open_occ,
        cooled_off=book.cooled_at(view.now), float_in_force=float_dollars)


def _pick(plan: Plan, view: View, reading: BaseReading, bet: str, book: RuleBook
          ) -> OptionQuote | None:
    if plan.base in ("long_term", "none", "clock"):
        return _long_term_pick(plan, view.snapshot.quotes, bet, view.asof, book.open_occ,
                               book.cooled_at(view.now))
    return _drive_pick(plan, view, reading, bet, book)


def pick_for_bet(plan: Plan, view: View, bet: str) -> OptionQuote | None:
    """The contract the rule's own picker would choose for ``bet`` at ``view``, on a book that
    holds nothing and cools nothing: what a control lot buys (plan T1.5). ``None`` when the rule's
    side says it never buys that kind of contract, or nothing passes the picker's constraints."""
    right, _why = _right_for(plan, bet)
    if right is None:
        return None
    reading = read_base(plan, view)
    if plan.base in ("opening_drive", "macd_rsi", "signal_desk") and reading.drive is None:
        drive = DriveReading(
            at=view.now.astimezone(ET), fires=True, in_window=True, direction=bet, move=None,
            session_open=None, last=view.features.last_close,
            why="a control lot: the side is drawn, not read")
        reading = replace(reading, drive=drive)
    return _pick(plan, view, reading, bet, RuleBook())


def decide_entry(plan: Plan, view: View, book: RuleBook) -> EntryDecision:
    """One rule's entry decision at one instant. Pure; the first thing that stops it is named."""
    why = _window_stage(plan, view)
    if why is not None:
        return EntryDecision("window", why)
    reading = read_base(plan, view)
    bet = _bet(plan, reading)
    if bet is None:
        return EntryDecision("signal", reading.why, reading=reading)
    right, refusal = _right_for(plan, bet)
    if right is None:
        return EntryDecision("side", refusal, reading=reading, bet=bet)
    bar_conditions = [c for c in plan.conditions if c["feature"] not in feat.BOOK_FEATURES]
    holds, failed = feat.conditions_hold(bar_conditions, view.features.values)
    if not holds:
        return EntryDecision("conditions", "; ".join(failed), reading=reading, bet=bet,
                             right=right)
    why = _risk_stage(plan, view, book, reading, bet)
    if why is not None:
        return EntryDecision("risk", why, reading=reading, bet=bet, right=right)
    quote = _pick(plan, view, reading, bet, book)
    if quote is None:
        return EntryDecision("no_contract", "no contract in the rule's instrument block passes "
                                            "the picker's hard constraints", reading=reading,
                             bet=bet, right=right)
    book_values = {name: feat.book_feature(name, quote) for name in feat.BOOK_FEATURES}
    book_conditions = [c for c in plan.conditions if c["feature"] in feat.BOOK_FEATURES]
    holds, failed = feat.conditions_hold(book_conditions, book_values)
    if not holds:
        return EntryDecision("book_conditions", "; ".join(failed), reading=reading, bet=bet,
                             right=right)
    return EntryDecision("ok", f"{reading.why}", quote=quote, bet=bet, right=right,
                         reading=reading, signal_key=reading.signal_key,
                         fire_move=reading.move)


# -------------------------------------------------------------------------- the exits
_TARGET_REASONS = frozenset({"target", "quick_profit", "long_term_target"})


def is_target_reason(reason: object) -> bool:
    """Whether an exit reason is a take-profit, the one ``hold_while`` may hold past."""
    return str(reason) in _TARGET_REASONS


def target_fraction_for(plan: Plan, rules: ExitRules) -> float:
    """The ladder's take-profit fraction for ``plan`` (the order's own target, R6's input)."""
    spec = plan.exit.target
    if spec is None:
        return math.inf
    return rules.target_fraction if spec == "base" else float(spec)


def apply_exit_block(rules: ExitRules, spec: ExitSpec) -> ExitRules:
    """The exit block laid over the live rules built from the frozen config.

    * ``stop_fraction``: the rule's.
    * ``max_hold_minutes`` becomes ``max_hold_hours``; the trend extension up to the ceiling
      stays as the live ladder has it, and never below the hold.
    * ``trend_turn(bars)``: ``trend_mode`` act with that channel; no rung, mode off.
    * ``give_back(f)``: the give-back rung on at that fraction; no rung, off.
    * ``target``: ``"base"`` leaves the ladder's take-profit and the quick-profit tier as the
      frozen config has them; a fraction sets the ladder's target; no target rung means no
      take-profit at all (the tier is switched off).
    """
    hours = spec.max_hold_minutes / 60.0
    out = replace(rules, stop_fraction=spec.stop_fraction, max_hold_hours=hours,
                  max_hold_hours_ceiling=max(rules.max_hold_hours_ceiling, hours))
    if spec.trend_turn_bars is None:
        out = replace(out, trend_mode="off")
    else:
        out = replace(out, trend_mode="act", trend_donchian_n=spec.trend_turn_bars)
    if spec.give_back_fraction is None:
        out = replace(out, giveback_enabled=False)
    else:
        out = replace(out, giveback_enabled=True, giveback_fraction=spec.give_back_fraction)
    if spec.target is None:
        out = replace(out, target_fraction=math.inf, quick_profit_enabled=False)
    elif spec.target != "base":
        out = replace(out, target_fraction=float(spec.target))
    return out


def exit_rules_for_plan(plan: Plan, now: dt.datetime, *, lot_strategy: str | None,
                        ask: float | None, schedule: list | None = None) -> ExitRules:
    """The ``ExitRules`` for one lot of ``plan`` at ``now``: the three live layers built from the
    frozen config (:mod:`tbot.shadow_learning.rules.exit_rules`), then the rule's exit block."""
    layered = exit_rules_at(now, plan.frozen, schedule=schedule)
    layered = exit_rules_for_position(layered, LotFields(strategy=lot_strategy, ask=ask),
                                      plan.frozen)
    return apply_exit_block(layered, plan.exit)


def flatten_at(plan: Plan, now: dt.datetime, rules: ExitRules) -> dt.datetime | None:
    """When a lot of a rule that may not stay overnight must be sold on ``now``'s session.

    ``close_before_end_min`` of the rules before the close (15:40, or 15:30 before a release).
    ``None`` for a rule that may stay overnight, or when there is no session today.
    """
    if plan.exit.overnight:
        return None
    session = session_for(now.astimezone(ET).date())
    if session is None:
        return None
    return session.close - dt.timedelta(minutes=rules.close_before_end_min)


def hold_while_holds(plan: Plan, view: View, side: str) -> tuple[bool, str]:
    """Whether the rule's ``hold_while`` condition holds for a lot on ``side`` ("C" or "P").

    ``(False, ...)`` with no condition (``on_target: sell``) and for any unreadable feature: a
    take-profit is held only on evidence, never on a guess.
    """
    cond = plan.exit.hold_while
    if cond is None:
        return False, "the rule sells at its target"
    values = dict(view.features.values)
    values["trend5_with_position"] = feat.trend5_with_position(view.features.regime, side)
    return feat.condition_holds(cond.as_condition(), values)


