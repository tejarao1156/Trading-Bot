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
    LONG_TERM_R17_SPAN_LIFT_PINNED,
)
from tbot.data.events import r17_span_lift_on
from tbot.paper_trading.risk.long_term_exits import max_stops_per_day, pause_after_stop_min
from tbot.storage.config_sync import value_sources

log = logging.getLogger(__name__)

__all__ = ["report_long_term_entry_gate", "report_long_term_entry_read", "report_long_term_first_entry", "report_long_term_gate_first", "report_long_term_one_side",
           "report_long_term_r17_span_lift", "report_long_term_stop_hold", "report_long_term_stop_rule"]

ONE_SIDE_KEY = next(iter(LONG_TERM_ONE_SIDE_PINNED))
"""``long_term_one_side_only``, read from the pin so this file does not spell the key a second time."""

ENTRY_READ_KEY = next(iter(LONG_TERM_ENTRY_READ_PINNED))
"""``long_term_entry_read_mode``, read from its pin for the same reason."""

R17_SPAN_LIFT_KEY = next(iter(LONG_TERM_R17_SPAN_LIFT_PINNED))
"""``long_term_r17_span_lift`` (R17-SPAN-LIFT, 7 Dec 2026), read from its pin for the same reason."""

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


FIRST_ENTRY_KEY = "long_term_first_entry_min"


def _first_buy_clock(minutes: float) -> str:
    """The clock the first buy opens at, ``HH:MM`` (and seconds when the minutes are fractional), from the exchange calendar's open of the next trading day
    plus ``minutes`` (RL fix round 1, 27 Nov 2026): the calendar R23 reads, never a typed 09:30. When the calendar cannot answer the line names no clock, and
    says what R23 reads instead. Display only; never raises."""
    try:
        import datetime as dt

        from tbot.market_calendar import ET, session_for

        day = dt.datetime.now(ET).date()
        for _ in range(10):
            session = session_for(day)
            if session is not None:
                start = session.open.astimezone(ET) + dt.timedelta(minutes=minutes)
                return f"{start:%H:%M}" + (f":{start:%S}" if start.second else "")
            day += dt.timedelta(days=1)
    except Exception:
        log.exception("could not read the exchange calendar for the first buy's clock")
    return f"the exchange calendar's open plus {minutes:g} minutes (the calendar could not be read here)"


def report_long_term_first_entry(config: Mapping[str, Any], built_in: Mapping[str, Any],
                                 rows: Mapping[str, Any],
                                 env: Mapping[str, str] | None) -> list[str]:
    """Log, at INFO, one line: the first `long_term` buy of the day, from the open plus ``long_term_first_entry_min`` minutes
    (LONG-TERM-FIRST-ENTRY, R23, 27 Nov 2026). The value, its source, that the direction is read from 09:31 and nothing else
    moves, and the way back. Arguments are those of ``report_long_term_same_day``. Returns the lines it logged. Never raises:
    this runs in ``build``, and a broken report must not stop the bot."""
    try:
        from tbot.risk.rules import _first_entry_minutes

        minutes = _first_entry_minutes(config)
        if minutes is None:
            minutes = 1.0                       # the key is not in this configuration: R23 is off there, which is the old rule
        source = _source(FIRST_ENTRY_KEY, config, built_in, rows, env)
        clock = _first_buy_clock(minutes)
        if minutes <= 1.0:
            line = (f"long_term first buy: from 09:31 ET (the old rule: R23 refuses nothing the old rules allowed). "
                    f"{FIRST_ENTRY_KEY}={config.get(FIRST_ENTRY_KEY)!r} [{source}]. Set it to 20 to hold the first buy to the exchange "
                    "calendar's open plus 20 minutes (a paper change that needs the operator's word); the direction is read from 09:31 "
                    "whatever the value.")
        else:
            from_clock = f"{clock} ET" if clock[:1].isdigit() else clock
            line = (f"long_term first buy: from {from_clock} (R23: the exchange calendar's open plus {minutes:g} minutes on the Eastern "
                    f"date, the same minutes after the open on a half day). {FIRST_ENTRY_KEY}="
                    f"{config.get(FIRST_ENTRY_KEY)!r} [{source}]. A candidate before that is refused by R23 with the rule's own words "
                    "and leaves its prediction row and its refusal row as every refused candidate does; the direction is read from 09:31 "
                    "and nothing else moves (the target, the stop, the floor, the same-day sale, R6, R14, R15, R20, R21 and R22). It "
                    "binds a long_term BUY only: a held lot is sold by its own rules at any time. Rollback: set "
                    f"{FIRST_ENTRY_KEY} to 1 (a settings row, kept by a bare config_sync --apply) and restart while flat.")
        log.info("%s", line)
        return [line]
    except Exception:
        log.exception("could not report the long_term first buy; trading is unaffected")
        return []


SECOND_READING_KEY = "long_term_stop_second_reading"
HARD_LINE_KEY = "long_term_stop_hard_fraction"


def report_long_term_stop_rule(config: Mapping[str, Any], built_in: Mapping[str, Any],
                               rows: Mapping[str, Any],
                               env: Mapping[str, str] | None) -> list[str]:
    """Log, at INFO, one line: which stop rule the bot runs, the values and where each came from (LONG-TERM-STOP-2READINGS, 27 Nov 2026).

    On: the stop sells at the second fresh printed bid in a row at or under the line, or at once at the hard line. Off: the plain stop, sold
    at the first fresh reading at or under the line; and the REASON when the rule switched itself off (a hard line not above the stop, a value
    that is not usable) or the profile pinned it off. Arguments are those of ``report_long_term_same_day``. Returns the lines it logged. Never
    raises: this runs in ``build``, and a broken report must not stop the bot."""
    try:
        from tbot.paper_trading.compute.long_term import profile_from_config

        prof = profile_from_config(config)
        stop, hard = prof.stop_fraction, config.get(HARD_LINE_KEY)
        sources = value_sources((SECOND_READING_KEY, HARD_LINE_KEY), built_in, rows, env=env)
        values = (f"Values and sources: {SECOND_READING_KEY}={config.get(SECOND_READING_KEY)!r} [{sources[SECOND_READING_KEY]}], "
                  f"{HARD_LINE_KEY}={hard!r} [{sources[HARD_LINE_KEY]}], long_term_stop_fraction={stop!r}")
        if prof.stop_second_reading:
            line = (f"long_term stop: sold at the second fresh reading in a row at or under -{stop:.0%}, or at once at "
                    f"-{prof.stop_hard_fraction:.0%}. A first fresh printed bid at or under the line is a HOLD that says so; a reading back "
                    "above the line ends the wait; a cycle with no fresh bid neither counts nor resets; a lot opened before this process "
                    "started gets the plain stop (its reading path is unknown); the same-day sale and the profit floor decide first. The "
                    "stop's reason, price and head text are unchanged. Rollback: set long_term_stop_second_reading to false, then restart "
                    f"while flat (a settings row, kept by a bare config_sync --apply). {values}")
        elif config.get(SECOND_READING_KEY) is True:
            if isinstance(hard, (int, float)) and not isinstance(hard, bool) and not hard > stop:
                why = (f"{HARD_LINE_KEY}={hard!r} is not above long_term_stop_fraction={stop!r} (the hard line must be above the stop; "
                       "raise it or leave the rule off)")
            else:
                why = f"{HARD_LINE_KEY}={hard!r} is not a number from 0.10 to 0.50"
            line = (f"long_term stop: plain, sold at the first fresh reading at or under -{stop:.0%}. The second-reading rule switched "
                    f"itself OFF: {why}. {values}")
        else:
            line = (f"long_term stop: plain, sold at the first fresh reading at or under -{stop:.0%} ({SECOND_READING_KEY} is "
                    f"{config.get(SECOND_READING_KEY)!r}; a prod profile pins it off). To wait for a second reading, set "
                    f"{SECOND_READING_KEY} to true (paper; the operator's word) and restart while flat. {values}")
        log.info("%s", line)
        return [line]
    except Exception:
        log.exception("could not report the long_term stop rule; trading is unaffected")
        return []


def report_long_term_entry_gate(config: Mapping[str, Any], built_in: Mapping[str, Any],
                                rows: Mapping[str, Any],
                                env: Mapping[str, str] | None) -> list[str]:
    """Log, at INFO, one line: which rule decides when ``long_term`` may BUY (G-W, 6 Dec 2026): the multi-timeframe F2 rule (``multi_tf``) or
    the old one-minute rule (``legacy_1m``, which the operator stopped on 6 Dec 2026). The value, its source, that the gate only refuses,
    that the D2 label and the prior sessions are prepared in memory once a day (a restart prepares them again from the same sets), and the
    way to stop buying. Arguments are those of ``report_long_term_same_day``. Returns the lines it logged. Never raises."""
    try:
        from tbot.paper_trading.compute.long_term_entry_gate import (
            ENTRY_GATE_KEY,
            GATE_LEGACY_1M,
            entry_gate_mode,
        )

        mode = entry_gate_mode(config)
        source = _source(ENTRY_GATE_KEY, config, built_in, rows, env)
        if mode == GATE_LEGACY_1M:
            line = (f"long_term entry gate: OFF (legacy_1m, the old one-minute rule that the operator stopped on 6 Dec 2026). "
                    f"{ENTRY_GATE_KEY}={config.get(ENTRY_GATE_KEY)!r} [{source}]. This is today's exact path; nothing of the F2 rule "
                    "runs. To stop buying, set long_term_mode to shadow (the next cycle, no restart).")
        else:
            line = (f"long_term entry gate: ON (multi_tf, the F2 rule: the 1-, 5- and 15-minute bars must agree with the move from the "
                    f"open, and D2 and D5a must pass; window 09:50 to 30 minutes before the close; one buy a day). "
                    f"{ENTRY_GATE_KEY}={config.get(ENTRY_GATE_KEY)!r} [{source}]. The gate only REFUSES: every other cause of no buy "
                    "(no bar, a stale bar, an input it cannot read, a fault) is a refusal with its reason in the cycle note. The prior "
                    "sessions and the D2 label are prepared once a day from the open and kept in memory only: a restart in session "
                    "prepares them again from the same sets. long_term keeps its name, tables, picker, exits and money limits. "
                    "To stop buying: set long_term_mode to shadow (the next cycle, no restart).")
        log.info("%s", line)
        return [line]
    except Exception:
        log.exception("could not report the long_term entry gate; trading is unaffected")
        return []


def report_long_term_r17_span_lift(config: Mapping[str, Any], built_in: Mapping[str, Any],
                                   rows: Mapping[str, Any],
                                   env: Mapping[str, str] | None) -> list[str]:
    """Log, at INFO, one line: the R17 spanning lift's switch, its value, its source and what it lifts and what it does not (R17-SPAN-LIFT, plan item L1).

    Arguments are those of ``report_long_term_same_day``. Returns the lines it logged. Never raises: this runs in ``build``, and a broken report must not stop
    the bot (it logs the failure and returns an empty list)."""
    try:
        source = _source(R17_SPAN_LIFT_KEY, config, built_in, rows, env)
        values = f"Values and sources: {R17_SPAN_LIFT_KEY}={config.get(R17_SPAN_LIFT_KEY)!r} [{source}]"
        if config.get(R17_SPAN_LIFT_KEY) is True and not r17_span_lift_on(config):
            line = (
                "long_term: R17 spanning lift ON, but it does not run: it needs the paper profile, the same-day sale "
                f"(long_term_same_day_only, now {config.get('long_term_same_day_only')!r}) and earnings_blackout_mode same_day (now "
                f"{config.get('earnings_blackout_mode')!r}). R17 refuses a contract that lives through a Tesla earnings report, as before. {values}")
        elif config.get(R17_SPAN_LIFT_KEY) is True:
            line = (
                "long_term: R17 spanning lift ON. A long_term buy that passed the F2 rule (it carries the F2 record), in a real tier, on the paper profile, is "
                "not refused because its contract lives through the next Tesla earnings report: the lot is sold the day it is bought. This is the part of R17 "
                "that refused the normal 28-day contract from about Tue 29 Dec 2026 to Fri 22 Jan 2027. What stays: no new position after 14:00 ET on the "
                "report day, the deliveries and FOMC windows, and the refusal when the earnings calendar cannot answer. Another strategy, a sell and a buy "
                "without the F2 record keep R17 as it is. Paper only: a prod profile keeps it off. "
                f"To bring the block back, set {R17_SPAN_LIFT_KEY} to false and restart. {values}")
        else:
            line = (
                "long_term: R17 spanning lift OFF. R17 refuses any long_term contract that lives through the next Tesla earnings report, as before: no "
                "buy for the normal 28-day contract from about Tue 29 Dec 2026 to Fri 22 Jan 2027. A prod profile keeps it off. To lift it (paper only), "
                f"set {R17_SPAN_LIFT_KEY} to true and restart. {values}")
        log.info("%s", line)
        return [line]
    except Exception:
        log.exception("could not report the long_term R17 spanning lift; trading is unaffected")
        return []
