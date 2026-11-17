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

Only ``long_term``, ``opening_drive`` and ``macd_rsi`` can be derived. The ``signal_desk``
signals share one scoring loop and have no exit of their own to read, ``none`` and ``clock``
have no strategy behind them: for those ``base_blocks`` returns ``None``, and a caller must
treat that as unknown, never as equal.

A key the configuration lacks makes the answer ``None`` too: a derived block is never built
from a default that the freeze did not record.
"""
from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from tbot.config import DEFAULTS
from tbot.shadow_learning.rules.frozen import FrozenConfig
from tbot.storage.config_table import NEVER_SHARED

__all__ = ["DERIVABLE_BASES", "LIVE_BASES", "SHORT_TERM_BASES", "base_blocks", "config_for"]

DERIVABLE_BASES = ("long_term", "opening_drive", "macd_rsi")
LIVE_BASES = ("opening_drive", "macd_rsi", "long_term", "signal_desk:momentum",
              "signal_desk:mean_reversion", "signal_desk:macd_cross")
"""The bases that are the bot's own entries today (as against ``none`` and ``clock``)."""

SHORT_TERM_BASES = tuple(b for b in LIVE_BASES if b != "long_term")
"""The live bases built for a hold of an hour or so. ``long_term`` is left out: a contract of
two weeks or more is its design, not a longer-dated version of something shorter."""

TREND_TURN_BARS = 10
"""The closed 1-minute channel of the chart-reading exit (CLAUDE.md section 4, PROFIT-TURN)."""

_MINUTES_PER_DAY = 1440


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
            return {
                "entry": _entry(base),
                "instrument": _instrument(
                    config, dte_min=config["long_term_min_dte"],
                    dte_max=config["long_term_max_dte"],
                    cost_cap=config["long_term_max_cost_per_contract"]),
                "exit": {
                    "stop_fraction": float(config["long_term_stop_fraction"]),
                    "max_hold_minutes": int(config["long_term_max_hold_days"]) * _MINUTES_PER_DAY,
                    "overnight": True,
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
