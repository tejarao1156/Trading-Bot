"""The learning loop's two boot lines (LEARNING-LOOP, 17 Nov 2026; CLAUDE.md section 5,
LEARNING-LOOP entry; section 7, the dashboard's write controls).

Every switch in this project says, at every boot, what it is set to and where the value came
from (a default, a settings row, or the environment), and says so when a prod profile overruled
what was asked. This module does that for the two new switches:

* ``rule_loop_enabled`` -- the nightly learning loop (``scripts/rule_loop.py nightly``). ON on
  paper, pinned OFF on prod (``tbot.config.RULE_LOOP_PINNED``).
* ``rule_promotion_gate_enabled`` -- the Apply gate. ON for every profile; paper may lift it;
  prod is held ON (``tbot.config.RULE_PROMOTION_GATE_PINNED``).

The report is a function of its arguments and the log. It reads no file and writes nothing. The
key names come from ``tbot.config.RULE_LOOP_SWITCHES``; this file does not spell them a second
time.

WRITER / CYCLE: none; it writes a log line. READER / VISIBLE: the operator, in the boot log, once
per start. CALLER: ``app.build`` calls it beside ``_report_shadow_auto_promotion``. ``app.py`` is
another build group's file in wave 3 (CONTRACT-wave3 section 4), so that one call is added by the
integrator when the groups merge; the line in ``scripts/dead_symbols_baseline.txt`` names it.
"""
from __future__ import annotations

import logging
from collections.abc import Mapping
from typing import Any

from tbot.config import RULE_LOOP_SWITCHES
from tbot.storage.config_sync import value_sources

log = logging.getLogger(__name__)

__all__ = ["report_rule_loop_switches"]

_LOOP_KEY, _GATE_KEY = RULE_LOOP_SWITCHES

_LOOP_ON = ("ON. The nightly learning loop (`scripts/rule_loop.py nightly`, started by its own "
            "LaunchAgent after the close) replays the registered rules and controls on the "
            "day's recorded data. It writes only its own files under the data directory; it "
            "places no order and writes no setting. A prod profile keeps this off. To stop it, set "
            f"{_LOOP_KEY} to false and restart")
_LOOP_OFF = ("OFF. The nightly learning loop does nothing. A prod profile keeps this off. To "
             f"start it, set {_LOOP_KEY} to true and restart")
_GATE_ON = ("ON. Apply of a long_term proposal on the dashboard is refused unless the rule "
            "loop's database holds an approved promotion for that exact key and value. With "
            "today's code none can match: Apply takes only long_term_stop_fraction, "
            "long_term_take_profit_fraction and long_term_target_dte, and a rule's paper_setting "
            "may hold only long_term_min_dte, long_term_max_dte or long_term_max_fires_per_day, "
            "so Apply refuses every long_term proposal until one of those lists changes by a "
            "reviewed code change. Dismiss is never gated. To lift the gate (paper only), set "
            f"{_GATE_KEY} to false and restart")
_GATE_OFF = ("OFF. Apply of a long_term proposal is NOT checked against the rule loop: a human "
             "click alone writes the setting, as before 17 Nov 2026. A prod profile keeps the "
             f"gate on. To restore it, set {_GATE_KEY} to true and restart")


def _source(key: str, config: Mapping[str, Any], built_in: Mapping[str, Any],
            rows: Mapping[str, Any], env: Mapping[str, str] | None,
            sources: Mapping[str, str]) -> str:
    """Where ``key``'s value came from, and what the profile did to it if it changed it."""
    source = str(sources[key])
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


def report_rule_loop_switches(config: Mapping[str, Any], built_in: Mapping[str, Any],
                              rows: Mapping[str, Any],
                              env: Mapping[str, str] | None) -> list[str]:
    """Log, at INFO, one line per switch: its value, its source, and what it does.

    ``config`` is the configuration the bot runs with (after the settings table and the profile);
    ``built_in`` is the configuration before the table; ``rows`` is the settings table as read;
    ``env`` is the environment the bot booted with. Returns the lines it logged, so a test can
    read them. Never raises: this runs in ``build``, and a broken report must not stop the bot
    (it logs the failure and returns an empty list).
    """
    try:
        sources = value_sources(RULE_LOOP_SWITCHES, built_in, rows, env=env)
        sourced = {key: _source(key, config, built_in, rows, env, sources)
                   for key in RULE_LOOP_SWITCHES}
        lines = []
        for key, name, on_text, off_text in (
                (_LOOP_KEY, "rule_loop", _LOOP_ON, _LOOP_OFF),
                (_GATE_KEY, "rule_promotion_gate", _GATE_ON, _GATE_OFF)):
            text = on_text if config.get(key) is True else off_text
            lines.append(f"{name} {text}. Values and sources: {key}={config.get(key)!r} "
                         f"[{sourced[key]}]")
        for line in lines:
            log.info("%s", line)
        return lines
    except Exception:
        log.exception("could not report the learning-loop switches; trading is unaffected")
        return []
