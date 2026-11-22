"""The boot lines for the wave-3 ``long_term`` entry switches (LONG-TERM-ONE-SIDE, plan row 18, and
LONG-TERM-GATE-FIRST-SHADOW, plan row 17; wave 3 of the 20-21 Nov 2026 build).

Every switch in this project says, at every boot, what it is set to and where the value came from
(a default, a settings row, or the environment), and says so when a prod profile overruled what was
asked. This module does that for two switches:

* ``long_term_one_side_only``: R22, no opposite-side ``long_term`` lot while one is held.
* ``long_term_gate_first_shadow_enabled``: the record of what a gate-first picker would have picked.
  It records only; the live picker is unchanged.

(The wave-3 row 16 switch, the entry read, joins this file when it is built, as the map says.)

Each report is a function of its arguments and the log. It reads no file and writes nothing.

WRITER / CYCLE: none; each writes one log line. READER / VISIBLE: the operator, in the boot log, once
per start. CALLER: ``app.build`` calls both beside ``report_long_term_same_day``
(``tests/test_long_term_one_side_config.py`` fails the build if it does not).
"""
from __future__ import annotations

import logging
from collections.abc import Mapping
from typing import Any

from tbot.config import LONG_TERM_GATE_FIRST_PINNED, LONG_TERM_ONE_SIDE_PINNED
from tbot.storage.config_sync import value_sources

log = logging.getLogger(__name__)

__all__ = ["report_long_term_gate_first", "report_long_term_one_side"]

ONE_SIDE_KEY = next(iter(LONG_TERM_ONE_SIDE_PINNED))
"""``long_term_one_side_only``, read from the pin so this file does not spell the key a second time."""

GATE_FIRST_KEY = next(iter(LONG_TERM_GATE_FIRST_PINNED))
"""``long_term_gate_first_shadow_enabled``, read from its pin for the same reason."""


def _source(key: str, config: Mapping[str, Any], built_in: Mapping[str, Any],
            rows: Mapping[str, Any], env: Mapping[str, str] | None) -> str:
    """Where the value came from, and what the profile did to it if it changed it."""
    source = str(value_sources((key,), built_in, rows, env=env)[key])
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


def report_long_term_one_side(config: Mapping[str, Any], built_in: Mapping[str, Any],
                              rows: Mapping[str, Any],
                              env: Mapping[str, str] | None) -> list[str]:
    """Log, at INFO, one line: R22's switch, its value, its source and what the rule does.

    Arguments are those of ``report_long_term_same_day``. Returns the lines it logged. Never raises:
    this runs in ``build``, and a broken report must not stop the bot (it logs the failure and
    returns an empty list)."""
    try:
        source = _source(ONE_SIDE_KEY, config, built_in, rows, env)
        values = f"Values and sources: {ONE_SIDE_KEY}={config.get(ONE_SIDE_KEY)!r} [{source}]"
        if config.get(ONE_SIDE_KEY) is True:
            line = (
                "long_term: one side ON. R22 refuses a new long_term buy while an open long_term lot is "
                "on the other side: a call is not bought beside a put, and a put is not bought beside a "
                "call. A lot on the same side is still allowed. A lot whose side cannot be read blocks "
                "every long_term buy. It only refuses, so a prod profile keeps it on. Another "
                "strategy's lot is not counted. A lot sold earlier in the same cycle no longer blocks. "
                f"To let long_term hold both sides (paper only), set {ONE_SIDE_KEY} to false and "
                f"restart. {values}")
        else:
            line = (
                "long_term: one side OFF. R22 does not refuse a long_term buy beside an open long_term lot "
                "on the other side: both sides can be held at once. A prod profile keeps the rule on. "
                f"To refuse the opposite side again, set {ONE_SIDE_KEY} to true and restart. {values}")
        log.info("%s", line)
        return [line]
    except Exception:
        log.exception("could not report the long_term one-side switch; trading is unaffected")
        return []


def report_long_term_gate_first(config: Mapping[str, Any], built_in: Mapping[str, Any],
                                rows: Mapping[str, Any],
                                env: Mapping[str, str] | None) -> list[str]:
    """Log, at INFO, one line: the gate-first record's switch, its value, its source and what it does.

    Arguments are those of ``report_long_term_same_day``. Never raises."""
    try:
        source = _source(GATE_FIRST_KEY, config, built_in, rows, env)
        values = f"Values and sources: {GATE_FIRST_KEY}={config.get(GATE_FIRST_KEY)!r} [{source}]"
        if config.get(GATE_FIRST_KEY) is True:
            line = (
                "long_term: gate-first record ON. Each cycle with a priced long_term pick, the bot "
                "writes one record. When a risk rule refused the live pick, the record holds the first "
                "contract that passes every risk rule, in the picker's own rank order, up to 40 "
                "contracts (or says why the walk stopped). When the live pick was allowed, the record "
                "says so and walks nothing. It records only: it places no order, changes no "
                "pick and feeds no learner, and the live picker is unchanged. The row says what the "
                "rules would allow, not what is good. Paper only: a prod profile keeps it off. "
                f"To stop the record, set {GATE_FIRST_KEY} to false and restart. {values}")
        else:
            line = (
                "long_term: gate-first record OFF. The bot does not record what a gate-first picker would "
                "have picked. The live picker is unchanged either way. A prod profile keeps it off. "
                f"To record it (paper only), set {GATE_FIRST_KEY} to true and restart. {values}")
        log.info("%s", line)
        return [line]
    except Exception:
        log.exception("could not report the long_term gate-first record; trading is unaffected")
        return []
