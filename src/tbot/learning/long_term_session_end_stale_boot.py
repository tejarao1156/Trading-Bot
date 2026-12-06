"""The boot line for the ``long_term`` close sale off the last known bid (LONG-TERM-SESSION-END-STALE, 24 Nov 2026).

Every switch in this project says, at every boot, what it is set to and where the value came from (a default, a settings row, or
the environment), and says so when a prod profile overruled what was asked. This module does that for
``long_term_session_end_stale_ok``, and it says what no other line says: that this rung strikes a LIMIT from a print that is NOT
fresh (the one exception to "``long_term`` sells only off a fresh printed bid"), when it starts (the calendar's close less
:data:`tbot.paper_trading.risk.long_term_exits.STALE_SALE_LEAD_MIN` minutes, never a typed clock time), what bounds the price, and
what it does not cover.

The report is a function of its arguments and the log. It reads no file and writes nothing.

WRITER / CYCLE: none; it writes one log line. READER / VISIBLE: the operator, in the boot log, once per start. CALLER: ``app.build``
calls it beside ``report_long_term_profit_floor`` (``tests/test_long_term_session_end_stale_config.py`` fails the build if it does
not).
"""
from __future__ import annotations

import logging
from collections.abc import Mapping
from typing import Any

from tbot.config import LONG_TERM_SESSION_END_STALE_PINNED
from tbot.paper_trading.risk.long_term_exits import STALE_SALE_LEAD_MIN
from tbot.storage.config_sync import value_sources

log = logging.getLogger(__name__)

__all__ = ["report_long_term_session_end_stale"]

KEY = next(iter(LONG_TERM_SESSION_END_STALE_PINNED))
"""``long_term_session_end_stale_ok``, read from its pin so this file does not spell the key a second time."""

SAME_DAY_KEY = "long_term_same_day_only"


def _source(config: Mapping[str, Any], built_in: Mapping[str, Any], rows: Mapping[str, Any],
            env: Mapping[str, str] | None) -> str:
    """Where the switch came from, and what the profile did to it if it changed it."""
    source = str(value_sources((KEY,), built_in, rows, env=env)[KEY])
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


def report_long_term_session_end_stale(config: Mapping[str, Any], built_in: Mapping[str, Any],
                                       rows: Mapping[str, Any], env: Mapping[str, str] | None) -> list[str]:
    """Log, at INFO, one line: the close sale's switch, its source and what the rung does and does not do.

    Arguments are those of ``report_long_term_profit_floor``. Returns the lines it logged. Never raises: this runs in ``build``, and a
    broken report must not stop the bot (it logs the failure and returns an empty list)."""
    try:
        source = _source(config, built_in, rows, env)
        values = f"Values and sources: {KEY}={config.get(KEY)!r} [{source}]"
        lead = f"{STALE_SALE_LEAD_MIN:g}"
        if config.get(KEY) is True and config.get(SAME_DAY_KEY) is not True:
            line = (
                f"long_term close sale on an old print: ON, but the same-day sale is OFF ({SAME_DAY_KEY} is "
                f"{config.get(SAME_DAY_KEY)!r}), so no lot is ever due and this rung never runs. {values}")
        elif config.get(KEY) is True:
            line = (
                f"long_term close sale on an old print: ON. A long_term lot that is due for the same-day sale and has had no fresh "
                f"printed bid is, in the last {lead} minutes before the close (the exchange calendar's own close: 15:50 on a full "
                f"day, 12:50 on a 13:00 close), offered for sale off the LAST KNOWN printed bid of today's session, instead of "
                f"being carried overnight. This is the one exception to selling only off a fresh printed bid: a limit is struck "
                f"from an OLD print (never a print from before today's open, never one of unknown age), six ticks under the lower "
                f"of the print and the corrected bid, and the venue fills at its own bid. A fresh bid is always sold by the normal "
                f"rule first, and the target and the stop keep their labels. Every offer is lower than the last one that was "
                f"declined. A sale can still miss: nothing can be sold after 16:00. It also covers a lot that the event flatten or the max "
                f"hold would hold for want of a fresh printed bid (such a lot is due for the same-day sale too). "
                f"Paper only: a prod profile keeps it off. To stop it, set {KEY} to false and restart. {values}")
        else:
            line = (
                f"long_term close sale on an old print: OFF. A long_term lot that is due for the same-day sale and has no fresh "
                f"printed bid is held and asked again every cycle, as before. A prod profile keeps it off. To run it (paper "
                f"only), set {KEY} to true and restart. {values}")
        log.info("%s", line)
        return [line]
    except Exception:
        log.exception("could not report the long_term close sale; trading is unaffected")
        return []
