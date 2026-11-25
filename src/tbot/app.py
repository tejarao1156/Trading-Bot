"""Wiring and the run loop.

This is the only module that knows how the pieces fit together, so everything
else stays independently testable. It is deliberately thin.

Safety defaults, all of which must be turned off explicitly:

* ``dry_run`` is on, so the bot evaluates and records but places nothing.
* Sources whose terms restrict automated access are disabled.
* Without credentials the bot still runs, on public feeds, at whatever
  capability level its health warrants.
"""

from __future__ import annotations

import contextlib
import copy
import dataclasses
import datetime as dt
import faulthandler
import json
import logging
import logging.handlers
import math
import os
import signal
import statistics
import sys
import threading
import time
from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

from tbot.agents.panel import AgentPanel
from tbot.broker.base import (
    VENUE_UNKNOWN,
    Broker,
    BrokerError,
    PlacedOrder,
    VenueHealth,
)
from tbot.broker.simulator import SimulatedBroker
from tbot.broker.webull import (
    PAPER_ACCOUNT_ID_ENV,
    PAPER_APP_KEY_ENV,
    PAPER_APP_SECRET_ENV,
    WebullBroker,
    legacy_trading_env_names_present,
    protective_orders_armed,
    webull_armed,
    webull_credentials,
    webull_session_scoped_protective_coid_enabled,
)
from tbot.broker.webull import VENUE as WEBULL_VENUE
from tbot.compute import premarket as premarket_rule
from tbot.compute.confidence import TradeableBand
from tbot.compute.contract_selection import (
    DriveFunnel,
    DriveReading,
    book_captured_at,
    book_refusal,
    drive_budget,
    drive_funnel,
    select_contract,
)
from tbot.compute.conviction import (
    CHART_CAP_WHEN_LIVE,
    effective_chart_cap,
)
from tbot.compute.decision import (
    ACT_THRESHOLD,
    apply_volatility,
    rank_contracts,
)
from tbot.compute.decision import (
    sized_for_level as _sized_for_level,
)
from tbot.compute.drive_next_best import drive_rich_band, held_contracts
from tbot.compute.forecast import forecast_from_bars
from tbot.compute.freshmark import (
    Mark,
    refusal_reason,
    shift_marks,
    uncorrected_note,
)
from tbot.compute.marketview import (
    EntryLimit,
    build_view,
    chart_only_reading,
    entry_limit,
    structural_reading,
)
from tbot.compute.money_gate import real_money_refusal
from tbot.compute.premarket import BarsRead, NewsFeedState, gap_quote_from_extended
from tbot.compute.regime import read_regime
from tbot.compute.repricer import reprice
from tbot.compute.shock import (
    DEFAULT_PREMARKET_VOLUME_BASELINE_WINDOW,
    DEFAULT_PREMARKET_VOLUME_RATIO_THRESHOLD,
    premarket_volume_baseline,
    read_premarket_volume_flag,
    read_shock,
)
from tbot.compute.timeto import market_date
from tbot.config import (
    DEFAULTS,
    DRIVE_TRIGGER_ROLLBACK,
    PAPER,
    PROD,
    load_config,
    paper_loss_halts_off,
)
from tbot.data.bars import (
    BarSeries,
    StockAnalysisBarClient,
    StockAnalysisIntradayClient,
    YahooBarClient,
)
from tbot.data.chain import ChainSnapshot, OptionQuote
from tbot.data.chain_router import ChainRouter
from tbot.data.events import (
    MACRO_SCHEDULE,
    TSLA_SCHEDULE,
    earnings_blackout_mode,
    is_in_event_window,
)
from tbot.data.fetch import Fetcher
from tbot.data.held_read import MAX_STAMP_AHEAD_S
from tbot.data.market_lane import MarketLane, MarketLaneGate, market_lane_allowed
from tbot.data.news import SOCIAL_SOURCES, NewsCluster, NewsItem
from tbot.data.quote import StockAnalysisQuoteClient
from tbot.data.quote_overlay import apply_overlay as apply_quote_overlay
from tbot.data.rates import refresh_rates
from tbot.data.sources import (
    NEWS_SOURCES,
    YAHOO_ALLOWED,
    NewsPoller,
    close_news_pool,
)
from tbot.data.spot import (
    MIN_POLL_INTERVAL_S,
    RotatingSpot,
    pyth_source,
)
from tbot.data.watch_bars import RequestGate as MacdRsiWatchGate
from tbot.data.webull_bars import WebullBarBook
from tbot.data.webull_chain import (
    SNAPSHOT_REQUESTS_PER_60S,
    WATCH_NOISE_RESERVE,
    SelectionBand,
    WebullChainBuilder,
    judge_held_quote,
    usable_quote_stamp,
)
from tbot.data.webull_chain import SOURCE_NAME as WEBULL_CHAIN_SOURCE_NAME
from tbot.data.webull_held_read import HeldReader, held_read_request_words
from tbot.data.webull_quotes import (
    CONNECT_TIMEOUT_S,
    MAX_SYMBOLS_PER_REQUEST,
    READ_TIMEOUT_S,
    TBOT_WEBULL_BARS,
    TBOT_WEBULL_CHAIN,
    WebullQuotes,
    held_read_pause_words,
    open_basis_from_reader,
)
from tbot.data.webull_quotes import (
    armed_for as webull_armed_for,
)
from tbot.engine import (
    CycleResult,
    DiscoveredBooking,
    Engine,
    ExitRequote,
    _is_routine_cycle_note,
)
from tbot.learning import shadow as shadow_loop
from tbot.learning.desk_shadow_bar_boot import report_desk_shadow_bar
from tbot.learning.drive_lock_boot import report_drive_lock
from tbot.learning.earned import earned_confidence
from tbot.learning.long_term_entry_boot import (
    report_long_term_entry_read,
    report_long_term_gate_first,
    report_long_term_one_side,
    report_long_term_stop_hold,
)
from tbot.learning.long_term_entry_readings import entry_record_for
from tbot.learning.long_term_profit_floor_boot import report_long_term_profit_floor
from tbot.learning.long_term_same_day_boot import report_long_term_same_day
from tbot.learning.long_term_session_end_stale_boot import report_long_term_session_end_stale
from tbot.learning.loop import LearningLoop
from tbot.learning.paper_loss_halts_boot import report_paper_loss_switches
from tbot.learning.parameter_candidates import LongTermCandidateContext
from tbot.learning.parameter_candidates import run_tuner_candidates as _run_tuner_candidates
from tbot.learning.parameter_tuner import maybe_run_nightly as _maybe_run_tuner_nightly
from tbot.learning.precedent import PrecedentBook
from tbot.learning.premarket import PremarketRecorder
from tbot.learning.premarket import boot_line as premarket_boot_line
from tbot.learning.rule_loop_boot import report_rule_loop_switches
from tbot.learning.state_archive_boot import report_learning_archive
from tbot.learning.tier_promotion import STRATEGY_MODE_KEYS, promoted_strategies
from tbot.llm.catalog import ModelCatalog
from tbot.llm.client import OpenRouterClient
from tbot.llm.quota import QuotaLedger
from tbot.llm.router import DEFAULT_MODELS, DEFAULT_QUOTAS, FreeFirstRouter
from tbot.market_calendar import ET, session_for
from tbot.ops.cadence import (
    HOST_CADENCE_SOURCE_NAME,
    CadenceMonitor,
    WakeSeen,
    WakeWatcher,
    span_text,
)
from tbot.ops.clock_lead import HostClockWatch
from tbot.ops.health import CadenceSource, CapabilityLadder, Level, SourceRegistry
from tbot.ops.held_keep_trying import apply_held_keep_trying, report_held_keep_trying
from tbot.ops.hostclock import HostClock, gap_threshold_s, hidden_seconds, real_host_clock
from tbot.ops.instance_lock import LOCK_WAIT_S, acquire_for_process
from tbot.ops.instance_lock import lock_dir_for as _lock_dir_for_impl
from tbot.ops.notify import Notifier, build_notifier
from tbot.ops.state_archive import CYCLE_SWEEP_BUDGET_S as ARCHIVE_CYCLE_SWEEP_BUDGET_S
from tbot.ops.state_archive import FINAL_SWEEP_BUDGET_S as ARCHIVE_FINAL_SWEEP_BUDGET_S
from tbot.ops.state_archive import StateArchive
from tbot.ops.supervisor import Checkpoint, Restart, Supervisor, Watchdog
from tbot.paper_trading.compute.long_term import LONG_TERM, LongTermDirection
from tbot.paper_trading.compute.long_term import contract_cost as long_term_contract_cost
from tbot.paper_trading.compute.long_term import pick_contract as long_term_pick_contract
from tbot.paper_trading.compute.long_term import profile_from_config as long_term_profile
from tbot.paper_trading.compute.long_term import rank_contracts as long_term_rank_contracts
from tbot.paper_trading.compute.long_term import read_direction as long_term_read_direction
from tbot.paper_trading.learning.long_term_gate_first import record_gate_first
from tbot.paper_trading.learning.long_term_giveback_shadow import record_giveback_shadow_reading
from tbot.paper_trading.learning.long_term_trend_shadow import record_trend_shadow_reading
from tbot.paper_trading.risk.long_term_gate_first import (
    GATE_FIRST_MAX_EXAMINED,
    GateFirstAlternatives,
)
from tbot.paper_trading.storage.long_term_log import LongTermLog
from tbot.research.big_moves import maybe_run_nightly as _maybe_run_big_moves
from tbot.research.trials import TrialRegistry
from tbot.risk.cost_gate import (
    CAP_KEYS,
    COST_GATE_KEYS,
    ENTRY_DECAY_KEYS,
    FRIDAY_KEYS,
    RICH_BAND_KEYS,
    cost_gate,
    cost_gate_reading,
    passes_cost_gate,
)
from tbot.risk.drawdown import (
    CLEAR_COMMAND,
    DrawdownHalt,
)
from tbot.risk.drawdown import (
    FILENAME as DRAWDOWN_FILE,
)
from tbot.risk.drawdown import (
    float_state as drawdown_state,
)
from tbot.risk.exits import ExitRules, MacdRsiExitVerdict
from tbot.risk.losing_streak import (
    CLEAR_COMMAND as STREAK_CLEAR_COMMAND,
)
from tbot.risk.losing_streak import (
    FILENAME as STREAK_FILE,
)
from tbot.risk.losing_streak import (
    ConsecutiveLossHalt,
    losing_streak,
)
from tbot.risk.order import Leg, OrderIntent, Side
from tbot.risk.portfolio import (
    CapitalEventRefused,
    affordable_cap,
    real_venues_named,
    venue_parts,
    venues_disagree,
)
from tbot.risk.r17_report import (
    next_report_sentence,
    report_earnings_blackout,
    same_day_scope_words,
)
from tbot.risk.rules import passes_liquidity
from tbot.shadow_learning.compute.macd_rsi import MACD_RSI_CONFIDENCE
from tbot.shadow_learning.compute.macd_rsi import STRATEGY as MACD_RSI
from tbot.shadow_learning.compute.macd_rsi import evaluate_bars as macd_rsi_evaluate
from tbot.shadow_learning.compute.macd_rsi import exit_reading as macd_rsi_exit_reading
from tbot.shadow_learning.compute.macd_rsi import profile_from_config as macd_rsi_profile
from tbot.shadow_learning.compute.macd_rsi import window_bounds as macd_rsi_window
from tbot.shadow_learning.compute.opening_drive import (
    OPENING_DRIVE_CONFIDENCE,
    ChartInput,
    OpeningDriveLog,
    arm_picks,
    chart_gate_mode,
    rank_like_the_drive,
    read_drive,
)
from tbot.shadow_learning.compute.opening_drive import STRATEGY as OPENING_DRIVE
from tbot.shadow_learning.compute.signal_desk import LIVE_SIGNALS, propose_signal_desk
from tbot.shadow_learning.learning.drive_earn_back import (
    maybe_run_nightly as _maybe_run_drive_earn_back,
)
from tbot.shadow_learning.learning.model_proposed_books import active_books
from tbot.shadow_learning.learning.shadow_auto_promotion import (
    maybe_run_nightly as _maybe_run_shadow_auto_promotion,
)
from tbot.shadow_learning.research.lab import BOOKS, StrategyLab
from tbot.shadow_learning.research.macd_rsi_watcher import MacdRsiWatcher, watcher_allowed
from tbot.shadow_learning.research.vrp_shadow import STRUCTURES as VRP_SHADOW_STRUCTURES
from tbot.shadow_learning.research.vrp_shadow import StructurePlan as VrpStructurePlan
from tbot.shadow_learning.research.vrp_shadow import build_structures as _build_vrp_structures
from tbot.shadow_learning.research.vrp_shadow import flatten_reached as _vrp_flatten_reached
from tbot.shadow_learning.storage import macd_rsi as macd_rsi_store
from tbot.shadow_learning.storage.macd_rsi_log import MacdRsiLog
from tbot.shadow_learning.storage.vrp_shadow import load_open_structure as _load_vrp_structure
from tbot.shadow_learning.storage.vrp_shadow import open_structure as _open_vrp_structure
from tbot.shadow_learning.storage.vrp_shadow import resolve_structure as _resolve_vrp_structure
from tbot.shadow_learning.storage.vrp_shadow import update_mark as _update_vrp_mark
from tbot.storage import news_store, signal_desk_features, signal_reading
from tbot.storage import premarket_call as premarket_store
from tbot.storage import premarket_volume_flag as premarket_volume_flag_store
from tbot.storage.bar_book import BarBook
from tbot.storage.capital import (
    CapitalEvent,
    applied_of,
    capital_basis_mismatch,
    format_cents,
    judge,
    load_capital_events,
)
from tbot.storage.chain_iv_history import EntryIvHistory
from tbot.storage.config_sync import (
    apply_overlay,
    apply_tuned_row,
    refresh_overlay,
    remedy_for,
    value_sources,
)
from tbot.storage.config_table import ConfigTable
from tbot.storage.db import (
    connect,
    cycle_bucket,
    declare_cycle_seconds,
    migrate,
    utcnow_iso,
    write_lock,
)
from tbot.storage.health_log import (
    capability_events,
    outages,
    record_capability_event,
    record_source_health,
)
from tbot.storage.held_watch import HeldWatchRecorder
from tbot.storage.history import atm_iv as recorder_atm_iv
from tbot.storage.history import record_snapshot
from tbot.storage.host_gap import (
    host_gaps,
    last_cycle_instant,
    note_cycle_instant,
    record_host_gap,
)
from tbot.storage.manual_close import find_closing_fill as find_manual_close_fill
from tbot.storage.manual_close import (
    mark_applied as mark_manual_close_applied,
)
from tbot.storage.manual_close import (
    mark_expired as mark_manual_close_expired,
)
from tbot.storage.manual_close import (
    pending_by_symbol as manual_close_pending_by_symbol,
)
from tbot.storage.market_detail_log import MarketDetailLog
from tbot.storage.option_book import OptionBookRecorder
from tbot.storage.option_book import inventory as option_book_inventory
from tbot.storage.post_exit_trace import insert_sample as insert_post_exit_sample
from tbot.storage.postgres import PostgresMirror, load_dotenv, to_postgres_schema
from tbot.storage.postmortem import RETRY_AFTER_S as POSTMORTEM_RETRY_S
from tbot.storage.postmortem import settle_postmortems
from tbot.storage.roundtrips import SIMULATED_VENUES
from tbot.storage.sessions import record_exchange_session, recorded_session
from tbot.storage.shadow import REFUSAL_DETAIL_CHARS
from tbot.storage.trades import (
    account_curve,
    load_fills,
    order_key_for,
    rebuild_portfolio,
    record_account_snapshot,
    record_decision,
    record_order,
    record_rejection,
)
from tbot.web.api import DashboardState, VenueStatus, WatchedQuote, WatchReading

__all__ = ["Application", "build", "main"]

log = logging.getLogger("tbot")

POST_EXIT_TRACE_WINDOW = dt.timedelta(hours=2)
"""How long :meth:`Application._record_post_exit_trace` keeps sampling a closed contract's
book (OPERATOR-MANUAL-CLOSE part B). A judgment call, stated plainly rather than measured: no
evidence sets this bound. Two hours (or the session's own close, whichever is sooner) is picked
to be long enough to see whether a sale looked good in hindsight without tracking a closed
contract indefinitely."""


class _CapturingNewsPoller(NewsPoller):
    """The news stage, plus a handle on the batch it last returned.

    The raw items exist for the length of one ``Engine.tick`` and then go: the
    engine keeps ``last_clusters`` and a *count* of items, and ``cluster_items``
    has already dropped everything with no timestamp and everything not about
    this symbol. So the only place the whole batch is reachable after the tick
    is the poller itself, and the recorder (``Application._record_news``) needs
    it there because "what the bot saw" is the record -- an item whose feed
    published no date is exactly the kind a study of arrival times must be able
    to see was discarded.

    A subclass rather than a wrapper so ``stage_deadline_s``, ``max_workers``
    and ``fetcher`` stay readable on the object the engine holds; a closure
    hides what it was built with, which is the reason ``NewsPoller`` became an
    object in the first place.

    The capture is one attribute assignment inside the ingest stage. The
    writing is not: that happens in ``_record_history``, after ``tick`` has
    returned and outside every ingest budget.
    """

    last_items: tuple[()] | list = ()
    """The batch the last successful poll returned; ``()`` before the first.

    An immutable class-level default, so an instance that has never polled
    cannot be handed a list that some other instance would later append to.
    Identity matters to the recorder: a cycle that skipped the news poll leaves
    this object unchanged, and re-writing the previous cycle's batch would cost
    the write without recording anything new.
    """

    def __call__(self, now: dt.datetime) -> list[NewsItem]:
        items = self.poll(now=now)[0]
        self.last_items = items
        return items

_WEBULL_ARMED_AT_START: bool = webull_armed(os.environ)
"""Was the live venue asked for by the *host*, before anything read a file?

Read at import, which is before ``build`` calls ``load_dotenv()`` and therefore
before ``.env`` has been merged into ``os.environ``. That ordering is the entire
safety property, and it is not theoretical: the operator's ``.env`` on this
machine contains ``TBOT_ALLOW_WEBULL=1``, so a switch read after the merge would
have pointed the bot at a real venue on the next unattended restart, with nobody
having decided anything.

Credentials are meant to come from ``.env`` -- that is how they reach a launchd
process, and ``webull_credentials`` still reads the merged environment for them.
The switch that points those credentials at a market is a host decision:
``launchctl setenv TBOT_ALLOW_WEBULL 1``, an ``EnvironmentVariables`` entry in
the plist, or an ``export`` in the shell that starts the bot.

A module-level constant rather than a call inside ``build`` because ``build`` is
called many times in one test session, and after the first call ``.env`` is
already in ``os.environ``; a later read would see what an earlier build wrote.
"""


def _live_broker(env: Mapping[str, str], *, armed: bool,
                 protective: bool = False,
                 session_scoped_protective_coid: bool = False) -> Broker | None:
    """The Webull adapter, or ``None`` -- and a line saying which, and why.

    ``None`` is the answer unless the host asked for the venue *and* every
    credential is present. Both halves are required and neither is inferred.

    Nothing here is silent. A half-configured venue that quietly falls back to
    the simulator is the same failure as a dashboard that looks fine while the
    feed is dead: the operator believes one thing is happening and another is.
    """
    if not armed:
        if webull_armed(env):
            log.warning(
                "TBOT_ALLOW_WEBULL is set in .env but not in this process's own "
                "environment, so the Webull adapter stays OFF and the desk "
                "halts (`_desk_broker`): trades execute only at Webull paper "
                "and no simulator is substituted. Arming a real venue is a "
                "host decision, not a file's: "
                "`launchctl setenv TBOT_ALLOW_WEBULL 1`, an EnvironmentVariables "
                "entry in the launchd plist, or an export in the shell that "
                "starts the bot.")
        return None
    creds = webull_credentials(env)
    if creds is None:
        legacy = legacy_trading_env_names_present(env)
        legacy_note = (f" ({', '.join(legacy)} are set but ignored for "
                       f"trading -- only the _PAPER names arm this venue)"
                       if legacy else "")
        log.error("TBOT_ALLOW_WEBULL is set, but %s, %s and %s are not all "
                  "present.%s Nothing reaches a venue from this process and the "
                  "desk halts (`_desk_broker`): trades execute only at Webull "
                  "paper and no simulator is substituted.",
                  PAPER_APP_KEY_ENV, PAPER_APP_SECRET_ENV, PAPER_ACCOUNT_ID_ENV,
                  legacy_note)
        return None
    try:
        # **The standing-sell switch travels with the broker, or it does not
        # exist.** `protective_orders_armed(config)` was read by the engine and
        # published by `/api/protection` as `armed: true`, while this line
        # constructed the adapter on its `protective_orders_enabled=False`
        # default -- so `protect()` returned NONE without asking the venue, the
        # engine reported "the venue answered none to a placement", and the
        # venue had never been asked. Measured on the live process 2026-09-21
        # 09:49-10:07 ET: 18 consecutive cycles, one open position, no standing
        # sell, and not one `webull:` line in the log because the disarmed
        # return is silent by design. `protective_orders_enabled=` appeared in
        # zero callers anywhere in `src`.
        #
        # **The same holds for webull-2#8's fix** (CP1-3). The standing sell's
        # `client_order_id` folds the session in only when the adapter is
        # constructed with `session_scoped_protective_coid=True`; the switch
        # existed, merged, with no config key and no caller, so it read False
        # here for as long as it existed. `build` passes the config value.
        broker = WebullBroker(
            **creds, protective_orders_enabled=protective,
            session_scoped_protective_coid=session_scoped_protective_coid)
    except Exception as exc:
        log.error("the Webull adapter could not be constructed (%s: %s); "
                  "nothing reaches a venue from this process and the desk "
                  "halts (`_desk_broker`): trades execute only at Webull "
                  "paper and no simulator is substituted",
                  type(exc).__name__, exc)
        return None
    log.warning("LIVE VENUE ARMED: orders go to Webull at %s, account "
                "<redacted>. The simulator is not in the path.", creds["endpoint"])
    return broker


# ------------------------------------------------- the venue the BOOK is on
#
# The environment says which venue this process was *pointed at*. The ledger
# says which venue this process's money is *at*. On 2026-09-21 those two
# disagreed and nothing in this file noticed.
#
# Measured, from the live store: six TSLA calls bought at Webull on 2026-09-21,
# all six fills stamped venue='webull'. At 18:16 an edit to the launchd plist
# dropped TBOT_ALLOW_WEBULL. From 19:17 `_live_broker` returned None, the `or`
# chain in `build` substituted a SimulatedBroker, and at 2026-09-22 09:32:41 ET
# that simulator "closed" all six: three fills stamped venue='simulator' for -6
# contracts against lots opened venue='webull'. The contracts were never sold.
# The book believes it is flat in them; the operator has to close them by hand.
#
# `tbot.ops.health.venue_halt_reason` could not have stopped it, and says so in
# its own docstring: a broker that publishes nothing "is not a venue that can go
# away", so F4 is structurally incapable of halting a simulator desk. That is
# right for a desk that was ALWAYS a simulator and exactly wrong for one that
# was supposed to be on a venue and silently became a simulator -- the guard
# that protects a real venue is the blind spot the moment a simulator is
# substituted for one.
#
# So: the venue is derived from the BOOK, never from the environment. The
# environment is what failed.

# Which names mean "was its own counterparty" is `SIMULATED_VENUES`, imported
# above and never re-spelled here. The first draft of this guard held its own
# one-name version, `SIMULATOR_VENUE = SimulatedBroker.venue`, which is the
# exact duplication `roundtrips.SIMULATED_VENUES` was created to end -- its own
# docstring says the rule "was once spelled out twice" -- and it was narrower:
# a fill stamped `paper_sim`, `backtest` or `lab` would have read as a venue
# this process cannot reach and halted a desk over a lot that was its own.
# Splitting a compound label is `risk.portfolio.venue_parts`, the same function
# `apply_fill`'s interlock splits with, for the same reason.

ALLOW_SIMULATOR_ON_VENUE_BOOK_ENV = "TBOT_ALLOW_SIMULATOR_ON_VENUE_BOOK"
"""The name of a switch that no longer does anything.

It used to disarm the boot guard below so that a simulator could trade a desk
whose money is at a venue. The operator's rule is that trades execute only at
Webull paper (DESIGN-webull-only-trades-2026-09-28.md, P6 and CV3/CV4), so
setting it now changes nothing: the desk is Webull or a halt. The name is kept
only so the process can say, once, at boot, that it saw the variable and
ignored it -- a switch that silently stopped working is the same defect as one
that silently started. It is never named in a halt reason, because a reason an
operator reads must not advertise a way to put a simulator on the desk.

Bringing a simulator desk back is a reviewed code change, not a host decision.
"""


def simulator_switch_is_set(env: Mapping[str, str]) -> bool:
    """Is the retired simulator switch present in ``env``, on any spelling of on?

    Used only to decide whether to log the "ignored" WARNING. Truthiness follows
    ``webull_armed`` so there is one spelling of "on" in this system. It is
    never an input to which broker is chosen.
    """
    return env.get(ALLOW_SIMULATOR_ON_VENUE_BOOK_ENV,
                   "").strip().lower() in ("1", "true", "yes")


_IGNORED_SIMULATOR_SWITCH_SET_AT_START: bool = simulator_switch_is_set(os.environ)
"""Whether the retired switch was in the host environment at import.

Read before ``build`` calls ``load_dotenv()`` for the same reason
``_WEBULL_ARMED_AT_START`` is, so the warning can say where it came from. It
only ever drives a log line.
"""


_TEST_ONLY_SIMULATED_DESK: bool = False
"""The test suite's opt-in to a simulated desk on a temporary store.

**False, and nothing in ``src`` ever sets it.** It is a plain literal, not read
from ``os.environ``, ``.env``, the configuration or a settings row, so no host
decision can reach it (CV8). ``tests/conftest.py`` turns it on for the suite by
``monkeypatch.setattr`` with ``raising=True``, because about 147 tests build
the application on a temporary store and trade on a simulator; without it those
stores get the same halt a production process does.

It only ever covers the case that used to be "an ordinary ``SimulatedBroker``":
a book with no lot held away and a ledger with no real-venue fill. A book or a
ledger that names a real venue halts whatever this says.
"""


def _held_away_venues(label: str | None) -> list[str]:
    """Which venues inside one ``Position.venue`` label are not this process.

    A label is normally one name. It can still be ``"simulator+webull"`` or
    ``"simulator->webull"`` on a book replayed off a ledger written before
    ``apply_fill`` refused the second venue instead of merging it, and those are
    split rather than matched whole -- a label that merely *contains* a real
    venue is a book that has been at a real venue. The splitting is
    :func:`tbot.risk.portfolio.venue_parts`, which is what the ``apply_fill``
    interlock splits with; a second spelling of a separator here is the defect
    ``venue_parts`` and ``SIMULATED_VENUES`` were both written to end.

    "Not this process" is :data:`~tbot.storage.roundtrips.SIMULATED_VENUES` --
    all five names, not just ``SimulatedBroker.venue``. A narrower set would
    read ``paper_sim`` or ``backtest`` as a venue this process cannot reach and
    halt a desk over a lot that was its own counterparty.

    **Unknown is not zero, and here it is not "simulator" either.** A position
    replayed off a ledger written before the venue column existed carries
    ``None`` from a hand-built ``Fill`` and the literal ``VENUE_UNKNOWN`` off
    disk, because ``load_fills`` reads ``r["venue"] or VENUE_UNKNOWN``. Both
    shapes are counted as held away: a book that cannot say where a lot is held
    is not evidence that it is held here. That fails the safe way -- the cost of
    being wrong is a desk that waits for an operator, and the cost of the other
    choice, measured on 2026-09-22, is a simulator selling six contracts that
    live at a broker.
    """
    parts = venue_parts(label)
    if not parts:
        return [VENUE_UNKNOWN]
    return [p for p in parts if p not in SIMULATED_VENUES]


WEBULL_ONLY = ("trades execute only at Webull paper; no other venue or "
               "simulator is used.")
"""The one statement about where orders go, in every halt reason (section 4.2)."""


@dataclass(frozen=True)
class StrandedBook:
    """Open lots this process has no way to reach, read off the book itself.

    Built by :func:`stranded_book` and carried by :class:`StrandedBookBroker`,
    which recomputes it on every liveness read rather than remembering one taken
    at boot. A snapshot of a condition that moves is how this repository got
    here in the first place.
    """

    venue: str
    """The venue, or ``"+"``-joined venues, the open lots were opened at.

    Named after the book's own labels so the existing dashboard surfaces keep
    working: ``/api/webull`` matches on this name to decide whether to render
    the stranded positions, and a decorated name like ``"unreachable:webull"``
    would quietly stop it listing the very lots that are stranded.
    """

    lots: tuple[tuple[str, int, str], ...] = ()
    """``(occ_symbol, quantity, venue)`` per open lot held away from here."""

    unreadable: bool = False
    """True when the book could not be read at all. See :func:`stranded_book`."""

    traded_at: tuple[str, ...] = ()
    """Real venues this ledger has ever recorded a fill at, when nothing is open.

    Empty on a held-away book, where :attr:`lots` is the stronger statement.
    Non-empty only on the other shape this guard refuses: a book that is flat
    right now, in a store whose history says this desk's money has been at a
    venue. See :func:`ledger_venues`.
    """

    no_venue: bool = False
    """No venue adapter is running here and nothing else is wrong with the book.

    The commonest shape on a fresh host: Webull is not armed, its credentials
    are missing, its endpoint was refused or the adapter would not construct,
    the book is flat and the ledger has no real-venue fill. There used to be a
    plain simulator for this; there is none. The desk halts, and this says why
    (P5, CV1, CV2).
    """

    # ------------------------------------------------------------------
    # Every reason starts with the same clause, and that is deliberate.
    #
    # `/api/webull` appends a fixed `halt_note` to whatever reason it is given,
    # and that note ends "The bot recovers by itself: the check is retaken every
    # cycle." That sentence is TRUE for the halt it was written for -- a Webull
    # adapter that stopped answering and may answer again -- and FALSE for this
    # one: there is no adapter in this process to retake anything with, so the
    # desk stays shut until it is restarted. `web/api.py` belongs to another
    # group, so the contradiction is settled where this group can settle it --
    # in the reason itself, which the panel renders immediately before the note
    # it contradicts, and which `_venue_status` truncates at 200 characters.
    #
    # So the first 200 characters carry the remedy, not the inventory. The panel
    # already renders WHAT is stranded from `w.stranded` -- symbol, quantity and
    # cost, per lot, in its own block -- and "TRADING IS STOPPED ... not an
    # entry, and not an exit" from its own banner. The one thing it gets wrong
    # is how it ends, so that is the half that must survive the cut.
    _NEVER_RECOVERS = (
        "THIS DESK IS SHUT AND WILL NOT REOPEN BY ITSELF: no venue adapter "
        "here can retake the check. Restart with the venue armed and its "
        "credentials, or close any open lot by hand. ")
    """174 characters, measured, against a 200-character cut -- 26 of margin.

    It carries no venue name and no contract count precisely so that the margin
    is a constant: the first draft ran to exactly 200/200 for ``webull`` and a
    six-contract book, so a two-digit count or a ``webull+unknown`` label would
    have pushed the operative clause past the cut with nothing failing.
    ``test_the_reason_was_cut_before_the_part_that_was_true`` pins it for every
    label shape this guard can produce.
    """

    def _venue_phrase(self, label: str | None = None) -> str:
        """How to name the venue in prose, given it may not be a venue.

        ``VENUE_UNKNOWN`` is "provenance that was never recorded", and
        ``broker/base.py`` says of it in terms: "Not a venue and never to be
        rendered as one." A pre-venue-column ledger made the first draft of this
        sentence read "close the position by hand at unknown", which is the one
        line the operator has to act on naming a venue that does not exist.
        """
        parts = [p for p in (self.venue if label is None else label).split("+")
                 if p]
        known = [p for p in parts if p != VENUE_UNKNOWN]
        if not known:
            return "a venue the ledger never recorded"
        if len(known) == len(parts):
            return "+".join(known)
        return f"{'+'.join(known)} (and lots whose venue was never recorded)"

    def describe(self) -> str:
        """The sentence an operator reads, and the one the halt carries.

        Front-loaded: ``_venue_status`` truncates ``VenueStatus.detail`` at 200
        characters and the panel prints the fixed "recovers by itself" note
        straight after it, so the correction comes first and everything else
        follows. ``CycleResult.venue_halt`` carries the whole string untruncated
        and so does the boot ERROR line.
        """
        # The last sentence of every reason, and the only thing said about
        # simulators: there is no switch to name (P6). The remedy is in
        # `_NEVER_RECOVERS`, so it is inside the first 200 characters whatever
        # follows.
        switch = f" Halted: {WEBULL_ONLY}"
        if self.no_venue and not self.lots and not self.unreadable:
            return (self._NEVER_RECOVERS
                    + "No Webull adapter is running in this process (the venue "
                      "is not armed, its credentials are missing, its endpoint "
                      "was refused, or it could not be constructed), so "
                      "nothing can be opened or closed." + switch)
        if self.unreadable:
            return (self._NEVER_RECOVERS
                    + "The book could not be read at all, so whether it holds a "
                      "position at a real venue is unknown -- and unknown is not "
                      "zero, so the desk is shut rather than assumed flat."
                    + switch)
        where = self._venue_phrase()
        if not self.lots and self.traded_at:
            return (self._NEVER_RECOVERS
                    + f"The book is flat, and this ledger records fills at "
                      f"{self._venue_phrase('+'.join(self.traded_at))}, so it "
                      f"is a real desk's ledger. A simulator running against it "
                      f"would write fills that never happened into the record "
                      f"this system judges itself on." + switch)
        if not self.lots:
            return (self._NEVER_RECOVERS
                    + f"The lots held at {where} have left the book since this "
                      f"process started. Nothing here can open or close "
                      f"anything there, so the desk does not reopen on a "
                      f"simulator: it has never asked the venue anything."
                    + switch)
        held = sum(abs(qty) for _occ, qty, _ven in self.lots)
        lots = ", ".join(f"{occ} x{qty} at {ven}" for occ, qty, ven in self.lots)
        return (self._NEVER_RECOVERS
                + f"The book holds {held} open contract(s) at {where} and a "
                  f"simulator must not sell a contract that lives at a venue, "
                  f"so this desk places nothing: no entries, no exits. "
                  f"Stranded: {lots}."
                + switch)


def stranded_book(portfolio: object) -> StrandedBook | None:
    """What this book holds away from this process, or ``None`` for nothing.

    ``None`` is the ordinary answer and it means "an ordinary simulator desk":
    a flat book, or a book whose every open lot was opened by this process's own
    simulator. That case must stay exactly as it is today -- the lab, the suite
    and a developer running this flat on a laptop all depend on it.

    **Never raises.** A cycle never raises, and a check on the path that decides
    whether it is safe to trade must not be a new way to stop the bot. An
    unreadable book answers "stranded, venue unknown", which is the conservative
    reading and is stated rather than silent: not being able to see the book is
    not evidence that the book is empty.

    **``getattr`` with a default is not how you read this.** The first draft
    said ``list(getattr(portfolio, "open_positions", None) or ())``, and
    ``getattr(obj, name, default)`` swallows ``AttributeError`` *raised by the
    property* before any ``except`` can see it -- so a portfolio whose own read
    path raised ``AttributeError``, and any object with no ``open_positions`` at
    all, read as a flat book and got a plain ``SimulatedBroker``: fail-OPEN,
    through the one door the docstring above promises is shut.
    ``risk/portfolio.py`` reaches ``self._book.open_positions`` through two
    layers, so an internal ``AttributeError`` here is a shape, not a hypothesis.
    """
    try:
        positions = list(portfolio.open_positions)      # type: ignore[attr-defined]
    except Exception:
        log.exception("the book could not be read while deciding whether this "
                      "process may trade on a simulator; treating that as a "
                      "book held at a venue, because unknown is not zero")
        return StrandedBook(venue=VENUE_UNKNOWN, unreadable=True)
    lots: list[tuple[str, int, str]] = []
    venues: list[str] = []
    for pos in positions:
        away = _held_away_venues(getattr(pos, "venue", None))
        if not away:
            continue
        label = "+".join(away)
        lots.append((str(getattr(pos, "occ_symbol", VENUE_UNKNOWN)),
                     int(getattr(pos, "quantity", 0) or 0), label))
        for name in away:
            if name not in venues:
                venues.append(name)
    if not lots:
        return None
    return StrandedBook(venue="+".join(venues), lots=tuple(lots))


def ledger_venues(conn: object, *, fills: list | None = None) -> tuple[str, ...]:
    """Real venues this ledger has ever recorded a fill at, in first-seen order.

    **The open book is not the whole question.** ``stranded_book`` answers "is
    something held somewhere I cannot reach *right now*", and the review found
    the shape it misses: an unarmed process that boots with a **flat** book gets
    a ``SimulatedBroker`` and trades the session into the same store the real
    fills live in. That is not hypothetical -- fill_id 1 and 2 in the live store
    (a +1 buy at 13:47:29Z on 2026-09-14 and the -1 that closed it five minutes
    later, both ``venue='simulator'``) were written by exactly that path -- and
    it is the operator's requirement verbatim: "Only webull, no phantom or fake
    buys". ``max_concurrent_positions`` is 1 and this desk closes intraday, so
    flat-at-boot is the common state, not the rare one.

    The ledger is the evidence, and it is already on disk: ``load_fills`` reads
    ``fill.venue`` on every row. A store that has recorded a fill at a real
    venue is a real desk's store, whatever it happens to hold this minute, and a
    simulator writing into it manufactures the history the learning loop, the
    P&L tiers and the operator all read back as fact.

    A store that has never seen a real-venue fill answers ``()`` and nothing
    changes: a fresh laptop, every tmp-path store in the suite, and the Strategy
    Lab all stay on a plain ``SimulatedBroker``, byte for byte.

    ``VENUE_UNKNOWN`` is **not** counted. Here that is the safe direction rather
    than the timid one: a pre-venue-column archive is thousands of rows that
    never recorded provenance, and halting every desk that can reach one would
    be a permanent stop derived from an absence. The open-lot check above still
    counts unknown as held away, because an *open* lot of unknown provenance is
    a live contract that may be sitting at a venue; a *closed* one is history.

    Never raises: ``load_fills`` already answers ``[]`` on an unreadable ledger,
    and anything else it can throw is caught here, because the answer to "can I
    read the ledger" must not be a traceback out of ``build``.

    ``fills`` is a read already made. ``build`` passes the strict boot read the
    book was replayed from, so the book and the venue history are one read and
    one answer. Reading again here, leniently, meant a failure on the SECOND
    read answered ``[]`` -> ``()`` -> a ``SimulatedBroker`` for a flat Webull
    desk, although the first read had succeeded and knew better.
    """
    if fills is not None:
        return _venues_of(fills)
    try:
        rows = load_fills(conn)
    except Exception:
        log.exception("the trade ledger could not be read while deciding "
                      "whether this process may trade on a simulator")
        return ()
    return _venues_of(rows)


def _venues_of(rows) -> tuple[str, ...]:
    """Real venues named by ``load_fills`` rows, in first-seen order.

    The rule is :func:`tbot.risk.portfolio.real_venues_named`, called and not spelled again
    here: ``risk.portfolio`` says the two are one rule, and a second copy is how a sixth
    simulated-venue name gets added to one of them."""
    return real_venues_named(
        getattr(fill, "venue", None) for _order_id, _key, fill in rows)


class StrandedBookBroker(Broker):
    """A desk whose venue is not in this process, and that refuses to pretend.

    It is what ``build`` puts in the engine instead of a ``SimulatedBroker``
    when ``_live_broker`` returned ``None`` **and** either the book holds open
    lots opened somewhere other than here, or the ledger records that this
    desk's money has been at a real venue. It is not a degraded venue: it is the
    absence of one, made visible.

    **It extends the halt that already exists rather than adding a new one.**
    ``Engine.tick`` reads ``broker.last_health`` through
    ``tbot.ops.health.venue_halt_reason`` on every cycle, and a reading that
    says ``connected=False`` already stops entries *and* exits, sets
    ``CycleResult.venue_halt``, drops the capability ladder to ``L0_HALTED``,
    logs at ERROR and lights ``/api/webull``'s halt block with the stranded
    positions and what they cost. Five readers, all of them already written, all
    of them already exercised by ``tests/test_venue_halt.py``. A new field would
    have been a sixth surface for an operator to not be looking at.

    ``health()`` exists for the same reason: ``Service._venue_status`` decides
    what is remote by asking whether the broker has one at all, so having it
    publishes ``remote=True, connected=False`` to the dashboard on the very
    first cycle -- before a tick has recorded anything -- and the panel alarms
    from the reading while the cycle record is still empty.

    **The reading is recomputed, not remembered.** ``last_health`` on a real
    adapter caches the last round trip because a round trip is expensive. There
    is no round trip here, so "last" and "now" are the same reading, and
    recomputing means the halt names the lots that are stranded *this* cycle
    rather than the ones that were stranded at boot.

    Every order method raises. The engine never reaches them -- ``tick``
    returns at the halt, before reconcile, before exits and before entries --
    and that is exactly why they raise rather than returning something
    plausible: the one thing this class exists to prevent is a fill that never
    happened being written into the book as though it had.
    """

    def __init__(self, portfolio: object, *, venue: str,
                 traded_at: tuple[str, ...] = (), unreadable: bool = False,
                 no_venue: bool = False):
        self.portfolio = portfolio
        self.venue = venue
        self.no_venue = no_venue
        """Halted because no adapter is running, not because of anything held."""
        self.unreadable = unreadable
        """The ledger could not be read at boot, so the flat book says nothing."""
        self.traded_at = traded_at
        """Real venues the ledger recorded at boot; see :func:`ledger_venues`.

        Read once, unlike the book. A ledger only ever gains rows, and no row
        can be un-recorded, so "this store has been at a venue" is a fact that
        cannot become false while the process runs. The *book* is the half that
        moves, and that half is re-read on every call below.
        """

    def _reading(self) -> VenueHealth:
        stranded = stranded_book(self.portfolio)
        if stranded is None:
            # The lots have gone from the book since boot -- or there were
            # never any, and what shut this desk was the ledger. Either way
            # this process still has no adapter, so it still cannot open or
            # close anything at the venue, and an unarmed process that started
            # stranded stays shut until it is restarted. Saying
            # `connected=True` here would be a claim made on no evidence: the
            # venue has never been asked.
            stranded = StrandedBook(venue=self.venue,
                                    traded_at=self.traded_at,
                                    unreadable=self.unreadable,
                                    no_venue=self.no_venue)
        detail = stranded.describe()
        return VenueHealth(connected=False, detail=detail,
                           checked_at=dt.datetime.now(dt.UTC))

    def health(self) -> VenueHealth:
        return self._reading()

    @property
    def last_health(self) -> VenueHealth:
        return self._reading()

    def _refuse(self, what: str) -> BrokerError:
        return BrokerError(
            f"{what} was asked of a desk with no venue adapter: "
            f"{self._reading().detail}")

    def submit(self, intent: OrderIntent, idempotency_key: str) -> PlacedOrder:
        raise self._refuse("an order")

    def cancel(self, order_id: str) -> PlacedOrder:
        raise self._refuse("a cancellation")

    def get_order(self, order_id: str) -> PlacedOrder | None:
        raise self._refuse("an order lookup")

    def reconcile(self) -> list[PlacedOrder]:
        # Raises rather than returning `[]`, on the ABC's own instruction: an
        # empty list would declare the venue empty, and on the first cycle of a
        # process that is the statement that opens the desk on no evidence.
        raise self._refuse("a reconciliation")


def _read_ledger_at_boot(conn: object) -> tuple[list, str | None]:
    """``(fills, why_unreadable)``: the ledger read strictly, never raising.

    ``why_unreadable`` is ``None`` when the read succeeded -- including on a
    store with no fills at all, which is a real, empty answer -- and a short
    reason when it failed, in which case ``fills`` is ``[]`` and must NOT be
    taken for "no fills". ``build`` is not inside any ``try``, so the failure
    is reported rather than raised; a raise here is a process launchd
    relaunches every thirty seconds.
    """
    try:
        return load_fills(conn, strict=True), None
    except Exception as exc:
        why = f"{type(exc).__name__}: {exc}"
        log.error("LEDGER UNREADABLE AT BOOT (%s): the book cannot be rebuilt, "
                  "so it is unknown -- not flat -- and an unarmed desk is "
                  "halted rather than handed a simulator", why)
        return [], why


CAPITAL_COMMAND = "python -m tbot.capital"
"""The one place money is added or taken out. Named in every capital log line."""


def _read_capital_at_boot(conn: object, config: dict) -> tuple[list[CapitalEvent], str | None]:
    """``(events, why_unreadable)``: the capital table read strictly, never raising.

    Same contract as :func:`_read_ledger_at_boot`, for the same reason. **Unknown
    is not zero**: ``[]`` with ``why_unreadable`` set means "the table could not
    be read", not "no events", because a withdrawal that is on record and missing
    from the replay overstates the sizing base -- the loosening direction. The
    caller (``build``) turns a reason into a refusal to size new entries on the
    ARMED desk as well as the unarmed one (``config['capital_record_unknown']``,
    read by R2), because ``ledger_unreadable`` is consumed only by the unarmed
    desk's broker.

    With ``capital_events_enabled`` off nothing is applied and the table is not
    judged, but it IS looked at once, leniently, so that switching off over a
    withdrawal on record says so out loud (see :func:`_warn_switched_off`).
    """
    if not bool(config.get("capital_events_enabled", True)):
        _warn_switched_off(conn)
        return [], None
    try:
        return load_capital_events(conn, strict=True), None
    except Exception as exc:
        why = f"{type(exc).__name__}: {exc}"
        log.error("CAPITAL RECORD UNREADABLE AT BOOT (%s): money the operator added "
                  "or took out is unknown -- not absent -- so no new position is "
                  "sized until a read succeeds, and an unarmed desk is halted "
                  "rather than handed a base that may be overstated", why)
        return [], why


def _warn_switched_off(conn: object) -> None:
    """One WARNING when the capital ledger is OFF while a withdrawal is on record.

    Switching ``capital_events_enabled`` off (or reverting the code) makes the
    replay ignore the table, so withdrawn money comes back into the book and every
    cap is sized on it again -- the loosening direction, and not the free undo the
    rollback line suggests. Deposits and releases only tighten when ignored; a
    withdrawal is the case worth saying. Never raises.
    """
    try:
        withdrawn = sum(e.amount_cents for e in load_capital_events(conn)
                        if e.kind == "withdrawal")
    except Exception:
        return
    if withdrawn:
        log.warning(
            "capital_events_enabled is OFF and %s of withdrawals are on record: the "
            "book now includes that money again, so cash, the float and every cap "
            "are %s HIGHER than the money the operator actually left in. Switch it "
            "back on (TBOT_CAPITAL_EVENTS_ENABLED=true) and restart to size on the "
            "money that is really there", format_cents(withdrawn), format_cents(withdrawn))


def _warn_capital_rebased(events: list[CapitalEvent], capital: float) -> None:
    """One WARNING when `capital` is not the setting the events were recorded against.

    Replay is `opening capital + fills + events`: change `capital` afterwards and
    every figure shifts by the difference with nothing to say so. Never raises.
    """
    try:
        stale = capital_basis_mismatch(events, capital)
    except Exception:
        return
    if stale:
        log.warning(
            "the capital setting is now %s but capital events were recorded while "
            "it was %s: the whole history, events included, is re-based by the "
            "difference. Restore the setting, or use `%s` for money added or taken "
            "out; do not change `capital` for it", format_cents(round(capital * 100)),
            ", ".join(format_cents(c) for c in stale), CAPITAL_COMMAND)


def _desk_broker(portfolio: object, *, corrected_marks,
                 traded_at: tuple[str, ...] = (),
                 ledger_unreadable: str | None = None,
                 notifier: Notifier | None = None,
                 simulated_desk: bool = False) -> Broker:
    """A halt -- and a simulator only for a test that explicitly asked for one.

    Third and last in ``build``'s ``or`` chain, reached only when no broker was
    injected and no live venue was armed. **Trades execute only at Webull
    paper** (DESIGN-webull-only-trades-2026-09-28.md section 4), so this never
    hands a production process a simulator: it either returns a
    :class:`StrandedBookBroker`, which halts the desk every cycle and says why,
    or -- only when ``simulated_desk`` is True, which only the test suite can
    make so (:data:`_TEST_ONLY_SIMULATED_DESK`) -- an ordinary
    ``SimulatedBroker`` on a book that names no real venue.

    It asks two questions and either answer is enough to shut the desk with a
    reason that names it:

    * *is this book held somewhere this process cannot reach?* --
      :func:`stranded_book`, off the open lots. This is the 2026-09-22 shape:
      six Webull calls open, no adapter, a simulator that closed them.
    * *has this desk's money ever been at a real venue?* -- :func:`ledger_venues`,
      off the fill history, passed in as ``traded_at`` because only ``build``
      holds the connection.

    And a third that used to return a plain simulator: **neither**. A fresh
    host, a store whose only fills are its own simulator's, a laptop. Under the
    operator's rule that is not a reason to trade somewhere else, so it halts
    too, with ``no_venue`` set, and the reason says trades execute only at
    Webull paper.

    **The retired switch.** ``TBOT_ALLOW_SIMULATOR_ON_VENUE_BOOK`` used to make
    this return a simulator over a stranded book. It is not a parameter any
    more and nothing here reads it; ``build`` logs a WARNING that it is ignored.

    **Once, or every cycle?** Both, and the split is deliberate. *Which broker
    object* is decided once, here, because a broker cannot be swapped under a
    running engine without a window in which two of them are live. *Whether the
    desk is halted* is decided every cycle, inside ``StrandedBookBroker``, which
    recomputes the reading from the live portfolio each time ``Engine.tick``
    asks -- so a lot that arrives later is named by the halt, and the halt never
    goes stale.

    The one direction a boot-time choice could miss -- a simulated test desk
    that is handed a venue lot later in the same process -- is closed by
    construction: a ``SimulatedBroker`` stamps ``venue="simulator"`` on every
    fill it produces and its ``reconcile()`` returns only its own orders.
    ``test_a_simulator_desk_was_handed_a_venue_lot_mid_process`` asserts it.
    """
    stranded = stranded_book(portfolio)
    if stranded is None and ledger_unreadable:
        # The book was rebuilt from a ledger that could not be read, so it is
        # flat by construction and says nothing. Unknown is not zero: the same
        # answer `stranded_book` gives a book it cannot read.
        stranded = StrandedBook(venue=VENUE_UNKNOWN, unreadable=True)
    if stranded is None and traded_at:
        # Flat now, but this store is a real desk's record. `venue` is named
        # after the ledger's own label so `/api/webull` still matches it and
        # `is_webull` stays true -- the panel that has to alarm is the one
        # keyed on the venue name.
        stranded = StrandedBook(venue="+".join(traded_at), traded_at=traded_at)
    if stranded is None and simulated_desk:
        # The test suite's temporary stores, and only them (CV8).
        return SimulatedBroker(corrected_marks=corrected_marks)
    if stranded is None:
        # The desk that should be on Webull and is not (P5). Named "webull" so
        # `/api/webull` and the header keep alarming on the venue's name.
        stranded = StrandedBook(venue=WEBULL_VENUE, no_venue=True)
    halt_message = f"DESK HALTED AT BOOT: {stranded.describe()}"
    log.error("%s", halt_message)
    if notifier is not None:
        notifier.notify(halt_message, level="error")
    return StrandedBookBroker(portfolio, venue=stranded.venue,
                              traded_at=traded_at,
                              unreadable=bool(ledger_unreadable),
                              no_venue=stranded.no_venue)


WATCH_REQUEST_WORST_S = CONNECT_TIMEOUT_S + READ_TIMEOUT_S
"""The longest one watch request can take: the reader's connect plus read timeout, 5 s. The watch
starts a request only if this still fits before the next cycle is due (N1 of the verifier's note:
a tick of an option and a stock request against a 4 s margin ran the next cycle 5.75 s late)."""

WATCH_STOP_BEFORE_CYCLE_S = WATCH_REQUEST_WORST_S + 0.5
"""The sub-loop starts no tick in the last 5.5 s before the next cycle is due: one request's worst
case plus half a second of bookkeeping. The builder's :meth:`refresh` holds the same line for each
request inside a tick (it is told the budget and the worst case), so a tick never outlives its
gap even when both requests run to their timeouts. The reader's timeouts are per socket
operation, not a wall-clock total; a venue that trickles bytes can still exceed them, which is
the SDK's, not measured here."""

WATCH_MAX_FAILURES_IN_A_ROW = 3
"""Consecutive ticks that RAISED before the watch stops for the rest of the idle period and
leaves the wait to the plain wait the loop always had. A tick that merely read nothing is not a
failure; this counts bugs and broken seams."""

WATCH_WARN_EVERY_S = 60.0
"""A watch failure is logged at WARNING at most this often; the rest go to DEBUG (the 56,669
warnings pattern CLAUDE.md records, at twelve ticks a minute)."""

LIVE_TIERS_MIN_INTERVAL_S = 120.0
"""Spacing, in cycle-clock seconds, between two reads of the live strategy tiers for the page
(``Application._publish_live_tiers``). The engine reads the tiers only for a tagged candidate that
passed every risk rule, so the page's publish is the MAIN reader. Each read is a round trip to the
settings table, logs one INFO line and one WARNING per changed row, rewrites ``config_cache.json``
and re-declares the cycle seconds. Two minutes leaves the page's 15-minute tier age bound
(``TIER_MAX_AGE_S`` in the page) plenty of margin."""

# --------------------------------------------------------------------------------------------
# N2 and N3a (19 Nov 2026, docs/audit/research/loop-after-tick-budget-2026-11-19.md): the steps
# after the tick, timed and budgeted. **Module constants, not locked to paper in code: no
# settings row, no ``TBOT_*`` variable and no prod pin; a prod profile inherits them.** They only
# skip record-only work on a late cycle, so there is nothing to pin. Rollback is a revert of the
# G-loop commits and a restart (``TAIL_RESERVE_S`` very large turns the budget off).
TAIL_RESERVE_S = 3.0
"""Seconds of the cycle kept free at its end for the class A steps that follow and the idle wait."""

TAIL_NETWORK_MIN_ROOM_S = 10.0
"""A network step after the tick (the MACD/RSI watcher, the Postgres mirror) does not start with
less room than this. The watcher's own request deadline is 8 s."""

TAIL_LOCAL_MIN_ROOM_S = 4.0
"""A resumable or optional LOCAL step after the tick does not start with less room than this."""

TAIL_MAX_CONSECUTIVE_SKIPS = 5
"""A RESUMABLE step (class B) skipped this many cycles in a row is run on the next one, under its
own bounds, so a standing starvation cannot grow (the watcher's book re-asking up to 1,200 bars, the
mirror falling behind). Optional steps (class O) have no cap: they are counted and said."""

TAIL_MIN_CYCLE_S = TAIL_RESERVE_S + TAIL_NETWORK_MIN_ROOM_S + 2.0
"""A cadence shorter than the reserve plus one network step's room has no tail to budget (every
optional step would be skipped for ever), so the budget is off below it. The live cadence is 60 s."""

LATE_LINE_TOLERANCE_S = 1.0
"""The smallest lateness (seconds beyond ``cycle_seconds``) that writes the ``cycle_late:`` line."""

TAIL_TRACE_AFTER_S = 0.0
"""N2b (21 Nov 2026), OFF since 25 Nov 2026 (STALL-TRACER-OFF). ``0.0`` means off: nothing arms ``faulthandler`` and
nothing calls its cancel. **Why it is off.** At 02:46 ET on 25 Nov 2026 ``faulthandler``'s dump thread hung inside
CPython while it wrote the stack of the dashboard's thread (the log stops after ``fastapi/routing.py"`` with no line number;
a native sample of the live process showed that thread at 100 percent in ``PyUnstable_InterpreterFrame_GetLine`` and every
other thread waiting). ``faulthandler.cancel_dump_traceback_later()`` waits for the dump thread, so the loop blocked in the
cancel at the end of its cycle ("loop stalled for 316s; forcing a restart": the watchdog only sets a flag, it starts no new
loop thread), and the cancel waits while it holds the GIL, so EVERY Python thread stopped, the watchdog's and the dashboard's
among them (an arm cancels the old timer first, so an arm would have waited too): the loop, the log and the dashboard stayed
silent until the process was restarted. An earlier hang of the same kind (24 Nov, 04:41 ET) went unseen, the bot being flat
before the open. A diagnostic must never be able to stop the loop. **What it was.** If the steps after the tick were still running this many
seconds (25.0) after the tick returned, ``faulthandler`` wrote the stack of EVERY thread to stderr (the log). A healthy tail
is 3 to 10 s (``docs/audit/research/loop-after-tick-budget-2026-11-19.md`` section 7.2), the cycle is 60 s. It showed a wait
in ``getaddrinfo``, on the shared write lock or in sqlite, and what the dashboard thread did at the same moment. A module
constant, not a setting; nothing to pin on a prod profile (it places no order and changes no decision). To switch it back on
(NOT recommended): set this to ``25.0`` and restart. A safe replacement would format ``sys._current_frames()`` from a Python
thread (it holds the GIL, so no frame changes under it, and cancelling it never waits): not built."""

MIN_FORCED_STAGE_S = 3.0
"""The floor under the Postgres mirror's stage budget when the cycle has little room left, so a
forced run of the mirror can still copy rows: ``PostgresMirror.stage_budget_s`` is clamped to
``max(this, min(its own budget, room - 2))`` for the one call and put back after it."""

CYCLE_LATE_TOP_STEPS = 6
"""Steps named in the ``cycle_late:`` line (slowest first); the rest are counted."""

CYCLE_LATE_TOP_SUBSTEPS = 3
"""Sub-steps named under each step in the ``cycle_late:`` line."""

CYCLE_TIMER_MAX_RECORDS = 400
"""A timer left standing outside a cycle (a test, a raised cycle) cannot grow without bound."""


def _tail_clock() -> float:
    """The clock the tail's budget and the step timer read: the monotonic one. One function so a
    test patches one name and moves every step's clock (``_settle_postmortems`` keeps its own
    ``time.monotonic()``, which its pinned test patches through the ``time`` module)."""
    return time.monotonic()


def _tail_wall() -> float:
    """The wall clock (epoch seconds), for the ``cycle_late:`` line's second clock."""
    return time.time()


def _tail_cpu() -> float:
    """This thread's CPU seconds. Wall time far above it means the step waited (network, a lock,
    the interpreter's lock, a starved process); the two together say which."""
    return getattr(time, "thread_time", time.process_time)()


@dataclass(frozen=True, slots=True)
class _StepRecord:
    name: str
    parent: str | None
    wall_s: float
    cpu_s: float
    after_tick: bool


class _TimedStep:
    """One ``with self._step(name):`` block. Never raises: a step that cannot be timed is not an
    error, and an exception inside the block passes through untouched."""

    __slots__ = ("_after", "_c0", "_name", "_parent", "_t0", "_timer")

    def __init__(self, timer: _CycleTimer, name: str) -> None:
        self._timer, self._name = timer, name
        self._t0: float | None = None
        self._c0 = 0.0
        self._parent: str | None = None
        self._after = False

    def __enter__(self) -> _TimedStep:
        try:
            timer = self._timer
            self._parent = timer.stack[-1] if timer.stack else None
            self._after = timer.after_tick
            timer.stack.append(self._name)
            self._c0 = _tail_cpu()
            self._t0 = _tail_clock()
        except Exception:
            self._t0 = None
        return self

    def __exit__(self, exc_type, exc, tb) -> bool:
        try:
            timer = self._timer
            if timer.stack and timer.stack[-1] == self._name:
                timer.stack.pop()
            if self._t0 is not None:
                wall = _tail_clock() - self._t0
                cpu = _tail_cpu() - self._c0
                if len(timer.records) < CYCLE_TIMER_MAX_RECORDS:
                    timer.records.append(_StepRecord(self._name, self._parent, wall, cpu,
                                                     self._after))
                if self._name == "tick" and self._parent is None:
                    timer.after_tick = True
        except Exception:
            pass
        return False


class _CycleTimer:
    """The wall and CPU seconds of each step of ONE cycle, and the steps skipped for lack of time.

    **Writer:** ``Application.run_once`` on the loop thread, through ``Application._step`` (a
    ``with`` block around each stage; sub-steps nest by the blocks' own nesting). **Reader:** the
    ``cycle_late:`` line at the end of a late cycle and ``Application.last_cycle_steps`` (tests and
    a later page field). In memory only: nothing about it survives the cycle."""

    def __init__(self) -> None:
        self.started = _tail_clock()
        self.started_wall = _tail_wall()
        self.records: list[_StepRecord] = []
        self.skipped: list[tuple[str, int]] = []
        self.stack: list[str] = []
        self.after_tick = False

    def step(self, name: str) -> _TimedStep:
        return _TimedStep(self, name)

    def note_skip(self, name: str, streak: int) -> None:
        self.skipped.append((name, streak))

    def steps(self) -> list[tuple[str, float, float, str | None]]:
        """``(name, wall_s, cpu_s, parent)`` for every step of the cycle, in the order they ended."""
        return [(r.name, r.wall_s, r.cpu_s, r.parent) for r in self.records]

    def describe(self, *, total_s: float, wall_s: float, cycle_s: float,
                 watchdog_stalls: int | None, watchdog_idle_s: float | None,
                 load: tuple[float, int] | None) -> str:
        """The ``cycle_late:`` line: one sentence a reader can act on, slowest step first."""
        began = dt.datetime.fromtimestamp(self.started_wall, ET)
        late = max(0.0, total_s - cycle_s)
        parts = [f"cycle_late: the cycle that began {began:%H:%M:%S} ET ran {total_s:.1f} s "
                 f"against {cycle_s:.0f} s; the next cycle starts {late:.0f} s late."]
        top = [r for r in self.records if r.parent is None]
        tick = next((r for r in top if r.name == "tick"), None)
        if tick is not None:
            parts.append(f"Tick {tick.wall_s:.1f} s (cpu {tick.cpu_s:.1f} s).")
        subs: dict[str, list[_StepRecord]] = {}
        for r in self.records:
            if r.parent is not None:
                subs.setdefault(r.parent, []).append(r)

        def describe_step(r: _StepRecord) -> str:
            text = f"{r.name} {r.wall_s:.1f} s (cpu {r.cpu_s:.1f} s"
            inner = sorted(subs.get(r.name, ()), key=lambda s: -s.wall_s)[:CYCLE_LATE_TOP_SUBSTEPS]
            if inner:
                text += "; " + ", ".join(f"{s.name} {s.wall_s:.1f} s" for s in inner)
            return text + ")"

        after = sorted((r for r in top if r.after_tick), key=lambda r: -r.wall_s)
        if after:
            shown = after[:CYCLE_LATE_TOP_STEPS]
            text = ", ".join(describe_step(r) for r in shown)
            rest = after[CYCLE_LATE_TOP_STEPS:]
            if rest:
                text += f"; others {len(rest)} steps {sum(r.wall_s for r in rest):.1f} s"
            parts.append(f"After the tick, slowest first: {text}.")
        before = sorted((r for r in top if not r.after_tick and r.name != "tick"),
                        key=lambda r: -r.wall_s)[:CYCLE_LATE_TOP_STEPS]
        if before:
            parts.append("Before the tick: " + ", ".join(
                f"{r.name} {r.wall_s:.1f} s" for r in before) + ".")
        if self.skipped:
            parts.append("Skipped for lack of time: " + ", ".join(
                f"{n} ({k} in a row)" for n, k in self.skipped) + ".")
        parts.append(f"Wall clock {wall_s:.1f} s, monotonic {total_s:.1f} s.")
        if watchdog_stalls is not None:
            idle = "" if watchdog_idle_s is None else f" (idle {watchdog_idle_s:.1f} s now)"
            parts.append(f"Watchdog stalls {watchdog_stalls}{idle}.")
        if load is not None:
            parts.append(f"Load 1 min {load[0]:.1f} on {load[1]} cores.")
        return " ".join(parts)


# --------------------------------------------------------------------------------------------
# N16 slice 1 (19 Nov 2026, docs/audit/research/instant-sell-2026-11-19.md): the Sell lane's loop
# part. **Module constants, not locked to paper in code**: the switch that decides whether any of
# this runs is ``manual_close_fast_lane`` (paper default on, pinned off on a prod profile,
# ``MANUAL_CLOSE_FAST_LANE_PINNED``; G-exit's config hunk), and ``_fast_lane_wired`` re-checks it.
LANE_POLL_S = 1.0
"""The idle wait is cut into slices this long, and the manual-close request table is read after each
(only while a lot is held, the exchange is in session and the fast lane is wired). The Sell never
sets ``Application._wake``: that would run cycles back to back (a bare wake of the idle wait)."""

LANE_MIN_GAP_S = 5.0
"""At least this long between two passes of the Sell lane (a flood of clicks cannot spin the venue
path), and the cycle's own exit stage counts as one."""

LANE_MAX_READ_ATTEMPTS = 2
"""Passes one request gets in a cycle before the lane leaves it to the cycle (which sells it as it
always did, now also through the in-cycle read). The count is cleared at each cycle start."""

LANE_WARN_EVERY_S = 60.0
"""A poll that fails is logged at most this often (it runs once a second)."""

LANE_WORDS_MAX = 200
"""The longest ``words`` the lane's log line carries."""

LANE_MIN_ROOM_S = 8.0
"""A gap-time (or checkpoint, or post-cycle) pass starts only with at least this many seconds left before
the next cycle's deadline (L10, review of 20 Nov 2026). The pass is not a cycle: one that runs past the
deadline delays the next cycle and with it every OTHER lot's stop and target check, while the next cycle's
own exit stage (the T0 re-read and the in-cycle forced read) sells the requested lot at its start anyway.
8 s because a typical pass is 5 to 7 s (the instant-sell brief's estimate): it fits whole; the slow case
(about 16 s) can still run past the deadline by about 8 s, which is the bound this puts on the lateness.
Not measured: Friday's lane lines are the measurement."""

MANUAL_CLOSE_STALE_AFTER_S = 300.0
"""N16 slice 2a (20 Nov 2026): a ``pending`` Sell request for a contract the book no longer holds is
``expired`` at the first pickup after it is this old. A module constant, not locked to paper in code:
it acts only on a request row, and the dashboard and the CLI write one only on the paper profile
(``MANUAL_CLOSE_PINNED``). 300 s because a click and the pickup that sees its lot can race by a cycle
or two, and a request whose lot left the book in this very cycle is resolved ``applied`` by the cycle's
own diff first."""

MANUAL_CLOSE_REBUY_MARGIN_S = 10.0
"""N16 slice 2a: a request is not for the lot held now when that lot was opened more than this many
seconds AFTER the request was written. The margin covers a venue fill stamp a little ahead of this
host's clock (a lot is stamped by its own fill, a request by the host's wall clock) and a click in the
same second as the fill; a re-buy comes a cycle or more after the lot it replaces."""

LANE_LOCK_WAIT_S = 0.2
"""The most the lane's poll waits for the process-wide ``write_lock()`` (L1, review of 20 Nov 2026).
The page's panels take the same lock on the shared connection, and one held for 2.5 s across the cycle
deadline stretched the idle gap from 3.01 s to 5.11 s. A poll that cannot have the lock in this time is
skipped and made again one slice later (the engine's own exit-arms flush has the same rule:
``EXIT_ARMS_FLUSH_BUDGET_S``)."""


@contextlib.contextmanager
def _bounded_write_lock(wait_s: float):
    """``with _bounded_write_lock(0.2) as got:`` holds the shared write lock for the block when ``got``
    is true, and holds nothing when the lock could not be had within ``wait_s`` (the block must then do
    nothing that needs it). The lock is reentrant, so reads inside the block that take it again do not
    wait."""
    lock = write_lock()
    got = lock.acquire(timeout=max(0.0, wait_s))
    try:
        yield got
    finally:
        if got:
            lock.release()


def _lane_line(result: Any, *, requested_at: dt.datetime | None, seen_at: dt.datetime | None,
               trigger: str) -> str:
    """The one timing line of a Sell-lane pass for ONE lot, built from the engine's ``ExitResult``
    (N16, instant-sell brief section 3.8), so Friday's click-to-order time can be measured from the
    log. Every offset is from the request's ``requested_at`` (the click).

    ``manual close lane: <occ> click HH:MM:SS.mmm, seen +0.4s, reconcile +3.1s (ran) | reconcile
    skipped, read +3.7s (1 request, ok) | read none (0 requests, skipped: <why>), order +5.6s |
    order none, outcome closed|sent|failed: <words>, trigger poll|checkpoint|after-cycle``

    A step that did not happen says so (unknown is not zero): it never prints ``+0.0s``. Pinned by
    ``tests/test_sell_lane_loop.py`` against the pattern the data monitor reads. Never raises.
    """
    try:
        def offset(at: dt.datetime | None) -> str | None:
            if at is None or requested_at is None:
                return None
            return f"{(at - requested_at).total_seconds():+.1f}s"

        occ = str(getattr(result, "occ_symbol", "?"))
        click = ("unknown" if requested_at is None else
                 f"{requested_at.astimezone(ET):%H:%M:%S}.{requested_at.microsecond // 1000:03d}")
        seen = offset(seen_at)
        reconcile_at = offset(getattr(result, "reconcile_at", None))
        if getattr(result, "reconcile_ran", False) and reconcile_at is not None:
            reconcile = f"reconcile {reconcile_at} (ran)"
        else:
            reconcile = "reconcile skipped"
        requests = int(getattr(result, "read_requests", 0) or 0)
        note = " ".join(str(getattr(result, "read_note", "") or "none").split())
        read_at = offset(getattr(result, "read_at", None))
        read = (f"read {read_at if read_at is not None else 'none'} "
                f"({requests} request{'' if requests == 1 else 's'}, {note})")
        order_at = offset(getattr(result, "order_at", None))
        words = " ".join(str(getattr(result, "words", "") or "").split())[:LANE_WORDS_MAX]
        return (f"manual close lane: {occ} click {click}, seen {seen if seen is not None else 'unknown'}, "
                f"{reconcile}, {read}, order {order_at if order_at is not None else 'none'}, "
                f"outcome {getattr(result, 'outcome', '?')}: {words}, trigger {trigger}")
    except Exception:
        return f"manual close lane: the timing line could not be built, trigger {trigger}"


_PAGE_READ = threading.local()
"""``quiet`` is set on a thread only while that thread is inside :func:`_quiet_page_read`."""


_ROUTINE_PAGE_READ_WARNINGS = (
    # One line per settings row that differs from its default, whichever way it is worded
    # (`tbot.storage.config_sync.describe`: every variant carries this phrase).
    "the settings table says",
    # One line per row the environment overrules (`config_sync.apply_overlay`).
    "ignored: the environment sets it explicitly",
)
"""The fixed text of the two WARNINGs the settings read writes once per row on EVERY read, and
nothing else. Pinned against the real writers by ``tests/test_live_tier_publish.py``."""


class _QuietPageRead(logging.Filter):
    """While THIS thread holds the page's settings read, drop INFO and the routine per-row lines.

    The read logs one INFO line and one WARNING per settings row that differs from its default
    (``tbot.storage.config_table`` and ``tbot.storage.config_sync``). The boot read and the
    engine's own gate read must keep logging every row, so the filter is thread-local and is on
    only inside :func:`_quiet_page_read`: another thread, and this thread outside the read, log
    as before. **Only the routine lines are dropped** (:data:`_ROUTINE_PAGE_READ_WARNINGS`, by
    their own fixed text): every other WARNING and every ERROR passes, because "last-known-good
    settings unreadable", "could not cache the settings" and "could not reconcile the settings
    table" are each something the operator has to be told, and the filter used to drop them all
    whenever the page happened to be the reader (G9 re-verification, NN1).
    """

    def filter(self, record: logging.LogRecord) -> bool:
        if not getattr(_PAGE_READ, "quiet", False) or record.levelno >= logging.ERROR:
            return True
        if record.levelno < logging.WARNING:
            return False
        try:
            text = record.getMessage()
        except Exception:                       # a record that cannot be read is not routine
            return True
        return not any(routine in text for routine in _ROUTINE_PAGE_READ_WARNINGS)


for _logger_name in ("tbot.storage.config_table", "tbot.storage.config_sync"):
    logging.getLogger(_logger_name).addFilter(_QuietPageRead())


@contextlib.contextmanager
def _quiet_page_read():
    """Hold the quiet filter on for the page's settings read; cleared in a ``finally``."""
    _PAGE_READ.quiet = True
    try:
        yield
    finally:
        _PAGE_READ.quiet = False


def _watch_exchange_note(wall: dt.datetime) -> str | None:
    """Why the exchange is not in session at ``wall`` (aware), or ``None`` when it is.

    From the exchange calendar (``session_for``), the Eastern date and the session's own bounds:
    never a hard-coded time, never UTC, and an early close is the calendar's own 13:00
    (CLAUDE.md section 1). Half-open ``[open, close)``, as an order is. Never raises: a calendar
    that cannot be read says so and the watch waits (the plain wait the loop always had).
    """
    try:
        local = wall.astimezone(ET)
        session = session_for(local.date())
        if session is None:
            what = "a weekend" if local.weekday() >= 5 else "an exchange holiday"
            return (f"the exchange is closed ({local:%A %d %b %Y} is {what}); the watch reads "
                    f"nothing outside the session")
        if session.contains(wall):
            return None
        side = "before the open" if wall < session.open else "after the close"
        return (f"the exchange is closed ({side}; today's session is "
                f"{session.open.astimezone(ET):%H:%M}-{session.close.astimezone(ET):%H:%M} ET); "
                f"the watch reads nothing outside the session")
    except Exception as exc:
        return f"the exchange calendar could not be read ({type(exc).__name__})"


@dataclass
class HeldWatch:
    """The held-position watch's wiring and the memory it may lose (HELD-WATCH-A).

    **Nothing in memory is relied on.** Every field below the settings is a counter or a log
    throttle; a restart zeroes them and the watch behaves the same: the shared rate ledger still
    carries the window, the first scan re-teaches the reservation its request count, and the
    recorder reads its own file back for its keys. The settings are read once at build, from the
    same post-overlay ``config`` every other consumer reads.

    ``mode`` is ``publish`` or the object is never built (``off`` builds nothing: the loop is
    then the loop it was), and ``act`` does not exist (``config.HELD_WATCH_MODES``).
    """

    builder: WebullChainBuilder
    mode: str
    seconds: float
    max_requests_per_60s: int
    suspend_warm: bool
    recorder: HeldWatchRecorder | None = None
    stop_before_cycle_s: float = WATCH_STOP_BEFORE_CYCLE_S
    host_clock: HostClock = real_host_clock
    """Wall clock (aware) and monotonic seconds, read together: the same pair the engine's own
    sleep guard reads, so a test puts a machine to sleep without sleeping."""
    ticks: int = 0
    failures_in_a_row: int = 0
    warned_at: float | None = None
    last_status: tuple | None = None
    period: dict = field(default_factory=dict)


@dataclass
class Application:
    config: dict
    engine: Engine
    fetcher: Fetcher
    registry: SourceRegistry
    dashboard: DashboardState | None = None
    watchdog: Watchdog = field(default_factory=lambda: Watchdog(timeout_s=300.0))
    checkpoint: Checkpoint | None = None
    restarts: list[Restart] = field(default_factory=list)
    notifier: Notifier | None = None
    """Best-effort webhook notification, armed only by ``TBOT_NOTIFY_WEBHOOK_URL``.

    FM13/CAP-3: there used to be no notification path anywhere in ``src/``, so
    a 61 MB log with 347 unread ``ERROR`` lines was the only record of a
    failure nobody could act on until they went looking. Disabled by default
    -- see :mod:`tbot.ops.notify` -- and never on the loop's critical path: a
    failed send is caught and logged inside ``Notifier`` itself.
    """
    learning: LearningLoop | None = None
    quote_reader: object | None = None
    bar_stage: object | None = None
    """The Webull bar book's loop-side owner (:class:`_BarStage`, WB-D).

    ``run_once`` stamps its cycle clock FIRST and asks the endpoint at most once;
    ``get_regime`` and the Opening Drive read the book through it at that same
    clock. ``None`` (a hand-built ``Application``) means no stage; a built one
    is always a stage, and in ``off`` mode it does nothing at all.
    """
    premarket_volume_provider: object | None = None
    """BACKLOG.md 5c.2: a callable ``(at) -> float | None`` returning today's
    pre-market volume so far, or ``None`` -- the slot for the one precursor
    `docs/PRD-shock-detector.md` section 3 measured (pre-market volume >= 8x
    normal lifts shock-day probability from 9.8% to 42.8%).

    ``None`` (the default, and true of every live boot as of 2026-10-28) means
    no live pre-market volume source exists anywhere in this codebase: the
    StockAnalysis extended quote (`data/quote.py`) carries no volume field at
    all, its own intraday chart carries no pre- or post-market bars
    (`data/bars.py`'s `eastern_from_vendor_epoch` docstring), and the Webull
    bar book only ever fetches `_in_session` (09:30-16:00 ET). Record-only,
    like `bar_stage`: `_record_premarket_volume_flag` does nothing while this
    is `None` rather than inventing a number -- unknown is not zero.
    """

    spot_rotation: object | None = None
    """The rotating real-time underlying, polled once a cycle in ``run_once``.

    Held here rather than inside ``get_marks`` because ``get_marks`` is called
    twice a cycle -- once by the engine for the exit rules and once by the
    dashboard -- and polling there would double the request rate at every
    source, which is the behaviour that got this project 429'd off Yahoo.
    ``run_once`` asks; everything else reads the readings already taken.
    """

    standby_stockanalysis_spot: bool = True
    """Design §11.3: is the stockanalysis quote noted into the spot consensus?

    Default ON, matching every other standby switch. `0` on
    ``TBOT_STANDBY_STOCKANALYSIS`` removes only this contribution to the spot
    ROTATION -- the same client's five-minute/daily bar chart is a separate
    concern and keeps running. Read once at `build` time (a standby switch is
    a host decision, read at construction, like every other one here) and
    carried on the instance because `_record_quote_spot` is called from
    `run_cycle`, not from `build`.
    """

    lab: StrategyLab | None = None
    """The Strategy Lab, run after the cycle and never inside it.

    It has no way to reach a venue -- its broker is the internal simulator and
    its money is invented -- but it is still kept downstream of the trading
    decision on the same principle as learning: a failure to run the experiment
    must not stop the bot trading, and a failure to trade must not stop the
    experiment.
    """

    conn: object | None = None
    mirror: object | None = None
    """Postgres mirror. Optional by design -- the bot runs indefinitely without
    it, and a write that cannot reach Supabase is queued on local disk."""

    apply_shadow_auto_promotion_row: Callable[[str, Any, str], Any] | None = None
    """SHADOW-AUTO-PROMOTE (9 Nov 2026): the ONE closure in this codebase that may write a
    live settings row with no human approval step first. Built in :func:`build` over the
    SAME ``settings``/``ConfigTable`` instance the boot sequence already built, calling the
    SAME write path ``python -m tbot.storage.config_sync --set`` itself uses
    (:func:`tbot.storage.config_sync.apply_tuned_row`) -- never a second, divergent write
    path -- the identical shape ``Engine.refresh_promoted_strategies`` already uses for READ
    access to the same table. ``None`` for a hand-built ``Application`` (every test that does
    not explicitly wire this up): :meth:`_run_shadow_auto_promotion` then does nothing, the
    same "no callback, no action" discipline ``Engine.refresh_promoted_strategies`` already
    has."""

    settings_status_reader: Callable[[], dict[str, Any]] | None = None
    """CACHE-BOOT-WARNING (25 Nov 2026): ``ConfigTable.status()`` of the SAME ``settings`` instance :func:`build` loaded, or ``None`` for a
    hand-built ``Application`` (then :meth:`_publish_settings_status` does nothing). **Writer / cycle.** The table writes its own state at
    every ``load`` (boot, the page's tier read every 120 s, the engine's tier gate); this field only reads it, once a cycle, in the loop's
    own ``try``, with no I/O. **Reader / seen.** ``DashboardState.settings_status``, ``/api/resilience`` ``settings`` and the resilience
    panel. **Restart.** Nothing relied on. Places no order and reads no setting."""

    option_book: object | None = None
    macd_rsi: MacdRsiRuntime | None = None
    """The MACD/RSI strategy's wiring (:class:`MacdRsiRuntime`), or ``None`` for a hand-built
    ``Application``: ``_record_macd_rsi`` then does nothing."""
    macd_rsi_watcher: MacdRsiWatcher | None = None
    """The RECORD-ONLY MACD/RSI watcher (TSLA only: its pre-market look from 08:00 ET and its
    second shadow profile, ``learned_15m``; SPY and QQQ were removed on 20 Nov 2026, N13), or
    ``None``: switched off, a prod profile, real-money credentials, a reporting process or no Webull
    data reader.
    **Writer:** :func:`build`, once (:func:`_build_macd_rsi_watcher`). **Reader:**
    :meth:`_run_macd_rsi_watcher`, once a cycle after the tick, inside its own ``try``. **Visible:**
    ``GET /api/watch_macd_rsi`` and the MACD/RSI tab. **Across a restart:** nothing in it is relied
    on; the day's file under ``macd_rsi_watch/`` is the state. Places no order; see
    ``docs/macd-rsi-pages.md``."""
    market_lane: MarketLane | None = None
    """The RECORD-ONLY market lane (F16, 24 Nov 2026): the market ETFs' one-minute bars, ONE batched request a
    cycle, in session, after the tick. ``None``: switched off, a prod profile, real-money credentials, a
    reporting process, no Webull data reader or the host's bar switch off. **Writer:** :func:`build`, once
    (:func:`_build_market_lane`). **Reader:** :meth:`_run_market_lane`, once a cycle after the tick, inside
    its own ``try`` (nothing that trades reads what it writes). **Across a restart:** the bar files under
    ``bars/`` are the state. Places no order; see ``tbot.data.market_lane``."""
    """The per-contract Parquet record, written in ``_record_history``.

    Independent of :attr:`conn` on purpose. The two stores answer different
    questions and share no failure: sqlite holds the twelve aggregate numbers
    per snapshot, this holds the contracts, and a host with no database must
    still be able to record the book. ``None`` means no recorder was built,
    which is a supported configuration and not an error.
    """
    premarket: object | None = None
    """The watch-only pre-market call (:class:`PremarketRecorder`, PM-A; wired by PM-C).

    ``None`` unless ``premarket_recorder_enabled`` is true AND this is not a
    ``read_only`` process: a reporting build beside the live service writes
    nothing it does not own. With ``None`` the stage is a single comparison and
    the loop is the loop it was. It never places, sizes or blocks anything and
    nothing that trades reads what it writes.

    The four things CLAUDE.md asks of a feature. **Writer, and its cycle:**
    :meth:`_record_premarket` from ``run_once`` every cycle, after the history
    write; it writes only in the call window ``[09:25, 09:30)`` ET, on the first
    cycle at or after the open (``missed``), and while grading. Its inputs come
    from writers that already run every cycle (the quote the cycle fetched, the
    engine's clusters, the feed registry, ``gex_levels``, the Webull bar book).
    **Reader, and where visible:** the boot line at every start (including the
    07:00 kickstart), the per-cycle ``premarket:`` log line,
    ``scripts/premarket_report.py`` by hand; the panel and ``/api/premarket`` are
    PM-B and not built, so until then a row has no page. **Across a restart:**
    every row is on disk keyed by ``(market_date, symbol)``; only the last error
    text of a ``missed`` morning is memory. **Which venue:** none -- it reads
    market data, never an account.
    """
    _premarket_feed: object | None = None
    """The recorder's five providers (:class:`_PremarketFeed`), bound to objects the
    loop already holds. ``run_once`` tells it the cycle's start before the recorder
    runs, which is what makes a quote older than this cycle not an input."""
    market_detail_log: object | None = None
    """The GEX-by-strike/flow-top/near-the-money-chain recorder (``MarketDetailLog``,
    MARKET-DETAIL-LOG, 9 Nov 2026 -- the operator's own words, "store all the
    day-to-day data... all the GEX values and everything... so that in the future we
    can use it"). Built unconditionally in :func:`build` (always on, like
    ``chain_summary``/``gex_levels``'s own recorder; there is no switch to read, and
    nothing here can place or size an order). Written from :meth:`_record_history`,
    once per engine cycle, from the SAME snapshot ``record_snapshot`` already derives
    ``chain_summary``/``gex_levels`` from -- never a second fetch. ``None`` only in a
    hand-built ``Application`` that never passed one (most unit tests), in which case
    the write is a single ``is None`` check and the cycle is unaffected, the same
    discipline every other optional recorder on this class already follows.
    """
    _quote_read_s: float | None = None
    """How long this cycle's ``quote_reader()`` took to answer, in seconds, or ``None``
    when it raised or has not run. ``StockAnalysisQuoteClient.fetch`` stamps
    ``fetched_at`` BEFORE the request, so the vendor's last print can be stamped after
    ``fetched_at`` and before the response; the pre-market call clock is the request
    start plus this (:func:`_premarket_clock`). Measured, never assumed, and monotonic:
    a duration is the same in a replay's synthetic clock and the wall clock."""
    _stop: bool = False
    """Shut the process down. Set once and never cleared."""
    _restart_loop: bool = False
    """Break the current loop and come back. Cleared by the loop that acts on it.

    A separate flag from ``_stop`` because the two mean opposite things, and
    sharing one cost a stop: ``request_stop_loop`` raised ``_stop`` and had a
    timer thread clear it half a second later, so a SIGTERM arriving inside that
    window was silently withdrawn and the process went on trading. ``_stop`` is
    also what the watchdog thread reads to decide whether to keep watching, so
    for that half second every observer was told the wrong thing.
    """
    _wake: threading.Event = field(default_factory=threading.Event, repr=False)
    """Set by either stop request, so the loop's between-cycle wait ends at once.

    The wait used to be ``time.sleep`` of the rest of the interval, so a stop
    asked for in the gap was acted on up to a full cadence later -- sixty
    seconds on the live loop, three times launchd's twenty-second grace before
    it escalates SIGTERM to SIGKILL.
    """
    _iterations: int = 0
    """Loop iterations attempted, raised or not. Read by ``_watch``.

    A beat proves a cycle *succeeded*; this proves the loop is still *turning*.
    The watchdog needs both: a loop whose every cycle raises never beats, and
    it is alive -- the supervisor's restart is its remedy, not a process exit.
    Only a loop that has neither beaten nor turned is hung.
    """
    read_only: bool = False
    """A reporting process (``--status``, ``--lab``) beside a live service.

    It holds no instance lock, so its ``close`` must not write the files the
    service owns: ``lessons.json`` and its one ``.bak`` generation, the lab's
    heartbeat and the option book. See ``close``.
    """
    state_archive: object | None = None
    """The learning archive (LEARNING-ARCHIVE, 22 Nov 2026), or ``None`` (a reporting process, or `learning_archive_enabled`
    off). Written only by the service: the sweep after the tick (`_run_state_archive`) and the bounded final sweep in `close`."""
    host_clock_watch: object | None = None
    """The host-clock alarm's watch (HOST-CLOCK-ALARM, 25 Nov 2026), or ``None`` (a reporting process). Reads the ledger once a cycle after the
    tick (`_run_host_clock_watch`, a class-O tail step) and publishes its reading to the page; it writes a log line and nothing else."""
    webull_chain_armed: bool = False
    """Whether this host's environment armed the `webull_chain` switch --
    ``"chain" in webull_armed_for(env)`` at `build` time (N8, design §2.1).

    `webull_chain` is now registered unconditionally either way (WO-C), so
    `--status` cannot tell an armed host from an unarmed one by asking whether
    the source is *registered* any more -- it always is. This is that
    decision, carried onto the instance so `_print_status` can report armed
    or unarmed rather than a source presence that no longer varies.
    """
    _closers: list = field(default_factory=list)
    discovered_entries: list = field(default_factory=list)
    """Entry fills venue discovery booked since ``_learn`` last ran.

    Written by ``build``'s ``_on_order`` -- every ``DiscoveredBooking`` the
    engine hands the ledger -- and drained by ``_learn``. Discovery books a
    late fill through ``apply_fill`` and the ledger and never appends it to
    ``result.orders``, which was the only list ``_learn`` read, so an entry
    whose cancel failed and which filled a minute later was never learned
    from at all. Not persisted: a restart rebuilds lessons from what the loop
    already saved, and an order discovered after a restart carries no recorded
    belief to grade.
    """
    _last_news_batch: object | None = None
    """The item batch ``_record_news`` last wrote, held for identity only.

    A cycle whose chain took the whole ingest budget does not poll news at all,
    and the poller then still holds the previous cycle's list -- the same
    object. Writing it again is harmless (every key is deterministic) but it is
    a few hundred upserts that record nothing, so the repeat is refused on
    identity, exactly as ``_last_lab_snapshot`` refuses a repeated chain.
    """
    _postmortem_ran: bool = False
    """Has ``_settle_postmortems`` run since this process started?

    The first cycle after a start always runs it: that is the catch-up that
    explains every day the stage was not alive for. Nothing is persisted, on
    purpose -- the rows are in the ledger and an unsettled trip is found by its
    key, so a restart loses this flag and the retry time below and nothing else.
    """
    _postmortem_fill_id: int | None = None
    """``MAX(fill_id)`` when the stage last looked. A quiet minute (no new fill)
    costs one indexed read and stops there."""
    _postmortem_retry_at: object | None = None
    """When to ask again, set while a trip is waiting on the book, the book
    could not be read, or the two-a-cycle cap left more to do."""
    _capital_logged: set = field(default_factory=set, repr=False)
    """Capital-pickup messages already said, so a row that STAYS refused (or a read
    that keeps failing) is logged once per process, not every 60-second cycle --
    the 56,669-warnings pattern CLAUDE.md records. In memory only: a restart says
    it again once, which is the same cadence the boot replay uses."""
    _post_exit_tracked: dict = field(default_factory=dict, repr=False)
    """OCC symbol -> ``{"closed_at": datetime, "exit_price": float | None, "exit_reason": str |
    None, "cutoff": datetime}`` for a position closed recently enough that
    :meth:`_record_post_exit_trace` is still sampling its book (OPERATOR-MANUAL-CLOSE part B).

    In memory only, on purpose, exactly like :attr:`_postmortem_ran`: a restart loses whatever
    remainder of a window was still open, and the rows this process already wrote stay on disk
    and are still readable -- a shorter trace after a restart, never a corrupted one. Dropped
    once ``cutoff`` passes; see that method's own docstring for what sets it and why the bound
    is a judgment call, not a measured value."""
    _capability_key: object | None = None
    """``(held level, target level, live reason)`` as last written to
    ``capability_event`` by this process, or ``None`` before the first write.

    ``None`` is what makes the first call after a boot always write: the ladder
    restarts at L0 and re-earns each rung, and a restart that left no row looks
    like a halt. Held in memory only; the rows themselves are in the ledger.
    """
    _last_session_date: object | None = None
    """The Eastern trading date whose exchange session is already recorded.

    The row is a statement about the NYSE calendar and the calendar does not
    change during a session, so re-deriving and re-writing it 1,300 times a day
    would take the trading loop's own write lock to say a thing that was
    already true at 09:30. Held here so the write is attempted once a date, and
    set only on success, so a transient failure is retried on the next cycle
    rather than skipped for the day.
    """

    _last_lab_snapshot: object | None = None
    """The chain the lab has already traded.

    The snapshot rather than the view, because the view can now be built in two
    places -- by the proposer, and by the lab when the desk did not propose --
    and two views of one instant are distinct objects, so identity would stop
    refusing a repeat. A cycle that fetched no chain leaves the previous
    snapshot in place, and a lab that re-ran on it would open a second position
    against the same instant: two entries the market never offered twice.
    """

    held_watch: HeldWatch | None = None
    """The held-position watch (HELD-WATCH-A), or ``None``.

    ``None`` is ``held_watch_mode: off``, a build with no Webull reader, and a reporting process
    (``read_only``): in every one the idle wait is the plain ``self._wake.wait`` it always was.
    **Writer:** :func:`build`, once. **Reader:** :meth:`run`, at the end of every cycle, through
    :meth:`_watch_until`. **Visible:** the published readings on ``/api/positions``,
    ``/api/account`` and ``/api/health``, the per-period INFO line, and the recorder's file.
    **Across a restart:** nothing in it is relied on (see :class:`HeldWatch`).
    """
    cadence: CadenceMonitor | None = None
    """The loop's own rhythm (CADENCE-GUARD, ``docs/host-cadence.md``), or ``None``.

    **Writer:** :meth:`_observe_cadence`, once per cycle on the loop thread, right
    after ``Engine.begin_cycle`` and before ``Engine.tick``. **Readers:** the
    capability ladder through the critical ``host_cadence`` source (the status the
    cycle's start fixed), ``/api/status`` ``cadence`` and the dashboard's global
    strip (the open gap, which keeps growing while the loop is silent), the
    ``session_gap`` WARNING, and the degraded windows the shadow record excludes.
    **Across a restart:** the instants are memory; the latest is also on disk
    (``heartbeat``) and every closed gap is a ``host_gap`` row, so the first cycle
    of a new process is measured against the previous process's last. ``None`` is a
    hand-built ``Application``: the loop is then the loop it was.
    """
    _wake_watcher: object | None = field(default=None, repr=False)
    """The poll thread that notices a host wake within seconds (:class:`WakeWatcher`)."""
    _woke_early: bool = False
    """The wake poll cut the loop's idle wait short; ``run`` clears ``_wake`` for it so the
    shared stop event is not left set (which would make every later wait return at once)."""
    _cycle_running: bool = False
    """True from the moment :meth:`run` hands control to :meth:`run_once` until it returns or
    raises. The watch reads it and asks nothing while it is set: a tick is the idle gap's, and a
    tick inside a cycle would race the engine for the venue's request window and its own state
    (``test_the_watch_ran_while_a_cycle_was_running``)."""
    _live_tiers_read_at: dt.datetime | None = field(default=None, repr=False)
    """The cycle clock of the last SUCCESSFUL live-tier read (:meth:`_publish_live_tiers`); it
    spaces the settings re-reads at least ``LIVE_TIERS_MIN_INTERVAL_S`` apart. A failed read
    does not set it, so the next cycle tries again."""
    _cycle_timer: _CycleTimer | None = field(default=None, repr=False)
    """The step timer of the cycle that is running (N2), or ``None`` between cycles. Set at the top
    of :meth:`run_once`, cleared at its end and by :meth:`run`'s ``finally``; ``_step`` outside a
    cycle is a no-op. In memory only."""
    _tail_streaks: dict = field(default_factory=dict, repr=False)
    """Step name -> cycles in a row it was skipped for lack of time (N3a). Reset by a cycle that
    ran the step. In memory only: a restart starts every count again, and nothing needs to persist
    (each skipped step resumes by its own cursor, gate or count)."""
    last_cycle_steps: list = field(default_factory=list, repr=False)
    """``(name, wall_s, cpu_s, parent)`` for every timed step of the last finished cycle (N2). Read
    by tests and kept for a later page field; the log line is the reader tonight."""
    _lane_loop_ok: bool = False
    """True only inside :meth:`run` of an INDEFINITE run (``max_cycles`` is ``None``): the Sell lane
    (N16) is for the service. A finite run (``--once``, ``--cycles N``, a test calling ``run_once``)
    asked for a count and reads what came back, so it never polls or runs a pass."""
    _lane_clock: HostClock | None = field(default=None, repr=False)
    """The host clock the lane reads (wall and monotonic together), or ``None`` for the held
    watch's own clock and then the real one. A test steers time through this."""
    _lane_memory: dict = field(default_factory=dict, repr=False)
    """Request id -> ``[passes, not_before]`` (monotonic seconds): the lane's per-request limits.
    Cleared at each cycle start. In memory only: a restart forgets it, and the first pass after a
    restart is the cycle's (the engine refuses a pass until it has reconciled)."""
    _lane_last_pass_mono: float | None = field(default=None, repr=False)
    """Monotonic instant of the last pass (or of a cycle that handled a request): ``LANE_MIN_GAP_S``
    is counted from it."""
    _lane_gap_passes: list = field(default_factory=list, repr=False)
    """``(trigger, symbols, started, ended)`` (gap-clock monotonic seconds) of every gap-time pass since
    the last cycle started, so a cycle that STARTS late because a pass ran past its deadline can say so
    (L9: the ``cycle_late:`` line measures only ``run_once``'s own duration). The checkpoint's pass is
    inside the cycle and is a timed step (``sell_lane``), so it is not listed here."""
    _lane_declined: set = field(default_factory=set, repr=False)
    """Request ids the lane left to the cycle for lack of room (:data:`LANE_MIN_ROOM_S`) this cycle, so
    the line that says so is written once per request and cycle. Cleared at each cycle start."""
    _lane_unresolved: set = field(default_factory=set, repr=False)
    """Symbols a Sell-lane pass saw leave the book whose resolution the lane could not make (F-L1b): the
    post-pass steps (resolve the request, seed the post-exit trace, pick the table up again) wait at most
    :data:`LANE_LOCK_WAIT_S` for the shared write lock, and on a miss the symbols are kept here. The next
    cycle resolves them at its top, BEFORE its own pickup, then clears the set. A lane close is not in
    the next cycle's ``closed_now`` diff (the lane closed it), so without this a sold lot's request would
    stay ``pending`` and sell a later re-buy of the same contract. In memory only: a restart forgets it
    (the row stays ``pending`` on disk; slice 2a's cleanup resolves it)."""
    _stale_warned_mono: float | None = field(default=None, repr=False)
    """Monotonic instant of the last traceback from a failed stale-request expiry (slice 2a, M6), so the
    lane's once-a-second poll writes one a minute and not 60."""
    _lane_warned_mono: float | None = field(default=None, repr=False)
    """Monotonic instant of the last warning from the poll, so a failing poll (once a second) is
    said once a minute, not 60 times (the 56,669-warnings pattern)."""

    # ------------------------------------------------------------ persistence
    def save_checkpoint(self) -> None:
        """Write what a replacement process would need to resume.

        Positions live in the ledger, which is already durable. What is written
        here is the operator-facing state a fresh process cannot rebuild from
        the ledger alone: how long it has been running, what it last saw, and
        how many times it has had to come back.
        """
        if self.checkpoint is None:
            return
        self.checkpoint.save({
            "cycles": self.engine.cycles,
            "cash": self.engine.portfolio.cash,
            "open_positions": len(self.engine.portfolio.open_positions),
            "level": str(self.engine.ladder.level),
            "beats": self.watchdog.beats,
            "restarts": len(self.restarts),
        })

    def resume(self) -> dict:
        """What the previous process left behind, if anything."""
        return self.checkpoint.load() if self.checkpoint else {}

    supervisor: Supervisor | None = None

    def request_stop_loop(self) -> None:
        """Break the current loop so the supervisor restarts it.

        Distinct from ``request_stop``, which means shut down. This means come
        back, and it must never be confused with the other: raising ``_stop``
        for half a second and clearing it from a timer thread meant a SIGTERM in
        that window was cancelled by the timer, with nothing raised and nothing
        logged to say the operator's stop had been dropped.

        The flag is consumed by the loop it was aimed at rather than by a clock.
        A timer could also clear it before the loop noticed -- and a stalled
        cycle, the case the watchdog exists for, is precisely the one that
        cannot check a flag within half a second -- so the forced restart was
        dropped and the stall continued.
        """
        self._restart_loop = True
        self._wake.set()

    def request_stop(self, *_args) -> None:
        """Finish the current cycle, then exit. Never mid-order.

        The supervisor is told as well, because its whole job is to restart
        anything that returns and a loop that has been told to stop returns at
        once: without this it records a clean exit, waits its backoff and calls
        the loop again, for ever. That could not be seen while the stop flag was
        being cleared half a second later -- the loop just carried on trading --
        and it appears the moment a stop actually sticks.
        """
        log.info("stop requested; finishing the current cycle")
        self._stop = True
        self._wake.set()
        if self.supervisor is not None:
            self.supervisor.request_stop()

    # ------------------------------------------------- the tail's step timer and budget (N2, N3a)
    def _begin_cycle_timer(self) -> float | None:
        """Start this cycle's step timer and return the tail's start (for the budget), or ``None``
        when the clock cannot be read: a budget that cannot be read is a budget that is off.
        Never raises."""
        self._disarm_tail_tracer()               # a cycle that never reached its end left none armed
        try:
            timer = _CycleTimer()
            self._cycle_timer = timer
            return timer.started
        except Exception:
            self._cycle_timer = None
            return None

    def _step(self, name: str):
        """``with self._step("watcher"):`` times a stage of the cycle (N2). Outside a cycle, or
        with no timer (many tests build an ``Application`` with ``__new__``), it is a no-op.
        Never raises."""
        timer = getattr(self, "_cycle_timer", None)
        return timer.step(name) if timer is not None else contextlib.nullcontext()

    def _arm_tail_tracer(self) -> bool:
        """Arm the stall tracer (N2b): after :data:`TAIL_TRACE_AFTER_S` seconds ``faulthandler``
        dumps every thread's stack to stderr, unless :meth:`_disarm_tail_tracer` ran first. A new
        call replaces an armed one. ``True`` when armed. **Never raises**, because it runs inside the
        loop and a guard that raises there is a stopped loop: a ``sys.stderr`` with no real file
        descriptor (a captured or replaced stream) is refused here, before ``faulthandler`` sees it,
        and anything else it raises is swallowed. Diagnostic only; it changes no decision."""
        try:
            after = float(TAIL_TRACE_AFTER_S)
            if not (after > 0.0 and math.isfinite(after)):
                return False
            stream = sys.stderr
            stream.fileno()                      # no descriptor: io.UnsupportedOperation, below
            faulthandler.dump_traceback_later(after, repeat=False, file=stream, exit=False)
            return True
        except Exception:
            return False

    def _disarm_tail_tracer(self) -> None:
        """Cancel the stall tracer (N2b). Never raises; a no-op when nothing is armed. **A no-op when the tracer is off**
        (:data:`TAIL_TRACE_AFTER_S` not a positive finite number): ``faulthandler``'s cancel waits for its dump thread, and a
        dump thread that never finishes held the loop for good on 25 Nov 2026, so the loop calls it only when it armed one."""
        try:
            after = float(TAIL_TRACE_AFTER_S)
            if not (after > 0.0 and math.isfinite(after)):
                return None
            faulthandler.cancel_dump_traceback_later()
        except Exception:
            return None
        return None

    def _tail_room_s(self, started: float | None) -> float:
        """Seconds of the cycle left for the steps after the tick: ``cycle_seconds`` less the time
        used since ``started`` less :data:`TAIL_RESERVE_S`. ``math.inf`` (the budget is off) when
        ``started`` is unknown, the cadence is not a positive number of at least
        :data:`TAIL_MIN_CYCLE_S`, or anything cannot be read. Never raises."""
        try:
            if started is None:
                return math.inf
            cycle_s = float((getattr(self, "config", None) or {}).get("cycle_seconds") or 0.0)
            if not cycle_s >= TAIL_MIN_CYCLE_S:
                return math.inf
            return cycle_s - (_tail_clock() - started) - TAIL_RESERVE_S
        except Exception:
            return math.inf

    def _tail_may_run(self, name: str, started: float | None, *, need: float,
                      resumable: bool = False, present: bool = True) -> bool:
        """May the step ``name`` after the tick start now? ``True`` when the room is at least
        ``need`` seconds, or when it is ``resumable`` and has been skipped
        :data:`TAIL_MAX_CONSECUTIVE_SKIPS` cycles in a row (then it is forced, under its own bounds,
        and the count starts again). A skip is counted and said in the ``cycle_late:`` line.

        ``present=False`` (no watcher, no mirror): nothing to skip, so ``True`` and nothing is
        counted. Class A steps never come here. Never raises: a guard that fails lets the step run.
        """
        try:
            if not present:
                return True
            room = self._tail_room_s(started)
            streaks = getattr(self, "_tail_streaks", None)
            if streaks is None:
                streaks = self._tail_streaks = {}
            if room >= need:
                streaks[name] = 0
                return True
            count = streaks.get(name, 0)
            if resumable and count >= TAIL_MAX_CONSECUTIVE_SKIPS:
                streaks[name] = 0
                return True
            streaks[name] = count + 1
            timer = getattr(self, "_cycle_timer", None)
            if timer is not None:
                timer.note_skip(name, count + 1)
            return False
        except Exception:
            return True

    def _finish_cycle_timer(self) -> None:
        """End of a cycle: keep the steps, and write the ONE ``cycle_late:`` line when the cycle ran
        longer than its seconds by more than :data:`LATE_LINE_TOLERANCE_S`, or a step was skipped
        for lack of time. A normal cycle writes nothing. Also cancels the stall tracer (N2b), first and
        whatever else happens. Never raises."""
        self._disarm_tail_tracer()
        timer = getattr(self, "_cycle_timer", None)
        self._cycle_timer = None
        if timer is None:
            return
        try:
            self.last_cycle_steps = timer.steps()
            cycle_s = float((getattr(self, "config", None) or {}).get("cycle_seconds") or 0.0)
            if not cycle_s > 0:
                return
            total = _tail_clock() - timer.started
            if total - cycle_s <= LATE_LINE_TOLERANCE_S and not timer.skipped:
                return
            watchdog = getattr(self, "watchdog", None)
            load: tuple[float, int] | None = None
            with contextlib.suppress(OSError, AttributeError):
                load = (os.getloadavg()[0], os.cpu_count() or 0)
            log.warning("%s", timer.describe(
                total_s=total, wall_s=_tail_wall() - timer.started_wall, cycle_s=cycle_s,
                watchdog_stalls=getattr(watchdog, "stalls", None),
                watchdog_idle_s=getattr(watchdog, "idle_s", None), load=load))
        except Exception:
            log.debug("the cycle's step line could not be written", exc_info=True)

    def run_once(self, now: dt.datetime | None = None) -> CycleResult:
        at = now or dt.datetime.now(dt.UTC)
        # The cycle's own stopwatch, for the one stage that must not add to a
        # cycle that is already late (`_settle_postmortems`).
        cycle_started = time.monotonic()
        # N2/N3a: the step timer, and the tail's own start for the budget. Never raises; `None`
        # means the budget is off for this cycle.
        tail_started = self._begin_cycle_timer()
        # N16: the Sell lane's per-request pass counts are per cycle (a request gets its passes
        # again each minute); in memory only.
        lane_memory = getattr(self, "_lane_memory", None)
        if lane_memory:
            lane_memory.clear()
        lane_declined = getattr(self, "_lane_declined", None)
        if lane_declined:
            lane_declined.clear()
        # Both clocks, started the instant the cycle's clock is made (OPS-D1).
        # `time.monotonic()` above does not advance while the host sleeps, so
        # it cannot tell a cycle that ran for four seconds from one that slept
        # through the close; the engine measures the difference between it and
        # the wall clock, refuses to send on a stale cycle, and -- here, between
        # cycles -- notices a sleep nobody was running through. Duck-typed
        # because a hand-built Application may carry a stand-in engine.
        begin_cycle = getattr(self.engine, "begin_cycle", None)
        if callable(begin_cycle):
            begin_cycle(at)
        # The loop's own rhythm: this cycle's start, measured against the last one.
        # Before the tick, so the ladder this cycle evaluates already reads it.
        with self._step("cadence"):
            self._observe_cadence()
        # The bar clock, FIRST, before anything that can raise (WB-D, design
        # 4.4): every read of the Webull book this cycle is made at this one
        # instant, so a failing rate refresh or bar refresh cannot leave a stale
        # clock behind. Never raises; a no-op unless TBOT_WEBULL_BARS is set.
        if self.bar_stage is not None:
            self.bar_stage.begin_cycle(at)
        # The declared wiring, and until now it did not exist: `rates.py` was
        # built, tested and imported by nobody, so the curve was refreshed
        # lazily by whichever pricing call happened to touch it first. The
        # module said so itself, in a warning on every cycle. It never waits
        # and fetches at most twice an Eastern date, so calling it here is the
        # cheap half of the fix; the expensive half was that nothing did.
        try:
            with self._step("rates"):
                refresh_rates(now=at)
        except Exception:
            # A cycle never raises. The curve falls back to its last good
            # value, which is what the lazy path was already relying on.
            log.exception("rate refresh failed; the cycle continues on the "
                          "last good curve")
        # The Webull bars, asked here and nowhere else: at most one request,
        # before the chart is read so the chart and the drive see the same
        # book. Guarded inside the stage; never sleeps; never a second request.
        if self.bar_stage is not None:
            with self._step("bars"):
                self.bar_stage.refresh(at)
        # The chart is read BEFORE the cycle, because the proposer reads
        # ``state.regime`` and this is the only thing that sets it. Refreshing
        # it afterwards left the first cycle with no chart read at all and every
        # later cycle deciding on the previous cycle's chart — a full minute
        # stale, and permanently absent under ``--once``. The reader caches on
        # its own three-minute cadence, so this is not an extra request.
        if self.dashboard is not None and self.dashboard.regime_reader is not None:
            try:
                with self._step("chart"):
                    self.dashboard.regime = self.dashboard.regime_reader()
            except Exception:
                # Cleared, not left standing. The guard used to keep the
                # previous cycle's answer, so a vendor outage did not read as
                # an outage -- it read as a market that had stopped moving, and
                # the proposer decided on it as this cycle's chart. Measured
                # live: this vendor returned 400 for a single cycle at 04:19
                # and 200 again minutes later.
                #
                # `get_regime` already does exactly this on its own paths, and
                # for the reason stated there: the conviction model treats an
                # absent chart as no evidence and a stale one as evidence, so a
                # confident number computed from old bars is worse than none.
                # `intraday` goes with it because the Opening Drive measures its
                # move off that series.
                self.dashboard.regime = None
                self.dashboard.intraday = None
                log.exception("chart read failed; the chart and the intraday "
                              "series read as absent for this cycle")

        # The underlying's own quote, including the extended session. Context
        # only -- nothing decides on it, and it is never priced against, because
        # the chain's greeks are solved from the chain's own spot and mixing a
        # second provider into that book is what the never-mix-sources rule
        # forbids. It answers the question the chain cannot: options stop
        # trading at the close, so the parity spot is frozen from 16:00 until
        # the next open while the stock keeps moving.
        if self.dashboard is not None and self.quote_reader is not None:
            self._quote_read_s = None
            try:
                read_started = time.monotonic()
                with self._step("quote"):
                    self.dashboard.quote = self.quote_reader()
                self._quote_read_s = time.monotonic() - read_started
            except Exception:
                log.exception("quote read failed; the cycle continues without it")

        # The corroborating spot, asked here and nowhere else. `get_marks` runs
        # twice a cycle -- the engine reads it for the exit rules and the
        # dashboard reads it for its panel -- so polling there would double
        # every source's request rate for no more information. One cycle, one
        # ask, and the readings already taken are what the rest of the cycle
        # votes on.
        #
        # The quote just read is *noted* rather than fetched again: the
        # dashboard has already paid for that request, and asking stockanalysis
        # a second time for a price sitting in memory is exactly the behaviour
        # that got this project 429'd off Yahoo on 2026-09-04.
        if self.spot_rotation is not None:
            try:
                with self._step("spot"):
                    self.spot_rotation.poll(at)      # exactly one request
                if self.standby_stockanalysis_spot:
                    q = (getattr(self.dashboard, "quote", None)
                        if self.dashboard else None)
                    _record_quote_spot(self.spot_rotation, q, at)
                log.info("spot: %s", self.spot_rotation.describe(at))
            except Exception:
                log.exception("spot poll failed; the cycle continues without it")

        # The venue's liveness, taken once, here, and before the decision.
        #
        # It used to be taken *after* `engine.tick` as part of the dashboard
        # publish, which made the panel's reading and the desk's reading two
        # different cycles: the engine would have been halting on a check up to
        # a full cadence old. One round trip, before the tick, read by both.
        #
        # This is the only place the venue is asked. `/api/webull` serves the
        # cached reading and never calls out, because the page polls every five
        # seconds and a venue call per refresh would put the trading loop behind
        # an open browser tab -- the shape that took 8 of 22 live cycles past
        # 601 seconds against a 60-second budget.
        #
        # Guarded on its own rather than inside the dashboard block: a venue
        # that cannot be asked must still leave a reading behind, and
        # `_venue_status` already turns a raising `health()` into a measured
        # disconnection rather than into silence.
        try:
            with self._step("venue"):
                status = self._venue_status(at)
        except Exception:
            log.exception("the venue check itself failed; this cycle has no "
                          "reading and the desk halts rather than assuming")
            status = None
        if self.dashboard is not None:
            self.dashboard.venue_status = status

        # Money the operator added or took out since the last cycle, BEFORE the
        # tick, on this same thread (the one that books fills): the tick that
        # follows sizes every entry, the kill switch and the drawdown halt on the
        # new base. Never raises; with no new row it is one indexed SELECT.
        with self._step("capital"):
            self._apply_capital_events(at)

        # A manual-close request the operator wrote since the last cycle, BEFORE the tick, so
        # the exit stage this cycle already has it (OPERATOR-MANUAL-CLOSE). Never raises; with
        # no pending row it is one indexed SELECT. `held_before` is captured on the SAME clock,
        # for the post-tick diff below -- what left the book this cycle, whatever closed it.
        # F-L1b: first, resolve what the Sell lane's last pass(es) closed and could not resolve under a
        # busy ledger lock (`_lane_unresolved`): its price comes from the ledger, and the pickup below
        # must not hand the engine a request for a lot that is gone. Never raises.
        held_now = {p.occ_symbol for p in self.engine.portfolio.open_positions}
        unresolved = getattr(self, "_lane_unresolved", None)
        carried = (set(unresolved) - held_now) if unresolved else set()
        if unresolved:
            unresolved.clear()
        if carried:
            try:
                with self._step("manual_carry"):
                    self._resolve_manual_close_requests(at, carried)
            except Exception:
                log.exception("sell lane: the carried manual-close resolution failed; the cycle's "
                              "own resolve tries again")
        with self._step("manual_apply"):
            self._apply_manual_close_requests(
                at, lock_wait_s=LANE_LOCK_WAIT_S if self._fast_lane_wired() else None)
        held_before = {p.occ_symbol for p in self.engine.portfolio.open_positions}

        with self._step("tick"):
            result = self.engine.tick(at)
        # N2b: the tail begins here. If it is still running TAIL_TRACE_AFTER_S from now the log gets
        # every thread's stack; `_finish_cycle_timer` cancels it. Never raises.
        self._arm_tail_tracer()
        log.info(result.summary())
        for err in result.errors:
            # `errors` also carries the engine's routine every-cycle notes (its own
            # `ROUTINE_CYCLE_NOTES`: the signal desk's "no view", the flatten window),
            # which are not failures: 2,630 of 19,342 live "cycle error" lines were one
            # of them. Those go to DEBUG; anything else stays a WARNING.
            routine = _is_routine_cycle_note(str(err))
            log.log(logging.DEBUG if routine else logging.WARNING,
                    "cycle error: %s", err)

        # What left the book this cycle, whatever rung closed it (OPERATOR-MANUAL-CLOSE).
        # Computed once, on the same clock as `held_before`, and read by two independent
        # stages below: resolving a pending manual-close request, and starting (or
        # continuing) the bounded post-exit price trace for EVERY close, manual or not.
        held_after = {p.occ_symbol for p in self.engine.portfolio.open_positions}
        closed_now = (held_before - held_after) | (carried - held_after)
        try:
            with self._step("manual_resolve"):
                self._resolve_manual_close_requests(at, closed_now)
        except Exception:
            log.exception("manual-close resolution failed; cycle unaffected")
        try:
            with self._step("post_exit_trace"):
                self._record_post_exit_trace(at, closed_now)
        except Exception:
            log.exception("post-exit trace failed; cycle unaffected")

        # N16 (T2): the Sell lane's checkpoint, right after the tick and the two calls above (so the
        # request table and the book already say what this cycle did). A click that landed after the
        # pre-tick pickup and after the engine's re-read is sold now, not a minute later. A no-op with
        # the lane off. Never inside the tick: the tick has returned. The set the exit stage saw is
        # excluded, so one cycle does not offer the same lot twice in a second.
        try:
            with self._step("sell_lane"):
                self._sell_lane_checkpoint(
                    frozenset(getattr(self.engine, "manual_close_requested", None) or ()),
                    room_s=self._tail_room_s(tail_started) + TAIL_RESERVE_S)
        except Exception:
            log.exception("sell lane checkpoint failed; cycle unaffected")

        # Market-structure history. Without this there is nothing to ever ask
        # whether gamma or flow predicted anything, because there is no record.
        # N3a: the Postgres mirror and the shadow resolution are the two slow, RESUMABLE parts of
        # this stage, and they are moved to the end of the tail (below), behind a room check; the
        # record itself (class A) stays here.
        try:
            with self._step("history"):
                self._record_history(result, mirror=False, resolve=False)
        except Exception:
            log.exception("history write failed; cycle unaffected")

        # The watch-only pre-market call (PM-C). After the tick (it reads the news
        # clusters the tick produced) and after the history write (the GEX row it
        # records is written there), and before the post-mortem settle. Record-only:
        # nothing that trades reads what it writes and it adds no request -- the gap is
        # the quote this cycle already fetched. In its own try so a failing stage is
        # logged and the cycle continues; with the switch off it is one comparison.
        try:
            with self._step("premarket"):
                self._record_premarket(at)
        except Exception:
            log.exception("premarket recorder failed; cycle unaffected")

        # The MACD/RSI strategy's record (docs/macd-rsi.md): the bar's row, the signal's outcome,
        # the horizons that have come due and the dashboard block. After the tick (it reads the
        # engine's priced candidates and orders) and on EVERY cycle, including the ones where the
        # engine returned before the proposer. Record-only: nothing that trades reads what it
        # writes, and a failing stage is logged while the cycle continues.
        try:
            with self._step("macd_rsi"):
                self._record_macd_rsi(result)
        except Exception:
            log.exception("MACD/RSI recorder failed; cycle unaffected")

        # The record-only MACD/RSI watcher (TSLA only: the pre-market look and the learned profile;
        # SPY and QQQ were removed, N13): AFTER the tick and after the strategy's own record, so the
        # TSLA exits and entries have already run and it can never delay them. It sends no request
        # in session; before 09:30 at most one pre-market bars request, yielding to the chain.
        # In its own try so a failing watcher is logged and the cycle continues.
        # N3a: class B (resumable, network): skipped with less than TAIL_NETWORK_MIN_ROOM_S left;
        # the next request asks for the bars since its last success, so nothing is lost.
        try:
            with self._step("watcher"):
                if self._tail_may_run("watcher", tail_started, need=TAIL_NETWORK_MIN_ROOM_S,
                                      resumable=True,
                                      present=getattr(self, "macd_rsi_watcher", None) is not None):
                    self._run_macd_rsi_watcher(at, room_s=self._tail_room_s(tail_started))
        except Exception:
            log.exception("MACD/RSI watcher failed; cycle unaffected")

        # The record-only market lane (F16, two market ETFs' bars): AFTER the tick, so it can never delay an exit
        # or an entry, and after the watcher. Class B (resumable, network): skipped with less than
        # TAIL_NETWORK_MIN_ROOM_S left, forced after TAIL_MAX_CONSECUTIVE_SKIPS skips; its request has a wall
        # of its own and the next request asks for the minutes it missed. Nothing reads what it writes.
        try:
            with self._step("market_lane"):
                if self._tail_may_run("market_lane", tail_started, need=TAIL_NETWORK_MIN_ROOM_S,
                                      resumable=True,
                                      present=getattr(self, "market_lane", None) is not None):
                    self._run_market_lane(at, room_s=self._tail_room_s(tail_started))
        except Exception:
            log.exception("market lane failed; cycle unaffected")

        # Why each closed trade won or lost. After the history write, because
        # the option book for this cycle is on disk by then, and before the
        # observability writes. Display only: nothing that trades reads what it
        # writes, it never raises, and it never makes a late cycle later.
        try:
            with self._step("postmortem"):
                self._settle_postmortems(at, cycle_started=cycle_started)
        except Exception:
            log.exception("post-mortem failed; cycle unaffected")

        # The exchange's own day, and every change in source health. Two tables
        # that have been in the schema since the first commit with a writer for
        # neither: 0 rows each on the live ledger, measured 2026-09-19. Both are
        # display-only and neither is on the decision path, so they run after
        # the tick and are guarded like everything else that is not trading.
        try:
            with self._step("observability"):
                self._record_observability(at)
        except Exception:
            log.exception("observability write failed; cycle unaffected")

        # What was considered and what stopped it. On a session with no fills
        # this is the only evidence the run produces.
        with self._step("refusals"):
            self._record_refusals(at, result)

        # The Strategy Lab, fanned out from the view the proposer already built.
        # It runs here rather than inside the engine for the same reason
        # learning does: the experiment must not be able to delay or fail a
        # trading decision, and it reads the cycle's own view rather than
        # fetching anything of its own.
        # N3a: class O (optional, local): skipped with less than TAIL_LOCAL_MIN_ROOM_S left. It
        # reads the view staged on THIS cycle, so it cannot be deferred: a skip loses one lab
        # sample, and the page says so (`lab missed`).
        try:
            with self._step("lab"):
                if self._tail_may_run("lab", tail_started, need=TAIL_LOCAL_MIN_ROOM_S):
                    self._run_lab(at)
        except Exception:
            log.exception("strategy lab failed; trading unaffected")

        # TRADE-LEARNING-LOOP Phase 4 (8 Nov 2026): test a parameter-tuner proposal against
        # real market data before anyone considers promoting it. Right after the lab for the
        # same reason the lab itself runs here -- it must never be able to delay or fail a
        # trading decision -- and it reads this cycle's own already-computed state (the real
        # opening_drive reading, the chain snapshot, the view) rather than fetching anything
        # of its own. Writes only `strategy_parameter_candidate`; a candidate fire is never a
        # trade.
        try:
            with self._step("param_candidates"):
                if self._tail_may_run("param_candidates", tail_started, need=TAIL_LOCAL_MIN_ROOM_S):
                    self._run_parameter_candidates(at, result)
        except Exception:
            log.exception("parameter-candidate test failed; trading unaffected")

        # LONG-TERM-GIVEBACK-SHADOW (10 Nov 2026): the real give-back reading `_run_exits`
        # already computed this cycle for EACH `long_term` lot it processed (one row per lot
        # since 24 Nov 2026), persisted as evidence only -- never fed back into `long_term`'s own exit decision,
        # which was already made before this runs. Right after the candidate test for the
        # same reason: it must never be able to delay or fail a trading decision.
        try:
            with self._step("giveback_shadow"):
                self._record_long_term_giveback_shadow(at)
        except Exception:
            log.exception("long_term giveback shadow recording failed; trading unaffected")

        # LONG-TERM-TREND-SHADOW (11 Nov 2026): the real chart-reading verdict `_run_exits`
        # already computed this cycle for EACH `long_term` lot it processed (one row per lot
        # since 24 Nov 2026; priced only on a fresh printed bid), persisted as evidence only -- never fed back into `long_term`'s own exit decision,
        # which was already made before this runs. Right after the give-back shadow for the
        # same reason: it must never be able to delay or fail a trading decision.
        try:
            with self._step("trend_shadow"):
                self._record_long_term_trend_shadow(at)
        except Exception:
            log.exception("long_term trend shadow recording failed; trading unaffected")

        # Learning runs after the cycle and can never affect it. A failure to
        # learn must not stop the bot trading, and a failure to trade must not
        # stop it learning, so this is guarded and separate.
        try:
            with self._step("learn"):
                self._learn(at, result)
        except Exception:
            log.exception("learning failed; trading unaffected")

        # TRADE-LEARNING-LOOP Phase 3 (8 Nov 2026): the scheduled caller
        # `propose_nudge`/`record_proposal` were missing (CLAUDE.md section 5's own
        # "not yet built" list). Checked every cycle, like `opening_drive`'s own daily
        # state, rather than on a separate timer this bot would need to keep alive
        # across a restart; a no-op on every cycle except the first one after close.
        # Writes only `strategy_parameter_proposal` (a parameter_tuner.Proposal is never
        # applied) and its own tiny nightly-state file -- nothing a trading decision reads.
        try:
            with self._step("tuner_nightly"):
                if self._tail_may_run("tuner_nightly", tail_started, need=TAIL_LOCAL_MIN_ROOM_S,
                                      resumable=True):
                    self._run_parameter_tuner_nightly(at)
        except Exception:
            log.exception("parameter-tuner nightly pass failed; trading unaffected")

        # S4 (8 Nov 2026 backlog): the standing VRP shadow arm. Record-only, like the lab and
        # the parameter-candidate tester above -- it must never be able to delay or fail a
        # trading decision, and it builds no OrderIntent anywhere in its own module (enforced
        # by tests/test_vrp_shadow_cannot_reach_the_live_desk.py).
        try:
            with self._step("vrp_shadow"):
                if self._tail_may_run("vrp_shadow", tail_started, need=TAIL_LOCAL_MIN_ROOM_S):
                    self._run_vrp_shadow(at)
        except Exception:
            log.exception("VRP shadow arm failed; trading unaffected")

        # SHADOW-AUTO-PROMOTE (9 Nov 2026): the ONE mechanism that may write a live settings
        # row with no human approval step, right after the pass above so it always sees
        # today's freshly-computed proposals. Shadow strategies only, never `long_term`
        # (structurally -- see `tbot.shadow_learning.learning.shadow_auto_promotion`'s own module
        # docstring), paper only (`SHADOW_AUTO_PROMOTION_PINNED`), and never silent: every
        # switch-over is a `log.warning` plus a permanent, dashboard-visible row.
        try:
            with self._step("auto_promotion"):
                if self._tail_may_run("auto_promotion", tail_started, need=TAIL_LOCAL_MIN_ROOM_S,
                                      resumable=True):
                    self._run_shadow_auto_promotion(at)
        except Exception:
            log.exception("shadow-auto-promotion nightly pass failed; trading unaffected")

        # DRIVE-EARN-BACK (11 Nov 2026): once a trading day, log opening_drive's real
        # readiness to earn its way back -- never writes a settings row, never an order.
        try:
            with self._step("earn_back_nightly"):
                if self._tail_may_run("earn_back_nightly", tail_started,
                                      need=TAIL_LOCAL_MIN_ROOM_S, resumable=True):
                    self._run_drive_earn_back_nightly(at)
        except Exception:
            log.exception("drive-earn-back nightly pass failed; trading unaffected")

        # PD-2 (21 Nov 2026): once a trading day, after the close, record the day's big fast moves of
        # the underlying from the stored 1-minute tape. Record only: it reads the tape and the ledger
        # and writes `big_move_record` and its own once-a-day marker, never an order or a setting.
        try:
            with self._step("big_moves_nightly"):
                if self._tail_may_run("big_moves_nightly", tail_started,
                                      need=TAIL_LOCAL_MIN_ROOM_S, resumable=True):
                    self._run_big_moves_nightly(at)
        except Exception:
            log.exception("big-moves nightly pass failed; trading unaffected")

        # LEARNING-ARCHIVE (22 Nov 2026): the sweep of the state files (one stat each; a checksum and a new locked version only when
        # a file changed) and, from 16:30 ET, the once-a-day set. A class-O step: skipped with less than 4 s of tail room, and
        # forced after 5 skips in a row. It writes only under `<data_dir>/learning-archive/`; no order, no setting.
        try:
            with self._step("state_archive"):
                if self._tail_may_run("state_archive", tail_started, need=TAIL_LOCAL_MIN_ROOM_S, resumable=True,
                                      present=getattr(self, "state_archive", None) is not None):
                    self._run_state_archive(at)
        except Exception:
            log.exception("the learning archive sweep failed; trading unaffected")

        # HOST-CLOCK-ALARM (25 Nov 2026): the host clock's offset from the venue's stamps, bounded from the fills the ledger already holds
        # (the host's send time and rest time against the venue's fill stamp). One read of the ledger a cycle (a `SELECT max(fill_id)` when
        # no fill is new), a log line only when the state changes or hourly while it stays bad, and one dict for the page. A class-O step:
        # skipped with less than 4 s of tail room, forced after 5 skips in a row (its cursor loses nothing, and an alarm that a starved loop
        # never runs is not an alarm). No order, no setting, no request; nothing that trades reads what it writes.
        try:
            with self._step("clock_lead"):
                if self._tail_may_run("clock_lead", tail_started, need=TAIL_LOCAL_MIN_ROOM_S, resumable=True,
                                      present=getattr(self, "host_clock_watch", None) is not None):
                    self._run_host_clock_watch(at)
        except Exception:
            log.exception("the host clock check failed; trading unaffected")

        if self.dashboard is not None:
            # LEARNING-LOOP T3.5, R3a-F4: the LIVE strategy tier for the page's global strip.
            # Its own try, ahead of the block below, so neither can skip the other. It reads
            # the engine's own live-settings re-read and assigns two dashboard fields; it
            # decides nothing (`tests/test_live_tier_publish.py`).
            try:
                with self._step("publish_tiers"):
                    self._publish_live_tiers(at)
            except Exception:
                log.exception("live tier publish failed; trading unaffected")
            # CACHE-BOOT-WARNING (25 Nov 2026): where the settings rows came from, for the page. After the tier read above, so a
            # settings load made by it (or by the engine's gate) is in what is published. Its own try; a cheap read of in-memory state.
            try:
                with self._step("publish_settings"):
                    self._publish_settings_status()
            except Exception:
                log.exception("settings source publish failed; trading unaffected")
            # The dashboard observes; it is never in the decision path, and a
            # failure to update it must not affect the cycle that just ran.
            try:
                # ONE act, not four. These were four separate rebinds, and a
                # request landing between any two of them answered from two
                # different cycles -- a result from this one beside marks from
                # the last. `publish_cycle` was written to close that, merged
                # ahead of its caller on purpose, and then had no caller: the
                # reader half shipped, `_view` stayed None for the life of
                # every process, and every read went through the
                # `_capture_view` fallback. `api.py` says so in its own
                # docstring and `docs/gaps.md` listed it under "built but
                # never called".
                #
                # The window is not theoretical and it is not narrow:
                # `self.engine.marks()` runs inside it, which is milliseconds.
                # Measured against this writer with 1ms of work in the gap,
                # 35.17% of reads were torn and 35.16% were served that way.
                # With one publish it is 0.01% and 0.00%.
                with self._step("publish"):
                    self.dashboard.publish_cycle(
                        result,
                        marks=self.engine.marks(),
                        snapshot=self.engine.last_snapshot,
                        clusters=self.engine.last_clusters)
                # The standing sells, as this cycle found them. `/api/protection`
                # reads this and never calls the venue: the page polls every
                # five seconds and a live call per refresh would put a network
                # round trip on the critical path of a cycle budget already
                # breached 157 times in one session.
                #
                # Published on **every** cycle, including the ones with nothing
                # to say. An empty map means "this cycle asked and there is
                # nothing standing to report", which the panel renders as
                # UNKNOWN per position; leaving the field at None would mean
                # "nothing has ever published", and a panel that cannot tell
                # those apart is a panel that looks fine while the stage is not
                # running at all.
                self.dashboard.protection = self.engine.protection_readings()
                # Why each open position is still open, in the exit engine's
                # own words. Copied rather than referenced, so the page always
                # renders one consistent cycle's answers instead of a dict the
                # trading thread may be rewriting mid-request.
                self.dashboard.exit_looks = dict(self.engine.last_exit_look)
                # N16: what the page reads about a Sell (the engine's attempts, as plain dicts, and
                # whether the fast lane is on), beside the exit looks. Never raises.
                self._publish_manual_close_state()
                # How far the stock is expected to move, from the intraday
                # series already in hand -- rescaled from its own interval,
                # which was verified at 0.1% error against sqrt(time) over 501
                # sessions rather than assumed. `None` whenever the series is
                # too short to measure, which reads as "unknown" on the page
                # rather than as a band built on three bars.
                series = getattr(self.dashboard, "intraday", None)
                self.dashboard.forecast = forecast_from_bars(
                    getattr(series, "bars", None) or [],
                    interval_s=(series.interval_s() if series is not None
                                else None)) if series is not None else None
                # `venue_status` is NOT re-taken here. It was published above,
                # before the tick, from the one round trip this cycle makes.
            except Exception:
                log.exception("dashboard update failed; cycle unaffected")
        # N3a: the two slow, RESUMABLE steps moved out of the history write run LAST, after every
        # class A step and after the page has its numbers, each behind a room check. A skipped
        # resolution leaves its predictions unresolved one more cycle (`resolve_due` takes everything
        # due); a skipped mirror leaves its cursor where it was and copies from disk next cycle.
        try:
            with self._step("shadow_resolve"):
                if self._tail_may_run("shadow_resolve", tail_started, need=TAIL_LOCAL_MIN_ROOM_S,
                                      resumable=True,
                                      present=getattr(self, "conn", None) is not None):
                    self._resolve_shadow_due()
        except Exception:
            log.exception("shadow resolution failed; cycle unaffected")
        try:
            with self._step("mirror"):
                # The body needs a mirror AND a ledger connection (the old `_record_history` returned
                # before mirroring with no connection): `present=False` only means "nothing to skip".
                mirror_present = (getattr(self, "mirror", None) is not None
                                  and getattr(self, "conn", None) is not None)
                if mirror_present and self._tail_may_run(
                        "mirror", tail_started, need=TAIL_NETWORK_MIN_ROOM_S, resumable=True,
                        present=mirror_present):
                    self._mirror_ledger(room_s=self._tail_room_s(tail_started))
        except Exception:
            log.exception("Postgres mirror failed; cycle unaffected")
        self._finish_cycle_timer()
        return result

    # ------------------------------------------------------- live strategy tiers (T3.5)
    def _publish_live_tiers(self, at: dt.datetime) -> None:
        """Copy the engine's live strategy tiers to the dashboard (LEARNING-LOOP T3.5, R3a-F4).

        **Why.** ``DashboardState.config`` is the boot copy, so a ``long_term`` paused by hand
        (``long_term_mode`` not ``act``) would show on the page only after the 06:00 restart.
        ``Engine.promoted_strategies`` re-reads the live settings, so it is the one source the
        page must follow; this is the ONE mechanism, not a second table.

        **Writer / cycle.** Called once a cycle from ``run_once``. At most one settings read
        every ``LIVE_TIERS_MIN_INTERVAL_S`` (120) seconds of the cycle clock. **Reader.**
        ``GET /api/status`` ``strategy_tiers``; the page's global strip.

        **Cost, said plainly.** The engine reads the tiers only for a tagged candidate that
        passed every risk rule, so THIS is the main reader. Each read is a round trip to the
        settings table, and it also re-declares the cycle seconds to the store and rewrites
        ``config_cache.json``. Its INFO line and per-row WARNINGs are held back (ERROR still
        passes) while it runs, on this thread only, so the log keeps one line per boot or gate
        read and not 1,440 x 5 a day.

        **What is read.** ``Engine.promoted_strategies``: the live settings, or the engine's OWN
        fallback when they cannot be read (the table's last local copy, or the boot copy if the
        hook itself raises). The page therefore shows the tier the engine would apply now. Only
        when that property raises past its own fallback does the publish keep the previously
        published tiers and their older ``live_tiers_at``; that is logged, and retried on the
        next cycle. It never raises, and nothing here changes a trading decision: it assigns
        dashboard fields and nothing else.
        """
        dashboard = self.dashboard
        if dashboard is None:
            return
        last = getattr(self, "_live_tiers_read_at", None)
        if last is not None and 0 <= (at - last).total_seconds() < LIVE_TIERS_MIN_INTERVAL_S:
            return
        try:
            with _quiet_page_read():
                tiers = dict(self.engine.promoted_strategies)
        except Exception:
            log.exception("could not read the live strategy tiers; the page keeps the last "
                          "published reading and trading is unaffected")
            return
        if not tiers:
            return
        # When each strategy first read at its current tier: the setting has no time of its own.
        before = dashboard.live_tiers or {}
        since = dict(dashboard.live_tiers_since or {})
        for strategy, tier in tiers.items():
            if before.get(strategy) != tier or strategy not in since:
                since[strategy] = at
        dashboard.live_tiers_since = since
        # The last instant each strategy read ACT: after an automatic pause fired, a later act
        # reading means the operator resumed, so a later pause is his and not the check's.
        last_paper = dict(dashboard.live_tiers_last_paper or {})
        for strategy, tier in tiers.items():
            if tier == "paper":
                last_paper[strategy] = at
        dashboard.live_tiers_last_paper = last_paper
        dashboard.live_tiers = tiers
        dashboard.live_tiers_at = at
        self._live_tiers_read_at = at

    def _publish_settings_status(self) -> None:
        """Copy ``ConfigTable.status()`` to the dashboard (CACHE-BOOT-WARNING, 25 Nov 2026). Never raises.

        **Writer / cycle.** Called once a cycle from ``run_once``, after the live-tier publish. **Reader.** ``/api/resilience``
        ``settings`` and the resilience panel; the "Postgres storage" row of ``/api/features``. The status is a dict read from memory
        under the table's own small lock: no query, no file, no network, so it is safe on every cycle and the page route never asks.
        A reader that raises or answers something that is not a dict leaves the last published reading in place (an older reading
        says so by its age); with no reader or no dashboard it does nothing. It reads no setting and decides nothing."""
        dashboard = self.dashboard
        reader = self.settings_status_reader
        if dashboard is None or not callable(reader):
            return
        try:
            status = reader()
        except Exception as exc:
            log.debug("settings source status unavailable: %s", type(exc).__name__)
            return
        if isinstance(status, dict):
            dashboard.settings_status = status

    # ------------------------------------------------------------- MACD/RSI (paper)
    def _run_macd_rsi_watcher(self, at: dt.datetime, *, room_s: float | None = None) -> None:
        """One watcher cycle at the cycle clock, or nothing when there is no watcher. The watcher
        never raises (it catches its own stages); the caller's ``try`` is the second line.

        ``room_s`` (N3a, the join hunk) is the room the tail budget left in this cycle: the watcher's
        pre-market request waits at most that less a second and is not sent under
        ``MIN_REQUEST_ROOM_S``. ``None`` or an infinite room (the budget is off) is the call as it
        was."""
        watcher = self.macd_rsi_watcher
        if watcher is not None:
            if room_s is None or not math.isfinite(room_s):
                watcher.run_cycle(at)
            else:
                watcher.run_cycle(at, room_s=room_s)

    def _run_market_lane(self, at: dt.datetime, *, room_s: float | None = None) -> None:
        """One market-lane cycle at the cycle clock, or nothing when there is no lane. The lane never
        raises; the caller's ``try`` is the second line. ``room_s`` is the room the tail budget left: the
        lane's request waits at most that less a second and is not sent under two seconds. ``None`` or an
        infinite room (the budget is off) is no limit."""
        lane = self.market_lane
        if lane is not None:
            if room_s is None or not math.isfinite(room_s):
                lane.run_cycle(at)
            else:
                lane.run_cycle(at, room_s=room_s)

    def _record_macd_rsi(self, result) -> None:
        """The MACD/RSI strategy's record for this cycle: the bar's row, the signal's outcome, the
        grades that have come due, and the dashboard block.

        **Writer / cycle.** Once a cycle after the tick, in its own try in ``run_once``, so it runs on
        EVERY cycle including the ones where the engine returned before the proposer (a halt, a
        degraded level, the flatten window): the proposer's cycle record is used when it exists for
        this tick, otherwise the rule is read here, for the record only, and a signal is recorded as
        blocked with the reason. Reader: ``GET /api/macd_rsi`` (the dashboard block). A switched-off
        strategy writes nothing and publishes only that it is off. Never raises past the caller.
        """
        rt = self.macd_rsi
        if rt is None:
            return
        at = result.at
        cyc = rt.cycle if (rt.cycle is not None and rt.cycle.at == at) else None
        rt.cycle = None
        if cyc is None:
            cyc = _macd_rsi_read(self.config, self.dashboard, self.bar_stage, at)
            decision = cyc.decision
            if decision is not None and decision.is_signal:
                cyc.signal_key = decision.signal_key
                cyc.outcome = (f"blocked:the desk did not reach the proposer this cycle "
                               f"({result.level})")
        decision = cyc.decision
        if self.conn is not None and decision is not None:
            rec = decision.record()
            if rec:
                macd_rsi_store.record_bar(self.conn, day=cyc.day, cycle_at=at, **rec)
                self._settle_macd_rsi_outcome(cyc, result)
            self._grade_macd_rsi(at)
            self._say_macd_rsi_once(rt, cyc)
        state = self._macd_rsi_state(cyc, result)
        if state is not None and self.dashboard is not None:
            self.dashboard.macd_rsi = state

    def _say_macd_rsi_once(self, rt: MacdRsiRuntime, cyc: MacdRsiCycle) -> None:
        """One INFO line per bar slot and outcome (not one per cycle), so the log shows the rule
        working without a line every minute."""
        decision = cyc.decision
        if decision is None or decision.slot_ts is None:
            return
        mark = (decision.slot_ts, decision.status, cyc.outcome)
        if mark in rt.said:
            return
        rt.said.add(mark)
        log.info("%s | outcome %s%s", decision.line(), cyc.outcome,
                 f" ({cyc.detail})" if cyc.detail else "")

    def _settle_macd_rsi_outcome(self, cyc: MacdRsiCycle, result) -> None:
        """How far a raw signal got, written to its bar's row.

        A signal the strategy refused itself carries its own ``blocked:<why>``; one it proposed
        becomes ``filled`` (an order with fills this cycle), ``refused-by-<rules>`` (the engine's
        ``priced_candidates`` holds the very decision ``evaluate`` struck, so R17's blackout is
        named), or ``proposed`` (allowed and not filled, or not priced this cycle, with the engine's
        own lines about the contract). A flat-ignored or too-old signal says so.
        """
        decision = cyc.decision
        if decision is None or decision.slot_ts is None or decision.side is None:
            return
        if not decision.is_signal:
            outcome = ("ignored:flat market" if decision.status == "flat-ignored"
                       else "dropped:signal older than one bar")
            macd_rsi_store.set_outcome(self.conn, day=cyc.day, bar_ts=decision.slot_ts,
                                       outcome=outcome, detail=decision.reason)
            return
        outcome, detail = cyc.outcome, cyc.detail
        if cyc.intent is not None:
            filled = any((o.intent.meta or {}).get("strategy") == MACD_RSI and o.fills
                         for o in result.orders)
            mine = [d for i, d in result.priced_candidates
                    if (i.meta or {}).get("strategy") == MACD_RSI]
            if filled:
                outcome, detail = "filled", None
            elif mine and not mine[-1].allowed:
                verdict = mine[-1]
                outcome = "refused-by-" + ",".join(verdict.reason_codes)
                detail = "; ".join(f"{v.rule}: {v.detail}" for v in verdict.failures)[:400]
            elif mine:
                outcome = "proposed"
                detail = ("allowed by the risk rules; not filled this cycle (a resting limit, "
                          "the venue declined it, or dry run)")
            else:
                lines = [str(e) for e in result.errors if cyc.occ and cyc.occ in str(e)][-2:]
                outcome = "proposed"
                detail = ("the engine did not price it this cycle"
                          + (": " + " | ".join(lines) if lines else ""))
        macd_rsi_store.set_outcome(
            self.conn, day=cyc.day, bar_ts=decision.slot_ts, outcome=outcome, detail=detail,
            occ_symbol=cyc.occ, limit_price=cyc.limit, quantity=cyc.qty, entry_ask=cyc.entry_ask)

    def _grade_macd_rsi(self, at: dt.datetime) -> None:
        """Grade the signals whose 30 and 60 minute horizons have come due.

        The UNDERLYING is graded from the Webull one-minute tape the rule reads: the fill reference
        is the OPEN of the one-minute bar that starts when the signal bar closes (a signal fires on
        a bar's close and fills on the next), the exit reference the open 30 or 60 minutes later,
        the return signed in the signal's direction. A horizon past the session's close is ``NA``;
        one whose bars never arrive is ``UNKNOWN`` (kept, never zero). The picked CONTRACT is
        graded by its recorded bid in the live book at the first cycle after each horizon (within ten
        minutes of it), never a modelled price. Each horizon is written once.
        """
        rows = macd_rsi_store.ungraded_signals(self.conn, since=at - dt.timedelta(days=2))
        if not rows:
            return
        stage = self.bar_stage
        series = (stage.trading_series("1m", at)
                  if stage is not None and getattr(stage, "mode", "off") == "on" else None)
        opens = {b.ts: b.open for b in series.bars} if series is not None else {}
        snapshot = getattr(self.engine, "last_snapshot", None)
        fresh_book = (snapshot is not None
                      and (at - snapshot.ingest_ts).total_seconds() <= 120.0)
        for r in rows:
            closes_at = dt.datetime.fromisoformat(r["closes_at"])
            sign = 1.0 if r["side"] == "call" else -1.0
            session = session_for(closes_at.astimezone(ET).date())
            fill_px = opens.get(closes_at)
            for h in macd_rsi_store.GRADE_HORIZONS_MIN:
                target = closes_at + dt.timedelta(minutes=h)
                if r[f"grade_{h}m"] is None:
                    if session is None or target >= session.close:
                        macd_rsi_store.set_underlying_grade(
                            self.conn, day=r["day"], bar_ts=r["bar_ts"], horizon_min=h, grade="NA")
                    elif at >= target + dt.timedelta(seconds=75):
                        exit_px = opens.get(target)
                        if fill_px and exit_px:
                            macd_rsi_store.set_underlying_grade(
                                self.conn, day=r["day"], bar_ts=r["bar_ts"], horizon_min=h,
                                grade="done", fill_px=fill_px, exit_px=exit_px,
                                ret_bp=sign * (exit_px / fill_px - 1.0) * 1e4)
                        elif at > target + dt.timedelta(minutes=15):
                            macd_rsi_store.set_underlying_grade(
                                self.conn, day=r["day"], bar_ts=r["bar_ts"], horizon_min=h,
                                grade="UNKNOWN", fill_px=fill_px)
                if (r["occ_symbol"] and r[f"bid_{h}m"] is None and fresh_book
                        and target <= at <= target + dt.timedelta(minutes=10)):
                    quote = next((q for q in snapshot.quotes
                                  if q.occ_symbol == r["occ_symbol"]), None)
                    if quote is not None and quote.bid is not None and quote.bid > 0.0:
                        macd_rsi_store.set_contract_grade(
                            self.conn, day=r["day"], bar_ts=r["bar_ts"], horizon_min=h,
                            bid=quote.bid, at=snapshot.snapshot_ts)

    def _macd_rsi_state(self, cyc: MacdRsiCycle, result) -> dict | None:
        """The dashboard block's live half, built every cycle; ``_record_macd_rsi`` publishes it.

        Read by ``GET /api/macd_rsi`` through ``DashboardState.macd_rsi``. Built on every cycle,
        including a switched-off one, so the page can tell "off" from "nothing has ever published".
        ``None`` for a hand-built ``Application`` with no dashboard or no runtime. Never raises past
        the caller.
        """
        dash = self.dashboard
        rt = self.macd_rsi
        if dash is None or rt is None:
            return None
        config = self.config
        enabled = config.get("macd_rsi_enabled") is True
        profile = macd_rsi_profile(config, str(config.get("symbol") or DEFAULTS["symbol"]))
        decision = cyc.decision
        last = None
        if decision is not None and decision.reading.bar_ts is not None:
            r = decision.reading
            last = {"bar_ts": r.bar_ts.astimezone(ET).isoformat(),
                    "closes_at": r.closes_at.astimezone(ET).isoformat(),
                    "status": decision.status, "side": decision.side, "reason": decision.reason,
                    "rsi": r.rsi, "macd": r.macd, "signal": r.signal, "hist": r.hist,
                    "hist_prev": r.hist_prev, "adx": r.adx, "close": r.close, "age_s": r.age_s,
                    "move_pct": r.move_pct, "move_mult": r.move_mult}
        cool = float(config.get("macd_rsi_cooloff_min", 0.0) or 0.0)
        last_sale = rt.log.last_sale_at()
        until = None
        if last_sale is not None and cool > 0.0:
            ends = last_sale + dt.timedelta(minutes=cool)
            until = ends.astimezone(ET).isoformat() if ends > result.at else None
        why = cyc.note
        if not enabled and str(config.get("profile", "")).strip().lower() == "prod":
            why = "pinned off by the prod profile (paper only)"
        fires = rt.log.fires_on(cyc.day)
        session = session_for(cyc.day)
        if session is None:
            window = "no session today"
        else:
            first, last_close = macd_rsi_window(session, profile)
            window = f"{first.astimezone(ET):%H:%M}-{last_close.astimezone(ET):%H:%M} ET"
        return {
            "as_of": result.at.astimezone(ET).isoformat(),
            "enabled": enabled,
            "switch_why": why,
            "bars_mode": getattr(self.bar_stage, "mode", "off"),
            "params": {
                "rsi_low": profile.rsi_low, "rsi_high": profile.rsi_high,
                "rsi_exit": profile.rsi_exit, "adx_flat": profile.adx_flat,
                "window": window,
                "max_fires": profile.max_fires_per_day, "cooloff_min": cool,
                "take_profit_dollars": profile.take_profit_dollars,
                "indicator_exit": config.get("macd_rsi_indicator_exit_enabled") is True},
            "last": last,
            "fires_today": None if fires >= (1 << 29) else fires,
            "fires_cap": profile.max_fires_per_day,
            "open_position": rt.log.open_position(getattr(dash, "portfolio", None)),
            "cooloff_until": until,
            "note": ("This is a decision to run the operator's rule on paper. "
                     "It is not a measured edge."),
        }

    def _venue_status(self, at: dt.datetime) -> VenueStatus | None:
        """The venue's own answer about itself, taken once by the loop.

        Taken here and cached, never asked from a request: `_serve` runs the
        server and the loop in separate threads sharing only the dashboard
        state, so a venue that answers slowly must not be able to put a cycle
        behind an open browser tab.

        An adapter states its own health through an optional `health()`, which
        is duck-typed rather than added to the `Broker` ABC so a venue that
        cannot be asked is simply a venue with no method, not a subclass forced
        to invent an answer. `connected` is a claim and is only ever made on
        evidence: for the simulator the evidence is that it *is* this process,
        which is as reachable as the loop asking the question.
        """
        broker = getattr(self.engine, "broker", None)
        if broker is None:
            return None
        venue = getattr(broker, "venue", None)
        if not venue:
            return None
        health = getattr(broker, "health", None)
        if callable(health):
            try:
                reading = health()
            except Exception as exc:
                # A venue that raises is a venue that did not answer. That is
                # evidence of disconnection, and the panel must say so rather
                # than keeping the last good reading and looking healthy.
                return VenueStatus(venue=venue, connected=False, checked_at=at,
                                   detail=f"{type(exc).__name__}: {exc}"[:200])
            return VenueStatus(
                venue=venue,
                connected=bool(getattr(reading, "connected", False)),
                checked_at=at,
                detail=str(getattr(reading, "detail", ""))[:200],
                balance=getattr(reading, "balance", None),
                account=getattr(reading, "account", None),
                # A broker with a `health()` is one on the far side of a socket,
                # which is exactly the kind that can go away mid-session and
                # strand an open position. The panel alarms on that pairing, and
                # it reads this flag rather than the venue's *name*, so a rename
                # or a second venue cannot quietly switch the alarm off.
                remote=True,
            )
        # No health method: the only venue in that position is the in-process
        # simulator, which after G-V1 exists only on a test's temporary store
        # (`_TEST_ONLY_SIMULATED_DESK`). Balance stays None because the
        # simulator has no venue-side balance -- and None is "not known", never
        # zero, and never the mandate.
        return VenueStatus(
            venue=venue, connected=True, checked_at=at,
            detail=("in-process simulator: this venue is the bot, so it is "
                    "reachable exactly when the loop is running"),
            # Not remote, and therefore not haltable. A venue that is this
            # process cannot become unreachable while the process is asking.
            remote=False,
        )

    def run(self, *, max_cycles: int | None = None) -> list[CycleResult]:
        """Loop until stopped.

        Sleeps the full interval outside market hours rather than spinning, but
        keeps ingesting so the event study and learning still receive data.
        """
        # Signal handlers can only be installed on the main thread. When the
        # loop runs alongside the dashboard it is a worker, and the server owns
        # the signals instead.
        if threading.current_thread() is threading.main_thread():
            signal.signal(signal.SIGINT, self.request_stop)
            signal.signal(signal.SIGTERM, self.request_stop)

        interval = float(self.config["cycle_seconds"])
        self._start_wake_watcher(max_cycles)
        # N16: the Sell lane is for the service (an indefinite run). A finite run asked for a count
        # and reads what came back, so it never polls the request table or runs a pass.
        self._lane_loop_ok = max_cycles is None
        self._wire_manual_close_lane()
        # Kept only for a FINITE run, whose caller asked for a count and reads
        # what came back. An indefinite run is the service: `_supervised`
        # discards the list, and appending every CycleResult -- decisions,
        # orders and the priced candidates with their quotes -- grew the
        # process for as long as it lived, ~1,440 results a day at 60s.
        results: list[CycleResult] = []
        done = 0
        cycle_due: float | None = None
        while not self._stop and not self._restart_loop:
            if max_cycles is not None and done >= max_cycles:
                break
            if self._woke_early:
                # The wake poll ended the idle wait so this cycle starts now. `_wake` is the
                # stop event too: leave it set and every later wait returns at once.
                self._woke_early = False
                if not (self._stop or self._restart_loop):
                    self._wake.clear()
            # L9: a cycle that starts late because a Sell pass ran past its deadline says so.
            self._note_cycle_start_lateness(cycle_due)
            started = time.monotonic()
            self._cycle_running = True
            try:
                result = self.run_once()
                done += 1
                if max_cycles is not None:
                    results.append(result)
                # Proof of progress for the watchdog. A loop that is alive but
                # stuck raises nothing, so the only evidence is that this stops
                # advancing, and only an observer outside the loop can see it.
                self.watchdog.beat()
                self.save_checkpoint()
            except Exception:
                # A cycle must never take the process down. The next tick retries.
                log.exception("cycle raised; continuing")
            finally:
                self._cycle_running = False
                self._iterations += 1
                # A cycle that raised after the arm point must not leave the stall tracer running
                # through the idle gap (review M11): the normal end cancels it in `_finish_cycle_timer`.
                self._disarm_tail_tracer()
                self._cycle_timer = None
            if self._stop or self._restart_loop:
                break
            # N16 (T2b): a Sell click that landed during the cycle's tail is sold right now, before
            # the idle gap's own 1 s poll. One look at the request table; a no-op with the lane off.
            # When the next cycle is due, on the gap clock (the one the lane's passes are timed on).
            try:
                cycle_due = self._gap_clock()[1] + max(0.0, interval - (time.monotonic() - started))
            except Exception:
                cycle_due = None
            self._poll_sell_lane("after-cycle",
                                 room_s=interval - (time.monotonic() - started))
            if self._watch_wanted(max_cycles):
                # HELD-WATCH-A: the idle gap, spent reading the held contracts. It returns only
                # at the deadline, on a stop or a restart request, and after waiting out whatever
                # is left if it stopped early -- so the cadence is the loop's, exactly.
                self._watch_until(started + interval)
                continue
            # Interruptible: a stop asked for between cycles ends the wait now,
            # rather than a full cadence later. See `_wake`. `_gap_wait` is exactly this one
            # `_wake.wait(remainder)` unless the Sell lane is on (N16), when it is the same wait in
            # 1 s slices that also look for a Sell request (it never wakes the loop).
            self._gap_wait(max(0.0, interval - (time.monotonic() - started)))
        if self._restart_loop:
            # Spent here, by the loop it was aimed at, so the supervisor's next
            # call to `run` proceeds. A shutdown is never cleared this way: a
            # stop, once asked for, stands.
            self._restart_loop = False
            if not self._stop:
                self._wake.clear()
            log.warning("loop restart requested; handing back to the supervisor")
        return results

    # ------------------------------------------------------ the Sell lane (N16, slice 1)
    # The loop's part of "the Sell button acts at once" (docs/audit/research/instant-sell-2026-11-19.md
    # sections 2.5, 3.2, 3.7, 3.8). The route only writes its request row, as before. While a lot is
    # held and the exchange is in session, the idle wait is cut into 1 s slices and the request table
    # is read after each; a pending request for a held lot runs an exit-only pass
    # (``Engine.run_requested_exits``: reconcile, ONE forced held-contract read, then the same exit
    # stage for those lots), on this thread, between cycles, never inside a tick. The Sell NEVER sets
    # ``_wake`` (that would run cycles back to back), and a pass is not a cycle: it calls no
    # ``begin_cycle``, no cadence look and no proposer, so the next cycle keeps its deadline (and may
    # start late by the length of the pass). Nothing in this section places an order: the order code
    # is ``Engine._run_exits``'s one ``broker.submit``.
    def _gap_clock(self) -> tuple[dt.datetime, float]:
        """The host clock pair (aware wall, monotonic seconds) the lane and the gap wait read: the
        test-steered clock, else the held watch's own, else the real one. Never raises past a bad
        clock: a caller wraps it."""
        clock = getattr(self, "_lane_clock", None)
        if clock is None:
            hw = getattr(self, "held_watch", None)
            clock = hw.host_clock if hw is not None else real_host_clock
        return clock()

    def _fast_lane_wired(self) -> bool:
        """Is the Sell fast lane on AND wired in this process? The static half of the question
        (:meth:`_lane_poll_on` adds the moment: a lot held, the exchange open, an indefinite run).

        True only when: this is not a reporting process and has a ledger connection;
        ``manual_close_fast_lane`` and ``manual_close_enabled`` are both exactly ``True``; the profile
        is not prod; the engine has the exit-only pass, a held-contract reader and the read mode
        ``act`` (in ``shadow`` the pass is off: a price from a read that decides nothing is a
        contradiction). Cheap, never raises, and reads ``config`` BEFORE it touches the engine, so a
        host with the switch off asks the engine nothing."""
        try:
            if getattr(self, "read_only", False) or getattr(self, "conn", None) is None:
                return False
            config = getattr(self, "config", None) or {}
            if config.get("manual_close_fast_lane") is not True:
                return False
            # Exactly the paper profile, as the engine's own gate asks (L5): "not prod" would let a
            # missing or misspelt profile tell the page the lane is on while the engine refuses.
            if config.get("manual_close_enabled") is not True or config.get("profile") != PAPER:
                return False
            engine = self.engine
            if not callable(getattr(engine, "run_requested_exits", None)):
                return False
            if getattr(engine, "held_reads", None) is None:
                return False
            return engine._held_read_mode() == "act"
        except Exception:
            return False

    def _lane_poll_on(self) -> bool:
        """Should the idle wait poll the request table right now? :meth:`_fast_lane_wired`, an
        indefinite run (:attr:`_lane_loop_ok`), the exchange in session and at least one long lot
        held at this venue. Never raises."""
        try:
            if not getattr(self, "_lane_loop_ok", False) or not self._fast_lane_wired():
                return False
            if _watch_exchange_note(self._gap_clock()[0]) is not None:
                return False
            return bool(self._watch_symbols())
        except Exception:
            return False

    def _gap_wait(self, timeout: float, *, cycle_deadline: float | None = None) -> bool:
        """The loop's idle wait: ``True`` for a real wake (a stop, a restart, a host wake), ``False``
        at the timeout. With the lane off it is exactly ``self._wake.wait(timeout)``: one call, the
        same argument (``tests/test_held_watch_loop.py`` counts them). With the lane on the wait is
        cut into :data:`LANE_POLL_S` slices and the request table is read after each; the deadline is
        the ORIGINAL one (a pass that took 5 s leaves 5 s less to wait), so the next cycle does not
        move. A Sell request is never a wake: it runs the lane and the wait goes on.

        ``cycle_deadline`` (a reading of the same monotonic clock) is when the NEXT CYCLE is due, for
        the lane's room rule (:data:`LANE_MIN_ROOM_S`): the held watch waits in 5 s ticks, so the
        room is the cycle's and not this wait's own. ``None`` means this wait ends at the cycle
        deadline (the plain idle wait)."""
        if not self._lane_poll_on():
            return self._wake.wait(timeout)
        began = time.monotonic()
        try:
            return self._gap_wait_lane(timeout, cycle_deadline)
        except Exception:
            # L11: the `Event.wait` this replaces could not raise, and `run` has no `try` around the
            # idle wait: a fault in the lane's clock must not end the loop. Fall back to one plain wait
            # of what was left (measured on the real clock: the lane's own clock is the thing that failed).
            self._lane_warn("sell lane: the idle wait's clock failed; the rest of the gap is the plain "
                            "wait")
            return self._wake.wait(max(0.0, float(timeout) - (time.monotonic() - began)))

    def _gap_wait_lane(self, timeout: float, cycle_deadline: float | None) -> bool:
        """The lane's sliced wait (:meth:`_gap_wait` with the lane on). May raise on a clock fault:
        the caller falls back to the plain wait."""
        deadline = self._gap_clock()[1] + float(timeout)
        if cycle_deadline is None:
            cycle_deadline = deadline
        while True:
            remaining = deadline - self._gap_clock()[1]
            if remaining <= 0.0:
                return False
            if not self._lane_poll_on():
                return self._wake.wait(remaining)
            if self._wake.wait(min(LANE_POLL_S, remaining)):
                return True
            if deadline - self._gap_clock()[1] <= 0.0:
                return False                    # the deadline is reached: no poll at the boundary
            self._poll_sell_lane("poll", room_s=cycle_deadline - self._gap_clock()[1])

    def _lane_warn(self, message: str) -> None:
        """A lane fault, logged at most once a :data:`LANE_WARN_EVERY_S` (the poll runs 1/s)."""
        try:
            mono = self._gap_clock()[1]
        except Exception:
            mono = None
        last = getattr(self, "_lane_warned_mono", None)
        if mono is not None and last is not None and 0.0 <= mono - last < LANE_WARN_EVERY_S:
            log.debug("%s (repeated)", message, exc_info=True)
            return
        self._lane_warned_mono = mono
        log.exception("%s", message)

    def _lane_candidates(self, pending: Mapping[str, Any], mono: float,
                         exclude: frozenset = frozenset()) -> list[str]:
        """The pending requests the lane may sell now: a held long lot at this venue, not excluded,
        not given up (:data:`LANE_MAX_READ_ATTEMPTS` passes this cycle) and not inside its own
        :data:`LANE_MIN_GAP_S`. Sorted, so a pass is deterministic."""
        held = set(self._watch_symbols())
        memory = getattr(self, "_lane_memory", None) or {}
        out: list[str] = []
        for occ in sorted(pending):
            if occ not in held or occ in exclude:
                continue
            passes, not_before = memory.get(pending[occ].id, (0, 0.0))
            if passes >= LANE_MAX_READ_ATTEMPTS or mono < not_before:
                continue
            out.append(occ)
        return out

    def _poll_sell_lane(self, trigger: str, *, exclude: frozenset = frozenset(),
                        room_s: float | None = None) -> bool:
        """One look at the request table; a pass (:meth:`_run_sell_lane`) when a request for a held
        lot is pending and the lane's limits allow one. ``True`` if a pass ran. Cheap when nothing
        is pending: a ``sqlite_master`` check and a scan of the small ``manual_close_request`` table
        (one row per click, nothing prunes it yet; the partial unique index serves ``occ_symbol``, not
        ``status``), under the ledger lock taken with a bound (:data:`LANE_LOCK_WAIT_S`). Never raises.

        ``trigger`` is ``poll`` (the idle wait's slice), ``checkpoint`` (right after the tick) or
        ``after-cycle`` (right after the cycle's tail); it is in the timing line.

        ``room_s`` is the seconds left before the next cycle is due (``None``: not known, no rule).
        Under :data:`LANE_MIN_ROOM_S` no pass starts: the request is left to the cycle, whose exit stage
        sells it at its start; said once per request and cycle (L10)."""
        try:
            if self._stop or self._restart_loop or not self._lane_poll_on():
                return False
            mono = self._gap_clock()[1]
            last = getattr(self, "_lane_last_pass_mono", None)
            if last is not None and 0.0 <= mono - last < LANE_MIN_GAP_S:
                return False
            with _bounded_write_lock(LANE_LOCK_WAIT_S) as got:
                if not got:
                    return False                # another thread holds the lock: poll again next slice
                pending = manual_close_pending_by_symbol(self.conn, strict=True)
                candidates = self._lane_candidates(pending, mono, exclude) if pending else []
                if not candidates:
                    return False
            if room_s is not None and room_s < LANE_MIN_ROOM_S:
                declined = getattr(self, "_lane_declined", None)
                if declined is None:
                    declined = self._lane_declined = set()
                fresh = [occ for occ in candidates if pending[occ].id not in declined]
                declined.update(pending[occ].id for occ in candidates)
                if fresh:
                    log.info("sell lane: %s left to the cycle: %.0f s remain before it is due, a "
                             "pass needs %.0f s (the cycle's own exit stage sells it at its start)",
                             ", ".join(fresh), max(0.0, room_s), LANE_MIN_ROOM_S)
                return False
            return bool(self._run_sell_lane(trigger, exclude=exclude))
        except Exception:
            self._lane_warn("sell lane: the poll raised; the next cycle sells the request as before")
            return False

    def _run_sell_lane(self, trigger: str, *, exclude: frozenset = frozenset()) -> list:
        """Sell the pending requests for held lots, now, without a cycle: the wrapper of
        ``Engine.run_requested_exits`` (instant-sell brief section 3.7). Never raises. Returns the
        engine's ``ExitResult`` list (``[]`` when there was nothing to do or the pass was refused).

        In this order: pick up the pending rows (the engine sells a symbol only if it is in
        ``manual_close_requested``); the book before; the pass; the book after; resolve the
        requests whose lot left the book (``applied`` with the real fill price); seed the post-exit
        trace (WITHOUT a sample: the book is the cycle's old snapshot; without this call a lane close
        starts no trace, because the next cycle's diff is empty); pick up again (the engine's set now
        holds only what is still pending); publish the engine's exit looks and Sell attempts; one
        timing line per lot. The pass counts against each request's :data:`LANE_MAX_READ_ATTEMPTS`
        BEFORE it is made, so a pass that raises still counts. This function has no order code (a
        test fails the build if it names a submit, an order intent or a broker)."""
        results: list = []
        try:
            if getattr(self, "read_only", False) or getattr(self, "conn", None) is None:
                return results
            wall, mono = self._gap_clock()
            # The read and the first pickup share one BOUNDED hold of the write lock (the pickup takes
            # it again, reentrantly): another thread holding it means no pass now, not a wait (L1).
            with _bounded_write_lock(LANE_LOCK_WAIT_S) as got:
                if not got:
                    return results
                # The pickup first (slice 2a): it expires a request that is not for a lot held now, so
                # the candidates below are read from the table AFTER that cleanup.
                self._apply_manual_close_requests(wall, quiet=True)
                pending = manual_close_pending_by_symbol(self.conn, strict=True)
                symbols = self._lane_candidates(pending, mono, exclude)
                if not symbols:
                    return results
            held_before = {p.occ_symbol for p in self.engine.portfolio.open_positions}
            memory = self._lane_memory
            for occ in symbols:
                entry = memory.setdefault(pending[occ].id, [0, 0.0])
                entry[0] += 1
                entry[1] = mono + LANE_MIN_GAP_S
            self._lane_last_pass_mono = mono
            try:
                results = list(self.engine.run_requested_exits(wall, symbols))
            except Exception:
                log.exception("sell lane: the engine's exit-only pass raised; the next cycle sells "
                              "the request as before")
            gap_passes = getattr(self, "_lane_gap_passes", None)
            if trigger != "checkpoint" and gap_passes is not None:
                gap_passes.append((trigger, list(symbols), mono, self._gap_clock()[1]))
            # F-L1b (20 Nov 2026): the three steps that follow (resolve the request, seed the trace, pick
            # the table up again) wait for the shared write lock at most LANE_LOCK_WAIT_S, like the poll
            # (L1). They were unbounded: a page panel holding the lock for 10 s made the next cycle (and
            # every other lot's stop and target check) start 1.6 to 4.5 s late. A resolution the bound
            # cuts is NOT dropped (the next cycle's `closed_now` diff would not hold it: the lane closed
            # the lot): the symbols are kept in `_lane_unresolved` and the next cycle resolves them at its
            # top, before its own pickup. Without that a sold lot's request would stay `pending` and sell
            # a later re-buy of the same contract.
            after = self._gap_clock()[0]
            closed_now = held_before - {p.occ_symbol for p in self.engine.portfolio.open_positions}
            with _bounded_write_lock(LANE_LOCK_WAIT_S) as got:
                if got:
                    try:
                        self._resolve_manual_close_requests(after, closed_now)
                    except Exception:
                        log.exception("sell lane: manual-close resolution failed; the cycle resolves it")
                    try:
                        self._record_post_exit_trace(wall, closed_now, sample=False)
                    except Exception:
                        log.exception("sell lane: the post-exit trace could not be seeded")
                    self._apply_manual_close_requests(after, quiet=True)
                elif closed_now:
                    self._lane_unresolved |= set(closed_now)
                    log.info("sell lane: the ledger lock was busy for %.1f s after the pass; the "
                             "resolution of %s is left to the next cycle's start",
                             LANE_LOCK_WAIT_S, ", ".join(sorted(closed_now)))
            self._publish_manual_close_state(exit_looks=True)
            by_symbol = {getattr(r, "occ_symbol", None): r for r in results}
            for occ in symbols:
                request = pending[occ]
                result = by_symbol.get(occ)
                if result is None:
                    log.info("manual close lane: %s ran no pass (the engine returned no result), "
                             "trigger %s", occ, trigger)
                    continue
                log.info("%s", _lane_line(result, requested_at=request.instant, seen_at=wall,
                                          trigger=trigger))
            return results
        except Exception:
            self._lane_warn("sell lane: the pass wrapper raised; the next cycle sells the request "
                            "as before")
            return results

    def _note_cycle_start_lateness(self, due: float | None) -> None:
        """At a cycle's start: if it starts more than :data:`LATE_LINE_TOLERANCE_S` after it was ``due``
        (a gap-clock monotonic reading) and a Sell-lane pass ran in the idle gap, say so in ONE WARNING
        that names the pass (L9, review of 20 Nov 2026): N2's ``cycle_late:`` line measures only the
        cycle's own duration, so without this a cycle delayed by a gap pass explained nothing. A late
        start with no pass is not this line's business. Clears the pass list. Never raises."""
        try:
            passes = list(self._lane_gap_passes)
            self._lane_gap_passes.clear()
            if due is None or not passes:
                return
            now = self._gap_clock()[1]
            late = now - due
            if late <= LATE_LINE_TOLERANCE_S:
                return
            parts = []
            explained = 0.0
            for trigger, symbols, began, ended in passes:
                explained += max(0.0, ended - max(began, due))
                parts.append(f"{trigger} {', '.join(symbols)} for {ended - began:.1f} s (it began "
                             f"{due - began:+.1f} s before the cycle was due)")
            due_wall = dt.datetime.now(ET) - dt.timedelta(seconds=late)
            log.warning("cycle_late: the cycle due at %s ET started %.1f s late. A Sell-lane pass in the "
                        "idle gap explains %.1f s of it: %s. The pass is not a cycle and is not cut "
                        "short; the lane's own timing line has its steps.",
                        f"{due_wall:%H:%M:%S}", late, explained, "; ".join(parts))
        except Exception:
            log.debug("the late-start line could not be written", exc_info=True)

    def _sell_lane_checkpoint(self, handed: frozenset, room_s: float | None = None) -> None:
        """The checkpoint right after the tick (trigger ``checkpoint``): a click that landed after
        the cycle's own pickup (and after the engine's re-read at the top of its exit stage) is sold
        now and not a minute later. ``handed`` is the set the cycle's exit stage saw: a request it
        already attempted is left to the poll (after :data:`LANE_MIN_GAP_S`), so one cycle does not
        offer the same lot twice in the same second. ``room_s`` is the seconds of the cycle left (the
        room rule of :data:`LANE_MIN_ROOM_S`: a tick that ended at 55 of 60 s leaves the sale to the
        next cycle's own exit stage). Never raises."""
        try:
            if not self._lane_poll_on():
                return
            if handed:
                self._lane_last_pass_mono = self._gap_clock()[1]
            self._poll_sell_lane("checkpoint", exclude=frozenset(handed), room_s=room_s)
        except Exception:
            self._lane_warn("sell lane: the checkpoint raised; the next cycle sells the request "
                            "as before")

    def _manual_close_refresh(self) -> None:
        """The engine's ``manual_close_refresh`` hook (T0): called at the top of ``_run_exits`` so
        this cycle's exit stage sees a click that landed after the pre-tick pickup. The same pickup,
        quiet unless the set changed. Never raises."""
        try:
            self._apply_manual_close_requests(dt.datetime.now(dt.UTC), quiet=True,
                                              lock_wait_s=LANE_LOCK_WAIT_S)
        except Exception:
            log.debug("manual-close refresh failed", exc_info=True)

    def _publish_manual_close_state(self, *, exit_looks: bool = False) -> None:
        """Copy what the page reads about a Sell to the dashboard state: the engine's per-lot Sell
        attempts as plain dicts (``{occ: {**asdict(attempt), "at": iso}}``; the page's route never
        imports the engine) and whether the fast lane is on and wired. ``exit_looks=True`` (a lane
        pass) also republishes the engine's exit looks, copied. Never raises."""
        dash = getattr(self, "dashboard", None)
        if dash is None:
            return
        try:
            engine = self.engine
            if exit_looks:
                dash.exit_looks = dict(engine.last_exit_look)
            attempts = getattr(engine, "manual_close_attempts", None)
            if attempts is not None:
                out: dict[str, dict] = {}
                for occ, attempt in dict(attempts).items():
                    row = dataclasses.asdict(attempt) if dataclasses.is_dataclass(attempt) \
                        else dict(attempt)
                    at = row.get("at")
                    row["at"] = at.isoformat() if hasattr(at, "isoformat") else at
                    out[occ] = row
                dash.manual_close_attempts = out
            dash.manual_close_fast_lane = self._fast_lane_wired()
        except Exception:
            log.exception("the Sell state could not be published to the page")

    def _wire_manual_close_lane(self) -> None:
        """Hand the engine its T0 hook and tell the page whether the fast lane is on, once at boot
        (``build``) and again when :meth:`run` starts. ``DashboardState.manual_close_fast_lane`` is
        true only when the switch is on AND the lane is wired (the Sell route's ``fast_lane``).
        With the lane not wired the engine's hook is cleared. Never raises."""
        try:
            wired = self._fast_lane_wired()
            engine = self.engine
            if wired:
                engine.manual_close_refresh = self._manual_close_refresh
            elif getattr(engine, "manual_close_refresh", None) is not None:
                engine.manual_close_refresh = None
            dash = getattr(self, "dashboard", None)
            if dash is not None:
                dash.manual_close_fast_lane = wired
        except Exception:
            log.debug("the Sell lane could not be wired", exc_info=True)

    # ------------------------------------------------------ the held-position watch
    # HELD-WATCH-A (docs/held-watch.md). The ONE gap in the loop is the wait after a cycle; while
    # a lot is held it is spent reading the held contracts and TSLA every `held_watch_seconds`
    # and PUBLISHING what was read. It is single-threaded (no thread is added: the engine's
    # SQLite connection stays on the one thread that owns it), it places no order, it calls no
    # engine method and it changes no exit decision: the engine still decides once a cycle on
    # the cycle's own book. Any failure degrades to the plain wait this loop always had.
    def _watch_wanted(self, max_cycles: int | None) -> bool:
        """Should the idle gap be spent watching? ``False`` is the loop as it was.

        Never for a finite run (``--once``, ``--cycles N``, a test): those callers asked for a
        count and read what came back, and a sub-loop that reads the venue between their cycles
        would change both.
        """
        hw = self.held_watch
        return (hw is not None and hw.mode == "publish" and max_cycles is None
                and not self._stop and not self._restart_loop)

    def _watch_symbols(self) -> list[str]:
        """The open LONG positions this process's broker is the venue for, sorted.

        A short is a ledger inconsistency this bot never manages, and a lot at another venue is
        one this broker cannot sell (the venue interlock names it every cycle); neither is read.
        Unknown is not a mismatch (:func:`~tbot.risk.portfolio.venues_disagree`).
        """
        portfolio = getattr(self.engine, "portfolio", None)
        mine = getattr(getattr(self.engine, "broker", None), "venue", None)
        out: set[str] = set()
        for pos in getattr(portfolio, "open_positions", ()) or ():
            if pos.quantity > 0 and not venues_disagree(pos.venue, mine):
                out.add(pos.occ_symbol)
        return sorted(out)

    def _watch_status(self, state: str, reason: str | None, *, skipped: str | None = None,
                      failures: int | None = None) -> None:
        """Publish a status-only reading, carrying the last marks forward, if it changed.

        A mark keeps its true and growing age rather than vanishing when the watch stops, and
        the page says why it stopped. Never raises.
        """
        hw = self.held_watch
        dash = self.dashboard
        if hw is None or dash is None:
            return
        try:
            key = (state, reason, skipped, failures)
            if hw.last_status == key:
                return
            hw.last_status = key
            wall = hw.host_clock()[0]
            prev = getattr(dash, "watch", None)
            fields: dict[str, Any] = {}
            if prev is not None:
                fields = {"at": prev.at, "marks": prev.marks, "quotes": prev.quotes,
                          "spot": prev.spot, "spot_at": prev.spot_at,
                          "window_used": prev.window_used, "window_cap": prev.window_cap}
            dash.publish_watch(WatchReading(
                state=state, reason=reason, status_at=wall, interval_s=hw.seconds,
                ticks=hw.ticks, skipped=skipped,
                failures=hw.failures_in_a_row if failures is None else failures, **fields))
        except Exception:
            log.exception("held watch: the status could not be published")

    def _watch_gate(self) -> str | None:
        """Why the watch must not tick right now, or ``None``. Publishes the status it implies.

        Checked before every wait and again inside the tick: a flat book and any open breaker
        stop it AT ONCE, which is the whole of "it never asks a venue that is saying no".
        """
        hw = self.held_watch
        if hw is None or hw.mode != "publish":
            return "off"
        if self._cycle_running:
            return "a cycle is running"
        closed = _watch_exchange_note(hw.host_clock()[0])
        if closed is not None:
            # A lot held past the bell is not polled every five seconds all night and weekend
            # (about 14 MB of record a night, 52 MB a weekend, for a market that is not moving).
            self._watch_status("idle", closed)
            return "exchange closed"
        if not self._watch_symbols():
            self._watch_status("idle", "no open long position at this venue")
            return "book flat"
        # HELD-READ-EVERY-5S (22 Nov 2026): with held_read_keep_trying ON the builder's gate is None (the loop keeps its
        # step through a pause or a wait, and a tick that may not send says why on its reading); OFF it is
        # `hold_reason()`, exactly. A builder without `watch_gate_reason` (a test double) gives `hold_reason()`.
        builder = hw.builder
        why = (builder.watch_gate_reason() if hasattr(builder, "watch_gate_reason")
               else builder.hold_reason())
        if why is not None:
            self._watch_status("stopped", why)
            return why
        if hw.failures_in_a_row >= WATCH_MAX_FAILURES_IN_A_ROW:
            self._watch_status("stopped", f"{hw.failures_in_a_row} ticks in a row raised; "
                                          f"the plain wait until the next cycle",
                               failures=hw.failures_in_a_row)
            return "repeated failures"
        return None

    def _watch_until(self, deadline: float) -> None:
        """Spend the idle gap until ``deadline`` (a ``host_clock`` monotonic reading) watching.

        Returns at the deadline, on a stop or restart request (it wakes at once, like the wait it
        replaces), and after waiting out whatever is left when it stopped early. **A cycle is
        never started early, and never started late by a tick:** no tick starts in the last
        :data:`WATCH_STOP_BEFORE_CYCLE_S`, and no request inside one is started unless its worst
        case (:data:`WATCH_REQUEST_WORST_S`) fits in what is left (the builder is told). Never
        raises: anything that goes wrong is logged and the remainder is the plain wait.
        """
        hw = self.held_watch
        assert hw is not None
        hw.failures_in_a_row = 0
        hw.period = {"ticks": 0, "skipped": 0, "option": 0, "stock": 0, "last": None,
                     "deadline": deadline}
        try:
            self._watch_period(deadline)
        except Exception:
            log.exception("held watch: the idle sub-loop raised; the rest of the gap is the "
                          "plain wait")
        finally:
            self._watch_log_period()
        remaining = deadline - hw.host_clock()[1]
        if remaining > 0.0 and not (self._stop or self._restart_loop):
            self._gap_wait(remaining, cycle_deadline=deadline)

    def _watch_period(self, deadline: float) -> None:
        hw = self.held_watch
        assert hw is not None
        last_wall, last_mono = hw.host_clock()
        while not (self._stop or self._restart_loop):
            _wall, mono = hw.host_clock()
            remaining = deadline - mono
            if remaining <= hw.stop_before_cycle_s:
                return                      # the last seconds are the plain wait's
            if self._watch_gate() is not None:
                return
            if self._gap_wait(min(hw.seconds, remaining - hw.stop_before_cycle_s),
                              cycle_deadline=deadline):
                return                      # a stop or a restart: `run` reads the flag
            wall, mono = hw.host_clock()
            hidden = hidden_seconds(last_wall, last_mono, wall, mono)
            if hidden > gap_threshold_s(self.config):
                # The host slept between two ticks. The cycle reconciles with the venue before it
                # decides; a tick on a clock and a book it has just learned are stale would only
                # publish a number from before the sleep as though it were from now.
                self._watch_status("stopped", f"the host slept {hidden:.0f}s; the cycle "
                                              f"reconciles first")
                return
            last_wall, last_mono = wall, mono
            if deadline - mono <= hw.stop_before_cycle_s:
                return
            if self._watch_gate() is not None:
                # The bell, a breaker or a closed book may have come DURING the wait: the gate
                # at the top of the loop judged the instant before it.
                return
            if not self._watch_tick():
                return

    def _watch_tick(self) -> bool:
        """One tick: read the held contracts and TSLA, publish, record. ``False`` stops the
        watch for the rest of this idle period. Never raises.

        It calls the builder's :meth:`~tbot.data.webull_chain.WebullChainBuilder.refresh` and
        nothing on the engine, the broker or the ledger. What it publishes goes to
        :meth:`DashboardState.publish_watch` and never to ``latest["chain"]``, the engine's
        snapshot or the recent history: a three-row book written there would blank every panel
        and the proposer that reads a whole one.
        """
        hw = self.held_watch
        if hw is None or hw.mode != "publish":
            return False
        if self._cycle_running:
            # The structural guard. The sub-loop only runs between cycles, so this fires only
            # for a caller that reached the watch from inside one.
            return False
        try:
            symbols = self._watch_symbols()
            if not symbols:
                self._watch_status("idle", "no open long position at this venue")
                return False
            wall0, mono0 = hw.host_clock()
            deadline = hw.period.get("deadline")
            refresh = hw.builder.refresh(
                symbols, wall0, purpose="held",
                budget_s=None if deadline is None else max(0.0, deadline - mono0),
                request_worst_s=WATCH_REQUEST_WORST_S)
            latency_ms = max(0.0, (hw.host_clock()[1] - mono0) * 1000.0)
            asked = refresh.option_requests > 0
            period = hw.period
            period["option"] = period.get("option", 0) + refresh.option_requests
            period["stock"] = period.get("stock", 0) + refresh.stock_requests
            if refresh.skipped is not None and not asked:
                period["skipped"] = period.get("skipped", 0) + 1
            received = refresh.received_at or wall0
            # The exits' own fresh-bid bound (`quick_profit_bid`'s), read off the rules the
            # engine is exiting on when it has published them: never a number of the watch's own.
            bound_s = float((getattr(self.dashboard, "exit_rules", None)
                             or ExitRules()).trail_max_quote_age_s)
            verdicts = {sym: judge_held_quote(answer, received, bound_s)
                        for sym, answer in refresh.answers.items()}
            marks = {sym: v.mark for sym, v in verdicts.items() if v.mark is not None}
            # A tick that asked and read no price is not a healthy tick: said on the reading, so
            # the health row calls it degraded instead of ticking green over a venue that failed,
            # answered one-sidedly, or answered with quotes the exits would not accept.
            note = refresh.skipped
            if note is None and not marks:
                note = ("the request returned nothing" if not refresh.answers else
                        "no held contract had a publishable mark: "
                        + "; ".join(sorted({v.gap for v in verdicts.values() if v.gap})))
            quotes: dict[str, WatchedQuote] = {}
            contracts: dict[str, dict[str, Any]] = {}
            for sym, answer in refresh.answers.items():
                q, v = answer.quote, verdicts[sym]
                contracts[sym] = {"bid": q.bid, "ask": q.ask, "bid_size": q.bid_size,
                                  "ask_size": q.ask_size, "quote_time": v.stamp_at,
                                  "mark": v.mark, "stamp": v.stamp, "quote_age_s": v.age_s,
                                  "mark_gap": v.gap}
                if v.mark is not None:
                    quotes[sym] = WatchedQuote(bid=q.bid, ask=q.ask, bid_size=q.bid_size,
                                               ask_size=q.ask_size, quoted_at=v.stamp_at,
                                               stamp=v.stamp)
            stock = refresh.stock
            dash = self.dashboard
            if asked:
                hw.ticks += 1
                period["ticks"] = period.get("ticks", 0) + 1
                period["last"] = (received, len(marks), len(symbols))
                if dash is not None:
                    hw.last_status = ("on", None, note, 0)
                    dash.publish_watch(WatchReading(
                        state="on", reason=None, status_at=received, at=received,
                        marks=marks, quotes=quotes,
                        spot=None if stock is None else stock.price,
                        spot_at=None if stock is None else usable_quote_stamp(stock, received),
                        interval_s=hw.seconds, ticks=hw.ticks, failures=0,
                        window_used=refresh.window_used, window_cap=refresh.window_cap,
                        skipped=note))
            else:
                self._watch_status("on", None, skipped=refresh.skipped, failures=0)
            if hw.recorder is not None:
                hw.recorder.record_tick(
                    ts=wall0, mode=hw.mode, symbols=symbols, contracts=contracts,
                    spot=(None if stock is None else {
                        "price": stock.price, "bid": stock.bid, "ask": stock.ask,
                        "quote_time": usable_quote_stamp(stock, received)}),
                    option_requests=refresh.option_requests,
                    stock_requests=refresh.stock_requests,
                    window_used=refresh.window_used if refresh.window_used >= 0 else None,
                    window_cap=refresh.window_cap, k_last=refresh.k_last, share=refresh.share,
                    watch_in_window=refresh.watch_in_window, skipped=refresh.skipped,
                    stock_skipped=refresh.stock_skipped,
                    latency_ms=latency_ms if asked else None, interval_s=hw.seconds)
            hw.failures_in_a_row = 0
            return True
        except Exception as exc:
            hw.failures_in_a_row += 1
            mono_now = hw.host_clock()[1]
            if hw.warned_at is None or mono_now - hw.warned_at >= WATCH_WARN_EVERY_S:
                hw.warned_at = mono_now
                log.exception("held watch: a tick raised (%d in a row); the cycle is "
                              "unaffected", hw.failures_in_a_row)
            else:
                log.debug("held watch: a tick raised again: %s", type(exc).__name__)
            # `_watch_status` never raises (it is its own guard).
            if hw.failures_in_a_row >= WATCH_MAX_FAILURES_IN_A_ROW:
                self._watch_status(
                    "stopped", f"{hw.failures_in_a_row} ticks in a row raised "
                               f"({type(exc).__name__}); the plain wait until the next cycle",
                    failures=hw.failures_in_a_row)
                return False
            self._watch_status("on", None, skipped=f"a tick raised {type(exc).__name__}",
                               failures=hw.failures_in_a_row)
            return True

    def _watch_log_period(self) -> None:
        """One INFO line per idle period, and nothing at all when the watch did nothing."""
        hw = self.held_watch
        if hw is None:
            return
        try:
            p = hw.period or {}
            if not (p.get("ticks") or p.get("skipped")):
                return
            last = p.get("last")
            reading = getattr(self.dashboard, "watch", None) if self.dashboard else None
            log.info(
                "held watch: %d tick(s), %d skipped, %d option + %d stock request(s) this gap; "
                "last read %s of %s held mark(s); option window %s/%s%s",
                p.get("ticks", 0), p.get("skipped", 0), p.get("option", 0), p.get("stock", 0),
                "-" if last is None else last[1], "-" if last is None else last[2],
                "-" if reading is None or reading.window_used is None else reading.window_used,
                "-" if reading is None or reading.window_cap is None else reading.window_cap,
                "" if reading is None or not reading.skipped
                else f"; last tick skipped: {reading.skipped}")
        except Exception:
            log.debug("held watch: the period line could not be written", exc_info=True)

    def _record_refusals(self, now: dt.datetime, result) -> None:
        """Write down what the bot considered and what stopped it.

        `record_decision` and `record_rejection` have existed since the first
        version with **no caller**, so the `decision` and `rejection` tables were
        empty while the bot declined to trade on every cycle of every session.

        Their own module says why that matters: "The refusals matter as much as
        the trades. A dry run's most informative artefact is the record of what
        it would have done and what stopped it." On a two-week run whose product
        is the collected data, and on a morning that has produced no fills at
        all, the refusals are not merely informative -- they are the entire
        dataset.

        Never raises. A bookkeeping failure must not cost the cycle.
        """
        if self.conn is None:
            return
        try:
            level = str(result.level).split("_")[0]
            # With the contract wherever the cycle paired it, and never by
            # inference. `Engine` appends each decision and `(intent,
            # decision)` to `priced_candidates` together, so the pairing is a
            # recorded fact, not a positional guess. This used to say the
            # contract "is not reachable from here" and write every refusal
            # without it -- so the natural key (as_of, rule_code, detail,
            # contract_id) collapsed N contracts one portfolio rule refused into
            # ONE row, and the record could not say which were refused.
            # `record_rejection`'s own docstring names `occ_symbol` as the fix.
            paired: set[int] = set()
            for intent, d in result.priced_candidates:
                paired.add(id(d))
                legs = getattr(intent, "legs", None) or ()
                occ = legs[0].quote.occ_symbol if legs else None
                for v in d.failures:
                    record_rejection(self.conn, as_of=now, rule_code=v.rule,
                                     detail=v.detail[:400], occ_symbol=occ,
                                     underlying=self.config["symbol"])
            # A decision the engine did not pair with an intent -- a
            # `TRUNCATED` one, which names its legs in its own detail -- is
            # written exactly as before.
            for d in result.decisions:
                if id(d) in paired:
                    continue
                for v in d.failures:
                    record_rejection(self.conn, as_of=now, rule_code=v.rule,
                                     detail=v.detail[:400],
                                     underlying=self.config["symbol"])
            # A cycle that produced no candidate at all is a refusal too, and
            # the one the "why not trading" panel is really about. Recorded
            # against a synthetic rule code so it can be counted alongside the
            # rest rather than living only in a log line.
            for err in result.errors:
                record_rejection(self.conn, as_of=now, rule_code=_refusal_code(err),
                                 detail=err[:_REFUSAL_DETAIL_CHARS],
                                 underlying=self.config["symbol"])
            for order in result.orders:
                meta = order.intent.meta or {}
                record_decision(
                    self.conn, decision_id=order.idempotency_key, as_of=now,
                    action="buy", capability_level=level,
                    occ_symbol=order.intent.legs[0].quote.occ_symbol,
                    qty=order.intent.quantity,
                    limit_price=order.intent.limit_price,
                    confidence=float(meta.get("confidence", 0.0)),
                    rationale=str(meta.get("headline", ""))[:400],
                    underlying=self.config["symbol"])
        except Exception as exc:
            log.debug("refusals not recorded: %s", type(exc).__name__)

    def _run_lab(self, now: dt.datetime) -> None:
        """Fan the cycle's view out to every book.

        The books read the view the proposer already built, so one fetch is read
        once and every book scores the same instant. But the lab must not
        *depend* on the desk having proposed, and it used to: the view was
        published inside ``propose``, and ``Engine.tick`` returns before
        ``propose`` both inside the session-end flatten window and below
        ``may_open``. So for the last twenty minutes of every session no book
        ran at all -- and those are the only twenty minutes in which a book can
        fire ``SESSION_END``. Every position would have been carried overnight,
        in books whose own rule is that this universe is never held overnight,
        and every trade the run recorded would have carried a gap its rules
        forbid. Nothing raised. The lab simply had nothing to do, once a day.

        So when the desk did not propose, the view is built here from the
        snapshot the cycle already fetched. It costs no request. It is gated on
        ``may_close`` rather than ``may_open``, which is the standing rule
        applied consistently: closing is how risk is reduced, so it is never
        gated on the permission to take new risk. Lab *entries* keep their own
        flatten-window gate, in ``_run_entries``.

        Running the books against a stale view from a previous cycle would date
        every decision to a market that has moved on, so a repeat is refused on
        identity.
        """
        if self.lab is None or self.dashboard is None:
            return
        snapshot = self.engine.last_snapshot
        if snapshot is None or snapshot is self._last_lab_snapshot:
            # No chain this cycle, or the same chain the books have already
            # traded. The staleness test is the *snapshot* rather than the view:
            # once the view can be rebuilt here, two views of one instant are
            # distinct objects and identity would no longer refuse the repeat.
            return
        view = getattr(self.dashboard, "market_view", None)
        if view is None or view.snapshot is not snapshot:
            if not self.engine.ladder.level.may_close:
                return
            view = publish_view(
                self.dashboard, snapshot, self.engine.last_clusters or [],
                config=self.config,
                confidence_ceiling=self.engine.ladder.level.confidence_ceiling)
        self._last_lab_snapshot = snapshot
        # The ladder's level, passed rather than defaulted. `run_cycle` grew
        # this parameter the same day and this caller was not updated with it,
        # so every lab round trip was stamped `""`: `usable_for_learning` was
        # False on all of them, `taken_while_healthy()` was empty, and
        # `readiness()` graded **zero** trades. Measured on the live journal --
        # 12 open rows, all `capability_level: ""`, none L4 or L3 -- and the
        # lab produces 100% of the go-live evidence, so the one number the
        # cutover depends on was computed from an empty sample and reported as
        # a verdict. The same shape as `refresh_rates` and `publish_cycle`:
        # built, tested, and reached by nobody.
        # The enum itself: `_capability` accepts the enum, its value or its
        # name, and says that which one the caller holds is not its business.
        self.lab.run_cycle(view, now=now,
                           capability_level=self.engine.ladder.level)

    def _build_long_term_candidate_context(
            self, now: dt.datetime, result: CycleResult) -> LongTermCandidateContext | None:
        """The real inputs ``long_term``'s own candidate handler
        (``tbot.learning.parameter_candidates._long_term_candidate_handler``) needs, built
        from state THIS cycle already computed -- the wiring gap the research that preceded
        this build named as the real blocker to TRADE-LEARNING-LOOP Phase 4 (``long_term``'s
        candidate handler was a documented no-op because nothing built this context).

        ``None`` when the strategy is off, when the market is not open this cycle, or when
        this cycle has no chain snapshot to test against -- the same "no inputs, no action"
        discipline every other candidate handler here already follows; the caller simply
        does not pass a ``long_term_context`` and the handler itself treats an absent one as
        a no-op.

        **The market-open check is a real gate, not a formality** (INTEGRATION-AUDIT-9NOV,
        found 9 Nov 2026): ``self.engine.last_snapshot`` is deliberately the LAST snapshot on
        a cycle with no fresh fetch (``tick()``'s own "the market is shut and the book cannot
        have moved" comment) -- correct for keeping the dashboard showing something, wrong
        for testing a hypothetical entry pick against a chain that is not this cycle's own.
        Without this check, a post-close cycle could re-test the same stale chain against
        every tunable key, manufacturing candidate "evidence" from cycles where nothing
        actually happened.

        Entry-side fields (``snapshot``/``direction``/``held``/``cooled_off``/
        ``real_entry_occ_symbol``) are computed fresh here, the same way
        ``_long_term_intents`` computes them for the REAL decision -- the direction from
        ``long_term``'s OWN read of the one-minute tape (:func:`_long_term_direction`), never
        the opening drive's reading (SEGREGATION Group B, 11 Nov 2026) -- including a second,
        read-only call to :func:`tbot.paper_trading.compute.long_term.pick_contract` with the real
        (unmodified) config, solely to learn what the real cycle would have picked, never a
        second fetch and never anything that could itself place an order. Exit-side fields
        come from :meth:`tbot.engine.Engine.long_term_exit_snapshots`, the real inputs
        ``Engine._run_exits`` already computed this cycle for the one ``long_term`` lot it
        processed, if any -- ``None`` fields when the book holds no ``long_term`` lot this
        cycle, never guessed.
        """
        if not getattr(result, "market_open", False):
            return None
        if self.config.get("long_term_enabled", False) is not True:
            return None
        snapshot = self.engine.last_snapshot
        if snapshot is None:
            return None
        asof = market_date(now)
        direction = _long_term_direction(
            config=self.config, bar_stage=self.bar_stage,
            venue_status=getattr(self.dashboard, "venue_status", None), at=now).direction
        held = held_contracts(getattr(self.dashboard, "portfolio", None))
        cooled = dict(getattr(result, "cooled_off", None) or {})
        real_entry_occ_symbol = None
        if direction in ("up", "down"):
            try:
                profile = long_term_profile(self.config)
                real_quote = long_term_pick_contract(
                    snapshot.quotes, direction, asof=asof, config=self.config,
                    profile=profile, held=held, cooled_off=cooled)
            except Exception:
                log.exception("long_term candidate context: could not re-derive the real "
                              "entry pick; the candidate handler proceeds with no comparison "
                              "value for this cycle")
                real_quote = None
            real_entry_occ_symbol = getattr(real_quote, "occ_symbol", None)

        # One context per open lot (PAPER-5, 21 Nov 2026): the engine keeps every lot's exit
        # inputs, and two lots were open together on 5 of 15 entries on 19-20 Nov. The entry side is
        # shared; the flat exit fields of the returned context are the LAST lot's (what a
        # single-lot caller always read) and `lots` carries each lot on its own inputs.
        lot_snapshots = list(self.engine.long_term_exit_snapshots().values())

        def _context_for(exit_snapshot: Mapping[str, Any]) -> LongTermCandidateContext:
            return LongTermCandidateContext(
                now=now, asof=asof, config=self.config, snapshot=snapshot, direction=direction,
                held=held, cooled_off=cooled, real_entry_occ_symbol=real_entry_occ_symbol,
                occ_symbol=exit_snapshot.get("occ_symbol"),
                entry_price=exit_snapshot.get("entry_price"),
                quantity=exit_snapshot.get("quantity", 1) or 1,
                mark=exit_snapshot.get("mark"), sellable=exit_snapshot.get("sellable"),
                opened_at=exit_snapshot.get("opened_at"), expiry=exit_snapshot.get("expiry"),
                printed_bid=exit_snapshot.get("printed_bid"),
                quote_age_s=exit_snapshot.get("quote_age_s"),
                next_event_date=exit_snapshot.get("next_event_date"),
                # LONG-TERM-SAME-DAY: the live engine's own flatten window at this cycle's clock,
                # read whether or not a live lot is held (the entry-side hypothetical lots resolve
                # against it too), so a hypothetical lot is sold the day it is bought, as the live
                # one is.
                close_before_end_min=self.engine.flatten_window_min(now),
                real_exit_reason=exit_snapshot.get("real_exit_reason"),
                # LONG-TERM-PROFIT-FLOOR: the lot's own memory of its highest fresh printed bid, so the hypothetical
                # decision runs the floor the live lot ran and the pair differs in the proposed key only.
                floor_peak=exit_snapshot.get("floor_peak"))

        if not lot_snapshots:
            return _context_for({})
        return replace(_context_for(lot_snapshots[-1]),
                       lots=tuple(_context_for(s) for s in lot_snapshots))

    def _run_parameter_candidates(self, now: dt.datetime, result: CycleResult) -> None:
        """TRADE-LEARNING-LOOP Phase 4: test every ``status='proposed'`` parameter-tuner
        proposal against real market data, zero-risk, before anyone considers promoting it.

        A thin wrapper, the same shape as :meth:`_run_lab`: it builds the ``context`` a
        registered handler might need from state this cycle has ALREADY computed (never
        fetches anything of its own) and hands it to :func:`run_tuner_candidates`, which owns
        dispatch and never raises. ``result`` is accepted for the same reason every other
        per-cycle hook here takes it -- so a later handler can read what THIS cycle decided
        (``self.dashboard.opening_drive``, the real reading) -- even though this method itself
        does not read any of its fields directly.

        ``context["long_term_context"]`` (9 Nov 2026 wiring fix): built by
        :meth:`_build_long_term_candidate_context`, the real context ``long_term``'s own
        candidate handler needs -- the gap that previously left it a documented no-op.
        """
        if self.conn is None or self.dashboard is None:
            return
        macd_rsi_rt = self.macd_rsi
        macd_rsi_real_decision = (
            macd_rsi_rt.cycle.decision
            if (macd_rsi_rt is not None and macd_rsi_rt.cycle is not None
                and macd_rsi_rt.cycle.at == now) else None)
        try:
            long_term_context = self._build_long_term_candidate_context(now, result)
        except Exception:
            log.exception("long_term candidate context build failed; its candidate handler "
                          "is a no-op this cycle, every other strategy's test is unaffected")
            long_term_context = None
        context = {
            "state": self.dashboard,
            "snapshot": self.engine.last_snapshot,
            "drive_log": getattr(self.dashboard, "opening_drive_log", None),
            "bar_stage": self.bar_stage,
            "view": getattr(self.dashboard, "market_view", None),
            "marks": self.engine.marks(),
            "macd_rsi_real_decision": macd_rsi_real_decision,
            "long_term_context": long_term_context,
        }
        _run_tuner_candidates(self.conn, self.config, now, context=context)

    def _record_long_term_giveback_shadow(self, now: dt.datetime) -> None:
        """LONG-TERM-GIVEBACK-SHADOW (10 Nov 2026): persist the real give-back reading
        ``Engine._run_exits`` already computed this cycle for EACH ``long_term`` lot it
        processed (one record per lot since 24 Nov 2026, feature F7). Reads
        :meth:`tbot.engine.Engine.long_term_giveback_shadows`, never recomputes anything, and
        writes only ``long_term_giveback_shadow`` -- a reading is never a trade and never
        reaches ``long_term``'s own real exit decision, which this cycle already made before
        this method runs.

        A no-op when there is no connection yet or no ``long_term`` lot this cycle. Each lot has
        its own ``try``: a fault in one lot's row (logged once per cause) never skips the others.
        A reading whose own ``fired`` is unreadable is still recorded (handled by the recorder).
        """
        if self.conn is None:
            return
        for snapshot in self.engine.long_term_giveback_shadows():
            try:
                record_giveback_shadow_reading(
                    self.conn, occ_symbol=snapshot["occ_symbol"], opened_at=snapshot["opened_at"],
                    venue=snapshot["venue"], price_paid=snapshot["price_paid"],
                    quantity=snapshot["quantity"], reading=snapshot["reading"], now=now)
            except Exception as exc:
                _log_long_term_shadow_fault("giveback", snapshot, exc, now)

    def _record_long_term_trend_shadow(self, now: dt.datetime) -> None:
        """LONG-TERM-TREND-SHADOW (11 Nov 2026): persist the real chart-reading verdict
        ``Engine._run_exits`` already computed this cycle for EACH ``long_term`` lot it
        processed (one record per lot since 24 Nov 2026, feature F7). Reads
        :meth:`tbot.engine.Engine.long_term_trend_shadows`, never recomputes anything, and
        writes only ``long_term_trend_shadow`` -- a reading is never a trade and never
        reaches ``long_term``'s own real exit decision, which this cycle already made before
        this method runs.

        A no-op when there is no connection yet or no ``long_term`` lot this cycle. The same
        shape as :meth:`_record_long_term_giveback_shadow`, called right alongside it. The
        counterfactual sale is priced on the entry's ``fresh_bid`` (a bid the real ladder could
        sell at, ``None`` when the quote is older than 30 s or unstamped), never on the cycle's
        raw mark.
        """
        if self.conn is None:
            return
        for snapshot in self.engine.long_term_trend_shadows():
            try:
                record_trend_shadow_reading(
                    self.conn, occ_symbol=snapshot["occ_symbol"], opened_at=snapshot["opened_at"],
                    venue=snapshot["venue"], price_paid=snapshot["price_paid"],
                    quantity=snapshot["quantity"], verdict=snapshot["verdict"],
                    sellable=snapshot["fresh_bid"], quote_age_s=snapshot["quote_age_s"], now=now)
            except Exception as exc:
                _log_long_term_shadow_fault("trend", snapshot, exc, now)

    def _run_parameter_tuner_nightly(self, now: dt.datetime) -> None:
        """TRADE-LEARNING-LOOP Phase 3: once a trading day, after the close, propose a
        bounded nudge for every strategy's own whitelisted settings key.

        A thin wrapper: `maybe_run_nightly` owns the once-a-day gate and the whole pass,
        this method only supplies this process's own connection and config and logs the
        result. Writes nothing this process did not already have write access to --
        `strategy_parameter_proposal` only, through the same `write_lock()` every other
        writer here holds, since this runs on the main cycle thread like `_run_lab`.
        """
        if self.conn is None:
            return
        outcomes = _maybe_run_tuner_nightly(self.conn, self.config, now=now)
        if outcomes is None:
            return
        proposed = sum(1 for o in outcomes if type(o).__name__ == "Proposal")
        log.info("parameter-tuner nightly pass: %d key(s) checked, %d proposal(s), "
                 "%d insufficient", len(outcomes), proposed, len(outcomes) - proposed)

    def _run_vrp_shadow(self, at: dt.datetime) -> None:
        """S4 (8 Nov 2026 backlog, docs/AUDIT-2026-11-07-full-system-review.md): a STANDING,
        record-only shadow arm for selling option premium -- the opposite of every live
        proposer here, which only ever buys. Reuses THIS cycle's own already-fetched chain
        snapshot (CLAUDE.md section 2: never a second fetch) to build eight hypothetical
        multi-leg structures (`tbot.shadow_learning.research.vrp_shadow.STRUCTURES`), mark them to market
        every cycle, and resolve them at this session's own flatten cutoff -- the same
        same-day-only constraint every other strategy here already has, which is the exact
        mechanism the one-off VRP study the 7 Nov audit describes attributed its own 0-of-8
        result to ("mainly from giving up the overnight premium"). See
        `tbot.shadow_learning.research.vrp_shadow`'s own docstring for what is NOT claimed here and what of
        the original study could not be found and was therefore reconstructed rather than
        replicated.

        A thin wrapper, the same shape as `_run_lab`/`_run_parameter_candidates`: it never
        fetches anything of its own, it can never delay or fail a trading decision, and a
        failure here never stops the bot trading -- guarded by the caller exactly like every
        other post-trade stage.
        """
        if self.conn is None:
            return
        snapshot = self.engine.last_snapshot
        if snapshot is None:
            return
        asof = market_date(at)
        market_date_s = asof.isoformat()
        reached = bool(_vrp_flatten_reached(at))
        fresh: dict[str, VrpStructurePlan | str] | None = None
        for name in VRP_SHADOW_STRUCTURES:
            plan = _load_vrp_structure(self.conn, market_date_=market_date_s, structure=name)
            if plan is None:
                if fresh is None:
                    fresh = _build_vrp_structures(snapshot, asof)
                candidate = fresh.get(name)
                if not isinstance(candidate, VrpStructurePlan):
                    continue  # could not be built this cycle; try again next cycle
                _open_vrp_structure(self.conn, market_date_=market_date_s, plan=candidate,
                                    opened_at=at)
                plan = candidate
            if reached:
                _resolve_vrp_structure(self.conn, market_date_=market_date_s, structure=name,
                                       plan=plan, snapshot=snapshot, resolved_at=at)
            else:
                _update_vrp_mark(self.conn, market_date_=market_date_s, structure=name,
                                 plan=plan, snapshot=snapshot, priced_at=at)

    def _run_shadow_auto_promotion(self, now: dt.datetime) -> None:
        """SHADOW-AUTO-PROMOTE (9 Nov 2026): once a trading day, right after the parameter-
        tuner's own nightly pass above (same cycle, called just after it, so this pass
        always sees today's freshly-computed proposals before they are a day old), auto-
        apply a tested candidate that has cleared the operator's 5-trade floor with a
        genuinely positive verdict -- `opening_drive`/`macd_rsi` only, never `long_term`.

        A thin wrapper, the same shape as `_run_parameter_tuner_nightly`:
        `shadow_auto_promotion.maybe_run_nightly` owns the once-a-day gate, the paper-only
        check, the floor, the verdict and the settings write; this method only supplies this
        process's own connection, config and the settings-write closure `build()` constructed,
        and logs a summary. A hand-built `Application` with no `apply_shadow_auto_promotion_row`
        closure does nothing here -- the same "no callback, no action" discipline
        `Engine.refresh_promoted_strategies` already uses. Every ACTUAL switch-over is already
        logged loudly, at WARNING, from inside `evaluate_candidates` itself (so it is testable
        directly, without going through this wrapper); this method's own log line is a quieter
        per-pass summary, never a duplicate of that warning.
        """
        if self.conn is None or self.apply_shadow_auto_promotion_row is None:
            return
        outcomes = _maybe_run_shadow_auto_promotion(
            self.conn, self.config, now=now, apply_row=self.apply_shadow_auto_promotion_row)
        if outcomes is None:
            return
        applied = sum(1 for o in outcomes if type(o).__name__ == "Applied")
        log.info("shadow-auto-promote nightly pass: %d candidate(s) checked, %d applied, "
                 "%d not applied", len(outcomes), applied, len(outcomes) - applied)

    def _run_drive_earn_back_nightly(self, now: dt.datetime) -> None:
        """DRIVE-EARN-BACK (11 Nov 2026): once a trading day, after the close, log
        `opening_drive`'s real readiness to earn its way back into real trading.

        A thin wrapper, the same shape as `_run_shadow_auto_promotion`:
        `drive_earn_back.maybe_run_nightly` owns the once-a-day gate and the whole
        eligibility read; this method only supplies this process's own connection and
        config, and logs the result loudly. Writes nothing -- not a settings row, not an
        order -- the one and only way `opening_drive` actually trades again is a separate,
        explicit operator command (`opening_drive_earn_back_override`, via `config_sync`).
        """
        if self.conn is None:
            return
        snapshot = _maybe_run_drive_earn_back(self.conn, self.config, now=now)
        if snapshot is None:
            return
        if snapshot.eligible:
            log.warning(
                "drive-earn-back: opening_drive is ELIGIBLE -- %d trades over %d trading "
                "days, %.1f%% win rate, avg P&L $%.2f. Nothing changes until the operator "
                "runs `python -m tbot.storage.config_sync --set "
                "opening_drive_earn_back_override true`.",
                snapshot.trades, snapshot.trading_days, (snapshot.win_rate or 0.0) * 100.0,
                snapshot.avg_pnl_dollars or 0.0)
        else:
            log.info("drive-earn-back: opening_drive not yet eligible -- %s",
                     "; ".join(snapshot.reasons) or "no reason given")

    def _run_state_archive(self, now: dt.datetime) -> None:
        """LEARNING-ARCHIVE (22 Nov 2026): sweep the state files and, from 16:30 ET, take the daily set. Skipped in a reporting
        process and without an archive. Says one INFO line when a version was written. Never raises."""
        archive = getattr(self, "state_archive", None)
        if archive is None or self.read_only:
            return
        # The archive reads its own wall clock: a version is stamped when it is CAPTURED, not with the cycle's start (a sweep late in a cycle
        # would otherwise carry an earlier stamp than a save the hook took before it; fix round 1, N5). `now` is the cycle's clock.
        swept = archive.sweep(None, budget_s=ARCHIVE_CYCLE_SWEEP_BUDGET_S)
        daily = archive.daily_set(None)
        wrote = [*swept.written, *daily.written]
        if wrote:
            log.info("learning archive: %d new version(s): %s", len(wrote), ", ".join(wrote))

    def _run_host_clock_watch(self, now: dt.datetime) -> None:
        """HOST-CLOCK-ALARM (25 Nov 2026): step the host-clock watch once and publish its reading to the page. Skipped in a reporting
        process and without a watch. The watch writes its own log line (on a state change, hourly while bad) and never raises; the
        reading is a dict of plain values for ``/api/resilience``. Reads the cycle's clock and the watch; touches nothing else."""
        watch = getattr(self, "host_clock_watch", None)
        if watch is None or self.read_only:
            return
        reading = watch.step(now)
        if self.dashboard is not None:
            self.dashboard.host_clock_status = reading.as_status()

    def _run_big_moves_nightly(self, now: dt.datetime) -> None:
        """PD-2 (21 Nov 2026): once a trading day, after the close, record the day's big fast moves of the
        underlying (a 3-sigma 5-minute move, a 5% move in 30 minutes) with the next 30 minutes and what
        `long_term` did.

        A thin wrapper, the same shape as `_run_drive_earn_back_nightly`: `big_moves.maybe_run_nightly`
        owns the once-a-day gate and the whole pass; this method supplies this process's own connection
        and config and says the one-line note it returns. Writes nothing but `big_move_record` and the
        pass's own marker; no order, no setting, nothing a learner reads.
        """
        if self.conn is None:
            return
        note = _maybe_run_big_moves(self.conn, self.config, now=now)
        if note:
            log.info("big moves: %s", note)

    def _record_history(self, result: CycleResult | None = None, *, mirror: bool = True,
                        resolve: bool = True) -> None:
        """Write the cycle to local disk, then copy what is new to Postgres.

        The mirror runs even on a cycle that fetched no chain. It used to be
        reached only through the snapshot write, so a session of cycles that
        produced refusals and no chain -- which is most of a quiet morning --
        mirrored nothing at all.

        ``mirror`` and ``resolve`` (both default ``True``: every caller but ``run_once`` is as it
        was) say whether this call also copies to Postgres and resolves the due shadow predictions.
        ``run_once`` passes ``False`` for both (N3a, 19 Nov 2026) and runs each as its own step at
        the END of the tail, behind a room check: they are the two slow, resumable parts of the
        history stage. Each timed part is a sub-step of ``history`` for the N2 line.

        ``result`` is the tick this history belongs to, optional and defaulted
        to ``None`` so the existing call sites (tests included) that write
        history for its own sake, with no cycle to attach, keep working
        unchanged. It is what the forward shadow loop needs and nothing here
        that predates it: the ranked, priced candidates and the risk verdict on
        each one live on ``result.priced_candidates``, not on the snapshot.
        """
        snap = self.engine.last_snapshot
        if snap is not None:
            # Eastern, never UTC. At 21:34 Eastern the UTC date is already
            # tomorrow, and a snapshot filed under tomorrow's session is a
            # snapshot no study of today will ever find.
            asof = market_date(snap.snapshot_ts)
            if self.conn is not None:
                with self._step("history.snapshot"):
                    record_snapshot(self.conn, snap, asof)
            # The contracts themselves, to Parquet. Deliberately outside the
            # `conn is None` guard above: the per-contract record has nothing
            # to do with sqlite and must not be switched off by the absence of
            # a database it does not use.
            with self._step("history.option_book"):
                self._record_option_book(snap, asof)
            # MARKET-DETAIL-LOG: the GEX-by-strike/flow-top/near-the-money-chain
            # detail `/api/market` computes from this SAME `snap` and serves over
            # HTTP, now also recorded durably (see that module's own docstring).
            # `prior` is the dashboard's own previous-cycle snapshot, read here
            # BEFORE `publish_cycle` (later in `run_once`) overwrites it -- the
            # identical pairing `/api/market`'s own interval-flow logic reads one
            # HTTP request later as `state.prior_snapshot`. No fetch: both
            # snapshots are already in hand, never a new network call.
            if self.market_detail_log is not None:
                prior = self.dashboard.snapshot if self.dashboard is not None else None
                with self._step("history.market_detail"):
                    self.market_detail_log.record(snap, prior, asof)
        # The forward shadow loop. Its own `conn is None` guard, because unlike
        # the option book it is a SQLite table, not a Parquet file -- the
        # local primary store, not the Postgres mirror -- so it needs the
        # connection whether or not `snap` is present this cycle: a prediction
        # already recorded on a prior cycle can still be due for resolution
        # today even when this cycle fetched no chain at all.
        with self._step("history.shadow_record"):
            self._record_shadow_loop(result, snap, resolve=False)
        if resolve:
            with self._step("history.shadow_resolve"):
                self._resolve_shadow_due()
        with self._step("history.signal_readings"):
            self._record_signal_readings(result, snap)
        with self._step("history.premarket_volume"):
            self._record_premarket_volume_flag(result)
        with self._step("history.news"):
            self._record_news(result)
        if self.conn is None or not mirror:
            return
        with self._step("history.mirror"):
            self._mirror_ledger()

    def _record_premarket(self, at: dt.datetime) -> None:
        """One cycle of the watch-only pre-market call. Record-only; ``run_once`` guards it.

        ``at`` is the cycle's start. The feed is told it first, so a quote fetched
        before this cycle began is not an input (B3). The recorder is then run at
        the time the inputs were READ (:func:`_premarket_clock`, D-4): the quote is
        fetched after ``at`` and ``fetched_at`` is the REQUEST START, so judged
        against either a print made while the request was in flight would read as
        stamped in the future. The clock is the request start plus the measured
        time the answer took.

        ``None`` recorder (switch off, or a ``read_only`` process) returns at once.
        The recorder itself never raises; whatever else does is caught by the
        caller and logged, and the cycle continues.
        """
        recorder = self.premarket
        if recorder is None or self.read_only:
            return
        feed = self._premarket_feed
        if feed is not None:
            feed.begin_cycle(at)
        quote = getattr(self.dashboard, "quote", None) if self.dashboard is not None else None
        clock = _premarket_clock(quote, at, self._quote_read_s)
        started = time.monotonic()
        actions = recorder.run(clock)
        if actions:
            _log_premarket(self.conn, recorder.symbol, actions, clock=clock, at=at,
                           feed=feed, run_ms=(time.monotonic() - started) * 1000.0,
                           read_s=self._quote_read_s)

    def _settle_postmortems(self, at: dt.datetime, *,
                            cycle_started: float | None = None) -> None:
        """Explain the round trips that have closed since it last looked.

        **The writer, and the cycle it runs on.** Every cycle, after
        ``_record_history``; the stored rows are what ``/api/trades`` serves.
        The split is computed by ``tbot.storage.postmortem`` from the recorded
        option book; this method only decides *whether to ask*.

        **It asks only when there is something to ask about**: on the first
        cycle after a start (the catch-up that explains the days it was not
        alive for), when ``MAX(fill_id)`` has changed, or when a trip it left
        waiting has reached its retry time. A quiet minute is one indexed read.
        At most two trips are written a cycle (the trading loop does not wait on
        this), so a backlog of forty is cleared over twenty cycles by asking
        again at once while the cap is the only thing that stopped the run.

        **It stays out of the way.** Skipped in a reporting process
        (``read_only`` holds no instance lock and must write nothing the
        service owns), when ``trade_postmortem_enabled`` is false, and when the
        cycle has already used its cadence. A skipped cycle leaves the gate
        where it was, so the next one asks.

        **Across a restart** only the flag, the last fill id and the retry time
        are lost; the rows and the key that finds an unsettled trip are in the
        ledger. **Replay** (``rebuild_portfolio``) never calls this.
        Never raises.
        """
        if self.read_only or self.conn is None:
            return
        config = getattr(self, "config", None) or {}
        if not bool(config.get("trade_postmortem_enabled", True)):
            return
        if cycle_started is not None:
            budget = float(config.get("cycle_seconds") or 0.0)
            if budget > 0 and time.monotonic() - cycle_started >= budget:
                log.warning("post-mortem skipped: the cycle has already used "
                            "its %.0f seconds", budget)
                return
        try:
            with write_lock():
                row = self.conn.execute("SELECT MAX(fill_id) FROM fill").fetchone()
            newest = row[0] if row is not None else None
        except Exception:
            log.exception("post-mortem gate: the ledger could not be read; "
                          "cycle unaffected")
            return
        due = (self._postmortem_retry_at is not None
               and at >= self._postmortem_retry_at)
        if self._postmortem_ran and newest == self._postmortem_fill_id and not due:
            return
        done = settle_postmortems(
            self.conn, parquet_dir=config.get("parquet_dir") or None, now=at,
            max_trips=POSTMORTEM_MAX_TRIPS_PER_CYCLE)
        self._postmortem_ran = True
        self._postmortem_fill_id = newest
        retry = done.retry_at
        if done.inserted >= POSTMORTEM_MAX_TRIPS_PER_CYCLE:
            retry = at                      # the cap stopped it, not the work
        elif retry is None and (done.errors or (
                done.reason and "already has a post-mortem" not in done.reason)):
            retry = at + dt.timedelta(seconds=POSTMORTEM_RETRY_S)
        self._postmortem_retry_at = retry
        if done.inserted or done.errors:
            log.info("%s", done.describe())

    def _apply_capital_events(self, at: dt.datetime) -> None:
        """Pick up capital events recorded since the last cycle. Never raises.

        ``python -m tbot.capital`` writes rows from another process, always
        between sessions; the running bot applies each one here, once, on its next
        cycle, with no restart. A restart replays the same rows
        (``rebuild_portfolio``), so the two cannot disagree: the book's applied
        record is keyed on ``event_key`` and a row already in it is a no-op, which
        is what stops a restart between the write and this call from adding a
        deposit twice.

        * **Strict read.** ``[]`` means "no events", an unreadable table is not an
          empty one, and a failed read applies nothing and says so ONCE. It also
          leaves ``capital_record_unknown`` as it was: a boot that could not read
          the table keeps refusing entries until a read succeeds here.
        * **The same judgement as the replay** (``storage.capital.judge`` and the
          reserve check in ``Portfolio``): a row recorded inside a session, or a
          release larger than the reserve, is refused and named once, never
          applied and never raised.
        * **Off means off.** With ``capital_events_enabled`` false it returns
          before reading anything.

        Skipped in a reporting process (``read_only`` writes nothing the service
        owns and holds no right to move its book).
        """
        if self.read_only or self.conn is None:
            return
        config = getattr(self, "config", None) or {}
        if not bool(config.get("capital_events_enabled", True)):
            return
        portfolio = getattr(self.engine, "portfolio", None)
        if portfolio is None or not hasattr(portfolio, "apply_capital_event"):
            return
        said = self._capital_logged
        try:
            events = load_capital_events(self.conn, strict=True)
        except Exception as exc:
            if "read" not in said:
                said.add("read")
                log.warning("capital events could not be read this cycle (%s); none "
                            "applied, and the next cycle tries again",
                            f"{type(exc).__name__}: {exc}")
            return
        said.discard("read")
        # Copy-on-write: the dashboard thread reads `capital_refusals`, and a dict
        # mutated under a reader's iteration raises in the reader. The loop builds
        # a new mapping and publishes it with one rebind at the end.
        refusals = dict(portfolio.capital_refusals)
        try:
            judged = judge(events)
            for ev, why in judged.refused:
                refusals[ev.event_key] = why
                if ("invalid", ev.event_key) not in said:
                    said.add(("invalid", ev.event_key))
                    log.error("capital event %s is not applied: %s", ev.event_key, why)
            for ev in judged.usable:
                if portfolio.has_capital_event(ev.event_key):
                    continue
                try:
                    if not portfolio.apply_capital_event(applied_of(ev)):
                        continue
                except CapitalEventRefused as exc:
                    refusals[ev.event_key] = str(exc)
                    if ("refused", ev.event_key) not in said:
                        said.add(("refused", ev.event_key))
                        log.error("capital event %s is not applied: %s",
                                  ev.event_key, exc)
                    continue
                refusals.pop(ev.event_key, None)
                sign = {"deposit": "+", "withdrawal": "-", "reserve_release": "~"}[ev.kind]
                log.warning(
                    "capital: %s %s%s applied (key %s); float %s, trading base %s, "
                    "per-trade cap %s",
                    ev.kind, sign, format_cents(ev.amount_cents), ev.event_key,
                    f"${portfolio.float_amount:,.2f}",
                    f"${portfolio.float_equity(None):,.2f}",
                    f"${affordable_cap(config, portfolio, None):,.2f}")
        except Exception:
            log.exception("capital pickup failed; the cycle continues on the book "
                          "it has and the next cycle tries again")
            return
        if refusals != portfolio.capital_refusals:
            portfolio.capital_refusals = refusals
        # A read succeeded and every usable row has been judged (applied, or named
        # as refused): whatever a failed boot read left unknown is known now.
        if config.get("capital_record_unknown"):
            config.pop("capital_record_unknown", None)
            log.warning("the capital record is readable again and has been applied; "
                        "entries are sized on it from this cycle")

    # ---------------------------------------------------------- manual close
    def _apply_manual_close_requests(self, at: dt.datetime, *, quiet: bool = False,
                                     lock_wait_s: float | None = None) -> None:
        """Pick up pending manual-close requests, BEFORE the tick. Never raises.

        ``quiet=True`` (N16: the engine's T0 re-read and the Sell lane's two pickups) logs the
        "handed to the exit stage" line only when the set CHANGED, so a lot waiting for its sale is
        not announced every second.

        ``lock_wait_s`` (F-L1b, 20 Nov 2026): when a number, the read waits at most that long for the
        shared write lock and on a miss changes nothing (the engine keeps the set it holds; a later
        read tries again). ``None`` -- the default, and the only value with the fast lane off -- is
        the unbounded wait this function always had. The cycle's own pre-tick pickup and the engine's
        T0 re-read pass the bound while the lane is wired: a page panel holding the lock must not
        hold the cycle.

        OPERATOR-MANUAL-CLOSE. ``python -m tbot.ops.manual_close`` writes a row from another
        process; the running bot picks it up here, once, on its next cycle -- the same shape
        :meth:`_apply_capital_events` already uses for ``python -m tbot.capital``. ``Engine``
        holds no DB connection of its own (``self.conn`` lives here), so this is the ONE place
        that turns a settings-table-adjacent row into something the exit stage can act on:
        ``Engine.manual_close_requested`` is set WHOLE, never mutated in place, so a cycle that
        reads it mid-iteration never sees a half-built set.

        **Off means off.** With ``manual_close_enabled`` false (the prod pin,
        ``MANUAL_CLOSE_PINNED``, or an operator's own row) this returns before reading
        anything, and the engine's set is left exactly as it was -- which is empty unless a
        previous cycle, while the switch was on, left it non-empty; see the loosening note
        below.

        Skipped in a reporting process (``read_only`` holds no instance lock and must not act
        as though it owns the book) and when there is no ledger connection at all.
        """
        if self.read_only or self.conn is None:
            return
        config = getattr(self, "config", None) or {}
        if not bool(config.get("manual_close_enabled", True)):
            # The loosening direction: a switch turned off while a request is mid-flight leaves
            # whatever the engine already holds. That is the SAME "off stops future writes, not
            # a time machine for ones already made" property every other override in this file
            # carries, and the request itself stays `pending` on disk either way -- turning the
            # switch back on picks it up again rather than losing it silently.
            return
        bound = (_bounded_write_lock(lock_wait_s) if lock_wait_s is not None
                 else contextlib.nullcontext(True))
        with bound as got:
            if not got:
                log.info("manual close: the ledger lock was busy for %.1f s; the request table "
                         "was not read this time and the engine keeps the requests it holds",
                         float(lock_wait_s))
                return
            try:
                pending = manual_close_pending_by_symbol(self.conn, strict=True)
            except Exception as exc:
                log.warning("manual-close requests could not be read this cycle (%s); none "
                            "applied, and the next cycle tries again",
                            f"{type(exc).__name__}: {exc}")
                return
            pending = self._expire_stale_manual_close_requests(at, pending)
            previous = getattr(self.engine, "manual_close_requested", None)
            self.engine.manual_close_requested = frozenset(pending)
            if pending and not (quiet and previous == frozenset(pending)):
                log.warning("manual close: %d pending request(s) handed to the exit stage this "
                            "cycle: %s", len(pending), ", ".join(sorted(pending)))

    def _expire_stale_manual_close_requests(self, at: dt.datetime, pending: dict) -> dict:
        """Expire the pending requests that cannot be for a lot held now; return the rest. Never raises.

        N16 slice 2a (20 Nov 2026). A request is resolved ``applied`` when its lot leaves the book in a
        cycle's own diff or in a lane pass. When that resolution is lost (a restart between the close
        and the resolve, a write that failed) the row stays ``pending`` for a lot that is gone, and the
        day the same contract is bought again the pickup hands the engine the symbol and the NEW lot is
        sold, within about a second on the fast lane, for a request about an older lot (the instant-sell
        brief, section 3.6). Two rules, each ending in ``expired`` (no price, no fill: unknown is not
        zero):

        1. the contract is not held, and the request is older than :data:`MANUAL_CLOSE_STALE_AFTER_S`;
        2. the contract is held, but the lot was opened more than :data:`MANUAL_CLOSE_REBUY_MARGIN_S`
           after the request was written (a lot's ``opened_at`` is reset when a flat contract is bought
           again), so the request is about an earlier lot.

        A request that cannot be dated, a lot with no aware ``opened_at`` and a symbol the Sell lane has
        closed and not yet resolved (:attr:`_lane_unresolved`: the cycle's top resolves it, with its
        price) are left as they are. A fault in one row leaves that row pending, as before this
        function existed, and says so.
        """
        out = dict(pending)
        try:
            held = {p.occ_symbol: p for p in self.engine.portfolio.open_positions}
            carried = set(getattr(self, "_lane_unresolved", None) or ())
            for occ in sorted(pending):
                request = pending[occ]
                if occ in carried or request.id is None:
                    continue
                instant = request.instant
                if instant is None:
                    continue
                lot = held.get(occ)
                if lot is None:
                    age = (at - instant).total_seconds()
                    if age < MANUAL_CLOSE_STALE_AFTER_S:
                        continue
                    why = (f"its lot is no longer held ({age:.0f} s after the request) and no "
                           f"resolution was recorded")
                else:
                    opened = getattr(lot, "opened_at", None)
                    if not isinstance(opened, dt.datetime) or opened.tzinfo is None:
                        continue
                    later = (opened - instant).total_seconds()
                    if later <= MANUAL_CLOSE_REBUY_MARGIN_S:
                        continue
                    why = (f"the lot now held was opened {later:.0f} s AFTER the request was "
                           f"written, so it is not the lot the request was about")
                try:
                    with write_lock():
                        done = mark_manual_close_expired(self.conn, request_id=request.id,
                                                         expired_at=at)
                except Exception:
                    self._stale_expiry_failed(occ)
                    continue
                if done:
                    del out[occ]
                    log.warning("manual close: the request for %s (requested %s) expired: %s. No "
                                "resolution was recorded for it, so no price or fill is attached to the "
                                "request; if its lot was sold, that sale is in the ledger's fills.",
                                occ, request.requested_at, why)
        except Exception:
            log.exception("manual close: the stale-request check failed; the pickup goes on as "
                          "before")
            return dict(pending)
        return out

    def _stale_expiry_failed(self, occ: str) -> None:
        """One failed expiry, logged with its traceback at most once per :data:`LANE_WARN_EVERY_S` (the
        lane polls once a second while a request for a held lot is a candidate and every poll runs the
        cleanup: a write that kept failing wrote an ERROR and a traceback each time, the 56,669-warnings
        pattern). The other failures in that minute go to DEBUG. Called from an ``except``. Never raises."""
        try:
            try:
                mono = self._gap_clock()[1]
            except Exception:
                mono = None
            last = getattr(self, "_stale_warned_mono", None)
            if mono is not None and last is not None and 0.0 <= mono - last < LANE_WARN_EVERY_S:
                log.debug("manual close: the stale request for %s could not be expired (repeated)", occ,
                          exc_info=True)
                return
            self._stale_warned_mono = mono
            log.exception("manual close: the stale request for %s could not be expired; it stays "
                          "pending", occ)
        except Exception:
            pass

    @staticmethod
    def _applied_instant(at: dt.datetime, request) -> dt.datetime:
        """The ``applied_at`` of a Sell request (PAPER-3, 21 Nov 2026): the instant the resolution RAN
        (the wall clock), never earlier than the cycle's start ``at`` and never earlier than the
        request. It was ``at``, so a click that landed after the cycle began read as applied before it
        was requested (id 5 on 19 Nov: requested 19:41:11.367, applied 19:41:10.900). Not the sale's
        instant: the fill's own time is in the ``fill`` row. Never raises: a clock that cannot be read
        leaves the cycle's start."""
        instants = [at]
        with contextlib.suppress(Exception):
            instants.append(dt.datetime.fromtimestamp(_tail_wall(), dt.UTC))
        requested = getattr(request, "instant", None)
        if isinstance(requested, dt.datetime) and requested.tzinfo is not None:
            instants.append(requested)
        return max(instants)

    def _resolve_manual_close_requests(self, at: dt.datetime, closed_now: set[str]) -> None:
        """Mark a pending request ``applied`` once its contract has actually left the book.

        Called AFTER ``engine.tick``, with ``closed_now`` the set of OCC symbols that were
        held going into this cycle and are not held coming out of it -- whatever rung actually
        closed them, manual or not. A symbol with no pending row is a no-op here (every OTHER
        exit reason closes positions constantly and must not touch this table).

        The real closing price is READ from the ledger's own fill record
        (:func:`tbot.storage.manual_close.find_closing_fill`), never recomputed or modelled.
        ``None`` for either column when no matching fill is found yet -- the broker may not
        have confirmed the fill this cycle -- and the request stays ``pending`` (unknown is not
        zero; it is resolved again on a later cycle, not guessed now).
        """
        if self.read_only or self.conn is None or not closed_now:
            return
        try:
            pending = manual_close_pending_by_symbol(self.conn, strict=True)
        except Exception:
            log.warning("manual-close requests could not be read while resolving closed "
                        "positions this cycle", exc_info=True)
            return
        for occ in sorted(closed_now & set(pending)):
            request = pending[occ]
            since = request.instant or at
            found = find_manual_close_fill(self.conn, occ_symbol=occ, since=since)
            price, fill_id = found if found is not None else (None, None)
            try:
                applied = mark_manual_close_applied(
                    self.conn, request_id=request.id,
                    applied_at=self._applied_instant(at, request),
                    applied_price=price, fill_id=fill_id)
            except Exception:
                log.exception("could not resolve manual-close request for %s; it stays "
                              "pending and is tried again next cycle", occ)
                continue
            if applied:
                log.warning(
                    "manual close: %s resolved (requested %s, applied %s)", occ,
                    request.requested_at,
                    f"at {price:.2f}" if price is not None else
                    "with no matching fill found -- the price is unknown, not zero")

    # -------------------------------------------------------- post-exit trace
    def _record_post_exit_trace(self, at: dt.datetime, closed_now: set[str], *,
                                sample: bool = True) -> None:
        """Keep sampling a closed position's book for a BOUNDED window after it left it.

        ``sample=False`` (N16: the Sell lane's close) only SEEDS the window for ``closed_now`` and
        takes no sample: the lane runs between cycles, when ``Engine.last_snapshot`` is the last
        cycle's old book, and the next cycle's own call samples it. Without the seed a lane close
        starts no trace at all (the next cycle's ``closed_now`` is empty).

        OPERATOR-MANUAL-CLOSE part B. Applies to every closed position, not only a manual
        close: the question "was selling there a good call, in hindsight" is the same one
        whatever rung actually fired. Reads the SAME chain snapshot this cycle already
        fetched (``Engine.last_snapshot``) -- no new request, no new source -- at the same
        ~60-second cadence the live book already runs on.

        **The window is two hours, or until the session the position closed in ends,
        whichever is sooner.** Stated plainly rather than measured: no evidence sets this
        bound, it is a judgment call, picked to be long enough to see whether a sale looked
        good in hindsight without tracking a closed contract indefinitely. ``closed_now``
        (OCC symbols held going into this cycle and not held coming out of it, from the SAME
        diff :meth:`_resolve_manual_close_requests` uses) seeds a new window; every symbol
        already being tracked is sampled again here until its own cutoff passes.

        Never raises into the cycle: a failure sampling one symbol is logged and the rest of
        the loop continues, matching "a cycle never raises" and "a failing stage is recorded".
        """
        if self.read_only or self.conn is None:
            return
        for occ in closed_now:
            reason, _detail = self.engine.last_exit_look.get(occ, (None, None))
            found = find_manual_close_fill(self.conn, occ_symbol=occ, since=at)
            exit_price = found[0] if found is not None else None
            session = session_for(market_date(at))
            cutoff = at + POST_EXIT_TRACE_WINDOW
            if session is not None and session.close < cutoff:
                cutoff = session.close
            self._post_exit_tracked[occ] = {
                "closed_at": at, "exit_price": exit_price, "exit_reason": reason,
                "cutoff": cutoff,
            }
        if not sample or not self._post_exit_tracked:
            return
        snapshot = self.engine.last_snapshot
        by_symbol = ({q.occ_symbol: q for q in snapshot.quotes}
                    if snapshot is not None else {})
        done = []
        for occ, state in self._post_exit_tracked.items():
            if at >= state["cutoff"]:
                done.append(occ)
                continue
            quote = by_symbol.get(occ)
            bid = getattr(quote, "bid", None) if quote is not None else None
            ask = getattr(quote, "ask", None) if quote is not None else None
            mark = quote.mid if quote is not None else None
            minutes = (at - state["closed_at"]).total_seconds() / 60.0
            try:
                insert_post_exit_sample(
                    self.conn, occ_symbol=occ, sampled_at=at, closed_at=state["closed_at"],
                    minutes_since_exit=minutes, bid=bid, ask=ask, mark=mark,
                    exit_price=state["exit_price"], exit_reason=state["exit_reason"])
            except Exception:
                log.exception("post-exit trace sample failed for %s; the window continues "
                              "next cycle", occ)
        for occ in done:
            self._post_exit_tracked.pop(occ, None)

    def _record_observability(self, now: dt.datetime) -> None:
        """Write the two tables that had a schema and no writer.

        Measured on the operator's live ledger, read-only at 2026-09-21T02:35Z:
        `market_session` 0 rows, `source_health` 22, against 6,159 rows of
        `chain_summary`, which has a writer. (This said `source_health` 0 on
        2026-09-19; it has a writer now and 22 rows, and the point stands for
        `market_session` alone.) Both had been declared since the first commit. This is
        the "built, tested and never called" rule applied to storage, and the
        call path is the point of it -- a writer reached from nowhere is the
        same defect as the empty table it was meant to fill.

        **Both are DISPLAY-ONLY.** Nothing written here is read by the engine,
        the risk rules, the proposer or the exits, and
        `test_nothing_in_the_trading_path_reads_the_observability_tables` fails
        the build if that ever changes. They are written after the cycle has
        decided, for the same reason learning and the lab are: a failure to
        record must not be able to stop a trade, and a failure to trade must
        not stop the record.

        Never raises. Each half is guarded on its own, so a calendar that
        cannot be read does not also cost the health transitions.
        """
        if self.conn is None:
            return
        # What the EXCHANGE did today -- never what this bot did. The date is
        # Eastern: at 21:34 Eastern the UTC date is already tomorrow, and a
        # session filed under tomorrow is a session no study of today finds.
        try:
            day = market_date(now)
            if day != self._last_session_date and record_exchange_session(
                    self.conn, day):
                self._last_session_date = day
        except Exception:
            log.exception("exchange session not recorded; cycle unaffected")
        # Every change in a source's health, so an outage is still reviewable
        # after it has recovered. Writes nothing on a cycle where nothing
        # changed, which is almost all of them.
        try:
            record_source_health(self.conn, self.registry, now)
        except Exception:
            log.exception("source health not recorded; cycle unaffected")
        # Why the ladder stands where it does, whenever that changes (IS-2).
        try:
            self._record_capability(now)
        except Exception:
            log.exception("capability level not recorded; cycle unaffected")
        # What the account was worth, this cycle. `account_snapshot` is the
        # third table with a schema, a writer, a Postgres mirror, a passing
        # test and **zero callers**: 0 rows on the live ledger beside 6,159
        # rows of chain_summary, measured 2026-09-21T02:32Z. So the equity curve, the
        # realised total and the day's friction existed only inside a process
        # that has been replaced many times -- the fills can be replayed, but
        # what the account was worth at 10:31 on a given morning cannot be.
        try:
            self._record_account(now)
        except Exception:
            log.exception("account snapshot not recorded; cycle unaffected")

    def _start_wake_watcher(self, max_cycles: int | None) -> None:
        """Start the host-wake poll for an indefinite run. Never raises.

        Not for a finite run (``--once``, ``--cycles N``, a test): those callers asked
        for a count and read what came back. One thread for the life of the process;
        a supervisor restart of the loop finds it alive and does nothing. It ends by
        itself when the process is told to stop.
        """
        if max_cycles is not None or self.cadence is None:
            return
        try:
            watcher = self._wake_watcher
            if watcher is None:
                clock = getattr(self.engine, "host_clock", None) or real_host_clock
                watcher = WakeWatcher(
                    clock, threshold_s=gap_threshold_s(self.config),
                    on_wake=self._on_host_wake, should_stop=lambda: self._stop)
                self._wake_watcher = watcher
            watcher.start()
        except Exception:
            log.exception("the host wake poll could not be started; a wake is noticed "
                          "by the cycle that follows it instead")

    def _on_host_wake(self, seen: WakeSeen) -> None:
        """The host came back from sleep (called on the poll thread). Never raises.

        Tells the monitor (the next gap's evidence, a fresh lid and power read) and, when
        the loop is idling between cycles, cuts the rest of that wait so the first cycle
        starts at once: the loop's wait runs on the monotonic clock, which did not advance
        while the host slept, so without this a 45-second dark wake is spent finishing a
        wait and the cycle gets the seconds that are left. A cycle already running is left
        alone (the in-cycle guard handles it). It places nothing and decides nothing.
        """
        try:
            monitor = self.cadence
            if monitor is not None:
                monitor.note_wake(seen)
            idle = not self._cycle_running and not (self._stop or self._restart_loop)
            log.warning(
                "host_wake: the host slept; its wall clock ran %s ahead of its monotonic "
                "clock (seen at %s ET). %s", span_text(seen.hidden_s),
                seen.at.astimezone(ET).strftime("%H:%M:%S"),
                "The idle wait is cut short so the first cycle starts now; it reconciles "
                "with the venue before it decides, and the capability ladder reads the "
                "gap." if idle else "A cycle is running; it is left alone.")
            if idle:
                self._woke_early = True
                self._wake.set()
        except Exception:
            log.exception("the host wake could not be handled")

    def _observe_cadence(self) -> None:
        """Record that a cycle is beginning, and write down any gap it closes.

        The host-cadence guard's writer (``tbot.ops.cadence``). Reads the same
        ``(wall, monotonic)`` pair the engine's own sleep guard reads, so one fake
        clock steers both in a test. For the cycle that ends a gap it (1) updates
        the ``host_cadence`` health row the ladder judges, (2) writes the gap as a
        degraded window -- the learning exclusion CLAUDE.md 5 already requires --
        and (3) says ``session_gap`` once at WARNING: the sentence names the minutes
        in which no exit was evaluated and every open position.

        **Visibility and recording only.** It places nothing, sizes nothing and
        reads no price; the one thing it feeds the trading path is the status of a
        registry row. Never raises: a failing guard is logged and the cycle goes on.
        """
        monitor = self.cadence
        if monitor is None:
            return
        try:
            clock = getattr(self.engine, "host_clock", None) or real_host_clock
            wall, _ = clock()
            gap = monitor.observe(wall)
            row = self.registry.sources.get(HOST_CADENCE_SOURCE_NAME)
            if isinstance(row, CadenceSource):
                row.update(monitor.ladder_state(), monitor.last_cycle() or wall,
                           gap.message() if gap is not None else "")
            persist = self.conn is not None and not self.read_only
            if persist:
                note_cycle_instant(self.conn, wall)
            if gap is not None:
                self._report_session_gap(monitor, gap, persist=persist)
        except Exception:
            log.exception("the cadence guard failed; the cycle goes on without it")

    def _report_session_gap(self, monitor: CadenceMonitor, gap, *, persist: bool) -> None:
        """The record and the WARNING for one closed gap. Never raises."""
        try:
            portfolio = getattr(self.engine, "portfolio", None)
            held = sorted(str(p.occ_symbol)
                          for p in (getattr(portfolio, "open_positions", None) or ())
                          if getattr(p, "quantity", 0))
            power = monitor.power.read()
            if persist:
                record_host_gap(self.conn, gap, {
                    "thresholds": monitor.th.as_json(),
                    "power": power.as_json(),
                    "open_positions": held,
                    "state": gap.state,
                    "entries_blocked": gap.entries_blocked,
                    "host_slept_s": gap.slept_s,
                    "wall_s": round(gap.wall_s, 1),
                    "in_session_s": round(gap.in_session_s, 1),
                    "after_restart": gap.after_restart,
                })
            at_stake = (f"open position(s) left unwatched: {', '.join(held)}" if held
                        else "no position was open")
            source = ("the previous process's last cycle" if gap.after_restart
                      else "the previous cycle")
            log.warning(
                "session_gap: %s. Exits were not evaluated for %s; %s. Measured from "
                "%s; power: %s%s. This cycle is judged %s, so the capability ladder "
                "reads the host_cadence source %s and no new entry is proposed until "
                "it recovers; exits run first.",
                gap.message(), span_text(gap.in_session_s), at_stake, source,
                power.state, "" if power.charge_pct is None else f" {power.charge_pct}%",
                gap.state.upper(), "dead" if gap.entries_blocked else "degraded")
        except Exception:
            log.exception("the session gap could not be reported")

    def _record_capability(self, now: dt.datetime) -> None:
        """One ``capability_event`` row per change of the ladder's reading.

        **Writer** (this) <- ``_record_observability`` <- ``run_once``, after
        ``engine.tick`` has evaluated the ladder on this same cycle. **Reader**
        ``tbot --status``, and an INFO ``capability:`` line on each change.
        **Restart:** the key below resets, so the first call after a boot writes
        a ``process start;`` row; stored rows survive. The ladder is
        system-wide and there is one venue, so no venue column.

        Written only when ``(held level, target, live reason)`` differs from
        what this process last wrote, and always on its first call. The reason
        is ``CapabilityLadder.describe()``: the live one, not ``history[-1]``,
        which names a cause that no longer holds on most non-L4 cycles.

        Display-only. It reads the ladder and moves nothing. Skipped in a
        reporting process (``read_only``), without a store, and with
        ``capability_events_enabled`` false (one comparison, no read). A write
        that fails leaves the key unset so the next cycle tries again. Never
        raises.
        """
        if self.conn is None or self.read_only:
            return
        config = getattr(self, "config", None) or {}
        if not bool(config.get("capability_events_enabled", False)):
            return
        try:
            ladder = self.engine.ladder
            key = (str(ladder.level), str(ladder.last_target),
                   ladder.last_reason)
            previous = getattr(self, "_capability_key", None)
            if key == previous:
                return
            reason = ladder.describe()
            if previous is None:
                reason = f"process start; {reason}"
            if record_capability_event(self.conn, now, key[0], reason):
                self._capability_key = key
                log.info("capability: %s %s", key[0], reason)
        except Exception as exc:                      # display only
            log.warning("capability level not derivable: %s: %s",
                        type(exc).__name__, exc)

    def _record_account(self, now: dt.datetime) -> bool:
        """One durable reading of the account, per cycle, or none at all.

        **Where.** Here, beside the other display-only writers, after `tick`
        has returned. Nothing reads this table in the decision path, and
        `test_nothing_in_the_trading_path_reads_the_observability_tables`
        keeps it that way.

        **Cadence and the key.** Once per cycle, keyed on the *cycle bucket*
        rather than on `now()`. `now()` is not a deterministic natural key: a
        retried cycle or a restart part way through one produces a new
        microsecond and therefore a second row for a single observation. The
        bucket is what `chain_snapshot_key` already uses for the same reason,
        and `record_account_snapshot` upserts on `as_of`, so a replay rewrites
        its row rather than appending. At the declared 60-second cadence that
        is ~390 rows a session, the same order as `chain_summary`.

        **The marks are asked for only when something is open.** With no open
        position, equity is cash and the unrealised total is a measured zero,
        so there is nothing to price and `engine.marks()` -- which re-derives
        the held book and logs about contracts it cannot price -- is not
        called at all. That is the live case today: the ledger holds 26 fills
        and no open position.

        **A position nobody can price means NO ROW, not a guessed one.**
        `Book.equity` prices an unmarked position at what was paid for it,
        which is a stand-in, and `unrealised` is `None` for it. The column is
        `NOT NULL`, so the only two honest options are a complete row or no
        row, and inventing the missing leg is the one thing forbidden --
        "missing data must never become invented data". A gap in the curve
        where the bot could not price its own book is the truthful record of
        exactly that, and `unpriceable` is what the capability ladder freezes
        on anyway.

        Returns whether a row was written, so the caller and the tests can
        tell "wrote" from "refused to invent" without reading the log.
        """
        if self.conn is None:
            return False
        book = self.engine.portfolio.book
        # An in-memory re-derivation, not a fetch -- but it warns about held
        # contracts it cannot price, and repeating that once a cycle for a
        # book with nothing in it is noise for no reading.
        marks = self.engine.marks() if book.open_positions else {}
        unpriceable = book.unpriceable(marks)
        if unpriceable:
            log.warning("account snapshot skipped: no mark for %s, so equity "
                        "and the unrealised total would both be stand-ins "
                        "rather than measurements", ", ".join(unpriceable))
            return False
        unrealised = sum(
            p.unrealised(marks.get(p.occ_symbol)) or 0.0
            for p in book.open_positions)
        return record_account_snapshot(
            self.conn,
            # Eastern is the market's day, and `friction_spent` is keyed by it.
            as_of=cycle_bucket(now),
            cash=book.cash,
            equity=book.equity(marks),
            # What the risk rules may actually size against: `float_equity`,
            # the same number `affordable_cap` and R2 read. NOT a broker's
            # margin figure, which this account does not have. `equity` is
            # stored beside it, so the swept reserve is `equity - buying_power`
            # and nothing is lost by naming the number the desk uses.
            buying_power=book.float_equity(marks),
            # Money kept, not money made: commission is subtracted and the
            # spread is NOT, because the spread is already inside the fill
            # prices `realised_pnl` is built from. Subtracting `friction` here
            # too is the double-count that made every daily-loss figure
            # roughly double the real one.
            realized_pnl=book.realised_pnl - book.fees_paid,
            unrealized_pnl=unrealised,
            friction_spent_today=book.friction_spent(market_date(now)),
        )

    def _record_signal_readings(self, result: CycleResult | None,
                                snap) -> None:
        """Write down every directional claim, and grade the ones now due.

        The arithmetic this exists for: the bot makes about three round trips a
        day and needs thirty independent observations before a path may adapt,
        so nothing has ever adapted. It also throws away roughly 3,900 readings
        a day. On a five-minute horizon those readings are independent five
        minutes apart, which turns one session into hundreds of gradeable facts
        for the price of writing them down.

        Never raises, never trades, and never on the critical path: it runs
        beside the option-book recorder, after `engine.tick` has returned.
        """
        config = getattr(self, "config", None) or {}
        if self.conn is None or not bool(
                config.get("signal_grading_enabled", True)):
            return
        horizon = float(config.get("signal_grading_horizon_min", 5.0))
        now = dt.datetime.now(dt.UTC)
        spot = getattr(snap, "spot", None) if snap is not None else None
        source = getattr(snap, "source", None) if snap is not None else None

        # A sudden mid-session move, which `opening_drive` cannot see at all: it
        # only ever measures from the session OPEN, so a 3% spike at 14:00 on a
        # flat day produces no signal. Appended here rather than in the proposer
        # because the proposer is handed a `DashboardState`, which carries no
        # engine and therefore no spot trail -- the first draft read
        # `state.engine.spot_trail` there and would have been silently inert,
        # which is the defect this repository has shipped five times in a day.
        #
        # It is a READING, graded like every other tag, and it does NOT trade:
        # buying the direction of a fast move measured 42.5-47.2% against the
        # ~53% an option needs, and fading it failed out of sample.
        try:
            if result is not None:
                sk = read_shock(self.engine.spot_trail, result.at)
                if sk is not None:
                    result.signal_readings.append(
                        (sk.tag, sk.direction, abs(sk.move), False))
                    log.info("shock: %s", sk.describe())
                if self.dashboard is not None:
                    # Published every cycle, including the None that clears a
                    # stale banner. A shock chip left showing after the move is
                    # over is worse than no chip.
                    self.dashboard.shock = sk
        except Exception:
            log.exception("shock read failed; cycle unaffected")

        try:
            if result is not None and result.signal_readings and spot:
                md = market_date(result.at)
                # The level the cycle ran at (CAPABILITY-LEVEL-SRC, F3, 25 Nov 2026): the column
                # existed since schema v9 and no caller filled it, so every row read NULL. Record
                # only; nothing reads it, and an unreadable level is NULL, never a guess.
                level = _level_label(getattr(result, "level", None))
                for tag, direction, confidence, cleared in result.signal_readings:
                    signal_reading.record_reading(
                        self.conn, cycle_at=result.at, market_date=md, tag=tag,
                        direction=direction, confidence=confidence,
                        spot_at=float(spot), spot_source=source,
                        horizon_min=horizon, acted_on=bool(cleared),
                        capability_level=level)
        except Exception:
            log.exception("signal grading: recording failed; cycle unaffected")

        # SIGNAL-DESK-MAXIMAL-CAPTURE, 13 Nov 2026: the raw decision-time reading behind
        # each of the directional claims just written above, one row per
        # `(cycle_at, signal_name)`. A standalone write -- not threaded through
        # `signal_reading.record_reading`'s own arm/resolution machinery, which grades a
        # directional claim against the underlying -- because most of these readings never
        # reach a contract at all; see `tbot.storage.signal_desk_features`'s own module
        # docstring. Never raises, never trades.
        try:
            if result is not None and result.signal_desk_features:
                # `self.conn` is non-None here -- this method already returned above when
                # it is not.
                signal_desk_features.record_signal_desk_decision_features(
                    self.conn, cycle_at=result.at, market_date=market_date(result.at),
                    rows=result.signal_desk_features)
        except Exception:
            log.exception("signal desk decision features: recording failed; cycle unaffected")

        try:
            # Resolved against the CURRENT spot, which is the whole reason the
            # horizon is short: a claim made five minutes ago is settled by the
            # price now, with no option book and no fill to reconstruct.
            # Close out anything the clock has left behind BEFORE grading.
            # A reading pending through an outage used to be settled against
            # whatever the price was when the bot came back -- on a restart the
            # next afternoon, a five-minute claim graded by a twenty-four-hour
            # move, written into the record the learned rates are built from.
            # `expire_stale_readings` scores those with no verdict so they are
            # neither re-checked forever nor counted as losses.
            expired = signal_reading.expire_stale_readings(self.conn, now)
            if expired:
                log.warning("signal grading: %d reading(s) outlived their "
                            "grading window and were closed out unscored; the "
                            "bot was not running when they came due", expired)
            due = signal_reading.due_readings(self.conn, now)
            graded = 0
            # When THIS process received the price it is about to grade with.
            # `engine.last_snapshot` advances only on a successful fetch, so
            # while fetches fail it keeps handing over the last good book: a
            # reading made at T, a good fetch at T+2 and failures after were
            # graded at T+5 on the T+2 price -- a five-minute claim settled
            # before its five minutes were up. "Reflections resolve only after
            # the full outcome window." `ingest_ts` rather than `snapshot_ts`:
            # Cboe's stamp is fifteen minutes behind by licence on every book,
            # fresh or not, so it would hold every Cboe grade past the window
            # `expire_stale_readings` closes. Unknown is not late enough.
            seen_at = getattr(snap, "ingest_ts", None) if snap is not None else None
            for row in due:
                ends = row.resolve_after
                if ends.tzinfo is None:
                    ends = ends.replace(tzinfo=dt.UTC)   # stored in UTC
                if seen_at is None or seen_at < ends:
                    continue
                if signal_reading.resolve_reading(
                        self.conn, row, spot_now=spot, source=source):
                    graded += 1
            if graded:
                log.debug("signal grading: resolved %d reading(s)", graded)
        except Exception:
            log.exception("signal grading: resolution failed; cycle unaffected")

    def _record_premarket_volume_flag(self, result: CycleResult | None) -> None:
        """BACKLOG.md 5c.2: pre-market volume versus "normal", as a daily flag.

        The one precursor `docs/PRD-shock-detector.md` section 3 found that
        survived an out-of-sample split: pre-market volume >= 8x normal lifts
        shock-day probability from 9.8% to 42.8%. It predicts THAT a shock
        happens, never WHICH WAY -- unlike `read_shock`'s `shock_up`/`shock_down`
        readings above, this carries no direction and so cannot be graded
        against a future spot move through `signal_reading`. It is written into
        its own table, `premarket_volume_flag`, beside that record rather than
        inside it; see `tbot.storage.premarket_volume_flag`'s module docstring.

        Written at most once per Eastern market date, and only strictly before
        the session opens -- a number claiming to be "pre-market" must not be
        recorded from a cycle that ran after the bell. `self.premarket_volume_
        provider` is the only live source of today's number, and it is `None`
        on every boot as of 2026-10-28: no live pre-market volume feed exists
        anywhere in this codebase (see the field's own docstring). With no
        provider there is nothing to record, which is correct -- unknown is not
        zero, and a table of invented volumes would be worse than an empty one.

        Never raises, never trades, and runs beside `_record_signal_readings`
        after `engine.tick` has returned.
        """
        if self.conn is None or result is None:
            return
        provider = self.premarket_volume_provider
        if provider is None:
            return
        try:
            at = result.at
            if at.tzinfo is None:
                log.error("premarket volume flag: refusing a naive cycle clock %r", at)
                return
            day = market_date(at)
            session = session_for(day)
            if session is None or at >= session.open:
                return      # a "pre-market" number recorded after the open is not one
            symbol = str(self.config.get("symbol", "TSLA")).upper()
            if premarket_volume_flag_store.get_row(self.conn, day, symbol) is not None:
                return       # one row a day, written once: idempotent on (market_date, symbol)
            volume: float | None = None
            why: str | None = None
            try:
                volume = provider(at)
            except Exception as exc:
                why = f"provider error: {type(exc).__name__}"
            if volume is None and why is None:
                why = "provider returned no volume"
            window = DEFAULT_PREMARKET_VOLUME_BASELINE_WINDOW
            prior = premarket_volume_flag_store.history(
                self.conn, symbol, before=day, limit=window)
            baseline = premarket_volume_baseline(prior, window=window)
            if baseline is None and why is None:
                why = "insufficient baseline history"
            threshold = DEFAULT_PREMARKET_VOLUME_RATIO_THRESHOLD
            reading = read_premarket_volume_flag(volume, baseline, threshold=threshold)
            premarket_volume_flag_store.write_flag(
                self.conn, market_date=day, symbol=symbol,
                premarket_volume=volume, baseline_volume=baseline,
                baseline_window=window,
                ratio=None if reading is None else reading.ratio,
                threshold=threshold,
                flagged=None if reading is None else reading.flagged,
                why=why, source=getattr(provider, "source_name", None),
                computed_at=at)
            if reading is not None:
                log.info("premarket volume flag: %s", reading.describe())
        except Exception:
            log.exception("premarket volume flag: recording failed; cycle unaffected")

    def _record_news(self, result: CycleResult | None) -> None:
        """Write down the news this cycle read, before the tick throws it away.

        The defect: ``news_item``, ``news_cluster`` and ``news_cluster_member``
        have been in the schema since the first version, with a deterministic
        natural key and 0 rows, and no writer existed anywhere in ``src/``. The
        loop reads ~486 items and builds ~299 clusters every 60 seconds and
        discards all of it, so the operator's question -- does a headline
        arriving lead the price? -- could not be asked of this system at all.
        A rolling feed does not remember last Tuesday, so the evidence was
        being destroyed rather than merely not collected.

        Never on the critical path: ``_record_history`` runs after
        ``engine.tick`` has returned, so neither ``engine.ingest_deadline_s``
        nor ``engine.deadline_s`` covers it -- both are measured from a clock
        started inside ``tick``. Never raises. Writes nothing any decision
        reads.

        ``result.at`` and ``result.level.confidence_ceiling`` are passed rather
        than a fresh clock and a default, so the confidence recorded for a
        cluster is the number ``tick`` itself computed on this cycle. Scoring
        it again a second later would file a second, quietly different opinion
        under the same cluster id.

        ``getattr(self, "config", None)`` for the same reason as its siblings:
        tests build an ``Application`` with ``__new__`` and set only what the
        method under test reads, and a cycle never raises -- a test double is
        not exempt from that.
        """
        config = getattr(self, "config", None) or {}
        if self.conn is None or not bool(
                config.get("news_persistence_enabled", True)):
            return
        poller = getattr(self.engine, "fetch_news", None)
        batch = getattr(poller, "last_items", None) or ()
        clusters = list(getattr(self.engine, "last_clusters", None) or ())
        if batch is self._last_news_batch and not clusters:
            # The news poll was skipped this cycle (the chain took the ingest
            # budget) and the poller still holds the previous batch. Nothing
            # new to record.
            return
        if not batch and not clusters:
            return
        now = result.at if result is not None else dt.datetime.now(dt.UTC)
        ceiling = 1.0
        if result is not None and result.level is not None:
            ceiling = float(getattr(result.level, "confidence_ceiling", 1.0))
        try:
            summary = news_store.record_cycle(
                self.conn, list(batch), clusters, now=now, ceiling=ceiling)
            self._last_news_batch = batch
            if summary.ok:
                log.debug("news persistence: %d item(s), %d cluster(s), "
                          "%d membership(s) in %.1fms",
                          summary.items, summary.clusters, summary.members,
                          summary.elapsed_ms)
            if summary.failed_rows or summary.skipped_clusters:
                log.info("news persistence: %d row(s) unwritable, %d cluster(s)"
                         " had no arrival time", summary.failed_rows,
                         summary.skipped_clusters)
        except Exception:
            log.exception("news persistence: recording failed; cycle "
                          "unaffected")

    def _record_shadow_loop(self, result: CycleResult | None,
                            snap: ChainSnapshot | None, *, resolve: bool = True) -> None:
        """Record this cycle's ranked candidates and score whatever is due.

        ``resolve=False`` records only (N3a, 19 Nov 2026): ``run_once`` runs the resolution as its
        own step at the end of the tail (:meth:`_resolve_shadow_due`), behind a room check. The
        default is as it was.

        Never raises and never blocks a cycle: this runs from
        ``_record_history``, itself called only after ``engine.tick`` has
        returned, so it shares that method's exemption from
        ``engine.ingest_deadline_s`` and ``engine.deadline_s`` -- both are
        measured from a clock started inside ``tick`` and read only there.

        Two independent halves, each guarded on its own so a failure in one
        cannot silence the other: recording this cycle's candidates (needs
        ``result`` and a chain snapshot to have been fetched) and resolving
        whatever predictions from earlier cycles have reached their hold
        (needs neither -- a quiet cycle with no chain can still be the one
        that finally scores yesterday's last prediction).

        ``getattr(self, "config", None)`` rather than ``self.config``: several
        tests build an ``Application`` with ``__new__`` and set only the
        attributes the method under test reads (see
        ``test_postgres_mirror_covers_the_trade_record.py``'s ``_loop``), so a
        bare ``self.config`` here would turn a test double with no ``config``
        into a raised ``AttributeError`` where the option-book write beside it
        stays silent -- a cycle never raises, and a test double is not exempt
        from that.
        """
        config = getattr(self, "config", None) or {}
        if self.conn is None or not bool(config.get("shadow_loop_enabled", True)):
            return
        if result is not None and snap is not None and result.priced_candidates:
            try:
                written = shadow_loop.record_forward_cycle(
                    self.conn, result, config=config, spot=snap.spot,
                    spot_source=snap.source)
                if written:
                    log.debug("shadow loop: %d candidate(s) recorded for %s",
                             written, result.at)
            except Exception:
                log.exception("shadow loop: recording failed; cycle unaffected")
        # LEARN-RICH-SHADOW: the counterfactual rows the drive path staged on THIS cycle (the
        # drive fired and its rich-expiry skip left it nothing). After the real candidates, so a
        # contract another strategy proposed keeps its row; independent of
        # `result.priced_candidates`, which is empty on exactly this cycle. Its own guard so a
        # failure here cannot silence the resolution below.
        try:
            dash = getattr(self, "dashboard", None)
            batch = getattr(dash, "rich_lifted", None)
            if (result is not None and batch is not None
                    and batch.cycle_at == result.at):
                stats = getattr(dash, "rich_lifted_stats", None)
                if stats is None:
                    stats = shadow_loop.RichLiftedStats()
                    # a counter nobody can read costs no row
                    with contextlib.suppress(Exception):
                        dash.rich_lifted_stats = stats
                written = shadow_loop.record_rich_lifted(
                    self.conn, batch, config=config, stats=stats)
                if written:
                    log.debug("shadow loop: %d rich-lifted candidate(s) recorded for %s",
                              written, result.at)
        except Exception:
            log.exception("shadow loop: rich-lifted recording failed; cycle unaffected")
        # LEARN-RICH-SHADOW 2: the arms staged on THIS cycle (the first the drive fired in this
        # session and direction). After the real candidates and the rich-lifted rows; its own
        # guard so a failure cannot silence the resolution below.
        try:
            dash = getattr(self, "dashboard", None)
            arms = getattr(dash, "arms", None)
            if (result is not None and arms is not None
                    and arms.cycle_at == result.at):
                arm_stats = getattr(dash, "arms_stats", None)
                if arm_stats is None:
                    arm_stats = shadow_loop.ArmStats()
                    with contextlib.suppress(Exception):
                        dash.arms_stats = arm_stats
                written = shadow_loop.record_arm_batch(
                    self.conn, arms, config=config, stats=arm_stats)
                if written:
                    log.debug("shadow loop: %d arm row(s) recorded for %s", written,
                              result.at)
        except Exception:
            log.exception("shadow loop: arm recording failed; cycle unaffected")
        # OPENING-DRIVE-SHADOW-GAP (9 Nov 2026): the confidence-refusal counterfactual staged
        # on THIS cycle. After the real candidates and the rich-lifted/arm rows; its own guard
        # so a failure cannot silence the resolution below.
        try:
            dash = getattr(self, "dashboard", None)
            refused = getattr(dash, "confidence_refused", None)
            if (result is not None and refused is not None
                    and refused.cycle_at == result.at):
                refused_stats = getattr(dash, "confidence_refused_stats", None)
                if refused_stats is None:
                    refused_stats = shadow_loop.ConfidenceRefusalStats()
                    with contextlib.suppress(Exception):
                        dash.confidence_refused_stats = refused_stats
                written = shadow_loop.record_confidence_refusal(
                    self.conn, refused, config=config, stats=refused_stats)
                if written:
                    log.debug("shadow loop: confidence-refusal candidate recorded for %s",
                              result.at)
        except Exception:
            log.exception("shadow loop: confidence-refusal recording failed; cycle unaffected")
        # DESK-SHADOW-BAR (18 Nov 2026): the signal desk's what-if rows staged on THIS cycle (views
        # under the shared bar and over the shadow bar). After the real candidates, so a contract
        # another strategy proposed keeps its row; its own guard so a failure cannot silence the
        # resolution below.
        try:
            dash = getattr(self, "dashboard", None)
            desk_batch = getattr(dash, "desk_shadow", None)
            if (result is not None and desk_batch is not None
                    and desk_batch.cycle_at == result.at):
                # The recorder's counters live on the Application (logged, not served): nothing
                # reads them from the dashboard, so the dashboard carries no field for them.
                desk_stats = getattr(self, "_desk_shadow_stats", None)
                if desk_stats is None:
                    desk_stats = shadow_loop.DeskShadowStats()
                    with contextlib.suppress(Exception):
                        self._desk_shadow_stats = desk_stats
                written = shadow_loop.record_desk_shadow(
                    self.conn, desk_batch, config=config, stats=desk_stats)
                if written:
                    log.debug("shadow loop: %d desk what-if row(s) recorded for %s", written,
                              result.at)
        except Exception:
            log.exception("shadow loop: desk what-if recording failed; cycle unaffected")
        # LONG-TERM-GATE-FIRST-SHADOW (wave 3, row 17): the cycle's record of what a gate-first picker would have
        # picked, set by `Engine._gate_first_look` after the entry loop. A recorder, never skipped (N3a class A);
        # its own guard so a missing table (schema v24 not yet applied) or a fault cannot silence the resolution
        # below. One log line per cause per process.
        try:
            look = getattr(result, "long_term_gate_first", None) if result is not None else None
            if look is not None:
                with write_lock():
                    record_gate_first(self.conn, look, now=result.at)
        except Exception as exc:
            cause = f"{type(exc).__name__}: {exc}"
            if cause not in _GATE_FIRST_RECORD_FAULTS:
                _GATE_FIRST_RECORD_FAULTS.add(cause)
                log.exception("shadow loop: gate-first recording failed (%s); cycle unaffected", cause)
        if resolve:
            self._resolve_shadow_due()

    def _resolve_shadow_due(self) -> None:
        """Score the shadow predictions whose hold has come due (the second half of the shadow
        loop's stage, moved out of :meth:`_record_shadow_loop` so ``run_once`` can run it last).

        Never raises. Resumable: it takes everything due, so a skipped cycle's predictions are
        resolved by the next one. Skipped with no ledger connection or ``shadow_loop_enabled``
        false, exactly as the recording half is.
        """
        config = getattr(self, "config", None) or {}
        if self.conn is None or not bool(config.get("shadow_loop_enabled", True)):
            return
        try:
            root = config.get("parquet_dir") or ""
            if root:
                summary = shadow_loop.resolve_due(
                    self.conn, root, now=dt.datetime.now(dt.UTC))
                if summary.resolved:
                    log.debug("shadow loop: resolved %d (%d win, %d loss, "
                             "%d unknown)", summary.resolved, summary.wins,
                             summary.losses, summary.unknown)
                if summary.deferred:
                    # Held, not lost: the option book had not been written as
                    # far as their exit instant. Said at INFO because the
                    # alternative -- scoring them UNKNOWN for ever against
                    # data that arrives minutes later -- is what this replaced,
                    # and it was completely silent.
                    log.info("shadow loop: %d prediction(s) held pending; the "
                            "option book has not yet recorded past their exit "
                            "instant", summary.deferred)
        except Exception:
            log.exception("shadow loop: resolution failed; cycle unaffected")

    def _record_option_book(self, snap: ChainSnapshot, asof: dt.date) -> None:
        """Write the cycle's banded per-contract book. Never raises.

        The recorder catches its own failures; this catches the case where
        there is no recorder to catch them, and the case where constructing the
        call itself fails. A cycle never raises, and the last stage of a cycle
        that has already decided and already traded is the last place to start.

        Measured on the captured 2026-09-03 book, 602 rows in the default band:
        a **5 ms** median and a **5.4 ms** p90, with a 69 ms merge once every
        thirty cycles. ``engine.ingest_deadline_s`` (15 s) and
        ``engine.deadline_s`` (30 s) are both measured from a clock started
        inside ``tick`` and read only there, and this runs after ``tick`` has
        returned -- so neither budget covers it, and what it spends is 0.009%
        of the 60-second cadence.
        """
        if self.option_book is None:
            return
        try:
            rows = self.option_book.record(snap, asof)
            if rows:
                log.debug("option book: %d contract(s) recorded for %s in "
                          "%.1fms", rows, asof,
                          self.option_book.last_write_ms or 0.0)
        except Exception:
            log.exception("option book write failed; cycle unaffected")

    def _mirror_ledger(self, room_s: float | None = None) -> None:
        """Copy the local store to Postgres, after local disk already has it.

        ``room_s`` (N3a, 19 Nov 2026) is the room the cycle has left: the mirror's stage budget
        (``PostgresMirror.stage_budget_s``, 21 s) is clamped for this one call to ``max(``
        :data:`MIN_FORCED_STAGE_S`, ``min(its own budget, room_s - 2))`` and put back in a
        ``finally``. The worst case is still the budget plus one statement (25 s): say so, do not
        claim a hard bound. ``None`` is the call as it always was.

        Ordering matters and is the whole design: SQLite is written first and
        synchronously, Postgres second and best-effort. Supabase is a network
        hop to us-west-2 and a cycle with a 60-second budget cannot have a
        remote database on its critical path. A failure here never reaches the
        loop.

        **What changed and what it cost.** This used to push one hand-built
        ``chain_summary`` row per cycle and nothing else. Measured on the live
        ledger 2026-09-15: ``fill`` 3, ``order_events`` 10, ``decision`` 9,
        ``rejection`` 711, ``option_contract`` 4 -- none of it mirrored, while
        the tables sat in Supabase empty, which reads as "nothing has happened"
        rather than "nothing is being written". Lose the Mac's disk and the
        whole trade record goes with it, under a stated recovery position that
        says local disk is the primary store and Postgres is the mirror.

        The row it did push was itself degraded: ``atm_iv`` and
        ``put_call_oi_ratio`` were sent as ``None`` while the local row for the
        same snapshot carried measured values, and ``contracts_seen`` was
        recomputed here rather than read back, so the two stores could disagree
        about one snapshot. ``mirror_local`` copies the committed row instead,
        column for column.

        It does not queue. Queued rows are capped at 50,000 and the oldest are
        dropped past it; the local ledger is uncapped and already durable, so an
        outage leaves the mirror's cursor where it is and it catches up from
        disk when Supabase returns.
        """
        if self.mirror is None:
            return
        own_budget = None
        try:
            current = getattr(self.mirror, "stage_budget_s", None)
            if room_s is not None and math.isfinite(room_s) and current is not None:
                self.mirror.stage_budget_s = max(MIN_FORCED_STAGE_S,
                                                 min(float(current), room_s - 2.0))
                own_budget = current
            self.mirror.mirror_local(self.conn)
            # An outage leaves rows in the queue that `config_table` wrote, and
            # the cheapest place to notice recovery is the next cycle that
            # succeeds.
            if self.mirror.pending():
                self.mirror.drain(limit=200)
        except Exception as exc:                     # never reaches the loop
            log.debug("mirror skipped this cycle: %s", type(exc).__name__)
        finally:
            if own_budget is not None:
                with contextlib.suppress(Exception):
                    self.mirror.stage_budget_s = own_budget
        # Published from the loop, never taken from a request: `status()` opens
        # the queue database, and a dashboard that polls every five seconds
        # would put that on the request path. The same rule the venue check
        # follows, for the same reason.
        if self.dashboard is not None:
            try:
                self.dashboard.mirror_status = self.mirror.status()
            except Exception as exc:
                log.debug("mirror status unavailable: %s", type(exc).__name__)

    # --------------------------------------------------------------- learning
    def _learn(self, now: dt.datetime, result: CycleResult) -> None:
        """Record what was believed, settle what has matured, adapt.

        Order matters. Recording happens first so a decision made this cycle is
        never settled in the same one, which would judge a trade on the instant
        it was placed.
        """
        # Drained every cycle, learning or not, so the list cannot grow for
        # the life of a process whose loop is switched off.
        discovered = list(self.discovered_entries)
        self.discovered_entries.clear()
        loop = self.learning
        if loop is None:
            return
        # DRIVE-LOCK: a judged record the boot seeded in memory is saved once, here (the service's own step), so a
        # restart before any lesson resolves does not lose it. A reporting process never reaches this method.
        if getattr(loop, "floor_marks_unsaved", False):         # a stub loop has no such mark
            loop.save()

        # 1. Record every fill, with the belief that produced it -- the ones
        # submitted this cycle, and the late ones venue discovery booked.
        for order, fill, quantity in [
                *((o, o.fills[0], None) for o in result.orders if o.fills),
                *_discovered_lessons(discovered)]:
            meta = order.intent.meta or {}
            if quantity is None:
                quantity = int(abs(fill.quantity)) or 1
            # `meta["factors"]` is confidence-scoring weights (chart, flow,
            # news, opening_drive, signal_desk, ...), never a news outlet's
            # name -- none of them is ever a key of
            # `tbot.data.news.SOURCE_RELIABILITY`. Passing them as `sources`
            # meant every reflection's source was refused by `calibrate`'s own
            # guard against an unknown name, so source-reliability learning
            # was dead for every path, always (learning-core#10). The news
            # path alone knows the real outlets behind a decision -- it reads
            # them off the winning cluster's items into `meta["news_sources"]`
            # -- and a path with no news cluster behind it (the opening drive,
            # the signal desk) truthfully has no source to claim, so it is
            # left unset and defaults to no sources rather than a fabricated
            # one.
            sources = tuple(sorted(meta.get("news_sources") or ()))
            # `Fill.repriced_estimate` -- the repricer's own fair-value at
            # this fill -- is already stamped by every broker
            # (`SimulatedBroker`, `WebullBroker`) from
            # `intent.meta.get("repriced", {})`, and already persisted to the
            # ledger schema "for divergence measurement (PRD 6.6)". It was
            # simply never read here. Without it `_fill_errors` has nothing
            # to measure and the repricer's `model_error_abs` never moves off
            # its $0.20 default (learning-core#12; the READ side that would
            # feed a measured value back into live repricing is a separate,
            # larger change to the proposer call sites in this file and in
            # `shadow_learning.compute.signal_desk`/`shadow_learning.research.lab` -- compute-price#9 --
            # deliberately left unwired here, see docs/audit hand-off).
            model_price = fill.repriced_estimate
            loop.record(
                decision_id=order.idempotency_key,
                now=now,
                occ_symbol=fill.occ_symbol,
                direction="down" if fill.occ_symbol[-9] == "P" else "up",
                confidence=float(meta.get("confidence", 0.0)),
                event_class=str(meta.get("event_class", "unclassified")),
                sources=sources,
                level=str(result.level).split("_")[0],
                entry_price=fill.price,
                spot=self.engine.last_snapshot.spot if self.engine.last_snapshot else 0.0,
                carried_by=str(meta.get("carried_by", "news")),
                # The tier the outcome belongs to. Without it every reflection
                # reached the calibrator untiered, `calibrate` set all of them
                # aside rather than blend a simulator's wins with a venue's
                # losses, and `path_performance` stayed empty forever -- so
                # `earned_confidence` read "never graded" on every path and
                # returned the prior unchanged. The loop looked alive and
                # learned nothing. Measured on the live service: 6 observations,
                # path_performance {}.
                venue=fill.venue,
                greeks=meta.get("greeks"),
                # All three of these were in scope and none was passed, so
                # `record` fell back on its defaults and the record was wrong
                # from the first trade of every session.
                #
                # Without `portfolio`, `realised_at_entry` falls back to an
                # attribution map that is empty on a fresh process, and
                # `rebuild_portfolio` replays *every* fill ever recorded -- so
                # `Position.realised` at boot is the contract's lifetime P&L.
                # Re-entering a contract the bot has traded before therefore
                # inherited that figure into its first lesson, with the sign
                # running either way. All three of yesterday's contracts are
                # live again today.
                #
                # Without `entry_friction` every lesson recorded a spread cost
                # of zero, which makes "a right call eaten by friction"
                # unanswerable -- the one question the loop exists to answer.
                # Entering crosses half the spread, matching
                # `round_trip_friction(crossing=1.0)` being a full spread for
                # the round trip.
                #
                # Without `quantity` a three-contract fill was graded as one.
                portfolio=self.engine.portfolio,
                quantity=quantity,
                entry_friction=(
                    fill.spread_at_fill * 50.0 * quantity
                    if fill.spread_at_fill is not None else None),
                model_price=model_price,
            )

        # 2. Settle everything whose window has fully elapsed.
        marks = self.engine.marks()
        snap = self.engine.last_snapshot
        # A frozen/stale snapshot's spot must not be stamped against the
        # current wall clock in the learning trail (critic#4) -- see
        # `_spot_for_settle`'s own docstring for the exact failure it guards.
        spot = _spot_for_settle(snap, now)
        # Current IV for every contract this cycle's snapshot quotes, so a
        # decision resolving now can be judged against a real vega leg rather
        # than a permanent `None` (learning-core#13). `iv_known` guarded, not
        # a bare `q.iv`: a source that publishes no IV for a row is unknown,
        # never zero, and zero would price a vega collapse that never
        # happened.
        iv_marks = ({q.occ_symbol: q.iv for q in snap.quotes
                    if getattr(q, "iv_known", True) and q.iv is not None}
                   if snap is not None else {})
        lessons = loop.settle(
            now, marks=marks, spot=spot, portfolio=self.engine.portfolio,
            # THIS cycle's capability level, watched against every decision
            # still pending, not only the entry level each was opened under
            # (which is always L4/L3 -- entries are gated to it). Without
            # this a trade opened healthy and left running through an outage
            # that froze its exit was taught as an ordinary market loss
            # (learning-core#6).
            level=str(result.level).split("_")[0],
            iv_marks=iv_marks,
        )

        # 3. Recalibrate only when something new was learned, and persist.
        if lessons:
            from tbot.compute.confidence import BANDS
            from tbot.data.news import (
                SOURCE_RELIABILITY,
                set_learned_reliability,
            )

            # Always from the frozen priors plus the whole observation history,
            # never from the previous learned value. Compounding would move a
            # source all the way to its recent evidence over enough cycles, and
            # the rule is that learning moves *part way*: one unusual month must
            # not erase a prior built over years.
            cal = loop.recalibrate(
                now,
                band_floors={str(b.band): b.floor for b in BANDS},
                source_weights=dict(SOURCE_RELIABILITY),
                # KNOWN GAP (learning-core#11, unresolved -- hand-off, not a
                # fix): always empty, so `calibrate`'s
                # `prior_dir in ("up", "down")` branch can never fire and a
                # wrong directional prior for an event class can never be
                # corrected. Closing it needs an actual PRIOR -- e.g. "a
                # recall is assumed negative" -- assigned per
                # `tbot.data.news.EventClass`, which is a domain judgement
                # call this fix group is not positioned to invent, not a
                # wiring gap this line alone can close. The next group to
                # touch this call site should seed it from a reviewed
                # class-direction table (or from `loop.calibration`'s own
                # prior run, the way every other arm here reads ITS priors
                # from `self.*` rather than from this call's own literal) and
                # confirm with a real trade record that the "wrong often
                # enough" branch can actually fire before closing this out.
                class_direction={},
                # The trade ledger, PASSED rather than left to the
                # `self.conn` fallback. The fallback works -- `build()` now
                # constructs the loop with `conn=conn` -- but a wiring that
                # exists only as a fallback cannot be asserted at this site,
                # and the guard that was meant to fail the build when the
                # wiring landed read this call and found no `conn=`. Two
                # sites, two explicit arguments, one AST test over both:
                # `build()` decides what the loop can read after a RESTART,
                # this call decides what it reads on the cycle that resolves
                # a lesson.
                conn=self.conn,
            )
            loop.save()

            # The step that makes this a loop rather than a mirror. Until now
            # `calibrate()` ran every cycle, was rendered on the dashboard, and
            # changed no decision the bot ever made.
            changed = set_learned_reliability(getattr(cal, "source_weights", None))
            if changed:
                log.info("learning applied: %d source weight(s) now differ from "
                         "their prior", changed)
            self._save_calibration(cal)
            if self.dashboard is not None:
                self.dashboard.precedent = loop.precedent
                self.dashboard.calibration = loop.calibration
                self.dashboard.learning = loop.summary()
                # The loop itself, so the readiness gate can read each outcome's
                # profit, cost and date rather than a summary that has already
                # thrown those away.
                self.dashboard.learning_loop = loop

    def _save_calibration(self, cal) -> None:
        """Persist what was learned, so a restart does not discard it.

        `Calibration.save` has existed since the first version and had no
        caller, so every learned weight was lost on exit -- which on a bot that
        restarted six times in four days means learning could never accumulate
        at all.
        """
        if cal is None:
            return
        try:
            cal.save(Path(self.config["data_dir"]) / "calibration.json")
        except Exception as exc:
            log.warning("could not persist the calibration: %s", exc)

    def close(self) -> None:
        # A reporting process writes none of the service's files. `--status`
        # and `--lab` take no instance lock -- refusing them beside a running
        # bot would take away the operator's only way to look at it -- so this
        # close ran beside the service's: `learning.save()` rewrote
        # `lessons.json` from the copy loaded at start-up, over whatever the
        # service had saved since, and overwrote `lessons.json.bak`, the one
        # recovery generation, with that same copy. Measured by the audit on a
        # temp data dir: a second `main(['--status'])` wrote lessons.json, its
        # .bak and trials.json. The clients below are still closed.
        writers = not self.read_only
        # The host-wake poll ends with the process (it is a daemon, and also stops on its own
        # when `_stop` is set; this makes it prompt).
        watcher = self._wake_watcher
        if watcher is not None:
            try:
                watcher.stop()
            except Exception:
                log.exception("the host wake poll could not be stopped")
        if writers and self.learning is not None:
            self.learning.save()
        # LEARNING-ARCHIVE: a bounded final sweep of the other state files (never the daily set), after the lessons were saved
        # (that save already made its version). It can never hold a shutdown for more than its budget.
        archive = getattr(self, "state_archive", None)
        if writers and archive is not None:
            try:
                archive.sweep(reason="close", budget_s=ARCHIVE_FINAL_SWEEP_BUDGET_S)
            except Exception:
                log.exception("the learning archive's final sweep failed; the shutdown goes on")
        # The lab's heartbeat is written when a five-minute bucket closes, so
        # the last bucket of a run is still open here. Without this flush a
        # `--once` evaluation records no heartbeat at all and the final five
        # minutes of a session are missing from the journal -- which reads as a
        # lab that stopped early, the exact misreport the heartbeat exists to
        # prevent.
        #
        # Guarded, because this is a shutdown path and everything below it has
        # to run: the fetcher's client, the bar clients, the venue adapter and
        # the mirror all close in `_closers`, and a raise here would leak every
        # one of them to save a diagnostic row.
        try:
            flush = getattr(self.lab, "flush_heartbeat", None)
            if writers and callable(flush):
                flush()
        except Exception:
            log.exception("the lab's final heartbeat bucket was not written")
        # The news stage's threads go before the client they fetch through, so a
        # poll that is still in flight fails on a closed transport rather than
        # holding a socket open against a process that has finished. Nothing is
        # waited on: a stalled feed is exactly what the stage cap exists to stop
        # the bot waiting for, and a shutdown path is the last place to start.
        close_news_pool()
        self.fetcher.close()
        book_flush = getattr(self.option_book, "flush", None)
        for closer in self._closers:
            if not writers and book_flush is not None and closer == book_flush:
                continue          # the option book is the service's to flush
            closer()


POSTMORTEM_MAX_TRIPS_PER_CYCLE = 2
"""Trade post-mortems written in one cycle. A parquet read and a split are
0.3-0.5 s; the trading loop does not wait on more than two of them."""

BAR_REFRESH_S = 60.0
"""How often the five-minute series is re-fetched.

One cycle. These bars supply the spot the Nasdaq chain is priced against, and
staleness there costs real money -- see the comment at the fetch site.
"""

QUOTE_OVERLAY_BUDGET_S = 5.0
"""How long the supplementary quote reader may take before it is skipped.

Twenty-two times the 231 ms measured against the venue for a twenty-symbol
snapshot, so a normal answer is nowhere near it and only a hanging host trips
it. The adapter's own timeouts are 5s connect and 15s read, and 20 seconds
inside a 15-second ingest budget would make a *supplement* the reason a cycle
overran -- which is the failure the crawl-delay rule was written for: 8 of 22
live cycles took 601 seconds and the dashboard reported the bot as not running.
"""

QUOTE_OVERLAY_COOLDOWN_S = 300.0
"""How long to stop asking after one overrun.

Five minutes, not one cycle. "Honour a delay by not asking, never by waiting":
a host that has just hung is the one thing that must not be given another
chance on the very next cycle, because the cost of asking is paid before the
answer says anything.
"""

STALE_BAR_LIMIT_S = 900.0
"""How old the intraday series may be before the chart reads as absent.

Fifteen minutes, on five-minute bars. At that age the series is missing three of
its 390 and still describes the market; at an hour it is missing twelve and the
RSI it produces is about a market that has moved on.

Absent rather than stale is the important half. The conviction model treats an
absent chart as no evidence and a stale one as evidence, so a confident number
computed from old bars is worse than no number at all.
"""


WEBULL_BARS_SOURCE_NAME = "webull_bars"
"""The ladder row for the Webull 1-minute bars. Registered in ``on`` mode only."""

WEBULL_BARS_EXPECTED_GAP_S = 120.0
"""DEGRADED beyond 240 s and DEAD beyond 600 s of market time since the newest
final bar ended (``ops/health.py``: 2x and 5x the expected gap). A healthy feed's
content is 5-65 s old at the cycle, and up to 125 s after one missed fetch."""

WEBULL_BARS_FAILURE_CYCLES = 3
"""In-session cycles with no usable series before a failure is recorded. One
recorded failure makes a source DEGRADED, and a degraded source lowers the desk
to L3 (``ops/health.py``), so a single missed fetch must not be one."""

_BARS_OFF = frozenset({"", "0", "false", "off", "no"})
"""The spellings ``armed_for`` already reads as off."""
_BARS_ON = frozenset({"1", "true", "yes", "on"})


def bars_mode(env: Mapping[str, str] | None = None) -> str:
    """``'off'`` | ``'shadow'`` | ``'on'`` from the host's ``TBOT_WEBULL_BARS``.

    ``off`` is the shipped default and changes nothing. ``shadow`` fetches,
    records and measures but decides nothing. ``on`` decides on Webull's bars
    and never asks stockanalysis or Yahoo for intraday bars. **An unknown
    spelling is ``shadow`` plus an ERROR line, never ``on``**: a typo must not
    be able to move a live decision. Never raises. ``armed_for`` and this agree:
    any value that arms the reader gets a mode.
    """
    raw = str((env if env is not None else os.environ).get(TBOT_WEBULL_BARS)
              or "").strip().lower()
    if raw in _BARS_OFF:
        return "off"
    if raw == "shadow":
        return "shadow"
    if raw in _BARS_ON:
        return "on"
    log.error("%s=%r is not off, shadow or on; running SHADOW (it records and "
              "measures, it decides nothing)", TBOT_WEBULL_BARS, raw)
    return "shadow"


def _aware(ts: object) -> bool:
    return isinstance(ts, dt.datetime) and ts.tzinfo is not None


_LEVEL_LABELS = frozenset(level.value for level in Level)
"""The five short labels the ledger stores for a capability level: "L0" to "L4"."""


def _level_label(level: object) -> str | None:
    """The cycle's capability level as the short label the ledger stores ("L3"), or ``None``.

    Unknown is not a level and not the text "None": a value that is not one of the five
    labels is ``None``, which the column stores as NULL ("unknown = never counted"). That
    includes a level NAME such as "L3_REDUCED": a ``Level`` carries its label as its value,
    and any other text is not cut into one. ``str(None).split("_")[0]``, the idiom of the
    other call sites, would write "None".
    """
    label = str(getattr(level, "value", level))
    return label if label in _LEVEL_LABELS else None


def _in_session(at: dt.datetime) -> bool:
    """Whether the exchange calendar says a regular session is open at ``at``."""
    session = session_for(at.astimezone(ET).date())
    return session is not None and session.open <= at < session.close


def _fmt_move(move: float | None) -> str:
    return "unknown" if move is None else f"{move:+.2%}"


def _fmt_age(age_s: float | None) -> str:
    return "unknown" if age_s is None else f"{age_s:.0f}"


class _BarStage:
    """What the loop owns of the Webull bar book (WB-D, design section 5).

    One object, created early in ``build`` so that the chart, the proposer and,
    later, the exits can all close over it. ``Application.run_once`` stamps the
    cycle clock first (``begin_cycle``) and asks the endpoint at most once
    (``refresh``); every reader then reads the book **at that same clock**.

    Three modes, chosen by the host at boot and never by a failure:

    ``off``     Nothing is built and nothing is asked. Every method is a no-op
                or returns what it was given: the bot behaves exactly as before.
    ``shadow``  Webull is fetched, recorded and measured; stockanalysis still
                decides. No ladder row, so a bars outage cannot change a live
                decision's size or ceiling.
    ``on``      Webull decides. Stockanalysis intraday and Yahoo are not asked
                and there is no automatic fallback: a failing feed produces no
                bar and therefore no signal (fail closed).

    Only the loop thread calls ``refresh`` (the SDK client's thread safety is
    unverified). No method raises, sleeps or makes a second request in a cycle.
    """

    def __init__(self, mode: str, *, symbol: str, data_dir, registry=None,
                 read_only: bool = False) -> None:
        self.mode = mode if mode in ("off", "shadow", "on") else "off"
        self.symbol = symbol
        self.read_only = read_only
        self.at: dt.datetime | None = None
        self.book: WebullBarBook | None = None
        self.recorder: BarBook | None = None
        self.no_book_reason = "the Webull bars are switched off"
        self._reader = None
        self._row = None
        self._unusable_run = 0
        if self.mode != "off" and not read_only:
            self.recorder = BarBook(data_dir)
        if self.mode == "on" and registry is not None:
            self._row = registry.register(
                WEBULL_BARS_SOURCE_NAME, critical=False,
                expected_gap_s=WEBULL_BARS_EXPECTED_GAP_S, sparse=False, group=None)

    @property
    def vendor_label(self) -> str | None:
        """The label the stockanalysis path carries: ``None`` when off."""
        return "stockanalysis" if self.mode == "shadow" else None

    # ------------------------------------------------------------ building
    def attach(self, reader) -> None:
        """Wire the shared Webull reader. Once, after ``measured_quotes`` exists.

        No reader, or one lacking the two contract methods, is an ERROR once and
        no book: in ``on`` that means no chart and no drive from Webull and no
        stockanalysis (fail closed), and the health row says why.
        """
        if self.mode == "off":
            return
        if reader is None:
            self.no_book_reason = ("no Webull reader could be built (no data "
                                   "credentials)")
            log.error("webull bars: mode=%s but the shared Webull reader could "
                      "not be built; there will be no Webull bars this boot",
                      self.mode)
            return
        missing = [n for n in ("stock_bars_fetch", "bar_breaker_reason")
                   if not callable(getattr(reader, n, None))]
        if missing:
            self.no_book_reason = f"the Webull reader lacks {', '.join(missing)}"
            log.error("webull bars: mode=%s but the reader lacks %s; there "
                      "will be no Webull bars this boot", self.mode,
                      ", ".join(missing))
            return
        self._reader = reader
        self.no_book_reason = "no bars have been fetched or seeded yet"
        if self.read_only:
            self.no_book_reason = "a read-only process never asks the bars endpoint"
            return
        self.book = WebullBarBook(reader, symbol=self.symbol, recorder=self.recorder)

    def describe_boot(self) -> str:
        """The one boot line: the mode, and what it will and will not ask."""
        if self.mode == "off":
            return "webull bars: mode=off (stockanalysis decides, as before)"
        endpoint = getattr(self._reader, "_endpoint", None) or "-"
        asks = ("stockanalysis intraday NOT consulted" if self.mode == "on"
                else "stockanalysis still decides")
        return (f"webull bars: mode={self.mode} reader={endpoint} "
                f"book={'yes' if self.book is not None else 'no'} "
                f"seed=from disk at the first cycle's clock; {asks}")

    # --------------------------------------------------------------- cycle
    def begin_cycle(self, at: dt.datetime) -> None:
        """Store the cycle clock. FIRST thing ``run_once`` does; never raises.

        A naive value is logged and ignored, never stored: guessing a zone is
        how sessions end up an hour wrong.
        """
        if self.mode == "off":
            return
        if not _aware(at):
            log.warning("webull bars: the cycle clock %r is naive (no "
                        "timezone); ignored, not guessed", at)
            return
        self.at = at

    def refresh(self, at: dt.datetime) -> None:
        """At most one request, then health and the one log line. Never raises.

        Never sleeps and never makes a second request: the book is idempotent
        per ``at`` and honours the breaker by not asking.
        """
        if self.mode == "off" or self.read_only:
            return
        started = time.monotonic()
        try:
            if not _aware(at):
                log.warning("webull bars: the cycle clock %r is naive (no "
                            "timezone); no request made", at)
                return
            outcome = self.book.refresh(at) if self.book is not None else None
            if not _in_session(at):
                return
            ls1 = self.book.series("1m", at) if self.book is not None else None
            self._health(at, ls1)
            self._log_cycle(at, outcome, ls1, started)
        except Exception:
            log.exception("webull bars: the stage failed; the cycle continues "
                          "without Webull bars")

    def _health(self, at: dt.datetime, ls1) -> None:
        """The ``webull_bars`` row (``on`` only): content freshness, not requests.

        A usable series records a success stamped with when its newest final bar
        ENDED, so the status machinery ages the content (DEGRADED beyond 240 s,
        DEAD beyond 600 s of market time). A failure is recorded only after
        three consecutive in-session cycles with no usable series.
        """
        row = self._row
        if row is None:
            return
        if ls1 is not None and ls1.usable and ls1.newest_final_ts is not None:
            self._unusable_run = 0
            row.record_success(
                at, content_ts=ls1.newest_final_ts + dt.timedelta(minutes=1),
                usable=True)
            return
        self._unusable_run += 1
        if self._unusable_run >= WEBULL_BARS_FAILURE_CYCLES:
            row.record_failure(at, self.reason("1m", at))

    def _log_cycle(self, at, outcome, ls1, started: float) -> None:
        ms = (time.monotonic() - started) * 1000.0
        if outcome is None or ls1 is None:
            log.warning("webull_bars: mode=%s asked=0 problem=%s", self.mode,
                        self.no_book_reason)
            return
        ls5 = self.book.series("5m", at)
        newest = ls1.newest_final_ts
        age = None if newest is None else (at - newest).total_seconds()
        n5 = ls5.newest_final_ts
        newest_s = "-" if newest is None else f"{newest.astimezone(ET):%H:%M}"
        newest5_s = "-" if n5 is None else f"{n5.astimezone(ET):%H:%M}"
        line = (
            f"webull_bars: mode={self.mode} asked={int(outcome.asked)} "
            f"count={outcome.count if outcome.count is not None else '-'} "
            f"answered={int(outcome.answered)} problem={outcome.problem or '-'} "
            f"new={outcome.new_versions} final={outcome.newly_final} "
            f"delay={ls1.delay_minutes} endpoint={ls1.endpoint or '-'} "
            f"newest_1m={newest_s} age_1m_s={_fmt_age(age)} "
            f"n_5m={len(ls5.bars)} newest_5m={newest5_s} "
            f"withheld_5m={ls5.withheld} ms={ms:.0f}")
        if outcome.asked and not outcome.answered:
            log.warning("%s", line)
        else:
            log.info("%s", line)

    # --------------------------------------------------------------- reads
    def trading_series(self, interval: str, now: dt.datetime | None = None
                       ) -> BarSeries | None:
        """The only read a trading consumer uses: a usable series, or ``None``.

        Always at an explicit clock: ``now``, else the cycle clock. Never the
        time of the last refresh, or a failed refresh would leave a dead feed
        reading as fresh.
        """
        if self.book is None:
            return None
        clock = now if now is not None else self.at
        if not _aware(clock):
            return None
        try:
            return self.book.trading_series(interval, clock)
        except Exception:
            log.exception("webull bars: reading the %s series failed", interval)
            return None

    def drive_input(self, fallback, at: dt.datetime):
        """``(series, source, final_only)`` for ``read_drive``.

        ``off`` hands back the stockanalysis series untouched and unlabelled;
        ``shadow`` labels it; ``on`` reads the book's 1-minute final series.
        """
        if self.mode == "on":
            return self.trading_series("1m", at), "webull", True
        return fallback, self.vendor_label, False

    def chart_input(self, fallback, at: dt.datetime) -> ChartInput:
        """The five-minute chart ``read_drive`` reads (CHART-GATE), of the SAME source as the move.

        ``on``: the book's five-minute aggregate of the very one-minute tape the drive measured
        its move on -- no other provider, no network call. ``off`` and ``shadow``: the
        stockanalysis five-minute series the drive itself reads (``fallback``), labelled as
        :meth:`drive_input` labels it. One source for the move and for the chart, never two
        inside one snapshot (CLAUDE.md section 2). ``series`` is ``None`` with the feed's own
        words when there is none, and the drive then refuses with them.
        """
        if self.mode == "on":
            series = self.trading_series("5m", at)
            return ChartInput(series, "webull",
                              None if series is not None else self.reason("5m", at))
        return ChartInput(fallback, self.vendor_label,
                          None if fallback is not None
                          else "no five-minute bars this cycle")

    def reason(self, interval: str, now: dt.datetime) -> str:
        """Words for 'no series': the breaker text, 'delayed N min', or the problem."""
        if self.book is None:
            return self.no_book_reason
        try:
            why = self.book.series(interval, now).reason or ""
            breaker = None
            try:
                breaker = self._reader.bar_breaker_reason()
            except Exception:
                breaker = None
            if breaker and breaker not in why:
                why = f"{why}; {breaker}" if why else breaker
            return why or "no usable Webull bars"
        except Exception as exc:
            return f"the Webull bars could not be read ({type(exc).__name__})"

    # ------------------------------------------------------------ recording
    def record_vendor(self, series: BarSeries | None, at: dt.datetime) -> None:
        """Shadow only: the stockanalysis 5-minute bars, in their own file."""
        if self.mode != "shadow" or self.recorder is None or series is None \
                or not _aware(at):
            return
        try:
            self.recorder.record_closed_bars(
                symbol=self.symbol, interval="5m", source="stockanalysis",
                bars=series.bars, at=at, endpoint="stockanalysis.com",
                delay_minutes=None)
        except Exception:
            log.exception("webull bars: the vendor comparison rows were not "
                          "recorded")

    def _log_open_basis(self, live, at: dt.datetime, config: dict) -> None:
        """One ``open_basis:`` line per drive read: the open the drive measured
        from beside the vendor's open, the gap, and its share of the trigger.

        **Record only.** ``live`` was read before this, from the bar open, and
        nothing here is read back by anything that decides: the next switch (the
        drive measuring from the vendor open) waits on ~10 sessions of these
        lines (``docs/open-basis.md``). The vendor side is the print the chain
        build's ``stock_snapshot`` kept on the shared reader this cycle; a reader
        without one is ``unreadable`` with that reason, never zero. Never raises
        and never stops the lines beside it.
        """
        try:
            record = open_basis_from_reader(
                self._reader, self.symbol, at=at, bar_open=live.session_open,
                bar_source="webull 1m bar" if self.mode == "on" else "stockanalysis bar",
                threshold=float(config.get(
                    "opening_drive_move_threshold", DEFAULTS["opening_drive_move_threshold"])))
            log.info("open_basis: %s", record.line())
        except Exception:
            log.exception("webull bars: the open record line failed")

    def observe_drive(self, live, at: dt.datetime, *, config: dict,
                      venue_is_remote: bool | None,
                      chain_print: float | None) -> None:
        """Log-only, in ``shadow`` and ``on``, inside the drive window.

        ``webull_bars_agree:`` compares the newest final bar with the chain's
        live stock print (a cheap independent check of a feed nobody has seen
        live; an absent print is ``unknown``, never 0). In ``shadow`` one more
        line says how the drive would have read on Webull's bars; that reading
        is made with ``drive_log=None`` so no cooldown logic runs and nothing is
        written, and it never touches the live reading, the drive log, the
        intents or the ladder.
        """
        if self.mode == "off" or self.book is None or not live.in_window:
            return
        self._log_open_basis(live, at, config)
        try:
            series = self.trading_series("1m", at)
            if series is not None and series.bars:
                newest = series.bars[-1]
                age = (at - newest.ts).total_seconds()
                if chain_print is not None and chain_print > 0:
                    delta = (newest.close - chain_print) / chain_print * 1e4
                    printed, delta_s = f"{chain_print:.2f}", f"{delta:.1f}"
                else:
                    printed, delta_s = "unknown", "unknown"
                log.info("webull_bars_agree: bar_close=%.2f bar_ts=%s "
                         "chain_print=%s delta_bp=%s bar_age_s=%.0f",
                         newest.close, f"{newest.ts.astimezone(ET):%H:%M}",
                         printed, delta_s, age)
            if self.mode == "shadow":
                # The chart of the same Webull tape (CHART-GATE): without it the gate would
                # read "no chart supplied" and this line would say the drive does not fire
                # on Webull's bars when it would.
                five = self.trading_series("5m", at)
                cf = read_drive(now=at, series=series, config=config,
                                drive_log=None, venue_is_remote=venue_is_remote,
                                final_only=True, source="webull",
                                chart=ChartInput(
                                    five, "webull",
                                    None if five is not None else self.reason("5m", at)))
                log.info("webull_drive_shadow: fires=%d move=%s bar_age_s=%s | "
                         "live: fires=%d move=%s bar_age_s=%s",
                         int(cf.fires), _fmt_move(cf.move), _fmt_age(cf.bar_age_s),
                         int(live.fires), _fmt_move(live.move),
                         _fmt_age(live.bar_age_s))
        except Exception:
            log.exception("webull bars: the agreement/counterfactual line failed")


DAILY_CLOSES_MAX_AGE_S = 5 * 24 * 3600.0
"""How old the cached daily-close series may be before it is served as ``[]``.

Five calendar days: generous past the routine once-an-hour refresh and past
any ordinary weekend or holiday cluster (2026 has clusters up to four days),
so this only ever fires on a genuinely dead feed -- CLAUDE.md 2's own
"a few missing days out of ten years moves the baseline little" -- never on a
normal quiet stretch. Unbounded before this: ``bar_cache["daily"]`` is
replaced only on a successful fetch and never cleared, so a feed that had
been down for a week was still served with no age attached, next to an
intraday series that has always carried :data:`STALE_BAR_LIMIT_S`.
"""

DAILY_CLOSES_RETRY_BACKOFF_S = 300.0
"""How long to wait before retrying a FAILED daily-close fetch.

Distinct from the hour a SUCCESSFUL fetch is cached for. Without this a
failure fell through the same "not fetched in the last hour" check every
single cycle -- `daily_at` is set only on success -- so a hung host was
asked again every 60 seconds, each time paying up to its own client
timeout inside the cycle budget the way a per-host breaker exists to stop.
"""


def _daily_closes_due(*, last_success: dt.datetime | None,
                       last_failure: dt.datetime | None,
                       now: dt.datetime,
                       refresh_s: float = 3600.0,
                       retry_backoff_s: float = DAILY_CLOSES_RETRY_BACKOFF_S,
                       ) -> bool:
    """Whether ``get_regime`` should attempt the daily-closes fetch this cycle.

    A success is retried on ``refresh_s`` (an hour -- daily data does not
    need more). A FAILURE used to fall through that same "not fetched
    recently" check and be retried every cycle; ``retry_backoff_s`` throttles
    it instead, the way a per-host breaker would.
    """
    if last_success is not None and (now - last_success).total_seconds() <= refresh_s:
        return False
    return not (last_failure is not None
                and (now - last_failure).total_seconds() < retry_backoff_s)


def _stale_daily_closes(closes: list, at: dt.datetime | None, now: dt.datetime,
                        *, max_age_s: float = DAILY_CLOSES_MAX_AGE_S) -> list:
    """``closes`` unless the cache is older than ``max_age_s``, then ``[]``.

    ``[]`` rather than ``None`` because every reader already treats the two
    the same way -- ``daily_closes or []`` in
    :func:`tbot.compute.volatility.assess_volatility`, and
    :func:`tbot.compute.volatility.realised_vol` itself refuses to compute
    anything from fewer than ``window + 1`` points -- so this is the same
    "insufficient" answer those already give a short series, extended to a
    long-stale one. Unknown is not zero: an empty series says nothing, rather
    than a realised-volatility baseline computed off a market that moved on
    without it.
    """
    if at is None:
        return []
    if (now - at).total_seconds() > max_age_s:
        return []
    return closes


def _age_now(snap: ChainSnapshot, now: dt.datetime) -> float:
    """A retained book's age at ``now``: its age at ingest plus time since.

    ``ChainSnapshot.data_age_s`` is fixed when the book is received. A book
    that is kept -- as the chosen snapshot while fetches fail, or in the short
    history the mark back-fill reads -- keeps ageing, and every consumer that
    judges it by age has to be told so. Never smaller than the ingest-time age,
    so a clock that went backwards cannot make a book look fresher.
    """
    base = float(snap.data_age_s)
    try:
        since = (now - snap.ingest_ts).total_seconds()
    except (TypeError, AttributeError):
        return base
    return base + max(0.0, since)


SPOT_FREEZE_LIMIT_S = 1800.0
"""How long a chain snapshot may go un-replaced before its spot is withheld
from the learning trail (:func:`_spot_for_settle`).

Generous past the ordinary ~900s Cboe delay -- this is not about the routine
delay, which stays unaddressed here (it would need the learning loop's own
300s trail tolerance to widen, and that file is outside this change) -- so it
only catches an actual freeze or outage: measured, the 2026-09-23 03:42:33Z
Cboe freeze.
"""


def _spot_for_settle(last_snapshot, now: dt.datetime) -> float | None:
    """The spot to hand the learning loop's trail, or ``None`` when it is frozen.

    ``engine.last_snapshot`` is replaced only on a real fetch (``engine.py``),
    so during a chain outage or vendor freeze it is the SAME object, cycle
    after cycle, growing older than its own ``data_age_s`` says. Passing its
    ``.spot`` unchanged stamps a frozen reading against the CURRENT wall
    clock in the learning trail (``LearningLoop._remember_spot``) -- a real
    price answering the wrong instant, which is exactly what
    ``LearningLoop._spot_at``'s own tolerance exists to catch, except this
    happened before the trail was even built. ``settle``'s ``spot`` parameter
    already accepts ``None`` for precisely this "unknown, not zero" case.
    """
    if last_snapshot is None:
        return None
    if _age_now(last_snapshot, now) > SPOT_FREEZE_LIMIT_S:
        return None
    return last_snapshot.spot


def _record_quote_spot(rotation, quote, at: dt.datetime) -> None:
    """Note the dashboard's stockanalysis quote into the spot consensus, aged.

    It was noted as ``note("stockanalysis", q.last, at)`` -- stamped with the
    CYCLE's clock whatever the price's own age. `is_stale` lets an extended
    print through up to an hour old, and a price with no timestamp at all
    through whenever the vendor names no session, so both entered the consensus
    as zero-age readings against `MAX_READING_AGE_S` of 300s. That consensus
    vetoes or permits the mark correction and is on the dashboard.

    Now each reading carries the only age there is evidence for:

    * an extended print is stamped with its own ``extended_at``, so the
      rotation's freshness window ages it out exactly as it does every other
      source -- a 55-minute-old print never votes, a 40-second-old one does;
      a print with no timestamp has no age, and is not noted;
    * a price with no extended print is the vendor's regular-session price.
      It is noted, stamped with the moment it was fetched, only while the
      exchange's regular session is open -- the case measured live
      2026-09-23, `realtime_sources` ['pyth', 'stockanalysis'], where it is
      the second opinion the correction needs and dropping it would switch the
      correction off. Outside the session it is a closing price of unknown
      age, and it is not noted.

    Never raises: this runs inside the cycle's spot stage.
    """
    if rotation is None or quote is None:
        return
    try:
        if quote.extended is not None:
            stamp = quote.extended_at
            if stamp is None or quote.is_stale:
                return
            rotation.note("stockanalysis", quote.extended, stamp)
            return
        fetched = quote.fetched_at or at
        local = fetched.astimezone(ET)
        session = session_for(local.date())
        if session is None or not (session.open <= local < session.close):
            return
        rotation.note("stockanalysis", quote.close, fetched)
    except Exception:
        log.exception("the stockanalysis quote could not be noted as a spot "
                      "reading; the consensus goes on without it")


WATCHDOG_TIMEOUT_S = 300.0
"""The watchdog's floor: five minutes without a completed cycle is a stall."""

WATCHDOG_CYCLES = 3
"""...or three cadences, whichever is longer.

The timeout was a fixed 300s while `cycle_seconds` is accepted up to 3,600
(`config_table` BOUNDS). The healthy gap between two beats is one cycle's work
plus the sleep to the next, so at a cadence of 300s or more every healthy
cycle was declared a stall: an ERROR, a forced restart, backoff, the reconcile
flag cleared, and the stall counters filled with false alarms that hid real
ones.
"""


def watchdog_timeout_s(config: Mapping) -> float:
    """How long the loop may go without a beat before it is called stalled."""
    try:
        cadence = float(config.get("cycle_seconds", 0.0))
    except (TypeError, ValueError):
        cadence = 0.0
    return max(WATCHDOG_TIMEOUT_S, WATCHDOG_CYCLES * cadence)


DEFAULT_LOG_MAX_BYTES = 100_000_000
"""CONSOLE-RELIABILITY (13 Nov 2026): one rotated segment. Generous -- a small fraction
of real disk headroom -- so the file's own "multi-outage liveness record" purpose
(see :func:`configure_logging`'s own docstring) survives in substance, just bounded."""
DEFAULT_LOG_BACKUP_COUNT = 20
"""Kept segments beyond the live one: ``DEFAULT_LOG_MAX_BYTES`` times this is the real
disk ceiling (~2GB), still a small fraction of real headroom, and enough history to
span several outages, not just the most recent one."""


def configure_logging(level: int = logging.INFO, *, log_path: Path | None = None,
                      max_bytes: int = DEFAULT_LOG_MAX_BYTES,
                      backup_count: int = DEFAULT_LOG_BACKUP_COUNT) -> None:
    """Stamp the log in Eastern, like every other time in this system.

    The default stamps the machine's local zone. On a CDT machine that put
    ``08:21`` beside a cycle summary reading ``09:21`` -- the same instant, an
    hour apart, on adjacent lines -- and it cost real minutes to diagnose a log
    that had "stopped" and was perfectly current.

    The standing rule is that the market's clock is Eastern and never the
    machine's, and the log is where that rule is read most often.

    CONSOLE-RELIABILITY (13 Nov 2026): ``log_path``, when given, adds a bounded
    ``RotatingFileHandler`` at that path ALONGSIDE the console handler
    ``logging.basicConfig`` already installs -- never in place of it, since an
    orchestration script under the research tree and a real test
    (``tests/test_llm_gate_secrets.py``) both depend on console output surviving this
    call. ``log_path=None`` (the default) adds no file handler at all, byte for byte
    the behavior every existing bare call (``configure_logging()``) already relied on
    -- this function never writes a file unless explicitly asked to.
    """
    logging.basicConfig(
        level=level,
        format="%(asctime)s ET %(levelname)-7s %(message)s",
        # The DATE, not just the time. launchd appends this file across every
        # restart and never truncates it, so it is the only durable,
        # append-only, multi-outage liveness record this system has -- 127
        # "resuming after a previous run" markers are in the live copy already,
        # one per process since the service was installed. Every one of them was
        # unreadable as history because the stamp was time-of-day only: the head
        # of the file said 13:57:58 and the tail said 17:59:32, with no way to
        # tell which day either belonged to, or how many days lay between them.
        #
        # Nothing parses this format (checked across src/, tests/ and
        # scripts/), it costs one line and no schema change, and it is the only
        # part of "work out what we missed while the bot was down" that works
        # on day one rather than after a migration.
        datefmt="%Y-%m-%d %H:%M:%S",
        force=True,
    )
    logging.Formatter.converter = lambda *_: dt.datetime.now(ET).timetuple()
    if log_path is not None:
        # `RotatingFileHandler` does not create its own parent directory -- it raises
        # `FileNotFoundError` instead, confirmed by a real test failure while building
        # this. `service.py`'s own plist-rendering code already creates this exact
        # kind of directory the same way (`logs.mkdir(parents=True, exist_ok=True)`).
        Path(log_path).parent.mkdir(parents=True, exist_ok=True)
        handler = logging.handlers.RotatingFileHandler(
            log_path, maxBytes=max_bytes, backupCount=backup_count, encoding="utf-8")
        handler.setLevel(level)
        handler.setFormatter(logging.Formatter(
            fmt="%(asctime)s ET %(levelname)-7s %(message)s", datefmt="%Y-%m-%d %H:%M:%S"))
        logging.getLogger().addHandler(handler)


CHAIN_GROUP = "option_chain"
"""The capability-ladder group ``webull_chain`` sits in, alone.

Design ``docs/audit/DESIGN-webull-only-2026-09-27.md`` §0 (the operator's
2026-09-27 decision): Cboe, Nasdaq and Yahoo's option chains are removed
entirely, so ``webull_chain`` is now this group's only member, registered
unconditionally by ``_register_sources`` below. A one-member group behaves
exactly like an ungrouped source -- ``group_members``/``critical_dead``
already read "no other member registered" that way (health.py) -- so keeping
the group costs nothing and leaves a production caller on the group-rule
code rather than the "built, tested and never called" defect (design §2.2,
§3.4).
"""


WEBULL_CHAIN_EXPECTED_GAP_S = 60.0
"""The cadence ``webull_chain`` health is judged against -- the live value, deliberately kept
as-is by this fix, not the measured one (M2-MEASURED, 8 Nov 2026; audit 2026-11-07 section 3.9).

Design §3.1: with Cboe gone, ``webull_chain`` is the only critical chain source, so this
number alone decides how fast a breaker-open outage (which records nothing -- a
``SourceNotDue`` attempt is neither a success nor a failure) reaches DEGRADED (2x, health.py)
and DEAD (5x). The old value, 900.0, was the SANDBOX's delayed cadence and would let such an
outage run 75 minutes before DEAD (design F7) -- with no other source left to cover for it,
that is 75 minutes of silent no-book cycles read as merely "unknown".

**Design gate M2 is now closed, but the number is not swapped in.** :func:`_measured_webull_
chain_gap_s` computes the real p90 of in-session ``chain_summary.data_age_s`` (``source=
'webull_chain' AND age_is_measured=1``) at every boot and LOGS it (see the boot line this
fix adds), so this is no longer "untracked in current status docs" as the audit found it.
Measured once, by hand, against this host's database, read-only at 2026-11-08T02:42 EST
(6,143 total rows; 6,025 in-session after filtering through
``market_calendar.session_for``/``Session.contains``):
in-session p50=5s, p90=**7s**, p95=8s, p99=10s -- confirming the audit's own cited
p50=5s/p90=8s/p99=876s figure came from the UNFILTERED 6,143 rows (dominated at the tail by
overnight/weekend gaps where the loop polls at ``closed_chain_poll_s``, not by anything that
happens during a session).

**Why this constant stays at 60.0 rather than becoming 7.0, deliberately, not an oversight:**
:data:`WEBULL_ENTRY_MAX_AGE_S` is defined as ``5 * WEBULL_CHAIN_EXPECTED_GAP_S`` (=300.0) and
that 5x relationship is locked by a real test
(``test_the_only_real_time_source_was_gated_on_a_delayed_feeds_twenty_minutes``, C11) for a
real reason -- entry freshness must never license a book the ladder has already marked DEAD.
Swapping this constant to the measured 7s would silently tighten the ladder's own DEAD horizon
roughly 8x (60s -> 7s, so 300s -> 35s) and, unless ``WEBULL_ENTRY_MAX_AGE_S`` were lowered to
match in the SAME change, would detach that invariant from reality: entries could still be
licensed against a book up to 300s old while the ladder itself calls it DEAD at 35s -- the
exact failure mode C11 exists to prevent. That is a live entry-gate sensitivity change with
real trading consequences (far more frequent DEGRADED/DEAD flips on ordinary jitter), not a
reporting fix, and this audit-driven bug-fix pass does not carry authorization for it. The
measurement is surfaced, loudly, at every boot instead -- an operator who wants to act on the
7s/300s gap now has the real number in front of them and can choose to tighten both constants
together, deliberately, the same way every other live-risk-relevant dial in this repo gets
changed (CLAUDE.md section 4's dated, operator-approved overrides), not as a side effect of
closing an audit finding.
"""

_WEBULL_GAP_MIN_ROWS = 30
"""Design gate M2's own stated floor: at least this many in-session samples before a measured
p90 is trusted over :data:`WEBULL_CHAIN_EXPECTED_GAP_S`'s fallback. Matches the sample-floor
philosophy CLAUDE.md section 5 states everywhere else in this repo (a statistic below the floor
is insufficient, never a finding) -- applied here to a health threshold rather than a trading
edge, but the same reasoning: a p90 computed from a handful of rows is noise, not a measurement.
"""


def _measured_webull_chain_gap_s(conn, *, fallback: float = WEBULL_CHAIN_EXPECTED_GAP_S,
                                 min_rows: int = _WEBULL_GAP_MIN_ROWS) -> tuple[float, str]:
    """The real, in-session p90 of ``webull_chain``'s own measured content age, read fresh
    from this host's ``chain_summary`` table every boot -- never a value re-derived from memory
    or frozen at the moment this fix was written (M2-MEASURED, 8 Nov 2026).

    Returns ``(value, source)`` where ``source`` is ``"measured (in-session p90, N rows)"`` or
    ``"fallback (fewer than {min_rows} in-session rows)"`` / ``"fallback (query failed: ...)"``
    -- named so the boot log can say which one actually governs, the same honesty every other
    provisional-vs-measured value in this repo is held to.

    Reads only rows this process already trusts as a real measurement
    (``age_is_measured = 1`` -- a row with an *assumed* delay, written while the chain was
    closed or unreachable, must never be counted as a real cadence sample), and only rows that
    fall inside that trading day's regular session (``market_calendar.session_for`` /
    ``Session.contains``), per design gate M2's own "in-session" requirement -- an overnight or
    weekend gap is real data about the loop's closed-market poll cadence, not about how fast a
    live session actually refreshes.

    Never raises: a boot must not fail because a health measurement could not be computed. Any
    exception, or too few qualifying rows, returns ``fallback`` and says why.
    """
    try:
        rows = conn.execute(
            "SELECT snapshot_ts, data_age_s FROM chain_summary "
            "WHERE source = ? AND age_is_measured = 1",
            (WEBULL_CHAIN_SOURCE_NAME,)).fetchall()
    except Exception as exc:
        return fallback, f"fallback (query failed: {type(exc).__name__})"

    ages: list[float] = []
    for snapshot_ts, age in rows:
        try:
            ts = dt.datetime.fromisoformat(snapshot_ts)
        except (TypeError, ValueError):
            continue
        if ts.tzinfo is None:
            ts = ts.replace(tzinfo=dt.UTC)
        ts_et = ts.astimezone(ET)
        session = session_for(ts_et.date())
        if session is not None and session.contains(ts_et) and age is not None:
            ages.append(float(age))

    if len(ages) < min_rows:
        return fallback, f"fallback (fewer than {min_rows} in-session rows; found {len(ages)})"

    ages.sort()
    # `statistics.quantiles(..., n=100)` returns 99 cut points dividing the data into 100
    # equal-probability groups; index 89 is the 90th -- i.e. the p90.
    p90 = statistics.quantiles(ages, n=100, method="inclusive")[89]
    return float(p90), f"measured (in-session p90, {len(ages)} rows)"


def _report_webull_chain_measured_gap(conn) -> None:
    """Boot line closing design gate M2 (audit 2026-11-07 section 3.9): names the real
    measured in-session p90 next to the constant actually in force, every boot, so the gap
    between them is visible rather than silently sitting in an unread database table. Never
    raises: this runs in ``build``.
    """
    try:
        measured, source = _measured_webull_chain_gap_s(conn)
        log.info(
            "webull_chain health gate: using expected_gap_s=%.1fs (module constant, "
            "unchanged by design); %s gives %.1fs -- see WEBULL_CHAIN_EXPECTED_GAP_S's own "
            "docstring for why the two are kept apart",
            WEBULL_CHAIN_EXPECTED_GAP_S, source, measured)
    except Exception:
        log.exception("webull_chain health gate: could not report the measured gap; the "
                      "live gate itself is unaffected")

WEBULL_ENTRY_MAX_AGE_S = 300.0
"""The D3 clamp (design §3.1, §9-D3; operator-approved 2026-09-27): the most a
chain's own age may be and still license a NEW entry, whatever a settings row
asks for.

Applied in :func:`build`, after the settings overlay, as
``min(configured, this)`` -- a CEILING, never a setting, on the same
principle as :data:`tbot.config.PROD_CEILINGS`: a ``min`` can only lower the
bound, so a shared settings row can no longer loosen entry freshness on this
host the way it did before this clamp existed. Design F21: this host's
``max_chain_staleness_s`` came from a seeded row of 1200 -- the same as the
code default -- and even a code-default change alone would not have reached
it; only a clamp applied after the overlay can.

300.0 because it is the same horizon at which the capability ladder already
reads a Webull-only book DEAD: ``5 * WEBULL_CHAIN_EXPECTED_GAP_S``. No entry
may ever be licensed against a book the ladder itself has already stopped
trusting for anything new
(``test_the_only_real_time_source_was_gated_on_a_delayed_feeds_twenty_
minutes``, C11, locks the relationship, not just the number).
"""


def _register_sources(registry: SourceRegistry, env: Mapping[str, str] | None = None
                      ) -> None:
    """Register every source. ``webull_chain`` is unconditional, critical, alone.

    **Why unconditional.** Design §3.1: before this design, an unarmed
    ``webull_chain`` was never registered at all, so its health stayed
    UNKNOWN forever -- neither dead nor impaired (health.py). With Cboe gone
    that would let an armed-but-unbuilt host read "all observed sources
    healthy" with NO option book at all. Registering it here regardless of
    arming, together with ``_webull_chain`` (below) recording a real FAILURE
    rather than raising ``SourceNotDue`` while unarmed, makes "no reader was
    ever built" show up as a dead critical source and correctly pin the
    ladder at L2 -- CLAUDE.md §7, "stale data is always visibly stale,"
    applies just as much to "no data at all".

    **Why `yahoo_chain` (kept for every OTHER source, i.e. news) is still
    read as critical-but-disabled rather than dropped from the registry.**
    This was the reason the bot could not open a position at all, once:
    Yahoo publishes a blanket `User-agent: * / Disallow: /`, the standing
    rule disables it by default, and a disabled-but-still-"critical" entry
    with `critical=spec.critical and spec.enabled` reads as never critical --
    so the registry never reports it dead. The ladder was working exactly as
    designed on an input that was wrong: **a source we chose not to use is
    not evidence that the system is degraded.** Its absence is a decision,
    not a failure, and a health signal must only carry things that could have
    gone otherwise.

    That is a DIFFERENT claim from ``webull_chain``'s: choosing not to call a
    source we still have alternatives for is a decision; having no option
    source at all, once Webull is the only one, is a degraded system, and
    "unused" and "absent" are no longer distinguishable outcomes for it. So
    ``webull_chain`` gets the opposite treatment from every disabled news
    spec, deliberately.
    """
    for spec in NEWS_SOURCES:
        registry.register(spec.name,
                          critical=spec.critical and spec.enabled,
                          expected_gap_s=spec.expected_gap_s, sparse=spec.sparse,
                          group=None)
    registry.register(WEBULL_CHAIN_SOURCE_NAME, critical=True,
                      expected_gap_s=WEBULL_CHAIN_EXPECTED_GAP_S, sparse=False,
                      group=CHAIN_GROUP)


def _build_cadence(config: dict, registry: SourceRegistry, dashboard, conn, *,
                   read_only: bool) -> CadenceMonitor:
    """The host-cadence monitor, its ladder row and its boot lines (CADENCE-GUARD).

    The row is critical: a loop that is not turning is the one failure every other
    source's freshness check is blind to. Its status is the class of the gap each
    cycle's start closes (``CadenceSource``), so the ladder reads it exactly as it
    reads a feed. The monitor is seeded from the ledger -- the previous process's
    last cycle instant and its recent gaps -- so a restart in the middle of a
    session is a recorded gap and the page's notice survives it.

    The power read at boot is one synchronous ``pmset`` with a 2 s timeout, skipped
    for a reporting process; on battery it is logged once at WARNING, with the
    reason it matters. Never raises.
    """
    monitor = CadenceMonitor(config)
    registry.sources[HOST_CADENCE_SOURCE_NAME] = CadenceSource(
        name=HOST_CADENCE_SOURCE_NAME, critical=True,
        expected_gap_s=monitor.th.period_s, sparse=False, group=None,
        monitor=monitor)
    dashboard.cadence = monitor
    try:
        if conn is not None:
            monitor.seed(last_cycle_instant(conn), host_gaps(conn, limit=5))
    except Exception:
        log.exception("the previous process's cadence could not be read; the first "
                      "cycle is measured against nothing")
    th = monitor.th
    log.info("host cadence guard: a cycle is expected every %.0fs; a gap over %.0fs "
             "is LATE (the ladder reads the host_cadence source degraded), %.0fs or more "
             "stops new entries for that cycle (dead, critical) and %.0fs or more inside "
             "the session is ASLEEP. Visibility and recording only; it changes no entry "
             "rule, no exit rule and no price.",
             th.period_s, th.late_after_s, th.act_after_s, th.asleep_after_s)
    if not read_only:
        try:
            power = monitor.power.refresh_now()
            if power.on_battery:
                charge = "" if power.charge_pct is None else f" at {power.charge_pct}%"
                if power.lid == "closed":
                    charge += ", lid closed"
                log.warning(
                    "host power: ON BATTERY%s. A closed lid on battery puts this Mac to "
                    "sleep whatever caffeinate is running, and a sleeping host runs no "
                    "cycle (6 of the 10 sessions to 16 Oct 2026). Plug in, or keep the "
                    "lid open; the bot cannot override this.", charge)
            else:
                log.info("host power: %s%s", power.state,
                         "" if power.charge_pct is None else f" ({power.charge_pct}%)")
        except Exception:
            log.exception("the host power state could not be read at boot")
    return monitor


def publish_view(state, snapshot, clusters, *, config: dict,
                 confidence_ceiling: float = 1.0):
    """Read one snapshot completely, once, and publish it.

    Two callers, one implementation, deliberately. The proposer reads the view
    to decide, and the Strategy Lab reads the same object so that the difference
    between two books is their rules and not their arithmetic. A second
    construction would make the lab stop being an experiment.

    The router's cross-check is passed through here and nowhere else.
    ``assess_data`` has always accepted these two arguments and nothing ever
    supplied them, so the agreement term sat at its single-source default of
    0.85 forever while two sources sat there agreeing to $0.000.

    The capability level caps news confidence: at L3 the ceiling is 0.75,
    exactly the act threshold, so a reduced bot needs everything else perfect
    before it acts at all.
    """
    selection = state.chain_router.last if state.chain_router else None
    agreement = selection.agreement if selection else None
    # The same corroboration the exit path computes, from the same rotation,
    # by the same call -- one computer of the decision, not two. `get_marks`
    # was asking `spot_rotation.gap_against(live, now)` and the view was
    # getting nothing, so `build_view` took its documented "caller that passes
    # nothing" path: 0 of ~4,500 marks shifted, `entry_cost` back on the stale
    # recorded cost, the gamma regime struck at the book's 900-second spot --
    # and `refused_because` reporting "the live spot is uncorroborated" on
    # cycles where two sources agreed to a nickel.
    #
    # `correction_spot` rather than `underlying_last`, for the reason spelled
    # out at the exit path: Cboe ships an underlying exactly as delayed as its
    # own book, so correcting towards it would be correcting a number towards
    # itself.
    now_ = dt.datetime.now(dt.UTC)
    disagreement = None
    if state.spot_rotation is not None:
        try:
            disagreement = state.spot_rotation.gap_against(
                snapshot.correction_spot, now_)
        except Exception:
            # A rotation that cannot answer must not be able to stop the cycle.
            # None is the honest answer and it is the conservative one: the
            # correction is refused rather than applied uncorroborated.
            log.exception("the spot rotation could not be asked for a gap")
    view = build_view(
        snapshot, clusters,
        max_dte=config.get("max_dte", 45),
        chart=state.regime,
        daily_closes=state.daily_closes,
        confidence_ceiling=confidence_ceiling,
        cross_source_error=agreement.error if agreement else None,
        sources_agreeing=selection.sources_agreeing if selection else 1,
        spot_disagreement=disagreement,
        correction_now=now_,
        # The band the engine may actually buy, read from the SAME config keys
        # `_candidate_universe` passes to the funnel rather than copied as
        # literals. The data score's greek term is measured over it (PRD T6);
        # without this the panel and the engine would score two different
        # books the moment an operator tuned a delta floor.
        band=TradeableBand.from_config(config),
        earnings_mode=earnings_blackout_mode(config),
        # SENSITIVITY-1102 (2026-11-02, paper only): which of the three
        # fallback paths is tried first, read from the same config the rest
        # of this call already reads rather than defaulted a second place.
        news_cluster_enabled=config.get("news_cluster_enabled", True),
    )
    state.market_view = view
    return view


def describe_empty_universe(*, near: int, affordable: int, quoted: int,
                            cap: float, config: dict, cost_gated: int = 0) -> str:
    """Name the filter that actually emptied the candidate list.

    "Why not trading" is the one panel whose entire job is naming the true
    constraint, and it was naming the wrong one: a flat "no contract at or under
    $X" whatever the cause. Measured at the 2026-09-08 open, on the chain the
    bot was holding, there were 115 contracts in the window and **51 under the
    cap** -- affordability was not binding at all. The liquidity gate and the
    volume filter had removed the rest, and the message sent the reader to the
    single constraint that was fine.

    On this panel that is worse than saying nothing, because it is specific,
    plausible and wrong.

    A function rather than an expression inline, so the wording can be tested
    without standing up a proposer and a chain.
    """
    if near == 0:
        return (f"no contract near spot with volume in the "
                f"{config.get('max_dte', 45)}-day window")
    if affordable == 0:
        return f"{near} contracts near spot, none at or under ${cap:,.0f}"
    if quoted == 0:
        return f"{affordable} affordable, none with a usable quote"
    if cost_gated:
        # Liquid, in the band, and removed by R6's friction line alone: said as that, not as
        # a liquidity refusal, which would be specific, plausible and wrong.
        from tbot.risk.cost_gate import friction_ceiling

        return (f"{cost_gated} affordable, liquid, in-band contracts, every one refused by "
                f"the cost gate: {friction_ceiling(config).describe()}")
    return (f"{quoted} affordable and quoted, none passing the liquidity gate "
            f"(min premium ${config['min_premium']:.2f}, max spread "
            f"{config['max_spread_fraction']:.0%}, min open interest "
            f"{config.get('min_open_interest', 0)})")
PROMPT_SCRUBBED_ENV: tuple[str, ...] = (
    "ALPACA_API_KEY", "ALPACA_API_SECRET",
    "SUPABASE_SERVICE_KEY", "SUPABASE_DB_URL",
    # The venue this desk trades at, and its market-data pair. These were
    # missing while the comment at the call site said "every configured
    # credential is scrubbed".
    "WEBULL_APP_KEY", "WEBULL_APP_SECRET", "WEBULL_ACCOUNT_ID",
    "WEBULL_APP_KEY_PAPER", "WEBULL_APP_SECRET_PAPER", "WEBULL_ACCOUNT_ID_PAPER",
    "WEBULL_DATA_APP_KEY", "WEBULL_DATA_APP_SECRET",
)
"""Environment variables whose VALUES are scrubbed from every model prompt."""

_CREDENTIAL_PREFIXES = ("WEBULL_", "ALPACA_", "HOOD_", "ROBINHOOD_")
_CREDENTIAL_WORDS = ("KEY", "SECRET", "TOKEN", "PASSWORD", "ACCOUNT")
_MIN_SCRUBBED_LEN = 6
"""A shorter value is not a credential, and scrubbing it -- a region code like
``us`` -- out of every prompt would mangle the text the model is asked about."""


def _prompt_secrets(environ: Mapping[str, str], api_key: str) -> tuple[str, ...]:
    """Every credential value in ``environ``, for the exact-value prompt scrub.

    The named list, plus any variable under a venue's prefix whose name says it
    is a credential, so a venue credential added later is scrubbed without
    anyone remembering this list. Every prompt is public: free tiers train on
    their inputs.
    """
    names = set(PROMPT_SCRUBBED_ENV)
    names.update(n for n in environ
                 if n.startswith(_CREDENTIAL_PREFIXES)
                 and any(w in n for w in _CREDENTIAL_WORDS))
    out: list[str] = []
    for value in [*(environ.get(n) for n in sorted(names)), api_key]:
        for v in (value, (value or "").strip()):
            if v and len(v) >= _MIN_SCRUBBED_LEN and v not in out:
                out.append(v)
    return tuple(out)


def _build_agents(config: dict, env: Mapping[str, str] | None = None
                  ) -> tuple[AgentPanel | None, list]:
    """Assemble the model layer, or return nothing and say why.

    This function is the whole point of the change it arrived with. Every piece
    below -- the ledger, the router, the client, the panel -- was written,
    tested and had **no caller**: forty-one passing tests and not one line in
    ``build``. A component that is built, tested and never called is not a
    feature, so the call path now starts here and is traced in
    ``tests/test_app.py``.

    Returns ``(panel, closers)``. ``None`` when the layer is switched off or has
    no key, which is a supported configuration rather than an error: the
    deterministic path is the floor and it does not need a model.

    ``env`` is the environment ``build`` was given (``None``: the process's own,
    which is what the service passes). The key and the prompt scrub list are
    read from it and from nowhere else: a scratch build handed a blank env used
    to find the operator's OpenRouter key in ``os.environ`` (filled from
    ``.env`` by ``load_dotenv``) and fetched the live model list (AC-1, C2-F3).
    """
    if not config.get("llm_enabled", True):
        log.info("agent layer disabled by config; the deterministic path decides")
        return None, []
    env = os.environ if env is None else env
    api_key = str(env.get("OPENROUTER_API_KEY", "") or "").strip()
    if not api_key:
        log.info("no OPENROUTER_API_KEY; the agent layer stays off and the "
                 "deterministic path decides")
        return None, []

    ledger = QuotaLedger(Path(config["data_dir"]) / "llm_quota.sqlite3",
                         quotas=DEFAULT_QUOTAS)
    # The roster is fetched from OpenRouter at startup, off the trading loop.
    # The seed is a measurement dated 2026-09-08 and nothing more: on that day
    # zero of the five models the router previously shipped with produced a
    # usable answer, and two of them no longer existed.
    catalog = ModelCatalog(api_key=api_key, seed=list(DEFAULT_MODELS),
                           timeout_s=float(config["llm_timeout_s"]))
    catalog.refresh(dt.datetime.now(dt.UTC))
    status = catalog.status(dt.datetime.now(dt.UTC))
    log.info("free model roster: %d models, %s", status["count"],
             "live from OpenRouter" if status["live"]
             else f"seed only ({status['error']})")

    router = FreeFirstRouter(
        ledger=ledger,
        models=list(catalog.models),
        spend_ceiling_usd=float(config["llm_spend_ceiling_usd"]),
        # Off, not last. The operator asked for free models only, and the
        # ceiling exists so that a switch flipped later still cannot run away.
        allow_paid=False,
    )
    # The old layer is built with a gate that refuses everything. Every request
    # now passes a gate, the gate is a required argument, and this construction
    # site may only ever hold `DenyAll`: the live gate belongs to the sidecar.
    from tbot.llm.gate import DenyAll

    client = OpenRouterClient(
        api_key=api_key,
        gate=DenyAll(),
        timeout_s=float(config["llm_timeout_s"]),
        # Every configured credential is scrubbed from every prompt by exact
        # value as well as by pattern. An Alpaca secret, a Supabase service key
        # and a Webull app key have no recognisable shape, so the patterns
        # alone would miss them. See `_prompt_secrets`.
        secrets=_prompt_secrets(env, api_key),
    )
    panel = AgentPanel(
        router=router,
        call=client.as_callable(need_json=True),
        catalog=catalog,
        max_calls_per_day=int(config["llm_daily_call_cap"]),
        budget_s=float(config["llm_cycle_budget_s"]),
    )
    return panel, [client.close, ledger.close]


def _refresh_agent_catalog(panel, now: dt.datetime) -> None:
    """Keep ``panel.router``'s roster in step with the catalogue it reads.

    ``catalog.refresh`` used to run exactly once, inside ``_build_agents`` at
    boot, and ``FreeFirstRouter`` was handed ``list(catalog.models)`` -- a
    COPY, taken once, that nothing ever reassigned. A model OpenRouter drops
    after boot, or a process that simply outlives ``refresh_interval_s``
    (6h), kept routing to the boot-time roster for the rest of the process's
    life, however long that runs.

    Called every cycle. ``ModelCatalog.refresh`` is itself a no-op, with no
    network call, unless ``due(now)`` -- so this costs nothing on the 6h
    cadence's off-cycles and is cheap even when due: one request already
    budgeted at boot, now repeated on the roster's own schedule instead of
    never again.
    """
    catalog = getattr(panel, "catalog", None)
    router = getattr(panel, "router", None)
    if catalog is None or router is None:
        return
    catalog.refresh(now)
    router.models = list(catalog.models)


def _agent_read(panel, cluster, direction: str, now: dt.datetime,
                ceiling: float, context: dict) -> tuple[bool, dict]:
    """Ask the model about the strongest cluster. Returns ``(veto, record)``.

    **The model may remove a thesis and may never originate one.** That is the
    only wiring this layer is entitled to at the moment, and the reason is the
    sample floor: nothing in this repository has yet graded a single model call
    against an outcome, and thirty observations is the minimum before a
    statistic is a finding rather than a story. Letting an ungraded classifier
    supply a direction would be adapting on a sample of zero.

    So agreement changes nothing, disagreement drops the news thesis, and every
    verdict is recorded on the intent. That record is how the thirty
    observations get collected; until they exist, this can only ever make the
    bot trade less, which is the safe direction for an unmeasured input.

    A degraded panel, an unclear answer and a REVIEW sentinel all leave the
    deterministic read exactly as it was. Absence of a model is not evidence
    against a cluster, and the trading loop never waits on one.
    """
    result = panel.evaluate(cluster, now, ceiling=ceiling, context=context)
    record = {
        "direction": str(result.direction),
        "confidence": round(result.confidence, 3),
        "calls": result.model_calls,
        "degraded": result.degraded,
        "notes": list(result.notes),
    }
    if result.model_calls == 0:
        # No model was reached at all. ``PanelResult.degraded`` is not the test:
        # it is also set when the *panel* stage was unavailable after a
        # successful triage, and the first live run threw away a parsed,
        # high-conviction triage verdict for exactly that reason.
        record["verdict"] = "unavailable"
        return False, record
    verdict_direction = str(result.direction)
    if result.view.needs_review or verdict_direction == "review":
        # A parse failure is never a trade, and it is never a veto either: it
        # says nothing about the cluster, only about the response. Read off
        # ``result.direction`` as well as the triage view, because the panel
        # stage has its own REVIEW path and it is the one that speaks last.
        record["verdict"] = "review"
        return False, record
    if verdict_direction not in ("up", "down"):
        record["verdict"] = "unclear"
        return False, record
    agrees = verdict_direction == direction
    record["verdict"] = "agrees" if agrees else "contradicts"
    log.info("agent read %s: keywords say %s, the model says %s (%d call(s))",
             record["verdict"], direction, verdict_direction, result.model_calls)
    return not agrees, record


def measured_quote_candidates(
    snapshot: ChainSnapshot, *, config: dict, cap: float, asof: dt.date,
    held: Iterable[str] = (), limit: int = MAX_SYMBOLS_PER_REQUEST,
) -> list[str]:
    """Which contracts to ask a stamping source about this cycle.

    **Why there is a choice at all.** The one source in this tree that publishes
    a quote timestamp and a full greek set answers **twenty symbols a request**,
    enforced server-side with an HTTP 417. The live book holds 2,293 contracts,
    which is 115 requests and 26 seconds of a 60-second cycle to cover it all --
    against a repository that has already measured what one slow source does to
    the loop: 8 of 22 cycles took 601 seconds and the dashboard reported the bot
    as not running. So the supplement is a sample, and this function decides
    which sample is worth having.

    Three groups, in order, because they answer different questions:

    1. **Open positions.** An exit is priced every cycle and a position the
       book cannot price drives the capability ladder to L1_FROZEN. These get
       the measured staleness first.
    2. **Contracts the proposer is about to rank.** This is the "contracts
       under consideration" the measured age is for: a freshness claim about
       rows nobody is pricing is a claim about nothing.
    3. **Contracts blocked *only* by something the source did not publish.**
       Nasdaq writes ``--`` for open interest on roughly a quarter of quoted
       rows -- 24.6% of 2,293 measured 2026-09-19, 28.9% on the 2026-09-09
       capture -- and ``open_interest >= min_open_interest`` rejects them on a zero that
       is ours rather than the vendor's. Unknown is not zero, so the honest
       move is to ask rather than to refuse -- and asking is exactly what fills
       the greek gap, since ``usable_for_gex`` needs a non-zero open interest.

    Groups 2 and 3 are **interleaved** rather than concatenated. Measured on
    the live chain there are more than twenty contracts in group 2 alone, so a
    strict ordering would spend every slot on it and group 3 -- the entire
    greek-coverage half of this feature -- would never be asked about once.

    Ranked inside each group by distance from spot and then by symbol, so the
    same book always produces the same request. A sample that moves for no
    reason cannot be compared with yesterday's.
    """
    if limit <= 0 or not snapshot.quotes:
        return []
    spot = snapshot.spot or 0.0
    max_dte = int(config.get("max_dte", 45))
    min_premium = float(config.get("min_premium", 0.0))
    max_spread = float(config.get("max_spread_fraction", 1.0))
    held_set = {str(s) for s in held}

    def near(q) -> tuple[float, str]:
        return (abs(q.strike - spot), q.occ_symbol)

    open_now: list = []
    ranked: list = []
    blocked_by_unknown: list = []
    for q in snapshot.quotes:
        if q.occ_symbol in held_set:
            open_now.append(q)
            continue
        mid = q.mid
        if mid is None or mid <= 0:
            continue
        if not (0 <= q.dte(asof) <= max_dte):
            continue
        if mid < min_premium or mid * 100.0 > cap:
            continue
        frac = q.spread_fraction
        if frac is None or frac > max_spread:
            continue
        if passes_liquidity(q, config):
            ranked.append(q)
        elif not q.open_interest_known:
            # Refused on a zero this code substituted, not on a figure the
            # vendor published. That is the one refusal worth a request.
            blocked_by_unknown.append(q)

    out: list[str] = []
    seen: set[str] = set()

    def take(q) -> bool:
        if q.occ_symbol in seen:
            return False
        seen.add(q.occ_symbol)
        out.append(q.occ_symbol)
        return len(out) >= limit

    for q in sorted(open_now, key=near):
        if take(q):
            return out
    a, b = sorted(ranked, key=near), sorted(blocked_by_unknown, key=near)
    for i in range(max(len(a), len(b))):
        if i < len(a) and take(a[i]):
            return out
        if i < len(b) and take(b[i]):
            return out
    return out


def underlying_age_s(snapshot: ChainSnapshot, state: DashboardState,
                     now: dt.datetime) -> float:
    """How old the spot price is, in seconds. Never an optimistic zero.

    R9 refuses a stale underlying and was handed a literal ``0.0`` at every
    construction site, so its underlying half could not fail whatever the real
    age was. The rule's own docstring measures what it was unable to catch: a
    15-minute-stale quote on a delta-0.50 contract is wrong by about three
    times its entire bid-ask.

    The answer is the snapshot's own age, and that is now true rather than
    convenient. Both chain sources carry a spot that arrived with their quotes:
    Cboe publishes one, and the Nasdaq snapshot re-derives its own from
    put-call parity over the quotes it just returned. So the spot and the book
    it prices are the same instant by construction, and a separate staleness
    term for the underlying would be measuring nothing.

    It was not always so. The Nasdaq path used to be priced off the close of the
    last five-minute bar -- up to eight minutes old with the reader's cache, and
    used for every implied volatility and every greek in the snapshot. See
    ``compute/parity.py`` for the measurement that ended that.

    ``state`` is unused and kept in the signature deliberately: the two
    call sites pass it, and a spot whose provenance ever diverges from the
    quotes again will need it back. Removing it would hide that this is a
    property of how the snapshot is built, not a fact about time.
    """
    return snapshot.data_age_s


# TSLA's median absolute move over one five-minute bar, in dollars. Measured
# 2026-09-16 over 374 bars of the live series: median |close-open| = $0.41,
# against a median bar RANGE of $0.86. The NET move is the right one here --
# a position is opened and closed at two instants, not at the high and the low.
#
# Stated as a constant rather than recomputed per cycle because it is used to
# ORDER candidates, and an ordering is unchanged by a common factor: scaling
# every contract's payoff by the same number leaves the ranking identical. It
# affects the absolute hit-rate figure this function reports, which is why the
# figure is documented as indicative. When the option-book recorder has a month
# of data this becomes a measurement per regime rather than one constant.
_MEDIAN_5M_MOVE = 0.41
_BARS_PER_HOUR = 12.0


def _median_move(hold_hours: float) -> float:
    """Median absolute move of the underlying over ``hold_hours``, in dollars.

    Square-root-of-time from the five-minute measurement. Diffusion scaling is
    an assumption, and it is the conservative one for ranking: it neither
    rewards nor punishes any particular tenor, so the ordering it produces is
    driven by delta and cost -- which are measured per contract -- rather than
    by a guess about how this symbol trends.
    """
    bars = max(hold_hours, 0.0) * _BARS_PER_HOUR
    return _MEDIAN_5M_MOVE * math.sqrt(max(bars, 1e-9))


_REFUSAL_DETAIL_CHARS = REFUSAL_DETAIL_CHARS
"""How much of a refusal sentence survives into the ledger: ``Application._record_refusals``
clips ``detail`` at this, and the refusals panel shows what the ledger kept. A sentence the
operator must read whole is built to fit it with the rule that bound FIRST, so that a clip can
only ever take counts and never the answer. **One value, named once** (S-C3, 20 Nov 2026): it is
``tbot.storage.shadow.REFUSAL_DETAIL_CHARS`` (1,000; it was 400, which cut 72% of the drive's
notes), which the end-of-day review reads as its own ``CLIP_LIMIT``. ``record_rejection``'s natural
key holds ``as_of`` beside the detail, so a longer cut cannot duplicate a row."""


def _no_contract_reason(reading, snapshot: ChainSnapshot, *,
                        priced: list[OptionQuote], offer, budget: float,
                        config: dict | None = None,
                        funnel: DriveFunnel | None = None) -> str:
    """Why the drive fired and `select_contract` returned nothing -- the TRUE
    cause, in the sentence the log carries. Never raises.

    There are four, told apart by what the one selection left behind:

    * **The cost gate refused every contract the budget could pay for**
      (QUICK-PROFIT-2): with ``config`` given and at least one priced contract inside the
      budget at its offered price, the contracts the budget did not refuse were removed
      by R6's friction line, and the sentence names the one the drive would have taken
      and its friction against the ceiling. Before this the same state read as a budget
      refusal.

    * **The book was refused** (captured before the official open). The caller
      used to file the generic "no contract in the nearest expiries is inside
      the lab budget, the delta band..." for this, so a pre-bell book read as a
      budget problem that did not exist (Opus review of DRIVE-EARLY-FOLLOW, K2).
      `book_refusal` is the very function `select_contract` asks first, so when
      it answers, that was the cause, and its sentence is the one in the log.
    * **The offered price refused every contract the band left**: `priced` holds
      them, ranked here as `select_contract` ranks (nearest expiry, then highest
      delta) to name the one it would have chosen. This is what the removed
      second `select_contract` call computed.
    * **Nothing was inside the band**, which until 13 Oct 2026 was a sentence naming the
      lab budget, the delta band, the liquidity gate and a tenor the surface does not call
      rich, whichever of them had emptied the funnel -- and it omitted the decay ceiling,
      the rule that did, on 44 consecutive books. It is now :meth:`DriveFunnel.lead`: the
      FIRST stage at which the survivors reached zero, in the order the selection applies
      them, with the counts at every stage.

    ``funnel`` is :func:`tbot.shadow_learning.compute.opening_drive.drive_funnel` over the same book, built
    from the very stages the selection ran. Given, it also closes the cost-gate and the
    offered-price sentences with the stage-by-stage counts (where they fit the ledger's
    clip). Absent -- the unit tests that hold no book, or a funnel that could not be built --
    the sentences are what they were.
    """
    head = reading.describe()
    try:
        stale = book_refusal(snapshot, reading)
    except Exception:
        log.warning("drive: could not re-check why the book was refused",
                    exc_info=True)
        return (f"{head}, and no contract was selected; the reason could not "
                f"be determined")
    if stale is not None:
        # The book's age as the guard judged it: ingest less capture, which is
        # NOT `snapshot.data_age_s` -- a book that states no age of its own is
        # held to the 900-second floor, so the declared age would read "5s"
        # beside a capture a quarter of an hour old.
        try:
            captured = book_captured_at(snapshot)
            age = (f" (ingested {snapshot.ingest_ts.astimezone(ET):%H:%M:%S} "
                   f"ET, {(snapshot.ingest_ts - captured).total_seconds():.0f}"
                   f"s after the capture)")
        except Exception:
            age = ""
        return f"{head}, and no contract was selected, {stale}{age}"

    usable = funnel if funnel is not None and not funnel.survivors else None
    if funnel is not None and usable is None:
        # The selection returned nothing and the funnel found candidates: the two ran the
        # same stages, so one of them was handed different inputs. Said, not smoothed over.
        log.warning("drive: the selection funnel left %d candidate(s) that the selection "
                    "did not return; the refusal sentence is the generic one",
                    len(funnel.survivors))

    # What is left of the ledger's clip once the drive's own head is written.
    room = _REFUSAL_DETAIL_CHARS - len(head) - len(", and ")

    def closed(cause: str) -> str:
        """``cause`` after the head, and the funnel's counts when they fit the ledger."""
        if usable is None:
            return f"{head}, and {cause}"
        return f"{head}, and {usable.compose(cause, room)}"

    try:
        if priced:
            offers = {q.occ_symbol: offer(q) for q in priced}

            def _over_budget(q) -> bool:
                o = offers[q.occ_symbol]
                return o is not None and (not math.isfinite(o.price)
                                          or o.price * 100.0 > budget)

            within = [q for q in priced if not _over_budget(q)]
            if config is not None and within:
                # Inside the budget and still not selected: the one other hard
                # constraint applied after the price is R6's friction line.
                near = min(q.expiry for q in within)
                top = max((q for q in within if q.expiry == near),
                          key=lambda q: (abs(q.delta), q.occ_symbol))
                o = offers[top.occ_symbol]
                limit = o.price if o is not None else top.ask
                friction = top.round_trip_friction()
                if friction is None:
                    # Unknown is not zero, and it is not a pass: the cost gate cannot judge
                    # a contract with no two-sided market, so none was selected. Said as
                    # the proposer's own sentence for it always was.
                    return (f"{head}, and {top.occ_symbol}'s round-trip friction is "
                            f"unknown (no usable bid/ask spread), so the cost of the "
                            f"trade cannot be measured and no order is placed")
                if friction is not None:
                    gate = cost_gate(friction, limit, config)
                    if not gate.ok:
                        return closed(
                            f"none of the {len(within)} contract(s) inside "
                            f"the drive's ${budget:.2f} budget clears the cost gate: "
                            f"{top.occ_symbol}, the one it would have taken, has "
                            f"${friction:.2f} of round-trip friction against the "
                            f"${gate.friction_ceiling:.2f} the gate admits at a "
                            f"${limit:.2f} premium ({gate.whose}, over a multiple of "
                            f"{gate.multiple:g})")
            # The contract the budget alone kept the drive out of: the one the removed
            # second `select_contract` call (no `offered`) would have returned, which now
            # applies the cost gate on the ask. Ranked from what clears that gate, and
            # from everything priced only when nothing does.
            pool = priced
            if config is not None:
                gated = [q for q in priced if passes_cost_gate(
                    q.round_trip_friction(), q.ask, config)]
                pool = gated or priced
            nearest = min(q.expiry for q in pool)
            blocked = max((q for q in pool if q.expiry == nearest),
                          key=lambda q: (abs(q.delta), q.occ_symbol))
            over = offers[blocked.occ_symbol]
            if over is not None:
                return closed(
                    f"{blocked.occ_symbol}'s {over.basis} limit "
                    f"${over.price * 100.0:.2f} is over the drive's "
                    f"${budget:.2f} budget, with no other contract in the "
                    f"band inside it at the price it would be offered")
    except Exception:
        log.warning("drive: could not name the contract the budget refused",
                    exc_info=True)
    if usable is not None:
        # Nothing priced reached the offered-price test: the selection's own funnel is the
        # whole answer, its binding stage first.
        return f"{head}, and {usable.sentence(room)}"
    return (f"{head}, and no contract in the nearest expiries "
            f"is inside the lab budget, the delta band, the liquidity gate "
            f"and a tenor the surface does not call rich")


def _why_with_cause(reading, line: str) -> str:
    """The drive's own ``why`` with the reason it bought nothing appended, for the page.

    ``line`` is what :func:`_no_contract_reason` returned: ``{head}, and {cause}``. The
    chip on the dashboard shows ``DriveReading.why``, which says why the drive FIRED and
    nothing of why it then bought nothing, so the operator saw "drive up" over an empty
    book of trades and no reason. Bounded at the ledger's own clip.
    """
    prefix = f"{reading.describe()}, and "
    cause = line[len(prefix):] if line.startswith(prefix) else line
    # The CAUSE FIRST (DRIVE-NEXT-BEST round 2). `reading.why` carries the chart sentence, which
    # is long on a fire the chart gate read, and the chip is clipped at the ledger's 400: with
    # the reading first, 30 of 55 firing cycles on the recorded morning ended `; no contract:`
    # and lost the one thing the operator opened the page to read. The cause is built to fit
    # (`_no_contract_reason`), so what the clip takes is the tail of the reading.
    why = f"{cause}; {reading.why}"
    if len(why) <= _REFUSAL_DETAIL_CHARS:
        return why
    return why[:_REFUSAL_DETAIL_CHARS - 1] + "…"


def _log_chart_verdict(reading) -> None:
    """One INFO line for a drive read that asked the five-minute chart (CHART-GATE).

    Written whatever the mode: in ``record`` mode this line, the order's ``meta.drive.chart`` and
    the drive log row are how the verdict is graded afterwards, so a read the drive then did not
    act on (a blocked re-fire, a refusal further down) leaves a trace too. Never raises: it runs
    on the proposer's path and a logging fault must not cost the cycle.
    """
    try:
        v = reading.chart

        def fmt(x, spec: str) -> str:
            return "-" if x is None else format(x, spec)

        newest = "-" if v.newest_ts is None else f"{v.newest_ts.astimezone(ET):%a-%H:%M}"
        log.info(
            "chart_gate: mode=%s state=%s dir=%s failed=%s source=%s interval=%s bars=%d "
            "newest=%s closed_age_s=%s hist=%s prev=%s close=%s ema=%s rsi=%s fires=%d at=%s",
            v.mode, v.state, v.direction, ",".join(v.failed) or "-", v.source or "-", v.interval,
            v.bars, newest, fmt(v.closed_age_s, ".0f"), fmt(v.macd_hist, "+.4f"),
            fmt(v.macd_hist_prev, "+.4f"), fmt(v.close, ".2f"), fmt(v.ema, ".2f"),
            fmt(v.rsi, ".1f"), int(bool(reading.fires)), f"{reading.at:%H:%M:%S}")
    except Exception:
        log.debug("chart verdict line not written", exc_info=True)


def _log_trend_reading(reading) -> None:
    """One INFO line for a drive read that computed ADX (TREND-STRENGTH, record-only).

    Mirrors :func:`_log_chart_verdict`: ``reading.trend`` gates no fire and chooses no
    direction, but was computed and discarded every cycle with no trace anywhere a later
    study could read -- confirmed 5 Nov 2026 while reconstructing it retroactively from raw
    bars for ``docs/audit/research/trend-volume-frozen-test-2026-11-05.md``. This line is the
    fix: a future study can read the log instead of rebuilding ADX from the bar archive.
    Never raises: it runs on the proposer's path and a logging fault must not cost the cycle.
    """
    try:
        t = reading.trend
        log.info(
            "trend_strength: adx=%.1f period=%d bars=%d newest=%s fires=%d at=%s",
            t.adx, t.period, t.bars, f"{t.newest_ts.astimezone(ET):%a-%H:%M}",
            int(bool(reading.fires)), f"{reading.at:%H:%M:%S}")
    except Exception:
        log.debug("trend strength line not written", exc_info=True)


def _stage_rich_lifted(
    state: DashboardState, *, funnel: DriveFunnel | None, result: CycleResult,
    snapshot: ChainSnapshot, config: dict, vols, surface, view, asof: dt.date,
    now: dt.datetime, budget: float, confidence: float,
) -> None:
    """RECORD-ONLY: stage the contracts the rich-expiry skip alone kept the drive out of.

    LEARN-RICH-SHADOW (14 Oct 2026). The forward shadow loop records the intents the proposer
    produced, so on a cycle where the drive fired and the skip removed every contract it
    recorded nothing, and the question "do contracts that read rich lose more on a one-hour
    scalp" could not be answered while the filter hid them. This takes the funnel's own
    ``rich_alone`` set (the contracts that passed every other stage), ranks it as the drive
    ranks, prices each at the limit the drive would have offered (``reprice`` then
    ``entry_limit`` under the drive's own budget, the lines the real pick goes through just
    below), and parks the top few on ``state.rich_lifted`` for ``Application.
    _record_shadow_loop`` to write after the tick.

    It builds no ``OrderIntent``, returns nothing the proposer reads, and never raises: it is
    called after the refusal sentence and the chip are already built, and the only thing it
    touches is the one record-only attribute it sets. A drive that did NOT fire, a book that
    was refused whole (no funnel) and a selection that did return a contract never reach it.
    """
    try:
        if not bool(config.get("shadow_rich_lifted_enabled", True)):
            return
        # The selection returned nothing, so the funnel must agree that nothing survived. If it
        # did not, the two were handed different inputs and this is not a book to count.
        if funnel is None or funnel.survivors or not funnel.rich_alone:
            return
        qty = _sized_for_level(1, result.level)
        if qty <= 0:
            # The ladder sizes the order to nothing: the drive would not have proposed with the
            # skip lifted either, so there is no counterfactual to record.
            return

        def price_of(q: OptionQuote):
            rp = reprice(q, surface=surface, live_spot=snapshot.spot, asof=asof,
                         staleness_s=snapshot.data_age_s, now=now)
            if rp is None:
                return None
            return entry_limit(
                rp, view.mark(q.occ_symbol) if view is not None else None,
                max_cost=budget)

        state.rich_lifted = shadow_loop.stage_rich_lifted(
            rank_like_the_drive(funnel.rich_alone), price_of=price_of, vols=vols,
            band=drive_rich_band(config), quantity=qty, cycle_at=result.at,
            spot=snapshot.spot, spot_source=snapshot.source, confidence=confidence,
            top_n=int(config.get("shadow_loop_top_n", 5)))
    except Exception:
        log.warning("shadow loop: could not stage the rich-lifted candidates; the cycle is "
                    "unaffected", exc_info=True)


def _float_in_force(state: object) -> float | None:
    """The mandate the book is running on (``Portfolio.float_amount``: the configured capital plus
    the capital ledger's events), or ``None`` when there is no book to ask.

    FRIDAY-MODE item 4 (19 Oct 2026). **Writer:** ``Application._apply_capital_events`` and the
    boot replay set it on the portfolio (a deposit takes effect on the next cycle). **Readers:**
    the opening drive and the MACD/RSI strategy, through ``drive_budget``, ``select_contract``,
    ``drive_funnel`` and the arms, so the budget they size a contract from is R2's own base and
    not the declared capital. **Restart:** the replay rebuilds the float from the ledger. **Per
    venue:** the float is one book, not per venue. Never raises: a book that cannot answer is the
    declared capital, which is what these functions did before they were given the float.
    """
    try:
        value = getattr(getattr(state, "portfolio", None), "float_amount", None)
    except Exception:
        return None
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    return float(value) if math.isfinite(value) else None


ARMS_FAULT_LOG_EVERY_S = 3600.0
"""A fault that repeats in the record-only staging of the arms is logged once with its traceback, then once an hour with a count."""

_arms_fault_log: dict[str, list] = {}
"""``{where: [monotonic time of the last line, faults since it]}``. Process memory only: a restart logs the first fault again."""


def _arms_fault_clock() -> float:
    return time.monotonic()


def _log_arms_fault(where: str, message: str) -> None:
    """Log a fault of the arms' staging from inside its ``except``: the FIRST one per ``where`` with its traceback, later ones at most once
    an hour as one line with the number of faults since the last line and the last error (no traceback). A look that failed is not a
    taken look (``arm_sessions_done`` is set only on success), so a persistent fault repeats on every refused cycle: about 230 warnings
    a day with a traceback each (review of ARMS-WHILE-REFUSED, 24 Nov 2026). It costs the arms only and never raises."""
    try:
        now = _arms_fault_clock()
        entry = _arms_fault_log.get(where)
        if entry is None:
            _arms_fault_log[where] = [now, 0]
            log.warning(message, exc_info=True)
            return
        entry[1] += 1
        if now - entry[0] >= ARMS_FAULT_LOG_EVERY_S:
            count, entry[0], entry[1] = entry[1], now, 0
            err = sys.exc_info()[1]
            log.warning("%s (%d such faults since the last line, this one included; last: %s: %s; the traceback is in the first "
                        "line)", message, count, type(err).__name__, err)
    except Exception:
        return


def _stage_arms(
    state: DashboardState, *, reading, snapshot: ChainSnapshot, result: CycleResult,
    config: dict, vols, surface, view, asof: dt.date, now: dt.datetime, budget: float,
    held, cooled, confidence: float, drive_occ: str | None,
) -> None:
    """RECORD-ONLY: stage the contract each ARM would take on the cycle the drive first fires.

    LEARN-RICH-SHADOW 2 (14 Oct 2026). The cost gate and the spread rule, not the dollar cap,
    decide what the drive buys; under them a 5-9 DTE contract was eligible in 2 of 12 recorded
    fire sessions and a 10+ DTE one in 0 of 12. Changing the ceiling is the operator's
    decision and has not been made, so the evidence is collected without it: three arms (N0
    the nearest legal expiry, L1 the nearest 5-9 DTE, L2 the nearest 10+ DTE), each the
    highest-|delta| contract inside the delta band within the drive's budget, with the cost
    gate, the spread rule and the rich skip lifted and every other stage kept, priced by the
    drive's own ``reprice`` then ``entry_limit`` under its own budget.

    Once per session and direction (``state.arm_sessions_done``; the table's key makes a
    restart write once too): the independent unit is the SESSION, and a 75-cycle day must not
    look like 75 observations. Called right after ``select_contract`` whether or not it found
    anything, and builds no ``OrderIntent``: the only thing it touches is the one record-only
    attribute it sets. Never raises. On a cycle the confidence gate refused, the main path below
    the gate is not reached: :func:`_stage_arms_for_refusal` calls this from the refusal branch.
    """
    try:
        if not bool(config.get("shadow_arms_enabled", True)):
            return
        right = "C" if reading.direction == "up" else "P"
        day = market_date(result.at)
        done = getattr(state, "arm_sessions_done", None)
        if done is None or (day, right) in done:
            return
        qty = _sized_for_level(1, result.level)
        if qty <= 0:
            return
        limits: dict = {}

        def priced(q: OptionQuote):
            rp = reprice(q, surface=surface, live_spot=snapshot.spot, asof=asof,
                         staleness_s=snapshot.data_age_s, now=now)
            if rp is None:
                return None
            el = entry_limit(
                rp, view.mark(q.occ_symbol) if view is not None else None,
                max_cost=budget)
            if el is None:
                return None
            limits[q.occ_symbol] = el
            return el.price

        res = arm_picks(snapshot, reading, asof=asof, config=config, vols=vols,
                        budget=budget, priced=priced, held=held, cooled_off=cooled,
                        float_in_force=_float_in_force(state))
        if res is None:
            return                      # not firing, or the book was refused whole: not a look
        batch = shadow_loop.build_arm_batch(
            res, limits=limits, vols=vols, band=drive_rich_band(config), quantity=qty,
            cycle_at=result.at, right=right, direction=reading.direction,
            fire_move=reading.move, spot=snapshot.spot, spot_source=snapshot.source,
            confidence=confidence, drive_occ=drive_occ)
        done.add((day, right))
        state.arms = batch
    except Exception:
        _log_arms_fault("stage_arms", "shadow loop: could not stage the arms; the cycle is unaffected")


def _drive_meta(reading) -> dict:
    """The ``drive`` sub-dict a real opening-drive intent's own ``meta`` carries, built from a
    :class:`DriveReading` alone -- shared by the real intent (built further down in
    :func:`_opening_drive_intents`) and by :func:`_stage_confidence_refusal`'s own counterfactual
    (OPENING-DRIVE-SHADOW-GAP, 9 Nov 2026), so a refused cycle's record and a bought cycle's
    record are flattened by ``tbot.learning.shadow.decision_features`` identically -- one shape,
    not two that can drift apart.

    ``why``/``bar_age_s``/``in_window`` (OD-MAXIMAL-CAPTURE, 13 Nov 2026) are
    :class:`DriveReading`'s own fields, carried straight through exactly like
    ``direction``/``move``/``session_open``/``last`` immediately below -- ``why`` is the human-
    readable reasoning sentence behind this cycle's fire (or non-fire, on the shadow path),
    ``bar_age_s`` the freshness of the bar the move was measured against, ``in_window`` whether
    the drive's own time window was open. None of the three were captured anywhere before
    tonight, confirmed by reading this function before changing it.
    """
    return {"direction": reading.direction, "move": reading.move,
            "session_open": reading.session_open,
            "last": reading.last,
            "why": reading.why,
            "bar_age_s": reading.bar_age_s,
            "in_window": reading.in_window,
            # The chart the entry was made against (CHART-GATE): the numbers, the
            # bars' source and the newest bar's stamp, so a pass can be audited and
            # a veto compared with it. Absent -- not None -- with the gate off, so a
            # gate-off order's meta is the meta it always was.
            **({"chart": reading.chart.record()}
               if reading.chart is not None else {}),
            # ADX(14), off the same bars the chart gate just read (TREND-STRENGTH,
            # 29 Oct 2026, record-only -- gates no fire, chooses no direction).
            # Carried into meta (RAW-FEATURE-CAPTURE, 7 Nov 2026) so the learning
            # loop's raw-feature capture stops discarding it; previously it reached
            # only the trend_strength log line. Absent, not None, when the trend
            # reading itself is None (same conditions as chart: the gate was off, or
            # the series could not be read).
            **({"trend": {"adx": reading.trend.adx}}
               if reading.trend is not None else {})}


def _stage_confidence_refusal(
    state: DashboardState, *, reading, snapshot: ChainSnapshot, result: CycleResult,
    config: dict, confidence: float, act_threshold: float, earned_reason: str | None,
    asof: dt.date, view, surface,
) -> None:
    """RECORD-ONLY: stage the one contract the drive would have proposed had
    ``earned_confidence`` cleared the acting threshold (OPENING-DRIVE-SHADOW-GAP, 9 Nov 2026).

    Called right before the confidence gate's own ``return []`` -- never after, and it changes
    nothing about that return. The real decision is already made by the time this runs; this
    duplicates a SMALL, cheap, side-effect-free slice of what the code below would compute next
    (``vols``, ``budget``, ``held``, ``cooled_off``, one ``select_contract`` call) purely to
    find what contract that path would have reached, had it gotten there. It builds no
    ``OrderIntent``, returns nothing the proposer reads, and never raises: the only thing it
    touches is the one record-only attribute it sets, exactly as :func:`_stage_rich_lifted` and
    :func:`_stage_arms` already do for their own counterfactuals.

    The pricing function is deliberately simpler than the real path's own ``_offered``: plain
    ``reprice`` then ``entry_limit`` under the drive's budget, with no held/cooled exclusion and
    no funnel tracking (there's no ranked list here to need one). Stated plainly rather than
    silently claimed identical: this is a reasonable, not exact, stand-in for what the real
    path would have offered, good enough for a record of WHY the gate refused and WHAT it was
    refusing, not a replica of the real pricing step.
    """
    try:
        # S-C2 (20 Nov 2026): this cycle is a FIRE the confidence gate refused. Every exit below says why no
        # candidate was staged, so a cycle with a fire and no row names its reason (counted and logged by
        # `shadow_loop`, which never raises).
        shadow_loop.note_confidence_fire(state, at=result.at)
        if not bool(config.get(shadow_loop.CONFIDENCE_REFUSAL_ENABLED_KEY, True)):
            shadow_loop.note_confidence_no_row(
                state, at=result.at, reason=shadow_loop.WHATIF_SWITCH_OFF)
            return
        vols = view.vols if view is not None else None
        budget = drive_budget(config, affordable_cap(
            config, getattr(state, "portfolio", None), getattr(state, "marks", None)),
            _float_in_force(state))
        held = held_contracts(getattr(state, "portfolio", None))
        cooled = dict(getattr(result, "cooled_off", None) or {})

        def _price_of(q: OptionQuote):
            """The drive's own final pricing step (`reprice` then `entry_limit`), returning the
            `EntryLimit` itself -- what :func:`tbot.learning.shadow.stage_confidence_refusal`
            wants, the same shape :func:`_stage_rich_lifted`'s own `price_of` returns."""
            rp = reprice(q, surface=surface, live_spot=snapshot.spot, asof=asof,
                         staleness_s=snapshot.data_age_s, now=result.at)
            if rp is None:
                return None
            return entry_limit(rp, view.mark(q.occ_symbol) if view is not None else None,
                               max_cost=budget)

        def _offered_price(q: OptionQuote) -> float | None:
            """`select_contract`'s own `offered` contract: a plain price or `None`, never the
            `EntryLimit` object -- the same unwrapping `_opening_drive_intents`'s own
            `_offered_price` does a few lines below this gate."""
            el = _price_of(q)
            return None if el is None else el.price

        quote = select_contract(snapshot, reading, asof=asof, config=config,
                                vols=vols, budget=budget, offered=_offered_price,
                                held=held, cooled_off=cooled,
                                float_in_force=_float_in_force(state))
        if quote is None:
            shadow_loop.note_confidence_no_row(
                state, at=result.at, reason=shadow_loop.WHATIF_NO_CONTRACT)
            return
        state.confidence_refused = shadow_loop.stage_confidence_refusal(
            quote, price_of=_price_of, cycle_at=result.at, confidence=confidence,
            act_threshold=act_threshold, earned_reason=earned_reason,
            drive_meta=_drive_meta(reading), spot=snapshot.spot,
            spot_source=snapshot.source)
        if state.confidence_refused is None:
            shadow_loop.note_confidence_no_row(
                state, at=result.at, reason=shadow_loop.WHATIF_NOT_PRICED)
    except Exception as exc:
        shadow_loop.note_confidence_no_row(
            state, at=result.at, reason=f"{shadow_loop.WHATIF_STAGE_ERROR}: {type(exc).__name__}")
        log.warning("shadow loop: could not stage the confidence-refusal candidate; the "
                    "cycle is unaffected", exc_info=True)


def _stage_arms_for_refusal(
    state: DashboardState, *, reading, snapshot: ChainSnapshot, result: CycleResult,
    config: dict, confidence: float, asof: dt.date, view, surface,
) -> None:
    """RECORD-ONLY: stage the arms on a cycle the confidence gate refused the drive
    (ARMS-WHILE-REFUSED, 24 Nov 2026).

    Called in the gate's refusal branch right after :func:`_stage_confidence_refusal` and before
    its ``return []``. Until now :func:`_stage_arms` was reached only below the gate, so the three
    arms (N0, L1, L2) recorded only while the drive was allowed to act: the last
    ``shadow_arm_session`` row is dated 29 Oct 2026, the drive has been refused on every fire since,
    and on 23 Nov the gate refused 235 cycles in session (the review's count on the ledger copy) and no arm row was written. It rebuilds the four inputs
    :func:`_stage_arms` needs the way the main path below the gate does (``vols``, ``budget``,
    ``held``, ``cooled``) and prices on the main path's clock, ``snapshot.ingest_ts`` (the
    refusal what-if uses ``result.at``). ``drive_occ`` is the contract the what-if row names, or
    ``None`` when the what-if staged nothing (its switch is off, no contract, not priced).

    The cycle still returns ``[]``: this builds no ``OrderIntent`` and sends nothing, and the
    drive lock, ``earned_confidence``, the tier gate and the earn-back override are not read or
    moved. Once per session and direction (``state.arm_sessions_done`` and the table's key, as in
    :func:`_stage_arms`); when the earn-back override lets the drive act, the main path stages the
    arms and this is not called. The whole body sits in one ``try``: a fault logs one warning
    and costs only the arms. Never raises.
    """
    try:
        if not bool(config.get("shadow_arms_enabled", True)):
            return
        vols = view.vols if view is not None else None
        budget = drive_budget(config, affordable_cap(
            config, getattr(state, "portfolio", None), getattr(state, "marks", None)),
            _float_in_force(state))
        held = held_contracts(getattr(state, "portfolio", None))
        cooled = dict(getattr(result, "cooled_off", None) or {})
        refused = getattr(state, "confidence_refused", None)
        drive_quote = getattr(refused, "quote", None) if refused is not None else None
        drive_occ = getattr(drive_quote, "occ_symbol", None)
        _stage_arms(state, reading=reading, snapshot=snapshot, result=result, config=config,
                    vols=vols, surface=surface, view=view, asof=asof, now=snapshot.ingest_ts,
                    budget=budget, held=held, cooled=cooled, confidence=confidence,
                    drive_occ=drive_occ if isinstance(drive_occ, str) else None)
    except Exception:
        _log_arms_fault("stage_arms_for_refusal", "shadow loop: could not stage the arms on a refused cycle; the cycle is unaffected")


def _drive_lock_unreadable(state: object) -> str | None:
    """Why the lock could not read its stored state, from the learning loop on the dashboard state, or ``None``
    (DRIVE-LOCK fix round, 22 Nov 2026). Handed to ``earned_confidence(judged_unreadable=)`` by the drive's gate; a state
    with no loop, or a stub loop without the attribute, gives ``None`` and the gate acts as it did."""
    cause = getattr(getattr(state, "learning_loop", None), "lock_unreadable", None)
    return cause if isinstance(cause, str) and cause else None


def _opening_drive_intents(
    snapshot: ChainSnapshot, result: CycleResult, *, config: dict,
    state: DashboardState, drive_log: OpeningDriveLog, surface, asof: dt.date,
    view=None, bar_stage: _BarStage | None = None,
) -> list[OrderIntent]:
    """The Opening Drive's proposal for this cycle: one intent at most, or none.

    Deliberately independent of the news, structural and chart paths. Its entire
    justification is that it fires on a **clock** rather than on a story, so it
    runs before the proposer's own early returns rather than after them — the
    days it exists to cover are precisely the days on which those paths return
    nothing, and a strategy reachable only when another one already fired would
    collect nothing at all.

    The clock is ``result.at``, the engine's tick time, and not the ``now`` the
    rest of the proposer uses. That ``now`` is ``snapshot.ingest_ts``, which is
    whenever the chain was fetched; the window here is twelve minutes wide and
    the engine's clock is the authoritative one, so judging the window against a
    fetch time would be judging the wrong moment.

    Pricing goes through the same repricer and the same marketable limit as the
    news path, on purpose. Two paths that price differently drift apart, and
    this repository has already paid for a proposer whose liquidity test
    disagreed with R3's.

    **Independent of the other paths is not the same as exempt from their
    gates, and this function was written as though it were.** It builds an
    ``OrderIntent`` directly, so three things that stop every other candidate
    never reached it: the data-quality reading, which both ``structural_reading``
    and ``chart_only_reading`` refuse on in their first line and which
    ``score_contract`` records as a blocker; the capability ladder's confidence
    ceiling, which ``_capped`` applies to the combined score of every scored
    path; and the acting threshold itself, which nothing here compared anything
    to. ``OPENING_DRIVE_CONFIDENCE`` was written into ``meta`` and read by
    nobody, while its own docstring claimed it was the thing that stopped this
    path surviving a switch to live mode. All three are applied below, on the
    same numbers and in the same order the desk uses them, because the
    alternative is a clock-fired candidate that is alive on exactly the cycles
    where every scored candidate is blocked.
    """
    # The venue reading the mode gate needs, read off the dashboard state rather
    # than off `dry_run` alone. `Service.run_once` writes `venue_status` every
    # cycle *before* the tick, from whether the broker has a `health()` at all --
    # so this answers "would an order from this desk leave the process", which is
    # the question, rather than "is this the Webull adapter", which rots the
    # moment a second adaptor lands. `None` is the unknown case and `read_drive`
    # refuses on it while orders are being submitted: unknown is not zero.
    venue = state.venue_status
    # Where the price comes from (WB-D). `off`: the stockanalysis series exactly
    # as before, unlabelled. `shadow`: the same series, labelled. `on`: the
    # Webull book's final 1-minute series at THIS cycle's clock, and nothing
    # else -- a feed that is down produces no bar and therefore no signal.
    series, source, final_only = state.intraday, None, False
    if bar_stage is not None:
        series, source, final_only = bar_stage.drive_input(state.intraday,
                                                           result.at)
    venue_is_remote = None if venue is None else bool(venue.remote)
    # The five-minute chart the drive reads before it buys (CHART-GATE): of the SAME source as
    # the move above -- the Webull book's aggregate of the one-minute tape in `on`, the
    # stockanalysis series in `off`/`shadow`. Never a second provider, never a request here.
    chart = (bar_stage.chart_input(state.intraday, result.at) if bar_stage is not None
             else ChartInput(state.intraday, None,
                             None if state.intraday is not None
                             else "no five-minute bars this cycle"))
    reading = read_drive(now=result.at, series=series,
                         config=config, drive_log=drive_log,
                         venue_is_remote=venue_is_remote,
                         final_only=final_only, source=source, chart=chart)
    if (bar_stage is not None and bar_stage.mode == "on" and series is None
            and reading.in_window):
        # `read_drive` with no series says "no bar stamped at the official
        # open", which misdescribes a dead, rate-limited or delayed feed.
        reading = replace(reading, why=(
            f"no Webull 1-minute bars ({bar_stage.reason('1m', result.at)})"))
    state.opening_drive = reading
    # LEARN-RICH-SHADOW: a batch is for ONE cycle. Cleared here, before any early return, so a
    # cycle that did not fire (or did buy) can never hand the writer the previous cycle's rows;
    # the writer also refuses a batch whose `cycle_at` is not this cycle's clock.
    state.rich_lifted = None
    state.arms = None
    state.confidence_refused = None
    if reading.chart is not None:
        _log_chart_verdict(reading)
    if reading.trend is not None:
        _log_trend_reading(reading)
    if bar_stage is not None:
        # Log-only (agreement with the chain's live print; in shadow, what the
        # drive would have read on Webull's bars). Never acts, never raises.
        try:
            chain_print = snapshot.correction_spot
        except Exception:
            chain_print = None
        bar_stage.observe_drive(reading, result.at, config=config,
                                venue_is_remote=venue_is_remote,
                                chain_print=chain_print)
    if not reading.fires:
        # Recorded only inside the window. Outside it the answer is "not yet"
        # on every one of the day's several hundred cycles, and a log line that
        # appears every cycle is a log line nobody reads.
        if reading.in_window:
            result.errors.append(reading.describe())
        return []

    # Data quality, exactly as every other path reads it. `structural_reading`
    # and `chart_only_reading` both return None on their first line when the
    # accuracy reading is not tradeable, and `score_contract` records the same
    # condition as a blocker -- so on a cycle with a book too poor to price, this
    # path was the single surviving candidate in the whole system, which is the
    # opposite of what a lab strategy should be.
    #
    # An absent reading refuses too, and the precedent for *that* is
    # `structural_reading` and `chart_only_reading`, whose first line is
    # `if accuracy is None or not accuracy.is_tradeable: return None`. It is
    # deliberately **not** `score_contract`, which is the weaker of the two
    # behaviours: `score_contract` only penalises an absent assessment, with a
    # 0.5 data factor and the note "no data-quality assessment; assumed poor",
    # and lets the candidate through. A clock-fired path with no measured edge
    # takes the stricter of the two precedents, not the one that still trades.
    #
    # What this costs, measured rather than assumed, because the first silent
    # session should not be read as a bug. On this repository's own captured
    # Cboe book -- greek coverage 0.697, quotable share 0.954, one source so
    # agreement 0.85 -- `assess_data` is 0.35*(1 - age/1200) + 0.53505, so the
    # 0.60 floor is cleared only while `snapshot.data_age_s` is at most about
    # **977 seconds (16.3 minutes)**. The same capture scores 0.591 ingested at
    # 09:50 (age 1,009s) and 0.643 at 09:47 (age 829s). The Cboe feed's own lag
    # sits inside a couple of minutes of that bar, so on some sessions whether
    # this path fires at all will turn on vendor latency rather than on
    # anything about the market. That is the correct direction -- a book too
    # stale to price is a book too stale to price -- but it is a real
    # operational consequence and it is written down here rather than
    # discovered live.
    accuracy = view.accuracy if view is not None else None
    if accuracy is None:
        result.errors.append(f"{reading.describe()}, and this cycle has no "
                             f"data-quality assessment to price against")
        return []
    if not accuracy.is_tradeable:
        result.errors.append(
            f"{reading.describe()}, and data accuracy {accuracy.score:.0%} is "
            f"too low to price a trade")
        return []

    # The belief this path is allowed to act on, and the first time anything has
    # compared it to anything at all.
    #
    # Held under the capability ladder's ceiling first, the way `_capped` holds
    # every scored path. It does not bind today -- L3_REDUCED's ceiling is 0.75
    # and the levels below it may not open at all -- and it is written here
    # because a ceiling that applies to every path except one is not a ceiling.
    #
    # Then compared to the threshold the desk is acting at, which is what
    # `OPENING_DRIVE_CONFIDENCE`'s own docstring always claimed protected this
    # path: "it sits below the 0.75 live threshold so this path cannot survive a
    # switch to live mode by accident". Nothing read it. `learning_act_threshold`
    # is an operator setting bounded (0.30, 0.99), so a bar above this constant
    # is one configuration row away, and until now the desk would have stopped
    # acting below 0.60 while the clock-fired path with no measured edge carried
    # on at 0.55.
    _, act_threshold = decision_levels(config)
    # EARNED, not asserted. `OPENING_DRIVE_CONFIDENCE` is a constant, and until
    # 2026-09-17 it was the whole of what this path believed about itself: as
    # confident after six trades as after six hundred, and as confident having
    # lost money as having made it. `path_performance` had graded every one of
    # those trades and was read by nobody.
    #
    # Below the sample floor this returns the prior unchanged, deliberately --
    # a strategy capped to nothing below the floor can never reach the floor,
    # and the operator's purpose is to learn by trading. Above it, the Wilson
    # LOWER bound decides, through `learning.evidence`, which is the gate that
    # refuses all three of this project's false edges by name.
    # Keyed by `STRATEGY`, the constant the drive stamps into `carried_by`,
    # which is what `calibrate` grades `path_performance` by. It was a typed
    # literal that no test could see drift: a refuter renamed it and the whole
    # suite stayed green while the drive sat on its prior.
    # DRIVE-LOCK (21 Nov 2026): `judged` is the last record this path reached the floor with. A path judged at 30
    # windows or more and refused stays refused when a later change leaves it under 30 (it used to get the prior back).
    earned = earned_confidence(
        OPENING_DRIVE, OPENING_DRIVE_CONFIDENCE,
        (state.calibration.path_performance or {}).get(OPENING_DRIVE)
        if getattr(state, "calibration", None) else None,
        break_even=float(config.get("drive_break_even", 0.70)),
        judged=(getattr(state.calibration, "judged_at_floor", None) or {}).get(OPENING_DRIVE)
        if getattr(state, "calibration", None) else None,
        judged_unreadable=_drive_lock_unreadable(state),
    )
    confidence = min(earned.confidence,
                     float(result.level.confidence_ceiling))
    # DRIVE-EARN-BACK (11 Nov 2026): the ONE way this gate is ever bypassed. `earned`/
    # `confidence` above are computed exactly as before -- this changes nothing about what
    # the strategy has earned, only whether that earned figure is still what decides.
    # `opening_drive_earn_back_override` is a settings row the operator sets by hand
    # (`python -m tbot.storage.config_sync --set`), after reading `compute_eligibility`'s own
    # readiness snapshot (`tbot.shadow_learning.learning.drive_earn_back`, shown on the dashboard) -- never
    # written by any nightly job, never True by default, and pinned False on a prod profile
    # or any real-money venue's credentials (`OPENING_DRIVE_EARN_BACK_PINNED`). See
    # `tests/test_opening_drive_earn_back_override_gate.py`.
    earn_back_override = bool(config.get("opening_drive_earn_back_override", False))
    if confidence < act_threshold and not earn_back_override:
        # `earned.reason` -- unproven vs. measurably losing vs. never graded --
        # used to be computed and discarded: nothing outside this module or the
        # tests ever read it, so the distinction this module exists to make was
        # invisible to the operator and to `record_rejection`'s "why not
        # trading" panel alike (review-REST3-11.json MAJOR: the commit that
        # built the distinction claimed it was "visible... in result.errors
        # when it refuses", and it was not). Appended, not substituted, so the
        # threshold numbers every existing reader already greps for
        # (`test_the_drive_confidence_is_compared_to_the_acting_threshold`,
        # `test_the_ladder_ceiling_on_the_drive_was_only_ever_tested_at_l4`)
        # still appear verbatim.
        result.errors.append(
            f"{reading.describe()}, and the opening drive's {confidence:.2f} is "
            f"below the {act_threshold:.2f} threshold this desk is acting at "
            f"({earned.reason})")
        # OPENING-DRIVE-SHADOW-GAP (9 Nov 2026): this is the dominant reason no
        # `OrderIntent` is ever built on this path, confirmed live -- 11 days of zero
        # `shadow_prediction` rows for this strategy despite it being evaluated every cycle.
        # Stages a record-only counterfactual of what WOULD have been proposed; never affects,
        # and runs after, the `return []` immediately below.
        _stage_confidence_refusal(
            state, reading=reading, snapshot=snapshot, result=result, config=config,
            confidence=confidence, act_threshold=act_threshold, earned_reason=earned.reason,
            asof=asof, view=view, surface=surface)
        # ARMS-WHILE-REFUSED (24 Nov 2026): the arms' own record-only look, once per session
        # and direction, which the main path below this gate never reaches while the drive is
        # refused (no `shadow_arm_session` row since 29 Oct). Under its own name, so the one call
        # to `_stage_arms` below this gate keeps its place; builds no intent; never raises.
        _stage_arms_for_refusal(
            state, reading=reading, snapshot=snapshot, result=result, config=config,
            confidence=confidence, asof=asof, view=view, surface=surface)
        return []

    # The volatility the view already computed, which nothing on this path had
    # ever read. `select_contract` skips an expiry the surface calls RICH and
    # falls through to the next -- the same direction `apply_volatility` moves a
    # scored candidate, and the only volatility check anywhere between this
    # strategy and the venue, since R10 is inert while `RuleContext` is built
    # without `front_iv` or `baseline_iv`.
    vols = view.vols if view is not None else None
    # ONE budget, applied twice: to the contract chosen and to the price
    # offered for it. It used to be two. `select_contract` checked the recorded
    # ask against `lab_budget` ($125 on a $1,000 float) and `entry_limit` was
    # handed the DESK's `max_cost_per_contract` ($250), so a shifted mark raised
    # the limit past the budget with nothing left to refuse it. Live ledger
    # 2026-09-17T15:59:44: recorded 1.22 raised to 1.48, filled at $1.46 --
    # $146 against $125. Nothing downstream reads `lab_budget`.
    #
    # Measured against live float equity as well -- `affordable_cap`, the
    # number R2 sizes off -- and at the SAME lab fraction, because `lab_budget`
    # is built from the declared capital and a bare `min(lab_budget,
    # affordable_cap)` hands the lab the desk's whole live cap in a drawdown.
    # See `drive_budget`. `affordable_cap` never raises.
    budget = drive_budget(config, affordable_cap(
        config, getattr(state, "portfolio", None), getattr(state, "marks", None)),
        _float_in_force(state))
    now = snapshot.ingest_ts

    def _offer(q: OptionQuote) -> EntryLimit | None:
        """The limit ``q`` would be offered at, uncapped, priced exactly as the
        chosen contract is priced below -- or ``None`` when it cannot be.

        Handed to `select_contract` so the budget binds on the price offered
        BEFORE ranking. Filtering after ranking refused the one contract the
        drive picked and left a cheaper one in the band unexamined. Never
        raises: this now prices contracts nothing used to price, and a raise
        here would take the whole proposer -- the news path with it -- down
        for the cycle. ``None`` sends the contract back to being judged on its
        recorded ask, which is the behaviour before this existed.
        """
        try:
            rq = reprice(q, surface=surface, live_spot=snapshot.spot, asof=asof,
                         staleness_s=snapshot.data_age_s, now=now)
            if rq is None:
                return None
            return entry_limit(
                rq, view.mark(q.occ_symbol) if view is not None else None)
        except Exception:
            log.warning("drive: could not price %s against the budget; judged "
                        "on its recorded ask", getattr(q, "occ_symbol", q),
                        exc_info=True)
            return None

    # DRIVE-NEXT-BEST (13 Oct 2026): what the book already holds, read from the very portfolio
    # R2's `held_cost_by_occ` is built from, BEFORE anything is ranked. After a fill the drive
    # re-nominated the same top-delta contract and R2 refused `held + new > cap` (four times
    # on 13 Oct, three of them a re-buy of a lot held at a loss) while the second-best contract
    # that passed everything sat unexamined: "rank only what you can buy". A held contract is
    # not a candidate for a SECOND lot of the same OCC (the same bet in double size); the drive
    # proposes the best of the rest, and when there is none the refusal says the only
    # candidate is already held. An unreadable book is no exclusion and R2 still refuses.
    held = held_contracts(getattr(state, "portfolio", None))
    # And the contracts the ENGINE will refuse this very tick for a re-buy cool-off (a profit
    # sale inside its 15 trading minutes, a loss inside the cooling-off), published on the cycle's
    # result by `Engine.tick` after the exits and before this proposer runs. They are excluded
    # the same way, before ranking: the drive nominated the top-ranked cooled-off contract, the
    # engine refused it and the cycle ended, 7 to 14 cycles an hour on the recorded mornings.
    cooled = dict(getattr(result, "cooled_off", None) or {})

    # Every contract `select_contract` asks the price of is one that passed each
    # other hard constraint, so this list is, when the selection comes back
    # empty, exactly the set the offered price (and only it) refused. Recorded
    # so the refusal can be explained from the ONE selection below, and not by
    # a second one that re-ran it and logged its refusal twice.
    priced: list[OptionQuote] = []

    def _offered_price(q: OptionQuote) -> float | None:
        """The per-share limit for ``q``, or ``None`` -- and no record of having asked."""
        el = _offer(q)
        return None if el is None else el.price

    def _offered(q: OptionQuote) -> float | None:
        # A held contract is priced like any other (the exclusion is the LAST stage, so that
        # it names a contract that passed everything else) but it is not a contract the offered
        # price refused: left out of the record the refusal sentences are built from.
        if q.occ_symbol not in held and q.occ_symbol not in cooled:
            priced.append(q)
        return _offered_price(q)

    quote = select_contract(snapshot, reading, asof=asof, config=config,
                            vols=vols, budget=budget, offered=_offered, held=held,
                            cooled_off=cooled, float_in_force=_float_in_force(state))
    # LEARN-RICH-SHADOW 2: RECORD-ONLY, once per session and direction, whether or not the
    # selection found anything. It prices with its own function (`_offered` above records
    # what the refusal sentences read) and builds no intent; see `_stage_arms`.
    _stage_arms(state, reading=reading, snapshot=snapshot, result=result, config=config,
                vols=vols, surface=surface, view=view, asof=asof, now=now, budget=budget,
                held=held, cooled=cooled, confidence=confidence,
                drive_occ=quote.occ_symbol if quote is not None else None)
    if quote is None:
        # The stages the selection just ran, counted over the same book: which one took the
        # survivors to zero, and which single rule alone would have left candidates. Built
        # from `select_contract`'s own `DriveFilter`, so the sentence cannot drift from the
        # decision. Priced with `_offered_price`, which records nothing: `priced` above is
        # what the selection asked, and the budget and cost-gate sentences read it as that.
        # Never raises: a funnel that cannot be built leaves the sentence it replaces.
        funnel = None
        try:
            funnel = drive_funnel(snapshot, reading, asof=asof, config=config,
                                  vols=vols, budget=budget, offered=_offered_price,
                                  held=held, cooled_off=cooled,
                                  float_in_force=_float_in_force(state))
        except Exception:
            log.warning("drive: could not count the selection funnel", exc_info=True)
        line = _no_contract_reason(
            reading, snapshot, priced=priced, offer=_offer, budget=budget,
            config=config, funnel=funnel)
        result.errors.append(line)
        # The chip the operator reads said why the drive FIRED and nothing of why it then
        # bought nothing; the reading is rebuilt every cycle, so this cannot go stale.
        state.opening_drive = replace(reading, why=_why_with_cause(reading, line))
        # LEARN-RICH-SHADOW: RECORD-ONLY, after the sentence and the chip are built and before
        # the empty return, which stays empty. See `_stage_rich_lifted`: it builds no intent
        # and the proposer reads nothing back from it.
        _stage_rich_lifted(state, funnel=funnel, result=result, snapshot=snapshot,
                           config=config, vols=vols, surface=surface, view=view,
                           asof=asof, now=now, budget=budget, confidence=confidence)
        return []

    rp = reprice(quote, surface=surface, live_spot=snapshot.spot, asof=asof,
                 staleness_s=snapshot.data_age_s, now=now)
    if rp is None:
        result.errors.append(f"{reading.describe()}, and {quote.occ_symbol} "
                             f"could not be repriced")
        return []
    # The corrected limit, not the recorded one. `entry_limit` asks
    # `marketable_limit("buy")` first and keeps its refusals whole, so this is
    # strictly the same gate plus the correction -- and pricing this path any
    # other way than the news path is the drift the docstring above forbids.
    #
    # `max_cost=budget` stays although selection already applied the budget to
    # this same price: it is the backstop for a contract `_offer` could not
    # price, which selection judged on its recorded ask alone. Kept so the
    # offered price meets the budget on every path, not only the usual one.
    mark = view.mark(quote.occ_symbol) if view is not None else None
    el = entry_limit(rp, mark, max_cost=budget)
    if el is None:
        # A normal outcome, not an error. Two different ones, though, and the
        # operator reading this line needs to know which: a limit refused by
        # the budget is not a market asking above fair value. Clamping it to
        # the budget instead would rest below the live ask and never fill.
        over = entry_limit(rp, mark)
        if over is not None:
            result.errors.append(
                f"{reading.describe()}, and {quote.occ_symbol}'s {over.basis} "
                f"limit ${over.price * 100.0:.2f} is over the drive's "
                f"${budget:.2f} budget")
        else:
            result.errors.append(f"{reading.describe()}, and "
                                 f"{quote.occ_symbol} is offered above fair "
                                 f"value")
        return []
    limit = el.price
    friction = quote.round_trip_friction()
    if friction is None:
        # Unknown is not zero, and a silent empty list is indistinguishable from
        # a considered decision. The cost of the trade cannot be measured, so no
        # order is placed -- and the operator is told that is why.
        result.errors.append(
            f"{reading.describe()}, and {quote.occ_symbol}'s round-trip "
            f"friction is unknown (no usable bid/ask spread), so the cost of "
            f"the trade cannot be measured and no order is placed")
        return []
    qty = _sized_for_level(1, result.level)
    if qty <= 0:
        result.errors.append(
            f"{reading.describe()}, and the capability ladder's level "
            f"{result.level} sizes {quote.occ_symbol} to {qty} contracts, so no "
            f"order is placed")
        return []
    # What the surface said about the expiry actually bought, recorded rather
    # than only acted on. The gate above answers "may this be bought"; the
    # operator's question afterwards is "what was it priced at when it was", and
    # a pass/fail hides that completely -- the same reason `DriveReading` carries
    # `bar_age_s` instead of only enforcing it. `None` where the surface had
    # nothing to say, because an absent reading is recorded as absent and never
    # as "fair".
    vr = vols.get(quote.expiry) if vols else None
    vol_meta = None if vr is None else {
        "richness": str(vr.richness), "implied": vr.implied,
        "realised": vr.realised, "premium": vr.premium}
    return [OrderIntent(
        legs=[Leg(quote=quote, side=Side.BUY)],
        quantity=qty,
        limit_price=limit,
        submitted_at=now,
        profit_target=friction * config["target_friction_multiple"],
        # The gate reads the contract it is gating, not the book's
        # declared constant. `quote_age_for` falls back to `data_age_s`
        # for every unstamped row and can only ever return a LARGER
        # number.
        #
        # R9 has two halves and only one of them can move. The absolute
        # check, `quote_age_s > max_chain_staleness_s`, tightens. The
        # relative check is `underlying_age_s - quote_age_s > 120`, and
        # `underlying_age_s` below is `snapshot.data_age_s` -- read the
        # body of `underlying_age_s`, it returns that and nothing else --
        # so that difference is exactly 0 today and can only go negative
        # as the measured age rises. A negative lag cannot exceed a
        # positive limit, so no refusal can turn into a pass.
        # `test_the_measured_age_cannot_loosen_r9s_relative_lag_half`
        # fails the build if either of those stops being true.
        quote_age_s=snapshot.quote_age_for(quote),
        underlying_age_s=underlying_age_s(snapshot, state, result.at),
        meta={"strategy": OPENING_DRIVE,
              # Whether arithmetic moved this limit, recorded at the moment it
              # was struck. "A limit derived from a modelled price must be
              # recorded as such" -- and a ledger that cannot tell a modelled
              # limit from a printed one cannot grade either of them.
              "limit_basis": el.basis,
              "limit_recorded": el.recorded,
              "limit_shift": el.shift,
              # Graded on its own. Averaged into the news path, a clock-fired
              # trade with no measured edge would be indistinguishable from a
              # corroborated story, which defeats the point of running it.
              "carried_by": OPENING_DRIVE,
              # The confidence acted on, not the constant. They are the same
              # number on an L4 cycle and they are not the same thing, and a
              # ledger that records the constant cannot later tell a trade taken
              # at the ceiling from one taken under it.
              "confidence": confidence,
              # Carried because provenance travels with every result: a drive
              # observation that cannot say what it paid for volatility cannot
              # be graded on it afterwards.
              "volatility": vol_meta,
              "event_class": OPENING_DRIVE,
              "agreement": "single",
              "headline": reading.describe(),
              "repriced": {quote.occ_symbol: rp.theo},
              # `vega_known`, not a bare `quote.vega`. `attribution.attribute`
              # guards on `None` and only on `None`, so a placeholder zero is
              # attributed as a confident $0.00 volatility leg -- and that term
              # selects `primary_cause` and writes the lesson the calibrator
              # reads. Unknown is not zero.
              # and `iv_known`, not a bare `quote.iv`, one line below it. The
              # vega guard shipped without this and the two are the same
              # defect: a Nasdaq row whose solve REFUSES carries iv=0.0,
              # iv_known=False, and `attribution.attribute` guards `iv_in` on
              # None and only on None -- so an unsolved book reached the
              # lesson as a confident zero volatility move.
              "greeks": {"delta": quote.delta, "theta": quote.theta,
                         "vega": quote.vega if quote.vega_known else None,
                         "iv": quote.iv if quote.iv_known else None},
              "drive": _drive_meta(reading),
              "factors": {"opening_drive": confidence}},
    )]


def _order_timing_of(broker, order) -> dict | None:
    """What ``broker`` knows about ``order``'s real life (``order_timing``), or ``None``: the simulator,
    a discovered order and a broker with no such reader know nothing, and a reader that raises must not
    cost the ledger its row (PAPER-3, 21 Nov 2026). Never raises."""
    try:
        if not callable(getattr(broker, "order_timing", None)):
            return None                      # the simulator, a stand-in: nothing known
        return broker.order_timing(order.order_id)
    except Exception:
        log.debug("the broker's timing for order %s could not be read", getattr(order, "order_id", "?"),
                  exc_info=True)
        return None


UNRECORDED_ORDER_WITH_FILLS = (
    "order %s (%s) not recorded in the trade ledger: the book holds fills a restart will not "
    "replay until the venue reports them again")
"""The ERROR for an order WITH fills that the ledger could not file (the book applied them): true, and
the reason it stays an ERROR."""

UNRECORDED_ORDER_NO_FILLS = (
    "order %s (%s) filled nothing and its order event was not recorded in the trade ledger; the "
    "book and every fill are unaffected")
"""The WARNING for an order with NO fill that the ledger could not file (PAPER-1, 21 Nov 2026). The
ERROR above was written for every unrecorded order and said fills a restart will not replay for a
cancelled buy that filled nothing (live, 20 Nov 11:44 ET). `record_order` already treats a second
write of an order already on file, with the same word and no fill, as the same fact (True): what
reaches here is a different word for the same order, or a ledger that could not be read or written."""


def _report_unrecorded_order(order) -> None:
    """Say, at the right level, that ``record_order`` returned False for ``order``. Never raises."""
    try:
        text = UNRECORDED_ORDER_WITH_FILLS if getattr(order, "fills", None) else \
            UNRECORDED_ORDER_NO_FILLS
        log.log(logging.ERROR if getattr(order, "fills", None) else logging.WARNING, text,
                getattr(order, "idempotency_key", "?"), getattr(order, "order_id", "?"))
    except Exception:
        log.debug("could not report an unrecorded order", exc_info=True)


def _discovered_lessons(orders) -> list[tuple]:
    """``(order, first_new_fill, quantity)`` for each discovered ENTRY to learn.

    Only the legs this booking actually applied (``fill_keys`` not None) and
    only buys: ``_learn`` records entries, and a discovered sell is an exit.
    ``quantity`` is the sum of what this booking added, not ``fills[0]``.

    An order with no recorded belief -- a placeholder intent reconstructed
    after a restart, or a fill nobody here placed -- is skipped and said so:
    a lesson needs the confidence the decision was made at, and inventing one
    would put a made-up number into the calibration bands.
    """
    out: list[tuple] = []
    for order in orders:
        meta = getattr(order.intent, "meta", None) or {}
        if meta.get("reconciled") or "confidence" not in meta:
            if order.fills:
                log.info("a fill discovered at the venue on %s carries no recorded "
                         "belief, so no lesson is written for it", order.order_id)
            else:
                # A discovered order that filled nothing (a cancelled buy) discovered no fill.
                log.info("an order discovered at the venue on %s filled nothing and carries no "
                         "recorded belief, so no lesson is written for it", order.order_id)
            continue
        keys = tuple(getattr(order, "fill_keys", ()) or ())
        new = [f for i, f in enumerate(order.fills or ())
               if i < len(keys) and keys[i] and f.quantity > 0]
        if not new:
            continue
        out.append((order, new[0],
                    sum(int(abs(f.quantity)) for f in new) or 1))
    return out


DESK_TAGS: frozenset[str] = frozenset(
    t for name in LIVE_SIGNALS for t in (name, f"{name}_inverted"))
"""Every ``carried_by`` the signal desk stamps on an intent."""


def _desk_fill_of(order) -> tuple[str, dt.datetime, str] | None:
    """``(tag, filled_at, direction)`` for a signal-desk ENTRY fill, else None."""
    meta = getattr(order.intent, "meta", None) or {}
    tag = meta.get("carried_by")
    if tag not in DESK_TAGS:
        return None
    buys = [f for f in (order.fills or ())
            if f.quantity > 0 and f.filled_at is not None
            and f.filled_at.tzinfo is not None]
    if not buys:
        return None
    right = buys[-1].occ_symbol[-9] if len(buys[-1].occ_symbol) >= 9 else ""
    if right not in ("C", "P"):
        return None
    return tag, max(f.filled_at for f in buys), "up" if right == "C" else "down"


def _note_desk_fire(fires: dict, order) -> None:
    """Remember a signal-desk entry fill for the desk's re-fire hold.

    The writer of ``propose_signal_desk(last_fired=...)``, on every order the
    engine hands the ledger, so a fill discovered at the venue a cycle late
    counts as well as one submitted in-cycle. Never raises: it runs on the
    ledger path, which must not cost the cycle.
    """
    try:
        seen = _desk_fill_of(order)
        if seen is None:
            return
        tag, at, direction = seen
        prior = fires.get(tag)
        if prior is None or prior[0] <= at:
            fires[tag] = (at, direction)
    except Exception:
        log.exception("signal desk fill not noted for the re-fire hold")


def _desk_fires_from_ledger(conn) -> dict:
    """``{tag: (filled_at, direction)}`` for the desk's latest entry per tag.

    Read at boot so a restart cannot forget a fill a minute old and buy the
    same reading again. Never raises -- ``build`` is not inside any ``try`` --
    and an unreadable ledger answers ``{}``: the hold is a learning-integrity
    guard, the account-wide caps still bound the dollars, and refusing every
    desk entry on a read error would be the larger harm.
    """
    fires: dict = {}
    try:
        rows = conn.execute(
            """SELECT e.payload_json, f.qty, f.filled_at, c.occ_symbol
                 FROM fill f
                 JOIN order_events e ON e.order_id = f.order_id
                 JOIN option_contract c ON c.contract_id = f.contract_id
                WHERE f.qty > 0""").fetchall()
    except Exception:
        log.exception("could not read the desk's last fills; the re-fire hold "
                      "starts empty")
        return fires
    for payload, _qty, filled_at, occ in rows:
        try:
            tag = (json.loads(payload or "{}").get("meta") or {}).get("carried_by")
            if tag not in DESK_TAGS or not occ or occ[-9] not in ("C", "P"):
                continue
            at = dt.datetime.fromisoformat(filled_at)
            if at.tzinfo is None:
                continue
        except (TypeError, ValueError, AttributeError, IndexError):
            continue
        prior = fires.get(tag)
        if prior is None or prior[0] <= at:
            fires[tag] = (at, "up" if occ[-9] == "C" else "down")
    return fires


def _drive_fire_at(order) -> dt.datetime | None:
    """When this order actually opened the position, for the drive's clock.

    For an ordinary submitted order, the decision time IS when the position
    opened: it either filled this cycle or (a resting limit) did not fill at
    all, and ``_note_opening_drive`` below already refuses before this on
    ``not order.fills``. So the submitted path is untouched -- dated exactly
    as round 1 left it, from ``order.intent.submitted_at``.

    A ``DiscoveredBooking``'s decision time is NOT when the position opened.
    It is when this process (or an earlier one) decided to submit the order,
    and reconcile can report the fill anywhere from seconds to hours later --
    2026-09-25: order ``44e02fd4...`` submitted 11:26:09, filled at the venue
    11:56:07, 30 minutes apart. Dating the row from the decision instead of
    the fill was the surviving half of survivor 0: with nothing else on file
    that morning, the row landed at 11:26:09 and a candidate at 11:58:16 read
    as 32 minutes later instead of the 2 minutes 9 seconds it actually was,
    clearing the 30-minute gate the rule would have refused.

    So a discovered booking is dated from the venue fill time of the leg it
    NEWLY booked -- ``fill_keys``-filtered exactly as
    ``_note_discovered_decision`` filters its own ``new_buys``, so a reconcile
    that only re-reports an already-booked leg cannot supply a stale
    ``filled_at`` for a leg that opened nothing new this call. ``None`` when
    there is no such leg (a discovered SELL, or every leg already booked):
    the caller then has nothing to date the row from and must not fall back
    to the (still wrong) submission time.
    """
    if isinstance(order, DiscoveredBooking):
        keys = tuple(getattr(order, "fill_keys", ()) or ())
        new_buys = [f for i, f in enumerate(order.fills or ())
                   if i < len(keys) and keys[i] and f.quantity > 0
                   and f.filled_at is not None and f.filled_at.tzinfo is not None]
        if not new_buys:
            return None
        return max(f.filled_at for f in new_buys)
    return order.intent.submitted_at or order.submitted_at


def _note_opening_drive(drive_log: OpeningDriveLog, order) -> None:
    """Write the day to disk once the order has actually become a position.

    On the fill, not on the submission and not on the proposal. A risk rejection
    is not a fire, and neither is a limit that rests and never trades: the
    simulator returns ACCEPTED for an order whose limit did not reach the
    market, and three of this morning's twelve orders rested. Burning the day on
    one of those would retire the strategy for the session having taken no
    position at all -- and the twelve-minute window would be long gone by the
    time anyone noticed.

    The docstring said "once the venue has actually taken the order" while the
    code accepted a resting one, which is the gap this closes.

    In dry run nothing fills, so nothing is recorded and the drive re-proposes
    on each cycle inside the window. That is the same behaviour every other path
    has in dry run, and it is the correct one: the "once daily" rule is about
    positions, and in dry run there are none.

    ``at`` -- when the row says the position opened -- comes from
    :func:`_drive_fire_at`, not from ``order.intent.submitted_at`` directly:
    see that function for why a discovered booking must be dated from its
    venue fill rather than its decision time (VALIDATE-0927 survivor 0, round
    2). ``None`` from it means this order has no newly-booked leg to date the
    row from (a discovered SELL, or a reconcile of an already-booked leg), and
    nothing is recorded -- the same "no position, no row" rule the ``not
    order.fills`` guard above already applies.
    """
    meta = order.intent.meta or {}
    if meta.get("strategy") != OPENING_DRIVE or meta.get("exit"):
        return
    if not order.fills:
        return
    at = _drive_fire_at(order)
    if at is None:
        return
    drive = meta.get("drive", {})
    drive_log.record(
        market_date(at),
        occ_symbol=order.intent.legs[0].quote.occ_symbol,
        direction=str(drive.get("direction", "unknown")),
        move=drive.get("move"),
        at=at,
        # The chart verdict this fire was made on (CHART-GATE), when the gate was on.
        chart=drive.get("chart") if isinstance(drive.get("chart"), dict) else None,
    )


# ----------------------------------------------------------------------------- MACD/RSI
# The operator's reversal rule on PAPER (docs/macd-rsi.md). A decision to run it, not a measured edge:
# the repository's own 8-year study of a near cousin found none. Everything below is inert unless
# `macd_rsi_enabled` is true (paper only: a prod profile pins it false), and with the switch off
# the proposer, the recorder and the exit hooks add nothing to any cycle.

MACD_RSI_BOOT_KEYS: tuple[str, ...] = (
    "macd_rsi_enabled", "macd_rsi_indicator_exit_enabled", "macd_rsi_rsi_low",
    "macd_rsi_rsi_high", "macd_rsi_rsi_exit", "macd_rsi_adx_flat", "macd_rsi_first_signal_min",
    "macd_rsi_last_signal_min", "macd_rsi_max_fires_per_day", "macd_rsi_cooloff_min",
    "macd_rsi_take_profit_dollars", "macd_rsi_min_dte")
"""The keys the MACD/RSI strategy is made of, in the order the boot line shows them."""


@dataclass
class MacdRsiCycle:
    """What the proposer concluded this cycle, handed to the recorder stage that runs after the tick.

    ``note`` is why the rule was not read at all (the switch, the money gate, the bars mode);
    ``decision`` is the rule's reading of the slot that has just closed; ``outcome`` is how far a
    signal got before the engine's risk rules saw it (``blocked:<why>``, ``no-contract``,
    ``proposed``). The recorder turns ``proposed`` into ``refused-by-<rules>`` or ``filled`` from
    the engine's ``priced_candidates`` and ``orders``.
    """

    at: dt.datetime
    day: dt.date
    note: str | None = None
    profile: object | None = None
    decision: object | None = None
    signal_key: str | None = None
    outcome: str = "none"
    detail: str | None = None
    intent: OrderIntent | None = None
    occ: str | None = None
    limit: float | None = None
    qty: int | None = None
    entry_ask: float | None = None


@dataclass
class MacdRsiRuntime:
    """The strategy's wiring: its durable log, this cycle's record, and what has been said once.

    One object, built in ``build``, shared by the proposer (writes ``cycle``), the ledger hook
    (writes ``log``), the exit hooks (read ``log``) and ``Application._record_macd_rsi`` (reads
    ``cycle``, writes the table). Nothing here is relied on across a restart: the log is a file and
    the ledger re-seeds it.
    """

    log: MacdRsiLog
    cycle: MacdRsiCycle | None = None
    said: set = field(default_factory=set)


def _macd_rsi_read(config: dict, state, bar_stage, at: dt.datetime) -> MacdRsiCycle:
    """The rule's reading of the slot that has just closed, or why it was not read. Never raises
    past the caller's guard; pure apart from the bar book read.

    The order of the refusals is the order of what is cheapest and most decisive: the switch, the
    money gate (:func:`tbot.compute.money_gate.real_money_refusal`, the very question the drive and
    the signal desk ask), the bars mode, then the rule itself. Bars come from the Webull book's FINAL
    one-minute series only, mode ``on`` only: any other mode is a refusal that says so, never a
    fallback to another provider (CLAUDE.md section 2).
    """
    cyc = MacdRsiCycle(at=at, day=market_date(at))
    if config.get("macd_rsi_enabled", False) is not True:
        cyc.note = "switched off in configuration (macd_rsi_enabled)"
        return cyc
    venue = getattr(state, "venue_status", None)
    refusal = real_money_refusal(config, venue_is_remote=None if venue is None
                                 else bool(venue.remote))
    if refusal is not None:
        cyc.note = f"money gate: {refusal}"
        return cyc
    mode = getattr(bar_stage, "mode", "off") if bar_stage is not None else "off"
    if mode != "on":
        cyc.note = (f"the Webull bar book is {mode!r}, not 'on' (TBOT_WEBULL_BARS=on): the rule has "
                    f"no bars it may read, and reads no other provider")
        return cyc
    profile = macd_rsi_profile(config, str(config.get("symbol") or DEFAULTS["symbol"]))
    cyc.profile = profile
    series = bar_stage.trading_series("1m", at)
    decision = macd_rsi_evaluate([] if series is None else list(series.bars), profile, at)
    if series is None and decision.status in ("no-bars", "stale"):
        decision = replace(decision, reason=f"no usable Webull one-minute series "
                                            f"({bar_stage.reason('1m', at)})")
    cyc.decision = decision
    return cyc


def _macd_rsi_intents(
    snapshot: ChainSnapshot, result: CycleResult, *, config: dict, state: DashboardState,
    runtime: MacdRsiRuntime, surface, asof: dt.date, view=None, bar_stage=None,
) -> list[OrderIntent]:
    """The MACD/RSI strategy's proposal for this cycle: one intent at most, or none.

    An isolated proposer beside :func:`_opening_drive_intents`, NOT a signal-desk tag (the desk
    holds a chart-carried reading under the chart cap and clears it against the learned acting
    threshold, so a desk tag would silently never act). It shares the drive's CONTRACT SELECTION and
    PRICING and nothing else: :func:`select_contract` with a reading whose direction is the
    signal's, the drive's budget, held and cool-off sets, ``reprice`` then ``entry_limit``, R6's
    friction line on the offered limit. Every intent it builds still faces all of ``evaluate``.

    Order of the gates, each recorded as the signal's outcome: the signal itself (a bar that has just
    closed, never the forming one; a signal older than one bar is dropped inside ``decide``), this
    exact signal not already taken, the per-day fires cap, at most ONE open MACD/RSI position, the
    cool-off after any MACD/RSI sale, the capability ladder, the data-quality reading, then the
    contract. Never raises: the caller wraps it and a failing stage is recorded.
    """
    cyc = _macd_rsi_read(config, state, bar_stage, result.at)
    runtime.cycle = cyc
    decision = cyc.decision
    if decision is None or not decision.is_signal:
        return []
    key = decision.signal_key
    cyc.signal_key = key
    day = cyc.day

    def say(text: str) -> None:
        # Filed with the cycle's other findings (the refusals page reads `errors`): a signal that
        # stopped before the risk rules is exactly what the operator asks about next morning.
        result.errors.append(f"macd_rsi: {decision.side} signal {key}: {text}")

    def blocked(why: str) -> list[OrderIntent]:
        cyc.outcome, cyc.detail = f"blocked:{why}", None
        say(f"not ordered, {why}")
        return []

    if runtime.log.has_taken(day, key):
        return blocked("this signal was already taken")
    cap = cyc.profile.max_fires_per_day
    fires = runtime.log.fires_on(day)
    if fires >= cap:
        return blocked(f"fires cap ({fires} of {cap} today)")
    held_macd = runtime.log.open_position(getattr(state, "portfolio", None))
    if held_macd is not None:
        return blocked(f"one MACD/RSI position at a time (holding {held_macd})")
    last_sale = runtime.log.last_sale_at()
    cool = float(config.get("macd_rsi_cooloff_min", 0.0) or 0.0)
    if last_sale is not None and cool > 0.0:
        waited = (result.at - last_sale).total_seconds() / 60.0
        if waited < cool:
            return blocked(f"cool-off ({waited:.0f} of {cool:.0f} minutes since the last "
                           f"MACD/RSI sale)")
    qty = _sized_for_level(1, result.level)
    if qty <= 0:
        return blocked(f"the capability ladder's level {result.level} sizes it to {qty}")
    accuracy = view.accuracy if view is not None else None
    if accuracy is None:
        return blocked("this cycle has no data-quality assessment to price against")
    if not accuracy.is_tradeable:
        return blocked(f"data accuracy {accuracy.score:.0%} is too low to price a trade")

    now = snapshot.ingest_ts
    vols = view.vols if view is not None else None
    budget = drive_budget(config, affordable_cap(
        config, getattr(state, "portfolio", None), getattr(state, "marks", None)),
        _float_in_force(state))
    held = held_contracts(getattr(state, "portfolio", None))
    cooled = dict(getattr(result, "cooled_off", None) or {})
    reading = DriveReading(
        at=result.at.astimezone(ET), fires=True, in_window=True, direction=decision.direction,
        move=None, session_open=None, last=decision.reading.close, why=decision.reason,
        bar_age_s=decision.reading.age_s)

    def _offer(q: OptionQuote) -> EntryLimit | None:
        try:
            rq = reprice(q, surface=surface, live_spot=snapshot.spot, asof=asof,
                         staleness_s=snapshot.data_age_s, now=now)
            if rq is None:
                return None
            return entry_limit(rq, view.mark(q.occ_symbol) if view is not None else None)
        except Exception:
            log.warning("macd_rsi: could not price %s against the budget; judged on its recorded "
                        "ask", getattr(q, "occ_symbol", q), exc_info=True)
            return None

    def _offered_price(q: OptionQuote) -> float | None:
        el = _offer(q)
        return None if el is None else el.price

    # This strategy's own expiry floor (`macd_rsi_min_dte`): the drive's selection is handed a book
    # without the shorter expiries, so every other stage (window, rich skip, decay ceiling, delta
    # band, liquidity, budget, cost gate, held, cool-off) runs unchanged on what is left. Nothing
    # falls back to a shorter expiry when none qualifies: the signal records "no contract: min_dte".
    min_dte = cyc.profile.min_dte
    longer = [q for q in snapshot.quotes if (q.expiry - asof).days >= min_dte]
    book = snapshot if len(longer) == len(snapshot.quotes) else replace(snapshot, quotes=longer)
    quote = (select_contract(book, reading, asof=asof, config=config, vols=vols,
                             budget=budget, offered=_offered_price, held=held, cooled_off=cooled,
                             float_in_force=_float_in_force(state))
             if longer else None)
    if quote is None:
        sentence = None
        if not longer:
            listed = sorted({(q.expiry - asof).days for q in snapshot.quotes})
            sentence = (f"no contract: min_dte {min_dte}: the book lists no expiry with at least "
                        f"{min_dte} days to expiry (listed: "
                        f"{', '.join(map(str, listed[-6:])) or 'none'} days)")
        else:
            try:
                funnel = drive_funnel(book, reading, asof=asof, config=config, vols=vols,
                                      budget=budget, offered=_offered_price, held=held,
                                      cooled_off=cooled, float_in_force=_float_in_force(state))
                sentence = f"min_dte {min_dte}: {funnel.sentence()}"
            except Exception:
                log.warning("macd_rsi: could not count the selection funnel", exc_info=True)
        cyc.outcome = "no-contract"
        cyc.detail = sentence or "no contract passed the opening drive's filters"
        say(f"no order, {cyc.detail}")
        return []
    cyc.occ, cyc.entry_ask = quote.occ_symbol, quote.ask

    rp = reprice(quote, surface=surface, live_spot=snapshot.spot, asof=asof,
                 staleness_s=snapshot.data_age_s, now=now)
    if rp is None:
        cyc.outcome, cyc.detail = "no-contract", f"{quote.occ_symbol} could not be repriced"
        say(f"no order, {cyc.detail}")
        return []
    mark = view.mark(quote.occ_symbol) if view is not None else None
    el = entry_limit(rp, mark, max_cost=budget)
    if el is None:
        over = entry_limit(rp, mark)
        cyc.outcome = "no-contract"
        cyc.detail = (f"{quote.occ_symbol}'s {over.basis} limit ${over.price * 100.0:.2f} is over "
                      f"the ${budget:.2f} budget" if over is not None else
                      f"{quote.occ_symbol} is offered above fair value")
        say(f"no order, {cyc.detail}")
        return []
    friction = quote.round_trip_friction()
    if friction is None:
        cyc.outcome = "no-contract"
        cyc.detail = (f"{quote.occ_symbol}'s round-trip friction is unknown (no usable bid/ask), so "
                      f"the cost of the trade cannot be measured and no order is placed")
        say(f"no order, {cyc.detail}")
        return []
    confidence = min(MACD_RSI_CONFIDENCE, float(result.level.confidence_ceiling))
    vr = vols.get(quote.expiry) if vols else None
    vol_meta = None if vr is None else {
        "richness": str(vr.richness), "implied": vr.implied,
        "realised": vr.realised, "premium": vr.premium}
    r = decision.reading
    intent = OrderIntent(
        legs=[Leg(quote=quote, side=Side.BUY)],
        quantity=qty,
        limit_price=el.price,
        submitted_at=now,
        profit_target=friction * config["target_friction_multiple"],
        quote_age_s=snapshot.quote_age_for(quote),
        underlying_age_s=underlying_age_s(snapshot, state, result.at),
        meta={"strategy": MACD_RSI, "carried_by": MACD_RSI, "event_class": MACD_RSI,
              "limit_basis": el.basis, "limit_recorded": el.recorded, "limit_shift": el.shift,
              "confidence": confidence, "volatility": vol_meta, "agreement": "single",
              "headline": decision.line(), "signal_key": key,
              "repriced": {quote.occ_symbol: rp.theo},
              "greeks": {"delta": quote.delta, "theta": quote.theta,
                         "vega": quote.vega if quote.vega_known else None,
                         "iv": quote.iv if quote.iv_known else None},
              "macd_rsi": {
                  "side": decision.side, "signal": decision.signal_name, "signal_key": key,
                  "bar_ts": r.bar_ts.astimezone(ET).isoformat(),
                  "closes_at": r.closes_at.astimezone(ET).isoformat(),
                  "rsi": r.rsi, "hist": r.hist, "hist_prev": r.hist_prev, "adx": r.adx,
                  "move_pct": r.move_pct, "move_mult": r.move_mult, "reason": decision.reason,
                  # The three BarReading fields this dict never carried (RAW-FEATURE-CAPTURE,
                  # 7 Nov 2026): `rsi_prev`, the raw MACD line, and the bar two closes back.
                  # Named `macd`/`macd_signal` rather than `signal`/`macd_rsi` to avoid colliding
                  # with the keys already taken above and one level up.
                  "rsi_prev": r.rsi_prev, "macd": r.macd, "macd_signal": r.signal,
                  "hist_prev2": r.hist_prev2,
                  # Bar freshness/gap metadata and the Decision's own window reading
                  # (MR-MAXIMAL-CAPTURE, 13 Nov 2026,
                  # docs/STRATEGY-DATA-MAXIMAL-CAPTURE-PLAN-2026-11-13.md Tier 1 item 5):
                  # none of the four reached this dict before tonight, though all four were
                  # already computed every cycle a signal fires.
                  "age_s": r.age_s, "holes": r.holes, "in_window": decision.in_window,
                  "slot_ts": (decision.slot_ts.astimezone(ET).isoformat()
                             if decision.slot_ts is not None else None)},
              "factors": {MACD_RSI: confidence}},
    )
    cyc.intent, cyc.outcome, cyc.detail = intent, "proposed", None
    cyc.limit, cyc.qty = el.price, qty
    say(f"proposed {quote.occ_symbol} at ${el.price:.2f} ({decision.reason})")
    return [intent]


def _long_term_direction(*, config: dict, bar_stage, venue_status,
                         at: dt.datetime) -> LongTermDirection:
    """``long_term``'s OWN direction this cycle (SEGREGATION Group B, 11 Nov 2026), for both of
    its readers: the real proposer (:func:`_long_term_intents`) and the parameter-candidate
    context (``Application._build_long_term_candidate_context``), so the two cannot drift.

    Until 11 Nov 2026 both read ``state.opening_drive`` -- the opening drive's own reading, a
    shadow strategy's belief -- and bought whatever it said. Now: the Webull bar book's FINAL
    one-minute series at the cycle's own clock (``at``), the shared market data every strategy
    may read, handed to :func:`tbot.paper_trading.compute.long_term.read_direction`. Mode ``on`` only (the
    mode the live bot runs): in ``shadow``/``off``, or with no stage, there is no direction and
    no other provider is asked -- the MACD/RSI rule's own precedent (``_macd_rsi_read``), and
    never two sources inside one decision (CLAUDE.md section 2). No request is made here:
    ``trading_series`` reads what ``_BarStage.refresh`` already fetched this cycle.

    A decoupling, not a better signal: see ``tbot.paper_trading.compute.long_term``'s module docstring.
    """
    mode = getattr(bar_stage, "mode", "off") if bar_stage is not None else "off"
    if mode != "on":
        return LongTermDirection(
            direction=None, move=None,
            why=(f"the Webull bar book is {mode!r}, not 'on' (TBOT_WEBULL_BARS=on): long_term "
                 f"has no one-minute tape it may read, and reads no other provider"))
    series = bar_stage.trading_series("1m", at)
    venue_is_remote = None if venue_status is None else bool(venue_status.remote)
    # LONG-TERM-ENTRY-RECORD (24 Nov 2026): the tape this reading was made from is handed on (record only), so the
    # entry record is built from it and the bar book is never asked a second time.
    return replace(long_term_read_direction(series, now=at, config=config, venue_is_remote=venue_is_remote),
                   tape=series)


CHAIN_HOT_MAX_DTE_PAPER = 21
"""The hot band's last day to expiry on a non-prod profile: the value ``build`` hands the chain builder
(``SelectionBand(hot_max_dte=21)``, 17 Nov 2026 mitigation). A prod profile keeps the dataclass's own
default (45). Read ONLY by :func:`_chain_book_tier`, which labels an order's quote; the band itself is
built where it always was, and ``tests/test_an_entry_order_left_no_trace_of_the_quote_it_was_priced_from.py``
builds the application and fails if the two ever differ."""


def _chain_book_tier(source: str | None, dte: int | None, config: Mapping[str, Any]) -> str | None:
    """``"hot"`` or ``"warm"``: the tier of the chain book a contract with ``dte`` days to expiry sits
    in, for the record on an entry order (RD20-4, 20 Nov 2026). ``None`` when the book is not the Webull
    chain (no other source has tiers: unknown is not hot) or the days are not a count.

    The comparison is the builder's own (``0 <= dte <= band.hot_max_dte``, ``webull_chain``). Record
    only: nothing reads it back into a decision. Never raises."""
    try:
        if source != WEBULL_CHAIN_SOURCE_NAME:
            return None
        if isinstance(dte, bool) or not isinstance(dte, int) or dte < 0:
            return None
        hot_max = (SelectionBand().hot_max_dte if config.get("profile") == "prod"
                   else CHAIN_HOT_MAX_DTE_PAPER)
        return "hot" if dte <= hot_max else "warm"
    except Exception:
        return None


_LONG_TERM_SHADOW_FAULTS: dict[str, dict] = {}
"""Faults while recording ONE lot's give-back or trend shadow row that this process has logged, by kind, exception class
and the first ``_SHADOW_FAULT_MESSAGE_CHARS`` characters of the message (so "database is locked", a passing fault, does
not hide "no such table", a dead one): the instant of the last WARNING (monotonic), and the lot records and cycles that
failed since it (F7, 24 Nov 2026)."""

_SHADOW_FAULT_MESSAGE_CHARS = 60
_SHADOW_FAULT_RELOG_S = 3600.0
"""A fault that stays is said again at WARNING once an hour, with how many lot records and cycles it has cost since the
last line: never silent for ever."""
_SHADOW_FAULT_KEYS_MAX = 50
"""A message that changes every cycle must not grow the table or the log: past this many keys a new fault is keyed by
kind and class alone."""


def _shadow_fault_now() -> float:
    return time.monotonic()


def _log_long_term_shadow_fault(kind: str, snapshot: object, exc: Exception,
                                cycle: dt.datetime | None = None) -> None:
    """Say that one ``long_term`` lot's shadow row could not be written: a WARNING with the traceback the first time a
    cause is seen, DEBUG for the repeats, and one more WARNING an hour after the last one, with the count of lot records
    and cycles that failed since (a cause is the exception class plus the start of its message). Never raises."""
    try:
        lot = snapshot.get("occ_symbol", "?") if isinstance(snapshot, dict) else "?"
        try:
            text = str(exc)
        except Exception:
            text = "?"
        key = f"{kind}:{type(exc).__name__}:{text[:_SHADOW_FAULT_MESSAGE_CHARS]}"
        if key not in _LONG_TERM_SHADOW_FAULTS and len(_LONG_TERM_SHADOW_FAULTS) >= _SHADOW_FAULT_KEYS_MAX:
            key = f"{kind}:{type(exc).__name__}"
        now = _shadow_fault_now()
        fault = _LONG_TERM_SHADOW_FAULTS.get(key)
        if fault is None:
            _LONG_TERM_SHADOW_FAULTS[key] = {"at": now, "lots": 0, "cycles": 0, "cycle": cycle}
            log.warning("long_term %s shadow: recording the row of %s failed (%s: %s); the other lots' rows and "
                        "trading are unaffected; this cause is logged again at most once an hour, with a count",
                        kind, lot, type(exc).__name__, text, exc_info=True)
            return
        fault["lots"] += 1
        if cycle is None or cycle != fault["cycle"]:
            fault["cycles"] += 1
            fault["cycle"] = cycle
        if now - fault["at"] >= _SHADOW_FAULT_RELOG_S:
            log.warning("long_term %s shadow: still failing (%s: %s): %d lot record(s) over %d cycle(s) since the last "
                        "line, the latest for %s; the other lots' rows and trading are unaffected",
                        kind, type(exc).__name__, text, fault["lots"], fault["cycles"], lot, exc_info=True)
            fault.update(at=now, lots=0, cycles=0)
        else:
            log.debug("long_term %s shadow: recording the row of %s failed again: %s", kind, lot, text)
    except Exception:
        log.debug("long_term shadow: the fault logger itself failed", exc_info=True)


_GATE_FIRST_RECORD_FAULTS: set[str] = set()
"""Causes of a gate-first RECORDING fault (the table missing, a lock, a bad value) this process has logged:
one traceback per cause, not one per cycle."""

_GATE_FIRST_CARRIER_FAULTS: set[str] = set()
"""Causes of a fault while BUILDING the alternatives, logged once per cause per process."""


def _long_term_gate_first_carrier(intent: OrderIntent, snapshot: ChainSnapshot, *, config: dict,
                                  direction: str, asof: dt.date, profile, held, cooled
                                  ) -> GateFirstAlternatives | None:
    """The alternatives to this cycle's live ``long_term`` pick, for the gate-first record (LONG-TERM-GATE-FIRST-SHADOW,
    wave 3, row 17); ``None`` while the record is off. **Never raises and never changes the live intent.**

    On only while ``long_term_gate_first_shadow_enabled`` is ``True`` on the ``paper`` profile (the pin's second
    lock). The contracts are ranked by :func:`tbot.paper_trading.compute.long_term.rank_contracts` (built on
    ``pick_contract``, which is not edited) with the SAME ``held`` and ``cooled`` the live pick used, and each one
    after the live pick becomes an intent by ``dataclasses.replace`` of the live ``intent``: the same quantity,
    underlying age and tag, repriced at its own ask, its own take-profit target, its own quote age, and a meta whose
    quote-specific values are its own. **No new order-object construction site** (the order-site counts of this module do not move), and the
    meta carries ``gate_first_shadow: True`` so an alternative that ever reached a submit would say what it was. The
    engine stamps the cycle's clock on each before the rules see it, as it does for the live candidate.
    """
    try:
        if config.get("long_term_gate_first_shadow_enabled") is not True or config.get("profile") != PAPER:
            return None
        ranked = long_term_rank_contracts(
            snapshot.quotes, direction, asof=asof, config=config, profile=profile, held=held,
            cooled_off=cooled, limit=GATE_FIRST_MAX_EXAMINED + 2)
        live_occ = intent.legs[0].quote.occ_symbol
        built = []
        for quote in ranked:                      # named `quote`: tests/test_iv_known_was_written_by_five_and_read_by_nobody.py
            # evaluates the `iv` expression below with the name `quote` bound, exactly as written
            if quote.occ_symbol == live_occ:
                continue
            age = snapshot.quote_age_for(quote)
            meta = dict(intent.meta or {})
            meta["headline"] = f"long-term {'call' if direction == 'up' else 'put'}: {quote.occ_symbol}"
            meta["greeks"] = {"delta": quote.delta, "theta": quote.theta,
                              "vega": quote.vega if quote.vega_known else None,
                              "iv": quote.iv if quote.iv_known else None}
            detail = dict(meta.get("long_term") or {})
            detail.pop("entry_record", None)          # the live pick's record is not this contract's
            detail.update(dte=quote.dte(asof), delta=quote.delta, cost=long_term_contract_cost(quote),
                          spread_fraction=quote.spread_fraction, quote_age_s=age,
                          quote_stamp=quote.fetched_at.isoformat() if quote.fetched_at is not None else None,
                          carried=quote.carried,
                          book_tier=_chain_book_tier(snapshot.source, quote.dte(asof), config))
            meta["long_term"] = detail
            meta["gate_first_shadow"] = True
            built.append(replace(
                intent, legs=[Leg(quote=quote, side=Side.BUY)], limit_price=quote.ask,
                profit_target=profile.take_profit_fraction * quote.ask * 100.0, quote_age_s=age,
                meta=meta))
        return GateFirstAlternatives(intents=tuple(built[:GATE_FIRST_MAX_EXAMINED + 1]),
                                     ranked_total=len(ranked))
    except Exception as exc:
        cause = f"{type(exc).__name__}: {exc}"
        if cause not in _GATE_FIRST_CARRIER_FAULTS:
            _GATE_FIRST_CARRIER_FAULTS.add(cause)
            log.exception("gate-first record: the alternatives could not be built (%s); the live pick is "
                          "unchanged and no record is written this cycle", cause)
        return None


def _long_term_intents(snapshot: ChainSnapshot, result: CycleResult, *, config: dict,
                       state: DashboardState, log: LongTermLog, asof: dt.date,
                       bar_stage=None, view=None, macd_cycle=None,
                       iv_history=None) -> list[OrderIntent]:
    """The long-term strategy's proposal for this cycle (LONG-TERM, 27 Oct 2026): one intent
    at most, or none.

    An isolated proposer beside the opening drive and MACD/RSI, sharing NOTHING of their
    machinery and reading NONE of their readings. Its direction is its own read of the shared
    one-minute tape (:func:`_long_term_direction`, ``bar_stage`` at ``result.at``). Until
    11 Nov 2026 it was the opening drive's own ``.direction``, read off ``state.opening_drive``
    every cycle -- a shadow strategy's belief deciding what the one strategy placing real paper
    orders bought (SEGREGATION Group B, ``docs/SEGREGATION-PLAN-2026-11-11.md``; guarded by
    ``tests/test_long_term_cannot_read_a_shadow_strategys_decision.py`` and
    ``tests/test_long_term_bought_whatever_direction_the_opening_drive_read.py``). The rule is
    the one the drive's read applied that day, with numbers ``long_term`` now owns: a
    decoupling, not a better signal.

    Every intent it builds still faces the FULL ``RULES`` list (R2, R6 -- its own target, see
    ``cost_gate.cost_gate(long_term=True)`` -- R7, R15, R16 -- carved out, see
    ``rules.r16_operator_limits`` -- R17, R20 -- its own daily cap -- and every other live rule):
    no shortcut around the risk engine.

    **PAPER EXPERIMENT, NOT A MEASURED EDGE.** See ``tbot.paper_trading.compute.long_term``'s module docstring:
    every real variant tested lost money on 21 sessions, below the 30-session floor. Never
    raises: the caller wraps it and a failing stage is recorded.
    """
    if config.get("long_term_enabled", False) is not True:
        return []
    direction_reading = _long_term_direction(
        config=config, bar_stage=bar_stage, venue_status=getattr(state, "venue_status", None),
        at=result.at)
    direction = direction_reading.direction

    def say(text: str) -> None:
        result.errors.append(f"long_term: {text}")

    if direction is None:
        return []
    day = market_date(result.at)
    profile = long_term_profile(config)
    cap = profile.max_fires_per_day
    fires = log.fires_on(day)
    if fires >= cap:
        say(f"not ordered, fires cap ({fires} of {cap} today)")
        return []
    # F4 (28 Oct 2026): the SAME two hard constraints the opening drive's and MACD/RSI's own
    # pickers already apply, before anything is ranked -- a contract the book holds, or one the
    # engine will refuse this tick for a re-buy cool-off (held_contracts/result.cooled_off, the
    # generic resources every proposer already reads; see tbot.compute.drive_next_best).
    held = held_contracts(getattr(state, "portfolio", None))
    cooled = dict(getattr(result, "cooled_off", None) or {})
    quote = long_term_pick_contract(snapshot.quotes, direction, asof=asof, config=config,
                                    profile=profile, held=held, cooled_off=cooled)
    if quote is None:
        say(f"no contract: direction {direction}, dte {profile.min_dte}-{profile.max_dte}, "
            f"cap ${profile.max_cost_per_contract:.0f}")
        return []
    friction = quote.round_trip_friction()
    if friction is None:
        say(f"no order, {quote.occ_symbol}'s round-trip friction is unknown (no usable bid/ask)")
        return []
    cost = long_term_contract_cost(quote)
    target = profile.take_profit_fraction * quote.ask * 100.0
    quote_age = snapshot.quote_age_for(quote)
    # LONG-TERM-ENTRY-RECORD (24 Nov 2026), record only: what the market looked like at this buy, built from values
    # the cycle already holds, plus ONE read of earlier sessions' ATM IV from the ledger per Eastern date (the shared
    # connection, the write lock with a 0.2 s wait: `EntryIvHistory`); `None` (no key) with the switch off, and then
    # nothing is read; never raises (`entry_record_for`).
    entry_record = entry_record_for(
        enabled=config.get("long_term_entry_record_enabled") is True, at=result.at,
        series=getattr(direction_reading, "tape", None), snapshot=snapshot, quote=quote, profile=profile, asof=asof,
        state=state, view=view, macd_cycle=macd_cycle, iv_history=iv_history, atm_iv_of=recorder_atm_iv)
    intent = OrderIntent(
        legs=[Leg(quote=quote, side=Side.BUY)],
        quantity=1,
        # A marketable buy limit at the printed ask: already crosses the spread fully, so there
        # is no rounding ambiguity (CLAUDE.md section 4: "round in the direction that fills").
        limit_price=quote.ask,
        submitted_at=snapshot.ingest_ts,
        profit_target=target,
        quote_age_s=quote_age,
        underlying_age_s=underlying_age_s(snapshot, state, result.at),
        meta={"strategy": LONG_TERM, "carried_by": LONG_TERM, "event_class": LONG_TERM,
              "direction": direction,
              "headline": f"long-term {'call' if direction == 'up' else 'put'}: "
                         f"{quote.occ_symbol}",
              # Unknown is not zero (CLAUDE.md section 2), same guard the opening drive and
              # MACD/RSI already apply to their own `greeks`: `vega_known`/`iv_known`, never a
              # bare `quote.vega`/`quote.iv`, so an unsolved book is never attributed as a
              # confident zero volatility move. Added LONG-TERM-GREEKS (9 Nov 2026) -- this
              # strategy's own trade record carried no greeks at all before this, confirmed by
              # grep against the pattern every other proposer already follows.
              "greeks": {"delta": quote.delta, "theta": quote.theta,
                         "vega": quote.vega if quote.vega_known else None,
                         "iv": quote.iv if quote.iv_known else None},
              # This strategy's own decision-time reading, every value already computed above,
              # surfaced for `long_term_decision_features` (SEGREGATION Group E, 11 Nov 2026;
              # docs/audit/research/long-term-decision-features-2026-11-11.md). Recorded only:
              # nothing reads it back into a decision.
              # `why` (STRATEGY-DATA-MAXIMAL-CAPTURE, 13 Nov 2026) is `LongTermDirection.why`,
              # this strategy's own reasoning sentence for `direction` -- already computed by
              # `_long_term_direction` above, surfaced here, never derived anew. `quote_age_s`/
              # `underlying_age_s` are NOT duplicated here: the real `OrderIntent` above already
              # carries them, and `tbot.learning.shadow.decision_features` reads them off the
              # intent directly (the same path `od_quote_age_s`/`od_underlying_age_s` use).
              "long_term": {"direction": direction, "dte": quote.dte(asof),
                            "target_dte": profile.target_dte, "delta": quote.delta,
                            "cost": cost, "spread_fraction": quote.spread_fraction,
                            "fires_today": fires, "fires_cap": cap,
                            "why": direction_reading.why,
                            # RD20-4 (20 Nov 2026), record only: what the order was priced from, so
                            # cancels per fill by quote age and by chain tier can be read from
                            # `order_events` (the intent's own `quote_age_s` is an attribute and never
                            # reached the payload). `quote_stamp` is `OptionQuote.fetched_at` (the start of
                            # the read that fetched the row) as ISO text; `carried` is the quote's flag as
                            # it is (None: the source never says, not "not carried"); `book_tier` is None
                            # for any book but the Webull chain.
                            "quote_age_s": quote_age,
                            "quote_stamp": (quote.fetched_at.isoformat()
                                            if quote.fetched_at is not None else None),
                            "carried": quote.carried,
                            "book_tier": _chain_book_tier(snapshot.source, quote.dte(asof), config),
                            **({} if entry_record is None else {"entry_record": entry_record})},
              "factors": {LONG_TERM: 1.0}},
    )
    say(f"proposed {quote.occ_symbol} at ${quote.ask:.2f} (direction {direction}, cost "
       f"${cost or 0:.0f})")
    # LONG-TERM-GATE-FIRST-SHADOW (wave 3, row 17): hand the engine the alternatives to the live pick, for the
    # record of what a gate-first picker would have picked. After the live intent is complete, in its own guard
    # that never raises, and on the result, never in the returned list: the live intent is returned exactly as it
    # was built above.
    carrier = _long_term_gate_first_carrier(
        intent, snapshot, config=config, direction=direction, asof=asof, profile=profile, held=held,
        cooled=cooled)
    if carrier is not None:
        with contextlib.suppress(Exception):          # a result with no such field must not cost the live intent
            result.long_term_alternatives = carrier
    return [intent]


def _note_long_term(ltlog: LongTermLog, order) -> None:
    """Remember a long-term entry fill (a lot), or the sale of one, on the ledger hook.

    LONG-TERM (27 Oct 2026). The same shape as ``_note_macd_rsi``: idempotent on the lot, so a
    fill reported twice is one lot. A SALE is noted only when this strategy holds an open lot of
    that contract (another strategy's sale starts nothing here). Never raises: it is on the
    ledger path.
    """
    try:
        meta = order.intent.meta or {}
        fills = [f for f in (order.fills or ())
                if getattr(f, "filled_at", None) is not None and f.filled_at.tzinfo is not None]
        if not fills:
            return
        if meta.get("exit"):
            for f in fills:
                ltlog.note_sale(f.occ_symbol, f.filled_at)
            return
        if meta.get("strategy") != LONG_TERM:
            return
        side = "call" if meta.get("direction") == "up" else "put"
        for f in fills:
            if f.quantity > 0:
                ltlog.note_entry(market_date(f.filled_at), occ=f.occ_symbol,
                                 filled_at=f.filled_at, side=side, qty=int(f.quantity),
                                 venue=getattr(f, "venue", None))
    except Exception:
        log.exception("a long-term fill was not noted; the strategy's log is re-derived from "
                      "the ledger at the next start")


def _note_macd_rsi(mlog: MacdRsiLog, order) -> None:
    """Remember a MACD/RSI entry fill (a lot) or the sale of one, on the ledger hook.

    Runs on every order the engine hands the ledger, submitted or discovered, beside
    :func:`_note_opening_drive`; idempotent on the lot, so a fill reported twice is one lot. A SALE
    is noted only when this strategy holds an open lot of that contract (another strategy's sale
    starts no cool-off). Never raises: it is on the ledger path.
    """
    try:
        meta = order.intent.meta or {}
        fills = [f for f in (order.fills or ())
                 if getattr(f, "filled_at", None) is not None and f.filled_at.tzinfo is not None]
        if not fills:
            return
        if meta.get("exit"):
            for f in fills:
                mlog.note_sale(market_date(f.filled_at), f.occ_symbol, f.filled_at)
            return
        if meta.get("strategy") != MACD_RSI:
            return
        side = (meta.get("macd_rsi") or {}).get("side")
        for f in fills:
            if f.quantity > 0 and side in ("call", "put"):
                mlog.note_entry(market_date(f.filled_at),
                                signal_key=str(meta.get("signal_key") or ""), occ=f.occ_symbol,
                                filled_at=f.filled_at, side=side, qty=int(f.quantity),
                                venue=getattr(f, "venue", None))
    except Exception:
        log.exception("a MACD/RSI fill was not noted; the strategy's log is re-derived from the "
                      "ledger at the next start")


def _macd_rsi_hooks(config: dict, bar_stage, runtime: MacdRsiRuntime):
    """``(exit_hook, take_profit_hook)`` for the engine, each ``None`` when it is not wanted.

    Built only while the strategy is on (``macd_rsi_enabled``), so a switched-off or prod process
    hands the engine nothing and its exit stage is byte for byte the one that existed before.

    * ``exit_hook(pos, now)``: for a position whose lots THIS strategy opened, the operator's "sell
      max money at the top" reading from the closed five-minute bars
      (:func:`tbot.shadow_learning.compute.macd_rsi.exit_reading`), as a verdict for ``should_exit``; ``None`` for
      any other position, so the indicator exit never touches another strategy's lot. Needs the
      Webull bar book in mode ``on``; otherwise the verdict is "unknown", which sells nothing.
    * ``take_profit_hook(pos)``: the dollars a contract above the price paid at which such a lot is
      sold (``macd_rsi_take_profit_dollars``), replacing the global quick-profit tier for those lots
      only; ``None`` for any other position.
    """
    if config.get("macd_rsi_enabled", False) is not True:
        return None, None
    profile = macd_rsi_profile(config, str(config.get("symbol") or DEFAULTS["symbol"]))
    exit_hook = None
    if config.get("macd_rsi_indicator_exit_enabled", False) is True:
        def exit_hook(pos, now):
            side = runtime.log.lot_side(pos)
            if side is None:
                return None
            if bar_stage is None or getattr(bar_stage, "mode", "off") != "on":
                return MacdRsiExitVerdict(
                    None, reason="no chart to read: the Webull bar book is not 'on'")
            series = bar_stage.trading_series("1m", now)
            if series is None:
                return MacdRsiExitVerdict(
                    None, reason=f"no chart to read: {bar_stage.reason('1m', now)}")
            er = macd_rsi_exit_reading(side, series.bars, opened_at=pos.opened_at or now,
                                       now=now, profile=profile)
            return MacdRsiExitVerdict(er.fired, bar_closes_at=er.bar_closes_at,
                                      reason=f"macd_rsi: {er.why}")

    def take_profit_hook(pos):
        return profile.take_profit_dollars if runtime.log.lot_side(pos) is not None else None

    return exit_hook, take_profit_hook


def _report_macd_rsi(config: dict, built_in: dict, rows: dict, env, *,
                     bar_stage_mode: str) -> str:
    """Say, at every boot, what the MACD/RSI strategy is, every number and where it came from.

    The line says plainly that this is a decision to run the operator's rule on paper and not a
    measured edge, that it is paper only (pinned off on a prod profile), and which switch rolls it
    back. A source that asked for a value the prod profile replaced is said so, never shown as
    obeyed. At ERROR when it is on but the Webull bar book is not ``on`` (it would read nothing).
    Never raises: this runs in ``build``.
    """
    try:
        sources = value_sources(MACD_RSI_BOOT_KEYS, built_in, rows, env=env)
        for key in MACD_RSI_BOOT_KEYS:
            asked = built_in.get(key)
            if str(sources[key]).startswith("settings row"):
                asked = rows[key]
            elif sources[key] == "environment":
                raw = (env or {}).get(f"TBOT_{key.upper()}")
                shipped = DEFAULTS.get(key)
                try:
                    if isinstance(shipped, bool):
                        asked = str(raw).strip().lower() in ("1", "true", "yes", "on")
                    elif isinstance(shipped, (int, float)):
                        asked = float(raw)
                    else:
                        asked = raw
                except (TypeError, ValueError):
                    asked = raw
            if key in config and asked is not None and config[key] != asked:
                sources[key] = (f"{sources[key]}, asked {asked!r}, pinned to {config[key]!r} "
                                f"by the {config.get('profile', '?')} profile")
        on = config.get("macd_rsi_enabled") is True
        values = "; ".join(f"{k}={config.get(k)!r} [{sources[k]}]" for k in MACD_RSI_BOOT_KEYS)
        # LEARN-8 (20 Nov 2026): the words follow `macd_rsi_mode`. The line said "on PAPER money" and
        # "Every order goes through the risk rules" at every boot, including the shipped default, where
        # the mode is shadow and no order is sent. Only the exact string "act" sends orders (the same
        # reading `tier_from_mode` gives everywhere else); anything else is read as shadow.
        mode = config.get("macd_rsi_mode")
        acts = mode == "act"
        if on:
            exit_state = "ON" if config.get("macd_rsi_indicator_exit_enabled") is True else "OFF"
            who = ("The bot runs the operator's MACD/RSI rule on PAPER money. " if acts else
                   "The bot runs the operator's MACD/RSI rule as a SHADOW strategy. "
                   f"macd_rsi_mode is {mode!r} and only 'act' sends orders, so the bot sends no order. "
                   "It records each signal and each refusal as a graded what-if. ")
            rule = (
                "The rule reads the newest closed five-minute bar. "
                f"It makes a CALL when RSI(14) is at or under {config.get('macd_rsi_rsi_low')}. "
                "The MACD histogram must be under zero and must have just turned up. "
                f"It makes a PUT when RSI(14) is at or over {config.get('macd_rsi_rsi_high')}. "
                "The histogram must be over zero and must have just turned down. "
                f"The bot ignores a signal when ADX(14) is under {config.get('macd_rsi_adx_flat')}. "
                f"The window runs from {config.get('macd_rsi_first_signal_min')} to "
                f"{config.get('macd_rsi_last_signal_min')} minutes after the open "
                "(09:35 to 15:00 ET by default). "
                "The bot uses the contract selection of the opening drive. "
                f"It skips expiries under {config.get('macd_rsi_min_dte')} days. ")
            if acts:
                orders = (
                    "Every order goes through the risk rules. "
                    f"The limit is {config.get('macd_rsi_max_fires_per_day')} entries a day "
                    "and one open position. "
                    "The bot sells a lot at a fresh printed bid "
                    f"${config.get('macd_rsi_take_profit_dollars')} a contract above the price paid. "
                    f"The indicator exit is {exit_state}. "
                    "It sells a lot in profit when RSI crosses "
                    f"{config.get('macd_rsi_rsi_exit')} or the histogram turns. "
                    "This is a decision to run the operator's rule on paper. ")
                # R17-EVERY-REPORT (21 Nov 2026): built from the rule (`tbot.risk.r17_report`), never
                # from a typed report date: this sentence named the 21 Oct 2026 report for a month.
                r17 = (
                    "Rule R17 is the event blackout. "
                    "In full mode it refuses every new position inside an earnings window. "
                    f"{same_day_scope_words()} "
                    f"{next_report_sentence()}. "
                    "The R17 boot line says which mode runs. "
                    "The bot records the signals and the refusals in both modes. ")
            else:
                orders = (
                    f"The cap is {config.get('macd_rsi_max_fires_per_day')} entries a day. "
                    f"The take-profit dial is ${config.get('macd_rsi_take_profit_dollars')} "
                    f"and the indicator exit is {exit_state}. "
                    "Both are settings for a real lot, which exists only if macd_rsi_mode is act. "
                    "This is a decision to run the operator's rule as a shadow strategy. ")
                r17 = ""
            text = (
                "ON. " + who + rule + orders
                + "It is NOT a measured edge. "
                "The repository study of a near rule found no edge. "
                "That study gave +0.58 bp at 30 minutes (t +0.25). "
                "Its exit on reversal gave -4.77 bp (t -1.68). "
                + r17
                + "To stop the rule, set macd_rsi_enabled to false and restart")
        else:
            text = ("OFF. The bot makes no proposal and no record. "
                    "The exit hooks do not exist. "
                    "The rule runs on paper only. "
                    "A prod profile keeps it off. "
                    "To start the rule, set macd_rsi_enabled to true and restart")
        line = f"macd_rsi {text}. Values and sources: {values}"
        log.info("%s", line)
        if on and bar_stage_mode != "on":
            log.error("macd_rsi is ON but the Webull bar book is %r, not 'on'. "
                      "The rule has no bars to read. It will signal nothing. "
                      "Set TBOT_WEBULL_BARS=on", bar_stage_mode)
        return line
    except Exception:
        log.exception("could not report the MACD/RSI strategy; trading is unaffected")
        return ""


# ------------------------------------------------------------------- manual close
MANUAL_CLOSE_BOOT_KEYS: tuple[str, ...] = ("manual_close_enabled",)
"""The one key this feature is made of (OPERATOR-MANUAL-CLOSE). A single boolean, unlike every
other strategy's own list, but this project's own convention is that every tunable gets a boot
line naming its value and source -- confirmed missing for this one during tonight's own
cross-cutting integration audit, added here to match."""


def _report_manual_close(config: dict, built_in: dict, rows: dict, env) -> str:
    """Say, at every boot, whether a manual close is allowed, and where that answer came from.

    Mirrors :func:`_report_macd_rsi`'s own shape for a single-key feature: the same
    ``value_sources``/pin-detection logic, just one key instead of twelve. Never raises: this
    runs in ``build``.
    """
    try:
        sources = value_sources(MANUAL_CLOSE_BOOT_KEYS, built_in, rows, env=env)
        for key in MANUAL_CLOSE_BOOT_KEYS:
            asked = built_in.get(key)
            if str(sources[key]).startswith("settings row"):
                asked = rows[key]
            elif sources[key] == "environment":
                raw = (env or {}).get(f"TBOT_{key.upper()}")
                asked = str(raw).strip().lower() in ("1", "true", "yes", "on")
            if key in config and asked is not None and config[key] != asked:
                sources[key] = (f"{sources[key]}, asked {asked!r}, pinned to {config[key]!r} "
                                f"by the {config.get('profile', '?')} profile")
        on = config.get("manual_close_enabled") is True
        values = "; ".join(f"{k}={config.get(k)!r} [{sources[k]}]" for k in MANUAL_CLOSE_BOOT_KEYS)
        if on:
            text = ("ON. The operator may close a real paper position with "
                    "`python -m tbot.ops.manual_close SYMBOL`. "
                    "The request is checked against the current open book before it is "
                    "written, and the position closes through the exact same order path "
                    "every automated exit already uses. "
                    "A prod profile keeps this off. "
                    "To stop it, set manual_close_enabled to false and restart")
        else:
            text = ("OFF. `python -m tbot.ops.manual_close` refuses to write a request. "
                    "A prod profile keeps this off. "
                    "To start it, set manual_close_enabled to true and restart")
        line = f"manual_close {text}. Values and sources: {values}"
        log.info("%s", line)
        return line
    except Exception:
        log.exception("could not report manual close; trading is unaffected")


MANUAL_CLOSE_FAST_LANE_KEYS: tuple[str, ...] = ("manual_close_fast_lane",)
"""The Sell fast lane's one key (N16, 19 Nov 2026), in the shape the boot line shows it."""


def _report_manual_close_fast_lane(config: dict, built_in: dict, rows: dict, env, *,
                                   reader_present: bool, read_only: bool,
                                   lane_in_engine: bool = True) -> str:
    """Say, at every boot, whether a Sell click acts at once (the fast lane) and where that answer
    came from; and, when it does NOT, why and that a Sell then waits for the next cycle. A second
    line, beside :func:`_report_manual_close` (which is unchanged: it names the switch that allows a
    manual close at all). Returns the line (for a test); never raises.

    ON means: the loop polls the request table every second while a lot is held and the exchange is
    in session, and a pending request runs an exit-only pass priced off ONE fresh held-contract read
    (no chain, no news, not a cycle). It needs the held read to be wired and in ``act`` mode: with the
    read off, or in ``shadow``, the lane is off and the line says so.
    """
    try:
        sources = value_sources(MANUAL_CLOSE_FAST_LANE_KEYS, built_in, rows, env=env)
        for key in MANUAL_CLOSE_FAST_LANE_KEYS:
            asked = built_in.get(key)
            if str(sources[key]).startswith("settings row"):
                asked = rows[key]
            elif sources[key] == "environment":
                raw = (env or {}).get(f"TBOT_{key.upper()}")
                asked = str(raw).strip().lower() in ("1", "true", "yes", "on")
            if key in config and asked is not None and config[key] != asked:
                sources[key] = (f"{sources[key]}, asked {asked!r}, held to {config[key]!r} by the "
                                f"{config.get('profile', '?')} profile")
        values = "; ".join(f"{k}={config.get(k)!r} [{sources[k]}]"
                           for k in MANUAL_CLOSE_FAST_LANE_KEYS)
        why: str | None
        if read_only:
            why = "this is a reporting process, which must not read a venue the service is limited on"
        elif config.get("profile") == PROD:
            why = "this is a prod profile, which keeps it off"
        elif config.get("profile") != PAPER:
            why = (f"this is not the paper profile (profile {config.get('profile')!r}); the lane "
                   f"runs on exactly the paper profile")
        elif config.get("manual_close_fast_lane") is not True:
            why = "manual_close_fast_lane is not true"
        elif config.get("manual_close_enabled") is not True:
            why = "manual_close_enabled is false, so no manual close is allowed at all"
        elif not lane_in_engine:
            why = "the engine has no exit-only pass in this build"
        elif not reader_present:
            why = (f"the held-contract read is not running (held_read_mode is "
                   f"{config.get('held_read_mode')!r}); the lane prices its sale off that read")
        elif config.get("held_read_mode") != "act":
            why = (f"held_read_mode is {config.get('held_read_mode')!r}, not act: a price from a read "
                   f"that decides nothing cannot sell")
        else:
            why = None
        if why is None:
            line = ("manual_close fast lane ON. A Sell click is seen within about one second while a "
                    "lot is held and the exchange is in session (the loop reads the request table "
                    f"every {LANE_POLL_S:.0f}s inside its idle wait; the Sell never wakes the loop), "
                    "and sold by an exit-only pass priced off ONE fresh held-contract read: no chain "
                    "read, no news, not a cycle, the same exit decision and the same order path as "
                    f"every other exit. At most {LANE_MAX_READ_ATTEMPTS} passes a minute for one "
                    f"click, at least {LANE_MIN_GAP_S:.0f}s apart; with no fresh read nothing is "
                    "sent from the pass and the next cycle sells it as before. Paper only: a prod "
                    f"profile keeps it off. Values and sources: {values}. NOT a promise of a time: "
                    "the estimate is 5 to 7 s, measured on Friday. Rollback: set "
                    "manual_close_fast_lane to false, then restart")
        else:
            line = (f"manual_close fast lane OFF ({why}). A Sell click waits for the next cycle (up "
                    f"to a minute) and is sold by that cycle's exit stage, as before. Values and "
                    f"sources: {values}. To start it, set manual_close_fast_lane to true and "
                    f"restart")
        log.info("%s", line)
        return line
    except Exception:
        log.exception("could not report the Sell fast lane; trading is unaffected")
        return ""


SHADOW_AUTO_PROMOTION_BOOT_KEYS: tuple[str, ...] = ("shadow_auto_promotion_enabled",)
"""The one key this feature is made of (SHADOW-AUTO-PROMOTE, CLAUDE.md section 5). Found
missing a boot line during the Opus end-to-end integration audit, 10 Nov 2026 -- the same
gap `_report_manual_close` closed for its own single-key feature; mirrors it exactly."""


def _report_shadow_auto_promotion(config: dict, built_in: dict, rows: dict, env) -> str:
    """Say, at every boot, whether shadow strategies may auto-apply a cleared parameter
    nudge with no human approval step, and where that answer came from.

    Mirrors :func:`_report_manual_close`'s own shape for a single-key feature. Never
    raises: this runs in ``build``.
    """
    try:
        sources = value_sources(SHADOW_AUTO_PROMOTION_BOOT_KEYS, built_in, rows, env=env)
        for key in SHADOW_AUTO_PROMOTION_BOOT_KEYS:
            asked = built_in.get(key)
            if str(sources[key]).startswith("settings row"):
                asked = rows[key]
            elif sources[key] == "environment":
                raw = (env or {}).get(f"TBOT_{key.upper()}")
                asked = str(raw).strip().lower() in ("1", "true", "yes", "on")
            if key in config and asked is not None and config[key] != asked:
                sources[key] = (f"{sources[key]}, asked {asked!r}, pinned to {config[key]!r} "
                                f"by the {config.get('profile', '?')} profile")
        on = config.get("shadow_auto_promotion_enabled") is True
        values = "; ".join(
            f"{k}={config.get(k)!r} [{sources[k]}]" for k in SHADOW_AUTO_PROMOTION_BOOT_KEYS)
        if on:
            text = ("ON. opening_drive/macd_rsi (never long_term) may have a "
                    "cleared parameter-tuner proposal written to a live settings row with no "
                    "human approval step, once it clears 5 independent trades with a "
                    "genuinely positive counterfactual verdict. Every such write is logged "
                    "loudly and recorded in strategy_parameter_auto_promotion "
                    "(GET /api/shadow_auto_promotions). A prod profile keeps this off. "
                    "To stop it, set shadow_auto_promotion_enabled to false and restart")
        else:
            text = ("OFF. No parameter proposal is ever auto-applied; every strategy's "
                    "settings stay exactly as last set by a human. A prod profile keeps "
                    "this off. To start it, set shadow_auto_promotion_enabled to true and "
                    "restart")
        line = f"shadow_auto_promotion {text}. Values and sources: {values}"
        log.info("%s", line)
        return line
    except Exception:
        log.exception("could not report shadow auto-promotion; trading is unaffected")
        return ""


# ---------------------------------------------------------------------- tier promotion
TIER_PROMOTION_BOOT_KEYS: tuple[str, ...] = (
    "opening_drive_mode", "macd_rsi_mode", "signal_desk_mode", "long_term_mode")
"""Every strategy's own act/shadow mode key, in the order the boot line shows them
(TIER-PROMOTION, 5 Nov 2026)."""


def _report_tier_promotion(config: dict, built_in: dict, rows: dict, env) -> None:
    """Say, at every boot, which tier each strategy is in right now and the source of that
    value: default, environment, or a settings row -- the same shape the removed
    strategy-space boot report once used, extended to the four new keys so a reader checking
    "who can place a real order right now" finds one consistent line, not four new ones and an
    old one that looks different. Never raises: this runs in ``build``.
    """
    try:
        sources = value_sources(TIER_PROMOTION_BOOT_KEYS, built_in, rows, env=env)
        for key in TIER_PROMOTION_BOOT_KEYS:
            asked = built_in.get(key)
            if str(sources[key]).startswith("settings row"):
                asked = rows[key]
            elif sources[key] == "environment":
                asked = (env or {}).get(f"TBOT_{key.upper()}")
            if isinstance(asked, str):
                asked = asked.strip().lower()
            if key in config and asked is not None and config[key] != asked:
                sources[key] = f"refused: asked {asked!r}, read as {config[key]!r}"
        tiers = promoted_strategies(config)
        detail = "; ".join(
            f"{strategy}={tiers[strategy]!r} (from {key}={config.get(key)!r} "
            f"[{sources[key]}])"
            for strategy, key in STRATEGY_MODE_KEYS.items())
        real_order_strategies = sorted(s for s, t in tiers.items() if t == "paper")
        log.info(
            "tier_promotion: %s may place real paper orders right now; every other listed "
            "strategy is shadow-tier (never ordered) -- graded into shadow_prediction ONLY "
            "while its own handler still produces an intent to grade; a strategy whose own "
            "confidence gate has demoted it (opening_drive's own gate can do this) may "
            "produce none and so record nothing under its tag until that is revisited. %s",
            ", ".join(real_order_strategies) or "no strategy", detail)
    except Exception:
        log.exception("tier_promotion: could not report the strategy tiers; trading is "
                      "unaffected")


def _note_discovered_decision(conn, order, *, ladder, underlying: str) -> None:
    """Give a reconcile-discovered ENTRY the ``decision`` row a live one gets.

    ``_record_refusals`` writes one ``decision`` row per entry in
    ``result.orders``, keyed on ``order.idempotency_key``. Venue discovery
    books an entry's fill through the same two paths a submitted fill takes --
    ``Portfolio.apply_fill`` and ``storage.trades.record_order`` -- but a
    ``DiscoveredBooking`` never reaches ``result.orders`` (see
    ``Application.discovered_entries``), so its decision row was simply never
    written: fill_id 58 (order ``44e02fd4...``, a $0.87 BUY) carried a full
    decision-shaped meta payload on its ``order_events`` row and zero rows in
    ``decision``. This is the other half of that write, from the identical
    ``_on_order`` hook ``record_order`` already uses.

    **Idempotent on ``order.idempotency_key``.** ``Engine._fill_key_base``
    resolves it either to this process's own earlier attempt at the same
    decision -- the natural key a live entry would have used, had it reached
    ``result.orders`` -- or, for a fill nobody here has any record of, to a
    stable ``venue-fill|{venue}|{order_id}`` key. Either way the same booking
    reported again by a later reconcile writes the identical row twice, which
    ``record_decision``'s ``ON CONFLICT(decision_id) DO NOTHING`` collapses to
    one, and a genuinely live entry that later happens to share the key
    collides with it too rather than doubling the row.

    **Only a newly booked BUY leg counts as an entry**, mirroring
    ``_discovered_lessons``'s own filter: a discovered SELL is an exit, and an
    exit never gets a ``decision`` row today either (``_record_refusals``
    writes one only for ``result.orders``, which holds entries alone), so this
    does not start giving exits a row nothing else has. ``fill_keys`` marks
    which legs THIS booking actually applied -- a leg already booked by an
    earlier reconcile of the same order is not booked again here and must not
    be recorded again either.

    Never raises: called from the identical ledger-write path ``record_order``
    is, which must not cost the cycle over a bookkeeping row.
    """
    if conn is None:
        return
    try:
        keys = tuple(getattr(order, "fill_keys", ()) or ())
        new_buys = [f for i, f in enumerate(order.fills or ())
                   if i < len(keys) and keys[i] and f.quantity > 0]
        if not new_buys:
            return
        meta = getattr(order.intent, "meta", None) or {}
        record_decision(
            conn, decision_id=order.idempotency_key,
            as_of=max(f.filled_at for f in new_buys),
            action="buy", capability_level=str(ladder.level).split("_")[0],
            occ_symbol=new_buys[0].occ_symbol,
            qty=sum(int(abs(f.quantity)) for f in new_buys),
            limit_price=order.intent.limit_price,
            confidence=float(meta.get("confidence", 0.0)),
            rationale=(str(meta.get("headline", ""))[:400]
                      or "reconcile-discovered fill; no local decision "
                         "record at submission time"),
            underlying=underlying)
    except Exception:
        log.exception("discovered fill's decision row not recorded; "
                      "the fill is still booked and the ledger unaffected")


def _refusal_code(err: str) -> str:
    """Which kind of refusal this is, so the panel can tell them apart.

    Everything a cycle reported used to be filed as ``NO_CANDIDATE``, which is
    the one thing several of these are not. "the desk is shut because a
    critical source is dead", "ingest ran 40s against a 15s budget" and "the
    universe held nothing worth buying" are three different problems with three
    different responses, and an operator reading a column of NO_CANDIDATE
    cannot see which they have.
    """
    if err.startswith("VENUE HALTED"):
        # Its own code, because it is its own problem and has its own response.
        # Filed as LEVEL_SHUT it would sit in a column beside a dead news feed,
        # and the two could not look more different: one is a quieter desk, the
        # other is an open position that cannot be closed.
        return "VENUE_HALT"
    if err.startswith("DRAWDOWN HALT"):
        # Its own code as well, and for the opposite reason to VENUE_HALT. That
        # one means an open position cannot be closed. This one means the desk
        # is refusing to *add* risk while everything it holds can still be
        # sold, and it is the only refusal in this list that a new cycle will
        # never lift: it stands until an operator clears it, so a column of
        # these is not a quiet day, it is a stopped desk waiting on a person.
        return "DRAWDOWN_HALT"
    if err.startswith("LOSING STREAK HALT"):
        # Its own code again, and not folded into DRAWDOWN_HALT even though
        # both stop entries and wait for a person. They have different clear
        # commands, so an operator reading a column of DRAWDOWN_HALT would run
        # the drawdown clear against a streak halt and lift nothing -- a remedy
        # that silently does not work, which is the failure this project has
        # already paid for with a settings row logged as refused every cycle.
        return "LOSING_STREAK_HALT"
    if "forbids opening" in err:
        return "LEVEL_SHUT"
    if err.startswith(("long_term: halted for the day, ", "long_term: paused, a lot was stopped out ")):
        # LONG-TERM-STOP-COUNT (24 Nov 2026): a deliberate hold on new long_term entries after stops. Its own code, so a halted
        # day does not read as "nothing worth buying" on the page (the mistake DRAWDOWN_HALT and LOSING_STREAK_HALT were given
        # their own codes to avoid). Plain name: `web.api._SYNTHETIC_REFUSALS["LONG_TERM_STOP_HOLD"]`. The floor's pause keeps the
        # code it has (out of scope here).
        return "LONG_TERM_STOP_HOLD"
    if err.startswith("ENTRY READ FAILED"):
        # LONG-TERM-ENTRY-READ (wave 3): a fault in OUR code on the entry read's path (the read stage, or the
        # rules on the fresh quote). Not an exit finding: it must never start with a stuck-exit stem of the page
        # (`HELD READ`, `EXIT NOT ...`). A step that failed.
        return "STAGE_ERROR"
    if err.startswith("ingest over budget"):
        return "INGEST_SLOW"
    if err.startswith("VENUE FILL"):
        # Its own code. A fill the venue reports and this process did not place
        # is not a refusal to trade at all -- it is either a restart recovering
        # a position or an execution nobody here decided, and filing it beside
        # "the universe held nothing worth buying" would bury the one line in
        # this table that means the book and the venue disagree.
        return "VENUE_FILL"
    if err.startswith("discovery skipped"):
        return "DISCOVERY_SKIPPED"
    if err.startswith("VENUE MISMATCH"):
        # The book and the venue disagree about a position. Filed as
        # NO_CANDIDATE it sat among thousands of "nothing worth buying" rows.
        return "VENUE_MISMATCH"
    if err.startswith(("NO STANDING SELL", "EXIT NOT SENT", "EXIT NOT FILLING")):
        # The desk wants out, or wants a position protected, and cannot. 838
        # of these were under NO_CANDIDATE on the live ledger, 2026-09-22.
        return "EXIT_BLOCKED"
    if err.startswith("BOOK SHORT") or (
            err.startswith("the standing sell for ") and " is not repriced" in err
    ) or err.startswith("the venue publishes no resting stop for the standing "
                        "sell"):
        # The same family, missed by the prefix list above (AC-1, critic#6).
        # A short this bot only sells to close: nothing is evaluated or sent
        # and a person must reconcile it. A protective stop left where it rests
        # because the lot is held at another venue, or because the venue
        # publishes no stop to compare a walk against. Anchored on the
        # engine's own openings, so a sentence that merely mentions them stays
        # where it was.
        return "EXIT_BLOCKED"
    if err.startswith(("HELD READ:", "HELD READ FAILED")):
        # UIS-6 (20 Nov 2026). The exit stage's own finding that a held lot had no fresh quote and the
        # in-cycle read gave nothing to sell on (act mode), or that the read raised. It sat under
        # NO_CANDIDATE, "nothing worth buying", on 18 session cycles of 20 Nov while a lot could not be
        # sold: the same family as the lines above, anchored on the engine's own opening.
        return "EXIT_BLOCKED"
    if err.startswith("HELD READ ("):
        # The shadow-mode variant, "HELD READ (shadow, decides nothing): ...". It blocks no exit
        # (nothing is sold off it in that mode): a step that produced nothing, so STAGE_ERROR.
        return "STAGE_ERROR"
    if err.startswith("no chain snapshot"):
        # `Engine._why_not_opening` when the cycle had no book at all: a step that failed, not a
        # market with nothing worth buying.
        return "STAGE_ERROR"
    if "the entry filled nothing" in err:
        # An entry order the venue finished with no fill (`Engine` writes "<occ>: the entry filled
        # nothing -- ..."). Its own code: it is not "nothing worth buying", it is an order that did not
        # fill. The plain name is `web.api._SYNTHETIC_REFUSALS["ENTRY_NOT_FILLED"]`.
        return "ENTRY_NOT_FILLED"
    if err.startswith("HELD ON A STALE BOOK"):
        # Its own code, and deliberately not EXIT_BLOCKED: WO-G's finding is
        # visibility only -- the exit is still evaluated and sent, priced off a
        # quote older than 300 s. Filing it beside exits that CANNOT go out
        # would turn "the book is old" into "the desk is stuck".
        return "STALE_BOOK"
    if err.startswith(("deliveries calendar:", "macro calendar:")):
        # CAL-51. A hand-written calendar that has stopped covering the
        # present -- `Engine.tick` appends `f"{name} calendar: {gap}"` for the
        # deliveries and macro halves. It refuses NO order, so it is neither a
        # halt nor EXIT_BLOCKED, and it is not "the universe held nothing worth
        # buying" either: the fix is to refresh the list, not to wait for a
        # better candidate. Anchored on the engine's own opening. Unfiled, it
        # was ~1,440 mislabelled NO_CANDIDATE rows a day once the unconfirmed
        # Q3 deliveries entry lapsed.
        return "CALENDAR_STALE"
    if err.startswith("signal desk crashed"):
        # A whole proposer stage raised. "signal desk crashed: KeyError" has
        # one colon, so `record_rejection`'s exception relabel cannot catch it.
        return "STAGE_ERROR"
    if ": " in err and err.split(":", 1)[0].strip() in (
            "news", "chain", "exits", "propose", "marks", "reconcile",
            "discovery",
            # OPS-D1: a cycle that slept, or whose clock ran past the bell, is
            # a stage that did not complete -- filed where the page already
            # says "a step failed", with the seconds in the detail.
            "host_sleep_gap", "stale_clock"):
        return "STAGE_ERROR"
    return "NO_CANDIDATE"


def _seed_profit_cooloff(engine, conn, *, now: dt.datetime) -> None:
    """Give the engine back its memory of what was sold for a profit this session.

    QUICK-PROFIT-2, F10. The engine keeps the contracts it sold for a quick profit in memory,
    for ``reentry_after_profit_cooloff_minutes``, so a restart inside the window would forget
    them and the desk could buy one straight back. The ledger's round trips carry the sale's
    reason and close time; this reads them, read-only, and seeds the ones from TODAY'S
    session. An unreadable ledger leaves the memory empty, which is where it was before this
    function existed, and says so. Never raises.
    """
    try:
        from tbot.paper_trading.risk.long_term_exits import (
            COOLOFF_AFTER_PROFIT as LT_COOLOFF_AFTER_PROFIT,
        )
        from tbot.paper_trading.risk.long_term_exits import (
            COOLOFF_NEEDS_A_GAIN as LT_COOLOFF_NEEDS_A_GAIN,
        )
        from tbot.paper_trading.risk.long_term_exits import REBUY_HOLD_ANY_RESULT
        from tbot.risk.exits import COOLOFF_AFTER_PROFIT, COOLOFF_NEEDS_A_GAIN
        from tbot.storage.roundtrips import read_round_trips

        read = read_round_trips(conn)
        if read is None:
            log.warning("cannot read the round trips; the profit cooling-off starts empty")
            return
        today = market_date(now)
        # F4 (28 Oct 2026): the long-term strategy's own profit-sale reason (TARGET) joined,
        # the same combining Engine does at the live check -- a restart must recover the
        # SAME memory the live process would have kept, for either proposer's sale.
        reasons = {str(r) for r in COOLOFF_AFTER_PROFIT} | {str(r) for r in LT_COOLOFF_AFTER_PROFIT}
        needs_gain = {str(r) for r in COOLOFF_NEEDS_A_GAIN} | {str(r) for r in LT_COOLOFF_NEEDS_A_GAIN}
        # LONG-TERM-PROFIT-FLOOR (fix round): a floor sale holds its contract whatever the result (it is NOT in needs_gain: it is struck
        # at or under the price paid), and the latest one of the day starts the pause on any new long_term entry.
        floor_reasons = {str(r) for r in REBUY_HOLD_ANY_RESULT}
        reasons |= floor_reasons
        floor_sold = {}
        sold = {}
        for trip in read[0]:
            reason = (trip.why_sold or {}).get("reason")
            closed = trip.closed_at
            # A reason that is a gain only when the trip was one (a give-back that gapped under
            # the price paid) is not a profit sale: the loss cooling-off holds it.
            if reason in needs_gain and trip.exit_price < trip.entry_price:
                continue
            if (reason in reasons and closed is not None and closed.tzinfo is not None
                    and market_date(closed) == today):
                prior = sold.get(trip.occ_symbol)
                if prior is None or prior < closed:
                    sold[trip.occ_symbol] = closed
                if reason in floor_reasons and (trip.occ_symbol not in floor_sold or floor_sold[trip.occ_symbol] < closed):
                    floor_sold[trip.occ_symbol] = closed
        if floor_sold:
            engine.seed_profit_floor_sales(floor_sold)
            log.info("recovered %d profit-floor sale(s) of this session from the ledger; the re-buy hold and the pause continue "
                     "from there", len(floor_sold))
        if sold:
            engine.seed_profit_taken(sold)
            log.info("recovered %d contract(s) sold for a profit this session from the "
                     "ledger; the cooling-off continues from there", len(sold))
    except Exception as exc:
        log.warning("could not recover the profit cooling-off from the ledger (%s); it "
                    "starts empty", type(exc).__name__)


def _seed_stop_sales(engine, conn, *, now: dt.datetime) -> None:
    """Give the engine back its memory of the ``long_term_stop`` sales of this Eastern day (LONG-TERM-STOP-COUNT, 24 Nov 2026).

    The engine keeps them in memory, so a restart after the third stop would reopen the day, and a restart inside a pause would end it.
    The ledger's round trips carry each sale's reason, the lot's open time and the close time; this reads them, read-only, and seeds the
    ones whose reason is exactly ``long_term_stop`` and whose close has TODAY'S Eastern date (not the UTC date: at 19:30 ET the UTC
    date is already tomorrow). An unreadable ledger leaves the memory empty, which is where it was before this function existed: the
    halt is OFF for the rest of the day (the fail-open direction of the floor pause's seed), and the WARNING says so in plain words.
    Never raises.
    """
    try:
        from tbot.storage.roundtrips import read_round_trips

        read = read_round_trips(conn)
        if read is None:
            log.warning("cannot read the round trips; the stop count starts at 0 (a restart after the day's stops does not remember them)")
            return
        today = market_date(now)
        stops: dict[tuple[str, dt.datetime], dt.datetime] = {}
        for trip in read[0]:
            # One row the seed cannot read skips only itself: a fault outside this `try` would drop every stop of the day and a
            # restart would reopen it (the fail-open direction, but for one bad row instead of a bad ledger).
            try:
                reason = (trip.why_sold or {}).get("reason")
                closed = trip.closed_at
                if reason != "long_term_stop" or closed is None:
                    continue
                if closed.tzinfo is None:
                    log.error("long_term stop of %s has a naive close time; not seeded", trip.occ_symbol)
                    continue
                if market_date(closed) != today:
                    continue
                # The live path keys a stop by `Position.opened_at`, the clock of the position's FIRST purchase. The ledger splits a
                # position bought in two pieces into one round trip per purchase, each with its own `opened_at` and all with the
                # position's `position_opened_at`: keyed by the purchase, a restart would count one stop per piece. An old row with no
                # position clock falls back to the purchase's own, then to the close.
                opened = (getattr(trip, "position_opened_at", None) or getattr(trip, "opened_at", None) or closed)
                key = (trip.occ_symbol, opened)
                if key not in stops or stops[key] < closed:
                    stops[key] = closed
            except Exception as row_exc:
                log.warning("a round trip of %s could not be read (%s); it is skipped, the other stops are still recovered",
                            getattr(trip, "occ_symbol", "?"), type(row_exc).__name__)
        if stops:
            engine.seed_long_term_stops(stops)
            log.info("recovered %d long_term stop(s) of this session from the ledger; the stop count and the pause continue from there",
                     len(stops))
    except Exception as exc:
        log.warning("could not recover the long_term stops from the ledger (%s); the stop count starts at 0", type(exc).__name__)


def _seed_todays_spend(engine, conn, *, now: dt.datetime) -> None:
    """Recover what an earlier process already spent today, from the ledger.

    R16 caps the premium a session may commit. The engine counts that in
    memory, so a restart cannot see it, and `_observe_day` handles the gap by
    marking the day unmeasured -- which it argues is the safe direction because
    R16 then falls back to `equity - cash`.

    It is the safe direction only while the money is still on the table.
    `Portfolio.positions` retains closed entries with `avg_cost` zeroed, so
    `_opened_on` keeps finding them all day, the day stays unmeasured, and once
    the exit rules have flattened the book `equity - cash` is **zero**. The gate
    then reads an untouched budget over a session that had already spent most of
    it. Measured on 2026-09-08: $1,305 of $1,600 committed, flat by 12:27, and
    any restart after that returned the full budget. The last session's log
    holds nine forced restarts, so this is the ordinary case.

    The fills are on disk and they are the same fills the engine would have
    counted, summed the same way -- buy legs at `price * 100 * quantity`. Read
    failures are not fatal: an unreadable ledger leaves the day unmeasured,
    which is where it was before this function existed.

    **A ``long_term`` entry is left out, exactly as the live path leaves it out (RULES-2, 20 Nov
    2026).** ``Engine._record_entry`` returns before it charges anything when the order's
    ``meta["strategy"]`` is ``long_term``: that strategy has its own daily cap (R20) and its own
    envelope (R21), and its fills must not use up the trade count or the dollar budget the OTHER
    proposers' R16 reads (F1, 28 Oct 2026). This seed read every buy fill of the day, so after any
    restart on a day with a ``long_term`` buy the opening drive and MACD/RSI saw a budget and a count
    the live process would never have shown them. The ledger's own ``long_term_fills`` view names
    those orders (the way ``_seed_r7_exempt_friction`` finds them for R7). A read of the view that
    fails leaves nothing out: every fill is counted, the old and stricter reading (R16 restrains, it
    never loosens), and the log says so.

    **The same entries are also told to the engine by (contract, fill instant)** (M-2, 21 Nov 2026,
    ``Engine.seed_long_term_entries``): the book half of ``trades_today`` and the "unmeasured day" rule
    skip a position a ``long_term`` entry opened, OPEN OR CLOSED, which the ``long_term_lot`` hook
    (an open lot only) cannot say. Without it a restart after a ``long_term`` round trip read one more
    trade for the other proposers (7 and 8 entries on 19 and 20 Nov). A view that cannot be read seeds
    none, so closed lots count again: the stricter reading.
    """
    day = market_date(now)
    try:
        # Strict: the lenient read answers an unreadable ledger with `[]`, which
        # made this `except` unreachable and seeded the day as measured at $0.
        rows = load_fills(conn, strict=True)
    except Exception as exc:
        log.warning("cannot read today's spend from the ledger (%s); R16 will "
                    "fall back to open exposure", type(exc).__name__)
        return
    long_term_orders: set[str] | None
    try:
        long_term_orders = {str(r[0]) for r in conn.execute(
            "SELECT DISTINCT order_id FROM long_term_fills WHERE qty > 0").fetchall()}
    except Exception as exc:
        long_term_orders = None
        log.warning("cannot tell which of today's fills are long_term (%s); every fill is "
                    "counted against R16 (the stricter reading) until the next restart that can",
                    type(exc).__name__)
    left_out: set[str] = set()
    left_out_spend = 0.0
    # (contract, fill instant) of today's long_term entries, so `Engine._opened_on` skips the
    # position they opened even after it is sold (M-2, 21 Nov 2026).
    long_term_entries: list[tuple[str, dt.datetime]] = []
    spent = 0.0
    # Entry ORDERS, not fills and not contracts: `Engine._charge_entry` counts
    # one trade per order however many pieces it filled in, and the book counts
    # per contract, which is what made a restart forget a repeat entry.
    entry_orders: set[str] = set()
    for order_id, _leg, fill in rows:
        at = fill.filled_at
        if fill.quantity <= 0 or at is None:
            continue
        if at.tzinfo is None:
            # A naive stamp belongs to no session, so it cannot be shown to
            # belong to today -- and counting it would be inventing a fact.
            # Leaving the day unmeasured is the restrictive direction.
            log.error("fill %s has a naive filled_at; today's spend cannot be "
                      "measured from the ledger", fill.occ_symbol)
            return
        if market_date(at) == day:
            if long_term_orders is not None and str(order_id) in long_term_orders:
                left_out.add(str(order_id))
                left_out_spend += fill.price * 100.0 * fill.quantity
                long_term_entries.append((fill.occ_symbol, at))
                continue
            spent += fill.price * 100.0 * fill.quantity
            entry_orders.add(str(order_id))
    engine.seed_long_term_entries(long_term_entries)
    engine.seed_spend(day, spent, entries=len(entry_orders))
    if spent > 0 or left_out:
        log.info("recovered $%.2f of premium already committed on %s from the "
                 "ledger, across %d entry order(s); R16 and the trade limit "
                 "continue from there rather than from zero%s",
                 spent, day, len(entry_orders),
                 (f"; {len(left_out)} long_term entry order(s) (${left_out_spend:,.2f}) left out, "
                  f"as the live path leaves them out (R20 and R21 count them)")
                 if left_out else "")


def _make_state_archive(config: dict, *, read_only: bool) -> StateArchive | None:
    """The learning archive (LEARNING-ARCHIVE, 22 Nov 2026), or ``None``. A reporting process (``read_only``) builds none: it
    creates no folder, no version, no flag and restores nothing. Off with ``learning_archive_enabled`` not exactly true. The path
    comes ONLY from ``config["data_dir"]`` (a blue-green candidate and a test get their own folder). The immutable flag is set
    only while ``dry_run`` is exactly false, read when a file is locked (``--once`` forces ``dry_run`` after the build). Never
    raises: an archive that cannot be made is logged and the boot goes on as before."""
    try:
        if read_only:
            return None
        if config.get("learning_archive_enabled") is not True:
            return None
        return StateArchive(
            config["data_dir"], flags_enabled=lambda: config.get("dry_run") is False,
            lessons_path=Path(config["sqlite_path"]).with_name("lessons.json"), writer="tbot")
    except Exception:
        log.exception("the learning archive could not be made; the bot boots without it")
        return None


def _ledger_real_fills(conn) -> tuple[int, list[str]]:
    """How many entry fills the ledger holds that an order tagged with a strategy produced, and which strategies. The witness
    of R4: ``lessons.json``, its backup and the archive are all missing; real fills mean this is a lost record, not a first
    start. Read only."""
    rows = conn.execute(
        "SELECT strategy, COUNT(DISTINCT fill_id) FROM ("
        " SELECT f.fill_id AS fill_id,"
        "        CASE WHEN json_valid(oe.payload_json) THEN json_extract(oe.payload_json, '$.meta.strategy') END AS strategy"
        "   FROM fill AS f JOIN order_events AS oe ON oe.order_id = f.order_id"
        "  WHERE f.qty > 0) WHERE strategy IS NOT NULL AND strategy != '' GROUP BY strategy").fetchall()
    return sum(int(n) for _s, n in rows), sorted(str(s) for s, _n in rows)


def _restore_state_archive(archive: StateArchive | None, conn):
    """Before any loader reads a file: put back what is missing (R1 to R7 of the research brief). ``None`` without an
    archive. Never raises."""
    if archive is None:
        return None
    try:
        return archive.restore_missing(lambda: _ledger_real_fills(conn))
    except Exception:
        log.exception("the learning archive's boot restore failed; the bot boots as before")
        return None


def _seed_r7_exempt_friction(engine, conn, *, now: dt.datetime) -> None:
    """Recover, from the ledger, the friction of today's ``long_term`` fills.

    PAPER-LOSS-HALTS-OFF (review fix 1, 18 Nov 2026): while R7 is off for ``long_term`` on paper the
    engine leaves that friction out of the budget the other strategies' R7 reads
    (``Engine._friction_other_strategies_see``). The engine counts it in memory as it books each
    fill, so a restart would forget it and the other strategies' R7 would again carry the
    ``long_term`` round trips of the morning. The fills are on disk: the ledger's own
    ``long_term_fills`` view names them, and the figure is what ``Portfolio.apply_fill`` added for
    each (``abs(spread_at_fill) * 100 * abs(qty) / 2``, only when the spread is non-zero). A read
    that fails seeds nothing, which is the old, stricter behaviour; never raises.
    """
    day = market_date(now)
    try:
        rows = conn.execute(
            "SELECT qty, spread_at_fill, filled_at FROM long_term_fills "
            "WHERE spread_at_fill IS NOT NULL AND spread_at_fill != 0").fetchall()
    except Exception as exc:
        log.warning("cannot read today's long_term friction from the ledger (%s); the other "
                    "strategies' R7 carries it until it is next measured", type(exc).__name__)
        return
    total = 0.0
    for qty, spread, filled_at in rows:
        try:
            at = dt.datetime.fromisoformat(str(filled_at))
        except ValueError:
            continue
        if at.tzinfo is None or market_date(at) != day:
            continue
        total += abs(float(spread)) * 100.0 * abs(int(qty)) / 2.0
    if total > 0:
        engine.seed_r7_exempt_friction(day, total)
        log.info("recovered $%.2f of long_term friction already booked on %s from the ledger", total,
                 day)


def _candidate_universe(view, *, config: dict, cap: float, exit_rules,
                        session: dt.date,
                        held_cost: Mapping[str, float] | None = None,
                        position_cap: float | None = None) -> dict:
    """The desk's own tradeable universe this cycle: affordable, liquid,
    in-band, decay-safe, clear of a front-expiry event kink.

    Computed **unconditionally**, once a cycle, so the news/chart path below
    and the live signal desk (:mod:`tbot.shadow_learning.compute.signal_desk`) score the
    identical set rather than two independently-filtered ones -- "do not
    invent a second contract picker" applies as much to a second candidate
    list as to a second ranker. Moved out of the ``best_reading is not None``
    branch it used to sit inside so it runs on every cycle, including the 683
    that path has refused in a row for "no thesis" -- exactly the cycles the
    signal desk exists to cover.

    Every comment on the two filters below -- the funnel's own delta band and
    tenor floor, the decay ceiling, the front-expiry event-premium kink -- is
    unchanged from where this computation used to live inline in
    ``propose()``; only the position moved; not one of the numbers or the
    filters did.
    """
    # Both the affordability cap and the liquidity gate are applied here,
    # before ranking, by the view's own filter -- the same one every lab
    # book uses, so the live path and the experiment cannot drift apart.
    # The delta band and the tenor floor are read from the same config keys
    # the rules read, never copied as literals, so the two cannot drift
    # apart. See ``R18``/``R4`` and the 2026-09-03 measurement in git
    # history for why both are applied before ranking rather than after.
    delta_lo = config["single_leg_delta_min"]
    delta_hi = config["single_leg_delta_max"]
    tenor_floor = 1          # R18: never buy an option expiring today
    rows, funnel = view.affordable_funnel(
        config=config, max_cost=cap, dte_min=tenor_floor,
        dte_max=config.get("max_dte", 45),
        delta_min=delta_lo, delta_max=delta_hi, limit=400,
        # R6's friction line is a hard constraint too: applied here, before the decay
        # and kink filters and before anything is scored, so every ranker that reads
        # this universe -- the news path and the signal desk -- sees only what R6 will
        # not refuse on its friction (QUICK-PROFIT-2, F3).
        apply_cost_gate=True)
    out = {"cap": cap, "delta_lo": delta_lo, "delta_hi": delta_hi,
          "tenor_floor": tenor_floor, "funnel": funnel,
          "funnel_rows": len(rows), "rows": rows, "universe": len(rows),
          "refused": {}, "kink": None, "kink_threshold": 0.0,
          "decay_ceiling": 0.0}
    if not rows:
        return out

    # 7b. The two hard constraints the funnel cannot express, applied to the
    # same universe before anything is scored.
    #
    # (a) DECAY THE EXIT LADDER IS CERTAIN TO CHARGE. A contract decaying
    #     faster than ``theta_budget * SESSION_HOURS / max_hold_hours``
    #     reaches the exit ladder's decay budget before the clock does, on
    #     time alone, with no adverse move at all. See the 2026-09-03
    #     measurement (17 survivors, 12 one-day contracts refused, TSLA
    #     260904P00352500 decayed at 97.3%/day against a $1.00 spread) that
    #     this filter exists to act on.
    #
    # (b) THE EVENT PREMIUM R10 ALREADY REFUSES. A contract on the first
    #     expiry this desk can buy is skipped when that expiry's
    #     at-the-money implied volatility stands ``event_iv_kink_threshold``
    #     or more above the median of the next three -- R10's own threshold,
    #     read from ``view.vols`` so there is no second walk of the book and
    #     no second answer.
    #
    # Neither can admit a contract. Both are filters over the set the funnel
    # already returned, so the candidate universe after this block is a
    # subset of the universe before it, always.
    import math
    from statistics import median

    from tbot.risk.exits import SESSION_HOURS, daily_decay_fraction

    decay_ceiling = (exit_rules.theta_budget * SESSION_HOURS
                     / exit_rules.max_hold_hours)
    vols = view.vols
    # The curve starts at the first expiry this desk can BUY, and the kink
    # refuses through that expiry, not through "tomorrow". TSLA lists Mon/Wed/
    # Fri, and `assess_volatility` keeps `dte == 0`: on an expiration day the
    # front used to be today's unbuyable expiry, the real next one was folded
    # into the baseline, and the cutoff (session + 1 calendar day) matched no
    # listed expiry at all -- so the filter refused nothing three sessions a
    # week. On Tue/Thu the first buyable expiry IS tomorrow, so nothing there
    # changes.
    buyable_from = session + dt.timedelta(days=tenor_floor)
    curve = [(e, r.implied) for e, r in sorted(vols.items())
             if e >= buyable_from and r.implied is not None
             and math.isfinite(r.implied) and r.implied > 0]
    implieds = [iv for _e, iv in curve]
    kink = (implieds[0] - median(implieds[1:4])
            if len(implieds) >= 2 else None)
    kinked_through = curve[0][0] if curve else None
    kink_threshold = config.get("event_iv_kink_threshold", 0.15)

    def _daily_decay(row) -> float:
        """This contract's decay as a share of its premium, per day.

        An unmeasured theta is not a rate: it is unbounded, and refused at ANY ceiling. It used
        to return ``exit_rules.assumed_daily_decay`` (118.8%), which a 65% ceiling refused by
        arithmetic and a one-hour horizon's 130% would have admitted; and a NaN theta (or mid)
        passed every comparison here. One definition of "unreadable" for this filter and the
        drive's: :func:`tbot.risk.exits.daily_decay_fraction` (DECAY-HORIZON, 13 Oct 2026).
        """
        q = view.quote(row.occ_symbol)
        theta = None if q is None else q.theta
        decay = daily_decay_fraction(theta, row.premium)
        return math.inf if decay is None else decay

    # (c) ROOM LEFT IN A CONTRACT THE BOOK ALREADY HOLDS. R2 caps the
    #     *position* -- what is already held in the contract plus this order,
    #     against `max_position_fraction` of float equity -- while `cap` above
    #     is one contract's price and knows nothing of the book. So a contract
    #     holding $150 was ranked at the $250 cap, offered at $152 and refused
    #     by R2 at $302 on every cycle, spending the single-intent proposers'
    #     one candidate on a certain rejection while affordable alternatives
    #     went unexamined. "Rank only what you can buy."
    #
    #     `position_cap` is R2's own number -- float equity times the fraction,
    #     WITHOUT `max_cost_per_contract`, which is R16's per-contract sticker
    #     test and not a cap on a holding. Using `cap` here would refuse a
    #     second lot R2 allows whenever the per-contract ceiling is the tighter
    #     of the two. A contract the book does not hold is untouched.
    held = held_cost or {}
    refused = {"decay over the theta budget": 0,
              "front-expiry event premium": 0,
              "no room left in a held contract": 0}
    kept: list = []
    for row in rows:
        already = float(held.get(row.occ_symbol, 0.0) or 0.0)
        if (already > 0.0 and position_cap is not None
                and already + view.entry_cost(row) > position_cap):
            refused["no room left in a held contract"] += 1
            continue
        if _daily_decay(row) > decay_ceiling:
            refused["decay over the theta budget"] += 1
            continue
        if (kink is not None and kink >= kink_threshold
                and kinked_through is not None
                and row.expiry <= kinked_through):
            refused["front-expiry event premium"] += 1
            continue
        kept.append(row)

    out.update(rows=kept, refused=refused, kink=kink,
              kink_threshold=kink_threshold, decay_ceiling=decay_ceiling)
    return out


def decision_levels(config: dict) -> tuple[float, float]:
    """``(chart_cap, act_threshold)`` for one configuration.

    Two settings that were read off one flag and are not the same question.

    ``learning_act_threshold`` is a *learning mode* decision: it lowers the bar
    while the run's purpose is to exercise the machinery and collect graded
    outcomes, and the operator's 0.75 stands the moment learning is switched
    off. That is unchanged.

    The chart ceiling is a *money* decision, and it was read off
    ``learning_mode`` too. Learning mode is on permanently at the operator's
    request, so the ceiling that exists for real money was lifted to 1.0 at
    exactly the moment real money could move -- and with the threshold at 0.44
    and ``CHART_CAP_WHEN_LIVE`` at 0.60, even the un-lifted cap sat *above* the
    bar it was documented to sit below. Either way a chart-only cycle could open
    a position by itself, which ``combine_paths`` permits: a lone directional
    path's score is returned unchanged, so on a cycle where the chart is the
    only path with a view, the chart's score is the conviction.

    So the two are computed separately, the cap is read against ``dry_run``, and
    :func:`~tbot.compute.conviction.effective_chart_cap` keeps it strictly below
    whatever threshold this configuration ends up acting on.
    """
    learning = bool(config.get("learning_mode", True))
    act_threshold = (float(config.get("learning_act_threshold", 0.44))
                     if learning else ACT_THRESHOLD)
    chart_cap = effective_chart_cap(
        act_threshold=act_threshold,
        live_money=not bool(config.get("dry_run", True)),
        configured=float(config.get("chart_cap", CHART_CAP_WHEN_LIVE)))
    return chart_cap, act_threshold


def _make_proposer(config: dict, state: DashboardState,
                   drive_log: OpeningDriveLog | None = None, *,
                   desk_fires: dict | None = None,
                   bar_stage: _BarStage | None = None,
                   macd_rsi: MacdRsiRuntime | None = None,
                   long_term_log: LongTermLog | None = None,
                   entry_iv: EntryIvHistory | None = None):
    """Turn the whole signal set into order intents.

    The score is::

        conviction x flow x precedent x chart x data quality

    where ``conviction`` is the strongest of the independent evidence paths --
    a corroborated story, or a chart with momentum and extension agreeing.

    News used to sit in that first slot directly, which made it a gate rather
    than an input: a clear technical setup during a quiet news week scored 0.16
    against a 0.75 threshold and could never trade. Tesla files an 8-K a median
    of 21 days apart, so that was most days, and four days of live running
    produced zero orders. See compute/conviction.py for the paths and for what
    allowing more than one of them costs.

    Everything after the conviction is a *quality* term -- can this contract be
    traded, and is the data good enough to price it -- rather than another
    independent opinion about direction.

    Nothing here is decorative. Before this was wired the engine filtered on
    liquidity alone and would have traded without consulting a single signal,
    which is worse than not trading: it would have produced a record that looked
    like a strategy and was not one.

    A language model never enters this path. It classifies news upstream; the
    price, the size and the decision are all computed here.
    """
    chart_cap, act_threshold = decision_levels(config)
    # DESK-SHADOW-BAR (18 Nov 2026): the signal desk's what-if bar, read once per boot HERE and not
    # inside `signal_desk.py` (a key named there would join the strategy fingerprints). `None` when
    # off, on a prod profile, or not under the shared bar. It is passed only to
    # `propose_signal_desk`'s record-only branch; `decision_levels` above and every other
    # proposer keep the shared bar and the chart cap unchanged.
    desk_bar = shadow_loop.desk_shadow_bar(config, act_threshold)

    def propose(snapshot: ChainSnapshot, clusters: list[NewsCluster],
                result: CycleResult) -> list[OrderIntent]:
        # What the dashboard serves as "the signals" is what THIS cycle ranked.
        # The publish further down sits after three early returns (no thesis,
        # an empty funnel, nothing clearing the entry constraints), and nothing
        # else wrote or cleared these, so the last ranked list was served as
        # current -- `available=True`, its actionable count, graded rows on the
        # watchlist -- for as long as the thesis stayed away. Cleared here and
        # stamped with this cycle, so a cycle that ranks nothing publishes
        # nothing, and says when. The publish below overwrites all four.
        state.signals = []
        state.signals_at = result.at
        state.signals_threshold = act_threshold
        state.signals_cap = None

        # The whole reading of this snapshot happens once, in `build_view`, and
        # is published on the dashboard state so the Strategy Lab scores its
        # books against the same instant rather than recomputing the gamma flip,
        # the volatility surface and the news resolution once per book. That is
        # the design: one fetch, one view, fanned out. It also removes the way
        # the lab could have quietly stopped being an experiment -- two books
        # scoring from separately-computed readings are not running the same
        # test, and the difference between them stops being the strategy.
        #
        # The router's cross-check is passed through: `assess_data` has always
        # accepted these two arguments and nothing ever supplied them, so the
        # agreement term sat at its single-source default of 0.85 forever.
        view = publish_view(state, snapshot, clusters, config=config,
                            confidence_ceiling=result.level.confidence_ceiling)

        now, asof = view.now, view.asof
        accuracy, regime, vols = view.accuracy, view.chart, view.vols
        best_reading, best_cluster = view.reading, view.cluster

        # 5b. One model call on the strongest cluster, and only that one.
        #
        # The free tier allows fifty requests a day and the loop runs every
        # sixty seconds, so a call per cluster per cycle would exhaust the
        # budget before the opening bell. One cluster, the strongest, and the
        # panel's own thresholds decide whether even that is worth spending.
        #
        # It runs here rather than after the drive because it can only ever
        # *remove* the news thesis, and the drive does not depend on one: a
        # veto leaves the drive's intent to be returned below, exactly as an
        # absent thesis does.
        #
        # Guarded, because a failing stage is recorded and the loop continues.
        # There is no version of "the model errored" that should stop the bot
        # trading on evidence it already has.
        if state.agents is not None:
            _refresh_agent_catalog(state.agents, now)
        agent_record: dict | None = None
        # Only when news is what carried the reading. The model is shown a
        # headline; it is not shown the volatility surface or the chart, and it
        # has no standing to withdraw a thesis it was never given.
        if (state.agents is not None and best_reading is not None
                and best_cluster and view.carried_by == "news"):
            try:
                veto, agent_record = _agent_read(
                    state.agents, best_cluster, best_reading.direction, now,
                    result.level.confidence_ceiling,
                    # Market structure only. The spot and the gamma regime are
                    # public within seconds and are what a reader needs to judge
                    # a headline; nothing about the account, the book or the
                    # size goes anywhere near a prompt. "unknown" rather than a
                    # number when the reading is absent -- unknown is not zero,
                    # and it is certainly not a made-up level.
                    {"gex": str(getattr(view.gamma, "regime", "unknown")),
                     "spot": snapshot.spot,
                     "iv": getattr(next(iter(vols.values()), None),
                                   "implied", None) or "unknown"},
                )
                if veto:
                    result.errors.append(
                        f"agent contradicts the keyword read on "
                        f"{best_cluster.event_class}; news thesis dropped")
                    # Dropped back to the paths the model did not see, not to
                    # nothing. `build_view` resolves news, then structure, then
                    # the chart, and it stops at the first that answers -- so
                    # removing the news read has to re-ask the others rather
                    # than discard them along with it. Letting one veto on a
                    # headline also cancel an independent chart thesis would
                    # give an ungraded classifier a say over evidence it was
                    # never shown, which is the opposite of "a model may remove
                    # a thesis and may never originate one".
                    #
                    # And with the same two arguments `build_view` gives them:
                    # the ladder's ceiling and the blackout. Asked bare, both
                    # default to a ceiling of 1.0 and no blackout, which on an
                    # L3 cycle re-opened here the gap `build_view` closed.
                    best_cluster = None
                    window = is_in_event_window(
                        now, deliveries_intraday=bool(
                            config.get("deliveries_blackout_intraday", True)),
                        earnings_mode=earnings_blackout_mode(config))
                    blackout = window.name if window else None
                    ceiling = float(result.level.confidence_ceiling)
                    best_reading = (
                        structural_reading(vols, view.chart, accuracy,
                                           ceiling=ceiling,
                                           in_event_window=blackout)
                        or chart_only_reading(view.chart, accuracy,
                                              ceiling=ceiling,
                                              in_event_window=blackout))
                    if best_reading is None:
                        result.errors.append(
                            "no structural thesis and no chart direction behind "
                            "the vetoed news read")
            except Exception as exc:
                log.exception("agent read failed; the cycle continues without it")
                agent_record = {"verdict": "error",
                                "error": f"{type(exc).__name__}: {exc}"}

        # The Opening Drive (F23), read before anything below it can return.
        #
        # It is the one path that depends on nothing else: it fires on a clock,
        # and the sessions it exists to cover are precisely the ones where the
        # news path clears nothing. So every early return after this point
        # returns the drive's intent rather than an empty list -- a strategy
        # reachable only once another one has already succeeded is not
        # reachable, which is how this repository has lost subsystems before.
        #
        # It prices against `view.surface` rather than fitting its own. The
        # surface is one walk of the whole book solving implied volatilities,
        # and the view exists so that walk happens once a cycle.
        drive_intents: list[OrderIntent] = []
        if drive_log is not None:
            drive_intents = _opening_drive_intents(
                snapshot, result, config=config, state=state,
                drive_log=drive_log, surface=view.surface, asof=asof,
                view=view, bar_stage=bar_stage)
        # The MACD/RSI strategy (docs/macd-rsi.md), an isolated proposer beside the drive: it
        # shares the drive's contract selection and nothing else, and every intent it builds still
        # faces all of `evaluate`. Its own try, so a defect here costs its own candidate and not
        # the drive's or the news path's. With the switch off (or no runtime) it adds nothing.
        if macd_rsi is not None:
            try:
                drive_intents = drive_intents + _macd_rsi_intents(
                    snapshot, result, config=config, state=state, runtime=macd_rsi,
                    surface=view.surface, asof=asof, view=view, bar_stage=bar_stage)
            except Exception as exc:
                log.exception("macd_rsi: the proposer raised; no MACD/RSI order this cycle")
                result.errors.append(f"macd_rsi: {type(exc).__name__}: {exc}")
        # The long-term strategy (LONG-TERM, 27 Oct 2026): a third isolated proposer, beside the
        # drive and MACD/RSI. Its direction is its OWN read of the shared one-minute tape
        # (`bar_stage`), never the drive's reading above (SEGREGATION Group B, 11 Nov 2026) --
        # and every intent it builds still faces all of `evaluate`. Its own try, so a defect
        # here costs its own candidate and not the drive's, MACD/RSI's or the news path's. With
        # the switch off (or no runtime) it adds nothing.
        if long_term_log is not None:
            try:
                drive_intents = drive_intents + _long_term_intents(
                    snapshot, result, config=config, state=state, log=long_term_log, asof=asof,
                    bar_stage=bar_stage, view=view, iv_history=entry_iv,
                    macd_cycle=getattr(macd_rsi, "cycle", None))
            except Exception as exc:
                log.exception("long_term: the proposer raised; no long-term order this cycle")
                result.errors.append(f"long_term: {type(exc).__name__}: {exc}")
        # Everything `build_view` could not measure, recorded on EVERY cycle.
        #
        # This line used to sit four lines below, inside the `best_reading is
        # None` branch, which returns immediately -- so the view's notes were
        # recorded on exactly the cycles that cannot trade and dropped on
        # exactly the cycles that can. The note that matters most is the one
        # about the realised-volatility baseline: `realised_vol` returns None
        # whenever fewer than 22 daily closes are available, the closes come
        # from a single vendor call at `get_regime` kept only `if closes:`, and
        # on a fresh process after a failed or empty response the baseline is
        # absent for the whole session. Every `VolReading` is then UNKNOWN,
        # `buyer_factor` is a neutral 1.0 for every expiry, and the volatility
        # re-weighting is off -- silently, on precisely the cycles that can
        # place an order. That vendor is measured to return 400 for a single
        # cycle and 200 again minutes later, so this is the ordinary case and
        # not a hypothetical one.
        #
        # The notes cost one line each and they are the difference between "the
        # gate was off" and "nothing was wrong".
        result.errors.extend(view.notes)

        # The desk's own candidate universe, computed once and unconditionally
        # -- see `_candidate_universe` for the two filters it applies and why
        # they run before anything is scored. Moved out from under
        # `best_reading is not None` so it runs on every cycle rather than
        # only the ones the news/chart path has a thesis for: the live signal
        # desk below needs the identical set on precisely the cycles that
        # path has nothing to say, which is 683 of them in a row measured
        # today.
        cap = affordable_cap(config, getattr(state, "portfolio", None),
                             getattr(state, "marks", None))
        from tbot.risk.exits import SESSION_HOURS, ExitRules, entry_decay_horizon_hours
        # The rules the engine is actually exiting on when it has published
        # them, and its own defaults otherwise -- the same fallback
        # `/api/positions` uses, so the entry gate and the exit ladder cannot
        # disagree about the budget. See `_candidate_universe`.
        exit_rules = getattr(state, "exit_rules", None) or ExitRules()
        # The session the tenor floor and the event kink are measured from:
        # `market_date` of the engine's clock, which `Engine.tick` stamps on
        # `result.at` before any of this runs. `view.asof` is deliberately not
        # used: it is the *snapshot's* market date, which on a book carried
        # across a session boundary is a day behind. The kink now refuses
        # through the first BUYABLE expiry rather than "session + 1 calendar
        # day", which on TSLA's Mon/Wed/Fri listing matched nothing three days
        # a week -- see `_candidate_universe`.
        # What the book already holds in each contract, at cost -- the same
        # `cost_basis()` R2 adds the order to -- and R2's own position cap.
        # See `_candidate_universe`, filter (c).
        book = getattr(state, "portfolio", None)
        held_cost: dict[str, float] = {}
        if book is not None:
            try:
                held_cost = {p.occ_symbol: p.cost_basis()
                             for p in book.open_positions}
            except Exception:
                held_cost = {}         # never raises: R2 still refuses
        # R2's own number, ceiling included: R2 caps a POSITION at
        # `min(fraction x base, max_cost_per_contract)` (capital ledger, design
        # 4.8), so this mirrors it by asking `affordable_cap` as it stands. It used
        # to REMOVE the ceiling here because R2 had none; leaving that override in
        # place would rank a contract R2 then refuses every cycle.
        position_cap = affordable_cap(config, book, getattr(state, "marks", None))
        # The decay ceiling runs on the entry decay horizon, a setting of its own and NOT the
        # ladder's hold (QUICK-PROFIT, 2026-10-05; DECAY-HORIZON, 13 Oct 2026): the one reader,
        # `tbot.risk.exits.entry_decay_horizon_hours`, is the one the opening drive's
        # `select_contract` calls. Only `_candidate_universe` is given the replaced rules; the
        # cost estimates below keep the real hold.
        cu = _candidate_universe(view, config=config, cap=cap,
                                 exit_rules=replace(
                                     exit_rules,
                                     max_hold_hours=entry_decay_horizon_hours(config)),
                                 session=market_date(result.at),
                                 held_cost=held_cost,
                                 position_cap=position_cap)
        rows = cu["rows"]

        # The live signal desk (F-something, "widen the stream of real,
        # graded observations"): five of `lab_signals.SIGNALS`, each against
        # its own mirror, scored through the identical `rank_contracts` /
        # `apply_volatility` path and the identical `rows` the news path is
        # about to score (or has already refused) below. Runs before the
        # `best_reading is None` early return, for the same reason the
        # opening drive does: the cycles it exists to cover are precisely the
        # ones the news/chart path has nothing to say on.
        #
        # Wrapped in its own `try/except` in addition to the one every
        # individual signal already has inside `propose_signal_desk` --
        # belt and suspenders, so a defect in this desk's own setup code (not
        # a signal, the function around them) cannot cost the opening drive's
        # or the news path's candidates too. "A cycle never raises."
        # RECORD-ONLY what-if views (DESK-SHADOW-BAR): cleared here, so a cycle that stages nothing
        # leaves nothing, and stamped with this cycle when staged below.
        state.desk_shadow = None
        desk_shadow_out: list | None = [] if desk_bar is not None else None
        try:
            signal_desk_intents, signal_desk_note = propose_signal_desk(
                view=view, rows=rows, snapshot=snapshot, config=config,
                cap=cap, act_threshold=act_threshold, chart_cap=chart_cap,
                level=result.level,
                shadow_bar=desk_bar, shadow_out=desk_shadow_out,
                venue_is_remote=(None if state.venue_status is None
                                 else bool(state.venue_status.remote)),
                # Collected for grading, never for trading. See
                # `Application._record_signal_readings`.
                readings_out=result.signal_readings,
                # Same collection point, the raw decision-time reading behind each one
                # above. See `Application._record_signal_readings` -- it writes this list
                # to `signal_desk_decision_features` once, after `engine.tick` returns.
                decision_features_out=result.signal_desk_features,
                # The same definition of "a new observation, not the same one
                # re-read" the opening drive enforces: a same-direction
                # re-fire of one tag waits this long after its last fill.
                last_fired=desk_fires,
                # Its OWN key since 13 Oct 2026 (DRIVE-TRIGGER): the drive's gap went to one
                # minute at the operator's request, and this desk has no move-change half to
                # lean on, so it keeps the thirty minutes it always ran.
                refire_min_gap_min=float(
                    config.get("signal_desk_refire_min_gap_min",
                               DEFAULTS["signal_desk_refire_min_gap_min"])))

        except Exception as exc:
            log.exception("signal desk: propose_signal_desk raised; treated "
                          "as no proposals this cycle")
            # Deliberately NOT prefixed "signal desk:" -- that prefix is
            # `web/api.NORMAL_CYCLE_NOTES`' marker for the desk's routine,
            # every-cycle report and is painted un-alarming on purpose. A
            # single signal erroring is exactly that routine case (it is
            # reported inline, inside the note, by `propose_signal_desk`
            # itself); the whole desk raising before it could report anything
            # is not, and must read as the fault it is.
            signal_desk_intents, signal_desk_note = (
                [], f"signal desk crashed: {type(exc).__name__}")
        if signal_desk_note:
            result.errors.append(signal_desk_note)
        # DESK-SHADOW-BAR: stage what the desk recorded under the shared bar. Its own guard, so a
        # fault here costs this cycle's what-if rows and nothing the desk or any other strategy
        # proposes ("a cycle never raises"). Written after the tick by `_record_shadow_loop`.
        if desk_shadow_out:
            try:
                state.desk_shadow = shadow_loop.stage_desk_shadow(
                    desk_shadow_out, cycle_at=result.at, act_threshold=act_threshold,
                    shadow_bar=float(desk_bar), spot=snapshot.spot, spot_source=snapshot.source)
            except Exception:
                log.warning("shadow loop: could not stage the desk what-if rows; the cycle is "
                            "unaffected", exc_info=True)

        # Cheapest ROUND TRIP first, and a round trip is spread plus decay.
        #
        # Defined here -- above every return point in this function, not only
        # the last one -- so the signal desk's candidates above are ranked
        # the identical way the news path's own are ranked below; a second
        # copy at the bottom of this function would be exactly the kind of
        # driftable duplicate this repository's own rule warns against.
        #
        # With `max_concurrent_positions = 1` the first intent that clears
        # the eighteen rules is the only trade of the cycle -- so this line,
        # not the confidence score, chooses the contract. Absolute spread in
        # dollars falls with premium and with tenor, so ordering by it
        # ordered by cheapness and shortness, which on this universe is
        # ordering by decay descending: the sort minimised the one cost the
        # gates price and maximised the one nothing prices at all.
        #
        # The stated rationale was that the daily cost budget is finite, and
        # the measurement does not support it. R7's budget is $25 a day at
        # the $500 float against $1-$7 of spread a round trip on the
        # affordable book, so it has never been the binding constraint; decay
        # on the same contracts runs three to sixteen times the spread.
        # Measured on the live trade this sort chose: $1.00 of spread against
        # $15.90 of decay over a 1.34-hour hold, while the eight-day contract
        # three places down the list cost $3.00 and $8.25 -- $11.25 against
        # $16.90. The sort took the more expensive trade because it looked
        # cheaper on the only axis anyone measured.
        #
        # Both terms are already in hand and both are the exit ladder's own
        # arithmetic: `max_hold_hours` against a 6.5-hour session is the most
        # decay any position can be charged before TIME closes it, so this is
        # a bound on the round trip rather than an estimate of it. An
        # unmeasured theta is charged at `assumed_daily_decay`, the same
        # worst case the ladder will manage it under.
        #
        # A sort adds nothing to the list. Every intent here has already
        # cleared every gate and still faces all eighteen rules; what changes
        # is which of them the one open slot is offered to first.
        def _round_trip_cost(intent) -> float:
            friction = intent.round_trip_friction()
            if friction is None:
                return float("inf")
            decay = 0.0
            for leg in intent.legs:
                th = leg.quote.theta
                mid = leg.quote.mid or 0.0
                per_share = (exit_rules.assumed_daily_decay * mid
                             if th is None or th >= 0.0 else abs(th))
                decay += per_share * leg.ratio
            hold = exit_rules.max_hold_hours / SESSION_HOURS
            return friction + decay * hold * 100.0 * intent.quantity

        def _hit_rate_needed(intent) -> float:
            """The share of trades this contract must win to break even.

            **The cost was already right; the payoff was missing.** The sort
            above ranks by `friction + decay`, which is what a round trip
            COSTS. It never asks what the contract PAYS -- and that is
            decided by delta, because delta is how much of the underlying's
            move the option actually captures. Ranking on cost alone
            therefore ranks on cheapness, and the cheapest options on this
            board are the far out-of-the-money ones that barely move.

            Measured on the recorded book, 2026-09-16, 293 contracts
            affordable under the real $250 cap:

                                delta   spread   theta(2h)   must win
                best contract   0.072    $2.00     $3.38        70.0%
                worst           0.022   $17.00     $1.43       270.2%

            The live sort picks near the bottom of that range -- delta 0.017
            to 0.039 -- because those cost least. Same signal, same account,
            same eighteen rules, and a bar two hundred points higher.

            `cost` is `_round_trip_cost`, unchanged and reused rather than
            recomputed, so the two rankings cannot drift apart. `pays` is the
            median absolute move of the underlying over the hold, converted
            through delta. A contract with no delta cannot be ranked and
            sorts last rather than first: unknown is not the favourable
            value.

            This is a RELATIVE ordering, not a claim that any contract is
            profitable. Every number here says the opposite -- 70% is far
            above anything this bot has been shown to predict. It picks the
            least bad of what the rules already permitted.
            """
            cost = _round_trip_cost(intent)
            if cost == float("inf"):
                return float("inf")
            hold_h = exit_rules.max_hold_hours
            pays = 0.0
            for leg in intent.legs:
                dl = leg.quote.delta
                if dl is None:
                    return float("inf")
                pays += abs(dl) * leg.ratio
            pays *= _median_move(hold_h) * 100.0 * intent.quantity
            if pays <= 0.0:
                return float("inf")
            return (pays + cost) / (2.0 * pays)

        # Least-bad first. `_round_trip_cost` is kept as the tie-break so a
        # contract that cannot be ranked on payoff still orders sensibly.
        signal_desk_intents.sort(
            key=lambda i: (_hit_rate_needed(i), _round_trip_cost(i)))

        if best_reading is None:
            # `build_view` resolves all three paths -- a corroborated story,
            # then a structural thesis, then the chart alone -- and records
            # which one carried, so there is nothing left to fall back to here.
            # The drive is still returned: it is a separate strategy, and a
            # session with no thesis is precisely the session it exists for.
            return drive_intents + signal_desk_intents

        # What this kind of news has done before.
        book = state.precedent
        prec = (book.lookup(str(best_cluster.event_class))
                if book and best_cluster is not None else None)

        # 7. Score the contracts this account can actually buy.
        #
        # Affordability is filtered BEFORE ranking, not after. Ranking first and
        # filtering second was a real bug: on a $356 underlying the highest
        # scoring contracts are all near the money at $300-500 each, so the top
        # of the ranking was always above the $150 per-contract cap and the
        # engine proposed nothing while 23 affordable contracts sat inside the
        # delta band unexamined. Rank what you can buy. The universe itself --
        # `cu`, `cap`, `rows` -- was computed above, unconditionally, by
        # `_candidate_universe`; what follows reports the two checkpoints that
        # used to be inline there, against the identical numbers.
        delta_lo, delta_hi = cu["delta_lo"], cu["delta_hi"]
        tenor_floor, funnel = cu["tenor_floor"], cu["funnel"]
        if not cu["funnel_rows"]:
            # `describe_empty_universe` names the three filters the funnel
            # counts. Two more now run inside the same loop and are not counted
            # separately, so the sentence says so rather than sending the reader
            # to a constraint that was fine -- which is the specific, plausible
            # and wrong answer that function exists to prevent.
            result.errors.append(
                describe_empty_universe(
                    near=funnel["in_tenor"], affordable=funnel["affordable"],
                    quoted=funnel["quoted"], cap=cap, config=config,
                    cost_gated=funnel.get("cost_gated", 0))
                + f"; the window is {tenor_floor}-{config.get('max_dte', 45)} "
                  f"days and the band {delta_lo:.2f}-{delta_hi:.2f} delta, "
                  f"applied here because R18 and R4 refuse outside them")
            return drive_intents + signal_desk_intents

        # 7b. The two hard constraints the funnel cannot express, applied to the
        # same universe before anything is scored -- both already applied by
        # `_candidate_universe`; see its docstring for (a) the decay ceiling
        # and (b) the front-expiry event-premium kink.
        universe, refused = cu["universe"], cu["refused"]
        kink, kink_threshold = cu["kink"], cu["kink_threshold"]
        decay_ceiling = cu["decay_ceiling"]
        why_refused = ", ".join(f"{n} {why}" for why, n in refused.items() if n)
        kink_says = (f"front-expiry kink {kink:.1%} against a "
                     f"{kink_threshold:.0%} threshold"
                     if kink is not None else
                     "no term structure to read a front-expiry kink from")
        if not rows:
            result.errors.append(
                f"{universe} contracts cleared the cap, the liquidity gate and "
                f"the {delta_lo:.2f}-{delta_hi:.2f} delta band, and none "
                f"cleared the entry constraints ({why_refused}); the decay "
                f"ceiling is {decay_ceiling:.0%} of premium a day and "
                f"{kink_says}")
            return drive_intents + signal_desk_intents
        # `view.gamma` is the line that stops `read_gamma_regime` being computed
        # every cycle and consumed by nothing. Its own docstring says where it
        # belongs -- "whether buying premium makes sense", never which way to bet
        # -- and `_gamma_factor` takes the regime read and nothing else, so
        # there is no argument through which it could express a direction. It is
        # capped at exactly 1.0: damped gamma discounts a marginal trade and a
        # negative regime is recorded and priced at neutral, so gamma can
        # withdraw a trade and can never create one.
        signals = rank_contracts(rows, best_reading, precedent=prec,
                                 regime=regime, data=accuracy,
                                 gamma=view.gamma,
                                 chart_cap=chart_cap,
                                 act_threshold=act_threshold)

        # The volatility reading applies per expiry, so it is folded in after
        # ranking rather than inside score_contract, which sees one contract at a
        # time and has no view of the term structure. Bounded 0.70-1.10, so it
        # can discourage or mildly encourage and never carry a trade alone.
        # Measured 2026-09-04: the zero-day contract carried a 13.5-point
        # volatility premium over realised while every expiry from five days out
        # was priced below it, and the $150 cap pushes the affordable set toward
        # exactly the short-dated contracts where the premium is richest.
        signals = apply_volatility(signals, vols, act_threshold=act_threshold)

        # Published for the dashboard, exactly as the engine will use them.
        #
        # `/api/signals` used to re-derive this per request -- re-scoring every
        # cluster and re-ranking the book with a fresh clock, `ceiling=1.0`
        # instead of the level's, no `act_threshold`, and no volatility
        # re-weighting. So the panel explaining a decision was computing a
        # different one: it reported `threshold: 0.44` beside actions decided at
        # the module default of 0.75, and confidences up to 30% above what the
        # engine acted on. A contract could read 0.50 on the page and be 0.35 in
        # the engine.
        #
        # One computation, published, read. The same rule that makes the
        # proposer use R3's own liquidity predicate rather than a copy: a second
        # implementation of a decision is a second decision.
        state.signals = signals
        state.signals_at = now
        state.signals_threshold = act_threshold
        state.signals_cap = cap

        surface = view.surface
        intents: list[OrderIntent] = []
        # Every way a candidate can be dropped, counted.
        #
        # This loop had six bare `continue`s and none of them touched
        # `result.errors`, so a cycle that scored the whole affordable universe
        # and proposed nothing recorded no reason anywhere -- no rejection row,
        # no cycle error, no log line. Reproduced live: L4, a 2,297-contract
        # chain, 80 affordable, `cands 0 errors [] rejection 0`. That is
        # indistinguishable from a proposer that crashed, a ranker that is
        # broken, or a scorer returning an empty list because of a bug.
        #
        # It matters more than it looks. The stated product of these weeks is
        # the collected record of what was considered and what stopped it, and
        # on a quiet tape these are most of the cycles. A refusal the operator
        # cannot see is a refusal the learning loop cannot grade either.
        dropped = {"below threshold": 0, "no quote or over the cap": 0,
                   "unrepriceable": 0, "asking above fair value": 0,
                   "friction not computable": 0, "sized to zero": 0,
                   "friction over the cost gate": 0}

        for sig in signals:
            if not sig.is_actionable:
                dropped["below threshold"] += 1
                continue
            quote = next((q for q in snapshot.quotes
                          if q.occ_symbol == sig.row.occ_symbol), None)
            if quote is None or quote.ask * 100.0 > cap:
                dropped["no quote or over the cap"] += 1
                continue
            rp = reprice(quote, surface=surface, live_spot=snapshot.spot,
                         asof=asof, staleness_s=snapshot.data_age_s, now=now)
            if rp is None:
                dropped["unrepriceable"] += 1
                continue
            # `entry_limit`, not `marketable_limit` alone. Commit 5235fa5
            # landed both halves of the entry correction and only the
            # candidate-book half was wired: every OrderIntent this bot built
            # still priced off the uncorrected repricer, so on a book 900
            # seconds behind a moved market the order rested and never filled
            # while the strategy believed it was long -- the failure CLAUDE.md
            # section 4 records for tick rounding, at thirty times the size.
            # Measured on the candidates it was written for: 19 of 185 had a
            # limit below the true live ask by a median of $25.29, against a
            # $10.00 median round-trip friction on the same contracts.
            #
            # Its refusals are a superset of `marketable_limit`'s, so this is
            # the same gate plus the correction, never a looser one.
            el = entry_limit(rp, view.mark(quote.occ_symbol), max_cost=cap)
            if el is None:
                dropped["asking above fair value"] += 1
                continue      # the market is asking above fair value
            limit = el.price
            friction = quote.round_trip_friction()
            if friction is None:
                dropped["friction not computable"] += 1
                continue
            # R6's friction line on the limit this order will actually carry. The universe
            # was cut on a lower bound of that limit (never looser than R6), so this only
            # ever removes the contract whose real limit, shifted or rounded up, is not
            # enough to carry the ladder term: counted, not silent.
            if not cost_gate(friction, limit, config).ok:
                dropped["friction over the cost gate"] += 1
                continue
            qty = _sized_for_level(sig.quantity, result.level)
            if qty <= 0:
                dropped["sized to zero"] += 1
                continue
            intents.append(OrderIntent(
                legs=[Leg(quote=quote, side=Side.BUY)],
                quantity=qty,
                limit_price=limit,
                submitted_at=now,
                profit_target=friction * config["target_friction_multiple"],
                # See `_opening_drive_intents`: the per-contract measured
                # age when a venue supplied one, the book's declared age
                # otherwise. Worse-of, so R9 only ever tightens.
                quote_age_s=snapshot.quote_age_for(quote),
                underlying_age_s=underlying_age_s(snapshot, state, result.at),
                meta={"repriced": {quote.occ_symbol: rp.theo},
                      # Whether arithmetic moved this limit, recorded where the
                      # belief was formed rather than reconstructed later.
                      "limit_basis": el.basis,
                      "limit_recorded": el.recorded,
                      "limit_shift": el.shift,
                      "confidence": sig.confidence,
                      # Which evidence path produced this belief, carried so the
                      # reflection can grade the paths separately. Recorded at
                      # the moment the belief is formed; inferring it afterwards
                      # from the factor values would be a reconstruction, and a
                      # reconstruction of the thing being measured is not a
                      # measurement.
                      "carried_by": sig.carried_by,
                      "agreement": sig.agreement,
                      # The model's verdict on the cluster that carried this
                      # trade, recorded at the moment the belief was formed.
                      # It changed nothing here -- agreement is not a bonus --
                      # and it exists so that the reflection can eventually grade
                      # the classifier against outcomes. Thirty resolved trades
                      # is the floor before that is a finding; there are none
                      # yet, so this is collection, not evidence.
                      "agent": agent_record,
                      # The greeks the decision was made on, carried so the
                      # reflection can say *why* the trade won or lost rather
                      # than only whether it did. Measured on this chain, decay
                      # runs 8.61% of premium a day against a 2.8% round-trip
                      # spread -- three times the friction -- so "right and
                      # eaten by theta" is the common loss, and it implies a
                      # completely different correction from "wrong".
                      # `vega_known`, not a bare `quote.vega`. `attribution.attribute`
                      # guards on `None` and only on `None`, so a placeholder zero is
                      # attributed as a confident $0.00 volatility leg -- and that term
                      # selects `primary_cause` and writes the lesson the calibrator
                      # reads. Unknown is not zero.
                      # and `iv_known` one line below, for the same reason:
                      # `iv_in` is guarded on None and only on None.
                      "greeks": {"delta": quote.delta, "theta": quote.theta,
                                 "vega": (quote.vega if quote.vega_known
                                          else None),
                                 "iv": (quote.iv if quote.iv_known
                                        else None)},
                      # There may be no cluster at all: the structural thesis
                      # exists precisely for the quiet-news case. Dereferencing
                      # it unconditionally raised AttributeError, which the
                      # engine caught and recorded as a cycle error, so the
                      # whole no-news path failed silently and looked like
                      # "nothing qualified" rather than a crash.
                      "headline": (best_cluster.items[0].title
                                   if best_cluster and best_cluster.items else
                                   "market structure, no news"),
                      "event_class": (str(best_cluster.event_class)
                                      if best_cluster else "structural"),
                      # The real outlets behind this belief, read from the
                      # winning cluster's own items -- `NewsItem.source` is
                      # "the feed that delivered it", the same names
                      # `tbot.data.news.SOURCE_RELIABILITY` is keyed on. This
                      # is what `_learn` records as the decision's `sources`;
                      # see the comment at that call site for what it used to
                      # carry instead (learning-core#10).
                      "news_sources": (
                          tuple(sorted({i.source for i in best_cluster.items}))
                          if best_cluster and best_cluster.items else ()),
                      "factors": {"news": sig.news_factor, "flow": sig.flow_factor,
                                  "precedent": sig.precedent_factor,
                                  "chart": sig.regime_factor,
                                  "data": sig.data_factor}},
            ))

        # A cycle that proposes nothing says why, in the same style
        # `describe_empty_universe` uses two branches above. The universe was
        # not empty -- that case already returned -- so the answer is either
        # "nothing scored high enough" or one of the six drops above.
        #
        # `signal_desk_intents` is in the condition too: a cycle can carry no
        # news thesis and no drive fire and still have proposed something,
        # now that the desk below runs independent of both, and "nothing
        # scored high enough" would misdescribe a cycle where five signals
        # and their mirrors read the book and one of them acted.
        if not intents and not drive_intents and not signal_desk_intents:
            best = max((s.confidence for s in signals), default=None)
            reasons = ", ".join(f"{count} {why}"
                                for why, count in dropped.items() if count)
            # What the entry constraints removed before any of this ran, said
            # here rather than nowhere. A cycle whose universe was mostly
            # refused on decay and then scored nothing has two facts in it, and
            # reporting only the second one sends the reader to the ranker.
            if why_refused:
                result.errors.append(
                    f"{universe - len(rows)} of {universe} candidates were "
                    f"refused before scoring ({why_refused})")
            if signals:
                head = (f"{len(rows)} contracts scored, 0 actionable: "
                        f"best confidence {best:.2f} against a "
                        f"{act_threshold:.2f} threshold")
                result.errors.append(f"{head} ({reasons})" if reasons else head)
            else:
                # `rank_contracts` dropped every scored contract before this
                # loop could see it, so `dropped` is all zeroes and the funnel
                # counts are the only thing that can be said. Silence here was
                # the live case: five consecutive L4 cycles, 80 affordable
                # contracts, and not one row written anywhere.
                result.errors.append(
                    f"{len(rows)} contracts scored and none was published: "
                    f"every one fell below both the show threshold and the "
                    f"{act_threshold:.2f} act threshold")

        # `_round_trip_cost`/`_hit_rate_needed` are defined once, above --
        # before the signal desk's own candidates are ranked -- rather than a
        # second time here; see that definition for the full reasoning.
        # `signal_desk_intents` is folded in before the sort rather than
        # appended after it, so the two groups compete on the identical
        # least-bad-first ordering instead of the desk's own always sorting
        # behind (or in front of) the news path's: "they then compete for the
        # SAME account through the SAME eighteen risk rules."
        intents.extend(signal_desk_intents)
        intents.sort(key=lambda i: (_hit_rate_needed(i), _round_trip_cost(i)))
        return drive_intents + intents

    return propose


TBOT_STANDBY_CBOE = "TBOT_STANDBY_CBOE"
"""Read NOWHERE any more. Kept only so a host that still sets it is told so.

The Cboe option chain this switch used to gate is removed entirely (design
``docs/audit/DESIGN-webull-only-2026-09-27.md`` §0, the operator's 2026-09-27
decision): Webull is the only option-chain source now, armed or not, and
there is no alternative left for this switch to choose between. ``build``
logs one boot WARNING naming this variable, and nothing else, when it finds
it set -- the same treatment a legacy trading-credential name still set in
``.env`` gets (``legacy_trading_env_names_present``, read inside ``build``
below): a name that used to matter and now does nothing deserves saying out
loud rather than being discovered later from a switch that silently never
fires.
"""

TBOT_STANDBY_PYTH = "TBOT_STANDBY_PYTH"
TBOT_STANDBY_STOCKANALYSIS = "TBOT_STANDBY_STOCKANALYSIS"
"""Design §11.3 (2026-09-24 evening, operator decision -- overrides §2/§4/§8).

Webull is the primary spot source. Every OTHER source of the same spot data
still gets its own explicit switch, read at construction in ``build``, never
buried in a config-table row: ``TBOT_STANDBY_PYTH`` (Pyth's independent spot
vote) and ``TBOT_STANDBY_STOCKANALYSIS`` (the stockanalysis quote noted into
the spot consensus -- NOT the stockanalysis five-minute/daily bar chart,
which is a separate concern, `bars.py`, out of scope here per design §8-D4).
``TBOT_STANDBY_CBOE``, the option-chain counterpart of these two, is above:
unlike spot, the option chain has no remaining alternative for a standby
switch to choose between (design §0), so it is read nowhere rather than kept
functional.

**Default: ON.** A standby stays in the rotation and is used only when Webull
is not the better measured source this cycle -- "no single point of failure"
(CLAUDE.md §6). Writing the switch as ``0`` (or ``false``/``no``/``off``)
removes that source **entirely**: it is never constructed and never asked,
which is a stronger statement than "usually loses" and is what an operator
who wants to *prove* Webull-only spot behaviour, or shed a paid feed, needs.

There is a fourth existing switch this design names, ``TBOT_ALLOW_MARKETDATA``
(marketdata.app) -- see ``docs/RUNBOOK-enable-webull-data.md`` for why it is
read nowhere in this build: no marketdata.app client exists in ``src`` for it
to gate.
"""


def _standby_on(env: Mapping[str, str], key: str) -> bool:
    """Is standby source ``key`` still switched on? Default ON.

    The opposite direction from an arming switch (default OFF, an explicit
    "1/true/yes" turns it on): a standby exists to guard against a single point
    of failure, so the safe default is INCLUSIVE, and only an explicit "off"
    spelling (``0``, ``false``, ``no``, ``off``) removes it. Unset, empty or an
    unrecognised value all stay on the safe side -- present.
    """
    v = str(env.get(key, "") or "").strip().lower()
    if not v:
        return True
    return v not in ("0", "false", "no", "off")


# ---------------------------------------------------------------------------
# The watch-only pre-market call (PM-C, docs/audit/research/pm-c-premarket-predictor.md).
#
# Five providers built from objects the loop ALREADY holds: no new request, no new
# source, no new credential, no schema change. Each is a module-level function so it
# is testable alone; `_PremarketFeed` only binds them to the live objects.
# ---------------------------------------------------------------------------
_PREMARKET_BARS_SOURCE = "webull_bars_1m"
"""The label the grader stores for the ONE series it grades on (CC16)."""

_PREMARKET_CLOCK_SLACK_S = 30.0
"""How far after the cycle's start a quote's fetch stamp may sit and still set the call
clock. A fetch stamped later than this is a stalled cycle or a hand-set quote, not a
read this cycle made."""

_PREMARKET_CLOCK_MAX_AHEAD_S = 2 * _PREMARKET_CLOCK_SLACK_S
"""The latest the call clock can be after the cycle's start: a fetch stamp at most
``_PREMARKET_CLOCK_SLACK_S`` after it (see :func:`_premarket_clock`) plus a measured read
time of at most that again. A cluster first seen after this can never be read."""

PREMARKET_MAX_CLUSTERS = 1_000
"""The most clusters the recorder is ever handed. Counted AFTER the window filter, so it
is the clusters the morning's rule would read (a night's news is some hundreds; 1,000 is
well above any real overnight set). Past it the provider raises and the news reading is
unknown. It never truncates or samples: a vote count over a subset is invented data."""


class PremarketClustersOverCap(RuntimeError):
    """More clusters fell inside the news window than :data:`PREMARKET_MAX_CLUSTERS`.

    Raised by the clusters provider on purpose. The recorder catches it, records a
    ``clusters`` error on the morning's row, and the news is read as UNKNOWN (NO CALL
    ``news_unknown``): the alternative, a tally over part of the set, would be a
    measurement nobody made."""


def _aware_dt(value: object) -> bool:
    return isinstance(value, dt.datetime) and value.tzinfo is not None


def _premarket_gap(quote: object, cycle_start: dt.datetime):
    """The recorder's :class:`GapQuote` from the quote THIS cycle fetched, or ``None``.

    A quote whose ``fetched_at`` is earlier than the cycle's start is not an input
    (B3): in production the client returns ``None`` on a failed fetch and ``run_once``
    stores that, so a previous cycle's quote survives only if ``quote_reader()`` raised;
    this guard also protects tests and replay paths that set ``dashboard.quote`` by hand.
    A quote with no fetch stamp, or a naive one, cannot be placed after the cycle began:
    unknown is not fresh. ``None`` is recorded by the rule as ``no provider``.
    """
    if quote is None or not _aware_dt(cycle_start):
        return None
    fetched = getattr(quote, "fetched_at", None)
    if not _aware_dt(fetched) or fetched < cycle_start:
        return None
    return gap_quote_from_extended(quote)


def _premarket_clock(quote: object, cycle_start: dt.datetime,
                     read_s: float | None = None) -> dt.datetime:
    """The call clock: the time the inputs were READ (decision D-4).

    Two things precede the response and both are earlier than the vendor's print can
    be. ``run_once`` takes its clock first and fetches the quote 0 to 2 s later; and
    ``StockAnalysisQuoteClient.fetch`` stamps ``fetched_at`` BEFORE the GET (the
    request start, not the response). The rule refuses a print stamped after the call
    clock, so on a busy tape, where the last print is younger than the request's
    latency, a clock at either point reads the freshest print as a 'future stamp' and
    selects against busy mornings.

    So: the quote's ``fetched_at`` when it lies in ``[cycle start, cycle start +
    30 s]``, plus ``read_s``, the time the loop measured around ``quote_reader()``.
    ``read_s`` of ``None`` means no request was timed (a quote set by hand, a replay):
    the fetch stamp alone, which nothing here can improve. A latency outside
    ``[0, 30 s]``, negative or not a number is not a read this cycle made, like a
    fetch stamp outside its window: the cycle's own start. The vendor's clock against
    ours (skew) is not measured here; a print stamped after the response is still
    refused as future, and the log line carries the margin.
    """
    fetched = getattr(quote, "fetched_at", None)
    if not (_aware_dt(fetched) and _aware_dt(cycle_start) and cycle_start <= fetched
            <= cycle_start + dt.timedelta(seconds=_PREMARKET_CLOCK_SLACK_S)):
        return cycle_start
    if read_s is None:
        return fetched
    if (isinstance(read_s, bool) or not isinstance(read_s, (int, float))
            or not math.isfinite(read_s) or not 0.0 <= read_s <= _PREMARKET_CLOCK_SLACK_S):
        return cycle_start
    return fetched + dt.timedelta(seconds=float(read_s))


def _premarket_news_window(cycle_start: object):
    """``(start, latest)``: the clusters ``read_news`` can keep, or ``None`` for no filter.

    ``read_news`` discards a cluster first seen before the previous session's close
    (``news_window_start``) or after the call time. The call time is the loop's call
    clock, which is the cycle's start plus at most :data:`_PREMARKET_CLOCK_MAX_AHEAD_S`;
    using that as the upper end keeps this a SUPERSET of what the rule keeps, so the rule
    still makes the exact cut and the reading is the one an unfiltered copy would give.
    No cycle start, no session that day or no previous session: no window, no filter (the
    rule then reports the news unknown on its own).
    """
    if not _aware_dt(cycle_start):
        return None
    session = session_for(market_date(cycle_start))
    start = premarket_rule.news_window_start(session) if session is not None else None
    if start is None:
        return None
    return start, cycle_start + dt.timedelta(seconds=_PREMARKET_CLOCK_MAX_AHEAD_S)


def _premarket_in_window(cluster: object, window: tuple) -> bool:
    """Would ``read_news`` consider this cluster? Reads ``first_seen`` only: no copy."""
    try:
        seen = cluster.first_seen          # type: ignore[attr-defined]
    except Exception:
        return False                       # ``votes_from_clusters`` skips an unreadable one
    start, latest = window
    return _aware_dt(seen) and start <= seen <= latest


def _premarket_clusters(engine: object, cycle_start: object = None) -> list:
    """A deep COPY of the engine's clusters the morning's rule can read (B5).

    ``NewsCluster`` is a mutable ``slots`` dataclass holding a mutable list, so a recorder
    that sorted or edited what it was handed would edit the engine's own world; an import
    test cannot see that. Only the clusters inside the news window are copied: ``read_news``
    discards the rest, and copying them cost about 70 ms at 320 clusters and 2.3 s at 10,000
    (PM-C-FOLLOW). They are selected by reading ``first_seen``, which copies nothing.

    More than :data:`PREMARKET_MAX_CLUSTERS` survivors RAISES :class:`PremarketClustersOverCap`
    rather than returning a subset: the recorder records the error and the news is unknown.
    """
    held = list(getattr(engine, "last_clusters", None) or ())
    window = _premarket_news_window(cycle_start)
    if window is not None:
        held = [c for c in held if _premarket_in_window(c, window)]
    if len(held) > PREMARKET_MAX_CLUSTERS:
        raise PremarketClustersOverCap(
            f"{len(held)} clusters fall inside the news window, past the cap of "
            f"{PREMARKET_MAX_CLUSTERS}; none is read, because a vote over part of them "
            f"is not a measurement")
    return copy.deepcopy(held)


def _premarket_news_health(registry: object) -> list[NewsFeedState]:
    """The NEWS feeds' last answer, and only theirs (B6, CC10).

    ``SourceRegistry.sources`` also holds ``webull_chain`` (and ``webull_bars`` in mode
    ``on``): forwarding every row would let a healthy option chain make dead news feeds
    read as healthy. A feed that has never answered is reported with ``last_success``
    ``None`` -- unknown, which the rule skips -- not dropped and not stamped now.
    """
    sources = getattr(registry, "sources", None) or {}
    states: list[NewsFeedState] = []
    for name in sorted({s.name for s in NEWS_SOURCES}):
        row = sources.get(name)
        if row is None:
            continue
        states.append(NewsFeedState(source=name, social=name in SOCIAL_SOURCES,
                                    last_success=row.last_success))
    return states


def _premarket_events(start: dt.datetime, end: dt.datetime) -> list:
    """Scheduled events INSIDE ``[start, end]`` (B7): the window, not the future.
    ``upcoming_events(now)`` returns only ``now <= when`` and would return nothing for a
    morning whose jobs report was at 08:30."""
    return [e for e in TSLA_SCHEDULE + MACRO_SCHEDULE if start <= e.when <= end]


def _premarket_bars(bar_stage: object, session: object, at: dt.datetime):
    """The grading bars: the Webull book's 1-minute series, labelled, or ``None`` (B8).

    ``None`` when the stage has no book (mode ``off``), when ``trading_series`` refuses
    (delayed or undeclared) and when the series is empty. It never falls back to
    ``dashboard.intraday`` (the stockanalysis series): an entry and an exit from two
    providers is the mistake CC16 names. With ``None`` the row stays ``pending`` and
    expires ``missing_open_bar`` at the close, which the process statistics show.
    """
    if bar_stage is None:
        return None
    series = bar_stage.trading_series("1m", at)
    if series is None or not getattr(series, "bars", None):
        return None
    return BarsRead(series=series, source=_PREMARKET_BARS_SOURCE)


_PREMARKET_GAP_READERS = {"stockanalysis_extended": _premarket_gap}
"""``GAP_SOURCE`` -> the function that reads it from the dashboard quote (B9). Looked up,
never assumed: a rule that names a source with no reader here builds no recorder."""


class _PremarketFeed:
    """The recorder's providers, bound to the live objects.

    ``cycle_start`` is set by :meth:`Application._record_premarket` before the recorder
    runs. Every method returns what its recorder slot expects and none makes a request.
    """

    def __init__(self, *, dashboard, engine, registry, bar_stage, gap_reader) -> None:
        self.dashboard = dashboard
        self.engine = engine
        self.registry = registry
        self.bar_stage = bar_stage
        self.gap_reader = gap_reader
        self.cycle_start: dt.datetime | None = None
        self.last_copy_ms: float | None = None

    def begin_cycle(self, at: dt.datetime) -> None:
        self.cycle_start = at
        self.last_copy_ms = None

    def gap(self, at: dt.datetime):
        if self.cycle_start is None:
            return None
        return self.gap_reader(getattr(self.dashboard, "quote", None), self.cycle_start)

    def clusters(self) -> list:
        started = time.monotonic()
        try:
            return _premarket_clusters(self.engine, self.cycle_start)
        finally:
            # Measured whether it returned or raised, so the cycle's log line says how
            # long a refusal took too.
            self.last_copy_ms = (time.monotonic() - started) * 1000.0

    def news_health(self) -> list[NewsFeedState]:
        return _premarket_news_health(self.registry)

    def events(self, start: dt.datetime, end: dt.datetime) -> list:
        return _premarket_events(start, end)

    def bars(self, session: object, at: dt.datetime):
        return _premarket_bars(self.bar_stage, session, at)


def _build_premarket(*, config: dict, conn: object, dashboard: object, engine: object,
                     registry: object, bar_stage: object, quote_reader: object,
                     read_only: bool):
    """``(recorder, feed)``, or ``(None, None)``; and the boot lines, always (B10).

    Off, or ``read_only``: nothing is constructed. On, the gap source is LOOKED UP: a
    rule naming a source with no reader, a missing quote reader or a symbol other than
    the study's is an ERROR and no recorder, so WO-SPOT removing the vendor's client
    fails openly instead of turning every morning into 'no usable gap' (CC41).
    """
    switch = bool(config.get("premarket_recorder_enabled", False))
    mode = getattr(bar_stage, "mode", "off")
    source = premarket_rule.GAP_SOURCE
    recorder = feed = None
    if switch and not read_only:
        reader = _PREMARKET_GAP_READERS.get(source)
        if quote_reader is None:
            log.error("premarket: the recorder is switched on but there is no quote reader; "
                      "no recorder was built (its gap source %s is read from the quote the "
                      "cycle fetches)", source)
        elif reader is None:
            log.error("premarket: the rule's gap source %r has no reader in the loop; no "
                      "recorder was built (readers exist for: %s)", source,
                      ", ".join(sorted(_PREMARKET_GAP_READERS)))
        elif conn is None:
            log.error("premarket: there is no ledger connection; no recorder was built")
        elif str(config.get("symbol", "")).upper() != "TSLA":
            log.error("premarket: the study is registered for TSLA and this process trades "
                      "%r; no recorder was built", config.get("symbol"))
        else:
            feed = _PremarketFeed(dashboard=dashboard, engine=engine, registry=registry,
                                  bar_stage=bar_stage, gap_reader=reader)
            recorder = PremarketRecorder(
                conn, symbol="TSLA", gap=feed.gap, bars=feed.bars,
                clusters=feed.clusters, news_health=feed.news_health, events=feed.events)
    try:
        log.info("%s", premarket_boot_line(conn, dt.datetime.now(dt.UTC)))
    except Exception:
        log.exception("premarket: the boot line failed")
    log.info("premarket: recorder %s; gap=%s via the dashboard quote; grading=webull bar "
             "book mode=%s; switch=%s%s",
             "ON" if recorder is not None else "OFF", source, mode,
             "on" if switch else "off", ", read-only process" if read_only else "")
    if recorder is not None and mode == "off":
        log.warning("premarket: the recorder is ON and the Webull bars are off (TBOT_WEBULL_BARS): "
                    "there is no series to grade on, so every row will expire unscored")
    return recorder, feed


def _log_premarket(conn: object, symbol: str, actions: tuple[str, ...], *,
                   clock: dt.datetime, at: dt.datetime, feed: object | None,
                   run_ms: float, read_s: float | None = None) -> None:
    """The one line per cycle that did something (B11). Provisional evaluations are
    REPLACED by the next cycle, so this line is the only record of why a cycle refused --
    and the measurement the call-clock decision (D-4) needs. A morning that leaves the
    study (``excluded:*``) is a WARNING."""
    parts = [f"actions={','.join(actions)}"]
    if conn is not None and any(a.split(":", 1)[0] in ("called", "missed", "finalized")
                                for a in actions):
        row = premarket_store.get_row(conn, market_date(clock), symbol)
        if row is not None:
            def num(value: object, spec: str) -> str:
                return "-" if value is None else format(float(value), spec)

            price_at = premarket_store.parse_iso(row.get("gap_price_at"))
            margin = ("-" if price_at is None
                      else format((price_at - at).total_seconds(), "+.1f"))
            parts += [f"call={row['call']}", f"reason={row['reason']}",
                      f"gap_why={row['gap_why'] or '-'}", f"gap={num(row['gap'], '+.4f')}",
                      f"gap_age_s={num(row['gap_age_s'], '.1f')}",
                      f"attempts={row['attempts']}", f"lead_s={num(row['lead_s'], '.0f')}",
                      f"price_at_minus_cycle_s={margin}"]
    parts += [f"quote_read_s={'-' if read_s is None else format(float(read_s), '.2f')}",
              f"clock_minus_cycle_s={(clock - at).total_seconds():+.2f}"]
    copy_ms = getattr(feed, "last_copy_ms", None)
    parts += [f"clusters_copy_ms={_premarket_ms(copy_ms)}", f"run_ms={run_ms:.1f}"]
    level = logging.WARNING if any(a.startswith("excluded:") for a in actions) \
        else logging.INFO
    log.log(level, "premarket: %s", " ".join(parts))


def _premarket_ms(value: object) -> str:
    return "-" if value is None else f"{float(value):.1f}"


HELD_WATCH_KEYS: tuple[str, ...] = ("held_watch_mode", "held_watch_seconds",
                                    "held_watch_max_requests_per_60s", "held_watch_suspend_warm")
"""The watch's four keys, in the order the boot line shows them."""


def _watch_tsla_bars(bar_stage, at: dt.datetime) -> list:
    """TSLA's final one-minute bars from the application's own bar book, for the learned shadow
    profile: the very tape the TSLA exits read, no second copy and no request. ``[]`` when the book
    holds none. Never raises."""
    try:
        series = bar_stage.trading_series("1m", at) if bar_stage is not None else None
        return list(series.bars) if series is not None else []
    except Exception:
        log.exception("macd_rsi watcher: TSLA's bars could not be read")
        return []


def _build_macd_rsi_watcher(config: dict, quotes, chain_builder, bar_stage, *, read_only: bool,
                            env) -> MacdRsiWatcher | None:
    """The record-only MACD/RSI watcher (TSLA only since N13, 20 Nov 2026: SPY and QQQ were removed),
    or ``None`` -- which is the loop exactly as it was.

    ``None`` when the switch is off, on a prod profile or with real-money credentials (the pin,
    :func:`tbot.shadow_learning.research.macd_rsi_watcher.watcher_allowed`), in a reporting process beside a live
    service (it must not ask a venue the service is rate-limited on) and with no Webull data
    reader (nothing to ask with), with the host's bar switch off (``TBOT_WEBULL_BARS``: off means
    no bars request, from anyone) or with a reader that lacks the record-only lane. The reason is
    logged at every boot, because a watcher that is
    silently absent is the defect. It adds NO request path of its own: it reads through the shared
    reader's record-only lane and yields to the chain (``MacdRsiWatchGate``). Never raises.
    """
    try:
        allowed, why = watcher_allowed(config, env)
        if read_only:
            allowed, why = False, "a reporting process never asks the venue"
        if not allowed:
            log.info("macd_rsi watcher: OFF (%s)", why)
            return None
        if quotes is None:
            log.warning("macd_rsi watcher: ON in the configuration but no Webull data reader was "
                        "built (no data credentials, or the venue is not armed), so it has nothing "
                        "to ask: the TSLA pre-market look will have no data")
            return None
        if getattr(bar_stage, "mode", "off") == "off":
            # The host's bar switch is the one place that says "ask the venue for bars". Off means
            # no bars request, no bar file and no bar directory, whoever asks; the watcher is a bar
            # consumer, so it is absent too (the TSLA rule says the same at boot).
            log.info("macd_rsi watcher: OFF (the Webull bar switch TBOT_WEBULL_BARS is off, and "
                     "off means no bars request at all; set it to shadow or on to watch)")
            return None
        if not callable(getattr(quotes, "shadow_bars_fetch", None)):
            log.warning("macd_rsi watcher: OFF (the Webull data reader has no record-only bars "
                        "lane, so the watcher has nothing to ask with)")
            return None
        gate = MacdRsiWatchGate(
            chain_hold=getattr(chain_builder, "hold_reason", None),
            tsla_bars_hold=getattr(quotes, "bar_breaker_reason", None),
            # the watcher runs after the tick: judge the chain's window at the wall clock, not
            # at the cycle's start, or this cycle's scan counts twice (WATCH-GATE-CLOCK)
            clock=lambda: dt.datetime.now(dt.UTC))
        watcher = MacdRsiWatcher(
            quotes=quotes, data_dir=config["data_dir"], config=config, env=env, gate=gate,
            tsla_bars=lambda at: _watch_tsla_bars(bar_stage, at))
        log.info("macd_rsi watcher: ON, record only (it places no order). It watches TSLA only: "
                 "a pre-market look for TSLA from 08:00 ET and TSLA's second shadow profile "
                 "(learned_15m, read off the bot's own TSLA bars, no request). SPY and QQQ were "
                 "removed on 20 Nov 2026 (N13): no SPY or QQQ request, no SPY or QQQ shadow "
                 "trade; their recorded files stay on disk. No bars request in session; before "
                 "09:30 at most one pre-market request per cycle, yielding to the TSLA chain. "
                 "NOT a measured edge: docs/macd-rsi-pages.md")
        return watcher
    except Exception:
        log.exception("could not build the MACD/RSI watcher; the loop runs without it")
        return None


def _build_market_lane(config: dict, quotes, chain_builder, bar_stage, *, read_only: bool,
                       env) -> MarketLane | None:
    """The record-only market lane (F16, 24 Nov 2026: two market ETFs' bars), or ``None`` -- the loop exactly as
    it was.

    ``None`` when the switch is off, on a prod profile or with real-money credentials, in a reporting
    process, with no data folder, with the host's bar switch off (``TBOT_WEBULL_BARS``) and with no Webull
    reader or one without the lane's method (:func:`tbot.data.market_lane.market_lane_allowed`). The reason
    is logged at every boot, because a lane that is silently absent is the defect. It yields to the TSLA
    chain and the TSLA bars reader and has its own breaker. Never raises.
    """
    try:
        allowed, why = market_lane_allowed(
            config, env, read_only=read_only, reader=quotes,
            bars_mode=getattr(bar_stage, "mode", "off"))
        if not allowed:
            log.info("market lane: OFF (%s)", why)
            return None
        gate = MarketLaneGate(
            chain_hold=getattr(chain_builder, "hold_reason", None),
            tsla_bars_hold=getattr(quotes, "bar_breaker_reason", None),
            own_hold=getattr(quotes, "market_bars_breaker_reason", None),
            # the lane runs after the tick: judge its window at the wall clock, not the cycle's start
            clock=lambda: dt.datetime.now(dt.UTC))
        lane = MarketLane(quotes=quotes, recorder=BarBook(config["data_dir"]), gate=gate)
        log.info("%s", lane.describe_boot())
        return lane
    except Exception:
        log.exception("could not build the market lane; the loop runs without it")
        return None


def _build_held_watch(config: dict, builder: WebullChainBuilder | None, *,
                      read_only: bool) -> HeldWatch | None:
    """The watch, or ``None`` -- which is the loop exactly as it was (HELD-WATCH-A).

    ``None`` for ``off``, for any mode this build does not have (``act`` is refused long before
    here, and is not read as ``publish`` if it ever arrived), for a reporting process beside a
    live service (it must not read a venue the service is rate-limited on), and for a build with
    no Webull chain builder (nothing to ask with). Never raises.
    """
    try:
        if str(config.get("held_watch_mode")) != "publish" or read_only or builder is None:
            return None
        return HeldWatch(
            builder=builder, mode="publish",
            seconds=float(config["held_watch_seconds"]),
            max_requests_per_60s=int(config["held_watch_max_requests_per_60s"]),
            suspend_warm=bool(config["held_watch_suspend_warm"]),
            recorder=HeldWatchRecorder(config["data_dir"]))
    except Exception:
        log.exception("could not build the held-position watch; the idle wait is the plain wait")
        return None


def _report_held_watch(config: dict, built_in: dict, rows: dict, env,
                       watch: HeldWatch | None, *, builder_present: bool,
                       read_only: bool) -> None:
    """Say, at every boot, whether the watch runs, with what, and where each value came from.

    The value and the SOURCE of each of the four keys (default, settings row, environment, or the
    prod profile that clamped it), the way ``_report_exit_dials`` does; and why it is NOT running
    when it is not, because a feature that is silently absent is the defect. Never raises.
    """
    try:
        sources = value_sources(HELD_WATCH_KEYS, built_in, rows, env=env)
        for key in HELD_WATCH_KEYS:
            asked = rows[key] if str(sources[key]).startswith("settings row") else built_in.get(key)
            if key in config and asked is not None and config[key] != asked:
                sources[key] = (f"{sources[key]}, asked {asked!r}, held to {config[key]!r} by the "
                                f"{config.get('profile', '?')} profile")
        values = "; ".join(f"{k}={config[k]!r} [{sources[k]}]" for k in HELD_WATCH_KEYS)
        if watch is not None:
            log.info("held watch: ON, publish only (it places no order and changes no exit "
                     "decision). Every %.1fs between cycles while a lot is held and the exchange "
                     "is in session, at most %d option requests per 60 s inside the scan's "
                     "window and a reserve of %d; a request starts only if its worst case "
                     "(%.0fs) still fits before the next cycle is due, and a quote whose own "
                     "stamp is older than the exits' fresh-bid bound is a gap, not a mark; the "
                     "warm sweep %s while a lot is held. Values and where they came from: "
                     "%s. Rollback: set held_watch_mode to off, then restart.",
                     watch.seconds, watch.max_requests_per_60s,
                     WATCH_NOISE_RESERVE, WATCH_REQUEST_WORST_S,
                     "yields" if watch.suspend_warm else "keeps sweeping", values)
            return
        mode = config.get("held_watch_mode")
        if mode == "off":
            why = "held_watch_mode is off"
        elif read_only:
            why = "this is a reporting process, which must not read a venue the service is limited on"
        elif not builder_present:
            why = ("held_watch_mode is publish but there is no Webull chain builder in this "
                   "process, so there is nothing to ask with")
        else:
            why = f"held_watch_mode {mode!r} is not a mode this build has"
        log.info("held watch: OFF (%s); the idle wait is the plain wait. Values and where they "
                 "came from: %s", why, values)
    except Exception:
        log.exception("could not report the held-position watch; trading is unaffected")


def _build_held_reader(config: dict, builder: WebullChainBuilder | None, quotes: Any,
                       exit_rules: ExitRules, *, read_only: bool) -> HeldReader | None:
    """The in-cycle held-contract reader the engine is handed as ``held_reads``, or ``None`` --
    which is the exit stage exactly as it was (HELD-WATCH-ACT, 17 Nov 2026).

    ``None`` for mode ``off`` (the paper default is ``act``; a prod profile or any real-money
    credential forces ``off`` upstream, in ``enforce_profile``, and this checks the profile again),
    for a reporting process beside a live service (it must not read a venue the service is
    rate-limited on), for a build with no Webull chain builder or no Webull reader (nothing to ask
    with), and for a reader or a builder without the pieces the read needs. The request is counted
    on the builder's own option-snapshot window (the one the scan and the watch count on, so the
    same ledger other processes read): taken here, at the one wiring site, so the chain fetch
    itself stays untouched. Never raises.
    """
    try:
        mode = config.get("held_read_mode")
        if (type(mode) is not str or mode not in ("act", "shadow")
                or config.get("profile") == "prod" or read_only
                or builder is None or quotes is None):
            return None
        limiter = getattr(builder, "_snapshot_limiter", None)
        if (limiter is None or not callable(getattr(limiter, "remaining", None))
                or not callable(getattr(limiter, "record", None))
                or not callable(getattr(quotes, "held_snapshot", None))
                or not callable(getattr(quotes, "held_hold_reason", None))):
            log.error("held read: the Webull reader or the chain builder lacks what the in-cycle "
                      "read needs; it is OFF this boot")
            return None
        return HeldReader(quotes, limiter,
                          max_age_s=float(exit_rules.trail_max_quote_age_s))
    except Exception:
        log.exception("could not build the held-contract reader; the exit stage prices off the "
                      "chain book alone")
        return None


def _build_entry_reader(config: dict, builder: WebullChainBuilder | None, quotes: Any,
                        exit_rules: ExitRules, *, read_only: bool) -> HeldReader | None:
    """The in-cycle reader a ``long_term`` ENTRY is priced off, handed to the engine as ``entry_reads``, or
    ``None`` (LONG-TERM-ENTRY-READ, wave 3, plan row 16).

    A SECOND :class:`HeldReader` over the same Webull reader and the SAME option-snapshot window the scan, the
    watch and the held read count on, so a request spent here is counted where every other request is. It is
    built apart from :func:`_build_held_reader` on purpose: it must not depend on ``held_read_mode`` (a host
    that rolled the exit read back to ``off`` still prices its entries), and the exit-side reader, its boot
    line and the Sell fast lane stay exactly as they were.

    ``None`` for mode ``off`` (a prod profile or any real-money credential forces ``off`` upstream, in
    ``enforce_profile``, and this checks the profile again, exactly), for a reporting process beside a live
    service, for a build with no Webull chain builder or no Webull reader, and for a reader or a builder
    without the pieces the read needs. Never raises.
    """
    try:
        mode = config.get("long_term_entry_read_mode")
        if (type(mode) is not str or mode not in ("shadow", "read", "read_resend")
                or config.get("profile") != "paper" or read_only
                or builder is None or quotes is None):
            return None
        limiter = getattr(builder, "_snapshot_limiter", None)
        if (limiter is None or not callable(getattr(limiter, "remaining", None))
                or not callable(getattr(limiter, "record", None))
                or not callable(getattr(quotes, "entry_snapshot", None))
                or not callable(getattr(quotes, "entry_hold_reason", None))):
            log.error("entry read: the Webull reader or the chain builder lacks what the in-cycle read "
                      "needs; it is OFF this boot")
            return None
        # The entry read's OWN path on the shared reader (review S2 of 22 Nov 2026): it yields to every open
        # breaker and its failures never touch the held path, so a failed entry read cannot hold the next
        # cycle's stop and target read. Attribute references, so the dead-symbol guard sees the two callers.
        return HeldReader(quotes, limiter, max_age_s=float(exit_rules.trail_max_quote_age_s),
                          hold_reason=quotes.entry_hold_reason, snapshot=quotes.entry_snapshot)
    except Exception:
        log.exception("could not build the entry reader; a long_term entry is priced off the chain row")
        return None


HELD_READ_KEYS: tuple[str, ...] = ("held_read_mode",)
"""The in-cycle read's key, in the shape the boot line shows it."""


def _report_held_read(config: dict, built_in: dict, rows: dict, env,
                      reader: HeldReader | None, *, builder_present: bool,
                      read_only: bool) -> str:
    """Say, at every boot, whether the in-cycle held read runs, what it may do, and where its
    mode came from (HELD-WATCH-ACT, 17 Nov 2026); and why it is NOT running when it is not,
    because a feature that is silently absent is the defect. The value and the SOURCE (default,
    settings row, environment, or the prod profile that pinned it) are shown the way
    ``_report_held_watch`` shows the watch's, and a source that asked for a mode the profile
    replaced is said so, never shown as obeyed. Returns the line (for a test); never raises.
    """
    try:
        sources = value_sources(HELD_READ_KEYS, built_in, rows, env=env)
        for key in HELD_READ_KEYS:
            asked = rows[key] if str(sources[key]).startswith("settings row") else built_in.get(key)
            if key in config and asked is not None and config[key] != asked:
                sources[key] = (f"{sources[key]}, asked {asked!r}, held to {config[key]!r} by the "
                                f"{config.get('profile', '?')} profile")
        values = "; ".join(f"{k}={config[k]!r} [{sources[k]}]" for k in HELD_READ_KEYS)
        bound = float(ExitRules().trail_max_quote_age_s)
        if reader is not None:
            mode = config.get("held_read_mode")
            what = ("it may SELL a held long_term lot's stop or target off that read"
                    if mode == "act" else "it is sent and logged and decides nothing")
            # HELD-READ-EVERY-5S, fix round 1 (S1): say the rule IN FORCE. `keep` is the reader's state (True with
            # held_read_keep_trying on, False off, None when the reader does not say: a test double), so the request
            # count and the pause words are true in both states and a reader that says nothing gets both rules.
            keep = reader.keeps_trying if hasattr(reader, "keeps_trying") else None
            line = (f"held read: ON, {mode}. When a held long_term lot has no chain quote fresher "
                    f"than {bound:.0f}s, ONE batched read of its contract is sent just before the "
                    f"exit stage (at most {held_read_request_words(keep)} a cycle, none on a healthy cycle, "
                    f"counted on the shared option-snapshot window the scan and the watch count on "
                    f"({SNAPSHOT_REQUESTS_PER_60S} a minute since R4) and never waited for, skipped "
                    f"when the window has no room, or when {held_read_pause_words(keep)}); {what}, off the printed bid "
                    f"of a two-sided quote the venue stamped (the stamp no more than {MAX_STAMP_AHEAD_S:.0f}s ahead of "
                    f"this machine's clock and no more than {bound:.0f}s old at the decision), "
                    f"through the same exit decision and the same order path as every other "
                    f"exit. No other strategy's lot is read, except a lot with a pending Sell request "
                    f"while manual_close_fast_lane is on (N16). Values and where they came from: "
                    f"{values}. Paper only. NOT a measured edge. Rollback: set held_read_mode to "
                    f"off, then restart.")
        else:
            mode = config.get("held_read_mode")
            if mode == "off":
                why = "held_read_mode is off"
            elif config.get("profile") == "prod":
                why = "this is a prod profile, which never reads a held lot off the in-cycle read"
            elif read_only:
                why = ("this is a reporting process, which must not read a venue the service is "
                       "limited on")
            elif not builder_present:
                why = (f"held_read_mode is {mode!r} but there is no Webull chain builder in this "
                       f"process, so there is nothing to ask with")
            else:
                why = f"held_read_mode {mode!r} could not be built in this process"
            line = (f"held read: OFF ({why}); the exit stage prices off the chain book alone. "
                    f"Values and where they came from: {values}")
        log.info("%s", line)
        return line
    except Exception:
        log.exception("could not report the held-contract read; trading is unaffected")
        return ""


def _report_cost_gate(config: dict, built_in: dict, rows: dict, env) -> dict:
    """Say, at every boot, what the cost gate will actually refuse and where each number came from.

    QUICK-PROFIT-2 (F4). The override is four values, and the ceiling they make is their
    ratio: the $12 tier over a multiple of 4 is $3.00, over a stale row's 10 it is $1.20, and
    nothing in the first build said which. A refused trade is silent -- one row of the
    refusals page -- so the effective friction ceiling in dollars is logged at INFO, with the
    value and the SOURCE (default, settings row, environment, or the profile that clamped it)
    of each of the four keys, and a ceiling under ``BOOT_ERROR_CEILING_DOLLARS`` is logged at
    ERROR, naming the keys and where they came from and the command that clears the row.
    STACK-1 (13 Oct 2026): the same report, extended and not duplicated, for the operator's three
    caps -- ``max_trades_per_day`` 15, ``opening_drive_max_fires_per_day`` 15 and
    ``max_position_fraction`` 0.40. A row seeded from the old default outranks the new one, so
    each is shown with its source, and a row or a line that still holds a different value is said
    at ERROR (it is the old default: seeded, certainly unintended) or WARNING (some other number),
    naming every such key and the one command that clears them by name.
    DECAY-HORIZON (13 Oct 2026): the same report states the ENTRY decay ceiling in percent of
    premium a day and the source of ``entry_decay_horizon_hours``, from the one reading the
    Switches page serves (``cost_gate_reading``'s ``entry_decay``). That reading names a prod
    profile's pin itself, so a row that asked for one hour on a real-money host is never read
    as obeyed.
    Never raises: this runs in ``build``, and a reporting fault must not stop the bot.
    """
    try:
        sources = value_sources((*COST_GATE_KEYS, *CAP_KEYS, *ENTRY_DECAY_KEYS, *RICH_BAND_KEYS,
                                 *FRIDAY_KEYS), built_in, rows, env=env)
        for key in (*COST_GATE_KEYS, *CAP_KEYS, *FRIDAY_KEYS):
            # The value the source asked for, against the one the bot will run with: the prod
            # profile's floor and pin are applied after both, and a source that says
            # "settings row" for a number the profile replaced would be the lie this exists
            # to end.
            asked = (rows[key] if str(sources[key]).startswith("settings row")
                     else built_in.get(key))
            if key in config and asked is not None and config[key] != asked:
                sources[key] = (f"{sources[key]}, asked {asked!r}, clamped to "
                                f"{config[key]!r} by the {config.get('profile', '?')} profile")
        reading = cost_gate_reading(config, sources, remedy=remedy_for)
        log.info("cost gate: %s. Values and where they came from: %s; "
                 "quick_profit_fraction=%r [%s]", reading["text"],
                 "; ".join(f"{k}={reading['values'][k]!r} [{sources[k]}]"
                           for k in COST_GATE_KEYS),
                 config.get("quick_profit_fraction"), sources["quick_profit_fraction"])
        if reading["problem"]:
            log.error("%s", reading["problem"])
        # L-C7 (20 Nov 2026): the line that binds a long_term entry is a share of the premium, not
        # the fixed dollar ceiling above. Display only; the arithmetic is R6's own. Its own prefix, not
        # "cost gate:": `tests/test_quick_profit_fix_ceiling.py` pins ONE line with that prefix at boot.
        log.info("%s", reading["long_term_spread_line"]["text"])
        # FRIDAY-MODE (19 Oct 2026): the six keys the operator moved, each with its source, and
        # -- at ERROR when a row still holds the old default, at WARNING for any other
        # disagreement -- the ONE command that clears them by name. A row seeded from the old
        # default outranks the new one and nothing else says so (the 13 Oct caps were silent for
        # the same reason).
        friday = reading["friday"]
        log.info("%s. Values and where they came from: %s", friday["text"],
                 "; ".join(f"{k}={friday['values'][k]!r} [{sources[k]}]" for k in FRIDAY_KEYS))
        if friday["problem"]:
            (log.error if friday["severity"] == "error" else log.warning)(
                "%s", friday["problem"])
        if friday["coverage_problem"]:
            log.warning("%s", friday["coverage_problem"])
        caps = reading["caps"]
        log.info("operator caps: %s", "; ".join(
            f"{k}={caps['values'][k]!r} [{sources[k]}]" for k in CAP_KEYS))
        if caps["problem"]:
            (log.error if caps["severity"] == "error" else log.warning)("%s", caps["problem"])
        decay = reading["entry_decay"]
        log.info("entry decay ceiling: %s. Values and where they came from: %s", decay["text"],
                 "; ".join(f"{k}={decay['values'][k]!r} [{decay['sources'][k]}]"
                           for k in ENTRY_DECAY_KEYS))
        if decay["problem"]:
            log.error("%s", decay["problem"])
        # DRIVE-NEXT-BEST (13 Oct 2026): how rich an expiry the opening drive may buy, its source,
        # and -- above the shared +5 line -- plainly what buying through it pays. The reading
        # names a prod profile's pin itself, so a row that asked for more is never read as obeyed.
        band = reading["rich_band"]
        (log.warning if band["widened"] else log.info)(
            "opening drive rich-expiry band: %s. Values and where they came from: %s", band["text"],
            "; ".join(f"{k}={band['values'][k]!r} [{band['sources'][k]}]" for k in RICH_BAND_KEYS))
        if band["problem"]:
            log.error("%s", band["problem"])
        return reading
    except Exception:
        log.exception("could not report the effective cost gate; trading is unaffected")
        return {}


EXIT_DIAL_KEYS: tuple[str, ...] = ("stop_fraction", "loser_cut_enabled", "loser_cut_minutes",
                                   "loser_cut_reach_dollars", "giveback_enabled",
                                   "giveback_gate_dollars", "giveback_fraction",
                                   "exit_trend_mode")
"""The stop dial, the loser cut's three keys, the give-back's two and the chart-reading exit's
mode, in the boot line's order."""


def _report_exit_dials(config: dict, built_in: dict, rows: dict, env,
                       bar_stage_mode: str = "off") -> None:
    """Say, at every boot, what the stop and the early cut are and where each came from.

    PROFIT-TURN (13 Oct 2026) extends the same line to the give-back rung and the
    chart-reading exit (``exit_trend_mode``), with each value's SOURCE, and says -- at ERROR --
    when the chart-reading exit is "act" and the Webull bar book it reads is not ``on``: a rung
    switched on that cannot fire. ``bar_stage_mode`` is the bar stage's mode.

    STACK-1 / DYN-LITE. The dials ship at the ladder's own values, so the line is INFO and says
    so. A WARNING when the stop has been tightened and the cut is OFF: the replay
    (``docs/audit/research/wk-dynamic-exit-replay-2026-10-13.md`` section 4.8) found no robust
    tighter stop without the early cut -- -$171 / -$104 against no stop on two sets of real lots,
    the whipsawed ones -- and the only code that pairs them is this sentence, so it is said where
    the operator will read it. Never raises: this runs in ``build``.
    """
    try:
        sources = value_sources(EXIT_DIAL_KEYS, built_in, rows, env=env)
        stop = float(config["stop_fraction"])
        cut_on = bool(config["loser_cut_enabled"])
        log.info("exit dials: stop_fraction=%r [%s]; loser cut %s (loser_cut_enabled=%r [%s]; "
                 "after %r trading minutes [%s], a bid that never printed paid + $%r "
                 "[%s])", stop, sources["stop_fraction"], "ON" if cut_on else "OFF", cut_on,
                 sources["loser_cut_enabled"], config["loser_cut_minutes"],
                 sources["loser_cut_minutes"], config["loser_cut_reach_dollars"],
                 sources["loser_cut_reach_dollars"])
        gb_on = bool(config["giveback_enabled"])
        # The cut ships OFF (13 Oct 2026, the lead's decision after the replay of the LIVE code:
        # the 10-minute cut was the costly part of the new ladder). Said plainly where the
        # operator reads it, with what the replay showed and the one row that turns it on.
        cut_note = ("" if cut_on else
                    "; shipped OFF on 13 Oct 2026: on the 11 / 14 recorded real lots the "
                    "10-minute cut cost -$22 / -$18 against the old ladder (three lots under "
                    "their price at minute 11 went on to +$12 to +$15 and were sold at a loss), "
                    "below the 30-window floor so not a finding either way; "
                    "loser_cut_enabled true (or TBOT_LOSER_CUT_ENABLED=true) turns it on, then "
                    "a restart")
        log.info("exit ladder (PROFIT-TURN): give-back %s (giveback_enabled=%r [%s]; once a "
                 "fresh printed bid has been +$%r a contract above the price paid [%s], a "
                 "fresh printed bid %.0f%% of that peak gain (at least two ticks) below the "
                 "highest one since the fill is a sale [%s]); stop %.0f%% "
                 "[%s]; loser cut %s [%s]%s. Paper only: a prod profile runs the old ladder",
                 "ON" if gb_on else "OFF", gb_on, sources["giveback_enabled"],
                 config["giveback_gate_dollars"], sources["giveback_gate_dollars"],
                 float(config["giveback_fraction"]) * 100.0, sources["giveback_fraction"],
                 stop * 100.0, sources["stop_fraction"], "ON" if cut_on else "OFF",
                 sources["loser_cut_enabled"], cut_note)
        trend_mode = str(config["exit_trend_mode"])
        bars_on = bar_stage_mode == "on"
        log.info("exit ladder (PROFIT-TURN): chart-reading exit %s (exit_trend_mode=%r [%s]; "
                 "a lot IN PROFIT is sold when the closed 1-minute bars break their own "
                 "10-bar channel against it, never a loss, bars closed and 60 s old). Bars: "
                 "the Webull bar book, mode %s%s. Paper only: a prod profile runs it off",
                 {"act": "ON", "shadow": "SHADOW (shown, never acted on)",
                  "off": "OFF"}.get(trend_mode, trend_mode),
                 trend_mode, sources["exit_trend_mode"], bar_stage_mode,
                 "" if bars_on or trend_mode == "off" else
                 " -- NOT ON: the rung has no chart to read and will fire nothing; "
                 "set TBOT_WEBULL_BARS=on or switch exit_trend_mode off")
        if trend_mode == "act" and not bars_on:
            log.error("exit_trend_mode is 'act' but the Webull bar book is %r, not 'on': the "
                      "chart-reading exit will fire NOTHING. A rung that is switched on and "
                      "cannot fire is a false promise; turn the bars on or the mode off",
                      bar_stage_mode)
        # A row seeded from the OLD default (STACK-1's first boot wrote stop_fraction 0.5)
        # outranks the new one, so the merge alone changes nothing: said here, with the one
        # command that clears exactly that row by name. Only while the give-back master is ON --
        # with it OFF the rows are the documented rollback. `loser_cut_enabled` is not in the
        # list: its seeded false IS the default again (the cut ships OFF), and a row of true
        # was chosen by somebody, not seeded.
        # Only a row that holds the OLD default itself: a row of 0.20 was chosen by somebody.
        old_defaults = {"stop_fraction": 0.50}
        stale = [k for k, old in old_defaults.items()
                 if str(sources[k]).startswith("settings row (the built-in default is")
                 and config.get(k) == old and config.get("profile") != "prod"]
        if stale and gb_on:
            log.warning("a settings row holds a value other than the built-in default for %s, "
                        "and the row wins: if it was seeded from the old default rather than "
                        "chosen, the PROFIT-TURN ladder is NOT what this process runs. Clear "
                        "it by name: %s", ", ".join(stale), remedy_for(*stale))
        if stop < 0.50 and not cut_on:
            log.warning(
                "the stop is %.0f%%, tighter than the ladder's own 50%%, and the loser cut is "
                "OFF. The research replay priced a tighter stop WITHOUT the early cut at "
                "-$171 / -$104 against no stop on two sets of real lots (the whipsawed ones: "
                "docs/audit/research/wk-dynamic-exit-replay-2026-10-13.md section 4.8), and "
                "with the cut it was never worse; the replay of the LIVE code "
                "(docs/profit-turn.md) found the 10-minute cut the costly part (-$22 / -$18) and "
                "the stop alone level (+$4 / -$5), all below the 30-window floor. The cut ships "
                "OFF and the stop at this value: a decision, not a finding. TBOT_LOSER_CUT_"
                "ENABLED=true turns the cut on; stop_fraction 0.5 puts the stop back",
                stop * 100.0)
    except Exception:
        log.exception("could not report the exit dials; trading is unaffected")


EXIT_FILL_KEYS: tuple[str, ...] = ("exit_first_concession_ticks", "exit_retry_max_in_cycle")
"""The two keys that say how an exit is offered, in the boot line's order (EXIT-FILL)."""


def _make_exit_requote(builder: WebullChainBuilder | None, *, read_only: bool):
    """The engine's reader of ONE held contract's freshest quote, or ``None`` (EXIT-FILL).

    A closure over the Webull chain builder's :meth:`~tbot.data.webull_chain.WebullChainBuilder.
    refresh`: one batched option request for the one symbol, no stock print, counted on the same
    shared rate ledger the scan and the watch use, skipped (never waited for) when that window or
    any breaker says no. ``None`` for a build with no builder, a reporting process, and a
    configuration with the retry off, so the engine then has no reader and prices a retry off the
    cycle's own book. The closure never raises into the engine. It returns the bid, ask, sizes
    and the VENUE's stamp (:func:`usable_quote_stamp`, which refuses a stamp from the future); a
    row the venue answered one-sidedly or without a stamp is the engine's to refuse
    (:meth:`Engine._requoted`).
    """
    if builder is None or read_only:
        return None

    def requote(occ: str) -> ExitRequote | None:
        wall = dt.datetime.now(dt.UTC)
        refresh = builder.refresh([occ], wall, purpose="held", with_stock=False)
        answer = refresh.answers.get(occ)
        if answer is None:
            return None
        q = answer.quote
        return ExitRequote(
            bid=q.bid, ask=q.ask, bid_size=q.bid_size, ask_size=q.ask_size,
            quoted_at=usable_quote_stamp(answer, refresh.received_at or wall))

    return requote


def _report_exit_fill(config: dict, built_in: dict, rows: dict, env) -> str:
    """Say, at every boot, how an exit is offered and where each number came from (EXIT-FILL).

    A refused or conceded order is silent -- one row of the exits page -- and the two counts
    change the price every exit is offered at and whether one is sent twice in a cycle, so the
    value and the SOURCE (default, settings row, environment, or the prod profile that pinned it)
    of each is logged at INFO. A source that asked for a value the prod profile replaced is said
    so, never shown as obeyed. Never raises: this runs in ``build``.
    """
    try:
        sources = value_sources(EXIT_FILL_KEYS, built_in, rows, env=env)
        for key in EXIT_FILL_KEYS:
            asked = built_in.get(key)
            if str(sources[key]).startswith("settings row"):
                asked = rows[key]
            elif sources[key] == "environment":
                raw = (env or {}).get(f"TBOT_{key.upper()}")
                try:
                    asked = int(str(raw).strip())
                except (TypeError, ValueError):
                    asked = raw
            if key in config and asked is not None and config[key] != asked:
                sources[key] = (f"{sources[key]}, asked {asked!r}, pinned to {config[key]!r} "
                                f"by the {config.get('profile', '?')} profile")
        ticks = int(config["exit_first_concession_ticks"])
        retries = int(config["exit_retry_max_in_cycle"])
        if ticks > 0:
            offer = (f"the first offer of an exit is placed {ticks} tick(s) under the printed bid "
                     f"({2 * ticks} on a stop, trail, session end, expiry or unpriceable lot), "
                     f"never under 85% of it and never above it")
        else:
            offer = "the first offer of an exit is placed AT the printed bid"
        if retries > 0:
            again = (f"a declined exit is offered again up to {retries} more time(s) inside the "
                     f"same cycle, {ticks} tick(s) further down each, only once the previous "
                     f"order is confirmed terminal and the venue says nothing rests on the "
                     f"contract")
        else:
            again = "a declined exit waits for the next cycle"
        line = (f"exit fill ({config.get('profile', '?')}): {offer}; {again}. Values and where "
                f"they came from: " + "; ".join(f"{k}={config[k]!r} [{sources[k]}]"
                                                for k in EXIT_FILL_KEYS)
                + ". Paper only: a prod profile offers every exit once, at the printed bid. "
                  "Rollback: set both to 0, then restart")
        log.info("%s", line)
        return line
    except Exception:
        log.exception("could not report the exit-fill dials; trading is unaffected")
        return ""


CHART_GATE_BOOT_KEYS: tuple[str, ...] = (
    "chart_gate_enabled", "chart_gate_mode", "chart_gate_rsi_ceiling", "chart_gate_rsi_floor",
    "chart_gate_ema_period", "drive_refire_min_gap_min", "drive_refire_gap_chart_agrees_min",
    "drive_refire_min_move_change", "drive_refire_min_move_change_when_chart_agrees",
    "drive_refire_directional")
"""The keys the chart gate and the drive's re-fire rule are made of, in the order the boot line
shows them."""


def _report_chart_gate(config: dict, built_in: dict, rows: dict, env) -> str:
    """Say, at every boot, what the drive's chart gate and re-fire rule are and where each number
    came from (CHART-GATE, 13 Oct 2026).

    A refusal is silent -- one row of the refusals page -- and the gate changes which entries the
    drive may take, so the value and the SOURCE (default, settings row, environment, or the
    profile that pinned it) of every number it is made of is logged at INFO: the gate's switch,
    its three thresholds, the standing re-entry gap and move change and the two numbers that
    apply only when the chart agrees, and whether the move condition is one-sided. A source that
    asked for a value the prod profile replaced is said so, never shown as obeyed. Never raises:
    this runs in ``build``.
    """
    try:
        sources = value_sources(CHART_GATE_BOOT_KEYS, built_in, rows, env=env)
        for key in CHART_GATE_BOOT_KEYS:
            asked = built_in.get(key)
            if str(sources[key]).startswith("settings row"):
                asked = rows[key]
            elif sources[key] == "environment":
                # The line's own value, parsed as its key's type: `built_in` is the
                # configuration AFTER the profile's pin, so a line that asked for the paper
                # value on a prod host would otherwise show as obeyed.
                raw = (env or {}).get(f"TBOT_{key.upper()}")
                shipped = DEFAULTS.get(key)
                try:
                    if isinstance(shipped, bool):
                        asked = str(raw).strip().lower() in ("1", "true", "yes", "on")
                    elif isinstance(shipped, (int, float)):
                        asked = float(raw)
                    elif isinstance(shipped, str):
                        asked = str(raw).strip().lower()
                    else:
                        asked = raw
                except (TypeError, ValueError):
                    asked = raw
            if key in config and asked is not None and config[key] != asked:
                sources[key] = (f"{sources[key]}, asked {asked!r}, pinned to {config[key]!r} "
                                f"by the {config.get('profile', '?')} profile")
        mode = chart_gate_mode(config)
        # The gap that APPLIES when the chart agrees is the smaller of the two (`read_drive`):
        # at one minute on paper the chart-agrees number is moot, and printing its 10 would say
        # the drive waits longer than it does.
        agree_gap = config.get("drive_refire_gap_chart_agrees_min")
        base_gap = config.get("drive_refire_min_gap_min")
        if isinstance(agree_gap, (int, float)) and isinstance(base_gap, (int, float)):
            agree_gap = min(agree_gap, base_gap)
        agree_change = config.get("drive_refire_min_move_change_when_chart_agrees")
        change = config.get("drive_refire_min_move_change")
        shape = ("one-sided: a re-entry on the same side needs the move to EXTEND, a fade is "
                 "refused" if config.get("drive_refire_directional") is True
                 else "symmetric (any change of the move counts as a new signal)")
        terms = (f"MACD(12,26,9) histogram with the move and not shrinking, last close on its "
                 f"side of the {config.get('chart_gate_ema_period')}-bar EMA, RSI(14) under "
                 f"{config.get('chart_gate_rsi_ceiling')} going up / over "
                 f"{config.get('chart_gate_rsi_floor')} going down")
        speed = (f"When it agrees a re-entry waits {agree_gap}m and a "
                 f"{(agree_change or 0.0):.2%} change (otherwise "
                 f"{config.get('drive_refire_min_gap_min')}m and {(change or 0.0):.2%})")
        if mode == "veto":
            text = (f"the drive reads the five-minute chart (closed bars) before it buys and "
                    f"REFUSES when it disagrees: {terms}; an unreadable chart refuses too. "
                    f"{speed}")
        elif mode == "record":
            text = (f"the drive reads the five-minute chart (closed bars) on every drive read "
                    f"and RECORDS the verdict, and refuses NOTHING (an unreadable chart "
                    f"included): {terms}. {speed}. One row to the veto: chart_gate_mode veto")
        else:
            text = (f"the drive does NOT read the chart; a re-entry waits "
                    f"{config.get('drive_refire_min_gap_min')}m and a {(change or 0.0):.2%} change")
        line = (f"chart gate {mode.upper()}: {text}; the re-fire's move condition is "
                f"{shape}. Values and where they came from: "
                + "; ".join(f"{k}={config.get(k)!r} [{sources[k]}]"
                            for k in CHART_GATE_BOOT_KEYS))
        log.info("%s", line)
        return line
    except Exception:
        log.exception("could not report the chart gate; trading is unaffected")
        return ""


DRIVE_TRIGGER_BOOT_KEYS: tuple[str, ...] = (
    "opening_drive_move_threshold", "drive_refire_min_gap_min", "drive_refire_min_move_change",
    "drive_refire_min_move_change_when_chart_agrees", "drive_refire_gap_chart_agrees_min",
    "signal_desk_refire_min_gap_min")
"""The keys the drive's trigger and re-entry gap are made of, in the order the boot line shows
them (DRIVE-TRIGGER, 13 Oct 2026)."""

DRIVE_TRIGGER_OLD_VALUES: dict[str, float] = dict(DRIVE_TRIGGER_ROLLBACK)
"""The two values these keys held before DRIVE-TRIGGER: the value an earlier seeding wrote into
every settings table, and the documented rollback. Read from :data:`tbot.config.
DRIVE_TRIGGER_ROLLBACK`, which holds them as literals; a second copy here would be the defect
this change exists to end."""


def _report_drive_trigger(config: dict, built_in: dict, rows: dict, env) -> str:
    """Say, at every boot, what the opening drive's trigger and re-entry gap are, where each came
    from, and when a settings row is holding the old value (DRIVE-TRIGGER, 13 Oct 2026).

    The line names the trigger in percent with its SOURCE (default, settings row, environment, or
    the prod profile that floored it), the re-entry gap and move change with theirs, and what the
    change is and is not: the operator asked for an earlier trigger on 13 Oct, the measured fact
    is that on 13 Oct the trigger was crossed by the first five-minute bar and the first order
    came at 12:59 because the contract funnel found no contract, an earlier trigger moves a fire
    by minutes and may add noise entries, and no edge is claimed. With the gap under thirty
    minutes it also says what the removed gap lets happen and what bounds it.

    A row that outranks the new default is said at WARNING with the one command that clears it
    BY NAME. A row at the old value cannot be told from an earlier seeding by its value (these
    two keys are old, so every table seeded before this change holds one), so the line says both
    readings and never calls it a deliberate rollback that needs nothing. Never raises: this
    runs in ``build``.
    """
    try:
        sources = value_sources(DRIVE_TRIGGER_BOOT_KEYS, built_in, rows, env=env)
        for key in DRIVE_TRIGGER_BOOT_KEYS:
            asked = built_in.get(key)
            if str(sources[key]).startswith("settings row"):
                asked = rows[key]
            elif sources[key] == "environment":
                raw = (env or {}).get(f"TBOT_{key.upper()}")
                try:
                    asked = float(raw)
                except (TypeError, ValueError):
                    asked = raw
            if key in config and isinstance(asked, (int, float)) and config[key] != asked:
                sources[key] = (f"{sources[key]}, asked {asked!r}, running {config[key]!r}: "
                                f"held by the {config.get('profile', '?')} profile's floor or "
                                f"by the key's range")
        trigger = float(config["opening_drive_move_threshold"])
        gap = float(config["drive_refire_min_gap_min"])
        change = float(config["drive_refire_min_move_change"])
        agree_change = float(config["drive_refire_min_move_change_when_chart_agrees"])
        agree_gap = min(float(config["drive_refire_gap_chart_agrees_min"]), gap)
        chart_on = config.get("chart_gate_enabled") is True
        if gap < DRIVE_TRIGGER_OLD_VALUES["drive_refire_min_gap_min"]:
            gap_text = (
                f"the re-entry gap is {gap:g} minute(s), the floor and never zero (zero would "
                f"delete the time half of the guard against one reading bought twice). What "
                f"that lets happen: a second, third or later lot can be bought on each new "
                f"{(min(change, agree_change) if chart_on else change):.2%} change in the move, "
                f"in the SAME direction as the first, in a steady rally (pyramiding into "
                f"strength: the same buys-after-it-moved shape as two lots in one rally). The "
                f"clock is no longer the limit; these are: "
                f"{config.get('max_concurrent_positions')} position slots (R15), a "
                f"{float(config.get('max_position_fraction', 0)):.0%} share per position (R2), "
                f"the total exposure cap, R7's daily friction budget and "
                f"{config.get('max_trades_per_day')} trades a day (R16)")
        else:
            gap_text = (f"the re-entry gap is the standing {gap:g} minutes, so a previous lot "
                        f"has had its hold before another is bought on the same move")
        when_agrees = (f" ({agree_change:.2%} when the chart agrees, after {agree_gap:g} "
                       f"minute(s))" if chart_on else "")
        line = (
            f"drive trigger: the opening drive fires on a move of {trigger:.2%} from the open "
            f"[{sources['opening_drive_move_threshold']}]; {gap_text} "
            f"[{sources['drive_refire_min_gap_min']}]. The operator asked for an earlier "
            f"trigger on 13 Oct; the measured fact is that on 13 Oct the trigger was crossed by "
            f"the first 5-minute bar and the first order came at 12:59 because the contract "
            f"funnel found no contract; an earlier trigger moves a fire by minutes and may add "
            f"noise entries; no edge is claimed. Paper only: a prod profile keeps "
            f"{DRIVE_TRIGGER_OLD_VALUES['opening_drive_move_threshold']:.2%} and "
            f"{DRIVE_TRIGGER_OLD_VALUES['drive_refire_min_gap_min']:g} minutes, whatever a row "
            f"or a line says. A re-entry needs the move to have changed by {change:.2%}"
            f"{when_agrees}. Values and where they came from: "
            + "; ".join(f"{k}={config.get(k)!r} [{sources[k]}]"
                        for k in DRIVE_TRIGGER_BOOT_KEYS))
        log.info("%s", line)
        # A settings row outranks a default. These two keys are OLD: a row at the old value is
        # also what an earlier boot seeded, and the value cannot say which it is.
        if config.get("profile") != "prod":
            for key, old in DRIVE_TRIGGER_OLD_VALUES.items():
                if not str(sources[key]).startswith("settings row"):
                    continue
                row = rows.get(key)
                if row == old:
                    log.warning(
                        "settings row %s holds %r, the value before 13 Oct 2026, and the row "
                        "outranks the new built-in default %r. If the operator set it to go back, "
                        "this is the documented rollback and nothing needs doing; if it was "
                        "seeded by an earlier boot, this process is NOT running the new value. "
                        "A value cannot say which, so the boot says it every start. Clear it by "
                        "name: %s", key, row, DEFAULTS.get(key), remedy_for(key))
                elif row != DEFAULTS.get(key):
                    log.warning(
                        "settings row %s holds %r and outranks the built-in default %r. Clear "
                        "it by name: %s", key, row, DEFAULTS.get(key), remedy_for(key))
        return line
    except Exception:
        log.exception("could not report the drive trigger; trading is unaffected")
        return ""


def build(env: dict[str, str] | None = None, *, broker: Broker | None = None,
          quotes_source: object | None = None,
          read_only: bool = False) -> Application:
    """Assemble the application from configuration.

    ``quotes_source`` is the supplementary quote reader -- anything with an
    ``overlays(symbols) -> dict[str, Overlay]`` method. ``None``, the default,
    builds one from the host environment, which itself returns ``None`` unless
    ``TBOT_WEBULL_QUOTES`` is set. It is a parameter for the same reason
    ``broker`` is: a wiring test must be able to prove the cycle really calls
    it, and a test that has to arm a venue to find out is a test nobody runs.

    ``read_only`` is for the reporting paths, which run beside a live service
    without its lock: the trial registry is not rewritten and ``close`` writes
    none of the service's files. See ``Application.read_only``.
    """
    # `.env` FIRST, then the configuration, and both readers of the
    # environment read the same one. `load_config(None)` used to read
    # `os.environ` before `load_dotenv()` merged `.env` into it, while
    # `apply_overlay(env=None)` read it after -- so a TBOT_* key set only in
    # `.env`, which is how `.env.example` documents them, never reached the
    # configuration, yet counted as "pinned by the environment", so the
    # settings row for the same key was dropped too and the built-in default
    # sized every position. Measured by the audit: .env
    # TBOT_MAX_POSITION_FRACTION=0.10 ran at 0.25. `load_dotenv` never
    # overwrites a variable already set, so an explicit export still wins, and
    # a caller that passes `env` is unaffected: both readers then read `env`.
    load_dotenv()
    config = load_config(env)
    # CONSOLE-RELIABILITY (13 Nov 2026): off by default (`log_rotation_dir` defaults to
    # "", same sentinel `sqlite_path`/`parquet_dir` already use) -- every existing test
    # that calls `build()` with no opinion on this key keeps writing no file at all,
    # exactly as before. The operator turns this on explicitly for the real deployment.
    log_rotation_dir = config.get("log_rotation_dir") or None
    configure_logging(
        log_path=Path(log_rotation_dir) / "tbot.err.log" if log_rotation_dir else None)

    # The merged environment, exactly what every reader below that is not
    # arming a venue (which reads the pre-dotenv host environment instead --
    # `_WEBULL_ARMED_AT_START`, `webull_armed`) sees: `env` when the caller
    # passed one, `os.environ` -- now carrying whatever `.env` merged in --
    # otherwise.
    _merged_env = env if env is not None else os.environ

    # FM13/CAP-3: disabled unless `TBOT_NOTIFY_WEBHOOK_URL` is in the SAME
    # merged environment every other `TBOT_*` reader below sees. Built before
    # `_desk_broker` because a boot halt is exactly the failure this exists
    # to report, and `_desk_broker` runs inside the `Engine(...)` call below.
    notifier = build_notifier(_merged_env)

    # The retired simulator switch (G-V1, CV3/CV4): seen and ignored, once, and
    # said so. Trades execute only at Webull paper, so this variable can no
    # longer put a simulator on the desk -- and a switch that quietly stopped
    # working would be believed to still work.
    if (_IGNORED_SIMULATOR_SWITCH_SET_AT_START
            or simulator_switch_is_set(_merged_env)):
        log.warning(
            "%s is set, and it is IGNORED: it no longer does anything. Trades "
            "execute only at Webull paper; a desk that cannot reach Webull "
            "halts, and no simulator is put on it. Unset it.",
            ALLOW_SIMULATOR_ON_VENUE_BOOK_ENV)

    # Design §11.1: the paper venue reads ONLY the `_PAPER` credential names.
    # A `.env` that still carries a legacy plain name (`WEBULL_APP_KEY` etc.)
    # is not wrong to have kept -- it may be there for a script or a prior
    # setup -- but it is now silently ignored for trading, and a switch that
    # used to matter and now does nothing is exactly the kind of change that
    # must be said out loud once, at boot, rather than discovered later from
    # an adapter that never arms.
    _legacy_present = legacy_trading_env_names_present(_merged_env)
    if _legacy_present:
        log.warning(
            "legacy Webull trading credential name(s) %s are set but IGNORED: "
            "the paper venue reads only %s, %s and %s. This is not an error "
            "-- it is what design §11.1 asks for -- but a name that used to "
            "arm a venue and now does nothing deserves saying out loud.",
            ", ".join(_legacy_present), PAPER_APP_KEY_ENV, PAPER_APP_SECRET_ENV,
            PAPER_ACCOUNT_ID_ENV)

    conn = connect(config["sqlite_path"])
    migrate(conn)

    # Postgres mirror. Absent credentials this disables itself quietly, which is
    # a supported configuration rather than an error.
    #
    # The DSN comes from the SAME merged environment every other reader here
    # sees. `PostgresMirror(dsn=None)` falls back to `os.environ`, so a scratch
    # build handed a blank `env` reached the production database that
    # `load_dotenv()` had just filled in, and ran the settings seed there
    # (AC-1, C2-F3). An empty string is "no database", and the mirror stays off.
    mirror = PostgresMirror(
        dsn=str(_merged_env.get("SUPABASE_DB_URL", "") or "").strip(),
        queue_path=Path(config["data_dir"]) / "mirror_queue.db")
    settings = ConfigTable(
        mirror=mirror, cache_path=Path(config["data_dir"]) / "config_cache.json")
    if mirror.enabled and mirror.connect():
        mirror.apply_schema(to_postgres_schema(
            (Path(__file__).parent / "storage" / "schema.sql").read_text()))
        log.info("Postgres mirror connected; %d rows queued locally",
                 mirror.pending())
        settings.seed(config, now=utcnow_iso())   # also purges dead rows

    # Editable settings, overlaid on the built-in defaults. Every row is checked
    # for type and against a hard bound before it is believed: a settings table
    # feeds the risk engine rather than bypassing it, and a bad value there does
    # not look like an order -- it looks like a policy, and is obeyed silently.
    #
    # `apply_overlay` rather than `{**config, **overlay}`, and the difference is
    # a measured one: `seed` writes rows ON CONFLICT DO NOTHING so an operator's
    # edit survives a redeploy, which also means a row seeded from an *old*
    # default is never revisited. On the operator's own service 2026-09-14 the
    # model timeout was 25 in the table against a default of 10 lowered six days
    # earlier, and nothing anywhere said so. A row still wins -- that is what an
    # editable table is for -- but it can no longer win in silence, and a
    # TBOT_* variable set on this host is no longer overruled by a shared table
    # that cannot know about this host.
    _built_in = dict(config)
    _settings_rows = settings.load(config)
    config = apply_overlay(config, _settings_rows, env=env)
    # D3 clamp (design §3.1, §9-D3; operator-approved 2026-09-27): applied
    # HERE, after the settings overlay, so a shared row can no longer loosen
    # entry freshness past what a real-time-only source justifies -- the same
    # `min`-after-overlay shape as `config.PROD_CEILINGS`, and the reason it
    # cannot live in the code default: this host's `max_chain_staleness_s`
    # comes from a seeded settings ROW (design F21), and a row beats a
    # default every time. Only lowers; see `WEBULL_ENTRY_MAX_AGE_S`'s own
    # docstring for why 300.0.
    _staleness_before_clamp = config["max_chain_staleness_s"]
    config["max_chain_staleness_s"] = min(
        _staleness_before_clamp, WEBULL_ENTRY_MAX_AGE_S)
    if config["max_chain_staleness_s"] < _staleness_before_clamp:
        log.warning(
            "max_chain_staleness_s clamped from %ss to %ss (design D3): "
            "Webull is real-time, and an entry may not be licensed against a "
            "chain older than the capability ladder's own DEAD horizon for "
            "it (5 * webull_chain's expected gap)",
            _staleness_before_clamp, config["max_chain_staleness_s"])
    # EA-2-FOLLOW-1 (ship-on): the exit-arms shadow is switched by
    # `exit_arms_shadow_enabled`, a key with no stale settings row. The older
    # `exit_arms_enabled` (which the dashboard's reader and switches panel still
    # read) is made to say what is actually running, so a stale `false` row for
    # it cannot make the page report "switched off" of a shadow that is on.
    config["exit_arms_enabled"] = bool(config["exit_arms_shadow_enabled"])
    # LEARNING-ARCHIVE (22 Nov 2026): put back a state file that is missing, BEFORE any loader below reads one (the first loaders
    # are the drive log, the trial registry, the lab journal and the halt latches, far below). Made HERE, after the settings
    # overlay, so `learning_archive_enabled` (a settings row is its rollback) and `dry_run` are read from the final configuration
    # the application holds. The instance lock is already held (`main()` takes it before `build()`), so no predecessor can still
    # be writing. A reporting process builds none. The report is given to the loop after `learning.load()`.
    state_archive = _make_state_archive(config, read_only=read_only)
    archive_restore = _restore_state_archive(state_archive, conn)
    # F4: the effective cost-gate ceiling and the source of each of its four values, at every
    # boot, and an ERROR when a stale row or variable has made the ceiling refuse most entries.
    _report_cost_gate(config, _built_in, _settings_rows, _merged_env)
    # The store's snapshot bucket, re-declared from the cadence the loop will
    # actually run. `ConfigTable.load` declares it from the rows it accepted,
    # and `apply_overlay` then drops any row the environment pins -- so with
    # TBOT_CYCLE_SECONDS=30 over a row of 60 the loop ran every 30s while
    # `record_snapshot` bucketed on 60 and discarded half the cycles. Guarded:
    # `declare_cycle_seconds` refuses a non-positive value by raising, and this
    # is `build`, which no `try` surrounds -- a raise here is a process launchd
    # relaunches every thirty seconds.
    try:
        declare_cycle_seconds(config["cycle_seconds"])
    except (KeyError, TypeError, ValueError) as exc:
        log.warning("cadence not usable for keying snapshots: %s", exc)

    registry = SourceRegistry()
    _register_sources(registry, env)
    _report_webull_chain_measured_gap(conn)
    fetcher = Fetcher(registry=registry)
    for spec in NEWS_SOURCES:
        fetcher.set_rate_limit(urlsplit(spec.url).netloc, spec.min_interval_s)

    # Design §0 (2026-09-27 operator decision, overriding CLAUDE.md §6's "no
    # single point of failure" for OPTION PRICES only, before Monday's open):
    # Cboe's delayed chain, the Nasdaq chain and the Yahoo chain are removed
    # entirely, not merely deprioritised. Webull is the only option-chain
    # source now -- see `_webull_chain` and `WEBULL_CHAIN_EXPECTED_GAP_S`
    # below for its degraded mode. A switch that used to arm a peer source and
    # now reaches nothing is worth saying at boot, once, rather than
    # discovering it from an adapter that silently never fires (the same
    # reasoning as the legacy trading-credential warning above).
    for _removed_switch, _removed_what in (
        (TBOT_STANDBY_CBOE, "Cboe's delayed option chain"),
        ("TBOT_ALLOW_NASDAQ", "the Nasdaq option chain"),
    ):
        if _merged_env.get(_removed_switch) not in (None, ""):
            log.warning(
                "%s is set but IGNORED: %s is removed entirely "
                "(docs/audit/DESIGN-webull-only-2026-09-27.md §0). Webull "
                "is the only option-chain source now, armed or not.",
                _removed_switch, _removed_what)

    # The news stage: every enabled feed at once, under one wall clock.
    #
    # Sixteen feeds used to be polled one after another inside the 15s ingest
    # budget that also buys the chain, and each was allowed a 10s timeout with
    # two retries -- so one feed could legally spend twice the whole budget.
    # Measured over 6,856 live cycles, 81% of in-session breaches were exactly
    # one such stall, and 118 cycles were skipped for it in a single day,
    # including cycles inside the opening-drive window.
    #
    # Both numbers are the operator's to change and both are read here, so the
    # cap the loop actually runs on is the cap the configuration states.
    news_poller = _CapturingNewsPoller(
        fetcher,
        max_workers=int(config["news_max_concurrency"]),
        stage_deadline_s=float(config["news_stage_deadline_s"]),
    )

    latest: dict[str, ChainSnapshot | None] = {"chain": None}
    # The Webull bar book's loop-side owner (WB-D), built EARLY so that the
    # chart, the proposer and, later, the exits all close over the one object.
    # The mode is read once, here, from the merged environment (a host setting:
    # no config.py key and no settings-table row, because a shared table must
    # not be able to arm a data source on a machine that did not agree). `off`
    # builds nothing and registers nothing. The reader is attached below, once
    # `measured_quotes` exists.
    bar_stage = _BarStage(bars_mode(_merged_env), symbol=config["symbol"],
                          data_dir=config["data_dir"], registry=registry,
                          read_only=read_only)
    intraday_client = StockAnalysisIntradayClient()
    quote_client = StockAnalysisQuoteClient()

    # The corroborating real-time spot. One source is asked per cycle, in turn,
    # and every source's last reading keeps voting between its own turns -- so
    # the consensus is computed from all of them while the *asking* stays at one
    # request a cycle. Pyth is the only permitted keyed source and is simply
    # absent when the operator has configured no key, which costs the mark
    # correction and is a stated degraded mode rather than a failure.
    #
    # `spot_poll_min_interval_s` is the operator's bandwidth decision: at the
    # 60-second loop Pyth would be asked ~390 times a session, and 120 seconds
    # halves that to ~195. The rotation honours it by *skipping* a source that
    # is not yet due and trying the next one, never by sleeping -- a
    # `time.sleep` honouring a crawl delay once stopped this whole loop for ten
    # minutes.
    spot_rotation = RotatingSpot(
        min_interval_s=float(config.get("spot_poll_min_interval_s",
                                        MIN_POLL_INTERVAL_S)))
    standby_pyth = _standby_on(_merged_env, TBOT_STANDBY_PYTH)
    # Read before the Pyth warning below: what that warning says is true depends on it.
    standby_stockanalysis = _standby_on(_merged_env, TBOT_STANDBY_STOCKANALYSIS)
    # Design §11.3: `0` removes Pyth entirely -- it is never constructed, so a
    # host with no key configured and a host that switched it off deliberately
    # both read the same way downstream ("no independent vote"), and neither
    # holds a connection open for nothing.
    pyth = pyth_source() if standby_pyth else None
    spot_closers = []
    if pyth is not None:
        spot_rotation.sources.append(pyth)
        spot_closers.append(pyth[1].close)
    elif not standby_pyth:
        # N14 (20 Nov 2026). The PREFIX is pinned: the go-live check counts it
        # (`~/tbot-wt/phase1_spy_pyth.py`, `PYTH_OFF`). The tail used to say "with the rotation
        # empty ... no mark is ever corrected", which is true only when the stockanalysis quote is
        # off too: while the exchange is in session that quote is noted into the rotation each
        # cycle and corroborates the spot (`_record_quote_spot`), so the old sentence overclaimed.
        # It also said nothing of why the source is switched off: every request was refused
        # (HTTP 403) from 28 Sep 2026, so it had corrected no mark since
        # (docs/PLAN-2026-11-19-REMOVE-SPY-QQQ-PYTH.md).
        if standby_stockanalysis:
            rest = ("The independent reading the mark correction needs now comes from the "
                    "stockanalysis quote noted into the rotation each cycle while the exchange is "
                    "in session; with no fresh reading `refusal_reason` reads the mark as "
                    "uncorroborated and nothing is corrected (design §3).")
        else:
            rest = ("The stockanalysis quote is off too, so the rotation holds no source at all: "
                    "`refusal_reason` reads every mark as uncorroborated and no mark is corrected "
                    "(design §3).")
        log.warning("%s=0: Pyth's independent spot vote is removed entirely. It is never "
                    "constructed and never asked. It was refused (HTTP 403) on every request from "
                    "28 Sep 2026, so it has corrected no mark since (N14). %s",
                    TBOT_STANDBY_PYTH, rest)
    if not standby_stockanalysis:
        log.warning("%s=0: the stockanalysis quote no longer votes in the spot "
                    "consensus (its five-minute/daily bar chart is unaffected).",
                    TBOT_STANDBY_STOCKANALYSIS)
    bars_client = YahooBarClient()
    daily_client = StockAnalysisBarClient()
    # The single import-time decision (design §2.1/§2.2), `sources.YAHOO_
    # ALLOWED`, frozen at import from `_yahoo_allowed()` -- the same constant
    # the two remaining Yahoo news feeds read (the Yahoo CHAIN spec that used
    # to share this decision is gone, design §0). Reading a live
    # `_yahoo_allowed()` call here instead would re-read `os.environ` AFTER
    # `load_dotenv()` ran at the top of `build`, so a `TBOT_ALLOW_YAHOO` set
    # only in `.env` would arm bars from a host whose robots.txt is a blanket
    # `Disallow: /` while every other reader of the same decision said
    # disabled. One decision, one answer, read once.
    bars_allowed = YAHOO_ALLOWED
    bar_cache: dict[str, object] = {"series": None, "at": None,
                                    "daily": [], "daily_at": None,
                                    "daily_failed_at": None}

    def get_regime():
        """Read the 5-minute chart, refreshed at most every few minutes.

        Bars are fetched on their own cadence rather than every cycle: a
        5-minute bar cannot change more often than every five minutes, so a
        60-second loop asking every cycle would be three requests of waste for
        every one that could carry new information.
        """
        now_ = dt.datetime.now(dt.UTC)
        # Five-minute bars come from stockanalysis.com, whose robots.txt permits
        # the /api/ path on both the site and its API host and whose terms carry
        # no clause about automated access. Measured 2026-09-08: 390 bars, 78 on
        # each of five sessions, which clears the 260 the regime read needs.
        #
        # Yahoo is the fallback and only when the operator has accepted its
        # terms risk: query1.finance.yahoo.com publishes a blanket
        # "User-agent: * / Disallow: /", verified 2026-09-04. It is tried only
        # after the permitted source has actually failed, never in preference to
        # it, so the normal path never touches a prohibited host.
        # Refreshed every cycle, not every third one. The 180-second cache was
        # set when these bars were only feeding MACD and RSI, where a three
        # minute lag on a five-minute series changes nothing. They now also
        # supply the **spot** the Nasdaq chain is priced against, and a stale
        # spot is not a stale indicator: measured on 297 of this session's
        # five-minute bars, TSLA's median absolute move over five minutes is
        # $0.38, which mis-prices a delta-0.50 contract by $19 -- the same order
        # as the entire $15-46 round-trip friction. Three minutes of cache on
        # top of that was the cheapest thing in the whole chain to remove: it
        # costs one request a minute to a source whose robots.txt permits it.
        #
        # WB-D: in `on` mode this whole block is skipped -- stockanalysis and
        # Yahoo are NOT asked for intraday bars and there is no fallback -- and
        # the chart reads Webull's book below. In `off` and `shadow` the block
        # runs exactly as it always has. WB-F deletes the guarded block.
        use_webull = bar_stage.mode == "on"
        last = bar_cache["at"]
        if not use_webull and (
                last is None or (now_ - last).total_seconds() > BAR_REFRESH_S):
            series = intraday_client.fetch(config["symbol"], interval="5m",
                                           now=now_)
            if series is None and bars_allowed:
                series = bars_client.fetch(config["symbol"], interval="5m")
            if series is not None:
                bar_cache["series"] = series
                bar_cache["at"] = now_
            else:
                log.warning("no five-minute bars this cycle; the chart read, "
                            "MACD and RSI degrade to absent rather than to a "
                            "guess")
        # Daily closes for the realised-volatility baseline. Refreshed far less
        # often than the intraday bars: a daily series changes once a day.
        if _daily_closes_due(last_success=bar_cache["daily_at"],
                             last_failure=bar_cache["daily_failed_at"],
                             now=now_):
            # Daily closes come from stockanalysis.com rather than Yahoo: its
            # robots.txt permits the /api/ path, whereas Yahoo's host is a
            # blanket disallow. Ten years of daily bars with volume, keyless.
            closes = daily_client.closes(config["symbol"], now=now_)
            if closes:
                bar_cache["daily"] = closes
                bar_cache["daily_at"] = now_
                bar_cache["daily_failed_at"] = None
            else:
                # Retried on `DAILY_CLOSES_RETRY_BACKOFF_S`, not every cycle:
                # a hung host must not cost this cycle's budget every single
                # 60s tick for as long as it stays down.
                bar_cache["daily_failed_at"] = now_
        if dashboard is not None:
            # Bounded the same way the intraday series is: a cache this old
            # is served as absent, never as a silently ageing fact. See
            # `DAILY_CLOSES_MAX_AGE_S`.
            dashboard.daily_closes = _stale_daily_closes(
                bar_cache["daily"], bar_cache["daily_at"], now_)

        if use_webull:
            # The cycle's own clock, never the wall clock and never the time of
            # the last refresh: the chart and the drive must judge the book at
            # the same instant, and a failed refresh must not make a dead feed
            # look fresh. A bare call outside a cycle (a test) uses the wall
            # clock.
            at_ = bar_stage.at or now_
            series5 = bar_stage.trading_series("5m", at_)
            if dashboard is not None:
                dashboard.intraday = series5      # what the forecast reads
            if series5 is None:
                log.warning("webull bars: no usable 5-minute series (%s); the "
                            "chart reads as absent; stockanalysis is not "
                            "consulted in on mode",
                            bar_stage.reason("5m", at_))
                return None
            return read_regime(series5, now=at_, source="webull")

        # A cached series is kept when a fetch fails, which is right -- one bad
        # response must not erase the chart. Measured live: this vendor returned
        # 400 for a single cycle at 04:19 and 200 again minutes later, with no
        # header or path change involved.
        #
        # But it is bounded. These are five-minute bars, so a series fifteen
        # minutes old is missing three of its 390 and still describes the
        # market; an hour old it is missing twelve, and the RSI it produces is
        # about a market that has moved on. Past the bound the chart becomes
        # *absent* rather than stale, because the conviction model treats an
        # absent chart as no evidence and a stale one as evidence -- and a
        # confident number computed from old bars is worse than no number.
        series = bar_cache["series"]
        at = bar_cache["at"]
        # Published for every consumer of the series, not just the chart. The
        # Opening Drive reads it off the dashboard state, and it is set to None
        # on exactly the paths that make the chart absent -- no bars, or bars
        # past the staleness bound -- so the drive cannot be the one component
        # still trusting a series the rest of the system has given up on.
        if series is None or at is None:
            if dashboard is not None:
                dashboard.intraday = None
            return None
        age_s = (now_ - at).total_seconds()
        if age_s > STALE_BAR_LIMIT_S:
            log.warning("five-minute bars are %.0f minutes old, past the "
                        "%.0f-minute limit; the chart reads as absent rather "
                        "than stale", age_s / 60, STALE_BAR_LIMIT_S / 60)
            if dashboard is not None:
                dashboard.intraday = None
            return None
        if dashboard is not None:
            dashboard.intraday = series
        # Shadow only: the same closed bars, in their own file for the
        # comparison; `vendor_label` is None in `off`, so that read is the
        # same call it always was.
        bar_stage.record_vendor(series, bar_stage.at or now_)
        return read_regime(series, source=bar_stage.vendor_label)

    def get_marks() -> dict[str, float]:
        """Current mid for every held contract, from the chosen source first.

        Without this the bot holds positions it cannot price and freezes, which
        is the correct response to missing marks but the wrong outcome when the
        marks are sitting in the snapshot it just fetched.

        The chosen source is not always the wide one. Measured this morning, the
        two chain sources differed enormously in coverage within the same
        minute: Cboe 4,704 contracts against Nasdaq's 154 just after the open,
        and the router rightly prefers Nasdaq on freshness. A position opened
        from the wide source and marked only from the narrow one becomes
        unpriceable -- which drives the ladder to L1_FROZEN and, until this
        morning's fix, froze exits on the whole book.
        
        So the chosen snapshot supplies the marks, and any contract it does not
        quote falls back to the most recent snapshot that did. Not a blend: a
        price is taken from exactly one source, and the chosen source always
        wins where it has one. What the fallback prevents is a *missing* mark,
        which is a different thing from a disagreeing one.
        """
        now_ = dt.datetime.now(dt.UTC)
        snap = latest.get("chain")
        held = [p.occ_symbol for p in dashboard.portfolio.open_positions] \
            if dashboard is not None and dashboard.portfolio is not None else []

        detail: dict[str, Mark] = {}
        # The cycle-level refusal, or None. Initialised out here because the
        # line that reads it is below the back-fill, and a book with no
        # snapshot at all still has a held book to report on.
        why: str | None = None
        if snap is not None:
            # The book is 900 seconds old -- measured four ways, and the stamp
            # that said otherwise was the *underlying's* clock. Held contracts
            # in the traded delta band are corrected to the underlying's own
            # real-time print before the exit rules read them; everything else
            # comes back on the recorded mid, labelled as such.
            #
            # **The number used is the snapshot's own.** `underlying_last`
            # ships in the same payload as the book, from the same vendor, so
            # correcting with it introduces no second source and the
            # never-mix-sources rule is untouched. The independent readings
            # the rotation holds are a *veto only*: if they disagree with it by
            # more than the measured break-even of $0.75, nothing is shifted at
            # all. A second opinion that can refuse but cannot contribute a
            # number is a check, not a blend.
            # `correction_spot`, not `underlying_last`: the field is only
            # offered as something to correct *towards* when it is a live
            # print. Cboe ships an underlying that is measured to be exactly as
            # delayed as its own book -- its stamp is byte-identical to the
            # newest of 4,216 contract stamps -- so correcting towards it would
            # be correcting a number towards itself.
            live = snap.correction_spot
            # The corroboration is the *widest* gap between this number and
            # every fresh reading the rotation holds, not the gap to one
            # hand-picked quote. A check that quotes its friendliest source is
            # not a check, and with a single source it returned None -- which
            # `refusal_reason` reads as uncorroborated, correctly -- only
            # because that one source happened to be the dashboard's.
            disagreement = spot_rotation.gap_against(live, now_)
            # None, not 0.0. Outside the session Nasdaq's line is date-only
            # -- `LAST TRADE: $367.81 (AS OF SEP 9, 2026)` -- so the price has
            # no clock at all, and stamping it zero seconds old was "unknown is
            # not zero" broken inside the field added to carry provenance.
            # Measured tonight: 178 marks shifted with effective_age_s 0.0.
            age = (max(0.0, (now_ - snap.liveness_ts).total_seconds())
                   if snap.liveness_ts else None)
            # Say when the correction is off, and which guard turned it off.
            # A feature that is silently unavailable is the defect, not the
            # unavailability: `refusal_reason` is the single computer of the
            # decision, so this line, the dashboard and the marks cannot drift
            # apart. Gated on `held` because that is the only book corrected,
            # and an ungated line would repeat every 60 seconds all night to
            # say the exchange is shut.
            # The book's age NOW, not at ingest. `data_age_s` is fixed when the
            # snapshot is received, and `latest["chain"]` is only replaced by a
            # successful fetch -- so while the fetch kept failing, a book
            # ingested hours earlier went on pricing the held book labelled
            # with its ingest-time age (900s), `MAX_BOOK_AGE_S` could never
            # fire, and `/api/freshness` called hours-old mids fifteen minutes
            # old. "Stale data is always visibly stale."
            book_age = _age_now(snap, now_)
            why = snap.correction_unavailable_reason or refusal_reason(
                book_spot=snap.spot, live_spot=live,
                spot_disagreement=disagreement, live_spot_age_s=age, now=now_,
                book_age_s=book_age)

            detail = shift_marks(
                snap.quotes, book_spot=snap.spot, live_spot=live,
                book_age_s=book_age, now=now_,
                spot_disagreement=disagreement, only=set(held),
                live_spot_age_s=age)

        # **Only a gap falls back, and a one-sided quote is not a gap.**
        #
        # This closure's own rule is "any contract it does not quote falls back
        # to the most recent snapshot that did", and the code asked a different
        # question: every held contract with no `Mark` fell back. A contract
        # the chosen snapshot *does* carry has no `Mark` whenever its quote is
        # one-sided or crossed -- `OptionQuote.mid` is None for a zero bid, and
        # `shift_marks` skips a quote with no mid -- so the one state the
        # stranding path exists for was papered over with a mid from a book
        # minutes old. 215 of the 4,720 contracts on the captured live chain
        # (4.6%) quote bid 0.00 against a live ask, and every contract a $500
        # float can afford is out of the money, so this is the normal end state
        # of this universe rather than an edge case.
        #
        # What it cost: `Engine._mark_the_unsellable` only ever examines
        # positions whose mark is `None`, so a resurrected mark kept the
        # position out of the check entirely. The $0.00 write-down never
        # happened, `equity()` carried the husk at a price nobody was bidding,
        # and the kill switch, the drawdown halt and `affordable_cap` all kept
        # sizing off it. The fallback's own reason line said "the chosen
        # snapshot does not quote it", which was false.
        #
        # Two facts, told apart by the chosen book itself. "It does not carry
        # this contract" is a gap, and an earlier book is the nearest honest
        # answer. "It carries it and nobody is bidding" *is* the answer, and
        # overriding it with an older one reads the source we chose against the
        # source we rejected.
        quoted_now = ({q.occ_symbol for q in snap.quotes}
                      if snap is not None else set())
        missing = [occ for occ in held if occ not in detail]
        one_sided = [occ for occ in missing if occ in quoted_now]
        missing = [occ for occ in missing if occ not in quoted_now]
        if missing:
            for older in reversed(latest.get("recent", [])):
                older_age = _age_now(older, now_)
                for q in older.quotes:
                    if q.occ_symbol in missing and q.mid is not None:
                        # A fallback mark is never shifted: it came from a
                        # different snapshot, so the move that would correct it
                        # is not the one measured here.
                        #
                        # `recorded=q.mid` rather than the field's 0.0 default.
                        # `/api/freshness` publishes `recorded` and prices the
                        # decision off `(value - recorded) * 100`, so a
                        # back-filled held contract rendered as a $0.00 book
                        # mid against a $2.20 mark -- a $220 divergence that
                        # never happened. The mid IS the recorded price here;
                        # defaulting it was "unknown is not zero" on a number
                        # that was neither unknown nor zero.
                        detail[q.occ_symbol] = Mark(
                            value=q.mid, basis="recorded",
                            effective_age_s=older_age, recorded=q.mid,
                            reason=(
                                f"the chosen snapshot does not quote it, so "
                                f"this is an earlier book's own mid, "
                                f"{older_age:.0f}s old, and the move "
                                f"measured this cycle is not the one that "
                                f"would correct it"))
                missing = [occ for occ in missing if occ not in detail]
                if not missing:
                    break
            if missing:
                # WARNING, not INFO. A held contract with no mark anywhere is
                # what puts the ladder at L1_FROZEN and stops the desk opening
                # for the rest of the process, and it was being filed at the
                # level used for routine bookkeeping.
                log.warning("no mark for %s in any recent snapshot: the "
                            "position cannot be priced and the ladder freezes "
                            "on it", ", ".join(missing))
        if one_sided:
            log.warning("%s: the chosen source quotes it and shows no "
                        "two-sided market, so it has no mid and no mark. That "
                        "is the source's answer, not a gap, and it is left "
                        "unpriced rather than back-filled from an older book "
                        "-- see Engine._mark_the_unsellable, which writes a "
                        "genuinely bid-less position down to $0.00 after five "
                        "consecutive cycles", ", ".join(sorted(one_sided)))

        # What the held book is priced on, said once, on the marks the engine
        # is about to be handed.
        #
        # Review found two defects here, and both were the failure this line
        # exists to prevent -- a report that flatters a book the exit rules are
        # about to act on.
        #
        # *It ran before the back-fill.* `uncorrected_note` was called directly
        # under `shift_marks`, above the fallback that prices a held contract
        # the chosen snapshot does not quote -- so on the coverage gap this
        # closure documents (Cboe 4,704 contracts against Nasdaq's 154 just
        # after the open) it described a book that was still missing, and a
        # contract with no mark at all was counted as corrected. It is computed
        # here instead, below every writer of `detail`.
        #
        # *Two branches that could both miss.* The pair was "the cycle refused
        # and nothing was corrected" or "the note". On a gap cycle the first
        # was False, because a bounded mark is modelled and counted as
        # corrected; the second was None, because the note filtered modelled
        # marks out. Neither fired, on the one cycle where the engine acts on a
        # one-sided lower bound instead of the correction that was measured to
        # a win rate -- and `Mark.bound` had no reader in `src/` at all. One
        # branch now: `uncorrected_note` returns None only when every held
        # contract is on the measured correction, so anything less than that is
        # said out loud.
        #
        # `why` chooses the words rather than the sentence. A cycle-level
        # refusal and a per-contract one want different operator responses, and
        # "marks not corrected this cycle" is the line the operator greps for.
        # `uncorrected_note` stays the single computer of the body, like
        # `refusal_reason` is of its own, so the log and anything that reports
        # either cannot drift apart.
        corrected = sum(1 for occ in held
                        if occ in detail and detail[occ].is_modelled
                        and not detail[occ].bound)
        note = uncorrected_note(detail, held)
        if note is not None:
            log.info("%s: %s",
                     "marks not corrected this cycle"
                     if why is not None and not corrected else "held marks",
                     note)

        # Provenance is recorded even though the engine consumes floats: which
        # basis a decision was taken on has to be answerable afterwards, and a
        # bare float cannot answer it.
        #
        # Written before the return, and never overwritten by a later call in
        # the same cycle: `get_marks` runs twice -- once inside `tick` for the
        # decision and once afterwards for the dashboard -- and `held` is read
        # live, so a contract sold this cycle drops out of the second call and
        # its basis was being rewritten from "shifted" to "recorded". The one
        # contract whose basis has to be answerable is the one that just
        # traded, so the first write of a cycle wins.
        #
        # "A cycle" is the engine's own cycle counter, which `Engine.tick`
        # advances before its first call here. It was the wall-clock second,
        # and the calls of one cycle are separated by network stages -- the
        # tick's, `_record_account`'s, `_learn`'s, the dashboard publish and
        # every API poll -- so any later call landing in a different second
        # overwrote the tick's provenance, which is the normal case. The clock
        # is kept only for a process with no engine yet.
        cycle_of = latest.get("cycle_of")
        cycle = cycle_of() if callable(cycle_of) else None
        key = ("cycle", cycle) if cycle is not None else now_.replace(microsecond=0)
        stamp = latest.get("marks_cycle")
        if stamp != key or not latest.get("marks_detail"):
            latest["marks_cycle"] = key
            latest["marks_detail"] = detail
            if dashboard is not None:
                dashboard.marks_detail = detail
                # G13 (17 Nov 2026): every `effective_age_s` in `detail` was measured from
                # `now_`, so the dashboard needs `now_` to date a mark by its book. Written
                # AFTER the detail: a reader between the two lines sees the new ages with the
                # older instant, which dates a mark older, never younger. Display only.
                dashboard.marks_detail_at = now_

        # **The engine acts on the corrected basis.**
        #
        # The correction is measured to improve the exit *decision* 13x, and it
        # improves the *execution* by exactly zero: `exit_limit` prices off the
        # recorded bid and the simulator fills against the same 900s quote. A
        # trigger that is corrected while the fill is not makes the error
        # one-sided -- the stop fires precisely when `delta * move` is large and
        # negative, which is exactly when the stale bid is most flattering.
        # Measured end to end on a live book at the p90 fifteen-minute move: the
        # paper result is flattered by **$99.59 per contract** ($25.82 at the
        # median), and the limit sits $1.00 above the true live bid, so on a
        # real venue it does not fill at all -- "orders rested forever while the
        # strategy believed it was in the market".
        #
        # That consistency now exists: `SimulatedBroker` is given the same
        # corrected marks and prices every leg twice, taking the worse of the
        # two views -- higher when buying, lower when selling -- so neither can
        # improve a fill, only spoil one. And when the correction prices a
        # contract below its own sell limit the order **rests unfilled**, which
        # is what a venue would do and what "orders rested forever while the
        # strategy believed it was in the market" describes.
        #
        # With the fill unable to be flattered, acting on the correction is the
        # measured 13x reduction in wrong stop decisions (4.36% -> 0.33%) with
        # no offsetting invention. `marks_detail` still carries both bases, and
        # `/api/freshness` still shows the divergence, so the change remains
        # auditable rather than merely asserted.
        return {occ: m.value for occ, m in detail.items()}

    def get_held_quotes(missing: list[str]) -> dict:
        """The most recent quote for each named contract, from any snapshot.

        The sibling of :func:`get_marks`, and it exists for the same measured
        reason: within one minute after the open the two chain sources differed
        by 4,704 contracts against 154, and the router rightly prefers the
        narrow one when it is fresher. `get_marks` already back-fills across
        recent snapshots so such a position stays priceable -- which is what
        kept the ladder at L4 and the dashboard green while the exit stage,
        which had no fallback, could not build a sell order for it.

        Only ever consulted for contracts the book holds and the winning
        snapshot does not quote. Not a blend: the chosen source is used
        wherever it has a quote, and this fills nothing else.
        """
        want = set(missing)
        out: dict = {}
        for older in reversed(latest.get("recent", [])):
            for q in older.quotes:
                if q.occ_symbol in want and q.occ_symbol not in out:
                    out[q.occ_symbol] = q
            if len(out) == len(want):
                break
        return out

    # Cboe, Nasdaq and Yahoo's chain fetchers, and the cross-check they fed,
    # are removed here (design §0/§2.1, WO-C; the matching deletions in
    # `sources.py`/`nasdaq_chain.py`/`yahoo_chain.py` are WO-B's, which waits
    # on this group merging first so the validator never sees an orphaned
    # spec between the two). `webull_chain` (`_webull_chain`, below) is the
    # only fetcher left.
    def _publish(snap: ChainSnapshot) -> None:
        """Record the winning snapshot as the book every other reader sees."""
        latest["chain"] = snap
        # A short history, so a contract the current source does not quote can
        # still be marked. Bounded at four: enough to cross the router picking
        # a different book than last cycle.
        #
        # **This does not bound how OLD that history can get.** With Webull
        # the only source, a refused or not-asked cycle publishes nothing at
        # all here (`get_chain` calls this only when `selection.snapshot` is
        # not `None`), so on a no-book minute the history simply FREEZES at
        # whatever it last held -- it does not grow, and it does not clear.
        # The comment this replaced claimed the opposite ("small enough that a
        # mark can never be minutes old without anyone noticing"), which was
        # true only because some other source answered nearly every cycle
        # (design F18). Once Webull is the only source, a held position's mark
        # and exit quote can be exactly as old as the outage, with no ceiling
        # here or anywhere else (design D1, F10): what WO-D and WO-G add is
        # that this age is REPORTED -- `Mark.effective_age_s` on every held
        # contract, and the per-cycle "HELD ON A STALE BOOK" finding past
        # `engine.STALE_HELD_QUOTE_FINDING_S` -- never a silent freeze.
        recent = latest.setdefault("recent", [])
        recent.append(snap)
        del recent[:-4]

    def _count_tradeable(snap: ChainSnapshot) -> int:
        """Contracts in this snapshot the account could actually buy.

        The router chooses between sources and must not own the definition of
        "buyable" -- the budget, the premium floor and the liquidity gate live
        in config and in the risk rules, and duplicating them there would give
        the router a second, drifting copy.

        The same constraints the proposer applies, so the count answers the
        question the proposer is about to ask.
        """
        try:
            asof = market_date(snap.snapshot_ts)
            cap = affordable_cap(config, getattr(dashboard, "portfolio", None),
                                 getattr(dashboard, "marks", None))
            n = 0
            for q in snap.quotes:
                if q.mid is None or q.mid * 100.0 > cap:
                    continue
                if not (0 <= (q.expiry - asof).days <= config.get("max_dte", 45)):
                    continue
                if passes_liquidity(q, config):
                    n += 1
            return n
        except Exception:
            return 0

    # The shared Webull reader (design §5): ONE instance, built here -- before
    # the router -- because both the overlay below and the chain builder need
    # it, and "one decision, one answer" means neither may build its own.
    # `None` unless the host armed either switch: arming a venue is a host
    # action, and a shipped default would reach a market from machines that
    # never asked.
    measured_quotes = (quotes_source if quotes_source is not None
                       else WebullQuotes.from_env(env))
    if measured_quotes is not None:
        log.info("measured quotes armed: the contracts under consideration "
                 "will carry a venue stamp and filled greeks")
    # The same shared reader serves the bars (one credentialed client, one
    # per-host breaker). A no-op in `off`; in `shadow`/`on` a missing or
    # incomplete reader is one ERROR and no book, never a guess.
    bar_stage.attach(measured_quotes)
    log.info("%s", bar_stage.describe_boot())

    # Design §0/§3.1: Webull is the ONLY option-chain source now, whatever
    # `TBOT_WEBULL_CHAIN` says. The switch still controls whether a REAL
    # reader gets built -- `webull_chain_builder` stays `None` unarmed, or
    # armed with no usable Webull reader -- but it no longer controls whether
    # the source EXISTS: `webull_chain` is registered (`_register_sources`,
    # above) and is the router's only fetcher (below) either way. Requirement
    # zero does not apply here the way it does to WO-A's cold probe: this
    # design's whole point, approved by the operator 2026-09-27, is that the
    # no-option-source case must no longer read as a healthy, unimpaired
    # system (design §3.1's "why an unarmed chain now records a failure").
    webull_chain_armed = "chain" in webull_armed_for(env)
    webull_chain_builder: WebullChainBuilder | None = None
    if webull_chain_armed:
        if measured_quotes is not None:
            webull_chain_builder = WebullChainBuilder(
                measured_quotes, config["data_dir"],
                underlying=config["symbol"],
                held_provider=lambda: (
                    [p.occ_symbol for p in dashboard.portfolio.open_positions]
                    if dashboard is not None and dashboard.portfolio is not None
                    else []),
                # LONG-TERM-WARM (4 Nov 2026): the SAME held positions, minus any position that
                # is a long-term lot and nothing but a long-term lot (`long_term_log_obj.
                # lot_side`, the exact reader `Engine.long_term_lot` already uses for R20/R21 and
                # the exit dispatch -- never a second, divergent notion of "is this long-term's").
                # This is what decides whether the warm sweep below is suspended; `held_provider`
                # above is untouched, so a held long-term lot still gets the unconditional
                # hot-tier guarantee every held position gets. See `warm_suspend_held_provider`'s
                # own docstring in webull_chain.py for why the two must differ.
                warm_suspend_held_provider=lambda: (
                    [p.occ_symbol for p in dashboard.portfolio.open_positions
                     if long_term_log_obj.lot_side(p) is None]
                    if dashboard is not None and dashboard.portfolio is not None
                    else []),
                # HELD-WATCH-A: while a lot is held the warm sweep yields its batches to the
                # watch that reads that lot between cycles. Only when the watch will actually run
                # (mode `publish`, not a reporting process); with `off` both stay the builder's
                # own defaults and the scan asks exactly what it always did.
                suspend_warm_while_held=(config["held_watch_mode"] == "publish"
                                         and bool(config["held_watch_suspend_warm"])
                                         and not read_only),
                watch_max_requests_per_60s=int(config["held_watch_max_requests_per_60s"]),
                # FRIDAY-MODE item 5: the chain fetch's WARM band follows the configuration
                # (`chain_warm_max_dte`: 90 on paper, 60 on prod). It was a literal 60 inside
                # `SelectionBand` and this call passed no band, so `max_dte` never moved the
                # fetch and an expiry past 60 days could never be bought. The HOT band stays at
                # the dataclass's 45: warm-only to 90 adds no hot request (the scan is already
                # near its 9.0 s budget), and warm rows are minutes old.
                #
                # **Temporary in-session mitigation, 4 Nov 2026, paper only, operator-authorised
                # ("Can you fix it and repush it?", after live confirmation the hot pass was
                # refusing nearly every cycle this morning).** Live-read evidence from today's own
                # refusal log (the `hot_dispatched_total` diagnostic added the same morning) showed
                # the shortfall was never the vendor failing to answer a dispatched symbol --
                # dispatched == answered on every sampled refusal (e.g. 444/444 and 180/180) -- the
                # fetch loop was running out of `BUDGET_S` before dispatching the full ~500-symbol,
                # 45-day hot band at all. `BUDGET_S` itself has no headroom left to raise (it is
                # already sized to the engine's own ingest deadline, see `BUDGET_S`'s docstring).
                # Narrowing the HOT band to 21 days cuts the batch count roughly in half without
                # touching `BUDGET_S`, the rate limiter, or any risk/signal threshold -- it changes
                # only which expiries get priority in the fetch, not whether a contract can be
                # bought (anything past 21 DTE still gets fetched as WARM, budget permitting).
                # Not claimed: that 21 is the right number, only that it is a same-direction,
                # low-risk lever on the confirmed bottleneck. Needs a proper, config-driven,
                # bounds-checked, boot-logged dial after today's close if kept -- this is a quick
                # live mitigation, not that. Paper only, gated the same way every other paper-only
                # override in this file is (``config.get("profile") != "prod"``): a prod profile
                # keeps the original 45, unchanged by this mitigation. Revert: drop the
                # conditional and `hot_max_dte` kwarg entirely (back to the dataclass default of
                # 45 on every profile) and restart while flat.
                #
                # **Item 9b, 18 Nov 2026: the warm tier reads `long_term`'s pick window first.**
                # From 22 days out every contract is warm, and the warm tier was one rotation, stalest
                # first, so a warm row could be about 10 minutes old (R3's model) against R9's 300 s
                # and `long_term` (14 to 90 days) found stale or no contracts. The band now carries
                # the window `pick_contract` selects in: `long_term_min_dte` to `long_term_max_dte`
                # and `single_leg_delta_min` to `_max`. Those warm contracts get
                # `WARM_PRIORITY_BATCHES` of the 6 warm batches (3 of 6 on 18 Nov; **4 of 6 since N5,
                # 20 Nov 2026**, so 4 and 2: not expected to reach R9's 300 s alone, measured the
                # next session), the rest get the remainder, both stalest first; no request is
                # added and the hot band is untouched. Only while `long_term_enabled` (a prod profile
                # pins it off, so prod passes no window); with it off the warm tier is as it was.
                # N23 P3, 20 Nov 2026: a window contract whose last cached ask (received within 900 s)
                # is above `long_term_max_cost_per_contract` / 100 x 1.25 goes to the rest class:
                # it orders requests only and never prices a trade or an exit. Rollback of P3 alone:
                # remove the `priority_max_ask` key below and restart.
                # Not locked to paper in code: nothing here reads the profile. Rollback: remove the
                # second `**` expression below (the band then names no window) and restart.
                band=SelectionBand(
                    warm_max_dte=int(config["chain_warm_max_dte"]),
                    **({"hot_max_dte": 21}
                       if config.get("profile") != "prod" else {}),
                    **({"priority_min_dte": int(config["long_term_min_dte"]),
                        "priority_max_dte": int(config["long_term_max_dte"]),
                        "priority_delta_min": float(config["single_leg_delta_min"]),
                        "priority_delta_max": float(config["single_leg_delta_max"]),
                        "priority_max_ask": float(config["long_term_max_cost_per_contract"])
                        / 100.0 * 1.25}
                       if config.get("long_term_enabled") is True else {})),
            )
        else:
            log.error("%s is set, but the shared Webull reader could not be "
                      "built (no TBOT_ALLOW_WEBULL/TBOT_WEBULL_QUOTES "
                      "credentials); webull_chain stays off this boot -- and "
                      "with no other option source left, that is a no-book "
                      "process, not a degraded one",
                      TBOT_WEBULL_CHAIN)

    def _webull_chain(now: dt.datetime) -> ChainSnapshot | None:
        """The only chain. `None`, never `SourceNotDue`, when nothing was built.

        Before this design an unbuilt reader raised ``SourceNotDue`` -- correct
        while Cboe covered for it, because a source we chose not to call is not
        evidence the system is degraded (``_register_sources``'s own
        docstring). With no other source left, "chose not to call" and "have
        no option book at all" are the same fact, and design §3.1 says the
        second one MUST read as a failure: a bare `SourceNotDue` here would
        again leave `webull_chain` at health UNKNOWN forever, which
        ``critical_dead``/``group_impaired`` read as neither dead nor impaired
        -- "all observed sources healthy" with no book of any kind. Returning
        ``None`` instead makes ``get_chain`` (below) call
        ``health.record_failure`` on every such cycle, exactly as any other
        failed fetch would.
        """
        if webull_chain_builder is None:
            return None
        return webull_chain_builder.fetch(now)

    fetchers: list[tuple[str, Callable[[dt.datetime], ChainSnapshot | None]]] = [
        (WEBULL_CHAIN_SOURCE_NAME, _webull_chain),
    ]

    chain_router = ChainRouter(
        fetchers=fetchers,
        publish_chosen=_publish,
        count_tradeable=_count_tradeable,
        # `rank_every_cycle` picks between several fetchers by measured
        # quality each cycle rather than first-past-the-bar (design §9-D2,
        # from when Cboe was still a peer). With exactly one fetcher there is
        # nothing left to rank against, so this is inert either way
        # (chain_router.py's own ranking loop and the cross-check it once fed
        # both still run over a single-element list without incident) --
        # left at `webull_chain_armed` rather than hardcoded, since flipping
        # it costs nothing and changing it is not this group's decision to
        # make unprompted.
        rank_every_cycle=webull_chain_armed,
        # UIS-9 (21 Nov 2026): the ceiling is the CLAMPED staleness (D3, above), the number R9 reads.
        # The router kept its own default, 1,200 s, so `/api/blockers` named a 20-minute ceiling
        # where R9 and the chip say five minutes. With one fetcher the same book and the same
        # `_publish` reach the marks either way (`get_chain` publishes the selection's snapshot
        # itself); only the number the router reports and counts moves. If a second source returns,
        # a book older than this ranks last, as it does for R9: the decision of whoever adds it.
        # `ChainRouter.max_age_s`'s own default is deliberately unchanged.
        max_age_s=float(config["max_chain_staleness_s"]),
    )

    def _measure_quotes(snap: ChainSnapshot | None) -> ChainSnapshot | None:
        """Fill the chosen book's gaps for the contracts under consideration.

        Never raises and never replaces the book. A vendor that fails leaves
        the snapshot exactly as the router produced it, which is the degraded
        mode this feature promises: "no sizes this cycle", never "no chain".

        **And never waits.** The measured latency is 231 ms for twenty symbols,
        so one call that takes longer than ``QUOTE_OVERLAY_BUDGET_S`` is not a
        slow answer, it is a hanging host -- and this repository has already
        measured what one of those costs: 8 of 22 live cycles took 601 seconds
        against a 60-second budget, the dashboard reported the bot as not
        running, and the chain, the news and every decision waited on one blog.
        The rule that came out of it is "honour a delay by not asking, never by
        waiting", so a host that overruns is skipped for a cooldown rather than
        given another chance next cycle.
        """
        if measured_quotes is None or snap is None or not snap.quotes:
            return snap
        if snap.source == WEBULL_CHAIN_SOURCE_NAME:
            # Design §6/G4 (`test_the_overlay_asked_webull_about_its_own_book`):
            # the chosen book is ALREADY Webull's own -- vendor sizes, filled
            # greeks (`greeks_source="vendor"`, design §1) -- so there is no
            # gap for this overlay to fill, and asking `measured_quotes`, the
            # SAME shared reader, a second time for the same contracts would
            # double the request count against the one rolling per-host
            # budget (design §10: sandbox 30/60s, this builder's own budget
            # already spends up to 28) for zero new information.
            return snap
        started = time.monotonic()
        until = latest.get("overlay_skip_until")
        if until is not None and started < until:
            return snap
        try:
            portfolio = getattr(dashboard, "portfolio", None)
            symbols = measured_quote_candidates(
                snap, config=config,
                cap=affordable_cap(config, portfolio,
                                   getattr(dashboard, "marks", None)),
                asof=market_date(snap.snapshot_ts),
                # OPEN positions only. `positions` keeps every contract the
                # book ever traded, at quantity 0 once closed, so it handed
                # the "open positions first" group every closed contract
                # still listed -- and those took the slots ahead of every
                # ranked candidate.
                held=[p.occ_symbol for p in (
                    portfolio.open_positions if portfolio is not None
                    else ())])
            if not symbols:
                return snap
            out, report = apply_quote_overlay(
                snap, measured_quotes.overlays(symbols), asked=symbols)
            # The log is the reader, deliberately, and it is the only one.
            #
            # The first version of this line also stashed the report on
            # `latest` "so the dashboard can say what was filled", which
            # nothing then read -- a value written for a reader that does not
            # exist, which is the exact defect this repository produced five of
            # in one day. What the dashboard actually shows comes from
            # `DataAccuracy`: `greeks_from_overlay`, `measured_age_contracts`
            # and `measured_age_s` are computed from the snapshot itself and
            # rendered in the data-accuracy panel, so they cannot go stale and
            # cannot be forgotten.
            log.info("quote overlay: %s", report.describe())
            return out
        except Exception:
            log.exception("the quote overlay could not be applied; the chain "
                          "this cycle is the router's own")
            return snap
        finally:
            spent = time.monotonic() - started
            if spent > QUOTE_OVERLAY_BUDGET_S:
                latest["overlay_skip_until"] = (
                    time.monotonic() + QUOTE_OVERLAY_COOLDOWN_S)
                log.warning(
                    "the quote overlay took %.1fs against a %.1fs budget; "
                    "not asking again for %.0fs. A supplement must never be "
                    "the reason a cycle overruns.",
                    spent, QUOTE_OVERLAY_BUDGET_S, QUOTE_OVERLAY_COOLDOWN_S)

    def get_chain(now: dt.datetime) -> ChainSnapshot | None:
        """Best available source this cycle. Sources are never blended."""
        selection = chain_router.fetch(now)
        for attempt in selection.attempts:
            health = registry.sources.get(attempt.name)
            if health is None:
                continue
            if attempt.skipped or attempt.replayed:
                # Neither a success nor a failure: nothing was asked.
                #
                # `replayed` joins `skipped` here. A not-due source now hands
                # back the body it last returned so the cross-check can reach a
                # partner -- but that book arrives looking exactly like a fetched
                # one, and recording it as a SUCCESS would give a host a healthy
                # history for a request nobody sent. "A 200 response is not
                # health", and a replay is not even a 200. Recording
                # a failure here gave a healthy feed a failure history it never
                # earned, and a dead *critical* source pins the capability
                # ladder at L2_DEFENSIVE, which cannot open a position.
                continue
            if attempt.ok:
                # The content's own age, not the moment we asked.
                #
                # This passed `content_ts=now`, so a source returning HTTP 200
                # with hour-old content read as perfectly fresh -- which is the
                # exact failure the standing rule was written for: "a 200
                # response is not health; two feeds returned valid XML over a
                # year old." Proof it was happening: both chain sources reported
                # staleness identical to the microsecond, which is impossible
                # from two independent publisher stamps.
                #
                # `attempt.age_s` is the snapshot's own age -- measured from the
                # publisher's stamp where there is one, and from the source's
                # declared delay where there is not. The assumed case is the
                # conservative reading and is the right one to police on.
                # `age_s` is now a CONSTANT for a source whose book carries no
                # timestamp -- which, since the stamp fix, is Nasdaq always. A
                # constant cannot detect a frozen feed: a vendor returning HTTP
                # 200 with an unchanging payload read `healthy` at six hours
                # old, where the old code called it DEAD at two. That is "a 200
                # response is not health" reintroduced by the very change that
                # made the age honest, and it is a sizing change too, because
                # DEGRADED is what pins the ladder to L3 and half size.
                #
                # The replacement signal is parsed in the same snapshot: the
                # underlying's own print is stamped on 291 of 300 in-session
                # polls, and it moves when the vendor is alive. Falling back to
                # the age only when that is absent keeps the conservative
                # reading for sources that publish nothing.
                # Design §2 (2026-09-24, `test_a_live_stock_print_kept_a_
                # frozen_option_feed_healthy`): a source whose book is
                # MEASURED -- `attempt.age_measured`, every row individually
                # stamped by its own vendor rather than a flat assumed delay
                # -- gets its content clock from that measurement directly,
                # `now - age_s`, and NEVER from `liveness_ts`. `liveness_ts`
                # is the UNDERLYING's own print time, a separate endpoint from
                # the option book on a source like Webull's chain; using it as
                # the option book's content clock would let a stock print that
                # keeps updating (because it is fetched every cycle
                # regardless) read a frozen OPTION feed as healthy -- content
                # freshness following a feed the content did not come from.
                # `age_s` on a measured book already moves when the vendor is
                # alive, so it needs no such substitute.
                if attempt.age_measured:
                    content = now - dt.timedelta(seconds=max(0.0, attempt.age_s))
                else:
                    stamped_at = (
                        # `liveness_ts`, not the raw stamp. A *delayed* print is
                        # a real timestamp and a useless liveness clock: Cboe's
                        # is fifteen minutes old in-session and hours old
                        # overnight, so reading it as content freshness marked
                        # the source DEAD and pinned the ladder to
                        # L2_DEFENSIVE, which cannot open. That would have shut
                        # the bot out of the first fifteen minutes of the
                        # session -- exactly when Cboe most often wins. Kept
                        # for exactly the sources this was built for: an
                        # UNMEASURED book, where `age_s` is a flat assumed
                        # constant that cannot by itself detect a frozen feed.
                        getattr(selection.snapshot, "liveness_ts", None)
                        if (selection.snapshot is not None
                            and attempt.name == selection.chosen) else None)
                    # `attempt.age_s`, NEVER `attempt.ceiling_age_s`. The second
                    # is the calendar floor -- the vendor's claim raised to the
                    # time since the last close -- and it is the right figure
                    # for what the router may prefer and for what the page
                    # displays. It is the wrong figure here, because
                    # `content_ts` is documented as "the newest content this
                    # source published" and no publisher said it. MEASURED at
                    # Friday 22:21 ET with the floored age wired in by mistake:
                    # `age_s` 900 -> 22,860, and this record's `last_content_ts`
                    # moved from 22:06 to 16:00:00 -- the exchange close,
                    # served to /api/health as though Cboe had stamped it.
                    content = stamped_at or (
                        now - dt.timedelta(seconds=max(0.0, attempt.age_s)))
                health.record_success(now, content_ts=content)
            else:
                detail = attempt.error
                if attempt.name == WEBULL_CHAIN_SOURCE_NAME:
                    # Design §3.1: the router can only ever say "no data" for
                    # a fetcher that returned `None` -- it has no way to know
                    # WHY. The builder does: `last_refusal` holds the coverage
                    # line on a refused cycle ("hot coverage 31% (200/640)",
                    # WO-A) and is `None` on the very first, unbuilt cycle, in
                    # which case this is simply not armed. Either beats the
                    # router's generic constant reaching `/api/health` and
                    # `/api/blockers` as the reason the only chain source is
                    # down.
                    detail = (
                        (webull_chain_builder.last_refusal
                         if webull_chain_builder is not None else None)
                        or ("not armed: TBOT_WEBULL_CHAIN unset or the data "
                            "reader could not be built"
                            if webull_chain_builder is None else detail))
                health.record_failure(now, detail)
        snap = _measure_quotes(selection.snapshot)
        if snap is not None:
            # Through _publish, so the snapshot also joins the short history
            # the mark fallback reads. Assigning latest["chain"] directly here
            # bypassed that and left the history holding only cross-check
            # snapshots.
            #
            # The OVERLAID book is what is published, not the router's own
            # `selection.snapshot`. Publishing the bare one would leave the
            # mark fallback, the per-contract Parquet record and the view all
            # reading a book whose gaps had been filled for nobody -- the
            # "built, tested and never called" defect, arriving through the one
            # line that decides what the rest of the cycle sees.
            _publish(snap)
        return snap

    dashboard = DashboardState(
        config=config, portfolio=None, registry=registry, snapshot=None,
        precedent=PrecedentBook(),
    )
    # The Opening Drive's once-a-day state, on disk beside the other things a
    # restart must not forget. An in-memory flag would be reset by exactly the
    # event it exists to survive: this bot has restarted 22 times, and the
    # window it guards is twelve minutes long.
    drive_log = OpeningDriveLog(
        path=Path(config["data_dir"]) / "opening_drive.json")
    dashboard.opening_drive_log = drive_log
    # The MACD/RSI strategy's durable state (docs/macd-rsi.md): fires taken, lots it opened, its last
    # sale. Beside the drive's file for the same reason: an in-memory flag is reset by exactly the
    # event it exists to survive. Inert unless `macd_rsi_enabled`.
    macd_runtime = MacdRsiRuntime(log=MacdRsiLog(Path(config["data_dir"]) / "macd_rsi.json"))
    # The long-term strategy's durable state (LONG-TERM, 27 Oct 2026; docs/long-term.md): fires
    # taken, lots it opened. Beside the drive's and MACD/RSI's files for the same reason: an
    # in-memory flag is reset by exactly the event it exists to survive. Inert unless
    # `long_term_enabled`.
    long_term_log_obj = LongTermLog(Path(config["data_dir"]) / "long_term.json")
    # LONG-TERM (27 Oct 2026): the dashboard's read-only reader (`/api/long_term`,
    # `tbot.paper_trading.web.long_term_view.payload`) reads this and the live book; it writes nothing.
    dashboard.long_term_log = long_term_log_obj

    dashboard.regime_reader = get_regime
    dashboard.chain_router = chain_router
    # The view needs the corroboration, and it lived only on the Service. See
    # `DashboardState.spot_rotation`: without it `publish_view` could not pass
    # `spot_disagreement` and the whole-book mark correction was off on every
    # live cycle, while the panel printed a reason the loop never had.
    dashboard.spot_rotation = spot_rotation
    # The agent layer. Reached from the proposer through ``state.agents``; there
    # is no dashboard route that touches it, because an interface that could act
    # on the bot is a second path into the risk engine.
    agents, agent_closers = _build_agents(config, _merged_env)
    dashboard.agents = agents
    # The ledger, for the profit-and-loss and per-trade panels. Read
    # only: the dashboard has no route that writes, and that is enforced
    # by test, because an interface that can act on the bot is a second
    # path into the market that bypasses the risk engine.
    dashboard.conn = conn
    # The loop's own rhythm, registered as one more critical source for the ladder and
    # attached to the page. Built after the ledger so the previous process's last
    # cycle and its recorded gaps are known before the first cycle of this one.
    cadence = _build_cadence(config, registry, dashboard, conn, read_only=read_only)
    # How many configurations this project has ever evaluated. The readiness
    # gate widens its interval by it, so a result selected from many attempts is
    # not read as though it were the only one tried.
    #
    # Read after the lab has registered its books, not before: the lab adds one
    # configuration per book, and a count taken first would report the run as a
    # narrower search than it is.
    trials = TrialRegistry(path=Path(config["data_dir"]) / "trials.json")
    if read_only:
        # The lab registers every book on construction, and each `record`
        # saves: a `--status` beside the service bumped every book's `times`
        # and rewrote trials.json. A report is not an evaluation. The count is
        # still READ, so `n_trials` below is the true one.
        trials.save = lambda: False                  # type: ignore[method-assign]
    lab = None
    if bool(config.get("lab_enabled", True)):
        # The books trade against the same view the proposer builds, so the lab
        # costs one chain fetch of nothing: it adds scoring and simulated fills,
        # never a request.
        # Still read against `learning_mode` rather than `dry_run`, and that is
        # not an oversight: the desk's cap exists because an order can reach a
        # venue, and the lab's cannot -- its broker is the internal simulator
        # and its money is invented. Capping the chart here would stop the one
        # component that is supposed to collect chart-carried observations from
        # collecting them, which is the same defect in the other direction.
        # SHADOW-LLM-OVERRIDE (6 Nov 2026): a model may propose a book's own
        # declarative rules (tbot.shadow_learning.learning.model_proposed_books), never a
        # price or a size -- `active_books` re-validates every row against
        # today's bounds/signal/gates registries before it is trusted, so a
        # row written under looser rules before a tightening restart cannot
        # silently survive. Added to the hand-authored 24, never in place of
        # them.
        lab = StrategyLab.build(
            config, specs=BOOKS + active_books(conn),
            journal_path=Path(config["data_dir"]) / "lab_events.jsonl",
            registry=trials,
            chart_cap=1.0 if config.get("learning_mode", True) else CHART_CAP_WHEN_LIVE)
        log.info("strategy lab: %d books, %d rows replayed from the journal",
                 len(lab.books), len(lab.journal))
    dashboard.lab = lab
    dashboard.n_trials = max(1, trials.n)

    # The signal desk's last entry fill per tag, for its re-fire hold. Seeded
    # from the ledger so a restart does not forget a fill a minute old, and
    # written by `_on_order` on every desk fill -- submitted or discovered.
    desk_fires = _desk_fires_from_ledger(conn)
    if config.get("macd_rsi_enabled") is True:
        # The ledger is the record of which lots this strategy opened and sold; the file is the
        # fast path. A fill the file missed (a crash between the fill and the write) is found here.
        macd_runtime.log.seed_from_ledger(conn, strategy=MACD_RSI)
    if config.get("long_term_enabled") is True:
        long_term_log_obj.seed_from_ledger(conn, strategy=LONG_TERM)
    # Late fills discovery booked, for `Application._learn` to record: they
    # never reach `result.orders`. See `Application.discovered_entries`.
    discovered_entries: list = []

    def _on_order(order) -> None:
        # The drive's day is written first. Both writes matter, but only this
        # one prevents a second position, and the ledger write reaches the
        # network-backed mirror path behind it.
        _note_opening_drive(drive_log, order)
        _note_desk_fire(desk_fires, order)
        _note_macd_rsi(macd_runtime.log, order)
        _note_long_term(long_term_log_obj, order)
        if isinstance(order, DiscoveredBooking):
            discovered_entries.append(order)
            # `engine` is assigned below, after this closure is defined --
            # safe because `_on_order` only runs from a tick, long after
            # `Engine(...)` has returned and this name is bound. See
            # `_record_refusals`, whose own `decision` write for a submitted
            # entry reads the identical `result.level`.
            _note_discovered_decision(conn, order, ladder=engine.ladder,
                                      underlying=config["symbol"])
        # PAPER-3: when the adapter really sent it, how long it rested and why a cancel happened, in
        # the payload beside `meta` (never in `occurred_at`, which stays the cycle clock).
        if not record_order(conn, order, underlying=config["symbol"],
                            timing=_order_timing_of(getattr(engine, "broker", None), order)):
            # `record_order` only logs a WARNING and returns False; that result used to be thrown
            # away here, which left one WARNING as the whole record. What it means depends on the
            # order: with fills, the book has applied them and the ledger has not (PAPER-1).
            _report_unrecorded_order(order)

    def _known_order_key(order_id: str) -> str | None:
        """What key this ledger already filed a venue order under, if any.

        The other half of ``_on_order``, and the join that makes venue fill
        discovery survive a restart. ``record_order`` writes the venue's own
        client order id into ``order_events.order_id``; this reads it back, so
        a fill rediscovered by a later process lands on the key the book already
        holds it under instead of a fresh one.

        Deliberately **not** guarded. ``Engine._fill_key_base`` refuses to book
        anything from an order whose key could not be looked up, because a fresh
        key minted against an unreadable ledger is exactly how one fill becomes
        two positions -- so a swallowed failure here would be worse than a
        raised one.
        """
        return order_key_for(conn, order_id)

    # The cumulative drawdown latch, on disk beside `lessons.json` and
    # `checkpoint.json`. Constructed here and read by `Engine.tick`; the only
    # thing that lifts it is an operator running the command it names, which
    # this process cannot do to itself.
    #
    # Said at ERROR on the way up, before a single cycle runs. A bot that comes
    # back from a restart and quietly opens nothing looks exactly like a quiet
    # tape, and this is the one state where that reading is wrong and expensive.
    drawdown = DrawdownHalt(Path(config["data_dir"]) / DRAWDOWN_FILE)
    standing = drawdown.record()
    if standing.halted and paper_loss_halts_off(config):
        # PAPER-LOSS-HALTS-OFF: the latch file stands but the halt is off on paper, so the engine
        # ignores it. Said plainly, at WARNING (not ERROR, not "starting HALTED": the desk is not
        # halted), because a file that stops nothing is still a fact an operator must be able to
        # read, and it is obeyed again the moment the switch is on.
        log.warning("a drawdown halt file is armed (%s) but the loss halts are OFF on paper "
                    "(paper_loss_halts_enabled is false): it is ignored and nothing is halted; it "
                    "is obeyed again when the switch is true",
                    standing.reason or standing.describe())
    elif standing.halted:
        log.error("starting HALTED: %s", standing.reason or standing.describe())

    # The consecutive-losing-days latch, in its own file beside it. Two
    # conditions, two latches, two clear commands: clearing one must never
    # silently lift a condition the operator has not been shown. Same treatment
    # on the way up, and for the same reason -- a bot that comes back from a
    # restart and quietly opens nothing looks exactly like a quiet tape.
    streak_halt = ConsecutiveLossHalt(Path(config["data_dir"]) / STREAK_FILE)
    streak_standing = streak_halt.record()
    if streak_standing.halted and paper_loss_halts_off(config):
        log.warning("a losing-streak halt file is armed (%s) but the loss halts are OFF on paper "
                    "(paper_loss_halts_enabled is false): it is ignored and nothing is halted; it "
                    "is obeyed again when the switch is true",
                    streak_standing.reason or streak_standing.describe())
    elif streak_standing.halted:
        log.error("starting HALTED: %s",
                  streak_standing.reason or streak_standing.describe())

    # The book, replayed from the ledger, and named rather than inlined into
    # the Engine call below: `_desk_broker` reads it to find out which venue
    # this process's money is actually at, and it must be the *same object* the
    # engine trades, so a lot booked later in the process is one the halt can
    # see. Rebuilding it twice would give the guard a snapshot.
    #
    # Read strictly, once, and replayed from that same read: an unreadable
    # ledger is not an empty one. The lenient read answered `[]`, the book
    # booted flat at full cash, and an unarmed process over a store holding
    # Webull fills was handed a simulator. `_read_ledger_at_boot` never raises
    # -- `build` is not inside any `try` -- it reports, and `_desk_broker`
    # halts on the report.
    boot_fills, ledger_unreadable = _read_ledger_at_boot(conn)
    # The operator's capital events, read strictly and separately: a failing
    # capital table must not discard the 93 fills (and a failing fill read must
    # not hide a withdrawal), and either one is UNKNOWN rather than empty.
    boot_capital, capital_unreadable = _read_capital_at_boot(conn, config)
    if capital_unreadable:
        # Armed or not: R2 refuses to size an entry until a read succeeds (the live
        # pickup clears it). `ledger_unreadable` below reaches only the UNARMED
        # desk's broker -- the third link of the `or` chain -- so on its own it
        # left the armed, production desk sizing on a base that may be overstated.
        config["capital_record_unknown"] = capital_unreadable
        ledger_unreadable = ledger_unreadable or f"capital_event: {capital_unreadable}"
    portfolio = rebuild_portfolio(conn, float(config["capital"]),
                                  fills=boot_fills, capital_events=boot_capital)
    _warn_capital_rebased(boot_capital, float(config["capital"]))

    # And the half the open book cannot answer: has this store's money ever
    # been at a real venue at all? Read once, here, because only `build` holds
    # the connection and because a ledger can gain rows but never lose one.
    # Without it the guard covers only the 2026-09-22 shape (lots open when the
    # adapter vanished) and misses the commoner one -- a flat book at boot, and
    # a simulator writing phantom buys and sells into the live store all
    # session. See `ledger_venues`.
    #
    # From the SAME strict read the book was replayed from. An unreadable
    # ledger already halts an unarmed desk through `ledger_unreadable`, so the
    # read is only reused when it succeeded.
    desk_traded_at = (ledger_venues(conn, fills=boot_fills)
                      if ledger_unreadable is None else ())

    # Explicit `or` chain, and the order is the policy: an injected broker wins
    # (that is how the tests and the lab supply their own), then the live venue
    # if and only if the host armed it, and `_desk_broker` otherwise.
    #
    # That last link used to be a bare `SimulatedBroker(...)`, and it is the
    # whole of the 2026-09-22 incident: `_live_broker` returns None on three
    # paths -- not armed, credentials absent, adapter construction raised -- and
    # every one of them fell through to a simulator that then traded a book held
    # at Webull. None of the three looked at what the book was holding.
    # `_desk_broker` asks, and halts instead of substituting.
    #
    # Built from the SAME post-`apply_overlay` `config` every other reader
    # below sees, and passed explicitly. Left unset, `Engine.exit_rules`
    # takes its dataclass default -- a fresh `ExitRules()`, whose two
    # config-sourced fields (`expiry_close_before_end_min`, `cycle_seconds`)
    # each call `load_config()` again, bypassing both `apply_overlay`'s
    # settings-table row and, on this path, `config` entirely. A settings
    # row changing `expiry_close_before_end_min` would have changed what
    # `/api/positions` computes and never what the engine actually exits on.
    exit_rules = ExitRules(
        expiry_close_before_end_min=float(config["expiry_close_before_end_min"]),
        cycle_seconds=float(config["cycle_seconds"]),
        # DESIGN-live-trail-2026-09-28.md section S1: the one place this
        # reaches the engine, off the same post-`apply_overlay` `config`
        # every other field here reads. `ExitRules.trailing_enabled`'s own
        # dataclass default stays `False`, so every other construction --
        # every existing test, the research replay, the Strategy Lab -- is
        # unaffected by this key existing at all.
        trailing_enabled=bool(config["exit_trailing_enabled"]),
        # QUICK-PROFIT (operator override, 2026-10-05): the small take-profit and the
        # one-hour hold, the other two of the four keys (the fourth,
        # `target_friction_multiple`, is R6's). Same post-`apply_overlay` `config`, so a
        # settings row changes what the engine exits on and not only what a page says.
        # Each field's dataclass default stays OFF / 2.0, so every other construction of
        # `ExitRules` -- tests, the research replays, the Strategy Lab -- is unaffected.
        quick_profit_enabled=bool(config["quick_profit_enabled"]),
        quick_profit_dollars=float(config["quick_profit_dollars"]),
        # FRIDAY-MODE (19 Oct 2026): the take-profit is the larger of the dollars above and this
        # share of the price paid; the cost gate reads the same two keys through the same function
        # (`tbot.risk.exits.quick_profit_target`). ExitRules' own default is 0.0 (the flat tier),
        # so every other construction -- tests, replays, the Strategy Lab -- is unaffected.
        quick_profit_fraction=float(config["quick_profit_fraction"]),
        max_hold_hours=float(config["max_hold_hours"]),
        # STACK-1 / DYN-LITE (13 Oct 2026): the stop dial and the early cut of a lot that never
        # got into profit, the one place they reach the engine, off the same post-
        # `apply_overlay` `config` so a settings row changes what the engine exits on and not
        # only what a page says. `stop_fraction` is the field the ladder has always had, now
        # with a key (0.50, the value it always was); the cut's three are new and OFF. Each
        # field's dataclass default is the same value, so every other construction of
        # `ExitRules` -- tests, the replays, the Strategy Lab -- is unaffected.
        stop_fraction=float(config["stop_fraction"]),
        loser_cut_enabled=bool(config["loser_cut_enabled"]),
        loser_cut_minutes=float(config["loser_cut_minutes"]),
        loser_cut_reach_dollars=float(config["loser_cut_reach_dollars"]),
        # PROFIT-TURN (13 Oct 2026): the give-back rung, the same place and the same
        # post-`apply_overlay` `config`. ON on paper, pinned OFF on prod (`PROD_PINNED`); the
        # field's dataclass default is OFF, so every other `ExitRules` is unaffected.
        giveback_enabled=bool(config["giveback_enabled"]),
        giveback_gate_dollars=float(config["giveback_gate_dollars"]),
        giveback_fraction=float(config["giveback_fraction"]),
        # PROFIT-TURN: the chart-reading exit's mode. This field was set by NOBODY before
        # 13 Oct 2026 (its dataclass default "off" reached the engine, and no key existed), so
        # "act" would have been a silent no-op; the verdict's producer is
        # `Engine._trend_verdict`, fed by `fetch_bars` below. "act" on paper, "off" pinned on
        # prod (`PROD_PINNED`).
        trend_mode=str(config["exit_trend_mode"]),
        # MACD-RSI: the new indicator-exit rung, ON only while the strategy itself is on (paper;
        # both are pinned off on a prod profile). The field's dataclass default is OFF, so every
        # other `ExitRules` is unaffected.
        macd_rsi_exit_enabled=(config.get("macd_rsi_enabled") is True
                               and config.get("macd_rsi_indicator_exit_enabled") is True),
        # EXIT-FILL (13 Oct 2026): how an exit is OFFERED, the one place the two counts reach
        # the engine, off the same post-`apply_overlay` `config`. Paper: 3 ticks and one retry;
        # a prod profile is pinned at 0 and 0 (`EXIT_FILL_PINNED`). The fields' dataclass
        # defaults are 0, so every other `ExitRules` is unaffected.
        first_concession_ticks=int(config["exit_first_concession_ticks"]),
        retry_max_in_cycle=int(config["exit_retry_max_in_cycle"]))
    _report_exit_dials(config, _built_in, _settings_rows, _merged_env,
                       bar_stage_mode=bar_stage.mode)
    _report_exit_fill(config, _built_in, _settings_rows, _merged_env)
    _report_chart_gate(config, _built_in, _settings_rows, _merged_env)
    _report_drive_trigger(config, _built_in, _settings_rows, _merged_env)
    _report_macd_rsi(config, _built_in, _settings_rows, _merged_env,
                     bar_stage_mode=bar_stage.mode)
    _report_manual_close(config, _built_in, _settings_rows, _merged_env)
    # LONG-TERM-SAME-DAY (18 Nov 2026): the same-day sale's switch, with its value and its source.
    # Never raises (it logs its own failure), like the reports around it.
    report_long_term_same_day(config, _built_in, _settings_rows, _merged_env)
    # PAPER-LOSS-HALTS-OFF (18 Nov 2026): the two paper-loss switches (the three halts; R7 for
    # long_term), the rules each covers, "off on paper" or "on", with value and source. Never raises.
    report_paper_loss_switches(config, _built_in, _settings_rows, _merged_env)
    # LONG-TERM-ONE-SIDE and LONG-TERM-GATE-FIRST-SHADOW (wave 3): one line each, the value and where it came from.
    # AFTER the paper-loss report on purpose: `test_build_never_called_the_paper_loss_boot_report` holds that report
    # as the statement right after `report_long_term_same_day`, so a new line goes below it, not between them.
    report_long_term_one_side(config, _built_in, _settings_rows, _merged_env)
    report_long_term_gate_first(config, _built_in, _settings_rows, _merged_env)
    # LONG-TERM-PROFIT-FLOOR (24 Nov 2026): the floor's switch, its numbers and sources, and that a restart forgets which lots
    # were armed. Never raises (it logs its own failure), like the reports around it.
    report_long_term_profit_floor(config, _built_in, _settings_rows, _merged_env)
    # LONG-TERM-SESSION-END-STALE (24 Nov 2026): the close sale off the last known bid, its switch and source, and that it prices a
    # limit off an old print. Never raises (it logs its own failure), like the reports around it.
    report_long_term_session_end_stale(config, _built_in, _settings_rows, _merged_env)
    # LONG-TERM-STOP-COUNT (24 Nov 2026): the stop gate's two numbers (0 = off), where each came from, and that exits are never held
    # back by it. Never raises, like the reports around it.
    report_long_term_stop_hold(config, _built_in, _settings_rows, _merged_env)
    _report_shadow_auto_promotion(config, _built_in, _settings_rows, _merged_env)
    # LEARNING-LOOP (17 Nov 2026): the nightly loop's and the Apply gate's switches, each with its
    # value and its source. Never raises (it logs its own failure), like the reports around it.
    report_rule_loop_switches(config, _built_in, _settings_rows, _merged_env)
    _report_tier_promotion(config, _built_in, _settings_rows, _merged_env)
    report_earnings_blackout(config, _built_in, _settings_rows, _merged_env)
    # DESK-SHADOW-BAR (18 Nov 2026): the signal desk's what-if switch and bar, with value and source,
    # after the earnings-blackout report so the lines group A adds above it do not move this one.
    # Never raises (it logs its own failure), like the reports around it.
    report_desk_shadow_bar(config, _built_in, _settings_rows, _merged_env)
    macd_exit_hook, macd_take_profit_hook = _macd_rsi_hooks(config, bar_stage, macd_runtime)

    def _refresh_promoted_strategies() -> dict[str, str]:
        """Live settings-table re-read for ``Engine.promoted_strategies``
        (TIER-PROMOTION-LIVE, 8 Nov 2026). Calls :func:`tbot.storage.config_sync.
        refresh_overlay` -- the SAME settings-table-read + overlay logic the boot sequence
        above used, rerun fresh -- on the SAME ``settings``/``ConfigTable`` instance and the
        SAME ``env`` boot read. Deliberately not a second direct ``settings.load(...)`` call
        site in this function: see ``refresh_overlay``'s own docstring for why.
        """
        merged = refresh_overlay(settings, _built_in, env=env)
        return promoted_strategies(merged)

    def _apply_shadow_auto_promotion_row(key: str, value: Any, note: str) -> Any:
        """SHADOW-AUTO-PROMOTE (9 Nov 2026): the ONE write closure this process builds that
        may change a live settings row with no human approval step, built over the SAME
        ``settings``/``ConfigTable`` instance the boot sequence above already built and the
        SAME write path ``python -m tbot.storage.config_sync --set`` itself uses
        (:func:`apply_tuned_row`). Passed into :class:`Application` as
        ``apply_shadow_auto_promotion_row``; see that field's own docstring.
        """
        return apply_tuned_row(settings, key, value, note=note)

    # HELD-READ-EVERY-5S (22 Nov 2026, paper only): switch the Webull reader's keep-trying mode BEFORE the held reader
    # and the watch are used, and say at boot what it is (value, source, what it does). The reader's flag is OFF unless
    # this turns it on, so a prod profile, a reporting process and the rollback row all run row 19's gate. Never raises.
    held_keep_trying = apply_held_keep_trying(config, measured_quotes, read_only=read_only)
    report_held_keep_trying(config, _built_in, _settings_rows, _merged_env, applied=held_keep_trying,
                            read_only=read_only, quotes_present=measured_quotes is not None)
    held_reader = _build_held_reader(config, webull_chain_builder, measured_quotes, exit_rules,
                                     read_only=read_only)
    _report_held_read(config, _built_in, _settings_rows, _merged_env, held_reader,
                      builder_present=webull_chain_builder is not None, read_only=read_only)
    # LONG-TERM-ENTRY-READ (wave 3, plan row 16): the reader a long_term entry is priced off (a second
    # HeldReader on the same window), and its boot line. Never raises.
    entry_reader = _build_entry_reader(config, webull_chain_builder, measured_quotes, exit_rules,
                                       read_only=read_only)
    report_long_term_entry_read(config, _built_in, _settings_rows, _merged_env,
                                reader_built=entry_reader is not None, read_only=read_only)
    # N16: the Sell fast lane's own boot line (ON, or OFF and why), right after the read it depends on.
    _report_manual_close_fast_lane(config, _built_in, _settings_rows, _merged_env,
                                   reader_present=held_reader is not None, read_only=read_only,
                                   lane_in_engine=hasattr(Engine, "run_requested_exits"))

    engine = Engine(
        ladder=CapabilityLadder(registry),
        portfolio=portfolio,
        drawdown_halt=drawdown,
        consecutive_loss_halt=streak_halt,
        exit_rules=exit_rules,
        broker=broker or _live_broker(
            _merged_env, armed=_WEBULL_ARMED_AT_START,
            protective=protective_orders_armed(config),
            session_scoped_protective_coid=(
                webull_session_scoped_protective_coid_enabled(config))
        ) or _desk_broker(
            portfolio,
            simulated_desk=_TEST_ONLY_SIMULATED_DESK,
            traded_at=desk_traded_at,
            ledger_unreadable=ledger_unreadable,
            notifier=notifier,
            # The decision may act on a corrected mark, so the fill is priced
            # against the same view -- the worse of the two, never the better.
            # Without this the error is one-sided: an exit triggers exactly when
            # `delta * move` is large and negative, which is when the stale bid
            # most flatters the result. Only shifted marks are offered; a
            # recorded one would be a no-op against itself.
            corrected_marks=lambda: {
                occ: m.value
                for occ, m in (latest.get("marks_detail") or {}).items()
                if getattr(m, "basis", "") == "shifted"}),
        config=config,
        fetch_news=news_poller,
        fetch_chain=get_chain,
        propose=_make_proposer(config, dashboard, drive_log,
                               desk_fires=desk_fires, bar_stage=bar_stage,
                               macd_rsi=macd_runtime, long_term_log=long_term_log_obj,
                               entry_iv=EntryIvHistory(conn, write_lock())),
        on_order=_on_order,
        known_order_key=_known_order_key,
        marks=get_marks,
        held_quotes=get_held_quotes,
        # HELD-WATCH-ACT (17 Nov 2026): the in-cycle read of the held contracts that have no fresh
        # chain quote. `None` (mode `off`, a prod profile, a reporting process, no Webull reader)
        # leaves the exit stage exactly as it was.
        held_reads=held_reader,
        # LONG-TERM-ENTRY-READ (wave 3, plan row 16): the second reader, for a long_term ENTRY. `None` (mode
        # `off`, a prod profile, a reporting process, no Webull reader) leaves the entry exactly as it was.
        # The book source the read is allowed for is the Webull chain's own name: the engine may not import it.
        entry_reads=entry_reader,
        entry_read_book_source=WEBULL_CHAIN_SOURCE_NAME,
        # PROFIT-TURN: the closed 1-minute bars the chart-reading exit reads -- the Webull bar
        # book the opening drive already reads (`drive_input`), asked at the exit stage's own
        # clock, and only while that book is the one that DECIDES (mode `on`): in `shadow` it
        # is "fetched, recorded and measured" and a decision does not rest on it. No new
        # provider and no new request: `trading_series` reads what `_BarStage.refresh` already
        # fetched this cycle, and it never raises.
        fetch_bars=(lambda at: bar_stage.trading_series("1m", at)
                    if bar_stage.mode == "on" else None),
        # MACD-RSI: the two hooks that tell the exit stage which lots this strategy opened (the
        # engine does not know a lot's origin): the indicator exit's verdict and the lot's own
        # take-profit. `None` (the strategy off, or a prod profile) leaves the exit stage as it was.
        macd_rsi_exit=macd_exit_hook,
        macd_rsi_take_profit=macd_take_profit_hook,
        # LONG-TERM (27 Oct 2026): the two hooks that tell the exit stage, and the risk engine's
        # own R20 rule, which lots this strategy opened -- the engine does not know a lot's
        # origin. `None` (the strategy off) leaves the exit stage and the account state exactly
        # as they were.
        long_term_lot=((lambda pos: long_term_log_obj.lot_side(pos) is not None)
                       if config.get("long_term_enabled") is True else None),
        long_term_trades_today_fn=((lambda now: long_term_log_obj.fires_on(market_date(now)))
                                   if config.get("long_term_enabled") is True else None),
        # TIER-PROMOTION-LIVE (8 Nov 2026): a demotion written to the settings table now takes
        # effect this cycle, not at the next restart. See `_refresh_promoted_strategies` above.
        refresh_promoted_strategies=_refresh_promoted_strategies,
        dry_run=bool(config["dry_run"]),
        # EXIT-FILL: the freshest printed bid of one held contract, for an in-cycle exit retry.
        # Built only while the retry is on and this is not a reporting process; `None` leaves
        # the retry pricing off the cycle's own book.
        exit_requote=_make_exit_requote(
            webull_chain_builder if int(config["exit_retry_max_in_cycle"]) > 0 else None,
            read_only=read_only),
        # EA-2: the exit-arms shadow. On unless `exit_arms_shadow_enabled` is
        # false (EA-2-FOLLOW-1, ship-on); the ledger connection is where the
        # `exit_shadow` rows go and nothing else.
        exit_arms_enabled=bool(config["exit_arms_shadow_enabled"]),
        exit_shadow_conn=conn,
        # RECORD ONLY: the per-cycle bid/ask/mark snapshot of every held position (there was
        # no stored price between a position's entry and its exit before this). Same ledger
        # connection, a different table (`position_price_snapshot`); nothing reads it back
        # here or anywhere on the decision path -- see
        # tests/test_nothing_reads_the_position_price_snapshot.py.
        position_snapshot_conn=conn,
    )
    # What `get_marks` keys "the first write of a cycle" on. See there.
    latest["cycle_of"] = lambda: getattr(engine, "cycles", None)
    _seed_todays_spend(engine, conn, now=dt.datetime.now(dt.UTC))
    _seed_r7_exempt_friction(engine, conn, now=dt.datetime.now(dt.UTC))
    _seed_profit_cooloff(engine, conn, now=dt.datetime.now(dt.UTC))
    # LONG-TERM-STOP-COUNT: a restart remembers today's stops (its own call, its own try: a failure of the floor's seed above cannot
    # hide it, and the reverse). Never raises.
    _seed_stop_sales(engine, conn, now=dt.datetime.now(dt.UTC))
    dashboard.portfolio = engine.portfolio
    # `DashboardState.exit_rules`'s own docstring has named this exact line,
    # next to this exact assignment, since the field was added -- and it was
    # never written: `/api/positions` fell back to a bare `ExitRules()` on
    # every row and *said* it was exact, which stopped being true the moment
    # a settings-table row changed what the engine above was built with.
    dashboard.exit_rules = engine.exit_rules
    # Read-only, like everything else the dashboard holds. The panel needs the
    # record to render the halt and the command that lifts it; there is no route
    # that writes it, and there never will be -- an interface that could clear a
    # halt would be a second path into the market, which is the reason the
    # dashboard is read-only in the first place.
    dashboard.drawdown_halt = drawdown
    dashboard.consecutive_loss_halt = streak_halt
    ckpt = Checkpoint(Path(config["sqlite_path"]).with_name("checkpoint.json"))
    learning = LearningLoop(
        path=Path(config["sqlite_path"]).with_name("lessons.json"),
        # The trade ledger, and without it the whole ledger join is a
        # subsystem with no caller. `LearningLoop.conn` has been a supported
        # field since it was written, `recalibrate` falls back to it, and
        # NOTHING EVER SET IT: `round_trip_net(None)` returns None, so every
        # path reported `net_after_costs: null, net_source: "no_ledger"` and
        # `recorded_venues` could not tier a single lesson. Three modules,
        # full docstrings, passing tests, zero callers -- the exact shape
        # CLAUDE.md names. Read-only here: the money and the venue are read,
        # the ledger is never written. Safe across threads because
        # `storage.db.connect` opens `check_same_thread=False`.
        conn=conn)
    learning.archive = state_archive             # before `load`: a restatement it saves is captured too
    restored = learning.load()
    if restored:
        log.info("restored %d prior lessons across %d event classes",
                 restored, len(learning.precedent.classes()))
    # Published, not merely restored. `learning.load()` puts the lessons and
    # the calibration back into the loop -- `_restore_calibration` exists for
    # exactly that -- but the only code that hands them to the dashboard runs
    # inside `if lessons:` in `_learn`, and in an ordinary session nothing
    # settles for the length of the holding window. So after every restart
    # `/api/learning` answered "no calibration yet; every threshold at its
    # prior" and the readiness gate answered "NOT READY: no resolved trades
    # yet" -- with four graded lessons and a calibration sitting on disk.
    #
    # On a bot that restarted six times in four days, that is the difference
    # between an operator who can see the loop working and one who concludes it
    # is not. The learning was never lost; it was only ever invisible.
    dashboard.precedent = learning.precedent
    dashboard.calibration = learning.calibration
    dashboard.learning = learning.summary()
    dashboard.learning_loop = learning
    # DRIVE-LOCK (21 Nov 2026): say, at every start, what the drive's gate will do with the judged record on disk.
    # LEARNING-ARCHIVE: a restore that could not tell a first start from a lost record holds the drive (`lock_unreadable`). That is told
    # to the loop BEFORE the drive's boot line is written, so the one `drive lock:` line of a boot already says what the gate will do
    # (fix round 1, N6: it said the lock was fine and the archive then said the drive was HELD).
    if archive_restore is not None:
        learning.note_state_restore(archive_restore)
    report_drive_lock(config, learning.calibration, path=OPENING_DRIVE, prior=OPENING_DRIVE_CONFIDENCE,
                      unreadable=getattr(learning, "lock_unreadable", None))
    # The boot sweep makes the state this boot started with a version; the boot line says what the archive holds. Never raises.
    if state_archive is not None:
        state_archive.sweep(reason="boot", budget_s=5.0)
    report_learning_archive(
        state_archive.status() if state_archive is not None else None, archive_restore,
        enabled=state_archive is not None,
        off_reason=("a reporting process" if read_only else "learning_archive_enabled is not true"))
    dashboard.learning_archive = state_archive
    # HOST-CLOCK-ALARM (25 Nov 2026): the watch over this process's own ledger connection and the shared write lock (a reporting process
    # runs no cycle and builds none). It reads; the loop calls it once a cycle after the tick.
    host_clock_watch = None if read_only else HostClockWatch(conn, write_lock())

    # The per-contract record. Built here and called from `_record_history`,
    # which is the only thing that makes it a feature: `parquet_dir` has been
    # derived in `load_config` since the first commit and read by nothing, and
    # a destination with no writer is the shape this repository has a rule
    # about. `flush` joins the closers so the last partial batch of a session
    # is merged on the way out rather than left as one file per cycle.
    option_book = OptionBookRecorder.from_config(config)
    log.info("%s", option_book.describe())

    # MARKET-DETAIL-LOG (9 Nov 2026): the GEX-by-strike/flow-top/near-the-money-chain
    # detail `/api/market` already computes and serves every request, durably
    # recorded for the first time. Always on, no switch to read -- the same posture
    # as `record_snapshot`'s own `chain_summary`/`gex_levels` writer just above it in
    # `_record_history`. Built here, called once per cycle from `_record_history`;
    # see that module's own docstring for why a day-keyed JSONL file, not a table.
    market_detail_log = MarketDetailLog(config["data_dir"])

    # The watch-only pre-market call (PM-C). Built from objects held above; the quote
    # reader is the very one the loop calls every cycle, so the recorder adds no request.
    # Off by default and in a read-only build; the boot lines are logged either way.
    def quote_reader() -> object:
        return quote_client.fetch(config["symbol"])

    premarket, premarket_feed = _build_premarket(
        config=config, conn=conn, dashboard=dashboard, engine=engine,
        registry=registry, bar_stage=bar_stage, quote_reader=quote_reader,
        read_only=read_only)

    # The held-position watch (HELD-WATCH-A). `None` in `off`, in a reporting build and with no
    # Webull chain builder: the idle wait is then the plain wait, byte for byte.
    held_watch = _build_held_watch(config, webull_chain_builder, read_only=read_only)
    _report_held_watch(config, _built_in, _settings_rows, _merged_env, held_watch,
                       builder_present=webull_chain_builder is not None, read_only=read_only)

    # The record-only MACD/RSI watcher (docs/macd-rsi-pages.md): `None` when off, pinned off, in a
    # reporting build or with no Webull data reader; the reason is logged either way.
    macd_rsi_watcher = _build_macd_rsi_watcher(
        config, measured_quotes, webull_chain_builder, bar_stage, read_only=read_only,
        env=_merged_env)

    # The record-only market lane (F16): `None` when off, pinned off, in a reporting build, with the host's
    # bar switch off or with no Webull data reader; the reason is logged either way.
    market_lane = _build_market_lane(
        config, measured_quotes, webull_chain_builder, bar_stage, read_only=read_only,
        env=_merged_env)

    app = Application(
        held_watch=held_watch,
        macd_rsi_watcher=macd_rsi_watcher,
        market_lane=market_lane,
        watchdog=Watchdog(timeout_s=watchdog_timeout_s(config)),
        read_only=read_only,
        discovered_entries=discovered_entries,
        notifier=notifier,
        webull_chain_armed=webull_chain_armed,
        bar_stage=bar_stage, cadence=cadence,
        checkpoint=ckpt, learning=learning, lab=lab, conn=conn, mirror=mirror,
        state_archive=state_archive, host_clock_watch=host_clock_watch,
        apply_shadow_auto_promotion_row=_apply_shadow_auto_promotion_row,
        settings_status_reader=settings.status,
        option_book=option_book,
        market_detail_log=market_detail_log,
        macd_rsi=macd_runtime,
        premarket=premarket, _premarket_feed=premarket_feed,
        quote_reader=quote_reader,
                       spot_rotation=spot_rotation,
                       standby_stockanalysis_spot=standby_stockanalysis,
                       config=config, engine=engine, fetcher=fetcher,
                       registry=registry, dashboard=dashboard,
                       _closers=[bars_client.close,
                                 intraday_client.close, daily_client.close,
                                 quote_client.close,
                                 mirror.close, option_book.flush,
                                 *agent_closers,
                                 *spot_closers])
    # N16: hand the engine its re-read hook and tell the page whether the Sell fast lane is on and
    # wired, at boot (and again when `run` starts). Never raises.
    app._wire_manual_close_lane()
    return app


def _lock_dir_for(cfg: dict) -> str:
    """The directory whose lock actually guards this process's ledger.

    Thin wrapper around ``instance_lock.lock_dir_for``, kept here as the
    name the boot path (``main()``) already calls. The logic lives in
    ``instance_lock`` so that ``web/api.py``'s ``_data_dir_owner`` -- the
    reader for the exact same question -- can use the identical
    computation without an ``app.py``<->``web/api.py`` import cycle
    (``app.py`` already imports ``DashboardState``/``VenueStatus`` from
    ``web/api.py`` at module load). review-REST3-1 BLOCKING: the reader used
    to peek at raw ``data_dir`` while this writer locked ``sqlite_path``'s
    directory, so an explicit ``TBOT_SQLITE_PATH`` made the two disagree and
    the dashboard reported the one resource this fix protects as free while
    it was actually held.
    """
    return _lock_dir_for_impl(cfg)


def main(argv: list[str] | None = None) -> int:
    import argparse

    parser = argparse.ArgumentParser(prog="tbot", description="TSLA options paper-trading bot")
    parser.add_argument("--once", action="store_true", help="run a single cycle and exit")
    parser.add_argument("--cycles", type=int, default=None, help="stop after N cycles")
    parser.add_argument("--status", action="store_true",
                        help="print configuration and source health, then exit")
    parser.add_argument("--lab", action="store_true",
                        help="print the strategy lab leaderboard, then exit")
    parser.add_argument("--serve", action="store_true",
                        help="run the bot and serve the command centre")
    parser.add_argument("--dry-run", action="store_true",
                        help="evaluate and record but place nothing, whatever "
                             "the configuration says")
    parser.add_argument("--live", action="store_true",
                        help="let --once place orders if the configuration "
                             "permits; every other path already follows it")
    parser.add_argument("--port", type=int, default=8787)
    parser.add_argument("--install-service", action="store_true",
                        help="start automatically at login and after a crash")
    parser.add_argument("--uninstall-service", action="store_true")
    parser.add_argument("--service-status", action="store_true")
    parser.add_argument("--clear-halt", action="store_true",
                        help="lift every standing approval halt so the bot may "
                             "open positions again: the cumulative drawdown "
                             f"halt (`{CLEAR_COMMAND}`) and the "
                             "consecutive-losing-days halt "
                             f"(`{STREAK_CLEAR_COMMAND}`). Each halt's full "
                             "reason is printed before it is lifted, and each "
                             "runs the same one implementation its own command "
                             "does, so they cannot diverge")
    args = parser.parse_args(argv)
    if args.dry_run and args.live:
        parser.error("--dry-run and --live contradict each other; pick one")

    if args.clear_halt:
        # Before `build()`, deliberately. Clearing a halt has to work on a host
        # whose Postgres is unreachable, whose sources are all down, or whose
        # settings table is refusing rows -- none of which has anything to do
        # with the operator's decision, and every one of which `build` does work
        # that can fail on.
        #
        # **Both halts, and neither silently.** There are two conditions that
        # wait for a person and they are not the same condition, so each has its
        # own latch and its own command. This is the operator's single "start
        # again", and the requirement it has to meet is that it never lifts
        # something they have not seen -- so each module's `main` prints that
        # halt's whole reason, its numbers and its own clear command *before* it
        # writes, and the summary below names exactly which ones were standing.
        # A caller who wants to lift precisely one runs that one's command.
        from tbot.risk import drawdown, losing_streak

        # Said up front, because each module's clear cross-checks the other and
        # will report it as still standing -- true at the moment it is printed
        # and about to stop being true one section later. Without this line an
        # operator reads "THE DESK IS STILL SHUT" halfway down a command that
        # is in the middle of opening it.
        print("Lifting every approval halt that is standing, in turn. Each is "
              "printed in full before it is written, and the last line says "
              "whether anything is still shut.")
        print("Note: on a paper host whose paper_loss_halts_enabled is false (the shipped "
              "default) the bot already IGNORES these two files and nothing is shut; clearing "
              "them removes what would be obeyed again if that switch were turned on. A prod "
              "profile always obeys them.")
        for name, module in (("cumulative drawdown", drawdown),
                             ("consecutive losing days", losing_streak)):
            print(f"\n=== {name} halt ===")
            module.main(["--clear"])
        # The exit code comes from re-reading both latches afterwards, never
        # from summing what the two commands returned. Each of those
        # cross-checks the *other* halt and reports non-zero while it stands --
        # right when one is run alone, and wrong here, because the drawdown
        # clear runs first and would report the streak halt this very loop is
        # about to lift one line later. The files are the authority on whether
        # the desk is shut, so they are what is asked.
        data_dir = Path(load_config()["data_dir"])
        shut = [r for r in (DrawdownHalt(data_dir / DRAWDOWN_FILE).record(),
                            ConsecutiveLossHalt(data_dir / STREAK_FILE).record())
                if r.halted]
        if shut:
            print(f"\nTHE DESK IS STILL SHUT: {len(shut)} halt(s) could not be "
                  f"lifted. No position will be opened until they are.")
            return 1
        print("\nEvery approval halt is lifted. The bot may open positions "
              "again on its next cycle; exits were never stopped.")
        return 0

    if args.install_service or args.uninstall_service or args.service_status:
        from tbot.ops import service

        if args.service_status:
            st = service.status()
            print("auto-restart service")
            for k, v in st.items():
                print(f"  {k:<12} {v}")
            if not st.get("installed"):
                print("\n  install with: tbot --install-service")
            return 0
        if args.uninstall_service:
            print("removed" if service.uninstall() else "not installed")
            return 0
        # launchd does not read a shell profile, so anything the bot needs
        # must travel in the job definition itself.
        path = service.install(port=args.port, env={
            k: v for k, v in os.environ.items()
            if k.startswith("TBOT_") or k.startswith("ALPACA_")
            or k.startswith("OPENROUTER_") or k.startswith("SUPABASE_")
        })
        print(f"installed {path}")
        print("  starts at login, restarts after any crash, throttled to 30s")
        return 0

    # One bot per data directory, taken before `build()` opens the ledger.
    #
    # `ops/instance_lock.py` is 696 lines with 36 tests, including
    # `test_two_bots_on_one_data_dir_both_replayed_the_ledger_and_both_traded`,
    # and `acquire_for_process` spells out the exact call this line should be.
    # Nothing called it. Proved live on 2026-09-14 while the launchd job traded
    # with `dry_run` false: no `tbot.lock` existed, and `/api/resilience`
    # reported the directory as `"free" -- no process holds this data
    # directory`. The one panel built to answer "is a second bot about to
    # start" was asserting that nobody was running, unconditionally, with zero
    # preconditions.
    #
    # Three ways to a second process and all three exist here: launchd's
    # `KeepAlive` restarting over a predecessor still draining, an operator's
    # `tbot --serve --port 8788`, and a hand-run `--once --live`. Two processes
    # share one ledger, both `rebuild_portfolio`, both reconcile, and both
    # submit -- and the maps that refuse a duplicate order, `_by_key` and
    # `_unsettled`, are per-process memory.
    #
    # **Reporting paths do not take it.** `--status` and `--lab` read and print;
    # refusing them while the service runs would take away the operator's only
    # way to look at a live bot, which is a worse failure than the one this
    # guards. The waits differ for the same reason: a looping path is
    # launchd-restartable and waits out its predecessor's shutdown, a one-shot
    # is a person at a terminal who wants an answer now.
    trading_path = args.serve or args.once or not (args.status or args.lab)
    # `.env` before the lock's `load_config()`, as `build` now reads it before
    # its own. The lock was taken on the data directory the environment named
    # BEFORE `.env` was merged, and `build` then traded in the one `.env`
    # named: one directory locked, another written.
    load_dotenv()
    lock = None
    if trading_path:
        outcome = acquire_for_process(
            _lock_dir_for(load_config()),
            wait_s=LOCK_WAIT_S if (args.serve or not args.once) else 0.0)
        if outcome.lock is None:
            return outcome.exit_code
        lock = outcome.lock

    app = build(read_only=not trading_path)
    try:
        # `--once` is dry unless the operator says otherwise.
        #
        # It used to run at whatever `dry_run` the configuration held, and the
        # live bot reports `"dry_run": false` on /api/status -- so an operator
        # typing `tbot --once` to see what the bot would do placed real orders
        # instead: one cycle, straight into the market, with no flag in either
        # direction. This module's own header sets the standard ("safety
        # defaults, all of which must be turned off explicitly"), and a manual
        # one-shot is where it matters most.
        #
        # The looping paths are untouched: they are the service, and the
        # configuration is where that decision belongs. `--dry-run` still
        # forces them dry for an invocation.
        force_dry = args.dry_run or (args.once and not args.live)
        if force_dry and not app.engine.dry_run:
            log.warning(
                "dry run forced for this invocation (%s): the cycle evaluates "
                "and records, and places nothing",
                "--dry-run" if args.dry_run
                else "--once places nothing unless --live is given")
        if force_dry:
            # Both, so the dashboard and `--status` cannot report a live desk
            # while the engine is dry. Stale or wrong state must be visible.
            app.engine.dry_run = True
            app.config["dry_run"] = True

        if args.status:
            _print_status(app)
            return 0
        if args.lab:
            _print_lab(app)
            return 0
        if args.once:
            app.run_once()
            return 0
        if args.serve:
            return _serve(app, port=args.port, max_cycles=args.cycles)
        _run_loop(app, max_cycles=args.cycles)
        return 0
    finally:
        app.close()
        if lock is not None:
            lock.release()


WATCHDOG_CHECK_S = 30.0
"""How often the observer asks whether the loop has stalled."""

_WATCHDOG_POLL_S = 1.0
"""How often that observer wakes to notice a shutdown.

Split from the check interval so a stop is acted on in about a second rather
than up to thirty. The thread is a daemon, but one that outlives the process's
decision to end by half a minute is one that can still force a loop restart
after the operator has asked to stop.
"""


STALL_EXIT_CODE = 75
"""The exit status of a process the watchdog ended because its loop hung.

EX_TEMPFAIL. Non-zero on purpose: the service's KeepAlive is
``{SuccessfulExit: false}``, so launchd relaunches exactly the exits that are
not zero, and the relaunched process reconciles with the venue before it
decides anything.
"""

HUNG_GRACE_MULTIPLE = 2.0
"""How many further watchdog timeouts a loop gets, once, after a restart is
asked, before ``_watch`` treats it as truly hung and exits the process.

Measured live 2026-09-23: a restart was asked at 303s idle (``loop stalled for
303s; forcing a restart``), and the cycle went on logging real HTTP progress
-- globenewswire, bing, stocktwits, ... benzinga, then "mirrored 6 local rows"
-- before finishing and restarting normally 335s after the ask. A single
further ``timeout_s`` (the grace this used to give, 300s at the default) would
have force-exited that process about 5 seconds before it returned on its own:
a slow-but-alive cycle killed by a margin the size of one polling interval.
Doubling the grace still bounds a real hang -- it exits later, not never --
while giving a cycle that is merely slow the room the live log shows it can
need. It scales with ``watchdog_timeout_s`` (see there), so a slower cadence
gets a proportionally wider grace too.
"""


def _exit_hung(idle_s: float) -> None:
    """End a process whose trading loop is hung inside a cycle.

    ``os._exit``, not ``sys.exit``: this runs on the watch thread, and the
    thread that would have to unwind is the one that is stuck. Nothing is
    closed and nothing is flushed through a lock the hung thread may hold --
    the ledger is written as orders happen, and the replacement reconciles.
    """
    try:
        sys.stderr.write(
            f"tbot: trading loop hung for {idle_s:.0f}s and did not answer a "
            f"forced restart; exiting {STALL_EXIT_CODE} so the service manager "
            f"relaunches it and the new process reconciles first\n")
        sys.stderr.flush()
    except Exception:           # pragma: no cover - nothing may stop the exit
        pass
    os._exit(STALL_EXIT_CODE)


def _watch(app: Application) -> threading.Thread:
    """Observe the loop from outside it, which is the only place a stall shows.

    A stuck cycle raises nothing -- a hung read with no timeout, a deadlock, a
    library spinning on its own retry -- so no handler fires and the only
    evidence is a heartbeat that stops advancing. Without this the process sits
    there looking healthy and trading nothing.

    This used to be defined inside ``_serve``, so it existed on exactly one of
    the four ways the bot can be started. ``tbot`` and ``tbot --cycles N`` ran
    with no observer at all.

    **Two remedies, in order.** First the restart flag, which a loop that is
    merely slow or whose cycles raise acts on between cycles. But the flag is
    read only between cycles, and ``Supervisor.supervise`` calls ``run`` on the
    same thread -- so a cycle that never returns (the hung read, the deadlock
    this exists for) never reads it, and the process sat there trading nothing,
    logging "forcing a restart" every thirty seconds. So when ``HUNG_GRACE_
    MULTIPLE`` further timeouts pass after the request with neither a beat nor
    a loop iteration, the loop is hung, and the process exits non-zero:
    launchd's KeepAlive relaunches it, and the new process reconciles with the
    venue before any decision. A process that cannot run is worse than one
    that restarts -- but a single timeout's grace proved too tight against a
    real, merely-slow cycle; see ``HUNG_GRACE_MULTIPLE``.

    **It never beats the watchdog itself.** It used to, "so it fires once", and
    that reset the heartbeat the dashboard reads -- a hung loop showed a fresh
    heartbeat for part of every window. Firing once is now remembered here.
    """
    def watch() -> None:
        waited = 0.0
        asked_at_beats: int | None = None   # the episode a restart was asked in
        turned = (0, time.monotonic())      # last loop iteration seen, and when
        while not app._stop:
            time.sleep(_WATCHDOG_POLL_S)
            waited += _WATCHDOG_POLL_S
            if waited < WATCHDOG_CHECK_S:
                continue
            waited = 0.0
            wd = app.watchdog
            if not wd.expired():
                asked_at_beats = None
                continue
            now = time.monotonic()
            iterations = int(getattr(app, "_iterations", 0))
            if iterations != turned[0]:
                turned = (iterations, now)
            if asked_at_beats is None or wd.beats != asked_at_beats:
                log.error("loop stalled for %.0fs; forcing a restart",
                          wd.idle_s)
                asked_at_beats = wd.beats
                turned = (iterations, now)
                app.request_stop_loop()
                continue
            if app._stop or now - turned[1] <= wd.timeout_s * HUNG_GRACE_MULTIPLE:
                continue
            # A restart was asked, and `HUNG_GRACE_MULTIPLE` timeouts have
            # passed since with neither a beat nor a loop iteration: the cycle
            # is hung inside itself and no flag will ever reach it.
            _exit_hung(wd.idle_s)
            return

    thread = threading.Thread(target=watch, daemon=True, name="tbot-watchdog")
    thread.start()
    return thread


def _supervised(app: Application, *, max_cycles: int | None) -> Supervisor:
    """The supervisor every looping path shares.

    One construction, because the plain loop and the served loop had drifted:
    only the served one was supervised or watched, and "a clean exit is a
    failure" applies to both.
    """
    def on_restart(record: Restart) -> None:
        # Restarting is only safe because the engine reconciles with the venue
        # before its first decision. Clearing the flag forces that to happen
        # again, so a crash between placing an order and recording it cannot
        # become a second position. A duplicate costs money; being down does not.
        app.engine.reconciled = False
        app.restarts.append(record)
        if app.dashboard is not None:
            app.dashboard.restarts = app.restarts
        log.warning("recovered: %s", record.describe())

    def run() -> None:
        # Counted across restarts rather than per call. `--cycles 5` means five
        # cycles, and a restart in the middle used to hand the loop a fresh
        # budget of five.
        remaining = (None if max_cycles is None
                     else max(0, max_cycles - app.engine.cycles))
        app.run(max_cycles=remaining)
        if max_cycles is not None and app.engine.cycles >= max_cycles:
            # A finite run that reached its count is the outcome the operator
            # asked for, so it is a stop rather than the silent return the
            # supervisor exists to catch. Without this the supervisor read it
            # as a clean exit and restarted the loop for ever.
            app.request_stop()

    supervisor = Supervisor(run=run, watchdog=app.watchdog,
                            on_restart=on_restart)
    app.supervisor = supervisor
    prior = app.resume()
    if prior:
        log.info("resuming after a previous run: %d cycles, %d restarts",
                 prior.get("cycles", 0), prior.get("restarts", 0))
        # A checkpoint existing at boot means THIS process itself followed
        # an earlier one -- a process restart, not the loop-level kind
        # `on_restart` above records. `save_checkpoint`'s own "restarts" was
        # `len(self.restarts)`, counted fresh in every new process's memory,
        # so a fresh process always wrote `restarts: 0` again however many
        # times launchd had already relaunched it, and `/api/resilience`
        # (`"restarts": len(state.restarts)`) reported a bot that had never
        # restarted on every single boot after the first. `dashboard.restarts`
        # already has exactly one reader and one writer (`on_restart` above);
        # this is the second writer that was missing, not a new surface.
        app.restarts.append(Restart(
            at=dt.datetime.now(dt.UTC), attempt=len(app.restarts) + 1,
            reason="process restart (checkpoint found at boot)",
            backoff_s=0.0))
        if app.dashboard is not None:
            app.dashboard.restarts = app.restarts
    return supervisor


def _run_loop(app: Application, *, max_cycles: int | None) -> None:
    """The plain trading loop: supervised and watched, with no dashboard."""
    supervisor = _supervised(app, max_cycles=max_cycles)
    _watch(app)
    supervisor.supervise()


SERVE_STOP_JOIN_S = 15.0
"""How long a served process waits for the loop to finish its cycle on a stop.

Inside launchd's default twenty-second ``ExitTimeOut`` (the plist sets none),
after which SIGTERM becomes SIGKILL. The wait between cycles is interruptible,
so this is spent on a cycle that is actually running, **or on a Sell-lane pass in
the idle gap** (N16, 20 Nov 2026: a pass is not interruptible, typical 5 to 7 s and
worst about 16 s, so a stop that arrives during one can reach this timeout; the next
boot reconciles with the venue before any decision).
"""


def _port_free(host: str, port: int) -> bool:
    """Whether ``(host, port)`` can be bound right now. Never raises.

    A plain bind-and-release, not a connection attempt: a connect probe
    cannot tell "nothing is listening" from "something is listening but not
    accepting yet", and the second is exactly the state a predecessor mid-way
    through startup would be in. Binding is the same check ``uvicorn`` itself
    is about to make -- including ``SO_REUSEADDR``, which uvicorn's own
    ``Config.bind_socket`` sets before it binds. Without it, this probe reads
    the routine post-restart TIME_WAIT state left by a just-closed dashboard
    connection as "held by another process": nothing is listening, the prior
    process is fully gone, and uvicorn's own bind (with ``SO_REUSEADDR``)
    would succeed immediately, but a plain bind fails until TIME_WAIT clears
    (~2*MSL, tens of seconds). That refused a legitimate restart of the live
    launchd service on every redeploy that followed recent dashboard traffic
    -- see test_port_free_does_not_report_a_time_wait_port_as_held.
    """
    import socket

    probe = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    probe.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    try:
        probe.bind((host, port))
        return True
    except OSError:
        return False
    finally:
        probe.close()


def _serve(app: Application, *, port: int, max_cycles: int | None) -> int:
    """Run the trading loop and the dashboard together. Returns the exit code.

    The loop runs in a background thread and the web server in the foreground.
    They share only the dashboard state, and the server can never call into the
    engine, so a stalled request cannot delay a cycle.

    **The stop reaches the loop, and the loop's end reaches the server.**

    *SIGTERM* is how launchd stops the service. The loop is a worker thread, so
    ``run`` installed no handler, and uvicorn 0.53's ``capture_signals``
    restores the handler it found -- the default -- and re-raises the signal
    after its own shutdown: the process died with status 143 wherever the
    trading thread was, before ``main``'s ``finally``. ``close()`` never ran,
    and ``request_stop``'s promise, "finish the current cycle, then exit. Never
    mid-order", was never kept. Ours is installed first, so it is the one
    uvicorn restores and re-raises into: the loop is told to stop, the server
    to exit, and the worker is joined before ``close``.

    The exit status stays non-zero -- 128 + the signal -- so launchd treats a
    stop exactly as it did before (KeepAlive is ``SuccessfulExit: false``);
    only the order of events changes.

    *A finite run* (``--serve --cycles N``) stopped its loop and left uvicorn
    serving for ever, holding the instance lock. The worker now tells the
    server to exit whenever the supervisor returns.
    """
    import uvicorn

    from tbot.web.api import create_app

    host = str(app.config.get("bind_host", "127.0.0.1"))

    # Checked BEFORE the trading loop's worker thread is ever started. It
    # used to be the other order: `worker.start()` ran the loop first and
    # `server.run()` discovered the port was already held second, so a
    # blue-green instance colliding with a stray local server on the same
    # port traded, unsupervised by any dashboard, for however long it took
    # uvicorn to give up and this function's `finally` to stop the worker.
    # A preflight bind-and-release is a race (the port could still be taken
    # a moment later, which `if not server.started` below still catches) but
    # it closes the common, deterministic case: the port is already held
    # right now, at the moment this process starts.
    if not _port_free(host, port):
        message = (f"port {port} is already held by another process; the "
                  f"dashboard cannot bind, so the trading loop is never "
                  f"started -- an unsupervised loop is worse than a delayed "
                  f"restart. Exiting so launchd retries.")
        log.error("%s", message)
        if app.notifier is not None:
            app.notifier.notify(message, level="error")
        return 3

    if app.dashboard is not None:
        app.dashboard.watchdog = app.watchdog
    supervisor = _supervised(app, max_cycles=max_cycles)

    server = uvicorn.Server(uvicorn.Config(
        create_app(app.dashboard), host=host, port=port, log_level="warning"))
    stopped_by: list[int] = []

    def on_signal(signum, _frame) -> None:
        stopped_by.append(int(signum))
        app.request_stop()
        server.should_exit = True

    if threading.current_thread() is threading.main_thread():
        for sig in (signal.SIGINT, signal.SIGTERM):
            signal.signal(sig, on_signal)

    def loop() -> None:
        try:
            supervisor.supervise()
        finally:
            # The loop is over, asked to or not: a dashboard serving a bot
            # that is no longer trading is the stale page that looks fine.
            server.should_exit = True

    worker = threading.Thread(target=loop, daemon=True, name="tbot-loop")
    worker.start()
    _watch(app)

    log.info("command centre on http://%s:%d", host, port)
    try:
        server.run()
    finally:
        app.request_stop()
        worker.join(timeout=SERVE_STOP_JOIN_S)
        if worker.is_alive():
            log.error("the trading loop did not finish its cycle within %.0fs "
                      "of the stop; exiting anyway -- the venue reconcile on "
                      "the next start is what covers an order in flight",
                      SERVE_STOP_JOIN_S)
    if stopped_by:
        return 128 + stopped_by[0]
    if not server.started:
        # What `uvicorn.run` did and this must keep doing: a server that never
        # started (the port still held by a predecessor draining) exits 3, so
        # launchd relaunches it. Returning 0 here would be a "successful exit"
        # KeepAlive does not restart -- the bot down until someone noticed.
        return 3
    return 0


def _print_lab(app: Application) -> None:
    """The leaderboard, rebuilt from the journal on disk.

    Prints the readiness verdict on every row, including the books that have
    done nothing. A leaderboard that lists only the books with trades makes a
    book that never found a candidate look like a book that was never tried.
    """
    if app.lab is None:
        print("the strategy lab is disabled (TBOT_LAB_ENABLED=false)")
        return
    marks = {}
    snap = app.engine.last_snapshot
    if snap is not None:
        marks = {q.occ_symbol: q.mid for q in snap.quotes if q.mid is not None}
    print(app.lab.report(marks=marks))
    # `--lab` runs straight after `build`, before any cycle, so there is no
    # snapshot and `marks` is empty -- and `Portfolio.equity` values an
    # unmarked position at `avg_cost`. The leaderboard's equity then showed no
    # unrealised P&L for any open position, as though it were marked. Unknown
    # is not a number: say which positions it is true of.
    unmarked = [(book.spec.book_id, p.occ_symbol)
                for book in app.lab.books
                for p in book.portfolio.open_positions
                if p.occ_symbol not in marks]
    if unmarked:
        print(f"\n  NOTE: {len(unmarked)} open lab position(s) are unmarked -- "
              f"no chain has been read in this process -- so the equity above "
              f"values them at cost, with no unrealised P&L: "
              + ", ".join(f"{b} {occ}" for b, occ in unmarked))
    print(f"\n  journal            {len(app.lab.journal)} rows at "
          f"{Path(app.config['data_dir']) / 'lab_events.jsonl'}")
    for book in app.lab.books:
        held = book.portfolio.open_positions
        if held:
            print(f"  {book.spec.book_id:<9} holding " +
                  ", ".join(f"{p.occ_symbol} @ {p.avg_cost:.2f}" for p in held))


def _print_status(app: Application) -> None:
    cfg = app.config
    now = dt.datetime.now(dt.UTC)
    session = session_for(now.astimezone(ET).date())
    print("Trading-Bot status")
    print(f"  symbol            {cfg['symbol']}")
    # The float IN FORCE: the configured capital plus the operator's recorded
    # capital events. Printing the configured figure alone would say $1,000 on a
    # book that has had money added or taken out.
    try:
        in_force = float(app.engine.portfolio.float_amount)
    except Exception:                                # pragma: no cover - guard
        in_force = float(cfg["capital"])
    moved = ("" if abs(in_force - float(cfg["capital"])) < 0.005 else
             f"; configured capital ${cfg['capital']:,.0f} plus capital events "
             f"({CAPITAL_COMMAND} list)")
    print(f"  float             ${in_force:,.0f} ({cfg['account_type']}) "
          f"-- the only money that trades{moved}")
    print(f"  dry run           {cfg['dry_run']}")
    # The float split and the halt, near the top, because a halted desk whose
    # status reports its liquidity gate first is a status nobody reads to the
    # end. Guarded: a status print must never be the thing that fails.
    # Named `split`, not `state`. `state` is this module's name for the
    # DashboardState throughout, and `test_the_proposer_reads_only_fields_the_
    # dashboard_state_declares` walks the AST for every attribute read off a
    # local called `state` -- so a second meaning for the name here reads as the
    # proposer reaching for fields the dashboard does not declare, which is a
    # defect that has already cost this bot 26 consecutive live cycles.
    try:
        split = drawdown_state(app.engine.portfolio, cfg, {})
        record = (app.engine.drawdown_halt.record()
                  if app.engine.drawdown_halt is not None else None)
        print(f"  reserve           ${split.reserve:,.2f} swept out of the "
              f"float (ratchets up; never funds a loss)")
        print(f"  float equity      ${split.realised_float_equity:,.2f} "
              f"realised -- what every risk rule sizes off")
        if record is not None and record.halted and paper_loss_halts_off(cfg):
            print(f"  drawdown halt     OFF on paper: a halt file is armed ({record.armed_at}) "
                  f"and ignored; nothing is halted. It is obeyed again when "
                  f"paper_loss_halts_enabled is true")
        elif record is not None and record.halted:
            print(f"  DRAWDOWN HALT     armed {record.armed_at}. No position "
                  f"will be opened. Exits still run.")
            print(f"                    clear it with: {CLEAR_COMMAND}")
        elif paper_loss_halts_off(cfg):
            print(f"  drawdown halt     OFF on paper (a reading only): "
                  f"${split.distance_to_halt:,.2f} of further realised loss reaches the "
                  f"${split.halt_level:,.2f} level ({split.halt_fraction:.0%} of the float), "
                  f"and halts nothing")
        else:
            print(f"  drawdown halt     not armed: ${split.distance_to_halt:,.2f} "
                  f"of further realised loss reaches the "
                  f"${split.halt_level:,.2f} level "
                  f"({split.halt_fraction:.0%} of the float)")
    except Exception as exc:                          # pragma: no cover - guard
        print(f"  drawdown halt     could not be read: {type(exc).__name__}")
    # The second approval halt, on the same panel as the first. An operator who
    # can see one and not the other cannot tell why the desk is shut, and these
    # two have different remedies.
    try:
        streak = losing_streak(app.engine.portfolio, cfg)
        srec = (app.engine.consecutive_loss_halt.record()
                if app.engine.consecutive_loss_halt is not None else None)
        if srec is not None and srec.halted and paper_loss_halts_off(cfg):
            print(f"  losing streak     OFF on paper: a halt file is armed ({srec.armed_at}) and "
                  f"ignored; nothing is halted. It is obeyed again when "
                  f"paper_loss_halts_enabled is true")
        elif srec is not None and srec.halted:
            print(f"  STREAK HALT       armed {srec.armed_at}. No position "
                  f"will be opened. Exits still run.")
            print(f"                    clear it with: {STREAK_CLEAR_COMMAND}")
        elif paper_loss_halts_off(cfg):
            print(f"  losing streak     OFF on paper (a reading only): {len(streak.days)} of "
                  f"{streak.required} consecutive traded day(s) at or past "
                  f"{streak.fraction:.0%} of the float, and it halts nothing")
        else:
            print(f"  losing streak     not armed: {len(streak.days)} of "
                  f"{streak.required} consecutive traded day(s) at or past "
                  f"{streak.fraction:.0%} of the float "
                  f"(${streak.float_amount * streak.fraction:,.2f} a day)")
        if streak.days:
            # The days themselves, whether or not it is armed. "one day is not
            # two" is the live answer today and it is only readable if the one
            # day is on the page.
            for day in streak.days:
                print(f"                    {day.describe()}")
    except Exception as exc:                          # pragma: no cover - guard
        print(f"  losing streak     could not be read: {type(exc).__name__}")
    print(f"  max position      {cfg['max_position_fraction']:.0%}")
    print(f"  liquidity gate    premium >= ${cfg['min_premium']:.2f}, "
          f"spread <= {cfg['max_spread_fraction']:.0%}, OI >= {cfg['min_open_interest']}")
    print(f"  profit target     >= {cfg['target_friction_multiple']:.0f}x friction")
    print(f"  friction budget   {cfg['daily_friction_budget_fraction']:.1%} of capital "
          f"(${cfg['capital'] * cfg['daily_friction_budget_fraction']:,.0f}/day)")
    print(f"  storage           {cfg['sqlite_path']}")
    # The per-contract record, on the same panel as the database. A writer
    # whose output can only be seen by opening a Python session is most of the
    # way to a writer nobody reads, and this is the cheapest place to make the
    # rows visible. `inventory` never raises.
    try:
        if cfg.get("option_book_enabled", True):
            print(f"  {option_book_inventory(cfg.get('parquet_dir', '')).describe()}")
            print(f"                    |delta| "
                  f"{cfg.get('option_book_min_abs_delta', 0):.2f}"
                  f"-{cfg.get('option_book_max_abs_delta', 0):.2f}, "
                  f"dte<={cfg.get('option_book_max_dte', 0)} -> "
                  f"{cfg.get('parquet_dir', '')}")
        else:
            print("  option book       off (option_book_enabled=false); the "
                  "chain is parsed and discarded")
    except Exception as exc:                          # pragma: no cover - guard
        print(f"  option book       could not be read: {type(exc).__name__}")
    if session:
        print(f"  session today     {session.open:%H:%M}-{session.close:%H:%M} ET"
              f"{' (early close)' if session.is_early_close else ''}")
    else:
        print("  session today     market closed")
    # The recorded row beside the live calendar, so the writer's output is
    # visible without opening a Python session. The wording is deliberate: this
    # says the EXCHANGE's day is on file, and says nothing about whether the
    # bot was running -- `market_session` is not evidence of that and the next
    # reader will assume it is unless told here too.
    try:
        stored = (recorded_session(app.conn, now.astimezone(ET).date())
                  if app.conn is not None else None)
        if stored is not None:
            print(f"  exchange on file  {stored.describe()} "
                  f"-- the exchange's day, not the bot's")
        elif session:
            print("  exchange on file  not yet recorded for today")
    except Exception as exc:                          # pragma: no cover - guard
        print(f"  exchange on file  could not be read: {type(exc).__name__}")
    # The equity curve, from the ledger rather than from this process. Until
    # PRD T10 `account_snapshot` had a writer with no caller and 0 rows; a
    # writer with a caller and no reader is the same defect one step along, so
    # the rows are on the panel beside everything else the store holds.
    try:
        count, first, last = (account_curve(app.conn)
                              if app.conn is not None else (0, None, None))
        if last is not None:
            span = (f" since {first['as_of'][:16]}Z" if first is not None
                    and first is not last else "")
            print(f"  equity on file    {count} reading(s){span}; latest "
                  f"{last['as_of'][:16]}Z equity ${last['equity']:,.2f}, "
                  f"cash ${last['cash']:,.2f}, unrealised "
                  f"${last['unrealized_pnl']:,.2f}, friction today "
                  f"${last['friction_spent_today']:,.2f}")
        else:
            print("  equity on file    nothing recorded yet -- a cycle with a "
                  "position it cannot price writes no reading rather than a "
                  "guessed one")
    except Exception as exc:                          # pragma: no cover - guard
        print(f"  equity on file    could not be read: {type(exc).__name__}")
    print("\nSources")
    for spec in NEWS_SOURCES:
        state = "enabled " if spec.enabled else "disabled"
        note = f"  {spec.note}" if spec.note else ""
        print(f"  {state} {spec.name:<16}{note}")
    # Design §0/§2.1: Cboe, Nasdaq and Yahoo's option chains are gone, and
    # `webull_chain` is not one of `NEWS_SOURCES`'s `SourceSpec` rows -- it is
    # registered unconditionally (`_register_sources`) with no on/off `enabled`
    # flag of its own, since a host's arming decision now decides whether a
    # REAL reader was built, not whether the source exists. One line either
    # way, so `--status` never goes silent about the only option-chain source.
    #
    # N8: registration can no longer say whether this host is armed -- it is
    # unconditional either way (WO-C) -- so printing "enabled" off that check
    # reported "enabled" even on an unarmed host with no reader and no book.
    # `webull_chain_armed` is the host's actual arming decision, carried on
    # the instance from `build`; report armed/unarmed off THAT, and keep
    # "MISSING" only for the case registration itself failed, which would be
    # a different and worse fact than being unarmed.
    #
    # `getattr` rather than `app.registry`/`app.webull_chain_armed` directly:
    # a report that fails is worse than one that is silent about a field this
    # Application does not carry, and test_the_status_line_is_actually_printed
    # builds a minimal stub `Application` with neither attribute set, to prove
    # `inventory` is reached without needing the whole app running.
    registry = getattr(app, "registry", None)
    webull_registered = (registry is not None
                         and WEBULL_CHAIN_SOURCE_NAME in registry.sources)
    if not webull_registered:
        state = "MISSING "
    elif getattr(app, "webull_chain_armed", False):
        state = "armed   "
    else:
        state = "unarmed "
    note = ("  the only option-chain source; Cboe/Nasdaq/Yahoo removed "
            "(design 2026-09-27)")
    print(f"  {state} {WEBULL_CHAIN_SOURCE_NAME:<16}{note}")
    # What health actually did, from the store rather than from this process's
    # memory, which is empty in a `--status` run that has not polled anything.
    # Before this, an outage left no trace once it recovered.
    try:
        events = outages(app.conn, limit=10) if app.conn is not None else []
        if events:
            print("\nSource health, most recent change first")
            for e in events:
                since = (f", last worked {e['last_success']:%Y-%m-%d %H:%M}Z"
                         if e["last_success"] else ", never seen working")
                why = f" -- {e['detail']}" if e["detail"] else ""
                print(f"  {e['at']:%Y-%m-%d %H:%M}Z  {e['source']:<16}"
                      f"{e['previous'] or 'first observation'} -> "
                      f"{e['status']}{since}{why}")
        else:
            print("\nSource health     no change recorded yet")
    except Exception as exc:                          # pragma: no cover - guard
        print(f"\nSource health     could not be read: {type(exc).__name__}")
    # Why the ladder stands where it does, from the store (IS-2). Eastern, not
    # the Z form above: this is read by a person deciding whether the desk was
    # shut, and 14:00Z printed under no label reads as 14:00.
    try:
        on = bool(cfg.get("capability_events_enabled", False))
        print(f"\ncapability events: {'ON' if on else 'OFF'}"
              + ("" if on else "  (not being recorded; set "
                 "TBOT_CAPABILITY_EVENTS_ENABLED=true and restart to arm)"))
        levels = (capability_events(app.conn, limit=10)
                  if app.conn is not None else [])
        if levels:
            print("Capability level, most recent change first")
            for e in levels:
                print(f"  {e['at'].astimezone(ET):%a %d %b %H:%M:%S} ET  "
                      f"{e['level']}  {e['reason']}")
            age = max(0, int((now - levels[0]["at"]).total_seconds())) // 60
            how_old = (f"{age // 60} h {age % 60} min" if age >= 60
                       else f"{age} min")
            print(f"  newest row is {how_old} old. A level holds until the "
                  f"next row; a stopped process writes nothing.")
        else:
            print("  no level change recorded yet")
    except Exception as exc:                          # pragma: no cover - guard
        print(f"capability events could not be read: {type(exc).__name__}")


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
