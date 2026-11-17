"""The live exit rules, rebuilt from a config mapping alone, for the rule loop's replays.

LEARNING-LOOP T1.4 part B (plan section 11, findings R2a-F3(b) and R3a-F13).

Why this exists. The exit ladder (``tbot.risk.exits.should_exit``) is driven by an
``ExitRules`` object, and the bot builds that object in three layers:

1. **The build.** ``tbot.app.build`` makes one ``ExitRules(...)`` from the post-overlay config.
   :func:`exit_rules_from_config` is a copy of that construction.
2. **The release flatten.** ``Engine._rules_at`` passes the rules through
   ``tbot.risk.exits.event_aware_rules``: on the one or two days before a deliveries or
   earnings release, the session-end flatten starts earlier. :func:`exit_rules_at` is that.
3. **The lot's own target.** ``Engine._rules_for_position`` passes the rules of ONE lot through
   ``tbot.risk.exits.profit_target_rules``, for a lot the MACD/RSI strategy opened.
   :func:`exit_rules_for_position` is that.

A research replay that falls back to a bare ``ExitRules()`` runs today's live config, not the
config a rule froze: two of its fields (``expiry_close_before_end_min``, ``cycle_seconds``) call
``load_config()`` when they are not passed. This module passes every field explicitly and never
calls ``load_config``. ``tests/test_rules_exit_rules_drift_from_the_live_build.py`` builds the
live object with ``app.build`` and compares it with this copy, so a change to the bot's
construction fails the build here.

Rules for this module:

* It reads only the mapping it is given. A key missing from that mapping is an
  :class:`ExitConfigError` that names the key. There is no silent default.
* A value that the live build would coerce into a different meaning is refused, not coerced:
  ``bool("false")`` is ``True``, ``float(True)`` is ``1.0`` and ``int(2.5)`` is ``2``. The live
  config loader makes its values safe first. A frozen config has no such guarantee.
* It never clamps and never repairs a value.

What does NOT come from the config (the arguments are explicit):

* The release schedule. :func:`exit_rules_at` takes ``schedule``. With ``None`` it uses the same
  list the engine uses, ``tbot.data.events.TSLA_SCHEDULE``. That is a short fixed list in code,
  not a network or database read, but it holds only a few releases. A replay of other dates must
  pass the schedule that applies to those dates.
* The time: the caller's ``now``. It must carry a time zone. The release day is the market's
  (Eastern) date.
* The lot: its opening strategy and the ask on its quote, in :class:`LotFields`. The engine
  learns the strategy from the MACD/RSI log of lots and the ask from the quote it holds.

Fields the live build does not set are left at the ``ExitRules`` dataclass default, in the copy
too. They are listed in :data:`FIELDS_LEFT_AT_DATACLASS_DEFAULT`, and a test fails if that list
and the dataclass disagree.

One difference from the engine, on purpose. ``Engine._rules_at`` catches any error from the
release lookup, logs it and carries on with the plain rules, because a trading cycle never
raises. A replay is not a trading cycle, so :func:`exit_rules_at` lets the error rise: a replay
that ran on the wrong rules should stop, not go on.

Nothing here places an order, writes a setting or opens a file.
"""
from __future__ import annotations

import datetime as dt
import math
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any

from tbot.config import DEFAULTS, PROD, TREND_MODES
from tbot.risk.exits import ExitRules, event_aware_rules, profit_target_rules
from tbot.shadow_learning.compute.macd_rsi import STRATEGY as MACD_RSI
from tbot.shadow_learning.compute.macd_rsi import profile_from_config

__all__ = [
    "EXIT_RULES_ALL_CONFIG_KEYS",
    "EXIT_RULES_CONFIG_KEYS",
    "EXIT_RULES_LAYER3_CONFIG_KEYS",
    "FIELDS_LEFT_AT_DATACLASS_DEFAULT",
    "ExitConfigError",
    "LotFields",
    "exit_rules_at",
    "exit_rules_field_sources",
    "exit_rules_for_position",
    "exit_rules_from_config",
]


class ExitConfigError(ValueError):
    """The config cannot make the exit rules: a key is missing or a value is unreadable."""


# One row per ``ExitRules`` field the live build sets from the config:
# (field, config key, kind). The kinds are read by ``_read`` below. This is the copy of the
# keyword arguments of ``exit_rules = ExitRules(...)`` in ``tbot.app.build``.
_FIELDS: tuple[tuple[str, str, str], ...] = (
    ("expiry_close_before_end_min", "expiry_close_before_end_min", "number"),
    ("cycle_seconds", "cycle_seconds", "number"),
    ("trailing_enabled", "exit_trailing_enabled", "flag"),
    ("quick_profit_enabled", "quick_profit_enabled", "flag"),
    ("quick_profit_dollars", "quick_profit_dollars", "number"),
    ("quick_profit_fraction", "quick_profit_fraction", "number"),
    ("max_hold_hours", "max_hold_hours", "number"),
    ("stop_fraction", "stop_fraction", "number"),
    ("loser_cut_enabled", "loser_cut_enabled", "flag"),
    ("loser_cut_minutes", "loser_cut_minutes", "number"),
    ("loser_cut_reach_dollars", "loser_cut_reach_dollars", "number"),
    ("giveback_enabled", "giveback_enabled", "flag"),
    ("giveback_gate_dollars", "giveback_gate_dollars", "number"),
    ("giveback_fraction", "giveback_fraction", "number"),
    ("trend_mode", "exit_trend_mode", "trend_mode"),
    ("first_concession_ticks", "exit_first_concession_ticks", "whole"),
    ("retry_max_in_cycle", "exit_retry_max_in_cycle", "whole"),
)

# ``macd_rsi_exit_enabled`` is the one field built from two keys: on only while the strategy
# itself is on AND its indicator exit is on (app.py: ``... is True and ... is True``).
_MACD_RSI_EXIT_KEYS: tuple[str, str] = ("macd_rsi_enabled", "macd_rsi_indicator_exit_enabled")

EXIT_RULES_CONFIG_KEYS: tuple[str, ...] = tuple(
    sorted({key for _, key, _ in _FIELDS} | set(_MACD_RSI_EXIT_KEYS)))
"""Every config key layer 1 reads. A mapping that lacks one is refused."""

FIELDS_LEFT_AT_DATACLASS_DEFAULT: tuple[str, ...] = (
    "assumed_daily_decay",
    "close_before_end_min",
    "max_hold_hours_ceiling",
    "min_dte_to_hold",
    "pre_release_extra_flatten_min",
    "target_fraction",
    "theta_budget",
    "trail_hwm_max_gap_s",
    "trail_k",
    "trail_max_quote_age_s",
    "trail_max_spread_fraction",
    "trail_min_hwm_fraction",
    "trail_min_sample",
    "trail_min_spread_multiple",
    "trail_window_min",
    "trend_bar_interval_s",
    "trend_donchian_n",
    "trend_exit_fees_assumed",
    "trend_min_move",
)
"""``ExitRules`` fields the bot does not set from the config. They keep the dataclass default."""

EXIT_RULES_LAYER3_CONFIG_KEYS: tuple[str, ...] = (
    "macd_rsi_enabled", "macd_rsi_take_profit_dollars", "profile")
"""Every config key layer 3 reads (:func:`exit_rules_for_position`). A mapping that lacks one is
refused. The release flatten (layer 2) reads no config key of its own: it reads the rules."""

EXIT_RULES_ALL_CONFIG_KEYS: tuple[str, ...] = tuple(
    sorted(set(EXIT_RULES_CONFIG_KEYS) | set(EXIT_RULES_LAYER3_CONFIG_KEYS)))
"""Every config key the three layers read. A frozen config must hold all of them.
``tests/test_rules_exit_rules_drift_from_the_live_build.py`` runs each layer on a config that
records its reads and fails if the layers read a key that is not listed here."""


def exit_rules_field_sources() -> dict[str, set[str]]:
    """``{ExitRules field: the config keys it is read from}``, for the fields built from config.

    The drift test compares this with the keyword arguments of the bot's own construction."""
    sources = {field: {key} for field, key, _ in _FIELDS}
    sources["macd_rsi_exit_enabled"] = set(_MACD_RSI_EXIT_KEYS)
    return sources


def _require(config: Mapping, keys: tuple[str, ...], where: str) -> None:
    missing = [key for key in keys if key not in config]
    if missing:
        raise ExitConfigError(
            f"{where}: the config has no key {', '.join(repr(k) for k in missing)}. "
            "There is no default: a replay must run on the config it was given.")


def _flag(config: Mapping, key: str) -> bool:
    value = config[key]
    if not isinstance(value, bool):
        raise ExitConfigError(f"{key} must be true or false, got {value!r}")
    return value


def _number(config: Mapping, key: str) -> float:
    value = config[key]
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value):
        raise ExitConfigError(f"{key} must be a finite number, got {value!r}")
    return float(value)


def _whole(config: Mapping, key: str) -> int:
    value = config[key]
    if (isinstance(value, bool) or not isinstance(value, (int, float))
            or not math.isfinite(value) or value != int(value)):
        raise ExitConfigError(f"{key} must be a whole number, got {value!r}")
    return int(value)


def _trend_mode(config: Mapping, key: str) -> str:
    value = config[key]
    if not isinstance(value, str) or value not in TREND_MODES:
        raise ExitConfigError(f"{key} must be one of {list(TREND_MODES)}, got {value!r}")
    return value


_READERS = {"flag": _flag, "number": _number, "whole": _whole, "trend_mode": _trend_mode}


def exit_rules_from_config(config: Mapping[str, Any]) -> ExitRules:
    """The ``ExitRules`` the bot builds from ``config``, reading nothing but ``config``.

    Layer 1. A copy of ``exit_rules = ExitRules(...)`` in ``tbot.app.build``. Every field the
    bot sets is set here from the same key. The two fields a bare ``ExitRules()`` would fill
    from ``load_config()`` are passed explicitly, so ``load_config`` is never called.

    Raises :class:`ExitConfigError` for a missing key (the message names every missing key) or
    a value that is not the type the key holds.
    """
    _require(config, EXIT_RULES_CONFIG_KEYS, "exit_rules_from_config")
    values: dict[str, Any] = {field: _READERS[kind](config, key) for field, key, kind in _FIELDS}
    flags = [_flag(config, key) for key in _MACD_RSI_EXIT_KEYS]
    values["macd_rsi_exit_enabled"] = flags[0] and flags[1]
    return ExitRules(**values)


def exit_rules_at(now: dt.datetime, config: Mapping[str, Any], *,
                  schedule: list | None = None) -> ExitRules:
    """Layer 2: the rules for the session that holds ``now``, with the release flatten.

    The same call as ``Engine._rules_at``: :func:`exit_rules_from_config`, then
    ``tbot.risk.exits.event_aware_rules``. On the one or two days before a deliveries or
    earnings release (and on the release day when it comes after the close), the session-end
    flatten starts ``pre_release_extra_flatten_min`` minutes earlier. On every other day the
    result equals the plain build.

    ``schedule`` is injected. ``None`` means the engine's own list, ``TSLA_SCHEDULE``, which is
    short and fixed in code: a replay of dates it does not cover must pass its own schedule.
    ``now`` must carry a time zone (a naive clock raises ``ValueError``). An error is not
    caught here, unlike the engine, which is on purpose (see the module docstring).
    """
    return event_aware_rules(now, exit_rules_from_config(config), schedule)


@dataclass(frozen=True, slots=True)
class LotFields:
    """What the engine knows about one lot when it asks for the lot's rules.

    ``strategy``: the strategy that opened every lot of the position (``"macd_rsi"`` for the
    MACD/RSI strategy), or ``None`` when it is unknown or mixed. Unknown is not MACD/RSI.
    ``ask``: the ask of the lot's quote now, or ``None`` when there is no quote or no ask.
    """

    strategy: str | None
    ask: float | None


def exit_rules_for_position(rules: ExitRules, lot: LotFields,
                            config: Mapping[str, Any]) -> ExitRules:
    """Layer 3: ``rules`` for ONE lot, as ``Engine._rules_for_position`` gives them.

    Only the MACD/RSI strategy's own lots have a target of their own: the lot is sold at the
    price paid plus ``macd_rsi_take_profit_dollars``, through the existing quick-profit tier
    (``tbot.risk.exits.profit_target_rules``). Everything else is returned unchanged, as the
    very same object:

    * the profile is prod (the target is paper only);
    * the MACD/RSI strategy is off (the bot wires no target hook then);
    * the lot is not the strategy's.

    The target is read the way the app's hook reads it,
    ``tbot.shadow_learning.compute.macd_rsi.profile_from_config``, given only the one key it
    needs. That reader keeps its own rule for a dial outside its range (20 to 40): the shipped
    default, and an error line.
    """
    _require(config, EXIT_RULES_LAYER3_CONFIG_KEYS, "exit_rules_for_position")
    profile = config["profile"]
    if not isinstance(profile, str):
        raise ExitConfigError(f"profile must be text, got {profile!r}")
    if profile == PROD or not _flag(config, "macd_rsi_enabled"):
        return rules
    target = None
    if lot.strategy == MACD_RSI:
        # The reader gets only the key this layer declares. The target depends on nothing else,
        # and the reader's other dials (RSI bands, ADX, the fires cap) are not this layer's. The
        # symbol is on the profile but never touches the target.
        only_the_target = {
            "macd_rsi_take_profit_dollars": config["macd_rsi_take_profit_dollars"]}
        target = profile_from_config(only_the_target, DEFAULTS["symbol"]).take_profit_dollars
    return profit_target_rules(rules, target, lot.ask)
