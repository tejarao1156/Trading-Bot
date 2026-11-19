"""What each live strategy's own blocks are, derived from a configuration (LEARNING-LOOP T1.1).

A copy of a live strategy (a control) and the rules measured against it must say the same
thing the strategy says. This module turns a frozen configuration into the ``entry``,
``instrument``, ``exit`` and ``risk`` blocks the rule format would use to write the
strategy down. Three uses, all in this package:

* a control is accepted only if its blocks equal these (``schema``);
* a rule with a ``paper_setting`` must equal the ``long_term`` blocks except for the one
  field the setting changes (``schema``, register R3b-B2);
* the ``exit_tuning_on_current_entries`` dead family asks whether a rule's exit differs
  from its base's own (``vocabulary``).

Only ``long_term``, ``opening_drive`` and ``macd_rsi`` can be derived by :func:`base_blocks`.
``none`` and ``clock`` have no strategy behind them, and a rule on a ``signal_desk`` base is not
filled from the desk's values (a model rule on a desk base is refused, ``interpret.plan_for``):
for those ``base_blocks`` returns ``None``, and a caller must treat that as unknown, never as
equal.

The ``signal_desk@base`` control is the one place the desk's values are written down
(:func:`control_blocks`, LEARNING-LOOP T1.5, register R3a-F10): the desk's three bar-only signals,
each as itself and as the desk's own ``_inverted`` mirror, six rule files because the rule format
names one signal per base. A control is the desk as the freeze runs it, so it is the one rule that
may state them; the values come from the same keys ``app._candidate_universe`` and the exit
ladder read.

A key the configuration lacks makes the answer ``None`` too: a derived block is never built
from a default that the freeze did not record.
"""
from __future__ import annotations

from collections.abc import Mapping
from types import MappingProxyType
from typing import Any

from tbot.config import DEFAULTS
from tbot.shadow_learning.rules.frozen import FrozenConfig
from tbot.storage.config_table import NEVER_SHARED

__all__ = [
    "DERIVABLE_BASES", "DESK_CONTROLS", "DESK_SIGNALS", "DESK_TENOR_FLOOR_DAYS", "LIVE_BASES",
    "SAME_DAY_HOLD_MINUTES", "SHORT_TERM_BASES", "base_blocks", "config_for", "control_blocks",
]

DERIVABLE_BASES = ("long_term", "opening_drive", "macd_rsi")
LIVE_BASES = ("opening_drive", "macd_rsi", "long_term", "signal_desk:momentum",
              "signal_desk:mean_reversion", "signal_desk:macd_cross")
"""The bases that are the bot's own entries today (as against ``none`` and ``clock``)."""

SHORT_TERM_BASES = tuple(b for b in LIVE_BASES if b != "long_term")
"""The live bases built for a hold of an hour or so. ``long_term`` is left out: a contract of
two weeks or more is its design, not a longer-dated version of something shorter."""

DESK_SIGNALS = ("momentum", "mean_reversion", "macd_cross")
"""The desk signals that read the chart and the data accuracy only, so a recorded minute can run
them. ``conviction`` (news) and ``negative_gamma`` (gamma) are refused as bases."""

DESK_CONTROLS: Mapping[str, tuple[str, str]] = MappingProxyType({
    f"signal_desk_{signal}{'_inverted' if inverted else ''}@base":
        (f"signal_desk:{signal}", "inverse" if inverted else "base")
    for inverted in (False, True) for signal in DESK_SIGNALS})
"""The six streams of the ``signal_desk@base`` control: rule id -> (entry base, entry direction).
The desk fires each signal and its ``_inverted`` mirror (``signal_desk.propose_signal_desk``); the
mirror is direction ``inverse``, which :func:`interpret.decide_entry` reads as the other side of
the parent's reading and as nothing where the parent has no view."""

DESK_TENOR_FLOOR_DAYS = 1
"""R18: the desk never buys an option expiring today (``app._candidate_universe``'s ``tenor_floor``)."""

TREND_TURN_BARS = 10
"""The closed 1-minute channel of the chart-reading exit (CLAUDE.md section 4, PROFIT-TURN)."""

_MINUTES_PER_DAY = 1440

SAME_DAY_HOLD_MINUTES = 370
"""The ``max_hold_minutes`` the ``long_term`` base writes while the same-day rule is on: the
flatten's own 370 minutes after the open (15:40 Eastern), the number ``schema.FLATTEN_MINUTES``
names. Declared here as well, not imported, because ``schema`` imports this module; a test holds
the two equal (``test_the_shadow_base_rule_said_overnight_while_paper_flattened``)."""


def config_for(frozen: FrozenConfig | None) -> Mapping[str, Any]:
    """``frozen``, or the code defaults (minus never-shared keys) when there is none yet."""
    if frozen is not None:
        return frozen
    return FrozenConfig({k: v for k, v in DEFAULTS.items() if k not in NEVER_SHARED})


def _entry(base: str) -> dict[str, Any]:
    return {"base": base, "direction": "base", "window": None, "conditions": []}


def _short_exit(c: Mapping[str, Any]) -> dict[str, Any]:
    return {
        "stop_fraction": float(c["stop_fraction"]),
        "max_hold_minutes": round(float(c["max_hold_hours"]) * 60),
        "overnight": False,
        "rungs": [{"kind": "target", "fraction": "base"},
                  {"kind": "give_back", "fraction": float(c["giveback_fraction"])},
                  {"kind": "trend_turn", "bars": TREND_TURN_BARS}],
        "agree": 1,
        "on_target": "sell",
    }


def _instrument(c: Mapping[str, Any], *, dte_min: int, dte_max: int,
                cost_cap: float) -> dict[str, Any]:
    return {"side": "follow", "dte_min": int(dte_min), "dte_max": int(dte_max),
            "delta_min": float(c["single_leg_delta_min"]),
            "delta_max": float(c["single_leg_delta_max"]), "cost_cap": float(cost_cap),
            "max_spread_share": float(c["max_spread_fraction"])}


def base_blocks(base: str, config: Mapping[str, Any]) -> dict[str, Any] | None:
    """The ``entry``, ``instrument``, ``exit`` and ``risk`` blocks that write ``base`` down,
    or None when they cannot be derived (see the module docstring)."""
    try:
        if base == "long_term":
            same_day = config["long_term_same_day_only"]
            if type(same_day) is not bool:
                raise TypeError("long_term_same_day_only is not true or false")
            return {
                "entry": _entry(base),
                "instrument": _instrument(
                    config, dte_min=config["long_term_min_dte"],
                    dte_max=config["long_term_max_dte"],
                    cost_cap=config["long_term_max_cost_per_contract"]),
                "exit": {
                    "stop_fraction": float(config["long_term_stop_fraction"]),
                    # LONG-TERM-SAME-DAY (18 Nov 2026): the base is the strategy as the bot runs
                    # it, so it follows the key. Same-day: flat by the flatten's own minute.
                    # Otherwise the 45-day ceiling and an overnight hold, as before.
                    "max_hold_minutes": (SAME_DAY_HOLD_MINUTES if same_day else
                                         int(config["long_term_max_hold_days"])
                                         * _MINUTES_PER_DAY),
                    "overnight": not same_day,
                    "rungs": [{"kind": "target", "fraction": "base"}],
                    "agree": 1,
                    "on_target": "sell",
                },
                "risk": {"max_open_lots": int(config["max_concurrent_positions"]),
                         "entries_per_day": int(config["long_term_max_fires_per_day"]),
                         "cooloff_minutes": 0},
            }
        if base in ("opening_drive", "macd_rsi"):
            drive = base == "opening_drive"
            return {
                "entry": _entry(base),
                "instrument": _instrument(
                    config, dte_min=0 if drive else config["macd_rsi_min_dte"],
                    dte_max=config["max_dte"], cost_cap=config["max_cost_per_contract"]),
                "exit": _short_exit(config),
                "risk": {
                    "max_open_lots": int(config["max_concurrent_positions"]),
                    "entries_per_day": int(config["opening_drive_max_fires_per_day" if drive
                                                  else "macd_rsi_max_fires_per_day"]),
                    "cooloff_minutes": round(float(
                        config["reentry_after_profit_cooloff_minutes" if drive
                               else "macd_rsi_cooloff_min"])),
                },
            }
    except (LookupError, TypeError, ValueError):
        return None
    return None


def _desk_blocks(base: str, direction: str, c: Mapping[str, Any]) -> dict[str, Any] | None:
    """The blocks of one desk stream, or None for a base that is not one of the three."""
    if base not in {f"signal_desk:{signal}" for signal in DESK_SIGNALS}:
        return None
    try:
        return {
            "entry": {"base": base, "direction": direction, "window": None, "conditions": []},
            "instrument": _instrument(c, dte_min=DESK_TENOR_FLOOR_DAYS, dte_max=c["max_dte"],
                                      cost_cap=c["max_cost_per_contract"]),
            "exit": _short_exit(c),
            "risk": {"max_open_lots": int(c["max_concurrent_positions"]),
                     "entries_per_day": int(c["max_trades_per_day"]),
                     "cooloff_minutes": round(float(c["reentry_after_profit_cooloff_minutes"]))},
        }
    except (LookupError, TypeError, ValueError):
        return None


def control_blocks(rule_id: str, base: str, config: Mapping[str, Any]) -> dict[str, Any] | None:
    """The blocks a control called ``rule_id`` on ``base`` must carry, or None when unknown.

    A desk stream (:data:`DESK_CONTROLS`) is derived by :func:`_desk_blocks`, and ``base`` must be
    the one its id names. Any other control is ``base``'s own :func:`base_blocks`.
    """
    stream = DESK_CONTROLS.get(rule_id)
    if stream is None:
        return base_blocks(base, config)
    if stream[0] != base:
        return None
    return _desk_blocks(base, stream[1], config)
