"""The boot lines for the wave-3 ``long_term`` entry switches (LONG-TERM-ONE-SIDE, plan row 18, and
LONG-TERM-GATE-FIRST-SHADOW, plan row 17; wave 3 of the 20-21 Nov 2026 build).

Every switch in this project says, at every boot, what it is set to and where the value came from
(a default, a settings row, or the environment), and says so when a prod profile overruled what was
asked. This module does that for three switches:

* ``long_term_one_side_only``: R22, no opposite-side ``long_term`` lot while one is held.
* ``long_term_gate_first_shadow_enabled``: the record of what a gate-first picker would have picked.
  It records only; the live picker is unchanged.

* ``long_term_entry_read_mode``: the price a ``long_term`` entry is struck at (LONG-TERM-ENTRY-READ, plan
  row 16): the chain row (``off``), a fresh read recorded only (``shadow``), a fresh read decided on
  (``read``), and the same with one re-send after a confirmed cancel with no fill (``read_resend``).

Each report is a function of its arguments and the log. It reads no file and writes nothing.

WRITER / CYCLE: none; each writes one log line. READER / VISIBLE: the operator, in the boot log, once
per start. CALLER: ``app.build`` calls both beside ``report_long_term_same_day``
(``tests/test_long_term_one_side_config.py`` and ``tests/test_long_term_entry_read_config.py`` fail the build
if it does not).
"""
from __future__ import annotations

import logging
from collections.abc import Mapping
from typing import Any

from tbot.config import (
    LONG_TERM_ENTRY_READ_MODES,
    LONG_TERM_ENTRY_READ_PINNED,
    LONG_TERM_GATE_FIRST_PINNED,
    LONG_TERM_ONE_SIDE_PINNED,
)
from tbot.paper_trading.risk.long_term_exits import max_stops_per_day, pause_after_stop_min
from tbot.storage.config_sync import value_sources

log = logging.getLogger(__name__)

__all__ = ["report_long_term_entry_read", "report_long_term_gate_first", "report_long_term_one_side",
           "report_long_term_stop_hold"]

ONE_SIDE_KEY = next(iter(LONG_TERM_ONE_SIDE_PINNED))
"""``long_term_one_side_only``, read from the pin so this file does not spell the key a second time."""

ENTRY_READ_KEY = next(iter(LONG_TERM_ENTRY_READ_PINNED))
"""``long_term_entry_read_mode``, read from its pin for the same reason."""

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


def _mode_source(key: str, config: Mapping[str, Any], built_in: Mapping[str, Any],
                 rows: Mapping[str, Any], env: Mapping[str, str] | None) -> str:
    """Where a STRING mode came from, and what the profile did to it if it changed it. (``_source`` reads a
    boolean from the environment; a mode is a word.)"""
    source = str(value_sources((key,), built_in, rows, env=env)[key])
    asked = built_in.get(key)
    if source.startswith("settings row"):
        asked = rows[key]
    elif source == "environment":
        asked = str((env or {}).get(f"TBOT_{key.upper()}")).strip().lower()
    if key in config and asked is not None and config[key] != asked:
        return (f"{source}, asked {asked!r}, pinned to {config[key]!r} "
                f"by the {config.get('profile', '?')} profile")
    return source


def report_long_term_entry_read(config: Mapping[str, Any], built_in: Mapping[str, Any],
                                rows: Mapping[str, Any], env: Mapping[str, str] | None,
                                reader_built: bool | None = None, read_only: bool = False) -> list[str]:
    """Log, at INFO, one line: the entry read's mode, its source, what it does and how to put it back
    (LONG-TERM-ENTRY-READ, wave 3, plan row 16). At ERROR when a mode that needs the reader runs without one.

    The first four arguments are those of ``report_long_term_same_day``. ``reader_built`` says whether the
    process holds the in-cycle reader the read needs (``None``: not said). ``read_only`` says this is a reporting
    process (``--status``, ``--lab``): it builds no reader on purpose, so the missing reader is said at INFO and
    is not an error (review S4 of 22 Nov 2026). Returns the lines it logged. Never raises: this runs in ``build``."""
    try:
        mode = config.get(ENTRY_READ_KEY)
        source = _mode_source(ENTRY_READ_KEY, config, built_in, rows, env)
        values = f"Values and sources: {ENTRY_READ_KEY}={mode!r} [{source}]"
        way_back = (f"To put the entry back as it was, set {ENTRY_READ_KEY} to off and restart "
                    f"(TBOT_{ENTRY_READ_KEY.upper()}=off). To keep the read and stop the re-send, set it to read.")
        if mode == "off" or mode not in LONG_TERM_ENTRY_READ_MODES:
            line = (
                "long_term: entry read OFF. A long_term entry is priced off the chain row's ask, which can "
                "be minutes old for a warm contract, as before the feature. A prod profile keeps it off. "
                f"To read the contract before each entry (paper only), set {ENTRY_READ_KEY} to read_resend "
                f"and restart. {values}")
            log.info("%s", line)
            return [line]
        if mode == "shadow":
            what = ("The contract is read once before each long_term entry and the fresh price is RECORDED "
                    "on the order (meta.long_term.entry_read). The order is still priced off the chain row "
                    "and nothing is decided on the read.")
        elif mode == "read":
            what = ("Before each long_term entry the contract is read once. The order limit is the fresh "
                    "ask and every risk rule judges that price again, so the read can only remove an entry "
                    "the chain row allowed. If the read fails, the order goes off the chain row, as before. "
                    "A cancelled entry is not sent again in the same cycle.")
        else:
            what = ("Before each long_term entry the contract is read once. The order limit is the fresh "
                    "ask and every risk rule judges that price again, so the read can only remove an entry "
                    "the chain row allowed. If the read fails, the order goes off the chain row, as before. "
                    "A confirmed cancel with no fill is sent ONCE more, at a new fresh price, only when the "
                    "cycle has 6 s left, the venue's order-detail window can hold it and a second look at "
                    "the first order shows it cancelled with no fill: it will often be refused for lack of "
                    "room, and each refusal says why.")
        cost = ("Cost: one option-snapshot request per allowed entry candidate each cycle, counted on the "
                "shared request window (none when a breaker is open or the window is full); a re-send adds "
                "one more request, one second look at the first order and the order-detail calls of its own "
                "order (the sandbox allows 30 a minute).")
        reporting = (" This is a reporting process: it builds no in-cycle reader and sends no request; the "
                     "running service reads." if reader_built is False and read_only else "")
        line = (f"long_term: entry read ON, {mode}.{reporting} {what} {cost} Paper only, NOT a measured edge: a prod "
                f"profile keeps it off. {way_back} {values}")
        log.info("%s", line)
        lines = [line]
        if reader_built is False and not read_only:
            problem = (f"long_term: entry read is {mode} but this process holds no in-cycle reader (a reporting "
                       f"process, no Webull chain builder, or a prod profile): the entry is priced off the "
                       f"chain row exactly as with the mode off.")
            log.error("%s", problem)
            lines.append(problem)
        return lines
    except Exception:
        log.exception("could not report the long_term entry read; trading is unaffected")
        return []


STOP_COUNT_KEY = "long_term_max_stops_per_day"
STOP_PAUSE_KEY = "long_term_pause_after_stop_min"


def report_long_term_stop_hold(config: Mapping[str, Any], built_in: Mapping[str, Any],
                               rows: Mapping[str, Any],
                               env: Mapping[str, str] | None) -> list[str]:
    """Log, at INFO, one line: the stop gate's two numbers, where each came from and what each does (LONG-TERM-STOP-COUNT, 24 Nov 2026).

    ``long_term_max_stops_per_day``: no new ``long_term`` entry once that many ``long_term_stop`` sales have closed lots on the Eastern
    day. ``long_term_pause_after_stop_min``: no new entry for that many trading minutes after the latest stop. Both are 0 (off) as
    shipped. Arguments are those of ``report_long_term_same_day``. Returns the lines it logged. Never raises: this runs in ``build``,
    and a broken report must not stop the bot (it logs the failure and returns an empty list)."""
    try:
        limit = max_stops_per_day(config)
        pause = pause_after_stop_min(config)
        sources = value_sources((STOP_COUNT_KEY, STOP_PAUSE_KEY), built_in, rows, env=env)
        values = (f"Values and sources: {STOP_COUNT_KEY}={config.get(STOP_COUNT_KEY)!r} [{sources[STOP_COUNT_KEY]}], "
                  f"{STOP_PAUSE_KEY}={config.get(STOP_PAUSE_KEY)!r} [{sources[STOP_PAUSE_KEY]}]")
        if limit <= 0 and pause <= 0.0:
            line = (
                "long_term stop gate: OFF. A new long_term entry is not held back by stops: no halt after a number of stops in a day "
                f"({STOP_COUNT_KEY} is 0) and no pause after a stop ({STOP_PAUSE_KEY} is 0). Whatever the values, exits are never held "
                "back by this gate: a held lot still stops, takes its target and is sold at the bell. To turn it on (paper; a value "
                f"needs the operator's word, one setting at a time), set a settings row for {STOP_COUNT_KEY} (0 to 10) or "
                f"{STOP_PAUSE_KEY} (0 to 60) and restart. {values}")
        else:
            halt = (f"No new long_term entry once {limit} stop(s) have closed lots on the Eastern day, until the next session. "
                    if limit > 0 else f"There is no halt after a number of stops ({STOP_COUNT_KEY} is 0). ")
            wait = (f"No new long_term entry (any contract, any side) for {pause:g} trading minutes after the latest stop, same "
                    "session only. " if pause > 0.0 else f"There is no pause after a stop ({STOP_PAUSE_KEY} is 0). ")
            line = (
                f"long_term stop gate: ON. {halt}{wait}A stop is exactly the exit reason long_term_stop (never a manual Sell, the "
                "same-day sale, the profit floor, the target, the max hold or the event flatten), counted once per lot. A refused "
                "candidate leaves no prediction row (the long_term record of what each cycle would have bought). On a held lot, "
                "exits are never held back by this gate: it still stops, takes its target and is sold at the bell. A restart "
                "recovers today's stops from the ledger; a "
                "ledger that cannot be read starts the count at 0. The numbers are read once at boot: a changed row needs a restart. "
                f"To turn it off, set both rows to 0 (or clear them) and restart. {values}")
        log.info("%s", line)
        return [line]
    except Exception:
        log.exception("could not report the long_term stop gate; trading is unaffected")
        return []
