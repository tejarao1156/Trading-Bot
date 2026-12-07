"""Configuration as editable rows, with bounds that a row cannot argue with.

The operator asked for the settings to live in Postgres tables rather than in
Python, so they can be changed without a deploy. They can. What follows is the
part that makes that safe.

**A config table is a second path to changing trading behaviour.** The dashboard
is deliberately read-only for exactly this reason -- an interface that can act on
the bot bypasses the risk engine. A settings table does not bypass the risk
engine, it *feeds* it, which is different and in one way more dangerous: a bad
value there does not look like an order, it looks like a policy, and it is
obeyed silently on the next cycle.

So every row is checked before it is believed:

**Type.** A value whose type does not match the built-in default is refused.
``max_cost_per_contract`` arriving as the string ``"800"`` is a bug in whatever
wrote it, and coercing it quietly would hide that bug until something divided by
it.

**Bounds.** Every safety-relevant key has a hard range that no row can leave.
These are not preferences; they are the limits the risk engine was designed
around, and a row that exceeds one is rejected and logged rather than clamped.
Clamping would let a request for 100% of the account read, in the log, as
though 25% had been asked for.

**Orderings.** A range speaks about one key alone, and some rules need two keys
to stand in an order. ``opening_drive_first_entry_min`` at 60 with
``opening_drive_end_min`` at 17 satisfies both ranges and leaves a window the
drive can never be inside, firing nothing and logging nothing. Those live in
``RELATIONS`` and are checked against the configuration the row is about to
join, because a range cannot express them and a *comment* claiming it does is
worse than nothing.

**Unknown keys are refused.** A key that no built-in default declares cannot
change any behaviour -- nothing reads it -- so accepting one would create a table
full of settings that appear to work and do nothing. That is the failure this
project has already had in the other direction, where twenty declared keys were
read nowhere.

**Local last-known-good.** The overlay is cached on disk, so an unreachable
Supabase means the previous configuration, not the built-in defaults. Silently
reverting to defaults during an outage would change position sizing and risk
limits at the exact moment the operator has least visibility.
"""

from __future__ import annotations

import datetime as dt
import json
import logging
import re
import threading
import time
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from tbot.config import (
    CHART_GATE_MODES,
    CHART_GATE_RANGES,
    DRIVE_TRIGGER_RANGES,
    DYN_LITE_RANGES,
    EARNINGS_BLACKOUT_MODES,
    ENTRY_DECAY_RANGES,
    EXIT_FILL_RANGES,
    FRIDAY_RANGES,
    GIVEBACK_RANGES,
    HELD_READ_MODES,
    HELD_WATCH_ACT_REFUSAL,
    HELD_WATCH_MODES,
    HELD_WATCH_RANGES,
    LONG_TERM_ENTRY_GATES,
    LONG_TERM_ENTRY_READ_MODES,
    LONG_TERM_RANGES,
    MACD_RSI_RANGES,
    MACD_RSI_WATCH_RANGES,
    PROPOSER_TIER_MODES,
    QUICK_PROFIT_RANGES,
    RICH_BAND_RANGES,
    SIGNAL_DESK_RANGES,
)
from tbot.config import DEFAULTS as BUILT_IN
from tbot.storage.db import declare_cycle_seconds

log = logging.getLogger(__name__)

WARN_ON_CACHE_SPELL = True
"""CACHE-BOOT-WARNING (25 Nov 2026): the one switch of the settings-source watch.

With it on, ``ConfigTable.load`` also records which source served each load and writes a WARNING when that source was the local copy
``config_cache.json`` while a Postgres mirror is configured (a boot on the copy at once; a spell on it after
:data:`SPELL_WARN_AFTER_S`, then hourly), one line on recovery that names the rows that differ, and an ERROR when neither source could
be read. With it off, ``load`` writes only the lines it always wrote and :meth:`ConfigTable.status` says ``reported: false``.
It is a module constant and not a settings key on purpose: a key read through the very table the watch judges is circular, and a new
``DEFAULTS`` key moves the settings freeze. Rollback: ``False``, then a restart. The watch is an observer: it never changes what
``load`` returns, never raises into it, and takes no lock the Postgres read waits on."""

SPELL_WARN_AFTER_S = 300.0
"""A spell on the copy that did not start at boot writes its first WARNING only after this long, so a 60 to 120 s mirror blip writes none
(5 of the 9 outages of 19 to 24 Nov 2026 were that short)."""

SPELL_REWARN_EVERY_S = 3600.0
"""While a spell lasts, at most one WARNING (or ERROR, when no source answers) an hour."""

NAMED_ROWS_MAX = 10
NAMED_TEXT_CHARS = 40
"""A recovery line names at most this many rows, and cuts each name and each value to this many characters."""

_ABSENT = object()
"""A row one side of a comparison did not hold; drawn as ``(absent)``."""


def _monotonic() -> float:
    """The clock the spell is measured with: monotonic, so a step of the wall clock cannot lengthen or shorten a spell. It does NOT count the
    host's sleep: on macOS ``time.monotonic()`` stops while the machine sleeps, so after a sleep the lines say fewer minutes than the wall clock
    (and the page's ``since``) say, and the 300 s threshold and the hourly re-warn count awake seconds only. ``tbot.ops.hostclock.hidden_seconds``
    measures that gap, but it imports ``tbot.market_calendar`` (pandas), and this module is imported by every reader of the settings; the line
    is a diagnostic, so the limit is written down instead. Replaceable in a test."""
    return time.monotonic()


def _wall_now() -> dt.datetime:
    """Aware UTC now, the clock the copy's age and the stamps on the page are read against. Replaceable in a test."""
    return dt.datetime.now(dt.UTC)


def duration_words(seconds: float) -> str:
    """``45 s``, ``6 min``, ``3 h 26 min``, ``1 d 2 h``: whole units, rounded down, never negative."""
    s = max(0, int(seconds))
    if s < 60:
        return f"{s} s"
    minutes, _ = divmod(s, 60)
    if minutes < 60:
        return f"{minutes} min"
    hours, minutes = divmod(minutes, 60)
    if hours < 24:
        return f"{hours} h" + (f" {minutes} min" if minutes else "")
    days, hours = divmod(hours, 24)
    return f"{days} d" + (f" {hours} h" if hours else "")


def _cut(text: str) -> str:
    return text if len(text) <= NAMED_TEXT_CHARS else text[:NAMED_TEXT_CHARS] + "..."


def _show_name(name: Any) -> str:
    return _cut(str(name))


def _show_value(value: Any) -> str:
    """A row's value as the table holds it (JSON), cut to :data:`NAMED_TEXT_CHARS`; ``(absent)`` for a row one side did not have."""
    if value is _ABSENT:
        return "(absent)"
    try:
        text = json.dumps(value, default=str)
    except (TypeError, ValueError):
        text = repr(value)
    return _cut(text)


def _differing_rows(before: Mapping[str, Any], after: Mapping[str, Any]) -> list[tuple[str, Any, Any]]:
    """``(key, before, after)`` for every key whose value is not the same on both sides, in key order. A key one side lacks differs."""
    out: list[tuple[str, Any, Any]] = []
    for key in sorted(set(before) | set(after)):
        a, b = before.get(key, _ABSENT), after.get(key, _ABSENT)
        if a is _ABSENT or b is _ABSENT or type(a) is not type(b) or a != b:
            out.append((key, a, b))
    return out


def _iso(stamp: dt.datetime | None) -> str | None:
    return None if stamp is None else stamp.astimezone(dt.UTC).isoformat()


@dataclass
class _SourceWatch:
    """What ``ConfigTable`` remembers about where its loads came from, under one small lock (several threads may load).

    **Writer / cycle.** ``ConfigTable.load``, at boot and about once a cycle (the page's tier read every 120 s; the engine's tier gate
    for every allowed candidate). **Reader / seen.** The log lines of :meth:`ConfigTable._record_source`, and ``ConfigTable.status()``,
    which the application copies to ``DashboardState.settings_status`` once a cycle and ``/api/resilience`` serves. **Across a restart.**
    Nothing: a new process knows only its own first load; the copy's mtime is the one memory that outlives it. **Venue.** None."""

    lock: threading.Lock = field(default_factory=threading.Lock)
    loads: int = 0
    last_source: str | None = None
    last_load_at: dt.datetime | None = None
    expected: bool = False
    boot_source: str | None = None
    boot_expected: bool = False
    in_boot_spell: bool = False
    boot_stale: bool | None = None
    spell_since: dt.datetime | None = None
    spell_mono: float | None = None
    spell_rows: dict[str, Any] | None = None
    warned_mono: float | None = None
    none_warned_mono: float | None = None
    copy_written_at: dt.datetime | None = None
    recovered_at: dt.datetime | None = None
    differing_rows: int | None = None
    failed_once: bool = False


__all__ = ["BOUNDS", "FORMATS", "HOST_ONLY", "NEVER_SHARED", "NOT_YET_READ",
           "RELATIONS", "ConfigTable", "validate_overlay"]

NOT_YET_READ: frozenset[str] = frozenset({
    # Fees. The schedule is declared and the simulator charges its own numbers;
    # until it reads these, setting one changes nothing about what a trade costs.
    "fee_occ_per_contract", "fee_orf_per_contract",
    "fee_taf_per_contract_sell", "fee_sec_per_million_sell",
    # Cadence. The loop runs on `cycle_seconds`; these two are read by nothing.
    "chain_poll_seconds", "news_poll_seconds",
    # Source switches. `sources.py` carries `enabled` on each spec; nothing
    # reads these config keys, so the switches are inert. (`source_cboe_enabled`
    # was deleted with the Cboe source, WO-B.)
    "source_alpaca_enabled",
    "source_x_syndication_enabled", "source_google_news_enabled",
    # Pattern-day-trade handling, declared and never consulted.
    "day_trade_policy",
})
"""Declared in DEFAULTS and read by no part of the system, so not offered here.

`seed` wrote 49 of the 57 built-in keys as editable rows, and eleven of them
were these: settings an operator can change, that are stored, coerced, handed to
the system and then consulted by nothing. This module already refuses an
*unknown* key for exactly that reason -- "nothing reads it, so it would appear to
work and do nothing" -- and then seeded eleven keys in that state itself.

`tests/test_config.py` keeps the authoritative ledger of them, calls each one "a
promise not yet kept", and fails if a key is added with no reader. This list is
the same ledger seen from the settings table, held to the same rule by
`test_the_unread_list_only_holds_keys_that_are_really_unread`: wiring a key up
means deleting its line here, and until then the operator is not offered a
control that does nothing.
"""

NEVER_SHARED: frozenset[str] = frozenset({
    # Machine-specific paths. A shared table is the wrong home for these by
    # definition, and the consequence is not theoretical: seeding every key
    # meant one process's temporary directory was served back to another as
    # policy, so a second run wrote into the first one's database. Caught by a
    # test that had two runs share a table.
    # `log_rotation_dir` (CONSOLE-RELIABILITY, 13 Nov 2026) is the same category:
    # a machine's own log directory, never a row a shared table should carry.
    "data_dir", "sqlite_path", "parquet_dir", "log_rotation_dir",
    # Credentials. They belong in .env at mode 600, never in a table that
    # anyone with read access to the project's database can select from.
    "supabase_url", "supabase_db_url", "supabase_service_key",
    "alpaca_api_key", "alpaca_api_secret", "fred_api_key",
    # `openrouter_api_key` is the model layer's credential. The layer was removed on 25 Nov 2026 (D12) and no code reads this
    # name, but it stays HERE: a name on this list is refused on the way in and purged from the table, whatever reads it. A
    # credential must never sit in the shared table, and a stray row for it should be called what it is (a credential), not
    # "no such setting".
    "openrouter_api_key",
    # Identity and mode. Changing what the bot trades, or whether it is in
    # learning mode, from a row is a bigger decision than a settings table
    # should be able to make on its own.
    "symbol", "dry_run",
    # Exposure is a host decision, never a row in a shared table.
    "bind_host", "learning_mode",
})
"""Keys that never travel through the settings table, in either direction.

Two different reasons, and both are absolute. Paths are properties of a machine
and a shared table cannot hold them coherently. Credentials belong in a
mode-600 file rather than in a database that anyone with read access can query.
Mode flags are excluded because flipping `dry_run` from a row is a larger
decision than a settings table should be able to make by itself.
"""

HOST_ONLY: frozenset[str] = frozenset({
    # `broker/fees.py` prices every fill from `commission_per_contract()`, which
    # calls `load_config()` itself the first time it is asked. Nothing hands it
    # the overlaid configuration, so a row of 0.65 was merged, logged as the
    # table winning, and the fee schedule went on charging 0.0.
    "commission_per_contract",
    # Read by `data/databento_cli.py` off its own `load_config()`, in a separate
    # process that never opens the settings table.
    "databento_budget_usd",
    # Read by `compute/polarity.py`, which calls `load_config()` itself the first
    # time a cluster's direction is asked for. `direction_for_cluster` is called by
    # the engine, the dashboard and the premarket recorder with no configuration in
    # hand, so nothing can hand it the overlaid one. A row of True would be merged,
    # logged as the table winning, and change no direction. It is a boolean, so its
    # bound is its type: the default is False, a row must be a bool, and the host's
    # `TBOT_NEWS_WIDENED_DIRECTION_ENABLED` must parse as one or `load_config` raises
    # at boot (the reader itself then keeps the old rules, never the widened ones).
    "news_widened_direction_enabled",
})
"""Keys whose only reader takes this host's configuration and never the table's.

Not the same failure as :data:`NOT_YET_READ`, and worse to look at: these keys
*are* read, so a row for one is merged, and ``config_sync.apply_overlay`` logs
it at WARNING as the table overruling the default -- a log line that says the
setting took effect, about a setting that did not. Measured 2026-09-22:
``apply_overlay(cfg, {"commission_per_contract": 0.65})`` merged 0.65, and
``fees.commission_per_contract()`` then returned 0.0.

A row is refused and the complaint names the ``TBOT_*`` variable that does
reach the reader. They are not seeded, and an older build's row is purged with
the other dead ones. Wiring a reader to the overlaid configuration means
deleting its line here in the same change, and
``test_a_host_only_row_was_accepted_while_every_reader_took_load_config``
fails the build until it is: it finds every ``config[key]`` and
``config.get(key)`` for these keys in ``src/tbot`` and allows only the one
reader named for each, the fee schedule's being ``load_config()[...]`` itself.
"""


def _clock(value: str) -> dt.time | None:
    """``H:MM`` or ``HH:MM`` as a time of day, exactly the shape R11 splits."""
    m = re.fullmatch(r"(\d{1,2}):(\d{2})", value)
    if m is None or int(m[1]) > 23 or int(m[2]) > 59:
        return None
    return dt.time(int(m[1]), int(m[2]))


_CLOSE = dt.time(16, 0)

FORMATS: dict[str, tuple[Callable[[str], bool], str]] = {
    # R11 (`risk/rules.py:512`) splits this on ":" into exactly two integers,
    # and it does so *before* it looks for a same-day leg. `"3pm"`,
    # `"15:00:00"` and `"15"` were each accepted, and each raised ValueError on
    # every candidate on every trading day, out of an `evaluate` that has no
    # try around it. The ceiling is the close: a cutoff at 16:00 or later can
    # never be reached inside the session, so `"23:59"` did not raise, it
    # switched the rule off. Anything earlier stays legal, including a cutoff
    # before the open, which refuses every same-day open -- a row may tighten
    # R11 as far as it likes.
    "expiry_no_open_after": (
        lambda v: (t := _clock(v)) is not None and t < _CLOSE,
        "a time of day as HH:MM before 16:00 Eastern"),
    # R1 compares `== "cash"`, so `"CASH"` was a margin account and a cash
    # account was allowed the spreads it cannot hold. Refused rather than
    # lower-cased, for the reason the module docstring gives for types.
    "account_type": (lambda v: v in {"cash", "margin"}, '"cash" or "margin"'),
    # `enforce_profile` re-derives this from the environment after the table
    # has spoken, so a row cannot change it; the format only keeps a row from
    # holding something no build has ever meant.
    "profile": (lambda v: v in {"paper", "prod"}, '"paper" or "prod"'),
    # PROFIT-TURN: the chart-reading exit's mode. Anything else is an unreadable mode, refused
    # rather than guessed; "off" is the documented way back and is a legal row.
    "exit_trend_mode": (lambda v: v in {"off", "shadow", "act"}, '"off", "shadow" or "act"'),
    # CHART-GATE (14 Oct 2026): what the drive does with the chart's verdict. A row of any other
    # spelling ("VETO", "observe") is refused, never read as the nearest mode.
    "chart_gate_mode": (lambda v: v in CHART_GATE_MODES, '"off", "record" or "veto"'),
    # R17-SAME-DAY (19 Oct 2026): how R17 treats the earnings window. A row of any other spelling
    # ("Same_Day", "sameday", "open") is refused, never read as the nearest mode; `full` is the
    # documented way back and is a legal row. `enforce_profile` pins a prod profile to `full`.
    "earnings_blackout_mode": (lambda v: v in EARNINGS_BLACKOUT_MODES, '"full" or "same_day"'),
    # TIER-PROMOTION (5 Nov 2026): each strategy's own `act`/`shadow` branch. A row of any other
    # spelling is refused, never read as the nearest mode; `shadow` is the documented way back
    # and a legal row for all four.
    "opening_drive_mode": (lambda v: v in PROPOSER_TIER_MODES, '"act" or "shadow"'),
    "macd_rsi_mode": (lambda v: v in PROPOSER_TIER_MODES, '"act" or "shadow"'),
    "signal_desk_mode": (lambda v: v in PROPOSER_TIER_MODES, '"act" or "shadow"'),
    "long_term_mode": (lambda v: v in PROPOSER_TIER_MODES, '"act" or "shadow"'),
    # HELD-WATCH-A. Two modes exist. `act` is the name part B will give the engine acting on a
    # tick; it is not built, so a row for it is refused BY NAME and never read as `publish` (the
    # nearest mode that exists). The words are HELD_WATCH_ACT_REFUSAL's, and the tests read them.
    # HELD-WATCH-ACT (17 Nov 2026): the in-cycle held-contract read. Three modes. A row of any
    # other spelling ("Act", "on", "publish") is refused, never read as the nearest mode; `off` is
    # the documented way back and a legal row. `enforce_profile` pins a prod profile to `off`.
    "held_read_mode": (lambda v: v in HELD_READ_MODES, '"off", "shadow" or "act"'),
    # LONG-TERM-ENTRY-READ (wave 3, plan row 16): four modes, exact lower case. A row of any other
    # spelling ("Read", "on") is refused, never read as the nearest mode; `off` is the documented way
    # back and a legal row. `enforce_profile` pins a prod profile to `off`.
    "long_term_entry_read_mode": (lambda v: v in LONG_TERM_ENTRY_READ_MODES,
                                  '"off", "shadow", "read" or "read_resend"'),
    # LONG-TERM-F2-GATE (G-W, 6 Dec 2026): two words, exact lower case. A row of any other spelling is refused, never read as the nearest.
    "long_term_entry_gate": (lambda v: v in LONG_TERM_ENTRY_GATES, '"multi_tf" or "legacy_1m"'),
    "held_watch_mode": (
        lambda v: v in HELD_WATCH_MODES,
        f'"off" or "publish" -- {HELD_WATCH_ACT_REFUSAL}: "act" is reserved for the engine acting '
        f"on a tick (part B) and is refused here rather than read as publish"),
}
"""What a text setting may hold, since its type alone says nothing.

``isinstance(value, str)`` was the entire check, so any string was policy.
``test_every_text_setting_a_row_can_reach_has_a_format`` fails the build if a
text key reachable from the table has no entry here.
"""

BOUNDS: dict[str, tuple[float, float]] = {
    # Money at risk. The upper bounds are the limits the risk engine was built
    # around, not opinions -- R2 sizes against `max_position_fraction`, and the
    # exit rules were derived for a book bounded by `max_cost_per_contract`.
    "capital": (100.0, 1_000_000.0),
    "max_cost_per_contract": (10.0, 5_000.0),
    "max_position_fraction": (0.01, 0.50),
    "max_total_exposure_fraction": (0.05, 0.95),
    "max_concurrent_positions": (1, 20),
    "daily_trading_budget": (10.0, 100_000.0),
    "max_trades_per_day": (1, 500),
    "daily_friction_budget_fraction": (0.001, 0.25),
    "kill_switch_daily_loss_fraction": (0.005, 0.50),
    # The cumulative drawdown halt, as a share of the float. The floor is the
    # part that matters: below about 5% the halt fires on ordinary variance and
    # an operator who has to clear it several times a week stops reading it,
    # which is how a control becomes a formality. The ceiling leaves it able to
    # protect something -- at 0.95 the float is all but gone before it speaks.
    #
    # Zero is deliberately *outside* the range, so a row cannot disable the
    # halt. Turning the one control that waits for a human into a no-op is a
    # larger decision than a shared settings table should be able to make on its
    # own; `TBOT_DRAWDOWN_HALT_FRACTION=0` on the host still does it, which is
    # this host speaking about this host.
    "drawdown_halt_fraction": (0.05, 0.95),
    # The consecutive-losing-days halt, and both bounds are load-bearing.
    #
    # The fraction floors at 0.02 because below that ordinary friction trips it
    # -- a day of round trips runs $15-46, which is 3-9% of a $500 float -- and
    # a halt that fires on the cost of trading is a halt an operator clears
    # daily and then stops reading. It ceilings at 0.50 because a day losing
    # half the float has already armed the cumulative halt, so anything above
    # that is unreachable code wearing the name of a safety rule.
    #
    # The day count floors at **2** because 1 would turn this into a permanent
    # version of the daily kill switch: one bad day would stop the desk until a
    # human cleared it, which is a different control with a different remedy and
    # is not what the operator asked for. It ceilings at 30, past which a streak
    # is a drawdown and the other halt has long since fired.
    #
    # Zero is outside both ranges, deliberately, so a shared settings table
    # cannot disable the control. `TBOT_CONSECUTIVE_LOSS_DAYS=0` on the host
    # still does, which is this host speaking about this host.
    "consecutive_loss_day_fraction": (0.02, 0.50),
    "consecutive_loss_days": (2, 30),
    # Decision quality.
    #
    # The floor was 0.50, on the reasoning that "a threshold at or below a coin
    # flip is not a threshold". That conflated two different quantities. This
    # number is not a win rate: it is the product of five factors each at most
    # 1.0 -- conviction, flow, precedent, chart and data quality -- so 0.45 of it
    # does not mean a 45% chance of being right. With good data and flow the
    # quality terms alone multiply to about 0.80, which caps the product well
    # below any win-rate reading of it.
    #
    # 0.30 is the honest floor: below that the product can be cleared with no
    # conviction at all, which would make it not a threshold. The upper bound is
    # unchanged.
    "learning_act_threshold": (0.30, 0.99),
    # The chart path's ceiling once money can move. The effective cap is the
    # lower of this and 0.80 of the acting threshold, so a row here can only
    # ever tighten it -- but a row of 0.0 would silence the chart entirely and a
    # row of 1.0 would read as permission it cannot actually grant, and neither
    # is a setting anyone should be able to write by accident.
    "chart_cap": (0.05, 0.95),
    "min_premium": (0.05, 50.0),
    "max_spread_fraction": (0.005, 0.50),
    # R3's third half (`risk/rules.py:136` and `:164`, both
    # `open_interest >= min_oi`), and the floor is the part that matters.
    #
    # An open interest nobody published arrives here as **0.0**, not as absent.
    # Nasdaq writes ``--`` on 24.6% of 2,293 quoted rows measured 2026-09-19
    # (28.9% on the 2026-09-09 capture); `tbot.data.chain._f` substitutes 0.0
    # and `open_interest_known` records that it did. Measured on the live
    # option-book record of 2026-09-20, 36 of the 533 contracts in the band
    # carry exactly that pair. So a floor of 0 does not merely switch the gate
    # off, it admits the contracts whose liquidity nobody measured -- unknown
    # read as zero and then treated as a pass. 1 is the floor for that reason
    # and no other.
    #
    # The ceiling is measured rather than chosen. Of the 310 contracts on that
    # same book that already clear R3's premium and spread halves, 247 survive
    # at the built-in 200, 17 at 5,000 and 5 at 10,000. Past 5,000 the gate has
    # stopped filtering the chain and started refusing it, which is a halt
    # wearing the name of a rule.
    "min_open_interest": (1, 5_000),
    "max_dte": (0, 365),
    "single_leg_delta_min": (0.01, 0.95),
    # R4's upper edge (`risk/rules.py:199`, `lo <= |delta| <= hi`).
    #
    # It is an absolute delta, so 1.0 is the units' own ceiling and a row above
    # it is not a delta at all. Raising it only ever admits deeper
    # in-the-money contracts, which `max_cost_per_contract` refuses on price
    # long before R4 is asked: of the 533 contracts in the live record of
    # 2026-09-20, 74 clear R3 inside the $250 per-contract cap and the dearest
    # of those is |delta| **0.368**. This ceiling therefore guards the units,
    # not the money.
    #
    # The floor does the work. The cheapest of those 74 sits at |delta| 0.039,
    # so a ceiling under that refuses every single leg the account can buy --
    # and the `single_leg_delta_min` entry in `RELATIONS` cannot catch it,
    # because a row that lowers both keys together keeps `min <= max` true
    # while emptying the band.
    "single_leg_delta_max": (0.05, 1.0),
    # R5's band (`risk/rules.py:215-216`, `lo <= width <= hi` on the strike gap).
    #
    # Both keys floor at 15.0, which is where the measurement stops. What this
    # project has measured is the two ends -- a $2-3 wide spread loses 66% of
    # its maximum profit to bid-ask, a $16-30 wide one loses 4% -- and there is
    # nothing at all between $3 and $16. A row may tighten this band and may
    # not move it into the region where the only evidence is the 66%.
    #
    # The ceilings are the chain's own, measured on the live record of
    # 2026-09-20: the widest vertical whose legs both clear R3 is **110.0**
    # points (the 2026-10-09 and 2026-10-16 calls), against 10.0 on the
    # narrowest expiry. `spread_width_min` ceilings at 110.0 because above it
    # no spread that exists can clear the lower edge and the spread path is
    # silenced by arithmetic; `spread_width_max` ceilings a little above, at
    # 120.0, where the upper edge is inert rather than gating.
    "spread_width_min": (15.0, 110.0),
    "spread_width_max": (15.0, 120.0),
    # **The cost gate, which gates everything.** `required = per_contract *
    # mult` at `risk/rules.py:242`, and the house rule is "a trade whose
    # friction exceeds a tenth of its target is rejected before any other
    # consideration". A tenth was the rule, so 10.0 was the floor and a row could
    # only ask for more.
    #
    # **QUICK-PROFIT, 2026-10-05: the floor is 3.0.** The operator overrode the
    # rule on paper money (multiple 4, a $12 quick-profit tier; CLAUDE.md section 4
    # records it), and the bound has to admit the operator's own value and the way
    # back: 10.0 is still inside, so the rollback is a row and not a deploy. 3.0 and
    # not lower because R6 now takes the SMALLEST of the stated target, the
    # ladder's +50% and the quick-profit tier: at 3.0 the line is $4.00 of friction,
    # and below 3.0 the gate admits a trade that pays more than a third of its aim to
    # the spread. The reasoning below about producers still holds and is why a row
    # may not go lower: all three producers set the target from this same key, so
    # lowering the multiple lowers the target and the threshold it is checked
    # against together, and only the tier keeps R6 a gate.
    #
    # The floor is load-bearing in a way R6 itself cannot see. All three
    # producers of a profit target set it from this same key -- `app.py:2124`,
    # `app.py:2961` and `shadow_learning/compute/signal_desk.py:287`, each
    # `friction * target_friction_multiple` -- so lowering the multiple lowers
    # the target and the threshold it is checked against **together**, and R6
    # goes on passing. Nothing is refused; the trade simply aims at less than
    # ten times its own friction, and at 1.0 it aims at exactly the friction, so
    # a position that reaches its target has broken even.
    #
    # The ceiling is where a target stops being a target. Measured on the live
    # record of 2026-09-20, the 74 contracts clearing R3 inside the $250 cap
    # have a median price of **29.2x** their own bid-ask, so at a multiple of 30
    # the target asks the median affordable contract to more than double before
    # the exit ladder's profit rung can fire. That is not a measured claim about
    # what is reachable -- thirteen recorded round trips is no sample for one --
    # it is the point at which the target exceeds the contract's own price and
    # the position can only ever exit on the clock or the stop.
    #
    # **This key and the next two are declared ONCE, in `config.QUICK_PROFIT_RANGES`,**
    # and the same ranges bound a `TBOT_*` environment line (`config.ENV_RANGES`):
    # the environment path had no bounds, and `TBOT_QUICK_PROFIT_DOLLARS=0.5` loaded
    # while the same value in a row was refused (QUICK-PROFIT-2, F8).
    "target_friction_multiple": QUICK_PROFIT_RANGES["target_friction_multiple"],
    # QUICK-PROFIT (2026-10-05). Dollars per contract, bid minus the price paid, at
    # which a long lot is sold. The floor is the part that matters: the measured round
    # trip is $2.57 of spread plus $0.12 of fees, and a tier below it SELLS AT A LOSS
    # after cost and calls it a profit. $5 clears both with room and is the lowest value
    # the research evidence covers (a +$5 take-profit touched 8 of 11 recorded paths).
    # $40 is the ceiling because above it the tier is a slower +50% target on every
    # contract this account can afford (median entry cost $98), and the switch for
    # that is `quick_profit_enabled`, not a larger number.
    "quick_profit_dollars": QUICK_PROFIT_RANGES["quick_profit_dollars"],
    # FRIDAY-MODE (19 Oct 2026): the share of the price paid that sets the take-profit above its
    # $12 floor, and the chain fetch's warm band. Declared once, in `config.FRIDAY_RANGES`, and the
    # same ranges bound a `TBOT_*` line. Zero is INSIDE the fraction's range and is the rollback;
    # a tenth is the most (above it the "quick" profit is a slow target on every contract).
    "quick_profit_fraction": FRIDAY_RANGES["quick_profit_fraction"],
    "chain_warm_max_dte": FRIDAY_RANGES["chain_warm_max_dte"],
    # The ladder's TIME rung, in trading hours. 2.0 was the shipped value until
    # 2026-10-05 and must stay inside the range, because writing 2.0 into a row is the
    # rollback. 4.0 is `ExitRules.max_hold_hours_ceiling`: a TIME limit above the
    # ceiling would be a limit the hold extension can never pass. 0.5 is the floor
    # because below half an hour the round trip is paid for a hold shorter than the
    # evidence ever looked at (the exits replay's shortest cap was 30 minutes).
    "max_hold_hours": QUICK_PROFIT_RANGES["max_hold_hours"],
    # How long a contract sold for a quick profit is kept out of the entry loop, in trading
    # minutes. Five is the floor so a row cannot make the buy-back-in-the-same-tick the
    # default again; 120 is the hold horizon, past which it would be a day-long ban.
    "reentry_after_profit_cooloff_minutes": QUICK_PROFIT_RANGES[
        "reentry_after_profit_cooloff_minutes"],
    # STACK-1 / DYN-LITE (13 Oct 2026): the stop dial and the loser cut's two numbers, declared
    # ONCE in `config.DYN_LITE_RANGES` and read by both doors (this table and a TBOT_* line), as
    # the three above are. The stop's upper end is 0.50, the ladder's own stop, so that the way
    # back is a legal value and nothing above it is a tighter stop.
    "stop_fraction": DYN_LITE_RANGES["stop_fraction"],
    "loser_cut_minutes": DYN_LITE_RANGES["loser_cut_minutes"],
    "loser_cut_reach_dollars": DYN_LITE_RANGES["loser_cut_reach_dollars"],
    # PROFIT-TURN (13 Oct 2026): the give-back rung's gate, declared ONCE in
    # `config.GIVEBACK_RANGES` and read by both doors. Under $3 the contract's own spread noise
    # arms the rung; above $12 the quick-profit tier has already sold the lot. $5, the D7P5
    # arm's frozen value, is inside.
    "giveback_gate_dollars": GIVEBACK_RANGES["giveback_gate_dollars"],
    # The share of the peak gain a bid must give back to be sold, declared in the same place.
    "giveback_fraction": GIVEBACK_RANGES["giveback_fraction"],
    # EXIT-FILL (13 Oct 2026): how an exit is OFFERED, declared ONCE in `config.EXIT_FILL_RANGES`
    # and read by both doors. Zero is inside both (the limit at the printed bid, no retry: the
    # rollback and what a prod profile runs). Ten ticks is $0.10, 15% of a $0.67 contract, where
    # the 85% floor starts to bind; two retries because each spends up to 8 s of a 30 s cycle.
    "exit_first_concession_ticks": EXIT_FILL_RANGES["exit_first_concession_ticks"],
    "exit_retry_max_in_cycle": EXIT_FILL_RANGES["exit_retry_max_in_cycle"],
    # DECAY-HORIZON (13 Oct 2026): the hold the two entry decay filters price a contract
    # against, declared ONCE in `config.ENTRY_DECAY_RANGES` and read by both doors. 0.5 to 4.0
    # is a ceiling of 260% down to 32.5% of premium a day. 2.0 (the prod value and the way
    # back) is inside, so writing it into a row is a legal rollback.
    "entry_decay_horizon_hours": ENTRY_DECAY_RANGES["entry_decay_horizon_hours"],
    # DRIVE-NEXT-BEST (13 Oct 2026): how many volatility points over realised an expiry may be
    # before the opening drive skips it as rich, declared ONCE in `config.RICH_BAND_RANGES` and
    # read by both doors. 0.05 (the shared FAIR_BAND, the way back and what prod runs) to
    # 0.25; the paper default is 0.09. Refused, not clamped, outside it: a row of 0.30 would be
    # a surface the drive should not be buying, and a row below 0.05 would read as the shared
    # line anyway.
    "opening_drive_rich_premium_max": RICH_BAND_RANGES["opening_drive_rich_premium_max"],
    # CHART-GATE (13 Oct 2026): the four numbers of the drive's chart-agreement gate, declared
    # ONCE in `config.CHART_GATE_RANGES` and read by both doors. The RSI ends are not "off"
    # switches (a ceiling of 100 would end term (c) silently; `chart_gate_enabled` is the
    # switch), the EMA period is 5 to 60 five-minute bars, and the faster re-entry gap is 5 to
    # 60 minutes with 30 (the old gap, what prod runs) inside so the way back is legal.
    "chart_gate_rsi_ceiling": CHART_GATE_RANGES["chart_gate_rsi_ceiling"],
    "chart_gate_rsi_floor": CHART_GATE_RANGES["chart_gate_rsi_floor"],
    "chart_gate_ema_period": CHART_GATE_RANGES["chart_gate_ema_period"],
    "drive_refire_gap_chart_agrees_min": CHART_GATE_RANGES["drive_refire_gap_chart_agrees_min"],
    # The re-fire's second condition, declared at last (it was read since 15 Sep and reachable
    # by no row), and its paper-only chart-agrees value. Fractions of the open, like
    # `opening_drive_move_threshold` above: 0.0005 is 0.05%.
    "drive_refire_min_move_change": CHART_GATE_RANGES["drive_refire_min_move_change"],
    "drive_refire_min_move_change_when_chart_agrees": CHART_GATE_RANGES[
        "drive_refire_min_move_change_when_chart_agrees"],
    # MACD-RSI (18 Oct 2026): the operator's reversal rule on paper. Every dial is declared ONCE in
    # `config.MACD_RSI_RANGES` and read by both doors (and by `shadow_learning.compute.macd_rsi._PARAM_RANGES`,
    # which a test holds equal). The RSI lines cannot cross and neither is an "off" switch; the
    # window ends stay inside the 16:00 session; the cool-off is 0 (none) to 120 minutes; the
    # take-profit target is $20 to $40 a contract around the operator's $30 to $40; the minimum
    # days to expiry is a whole number of calendar days, 0 to 30. The fire count below is a whole
    # number, as the drive's is, from 1 to 15, and 1 is its floor: zero should say "off" in
    # `macd_rsi_enabled`, where it is visible as a switch.
    "macd_rsi_rsi_low": MACD_RSI_RANGES["macd_rsi_rsi_low"],
    "macd_rsi_rsi_high": MACD_RSI_RANGES["macd_rsi_rsi_high"],
    "macd_rsi_rsi_exit": MACD_RSI_RANGES["macd_rsi_rsi_exit"],
    "macd_rsi_adx_flat": MACD_RSI_RANGES["macd_rsi_adx_flat"],
    "macd_rsi_first_signal_min": MACD_RSI_RANGES["macd_rsi_first_signal_min"],
    "macd_rsi_last_signal_min": MACD_RSI_RANGES["macd_rsi_last_signal_min"],
    "macd_rsi_cooloff_min": MACD_RSI_RANGES["macd_rsi_cooloff_min"],
    "macd_rsi_take_profit_dollars": MACD_RSI_RANGES["macd_rsi_take_profit_dollars"],
    "macd_rsi_min_dte": MACD_RSI_RANGES["macd_rsi_min_dte"],
    "macd_rsi_max_fires_per_day": (1, 15),
    # signal_desk's own tunable signals (LLM-CONSOLE, 13 Nov 2026): declared ONCE in
    # `config.SIGNAL_DESK_RANGES` and read by both doors, the same pattern as MACD-RSI above.
    "signal_desk_mean_reversion_rsi_low": SIGNAL_DESK_RANGES["signal_desk_mean_reversion_rsi_low"],
    "signal_desk_mean_reversion_rsi_high": SIGNAL_DESK_RANGES["signal_desk_mean_reversion_rsi_high"],
    "signal_desk_macd_cross_floor": SIGNAL_DESK_RANGES["signal_desk_macd_cross_floor"],
    "signal_desk_shadow_act_threshold": SIGNAL_DESK_RANGES["signal_desk_shadow_act_threshold"],
    # LONG-TERM (27 Oct 2026): the operator's long-term strategy on paper. Every numeric dial is
    # declared ONCE in `config.LONG_TERM_RANGES` and read by both doors (and by
    # `paper_trading.compute.long_term._RANGES`, which a test holds equal). The fire count is a whole number,
    # as the drive's and MACD/RSI's are, from 1 to 10 (widened from 1-5 on 5 Nov 2026,
    # LONG-TERM-FIRES-10 -- see CLAUDE.md section 4); `long_term_enabled` is the switch (no
    # bound here, as `macd_rsi_enabled` has none).
    "long_term_capital_dollars": LONG_TERM_RANGES["long_term_capital_dollars"],
    "long_term_max_cost_per_contract": LONG_TERM_RANGES["long_term_max_cost_per_contract"],
    "long_term_min_dte": LONG_TERM_RANGES["long_term_min_dte"],
    "long_term_target_dte": LONG_TERM_RANGES["long_term_target_dte"],
    "long_term_max_dte": LONG_TERM_RANGES["long_term_max_dte"],
    "long_term_take_profit_fraction": LONG_TERM_RANGES["long_term_take_profit_fraction"],
    "long_term_stop_fraction": LONG_TERM_RANGES["long_term_stop_fraction"],
    "long_term_max_hold_days": LONG_TERM_RANGES["long_term_max_hold_days"],
    "long_term_event_flatten_lead_days": LONG_TERM_RANGES["long_term_event_flatten_lead_days"],
    "long_term_max_fires_per_day": (1, 10),
    # LONG-TERM-PROFIT-FLOOR (24 Nov 2026): the arm and the level, declared once in `config.LONG_TERM_RANGES`; the
    # level must stay below the arm (`RELATIONS`). `long_term_profit_floor_enabled` is the switch (no bound).
    "long_term_profit_floor_arm": LONG_TERM_RANGES["long_term_profit_floor_arm"],
    "long_term_profit_floor_level": LONG_TERM_RANGES["long_term_profit_floor_level"],
    "long_term_profit_floor_pause_min": LONG_TERM_RANGES["long_term_profit_floor_pause_min"],
    # LONG-TERM-STOP-COUNT (24 Nov 2026): both ship at 0 (off). The count is a whole number (the type of its default), the pause a number.
    "long_term_max_stops_per_day": LONG_TERM_RANGES["long_term_max_stops_per_day"],
    "long_term_pause_after_stop_min": LONG_TERM_RANGES["long_term_pause_after_stop_min"],
    # LONG-TERM-FIRST-ENTRY and LONG-TERM-STOP-2READINGS (27 Nov 2026): the first-buy minutes (1.0 is the rollback: R23 refuses nothing) and the hard
    # line of the second-reading stop (above the stop; a hard line at or under the stop is read by the rule itself as OFF, never refused here:
    # a relation would refuse his stop row). `long_term_stop_second_reading` is the switch (no bound).
    "long_term_first_entry_min": LONG_TERM_RANGES["long_term_first_entry_min"],
    "long_term_stop_hard_fraction": LONG_TERM_RANGES["long_term_stop_hard_fraction"],
    # MACD/RSI pages (19 Oct 2026): the record-only watcher's numbers, declared once in
    # `config.MACD_RSI_WATCH_RANGES` and read by both doors. A per-symbol dial of 0 means "use
    # TSLA's"; see that dict's docstring.
    "macd_rsi_watch_target_bp": MACD_RSI_WATCH_RANGES["macd_rsi_watch_target_bp"],
    "macd_rsi_watch_stop_bp": MACD_RSI_WATCH_RANGES["macd_rsi_watch_stop_bp"],
    "macd_rsi_watch_cooloff_min": MACD_RSI_WATCH_RANGES["macd_rsi_watch_cooloff_min"],
    "macd_rsi_spy_rsi_low": MACD_RSI_WATCH_RANGES["macd_rsi_spy_rsi_low"],
    "macd_rsi_spy_rsi_high": MACD_RSI_WATCH_RANGES["macd_rsi_spy_rsi_high"],
    "macd_rsi_spy_rsi_exit": MACD_RSI_WATCH_RANGES["macd_rsi_spy_rsi_exit"],
    "macd_rsi_spy_adx_flat": MACD_RSI_WATCH_RANGES["macd_rsi_spy_adx_flat"],
    "macd_rsi_spy_first_signal_min": MACD_RSI_WATCH_RANGES["macd_rsi_spy_first_signal_min"],
    "macd_rsi_spy_last_signal_min": MACD_RSI_WATCH_RANGES["macd_rsi_spy_last_signal_min"],
    "macd_rsi_qqq_rsi_low": MACD_RSI_WATCH_RANGES["macd_rsi_qqq_rsi_low"],
    "macd_rsi_qqq_rsi_high": MACD_RSI_WATCH_RANGES["macd_rsi_qqq_rsi_high"],
    "macd_rsi_qqq_rsi_exit": MACD_RSI_WATCH_RANGES["macd_rsi_qqq_rsi_exit"],
    "macd_rsi_qqq_adx_flat": MACD_RSI_WATCH_RANGES["macd_rsi_qqq_adx_flat"],
    "macd_rsi_qqq_first_signal_min": MACD_RSI_WATCH_RANGES["macd_rsi_qqq_first_signal_min"],
    "macd_rsi_qqq_last_signal_min": MACD_RSI_WATCH_RANGES["macd_rsi_qqq_last_signal_min"],
    # The opening drive, which is the proposer that actually trades. Eight of
    # the thirteen round trips in the recorded book came from it and none came
    # from the news path, so these seven keys were the only editable numbers on
    # the live money path with no bound at all: `apply_overlay` accepts any
    # number for a key that is not listed here, and a settings row is obeyed
    # silently.
    #
    # **`opening_drive_first_entry_min` floors at 1.0 -- one bar -- and no
    # longer at 15.0.** The 15.0 was `opening_drive_start_min`'s floor, there
    # because that setting was coupled to `ASSUMED_DELAY_S` by arithmetic and
    # by nothing else. The chain the proposal is priced from was 900s behind, so
    # at open+16 the freshest content is stamped one minute after the bell and
    # at open+14 one minute *before* it, which is the previous session's book
    # wearing today's timestamp. Measured, not argued: all nine opening-window
    # Nasdaq books in the recorded store were 100.0% identical -- mid for mid,
    # on 20-34 shared contracts -- to the previous session's last book, while
    # the very next book after open+15m was 0.0% identical on 538-558.
    #
    # The real protection was always the point-in-time fact that the book in
    # hand was captured after the bell, and a bound on a settings row can only
    # state it as a number of minutes. It is now checked where the book is in
    # hand: `opening_drive.book_refusal`, called by `select_contract`, reads the
    # book's own capture time for a source that stamps it (Webull) and refuses
    # a book captured before the official open or with no capture time; for a
    # source whose age is only assumed it applies the same 900 s arithmetic the
    # floor of 15 stated, so the old protection is not weakened for those.
    # `test_a_source_whose_age_is_only_assumed_keeps_the_fifteen_minute_floor`
    # holds that line.
    #
    # 1.0 is the floor because the first final one-minute bar (09:30) closes at
    # 09:31:00; a start earlier than that has no closed print to read, and the
    # drive would refuse on "no bar stamped at the official open" anyway.
    #
    # The ceiling is 60.0 because a "drive" that starts an hour after the open
    # is not the strategy this was measured as; the operator wanting a later
    # entry wants a different proposer. 16.0 restores 09:46, but it must be set
    # where a row cannot outrank it: `TBOT_OPENING_DRIVE_FIRST_ENTRY_MIN=16.0` in
    # the service environment, or the settings row itself. Editing the default in
    # `config.py` alone does nothing once `seed` has written the row (a row
    # outranks a default); see the comment on the key there.
    "opening_drive_first_entry_min": (1.0, 60.0),
    # The end of the window, in minutes after the same official open. 390 is
    # 16:00 ET, the close itself, past which the window cannot mean anything.
    # The floor is 16.0, which is the old window's first minute (09:46): the
    # end can never be placed inside the first fifteen minutes by a row.
    #
    # **That is the whole of what this scalar range says.** It was written here
    # as "so a row cannot put the end at or below the start", and it cannot do
    # that: two independent ranges have no way to express a relation between
    # their keys. `{"opening_drive_first_entry_min": 60.0, "opening_drive_end_min":
    # 17.0}` satisfies both bounds, and `read_drive` then tests
    # `start <= local < end` on an empty interval that never fires and logs
    # nothing anyone would read as a fault. :data:`RELATIONS` is the mechanism
    # that actually refuses it; this bound is only the two endpoints.
    "opening_drive_end_min": (16.0, 390.0),
    # How old the bar the entry is measured from may be. 900 is the same
    # delay again: a bar older than the chain's own lag is not a reading of
    # this session. One minute is the floor because that is one bar, and a
    # threshold below the sampling interval refuses every cycle.
    "opening_drive_max_bar_age_s": (60.0, 900.0),
    # The share of the desk's per-contract cap this proposer may spend. The
    # risk engine's own caps still apply above this (R2 refuses any order above
    # 25% of the float), and the floor keeps a row from silencing the strategy
    # with a budget no contract can fit inside.
    #
    # **The ceiling is 1.0 and the check below is inclusive, so 1.0 is allowed.**
    # That is the whole of the share: the drive may spend up to the desk's cap
    # and never more, and `opening_drive.lab_budget` caps the share at 1.0 in
    # code as well, so an environment value above it cannot loosen anything
    # either. Until 2026-10-01 this key was `opening_drive_max_cost_fraction`
    # with a ceiling of 0.99, there to keep `lab_budget(config) < desk`; the
    # operator approved the full cap, those two strict-inequality tests were
    # rewritten to `<=`, and the new name is what lets the new default reach the
    # running bot (a settings row outranks a default, and the old key's live row
    # is 0.5).
    "opening_drive_budget_share": (0.05, 1.0),
    # Entries per session. One is the strategy as designed and measured; the
    # ceiling is the operator's own all-day paper setting with room above it,
    # and zero is outside the range because a row that means "off" should say
    # so in `opening_drive_enabled`, where it is visible as a switch rather
    # than as an arithmetic accident.
    "opening_drive_max_fires_per_day": (1, 20),
    # How many ranked candidates a cycle records as shadow rows (`learning.shadow`), and how many
    # contracts the record-only counterfactual recorder stages when the drive fires and buys
    # nothing (LEARN-RICH-SHADOW). Read on the proposer's path (app.py), so it has a bound like
    # every other number there: a row of 10 ** 6 would stage a million rows a cycle. Zero is
    # inside the range on purpose, because the recorders already read n <= 0 as "record nothing".
    "shadow_loop_top_n": (0, 20),
    # The move that counts as a drive, as a fraction of the official open.
    # 0.0005 is about $0.18 on a $360 underlying -- below the tick-level noise
    # the threshold exists to reject -- and 0.05 is a 5% gap, past which the
    # day is a news event and not an opening-range breakout.
    "opening_drive_move_threshold": DRIVE_TRIGGER_RANGES["opening_drive_move_threshold"],
    # The TIME half of the re-fire guard (`opening_drive.py:656` into
    # `OpeningDriveLog.blocked`), and **zero switches it off rather than
    # loosening it**. `blocked` tests `min_gap_min > 0` before it measures
    # anything, so a row of 0.0 deletes the condition instead of shortening it
    # and leaves only the MOVE half to tell a new signal from the same one
    # re-read. That is the 2026-09-15 defect with its guard removed:
    # consecutive one-minute cycles firing on a single reading, which is the
    # first trade in double size and not a second observation.
    #
    # It was also the key a name prefix could not see. Six `opening_drive_*`
    # keys were bounded together and this one was not, because it is spelled
    # `drive_`; it is read on the same line of the same function as two of
    # them.
    #
    # 1.0 is the floor because the drive is measured from a one-minute bar --
    # `opening_drive_max_bar_age_s` floors at 60.0 "because that is one bar" --
    # so below a minute two fires can come from the same bar. 375.0 is the
    # ceiling, set when the widest window these bounds permitted was 375
    # (`opening_drive_end_min`'s ceiling of 390 less the old start's floor of
    # 15); above the widest window a second fire is arithmetically impossible,
    # so the key would silently mean `opening_drive_max_fires_per_day = 1`
    # written where nobody would look for it. The widest window is now 389
    # (390 less `opening_drive_first_entry_min`'s floor of 1) and the ceiling is
    # deliberately left where it was: a longer gap is the safer direction, so it
    # guards meaning rather than money, and a bound is not widened because a
    # neighbour moved.
    "drive_refire_min_gap_min": DRIVE_TRIGGER_RANGES["drive_refire_min_gap_min"],
    # The signal desk's own re-fire gap (DRIVE-TRIGGER): the same floor, for the same reason.
    "signal_desk_refire_min_gap_min": DRIVE_TRIGGER_RANGES["signal_desk_refire_min_gap_min"],
    # Freshness. Beyond these the data is not what the gates assume it is.
    "max_chain_staleness_s": (30, 7_200),
    "max_underlying_staleness_s": (5, 3_600),
    "cycle_seconds": (5, 3_600),
    # HELD-WATCH-A (13 Oct 2026): the held-position watch's cadence and its own request ceiling,
    # declared ONCE in `config.HELD_WATCH_RANGES` and read by both doors. The mode is a text key and
    # lives in FORMATS. A row cannot make the watch ask faster than two seconds or spend more than
    # 24 of the endpoint's 48-request window; the reservation rule is tighter than either.
    "held_watch_seconds": HELD_WATCH_RANGES["held_watch_seconds"],
    "held_watch_max_requests_per_60s": HELD_WATCH_RANGES["held_watch_max_requests_per_60s"],
    # The news stage's share of ingest. The upper bound is arithmetic, not
    # taste: ingest is budgeted at 15s (`Engine.ingest_deadline_s`) and the
    # chain is fetched first, so a row setting this above 15 would be obeyed
    # silently and would put the stage back outside the budget it exists to fit
    # inside. The floor is one second, below which a feed on a healthy
    # connection would be cut off mid-body every cycle.
    "news_stage_deadline_s": (1.0, 15.0),
    # Sockets and threads, not politeness -- the per-host floor is enforced by
    # the fetcher whatever this says. One means the feeds are polled one after
    # another again, which is the escape hatch back to the old behaviour; the
    # ceiling is twice the number of feeds that exist.
    "news_max_concurrency": (1, 32),
    # How rarely one spot source may be asked. The upper bound is arithmetic,
    # not taste: a source's reading must still be young enough to vote when its
    # next turn comes, and `tbot.data.spot.MAX_READING_AGE_S` is 300s against a
    # worst gap of `interval + N x cycle_seconds`, which at two sources on a
    # 60-second loop leaves 300 - 120 = 180. Past that a gated source ages out
    # of the vote between its own turns, the spot stops being corroborated, and
    # the mark correction silently switches itself off. The floor is one cycle,
    # below which the rotation already asks no more often anyway.
    "spot_poll_min_interval_s": (60.0, 180.0),
    "expiry_close_before_end_min": (1.0, 240.0),
    # The model layer, bounded because the loop has to fit around it. A row
    # setting the timeout to 600 would be obeyed silently and would stop the
    # bot: measured 2026-09-08, one free model answered in 167 seconds inside a
    # 60-second cycle. The upper bounds are below the cycle, not opinions.
    "llm_timeout_s": (1, 30),
    "llm_cycle_budget_s": (1.0, 45.0),
    "llm_daily_call_cap": (0, 1_000),
    "llm_spend_ceiling_usd": (0.0, 50.0),
    # The grading horizon (`app.py:1013` into
    # `signal_reading.record_reading`). Zero is not a short horizon, it is no
    # grading at all: `due_readings` wants `resolve_after <= now` AND
    # `resolve_after > now - horizon` (`stale_cutoff`, with
    # `GRADE_TOLERANCE_MULTIPLE = 1.0`), so the window in which a reading may
    # be graded is exactly `horizon` wide and at 0.0 the two halves cannot both
    # hold. Every reading would then be closed out unscored by
    # `expire_stale_readings`, which is the whole measurement apparatus
    # switched off by an arithmetic accident. 1.0 is one cycle at the shipped
    # 60-second cadence, and a window narrower than a cycle can close between
    # two of them.
    #
    # 390.0 is the regular session. A reading whose `resolve_after` falls after
    # the bot has stopped for the day is expired unscored, so a horizon past
    # the session grades nothing at all; and `score_by_tag` counts only
    # readings a horizon apart as independent, so at 390 a tag earns one
    # independent observation a session against this project's floor of thirty.
    "signal_grading_horizon_min": (1.0, 390.0),
    # The per-contract research record (`option_book._in_band`). It writes
    # nothing the trading loop reads, so these three are bounded for a smaller
    # reason than everything above: a row that poisons the record or floods the
    # disk is obeyed in exactly the same silence as one that moves money.
    #
    # The delta floor is the reader's own requirement rather than a preference.
    # `nasdaq_chain.py:633` and `yahoo_chain.py:121` both write
    # `delta = gamma = theta = vega = 0.0` when the implied-vol solve fails, so
    # `lo <= abs(delta)` at lo = 0 fills the record with rows whose delta
    # nobody computed. 0.01 is the smallest bound that excludes exactly 0.0.
    # 1.0 is delta's own ceiling on both keys: a row above it is not a delta.
    #
    # Narrowing the band deliberately stays allowed -- the record is measured
    # at 6.34 MB a session and `config.py` tells an operator who wants a
    # smaller file that these three keys are how -- so nothing here ties the
    # record to the traded band. `RELATIONS` only keeps the pair in order.
    "option_book_min_abs_delta": (0.01, 1.0),
    "option_book_max_abs_delta": (0.01, 1.0),
    # Days to expiry, inclusive (`days < 0 or days > max_dte`). 0 is legal and
    # means a record of same-day expiries only, which TSLA lists on most
    # sessions; a negative row would reject every contract and leave an empty
    # record that looks like a working one, and that is what the floor
    # excludes. 365 is `max_dte`'s own ceiling: the record exists to surround
    # the traded universe, and recording beyond where the rules could ever
    # reach answers no question the record will be asked.
    "option_book_max_dte": (0, 365),
    # The host-sleep guard's limit (`ops/hostclock.py`). Both ends are meanings
    # rather than taste: under five seconds ordinary clock slew across a long
    # cycle could trip it and the bot would refuse healthy orders; over five
    # minutes it is the watchdog's own timeout and the guard no longer guards
    # anything a person would call a stall. A row outside the range is refused,
    # so a settings typo cannot switch the guard off.
    "host_sleep_gap_s": (5.0, 300.0),
    # The host-cadence guard (`ops/cadence.py`). 1.5 periods is the floor because
    # the slowest healthy gap measured since 21 Sep (72 s on a 60 s cadence) is 1.2
    # and 7 of 8,910 gaps before it passed 90 s; above 10 periods the warn line
    # would not speak before the session is gone. `asleep` is 2 minutes to an hour:
    # under two minutes an ordinary slow cycle would read as a sleeping host, over
    # an hour it is a lost session by the time it speaks. A row outside a range is
    # refused, so a settings typo cannot silence the guard.
    "cadence_late_factor": (1.5, 10.0),
    "cadence_act_factor": (1.5, 10.0),
    "cadence_asleep_s": (120.0, 3_600.0),
}
"""Hard ranges no configuration row may leave.

A value outside one is refused and logged, never clamped: clamping would let a
request for half the account appear in the log as though a quarter had been
asked for, which is the sort of quiet accommodation that makes a limit
meaningless.

Every entry here is a range on **one** key considered alone. Where a rule needs
two keys to stand in an order, that lives in :data:`RELATIONS`; a comment here
claiming otherwise has been wrong once already.
"""

RELATIONS: tuple[tuple[str, str, bool, str], ...] = (
    # (lower key, upper key, must the order be STRICT, what breaks if it is not)
    ("opening_drive_first_entry_min", "opening_drive_end_min", True,
     "`read_drive` tests `start <= local < end`, so an end at or below the "
     "start is an empty window: the drive never fires and logs nothing anyone "
     "would read as a fault"),
    ("single_leg_delta_min", "single_leg_delta_max", False,
     "R4 tests `lo <= |delta| <= hi`, so a maximum below the minimum refuses "
     "every single leg and silences the only path that has traded"),
    ("spread_width_min", "spread_width_max", False,
     "R5 tests `lo <= width <= hi`, so a maximum below the minimum refuses "
     "every debit spread"),
    ("option_book_min_abs_delta", "option_book_max_abs_delta", False,
     "`option_book._in_band` tests `lo <= |delta| <= hi`, so a maximum below "
     "the minimum records nothing while reporting that recording is on"),
    ("long_term_profit_floor_level", "long_term_profit_floor_arm", True,
     "the profit floor sells an armed lot at a bid at or below the level, and a lot is armed at a bid at or above the "
     "arm: a level at or above the arm would sell a lot in the cycle that armed it, which is not the rule (the reader "
     "switches the floor off rather than guess)"),
)
"""Pairs of keys whose ORDER is part of the rule, which a range cannot say.

:data:`BOUNDS` holds one independent range per key, and independent ranges
cannot express a relation between two of them. The comment on
``opening_drive_end_min`` claimed for a while that its floor of 16.0 stopped a
row putting the end at or below the start; it did not, and could not.
``{"opening_drive_first_entry_min": 60.0, "opening_drive_end_min": 17.0}`` satisfies
both ranges, is accepted by every type and bound check, and yields a window
``read_drive`` can never be inside -- a strategy switched off by arithmetic,
with nothing in any log to say so.

Each row is ``(lower, upper, strict, why)``. ``strict`` is ``True`` only where
the reader's own comparison makes equality empty: ``start <= local < end`` is
empty at ``start == end``, while ``lo <= x <= hi`` at ``lo == hi`` is a band of
exactly one value, which is degenerate but not silent.

Checked against the configuration the row is about to join, so a row that moves
only one half is judged against the value standing for the other. Only keys the
overlay actually offered are refused -- the built-in configuration is not this
function's to reject -- and when a row is offered for both halves both are
refused, because nothing here can tell which of the two was the mistake.

The scope is a settings row, the same as every bound above. A ``TBOT_*``
variable on this host does not pass through here, by design: that is this host
speaking about this host, and ``config_sync.apply_overlay`` lets it win.
"""


def _is_number(value: Any) -> bool:
    """A real number. ``bool`` is a subclass of ``int`` and is not one."""
    return isinstance(value, (int, float)) and not isinstance(value, bool)


def _check_relations(accepted: dict[str, Any], defaults: dict[str, Any],
                     complaints: list[str]) -> None:
    """Refuse rows that pass every range and still break an ordering.

    ``accepted`` is mutated: a key that loses is removed from it, so the value
    standing before the table spoke is what the bot goes on using. Runs after
    the per-key checks, because a value already refused for its type or its
    range must not then be compared with anything.
    """
    for lower, upper, strict, why in RELATIONS:
        lo = accepted.get(lower, defaults.get(lower))
        hi = accepted.get(upper, defaults.get(upper))
        if not _is_number(lo) or not _is_number(hi):
            continue
        if (lo < hi) if strict else (lo <= hi):
            continue
        values = {lower: lo, upper: hi}
        offered = [k for k in (lower, upper) if k in accepted]
        standing = [k for k in (lower, upper) if k not in accepted]
        if not offered:
            # Both halves come from the configuration already in hand. That is
            # a fault, but not one a settings row caused and not one this
            # function may fix by discarding the operator's configuration.
            continue
        for key in offered:
            del accepted[key]
        # A strict relation is broken by equality too, so the two cases do not
        # describe the same thing and the complaint must not say they do.
        order = "at or below" if strict else "below"
        # Said only when it happened. A warning that explains a thing the
        # reader is not looking at is how a warning stops being read.
        both = ("; both halves are refused because nothing here can tell "
                "which of the two was the mistake" if standing == [] else
                f"; {standing[0]}={values[standing[0]]} is the value already "
                f"standing, which no row offered")
        complaints.append(
            f"{', '.join(offered)}: refused because {lower}={lo} leaves "
            f"{upper}={hi} {order} it -- {why}. Refused rather than "
            f"clamped{both}")


def validate_overlay(overlay: dict[str, Any], defaults: dict[str, Any],
                     ) -> tuple[dict[str, Any], list[str]]:
    """Keep the rows that are safe to believe. Report the rest.

    Returns ``(accepted, complaints)``. Nothing raises: a malformed settings
    table must degrade to the previous configuration, not stop the bot.

    Three checks in order -- type, then the key's own range in :data:`BOUNDS`,
    then the orderings in :data:`RELATIONS` that no single range can state.
    The last one runs over what survived the first two and is judged against
    ``defaults``, so a row that moves only one half of a pair is compared with
    the value standing for the other.
    """
    accepted: dict[str, Any] = {}
    complaints: list[str] = []

    for key, value in overlay.items():
        if key in NEVER_SHARED:
            complaints.append(
                f"{key}: never read from the settings table -- it is a path, a "
                f"credential, or a mode flag")
            continue
        if key not in defaults:
            complaints.append(
                f"{key}: no such setting; nothing reads it, so it would appear "
                f"to work and do nothing")
            continue
        if key in HOST_ONLY:
            complaints.append(
                f"{key}: its reader takes this host's configuration and never "
                f"the settings table, so a row would be logged as winning and "
                f"change nothing; set TBOT_{key.upper()} on the host instead")
            continue
        if key in NOT_YET_READ:
            # Same reason as the line above, one step later: the key exists in
            # DEFAULTS but no part of the system consults it, so a row here
            # would put a value into the overlay that changes nothing. Rows
            # written by an earlier build are refused rather than obeyed.
            complaints.append(
                f"{key}: declared but not yet honoured; nothing reads it, so "
                f"setting it would appear to work and do nothing")
            continue

        want = type(defaults[key])
        # bool before int: bool is a subclass of int, and a True arriving for a
        # numeric setting would otherwise pass as 1.
        if isinstance(defaults[key], bool):
            if not isinstance(value, bool):
                complaints.append(f"{key}: expected a boolean, got {type(value).__name__}")
                continue
        elif isinstance(defaults[key], (int, float)):
            if isinstance(value, bool) or not isinstance(value, (int, float)):
                complaints.append(
                    f"{key}: expected a number, got {type(value).__name__} "
                    f"({value!r})")
                continue
            # A count is a count. `max_concurrent_positions = 2.5` was accepted:
            # live R15 tests `open >= 2.5` and allows three while the replay
            # truncates to two. `3.0` is still a whole number an editor may
            # write, so it is taken -- as the int the reader expects -- and
            # NaN and infinity fail `is_integer` and are refused with 2.5.
            if want is int and isinstance(value, float):
                if not value.is_integer():
                    complaints.append(
                        f"{key}: expected a whole number, got {value!r}; "
                        f"refused rather than rounded")
                    continue
                value = int(value)
        elif not isinstance(value, want):
            complaints.append(
                f"{key}: expected {want.__name__}, got {type(value).__name__}")
            continue
        elif key in FORMATS and not (isinstance(value, str)
                                     and FORMATS[key][0](value)):
            complaints.append(
                f"{key}: {value!r} is not {FORMATS[key][1]}; refused rather "
                f"than guessed at")
            continue

        if key in BOUNDS:
            lo, hi = BOUNDS[key]
            if not (lo <= value <= hi):
                complaints.append(
                    f"{key}: {value} is outside the safe range {lo} to {hi}; "
                    f"refused rather than clamped")
                continue

        accepted[key] = value

    _check_relations(accepted, defaults, complaints)
    return accepted, complaints


_JSON_KIND = {"list": "list", "int": "number", "float": "number", "str": "string", "bool": "boolean", "NoneType": "null"}
"""How the WARNING of :meth:`ConfigTable._from_cache` names a JSON value that is not an object (the JSON word, not Python's)."""


@dataclass
class ConfigTable:
    """Settings read from Postgres, cached locally, checked before use."""

    mirror: Any = None
    cache_path: Path | None = None
    complaints: list[str] = field(default_factory=list)
    _watch: _SourceWatch = field(default_factory=_SourceWatch, init=False, repr=False, compare=False)
    """Where this table's loads came from (CACHE-BOOT-WARNING): written by :meth:`load`, read by :meth:`status`."""

    TABLE = "bot_config"
    DDL = """
        CREATE TABLE IF NOT EXISTS bot_config (
            key         TEXT PRIMARY KEY,
            value_json  TEXT NOT NULL,
            category    TEXT NOT NULL DEFAULT 'general',
            note        TEXT,
            updated_at  TEXT NOT NULL
        )
    """

    def ensure(self, defaults: dict[str, Any] | None = None) -> bool:
        if self.mirror is None or not getattr(self.mirror, "enabled", False):
            return False
        if not self.mirror.apply_schema(self.DDL):
            return False
        self.purge_excluded(defaults)
        return True

    def purge_excluded(self, defaults: dict[str, Any] | None = None) -> int:
        """Delete rows an older version left behind: excluded keys, and dead ones.

        Refusing to *read* a path or a credential leaves it inert but still
        sitting in the table, and for a credential inert is not the same as
        gone. This ran for real: an earlier build seeded every key, so
        `sqlite_path`, `data_dir` and `dry_run` were in the table before the
        exclusion existed.

        Keys that no longer exist in ``defaults`` go too. A setting that was
        renamed or removed leaves a row nothing reads, and every start then logs
        it refused -- which trains the reader to ignore a warning that exists to
        be read. Seen live: `llm_cycle_budget_s` was refused on every cycle long
        after the key had gone. The project's own config audit already refuses to
        let a *pending* list keep stale entries, for exactly this reason; the
        table deserves the same.
        """
        if self.mirror is None or not getattr(self.mirror, "connect", None):
            return 0
        if not self.mirror.connect():
            return 0
        # `NOT_YET_READ` goes too: an earlier build seeded eleven keys nothing
        # consults, and leaving them in the table means the operator keeps being
        # shown controls that do nothing. They come back the moment one is
        # wired up and its line here is deleted.
        doomed = set(NEVER_SHARED) | set(NOT_YET_READ) | set(HOST_ONLY)
        try:
            with self.mirror._conn.cursor() as cur:
                if defaults is not None:
                    cur.execute(f'SELECT key FROM "{self.TABLE}"')
                    doomed |= {k for (k,) in cur.fetchall() if k not in defaults}
                cur.execute(f'DELETE FROM "{self.TABLE}" WHERE key = ANY(%s)',
                            (list(doomed),))
                removed = cur.rowcount or 0
        except Exception as exc:
            log.info("could not purge excluded settings: %s", type(exc).__name__)
            return 0
        if removed:
            log.warning("removed %d excluded setting(s) left by an earlier "
                        "version", removed)
        return removed

    def seed(self, defaults: dict[str, Any], *, now: str,
             categories: dict[str, str] | None = None) -> int:
        """Write the built-in defaults as rows, without overwriting edits.

        ``ON CONFLICT DO NOTHING``, so seeding is safe to run at every start and
        an operator's change is never reverted by a redeploy.

        A key this host has moved off its built-in value is **not seeded at
        all**. The caller passes the configuration it loaded, which already
        carries this host's ``TBOT_*`` values, its profile and prod's ceilings.
        Seeding that wrote ``max_cost_per_contract = 500.0`` from one host's
        environment into a shared table as though it were the default, and
        ``DO NOTHING`` kept it for good: remove the variable, or start a second
        host on the table, and one machine's setting outranked the default
        everywhere.

        Writing the built-in value instead was tried, and was wrong the other
        way: ``config_sync.drift`` compares a row with this host's
        configuration, so a prod host seeding ``drawdown_halt_fraction = 0.8``
        against its clamped 0.3 logged at every boot that the table was
        overruling it, when the clamp still won, and the pre-deploy check
        exited 1 with a remedy the next boot undid. A row this host writes has
        to agree with this host, so it writes only what it has not overridden,
        and the first boot without the override seeds the built-in value.

        Not settled here: a row a *paper* host seeded is still reported as
        overruling a prod host that later shares the table, because
        ``drift`` does not yet compare after the clamp and the environment
        pin that ``apply_overlay`` applies. That predates this and lives in
        ``config_sync``.
        """
        if not self.ensure(defaults):
            return 0
        cats = categories or {}
        written = 0
        for key, value in defaults.items():
            if key in NEVER_SHARED or key in NOT_YET_READ or key in HOST_ONLY:
                continue
            if key in BUILT_IN and value != BUILT_IN[key]:
                continue            # this host's value; never the table's
            ok = self.mirror.write(self.TABLE, {
                "key": key, "value_json": json.dumps(value),
                "category": cats.get(key, "general"),
                "note": None, "updated_at": now,
            }, conflict_key="key")
            written += int(bool(ok))
        return written

    def load(self, defaults: dict[str, Any]) -> dict[str, Any]:
        """The accepted overlay: Postgres if reachable, else the last good one.

        An unreachable database yields the previous configuration rather than
        the built-in defaults. Silently reverting during an outage would change
        position sizing and risk limits at the moment the operator has least
        visibility into why.

        This is also the one place in the system where the *effective* cadence
        becomes known -- built-in default, environment override, then this
        table on top -- so it tells the store, which keys an unstamped chain
        snapshot by the cycle it was fetched in and cannot do that correctly
        without knowing how long a cycle is. A bucket frozen at 60 while the
        loop ran at the configured minimum of 5 discarded eleven snapshots in
        every twelve, silently. `migrate()` runs before this, which is why the
        cadence is declared rather than passed to `connect`.
        """
        raw = self._from_postgres()
        source = "postgres"
        if raw is None:
            raw = self._from_cache()
            source = "local cache"
        if raw is None:
            self._declare_cadence(defaults, {})
            self._watch_no_source(defaults)
            return {}

        accepted, complaints = validate_overlay(raw, defaults)
        self._declare_cadence(defaults, accepted)
        self.complaints = complaints
        for c in complaints:
            log.warning("config row refused (%s): %s", source, c)
        if accepted and source == "postgres":
            self._to_cache(raw)
        if accepted:
            log.info("%d settings loaded from %s%s", len(accepted), source,
                     f", {len(complaints)} refused" if complaints else "")
        self._watch_loaded(source, accepted)
        return accepted

    # ------------------------------------------------- the source watch (observer)
    def _copy_is_a_fallback(self) -> bool:
        """Whether the local copy is a FALLBACK for this table: a Postgres mirror is configured and switched on.

        A reader built with ``mirror=None`` (capital, the end-of-day review, manual close, the rehearsal) and a host with no database
        configured read the copy BY DESIGN ("a supported configuration"): that is no degraded mode and earns no warning. Read on
        every load because the mirror switches itself off at its first dial when the driver is missing. Never dials."""
        mirror = self.mirror
        return mirror is not None and bool(getattr(mirror, "enabled", False))

    def _copy_written_at(self) -> dt.datetime | None:
        """The copy's mtime, aware UTC, or ``None``: the file holds no time of its own, so this is its age. ``None`` is "unknown", never now."""
        try:
            if self.cache_path is None:
                return None
            return dt.datetime.fromtimestamp(self.cache_path.stat().st_mtime, dt.UTC)
        except (OSError, ValueError, OverflowError):
            return None

    def _watch_loaded(self, source: str, accepted: dict[str, Any]) -> None:
        """Note which source served this load (observer). Never raises, never changes what :meth:`load` returns."""
        if not WARN_ON_CACHE_SPELL:
            return
        try:
            self._record_source(source, accepted, None)
        except Exception as exc:                         # the boot path must not hear of it
            self._watch_failed(exc)

    def _watch_no_source(self, defaults: Mapping[str, Any]) -> None:
        """Note that neither Postgres nor the copy answered (observer). Never raises."""
        if not WARN_ON_CACHE_SPELL:
            return
        try:
            self._record_source("none", {}, defaults)
        except Exception as exc:
            self._watch_failed(exc)

    def _watch_failed(self, exc: BaseException) -> None:
        """The watch's own failure: one WARNING per table, and nothing else."""
        try:
            with self._watch.lock:
                first, self._watch.failed_once = not self._watch.failed_once, True
            if first:
                log.warning("settings: the settings-source watch failed (%s); loading is unaffected and this note is written "
                            "once", type(exc).__name__)
        except Exception:                                # a logging fault must not reach the loader either
            return

    def _record_source(self, source: str, accepted: dict[str, Any], defaults: Mapping[str, Any] | None) -> None:
        """The state machine of the watch: one call per :meth:`load`, with ``source`` one of ``postgres``, ``local cache`` and ``none``.

        A *spell* is a run of loads that did not come from Postgres, while a Postgres mirror is configured. It opens at the first such
        load and ends at the first load that does come from Postgres. The lines are decided under the lock and written after it."""
        w = self._watch
        now, mono = _wall_now(), _monotonic()
        expected = self._copy_is_a_fallback()
        written = self._copy_written_at() if source == "local cache" else None
        if written is not None and written > now:        # a stamp from the future says nothing of the copy's age
            written = None
        notes: list[tuple[int, str]] = []
        with w.lock:
            first = w.loads == 0
            w.loads += 1
            w.last_source, w.last_load_at, w.expected = source, now, expected
            if first:
                w.boot_source, w.boot_expected = source, expected
            if source == "postgres":
                if w.spell_since is not None:
                    notes.append(self._close_spell(w, accepted, now, mono))
            elif expected:
                if w.spell_since is None:
                    w.spell_since, w.spell_mono, w.warned_mono, w.in_boot_spell = now, mono, None, first
                    w.spell_rows = None
                if source == "local cache":
                    w.spell_rows, w.copy_written_at = dict(accepted), written
                    note = self._copy_note(w, first, len(accepted), written, now, mono)
                else:
                    note = self._none_note(w, first, defaults, mono)
                if note is not None:
                    notes.append(note)
            elif source == "local cache":
                w.copy_written_at = written
        for level, text in notes:
            log.log(level, "%s", text)

    @staticmethod
    def _copy_note(w: _SourceWatch, first: bool, rows: int, written: dt.datetime | None, now: dt.datetime,
                   mono: float) -> tuple[int, str] | None:
        """The boot WARNING, or the spell WARNING when it is due, or nothing. Sets ``warned_mono`` when it speaks."""
        age = None if written is None else (now - written).total_seconds()
        age_words = "age unknown" if age is None or age < 0 else f"last written {duration_words(age)} ago"
        if first:
            w.warned_mono = mono
            return (logging.WARNING,
                    f"settings: this process started on the LOCAL COPY of the settings (config_cache.json, {rows} rows, {age_words}; "
                    f"it is rewritten at every good read of Postgres). Postgres could not be read. A row changed in Postgres since "
                    f"the copy was written is NOT in force. While the process runs only the strategy tiers are read again; every "
                    f"other row is read again only at the next restart that reaches Postgres.")
        spell = mono - (w.spell_mono if w.spell_mono is not None else mono)
        if spell < SPELL_WARN_AFTER_S:
            return None
        if w.warned_mono is not None and mono - w.warned_mono < SPELL_REWARN_EVERY_S:
            return None
        w.warned_mono = mono
        tail = " This process started on the copy too: every row it runs on is the copy's." if (
            w.boot_expected and w.boot_source == "local cache") else ""
        return (logging.WARNING,
                f"settings: the strategy tiers have been read from the LOCAL COPY for {duration_words(spell)} ({age_words}). "
                f"Postgres cannot be read; a row changed in Postgres since the copy was written is NOT in force.{tail}")

    @staticmethod
    def _none_note(w: _SourceWatch, first: bool, defaults: Mapping[str, Any] | None, mono: float) -> tuple[int, str] | None:
        """The ERROR for "neither source answered", at most once an hour. It names the consequence: the built-in defaults."""
        if w.none_warned_mono is not None and mono - w.none_warned_mono < SPELL_REWARN_EVERY_S:
            return None
        w.none_warned_mono = mono
        head = "settings: Postgres could not be read and there is no readable local copy: "
        if first:
            key = "long_term_stop_fraction"
            example = (f" (for example {key} reads {_show_value(defaults[key])} here, and the table may hold another value)"
                       if defaults is not None and key in defaults else "")
            return (logging.ERROR,
                    head + "this process runs on the BUILT-IN defaults, not on the rows the operator set in the table"
                    f"{example}. Restart while flat, once Postgres answers, to read the table.")
        return (logging.ERROR,
                head + "the strategy tiers are read from the BUILT-IN defaults, not from the rows the operator set in the table "
                "(a strategy that a row moved between shadow and paper reads at its built-in tier). Every other row stays as this "
                "process booted.")

    @staticmethod
    def _close_spell(w: _SourceWatch, accepted: dict[str, Any], now: dt.datetime, mono: float) -> tuple[int, str]:
        """The first Postgres load after a spell: one line with its length and the rows that differ, then the spell is over.

        WARNING when any row differs, when this process started with no settings at all, or when the spell had already been announced
        at WARNING or ERROR (its end is said at a level the page's quiet filter cannot drop: in an outage the page's own tier read is
        the one that sees Postgres return); INFO when a short spell that said nothing ends with nothing to differ. A process that STARTED
        on the copy (or on the built-in defaults) is told to restart, because the boot rows are never read again; a spell inside a
        process that started on Postgres only meant the strategy tiers read the copy for a while."""
        spell = duration_words(mono - (w.spell_mono if w.spell_mono is not None else mono))
        booted_copy = w.boot_expected and w.boot_source == "local cache"
        booted_none = w.boot_expected and w.boot_source == "none"
        boot_here = w.in_boot_spell
        announced = w.warned_mono is not None or w.none_warned_mono is not None
        copy_served = w.spell_rows is not None
        diff = _differing_rows(w.spell_rows, accepted) if w.spell_rows is not None else []
        w.differing_rows = len(diff) if copy_served else None
        if boot_here and booted_none:
            w.boot_stale = True
        elif boot_here and booted_copy:
            w.boot_stale = bool(diff)
        if not copy_served:                               # neither source answered at any load of this spell
            level = logging.WARNING
            text = f"settings: Postgres is back after {spell} with no settings source."
        elif diff:
            level = logging.WARNING
            named = ", ".join(f"{_show_name(k)} {_show_value(a)} -> {_show_value(b)}" for k, a, b in diff[:NAMED_ROWS_MAX])
            more = f" and {len(diff) - NAMED_ROWS_MAX} more" if len(diff) > NAMED_ROWS_MAX else ""
            text = (f"settings: Postgres is back after {spell} on the local copy. {len(diff)} row(s) differ between what the "
                    f"copy served and what Postgres holds now: {named}{more}.")
        else:
            level = logging.WARNING if announced else logging.INFO
            text = f"settings: Postgres is back after {spell} on the local copy; no row differs from what the copy served."
        if boot_here and booted_none:
            level = logging.WARNING
            text += (f" This process started on the BUILT-IN defaults and still runs on them, not on the {len(accepted)} row(s) "
                     f"Postgres holds; restart while flat to read them.")
        elif boot_here and booted_copy:
            text += (" This process started on the copy: every row except the strategy tiers still has the value it booted with; "
                     "restart while flat to apply the rows above." if diff else
                     " This process started on the copy, and its rows equal Postgres's: no restart is needed for them.")
        else:
            if not copy_served:
                text += " The strategy tiers were read from the built-in defaults meanwhile; they follow Postgres again from this read."
            elif diff:
                text += " The strategy tiers read from the copy meanwhile follow Postgres again from this read."
            if w.boot_stale:
                text += " This process still runs on the rows it booted with; restart while flat to apply them."
        w.recovered_at = now
        w.spell_since = w.spell_mono = w.spell_rows = w.warned_mono = w.none_warned_mono = None
        w.in_boot_spell = False
        return level, text

    def status(self) -> dict[str, Any]:
        """A plain dict for the page (CACHE-BOOT-WARNING): where the last load came from and whether the copy is in use. Never raises.

        Published once a cycle by the application and served by ``/api/resilience`` as ``settings``; never asked on the request path.
        ``source`` is the last load's (``postgres``, ``local cache``, ``none`` or ``None`` before any load). ``degraded`` is true when a
        Postgres mirror is configured and the last load did not come from it; ``by_design`` when no database is configured, so the copy
        is the source on purpose. ``booted_on_copy`` and ``booted_on_defaults`` say where THIS process's first load came from (and are
        false for a host with no database). ``needs_restart`` is ``None`` until the spell that began at boot has ended, then true when
        the process still runs on rows that differ from Postgres's. ``reported`` is false while the switch is off."""
        try:
            if not WARN_ON_CACHE_SPELL:
                return {"reported": False, "source": None, "degraded": False, "by_design": False, "booted_on_copy": False,
                        "booted_on_defaults": False, "needs_restart": None, "since": None, "copy_written_at": None,
                        "as_of": None, "recovered_at": None, "differing_rows": None, "loads": 0}
            w = self._watch
            with w.lock:
                snap = {k: getattr(w, k) for k in (
                    "loads", "last_source", "last_load_at", "expected", "boot_source", "boot_expected", "boot_stale",
                    "spell_since", "copy_written_at", "recovered_at", "differing_rows")}
            source, expected = snap["last_source"], snap["expected"]
            fell_back = source in ("local cache", "none")
            return {
                "reported": True,
                "source": source,
                "boot_source": snap["boot_source"],
                "degraded": bool(expected and fell_back),
                "by_design": bool(fell_back and not expected),
                "booted_on_copy": bool(snap["boot_expected"] and snap["boot_source"] == "local cache"),
                "booted_on_defaults": bool(snap["boot_expected"] and snap["boot_source"] == "none"),
                "needs_restart": snap["boot_stale"],
                "since": _iso(snap["spell_since"]),
                "copy_written_at": _iso(snap["copy_written_at"]),
                "as_of": _iso(snap["last_load_at"]),
                "recovered_at": _iso(snap["recovered_at"]),
                "differing_rows": snap["differing_rows"],
                "loads": int(snap["loads"]),
            }
        except Exception:
            return {"reported": True, "source": None, "degraded": False, "by_design": False, "booted_on_copy": False,
                    "booted_on_defaults": False, "needs_restart": None, "since": None, "copy_written_at": None,
                    "as_of": None, "recovered_at": None, "differing_rows": None, "loads": 0, "unreadable": True}

    # ------------------------------------------------------------- internals
    @staticmethod
    def _declare_cadence(defaults: dict[str, Any],
                         accepted: dict[str, Any]) -> None:
        """Hand the effective `cycle_seconds` to the storage layer.

        Refused values never reach here: `accepted` has already been through
        the type check and the hard bound, so an out-of-range row leaves the
        cadence at whatever the previous layer said rather than becoming it.
        """
        seconds = accepted.get("cycle_seconds", defaults.get("cycle_seconds"))
        if seconds is None:
            return
        try:
            declare_cycle_seconds(seconds)
        except (TypeError, ValueError) as exc:
            log.warning("cadence not usable for keying snapshots: %s", exc)

    def _from_postgres(self) -> dict[str, Any] | None:
        if self.mirror is None or not self.mirror.connect():
            return None
        try:
            with self.mirror._conn.cursor() as cur:
                cur.execute(f'SELECT key, value_json FROM "{self.TABLE}"')
                rows = cur.fetchall()
        except Exception as exc:
            log.info("could not read the settings table: %s", type(exc).__name__)
            return None
        out: dict[str, Any] = {}
        for key, blob in rows:
            try:
                out[key] = json.loads(blob)
            except (TypeError, ValueError):
                # A single unparseable row must not discard the rest of the
                # table; it is refused individually and named.
                log.warning("config row %r holds unparseable JSON", key)
        return out

    def _from_cache(self) -> dict[str, Any] | None:
        """The local copy as a table of rows, or ``None`` (the caller then takes the no-source path).

        A copy that does not parse, nests too deep (``RecursionError``, which is not a ``ValueError``) or parses to something that is not a JSON
        object (a list, a number, a string, a boolean, ``null``) is not a table of settings rows: one WARNING says which, and the copy is not used.
        Before 26 Nov 2026 only a copy that did not parse was refused here, so a list reached ``validate_overlay``, which calls ``.items()`` on it,
        and ``load`` raised ``AttributeError`` out of the boot (his answer of 20:33:21 ET: boot on the built-in values instead). Nothing of this
        repository writes such a file; only a hand edit can."""
        if self.cache_path is None or not self.cache_path.exists():
            return None
        try:
            raw = json.loads(self.cache_path.read_text())
        except (OSError, ValueError, RecursionError) as exc:
            log.warning("last-known-good settings unreadable: %s", exc)
            return None
        if not isinstance(raw, dict):
            kind = type(raw).__name__
            log.warning("last-known-good settings are not a table of settings rows (the file holds a JSON %s, not an object); "
                        "the copy is not used", _JSON_KIND.get(kind, kind))
            return None
        return raw

    def _to_cache(self, raw: dict[str, Any]) -> None:
        if self.cache_path is None:
            return
        try:
            self.cache_path.parent.mkdir(parents=True, exist_ok=True)
            tmp = self.cache_path.with_suffix(".tmp")
            tmp.write_text(json.dumps(raw, indent=1, default=str))
            tmp.replace(self.cache_path)
        except OSError as exc:
            log.warning("could not cache the settings: %s", exc)
