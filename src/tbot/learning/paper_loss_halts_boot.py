"""The boot lines for the two paper-loss switches (PAPER-LOSS-HALTS-OFF, 18 Nov 2026; plan
``docs/PLAN-2026-11-18-EVENING-BUILD.md`` section 6.5).

Every switch in this project says, at every boot, what it is set to and where the value came from
(a default, a settings row, or the environment), and says so when a prod profile overruled what was
asked. This module does that for:

* ``paper_loss_halts_enabled`` -- the kill switch, the cumulative drawdown halt and the
  consecutive-losing-days halt. OFF on paper by default; pinned ON on prod
  (``tbot.config.PAPER_LOSS_HALTS_PINNED``).
* ``paper_friction_budget_enabled`` -- R7, the day's bid-ask budget, for real-tier ``long_term``
  buys. OFF on paper by default; pinned ON on prod
  (``tbot.config.PAPER_FRICTION_BUDGET_PINNED``).

Each line names the rules it covers and says "off on paper" or "on", because a bot that opens a
position after a day's loss that used to stop it, and says nothing about why, looks exactly like a
bug. Whether a switch is OFF is read by :func:`tbot.config.paper_loss_halts_off` /
:func:`tbot.config.paper_r7_off`, the same fail-closed readers the engine and the API use, so this
line can never say OFF while the engine runs ON.

The report is a function of its arguments and the log. It reads no file and writes nothing.

WRITER / CYCLE: none; it writes a log line. READER / VISIBLE: the operator, in the boot log, once
per start. CALLER: ``app.build`` calls it beside ``report_long_term_same_day``
(``tests/test_paper_loss_halts_off.py`` fails the build if it does not).
"""
from __future__ import annotations

import logging
from collections.abc import Mapping
from typing import Any

from tbot.config import paper_loss_halts_off, paper_r7_off
from tbot.storage.config_sync import value_sources

log = logging.getLogger(__name__)

__all__ = ["report_paper_loss_switches"]

HALTS_KEY = "paper_loss_halts_enabled"
R7_KEY = "paper_friction_budget_enabled"
"""The two switches. Spelt here, as string constants, because this report READS them off the
configuration (``config.get(key)``) and ``tests/test_config.py`` counts a DEFAULTS key as read only
when some module other than ``config.py`` names it; ``test_the_boot_module_names_the_keys_the_pins_hold``
holds them equal to the keys of the two pins."""


def _source(key: str, config: Mapping[str, Any], built_in: Mapping[str, Any],
            rows: Mapping[str, Any], env: Mapping[str, str] | None, source: str) -> str:
    """Where ``key``'s value came from, and what the profile did to it if it changed it."""
    source = str(source)
    asked = built_in.get(key)
    if source.startswith("settings row"):
        asked = rows[key]
    elif source == "environment":
        raw = (env or {}).get(f"TBOT_{key.upper()}")
        asked = str(raw).strip().lower() in ("1", "true", "yes", "on")
    if key in config and asked is not None and config[key] != asked:
        return (f"{source}, asked {asked!r}, pinned to {config[key]!r} "
                f"by the {config.get('profile', '?')} profile")
    return source


def report_paper_loss_switches(config: Mapping[str, Any], built_in: Mapping[str, Any],
                               rows: Mapping[str, Any],
                               env: Mapping[str, str] | None) -> list[str]:
    """Log, at INFO, one line per switch: its value, its source, the rules it covers, and whether
    they are off on paper or on.

    ``config`` is the configuration the bot runs with (after the settings table and the profile);
    ``built_in`` is the configuration before the table; ``rows`` is the settings table as read;
    ``env`` is the environment the bot booted with. Returns the lines it logged, so a test can read
    them. Never raises: this runs in ``build``, and a broken report must not stop the bot (it logs
    the failure and returns an empty list).
    """
    try:
        keys = (HALTS_KEY, R7_KEY)
        sources = value_sources(keys, built_in, rows, env=env)
        shown = {key: _source(key, config, built_in, rows, env, sources[key]) for key in keys}
        values = {key: f"Values and sources: {key}={config.get(key)!r} [{shown[key]}]"
                  for key in keys}
        kill = config.get("kill_switch_daily_loss_fraction")
        halt = config.get("drawdown_halt_fraction")
        days = config.get("consecutive_loss_days")
        day_fraction = config.get("consecutive_loss_day_fraction")
        rules = (f"the daily kill switch (a day's realised loss of {kill!r} of float equity), the "
                 f"cumulative drawdown halt (float equity at or below {halt!r} of the float) and "
                 f"the consecutive-losing-days halt ({days!r} days, each over {day_fraction!r} of "
                 f"the float)")
        if paper_loss_halts_off(config):
            halts = (f"paper_loss_halts OFF on paper: {rules} compute their readings (in this log, "
                     f"/api/drawdown and the page) and halt nothing: no refusal row, no latch is "
                     f"armed or written, and a latch file already armed is ignored. Exits, R20, "
                     f"R21, R14, R16, the capability ladder and the flatten window still apply. A "
                     f"prod profile keeps all three on. To bring them back, set {HALTS_KEY} to "
                     f"true and restart. {values[HALTS_KEY]}")
        else:
            halts = (f"paper_loss_halts ON: {rules} stop new positions as they always have. "
                     f"A prod profile keeps them on. To turn them off on paper, set {HALTS_KEY} "
                     f"to false and restart. {values[HALTS_KEY]}")
        if paper_r7_off(config):
            budget = (f"paper_friction_budget OFF on paper: R7, the day's bid-ask budget "
                      f"({config.get('daily_friction_budget_fraction')!r} of capital), is not "
                      f"enforced for a real-tier long_term BUY. A promoted opening_drive or "
                      f"macd_rsi, the news path, a shadow-tier candidate, the Strategy Lab and the "
                      f"older exit replay keep R7. The nightly rule loop's replay follows the "
                      f"rule's own frozen config, and only for a long_term rule; the live engine "
                      f"follows the live config. A prod profile keeps it on. To bring it back for "
                      f"long_term, set {R7_KEY} to true and restart. {values[R7_KEY]}")
        else:
            budget = (f"paper_friction_budget ON: R7, the day's bid-ask budget "
                      f"({config.get('daily_friction_budget_fraction')!r} of capital), is enforced "
                      f"for every strategy. A prod profile keeps it on. To turn it off for "
                      f"long_term on paper, set {R7_KEY} to false and restart. {values[R7_KEY]}")
        lines = [halts, budget]
        for line in lines:
            log.info("%s", line)
        return lines
    except Exception:
        log.exception("could not report the paper loss switches; trading is unaffected")
        return []
