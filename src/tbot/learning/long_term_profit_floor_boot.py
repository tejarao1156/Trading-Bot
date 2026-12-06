"""The boot line for the ``long_term`` profit floor (LONG-TERM-PROFIT-FLOOR, 24 Nov 2026).

Every switch in this project says, at every boot, what it is set to and where the value came from (a default, a settings row,
or the environment), and says so when a prod profile overruled what was asked. This module does that for
``long_term_profit_floor_enabled`` and its two numbers, and it says three things no other line says: the numbers in force,
that the target, the stop and the same-day sale are unchanged, the pause after a floor sale (fix round: ``long_term_profit_floor_pause_min``)
and the contract's own re-buy hold, and that **a restart forgets which lots were armed** (the
engine's memory is not re-derived: a lot is armed again by the next fresh printed bid at the arm level).

The report is a function of its arguments and the log. It reads no file and writes nothing.

WRITER / CYCLE: none; it writes one log line. READER / VISIBLE: the operator, in the boot log, once per start. CALLER:
``app.build`` calls it beside ``report_long_term_gate_first`` (``tests/test_long_term_profit_floor_config.py`` fails the build
if it does not).
"""
from __future__ import annotations

import logging
from collections.abc import Mapping
from typing import Any

from tbot.config import LONG_TERM_PROFIT_FLOOR_PINNED
from tbot.paper_trading.compute.long_term import profit_floor_from_config
from tbot.paper_trading.risk.long_term_exits import profit_floor_pause_min
from tbot.storage.config_sync import value_sources

log = logging.getLogger(__name__)

__all__ = ["report_long_term_profit_floor"]

FLOOR_KEY = next(iter(LONG_TERM_PROFIT_FLOOR_PINNED))
"""``long_term_profit_floor_enabled``, read from its pin so this file does not spell the key a second time."""

ARM_KEY = "long_term_profit_floor_arm"
LEVEL_KEY = "long_term_profit_floor_level"
PAUSE_KEY = "long_term_profit_floor_pause_min"
REBUY_KEY = "reentry_after_profit_cooloff_minutes"


def _switch_source(config: Mapping[str, Any], built_in: Mapping[str, Any], rows: Mapping[str, Any],
                   env: Mapping[str, str] | None) -> str:
    """Where the switch came from, and what the profile did to it if it changed it."""
    source = str(value_sources((FLOOR_KEY,), built_in, rows, env=env)[FLOOR_KEY])
    asked = built_in.get(FLOOR_KEY)
    if source.startswith("settings row"):
        asked = rows[FLOOR_KEY]
    elif source == "environment":
        raw = (env or {}).get(f"TBOT_{FLOOR_KEY.upper()}")
        asked = str(raw).strip().lower() in ("1", "true", "yes", "on")
    if FLOOR_KEY in config and asked is not None and config[FLOOR_KEY] != asked:
        return (f"{source}, asked {asked!r}, pinned to {config[FLOOR_KEY]!r} "
                f"by the {config.get('profile', '?')} profile")
    return source


def _number_source(key: str, built_in: Mapping[str, Any], rows: Mapping[str, Any],
                   env: Mapping[str, str] | None) -> str:
    return str(value_sources((key,), built_in, rows, env=env)[key])


def report_long_term_profit_floor(config: Mapping[str, Any], built_in: Mapping[str, Any],
                                  rows: Mapping[str, Any], env: Mapping[str, str] | None) -> list[str]:
    """Log, at INFO, one line: the profit floor's switch, its numbers, their sources and what the floor does.

    Arguments are those of ``report_long_term_same_day``. Returns the lines it logged. Never raises: this runs in ``build``,
    and a broken report must not stop the bot (it logs the failure and returns an empty list)."""
    try:
        enabled, arm, level = profit_floor_from_config(config)
        source = _switch_source(config, built_in, rows, env)
        values = (f"Values and sources: {FLOOR_KEY}={config.get(FLOOR_KEY)!r} [{source}], "
                  f"{ARM_KEY}={config.get(ARM_KEY)!r} [{_number_source(ARM_KEY, built_in, rows, env)}], "
                  f"{LEVEL_KEY}={config.get(LEVEL_KEY)!r} [{_number_source(LEVEL_KEY, built_in, rows, env)}], "
                  f"{PAUSE_KEY}={config.get(PAUSE_KEY)!r} [{_number_source(PAUSE_KEY, built_in, rows, env)}]")
        pause = profit_floor_pause_min(config)
        rebuy = config.get(REBUY_KEY, 15.0)
        rebuy_text = (f"The contract it sold is not bought back for {float(rebuy):.0f} trading minutes ({REBUY_KEY}), "
                      f"whatever the result. ")
        pause_text = (f"After a floor sale, no new long_term entry (any contract, any side) for {pause:.0f} trading minutes "
                      f"({PAUSE_KEY}; 0 turns it off). " if pause > 0.0 else
                      f"There is no pause after a floor sale ({PAUSE_KEY} is 0): a new long_term entry in another contract is "
                      f"allowed in the cycle of a floor sale. To pause new entries, set {PAUSE_KEY} above 0 and restart. ")
        if enabled and config.get(FLOOR_KEY) is True:
            line = (
                f"long_term profit floor: ON. A long_term lot is armed once a fresh printed bid has been at or above "
                f"{arm:+.0%} of the price paid. An armed lot is sold at the first later fresh printed bid at or below "
                f"{level:+.0%} of the price paid"
                f"{' (break-even)' if level == 0.0 else ''}. It is not a give-back from the peak, it is not a must-fill "
                f"offer and it is not a profit sale. It only turns a hold into a sale: the target, stop and same-day sale "
                f"are unchanged and keep their own labels. {pause_text}{rebuy_text}The engine arms a lot only off a fresh printed bid. A restart "
                f"forgets which lots were armed and does not work it out again: a lot is armed again by the next fresh "
                f"printed bid at the arm level. Paper only: a prod profile keeps it off. To stop it, set {FLOOR_KEY} to "
                f"false and restart. {values}")
        elif config.get(FLOOR_KEY) is True:
            line = (
                f"long_term profit floor: OFF (not usable). The switch is on, but the level is not below the arm, or the "
                f"arm or the level is not a number in its range, so the floor does not run. The ranges are {ARM_KEY} "
                f"0.03 to 0.30 and {LEVEL_KEY} 0.0 to 0.10. Fix the row and restart. {values}")
        else:
            line = (
                f"long_term profit floor: OFF. A lot that was up and fell back to its floor level ({LEVEL_KEY}, a share of its "
                f"price paid) is not sold by this rule: the target, stop and same-day sale decide it as before. A prod profile keeps it off. To run it (paper "
                f"only), set {FLOOR_KEY} to true and restart. {values}")
        log.info("%s", line)
        return [line]
    except Exception:
        log.exception("could not report the long_term profit floor; trading is unaffected")
        return []
