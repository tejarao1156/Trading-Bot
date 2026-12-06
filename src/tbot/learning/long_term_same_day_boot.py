"""The boot line for ``long_term_same_day_only`` (LONG-TERM-SAME-DAY, 18 Nov 2026; plan
``docs/PLAN-2026-11-18-EVENING-BUILD.md`` section 6.4).

Every switch in this project says, at every boot, what it is set to and where the value came from
(a default, a settings row, or the environment), and says so when a prod profile overruled what was
asked. This module does that for the one switch that makes ``long_term`` sell every lot the day it
is bought. The line says what the rule does today in the bot's own numbers (the flatten window, the
entry margin, the two backstops), so an operator reading the boot log does not have to open the
code to learn that a lot bought this afternoon is sold this afternoon.

The report is a function of its arguments and the log. It reads no file and writes nothing.

WRITER / CYCLE: none; it writes a log line. READER / VISIBLE: the operator, in the boot log, once
per start. CALLER: ``app.build`` calls it beside ``_report_manual_close``
(``tests/test_long_term_same_day_config.py`` fails the build if it does not).
"""
from __future__ import annotations

import datetime as dt
import logging
from collections.abc import Mapping
from typing import Any

from tbot.config import LONG_TERM_SAME_DAY_PINNED
from tbot.paper_trading.compute.long_term import event_flatten_skips_same_day_lots_from_config
from tbot.paper_trading.risk.long_term_exits import LONG_TERM_LAST_ENTRY_BUFFER_MIN
from tbot.risk.exits import ExitRules
from tbot.storage.config_sync import value_sources

log = logging.getLogger(__name__)

__all__ = ["report_long_term_same_day"]

KEY = next(iter(LONG_TERM_SAME_DAY_PINNED))
"""``long_term_same_day_only``, read from the pin so this file does not spell the key a second
time."""


def _source(config: Mapping[str, Any], built_in: Mapping[str, Any], rows: Mapping[str, Any],
            env: Mapping[str, str] | None, source: str) -> str:
    """Where the value came from, and what the profile did to it if it changed it."""
    source = str(source)
    asked = built_in.get(KEY)
    if source.startswith("settings row"):
        asked = rows[KEY]
    elif source == "environment":
        raw = (env or {}).get(f"TBOT_{KEY.upper()}")
        asked = str(raw).strip().lower() in ("1", "true", "yes", "on")
    if KEY in config and asked is not None and config[KEY] != asked:
        return (f"{source}, asked {asked!r}, pinned to {config[KEY]!r} "
                f"by the {config.get('profile', '?')} profile")
    return source


def _clock(minutes_before_close: float) -> str:
    """``HH:MM`` of a full 16:00 day's flatten ``minutes_before_close`` before the bell. Text for
    the operator only: the rule itself reads the exchange calendar (a half day closes at 13:00)."""
    return (dt.datetime(2000, 1, 1, 16, 0) - dt.timedelta(minutes=minutes_before_close)
            ).strftime("%H:%M")


def report_long_term_same_day(config: Mapping[str, Any], built_in: Mapping[str, Any],
                              rows: Mapping[str, Any],
                              env: Mapping[str, str] | None) -> list[str]:
    """Log, at INFO, one line: the switch's value, its source and what the rule does.

    ``config`` is the configuration the bot runs with (after the settings table and the profile);
    ``built_in`` is the configuration before the table; ``rows`` is the settings table as read;
    ``env`` is the environment the bot booted with. Returns the lines it logged, so a test can read
    them. Never raises: this runs in ``build``, and a broken report must not stop the bot (it logs
    the failure and returns an empty list).
    """
    try:
        source = _source(config, built_in, rows, env,
                         value_sources((KEY,), built_in, rows, env=env)[KEY])
        values = f"Values and sources: {KEY}={config.get(KEY)!r} [{source}]"
        if config.get(KEY) is True:
            rules = ExitRules()
            window = rules.close_before_end_min
            if event_flatten_skips_same_day_lots_from_config(config):
                skip = ("A lot opened today is sold by this rule and is not event-flattened (the "
                        "R17 same-day allowance is on); a lot from an earlier day still is.")
            else:
                skip = ("The event flatten sells any lot inside the lead, a lot opened today "
                        "included (the R17 same-day allowance is off).")
            line = (
                f"long_term: same-day sale ON. A lot is sold inside the session-end flatten "
                f"window: {window:g} minutes before the close ({_clock(window)} ET on a full day), "
                f"{window + rules.pre_release_extra_flatten_min:g} minutes before it on the two "
                f"days before a release and on the day of an after-the-close release, and a half "
                f"day by the exchange calendar's own close. A "
                f"lot that opened on an earlier day is sold at the first fresh printed bid; with "
                f"no fresh printed bid it is held and asked again every cycle, except in the last 10 minutes before the close while "
                f"long_term_session_end_stale_ok is on (then it is offered for sale off the last known bid of the day). No new long_term "
                f"entry opens in the last {LONG_TERM_LAST_ENTRY_BUFFER_MIN} minutes before that "
                f"window. The {config.get('long_term_max_hold_days')}-day max hold and the "
                f"{config.get('long_term_event_flatten_lead_days')}-day event flatten stay as "
                f"backstops. {skip} A prod profile keeps this on. To carry a lot overnight (paper "
                f"only), set {KEY} to false and restart. {values}")
        else:
            line = (
                f"long_term: overnight carry ON (same-day sale OFF). A lot is held to its target, "
                f"its stop, the {config.get('long_term_max_hold_days')}-day max hold or the "
                f"{config.get('long_term_event_flatten_lead_days')}-day event flatten, "
                f"as before 18 Nov 2026. A prod profile keeps the same-day sale on. To sell "
                f"every lot the day it is bought, set {KEY} to true and restart. {values}")
        log.info("%s", line)
        return [line]
    except Exception:
        log.exception("could not report the long_term same-day switch; trading is unaffected")
        return []
