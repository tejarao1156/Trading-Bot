"""Read-only HTTP API for the command centre.

Read-only on purpose. The dashboard observes; it cannot place, cancel or modify
anything. A trading system whose interface can act on it has two ways to trade,
and only one of them goes through the risk engine.

The API is also a separate process from the bot. If it dies the bot is
unaffected, and if the bot dies the API reports exactly that rather than serving
its last known state as though it were current.
"""

from __future__ import annotations

import contextlib
import datetime as dt
import logging
import math
import re
import sqlite3
import threading
from collections.abc import Collection, Mapping, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from types import MappingProxyType
from typing import Annotated, Any

from fastapi import FastAPI, Query
from fastapi.responses import FileResponse, JSONResponse, PlainTextResponse
from fastapi.staticfiles import StaticFiles

from tbot.agents.panel import DIRECTIONAL_PRIOR  # noqa: F401  (re-exported for tests)
from tbot.broker.base import VENUE_UNKNOWN, Protection, ProtectionState
from tbot.broker.webull import _BALANCE_REFRESH_S, PROTECTIVE_ORDERS_KEY, protective_orders_armed
from tbot.compute.confidence import BANDS, TradeableBand, assess_data, explain
from tbot.compute.contracts import _row as _contract_row
from tbot.compute.contracts import forward_table, week_table
from tbot.compute.decision import (
    ACT_THRESHOLD,
    _flow_factor,
    flow_baselines,
    rank_contracts,
    tenor_bucket,
)
from tbot.compute.flow import compute_flow, interval_flow
from tbot.compute.freshmark import refusal_reason
from tbot.compute.gex import compute_gex, gamma_profile, zero_gamma_level
from tbot.compute.polarity import direction_for_cluster
from tbot.compute.timeto import expiry_moment, market_date
from tbot.compute.watchlist import MIN_SAMPLE, Trigger
from tbot.config import DEFAULTS, PAPER, paper_loss_halts_off, paper_r7_off
from tbot.data.chain import ChainSnapshot, OptionQuote
from tbot.data.events import (
    Timing,
    classify_timing,
    earnings_blackout_mode,
    is_in_event_window,
    upcoming_events,
)
from tbot.data.held_read import HELD_REFUSED_WORDS
from tbot.data.news import (
    DEFAULT_HALF_LIFE_S,
    HALF_LIFE_S,
    TIER1,
    NewsCluster,
    score_cluster,
)
from tbot.engine import CycleResult
from tbot.learning.money_confidence import money_confidence
from tbot.learning.postmortem import (
    COMPLETE as PM_COMPLETE,
)
from tbot.learning.postmortem import (
    METHOD_VERSION as PM_METHOD,
)
from tbot.learning.postmortem import (
    PARTIAL as PM_PARTIAL,
)
from tbot.learning.postmortem import (
    UNAVAILABLE as PM_UNAVAILABLE,
)
from tbot.learning.postmortem import (
    UNEXPLAINED_P90_USD,
    PostMortem,
    aggregate,
    bundles,
    trip_keys,
)
from tbot.learning.postmortem import (
    reading as pm_reading,
)
from tbot.market_calendar import (
    ET,
    age_at_least_s,
    is_trading_day,
    market_seconds_between,
    session_for,
)
from tbot.ops import instance_lock
from tbot.ops.health import SourceRegistry
from tbot.paper_trading.compute.long_term import (
    profile_from_config as long_term_profile_from_config,
)
from tbot.paper_trading.risk.long_term_exits import profit_floor_prices
from tbot.research.pnl_summary import clustered_se
from tbot.risk.cost_gate import cost_gate
from tbot.risk.drawdown import CLEAR_COMMAND, float_state
from tbot.risk.exits import (
    EDGE_TOLERANCE,
    ExitRules,
    event_aware_rules,
    quick_profit_target,
    trading_hours_between,
)
from tbot.risk.losing_streak import (
    CLEAR_COMMAND as STREAK_CLEAR_COMMAND,
)
from tbot.risk.losing_streak import (
    losing_streak,
)
from tbot.risk.portfolio import Portfolio, affordable_cap, per_contract_ceiling
from tbot.risk.r17_report import SAME_DAY_SCOPE, next_report_sentence, same_day_scope_words
from tbot.risk.rules import passes_liquidity
from tbot.shadow_learning.research.lab_heartbeat import sentence as lab_sentence
from tbot.storage.capital import capital_timeline, load_capital_events
from tbot.storage.db import write_lock
from tbot.storage.ledger_join import (
    RECORDED,
    SIMULATED_VENUES,
    join_round_trips,
    tier_of,
)
from tbot.storage.post_exit_trace import trace_for as post_exit_trace_for
from tbot.storage.postmortem import read_postmortems
from tbot.storage.roundtrips import (
    order_details,
    pnl_summary,
    read_round_trips,
    strategy_window_counts,
)
from tbot.storage.trades import fill_residuals, residual_summary
from tbot.web.api_namespace import add_namespaced_aliases
from tbot.web.buystate import (
    CONSIDERED,
    ORDER,
    buy_state,
    index_signals,
)
from tbot.web.prior_close import drive_prior_close_fields

log = logging.getLogger(__name__)

__all__ = ["FEATURES", "CycleView", "DashboardState", "VenueStatus", "WatchReading",
           "WatchedQuote", "create_app"]

_STATIC = Path(__file__).parent / "static"

Limit = Annotated[int, Query(ge=1, le=5000)]
"""Every ``?limit=`` this API takes: a positive count, bounded.

Unbounded, ``limit=0`` sliced ``[-0:]`` and returned the whole retained history
instead of nothing, and a negative limit dropped the OLDEST rows from a slice
that was meant to keep the newest (BLIND-RUN-BCD-W5, survivor 66). No page
caller sends either; a request that does gets a 422 rather than a surprising
answer. ``Annotated`` so the handlers keep plain integer defaults and remain
callable as functions -- ``news_to_trade`` calls ``news(limit=24, ...)``.
"""

WindowHours = Annotated[float, Query(gt=0, le=24 * 365, allow_inf_nan=False)]
"""A look-back window in hours: finite, positive, and at most a year.

``/api/news?max_age_h=`` was an unbounded float: ``inf``, ``nan`` and ``1e400``
(which parses to ``inf``) overflowed ``dt.timedelta`` and answered 500. A
request outside the bound is a 422, like ``Limit``.
"""

_SECURITY_HEADERS = {
    "X-Content-Type-Options": "nosniff",
    "X-Frame-Options": "DENY",
    "Referrer-Policy": "no-referrer",
}
_PAGE_POLICY = (
    "default-src 'none'; script-src 'unsafe-inline'; style-src 'unsafe-inline'; "
    "connect-src 'self'; base-uri 'none'; form-action 'none'; "
    "frame-ancestors 'none'")
"""What the dashboard page is, as a policy: ``index.html`` is one inline
``<script>`` and one inline ``<style>`` (253 elements carry ``style=""``) with a
single same-origin ``fetch``, no external resource and no form. So the only
sources named are ``'unsafe-inline'`` for script and style and ``'self'`` for
connections; ``default-src 'none'`` withholds everything else and
``connect-src 'self'`` is what stops an injected script posting data elsewhere.
``tests/test_every_response_carries_the_security_headers.py`` reads the page
and fails if it starts to need something this refuses -- a browser would
silently blank it instead."""
_DOCS_POLICY = "base-uri 'none'; form-action 'none'; frame-ancestors 'none'"
"""FastAPI's generated docs pages load Swagger UI / ReDoc from a CDN, so they
get the framing and form directives and no fetch directives."""


class _SecurityHeaders:
    """Adds the response headers above to every HTTP response.

    Pure ASGI, not ``BaseHTTPMiddleware``: no per-request task group on a page
    that polls 39 endpoints, and no second code path for a client that hangs up.
    A header a handler already set is left alone. No Host allow-list on
    purpose: the quick tunnel's hostname changes on every start and cloudflared
    forwards it, so a list would turn the dashboard dark.
    """

    def __init__(self, app, docs_paths: frozenset[str] = frozenset()):
        self.app = app
        self.docs_paths = docs_paths
        self._page = self._encode(_PAGE_POLICY)
        self._docs = self._encode(_DOCS_POLICY)

    @staticmethod
    def _encode(policy: str) -> list[tuple[bytes, bytes]]:
        merged = {**_SECURITY_HEADERS, "Content-Security-Policy": policy}
        return [(k.lower().encode(), v.encode()) for k, v in merged.items()]

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        wanted = self._docs if scope.get("path") in self.docs_paths else self._page

        async def send_hardened(message):
            if message["type"] == "http.response.start":
                headers = list(message.get("headers") or [])
                present = {name.lower() for name, _ in headers}
                message["headers"] = headers + [
                    (k, v) for k, v in wanted if k not in present]
            await send(message)

        await self.app(scope, receive, send_hardened)


_STALE_AFTER_S = 180.0

PROTECTION_READING_MAX_AGE_S = 300.0
"""How old a standing-sell reading may be before this page stops calling it one.

A :class:`~tbot.broker.base.Protection` is "a reading, not a record": it says
what the venue reported at ``read_at`` and nothing about now. The loop takes one
per cycle and a cycle is budgeted at 60 seconds, so five minutes is several
missed publishes rather than a slow afternoon -- the same reasoning, and the
same number, as the venue check the page already ages at
``WEBULL_CHECK_STALE_S``.

Past it a row keeps the venue's last word and loses ``confirmed``, and the page
prints it as *not confirmed* rather than as fact. That direction matters: a
WORKING reading twenty minutes old rendered as "protected" asserts that this
position has an exit, which is precisely the dashboard that "looks fine while
the feed is dead" -- and in this one case what it would be hiding is that
nothing at the venue will close the position if this process stops.

Served in the payload as ``max_age_s`` so the page does not hold a second copy
of the number. The staleness itself is decided here, once, and the page renders
the answer: a second implementation of a decision is a second decision, and this
dashboard has already shipped one of those.

It is a FLOOR, scaled by the configured cadence -- see :func:`_cycle_seconds`.
"""


def _cycle_seconds(config: Mapping[str, Any] | None) -> float:
    """The loop's configured cadence, the unit every staleness bound here is in.

    ``_STALE_AFTER_S`` and :data:`PROTECTION_READING_MAX_AGE_S` were bare
    constants sized for the 60-second default (BLIND-RUN-BCD-W5, survivor 9).
    ``cycle_seconds`` is configurable, and at 600 seconds a heartbeat 300
    seconds old is one on schedule -- so the dashboard reported a healthy bot as
    not running between every pair of cycles and turned every protected row red,
    and red that fires on purpose is red the operator stops reading. The engine
    already calls the fixed-constant pattern "a trap" and scales its own venue
    reading by five cycles (``Engine._venue_reading_max_age``).

    An unreadable or non-positive value falls back to the 60-second default:
    that only ever keeps the bounds at the floors they had before.
    """
    try:
        value = float((config or {}).get("cycle_seconds", 60))
    except (TypeError, ValueError):
        return 60.0
    return value if math.isfinite(value) and value > 0 else 60.0


def _strategy_tiers_payload(state: Any) -> dict[str, Any] | None:
    """The ``strategy_tiers`` object ``/api/status`` serves, or ``None`` before the first publish.

    LEARNING-LOOP T3.5, R3a-F4. The tiers are what the last cycle re-read from the live
    settings (``Application._publish_live_tiers``), not the boot copy in ``config``. ``None``
    means no cycle has published one, and the page reads that as unknown, never as ``paper``.
    The dict is copied, so a request never sees the loop thread rewrite it. Display only.
    """
    tiers = getattr(state, "live_tiers", None)
    if not isinstance(tiers, dict):
        return None
    at = getattr(state, "live_tiers_at", None)
    return {"tiers": {str(k): str(v) for k, v in tiers.items()},
            "as_of": at.isoformat() if isinstance(at, dt.datetime) else None,
            # P3-2: a stamp ahead of this clock is an unknown age, never a negative one.
            "age_s": _unsigned_age_s(_age(at)) if isinstance(at, dt.datetime) else None,
            "since": {str(k): v.isoformat()
                      for k, v in (getattr(state, "live_tiers_since", None) or {}).items()
                      if isinstance(v, dt.datetime)},
            "last_paper_at": {str(k): v.isoformat()
                              for k, v in (getattr(state, "live_tiers_last_paper", None)
                                           or {}).items()
                              if isinstance(v, dt.datetime)},
            "source": ("the tier the engine would apply now: the live settings, or its fallback "
                       "(last local copy or boot copy) when they cannot be read")}


def _cadence_payload(state: Any) -> dict[str, Any] | None:
    """The ``cadence`` object ``/api/status`` serves, or ``None`` with no monitor.

    ``None`` means this process was built without the guard (a hand-made state), and
    the page then draws nothing about it. A monitor that raises is not allowed to
    take the route with it, and is not allowed to read as calm either: it is served
    as ``unknown`` with a sentence, which the page draws as a warning. Display only.
    """
    monitor = getattr(state, "cadence", None)
    if monitor is None:
        return None
    try:
        portfolio = getattr(state, "portfolio", None)
        held = None
        if portfolio is not None:
            held = sum(1 for p in (getattr(portfolio, "open_positions", None) or ())
                       if getattr(p, "quantity", 0))
        return monitor.snapshot(open_positions=held).as_json()
    except Exception:
        log.exception("the cadence snapshot could not be built")
        return {"state": "unknown", "in_session": None,
                "message": ("the bot's cycle cadence could not be read, so this page "
                            "cannot say whether the loop is running on time"),
                "power": {"state": "unknown"}, "last_gap": None}


def _liveness_bound_s(config: Mapping[str, Any] | None) -> float:
    """How old the heartbeat may be before the bot reads as not running."""
    return max(_STALE_AFTER_S, 3.0 * _cycle_seconds(config))


def _protection_max_age_s(config: Mapping[str, Any] | None) -> float:
    """How old a standing-sell reading may be before it stops being a fact."""
    return max(PROTECTION_READING_MAX_AGE_S, 5.0 * _cycle_seconds(config))

NORMAL_CYCLE_NOTES = (
    "inside the session-end flatten window",
    "signal desk: ",
    "signal desk (paper-only",
    # GA-B1 (21 Nov 2026): the notes the engine's producers write on every healthy cycle. The
    # same stems as ``tbot.engine.ROUTINE_CYCLE_NOTES``, in the same order (a test keeps the two
    # lists identical); each is read off its producer by
    # tests/test_a_normal_cycle_note_was_drawn_red.py.
    "no news cluster above the",
    "expiries read cheap only because of",
    "would have vetoed this",
    "long_term: proposed ",
    "long_term: not ordered, ",
    "long_term: no order, ",
    "long_term: no contract",
    # LONG-TERM-ENTRY-READ (wave 3, plan row 16): the four routine notes of the entry read and its one
    # re-send, in the same order as tbot.engine.ROUTINE_CYCLE_NOTES. Each is read off its producer by
    # tests/test_long_term_entry_read_notes.py. The fault text ENTRY READ FAILED: is NOT listed: red on purpose.
    "long_term: entry read gave nothing, priced off the chain row",
    "long_term: refused on the fresh quote",
    "long_term: re-send after a cancel with no fill",
    "long_term: re-send not sent",
    # LONG-TERM-PROFIT-FLOOR (fix round, 24 Nov 2026): the pause after a floor sale, in the same order as tbot.engine.ROUTINE_CYCLE_NOTES.
    "long_term: paused, a lot was sold by the profit floor",
    # LONG-TERM-STOP-COUNT (24 Nov 2026): the halt after N stops in a day and the pause after a stop, in the same order as the engine's list.
    "long_term: halted for the day, ",
    "long_term: paused, a lot was stopped out ",
)
"""Entries the engine records on ``CycleResult.errors`` that are not failures.

``Engine.tick`` has one list to record on, so declining to open inside the
session-end flatten window arrives beside genuine exceptions -- and that is the
exit rules working exactly as designed, on every cycle of the last twenty
minutes of every session. The cycle log painted all of it in ``var(--bad)``, so
the panel showed a red line every afternoon for a bot behaving correctly, and
red that fires on purpose is red the operator stops reading.

Matched on the engine's own wording rather than on a code, because the engine
has no code to give. If that sentence ever changes this stops matching and the
entry goes back to being reported as an error, which is the safe direction for
this to fail in: a real fault is never hidden by a stale pattern here.

The two ``"signal desk"`` patterns are the live signal desk's own
(:mod:`tbot.shadow_learning.compute.signal_desk`), and they are its two ROUTINE, every-cycle
shapes -- gated on paper or not -- of "here is what each of the five signals
read", "so a human watching the dashboard can see six opinions instead of one
silence" rather than a fault. Both carry the trailing colon-and-space or the
open paren deliberately, so neither matches the desk's own outright failure,
worded differently on purpose -- ``"signal desk crashed: ..."`` -- so that one
specific case still paints red: the desk no longer working at all is exactly
the kind of thing an operator should see, where a single signal misbehaving
(reported *inside* the routine note, by ``propose_signal_desk`` itself) is
the "working as designed" case this list exists for.
"""


NORMAL_CYCLE_PATTERNS = (
    r"^macd_rsi: (?:call|put) signal \S+: (?:no order|not ordered|proposed )",
)
"""Normal notes that need a pattern, not a substring (GA-B1, 21 Nov 2026). Identical to
``tbot.engine.ROUTINE_CYCLE_PATTERNS``, whose docstring says why: ``macd_rsi: <side> signal <key>: ...``
is the MACD/RSI proposer's routine account of a signal, and ``macd_rsi: <ExceptionName>: ...`` is a
fault."""


def _is_normal_cycle_note(entry: str) -> bool:
    return (any(pattern in entry for pattern in NORMAL_CYCLE_NOTES)
            or any(re.search(pattern, entry) for pattern in NORMAL_CYCLE_PATTERNS))

DERIVED = "DERIVED"
"""Placeholder state for a row that is read off the running system.

The registry asserted nothing about these rows and got them wrong anyway: it
reported the strategy lab as PLANNED with the evidence "no module in src/tbot"
while ``tbot.shadow_learning.research.lab`` imported, ``app.build`` attached a twelve-book board
to this very state object and ``/api/lab`` served it -- checked against the live
process on 2026-09-09 -- and it reported the LLM rotation as having "zero call
sites" while ``app._build_agents`` constructs a ``FreeFirstRouter`` on every
start. The one panel whose job is saying what is live was the panel that had
drifted furthest, so anything readable is now read rather than typed in.

A row carrying this state is replaced by ``_derived_feature_rows`` before it
reaches a client. It is a marker, never an answer.
"""

DOWN = "DOWN"
"""Built, wired, switched on in this process, and not working.

A fifth state because the four could not say it: LIVE is false, OFF would
claim somebody switched it off, and BUILDING would claim nothing calls it. A
mirror that is enabled and disconnected, or a lab whose cycle count stopped
moving, is none of those, and folding it into LIVE is how the panel reported a
dead subsystem as running (BLIND-RUN-BCD-W5, survivor 10).
"""

LAB_MISSED_CYCLES = 3
"""New chains the lab may skip before the panel stops calling it running."""

# What each feature actually is, for the operator who has to decide whether to
# trust it. Four states and nothing softer:
#
#   LIVE      the call path was traced from the entry point and the stage was
#             read on a live run
#   OFF       built and wired, and switched off in this process
#   BUILDING  the code exists and is tested, and nothing calls it
#   PLANNED   not built
#
# BUILDING is its own state because this repository's recurring defect is
# correct code that nothing calls: the reflection log had no writer, the
# calibrator had no caller and the LLM agent panel had zero call sites, and all
# three had passing unit tests. Collapsing that into LIVE is exactly the claim
# that kept costing sessions.
#
# OFF is its own state for the opposite reason. The agent layer with no
# OPENROUTER_API_KEY is a supported configuration -- the deterministic path is
# the floor and does not need a model -- and reporting that as BUILDING repeats
# the original error pointing the other way: "not switched on today" is not
# "not built".
#
# ``since`` is the date the state was last verified against a running system,
# not a launch date. The repository is two commits old and does not record when
# each stage first worked, so a launch date here would be invented. The live
# rows are the stage-by-stage verification in docs/PRD-feature-integration.md
# section 5 (2026-09-04 16:48 UTC); the unbuilt rows are its section 6. A
# derived row is verified at the moment it is served, so it carries the market's
# own date, which is Eastern.
FEATURES: list[tuple[str, str, str | None, str]] = [
    ("news ingestion", "LIVE", "2026-09-04",
     "stories are fetched, clustered and scored every check"),
    ("chain routing", "LIVE", "2026-09-04",
     "Webull is the only option-chain source; its quality is measured every check"),
    ("gamma exposure", "LIVE", "2026-09-04",
     "gamma by strike and the zero-gamma flip level, from the chain every check"),
    ("volatility", "LIVE", "2026-09-04",
     "each expiry bucket read rich or cheap against its own history"),
    ("watchlist", "LIVE", "2026-09-04",
     "each watch carries its binding constraint, decay and odds"),
    ("exits", "LIVE", "2026-09-04",
     "wired into Engine._run_exits and gated on may_close, time before price"),
    ("resilience", "LIVE", "2026-09-04",
     "capability ladder, watchdog and supervised restart, computed from live health"),
    ("dashboard", "LIVE", "2026-09-04",
     "read-only, separate process, every panel stamped with the age of its data"),
    ("LLM rotation", DERIVED, None, "read from the running process"),
    ("LLM agent panel", DERIVED, None, "read from the running process"),
    ("strategy lab", DERIVED, None, "read from the running process"),
    # Derived rather than written down, because whether the halt is armed is a
    # property of *this* process and not of the code: it is live against a
    # remote venue and inert against the in-process simulator, and both are
    # supported configurations. A hand-written "LIVE" here would be the same
    # claim that reported the strategy lab as PLANNED while it served books.
    ("venue halt", DERIVED, None, "read from the running process"),
    # The window, the threshold and the budget share are READ from the configuration
    # when the registry is served (``_fill_feature_text``), not typed: the text said
    # 09:46-09:58 for two weeks after the window ran to 15:30, and again after the
    # drive began at 09:31 (DRIVE-EARLY review, C3).
    ("opening drive", "LIVE", "2026-09-08",
     "fires {drive_window} on a {drive_move} move from the official open, capped at "
     "{drive_budget} of the desk's per-contract cap, graded on its own; measured evidence is "
     "n=57, 56.1%, t=1.58 -- not significant"),
    ("readiness gate", "LIVE", "2026-09-08",
     "seven conditions, Wilson bound widened for every configuration tried, "
     "breakeven from medians so outliers cannot lower their own bar"),
    # Derived from the mirror's own published status. It was a hand-written
    # LIVE, "24 tables mirrored", while the mirror reported 10 -- and on a host
    # with no credentials it is disabled.
    ("Postgres storage", DERIVED, None, "read from the running process"),
    ("refusal log", "LIVE", "2026-09-08",
     "every failing rule and every empty cycle written down, because on a day "
     "with no fills the refusals are the whole dataset; read back by "
     "/api/refusals rather than left in a table nobody opens"),
    # Restored from section 6 of docs/PRD-feature-integration.md, which the
    # registry cited as the source of its unbuilt rows while listing none of
    # them. A roadmap that only lists what works leaves the operator inferring
    # the gap from silence, which is the failure this panel exists to prevent.
    # DERIVED, not typed (EV-2): this row said PLANNED with a blocker
    # (Yahoo's cap on 5-minute history) that stopped applying once eight years
    # of one-minute bars were cached, and then BUILDING while the study and its
    # reader did not exist. Both were claims. It is now read off the file the study
    # writes (``_event_study_feature_row``): present and how old, or not produced yet.
    ("historical event study", DERIVED, None, "read from the file the study writes"),
]


def _drive_window(config: Mapping[str, Any] | None,
                  now: dt.datetime | None = None) -> dict[str, str] | None:
    """The opening drive's entry window, from the configuration the process runs with.

    The start is ``opening_drive_first_entry_min`` minutes after the OFFICIAL open and
    the end ``opening_drive_end_min`` after it (``shadow_learning.compute.opening_drive``'s own
    arithmetic), so a changed key is right. ``None`` when either value is not a real number or
    no session is found: an unreadable window is said to be unreadable, never replaced by a
    typed time.

    **The end never passes the minute the engine stops opening (D2 of the half-day rehearsal,
    25 Nov 2026).** The configured end is 360 minutes after the open, 15:30 on a full day, and on
    a 13:00 close that is 150 minutes after the bell: the label said "09:31-15:30 ET" for a drive
    that cannot fire after 12:38. The engine refuses every new position from the flatten window
    plus one cycle before the close (``too_late_to_open``: 12:39:00 on a 13:00 close, 15:39:00 on
    a full day, 15:29:00 on the eve of a Tesla report), so the end is the earlier of the two,
    taken from the same release-aware ``ExitRules`` the engine reads. DISPLAY ONLY: the engine's
    own gate was always right. A full day is unchanged (15:30 is before 15:39).
    """
    cfg = config or {}
    try:
        first, end = cfg.get("opening_drive_first_entry_min"), cfg.get("opening_drive_end_min")
    except AttributeError:
        return None
    for value in (first, end):
        if isinstance(value, bool) or not isinstance(value, int | float) \
                or not math.isfinite(value):
            return None
    if not 0 <= first < end:
        return None
    day = market_date(now or dt.datetime.now(dt.UTC))
    session = None
    for _ in range(10):
        session = session_for(day)
        if session is not None:
            break
        day -= dt.timedelta(days=1)
    if session is None:
        return None
    # ``opening_drive_end_min`` is a ceiling key, kept AS WRITTEN even when absurd (a
    # sign typo must refuse trades, not be replaced by a looser default), so 1e308 is
    # reachable through the environment: ``timedelta`` and the date arithmetic after it
    # raise OverflowError, which made /api/features and /api/opening_drive answer 500
    # instead of "a window this page could not read".
    try:
        start = (session.open + dt.timedelta(minutes=first)).astimezone(ET)
        stop = (session.open + dt.timedelta(minutes=end)).astimezone(ET)
        # The minute the engine stops opening, from its own rules: never a typed 12:39. A calendar or a
        # rule that cannot answer leaves the configured end as it was (a label is not worth a 500).
        stops_opening = _engine_stops_opening_at(cfg, session)
        if stops_opening is not None and stops_opening < stop:
            stop = stops_opening
        if stop <= start:
            return None
    except (OverflowError, ValueError):
        return None
    return {"start": f"{start:%H:%M}", "end": f"{stop:%H:%M}",
            "label": f"{start:%H:%M}-{stop:%H:%M} ET"}


def _engine_stops_opening_at(cfg: Mapping[str, Any], session: Any) -> dt.datetime | None:
    """The first instant ``tbot.risk.exits.too_late_to_open`` is True on ``session``'s day, in Eastern, or ``None``.

    The flatten window plus one cycle before the close, read from the release-aware rules the engine itself builds
    (``event_aware_rules``), with the cycle from the configuration (60 s when it is not a usable number). Display only; never raises.
    """
    try:
        seconds = cfg.get("cycle_seconds")
        usable = (isinstance(seconds, int | float) and not isinstance(seconds, bool)
                  and math.isfinite(seconds) and seconds > 0)
        rules = event_aware_rules(session.open, ExitRules(cycle_seconds=float(seconds)) if usable else ExitRules())
        lead = dt.timedelta(minutes=rules.close_before_end_min + rules.cycle_seconds / 60.0)
        return (session.close - lead).astimezone(ET)
    except Exception:
        log.exception("the drive window's end could not be read from the engine's own rules; the configured end stands")
        return None


def _fill_feature_text(why: str, config: Mapping[str, Any] | None) -> str:
    """Put the configuration's own drive numbers into a registry sentence.

    Each ``{drive_*}`` token becomes the value the process runs with, or a plain statement
    that it could not be read -- never a typed number.
    """
    if "{drive_" not in why:
        return why
    cfg = config or {}

    def number(key: str) -> float | None:
        value = cfg.get(key)
        return (float(value) if isinstance(value, int | float) and not isinstance(value, bool)
                and math.isfinite(value) else None)

    window = _drive_window(cfg)
    move, share = number("opening_drive_move_threshold"), number("opening_drive_budget_share")
    return (why
            .replace("{drive_window}", window["label"] if window
                     else "in a window this page could not read")
            .replace("{drive_move}", f"+/-{move * 100:.2f}%" if move is not None
                     else "threshold-sized (the threshold could not be read)")
            .replace("{drive_budget}", f"{share * 100:.0f}%" if share is not None
                     else "a share (not readable here)"))


_EMPTY: Mapping[str, Any] = MappingProxyType({})


@dataclass(frozen=True, slots=True)
class CycleView:
    """Everything one cycle published, frozen into one object.

    The dashboard used to read a cycle's parts one attribute at a time.
    ``app.py`` publishes them as four separate rebinds -- the cycle, the marks,
    the snapshot, the clusters -- so between the first and the last there is a
    window in which ``state.cycles[-1]`` describes cycle N while
    ``state.snapshot`` and ``state.clusters`` are still cycle N-1's. Around
    thirty read sites in this module sat inside that window, and the page fires
    fifteen separate requests per refresh, so a torn read is not one panel
    disagreeing with itself: it is two panels disagreeing with each other --
    ``/api/news`` reporting 309 clusters beside a ``/api/blockers`` that scored
    308 of them, ``/api/positions`` pricing this cycle's book against last
    cycle's marks.

    Nothing here is a copy of the market. It is a copy of the *bindings*: the
    same snapshot object, the same marks dict, held together so every handler
    in one request -- and every request served between two publishes -- answers
    from one cycle.

    Frozen, and the two mappings are wrapped in ``MappingProxyType``, because a
    read-only dashboard that can mutate the trading loop's marks dict is not
    read-only. That is house rule 7 enforced by construction rather than by
    convention.

    The view also says whether its parts agree, because against the current
    four-rebind writer they sometimes will not, and *"stale data is always
    visibly stale"* applies to a torn read exactly as it applies to an old one.
    ``parts_agree`` goes False with the disagreement named, never quietly
    smoothed over.
    """

    cycle: CycleResult | None = None
    """The most recent cycle, or ``None`` before the first one has finished."""

    cycles: tuple[CycleResult, ...] = ()
    """The retained history, snapshotted so a panel cannot iterate a list the
    trading loop is appending to."""

    snapshot: ChainSnapshot | None = None
    clusters: tuple[NewsCluster, ...] = ()
    marks: Mapping[str, float] = _EMPTY
    marks_detail: Mapping[str, Any] = _EMPTY
    marks_detail_at: dt.datetime | None = None
    """The instant ``marks_detail``'s ages were measured at (aware), or ``None`` when not published.

    Each ``Mark.effective_age_s`` is a number of seconds counted back from the moment
    ``get_marks`` ran, and that moment is later than the cycle's own ``at`` (the chain fetch sits
    between them: 15 to 28 s on 17 Nov 2026). ``marks_detail_at - effective_age_s`` is the date of
    the book a mark was read from. G13."""
    signals: tuple[Any, ...] = ()
    signals_at: object | None = None
    signals_threshold: float | None = None
    signals_cap: float | None = None
    signals_current: bool | None = None
    """False when the last publish saw the same ``signals`` list as the one
    before it: this cycle's ``propose`` never reached the ranker, and the list
    is an earlier cycle's. ``None`` is unknown and is treated as current."""
    quote: object | None = None
    regime: object | None = None
    intraday: object | None = None

    captured_at: dt.datetime | None = None
    reads: int = 1
    """How many reads it took to get a set of parts that agree.

    Greater than one means a tear was seen and the state re-read. Reported
    rather than hidden: it is the measurement that says whether the writer-side
    fix is still needed.
    """

    parts_agree: bool = True
    disagreement: str | None = None
    """Which two parts disagree, in the operator's words, or ``None`` when they
    agree. ``None`` rather than an empty string: absent is not "nothing wrong"."""

    snapshot_is_current: bool = True
    """False when the cycle fetched no chain and the book on the page is an
    earlier one. That is not a tear -- the engine carries the last good book
    forward on purpose -- but it is a page showing an older market than the
    cycle beside it, so it is said out loud rather than left to be assumed."""

    published: bool = False
    """True when the writer built this view in one act, False when the reader
    had to assemble it from separate attributes. It is the honest answer to
    "was this guaranteed consistent, or merely checked?"."""

    @property
    def at(self) -> dt.datetime | None:
        return getattr(self.cycle, "at", None)

    @property
    def level(self) -> object | None:
        return getattr(self.cycle, "level", None)

    def as_json(self) -> dict[str, Any]:
        """What the header needs in order to say whether the page is one cycle."""
        return {
            "cycle_at": self.at.isoformat() if self.at else None,
            "captured_at": (self.captured_at.isoformat()
                            if self.captured_at else None),
            "parts_agree": self.parts_agree,
            "disagreement": self.disagreement,
            "snapshot_is_current": self.snapshot_is_current,
            "published": self.published,
            "reads": self.reads,
        }


def _trigger_cent(entry: float, fraction: float, *, up: bool) -> float | None:
    """The first whole cent at which the exit rule actually fires.

    Rounded in the direction that fires, never to the nearest tick, and for the
    same reason a buy limit is: *"rounding a buy limit to the nearest tick left
    it a cent short, so orders rested forever while the strategy believed it was
    in the market."* A displayed target that is a cent short of the trigger is
    that failure moved onto the screen -- the operator watches the mark reach
    the printed number and waits for an exit that cannot come.

    It is not hypothetical at the cent, and it was not hypothetical at the float
    either. ``should_exit`` compared ``(mark - entry) / entry >= fraction``, so
    on the real 2026-09-10 entry of $2.52 a mark of exactly $3.78 gave
    0.4999999999999999 and held; $3.79 fired. Since 21 Nov 2026 the engine
    compares to within ``EDGE_TOLERANCE`` (the shared ladder, and
    ``long_term_exits.decide`` with the same number), so $3.78 fires, and this
    function steps with the same margin. On an entry of $1.11 the exact
    target is $1.6650 and the nearest cent, $1.66, is 0.45 of a cent below the
    trigger.

    So the price is stepped, using the engine's own comparison rather than a
    reimplementation of it, until it is a price the rule would act on. Two steps
    are the most that can ever be needed; the bound is three.
    """
    if entry <= 0:
        return None
    exact = entry * (1.0 + fraction) if up else entry * (1.0 - fraction)
    # round(_, 6) first: `3.78 * 100` is 378.00000000000006 in binary floating
    # point, and a bare ceil of that answers 3.79 for a price already on the
    # cent.
    cents = (math.ceil(round(exact * 100.0, 6)) if up
             else math.floor(round(exact * 100.0, 6)))
    price = cents / 100.0
    for _ in range(3):
        price = cents / 100.0
        change = (price - entry) / entry
        if ((change >= fraction - EDGE_TOLERANCE) if up
                else (change <= -fraction + EDGE_TOLERANCE)):
            return price
        cents += 1 if up else -1
    return price


def _quick_profit_cent(entry: float, dollars: float) -> float | None:
    """The first BID, on a price an order can be struck at, at which the quick-profit exit fires.

    The same discipline as :func:`_trigger_cent`, for the same reason: a price printed a
    cent short of the trigger is a number the operator watches the bid reach while the
    exit cannot come. Stepped with the engine's own comparison (``should_exit`` tests
    ``round((bid - entry) * 100, 4) >= dollars``) rather than a reimplementation of
    the arithmetic.

    **On the tick grid.** The tier measures the gain on the bid rounded DOWN to the tick the
    sell limit is struck at (:func:`tbot.risk.exits.quick_profit_bid`), so above $3.00, where
    the tick is a nickel, a bid is never 3.19 and the first price that fires is 3.20. The
    price is therefore searched on the grid and not cent by cent. ``None`` for an entry or a
    figure that is not a positive number.
    """
    from tbot.compute.repricer import round_to_tick, tick_size

    if not (math.isfinite(entry) and entry > 0 and math.isfinite(dollars) and dollars > 0):
        return None
    price = round_to_tick(round(entry + dollars / 100.0, 6), "up")
    for _ in range(4):
        if round((round_to_tick(price, "down") - entry) * 100.0, 4) >= dollars:
            return price
        price = round(price + tick_size(price), 2)
    return price


def _view_disagreement(cycle, snapshot, clusters) -> tuple[str | None, bool]:
    """Whether parts read off the state belong to the same cycle.

    Checked on content, not on a version counter, because the writer this has
    to work against publishes no version. ``CycleResult`` records
    ``chain_contracts`` and ``clusters`` as counts of the very objects that are
    rebound beside it, so those counts are a witness the writer cannot forget
    to update. They have real resolution: measured against the live bot at
    14:23 on 2026-09-10 the contract count moved 4858 -> 2390 between two
    consecutive cycles and the cluster count moved 309 -> 308.

    Returns ``(disagreement, snapshot_is_current)``. A cycle that fetched no
    chain reports ``chain_contracts == 0`` while ``Engine.last_snapshot`` keeps
    the previous book deliberately -- that is carry-forward, not tearing, so it
    is reported as an out-of-date book and not as a torn read.
    """
    if cycle is None:
        return None, snapshot is not None
    want_chain = getattr(cycle, "chain_contracts", 0) or 0
    have_chain = len(getattr(snapshot, "quotes", ()) or ()) if snapshot else 0
    # A cycle that fetched no chain skips ONLY the chain comparison. It used to
    # return here, so on every no-chain cycle a torn news-cluster read went
    # unflagged and `parts_agree` stayed True (BLIND-RUN-BCD-W5, survivor 12):
    # the clusters are rebound on those cycles exactly as on any other.
    snapshot_current = want_chain != 0
    if want_chain and have_chain != want_chain:
        return (f"the cycle at {cycle.at:%H:%M:%S} priced {want_chain} contracts "
                f"and the book on this page holds {have_chain}"), True
    want_clusters = getattr(cycle, "clusters", None)
    if want_clusters is not None and want_clusters != len(clusters):
        return (f"the cycle at {cycle.at:%H:%M:%S} scored {want_clusters} news "
                f"clusters and the page holds {len(clusters)}"), snapshot_current
    return None, snapshot_current


def _capture_view(state: DashboardState, *, reads: int = 2) -> CycleView:
    """Assemble a :class:`CycleView` from a state whose writer is still torn.

    Read in the **reverse** of the writer's order -- clusters, snapshot, marks,
    cycle -- so that a publish running concurrently is maximally likely to be
    *caught* by the count check rather than to slip through it: the last field
    the writer sets is the first this reads.

    A detected disagreement is re-read, at most ``reads`` times in total and
    with no sleep between. Nothing waits here. This module serves a dashboard,
    and this repository has already paid for honouring a delay by sleeping --
    eight live cycles of 601 seconds against a 60-second budget.

    Measured, with a writer looping the four rebinds in app.py's own order
    against a reader capturing as fast as it can (340k-590k captures per run):

    ======================================  =========  =========  =========
    writer                                  torn read  as served  capture
    ======================================  =========  =========  =========
    four rebinds, nothing between them          0.01%      0.00%    4.2 us
    four rebinds, 0.2 ms of work between       32.01%     32.00%    4.2 us
    four rebinds, 1 ms of work between         35.17%     35.16%    4.2 us
    four rebinds, 5 ms of work between         47.76%     47.74%    4.3 us
    ``publish_cycle``, 5 ms of work inside      0.01%      0.00%    4.3 us
    ======================================  =========  =========  =========

    Read that honestly. The re-read clears the window that is only a few
    attribute assignments wide and does nothing at all for a window that is
    milliseconds wide -- and app.py's window *is* milliseconds wide, because
    ``self.engine.marks()`` runs inside it. What this function guarantees
    against the current writer is the part a reader can guarantee: one request
    reads one set of bindings, and when that set is not self-consistent it says
    so instead of serving it as though it were. Repairing it is the writer's
    job, and the writer is ``DashboardState.publish_cycle``, which takes the
    same 5 ms of work down to 0.01% and which ``app.TradingLoop.run_once`` now
    calls once per cycle. This function is the fallback for a view nobody
    published in one act -- before the first cycle, or a caller that assigns
    the parts directly.

    The capture costs 4.2 us at the median and 6.0 us at p95, against a page
    that refreshes fifteen requests every five seconds. It is not a cost worth
    optimising.

    How often it bites in production was **not** established. 150 sampled pairs
    of ``/api/cycles`` and ``/api/market`` against the live bot on 2026-09-10 all
    agreed, which at that sample size means only that the window is small
    relative to the sampling and not that it is absent: a 1 ms window in a
    60-second cycle catches roughly one of the 180 requests the page makes per
    cycle every few hundred cycles. Rare, invisible when it happens, and most
    likely exactly when the publish is slowest -- which is when a held contract
    has dropped out of the chain and ``get_marks`` walks the recent snapshots
    looking for it, the moment the operator most needs the page to be one cycle.
    """
    view = None
    for attempt in range(1, max(1, reads) + 1):
        clusters = tuple(getattr(state, "clusters", None) or ())
        snapshot = getattr(state, "snapshot", None)
        marks = getattr(state, "marks", None) or {}
        # The INSTANT is read BEFORE the detail it dates. The writer (`get_marks`) sets the detail
        # and then the instant, so a reader that catches it in between pairs, at worst, the new
        # detail with the OLDER instant (ages counted back from an earlier moment: the mark looks
        # older). Reading the detail first would pair the OLD ages with the NEW instant and date a
        # mark YOUNGER than its book: 20 s served against a true 80 s (G13 review F1).
        detail_at = getattr(state, "marks_detail_at", None)
        detail = getattr(state, "marks_detail", None) or {}
        history = tuple(getattr(state, "cycles", None) or ())
        cycle = history[-1] if history else None
        why, snapshot_current = _view_disagreement(cycle, snapshot, clusters)
        view = CycleView(
            cycle=cycle,
            cycles=history,
            snapshot=snapshot,
            clusters=clusters,
            marks=MappingProxyType(marks),
            marks_detail=MappingProxyType(detail),
            marks_detail_at=detail_at,
            signals=tuple(getattr(state, "signals", None) or ()),
            signals_at=getattr(state, "signals_at", None),
            signals_threshold=getattr(state, "signals_threshold", None),
            signals_cap=getattr(state, "signals_cap", None),
            signals_current=getattr(state, "_signals_current", None),
            quote=getattr(state, "quote", None),
            regime=getattr(state, "regime", None),
            intraday=getattr(state, "intraday", None),
            captured_at=dt.datetime.now(dt.UTC),
            reads=attempt,
            parts_agree=why is None,
            disagreement=why,
            snapshot_is_current=snapshot_current,
            published=False,
        )
        if why is None:
            break
    assert view is not None
    return view


@dataclass(frozen=True, slots=True)
class VenueStatus:
    """A venue's own answer about itself, taken by the loop and cached here.

    **Written by the trading loop, never by a request.** ``_serve`` runs the
    server in the foreground and the loop in a background thread, and its
    docstring says they share only the dashboard state so a stalled request
    cannot delay a cycle. A dashboard that asked Webull how it was doing on
    every refresh would put the trading loop behind an open browser tab -- the
    same shape as the ``Crawl-delay`` sleep that took 8 of 22 live cycles past
    601 seconds against a 60-second budget. So this is a *reading*, with the
    time it was taken on it, and the panel shows its age.

    ``connected`` is a claim and is only ever true on evidence. A venue nobody
    has asked about is not connected and is not disconnected either: that is
    ``DashboardState.venue_status is None``, which ``/api/webull`` reports as
    ``connection: "unknown"``. Folding "never checked" into "connected: false"
    would be the same lie in the safe direction, and folding it into ``true``
    would be the unsafe one.
    """

    venue: str
    """The venue this reading is about, as the broker names itself."""

    connected: bool
    """Whether the venue answered the loop's last check. Evidence, not a hope."""

    checked_at: dt.datetime | None = None
    """When that check was made. Timezone-aware; a naive stamp is an error."""

    detail: str = ""
    """What the check saw, in the checker's own words. Shown on the panel."""

    balance: float | None = None
    """The **venue's** own reported account balance, or ``None`` when unknown.

    Never the mandate. The Webull paper account is funded with about
    $1,000,000 and the operator's mandate is $1,000: a figure that crossed from
    here into a risk cap would be wrong by a factor of a thousand. It is kept
    in its own field, served under its own key, and rendered in its own box
    with its own label, so there is no arithmetic and no panel row in which the
    two can be confused.

    ``None`` is "not known", never "zero".
    """

    account: str | None = None
    """The venue's account identifier, when it gives one. Display only."""

    remote: bool = False
    """Is this venue on the far side of a network, or is it this process?

    The distinction is the whole of F4. A venue that is this process -- the
    simulator -- is reachable exactly when the loop asking the question is
    running, so it cannot go away mid-session and cannot strand a position. A
    venue that is somewhere else can, and when it does the position physically
    lives there: it stays open, it cannot be closed, and no simulator can stand
    in for the venue that holds it.

    Written by ``app._venue_status`` from whether the broker has a ``health()``
    at all, not from the venue's *name*: a rename, a second venue or a paper
    endpoint must not be able to switch the alarm off by accident.

    ``False`` is the default so that every existing construction stays valid and
    so that nothing is ever declared haltable without evidence. It is safe in
    that direction because the halt itself is decided in the engine from the
    broker's own reading; this flag only decides whether the *panel* alarms.
    """

    balance_at: dt.datetime | None = None
    """When :attr:`balance` was itself fetched from the venue. Timezone-aware.

    **Not** :attr:`checked_at`. ``checked_at`` is stamped fresh on every check,
    but the balance behind it is display-only and reused for up to
    ``_BALANCE_REFRESH_S`` (300 s): serving the check time as the balance's age
    made a figure five minutes old read as current
    (``tbot.broker.base.VenueHealth.balance_at`` says the same). ``None`` means
    the venue did not say when the balance was fetched: unknown, never "now".

    Appended LAST on purpose: ``remote`` and the fields before it are read by
    position in places, so this field cannot move any of them. Its writer is
    ``Application._venue_status`` in ``app.py``, which does not set it yet; until
    it does, the panel says the age is unknown rather than guessing.
    """


@dataclass(frozen=True, slots=True)
class WatchedQuote:
    """One held contract's two-sided quote as the held-position watch read it."""

    bid: float
    ask: float
    bid_size: float | None = None
    ask_size: float | None = None
    quoted_at: dt.datetime | None = None
    """The VENUE's own stamp of the last change to this quote (aware), or ``None`` when it did
    not stamp it or stamped it ahead of this machine's clock. Never the receipt time."""
    stamp: str = "stamped"
    """How that stamp reads: ``stamped`` (``quoted_at`` is the venue's), ``unstamped`` (the venue
    gave none, or a naive one) or ``future`` (ahead of this machine's clock by more than the
    skew bound: a wrong stamp). The last two have no age of their own; the row says so."""


@dataclass(frozen=True, slots=True)
class WatchReading:
    """What the held-position watch last read, frozen, published in one act (HELD-WATCH-A).

    **Written by the trading loop, never by a request.** ``Application._watch_tick`` calls
    :meth:`DashboardState.publish_watch` with one of these between two cycles, and a request only
    ever reads the reference. It is frozen and its two mappings are ``MappingProxyType``, so a
    read-only dashboard cannot reach into the loop's state through it (rule 7).

    ``marks`` holds a mid for a contract only where the quote was two-sided: a one-sided or
    crossed quote is absent, never a price. ``at`` is when those quotes were RECEIVED, by this
    machine's wall clock; ``WatchedQuote.quoted_at`` is what the venue says about each. The two
    ages are served apart because they answer different questions, and the page shows both.

    ``state`` is ``on`` (ticking), ``idle`` (nothing held, so nothing to read) or ``stopped``
    (a breaker, a sleep, repeated failures: ``reason`` says which). A stopped or idle reading
    carries the LAST ``marks`` and ``at`` forward, so a mark keeps its true, growing age instead
    of snapping back to an older cycle mark or vanishing.
    """

    state: str
    reason: str | None
    status_at: dt.datetime
    at: dt.datetime | None = None
    marks: Mapping[str, float] = _EMPTY
    quotes: Mapping[str, WatchedQuote] = _EMPTY
    spot: float | None = None
    spot_at: dt.datetime | None = None
    interval_s: float = 5.0
    ticks: int = 0
    failures: int = 0
    window_used: int | None = None
    window_cap: int | None = None
    skipped: str | None = None

    def __post_init__(self) -> None:
        for name in ("status_at", "at", "spot_at"):
            stamp = getattr(self, name)
            if stamp is not None and stamp.tzinfo is None:
                # A naive stamp is an error, not a default-to-UTC (CLAUDE.md section 1).
                raise ValueError(f"WatchReading.{name} must be timezone-aware")
        object.__setattr__(self, "marks", MappingProxyType(dict(self.marks)))
        object.__setattr__(self, "quotes", MappingProxyType(dict(self.quotes)))


WATCH_MARK_STALE_S = 15.0
"""A watch mark older than this renders as stale (CLAUDE.md section 7), served with each row as
``mark_stale`` so the page does not carry a second copy of the number."""


@dataclass
class DashboardState:
    """What the API is allowed to see. Written by the bot, read by the API."""

    config: dict = field(default_factory=dict)
    portfolio: Portfolio | None = None
    registry: SourceRegistry | None = None
    snapshot: ChainSnapshot | None = None
    prior_snapshot: ChainSnapshot | None = None
    """The snapshot ``publish_cycle`` held immediately before this one.

    Kept for exactly one reason: ``compute_flow`` prices cumulative volume
    times the current mid and says so in its own docstring -- "an
    approximation, not premium actually paid." ``interval_flow`` is the
    honest computation (``delta_volume * mid`` between two snapshots) and had
    no caller anywhere under ``src/`` or ``scripts/`` (BLIND-RUN-REST3
    survivor compute-market#15) -- built, tested, never wired in. ``/api/market``
    uses this field to call it when the two snapshots actually pair (same
    source, in order, same market date) and falls back to the cumulative
    approximation, labelled as such, otherwise.
    """
    cycles: list[CycleResult] = field(default_factory=list)
    marks: dict[str, float] = field(default_factory=dict)
    clusters: list[NewsCluster] = field(default_factory=list)
    calibration: object | None = None
    precedent: object | None = None
    learning_loop: object | None = None
    """The loop itself, for the readiness gate to read resolved outcomes from.

    `learning` holds a summary dict, which is enough to render but not enough to
    judge: the gate needs each trade's own profit, cost and date. Passing the
    loop rather than widening the summary keeps one source of truth.
    """

    n_trials: int = 1
    """Configurations evaluated, from the trial registry.

    A result selected from thirty attempts is a weaker claim than the same
    result from one, and the readiness gate widens its interval accordingly.
    """
    regime: object | None = None
    regime_reader: object | None = None
    chain_router: object | None = None
    spot_rotation: object | None = None
    shock: object | None = None
    """The current mid-session shock reading, or None. See `compute/shock.py`.

    Published so it can be SEEN. It was recorded and logged and appeared nowhere
    on the page, which for an event lasting minutes is the same as not existing.
    """

    forecast: object | None = None
    """The current price band from `tbot.compute.forecast`, or None.

    A magnitude forecast and deliberately never a direction one: direction was
    measured at 0.5019 against a 0.5051 base rate with a calibration worse than
    a coin, and the band was measured at 79.66% realised against 80% claimed.
    """

    manual_close_attempts: dict[str, dict] = field(default_factory=dict)
    """``{occ_symbol: attempt}``: the engine's last attempt to sell each lot an operator asked to
    sell, as PLAIN dicts (N16 slice 1, 20 Nov 2026).

    **Writer / cycle.** ``Application`` copies ``Engine.manual_close_attempts`` here after each
    exit-first pass and after each cycle (beside ``exit_looks``), converting every record to
    ``{"request_symbol", "phase" ("sent" | "failed"), "at" (ISO text, aware), "lane" (bool),
    "limit" (float or None), "words" (text, at most 200 characters)}``. **Reader / visible.**
    ``/api/positions`` rows: ``manual_close_state``, ``manual_close_at`` and
    ``manual_close_detail``. **Restart.** Memory only: ``{}`` until the first pass, and the pending
    request on disk reads ``requested`` meanwhile. This module reads the dicts and never imports
    the engine (a handle on the object that sells would be a second path to trading). An entry
    that cannot be read says nothing about the sale. Nothing in the API writes it.
    """
    manual_close_fast_lane: bool | None = None
    """Whether a Sell is sent within seconds: ``True`` only when the ``manual_close_fast_lane``
    switch is on AND the loop's poll is wired, ``False`` when the application knows it is not (the
    application publishes it once, at boot). Served as ``fast_lane`` in the Sell route's reply so
    the page can word its answer. ``None`` until published, and served as ``null``: unknown is
    neither "sending now" nor "queued for the next cycle", and the page then says plain "Sell
    requested." Nothing in the API writes it."""

    exit_looks: dict[str, tuple[str, str]] = field(default_factory=dict)
    """``{occ_symbol: (reason, detail)}`` from the engine's last exit check.

    The data and not the engine, deliberately. The dashboard is read-only and
    enforced so by test; a handle on the object that closes positions would be
    a second path to trading whatever this module promised to do with it.
    """
    """The rotating real-time spot, held here so the *view* can ask it.

    It lived only on the Service, which meant ``publish_view`` -- the one
    production caller of ``build_view`` -- could not pass ``spot_disagreement``
    and so took the documented "a caller that passes nothing" path: no mark in
    the whole book was corrected, ``entry_cost`` fell back to the stale
    recorded cost, and the gamma regime was struck at the book's 900-second
    spot. The corroboration was being computed in the same process, inside the
    ``get_marks`` closure, where the view could not see it.

    Worse than the miss: the view then published "the live spot is
    uncorroborated" as the reason, which was false. One computer of the
    decision, read by both, is the rule that applies here -- the same one that
    made the proposer use R3's own liquidity predicate rather than a copy.

    Nothing in the API writes to it.
    """
    agents: object | None = None
    """The model layer, held here because the proposer reads its state from here
    like everything else it needs. ``None`` whenever the layer is off or has no
    key, which is a supported configuration: the deterministic path is the floor
    and does not need a model. Nothing in the API writes to it."""

    live_tiers: dict | None = None
    """Every strategy's tier (``"paper"`` or ``"shadow"``) as the last cycle re-read it, or ``None``.

    LEARNING-LOOP T3.5, R3a-F4. ``config`` here is the boot copy and is never rebuilt, so a
    strategy paused by hand (``long_term_mode`` not ``act``) would not show on the page until
    the 06:00 restart. **Writer / cycle.** ``Application._publish_live_tiers`` assigns it from
    ``Engine.promoted_strategies`` (the live settings re-read the engine itself uses) once a
    cycle, at most every 120 seconds, after the tick, in its own ``try``: a failed read leaves
    the previous value and its older ``live_tiers_at``, and never reaches a trading decision.
    The value is what ``Engine.promoted_strategies`` answers: the live settings, or the engine's
    own fallback (last local copy, then the boot copy) when they cannot be read.
    **Reader / visible.** ``GET /api/status`` serves it as ``strategy_tiers`` with its age; the
    page's global strip reads that to say "Paused by you". **Restart.** Lost on purpose and
    ``None`` until the first cycle publishes: the page treats ``None`` as unknown, never as
    ``paper``. Nothing in the API writes it."""
    live_tiers_at: dt.datetime | None = None
    """The cycle clock at which :attr:`live_tiers` was read. Served as ``strategy_tiers.as_of``."""
    live_tiers_since: dict = field(default_factory=dict)
    """``{strategy: cycle clock}`` of the first reading in this process that showed the strategy
    at its CURRENT tier. The setting row carries no time of its own, so this is the nearest the
    page can come to "when it was paused": within one cycle of a change made while the bot ran,
    and no earlier than this process's first reading for a change made before it started.
    Written by ``Application._publish_live_tiers`` with the two fields above; served as
    ``strategy_tiers.since``; lost on restart on purpose."""
    live_tiers_last_paper: dict = field(default_factory=dict)
    """``{strategy: cycle clock}`` of the last reading that showed the strategy at ``"paper"``
    (it acts). The page needs it to tell an automatic pause still standing from a resume followed
    by a pause made by hand: a record is in force only if the tier has NOT read act since it
    fired. Written with the fields above by ``Application._publish_live_tiers``; served as
    ``strategy_tiers.last_paper_at``; lost on restart on purpose."""

    last_heartbeat: dt.datetime | None = None
    cadence: object | None = None
    """The loop's own rhythm (:class:`tbot.ops.cadence.CadenceMonitor`), or ``None``.

    Written once by ``app._build_cadence`` and fed by the loop; read by
    ``/api/status`` (the ``cadence`` object, and the ``live``/``run_state`` fields
    that must not read healthy while the loop is asleep). It is the only reading
    here that can say a loop is stalled to a page served by the very process whose
    loop is not turning: ``last_heartbeat`` goes stale too, but it says only that,
    while the monitor says how many cycles ran, the longest gap, and what the host's
    power state is. Nothing in the API writes to it.
    """
    # ``router_status`` used to live here, and ``/api/router`` served it.
    # Nothing in src or tests ever assigned it, so the endpoint answered
    # ``{"available": false}`` to every request the process ever received --
    # confirmed against the live bot on 2026-09-09 -- and no page fetched it.
    # One route away, ``AgentPanel.status`` said in its own docstring that "the
    # dashboard renders this dict" and had no production caller: a stub and an
    # unread reader, sitting next to each other. The field is gone and
    # ``/api/router`` reads the panel on ``agents`` instead.
    restarts: list = field(default_factory=list)
    watchdog: object | None = None
    learning: dict = field(default_factory=dict)
    daily_closes: list = field(default_factory=list)
    marks_detail: dict = field(default_factory=dict)
    """Every held contract's mark with the basis it was taken on.

    The engine consumes bare floats, and a float cannot say whether the market
    printed it or a model produced it. The same number reaches the exit rules,
    `equity` and the kill switch, so the basis has to be recorded somewhere or
    "provenance travels with every result" is unenforceable exactly where it
    matters most.
    """
    marks_detail_at: dt.datetime | None = None
    """The instant ``marks_detail`` was written, and so the instant its ``effective_age_s`` values
    were measured at (G13, 17 Nov 2026).

    **Writer / cycle.** ``get_marks`` in ``app.py`` assigns it with ``marks_detail``, in the same
    ``if`` and AFTER it; ``_capture_view`` reads it BEFORE the detail. Together those two orders
    mean a reader that catches the writer between assignments pairs the new detail with the older
    instant, which dates a mark older, never younger (every one of the six interleavings is older
    or the same; ``tests/test_a_stale_cycle_mark_was_called_fresh.py``). **Reader / visible.**
    :func:`_marks_with_watch` dates each cycle mark by ``marks_detail_at - effective_age_s``;
    ``/api/positions`` and ``/api/account`` serve the result as ``marked_at`` and ``mark_age_s``.
    **Restart.** ``None`` until the first cycle writes it; a mark with no instant is dated from
    the cycle's own instant instead (older than the truth by the fetch time, so on the safe side).
    Nothing in the API writes it."""

    opening_drive: object | None = None
    """The last :class:`DriveReading`: whether the drive fired, and why not.

    `app.py` has written this every cycle since the strategy was added and
    nothing declared it or read it back -- a writer with no reader, which is
    this repository's "built, tested and never called" rule inverted. It is also
    the same shape as the defect that cost 128 cycles: an undeclared attribute
    is fine to write and an AttributeError to read, so the trap only springs
    when a panel finally asks.
    """

    opening_drive_log: object | None = None
    """The persisted once-daily log, so the drive cannot fire twice in a day."""

    learning_archive: object | None = None
    """The learning archive (LEARNING-ARCHIVE, 22 Nov 2026), or ``None`` (a reporting process, or the switch off).

    **Writer / cycle.** ``app.build`` assigns it once. **Reader / seen.** ``/api/resilience`` serves its ``status()`` as
    ``learning_archive`` and the resilience panel draws one line from it. Read only here: the page cannot write the archive."""

    settings_status: dict | None = None
    """Where the settings rows were last read from (CACHE-BOOT-WARNING, 25 Nov 2026), or ``None`` before the loop published one.

    **Writer / cycle.** ``Application._publish_settings_status`` assigns ``ConfigTable.status()`` once a cycle, in its own ``try``
    after the live-tier publish: ``source`` (``postgres``, ``local cache`` or ``none``), ``degraded`` (a Postgres mirror is configured
    and the last load did not come from it), ``by_design`` (no database is configured, so the copy is the source on purpose), where
    this process BOOTED, when the open spell began and when the copy was written. **Reader / seen.** ``/api/resilience`` serves it as
    ``settings`` (ages worked out at the request, no free text) and the resilience panel draws one row; the "Postgres storage" row of
    ``/api/features`` adds one clause while the copy is in use. **Restart.** Lost on purpose: a new process knows only its own first
    load, and the copy's mtime is the one memory that outlives it. ``None`` is "no reading published", never "healthy". Nothing in
    the API writes it."""

    host_clock_status: dict | None = None
    """The host clock's reading (HOST-CLOCK-ALARM, 25 Nov 2026): how far this machine's clock is from the venue's stamps, bounded from
    the day's fills (``tbot.ops.clock_lead.ClockReading.as_status``), or ``None`` before the first published reading.

    **Writer / cycle.** ``Application._run_host_clock_watch``, once a cycle that has room after the tick; never asked on the request
    path (the page polls every five seconds). **Reader / seen.** ``/api/resilience`` serves it as ``host_clock`` and the resilience
    panel draws one row. **Restart.** Lost on purpose: the first cycle of the next process rebuilds the day from the ledger. ``None`` is
    "nobody published a reading", drawn as that and never as ok; an old ``as_of`` is drawn STALE. Display only: nothing that trades
    reads it."""

    macd_rsi: dict | None = None
    """The MACD/RSI strategy's state as of its last cycle, or ``None`` before any cycle published.

    **Writer / cycle.** ``Application._record_macd_rsi`` assigns it once a cycle after the tick
    (``self.dashboard.macd_rsi = {...}``): ``as_of`` (an Eastern, timezone-aware ISO stamp),
    ``enabled`` and ``switch_why``, ``bars_mode``, ``params``, the newest closed bar's reading
    (``last``), ``fires_today`` and ``fires_cap``, ``open_position``, ``cooloff_until`` and a
    ``note``. **Reader / visible.** ``GET /api/macd_rsi`` serves it with its age and a stale
    marker, beside today's ``macd_rsi_bar`` rows read on the private read-only connection, and the
    "MACD/RSI (paper)" block on the Home tab draws it. **Restart.** Lost on purpose (it is a
    reading of the last cycle, not a record): the rows are the record, and the endpoint says "no
    cycle has published yet" until the first one lands. A decision of the operator's, run on
    paper, not a measured edge; nothing in the API writes this field."""

    rich_lifted: object | None = None
    """This cycle's :class:`tbot.learning.shadow.RichLiftedBatch`, or ``None`` (LEARN-RICH-SHADOW).

    Written by the drive path (``app._stage_rich_lifted``) on a cycle where the drive fired and
    its rich-expiry skip left it no contract; read by ``Application._record_shadow_loop``, which
    writes the rows after the tick. Record-only: nothing that trades reads it, and it is cleared
    at the top of every drive read. Declared here because an undeclared attribute is fine to
    write and an AttributeError to read."""

    rich_lifted_stats: object | None = None
    """The recorder's in-process counters (:class:`tbot.learning.shadow.RichLiftedStats`),
    served on ``/api/shadow``. Reset by a restart, and said so there; ``None`` until the first
    cycle that staged a batch."""

    arms: object | None = None
    """This cycle's :class:`tbot.learning.shadow.ArmBatch`, or ``None`` (LEARN-RICH-SHADOW 2).
    Written by ``app._stage_arms`` on the first cycle the drive fires in a session and
    direction, read by ``Application._record_shadow_loop``; cleared at the top of every drive
    read. Record-only: nothing that trades reads it."""

    arms_stats: object | None = None
    """The arm recorder's in-process counters (:class:`tbot.learning.shadow.ArmStats`), served
    on ``/api/shadow``; reset by a restart, and said so there."""

    confidence_refused: object | None = None
    """This cycle's :class:`tbot.learning.shadow.ConfidenceRefusalBatch`, or ``None``
    (OPENING-DRIVE-SHADOW-GAP, 9 Nov 2026).

    Written by the drive path (``app._stage_confidence_refusal``) on a cycle where
    ``earned_confidence`` fell below the acting threshold -- the gate that, measured live 9 Nov
    2026, had refused every single cycle for 11 days while leaving no record anywhere, because
    `_opening_drive_intents` returns before any `OrderIntent` exists on that path. Read by
    ``Application._record_shadow_loop``, which writes the row after the tick, same as
    `rich_lifted`/`arms`. Record-only: nothing that trades reads it, and it is cleared at the
    top of every drive read."""

    confidence_refused_stats: object | None = None
    """The confidence-refusal recorder's in-process counters
    (:class:`tbot.learning.shadow.ConfidenceRefusalStats`); reset by a restart."""

    desk_shadow: object | None = None
    """This cycle's :class:`tbot.learning.shadow.DeskShadowBatch`, or ``None`` (DESK-SHADOW-BAR,
    18 Nov 2026).

    Written by the proposer (``app._make_proposer``) on a cycle where a signal-desk view sat at or
    over the shadow bar and under the shared acting bar; read by ``Application._record_shadow_loop``,
    which writes the rows after the tick, same as `confidence_refused`. Record-only: nothing that
    trades reads it, it holds no order intent, and it is cleared before every desk read."""

    arm_sessions_done: set = field(default_factory=set)
    """``{(market_date, right)}`` this process has already taken its look at: the drive fires
    every cycle, and one session is one observation. Process-local; the table's own primary
    key is what makes a restart write once."""

    intraday: object | None = None
    """The five-minute series, as the chart reader last saw it.

    Published beside ``daily_closes`` and for the same reason: the Opening Drive
    measures the move from the official open off these bars, and it read them
    from this object before this object had them. That is an AttributeError
    inside ``propose``, and a cycle never raises -- so it was recorded as one
    line in ``result.errors`` and the desk simply proposed nothing, on every
    cycle, with the dashboard reporting a healthy L4. 26 consecutive live cycles
    were lost to it before a blue-green boot on the spare port surfaced it.

    ``None`` rather than an empty series when the bars are absent or past the
    staleness bound, because the drive must read that as "unknown" and refuse,
    never as "no move".
    """
    # ``trigger_outcomes`` used to be declared here, read by ``/api/watchlist``
    # on every request, and assigned by nothing anywhere in src
    # (BLIND-RUN-BCD-W5, survivor 5). A declared input with no writer is the
    # "built, tested and never called" defect seen from the reader's side, so
    # it is gone; ``_trigger_outcomes`` reads the learning summary, which does
    # have a writer. ``test_trigger_outcomes_was_declared_read_and_written_by_
    # nothing`` fails if it comes back without one.
    gamma: object | None = None
    vols: dict = field(default_factory=dict)
    market_view: object | None = None
    quote: object | None = None
    """The underlying's own quote, including the extended session.

    Display and context only. It is never priced against: the chain's greeks
    are solved from the chain's own spot, and mixing a second provider's price
    into that book is exactly what the never-mix-sources rule forbids. What it
    answers is the question the chain cannot -- what the stock has done since
    the close, when the options that would tell you stopped trading.
    """

    signals: list = field(default_factory=list)
    """The cycle's own ranked signals, post-volatility, exactly as it used them.

    Published by the proposer rather than re-derived here. `/api/signals` used
    to re-score every cluster and re-rank the book at request time with a fresh
    clock, `ceiling=1.0` in place of the level's, no `act_threshold` and no
    volatility re-weighting -- so the panel that explains a decision was
    computing a different one, and reported `threshold: 0.44` beside actions
    decided at the module default of 0.75.
    """

    signals_at: object | None = None
    signals_threshold: float | None = None
    signals_cap: float | None = None
    """The clock, bar and per-contract cap the signals above were judged with.

    Carried with them because all three move: the threshold differs between
    learning and live mode, and the cap is `min(capital x max_position_fraction,
    max_cost_per_contract)`. A panel that re-read them from config could show a
    state computed against a different bar than the one that produced it.
    """

    conn: object | None = None
    """The trade ledger, read-only from here.

    The dashboard is read-only and this does not change that: nothing served
    from this object writes, and there is no route that can. It is the same
    connection the loop uses, which is safe because it is opened with
    ``check_same_thread=False`` and the database is in WAL mode, so a reader
    never blocks the writer. The alternative -- a second connection per request
    -- was what made every history write from the trading loop fail silently
    for 44 cycles the last time this repository guessed at SQLite threading.
    """
    """The whole reading of the latest snapshot, written by the proposer.

    Published here because it is what the Strategy Lab scores its books
    against. Sharing the object is the difference between one experiment run
    several ways and several experiments: books that recomputed the gamma flip
    and the volatility surface for themselves would differ by more than their
    rules.
    """

    lab: object | None = None
    """The Strategy Lab, for the leaderboard the readiness gate grades."""

    drawdown_halt: object | None = None
    """The cumulative drawdown latch, **read only**.

    ``/api/drawdown`` asks it whether a halt stands and renders the numbers it
    was armed with. Nothing here writes it and no route can: clearing a halt is
    an operator act on the command line, and a button that did it from this page
    would be the second path into the market that the read-only rule exists to
    prevent.

    ``None`` means the page has no latch to read, which is the honest state for
    an engine built without one and is rendered as "not wired", never as "not
    halted".
    """

    consecutive_loss_halt: object | None = None
    """The consecutive-losing-days latch, **read only**. Same rules as above.

    Served inside ``/api/drawdown`` under ``consecutive_losses`` rather than on
    a route of its own, because the operator's question is one question -- "may
    the bot open a position, and if not, what do I run" -- and two panels that
    each answer half of it is how someone runs the drawdown clear against a
    streak halt and lifts nothing.
    """

    venue_status: VenueStatus | None = None
    """The venue's last self-report, cached by the loop.

    **Writer:** ``app.TradingLoop.run_once``, once per cycle and before
    ``Engine.tick``, as ``self.dashboard.venue_status = status`` -- the one
    round trip ``app._venue_status`` makes to the adapter's own ``health()``.
    This docstring said "Nothing writes it" long after that line landed
    (BLIND-RUN-BCD-W5, survivor 16), which sent anyone tracing the wiring to
    look for a writer that did exist as though it did not.

    ``/api/webull`` reads this and never calls the venue, so the dashboard
    cannot put a cycle behind a browser refresh. Before the first cycle, and in
    a process whose broker has no ``health()``, this is ``None`` and the panel
    says, in as many words, that nobody has checked -- the honest reading of
    absent data and the one the operator can act on.

    ``connected`` comes from something the adapter actually asked the venue
    -- a 200 is not health, here as everywhere -- and ``balance`` is the
    venue's figure and never the mandate.
    """

    protection: Mapping[str, Protection] | None = None
    """The last standing-sell reading per OCC symbol, cached by the loop.

    **Writer:** ``app.TradingLoop.run_once``, once per cycle after the tick, as
    ``self.dashboard.protection = self.engine.protection_readings()``, keyed by
    ``Position.occ_symbol`` and holding the :class:`Protection` the adapter
    returned on *this* cycle. ``/api/protection`` reads this and never calls
    the venue, because
    the page polls every five seconds and one live call per refresh would put a
    network round trip on the critical path of a 60-second cycle budget. The
    loop has already read these rows: ``protection_state`` takes the cycle's
    own ``list_order_open`` list precisely so one round trip serves every
    position.

    ``None`` is **not** an empty book. It means nothing has published a
    protection reading to this dashboard, which is exactly the state the loop is
    in before its first cycle. A position with no entry here is served as
    ``UNKNOWN`` and never as ``NONE``: ``reconcile`` had to be made to raise
    rather than return an empty list because "returning an empty list on a
    network error would declare the venue empty", and the protective version of
    that mistake reads *this position is naked*, whose cure is to place a sell
    on top of the one that is very possibly already resting.

    Nothing in the API writes it. A carried-forward reading from an earlier
    cycle is not a lie only because every row here is aged against
    :func:`_protection_max_age_s` on the way out and stops being served as a
    fact once it is older than that.
    """

    exit_rules: ExitRules | None = None
    """The rules the engine is actually exiting on, when it has published them.

    ``None`` means nobody published any, and ``/api/positions`` then reads
    ``ExitRules()`` and *says in the row* that it did. That fallback is exact
    today -- ``app.build`` constructs its ``Engine`` without an ``exit_rules``
    argument, so the engine holds ``field(default_factory=ExitRules)``, the same
    defaults -- but "exact today" is the reasoning that produced the wandering
    target this endpoint was fixed for, so the two answers are distinguished on
    the page rather than assumed identical.

    The ``app.py`` edit that removes the assumption is one line, next to the
    engine that already exists::

        dashboard.exit_rules = engine.exit_rules

    immediately after ``dashboard.portfolio = engine.portfolio``.
    """

    watch: WatchReading | None = None
    """What the held-position watch last read, or ``None`` (HELD-WATCH-A).

    **Writer:** ``Application._watch_tick`` (and ``_watch_status``), on the trading loop's thread
    between two cycles, through :meth:`publish_watch`: one rebind of an immutable object.
    **Reader:** ``/api/positions``, ``/api/account`` and ``/api/health``, which overlay it on the
    cycle's marks through :func:`_marks_with_watch`: a contract takes the watch's mark only where
    its DATED mark is newer than the cycle's dated mark for that contract. The page reads
    ``mark_age_s``, ``mark_source``, ``mark_stale`` and ``mark_basis`` from the first.
    **Across a restart:** it is ``None`` until the first tick -- nothing is persisted, and nothing
    is relied on. ``None`` is also what ``held_watch_mode: off`` leaves for the life of the
    process. Rows and the account carry the age keys either way (G13): with no watch every mark is
    the cycle's, dated by its own book, and a stale one says so.
    """

    _view: CycleView | None = None
    """The last view the writer published in one act, or ``None``.

    **Writer:** :meth:`publish_cycle`, called once per cycle by
    ``app.TradingLoop.run_once`` (``self.dashboard.publish_cycle(...)``). It is
    ``None`` only before the first publish, and for a caller -- a test, a
    replay -- that assigns the parts directly; every read then goes through
    ``_capture_view``.
    """

    _signals_last_published: object | None = None
    """The ``signals`` list object the previous :meth:`publish_cycle` saw.

    ``app.propose`` rebinds ``state.signals`` to a NEW list on every call: it
    clears it to ``[]`` on entry (so an early return inside ``propose``
    publishes an empty ranking, stamped with its cycle) and rebinds it again
    when it reaches the ranker. What ``propose`` cannot clear is a cycle on
    which it is never called -- an engine halt, or any tick that returns
    before proposing -- and that left last cycle's list standing, which
    ``/api/signals`` served as this cycle's, hours after the engine stopped
    proposing (BLIND-RUN-BCD-W5, survivor 44). Comparing the list's identity
    at each publish is the witness used here: it needs nothing from the writer
    beyond the rebind it already does, and it holds for any writer that
    assigns ``signals`` directly (a test, a replay), which may not stamp a
    ``signals_at`` clock at all.
    """

    _signals_current: bool | None = None
    """Whether this cycle's propose re-ranked. ``None`` before any publish
    and for callers that never publish, which keeps their behaviour exactly as
    it was: unknown is not evidence of staleness."""

    _lab_seen: tuple = ()
    """``(lab cycle count, snapshot)`` at the last publish, for the features
    panel's evidence that the lab is running rather than merely attached."""

    _lab_missed: int = 0
    """Consecutive publishes on which the lab was DUE to run and its cycle
    count did not move. A carried-forward chain does not count: the lab refuses
    to re-run a snapshot it has already traded, by design. Nor does a new chain
    on a halted (L0) desk: after the close the engine still refetches a chain
    every ``closed_chain_poll_s``, and ``app._run_lab`` declines it because
    L0 may not close. Counting those painted a healthy lab DOWN every night
    and every weekend (review of BLIND-RUN-BCD-W5 survivor 10)."""

    _lab_was_due: bool | None = None
    """Whether the lab was due to run at the last publish. ``None`` before any
    publish with a lab attached; the features row says "idle" when False."""

    _watch_cache: tuple = ()
    """``(view, payload)`` -- the watchlist computed for one published view."""

    _view_parts: tuple = ()
    """The exact objects ``publish_cycle`` bound, for an identity check.

    Identity rather than equality, and the objects rather than their ``id()``:
    a recycled id would silently certify a view as current, which is the
    failure this whole class is about.
    """

    _ro_lock: threading.Lock = field(default_factory=threading.Lock, repr=False)
    """Serialises the dashboard's PRIVATE read-only ledger connection.

    A web-only lock: the trading loop never takes it, so a slow dashboard read
    cannot make the loop wait on anything (``_ro_read``).
    """

    _ro_conn: sqlite3.Connection | None = field(default=None, repr=False)
    """The dashboard's own read-only connection to the ledger file, or ``None``.

    Opened lazily by ``_ro_read`` and closed on any ``sqlite3.Error`` so the next
    request reopens it. It is a second connection, not the loop's: in WAL mode a
    reader on its own connection neither blocks the writer nor waits for it, and
    ``write_lock()`` exists only because two threads share ONE connection.
    """

    _ro_path: str | None = field(default=None, repr=False)
    """The ledger file's path, taken once per process from ``PRAGMA
    database_list`` on the shared connection. ``""`` is an in-memory ledger
    (no file to open); ``None`` is not yet asked."""

    _ledger_cache: dict = field(default_factory=dict, repr=False)
    """``{name: (view, market_date, payload)}`` -- ledger-derived values
    computed once per published view and Eastern date, whatever the number of
    open tabs. Ages are never cached: they are computed per request from the
    cached instants, so a stalled loop cannot freeze an age."""

    def record_cycle(self, result: CycleResult, *, keep: int = 200) -> None:
        self.cycles.append(result)
        del self.cycles[:-keep]
        self.last_heartbeat = dt.datetime.now(dt.UTC)

    def publish_cycle(self, result: CycleResult, *, marks: dict[str, float],
                      snapshot: ChainSnapshot | None,
                      clusters: list[NewsCluster] | None,
                      keep: int = 200) -> CycleView:
        """Publish one cycle to the dashboard in a single act.

        **This is the writer half of the tearing fix.** Its caller is
        ``app.TradingLoop.run_once``, once per cycle after the tick, as
        ``self.dashboard.publish_cycle(result, marks=..., snapshot=...,
        clusters=...)``; it replaced four separate rebinds. The docstring here
        said it had "no caller yet" long after that edit landed
        (BLIND-RUN-BCD-W5, survivor 16).

        ``engine.marks()`` is still evaluated first by the caller and still
        refreshes ``marks_detail`` on the way through; what this changes is that
        the dashboard becomes readable as cycle N only once all of cycle N is
        present.

        It also takes two per-cycle witnesses a reader cannot take for itself:
        whether ``propose`` re-ranked this cycle (see
        :attr:`_signals_last_published`) and whether the lab ran on a new chain
        (see :attr:`_lab_missed`). Both are identity comparisons and neither can
        raise.

        The individual attributes are still assigned, in the same order and
        with the same meanings, so anything that reads them directly -- inside
        this module or outside it -- keeps working unchanged. The view is bound
        last, which is what makes it the barrier: a reader either sees a view
        that is current, or falls back to capturing, and never a view that
        describes a cycle the attributes have moved past.
        """
        previous_snapshot = self.snapshot
        self.record_cycle(result, keep=keep)
        self.marks = marks
        self.prior_snapshot = previous_snapshot
        self.snapshot = snapshot
        self.clusters = list(clusters or [])
        # Did propose run? It rebinds `signals` to a new list on every call
        # (cleared on entry, rebound again at the ranker), so the same object
        # as last publish means propose was never called this cycle.
        self._signals_current = self.signals is not self._signals_last_published
        self._signals_last_published = self.signals
        # Did the lab run on a new chain it was DUE to run on? See `_lab_due`.
        lab = self.lab
        count = getattr(lab, "cycles", None) if lab is not None else None
        if lab is None or not isinstance(count, int):
            self._lab_seen, self._lab_missed = (), 0
            self._lab_was_due = None
        else:
            last_count = self._lab_seen[0] if self._lab_seen else None
            due = _lab_due(result, snapshot, previous_snapshot,
                           getattr(self, "market_view", None))
            if last_count is not None and count == last_count and due:
                self._lab_missed += 1
            elif last_count is None or count != last_count:
                self._lab_missed = 0
            # Not due and not moved: no evidence either way, so the count is
            # left where it stands -- neither a miss nor a recovery.
            self._lab_seen = (count,)
            self._lab_was_due = due
        view = _capture_view(self, reads=1)
        # Built from the state this method has just finished writing, so its
        # parts agree by construction. `_capture_view` still computes the
        # content check, and if it fails here it is not a torn read -- it is
        # the engine disagreeing with itself, which is worth saying either way,
        # so the answer is kept rather than overwritten with an optimistic one.
        object.__setattr__(view, "published", True)
        self._view_parts = (result, self.marks, self.snapshot, self.clusters)
        self._view = view
        return view

    def publish_watch(self, reading: WatchReading) -> WatchReading:
        """Publish what the held-position watch read, in one act.

        One rebind of an immutable reading. It does NOT touch the cycle: ``cycles``, ``marks``,
        ``snapshot``, ``clusters`` and the published view are exactly the cycle's, because the
        watch reads three contracts and a three-row book assigned there would blank every panel
        that reads a whole one. The overlay is applied on the way OUT, per request
        (:func:`_marks_with_watch`), and only for a contract whose dated watch mark is newer than
        the cycle's dated mark of it.
        """
        self.watch = reading
        return reading

    @property
    def view(self) -> CycleView:
        """The cycle every handler should read, captured once per request.

        Returns the writer's published view when there is one and it still
        describes what this object holds, and otherwise assembles one. The
        identity check is what makes the fallback automatic: a publisher that
        sets the view and then rebinds a part behind its back -- a half-done
        migration, a test reaching in -- has left the view describing a cycle
        that no longer exists, and serving it would be exactly the torn read
        this class exists to prevent.
        """
        published = self._view
        if published is not None:
            live = (self.cycles[-1] if self.cycles else None,
                    self.marks, self.snapshot, self.clusters)
            if len(self._view_parts) == len(live) and all(
                    a is b for a, b in zip(self._view_parts, live, strict=True)):
                return published
        return _capture_view(self)

    @property
    def is_live(self) -> bool:
        """Whether the bot is actually running.

        A dashboard that looks fine while the bot is dead is worse than one that
        is obviously broken.
        """
        if self.last_heartbeat is None:
            return False
        age = (dt.datetime.now(dt.UTC) - self.last_heartbeat).total_seconds()
        return age < _liveness_bound_s(self.config)

    @property
    def run_state(self) -> str:
        """``starting`` | ``live`` | ``stale``.

        "Not running" was shown whenever the heartbeat was missing, which
        includes the ordinary case of a process that has started and not yet
        finished its first cycle — and the first cycle is the slow one, since
        every feed is fetched cold. Reporting a healthy startup as a dead bot
        trains the operator to ignore the indicator, which defeats it.

        A stale heartbeat is still reported as stale. The distinction is only
        between "has not started yet" and "has stopped".
        """
        if self.last_heartbeat is None:
            wd = self.watchdog
            if wd is not None and getattr(wd, "beats", 0) == 0:
                return "starting"
            return "stale"
        return "live" if self.is_live else "stale"


def _lab_due(result: object, snapshot: object, previous_snapshot: object,
             market_view: object) -> bool:
    """Whether ``app._run_lab`` should have run the books on this cycle.

    The lab's own refusals, in its own order, read off what the publisher can
    see. It returns without running when the snapshot is the one it already
    traded, and -- when the desk did not propose on this snapshot -- when the
    level may not close, which is L0: a shut market or an unreachable venue.
    The engine keeps refetching the chain after the close (every
    ``closed_chain_poll_s``), so "a new chain arrived" alone is not evidence
    the lab should have moved; that reading called a healthy lab DOWN from
    about 16:45 ET until the next open (review of BLIND-RUN-BCD-W5, survivor
    10).

    An unreadable level is not evidence of a fault either, so it is "not due":
    the count stays where it was rather than climbing toward DOWN. Never
    raises.
    """
    if snapshot is None or snapshot is previous_snapshot:
        return False
    if getattr(market_view, "snapshot", None) is snapshot:
        # The desk proposed on this chain and published the view; the lab
        # runs on it whatever the level.
        return True
    may_close = getattr(getattr(result, "level", None), "may_close", None)
    return may_close is True


def _mirror_unkeyed_clause(mirror: Mapping[str, Any]) -> str:
    """" (plus N rows of tables with no unique index that are never copied: names)", or "" when none (P-13, D5).

    ``behind_rows`` counts only rows the mirror CAN copy; a table with no unique index in Postgres (``gex_levels``:
    15,076 rows) can never be copied and is named in ``behind_unkeyed`` with its rows in ``behind_unkeyed_rows``
    (``PostgresMirror.status``). The features row said "LIVE ... 0 rows behind" beside it. A status without the keys
    (an older mirror) claims nothing."""
    try:
        rows_ = int(mirror.get("behind_unkeyed_rows") or 0)
        names = ", ".join(sorted(str(t) for t in (mirror.get("behind_unkeyed") or {})))
    except (TypeError, ValueError):
        return ""
    if rows_ <= 0:
        return ""
    return (f" (plus {rows_} rows of tables with no unique index that are never copied: {names})")


def _derived_feature_rows(
        state: DashboardState) -> dict[str, tuple[str, str | None, str]]:
    """Registry rows read off this process, keyed by feature name.

    The three rows below are the ones a hand-maintained table gets wrong,
    because each describes a subsystem that is attached to the dashboard state
    at startup: whether it is there is a fact this function can check, and a
    fact a comment cannot. The evidence is counted rather than quoted for the
    same reason -- "12 books" from ``len(lab.books)`` cannot go stale the way
    "no module in src/tbot" did.

    ``None`` for the subsystem is reported OFF rather than BUILDING. The agent
    layer with no ``OPENROUTER_API_KEY`` is switched off, not unfinished, and
    the deterministic path is the floor that does not need it.
    """
    today = market_date(dt.datetime.now(dt.UTC)).isoformat()
    rows: dict[str, tuple[str, str | None, str]] = {}

    lab = getattr(state, "lab", None)
    missed = int(getattr(state, "_lab_missed", 0) or 0)
    if lab is None:
        rows["strategy lab"] = (
            "OFF", today,
            "shadow_learning/research/lab.py is built and wired through app.build; no board is "
            "attached to this process, so lab_enabled is off")
    elif missed >= LAB_MISSED_CYCLES:
        # Attached is not running. `app._run_lab` only logs when the stage
        # raises, so a lab failing every cycle read LIVE here for as long as
        # the board was attached (BLIND-RUN-BCD-W5, survivor 10). The evidence
        # is its own cycle count not moving across new chains.
        rows["strategy lab"] = (
            DOWN, today,
            f"attached, and its cycle count has not moved across the last "
            f"{missed} cycles that brought a new chain -- the stage is failing "
            f"or not being called; see the log for 'strategy lab failed'")
    else:
        books = len(getattr(lab, "books", ()) or ())
        # Idle is said, not hidden under "scored every cycle": on a halted
        # desk or a carried-forward chain the lab declines by design.
        idle = ("; idle this cycle -- no new chain, or the desk is halted "
                "(L0), where the lab does not run by design"
                if getattr(state, "_lab_was_due", None) is False else "")
        rows["strategy lab"] = (
            "LIVE", today,
            f"{books} books scored on every new chain the desk may act on, "
            f"against the proposer's own "
            f"view, {getattr(lab, 'cycles_run', getattr(lab, 'cycles', 0))} "
            f"cycles recorded across every restart; /api/lab serves the "
            f"leaderboard with a readiness verdict and a per-cycle heartbeat "
            f"per row{idle}")

    # The historical event study, from the file the study writes (EV-2).
    rows["historical event study"] = _event_study_feature_row(state, today)

    # The Postgres mirror, from its own published reading. The row used to be
    # a hand-written LIVE with "24 tables mirrored" while `/api/resilience`
    # served the mirror's status -- 10 tables, and on a host with no
    # credentials, disabled (BLIND-RUN-BCD-W5, survivor 10).
    mirror = getattr(state, "mirror_status", None)
    if not isinstance(mirror, Mapping):
        rows["Postgres storage"] = (
            "OFF", today,
            "no mirror status has been published to this dashboard -- either "
            "no cycle has finished or no mirror is constructed in this process "
            "-- so whether anything is mirrored is not established; SQLite "
            "remains the system of record")
    else:
        tables = mirror.get("tables")
        n = len(tables) if isinstance(tables, list | tuple) else None
        counted = f"{n} tables" if n is not None else "an uncounted set of tables"
        if not mirror.get("enabled"):
            rows["Postgres storage"] = (
                "OFF", today,
                f"the mirror is disabled in this process (no credentials, or "
                f"switched off); {counted} would be mirrored; SQLite remains "
                f"the system of record")
        elif not mirror.get("connected"):
            rows["Postgres storage"] = (
                DOWN, today,
                f"enabled and NOT CONNECTED: {mirror.get('last_error') or 'no error recorded'}; "
                f"{mirror.get('behind_rows', 0)} rows behind{_mirror_unkeyed_clause(mirror)}; "
                f"the local ledger is unaffected and the mirror catches up from disk when it returns"
                f"{_settings_copy_clause(state)}")
        elif isinstance(mirror.get("stalled"), Mapping) and mirror.get("stalled"):
            # Connected is not working (hunk of W3-SCHEMA S3-2, 21 Nov 2026). A server that ANSWERED a catalogue
            # probe with an error keeps its link (D1), so `connected` stays True while no table can be copied: every
            # table is in `stalled` with its reason. Before S3-2 the link was closed and the row read DOWN; it must
            # not read LIVE now. The same holds for any other stalled table (a failed copy, a missing parent).
            stalled = mirror["stalled"]
            names = sorted(str(t) for t in stalled)
            shown = ", ".join(names[:3]) + (f" and {len(names) - 3} more" if len(names) > 3 else "")
            reason = str(next(iter(stalled.values())))
            rows["Postgres storage"] = (
                DOWN, today,
                f"connected but STALLED on {len(names)} table(s) ({shown}): {reason}; "
                f"{mirror.get('behind_rows', 0)} rows behind{_mirror_unkeyed_clause(mirror)}; "
                f"the local ledger is unaffected and the mirror catches up from disk once Postgres answers"
                f"{_settings_copy_clause(state)}")
        else:
            rows["Postgres storage"] = (
                "LIVE", today,
                f"{counted} mirrored behind a local queue, "
                f"{mirror.get('behind_rows', 0)} rows behind{_mirror_unkeyed_clause(mirror)}, "
                f"{mirror.get('dropped', 0)} dropped; SQLite remains the "
                f"system of record{_settings_copy_clause(state)}")

    # The venue halt. Armed only against a venue that can go away.
    status = getattr(state, "venue_status", None)
    path = ("app.run_once takes one liveness reading per cycle before "
            "Engine.tick, which reads it through ops.health.venue_halt_reason "
            "into CapabilityLadder.evaluate")
    if status is None:
        rows["venue halt"] = (
            "OFF", today,
            f"{path}; nothing has published a venue reading to this dashboard, "
            f"so no venue is being watched in this process")
    elif not getattr(status, "remote", False):
        rows["venue halt"] = (
            "OFF", today,
            f"{path}; the venue in this process is {status.venue}, which is "
            f"the bot itself -- it publishes no liveness reading and cannot "
            f"go away, so the halt has nothing to fire on")
    else:
        live = bool(getattr(status, "connected", False))
        rows["venue halt"] = (
            "LIVE", today,
            f"{path}; {status.venue} is remote and last read as "
            f"{'answering' if live else 'NOT ANSWERING'}. While it is "
            f"unreachable the desk sends nothing at all -- entries and exits "
            f"alike -- and an open position cannot be closed")

    agents = getattr(state, "agents", None)
    wired = "reached from app.build through _build_agents into state.agents"
    if agents is None:
        rows["LLM rotation"] = (
            "OFF", today,
            f"{wired}; no panel is attached to this process, so the layer is "
            f"off and the deterministic path decides at its own ceiling")
        rows["LLM agent panel"] = rows["LLM rotation"]
    else:
        rows["LLM rotation"] = (
            "LIVE", today,
            f"{wired}; FreeFirstRouter picks the model and the quota ledger "
            f"bounds the spend")
        rows["LLM agent panel"] = (
            "LIVE", today,
            f"{wired}; the proposer reads the panel's view each cycle and no "
            f"number it emits is ever treated as a measurement")
    return rows


def _age(ts: dt.datetime | None) -> float | None:
    if ts is None:
        return None
    return (dt.datetime.now(dt.UTC) - ts).total_seconds()


def _regular_session_open(now: dt.datetime) -> bool:
    """Is a regular session open at ``now``? From the exchange calendar, never a
    typed 09:30 and 16:00 (a half day closes at 13:00)."""
    sess = session_for(market_date(now))
    return sess is not None and sess.contains(now)


def _aware(ts: object) -> dt.datetime | None:
    """``ts`` if it is a timezone-aware datetime, else ``None``: a naive stamp is
    not guessed at, it is unknown."""
    return ts if isinstance(ts, dt.datetime) and ts.tzinfo is not None else None


DRIVE_VIEW_AHEAD_CYCLES = 1.5
"""The published view may be this many cycles newer than the drive reading before
the proposer is called not reached. One cycle is the ordinary skew between the
reading's stamp and the view's; a second is a cycle that published without it."""

DRIVE_STALE_CYCLES = 3
"""A drive reading older than this many cycles of SESSION time is stale."""


def _drive_freshness(at: object, view_at: object, now: dt.datetime,
                     cycle_s: float) -> tuple[bool | None, str, float | None]:
    """``(stale, why, age_s)`` for the opening-drive reading. Display only.

    The reading is rewritten only when the proposer is reached, so ``fires`` stayed
    true through four halted cycles (docs/audit/research/monday-rehearsal.md, the
    TEN-SEC row). Stale is decided in SESSION time, so the chip is not alarming all
    night and all weekend: with the market closed it is ``None`` (not applicable) and
    says so. In a session it is stale when the reading is older than three cycles of
    market time, when it is from an earlier session, or when the published view is
    newer than the reading by more than a cycle and a half (cycles kept publishing,
    the proposer was not reached). A naive stamp is not guessed at: age ``None``.
    """
    stamp = _aware(at)
    if stamp is None:
        return None, ("the reading carries no timezone-aware time, so its age is "
                      "unknown and is not guessed"), None
    age_s = round(max(0.0, (now - stamp).total_seconds()), 1)
    if not _regular_session_open(now):
        return None, "market closed", age_s
    if market_date(stamp) != market_date(now):
        return True, ("the reading is from an earlier session; this session's "
                      "proposer has not written one"), age_s
    held = market_seconds_between(stamp, now)
    if held > DRIVE_STALE_CYCLES * cycle_s:
        return True, (f"the reading is {held:.0f} s of market time old, more than "
                      f"{DRIVE_STALE_CYCLES} cycles of {cycle_s:.0f} s"), age_s
    view = _aware(view_at)
    if view is not None:
        behind = market_seconds_between(stamp, view)
        if behind > DRIVE_VIEW_AHEAD_CYCLES * cycle_s:
            return True, (f"cycles kept publishing but the proposer was not reached: "
                          f"the published view is {behind:.0f} s newer than this "
                          f"reading"), age_s
    return False, "", age_s


BALANCE_STALE_S = 3 * _BALANCE_REFRESH_S
"""A venue balance older than this is marked stale on the venue panel.

Three refresh gates: the adapter deliberately reuses the figure for one gate
(``tbot.broker.webull._BALANCE_REFRESH_S``, 300 s, so 900 s here), and a figure
that has missed three of them has not been refreshed at all. Read by NAME from
the broker module, which this module already imports for its switch names; no
client is built to do it.
"""


def _precedent_json(state: DashboardState, event_class: str) -> dict | None:
    """What happened last time news of this class arrived."""
    book = state.precedent
    if book is None:
        return None
    p = book.lookup(event_class)
    if p is None:
        return None
    return {
        "event_class": p.event_class, "sample": p.sample,
        "observed_sample": p.observed_sample, "median_move": p.median_move,
        "up_rate": p.up_rate, "direction": p.direction,
        "sufficient": p.sufficient, "trustworthy": p.trustworthy,
        "horizon_minutes": p.horizon_minutes, "describe": p.describe(),
    }


def _sample_and_rate(row: object) -> tuple[int, float | None]:
    """One learning row as ``(sample, hit_rate)``, however it was written.

    Tolerant of the shape rather than of the content: a row that cannot be read
    contributes nothing, because a malformed statistic must not become a
    confident one.
    """
    if isinstance(row, dict):
        sample, rate = row.get("sample", 0), row.get("hit_rate")
    elif isinstance(row, tuple | list) and len(row) == 2:
        sample, rate = row
    else:
        return 0, None
    if not isinstance(sample, int) or isinstance(sample, bool) or sample < 0:
        return 0, None
    return sample, float(rate) if isinstance(rate, int | float) else None


def _trigger_outcomes(state: DashboardState) -> dict[str, tuple[int, float | None]]:
    """Measured outcomes per watch trigger: ``{kind: (sample, hit_rate)}``.

    ``build_watchlist`` has read this since it was written and nothing has ever
    assigned it, so every row on the potential-buys panel reported a sample of
    zero and no hit rate, ranked on confidence alone, and carried an
    "unvalidated" tag that could never come off however much the bot learned.
    This is the writer.

    Two sources. A per-trigger breakdown under ``triggers`` is read wherever it
    exists; that is the only genuinely per-kind evidence and it wins. **Nothing
    produces it yet** -- ``LearningLoop.summary()`` has no such key, because no
    decision records the watch trigger that was binding when it was made -- so
    today every row takes the second source, and no row can lose its
    "unvalidated" tag until that writer exists. Said here rather than implied
    (BLIND-RUN-BCD-W5, survivor 5). The second source is the loop's own
    aggregate over resolved decisions, which supplies the count of outcomes
    behind the panel and no rate at all.

    The aggregate deliberately carries no rate. The share of the bot's decisions
    that made money is a real measurement and it is not the hit rate of watches
    waiting on volatility; attaching it to a kind it was never measured against
    would be inventing per-kind evidence out of a single number. Below the
    30-observation floor a rate is dropped and the count kept, so the row reads
    insufficient rather than confident.
    """
    out: dict[str, tuple[int, float | None]] = {}
    learning = state.learning if isinstance(state.learning, dict) else {}

    per_kind = learning.get("triggers")
    if isinstance(per_kind, dict):
        for kind, row in per_kind.items():
            sample, rate = _sample_and_rate(row)
            if sample:
                out[str(kind)] = (sample, rate if sample >= MIN_SAMPLE else None)

    resolved, _ = _sample_and_rate({"sample": learning.get("usable", 0)})
    if resolved:
        for kind in Trigger:
            out.setdefault(str(kind), (resolved, None))
    return out


def _blocker_flow(view: CycleView, config: dict,
                  portfolio: object | None = None) -> tuple[float | None, str]:
    """The flow factor of the best candidate the decision path would consider.

    This was the literal ``0.95`` for as long as the panel existed, on the one
    panel whose entire job is to explain why the bot is not trading. Measured on
    the 2026-09-03 capture the real figure is 0.85, so the constant overstated
    the reachable ceiling by 12% and named the wrong binding factor whenever the
    truth sat between the two.

    The candidate set is the decision path's own: affordable first and liquid by
    R3's predicate, both applied before anything is scored. Skipping the
    liquidity gate reads 0.95 off a contract with 5 open interest that R3
    rejects on sight, which would be a fabricated number arrived at honestly.

    Returns ``None`` when there is no candidate to measure. Unknown is not 0.95.

    Takes the caller's :class:`CycleView` rather than the state, so the book it
    measures flow off is the same book the panel's data factor was scored
    against. Reading ``state.snapshot`` a second time inside the request could
    pick up the next cycle's book halfway through building one answer.
    """
    snap = view.snapshot
    if snap is None:
        return None, "no chain snapshot to measure volume against"
    cfg = {**DEFAULTS, **(config or {})}
    # The desk's own funnel, every filter the proposer applies before it
    # ranks (BLIND-RUN-BCD-W5, survivor 1). This read `affordable_cap` with no
    # marks, `week_table` from 0 DTE, the MID against the cap and
    # `_flow_factor` with no peers -- so the panel explaining why the bot is
    # not trading took its flow factor from a 0DTE contract the desk never
    # buys, and read it optimistic, since the peer median can only lower it.
    #
    # The same predicates as `app._candidate_universe` and the proposer: the
    # cap on the cycle's marks, R18's one-day tenor floor, R3's liquidity gate,
    # and the ASK against the cap as the proposer tests it (app.py,
    # `quote.ask * 100.0 > cap`). The rows come from the same `week_table` call
    # `build_view` makes for the engine's universe, unknown volume admitted.
    #
    # NOT YET APPLIED: R4's delta band (`single_leg_delta_min`/`_max`). Two
    # tests outside this change pin the panel's flow factor to
    # TSLA260904C00402500, whose delta is 0.0791 against the 0.08 floor -- a
    # contract the desk refuses -- so applying the band here moves the panel to
    # 0.55 and fails them. Stated rather than hidden, and carried as a strict
    # xfail in tests/test_the_blockers_panel_measured_a_contract_the_desk_
    # never_buys.py so it fails loudly the day the band is applied.
    cap = affordable_cap(cfg, portfolio, dict(view.marks) or None)
    tenor_floor = 1
    by_symbol = {q.occ_symbol: q for q in snap.quotes}
    rows = []
    for r in week_table(snap, market_date(snap.snapshot_ts),
                        max_dte=cfg.get("max_dte", 45),
                        limit=len(snap.quotes) or 1, near_spot=0.25,
                        admit_unknown_volume=True):
        q = by_symbol.get(r.occ_symbol)
        if q is None or r.dte < tenor_floor or r.cost > cap:
            continue
        if not passes_liquidity(q, cfg):
            continue
        if q.ask is None or q.ask * 100.0 > cap:
            continue
        rows.append(r)
        if len(rows) >= 400:
            break
    if not rows:
        return None, (f"no contract at or under ${cap:.2f} passes the desk's "
                      f"tenor floor, liquidity gate and ask cap")
    # The other factors on this panel are identical across contracts, so the
    # contract with the strongest flow is the best candidate, and it is scored
    # for an up view because that is the direction the chart factor beside it
    # reads. Against its tenor's peers in this same candidate set, exactly as
    # `rank_contracts` scores it.
    baselines = flow_baselines(rows)

    def scored(r):
        return _flow_factor(r, "up", peers=baselines.get(tenor_bucket(r.dte)))

    best = max(rows, key=lambda r: scored(r)[0])
    factor, why = scored(best)
    return factor, f"{best.occ_symbol}: {why} (best of {len(rows)} candidates)"


NEWS_NOT_POLLED = ("news was not polled", "news: ")
"""The engine's own words for a cycle that took no news reading: the ingest
budget skip, and a poll that raised. Matched on the wording ``Engine.tick``
records on ``CycleResult.errors``, as ``NORMAL_CYCLE_NOTES`` is; if the wording
changes this stops matching and the news factor goes back to reading as
measured -- the pre-fix behaviour, not a new failure."""


def _news_was_polled(cycle) -> bool:
    """Whether the cycle took a news reading at all. Unknown (no cycle) is
    treated as polled, which is what the panel did before it could tell."""
    errors = getattr(cycle, "errors", None) or ()
    return not any(isinstance(e, str) and (NEWS_NOT_POLLED[0] in e
                                           or e.startswith(NEWS_NOT_POLLED[1]))
                   for e in errors)


def _news_skip_reason(cycle) -> str:
    for e in getattr(cycle, "errors", None) or ():
        if isinstance(e, str) and (NEWS_NOT_POLLED[0] in e
                                   or e.startswith(NEWS_NOT_POLLED[1])):
            return e
    return "the engine recorded no reason"


def _break_even_for(r, quote=None, rules: ExitRules | None = None) -> float | None:
    """What this contract needs to hit before it pays, or None if unmeasurable.

    **A ROUND TRIP IS SPREAD PLUS DECAY, and the first version of this charged
    only the spread.** That understated the bar badly: measured on
    TSLA260921C00370000 with a $170 premium and a $2.00 spread, spread-only gives
    **51.2%** while charging the decay of a two-hour hold gives **87.7%** -- 36.6
    points of understatement on the one number an operator was told to read as
    "what this contract needs before it pays". `app._hit_rate_needed`, the
    system's own ranking arithmetic, has always charged both; this panel showed
    the smaller of two numbers for the same contract.

    Decay is taken from the quote's own theta where the vendor publishes one,
    and from ``ExitRules.assumed_daily_decay`` where it does not -- the measured
    worst case rather than zero, because "unknown is not zero" and reading an
    absent theta as free is exactly how a hold becomes unmanaged.

    ``rules`` is the engine's own published :class:`ExitRules`, when the
    caller has one (``_buy_context``'s ``"exit_rules"``); ``ExitRules()`` --
    the previous, unconditional behaviour -- only when it does not. A
    hardcoded default here silently ignored any operator tuning of
    ``assumed_daily_decay`` or ``max_hold_hours``, the exact defect
    ``DashboardState.exit_rules``'s own docstring exists to close
    (BLIND-RUN-REST3 survivor api-1#17).
    """
    from tbot.research.readiness import breakeven_win_rate
    from tbot.risk.exits import SESSION_HOURS, ExitRules

    cost = getattr(r, "cost", None)
    friction = getattr(r, "friction", None)
    if not cost or cost <= 0 or friction is None:
        return None
    rules = rules if rules is not None else ExitRules()
    mid = getattr(r, "premium", None)
    theta = getattr(quote, "theta", None) if quote is not None else None
    if theta is not None and theta < 0:
        daily = abs(float(theta))
    elif mid:
        daily = rules.assumed_daily_decay * float(mid)
    else:
        return None
    decay = daily * (rules.max_hold_hours / SESSION_HOURS) * 100.0
    try:
        return breakeven_win_rate(0.5 * cost, 0.5 * cost,
                                  float(friction) + decay)
    except Exception:
        return None


def _week_row(r, quote, ctx: dict) -> dict:
    """One week-table row, with how close the bot is to buying it.

    ``ask_cost`` is carried because the proposer tests the **ask** against the
    cap while the affordability funnel tested the mid. A contract at mid $7.90
    and ask $8.20 clears the first and is dropped by the second, so a row
    without it would render BUYING for something that is never proposed.
    """
    state = buy_state(
        occ_symbol=r.occ_symbol, dte=r.dte, cost=r.cost,
        ask_cost=(r.ask * 100.0 if r.ask else None),
        friction=r.friction, quote=quote,
        signal=ctx["signals"].get(r.occ_symbol),
        watch=ctx.get("watches", {}).get(r.occ_symbol),
        held_quantity=ctx["held"].get(r.occ_symbol, 0),
        threshold=ctx["threshold"], cap=ctx["cap"], config=ctx["config"],
        dry_run=ctx["dry_run"], may_open=ctx["may_open"],
    )
    return {
        "symbol": r.occ_symbol, "strike": r.strike, "right": r.right,
        "expiry": r.expiry.isoformat(), "dte": r.dte,
        "premium": r.premium, "cost": r.cost,
        "ask_cost": (r.ask * 100.0 if r.ask else None),
        "spread_fraction": r.spread_fraction,
        "volume": r.volume, "open_interest": r.open_interest,
        "vol_oi": r.vol_oi, "gex": r.gex, "delta": r.delta,
        "iv": r.iv, "friction": r.friction,
        "unusual": r.unusual, "bias": r.bias,
        # THE BAR THIS CONTRACT HAS TO CLEAR, on every row and every cycle.
        #
        # `buy.confidence` only exists once a contract has been RANKED, which
        # needs a strategy to have formed a view -- so the operator asked for a
        # confidence per contract and got a column of dashes on every cycle
        # where nothing had a view, which is most of them.
        #
        # This is the honest always-available number: the hit rate this
        # specific contract needs before it pays, which varies with its own
        # premium and spread (measured live: 51.9% at $160.50/$3.00 against
        # 52.7% at $73.50/$2.00). It is NOT a claim that the contract will go
        # up -- direction was measured at ~50% and this module does not pretend
        # otherwise -- it is what the contract costs to be right about.
        #
        # `breakeven_win_rate` is reused rather than reimplemented: the same
        # geometry lives in `app._hit_rate_needed` and a second copy of a
        # decision is a second decision. Verified to reproduce ExitRules' own
        # `0.5 + c/P` exactly across the live book.
        "break_even": _break_even_for(r, quote, ctx.get("exit_rules")),
        "buy": state.as_dict(),
    }


def _buy_context(state, view: CycleView) -> dict:
    """Everything `buy_state` needs, gathered once per request.

    Read from what the cycle published rather than recomputed. The threshold,
    the cap and the signals all travel together for the same reason: a state
    computed against a different bar than the one that produced it is a state
    the engine never held. They now travel in one :class:`CycleView` with the
    book the caller is rendering, which closes the last gap in that sentence --
    the signals were read from `state` while the rows came from
    `state.snapshot`, and those are two rebinds apart.
    """
    cfg = getattr(state, "config", None) or {}
    pf = state.portfolio
    held: dict[str, int] = {}
    if pf is not None:
        # Snapshot before iterating: the trading loop mutates this dict.
        for pos in list(getattr(pf, "positions", {}).values()):
            if getattr(pos, "quantity", 0):
                held[pos.occ_symbol] = pos.quantity
    level = view.level
    return {
        # An earlier cycle's ranking is not this cycle's, and painting BUYING
        # from it after the engine stopped proposing is the page asserting an
        # intention nothing holds (BLIND-RUN-BCD-W5, survivor 44). Unknown
        # (`None`) keeps the published list, exactly as before.
        "signals": (index_signals(list(view.signals))
                    if view.signals_current is not False else {}),
        "threshold": (view.signals_threshold
                      if view.signals_threshold is not None
                      else _threshold_in_force(state)),
        "cap": (view.signals_cap if view.signals_cap is not None
                else affordable_cap(cfg, getattr(state, "portfolio", None),
                                    view.marks)),
        "held": held,
        "config": cfg,
        "dry_run": bool(cfg.get("dry_run", True)),
        # Absent a cycle, assume opening is allowed rather than painting every
        # row as forbidden: a fresh process has not yet decided anything, and
        # "the ladder forbids it" would be a claim about a level nobody set.
        "may_open": bool(getattr(level, "may_open", True)) if level else True,
        # The engine's own exit rules when published, `ExitRules()` when not
        # -- the same fallback `/api/positions` already uses and already
        # labels. `_break_even_for` used to hardcode `ExitRules()`
        # unconditionally, so a non-default `assumed_daily_decay` or
        # `max_hold_hours` never reached the one number on this panel that
        # depends on them (BLIND-RUN-REST3 survivor api-1#17).
        "exit_rules": getattr(state, "exit_rules", None) or ExitRules(),
    }


def _threshold_in_force(state: DashboardState) -> float:
    """The threshold the engine is actually deciding with, not the module default.

    `/api/blockers` and `/api/signals` judged reachability against the operator's
    0.75 while learning mode decides at `learning_act_threshold`. So the panel
    whose whole job is explaining why the bot is not trading was measuring
    against a bar the bot was not using -- reporting "not reachable" for signals
    that would in fact have traded, and quoting a percentage nothing in the
    system compares to.
    """
    cfg = getattr(state, "config", None) or {}
    if cfg.get("learning_mode", True):
        try:
            return float(cfg.get("learning_act_threshold", ACT_THRESHOLD))
        except (TypeError, ValueError):
            return ACT_THRESHOLD
    return ACT_THRESHOLD


def _news_instrumentation(
    cluster: NewsCluster | None,
    score: Any,
    capping: Mapping[str, Any] | None,
    now: dt.datetime,
    *,
    cluster_count: int,
) -> dict[str, Any]:
    """How close the best story of this cycle got, and what stopped it.

    **The defect this exists for.** The bot scored ~300 clusters a cycle and
    published one rounded number for the best of them. Nothing said what R, C
    and D were, how many independent origins were behind it, which clock it was
    decaying on, or which of the three terms was the one holding it down. So
    after a fortnight in which no story ever cleared the bar there was no
    record of *how* it failed -- and a term with no record is a term nobody can
    improve. "Report what was measured" is the whole of this function.

    It measures nothing itself: every number arrives already scored by
    ``score_cluster``, and the capping term is the one ``/api/news_to_trade``
    publishes, from the same helper. A second implementation of a decision is a
    second decision.

    Absent everything is ``available: False`` with a stated reason, never a row
    of zeroes: "no story scored 0%" and "no story was scored" are different
    facts and only one of them is about the news.
    """
    if cluster is None or score is None:
        return {
            "available": False,
            "cluster_count": cluster_count,
            "note": ("no Tesla-relevant cluster to score this cycle"
                     if not cluster_count else
                     "clusters were built but none could be scored"),
        }
    first = cluster.first_seen
    half_life = HALF_LIFE_S.get(cluster.event_class, DEFAULT_HALF_LIFE_S)
    items = list(cluster.items)
    return {
        "available": True,
        "cluster_count": cluster_count,
        "cluster_id": cluster.cluster_id,
        "headline": items[0].title if items else "",
        "event_class": str(cluster.event_class),
        "confidence": round(float(score.confidence), 4),
        "components": {k: round(float(v), 4)
                       for k, v in score.components.items()},
        "origin_count": len(cluster.origins),
        "origins": sorted(cluster.origins),
        "item_count": len(items),
        # The one route that reaches corroboration 1.0 from a single origin.
        # Published rather than inferred from the origin count, because the
        # origin count is exactly what got this wrong before.
        "is_tier1": any(i.is_tier1 for i in items),
        "age_s": (round((now - first).total_seconds(), 1)
                  if first is not None else None),
        "half_life_s": half_life,
        "capping": capping,
        "capped_by": score.capped_by,
        "note": ("R x C x D as `score_cluster` computed it this cycle; the "
                 "smallest term is what is holding the story down"),
    }


def _recorded_news_ceiling(state: DashboardState) -> dict[str, Any]:
    """The best news confidence this source list has ever actually produced.

    **The defect this exists for.** ``/api/blockers`` published
    ``ceiling_with_perfect_news = 1.0 x flow x chart x data`` and called the
    cycle reachable whenever that cleared the bar. The 1.0 is the *arithmetic*
    maximum of ``R x C x D``, and it is attainable only by a tier-one item,
    whose corroboration short-circuits to 1.0 from a single origin. With the
    live terms the theoretical ceiling came to 0.628 against a 0.40 bar, so the
    panel reported ``reachable: true`` and "waiting for a strong enough story"
    on every cycle of a fortnight in which **no story ever got close**: 473
    clusters recorded, best confidence 0.3340, zero above 0.40. The panel whose
    entire job is naming the constraint was naming the story when the
    constraint was the source list.

    So this reads what the source list has *demonstrated*, from the ledger
    ``news_store.record_cycle`` has been writing every cycle -- peak confidence
    per cluster, which is deliberately the value a trigger would have fired on
    rather than the decayed latest one. Provenance travels with it: the number
    arrives with its sample count and the name of the table it came from, and
    it is never blended with the theoretical ceiling beside it.

    **Below the sample floor it is reported as insufficient, never as a
    finding**, and an unreadable or absent ledger is ``available: False`` --
    not a zero. Unknown is not zero, and "no measurement" must never harden
    into "the ceiling is nothing".

    Read-only, like everything here, and it never raises: one SELECT under the
    shared write lock, and a ledger that cannot be read says so.

    **Upstream and downstream, named rather than assumed.** The input is
    written by ``Application._record_news`` -> ``news_store.record_cycle``,
    once per 60-second cycle, after ``engine.tick`` has returned; it is gated
    on ``news_persistence_enabled``, and with persistence off the table stays
    empty, which reads here as *nothing recorded* and never as *nothing
    scores*. The connection is the loop's own, handed to the dashboard at
    ``app.py``'s ``dashboard.conn = conn``. The output is consumed by
    ``reachLine`` in ``web/static/index.html``, visible in the "Why it is not
    trading" section on the page's five-second poll. Across a restart the
    measured ceiling survives, because local disk is the primary store and the
    ledger keeps each cluster's **peak** confidence rather than its latest --
    the value a trigger would have fired on. Nothing here is per-venue.
    """
    import sqlite3

    out: dict[str, Any] = {
        "available": False,
        "best_confidence": None,
        "sample": None,
        "sample_floor": MIN_SAMPLE,
        "sufficient": False,
        "source": ("news_cluster ledger, reliability x corroboration x recency "
                   "per cluster, before the capability ceiling"),
        "note": ("no news ledger attached, so what this source list has "
                 "actually produced cannot be read"),
    }
    conn = getattr(state, "conn", None)
    if conn is None:
        return out
    try:
        with write_lock():
            # The RAW product, not the stored `confidence`.
            #
            # `confidence` is written capped at the cycle's capability ceiling,
            # which is 0.0 at L2/L1/L0 -- so a story that scored 0.962 during a
            # degraded cycle is recorded as 0.0. Measured on the live ledger:
            # 90 of 486 rows carry a positive r*c*d with a stored confidence of
            # zero. Taking max(confidence) therefore answers "the best after the
            # ladder clipped it", and reports the LADDER's worst moments as the
            # SOURCE LIST's ceiling.
            #
            # "Periods when the system was degraded are excluded. An outage is
            # not a market condition." r*c*d is the scorer's own product and
            # reconstructs the uncapped value exactly -- verified against every
            # unclipped row on the live store.
            row = conn.execute(
                "SELECT max(r_component * c_component * d_component), count(*) "
                "FROM news_cluster WHERE r_component IS NOT NULL "
                "AND c_component IS NOT NULL AND d_component IS NOT NULL"
            ).fetchone()
        # Indexed rather than named: the loop's connection sets a row factory
        # and a test's need not, and a panel must not depend on which.
        best = row[0] if row is not None else None
        sample = int(row[1]) if row is not None else 0
    except (sqlite3.Error, IndexError, ValueError, TypeError, KeyError) as exc:
        log.warning("recorded news ceiling not readable: %s", exc)
        return {**out, "note": f"the news ledger could not be read: {exc}"}

    if sample <= 0 or best is None:
        return {**out, "available": True, "sample": sample,
                "note": ("the news ledger is empty; nothing has been recorded "
                         "yet, which is not the same as nothing scoring")}
    sufficient = sample >= MIN_SAMPLE
    return {
        "available": True,
        "best_confidence": round(float(best), 4),
        "sample": sample,
        "sample_floor": MIN_SAMPLE,
        "sufficient": sufficient,
        "source": ("news_cluster ledger, reliability x corroboration x recency "
                   "per cluster, before the capability ceiling"),
        "note": (
            f"best of {sample} recorded clusters, each at the peak confidence "
            f"it ever reached"
            if sufficient else
            f"{sample} recorded cluster(s), below the {MIN_SAMPLE}-observation "
            f"floor: reported as insufficient rather than as a finding"),
    }


# ------------------------------------------------ news -> trade, per story
_CAPPING_TERM: dict[str, tuple[str, str]] = {
    "R": ("source reliability",
          "no tier-one outlet is carrying this story yet"),
    "C": ("corroboration",
          "needs a second independent outlet on one story"),
    "D": ("recency",
          "the story is decaying; nothing new has landed on it"),
}
"""The three terms ``score_cluster`` multiplies, and what would fix each.

The corroboration sentence is ``/api/blockers``' own wording, character for
character. The two panels are naming one constraint on one number, and an
operator reading both must not be told two different things about it.
"""


def _capping_term(
        components: Mapping[str, float] | None) -> dict[str, Any] | None:
    """Which term of the published ``R x C x D`` product is holding a story down.

    ``score_cluster`` multiplies source reliability, corroboration and recency,
    so one weak term caps a story's score exactly as one weak factor caps the
    product ``/api/blockers`` names. This *names the smallest published term*.
    It computes no score of its own: the numbers arrive already scored.

    ``None`` when the components were not published, which reads as "this
    cannot be said" and never as "nothing is capping it".
    """
    known = {k: v for k, v in (components or {}).items() if v is not None}
    if not known:
        return None
    term = min(known, key=lambda k: known[k])
    label, fix = _CAPPING_TERM.get(term, (term, ""))
    return {"term": term, "label": label,
            "value": round(float(known[term]), 3), "fix": fix}


def _news_to_trade(
    news_payload: Mapping[str, Any],
    blockers_payload: Mapping[str, Any],
    *,
    chart: Mapping[str, Mapping[str, Any]],
    chart_measured: bool,
    data_measured: bool,
    limit: int = 6,
) -> dict[str, Any]:
    """Per story: is this one going to make it buy, and if not, what is missing?

    Both halves of the answer were already being served and nothing put them
    together. ``/api/news`` publishes each cluster's confidence and the three
    components behind it; ``/api/blockers`` publishes the cycle's flow, chart
    and data factors and the bar in force. So the operator could read that the
    best story scores 0.097 and that the bot is at 0.061, and find nowhere at
    all the fact that the data factor is what takes the 37% out.

    Nothing here re-scores. Every confidence, direction, band and blocker is
    carried through verbatim from the reading ``/api/news`` published, every
    factor verbatim from ``/api/blockers``, and the only arithmetic is the
    product that endpoint already forms. A second implementation of a decision
    is a second decision, and this repository has paid for that twice:
    ``tests/test_news_to_trade_panel.py`` pins this product to ``current_best``
    so it cannot quietly become one.

    The one deliberate difference is the chart term. ``/api/blockers`` reads
    the chart for an *up* view because it names one constraint for the whole
    cycle; the engine reads it for the direction of the thing being scored
    (``decision.py`` calls ``regime.factor(direction)``), and so does this,
    because "does the chart confirm *this* story" is the question that was
    asked. For an up story the two agree exactly, which is what the test pins.
    """
    factors = {str(f.get("name")): f
               for f in (blockers_payload.get("factors") or ())}
    threshold = blockers_payload.get("threshold")

    flow = factors.get("flow") or {}
    flow_value = flow.get("value")
    # Unknown is not zero, and it is not the old optimistic 0.95 either.
    # `/api/blockers` has already decided what an unmeasurable flow factor is
    # carried through the product at, and states it in the payload. This reads
    # that decision rather than making a second one.
    flow_used = (flow.get("assumed_for_product")
                 if flow_value is None else flow_value)

    data = factors.get("data") or {}
    # An unread chain reaches `/api/blockers` as a data factor of 0.0, which is
    # right for its product and wrong to print here: rendered as a haircut it
    # would read as "the data is bad" when the truth is "no chain was fetched".
    # Carried as unmeasured instead, and then no product is formed at all --
    # an unmeasured factor must never produce a measured-looking score.
    data_value = data.get("value") if data_measured else None
    haircut = None if data_value is None else round(1.0 - float(data_value), 3)

    rows = [r for bucket in ("unscheduled", "unknown", "scheduled")
            for r in (news_payload.get(bucket) or ())]
    # The key `/api/news` already sorts each of its buckets by, applied across
    # all three so the operator reads one list. Not a new ranking: the same
    # key, over the same confidences, produced by the same scorer.
    rows.sort(key=lambda r: (-(r.get("confidence") or 0.0), r.get("age_s") or 0.0))

    stories: list[dict[str, Any]] = []
    for r in rows[:max(int(limit), 0)]:
        direction = r.get("direction") or "unclear"
        reading = dict(chart.get(direction) or chart.get("unclear") or {})
        reading["measured"] = chart_measured
        chart_factor = reading.get("factor")
        conf = r.get("confidence")

        combined = None
        if None not in (conf, flow_used, chart_factor, data_value):
            combined = round(float(conf) * float(flow_used)
                             * float(chart_factor) * float(data_value), 4)
        gap = (None if combined is None or threshold is None
               else round(float(threshold) - combined, 4))

        published = [str(b) for b in (r.get("blockers") or ())]
        cap = _capping_term(r.get("components"))

        # What is missing that could be fixed. The published blockers travel
        # separately and are rendered as stops rather than as gaps: a blackout
        # window or a scheduled event holds the story whatever it rates, so
        # listing it among the fixable things sends the operator at the wrong
        # one.
        missing: list[str] = []
        if cap and cap["fix"]:
            missing.append(cap["fix"])
        if reading.get("verdict") == "against":
            missing.append(str(reading.get("why")
                               or "the chart is against this direction"))
        if haircut is not None and haircut >= 0.05:
            missing.append(
                f"data quality is {float(data_value):.0%}, taking "
                f"{haircut:.0%} off every score this cycle")

        # What the ENGINE can act on this cycle. `/api/news` publishes the
        # rating twice: unclipped, for reading, and after the capability
        # level's ceiling -- 0.0 at L2/L1/L0. This read only the first, so on a
        # degraded cycle a 0.80 story "cleared the bar on this reading" while
        # the engine's own score for it was capped at zero (BLIND-RUN-BCD-W5,
        # survivor 7). `combined` stays the blockers product it is pinned to;
        # the ceiling decides whether it CLEARS.
        after = r.get("confidence_after_ceiling")
        capped_by_level = (after is not None and conf is not None
                           and float(after) < float(conf))
        acted = combined
        if capped_by_level and combined is not None:
            acted = round(float(after) * float(flow_used) * float(chart_factor)
                          * float(data_value), 4)
        clears = bool(acted is not None and threshold is not None
                      and acted >= float(threshold) and not published)
        if combined is None:
            verdict = ("cannot be scored: no chain was read this cycle"
                       if not data_measured else
                       "cannot be scored: a factor it needs was not measured")
        elif published:
            verdict = f"blocked: {published[0]}"
        elif capped_by_level and not clears:
            ceiling = news_payload.get("confidence_ceiling")
            verdict = (f"capped by the capability level: its ceiling is "
                       f"{float(ceiling):.0%} this cycle, so the engine scores "
                       f"this story at {float(after):.0%} and it cannot clear "
                       f"the bar -- {combined:.1%} is the reading, not the score"
                       if ceiling is not None else
                       f"capped by the capability level's ceiling at "
                       f"{float(after):.0%}, so it cannot clear the bar")
        elif clears:
            verdict = ("clears the bar on this reading — the risk engine "
                       "still decides whether anything is bought")
        else:
            verdict = (f"{combined:.1%} against a {float(threshold):.0%} bar"
                       if threshold is not None else f"{combined:.1%}")

        stories.append({
            "cluster_id": r.get("cluster_id"),
            "headline": r.get("headline"),
            "age_s": r.get("age_s"),
            "event_class": r.get("event_class"),
            "timing": r.get("timing"),
            "direction": direction,
            "band": r.get("band"),
            "action": r.get("action"),
            "sources": list(r.get("sources") or ()),
            "source_count": r.get("source_count"),
            "news_confidence": conf,
            "components": r.get("components"),
            "capping": cap,
            "chart": reading,
            "combined": combined,
            "gap": gap,
            "clears": clears,
            "blockers": published,
            "missing": missing,
            "verdict": verdict,
        })

    total = news_payload.get("total_clusters")
    fresh = news_payload.get("fresh_clusters")
    social = news_payload.get("social_count")
    # Absence is a state, not an empty box. "Nothing above the floor" is the
    # common reading and it has several different causes, which demand
    # different responses: no feed read at all, an archive with nothing recent
    # in it, and a page of message-board chatter are three situations, and a
    # blank panel renders all three identically.
    if stories:
        note = ""
    elif not total:
        note = ("no news clusters at all this cycle — nothing was read, which "
                "is not the same as nothing having happened")
    elif not fresh:
        note = (f"{total} clusters and none inside the "
                f"{news_payload.get('window_hours')}-hour window: this is an "
                f"archive, not breaking news")
    elif social:
        note = (f"{fresh} fresh clusters, all of them social chatter, which is "
                f"capped at 30% confidence and can never trade on its own")
    else:
        note = f"{fresh} fresh clusters and none of them reached this panel"

    binding_name = blockers_payload.get("binding_factor")
    binding = factors.get(str(binding_name)) or {}

    # Every key below has a reader in `renderNewsToTrade`, and every field the
    # page reads is served here. That is not a tidiness preference: this
    # repository has shipped `refresh_rates` with no callers, a `venue_status`
    # served and rendered with nothing writing it, and a `reconcile()` whose
    # return value was discarded -- five instances of one defect in a single
    # day, every one with passing tests.
    # `tests/test_news_to_trade_panel.py` walks both directions so a field
    # cannot be added to one side alone.
    return {
        "threshold": threshold,
        "stories": stories,
        "clearing": sum(1 for s in stories if s["clears"]),
        "considered": fresh,
        "total_clusters": total,
        "binding_factor": binding_name,
        "binding_fix": binding.get("fix") or "",
        "flow": {"value": flow_value, "used": flow_used,
                 "measured": flow_value is not None,
                 "why": flow.get("why"), "fix": flow.get("fix") or ""},
        "data": {"value": data_value, "measured": data_measured,
                 "haircut": haircut, "why": data.get("why"),
                 "fix": data.get("fix") or ""},
        "note": note,
    }


def _readiness_base_note(state: DashboardState, capital: float) -> str:
    """The sentence that says which number the readiness drawdown is measured against, and the float in force.

    P3-5 (W3-PAGE, 21 Nov 2026; his 19:13:40 ET decision, line 2: "only the dashboard's readiness text shows the
    $2,000 float"). ``capital`` is the SETTING (``cfg["capital"]``, $1,000): it is the base of the drawdown
    (``research/readiness.py``: the equity curve starts at ``starting_capital``), so the verdict is computed on it and
    this text says so. The float in force (``_effective_float``: the ledger's float once a capital event applies) is
    said beside it and is NOT used: a base change would move ``max_drawdown`` and needs his word. Text only; the verdict
    does not read this. A float that cannot be read is said so: unknown is not zero, and not the setting. Never raises.

    Fix round (F3 of the review). ``_effective_float`` falls back to the SETTING in three cases that are not a float
    read, and the first version called each of them "also the float in force": the capital record could not be read at
    boot (``capital_record_unknown``: the book was built without its events, so a deposit may be missing); events on
    the book but no float on it; and a float that is zero or below (a sum nobody sized against: it was drawn as
    ``$0.00`` or ``$-5.00``). The first is "could not be confirmed", the others "could not be read"."""
    base = f"The maximum drawdown is measured against the ${capital:,.2f} capital setting"
    try:
        if _capital_unknown_why(state) is not None:
            return f"{base}. The float in force could not be confirmed: the capital record could not be read."
        in_force = _effective_float(state)
        pf = state.portfolio
        book = _book_of(pf)
        if book is not None and tuple(getattr(book, "capital", ()) or ()) and _book_float(pf, book) is None:
            in_force = None                            # events, no float on the book: the setting was a fallback
        known = in_force is not None and math.isfinite(in_force) and in_force > 0
    except Exception:                                  # a panel never raises
        in_force, known = None, False
    if not known:
        return f"{base}. The float in force could not be read."
    if abs(in_force - capital) < 0.005:
        return f"{base}, which is also the float in force."
    return f"{base}. The float in force is ${in_force:,.2f}; this check does not use it."


def _readiness_view(state: DashboardState) -> dict[str, Any]:
    """Whether any strategy has earned real money yet. Usually not, and it says why.

    Reads the resolved reflections, which are the only record of a belief and
    its outcome together. Never raises: a verdict that can break the dashboard
    would take out the panel that explains why the bot is not trading.

    Three things about the sample, all of them corrections:

    **Only grades that are usable.** Every other consumer of this log filters
    on `Reflection.usable_for_learning` -- `LearningLoop.summary`, `calibrate`,
    `ReflectionLog.hit_rate`, `lessons_asof`. The one consumer that decides
    whether real money moves did not, so a PROVISIONAL grade -- a mark on a
    position that is still open, which `Reflection` itself calls "learning from
    a price nobody was paid" -- counted as a completed trade, and an IMPAIRED
    grade taken at L2/L1/L0 counted too, against "periods when the system was
    degraded are excluded". Measured on one live pair: `/api/learning` reported
    ``usable: 0, hit_rate: None, net_pnl: 0`` while `/api/readiness` reported
    ``trades: 2, win_rate: 0.5, net_after_costs: $32.90`` -- two panels on one
    dashboard, the same trades, opposite answers, and the one that drives the
    go-live decision was the wrong one.

    **Only trades whose cost was measured.** ``(o.friction or 0.0) +
    (o.fees or 0.0)`` turned an unmeasured cost into a free trade, which is the
    exact failure `Outcome`'s docstring exists to stop: those fields are
    ``None`` when the cost was not measured, never 0.0. An unpriced trade is
    excluded and counted rather than credited with a cost nobody observed.

    **The float, not an account size from a previous era.** ``starting_capital``
    is the configured capital the engine is actually sizing against.

    **The money comes from the ledger, not from the reflection.**
    ``outcome.realised_pnl`` is read off ``Position.realised``, which is one
    pool for the whole *contract*, so three lots of ``TSLA260928C00390000``
    bought a minute apart each settled to the position's entire +$241.00.
    Measured read-only on the live store 2026-09-19: sixteen resolved rows
    summing to **$714.00** against the fill ledger's thirteen FIFO round trips
    at **$103.95** -- 6.8x, in the direction that loosens a gate, on the one
    component that decides whether this bot may trade a funded account.
    ``/api/account`` reports equity $1,103.9507 against a $1,000 float, so the
    ledger and the book agree to the cent and this gate was the outlier.

    The reflections are kept as the *integrity filter* and the ledger supplies
    the *money*: a wholesale swap to :func:`load_round_trips` would have thrown
    away ``usable_for_learning``, ``costs_known``, provisional and impaired,
    which are the only place "periods when the system was degraded are
    excluded" is enforced.

    **One provenance tier, never a sum across tiers.** The verdict is computed
    on round trips both of whose halves filled at one real venue. Simulated,
    unknown and mixed-venue trips are reported in ``tiers`` and never added:
    on the live store the $103.95 all-tier figure is one simulator trip at
    -$65.08 beside twelve recorded trips at +$169.03. Because of that this
    verdict and ``/api/pnl`` describe different populations whenever
    ``reconciles_with_pnl`` is false, and ``notes`` says so rather than letting
    two numbers disagree silently on one dashboard.

    **With no ledger attached the panel still answers**, from the reflections,
    and says so in ``money_source`` and in ``notes``. A gate that blanks is a
    gate nobody can act on, and a caveated number is not the same claim as an
    uncaveated one.
    """
    from tbot.learning.promotion import ALL_PATHS
    from tbot.research.readiness import _z_for_trials, assess_readiness

    def entry_date(loop, decision_id: str) -> dt.date | None:
        """The Eastern session a decision was TAKEN in, or ``None`` if unrecorded.

        This used ``refl.resolved_at.date()``, which is the day the settle loop
        happened to grade the trade rather than the day the trade was taken,
        and `assess_readiness` counts distinct ``opened`` values as trading
        days. Its docstring is explicit about what that must mean: "Thirty
        trades in two sessions is one market condition sampled thirty times...
        This is the condition that most often fails quietly."

        The two dates come apart exactly when this bot is at its least
        reliable. A decision made at 15:30 ET resolves after 16:30, and every
        decision still inside its sixty-minute window when the process dies is
        settled on whatever date the replacement process first runs --
        `loop.save`'s own docstring records the case: "the three decisions in
        the live lessons.json.bak were made at 14:46 with a 15:46 horizon and
        were still pending when the process was replaced". On restart `load()`
        restores all three and the first `settle` grades all three at one
        `now`, so three sessions report as one trading day. This bot restarted
        six times in four days; at the desk's ~1 trade a day, fifteen real
        sessions could report as few as nine or ten, and the fifteen-session
        floor recedes at the rate the supervisor restarts.

        ``LearningLoop._entry`` holds the entry instant, is written at decision
        time, is persisted with the lessons and is never discarded when a
        decision settles, so it survives the restart that causes the defect.
        Eastern, because the market's date is never UTC: at 21:34 Eastern the
        UTC date is already tomorrow.

        ``None`` on an entry that was never recorded, or one whose timestamp is
        naive -- a naive datetime is an error, not a default-to-UTC, and a
        guessed zone is how a session ends up on the wrong date. An undated
        trade still counts toward the sample and toward no trading day, which
        is the conservative direction: it can only make the floor harder to
        clear.
        """
        entries = getattr(loop, "_entry", None) or {}
        at = (entries.get(decision_id) or {}).get("at")
        if not isinstance(at, dt.datetime) or at.tzinfo is None:
            return None
        return at.astimezone(ET).date()

    loop = getattr(state, "learning_loop", None)
    resolved = list(getattr(getattr(loop, "reflections", None), "resolved", []) or [])
    cfg = getattr(state, "config", None) or {}
    try:
        capital = float(cfg.get("capital", DEFAULTS["capital"]))
    except (TypeError, ValueError):
        capital = float(DEFAULTS["capital"])
    if capital <= 0:
        capital = float(DEFAULTS["capital"])

    usable = [r for r in resolved if getattr(r, "usable_for_learning", False)]
    provisional = sum(1 for r in resolved if getattr(r, "provisional", False))
    impaired = sum(1 for r in resolved if getattr(r, "impaired", False))
    priced = [r for r in usable if getattr(r.outcome, "costs_known", False)]
    unpriced = len(usable) - len(priced)

    notes: list[str] = []
    if provisional or impaired:
        notes.append(
            f"{len(resolved) - len(usable)} of {len(resolved)} graded rows are "
            f"excluded from the verdict: {provisional} provisional (a mark on a "
            f"position still open, which is a price nobody was paid) and "
            f"{impaired} taken while the system was degraded")
    if unpriced:
        notes.append(
            f"{unpriced} trade(s) excluded because their cost was never "
            f"measured; an unmeasured cost is not a free trade, and this book "
            f"pays $15-46 a round trip")

    if not priced:
        why = (f"{len(resolved)} graded, none of them a settled, priced trade"
               if resolved else "nothing has been graded, so nothing can be judged")
        return {"ready": False, "trades": 0, "trading_days": 0,
                "win_rate": None, "wilson_low": None, "wilson_z": None, "breakeven": None,
                "margin": None, "net_after_costs": None,
                "net_after_haircut": None, "max_drawdown": None, "n_trials": 1,
                "graded": len(resolved), "unusable": len(resolved) - len(usable),
                "unpriced": unpriced, "undated": 0,
                "starting_capital": capital,
                "money_source": None, "tier": None, "tiers": [],
                "unledgered": [], "unkeyed_trips": 0, "ledger_trips": 0,
                "reconciles_with_pnl": False,
                "summary": f"NOT READY: {why}", "failures": [why],
                "notes": notes}

    class _T:
        __slots__ = ("net", "opened", "won")

        def __init__(self, net: float, opened: dt.date | None):
            self.net = net
            self.opened = opened
            self.won = net > 0

    def _from_reflection(refl) -> _T:
        """Today's arithmetic, kept for the case where there is no ledger.

        Fees, not `total_cost`. `total_cost` is friction + fees, and the
        friction half is already inside `realised_pnl`; charging it again
        flipped `won` on any trade whose gross move was smaller than its own
        spread.

        `realised_pnl` is the CONTRACT'S CUMULATIVE figure, which is the defect
        the ledger join below exists to close. It is still what this path
        returns, because with no ledger attached there is nothing truer to
        return -- but the caller says so in `notes` and in `money_source`
        rather than publishing it as though it were the trade's own result.
        """
        o = refl.outcome
        return _T(o.realised_pnl - (o.fees or 0.0),
                  entry_date(loop, refl.decision_id))

    # The money comes from the LEDGER; the reflections stay the judge of which
    # trades count.
    #
    # `outcome.realised_pnl` is read off `Position.realised`, one pool for the
    # whole contract, so every lot of a contract booked the position's entire
    # run. Measured on the live store 2026-09-19, read-only: sixteen resolved
    # rows summing to $714.00 against the fill ledger's thirteen FIFO round
    # trips at $103.95 -- 6.8x, and in the LOOSENING direction, on the one
    # component that decides whether this bot may trade a funded account.
    # `/api/account` reports equity $1,103.9507 against a $1,000 float, so the
    # book and the ledger agree to the cent and this gate was the outlier.
    #
    # Swapping wholesale to `load_round_trips` would have lost the integrity
    # filtering above -- `usable_for_learning`, `costs_known`, provisional,
    # impaired -- and quietly re-admitted every period the system was degraded
    # in. So: the reflections choose the population, the ledger prices it.
    join = join_round_trips(getattr(state, "conn", None))
    unledgered: list[str] = []
    tiers: list[dict[str, Any]] = []
    tier_counts: dict[str, int] = {}
    money_source = "reflections"
    judged_tier: str | None = None
    all_tier_curve: list = []
    ledger_trips = 0
    reconciles = False

    try:
        if not join.available:
            trades = [_from_reflection(r) for r in priced]
            notes.append(
                "no trade ledger is attached, so each trade's money is taken "
                "from its reflection, where `realised_pnl` is the CONTRACT'S "
                "cumulative figure: a contract traded more than once books its "
                "whole run on every one of its lessons. Measured on the live "
                "store, that reads $711.95 where the ledger reads $103.95")
        else:
            money_source = "ledger"
            paired = [(r, join.by_decision.get(r.decision_id)) for r in priced]
            unledgered = [r.decision_id for r, trip in paired if trip is None]
            by_tier: dict[str, list] = {}
            for _refl, trip in paired:
                if trip is not None:
                    by_tier.setdefault(tier_of(trip), []).append(trip)
            tier_counts = {k: len(v) for k, v in by_tier.items()}

            # Ordered by CLOSED_AT, because the equity curve `assess_readiness`
            # draws its drawdown from moves when the money moves, and money
            # moves when a position closes.
            #
            # MEASURED on the live store, read-only 2026-09-19, and here is the
            # exact recipe, because a review could not reproduce it from the
            # earlier one-line version. "Reflection order" means the order the
            # rows appear in `resolved[]` in ~/.trading-bot/lessons.json -- the
            # order the settle loop happened to grade them in -- NOT the order
            # `load_round_trips` returns. Joining those sixteen resolved rows
            # to the ledger gives thirteen trips, and over the SAME thirteen:
            #
            #   reflection order (resolved[] as written) : 17.74%
            #   sorted by opened_at                      : 17.74%
            #   sorted by closed_at                      : 18.95%
            #   `load_round_trips` order                 : 18.95%
            #
            # So ledger order happens to agree with closed_at on this store,
            # which is why checking it looks like a no-op; reflection order
            # does not. On the recorded tier alone -- the twelve this gate now
            # judges -- it is 11.23% in reflection order against 12.44%
            # ordered. Understated both times, and understated is the
            # loosening direction.
            def _curve(trips_in: list) -> list[_T]:
                return [_T(t.net, t.opened_on)
                        for t in sorted(trips_in, key=lambda t: t.closed_at)]

            for name, rows in sorted(by_tier.items()):
                tiers.append({
                    "tier": name,
                    "venues": sorted({t.venue or VENUE_UNKNOWN for t in rows}),
                    "trades": len(rows),
                    "wins": sum(1 for t in rows if t.won),
                    "net": round(sum(t.net for t in rows), 2),
                    "trading_days": len({t.opened_on for t in rows}),
                    "judged": name == RECORDED,
                })

            # One tier, never a sum across tiers. A venue that was its own
            # counterparty is not evidence about live money, and a round trip
            # entered at one venue and exited at another is not evidence about
            # either. Measured on the live store: the $103.95 all-tier headline
            # is one simulator trip at -$65.08 beside twelve recorded trips at
            # +$169.03, and the gate additionally counted three simulator trips
            # from a ledger replaced on 2026-09-14.
            judged_tier = RECORDED
            trades = _curve(by_tier.get(RECORDED, []))
            # Kept so the panel can say which DIRECTION the split moved the
            # headline. See the comparison after the verdict is computed.
            all_tier_curve = _curve(
                [t for rows_in in by_tier.values() for t in rows_in])
            other = {k: v for k, v in tier_counts.items() if k != RECORDED}
            if other:
                notes.append(
                    "judged on the recorded-fill tier alone ("
                    + ", ".join(f"{n} {k}" for k, n in sorted(other.items()))
                    + " round trip(s) held apart and never added): a venue "
                    "that was its own counterparty is not evidence about live "
                    "money. /api/pnl's all-time headline is the same tier, so "
                    "the two are directly comparable; its `book_total` is the "
                    "across-tier sum and is not")
            if unledgered:
                notes.append(
                    f"{len(unledgered)} priced lesson(s) have no round trip in "
                    f"this ledger and are excluded rather than counted at a "
                    f"number nothing can check: "
                    + ", ".join(sorted(unledgered)[:4])
                    + ("..." if len(unledgered) > 4 else ""))
            if join.unkeyed:
                notes.append(
                    f"{len(join.unkeyed)} round trip(s) carry no idempotency "
                    f"key, so no decision can be named for them; they are "
                    f"reported and never attributed by guesswork")
            # The reconciliation sentence, stated rather than left to the
            # reader. `/api/pnl` sums EVERY round trip in the ledger; this gate
            # judges only the ones a usable, priced reflection vouches for, at
            # one provenance tier. When those two populations differ the two
            # figures differ, and a dashboard carrying two numbers that
            # disagree with no explanation is the failure this note closes.
            # `/api/pnl`'s all-time headline is now the RECORDED tier of every
            # round trip in the ledger, not a sum across tiers -- see
            # `pnl_summary`. So the two panels reconcile exactly when every
            # recorded trip in the ledger is vouched for by a usable, priced
            # reflection. A trip held apart in another tier is no longer a
            # reason they differ, because the headline does not contain it
            # either.
            ledger_trips = len(join.by_decision) + len(join.unkeyed)
            recorded_in_ledger = sum(
                1 for t in (*join.by_decision.values(), *join.unkeyed)
                if tier_of(t) == RECORDED)
            unvouched = recorded_in_ledger - len(trades)
            if unvouched > 0:
                notes.append(
                    f"{unvouched} further recorded round trip(s) are in the "
                    f"ledger and not in this verdict because no usable, priced "
                    f"reflection vouches for them -- an ungraded trade cannot "
                    f"be shown to have been taken while the system was healthy")
            reconciles = unvouched == 0
            if reconciles:
                notes.append(
                    f"this verdict and /api/pnl's all-time headline describe "
                    f"the same population: all {len(trades)} recorded round "
                    f"trip(s) in this ledger, at one tier, and they are "
                    f"expected to agree to the cent")
            else:
                notes.append(
                    f"this verdict covers {len(trades)} of the ledger's "
                    f"{recorded_in_ledger} recorded round trip(s) (and "
                    f"{ledger_trips} in total), so it is NOT expected to equal "
                    f"/api/pnl's all-time headline")

        undated = sum(1 for t in trades if t.opened is None)
        if undated:
            notes.append(
                f"{undated} trade(s) have no recorded entry time, so they count "
                f"toward the sample and toward no trading day; dating a trade by "
                f"when it was graded is what let one restart report three "
                f"sessions as one")
        # P-10 (LEARN-10, 21 Nov 2026): the deflation is the number of paths the promotion gate counts, not one.
        #
        # This block used to say the record was not SELECTED -- "the desk chose nothing: it ran one configuration
        # continuously" -- and pass `n_trials=1`. That was written on 19 Sep. The desk's rules have been changed by
        # decision more than six times since 5 Oct and the record pools the opening drive, `long_term`, `mean_reversion`
        # and `macd_rsi` lots into one, so "the only configuration the desk has run" is no longer true, and one trial
        # is the weakest deflation there is. The promotion gate (`promotion.assess_paths`) counts every path a producer
        # can stamp, `len(promotion.ALL_PATHS)`; this page now counts the same, imported and never retyped. It is
        # still NOT the lab's registry count (`state.n_trials`: 81 keys, 24 books plus 57 rows left behind by earlier
        # rosters, which is the lab's search and not the desk's), and it is not a per-strategy, per-rule-version trial
        # count: what a trial is, is the operator's to define, so the note below says the record is not corrected for
        # the rule changes. No gate reads this: it changes what the page quotes, and `summary()` quotes the first
        # failure, so the first line can change the day this merges.
        n_trials = len(ALL_PATHS)
        v = assess_readiness(trades, n_trials=n_trials, starting_capital=capital)

        # **Which way the tier split moved the headline, said out loud.**
        #
        # Holding the simulator apart is required -- a venue that was its own
        # counterparty is not evidence about live money -- but it must not be
        # SOLD as a tightening, because on this data it is not. MEASURED
        # read-only on the live store 2026-09-19, both populations ordered by
        # `closed_at`:
        #
        #   all tiers (13) : 30.77% against a 25.30% breakeven  = +5.5 pt
        #                    wilson 12.68%  net $103.95  drawdown 18.95%
        #   recorded (12)  : 33.33% against a 19.50% breakeven  = +13.8 pt
        #                    wilson 13.81%  net $169.03  drawdown 12.44%
        #
        # The recorded tier is the more favourable population on every one of
        # those four headlines. `ready` is False either way, because the Wilson
        # test fails in both -- which is the substantive point -- but a reader
        # who is told only "tiers are never blended" would take the split for a
        # tightening, and on this record it is not one.
        #
        # Its own try/except: a note that cannot be computed must not cost the
        # verdict. A cycle never raises, and neither does this.
        if len(tier_counts) > 1 and all_tier_curve:
            try:
                blended = assess_readiness(all_tier_curve, n_trials=n_trials,
                                           starting_capital=capital)
                pts = [(v.win_rate, v.breakeven), (blended.win_rate,
                                                   blended.breakeven)]
                if all(a is not None and b is not None for a, b in pts):
                    judged_pt = v.win_rate - v.breakeven
                    blend_pt = blended.win_rate - blended.breakeven
                    way = ("MORE favourable than" if judged_pt > blend_pt
                           else "less favourable than" if judged_pt < blend_pt
                           else "the same as")
                    notes.append(
                        f"direction of the tier split, stated rather than "
                        f"assumed: judging the {judged_tier} tier alone gives "
                        f"{v.win_rate:.1%} against a {v.breakeven:.1%} "
                        f"breakeven ({judged_pt * 100:+.1f} pt), where all "
                        f"{blended.trades} round trip(s) together give "
                        f"{blended.win_rate:.1%} against {blended.breakeven:.1%} "
                        f"({blend_pt * 100:+.1f} pt) -- so the split is {way} "
                        f"the blend on point-estimate margin. Holding tiers "
                        f"apart is required either way; it is not a tightening "
                        f"and is not offered as one")
            except Exception:          # a note is never worth the verdict
                log.exception("could not compare the tier split against the "
                              "blended population")
    except Exception as exc:                       # never break the panel
        # **Every field the verdict would have carried, at None.** This dict
        # used to omit them, and omission is not the same as unknown once
        # something renders it: `renderReadiness` drew
        # `${Number(v.trading_days)||0} of 15`, so a verdict that could not be
        # computed appeared on the page as a confident "0 of 15" -- an invented
        # measurement, in the direction that makes the gate look further from
        # ready than anyone has established. Every other unknown on that panel
        # already degrades correctly: `money(undefined)` and `pctOf(undefined)`
        # both draw a dash, and `assess_readiness([])` returns
        # `net_after_costs = None`, so this dict was the one place a zero was
        # invented. Before the panel existed the shape had no reader and was
        # harmless; drawing it is what made it a defect.
        #
        # `trades` is None rather than `len(priced)`: `priced` counts PRICED
        # REFLECTIONS, and by this point the population may already have been
        # narrowed to one provenance tier, so `len(priced)` is not the number
        # of judged trades and publishing it under that name is a second
        # invented measurement. The population is reported under its own names
        # -- `graded`, `unusable`, `unpriced`, `priced_population` -- where no
        # reader can mistake it for a verdict.
        log.exception("readiness verdict not computable")
        return {"ready": False,
                "trades": None, "trading_days": None,
                "win_rate": None, "wilson_low": None, "wilson_z": None, "breakeven": None,
                "margin": None, "net_after_costs": None,
                "net_after_haircut": None, "max_drawdown": None,
                "n_trials": None, "undated": None,
                "graded": len(resolved), "unusable": len(resolved) - len(usable),
                "unpriced": unpriced, "priced_population": len(priced),
                "starting_capital": capital,
                "money_source": money_source, "tier": judged_tier,
                "tiers": tiers, "unledgered": unledgered,
                "unkeyed_trips": len(join.unkeyed),
                "ledger_trips": ledger_trips,
                "reconciles_with_pnl": False,
                "summary": f"readiness not computable: {type(exc).__name__}",
                "failures": [],
                "notes": [*notes,
                          f"the verdict could not be computed "
                          f"({type(exc).__name__}), so every figure below is "
                          f"unknown rather than zero; {len(priced)} usable, "
                          f"priced reflection(s) were in the population before "
                          f"it failed"]}
    notes = [*notes, *v.notes,
             _readiness_base_note(state, capital),
             f"The verdict is deflated for "
             f"{v.n_trials} trials, the paths the promotion gate counts "
             f"(tbot.learning.promotion.ALL_PATHS): one pooled record of every "
             f"strategy and rule version, not corrected for the rule changes "
             f"within them"]
    return {
        "ready": v.ready, "trades": v.trades, "trading_days": v.trading_days,
        "win_rate": v.win_rate, "wilson_low": v.wilson_low,
        "breakeven": v.breakeven, "margin": v.margin,
        "net_after_costs": v.net_after_costs,
        "net_after_haircut": v.net_after_haircut,
        "max_drawdown": v.max_drawdown, "n_trials": v.n_trials,
        # W3: the quantile the bound was computed at (`readiness._z_for_trials`, the Sidak-widened z; 1.96 only for one
        # trial), so the row can say what the bound is and never call a 16-configuration bound "95%".
        "wilson_z": _z_for_trials(v.n_trials),
        "graded": len(resolved), "unusable": len(resolved) - len(usable),
        "unpriced": unpriced, "undated": undated,
        "starting_capital": capital,
        # Provenance travels with the result. `money_source` says whether each
        # trade's profit came from the fill ledger or from a reflection's
        # contract-cumulative figure, and `tier` names the one provenance tier
        # this verdict was computed on. A reader that cannot tell those apart
        # cannot tell a measured $169.03 from a blended $103.95.
        "money_source": money_source,
        "tier": judged_tier,
        "tiers": tiers,
        # Named, not just counted: a lesson whose round trip is missing from
        # this ledger is a disagreement between two stores, and the ids are
        # what makes it checkable. Three today, all from a ledger replaced on
        # 2026-09-14.
        "unledgered": unledgered,
        "unkeyed_trips": len(join.unkeyed),
        "ledger_trips": ledger_trips,
        # Whether this verdict and `/api/pnl`'s all-time headline describe the
        # same population. False means they are EXPECTED to differ, and the
        # reason is in `notes` -- two numbers disagreeing silently on one
        # dashboard is the failure this flag exists to stop.
        "reconciles_with_pnl": reconciles,
        "summary": v.summary(), "failures": v.failures, "notes": notes,
    }


def _busiest_contract(snap, expiry, budget: float) -> dict[str, Any]:
    """The most-traded contract this account could actually buy at one expiry.

    The forward table gave an expiry, its open interest and its net gamma and
    stopped there. That answers "how busy is this expiry" and leaves the
    operator's actual question -- *which contract, and what does it cost* --
    unanswered, so every row was information with no action attached to it.

    Affordability is applied before the ranking, never after. Ranking first and
    filtering second is what once put contracts the account could never buy at
    the top of every list while affordable ones went unexamined.

    Affordable means the ASK inside the budget, as the proposer tests it, and
    the budget is the account's live cap rather than the configured constant
    (BLIND-RUN-BCD-W5, survivor 2). And only a PUBLISHED volume is ranked:
    a source that prints ``--`` arrives as ``volume_known=False`` with a
    stand-in zero, and reading that as "nobody traded it" made this say
    "nothing inside the budget" beside affordable contracts (survivor 3).
    """
    affordable = [
        q for q in snap.quotes
        if q.expiry == expiry and q.mid is not None
        and q.ask is not None and q.ask * 100 <= budget
    ]
    if not affordable:
        # Say so, rather than showing the cheapest unaffordable one -- which
        # would read as a suggestion.
        return {"top_symbol": None, "top_note": "nothing inside the budget"}
    traded = [q for q in affordable if q.volume_known and q.volume > 0]
    if not traded:
        return {"top_symbol": None,
                "top_note": ("volume not published by this source"
                             if any(not q.volume_known for q in affordable)
                             else "nothing inside the budget traded")}
    best = max(traded, key=lambda q: q.volume)
    return {
        "top_symbol": best.occ_symbol, "top_right": best.right,
        "top_strike": best.strike, "top_premium": best.mid,
        "top_cost": round(best.mid * 100, 2), "top_volume": best.volume,
        "top_open_interest": best.open_interest, "top_delta": best.delta,
        "top_note": None,
    }


def _put_call_summary(snap, asof: dt.date, budget: float) -> dict[str, Any]:
    """Put and call counts for this week and for the longer-dated book.

    Two boxes, because they answer two different questions: what is being traded
    right now, and what is being positioned for. Only contracts with volume are
    counted -- a strike nobody traded is not a vote.

    A volume the source did not publish is not a zero and not a vote either: it
    is counted separately as ``volume_unknown``, and a box with no measured
    volume at all has no lean (``None``), never "even" over zero contracts
    (BLIND-RUN-BCD-W5, survivor 3). ``affordable`` is the ask inside the live
    cap, as the proposer tests it (survivor 2).
    """
    def box(lo: int, hi: int) -> dict[str, Any]:
        window = [q for q in snap.quotes if lo <= (q.expiry - asof).days <= hi]
        rows = [q for q in window if q.volume_known and q.volume > 0]
        unknown = [q for q in window if not q.volume_known]
        calls = [q for q in rows if q.right == "C"]
        puts = [q for q in rows if q.right == "P"]
        cv = sum(q.volume for q in calls)
        pv = sum(q.volume for q in puts)
        buyable = [q for q in rows + unknown if q.mid is not None
                   and q.ask is not None and q.ask * 100 <= budget]
        return {
            "calls": len(calls), "puts": len(puts),
            "call_volume": cv, "put_volume": pv,
            # None rather than 0.0: with no call volume the ratio is undefined,
            # and a zero would read as "no put interest", the opposite of true.
            "put_call_ratio": (pv / cv) if cv > 0 else None,
            "affordable": len(buyable),
            "volume_unknown": len(unknown),
            "lean": (None if cv == pv == 0 else
                     "calls" if cv > pv else ("puts" if pv > cv else "even")),
        }
    return {"this_week": box(0, 7), "long_term": box(8, 65), "budget": budget}


def _public_lock_detail(seen: instance_lock.Peek) -> str:
    """The sentence this page may serve about the lock, never the record.

    ``Peek.describe()`` is written for an operator at a terminal and prints the
    holder's host name and ``started as: <argv>``; the lock module hardens the
    file to 0600 because that command line can carry a key. This page is
    unauthenticated and sits behind a public tunnel, so it renders its own
    sentence from the pid and the time the lock was taken, and from the errno
    when the lockfile could not be read -- never the host, argv or a path.
    """
    if seen.state == instance_lock.FREE:
        return "no process holds this data directory"
    if seen.state == instance_lock.HELD:
        holder = seen.holder
        if holder is None or holder.pid is None:
            return ("held by an unidentified process (the lockfile records "
                    "nothing readable, so the holder cannot be named)")
        since = f", holding since {holder.acquired_at_et}" if holder.acquired_at_et else ""
        return f"held by pid {holder.pid}{since}"
    # ``Peek.reason`` is "<lockfile path>: [EACCES] Permission denied": keep the
    # errno and its meaning, drop the path.
    _, sep, tail = (seen.reason or "").rpartition(": [")
    if sep:
        return f"could not be determined ([{tail})"
    return "could not be determined (the lockfile could not be read)"


_LEARNING_ARCHIVE_SERVED = ("enabled", "names", "versions", "bytes", "quarantined", "newest_lessons_at", "newest_lessons_age_s",
                            "newest_lessons_reason", "stale", "locked", "busy")
"""The keys of the archive's own status the page may be given. NOT served: the folder's absolute path (it carries the operator's
account name, and this page sits behind a public tunnel), the text of a last error (it can name a path) and the off-machine
destination (a future path): the page gets ``off_machine`` as the word ``configured`` or ``None``, and ``broken`` as a bool."""


_SETTINGS_SOURCES = ("postgres", "local cache", "none")
"""The only three words ``ConfigTable.status()`` uses for a source; anything else is served as unknown."""


def _aware_stamp(value: Any) -> dt.datetime | None:
    """``value`` as an aware instant, or ``None``: a time the loop published is served only if it still parses as one."""
    if not isinstance(value, str) or len(value) > 64:
        return None
    try:
        stamp = dt.datetime.fromisoformat(value)
    except ValueError:
        return None
    return stamp if stamp.tzinfo is not None else None


def _settings_source_status(state: Any) -> dict[str, Any] | None:
    """What the page may be told about where the settings rows came from (CACHE-BOOT-WARNING), or ``None`` when nothing was published.

    Built from ``state.settings_status`` (``ConfigTable.status()``): a word from a fixed list, booleans, counts and aware stamps, each
    re-checked here, so no text the loop or a log line held can reach a page that sits behind a public tunnel. Ages are worked out
    against THIS request's clock; a stamp that is missing, naive or ahead of the clock gives ``None`` (unknown, never "0 s ago").
    ``{"reported": False}`` is the switch off. Never raises."""
    raw = getattr(state, "settings_status", None)
    if not isinstance(raw, Mapping):
        return None
    try:
        if raw.get("reported") is False:
            return {"reported": False}
        now = dt.datetime.now(dt.UTC)

        def word(key: str) -> str | None:
            value = raw.get(key)
            return value if isinstance(value, str) and value in _SETTINGS_SOURCES else None

        def count(key: str) -> int | None:
            value = raw.get(key)
            return value if isinstance(value, int) and not isinstance(value, bool) and value >= 0 else None

        def stamp(key: str) -> dt.datetime | None:
            return _aware_stamp(raw.get(key))

        def age(then: dt.datetime | None) -> float | None:
            return None if then is None else _unsigned_age_s((now - then).total_seconds())

        since, copy, as_of, recovered = stamp("since"), stamp("copy_written_at"), stamp("as_of"), stamp("recovered_at")
        restart = raw.get("needs_restart")
        return {
            "reported": True,
            "source": word("source"),
            "boot_source": word("boot_source"),
            "degraded": raw.get("degraded") is True,
            "by_design": raw.get("by_design") is True,
            "booted_on_copy": raw.get("booted_on_copy") is True,
            "booted_on_defaults": raw.get("booted_on_defaults") is True,
            "needs_restart": restart if isinstance(restart, bool) else None,
            "since": None if since is None else since.isoformat(), "since_age_s": age(since),
            "copy_written_at": None if copy is None else copy.isoformat(), "copy_age_s": age(copy),
            "as_of": None if as_of is None else as_of.isoformat(), "as_of_age_s": age(as_of),
            "recovered_at": None if recovered is None else recovered.isoformat(),
            "differing_rows": count("differing_rows"),
            "loads": count("loads") or 0,
        }
    except Exception:
        return None


def _settings_copy_clause(state: Any) -> str:
    """One clause for the "Postgres storage" row while the settings are read from the local copy, or ``""``. A host with no database
    reads the copy on purpose and gets none. Never raises."""
    try:
        served = _settings_source_status(state)
        if not served or served.get("reported") is not True or served.get("degraded") is not True:
            return ""
        if served["source"] == "none":
            what = ("the built-in defaults are in force" if served.get("booted_on_defaults")
                    else "the strategy tiers read the built-in defaults")
            return f"; NO settings source answers (Postgres cannot be read and no copy exists): {what}"
        from tbot.storage.config_table import duration_words
        age = served.get("since_age_s")
        how = f" for {duration_words(age)}" if age is not None else ""
        # A process that STARTED on the copy runs every row from it; in a spell inside a process that started on Postgres only the tiers do.
        what = "the settings are" if served.get("booted_on_copy") else "the strategy tiers are"
        return (f"; {what} being read from the LOCAL COPY{how}, not from Postgres: a row changed in Postgres "
                f"since the copy was written is not in force")
    except Exception:
        return ""


def _learning_archive_status(state: Any) -> dict[str, Any] | None:
    """What the page may be told about ``state.learning_archive``, or ``None`` when this process has no archive. Never raises."""
    archive = getattr(state, "learning_archive", None)
    if archive is None:
        return None
    try:
        raw = archive.status()
        if not isinstance(raw, dict):
            return None
        out: dict[str, Any] = {k: raw[k] for k in _LEARNING_ARCHIVE_SERVED if k in raw}
        out["off_machine"] = "configured" if raw.get("off_machine") else None
        out["broken"] = bool(raw.get("broken"))
        last = raw.get("last_restore")
        out["last_restore"] = ({"name": last.get("name"), "at": last.get("at"), "by": last.get("by")}
                               if isinstance(last, dict) else None)
        return out
    except Exception:
        return None


_HOST_CLOCK_SERVED = ("enabled", "state", "cause", "fills", "orders", "seen", "offset_lo_s", "offset_hi_s", "consistent", "moved",
                      "judged_orders", "newest_fill_at", "day", "as_of", "left_out", "note", "error")
"""The keys of the host-clock reading the page may be given (``tbot.ops.clock_lead.ClockReading.as_status``). Nothing else is copied."""


def _host_clock_status(state: Any) -> dict[str, Any] | None:
    """What the page may be told about ``state.host_clock_status``, or ``None`` when no reading was published (or it is not a dict).
    Never raises."""
    raw = getattr(state, "host_clock_status", None)
    if not isinstance(raw, dict):
        return None
    try:
        return {k: raw[k] for k in _HOST_CLOCK_SERVED if k in raw}
    except Exception:
        return None


def _data_dir_owner(state: DashboardState) -> dict[str, Any]:
    """Who holds the single-instance lock on the configured data directory.

    Three answers, never two. "I could not find out" is reported as
    `undetermined` and never folded into `free`: an unreadable lockfile that
    renders as "nobody is running" is the optimistic reading of absent data on
    the one question where being wrong means a second bot on a live account.

    An unconfigured dashboard is not asked to guess a directory either. Falling
    back to the default would have a test-constructed app inspecting the real
    `~/.trading-bot`.

    Reads ``instance_lock.lock_dir_for(config)``, the same computation the
    boot path's writer (``main()``'s ``acquire_for_process`` call, via
    ``app._lock_dir_for``) uses to decide what it actually locks -- not raw
    ``config["data_dir"]``. review-REST3-1 BLOCKING: an explicit
    ``TBOT_SQLITE_PATH`` (inherited into a blue-green deploy's plist,
    ``service.install`` copies every ``TBOT_*``) moves the lock to
    ``sqlite_path``'s directory while ``data_dir`` stays each instance's own;
    reading raw ``data_dir`` here reported the shared, actually-locked
    directory as free in exactly that scenario -- the one question this
    panel's own docstring says must never be answered wrong.
    """
    config = state.config or {}
    data_dir = config.get("data_dir")
    if not data_dir:
        return {"state": instance_lock.UNDETERMINED, "pid": None, "since": None,
                "detail": "no data directory is configured on this dashboard"}
    lock_dir = instance_lock.lock_dir_for(config) if config.get("sqlite_path") else data_dir
    seen = instance_lock.peek(lock_dir)
    return {
        "state": seen.state,
        "pid": seen.holder.pid if seen.holder else None,
        "since": seen.holder.acquired_at_et if seen.holder else None,
        "detail": _public_lock_detail(seen),
    }


WEBULL = "webull"
"""The venue name this panel is about, matched as a prefix and case-folded.

Matched rather than compared, because the adapter names itself and this module
does not own that name: ``"webull"``, ``"Webull"`` and ``"webull-paper"`` are
all the same venue to an operator, and a panel that showed an empty table
because the adapter spelled itself with a capital W would read as "nothing has
traded" -- an optimistic reading of a label mismatch, on the one panel whose
job is saying where the money went.

It is still a prefix and not a substring: a hypothetical ``"not-webull"`` is
not this venue.
"""


def _venue_parts(venue: str | None) -> list[str]:
    """The venue names inside one label, case-folded.

    Three shapes reach this, all of them already defined elsewhere and none of
    them a plain name:

    * ``"webull"`` -- one venue, the ordinary case;
    * ``"simulator+webull"`` -- ``Position.venue`` when the fills that built one
      position disagreed;
    * ``"simulator->webull"`` -- ``RoundTrip.venue`` when the two halves of a
      trade were executed in different places.

    Both compound forms exist precisely so a disagreement cannot be silently
    resolved into one name, so this splits them rather than string-matching the
    whole label: a round trip half-executed at Webull is a Webull trade for the
    purpose of showing it to the operator, and it says which half.
    """
    if not venue:
        return []
    return [part.strip().lower()
            for part in venue.replace("->", "+").split("+") if part.strip()]


def _is_webull(venue: str | None) -> bool:
    """Whether any part of this venue label names Webull.

    ``None`` and ``VENUE_UNKNOWN`` are both false, and that is deliberate: a row
    whose provenance was never recorded is not evidence that Webull executed it.
    """
    return any(part.startswith(WEBULL) for part in _venue_parts(venue))


def _venue_in_play(state: DashboardState) -> tuple[str | None, str]:
    """Which venue is trading, and how that was established.

    Two answers, and the basis is served beside the name because they are not
    equally good. The loop publishing :class:`VenueStatus` is the venue naming
    itself, which is the only direct evidence there is. Failing that this reads
    the labels already on the book -- the venues the fills recorded -- which is
    a statement about where money has *been* moved and not about what the
    engine would submit to next.

    There is no third answer. ``DashboardState`` holds no broker and this does
    not invent one: the engine owns it, ``app.build`` never publishes it, and a
    dashboard reaching into the engine is the coupling ``_serve`` exists to
    forbid.
    """
    status = state.venue_status
    if status is not None and getattr(status, "venue", None):
        return str(status.venue), "the venue named itself to the trading loop"
    seen: list[str] = []
    pf = state.portfolio
    if pf is not None:
        for pos in pf.open_positions:
            for part in _venue_parts(pos.venue):
                if part not in seen:
                    seen.append(part)
    if not seen:
        return None, ("nothing has published a venue and no open position "
                      "carries one")
    return ("+".join(sorted(seen)),
            "inferred from the venues recorded on the open positions; no "
            "broker has named itself to the dashboard")


SIMULATOR_FILL_BASIS = "worse of recorded and corrected"
"""What ``SimulatedBroker._fill_price`` does, in the words the panel prints.

The leg is priced twice -- off the book's recorded mid and off the freshness
correction -- and the worse of the two is taken, so neither view can improve a
fill and a decision may act on a modelled price without the money booked ever
being better than the recorded book allows.
"""


def _fill_basis(venue: str | None) -> str:
    """What actually prices a fill at the venue in the path. **Computed.**

    This field was the constant ``"worse of recorded and corrected"``, printed
    on every request. That sentence describes ``SimulatedBroker._fill_price``
    and nothing else. ``app.build`` constructs

        broker or _live_broker(os.environ, armed=...) or SimulatedBroker(...)

    and Python's ``or`` short-circuits, so the moment the host arms Webull the
    simulator is **never constructed** and that pessimism never runs. Measured
    on the live process at 01:10 ET on 2026-09-21: ``/api/webull`` answered
    ``venue: "webull", connected: true, "the venue named itself to the trading
    loop"`` while ``/api/freshness`` answered ``fill_basis: "worse of recorded
    and corrected"`` in the same breath. The comment on ``acting_on``, the
    field immediately above this one in that payload, says the panel exists to
    stop a hardcoded field becoming a lie. This was the field lying.

    The venue is the only honest handle the dashboard has on the broker: it
    holds no broker itself, and reaching into the engine for one is the
    coupling ``_serve`` forbids. So this reads ``_venue_in_play`` -- the loop's
    own publication first, the book's recorded labels second -- and says what
    that venue means for a fill.

    **Unknown stays unknown.** A venue nobody has named is reported as
    unestablished rather than assumed to be the simulator: assuming the
    simulator is assuming the pessimism, which is the flattering direction, and
    an operator reading "worse of recorded and corrected" would believe a
    safety property nothing in the path provides.

    ``SIMULATED_VENUES`` is the one definition of which venue names are this
    process rather than a market, imported rather than respelled. It is the
    wider of the two sets that used to exist, which for *this* field is the
    less conservative direction -- a real venue mistaken for a simulator would
    be credited with pessimism it has not got. That is not a live risk here:
    the five names in it are all in-process simulators and
    ``test_the_simulator_venue_name_matches_the_broker`` pins the one the
    broker actually uses. A second, narrower spelling of the same idea is the
    defect that set was created to end.
    """
    parts = [p for p in _venue_parts(venue) if p != VENUE_UNKNOWN]
    if not parts:
        return ("not established -- no broker has named itself to this "
                "dashboard and no open position carries a venue, so what "
                "prices a fill here is unknown, not assumed")
    live = [p for p in parts if p not in SIMULATED_VENUES]
    if not live:
        return SIMULATOR_FILL_BASIS
    named = " and ".join(sorted(live))
    if len(live) == len(parts):
        return (f"{named} prices the fill and the simulator is not in the "
                f"path, so its worse-of-the-two-marks pessimism does not run: "
                f"a fill here is the venue's own price, and nothing in this "
                f"process makes it more conservative than the venue does")
    return (f"{named} prices its own fills at the venue's price and only the "
            f"simulator's are the worse of the two marks, so this book's "
            f"fills do not share one basis")


def _unpriced_symbols(book, marks: Mapping[str, float] | None) -> list[str]:
    """Open positions the marks dict has nothing for, named rather than counted.

    OPEN-2026-09-27 api-1#5. ``_webull_mandate`` feeds ``state.view.marks`` --
    the raw, per-cycle ``get_marks`` reading -- into ``Book.equity`` /
    ``float_equity``. Those methods carry any position with no entry in
    ``marks`` at its ``avg_cost``, which is the correct fallback for *this*
    endpoint's own contract (never invent a mark) but leaves the mandate panel
    silent about it: the engine's own risk math runs a cycle later, after
    ``Engine._mark_the_unsellable`` / ``_mark_the_expired`` have written a
    confirmed no-bid or past-expiry position down to $0.00 in a *local*
    variable that is never published back to the dashboard (``app.py``
    republishes ``self.engine.marks()`` -- the same raw reading -- rather than
    that cycle's post-write-off marks). So the panel can show a healthier
    equity than the figure the kill switch and the drawdown halt actually act
    on, with nothing saying a position drove that gap.

    This does not attempt to reproduce that write-off here: doing so exactly
    needs the engine's own cross-cycle no-bid counter
    (``Engine._no_bid_cycles``), which is process state this module has no
    handle on. What it can do without guessing is name the symbols standing
    behind the gap -- exactly the positions ``equity()`` is pricing at cost
    rather than at a market reading -- so "carried at cost, not shown" becomes
    "carried at cost, and named". See ``docs/audit/OPEN-2026-09-27.json``
    survivor api-1#5 for the fuller fix (publishing the engine's post-write-off
    marks), which needs a change to ``app.py`` and is out of this module's
    scope.

    UI-6 review finding (2026-09-27): this used to recompute "open positions
    with no mark this cycle" from scratch (``open_positions`` /
    ``marks.get(...) is None``), duplicating ``Book.unpriceable`` /
    ``Portfolio.unpriceable`` (portfolio.py) -- the SAME predicate that already
    drives the Account panel's ``unpriceable`` field and the capability
    ladder's L1_FROZEN freeze. A later change to that canonical definition
    (a grace period, different handling of an intraday close, a new
    instrument type) would then update the Account panel and the freeze but
    silently miss this one, so the two panels could disagree about the same
    fact on the same cycle -- CLAUDE.md's "never mix sources inside one
    snapshot", self-inflicted between two panels of one page. This now calls
    ``book.unpriceable(marks)`` directly, on the ``book`` the caller already
    captured (never a fresh ``pf.unpriceable`` read -- that would reintroduce
    the cross-property tearing ``_webull_mandate`` was written to avoid,
    BLIND-RUN-BCD-W5 survivor 11), so there is one implementation of the
    predicate, not two. ``sorted(set(...))`` here is display ordering only,
    layered on top of the canonical result, not a second definition of it.
    """
    if book is None:
        return []
    return sorted(set(book.unpriceable(marks)))


def _webull_mandate(state: DashboardState, positions: list[dict],
                    marks: Mapping[str, float] | None = None) -> dict[str, Any]:
    """The operator's $1,000, and what is left of it.

    ``capital`` is the mandate from configuration -- the money the operator said
    to trade with. It is **not** the venue's balance: the Webull paper account
    holds about $1,000,000, and the two are never added, compared or rendered in
    the same box.

    ``committed`` is the cost basis of the open positions *at this venue*, so
    ``remaining`` is the part of the mandate that is not in the market. That is
    not the same as spendable cash, which is why ``cash`` is served separately
    and labelled: cash also carries realised profit and every fee paid, and a
    panel that showed one and called it the other would be answering a question
    about the mandate with a number about the account.

    Positions held somewhere other than this venue are counted in their own
    field rather than folded into ``committed`` or ignored. Folding them in
    would attribute another venue's risk to this one; ignoring them would make
    ``remaining`` overstate what is free.

    ``marks`` (P-5, UIS-3, 21 Nov 2026) is the mapping every other panel of the same request was priced
    with: the fresher DATED mark per contract, the cycle's or the held watch's
    (:func:`_marks_with_watch`). ``equity`` and ``float_equity`` here used the cycle's marks alone while
    ``/api/positions`` and ``/api/account`` used the watch's, so two panels priced one lot two ways. With no
    mapping given the cycle's marks are used, exactly as before. Display only: the engine's drawdown and
    kill-switch gates read the cycle's marks (see ``/api/drawdown``, which says so).
    """
    pf = state.portfolio
    # ONE instant. `Portfolio.book` is the account at one moment and its own
    # docstring says a reader needing more than one number takes it once:
    # "two of them in a row are two instants". This read six properties, each
    # a fresh read of a book the loop rebinds on every fill, so one panel
    # could show equity - reserve != float_equity with nothing flagging the
    # tear (BLIND-RUN-BCD-W5, survivor 11).
    book = (getattr(pf, "book", None) or pf) if pf is not None else None
    # The EFFECTIVE float: the configured `capital` until a capital event has been
    # applied, the book's own float after. This panel read the setting alone, so after
    # a deposit it still said "Float (ours) $1,000.00" beside a book sized on more.
    capital = _effective_float(state)
    raw_capital = state.config.get("capital")
    configured = float(raw_capital) if raw_capital is not None else None
    committed = sum(p["cost_basis"] for p in positions
                    if p["cost_basis"] is not None)
    elsewhere = 0.0
    if book is not None:
        elsewhere = sum(p.cost_basis() for p in book.open_positions
                        if not _is_webull(p.venue))
    if marks is None:
        marks = state.view.marks
    # api-1#5: named, not hidden inside `equity`'s at-cost fallback. See
    # `_unpriced_symbols`.
    unpriced = _unpriced_symbols(book, marks)
    basis_of = _mandate_basis(pf)
    return {
        "capital": capital,
        # What the settings table says, kept beside the figure above so a difference
        # between the two is visible rather than silent.
        "capital_configured": configured,
        "committed": round(committed, 2),
        # NOT FIXED (BLIND-RUN-BCD-W5, survivor 8): this still ignores
        # `elsewhere`, so it overstates what is free by the cost of every
        # non-Webull position -- which this function's own docstring says it
        # must not do. tests/test_webull_panel.py, outside this change, pins
        # the overstated 800.0; the fix is `capital - committed - elsewhere`
        # and a strict xfail in tests/test_the_mandate_panel_overstated_the_
        # free_float.py fails the day it lands.
        "remaining": (round(capital - committed, 2)
                      if capital is not None else None),
        "committed_elsewhere": round(elsewhere, 2),
        "cash": book.cash if book is not None else None,
        "equity": book.equity(marks) if book is not None else None,
        # The two the mandate panel would otherwise be read wrongly without.
        # `equity` here is the **whole book**, which after a winning run is the
        # float plus a reserve the bot may never touch -- so an operator
        # reading it as money to trade with would be reading it as the number
        # it was before the float model existed. `reserve` names the part that
        # is out, and `float_equity` is what every risk rule actually sizes off.
        # The full split, and the halt, are on their own panel.
        "reserve": book.reserve if book is not None else None,
        "float_equity": book.float_equity(marks) if book is not None else None,
        # WHOLE BOOK, every venue. The per-venue split is the Account panel's
        # `realised_by_venue`; the page labels this row so the two are never
        # read as the same figure (survivor 37).
        "realised": book.realised_pnl if book is not None else None,
        "fees_paid": book.fees_paid if book is not None else None,
        # api-1#5: which open positions (any venue) `equity`/`float_equity`
        # above are pricing at cost rather than at a mark, because
        # `state.view.marks` -- this cycle's raw reading -- has nothing for
        # them. Empty, not absent, when everything is priced: an empty list
        # is a measured "nothing unpriced", not "nobody checked".
        "unpriced": unpriced,
        "basis": (
            "capital is the operator's FLOAT from configuration -- the only "
            "money that ever trades. committed is the cost basis of the open "
            "positions at this venue, so remaining is the part of the float "
            "not in the market at this venue -- committed_elsewhere is NOT "
            "subtracted from it -- and not spendable cash, which carries "
            "realised profit and fees and is shown separately. equity is the "
            "whole book; reserve is the swept profit inside it that may never "
            "be traded, and float_equity is equity less that reserve, which is "
            "what every risk rule sizes off. " + _realised_basis_sentence(basis_of)
            + " None of these is "
            "the venue's own balance. unpriced names any open position with no "
            "mark this cycle -- equity and float_equity carry it at what it "
            "cost, never invented, which is not the same as what the engine's "
            "own no-bid or expiry write-off would show once one is confirmed."),
    }


def _realised_basis_sentence(basis: dict[str, Any] | None) -> str:
    """What realised and fees cover, in the words the mandate panel prints.

    On a real desk (Rule M) the book counts real-venue fills only, so realised
    and fees are Webull's alone and the simulated fills are history the page
    names with their count. Otherwise the book is every venue's, as before.
    The count is the Portfolio's own exclusion record, never recomputed here.
    """
    if basis is not None and basis.get("real_desk"):
        n = int(basis["not_counted"]["fills"])
        return (f"realised and fees are Webull's alone; {n} simulated "
                f"fill{'s are' if n != 1 else ' is'} kept as history and not "
                f"counted.")
    return ("realised and fees are the whole book across every venue, not this "
            "venue's alone.")


def _venue_halt(state: DashboardState) -> dict[str, Any]:
    """Whether the desk is stopped because the venue is unreachable.

    Two sources, and they answer different questions, so both are read.

    The **cycle** is what the desk actually did: ``CycleResult.venue_halt`` is
    written by ``Engine.tick`` on the cycle it refused to send anything, and it
    is the only authoritative record that entries *and* exits were withheld.

    The **reading** is what the venue last said about itself. It is needed as
    well because the cycle record can be missing exactly when it matters most:
    before the first tick of a fresh process, and when the trading loop has
    itself stopped. A venue that is remote and not connected is an alarm whether
    or not a cycle has got round to recording one.

    ``remote`` is what keeps this inert for the simulator. The in-process
    simulator publishes ``connected: True`` and ``remote: False``, so neither
    branch can fire -- and a dashboard with no reading at all is "unknown",
    which raises no alarm here because "nobody has checked" is not evidence that
    anything is down. The panel already paints that state as visibly not-live.
    """
    cycle = state.view.cycle
    recorded = getattr(cycle, "venue_halt", None) if cycle is not None else None
    status = state.venue_status
    remote = bool(getattr(status, "remote", False)) if status is not None else False
    unreachable = remote and not bool(getattr(status, "connected", False))
    if recorded:
        return {"halted": True, "reason": str(recorded), "basis": "cycle"}
    if unreachable:
        return {
            "halted": True,
            "reason": (str(getattr(status, "detail", "")) or
                       "the venue's last check did not answer"),
            "basis": "reading",
        }
    return {"halted": False, "reason": None, "basis": None}


def _webull_positions(state: DashboardState, marks: Mapping[str, float] | None = None,
                      wmeta=None) -> list[dict[str, Any]]:
    """Open positions this venue is holding, priced off one cycle's marks.

    ``state.view.marks`` rather than ``state.marks``: read twice from the live
    attributes, two rows can describe two different cycles, and a panel about
    how much of the mandate is committed must not mark half its book on one
    cycle and half on another.
    """
    return _positions_where(state, lambda venue: _is_webull(venue), marks, wmeta)


def _unrecorded_venue_positions(state: DashboardState, marks: Mapping[str, float] | None = None,
                                wmeta=None) -> list[dict[str, Any]]:
    """Open positions whose venue was never recorded, flagged as such.

    Not Webull's -- nobody can say that -- and not this process's either, so a
    venue halt must count them among what it may have stranded. They were left
    out of ``/api/webull``'s stranded list entirely, which
    ``app._held_away_venues`` contradicts by counting exactly these as held
    away (BLIND-RUN-BCD-W5, survivor 0).
    """
    rows = _positions_where(state, _venue_unrecorded, marks, wmeta)
    for row in rows:
        row["venue_unknown"] = True
    return rows


def _positions_where(state: DashboardState, keep, marks: Mapping[str, float] | None = None,
                     wmeta=None) -> list[dict[str, Any]]:
    """Open positions of one kind of venue, priced with ONE mapping.

    P-5 (UIS-3, 21 Nov 2026): ``marks`` and ``wmeta`` are what :func:`_marks_with_watch` returned for the request
    (the fresher DATED mark per contract, and the age keys that say whose it is). The Webull table priced a lot off
    the cycle while ``/api/positions`` priced the same lot off the watch. With neither given the cycle's marks are
    used and no age key is added, exactly as before."""
    pf = state.portfolio
    if pf is None:
        return []
    if marks is None:
        marks = state.view.marks
    out = []
    for pos in pf.open_positions:
        if not keep(pos.venue):
            continue
        mark = marks.get(pos.occ_symbol)
        age = ({k: v for k, v in wmeta(pos.occ_symbol).items()
                if k in ("mark_source", "mark_age_s", "mark_stale", "marked_at")}
               if wmeta is not None else {})
        out.append({
            **age,
            "symbol": pos.occ_symbol,
            "quantity": pos.quantity,
            "entry": pos.avg_cost,
            "mark": mark,
            "cost_basis": pos.cost_basis(),
            "unrealised": pos.unrealised(mark),
            "opened_at": pos.opened_at.isoformat() if pos.opened_at else None,
            "venue": pos.venue,
            # True when this position's own fills disagreed about where they
            # executed. `Position.venue` names both rather than choosing, and
            # the row says so rather than presenting the label as a venue.
            "venue_split": len(_venue_parts(pos.venue)) > 1,
        })
    return out


def _venue_unrecorded(venue: str | None) -> bool:
    """Whether a position's venue label records no venue at all, in any part.

    ``None`` -- a position replayed off a ledger written before the venue column
    existed -- and ``VENUE_UNKNOWN``, alone or inside a compound label. Not
    evidence of Webull and not evidence of this process either:
    ``app._held_away_venues`` counts exactly these as held away.
    """
    parts = _venue_parts(venue)
    return not parts or VENUE_UNKNOWN in parts


def _protection_row(pos, reading: Protection | None, *,
                    armed: bool,
                    max_age_s: float = PROTECTION_READING_MAX_AGE_S
                    ) -> dict[str, Any]:
    """One open position, and whether a sell is standing at the venue for it.

    Every branch below answers one question -- *if this process stopped right
    now, would anything close this position?* -- and the four ways of getting
    that wrong all have the same shape: an absence rendered as a reassurance.

    * no reading at all is ``UNKNOWN``, never ``NONE``;
    * a reading older than :data:`PROTECTION_READING_MAX_AGE_S` keeps the
      venue's last word and loses ``confirmed``;
    * a ``WORKING`` order whose size is unknown does not become a ``WORKING``
      order that covers everything;
    * an unread price is ``None`` and is never a number.
    """
    occ = pos.occ_symbol
    held = int(pos.quantity)
    applicable = _is_webull(pos.venue)
    unrecorded = not applicable and _venue_unrecorded(pos.venue)

    if unrecorded and reading is None:
        # PROVENANCE NEVER RECORDED is not "this process". `_is_webull` is
        # False here on purpose -- a label nobody recorded is not evidence of
        # Webull -- and the branch below then read that False as the simulator:
        # "n/a, confirmed", no alarm, and text asserting the bot itself held a
        # position that may be a Webull holding with no exit at all
        # (BLIND-RUN-BCD-W5, survivor 0). Unknown, unconfirmed and an alarm,
        # which is the only reading absent provenance supports.
        return {
            "symbol": occ, "quantity_held": held, "venue": pos.venue,
            "reading_venue": None, "venue_disagrees": False,
            "applicable": True, "state": ProtectionState.UNKNOWN.value,
            "confirmed": False,
            "stop": None, "limit": None, "quantity": None, "covers_all": None,
            "read_at": None, "read_age_s": None, "stale": False,
            "client_order_id": None, "alarm": True, "alarm_level": "bad",
            "why": (
                f"the venue this position is held at was never recorded "
                f"({pos.venue or 'no venue on its fills'}). It may be held at "
                f"a venue on the far side of a socket with nothing resting "
                f"against it, so whether anything would close it if the bot "
                f"stopped is unknown -- not 'no', and not 'n/a'."),
        }
    if unrecorded:
        # A reading exists for it: judge it like any venue position. The
        # venue comparison below then names the disagreement between where the
        # reading came from and a position that recorded no venue.
        applicable = True

    if not applicable:
        # No venue, nothing to rest an order at, and no alarm. None of the four
        # protective methods is on the `Broker` ABC, on the precedent `health()`
        # sets: a broker with one is on the far side of a socket, a broker
        # without one IS this process. A protective order inside the simulator
        # would not survive this process dying and must not pretend to.
        return {
            "symbol": occ, "quantity_held": held, "venue": pos.venue,
            "applicable": False, "state": "n/a", "confirmed": True,
            "stop": None, "limit": None, "quantity": None, "covers_all": None,
            "read_at": None, "read_age_s": None, "stale": False,
            "client_order_id": None, "alarm": False, "alarm_level": None,
            "why": (
                f"held at {pos.venue or 'a venue nothing recorded'}, which is "
                f"this process and not a venue on the far side of a socket. A "
                f"simulated order dies with the bot, so there is nothing here "
                f"that could close this position if the bot stopped -- and "
                f"nothing that could pretend to."),
        }

    age = _age(reading.read_at) if reading is not None else None
    stale = reading is not None and (
        age is None or age > max_age_s)

    if reading is None:
        state_word, confirmed = ProtectionState.UNKNOWN.value, False
        stop = limit = qty = None
        coid = None
        why = ("nothing has published a standing-sell reading for this "
               "position, so whether a sell is resting at the venue is "
               "unknown -- not 'no'. The cure for 'no' is to place one, and "
               "placing a second sell against one long contract is a naked "
               "short the moment the first fills.")
    else:
        state_word = reading.state.value
        confirmed = reading.state is not ProtectionState.UNKNOWN and not stale
        stop, limit, qty = (reading.stop_price, reading.limit_price,
                            reading.quantity)
        coid = reading.client_order_id
        why = ""

    # WHICH VENUE IS ASKING. The protective id digests the venue name, so a
    # reading keyed by OCC symbol alone can in principle describe a different
    # book from the one holding the position -- and the page would then say
    # "protected" about an order resting somewhere this contract is not. The
    # readings are keyed by symbol because that is what the loop has; the venue
    # is carried on the reading itself, so the two are compared rather than
    # assumed equal. `VENUE_UNKNOWN` is not a disagreement: it is a reading that
    # never recorded where it came from, which the state already handles.
    reading_venue = reading.venue if reading is not None else None
    venue_disagrees = bool(
        reading_venue and reading_venue != VENUE_UNKNOWN
        and reading_venue.lower() not in _venue_parts(pos.venue))

    covers_all = None if qty is None or held <= 0 else qty >= held

    alarm, level = False, None
    if reading is None:
        # Found on the first run of this panel against a realistic state, and
        # it is the shipped configuration: with the switch off nothing publishes
        # a reading at all, so EVERY row came back "bad" and the whole table
        # rendered red on a bot behaving exactly as designed. That is the
        # NORMAL_CYCLE_NOTES mistake -- "red that fires on purpose is red the
        # operator stops reading" -- arriving on the one panel whose red has to
        # mean something.
        #
        # The state is still UNKNOWN and is still an alarm, because the position
        # still has no exit at the venue. What changes is only the level: with
        # the feature off the reason nothing was read is known and stated in the
        # headline, and with it on an unread position is a genuine fault.
        alarm, level = True, ("bad" if armed else "warn")
    elif venue_disagrees:
        # Named, never resolved. `Position.venue` records "<first>+<other>"
        # rather than choosing when two fills disagree, for the same reason.
        alarm, level = True, "bad"
        confirmed = False
        why = (f"this reading came from {reading_venue} and the position is "
               f"held at {pos.venue or 'a venue nothing recorded'}. Those are "
               f"two books, and nothing here can say which of them a sell is "
               f"resting in -- so this position is not confirmed protected.")
    elif reading.state is ProtectionState.UNKNOWN:
        alarm, level = True, "bad"
        why = ("the venue could not be read for this position on the last "
               "cycle that tried. Unknown is not 'nothing is there': nothing "
               "may be placed, amended or cancelled on this, only asked again.")
    elif stale:
        alarm, level = True, "bad"
        why = (f"the venue last answered "
               f"{'at an unrecorded moment' if age is None else f'{age:.0f}s ago'}"
               f", past the {max_age_s:.0f}s this page will "
               f"call a reading current. It said {state_word.upper()} then; "
               f"whether that is still true has not been established.")
    elif reading.state is ProtectionState.FILLED:
        alarm, level = True, "bad"
        why = ("the venue says this standing sell FILLED while the book still "
               "shows the position open. Those two disagree, and the ledger is "
               "the one that is behind: a filled order leaves the open book, "
               "and reconcile's history read is skipped when the cycle budget "
               "is short.")
    elif reading.state in (ProtectionState.NONE, ProtectionState.TERMINAL):
        alarm = True
        # Armed and naked is a fault: the loop should have placed one and
        # something refused. Disarmed and naked is the shipped configuration,
        # and painting every row red for a feature that is off is how an
        # operator learns to ignore the colour -- the same lesson
        # NORMAL_CYCLE_NOTES was written for. Both are alarms, because the
        # position is genuinely unprotected either way.
        level = "bad" if armed else "warn"
        gone = reading.state is ProtectionState.TERMINAL
        why = (("a standing sell was there and is gone -- cancelled, rejected "
                "or expired -- without selling anything. "
                if gone else
                "the venue is holding no standing sell for this position. ")
               + ("Nothing at the venue will close it if this process stops."
                  if armed else
                  f"That is expected: {PROTECTIVE_ORDERS_KEY} is off, so this "
                  f"bot has placed none. Nothing at the venue will close this "
                  f"position if this process stops."))
    elif covers_all is None:
        alarm, level = True, "warn"
        why = ("a sell is resting, and the venue publishes no size for it, so "
               "how much of this position it covers is unknown. WORKING covers "
               "a partial fill too: an order that partially filled rests for "
               "less, and a status word cannot tell the two apart.")
    elif not covers_all:
        alarm, level = True, "bad"
        why = (f"the resting sell covers {qty} of {held} contracts. The rest "
               f"of the position has no exit at the venue.")
    else:
        why = (f"a sell for {qty} contract{'' if qty == 1 else 's'} is resting "
               f"at the venue. It is a DAY order, so it expires at the close "
               f"and must be replaced each morning: it protects this session "
               f"and the hours after it, not an overnight gap.")

    return {
        "symbol": occ, "quantity_held": held, "venue": pos.venue,
        "reading_venue": reading_venue, "venue_disagrees": venue_disagrees,
        "applicable": True, "state": state_word, "confirmed": confirmed,
        # Unread is None throughout and never 0.0. A stop rendered as $0.00
        # would say this position is to be sold at nothing.
        "stop": stop, "limit": limit, "quantity": qty,
        "covers_all": covers_all,
        "read_at": (reading.read_at.isoformat()
                    if reading is not None and reading.read_at else None),
        "read_age_s": age, "stale": stale,
        "client_order_id": coid,
        "alarm": alarm, "alarm_level": level, "why": why,
    }


def _protection_payload(state: DashboardState) -> dict[str, Any]:
    """Every open position beside its standing sell, and nothing actionable.

    The whole point of this endpoint is the question it answers: **if this
    machine stopped right now, what would close these positions?** Today the
    answer is nothing -- every exit in ``tbot.risk.exits`` is a rule this
    process evaluates in memory once a cycle -- and the feature that changes
    that ships off. So the panel's first job is to say which of those two
    worlds it is in, out loud, rather than to render a table of dashes that
    could be read either way.

    Read entirely off ``state``. **This handler never calls the venue**, for
    the reason ``/api/webull`` spells out: the page polls every five seconds
    and a live call per refresh would put a network round trip on the critical
    path of a cycle budget that has already been breached 157 times in one
    session, the worst by 73.4 seconds.
    """
    armed = protective_orders_armed(state.config or {})
    published = state.protection is not None
    readings: Mapping[str, Protection] = state.protection or {}
    max_age_s = _protection_max_age_s(state.config)

    pf = state.portfolio
    positions = list(pf.open_positions) if pf is not None else []
    rows = [_protection_row(pos, readings.get(pos.occ_symbol), armed=armed,
                            max_age_s=max_age_s)
            for pos in sorted(positions, key=lambda p: p.occ_symbol)]

    # A reading for a contract the book no longer holds. Not a hypothetical:
    # the protective id is a function of the position, so a position closed by
    # the in-process exit rules while its standing sell is still resting leaves
    # exactly this -- and if it fills, the account is short an option it does
    # not own. A panel that only iterated open positions would never show it.
    held = {pos.occ_symbol for pos in positions}
    unheld = []
    for occ, reading in sorted(readings.items()):
        if occ in held or reading.state not in (ProtectionState.WORKING,
                                                ProtectionState.UNKNOWN):
            continue
        working = reading.state is ProtectionState.WORKING
        age = _age(reading.read_at)
        stale = age is None or age > max_age_s
        unheld.append({
            "symbol": occ,
            # No position behind it, so there is no held quantity -- `None`,
            # which the row prints as a dash. Zero would read as a position
            # that exists and is empty.
            "quantity_held": None,
            "applicable": True,
            "state": reading.state.value,
            "confirmed": working and not stale,
            "stale": stale,
            "stop": reading.stop_price,
            "limit": reading.limit_price,
            "quantity": reading.quantity,
            "covers_all": None,
            "venue": reading.venue,
            "read_at": (reading.read_at.isoformat()
                        if reading.read_at else None),
            "read_age_s": age,
            "client_order_id": reading.client_order_id,
            "alarm": True, "alarm_level": "bad",
            "why": (("a sell is resting at the venue against a contract this "
                     "book no longer shows as held. If it fills the account is "
                     "short an option it does not own.")
                    if working else
                    ("the venue could not be read for a contract this book no "
                     "longer shows as held, so whether a sell is still resting "
                     "against it is unknown.")),
        })

    alarms = sum(1 for r in rows if r["alarm"]) + len(unheld)
    exposed = [r["symbol"] for r in rows if r["alarm"] and r["applicable"]]
    at_venue = [r for r in rows if r["applicable"]]
    exposed_sentence = (
        f"{len(exposed)} open position{'' if len(exposed) == 1 else 's'} "
        f"{'is' if len(exposed) == 1 else 'are'} not confirmed protected: "
        f"{', '.join(exposed)}.") if exposed else ""

    if not armed:
        # A claim about what THIS process read, not about the venue. With the
        # switch off neither `_refresh_protection` nor the orphan sweep asks
        # the venue anything, so "No protective order has been placed at any
        # venue" was stated from configuration alone -- and a DAY stop placed
        # before the switch was flipped off may still be resting, free to fill
        # beside an in-process exit (BLIND-RUN-BCD-W5, survivor 47).
        headline = (
            f"The standing sell is SWITCHED OFF ({PROTECTIVE_ORDERS_KEY} is "
            f"false), so no venue reading is taken: whether an order placed "
            f"while it was on is still resting is not checked. If this process "
            f"stops, nothing this bot is watching closes a position: every "
            f"exit is a rule it evaluates in memory once a cycle.")
    elif not published:
        headline = (
            "The standing sell is switched on and nothing has published a "
            "reading to this dashboard, so this page cannot say whether any "
            "position is protected. That is unknown, not 'no'.")
    elif unheld:
        # The most dangerous state this panel models, said first: a sell
        # resting against a contract nobody holds is a short waiting to fill.
        # The branches below looked only at `exposed` and `rows`, so a flat
        # book read "Nothing is open" and a protected one "confirmed for every
        # open position" beside it (BLIND-RUN-BCD-W5, survivor 46).
        headline = (
            f"{len(unheld)} sell{'' if len(unheld) == 1 else 's'} at the venue "
            f"against contract{'' if len(unheld) == 1 else 's'} this book does "
            f"not hold: {', '.join(u['symbol'] for u in unheld)}. If one fills "
            f"the account is short an option." + (
                " " + exposed_sentence if exposed_sentence else ""))
    elif exposed:
        headline = exposed_sentence
    elif at_venue:
        headline = ("A standing sell is confirmed resting at the venue for "
                    "every open position.")
    elif rows:
        # Every open position is held by this process -- the simulator -- so
        # there is no venue for anything to rest at, and "confirmed resting at
        # the venue" would be a sentence about rows that have none (survivor 0).
        headline = ("Every open position is held by this process (the "
                    "simulator), which has no venue to rest a sell at; a "
                    "simulated order dies with the bot.")
    else:
        headline = "Nothing is open, so there is nothing to protect."

    return {
        "armed": armed,
        "armed_key": PROTECTIVE_ORDERS_KEY,
        "published": published,
        "max_age_s": max_age_s,
        "headline": headline,
        "alarms": alarms,
        "rows": rows,
        "unheld": unheld,
        "note": (
            "Read-only, and read off state the trading loop published. This "
            "page never calls the venue and has no route that can place, "
            "reprice or cancel a protective order: an interface that can act "
            "on the bot is a second path into the market that bypasses the "
            "risk engine, and here it would be a second sell against one long "
            "contract. Every protective order is STOP_LOSS_LIMIT / "
            "SELL_TO_CLOSE / DAY. That options accept it, and that a sell on "
            "an option can only be DAY, are DOCUMENTED AND NOT MEASURED: no "
            "order of any type has ever been placed through this adapter."),
    }


def _slippage_sentence(s: dict[str, Any]) -> str:
    """The residual summary as the sentence the page actually prints.

    **This is the reader.** `/api/webull` serves the numbers under
    ``slippage``; the page renders ``trades_note`` verbatim into
    ``#webullnote``, the muted block directly beneath the trades table whose
    own *Limit* and *Fill* columns are the two numbers each residual is the
    difference of. A block served and rendered by nobody is not a feature, and
    ``web/static/index.html`` belongs to another group tonight, so the figure
    goes where the page already reads rather than into a panel that does not
    exist yet.

    Every number is taken from the measured summary. Nothing here is a
    constant, because a constant in a sentence is a figure that goes on being
    printed after the ledger has moved past it -- which is exactly how "32 of
    32" survived into a report while the store said 27.
    """
    if not s or not s.get("fills"):
        return "No fill has been recorded, so there is no limit-versus-fill residual to measure."
    if not s.get("limit_known"):
        # Fills exist and none carries a limit of ours -- straight after a
        # restart that adopted venue positions, every one can be
        # venue-discovered. `residual_summary` seeds the total at 0.0, and the
        # sentence below printed "0 of 1 ... for $0.00 in total": an
        # unmeasured residual as a measured zero (BLIND-RUN-BCD-W5, survivor
        # 58). Said as what it is, and no total at all.
        return (f"None of the {s['fills']} recorded fill"
                f"{'' if s['fills'] == 1 else 's'} carries a limit of ours -- "
                f"venue-discovered -- so no limit-versus-fill residual is "
                f"measurable yet; none is counted as zero.")
    bits = [
        f"Limit vs fill: {s['favourable']} of {s['fills']} recorded fills "
        f"bettered the limit this desk placed, {s['at_limit']} filled exactly "
        f"at it and {s['adverse']} filled worse, for "
        f"${s['limit_residual_usd']:,.2f} in total."
    ]
    if s["limit_unknown"]:
        # Said out loud and kept out of every mean. A venue-discovered fill has
        # no limit of ours at all, and averaging it in at zero would be an
        # invented measurement.
        bits.append(f"{s['limit_unknown']} fill(s) carry no limit of ours -- "
                    f"venue-discovered -- and are in no total and no mean here.")
    if s["paired_contracts"] and s["unpaired_contracts"]:
        bits.append(
            f"${s['paired_residual_usd']:,.2f} of that belongs to the "
            f"{s['paired_contracts']} contracts closed into round trips and "
            f"${s['unpaired_residual_usd']:,.2f} to the "
            f"{s['unpaired_contracts']} still open -- a different population "
            f"from the per-side means below, which is why they do not add up.")
    if s["buy_residual_mean_usd"] is not None and s["sell_residual_mean_usd"] is not None:
        bits.append(
            f"Per side: ${s['buy_residual_mean_usd']:,.2f} mean over "
            f"{s['buys']} buys and ${s['sell_residual_mean_usd']:,.2f} over "
            f"{s['sells']} sells.")
    # Stated whether or not the book could price it, and that is deliberate.
    # The caveat is what stops the figure above being read as execution
    # quality, so a session with no recorded book must not quietly drop it and
    # publish the bare residual.
    bits.append(
        "This is NOT slippage: exit_limit offers the worse of the printed and "
        "the corrected bid and entry_limit takes the higher of the recorded "
        "and the corrected ask, so the limit sits away from the touch on "
        "purpose. Limit-minus-fill says where this code put the limit; only "
        "the touch -- ask for a buy, bid for a sell -- says what the venue "
        "gave us.")
    if s["touch_known"]:
        sources = ", ".join(f"{n}x {src}" for src, n
                            in sorted(s["touch_sources"].items()))
        bits.append(
            f"Measured against that touch, the {s['touch_known']} fills the "
            f"recorded book covers come to ${s['touch_residual_usd']:,.2f} "
            f"({sources}).")
    if s["touch_uncovered"] or s["touch_unasked"]:
        bits.append(
            f"{s['touch_uncovered']} fill(s) are outside the recorded book and "
            f"{s['touch_unasked']} have not been asked about yet (the touch "
            f"settles on the next start); neither is counted as zero.")
    return " ".join(bits)


def _webull_trades(state: DashboardState, limit: int) -> dict[str, Any]:
    """Round trips with a Webull half, newest first, with the order behind each.

    The fill prices and the profit come from ``load_round_trips``, which is the
    one place in this system that pairs a buy to a sell; re-pairing them here
    would be a second implementation of that rule and the two would drift. The
    limit that was offered, the status the order ended on and the venue's own
    order id come from the order event the same ledger recorded, joined on the
    order id the pairing now carries.

    A trip is included when **either** half was executed here, and both venues
    are on the row. A trade opened at the simulator and closed at Webull is a
    Webull trade for half its life, and dropping it because the pair does not
    agree would hide exactly the disagreement the two fields exist to surface.
    """
    if state.conn is None:
        return {"available": False, "trades": [],
                "note": "no ledger is attached to this dashboard",
                "slippage": None}
    # `read_round_trips`, not `load_round_trips`: the latter never raises and
    # answers an unreadable ledger with `([], [])`, indistinguishable from a
    # genuinely empty one -- this panel then served `available=True` with no
    # trades on a read failure (BLIND-RUN-REST3 survivor api-2#7). Unknown is
    # not zero.
    read = read_round_trips(state.conn)
    if read is None:
        return {"available": False, "trades": [],
                "note": "the trade ledger could not be read",
                "slippage": None}
    trips, orphans = read
    orders = order_details(state.conn)
    # Read as stored, per fill, rather than subtracted here. `residual_of` is
    # the one place the sign of a residual is decided, and a second subtraction
    # in the presentation layer is a second answer -- the defect this panel
    # already avoided by not re-pairing the fills.
    residual_rows = fill_residuals(state.conn)
    by_order: dict[str, list[dict[str, Any]]] = {}
    for row in residual_rows:
        by_order.setdefault(str(row["order_id"]), []).append(row)

    def _residual_usd(order_id: str | None, field: str,
                      quantity: int) -> float | None:
        """This LEG's share of its order's residual, or ``None`` if unknown.

        Summed over the order's fills because an order can fill in pieces, and
        ``None`` the moment one of those pieces has no reference: a partially
        known total silently treats the unknown piece as zero, which is the one
        answer that is certainly wrong.

        Then pro-rated to the leg. ``load_round_trips`` explodes an N-contract
        order into N one-contract round trips, and every one of those legs
        carried the WHOLE order's residual, so the rows summed to N times the
        served total (BLIND-RUN-BCD-W5, survivor 57). The residual is per
        contract times the contracts this leg consumed.
        """
        fills = by_order.get(order_id or "")
        if not fills:
            return None
        total = 0.0
        contracts = 0
        for row in fills:
            value = row.get(field)
            if value is None:
                return None
            size = abs(int(row["quantity"]))
            total += float(value) * 100.0 * size
            contracts += size
        if contracts <= 0:
            return None
        return round(total / contracts * abs(int(quantity)), 2)

    def leg(side: str, order_id: str | None, venue: str | None,
            price: float, fees: float, quantity: int) -> dict[str, Any]:
        rec = orders.get(order_id or "", {})
        fills = by_order.get(order_id or "") or []
        return {
            "side": side,
            "quantity": quantity,
            # What was offered. `None` when the ledger has no order event for
            # this half -- an unrecorded limit is unknown, not "at market",
            # and this desk never sends a market order.
            "limit": rec.get("limit_price"),
            "fill": round(price, 4),
            "fees": round(fees, 4),
            # The ledger's own event vocabulary: filled, partially_filled,
            # rejected, cancelled, accepted.
            "status": rec.get("status"),
            # The identifier the venue cancels and queries by. `None` means the
            # venue never issued one that was recorded, never "there isn't one".
            "venue_order_id": rec.get("venue_order_id"),
            "order_id": order_id,
            "venue": venue,
            # How much better than the limit, and how much better than the
            # touch the recorded book shows. Two different questions: the
            # limits here are placed away from the touch on purpose
            # (`exits.exit_limit`, `entry.entry_limit`), so the first measures
            # where this code put the limit and only the second is anything
            # like execution quality. `None` on either is unknown, never zero.
            "residual_usd": _residual_usd(order_id, "limit_residual", quantity),
            "touch_residual_usd": _residual_usd(order_id, "touch_residual",
                                                quantity),
            "touch": (fills[0].get("touch") if len(fills) == 1 else None),
            "touch_source": (fills[0].get("touch_source")
                             if len(fills) == 1 else None),
            "touch_gap_s": (fills[0].get("touch_gap_s")
                            if len(fills) == 1 else None),
        }

    rows = []
    for trip in reversed(trips):
        if not (_is_webull(trip.entry_venue) or _is_webull(trip.exit_venue)):
            continue
        rows.append({
            "symbol": trip.occ_symbol,
            "quantity": trip.quantity,
            "opened_at": trip.opened_at.astimezone(ET).isoformat(),
            "closed_at": trip.closed_at.astimezone(ET).isoformat(),
            "held_minutes": round(trip.held_minutes, 1),
            "gross": round(trip.gross, 2),
            "fees": round(trip.fees, 4),
            "net": round(trip.net, 2),
            "won": trip.won,
            "venue": trip.venue,
            # Both halves are Webull's. False means one of them was not, and
            # `venue` then reads "<entry>-><exit>" rather than naming one.
            "wholly_at_venue": (_is_webull(trip.entry_venue)
                                and _is_webull(trip.exit_venue)),
            "closed_by": (trip.why_sold or {}).get("reason") or "unknown",
            "entry": leg("buy", trip.entry_order_id, trip.entry_venue,
                         trip.entry_price, trip.entry_fees, trip.quantity),
            "exit": leg("sell", trip.exit_order_id, trip.exit_venue,
                        trip.exit_price, trip.exit_fees, trip.quantity),
        })
        if len(rows) >= limit:
            break

    # How many CONTRACTS of each order a round trip consumed, which is the
    # granularity `load_round_trips` pairs at -- it explodes a multi-contract
    # fill into one lot per contract. Counting whole orders would put a
    # half-closed order wholly in one population.
    paired: dict[str, int] = {}
    for trip in trips:
        for oid in (trip.entry_order_id, trip.exit_order_id):
            if oid:
                paired[oid] = paired.get(oid, 0) + int(trip.quantity)
    summary = residual_summary(residual_rows, paired_contracts=paired)
    return {
        "available": True,
        "trades": rows,
        "count": len(rows),
        # A sell with no recorded buy means the ledger and the venue disagree
        # about what was open. Surfaced rather than dropped, as everywhere else.
        "unmatched_sells": [o for o in orphans if _is_webull(o.get("venue"))],
        "slippage": summary,
        "note": ("closed round trips only. The buy that opened a position "
                 "still held is in the positions table above, and appears "
                 "here when that position closes. " + _slippage_sentence(summary)),
    }


def _latch_file_name(halt: Any) -> str:
    """The latch file's NAME. The absolute path carries the home directory."""
    return Path(str(getattr(halt, "path", "") or "")).name


def _without_latch_path(text: str, halt: Any) -> str:
    """``text`` with the latch file's absolute path replaced by its name.

    An unreadable latch file writes "the ... file at <path> could not be read"
    into the record's reason, and the reason is served verbatim.
    """
    path = str(getattr(halt, "path", "") or "")
    return text.replace(path, Path(path).name) if path and text else text


def _streak_payload(state: DashboardState, pf) -> dict[str, Any]:
    """The consecutive-losing-days halt, for the drawdown panel. Read only.

    Served even when no streak is running, and that is the point: the live
    answer today is "one losing day, and one is not two", which is information
    an operator needs *before* the second day rather than after it. A panel
    that appeared only once the halt had armed would give them no warning at
    all.

    ``latched`` is ``None`` when no latch is wired, never ``False`` -- an
    engine with the numbers and no latch cannot halt, and rendering that as
    "not halted" would be the dashboard asserting a safety property nobody had
    built. Same rule as the drawdown block above.
    """
    streak = losing_streak(pf, state.config)
    halt = state.consecutive_loss_halt
    out: dict[str, Any] = {
        "clear_command": STREAK_CLEAR_COMMAND,
        # The threshold in dollars *as well as* the ratio, because the operator
        # asked in dollars. It is derived from the float every time it is
        # rendered rather than stored, so it cannot go stale when the float
        # moves -- which is the whole reason the config key is a ratio.
        "day_threshold_dollars": round(streak.float_amount * streak.fraction, 2),
        **streak.as_json(),
    }
    if halt is None:
        out.update({"latched": None, "armed": False,
                    "why": "no losing-streak latch is wired to this page"})
        return out
    record = halt.record()
    out.update({
        "latched": record.halted,
        "armed": record.halted,
        "armed_at": record.armed_at,
        "reason": _without_latch_path(record.reason, halt),
        "cleared_at": record.cleared_at,
        "cleared_by": record.cleared_by,
        # What a past clear signed off. The halt arms again on the next losing
        # day after these, so a page showing "not halted" without them would be
        # describing a desk as free when it is one bad session from stopping.
        "acknowledged_days": list(record.acknowledged_days),
        "armed_state": record.state,
        "path": _latch_file_name(halt),
    })
    return out


def _binding_factor_note(state: DashboardState) -> str:
    """Which factor was short, phrased for the end of a sentence.

    The blockers endpoint already computes this every cycle. Repeating the
    computation here would be a second implementation of the same decision, so
    this reads the same `state` it does and says nothing when it cannot.

    ``CycleView`` has neither a ``best_confidence`` nor a ``reading``
    attribute and never has -- ``getattr(..., "best_confidence", None)``
    always fell through to its default, so this returned ``""`` on every
    cycle since it was written, and the caller's ``elif reading is None``
    branch (below, in ``/api/signals``) was unreachable dead code for the
    same reason (BLIND-RUN-REST3 survivor api-2#3). Fixed to read
    ``CycleResult.top_confidence`` -- the news reading's own peak this
    cycle, already computed by ``Engine.tick`` and published on
    ``view.cycle`` -- rather than a field that was never wired to anything.
    """
    try:
        cycle = getattr(state.view, "cycle", None)
        best = getattr(cycle, "top_confidence", None) if cycle is not None else None
        thresh = getattr(state.view, "signals_threshold", None)
        if thresh is None:
            thresh = _threshold_in_force(state)
        if best is None or thresh is None:
            return ""
        return (f" -- the strongest news reading {best:.2f} against a "
                f"{thresh:.2f} bar")
    except Exception:
        return ""


def _learned_block(state: DashboardState) -> dict[str, Any]:
    """Each tag's graded directional record, and the buy condition in words.

    Reads the FAST record (`signal_reading`, ~78 independent observations per
    tag per day) rather than `path_performance` (~3 a day from round trips).
    Both are graded; only the fast one can move between one trade and the next,
    and until now it graded itself every minute and gated nothing.

    The two are never blended. `signal_reading` measures P(direction correct)
    and `path_performance` measures P(round trip profitable); a direction that
    was right still loses if it does not clear the spread. That is exactly why
    the learned rate is compared against each contract's OWN break-even, which
    is the hurdle the spread imposes -- the rate is per strategy, the bar is per
    contract, and one global threshold could never express that.
    """
    from tbot.learning.learned_rate import learned_rates

    out: dict[str, Any] = {
        # NOT a description of what the bot does: `learned_rate.verdict_for`,
        # which compares a tag's learned rate to a contract's own break-even,
        # has no production caller anywhere in this repository, and this
        # panel is a per-TAG summary with no contract to compare against. The
        # live entry gate is `learning_act_threshold` against `score_contract`
        # (see /api/blockers and /api/confidence for what actually decided
        # this cycle). This line used to read "buys when a strategy's
        # LEARNED rate beats that contract's own break-even", asserting an
        # enforced rule that no code path enforces (BLIND-RUN-REST3 survivor
        # learning-rest#8).
        "buy_condition": ("informational only, NOT the live buying gate: "
                          "the rate each strategy's directional calls have "
                          "actually won, once graded enough of them"),
        "learned": [],
        "learned_ready": 0,
    }
    if state.conn is None:
        out["learned_why"] = "no store open"
        return out
    try:
        # hypotheses_tested is the number of tags graded together: reporting
        # the best of ten without paying for the comparison is how a false
        # edge is manufactured.
        #
        # Under the write lock, as every reader of the loop's shared connection
        # is (storage/db.py). This drove that connection from a web thread
        # while the loop wrote `signal_reading` -- the torn-read shape of the
        # 2026-09-14 500s, swallowed below as "record unreadable"
        # (BLIND-RUN-BCD-W5, survivor 55). Reentrant, so a caller already
        # holding it is fine.
        with write_lock():
            rates = learned_rates(state.conn, hypotheses_tested=10)
    except Exception:                                # a panel never raises
        out["learned_why"] = "record unreadable"
        return out
    rows = []
    for r in sorted(rates.values(), key=lambda x: -x.independent):
        rows.append({"tag": r.tag, "independent": r.independent,
                     "wins": r.wins, "ready": r.ready,
                     "needs": r.needs,
                     "observed": r.observed,
                     # Only ever surfaced once the floor is met.
                     "learned": r.lower if r.ready else None,
                     "text": r.describe()})
    out["learned"] = rows
    out["learned_ready"] = sum(1 for r in rows if r["ready"])
    if not rows:
        out["learned_why"] = "no graded readings yet"
    return out


def _masked_account(account: str | None) -> str | None:
    """The venue's account identifier, with everything but a short suffix hidden.

    This page is served through a public tunnel with no authentication of
    its own (``index.html``'s own comment says so), and the full identifier
    is display-only -- nothing here compares it to anything. Serving it in
    full turned a leaked dashboard URL into a leaked brokerage account
    identifier for no operational benefit: the suffix alone is enough for
    an operator to confirm it is the account they expect (BLIND-RUN-REST3
    survivor critic#5).
    """
    if not account:
        return account
    tail = account[-4:]
    return "•" * max(0, len(account) - 4) + tail


_ACCOUNT_PARAM = re.compile(
    r"(account[_-]?id[\"']?\s*[=:]\s*[\"']?)[A-Za-z0-9_\-]+", re.I)


def _without_account_id(text: Any, account: str | None = None) -> Any:
    """``text`` with the venue's account identifier replaced by ``<account>``.

    ``_masked_account`` covers the one field that *is* the identifier. The
    venue's own exception text is a second way out: the SDK sends the id in the
    query string of its read calls and ``requests`` prints the URL into the
    ``ConnectionError``, which the engine appends to ``CycleResult.errors`` and
    the rejection table keeps for good. Applied where these fields are SERVED
    (``/api/cycles``, ``/api/refusals``, ``/api/webull``), so the stored record
    is untouched and the engine's prefix classification still reads the
    original. Removes, in order: the configured id wherever it appears; the
    value of any ``account_id=`` / ``"accountId":`` parameter, whole or clipped
    by the 180-character health detail; and, as a net, a bare alphanumeric
    token of the id's own width (20 or more characters when the configured id
    is not known) that mixes letters and digits.
    """
    if not isinstance(text, str) or not text:
        return text
    known = account if account and len(account) >= 8 else None
    if known:
        text = text.replace(known, "<account>")
    text = _ACCOUNT_PARAM.sub(r"\1<account>", text)
    width = str(len(known)) if known else "20,"
    return re.sub(
        rf"\b(?=[A-Za-z0-9]*[A-Za-z])(?=[A-Za-z0-9]*\d)[A-Za-z0-9]{{{width}}}\b",
        "<account>", text)


def _realtime_spot(state: DashboardState) -> dict[str, Any]:
    """The independently-polled spot, or an explicit absence.

    Never falls back to the chain's own spot: a fresh price and a
    fifteen-minute-old one reported under the same name is how a stale feed
    stops being visible. When the rotation has nothing, `realtime_spot` is
    None and the page says so rather than showing the chain's number twice.
    """
    rot = getattr(state, "spot_rotation", None)
    if rot is None:
        return {"realtime_spot": None, "realtime_why": "no spot rotation"}
    now = dt.datetime.now(dt.UTC)
    try:
        price = rot.consensus(now)
        fresh = list(rot.fresh(now))
        disagree = rot.disagreement(now)
    except Exception:                                # a panel never raises
        return {"realtime_spot": None, "realtime_why": "rotation unreadable"}
    if price is None or not fresh:
        return {"realtime_spot": None,
                "realtime_why": "no source answered inside its freshness window"}
    return {
        "realtime_spot": float(price),
        # `SpotReading.source`, not `.name`. The first version read `.name`,
        # defaulted to "?" and rendered "? ?" on the live page while every test
        # passed -- because the test double had the attribute the real class
        # does not. A fixture that is kinder than production is how a live path
        # stays broken behind a green suite.
        "realtime_sources": sorted(r.source for r in fresh),
        "realtime_age_s": min((r.age_s(now) for r in fresh), default=None),
        "realtime_disagreement": disagree,
    }


# `SIMULATED_VENUES` -- venues whose results are not evidence about a market --
# is imported from `storage.ledger_join` at the top of this module and
# re-exported here, where the panels that use it live.
#
# A simulator is its own counterparty, so its wins say nothing about whether a
# price was available. Kept beside the real venues on the page and never added
# to them. `test_the_simulator_venue_name_matches_the_broker` pins it against
# `SimulatedBroker.venue` so the two cannot drift.
#
# It used to be spelled out twice -- `{"simulator"}` here and all five of
# `{"simulator", "sim", "paper_sim", "backtest", "lab"}` as a local inside
# `calibrate` -- so this panel and the calibrator could disagree about whether a
# `paper_sim` fill was real. One definition now, and the wider of the two: a
# venue wrongly called real is the failure that costs money, and one wrongly
# called simulated only costs evidence.


def _realised_by_venue(conn) -> list[dict[str, Any]] | None:
    """Realised P&L per venue, from the ledger. ``None`` when there is no store.

    Read from round trips rather than the book because `Portfolio.positions` is
    keyed by symbol and carries a `venue` that is reset on every re-open, so a
    contract traded at two venues reports only the later one. `RoundTrip.venue`
    names both halves and labels a mismatch `"<entry>-><exit>"` rather than
    picking one.

    Ordered with real venues first and the simulator last, so the figure a
    statement can be checked against leads.
    """
    if conn is None:
        return None
    # `read_round_trips`, not `load_round_trips`: the latter never raises, so
    # this `try/except` could never catch the read failure it was written
    # for, and a read failure silently reported "no trips at any venue"
    # rather than "unknown" (BLIND-RUN-REST3 survivor api-2#7).
    try:
        read = read_round_trips(conn)
    except Exception:
        log.exception("could not read round trips for the venue split")
        return None
    if read is None:
        return None
    trips, _orphans = read
    agg: dict[str, dict[str, float]] = {}
    for t in trips:
        # `None` is provenance nobody recorded, and it is its own tier. Folding
        # it into either real or simulated would be a positive claim about a
        # fill that never carried one.
        key = t.venue if t.venue else VENUE_UNKNOWN
        row = agg.setdefault(key, {"trips": 0, "gross": 0.0, "fees": 0.0})
        row["trips"] += 1
        row["gross"] += t.gross
        row["fees"] += t.fees
    # Split into parts before asking. `v in SIMULATED_VENUES` was an exact
    # test on the whole label, so "webull->simulator" -- a round trip opened at
    # one venue and closed at another -- read as a REAL venue and was painted
    # in profit-and-loss colour among them (BLIND-RUN-BCD-W5, survivor 26).
    # Any simulated part makes the row not evidence about a market, and a
    # compound label is flagged as the cross-venue artifact it is.
    out = []
    for v, r in agg.items():
        parts = _venue_parts(v)
        out.append({"venue": v, "trips": int(r["trips"]),
                    "gross": round(r["gross"], 2), "fees": round(r["fees"], 4),
                    "net": round(r["gross"] - r["fees"], 2),
                    "simulated": any(p in SIMULATED_VENUES for p in parts),
                    "cross_venue": len(parts) > 1})
    out.sort(key=lambda r: (r["simulated"] or r["cross_venue"], r["simulated"],
                            -abs(r["net"])))
    return out


def _realised_by_venue_counted(conn, pf) -> list[dict[str, Any]] | None:
    """`_realised_by_venue` with each row saying whether the mandate counts it.

    On a real desk (Rule M) a row with a simulated part is kept as history and
    NOT counted: it is in no total and the book never booked it. Every other row
    counts. ``None`` still means no store, never an empty split.
    """
    rows = _realised_by_venue(conn)
    if rows is None:
        return None
    ex = getattr(pf, "mandate_exclusion", None)
    real_desk = bool(getattr(pf, "real_desk", False)
                     or (ex is not None and ex.real_desk))
    for row in rows:
        row["counted"] = not (real_desk and row["simulated"])
    return rows


def _age_at_least_s(snap, now: dt.datetime) -> float | None:
    """A FLOOR on how old this book really is, in seconds.

    `data_age_s` is `ASSUMED_DELAY_S` on every source that publishes no
    timestamp -- a hardcoded 900.0, stamped unconditionally. Measured on the
    live store: `age_is_measured` is 0 on all 6,159 rows of `chain_summary` and
    `nasdaq_chain.data_age_s` is exactly 900 on all 5,417 of its own, queried
    read-only 2026-09-19T19:35Z. "All of the live store", not "ever taken": see
    `DataAccuracy.staleness_is_measured` for what the archive holds.

    Inside the session that assumption is reasonable. Outside it, it is a
    falsehood in the dangerous direction. At 22:21 ET on 2026-09-18 the header
    read "TSLA $364.37 (15m old)" while the chain's underlying had been frozen
    at that exact price since the 16:00 close -- identical on eight consecutive
    snapshots. The prices were **6.4 hours** old and the page said fifteen
    minutes: understated by a factor of 25.

    "Stale data is always visibly stale. A dashboard that looks fine while the
    feed is dead is worse than one that is obviously broken."

    An assumed delay cannot give the true age, but it CANNOT be younger than the
    last moment the market traded, and that is knowable from the calendar. So
    this returns the larger of the two: the vendor's claim, and time since the
    most recent close. `None` when there is nothing to reason about.

    **The arithmetic is not here any more, and that is the point.** It lives in
    `market_calendar.age_at_least_s`, because two other places must read the
    same number or they are not the same gate: `risk.rules.r9_quote_freshness`,
    which decides what may be traded, and `ChainRouter.max_age_s`, whose own
    docstring claims to mirror it. A dashboard that told a different story from
    the gates would be the "looks fine while the feed is dead" failure with the
    honest number one function away. This is the adapter that reads the two
    fields off a snapshot; the calendar reasoning is shared.

    **A book kept through an outage ages with the wall clock, not just at
    ingest.** `age_at_least_s(claimed, now, measured=True)` returns `claimed`
    untouched -- correct for a book fetched THIS cycle, where `claimed` and
    "how old is it right now" are the same question. It is wrong for one
    `latest["chain"]` is still holding from a prior cycle while nothing has
    refreshed it since: Webull is now the only option-price source
    (DESIGN-webull-only-2026-09-27.md), and during an outage the book's
    `data_age_s` is frozen at whatever it claimed the instant it arrived while
    real time keeps moving. A book struck at 09:30 with a 3s claim, still the
    one on the page at 09:45 with no fetch in between, is fifteen minutes old,
    not three seconds -- so what is floored here is not the bare claim but the
    claim plus however long this process has been holding it:
    `claimed + max(0, now - ingest_ts)`. On a book fetched this cycle
    `ingest_ts` is `now`, so this adds nothing and every ordinary trading cycle
    is unchanged. Display only, same as the rest of this function: the gates
    do not read this adapter.

    Never raises: a header that cannot render is worse than one reading an
    assumed age.
    """
    if snap is None:
        return None
    raw_claimed = getattr(snap, "data_age_s", None)
    if raw_claimed is None:
        return None
    try:
        claimed = float(raw_claimed)
        ingest_ts = getattr(snap, "ingest_ts", None)
        if ingest_ts is not None:
            claimed += max(0.0, (now - ingest_ts).total_seconds())
        return age_at_least_s(
            claimed, now,
            # A measured age is the real thing and needs no floor -- but it is
            # still not immune to time passing while it sits unrefreshed.
            measured=bool(getattr(snap, "age_is_measured", False)))
    except Exception:
        log.exception("could not floor the book age; reporting the claim")
        return float(raw_claimed)


BAR_STALE_INTERVALS = 3
"""A bar series is stale when its newest closed bar is more than this many of ITS OWN
intervals behind, counted in SESSION time (the exchange calendar), not wall-clock.

It was a flat 900 s. Wall-clock called every series stale all evening and all weekend,
and it was blind the other way: a one-minute series ten minutes behind in the session
is three times too old, and 900 s called it fresh (WB-E; docs/audit/DESIGN-webull-bars-
2026-09-27.md section 7.5)."""


def _interval_minutes(label: object, default: int | None = None) -> int | None:
    """``'5m'`` -> 5. ``default`` for anything that is not a whole number of minutes."""
    m = re.fullmatch(r"(\d{1,3})m", str(label or "").strip().lower())
    return int(m.group(1)) if m and int(m.group(1)) > 0 else default


def _last_session_open(now: dt.datetime) -> dt.datetime | None:
    """The open of the most recent session that had opened by ``now`` (calendar)."""
    day = market_date(now)
    for _ in range(10):
        sess = session_for(day)
        if sess is not None and sess.open <= now:
            return sess.open
        day -= dt.timedelta(days=1)
    return None


def _series_staleness(newest_open: dt.datetime, span: dt.timedelta,
                      now: dt.datetime) -> tuple[float, bool | None, bool]:
    """``(age_s, stale, market_closed)`` for a bar series whose newest closed bar
    OPENED at ``newest_open`` and lasts ``span``.

    ``age_s`` is SESSION seconds since that bar closed, so with the market shut it is
    the age as of the last close and does not grow overnight. In a session the series
    is stale beyond three of its own intervals. With the market closed it is not called
    stale for being old (the close is the last thing it could have held) -- unless it
    holds nothing from the most recent session at all, which no close explains.
    """
    closes = newest_open + span
    closed = not _regular_session_open(now)
    age = market_seconds_between(closes, now)
    if closed:
        opened = _last_session_open(now)
        stale: bool | None = None if opened is None else closes <= opened
    else:
        stale = age > BAR_STALE_INTERVALS * span.total_seconds()
    return age, stale, closed


def _last_bar(view: CycleView, now: dt.datetime | None = None) -> dict[str, Any]:
    """The age of the bar series a forecast or a chart read was drawn from.

    Read off the cycle's own intraday series -- the one both the forecast band
    (``forecast_from_bars``) and the chart read (``read_regime``) are built
    from. ``None`` throughout when there is no series or no bar: unknown, and
    not fresh. A bar's ``ts`` is its OPEN. ``last_bar_age_s`` is the plain elapsed
    time; ``stale`` is decided in session time against the series' own interval
    (:func:`_series_staleness`), so a close read in the evening is not stale and
    ``market_closed`` says so.
    """
    series = getattr(view, "intraday", None)
    bars = getattr(series, "bars", None) or []
    ts = getattr(bars[-1], "ts", None) if bars else None
    if not isinstance(ts, dt.datetime) or ts.tzinfo is None:
        return {"last_bar_at": None, "last_bar_age_s": None, "stale": None}
    now = now or dt.datetime.now(dt.UTC)
    age = max(0.0, (now - ts).total_seconds())
    # The chart is drawn from the five-minute series; an interval the series does not
    # state is read as that, which is the only one the cycle builds it from.
    minutes = _interval_minutes(getattr(series, "interval", None), 5)
    _session_age, stale, closed = _series_staleness(
        ts, dt.timedelta(minutes=minutes or 5), now)
    return {"last_bar_at": ts.isoformat(), "last_bar_age_s": round(age, 1),
            "stale": stale, "market_closed": closed}


# ---- the Webull bars, as recorded (WB-E) ----
#
# Writer: ``BarBook.record_serve``, one line per cycle in
# ``<data_dir>/bars/webull-<ET date>.jsonl`` (WB-D). This is the reader. It reads the
# newest ``kind: "serve"`` line by a bounded tail and nothing else: it does not import or
# build the BarBook (which holds append state), does not import the Webull quotes module
# and holds no key. The tier is RECORDED, real-time Webull; it is never blended with the
# stockanalysis series and the label says which it is.

BARS_INTERVALS = ("1m", "3m", "5m", "10m")
BARS_TAIL_BYTES = 64 * 1024
BARS_FILES_TRIED = 3
BARS_LABEL = "recorded, Webull"


def _tail_serve_lines(path: Path) -> list[dict[str, Any]]:
    """The ``serve`` records in the last 64 KiB of ``path``, NEWEST FIRST.

    A torn line (a cut write, or the partial first line of the tail) is skipped, never
    guessed at; so is a line that is not the shape the writer produces. ``[]`` for a file
    that cannot be read.
    """
    import json

    try:
        with open(path, "rb") as fh:
            fh.seek(0, 2)
            size = fh.tell()
            start = max(0, size - BARS_TAIL_BYTES)
            fh.seek(start)
            raw = fh.read()
    except OSError:
        return []
    lines = raw.split(b"\n")
    if start > 0:
        lines = lines[1:]                      # the first line is cut mid-record
    out: list[dict[str, Any]] = []
    for line in reversed(lines):
        if not line.strip():
            continue
        try:
            rec = json.loads(line.decode("utf-8", errors="replace"))
        except ValueError:
            continue
        if (isinstance(rec, dict) and rec.get("kind") == "serve"
                and isinstance(rec.get("intervals"), dict)
                and _parse_instant(rec.get("cycle_at")) is not None):
            out.append(rec)
    return out


def _read_bars_serve(data_dir: str) -> dict[str, Any] | None:
    """The newest serve line, and when the current run of unanswered requests began.

    Looks in the newest ``webull-<date>.jsonl`` files (the real-time tier only; a
    ``webull-delayed-`` file is a different tier and is not read), newest first, and
    returns ``None`` when no serve line is found: not recorded, never zero bars.
    """
    root = Path(data_dir).expanduser() / "bars"
    try:
        files = sorted(root.glob("webull-????-??-??.jsonl"), reverse=True)
    except OSError:
        return None
    lines: list[dict[str, Any]] = []
    for path in files[:BARS_FILES_TRIED]:
        lines.extend(_tail_serve_lines(path))
        if lines:
            break
    if not lines:
        return None
    newest = lines[0]
    since = _parse_instant(newest.get("cycle_at"))
    # Walk back over the consecutive cycles whose request was not answered.
    for rec in lines:
        req = rec.get("request") if isinstance(rec.get("request"), dict) else {}
        if req.get("answered") is True:
            break
        stamp = _parse_instant(rec.get("cycle_at"))
        if stamp is not None:
            since = stamp
    return {"line": newest, "unanswered_since": since}


def _bars_mode_now() -> str | None:
    """``off`` | ``shadow`` | ``on`` exactly as the switches panel reads it, or ``None``
    (unknown) when it cannot be read."""
    import os

    try:
        from tbot.app import bars_mode

        return bars_mode(os.environ)
    except Exception:                               # unreadable is unknown, never off
        log.info("the bars mode could not be read")
        return None


def _whole(value: object) -> int | None:
    return value if isinstance(value, int) and not isinstance(value, bool) else None


def _bars_payload(state: DashboardState, view: CycleView, now: dt.datetime) -> dict[str, Any]:
    """The ``bars`` block of ``GET /api/regime``. Never raises. Display only.

    Four rows (1m, 3m, 5m, 10m), each ``newest_final_ts``, ``count``, ``withheld`` and a
    ``stale`` flag decided in session time. Outside a session ``market_closed`` is true
    and the age is as of the last close. ``recorded`` is False, with the reason in words
    and every count ``None``, when there is no serve line: a missing file is not zero bars.
    """
    mode = _bars_mode_now()
    cfg = state.config or {}
    data_dir = str(cfg.get("data_dir") or (Path.home() / ".trading-bot"))
    cycle_s = _cycle_seconds(cfg)
    closed = not _regular_session_open(now)
    base: dict[str, Any] = {
        "recorded": False, "mode": mode, "tier": BARS_LABEL, "source": "webull",
        "label": None, "market_closed": closed, "cycle_seconds": cycle_s,
        "cycle_at": None, "cycle_age_s": None, "cycle_stale": None,
        "request": None, "unavailable": None, "note": None,
        "intervals": [{"interval": name, "newest_final_ts": None, "count": None,
                       "withheld": None, "age_s": None, "stale": None}
                      for name in BARS_INTERVALS],
    }
    try:
        _ok, found = _ledger_cached(
            state, "bars", view, market_date(now),
            lambda: (True, _read_bars_serve(data_dir)))
    except Exception as exc:                        # a panel never raises
        log.exception("the recorded bars could not be read")
        base["note"] = f"the recorded bars could not be read: {type(exc).__name__}"
        return base
    if found is None:
        base["note"] = (
            "not recorded: TBOT_WEBULL_BARS is off, so the bars are not recorded"
            if mode == "off" else
            "not recorded: no serve line was found in the Webull bar files, so nothing "
            "is known about the bars (this is not zero bars)")
        return base
    rec = found["line"]
    cycle_at = _parse_instant(rec.get("cycle_at"))
    req = rec.get("request") if isinstance(rec.get("request"), dict) else {}
    base["recorded"] = True
    base["cycle_at"] = cycle_at.isoformat() if cycle_at else None
    base["label"] = (f"{BARS_LABEL}, as of cycle "
                     f"{cycle_at.astimezone(ET):%H:%M} ET" if cycle_at else BARS_LABEL)
    if cycle_at is not None:
        base["cycle_age_s"] = round(max(0.0, (now - cycle_at).total_seconds()), 1)
        # A loop that stopped must show. In session the serve line is written every
        # cycle, so one three cycles of market time old means the loop is not writing.
        base["cycle_stale"] = (None if closed else
                               market_seconds_between(cycle_at, now) > 3 * cycle_s)
    base["request"] = {k: req.get(k) for k in ("asked", "answered", "problem", "count")}
    if req.get("answered") is False:
        since = found.get("unanswered_since")
        problem = req.get("problem") or "no reason was recorded"
        base["unavailable"] = (
            f"unavailable since {since.astimezone(ET):%H:%M} ET: {problem}"
            if isinstance(since, dt.datetime) else f"unavailable: {problem}")
    rows = []
    for name in BARS_INTERVALS:
        info = rec["intervals"].get(name)
        info = info if isinstance(info, dict) else {}
        newest = _parse_instant(info.get("newest_final_ts"))
        minutes = _interval_minutes(name)
        age = stale = None
        if newest is not None and minutes:
            age, stale, _c = _series_staleness(newest, dt.timedelta(minutes=minutes), now)
            age = round(age, 1)
        rows.append({"interval": name,
                     "newest_final_ts": newest.isoformat() if newest else None,
                     "count": _whole(info.get("count")),
                     "withheld": _whole(info.get("withheld")),
                     "age_s": age, "stale": stale})
    base["intervals"] = rows
    return base


def _fee_basis_now() -> dict[str, Any]:
    """How today's per-contract fee was arrived at, in words the page can show.

    Never raises: a panel that cannot render a provenance label is worse than
    one that shows a dash, and this is display only.
    """
    try:
        from tbot.broker.fees import FeeBasis, schedule_for

        sched = schedule_for(market_date(dt.datetime.now(dt.UTC)))
        basis = getattr(sched, "basis", None)
        measured = basis == FeeBasis.VENUE_MEASURED
        return {
            "basis": str(basis) if basis is not None else None,
            "measured": bool(measured),
            # P4 (review, 21 Nov 2026): the rate is served only for a MEASURED basis. For the published
            # schedule it is a default 0.0, not a reading, and the page drew "$0.00 a contract": unknown
            # became zero. `None` says "no rate was established".
            "venue_fee_per_contract": (
                round(float(getattr(sched, "venue_fee_per_contract", 0.0) or 0.0), 4)
                if measured else None),
            # The page prints THIS, so it can never say "measured" about a rate
            # the note beside it calls INFERRED. `measured` stays True (it is
            # pinned, and the enum's own naming is not this module's to change);
            # the words a reader sees are the honest ones.
            "label": ("venue rate, inferred" if measured
                      else "published schedule only"),
            "note": (
                "the venue's own charge, INFERRED from one account-level "
                "figure across 24 fills rather than read per fill"
                if measured else
                "the published regulatory schedule only; this venue has not "
                "been measured, which is not the same as charging nothing"),
        }
    except Exception:
        log.exception("fee basis not readable")
        return {"basis": None, "measured": False,
                "venue_fee_per_contract": None,
                "label": "fee basis not readable",
                "note": "the fee basis could not be read"}


# ---------------------------------------------------------------------------
# UI-7: the dashboard's own reads.
#
# Everything below is display only. Nothing here writes to the ledger, nothing
# takes the trading loop's lock, and every function that touches the ledger
# answers "could not read" as a sentence rather than as an empty answer or a
# 500: unknown is not zero, and a failed read is not an empty one.
# ---------------------------------------------------------------------------

def _ro_read(state: DashboardState, fn) -> tuple[bool, Any]:
    """Run ``fn(ro)`` on the dashboard's PRIVATE read-only ledger connection.

    Returns ``(True, value)``, or ``(False, reason)`` with the reason in words
    the page can print. **The trading loop never waits on this.** The ledger is
    in WAL mode, where a reader on its own connection neither blocks the writer
    nor waits for it; ``write_lock()`` exists because two threads share ONE
    connection, and this is a second one, outside that hazard. It is serialised
    by a web-only lock that the loop never takes.

    The only statement that touches the shared connection is one ``PRAGMA
    database_list``, once per process, to find the file. Any ``sqlite3.Error``
    closes the private connection (the next request reopens it) and answers
    ``(False, ...)``; an in-memory ledger has no file to open and says so.
    """
    shared = state.conn
    if shared is None:
        return False, "no ledger attached; the record cannot be read"
    with state._ro_lock:
        try:
            if state._ro_path is None:
                with write_lock():
                    listed = shared.execute("PRAGMA database_list").fetchall()
                found = ""
                for row in listed:
                    if row[1] == "main":
                        found = row[2] or ""
                state._ro_path = found
            if not state._ro_path:
                return False, "no ledger file to read"
            if state._ro_conn is None:
                # `as_uri()` percent-encodes a `#` in the path, which a bare
                # `file:` + path would read as the start of a fragment.
                uri = Path(state._ro_path).resolve().as_uri() + "?mode=ro"
                ro = sqlite3.connect(uri, uri=True, check_same_thread=False,
                                     timeout=5.0)
                ro.row_factory = sqlite3.Row
                state._ro_conn = ro
            return True, fn(state._ro_conn)
        except sqlite3.Error as exc:
            log.warning("the dashboard's read-only ledger read failed: %s", exc)
            _close_ro(state)
            return False, f"the record could not be read: {exc}"
        except Exception as exc:                    # a panel never raises
            log.exception("the dashboard's read-only ledger read failed")
            _close_ro(state)
            return False, f"the record could not be read: {type(exc).__name__}"


def _close_ro(state: DashboardState) -> None:
    ro, state._ro_conn = state._ro_conn, None
    if ro is not None:
        with contextlib.suppress(Exception):        # already gone
            ro.close()


# ---- MACD/RSI (paper): the operator's reversal rule, as the page reads it ----

def _json_safe(value: Any, depth: int = 0) -> Any:
    """``value`` as something the JSON encoder cannot refuse. Never raises.

    Starlette encodes a response with ``allow_nan=False``: ONE NaN or infinity anywhere in a
    published state would turn the whole endpoint into a 500 and the panel into "did not answer".
    A non-finite number is unknown, so it becomes ``None`` (never zero); a stamp becomes its ISO
    text; anything else that is not plain data becomes its text; and a structure deeper than the
    state ever is (six levels) is cut rather than followed.
    """
    if value is None or isinstance(value, (bool, str)):
        return value
    if isinstance(value, int):
        return value
    if isinstance(value, float):
        return value if math.isfinite(value) else None
    if isinstance(value, dt.datetime):
        return value.isoformat()
    if depth >= 6:
        return None
    if isinstance(value, Mapping):
        return {str(k): _json_safe(v, depth + 1) for k, v in value.items()}
    if isinstance(value, (list, tuple, set, frozenset)):
        return [_json_safe(v, depth + 1) for v in value]
    return str(value)


def _macd_rsi_rows(ro: sqlite3.Connection,
                   day: dt.date) -> tuple[list[dict[str, Any]], str | None]:
    """Today's ``macd_rsi_bar`` rows and, if they could not all be read, why. Read-only.

    ``shadow_learning.storage.macd_rsi.read_day`` never raises: a missing table and a locked database both come
    back as an empty list, which on a page is "no signal today". So the count is asked first, by
    a statement that DOES raise (a missing table, a locked file), and a day whose rows were
    counted and not all read says so. The error propagates to :func:`_ro_read`, which closes the
    private connection and answers in words.
    """
    from tbot.shadow_learning.storage.macd_rsi import read_day

    counted = ro.execute("SELECT COUNT(*) FROM macd_rsi_bar WHERE day = ?",
                         (day.isoformat(),)).fetchone()[0]
    rows = read_day(ro, day)
    _attach_macd_rsi_shadow_rows(ro, rows, day)
    if len(rows) < counted:
        return rows, (f"The ledger holds {counted} bar rows for {day.isoformat()}. "
                      f"The bot could read only {len(rows)}.")
    return rows, None


_MACD_RSI_SHADOW_AFTER_CLOSE_S = 300.0
"""A shadow row belongs to a bar if it was written from the bar's open to this long after its close."""


def _attach_macd_rsi_shadow_rows(ro: sqlite3.Connection, rows: list[dict[str, Any]], day: dt.date) -> None:
    """Give each bar row its ``shadow`` list: the ``shadow_prediction`` rows of ``signal = 'macd_rsi'`` taken from it
    (P-7, UI-N19, 21 Nov 2026). A read-time join, no schema change.

    ``macd_rsi_bar.outcome`` is the LATEST cycle's word, so a bar whose first cycle priced a contract and whose
    later cycle found none read "no-contract" beside a closed shadow trade of that very bar. A shadow row is a
    bar's if it is for the bar's contract and was written from the bar's open to five minutes after its close;
    a row that fits two bars (the windows overlap) goes to ONE, the latest bar that had already closed. Every row
    is served. A bar that named no contract has nothing to join on: ``[]``. If the shadow table cannot be read the
    list is ``None``, never ``[]``: unknown is not empty. Never raises."""
    try:
        got = ro.execute(
            "SELECT cycle_at, occ_symbol, entry_price, risk_allowed, refusing_rule, resolved, resolution, "
            "pnl_dollars, pnl_pct, exit_price, exit_at FROM shadow_prediction "
            "WHERE market_date = ? AND signal = 'macd_rsi' ORDER BY cycle_at, id", (day.isoformat(),)).fetchall()
    except sqlite3.Error as exc:
        log.warning("the MACD/RSI shadow rows could not be read: %s", exc)
        for r in rows:
            r["shadow"] = None
        return
    bars: list[tuple[dict[str, Any], dt.datetime, dt.datetime]] = []
    for r in rows:
        r["shadow"] = []
        opened, closed = _parse_instant(r.get("bar_ts")), _parse_instant(r.get("closes_at"))
        if r.get("occ_symbol") and opened is not None and closed is not None:
            bars.append((r, opened, closed))
    after = dt.timedelta(seconds=_MACD_RSI_SHADOW_AFTER_CLOSE_S)
    for g in got:
        when = _parse_instant(g["cycle_at"])
        if when is None:
            continue
        fits = [(r, o, c) for r, o, c in bars
                if r["occ_symbol"] == g["occ_symbol"] and o <= when <= c + after]
        if not fits:
            continue
        closed_before = [f for f in fits if f[2] <= when]
        owner = max(closed_before, key=lambda f: f[2])[0] if closed_before else min(fits, key=lambda f: f[1])[0]
        exit_at = _parse_instant(g["exit_at"])
        owner["shadow"].append({
            "cycle_at": when.astimezone(ET).isoformat(), "occ_symbol": g["occ_symbol"],
            "entry_price": g["entry_price"], "risk_allowed": bool(g["risk_allowed"]),
            "refusing_rule": g["refusing_rule"], "resolved": bool(g["resolved"]), "resolution": g["resolution"],
            "pnl_dollars": g["pnl_dollars"], "pnl_pct": g["pnl_pct"], "exit_price": g["exit_price"],
            "exit_at": None if exit_at is None else exit_at.astimezone(ET).isoformat()})


def _macd_rsi_payload(state: DashboardState, now: dt.datetime) -> dict[str, Any]:
    """The body of ``GET /api/macd_rsi``. Read-only; never raises.

    ``state`` is the last cycle's published reading (``DashboardState.macd_rsi``) and ``rows`` are
    today's per-bar rows from the ledger on the private read-only connection, for the EASTERN
    market date of ``now`` (``market_date``, never the UTC date: at 21:34 Eastern the UTC date is
    already tomorrow, and the page would show an empty day).

    Freshness is :func:`_drive_freshness`'s rule, in session time: a state older than three
    cycles, from an earlier session, or older than the published view by more than a cycle and a
    half is ``stale`` with the reason; with the market closed it is not stale (nothing is being
    written) and ``market_closed`` says so. A state whose ``as_of`` carries no timezone, or cannot
    be read, has an UNKNOWN age: it is stale while the market is open, never fresh.

    ``available`` is about the state alone (``False`` until a cycle has published one, with a
    plain ``why``); the rows are served regardless, because they are the record.
    """
    cfg = state.config or {}
    cycle_s = _cycle_seconds(cfg)
    day = market_date(now)
    published = getattr(state, "macd_rsi", None)
    open_now = _regular_session_open(now)
    # UI-N11 (20 Nov 2026): whether macd_rsi may place an order, from `macd_rsi_mode` ("act" or
    # "shadow"; anything else is None, unknown). The block said "paper money" for a shadow strategy.
    raw_mode = cfg.get("macd_rsi_mode", DEFAULTS.get("macd_rsi_mode"))
    out: dict[str, Any] = {
        "available": False, "why": "No cycle has published a MACD/RSI reading yet.",
        "state": None, "day": day.isoformat(), "rows": [], "rows_error": None,
        "age_s": None, "stale": False, "stale_why": None, "market_closed": not open_now,
        "strategy_mode": raw_mode if raw_mode in ("act", "shadow") else None,
        "cycle_seconds": cycle_s, "computed_at": now.isoformat()}

    ok, got = _ro_read(state, lambda ro: _macd_rsi_rows(ro, day))
    if ok:
        out["rows"] = [_json_safe(r) for r in got[0]]
        out["rows_error"] = got[1]
    else:
        out["rows_error"] = str(got)

    if not isinstance(published, Mapping):
        if published is not None:
            out["why"] = ("The published MACD/RSI reading is not a table of fields. "
                          "The page does not show it.")
        return out
    out["available"] = True
    out["why"] = ""
    out["state"] = _json_safe(published)
    as_of = None
    raw = published.get("as_of")
    if isinstance(raw, dt.datetime):
        as_of = raw
    elif isinstance(raw, str):
        with contextlib.suppress(ValueError):
            as_of = dt.datetime.fromisoformat(raw)
    stale, why, age_s = _drive_freshness(as_of, state.view.at, now, cycle_s)
    if age_s is None and stale is None:
        # An unreadable time is an unknown age; with the market open that is not "fresh".
        stale = open_now
    out["age_s"] = age_s
    out["stale"] = bool(stale)
    out["stale_why"] = why if stale else None
    return out


_MACD_RSI_BAR_STALE_S = 600.0
"""A newest closed five-minute bar that closed longer ago than this, in session, is STALE on the
TSLA page: two bar periods, the rule's own limit (``shadow_learning.compute.macd_rsi.STALE_BAR_PERIODS``)."""


def _macd_rsi_fills(ro: sqlite3.Connection, day: dt.date) -> list[dict[str, Any]]:
    """The REAL paper round trips the MACD/RSI strategy opened or closed on ``day``, from the
    ledger on the private read-only connection. A lot is the strategy's only if the order that
    opened it carries ``carried_by == "macd_rsi"`` in its recorded meta. Raises when the ledger
    cannot be read (the caller says so; an unreadable ledger is not "no trade today")."""
    from tbot.data.chain import parse_occ_symbol

    read = read_round_trips(ro)
    if read is None:
        raise RuntimeError("the trade ledger could not be read")
    out: list[dict[str, Any]] = []
    for t in sorted(read[0], key=lambda trip: trip.closed_at):
        if (t.why_bought or {}).get("carried_by") != "macd_rsi":
            continue
        if day not in (t.opened_on, t.closed_on):
            continue
        try:
            right = parse_occ_symbol(t.occ_symbol)[2].upper()
        except ValueError:
            right = ""
        out.append({
            "contract": t.occ_symbol, "side": {"C": "call", "P": "put"}.get(right),
            "qty": t.quantity, "entry": round(t.entry_price, 4), "exit": round(t.exit_price, 4),
            "pnl": round(t.net, 2), "opened_at": t.opened_at.astimezone(ET).isoformat(),
            "closed_at": t.closed_at.astimezone(ET).isoformat(),
            "exit_reason": (t.why_sold or {}).get("reason"), "venue": t.venue})
    return out


def _macd_rsi_tsla_view(state: DashboardState, day: dt.date, now: dt.datetime) -> dict[str, Any]:
    """TSLA's MACD/RSI page data from the TRADING path's own record: the published state and
    ``macd_rsi_bar`` rows of ``GET /api/macd_rsi`` and the real paper fills in the ledger. Read-only;
    never raises. The record-only watcher writes none of this and reads none of it."""
    core = _macd_rsi_payload(state, now)
    published = core.get("state") if isinstance(core.get("state"), Mapping) else None
    rows = [r for r in (core.get("rows") or []) if isinstance(r, Mapping)]
    out: dict[str, Any] = {"available": bool(core.get("available")),
                           "note": core.get("why") or "", "rows": None}
    if published is not None:
        last = published.get("last") if isinstance(published.get("last"), Mapping) else {}
        closes = last.get("closes_at")
        closes_at = (dt.datetime.fromisoformat(closes) if isinstance(closes, str) else None)
        if closes_at is not None and closes_at.tzinfo is None:
            closes_at = None
        five_age = None if closes_at is None else max(0.0, (now - closes_at).total_seconds())
        closed = core.get("market_closed") is True
        if closed:
            name, why = "CLOSED", "the market is closed; the figures are as of the last bar"
        elif core.get("stale"):
            name, why = "STALE", str(core.get("stale_why") or "the published reading is stale")
        elif published.get("enabled") is False:
            name, why = "NO DATA", str(published.get("switch_why") or "the strategy is switched off")
        elif five_age is None or five_age > _MACD_RSI_BAR_STALE_S:
            name = "STALE"
            why = ("no closed five-minute bar has been read yet" if five_age is None else
                   f"the newest closed five-minute bar closed {five_age:.0f} s ago "
                   f"(limit {_MACD_RSI_BAR_STALE_S:.0f} s)")
        else:
            name, why = "LIVE", "the trading path's reading of the newest closed five-minute bar"
        out["live"] = {
            "state": name, "live": name == "LIVE", "why": why, "cycle_at": published.get("as_of"),
            "cycle_age_s": core.get("age_s"), "five_minute_bar_closes_at": closes,
            "five_minute_age_s": five_age, "status": last.get("status"), "side": last.get("side"),
            "reason": last.get("reason"), "in_window": last.get("status") != "out-of-window",
            "reading": {k: last.get(k) for k in
                        ("bar_ts", "closes_at", "rsi", "macd", "signal", "hist", "adx", "close",
                         "age_s", "hist_prev")} | {"state": "ok" if last.get("rsi") is not None
                                                   else "none", "why": last.get("reason")},
            "phase": "session"}
        out["fires_today"] = published.get("fires_today")
        out["fires_cap"] = published.get("fires_cap")
        out["open_position"] = published.get("open_position")
        out["cooloff_until"] = published.get("cooloff_until")
        out["params"] = published.get("params")
    out["signals"] = [{
        "signal_key": f"{r.get('bar_ts')}|{r.get('side')}", "bar_ts": r.get("bar_ts"),
        "side": r.get("side"), "status": r.get("status"), "rsi": r.get("rsi"),
        "hist": r.get("hist"), "adx": r.get("adx"), "close": r.get("close"),
        "reason": r.get("reason"),
        "outcome": (str(r.get("outcome") or "none")
                    + (f": {r['outcome_detail']}" if r.get("outcome_detail") else ""))}
        for r in rows if r.get("status") in ("signal", "flat-ignored")]
    out["recent_bars"] = [{k: r.get(k) for k in
                           ("bar_ts", "status", "side", "rsi", "macd", "hist", "adx", "close",
                            "reason")} for r in rows[-12:]]
    ok, got = _ro_read(state, lambda ro: _macd_rsi_fills(ro, day))
    if ok:
        out["rows"] = got
    else:
        out["note"] = f"{out['note']} The paper fills could not be read: {got}".strip()
    return out


def _ledger_cached(state: DashboardState, name: str, view: CycleView,
                   day: dt.date, compute) -> tuple[bool, Any]:
    """``compute()`` once per (published view, Eastern date), however many tabs.

    ``compute`` returns the ``(ok, value)`` of :func:`_ro_read`. Only a good
    answer is kept: a failed read is retried on the next request. A view the
    reader had to assemble (nothing published yet) is never cached. Values held
    here are INSTANTS and counts; an age is always computed per request from
    them, so a stalled loop cannot freeze one.
    """
    hit = state._ledger_cache.get(name)
    if view.published and hit is not None and hit[0] is view and hit[1] == day:
        return True, hit[2]
    ok, value = compute()
    if ok and view.published:
        state._ledger_cache[name] = (view, day, value)
    return ok, value


# ---- the trade post-mortem: what the stored rows say, as the page draws them ----
#
# PM-2. The writer is `Application._settle_postmortems` (every cycle, behind a
# gate); this is the reader. It only reads: one SELECT on the private read-only
# connection, once per published view. Every word and every dollar on the
# page is authored here, so the page decides nothing.

POSTMORTEM_LATE_S = 15 * 60.0
"""A closed trip with no row after this long is OVERDUE. Overdue is not dead: see
:func:`_postmortem_stage`."""

POSTMORTEM_ALIVE_S = 5 * 60.0
"""The stage wrote at least one row this recently: it is alive, whatever the
backlog. The stage settles two trips a cycle, so after a restart a backlog of 39
takes twenty cycles to clear, and every cycle of that is a write."""

_LEG_SHORT = {"move": "move", "volatility": "vol", "decay": "decay"}


def _dollars(x: float) -> str:
    return f"${abs(x):,.2f}"


def _signed_dollars(x: float) -> str:
    return ("-" if x < 0 and round(abs(x), 2) > 0 else "+") + _dollars(x)


def _round2(x: object) -> float | None:
    """A stored dollar figure to cents, or None. Unknown is never zero."""
    if x is None or isinstance(x, bool):
        return None
    try:
        v = float(x)
    except (TypeError, ValueError):
        return None
    return round(v, 2) if math.isfinite(v) else None


def _unknown_or(value: object, fmt) -> str:
    """``fmt(value)``, or the word ``unknown`` -- never a zero for an absent figure."""
    if value is None or isinstance(value, bool):
        return "unknown"
    try:
        v = float(value)
    except (TypeError, ValueError):
        return "unknown"
    return fmt(v) if math.isfinite(v) else "unknown"


def _read_postmortems_or_fail(ro: sqlite3.Connection) -> dict[str, dict]:
    """``read_postmortems``, with a failed read raised so `_ro_read` reports it.

    The reader answers ``None`` for an unreadable table, which is different from
    ``{}`` (read, nothing computed yet). Returned as a value, ``None`` would be
    cached as a good answer and drawn as "none computed".
    """
    rows = read_postmortems(ro)
    if rows is None:
        raise sqlite3.OperationalError("the trade_postmortem table could not be read")
    return rows


def _manual_close_pending_requests(state: DashboardState) -> dict[str, str] | None:
    """``{occ_symbol: requested_at}`` for every ``pending`` ``manual_close_request`` row, for the
    read-only badge and the Sell state ``/api/positions`` serves (OPERATOR-MANUAL-CLOSE, N16).
    Read on the dashboard's own private read-only connection (:func:`_ro_read`), never the shared
    one, and without ``write_lock``: one SELECT of a few rows.

    ``None`` when the table could not be read (row 30a, 20 Nov 2026): it was ``{}``, which the page
    drew as "no Sell is pending" on no evidence. With no ledger attached at all the answer is ``{}``:
    the request table lives in the ledger, so nothing can be pending without one.
    """
    def read(ro: sqlite3.Connection) -> dict[str, str]:
        rows = ro.execute("SELECT occ_symbol, requested_at FROM manual_close_request "
                          "WHERE status = 'pending'").fetchall()
        return {str(r[0]): str(r[1]) for r in rows}

    if state.conn is None:
        return {}
    ok, result = _ro_read(state, read)
    return result if ok else None


_MANUAL_CLOSE_DETAIL_MAX = 200
"""The most characters of an attempt's words the page is sent (the engine bounds them the same)."""

_MANUAL_CLOSE_PHASES = ("sent", "failed")
"""The two phases an attempt can be in. Anything else is not a Sell state."""

_MANUAL_CLOSE_RECENT_MAX = 5
_MANUAL_CLOSE_RECENT_WINDOW = dt.timedelta(hours=24)
_MANUAL_CLOSE_STATE_NAMES = {"pending": "requested", "applied": "filled", "expired": "expired",
                             "cancelled": "cancelled"}


def _aware_iso(value: Any) -> dt.datetime | None:
    """``value`` (ISO text or an aware datetime) as an aware instant, else ``None``. A naive
    stamp is not read as UTC by assumption (CLAUDE.md section 1)."""
    if isinstance(value, dt.datetime):
        parsed = value
    elif isinstance(value, str):
        try:
            parsed = dt.datetime.fromisoformat(value)
        except ValueError:
            return None
    else:
        return None
    return parsed if parsed.tzinfo is not None else None


def _manual_close_requested_detail(state: DashboardState, now: dt.datetime) -> str:
    """Why a request that no attempt has answered yet is still waiting, in plain words."""
    session = session_for(market_date(now))
    if session is None or not session.open <= now < session.close:
        return "the market is closed; the sale is sent at the next open"
    flag = state.manual_close_fast_lane
    if flag is True:
        return "recorded; the fast lane sends it within seconds, or the next cycle does"
    if flag is False:
        return "recorded; the fast lane is off, so the next cycle sends it"
    return "recorded; the bot sends it when it next looks for requests"   # unknown: no claim


def _manual_close_attempt_at(state: DashboardState, occ_symbol: str, sell_state: str | None) -> str | None:
    """The time of the engine's last attempt for a lot whose Sell state is ``sent`` or ``failed``, as an
    Eastern ISO stamp, else ``None`` (F-S8, 20 Nov 2026). The chip drew the REQUEST's time, so a Sell that
    had been failing for ten minutes read like a fresh one. Only the attempt that decided the state."""
    if sell_state not in _MANUAL_CLOSE_PHASES:
        return None
    attempt = (state.manual_close_attempts or {}).get(occ_symbol)
    at = _aware_iso(attempt.get("at")) if isinstance(attempt, dict) else None
    return at.astimezone(ET).isoformat() if at is not None else None


def _manual_close_sell_state(state: DashboardState, occ_symbol: str,
                             pending: dict[str, str] | None, now: dt.datetime
                             ) -> tuple[str | None, str | None, str | None]:
    """``(state, requested_at, detail)`` of one open lot's Sell, or all ``None`` (N16, slice 1).

    A lot with no pending request has no Sell state: an attempt left in memory for it belongs to a
    request that is gone. With a pending request the state is ``sent`` or ``failed`` when the
    engine's last attempt for the lot is at or after the request (an older one belongs to an
    earlier request for the same contract) and ``requested`` otherwise. An attempt that cannot be
    read (no known phase, no aware time, not a dict) says nothing about the sale: the state stays
    ``requested``. Unknown is not "sent".
    """
    if pending is None:
        return "unknown", None, ("the Sell request table could not be read, so this page cannot say "
                                 "whether a Sell is pending")
    requested_text = pending.get(occ_symbol)
    if requested_text is None:
        return None, None, None
    requested = _aware_iso(requested_text)
    attempt = (state.manual_close_attempts or {}).get(occ_symbol)
    if requested is not None and isinstance(attempt, dict):
        at = _aware_iso(attempt.get("at"))
        phase = attempt.get("phase")
        if phase in _MANUAL_CLOSE_PHASES and at is not None and at >= requested:
            words = attempt.get("words")
            detail = (words.strip()[:_MANUAL_CLOSE_DETAIL_MAX] or None
                      if isinstance(words, str) else None)
            return phase, requested_text, detail
    return "requested", requested_text, _manual_close_requested_detail(state, now)


def _manual_close_recent(state: DashboardState, now: dt.datetime) -> list[dict[str, Any]] | None:
    """The last :data:`_MANUAL_CLOSE_RECENT_MAX` Sell requests of the last 24 hours, newest first
    (N16 slice 1), so "filled" stays on the page after the lot has left ``/api/positions``.

    Each is ``{symbol, state, requested_at, applied_at, applied_price, filled_at,
    seconds_to_fill}``; ``state`` is ``requested`` (pending), ``filled`` (applied), ``expired`` or
    ``cancelled``.

    **``applied_at`` is the instant the resolution RAN** (the wall clock when the loop resolved the
    request, never earlier than the cycle's start or the request itself; it was the cycle's start
    until 21 Nov 2026 and could then read before the click), not the time of the sale: it can be
    later than the fill. The sale's own time is ``filled_at``, read from the ``fill`` row the
    request is linked to (``fill_id``), and ``seconds_to_fill`` is ``filled_at`` less
    ``requested_at``. With no fill linked, a link to no fill, an unreadable time or a fill that is
    OLDER than the request, both are ``None``: an unknown figure is null, never clamped to zero
    (CLAUDE.md section 2). A price the ledger never found is ``None``, never a guess. The whole
    value is ``None`` when the table could not be read (no ledger, no table, a failed read) and
    ``[]`` when it was read and holds nothing in the window. Private read-only connection, no
    ``write_lock``.
    """
    def read(ro: sqlite3.Connection) -> list[tuple]:
        return [tuple(r) for r in ro.execute(
            "SELECT m.occ_symbol, m.requested_at, m.status, m.applied_at, m.applied_price, "
            "f.filled_at FROM manual_close_request m "
            "LEFT JOIN fill f ON f.fill_id = CAST(m.fill_id AS INTEGER) "
            "ORDER BY m.id DESC LIMIT 20").fetchall()]

    ok, rows = _ro_read(state, read)
    if not ok:
        return None
    out: list[dict[str, Any]] = []
    for occ, requested_text, status, applied_text, price, filled_text in rows:
        requested = _aware_iso(requested_text)
        if requested is None or requested < now - _MANUAL_CLOSE_RECENT_WINDOW:
            continue
        filled = _aware_iso(filled_text) if status == "applied" else None
        seconds = None
        if filled is not None and filled >= requested:
            seconds = round((filled - requested).total_seconds(), 1)
        else:
            filled = None                    # a fill older than its request is not its sale
        usable = (isinstance(price, (int, float)) and not isinstance(price, bool)
                  and math.isfinite(price))
        out.append({
            "symbol": str(occ), "state": _MANUAL_CLOSE_STATE_NAMES.get(str(status), str(status)),
            "requested_at": str(requested_text),
            "applied_at": str(applied_text) if applied_text is not None else None,
            "applied_price": float(price) if usable else None,
            "filled_at": filled.isoformat() if filled is not None else None,
            "seconds_to_fill": seconds})
        if len(out) == _MANUAL_CLOSE_RECENT_MAX:
            break
    return out


def _post_exit_traces_for(state: DashboardState, trips: Sequence) -> dict:
    """``{(occ_symbol, closed_at ISO): [sample, ...]}`` for every trip in ``trips``
    (OPERATOR-MANUAL-CLOSE part B): did the price keep going the way the sale bet it would, or
    against it, in the bounded window after. Read-only, display-only -- nothing that trades
    reads this -- on the dashboard's own private read-only ledger connection
    (:func:`_ro_read`), never the shared one the trading loop writes through, and never a
    control: there is no write path from this page anywhere in this module.

    One pass over ``trips`` per request, not one lock acquisition per trade. ``{}`` on a read
    that fails (an unreadable table, a missing file): absence of data must read as "nothing
    recorded yet" on the page, never crash the whole ``/api/trades`` response a dozen other
    fields still answer.
    """
    def read(ro: sqlite3.Connection) -> dict:
        out: dict = {}
        for t in trips:
            try:
                samples = post_exit_trace_for(ro, occ_symbol=t.occ_symbol,
                                              closed_at=t.closed_at, strict=True)
            except Exception:
                continue
            if samples:
                out[(t.occ_symbol, t.closed_at.isoformat())] = [
                    {"sampled_at": s.sampled_at, "minutes_since_exit": s.minutes_since_exit,
                     "bid": s.bid, "ask": s.ask, "mark": s.mark}
                    for s in samples]
        return out

    ok, result = _ro_read(state, read)
    return result if ok else {}


def _et_text(raw: object) -> str | None:
    when = _parse_instant(raw)
    return when.astimezone(ET).isoformat() if when is not None else None


def _stored_postmortem(stored: dict) -> PostMortem:
    """The stored columns as the pure module's dataclass, so ``reading`` and
    ``bundles`` are the ones the tests pin and not a second copy."""
    def f(key: str) -> float | None:
        v = stored.get(key)
        return None if v is None else float(v)
    return PostMortem(
        status=str(stored.get("status")), why=tuple(stored.get("why") or ()),
        quantity=int(stored.get("quantity") or 1), gross=float(stored.get("gross") or 0.0),
        fees=float(stored.get("fees") or 0.0), net=float(stored.get("net") or 0.0),
        move_usd=f("move_usd"), volatility_usd=f("volatility_usd"), decay_usd=f("decay_usd"),
        spread_usd=f("spread_usd"), venue_fill_usd=f("venue_fill_usd"),
        unexplained_usd=f("unexplained_usd"), iv_in=f("iv_in"), iv_out=f("iv_out"))


def _entry_lines(cond: dict | None) -> list[dict[str, str]]:
    """What was knowable at the entry, as labelled sentences. ``unknown`` where it is."""
    c = cond or {}
    seen = _unknown_or(c.get("move_seen"), lambda v: f"{v * 100:+.2f}%")
    age = c.get("bar_age_s")
    on_bar = f" on a {age / 60:.1f}-minute-old bar" if age is not None else ""
    at_fill = _unknown_or(c.get("move_at_fill"), lambda v: f"{v * 100:+.2f}%")
    lag = _unknown_or(c.get("move_lag_pp"), lambda v: f"a difference of {abs(v):.2f} points")
    if c.get("move_seen") is None and c.get("move_at_fill") is None:
        move = "unknown (this strategy records no move from the open)"
    else:
        move = f"seen {seen}{on_bar}; at the fill {at_fill} ({lag})"
    n = c.get("realised_n")
    enough = bool(c.get("realised_sufficient"))
    if c.get("realised_1h") is None:
        realised = f"1h realised unknown ({n if n is not None else 'unknown'} returns)"
    else:
        real = _unknown_or(c.get("realised_1h"), lambda v: f"{v * 100:.1f}%")
        realised = (f"1h realised {real}{'' if enough else '*'}, {n} returns"
                    + ("" if enough else " (*under 30: description only)"))
    vol = f"{_unknown_or(c.get('iv'), lambda v: f'{v * 100:.2f}%')} ({realised})"
    own_n = c.get("own_last_hour_n")
    own = (_unknown_or(c.get("iv_minus_own_last_hour_pts"), lambda v: f"{v:+.2f} points")
           + (f" over {own_n} earlier readings" if own_n else ""))
    contract = " · ".join([
        "delta " + _unknown_or(c.get("delta"), lambda v: f"{v:.3f}"),
        "days to expiry " + _unknown_or(c.get("dte_days"), lambda v: f"{v:.0f}"),
        "decay a day " + _unknown_or(c.get("theta_pct_of_mid_per_day"),
                                     lambda v: f"{v:.0f}% of the price"),
        "spread " + _unknown_or(c.get("spread_pct_of_mid"), lambda v: f"{v:.1f}% of the price"),
    ])
    held = (_unknown_or(c.get("hold_minutes"), lambda v: f"{v:.0f} minutes")
            + ", closed by " + (str(c["exit_reason"]) if c.get("exit_reason") else "unknown"))
    return [{"label": "move from the open", "text": move},
            {"label": "implied volatility", "text": vol},
            {"label": "against its own last hour", "text": own},
            {"label": "the contract", "text": contract},
            {"label": "held", "text": held}]


def _postmortem_stage(trips: list, keys: list[str], stored: dict[str, dict],
                      now: dt.datetime) -> dict[str, Any]:
    """Is the post-mortem stage working through a backlog, or not running?

    Both look the same from the trips alone: closed more than
    :data:`POSTMORTEM_LATE_S` ago and no row. The difference is the stage's own
    writes. ``catching_up``: it wrote a row within :data:`POSTMORTEM_ALIVE_S` and a
    backlog remains. ``dead``: a backlog and no recent write (or no write ever).
    ``ok``: no backlog. After a restart the stage settles two trips a cycle, and
    the page used to call 39 waiting trips "late: the stage has not run for them"
    while it was running.
    """
    settled = overdue = 0
    for trip, key in zip(trips, keys, strict=True):
        if stored.get(key) is not None:
            settled += 1
        elif (now - trip.closed_at).total_seconds() >= POSTMORTEM_LATE_S:
            overdue += 1
    last: dt.datetime | None = None
    for row in stored.values():
        when = _parse_instant(row.get("computed_at"))
        if when is not None and (last is None or when > last):
            last = when
    age = (now - last).total_seconds() if last is not None else None
    alive = age is not None and age <= POSTMORTEM_ALIVE_S
    state = "ok" if overdue == 0 else ("catching_up" if alive else "dead")
    return {"state": state, "settled": settled, "total": len(trips),
            "overdue": overdue,
            "last_write_at": last.isoformat() if last is not None else None,
            "last_write_age_s": round(max(0.0, age), 1) if age is not None else None}


def _served_postmortem(trip, stored: dict | None, now: dt.datetime,
                       stage: Mapping[str, Any] | None = None) -> dict[str, Any]:
    """One trade's post-mortem as served, or its waiting / late placeholder.

    A closed trip with no stored row is ``waiting`` -- and ``late`` once it has
    been closed for :data:`POSTMORTEM_LATE_S` AND the stage has not written
    recently, so a stage that is not running looks like one that is not running
    and not like a trade with nothing to say. While the stage is writing
    (``stage['state'] == 'catching_up'``) an overdue trade is ``catching up``,
    which is not an alarm.
    """
    if stored is None:
        overdue = (now - trip.closed_at).total_seconds() >= POSTMORTEM_LATE_S
        catching = overdue and stage is not None and stage.get("state") == "catching_up"
        late = overdue and not catching
        if catching:
            state = ("catching up: the post-mortem stage is working through "
                     "a backlog and has not reached this trade yet")
        elif late:
            state = "late: the post-mortem stage has not run for this trade"
        else:
            state = "waiting for the book"
        return {"status": "waiting", "late": late, "catching_up": bool(catching),
                "state": state,
                "chip": "catching up" if catching else "late" if late else "waiting",
                "chip_title": state, "method": PM_METHOD, "why": []}
    status = str(stored.get("status"))
    pm = _stored_postmortem(stored)
    why = [str(w) for w in (stored.get("why") or [])]
    out: dict[str, Any] = {"status": status, "late": False, "method": PM_METHOD, "why": why}
    if status == PM_UNAVAILABLE:
        reason = why[0] if why else "no reason was recorded"
        out.update(state="could not be explained", chip="no breakdown",
                   chip_title="; ".join(why) or reason)
        return out
    root = str(stored.get("occ_symbol") or "")[:-15].strip() or "the stock"
    qty = max(int(stored.get("quantity") or 1), 1)
    noise = UNEXPLAINED_P90_USD * qty
    iv_in, iv_out = stored.get("iv_in"), stored.get("iv_out")
    vol_detail = (f"{iv_in * 100:.2f}% -> {iv_out * 100:.2f}%, {(iv_out - iv_in) * 100:+.2f} points"
                  if iv_in is not None and iv_out is not None else None)
    unexplained = _round2(stored.get("unexplained_usd"))
    legs: list[dict[str, Any]] = [
        {"key": "move", "label": f"{root}'s move", "usd": _round2(stored.get("move_usd"))},
        {"key": "volatility", "label": "implied-volatility change",
         "usd": _round2(stored.get("volatility_usd")), "detail": vol_detail},
        {"key": "decay", "label": "time decay", "usd": _round2(stored.get("decay_usd")),
         "detail": "calendar-day clock"},
        {"key": "spread", "label": "spread crossed", "usd": _round2(stored.get("spread_usd"))},
        {"key": "venue_fill", "label": "paper venue filled inside the quote",
         "usd": _round2(stored.get("venue_fill_usd"))},
        {"key": "unexplained", "label": "unexplained", "usd": unexplained,
         "detail": (f"above the usual noise of {_dollars(noise)}"
                    if unexplained is not None and abs(unexplained) > noise
                    else f"usual noise up to {_dollars(noise)}"),
         "large": (abs(unexplained) > noise) if unexplained is not None else None},
        {"key": "fees", "label": "fees", "usd": _round2(-float(stored.get("fees") or 0.0))},
    ]
    net = _round2(stored.get("net"))
    fill = _round2(stored.get("venue_fill_usd"))
    out.update(legs=legs, net=net,
               net_at_the_quote=(round(net - fill, 2) if net is not None and fill is not None
                                 else None),
               reading=pm_reading(pm))
    grouped = bundles(pm)
    if grouped is not None:
        labels = {"move": f"{root}'s move",
                  "time_and_volatility": "time decay and volatility together",
                  "costs": "spread and fees"}
        out["bundles"] = [{"key": k, "label": labels[k], "usd": round(v, 2)}
                          for k, v in grouped.items()]
        out["driver"] = max(grouped, key=lambda k: abs(grouped[k]))
    known = [leg for leg in legs if leg["key"] in _LEG_SHORT and leg["usd"] is not None]
    if status == PM_COMPLETE and known:
        top = max(known, key=lambda leg: abs(leg["usd"]))
        out["chip"] = f"{_LEG_SHORT[top['key']]} {_signed_dollars(top['usd'])}"
        out["state"] = "explained"
    else:
        out["chip"] = "partial"
        out["state"] = "partly explained"
    out["chip_title"] = out["reading"]
    out["entry"] = _entry_lines(stored.get("conditions"))
    out["proof"] = {
        "source": stored.get("book_source"),
        "entry_snapshot_at": _et_text(stored.get("entry_snapshot_ts")),
        "entry_gap_s": _round2(stored.get("entry_gap_s")),
        "exit_snapshot_at": _et_text(stored.get("exit_snapshot_ts")),
        "exit_gap_s": _round2(stored.get("exit_gap_s"))}
    return out


def _postmortem_summary(trips: list, keys: list[str], stored: dict[str, dict],
                        now: dt.datetime) -> dict[str, Any]:
    """The counts, and the 30-trial floor applied once, in code (`aggregate`).

    One observation is one Eastern market date per strategy; the floor is the
    one money confidence imports, not a number retyped here.
    """
    counts = {PM_COMPLETE: 0, PM_PARTIAL: 0, PM_UNAVAILABLE: 0}
    waiting = overdue = 0
    rows = []
    stage = _postmortem_stage(trips, keys, stored, now)
    for trip, key in zip(trips, keys, strict=True):
        row = stored.get(key)
        if row is None:
            waiting += 1
            if (now - trip.closed_at).total_seconds() >= POSTMORTEM_LATE_S:
                overdue += 1
            continue
        status = str(row.get("status"))
        counts[status] = counts.get(status, 0) + 1
        rows.append(row)
    strategies = aggregate(rows)
    parts = [f"{counts[PM_COMPLETE]} explained", f"{counts[PM_PARTIAL]} partly explained",
             f"{counts[PM_UNAVAILABLE]} could not be explained", f"{waiting} waiting for the book"]
    sentences = ["Why trades won or lost: " + ", ".join(parts) + "."]
    for name, e in strategies.items():
        sentences.append(
            f"{name}: {e['n_days']} of {e['floor_days']} {e['unit']}"
            + (f" ({e['needed']} more needed)" if e["needed"] else "") + ".")
        if e.get("lesson"):
            sentences.append(e["lesson"])
    sentences.append("Description only, not a finding.")
    # Overdue is not dead. A stage that wrote a row a moment ago is catching up on
    # a backlog (two trips a cycle after a restart) and says how far along it is;
    # only a stage that has written nothing recently is "late".
    catching_up = overdue if stage["state"] == "catching_up" else 0
    late = overdue if stage["state"] == "dead" else 0
    if catching_up:
        sentences.append(f"Post-mortem catching up: {stage['settled']} of "
                         f"{stage['total']} settled.")
    if late:
        sentences.append(f"{late} closed trade{'s' if late != 1 else ''} late: the "
                         f"post-mortem stage has not run for {'them' if late != 1 else 'it'}.")
    return {"complete": counts[PM_COMPLETE], "partial": counts[PM_PARTIAL],
            "unavailable": counts[PM_UNAVAILABLE], "waiting": waiting, "late": late,
            "catching_up": catching_up, "stage": stage,
            "strategies": strategies, "line": " ".join(sentences)}


def _parse_instant(raw: object) -> dt.datetime | None:
    """A timezone-aware instant from a stored ISO string, or ``None``.

    ``None`` for anything that does not parse AND for a naive stamp: a naive
    datetime is an error, not a default-to-UTC, so it is counted as undatable
    by the caller and never placed in a zone by guesswork.
    """
    if not isinstance(raw, str) or not raw:
        return None
    try:
        when = dt.datetime.fromisoformat(raw)
    except ValueError:
        return None
    return when if when.tzinfo is not None else None


# ---- refusals: the plain reason for every code the bot writes ----

_SYNTHETIC_REFUSALS: dict[str, str] = {
    "NO_CANDIDATE": "nothing worth buying was found",
    "LEVEL_SHUT": "the safety level did not allow buying",
    "INGEST_SLOW": "data arrived too slowly to act on",
    "DISCOVERY_SKIPPED": "the contract search was skipped this check",
    "STAGE_ERROR": "a step failed",
    "VENUE_HALT": "the venue could not be reached, so nothing was sent",
    "DRAWDOWN_HALT": "the drawdown halt is standing, so nothing new is opened",
    "LOSING_STREAK_HALT": "the losing-streak halt is standing, so nothing new is opened",
    "VENUE_FILL": "the venue reported a fill this process did not place",
    "VENUE_MISMATCH": "the book and the venue disagree about a position",
    "EXIT_BLOCKED": ("an exit or a standing sell could not be sent, or a held lot had no fresh "
                     "quote to sell on"),
    # UIS-6 (20 Nov 2026): an entry order the venue finished with no fill. Written by
    # `app._refusal_code` (hunk H1); the line sat under NO_CANDIDATE, "nothing worth buying".
    "ENTRY_NOT_FILLED": "an entry order was sent and the venue filled nothing, so nothing was bought",
    # LONG-TERM-STOP-COUNT (24 Nov 2026): written by `app._refusal_code` for the two notes of the stop gate.
    "LONG_TERM_STOP_HOLD": ("a long_term entry was held back on purpose: the day's stop limit was reached, or a lot was "
                            "stopped out a short while ago"),
    "STALE_BOOK": "a position was held on an old option chain",
    "CALENDAR_STALE": ("the event calendar ran out of dates; it refused nothing, "
                       "but the list needs refreshing"),
    "TRUNCATED": "the candidate list was cut short",
}
"""A plain reason for each synthetic code ``app._refusal_code`` (and the engine's
own ``TRUNCATED``) can write. Guarded by
``test_every_refusal_code_has_a_plain_name``, which reads the codes off the
producer's source rather than from a copy of them."""


def _rule_plain_names() -> dict[str, str]:
    """``{"R17": "no premium across earnings", ...}`` from ``risk.rules.RULES``.

    Taken from the rule functions' own names, so a rule added to the engine has
    a plain name here without anyone remembering to write one.
    """
    import re

    from tbot.risk.rules import RULES

    out: dict[str, str] = {}
    for fn in RULES:
        m = re.match(r"r(\d+)_(.+)$", fn.__name__)
        if m:
            out[f"R{int(m.group(1))}"] = m.group(2).replace("_", " ")
    return out


def _refusal_plain(code: str) -> str | None:
    """The plain reason for a refusal code, or ``None`` when it has no name yet."""
    plain = _SYNTHETIC_REFUSALS.get(code)
    if plain is not None:
        return plain
    try:
        return _rule_plain_names().get(code)
    except Exception:                               # a panel never raises
        log.debug("rule names not readable", exc_info=True)
        return None


def _read_refusal_facts(ro: sqlite3.Connection, today: dt.date) -> dict[str, Any]:
    """Today's refusals by rule, and the newest row, from the private connection.

    **`as_of` is never compared as text alone.** The SQL keeps rows on or after
    the date one day before the start of the Eastern market date (in UTC), which
    is safe against any stored offset because an ISO string's date part is
    within a day of its instant; each selected row is then PARSED and kept only
    if its instant's Eastern date is ``today``. A row that does not parse, or
    parses naive, is counted in ``undated`` and never guessed into a day.
    """
    start_utc = dt.datetime.combine(today, dt.time(0), tzinfo=ET).astimezone(dt.UTC)
    margin = (start_utc.date() - dt.timedelta(days=1)).isoformat()
    by_rule: dict[str, int] = {}
    undated = 0
    for row in ro.execute("SELECT as_of, rule_code FROM rejection WHERE as_of >= ?",
                          (margin,)).fetchall():
        when = _parse_instant(row["as_of"])
        if when is None:
            undated += 1
        elif market_date(when) == today:
            code = str(row["rule_code"])
            by_rule[code] = by_rule.get(code, 0) + 1
    newest = ro.execute("SELECT as_of FROM rejection "
                        "ORDER BY rejection_id DESC LIMIT 1").fetchone()
    return {"by_rule": by_rule, "undated": undated,
            "last_at": newest["as_of"] if newest is not None else None}


def _refusal_ledger_extras(state: DashboardState, view: CycleView,
                           now: dt.datetime) -> dict[str, Any]:
    """`today` and `writer` for `/api/refusals`.

    ``writer`` answers "has the refusal recorder gone quiet?". The recorder
    swallows every failure at DEBUG, so a dead one would read as *nothing
    refused today* and nothing would contradict it. Every entry on a check's
    ``errors`` and every code on its ``rejections`` becomes a row stamped with
    the check's own instant, and the view is published AFTER the rows are
    written, so a published check newer than the newest row whose ``errors`` or
    ``rejections`` are non-empty is a check whose refusals were lost.
    """
    today = market_date(now)
    ok, facts = _ledger_cached(
        state, "refusals", view, today,
        lambda: _ro_read(state, lambda ro: _read_refusal_facts(ro, today)))
    if not ok:
        return {"today": None, "writer": None, "today_note": facts}
    last_at = _parse_instant(facts["last_at"])
    unrecorded = 0
    for c in view.cycles:
        if not (getattr(c, "errors", None) or getattr(c, "rejections", None)):
            continue
        if last_at is None or c.at > last_at:
            unrecorded += 1
    return {
        "today": {"market_date": today.isoformat(),
                  "total": sum(facts["by_rule"].values()),
                  "by_rule": dict(facts["by_rule"]),
                  "undated": facts["undated"]},
        "writer": {"last_at": facts["last_at"],
                   "last_age_s": (round(max(0.0, (now - last_at).total_seconds()), 1)
                                  if last_at is not None else None),
                   "unrecorded_checks": unrecorded,
                   "silent": unrecorded >= 1},
        "today_note": None,
    }


# ---- the Data tab's option flow: why a value is missing (P-6, UI-N6, 21 Nov 2026) ----

def _flow_missing_reasons(f) -> tuple[str | None, str | None]:
    """``(put_call_ratio_why, call_premium_share_why)``: the reason each is ``None``, or ``None`` when it is not.

    The same conditions as ``FlowTable.put_call_volume_ratio`` and ``call_premium_share`` (``compute/flow.py``): a
    side whose volume the source did not publish (unknown is not zero), no call volume to divide by, or no premium
    at all. The page drew a bare dash for all three."""
    unknown = ""
    cu, pu = getattr(f, "call_volume_unknown", 0), getattr(f, "put_volume_unknown", 0)
    if cu or pu:
        unknown = (f"the source did not publish a volume for {cu} call and {pu} put contract(s), so none is "
                   f"formed: an unknown volume is not a zero")
    ratio = share = None
    if f.put_call_volume_ratio is None:
        ratio = unknown or "no call contract traded in this book, so there is no call volume to divide the puts by"
    if f.call_premium_share is None:
        share = unknown or "no contract in this book has traded, so total premium is 0 and there is no share"
    return ratio, share


# ---- blockers: the gate the only strategy that trades faces (P-3, UIS-8, 21 Nov 2026) ----

LONG_TERM_GATE_RULES = ("R6", "R14", "R15", "R20", "R21", "R22")
"""The risk rules that refuse a ``long_term`` buy. ``/api/blockers`` multiplies news x flow x chart x data, which
is the path of an untagged news candidate; ``long_term`` takes its direction from the opening-drive move rule and
meets these. R6 (the cost gate), R20 (its own daily cap), R21 (its $2,000 capital envelope) and R22 (no opposite-side
lot while one is held) name long-term in their refusal text; R14 (buying power) and R15 (open positions) refuse every proposer and name none. The reason
is read from the ledger's refusal table, which is where the engine records it. **Not every rule that can refuse a
long_term buy**: the live ledger also holds R2, R9, R17 and NO_CANDIDATE refusals of it, which this panel does not
read; the page's heading says so (W6)."""


def _refusal_names_long_term(detail: object) -> bool:
    """Whether a recorded refusal says, in its own words, that it was about the long-term strategy.

    Matched on the rule functions' own wording (``tbot.risk.rules``, ``tbot.risk.cost_gate``): a rule that does not
    name a strategy (R14, R15) is NOT called a long_term refusal, because the record does not say whose it was.
    If a wording changes this stops matching, which draws a refusal as "does not say which strategy": the safe
    direction."""
    text = str(detail or "").lower()
    return "long-term" in text or "long_term" in text


def _read_long_term_gate(ro: sqlite3.Connection, today: dt.date) -> list[dict[str, Any]]:
    """The newest refusal of each rule in :data:`LONG_TERM_GATE_RULES`, and today's count, from the private
    read-only connection. ``as_of`` is parsed and compared by Eastern date, never as text alone (the rule of
    :func:`_read_refusal_facts`)."""
    start_utc = dt.datetime.combine(today, dt.time(0), tzinfo=ET).astimezone(dt.UTC)
    margin = (start_utc.date() - dt.timedelta(days=1)).isoformat()
    out: list[dict[str, Any]] = []
    for code in LONG_TERM_GATE_RULES:
        newest = ro.execute("SELECT as_of, detail FROM rejection WHERE rule_code = ? "
                            "ORDER BY rejection_id DESC LIMIT 1", (code,)).fetchone()
        n_today = n_named = 0
        for row in ro.execute("SELECT as_of, detail FROM rejection WHERE rule_code = ? AND as_of >= ?",
                              (code, margin)).fetchall():
            when = _parse_instant(row["as_of"])
            if when is not None and market_date(when) == today:
                n_today += 1
                n_named += 1 if _refusal_names_long_term(row["detail"]) else 0
        out.append({"rule_code": code, "today": n_today, "today_naming_long_term": n_named,
                    "newest": (None if newest is None else {"as_of": newest["as_of"],
                                                            "detail": newest["detail"]})})
    return out


def _long_term_gate_payload(state: DashboardState, view: CycleView, now: dt.datetime) -> dict[str, Any]:
    """``/api/blockers``' `long_term_gate`: why ``long_term`` was not bought, from the refusal ledger.

    One read per (published view, Eastern date); the age of each refusal is computed per request. An unreadable
    ledger says so and carries no rules: it is not "no refusals"."""
    today = market_date(now)
    ok, rules = _ledger_cached(state, "long_term_gate", view, today,
                               lambda: _ro_read(state, lambda ro: _read_long_term_gate(ro, today)))
    if not ok:
        return {"available": False, "market_date": today.isoformat(), "rules": [],
                "note": f"the refusal log could not be read ({rules}); the rules that refuse a long_term buy "
                        f"are unknown, not clear"}
    account = getattr(state.venue_status, "account", None)
    shown = []
    for r in rules:
        newest = r["newest"]
        row = None
        if newest is not None:
            when = _parse_instant(newest["as_of"])
            row = {"as_of": newest["as_of"],
                   "age_s": (None if when is None else round(max(0.0, (now - when).total_seconds()), 1)),
                   "detail": _without_account_id(newest["detail"], account),
                   "names_long_term": _refusal_names_long_term(newest["detail"])}
        shown.append({"rule_code": r["rule_code"], "plain": _refusal_plain(r["rule_code"]),
                      "today": r["today"], "today_naming_long_term": r["today_naming_long_term"],
                      "newest": row})
    return {"available": True, "market_date": today.isoformat(), "rules": shown, "note": None}


# ---- pnl: which unmatched sells are explained ----

def _orphan_orders(orphans: list[dict], today: dt.date) -> list[dict[str, Any]]:
    """The unmatched sells, grouped by order and classified.

    ``class`` is "explained" only for the one reason the ledger pairing itself
    gives (``cross_venue``: the replayed book refuses that fill too), "undatable"
    for a fill the record could not date, and **"unexplained" for everything
    else -- a missing ``reason`` key, and any reason added later.** That is the
    safe direction: loud. ``today`` is whether ``closed_at`` falls on the
    market's Eastern date, decided here from a parsed instant.

    Grouped by ``(order_id, occ_symbol, reason)``: the ledger emits one entry
    per CONTRACT sold, so three entries of one order are one order of three
    contracts. Null-safe on all three shapes the ledger produces.
    """
    groups: dict[tuple, dict[str, Any]] = {}
    for o in orphans or []:
        if not isinstance(o, dict):
            continue
        reason = o.get("reason")
        key = (o.get("order_id"), o.get("occ_symbol"), reason)
        g = groups.get(key)
        if g is None:
            closed_at = o.get("closed_at")
            when = _parse_instant(closed_at)
            if reason == "unusable filled_at":
                klass = "undatable"
            elif reason == "cross_venue":
                klass = "explained"
            else:
                klass = "unexplained"
            g = groups[key] = {
                "order_id": o.get("order_id"), "occ_symbol": o.get("occ_symbol"),
                "contracts": 0, "price": o.get("price"), "venue": o.get("venue"),
                "closed_at": closed_at if when is not None else None,
                "class": klass,
                "today": bool(when is not None and market_date(when) == today),
                "reason": reason, "held_at": o.get("held_at"),
                "note": o.get("note"),
            }
        if o.get("reason") == "unusable filled_at":
            g["contracts"] += max(1, abs(int(o.get("quantity") or 1)))
        else:
            g["contracts"] += 1
    return list(groups.values())

# ---- signals: what each signal read, and when ----

# Signals whose strategy no longer exists, with the words the page draws beside them (UI-N12, 20 Nov
# 2026). "Top picks, graded" lists every signal ever graded, and `strategy_space` (removed on 12 Nov
# 2026) was drawn like a live pick. Its rows are history and stay in the ledger.
_REMOVED_SIGNALS: dict[str, str] = {"strategy_space": "removed 12 Nov 2026"}

_SIGNAL_LABELS: dict[str, str] = {
    "conviction": "News strength",
    "momentum": "Momentum",
    "mean_reversion": "Pull-back (RSI)",
    "macd_cross": "MACD crossover",
    "negative_gamma": "Negative gamma",
    # Not a desk signal: the opening drive's counterfactual with its rich-expiry skip lifted
    # (LEARN-RICH-SHADOW). Never proposed, so named as what it is.
    "opening_drive_rich_lifted": "Rich expiries the opening drive skipped (what-if)",
    # The arms (LEARN-RICH-SHADOW 2): never proposed, so named as what they are.
    "opening_drive_arm_N0": "Arm N0: nearest expiry, cost gate and spread rule lifted (what-if)",
    "opening_drive_arm_L1": "Arm L1: 5-9 DTE, cost gate and spread rule lifted (what-if)",
    "opening_drive_arm_L2": "Arm L2: 10+ DTE, cost gate and spread rule lifted (what-if)",
}
"""A plain name for each of ``signal_desk.LIVE_SIGNALS``. Guarded by
``test_every_signal_the_desk_reads_has_a_plain_name``, which iterates the live
tuple and its ``_inverted`` twins."""


def _signal_label(tag: str) -> str:
    """A plain name for a desk tag; ``_inverted`` reads as ", reversed".

    An unknown tag is shown as itself: a new signal must appear on the page the
    moment the desk reports it, not vanish until somebody writes it a label.
    """
    base, inverted = (tag[:-len("_inverted")], True) if tag.endswith("_inverted") \
        else (tag, False)
    name = _SIGNAL_LABELS.get(base)
    if name is None:
        return tag
    return name + (", reversed" if inverted else "")


_DESK_DIRECTION = re.compile(
    r"^(?P<dir>up|down) (?P<score>\d+(?:\.\d+)?)"
    r"(?: \(<(?P<bar>\d+(?:\.\d+)?)\))?(?: \(held: (?P<held>.*)\))?$")


def _desk_entry(text: str) -> dict[str, Any]:
    """One ``tag: ...`` report of the signal desk, parsed on the server.

    Read off the producer's own formats (``signal_desk.propose_signal_desk``):
    ``up 0.31 (<0.40)`` (below the bar), ``up 0.44`` (cleared), a trailing
    `` (held: ...)``, and the state words ``off``, ``no view``, ``error (X)``
    and ``pricing error (X)``. An entry that does not parse keeps its raw text
    in ``state`` and is never dropped.
    """
    tag, sep, rest = text.partition(": ")
    tag, rest = (tag.strip(), rest.strip()) if sep else ("", text.strip())
    entry: dict[str, Any] = {
        "tag": tag, "label": _signal_label(tag) if tag else "",
        "direction": None, "score": None, "bar": None, "cleared": None,
        "state": None, "held": None}
    m = _DESK_DIRECTION.match(rest)
    if m is None:
        entry["state"] = rest
        return entry
    entry["direction"] = m.group("dir")
    entry["score"] = float(m.group("score"))
    if m.group("bar") is not None:
        entry["bar"] = float(m.group("bar"))
    entry["cleared"] = m.group("bar") is None
    entry["held"] = m.group("held")
    return entry


def _desk_entries(line: str) -> list[dict[str, Any]]:
    """Split a signal-desk line into its per-signal reports and parse each."""
    from tbot.shadow_learning.compute.signal_desk import LIVE_SIGNALS

    names = "|".join(re.escape(n) for n in LIVE_SIGNALS)
    tagged = re.compile(rf"(?:{names})(?:_inverted)?: ")
    if line.startswith("signal desk: "):
        body = line[len("signal desk: "):]
    else:
        # The paper-only prefix carries the money gate's free text, which may
        # itself contain a colon: the reports begin at the first known tag.
        m = tagged.search(line, len("signal desk (paper-only"))
        body = line[m.start():] if m else ""
    if not body:
        return []
    pieces = re.split(rf"; (?=(?:{names})(?:_inverted)?: )", body)
    return [_desk_entry(p) for p in pieces if p.strip()]


def _signal_desk_block(view: CycleView, now: dt.datetime) -> dict[str, Any]:
    """The latest signal-desk line in this process's memory, and its age.

    The line arrives once per in-session check as a NOTE on the check, and it
    stops when the market closes -- so the page needs the LATEST line and its
    age, not "this check's line". Scanned newest first over the PUBLISHED
    view's checks (never ``state.cycles``, which is a second, unpaired read). A
    ``signal desk crashed`` entry is never taken for a line: it is reported as
    ``crash`` when it is newer than the line.
    """
    line = line_at = crash = None
    scanned = list(view.cycles)
    for c in reversed(scanned):
        for entry in c.errors:
            if line is None and (entry.startswith("signal desk: ")
                                 or entry.startswith("signal desk (paper-only")):
                line, line_at = entry, c.at
            elif (crash is None and line is None
                  and entry.startswith("signal desk crashed")):
                crash = {"at": c.at.isoformat(),
                         "error": entry.partition(": ")[2] or entry}
        if line is not None:
            break
    return {
        "line": line,
        "at": line_at.isoformat() if line_at is not None else None,
        "age_s": (round(max(0.0, (now - line_at).total_seconds()), 1)
                  if line_at is not None else None),
        "crash": crash,
        "cycles_scanned": len(scanned),
        "oldest_scanned_at": scanned[0].at.isoformat() if scanned else None,
        "entries": _desk_entries(line) if line is not None else [],
    }


# ---- shadow: the forward loop's predictions, graded after the hold ----

def _read_shadow_facts(ro: sqlite3.Connection) -> dict[str, Any]:
    """Everything `/api/shadow` reads from the ledger, as instants and counts.

    Four readers on the PRIVATE connection, none of which writes:
    `graded_by_signal` (which itself calls `load_shadow_predictions` and
    `degraded_windows`), `unresolved_due_times` and two counts. The result is
    cached per published view; every age and every waiting/due/overdue split
    is computed per request from it.
    """
    from tbot.storage.shadow import (
        ARM_SIGNALS,
        COUNTERFACTUAL_SIGNALS,
        RICH_LIFTED_SIGNAL,
        arm_rows_by_market_date,
        graded_by_signal,
        rows_by_market_date,
        unresolved_due_times,
    )

    record = graded_by_signal(ro)
    unresolved = unresolved_due_times(ro)
    # "Last recorded" and "refused by the risk rules" are statements about the bot's REAL
    # candidates. The rich-expiry-lifted counterfactual rows (LEARN-RICH-SHADOW) are neither:
    # they were never proposed, and the skip that kept them out is not a risk rule. Counting
    # them here would have made the page say the loop recorded a candidate a minute ago on a
    # day it recorded none, and call a skip a risk refusal. They are served beside, below.
    # The ARM rows (LEARN-RICH-SHADOW 2) are counterfactuals of the same kind and are kept out of
    # both for the same reasons, by name; each arm has its own newest instant below.
    # Every OTHER counterfactual is kept out of `newest` too (SHADOW-FRESHNESS-COUNTERFACTUAL,
    # 10 Nov 2026), named after the mistake: the opening drive's confidence-refusal rows
    # (OPENING-DRIVE-SHADOW-GAP, 9 Nov 2026) fell through to `newest`, so on a day the
    # confidence gate refused ~100 checks the page read "last recorded a minute ago" while the
    # real loop had recorded nothing (CLAUDE.md section 7: stale data is always visibly stale).
    # `COUNTERFACTUAL_SIGNALS` is the one list of such signals; a new one is excluded here the
    # day it joins it.
    newest = lifted_newest = None
    arms_newest: dict[str, dt.datetime] = {}
    for row in ro.execute("SELECT cycle_at, signal FROM shadow_prediction").fetchall():
        when = _parse_instant(row["cycle_at"])
        if when is None:
            continue
        sig = row["signal"]
        if sig == RICH_LIFTED_SIGNAL:
            if lifted_newest is None or when > lifted_newest:
                lifted_newest = when
        elif sig in ARM_SIGNALS:
            if sig not in arms_newest or when > arms_newest[sig]:
                arms_newest[sig] = when
        elif sig in COUNTERFACTUAL_SIGNALS:
            continue
        elif newest is None or when > newest:
            newest = when
    refused = ro.execute(
        "SELECT count(*) FROM shadow_prediction WHERE risk_allowed = 0 "
        "AND resolution IN ('WIN', 'LOSS') AND (signal IS NULL OR signal NOT IN ("
        + ",".join("?" for _ in COUNTERFACTUAL_SIGNALS) + "))",
        COUNTERFACTUAL_SIGNALS).fetchone()[0]
    return {"record": record, "unresolved": unresolved, "newest": newest,
            "refused": int(refused or 0), "lifted_newest": lifted_newest,
            "lifted_by_date": rows_by_market_date(ro, RICH_LIFTED_SIGNAL),
            "arms_newest": arms_newest,
            "arms_by_date": {sig: arm_rows_by_market_date(ro, sig) for sig in ARM_SIGNALS}}


def _shadow_pnl_window(conn, *, start: dt.date | None, end: dt.date) -> dict[str, Any]:
    """One window's worth of `/api/shadow_pnl`: `graded_by_signal`'s own
    statistics, verbatim, for every signal that is not a counterfactual and
    not `long_term` (SHADOW-LLM-PAPER-SPLIT, 6 Nov 2026: `long_term` is a
    promoted, paper-tier strategy -- its shadow-tracked record belongs on
    Paper Trading, never here, even though the underlying table keeps
    recording it unchanged)."""
    from tbot.storage.shadow import COUNTERFACTUAL_SIGNALS, graded_by_signal

    record = graded_by_signal(conn, start=start, end=end)
    shown = [r for r in record.by_signal
             if r.signal not in COUNTERFACTUAL_SIGNALS and r.signal != "long_term"
             and r.signal not in _REMOVED_SIGNALS]
    by_signal = [
        {"signal": r.signal, "n": r.n, "wins": r.wins, "losses": r.losses,
         "unknown": r.unknown, "net_dollars": r.net_dollars,
         "sessions": r.sessions, "effective_n": r.effective_n,
         "independent_wins": r.independent_wins, "win_rate": r.win_rate,
         "excluded_degraded": r.excluded_degraded}
        for r in shown
    ]
    # P-8 (UI-N24, 21 Nov 2026): the totals of this payload no longer count a REMOVED strategy (strategy_space,
    # 12 Nov 2026), which the strategy table never lists, and say how many rows resolved inside an outage window
    # and were removed (CLAUDE.md section 5), which the table counts. 478 against 473 was exactly 12 outage rows
    # less 7 strategy_space rows. `excluded_degraded` below is the unchanged ledger-wide total (every signal,
    # what-if and long_term rows included); `outage_rows_removed` is the part that belongs to the signals shown.
    removed = [{"signal": r.signal, "removed": _REMOVED_SIGNALS[r.signal], "n": r.n, "wins": r.wins}
               for r in record.by_signal if r.signal in _REMOVED_SIGNALS]
    return {"by_signal": by_signal, "rows_read": record.rows_read,
            "excluded_degraded": record.excluded_degraded,
            "outage_rows_removed": sum(r.excluded_degraded for r in shown),
            "removed_strategies": removed}


def _shadow_pnl_payload(state: DashboardState, now: dt.datetime) -> dict[str, Any]:
    """The body of `GET /api/shadow_pnl`. Never raises.

    SHADOW-LLM-PAPER-SPLIT, 6 Nov 2026: the operator's words, "whatever is in
    the shadow or learning, it shouldn't use any paper trade trading... it
    should be like virtual shadow only." `long_term` is promoted (paper
    tier), so it is excluded from every key this payload serves -- groups,
    tiers, open counts, no-data flags -- never just hidden in the UI. The
    underlying `shadow_prediction` rows for `long_term` are untouched and
    keep recording exactly as before; only what THIS endpoint serves changes.
    A comparison view belongs on the Paper Trading side, if ever asked for;
    not built here.
    """
    from tbot.learning.tier_promotion import STRATEGY_TAGS, promoted_strategies
    from tbot.storage.shadow import COUNTERFACTUAL_SIGNALS

    if state.conn is None:
        return {"available": False, "note": "no ledger attached"}

    shadow_tags = {k: v for k, v in STRATEGY_TAGS.items() if k != "long_term"}

    def read(ro) -> dict[str, Any]:
        today = market_date(now)
        monday = today - dt.timedelta(days=today.weekday())
        windows = {
            "today": _shadow_pnl_window(ro, start=today, end=today),
            "week": _shadow_pnl_window(ro, start=monday, end=today),
            "all_time": _shadow_pnl_window(ro, start=None, end=today),
        }
        # The counterfactual rows (the drive's confidence refusals, the rich-lifted rows, the
        # arms) are what-ifs, not shadow trades: counted here they raised the headline "Open"
        # total past the sum of the per-strategy opens (23 against 1 on 18 Nov 2026, 22 of them
        # what-if rows). `COUNTERFACTUAL_SIGNALS` is the one list of them (item 17, fix (a)).
        marks = ",".join("?" for _ in COUNTERFACTUAL_SIGNALS)
        open_rows = ro.execute(
            "SELECT signal, COUNT(*) AS n FROM shadow_prediction "
            "WHERE resolved = 0 AND signal != 'long_term' "
            f"AND (signal IS NULL OR signal NOT IN ({marks})) "
            "GROUP BY signal", COUNTERFACTUAL_SIGNALS).fetchall()
        seen = {r["signal"] for r in windows["all_time"]["by_signal"]}
        # A strategy absent here is "no row in THIS table", never "did
        # nothing" -- CLAUDE.md section 2: unknown is not zero.
        no_data = sorted(name for name, tags in shadow_tags.items()
                         if not (set(tags) & seen))
        tiers = {k: v for k, v in promoted_strategies(state.config or {}).items()
                 if k != "long_term"}
        return {
            "today": windows["today"], "week": windows["week"],
            "all_time": windows["all_time"],
            "open_by_signal": {r["signal"]: r["n"] for r in open_rows},
            "strategy_groups": {k: list(v) for k, v in shadow_tags.items()},
            "strategy_tiers": tiers,
            "no_data_strategies": no_data,
        }

    ok, result = _ro_read(state, read)
    if not ok:
        return {"available": False, "note": result}
    result["available"] = True
    result["asof"] = market_date(now).isoformat()
    return result


_RECENT_TRADES_CAP = 20
"""How many entries "closed" keeps (most recent first), inside the window below."""

_TRADE_HISTORY_WINDOW_DAYS = 30
"""How far back "closed" and "all trades" look, on every box (shadow
strategies, long_term, and every Strategy Lab book). Everything older still
lives exactly where it always has -- shadow_prediction, the real ledger, the
lab journal -- this only bounds what these two sub-sections display
(TRADE-HISTORY-WINDOW, 7 Nov 2026). The operator's own words: "only show me
for the last 30 days... everything you can store in the DB, that's a
different thing."
"""


def _split_wins_losses(entries: list[dict[str, Any]]) -> dict[str, list[dict[str, Any]]]:
    """Every entry already carries its own `won` flag; this only partitions,
    never recomputes one."""
    wins = [e for e in entries if e["won"]]
    losses = [e for e in entries if not e["won"]]
    return {"wins": wins, "losses": losses}


def _within_the_trade_history_window(
        entries: list[dict[str, Any]], now: dt.datetime, *,
        key: str, fallback_key: str | None = None) -> list[dict[str, Any]]:
    """Every entry whose own `key` timestamp (or `fallback_key` when `key`
    is empty) falls inside the last `_TRADE_HISTORY_WINDOW_DAYS` days of
    `now`. Bounds what "closed"/"all trades" display, never what is stored.
    `entries` is assumed already sorted newest-first and stays in that
    order -- this only drops entries, never reorders them."""
    cutoff = now - dt.timedelta(days=_TRADE_HISTORY_WINDOW_DAYS)
    out = []
    for e in entries:
        stamp = e.get(key) or (e.get(fallback_key) if fallback_key else None)
        if stamp is None:
            continue
        if dt.datetime.fromisoformat(stamp) >= cutoff:
            out.append(e)
    return out


def _entry_closed_on(e: dict[str, Any]) -> dt.date | None:
    """A shadow-strategy trade entry's own closing date, Eastern -- `closed_at`,
    or `opened_at` when the row has no close (the same closed-or-opened
    fallback `_within_the_trade_history_window` already uses), or `None` when
    neither parses. Feeds `strategy_window_counts`, whose `closed_on`
    accessor needs a `date`, never the raw ISO string this module's own
    entries carry."""
    stamp = e.get("closed_at") or e.get("opened_at")
    if not stamp:
        return None
    try:
        return dt.datetime.fromisoformat(stamp).astimezone(ET).date()
    except ValueError:
        return None


_TREND_WINDOWS = (("day", 1), ("week", 7), ("two_weeks", 14), ("four_weeks", 28))
"""Window label -> trailing day-count, for the per-strategy win/loss trend
summary (TRADE-TREND-SUMMARY, 7 Nov 2026). The operator's own words: "last
day... last week... last 2 weeks and last 4 weeks... how many positive or
negative trades... from last day to this day, increase... 20% increase or
decrease in positive trade." Each is a trailing rolling window ending at
`now`, not a calendar day/week -- "last 7 days", not "this Mon-Sun"."""


def _trade_count_trend(entries: list[dict[str, Any]], now: dt.datetime) -> dict[str, Any]:
    """Win/loss counts for each window in `_TREND_WINDOWS`, read from the
    FULL, unwindowed trade history (never the 30-day "closed"/"all" slice --
    a 4-week trend needs 8 weeks of history to compare against), plus the
    percentage change in each count against the immediately prior window of
    the same length (the day before that day, the week before that week).
    A count, never a statistical claim: no sample floor, because this is
    display, not a decision CLAUDE.md section 5 governs. A window whose
    PRIOR period had zero of that kind reports the change as `None` --
    never a 0% or a divide-by-zero masquerading as one (CLAUDE.md section 2,
    unknown is not zero)."""
    def count_between(lo: dt.datetime, hi: dt.datetime) -> tuple[int, int]:
        wins = losses = 0
        for e in entries:
            stamp = e.get("closed_at")
            if stamp is None:
                continue
            when = dt.datetime.fromisoformat(stamp)
            if lo <= when < hi:
                wins += 1 if e["won"] else 0
                losses += 0 if e["won"] else 1
        return wins, losses

    def pct_change(curr: int, prev: int) -> float | None:
        return None if prev == 0 else round((curr - prev) / prev * 100.0, 1)

    out: dict[str, Any] = {}
    for label, days in _TREND_WINDOWS:
        span = dt.timedelta(days=days)
        wins, losses = count_between(now - span, now)
        prev_wins, prev_losses = count_between(now - 2 * span, now - span)
        out[label] = {
            "wins": wins, "losses": losses,
            "win_change_pct": pct_change(wins, prev_wins),
            "loss_change_pct": pct_change(losses, prev_losses),
        }
    return out


_OD_FEATURE_FIELDS = ("od_move", "od_session_open", "od_last", "od_macd_hist", "od_ema",
                     "od_rsi", "od_close", "od_bars", "od_adx",
                     "od_why", "od_bar_age_s", "od_in_window",
                     "od_quote_age_s", "od_underlying_age_s")
"""`od_why`/`od_bar_age_s`/`od_in_window`/`od_quote_age_s`/`od_underlying_age_s`
(OD-MAXIMAL-CAPTURE, 13 Nov 2026) are `DriveReading`'s own reasoning sentence, the bar's
freshness, whether the drive's own time window was open, and the real order's quote/
underlying age -- added here beside the fields this tuple already carried."""
_MR_FEATURE_FIELDS = ("mr_rsi", "mr_rsi_prev", "mr_macd", "mr_signal", "mr_hist",
                     "mr_hist_prev", "mr_hist_prev2", "mr_adx", "mr_move_pct", "mr_move_mult",
                     "mr_reason", "mr_bar_ts", "mr_closes_at", "mr_age_s", "mr_holes",
                     "mr_in_window", "mr_slot_ts")
"""`mr_reason`/`mr_bar_ts`/`mr_closes_at`/`mr_age_s`/`mr_holes`/`mr_in_window`/`mr_slot_ts`
(MR-MAXIMAL-CAPTURE, 13 Nov 2026) are `macd_rsi`'s own `Decision.reason` and the bar/slot
timestamps and freshness behind it -- added here the same way as `_OD_FEATURE_FIELDS` above."""
_SHADOW_FEATURE_FIELDS = {"opening_drive": _OD_FEATURE_FIELDS, "macd_rsi": _MR_FEATURE_FIELDS}
"""Which `shadow_decision_features` columns a shadow strategy's own trade entries may show
(RAW-FEATURE-CAPTURE-DISPLAY, 8 Nov 2026, the operator's own ask: show each trade's actual
parameters, not just store them). `signal_desk` is deliberately absent from THIS dict -- it
is keyed by `(cycle_at, occ_symbol)` against `shadow_decision_features`, and most of
`signal_desk`'s own readings never reach a contract (so never have an `occ_symbol`) at all --
but `signal_desk` is no longer uncaptured: see `_SIGNAL_DESK_FEATURE_FIELDS` and
`_signal_desk_feature_readout`, which read its own `signal_desk_decision_features` table,
keyed by `(cycle_at, signal_name)` instead (SIGNAL-DESK-MAXIMAL-CAPTURE, 13 Nov 2026)."""

_STRATEGIES_WITH_FEATURE_CAPTURE = frozenset(_SHADOW_FEATURE_FIELDS) | {"signal_desk"}
"""Every strategy `_shadow_strategy_box` can show a real captured decision-time reading
for -- used only by its own `features_note`, never by the readout dispatch itself (which
checks `strategy == "signal_desk"` directly, in `feature_readout` above). `signal_desk`
reads a different table under a different join key than `_SHADOW_FEATURE_FIELDS` describes
(see that dict's own docstring), so it is listed here rather than folded into that dict."""


def _feature_readout(features: dict, strategy: str, *,
                     cycle_at_iso: str | None, occ_symbol: str) -> dict[str, Any] | None:
    """One trade's own captured decision-time reading, or `None` if nothing is captured for
    it -- either because this strategy isn't in `_SHADOW_FEATURE_FIELDS`, or because the trade
    predates `shadow_decision_features` (added 7 Nov 2026) or this specific cycle's write
    failed. Every value is passed through exactly as stored; a missing column is `None`, never
    a fabricated zero (CLAUDE.md section 2)."""
    fields = _SHADOW_FEATURE_FIELDS.get(strategy)
    if fields is None or cycle_at_iso is None:
        return None
    row = features.get((cycle_at_iso, occ_symbol))
    if row is None:
        return None
    out = {f: row.get(f) for f in fields}
    out["volume"] = row.get("volume")
    out["open_interest"] = row.get("open_interest")
    return out


def _od_readout_from_drive(drive: dict | None) -> dict[str, Any] | None:
    """A `long_term` trade's own od_* readout, flattened straight from its real order's
    recorded `why_bought['drive']` -- the exact sub-dict `_decision_features`
    (`tbot.learning.shadow`) flattens for `opening_drive`, which `long_term` shares.

    Deliberately NOT a join against `shadow_decision_features` by `(cycle_at, occ_symbol)`:
    a `long_term` round trip's `opened_at` is its FILL time (`roundtrips.py`'s own words,
    "the lot's fill time"), not the decision cycle's `cycle_at` -- the two are not guaranteed
    to be the same instant, so a key-equality join here could silently match nothing, or
    worse, drift. The order's own recorded belief carries no such risk. `volume`/
    `open_interest` are not available through this path -- `None`, not a fabricated zero.

    `od_why`/`od_bar_age_s`/`od_in_window` (OD-MAXIMAL-CAPTURE, 13 Nov 2026) are
    `DriveReading`'s own `why`/`bar_age_s`/`in_window` fields -- confirmed live in code:
    `app._drive_meta` already writes them into this exact `drive` sub-dict under their bare
    names (not `od_`-prefixed, since that prefix is only `shadow_decision_features`'s own
    column-naming convention), so they were already reaching this function unread before
    tonight; this is the first line that actually surfaces them. `od_quote_age_s`/
    `od_underlying_age_s` stay `None` here, unlike those three: they are never written into
    `drive` itself (`tbot.learning.shadow.decision_features`'s own docstring -- they "live on
    the intent itself, not inside its `drive` sub-dict"), so there is no key in this dict for
    them to read, and `_why_bought` (`roundtrips.py`) carries no second field they could come
    from either. `None`, not a fabricated reading, the same as `volume`/`open_interest`.
    """
    if not drive:
        return None
    chart = drive.get("chart") or {}
    trend = drive.get("trend") or {}
    return {
        "od_move": drive.get("move"), "od_session_open": drive.get("session_open"),
        "od_last": drive.get("last"), "od_macd_hist": chart.get("macd_hist"),
        "od_ema": chart.get("ema"), "od_rsi": chart.get("rsi"),
        "od_close": chart.get("close"), "od_bars": chart.get("bars"),
        "od_adx": trend.get("adx"),
        "od_why": drive.get("why"), "od_bar_age_s": drive.get("bar_age_s"),
        "od_in_window": drive.get("in_window"),
        "od_quote_age_s": None, "od_underlying_age_s": None,
        "volume": None, "open_interest": None,
    }


_SIGNAL_DESK_FEATURE_FIELDS = (
    "direction", "confidence", "why", "reasons", "blockers", "carried_by",
    "chart_rsi", "chart_macd_line", "chart_macd_signal", "chart_macd_histogram",
    "chart_momentum", "chart_extension", "chart_just_crossed", "chart_bars_used",
    "gamma_regime", "gamma_flip", "net_gex", "quote_age_s", "underlying_age_s",
)
"""Every `signal_desk_decision_features` reading column `_signal_desk_feature_readout`
surfaces, beside the `(cycle_at, signal_name)` key it joins on. `market_date` and
`recorded_at` are write-bookkeeping, not a reading, and stay out, the same as
`_feature_readout` leaves `signal`/`market_date` out of its own `od_*`/`mr_*` readout."""


def _signal_desk_feature_readout(features: dict, *, cycle_at_iso: str | None,
                                 signal_name: str) -> dict[str, Any] | None:
    """One `signal_desk` trade's own captured decision-time reading, read from
    `signal_desk_decision_features` (SIGNAL-DESK-MAXIMAL-CAPTURE, 13 Nov 2026) --
    `signal_desk`'s own table, joined by `(cycle_at, signal_name)`, its own primary key,
    never `(cycle_at, occ_symbol)`: most of its rows never reach a contract at all (that
    table's own `schema.sql` comment), so `occ_symbol` is frequently absent where
    `signal_name` never is. Unlike `long_term`'s fill-time mismatch against the SHARED
    `shadow_decision_features` table (see `_od_readout_from_drive`'s own docstring), a
    `signal_desk` prediction's `cycle_at` IS the same decision instant this table's row was
    written under -- both are written from the identical cycle's `result.at`, inside
    `app.Application._record_signal_readings` (the signal-reading write and the
    decision-features write immediately beside it, both keyed off the same `result.at`) --
    so this equality join carries none of that drift risk.

    `None` if nothing is captured for this reading, never a fabricated empty dict (CLAUDE.md
    section 2, unknown is not zero).
    """
    if cycle_at_iso is None:
        return None
    row = features.get((cycle_at_iso, signal_name))
    if row is None:
        return None
    return {f: row.get(f) for f in _SIGNAL_DESK_FEATURE_FIELDS}


def _shadow_trade_entry(r) -> dict[str, Any] | None:
    """One graded `shadow_prediction` row as a trade entry: its own dollar
    P&L and its own open/close timestamps, never a second computation
    (CLAUDE.md section 5 -- a row count is not a sample size, and a row's own
    figure is not a figure this reader may restate differently)."""
    if r.resolution not in ("WIN", "LOSS"):
        return None
    return {
        "occ_symbol": r.occ_symbol, "opened_at": r.cycle_at.isoformat(),
        "closed_at": r.exit_at.isoformat() if r.exit_at else None,
        "pnl_dollars": r.pnl_dollars, "won": r.resolution == "WIN",
    }


def _shadow_strategy_box(conn, tags: tuple[str, ...], now: dt.datetime, *,
                         strategy: str, features: dict,
                         signal_desk_features: dict | None = None) -> dict[str, Any]:
    """One shadow-tier strategy's potential/open/closed/all boxes, read
    straight from `shadow_prediction` for every signal tag this strategy
    owns (`tbot.learning.tier_promotion.STRATEGY_TAGS`). `potential` is
    filled in by the caller, which has the live per-cycle reads; this
    function only knows about recorded rows. `last_trade_at` reflects the
    true last trade, even one older than the 30-day window "closed"/"all"
    display (CLAUDE.md section 2 -- a strategy quiet for 45 days must say
    so, not look identical to one quiet for 2). `trend` is the
    day/week/2-week/4-week win-loss summary (`_trade_count_trend`), read
    from the full history, not the 30-day slice.

    `features` is `shadow_decision_features`'s own `(cycle_at, occ_symbol) -> row` map
    (`tbot.storage.shadow.load_decision_features`, read once by the caller), joined onto
    every trade entry here by its OWN `cycle_at` (RAW-FEATURE-CAPTURE-DISPLAY, 8 Nov 2026) --
    exact, because `shadow_prediction.cycle_at` round-trips through `PredictionRow.cycle_at`
    back to the identical ISO string the feature row was written under.

    `signal_desk_features` (SIGNAL-DESK-MAXIMAL-CAPTURE, 13 Nov 2026) is
    `signal_desk_decision_features`'s own `(cycle_at, signal_name) -> row` map
    (`tbot.storage.signal_desk_features.load_signal_desk_decision_features`, also read once
    by the caller) -- used only when `strategy == "signal_desk"`, whose readings join on the
    trade's own `signal` tag rather than its `occ_symbol` (see `_signal_desk_feature_readout`).
    `None` for every other strategy, which never reads it.
    """
    from tbot.storage.shadow import load_shadow_predictions

    def feature_readout(cycle_at_iso: str, occ_symbol: str, signal: str) -> dict | None:
        if strategy == "signal_desk":
            return _signal_desk_feature_readout(
                signal_desk_features or {}, cycle_at_iso=cycle_at_iso, signal_name=signal)
        return _feature_readout(features, strategy,
                                cycle_at_iso=cycle_at_iso, occ_symbol=occ_symbol)

    rows = [r for r in load_shadow_predictions(conn) if r.signal in tags]
    open_rows = [r for r in rows if not r.resolved]
    graded = []
    for r in rows:
        if not r.resolved:
            continue
        e = _shadow_trade_entry(r)
        if e is None:
            continue
        e["features"] = feature_readout(e["opened_at"], e["occ_symbol"], r.signal)
        graded.append(e)
    graded.sort(key=lambda e: e["opened_at"], reverse=True)
    last_at = graded[0]["closed_at"] or graded[0]["opened_at"] if graded else None
    trend = _trade_count_trend(graded, now)
    # Today/this week/all-time win-loss counts, read from the FULL, unwindowed
    # `graded` -- the same list `trend` above reads -- never the 30-day
    # `recent` slice below (STRATEGIES-PAGE-SUMMARY, 13 Nov 2026).
    summary = strategy_window_counts(
        graded, now=now, closed_on=_entry_closed_on, won=lambda e: bool(e["won"]))
    recent = _within_the_trade_history_window(
        graded, now, key="closed_at", fallback_key="opened_at")
    open_entries = [
        {"occ_symbol": r.occ_symbol, "opened_at": r.cycle_at.isoformat(),
         "resolve_after": r.resolve_after.isoformat(),
         "features": feature_readout(r.cycle_at.isoformat(), r.occ_symbol, r.signal)}
        for r in sorted(open_rows, key=lambda r: r.cycle_at, reverse=True)]
    return {
        "potential": None,
        "open": open_entries or None,
        "closed": _split_wins_losses(recent[:_RECENT_TRADES_CAP]),
        "all": _split_wins_losses(recent),
        "last_trade_at": last_at,
        "trend": trend,
        "summary": summary,
        "features_note": (None if strategy in _STRATEGIES_WITH_FEATURE_CAPTURE else
                          "shadow_decision_features does not capture this strategy's raw "
                          "decision-time readings yet"),
    }


def _long_term_box(state: DashboardState, now: dt.datetime) -> dict[str, Any]:
    """`long_term`'s own potential/open/closed/all boxes -- Paper Trading's
    box, built from the real ledger and the live position list, never from
    `shadow_prediction` (SHADOW-LLM-PAPER-SPLIT, 6 Nov 2026: `long_term` is
    promoted and must never appear on the Shadow/Learning side; this
    function is only ever called for the Paper Trading box).
    """
    _zero_window = {"trades": 0, "wins": 0, "losses": 0}
    if state.conn is None:
        return {"potential": None, "open": None,
                "closed": {"wins": [], "losses": []},
                "all": {"wins": [], "losses": []}, "last_trade_at": None,
                "trend": _trade_count_trend([], now),
                "summary": {"today": dict(_zero_window), "week": dict(_zero_window),
                           "all_time": dict(_zero_window)},
                "features_note": None}
    read = read_round_trips(state.conn)
    trips = [] if read is None else [
        t for t in read[0] if (t.why_bought or {}).get("strategy") == "long_term"]
    entries = [
        {"occ_symbol": t.occ_symbol, "opened_at": t.opened_at.isoformat(),
         "closed_at": t.closed_at.isoformat(), "pnl_dollars": t.net, "won": t.won,
         "features": _od_readout_from_drive((t.why_bought or {}).get("drive"))}
        for t in sorted(trips, key=lambda t: t.closed_at, reverse=True)]
    last_at = entries[0]["closed_at"] if entries else None
    trend = _trade_count_trend(entries, now)
    recent = _within_the_trade_history_window(entries, now, key="closed_at")
    # Every currently open position is a long_term position right now --
    # structurally, no other strategy's path can create one (the tier gate
    # only lets long_term place real orders) -- so this is every open
    # position, not a filtered subset, and that premise is named rather than
    # assumed silently.
    open_rows = state.portfolio.positions.values() if state.portfolio else []
    open_entries = [
        {"occ_symbol": p.occ_symbol,
         "opened_at": p.opened_at.isoformat() if p.opened_at else None,
         # A live `Position` carries no order meta, so no `drive` reading is available for
         # it this way -- `None`, not a fabricated readout (CLAUDE.md section 2).
         "features": None}
        for p in open_rows if p.quantity]
    # Today/this week/all-time win-loss counts, read from the FULL, unwindowed
    # `trips` -- the same filtered-by-strategy list `trend` above reads --
    # never the 30-day `recent` slice above (STRATEGIES-PAGE-SUMMARY, 13 Nov
    # 2026).
    summary = strategy_window_counts(
        trips, now=now, closed_on=lambda t: t.closed_on, won=lambda t: t.won)
    return {
        "potential": None,
        "open": open_entries or None,
        "closed": _split_wins_losses(recent[:_RECENT_TRADES_CAP]),
        "all": _split_wins_losses(recent),
        "last_trade_at": last_at,
        "trend": trend,
        "summary": summary,
        "features_note": None,
    }


def _lab_book_box(journal, book_id: str, now: dt.datetime) -> dict[str, Any]:
    """One Strategy Lab book's "all trades" box (item #9's own scope),
    read from `LabJournal.of_book` -- the journal's existing per-cycle
    event log, never a second ledger. `last_trade_at` reflects the true
    last trade even if it falls outside the 30-day display window."""
    closes = journal.of_book(book_id, event="close")
    entries = [
        {"occ_symbol": r.get("occ"), "opened_at": r.get("opened_at"),
         "closed_at": r.get("ts"), "pnl_dollars": r.get("net"),
         "won": (r.get("net") or 0) > 0}
        for r in closes if r.get("ts") and r.get("occ")]
    entries.sort(key=lambda e: e["closed_at"], reverse=True)
    last_at = entries[0]["closed_at"] if entries else None
    trend = _trade_count_trend(entries, now)
    recent = _within_the_trade_history_window(entries, now, key="closed_at")
    return {"all": _split_wins_losses(recent), "last_trade_at": last_at, "trend": trend}


def _potential_by_carried_by(signals_payload: dict) -> dict[str, dict]:
    """The cycle's own ranked signals (`/api/signals`), grouped by whichever
    strategy carried each one -- already sorted by confidence, so the first
    row kept per strategy is that strategy's own strongest current read.
    Never a second scoring pass (CLAUDE.md section 3: a parser reads what a
    proposer already decided, it does not decide again)."""
    out: dict[str, dict] = {}
    for row in (signals_payload or {}).get("signals") or []:
        name = row.get("carried_by")
        if name and name not in out:
            out[name] = row
    return out


def _strategy_boxes_payload(
        state: DashboardState, now: dt.datetime, *,
        signals_payload: dict, macd_rsi_payload: dict) -> dict[str, Any]:
    """The body of `GET /api/strategy_boxes`. Never raises.

    One box per strategy, four sub-sections each: potential (what it is
    looking at, not yet acted on), open, closed (most recent
    `_RECENT_TRADES_CAP`), all -- every trade entry its own dollar P&L and
    its own open/close timestamps (never just a win/loss flag). "closed" and
    "all" both look back only `_TRADE_HISTORY_WINDOW_DAYS` days
    (TRADE-HISTORY-WINDOW, 7 Nov 2026) -- everything older stays recorded,
    just not displayed here; `last_trade_at` is never windowed, so a
    strategy quiet longer than that still says so. Every box also carries a
    fifth key, `trend` (TRADE-TREND-SUMMARY, 7 Nov 2026): win/loss counts
    for the last day/week/2 weeks/4 weeks, each against the immediately
    prior window of the same length, read from the FULL history (see
    `_trade_count_trend`). A sixth key, `summary` (STRATEGIES-PAGE-SUMMARY,
    13 Nov 2026): win/loss counts for today, this week (both the market's
    own calendar day/week, matching `pnl_summary`'s own windows) and all
    time -- the last read with NO date filter at all, never the 30-day
    slice `closed`/`all` above serve under a similar name (see
    `strategy_window_counts`). `long_term` is Paper Trading's box alone; every
    other strategy plus Strategy Lab's books are Shadow/Learning's, and the
    two sides never mix (SHADOW-LLM-PAPER-SPLIT, 6 Nov 2026).
    """
    from tbot.learning.tier_promotion import STRATEGY_TAGS, promoted_strategies

    if state.conn is None:
        return {"available": False, "note": "no ledger attached"}

    carried = _potential_by_carried_by(signals_payload)
    tiers = promoted_strategies(state.config or {})

    def read(ro) -> dict[str, Any]:
        from tbot.storage.shadow import load_decision_features
        from tbot.storage.signal_desk_features import load_signal_desk_decision_features

        features = load_decision_features(ro)
        signal_desk_features = load_signal_desk_decision_features(ro)
        shadow: dict[str, Any] = {}
        for name, tags in STRATEGY_TAGS.items():
            if name == "long_term":
                continue
            box = _shadow_strategy_box(ro, tags, now, strategy=name, features=features,
                                       signal_desk_features=signal_desk_features)
            if name == "signal_desk":
                desk = (signals_payload or {}).get("desk") or {}
                box["potential"] = desk.get("entries")
            elif name == "macd_rsi":
                mr_state = (macd_rsi_payload or {}).get("state") or {}
                box["potential"] = carried.get("macd_rsi") or mr_state.get("last")
            else:
                box["potential"] = carried.get(name)
            box["tier"] = tiers.get(name, "shadow")
            shadow[name] = box
        return {"shadow": shadow}

    ok, result = _ro_read(state, read)
    if not ok:
        return {"available": False, "note": result}

    long_term_box = _long_term_box(state, now)
    long_term_box["potential"] = carried.get("long_term")
    # UIS-7 (20 Nov 2026): `carried` is built from the ranked-signals list, and the long_term proposer's
    # pick is never a ranked signal (its `carried_by` is on the ORDER meta). So this was null on every
    # cycle and the page drew "no candidate this cycle", an idle state, on 318 cycles of 20 Nov when the
    # strategy proposed a contract. Unknown (never wired) is said as such, not as a quiet cycle.
    if long_term_box["potential"] is None:
        long_term_box["potential_note"] = (
            "not wired: the long_term proposer's pick is not published to this page (the ranked-signal "
            "list this box reads is the news and desk path's), so a quiet cycle and a missing feed look alike")
    long_term_box["tier"] = tiers.get("long_term", "paper")

    lab_books: dict[str, Any] = {}
    lab_books_note = None
    lab = getattr(state, "lab", None)
    if lab is not None:
        journal = getattr(lab, "journal", None)
        # `LabJournal.read_error` has had no caller anywhere in this repo
        # (`lab_journal.py`'s own docstring names this as a known, tracked
        # gap) -- this is its first one: a read failure is reported, never
        # silently read back as "these books have done nothing" (CLAUDE.md
        # section 2, unknown is not zero).
        if journal is not None and getattr(journal, "read_error", False):
            lab_books_note = ("the lab journal could not be read; book "
                              "histories below are not current")
        elif journal is not None:
            for book in getattr(lab, "books", []):
                spec = getattr(book, "spec", None)
                book_id = getattr(spec, "book_id", None) or getattr(book, "book_id", None)
                if book_id:
                    lab_books[book_id] = _lab_book_box(journal, book_id, now)

    return {
        "available": True, "asof": market_date(now).isoformat(),
        "paper": {"long_term": long_term_box},
        "shadow": result["shadow"],
        "lab_books": lab_books, "lab_books_note": lab_books_note,
    }


def _shadow_payload(state: DashboardState, view: CycleView,
                    now: dt.datetime) -> dict[str, Any]:
    """The body of `GET /api/shadow`. Never raises."""
    from tbot.learning.evidence import MIN_INDEPENDENT
    from tbot.learning.shadow import LATE_BOOK_GRACE_S, hold_hours, wilson_interval
    from tbot.storage.shadow import (
        ARM_SIGNALS,
        COUNTERFACTUAL_SIGNALS,
        DETECTS,
        RICH_LIFTED_SIGNAL,
    )

    day = market_date(now)
    ok, facts = _ledger_cached(
        state, "shadow", view, day,
        lambda: _ro_read(state, _read_shadow_facts))
    if not ok:
        return {"available": False, "note": facts}

    cfg = state.config or {}
    hold = hold_hours(cfg)
    top_n = int(cfg.get("shadow_loop_top_n", 5))
    session = session_for(day)
    flatten_at = None
    if session is not None:
        flatten_min = float(cfg.get("close_before_end_min", ExitRules().close_before_end_min))
        flatten_at = (session.close - dt.timedelta(minutes=flatten_min)
                      ).astimezone(ET).strftime("%H:%M ET")
    record = facts["record"]
    unresolved = facts["unresolved"]
    newest = facts["newest"]

    waiting = due = overdue = 0
    for when in unresolved.due_times:
        if when > now:
            waiting += 1
        elif (now - when).total_seconds() <= LATE_BOOK_GRACE_S:
            due += 1
        else:
            overdue += 1

    def _entry(r) -> dict[str, Any]:
        enough = r.effective_n >= MIN_INDEPENDENT
        last = r.resolved_to
        return {
            "signal": r.signal, "label": _signal_label(r.signal),
            "removed": _REMOVED_SIGNALS.get(r.signal),
            "n": r.n, "effective_n": r.effective_n, "sessions": r.sessions,
            "verdict": "measured" if enough else "insufficient",
            # Below the floor no win/loss split exists on the wire at all, so
            # the page cannot leak one: a statistic below its sample floor is
            # insufficient, never a finding (CLAUDE.md section 5).
            "independent_wins": r.independent_wins if enough else None,
            "win_rate": ((r.independent_wins / r.effective_n)
                         if enough else None),
            "interval": (list(wilson_interval(r.independent_wins, r.effective_n))
                         if enough else None),
            "unknown": r.unknown,
            "excluded_degraded": r.excluded_degraded, "undated": r.undated,
            "last_graded_at": last.isoformat() if last is not None else None,
            "last_graded_age_s": (round(max(0.0, (now - last).total_seconds()), 1)
                                  if last is not None else None),
        }

    # The rich-expiry-lifted counterfactual (LEARN-RICH-SHADOW) is read SEPARATELY and is not a
    # row of `by_signal`: it was never proposed, it is graded on the same book by the same
    # resolver, and it must not be read as part of what the bot's own picks did. `by_signal`,
    # `refused_by_risk`, `excluded_rows` and `last_recorded_*` are exactly what they were.
    lifted_rec = next((r for r in record.by_signal if r.signal == RICH_LIFTED_SIGNAL), None)
    own = [r for r in record.by_signal if r.signal not in COUNTERFACTUAL_SIGNALS]
    arm_recs = {r.signal: r for r in record.by_signal if r.signal in ARM_SIGNALS}
    by_signal = [_entry(r) for r in own]
    lifted_newest = facts.get("lifted_newest")
    by_date = facts.get("lifted_by_date") or {}
    ceiling = cfg.get("shadow_rich_lifted_max_rows_per_day", 600)
    stats = getattr(state, "rich_lifted_stats", None)
    lifted: dict[str, Any] = {
        "signal": RICH_LIFTED_SIGNAL, "label": _signal_label(RICH_LIFTED_SIGNAL),
        "enabled": bool(cfg.get("shadow_rich_lifted_enabled", True)),
        "definition": (
            "On a check where the opening drive fired and its rich-expiry skip left it no "
            f"contract: the top {top_n} contracts that passed every OTHER rule, at the limit "
            "the drive would have offered, sold at the bid when the hold ends. A "
            "counterfactual: never proposed, never ordered, and refused by the skip, not by "
            "a risk rule. Read apart from the bot's own picks above."),
        "provenance": ("modelled from the recorded option chain, before fees; not fills, "
                       "and not any venue's"),
        "floor": MIN_INDEPENDENT,
        "rows": sum(by_date.values()),
        "rows_by_market_date": dict(list(by_date.items())[-10:]),
        "market_dates": len(by_date),
        "per_day_ceiling": ceiling if isinstance(ceiling, int) else None,
        "last_recorded_at": (lifted_newest.isoformat()
                             if lifted_newest is not None else None),
        "last_recorded_age_s": (round(max(0.0, (now - lifted_newest).total_seconds()), 1)
                                if lifted_newest is not None else None),
        # Never a conclusion below the floor: an absent record is "insufficient" with no
        # win/loss split on the wire, the same way `by_signal` serves it.
        "result": (_entry(lifted_rec) if lifted_rec is not None else
                   {"signal": RICH_LIFTED_SIGNAL, "label": _signal_label(RICH_LIFTED_SIGNAL),
                    "n": 0, "effective_n": 0, "sessions": 0, "verdict": "insufficient",
                    "independent_wins": None, "win_rate": None, "interval": None,
                    "unknown": 0, "excluded_degraded": 0, "undated": 0,
                    "last_graded_at": None, "last_graded_age_s": None}),
        "recorder": stats.as_dict() if hasattr(stats, "as_dict") else None,
        "recorder_note": ("counters since this process started; the rows above are the "
                          "durable record"),
    }

    # The ARMS (LEARN-RICH-SHADOW 2): the contract the drive would have taken on the cycle it
    # first fired, with the cost gate, the spread rule and the rich skip lifted. One row per arm
    # per session per direction, so the independent unit is the SESSION and the floor is read
    # against sessions (and non-overlapping windows), never rows. Below it: `insufficient`, no
    # win/loss split on the wire.
    def _arm_result(sig: str) -> dict[str, Any]:
        r = arm_recs.get(sig)
        if r is None:
            return {"signal": sig, "label": _signal_label(sig), "n": 0, "effective_n": 0,
                    "sessions": 0, "verdict": "insufficient", "independent_wins": None,
                    "win_rate": None, "interval": None, "unknown": 0,
                    "excluded_degraded": 0, "undated": 0, "last_graded_at": None,
                    "last_graded_age_s": None}
        out = _entry(r)
        enough = min(r.sessions, r.effective_n) >= MIN_INDEPENDENT
        if not enough:
            out.update({"verdict": "insufficient", "independent_wins": None,
                        "win_rate": None, "interval": None})
        return out

    arms_by_date = facts.get("arms_by_date") or {}
    arms_newest = facts.get("arms_newest") or {}
    arm_ceiling = cfg.get("shadow_arms_max_rows_per_day", 6)
    arm_stats = getattr(state, "arms_stats", None)
    arm_list = []
    for sig in ARM_SIGNALS:
        by_d = arms_by_date.get(sig) or {}
        seen = arms_newest.get(sig)
        arm_list.append({
            "arm": sig.rsplit("_", 1)[-1], "signal": sig, "label": _signal_label(sig),
            "rows": sum(by_d.values()), "market_dates": len(by_d),
            "rows_by_market_date": dict(list(by_d.items())[-10:]),
            "last_recorded_at": seen.isoformat() if seen is not None else None,
            "last_recorded_age_s": (round(max(0.0, (now - seen).total_seconds()), 1)
                                    if seen is not None else None),
            "result": _arm_result(sig),
        })
    arms: dict[str, Any] = {
        "enabled": bool(cfg.get("shadow_arms_enabled", True)),
        "definition": (
            "On the first check the opening drive fires in a session, for each direction: the "
            "contract each of three arms would have taken with the cost gate, the spread rule "
            "and the rich-expiry skip lifted and every other rule kept (N0 the nearest "
            "expiry, L1 the nearest 5-9 DTE, L2 the nearest 10 or more DTE), at the limit "
            "the drive would have offered, sold at the bid when the hold ends. Counterfactuals: "
            "never proposed, never ordered. One observation per arm per session; below "
            f"{MIN_INDEPENDENT} sessions an arm reads insufficient."),
        "provenance": ("modelled from the recorded option chain, before fees; not fills, "
                       "and not any venue's"),
        "floor": MIN_INDEPENDENT, "unit": "sessions",
        "per_day_ceiling": arm_ceiling if isinstance(arm_ceiling, int) else None,
        "arms": arm_list,
        "recorder": arm_stats.as_dict() if hasattr(arm_stats, "as_dict") else None,
        "recorder_note": ("counters since this process started; the rows are the durable "
                          "record"),
    }

    exit_clause = (f"or at {flatten_at} if that comes first, because the bot "
                   f"never holds into the close"
                   if flatten_at else
                   "or at the session-end flatten if that comes first, because "
                   "the bot never holds into the close")
    return {
        "available": True,
        "note": None,
        "hold_hours": hold,
        "flatten_at": flatten_at,
        "provenance": ("modelled from the recorded option chain, before fees; "
                       "not fills, and not any venue's"),
        "definition": (f"What the bot's top {top_n} ranked picks would have done "
                       f"if bought at their limit price and sold at the bid when "
                       f"the {hold:.1f}-hour hold ends, {exit_clause}."),
        "floor": MIN_INDEPENDENT,
        "computed_at": view.at.isoformat() if view.at is not None else None,
        "computed_age_s": (round(max(0.0, (now - view.at).total_seconds()), 1)
                           if view.at is not None else None),
        "last_recorded_at": newest.isoformat() if newest is not None else None,
        "last_recorded_age_s": (round(max(0.0, (now - newest).total_seconds()), 1)
                                if newest is not None else None),
        "waiting": waiting, "due": due, "overdue": overdue,
        "undatable": unresolved.undatable,
        "grace_hours": LATE_BOOK_GRACE_S / 3600.0,
        "refused_by_risk": facts["refused"],
        "excluded_rows": sum(r.excluded_degraded for r in own),
        "excluded_windows": len(record.windows),
        "searched_for": DETECTS,
        "by_signal": by_signal,
        "rich_lifted": lifted,
        "arms": arms,
    }


# ---- exit arms: the shadow rows, read back and paired with the real exits ----
#
# UI-2b (EA-4 in docs/audit/research/exits-replay.md section 5). The writer is
# ``Engine._exit_arms_step`` on the 60-second cycle, behind
# ``exit_arms_shadow_enabled`` (ON by default); this is the reader. It only reads: the ``exit_shadow`` rows,
# the ledger's round trips and the degraded windows, on the private read-only
# connection, once per published view. Every number is computed by
# ``tbot.risk.exit_arms`` (``arm_report``, ``price_verdict``) -- the page and this
# function decide nothing and hold no copy of a rule.

EXIT_ARMS_STALE_CYCLES = 3
"""A panel older than this many checks is drawn as not current."""


def _clustered_se(by_session: Mapping[Any, Sequence[float]]) -> float | None:
    """Standard error of the pooled mean, clustered on the session.

    Lots opened the same day share one market, so they are not independent
    draws: the sum of each session's deviations is squared, not each lot's
    (CR1, with the ``G / (G - 1)`` small-sample factor). ``None`` below two
    sessions or two values -- an unknown, never a zero.

    The formula lives in :func:`tbot.research.pnl_summary.clustered_se` since 25 Nov 2026
    (MONEY-FIGURES): the page's money totals, the review and this report share ONE copy.
    """
    return clustered_se(by_session)


def _read_exit_arm_facts(ro: sqlite3.Connection) -> dict[str, Any]:
    """Everything the exit-arms panel reads from the ledger, as plain values.

    Three readers on the PRIVATE connection, none of which writes. A failed read
    RAISES so ``_ro_read`` reports it: a panel that collapsed a failure into
    "no rows" would tell the reader that nothing was graded.
    """
    from tbot.storage.exit_shadow import load_exit_shadow
    from tbot.storage.shadow import all_degraded_windows

    rows = load_exit_shadow(ro)
    read = read_round_trips(ro)
    if read is None:
        raise sqlite3.OperationalError("the trade ledger could not be read")
    # The union: the desk could not exit, and the host ran no cycle for part of
    # a session. One exclusion rule (CLAUDE.md 5) with two detectors.
    windows = [(w.start, w.end) for w in all_degraded_windows(ro)]
    return {"rows": rows, "trips": read[0], "degraded": windows}


def exit_arms_report(rows: Sequence[Any], trips: Sequence[Any],
                     degraded: Sequence[tuple[dt.datetime, dt.datetime]], *,
                     cycle_s: float, min_windows: int, min_days: int,
                     venue: str = "webull") -> dict[str, Any]:
    """Per arm, the paired comparison with the real exits, from stored rows.

    ``rows`` are ``exit_shadow`` rows, ``trips`` the ledger's round trips. Pure.

    *The unit is a lot.* A lot is every round trip that shares a contract and a
    fill instant. Its real net is the ledger's, after fees. **An arm is graded from
    ITS OWN first row**, not from the earliest row of any arm (QUICK-PROFIT-2, F5): a
    lot that has a row for it is graded, and so is a lot opened on or after the arm's
    first row that has none, where the arm did not fire before the real exit and the
    paired difference is exactly zero, as in ``pair_with_real``. An arm that has
    written nothing is ``NO_DATA``: it has no first row, so no lot is graded for it.
    Taking the earliest row of ANY arm as every arm's start let an arm added later
    read every earlier lot as "compared, no difference" and reach the sample floor
    on a history of zeros it never evaluated (the reviewers read TP8, TP15, TP25 and
    LK12_6 at ten lots and six windows with a mean of 0.00 on an arm that had never
    run a cycle: ``test_a_new_arm_inherited_the_old_arms_sample_count``). The table
    records no cycle in which the step ran, so the first row is the only evidence
    an arm was running that this reader has, and it is not claimed to be more.

    *Fired before the real exit.* A row exists only while the lot was held.
    Priced at a LATER observation, it fired in an earlier cycle than the real
    decision. Never priced and written within half a cycle of the real sell, it
    fired in the SAME cycle: the real exit wins (a tie, difference zero, as in
    ``pair_with_real``, which compares ``outcome.at < real_decided_at``).
    Otherwise it counts at S0 only and its S1 is unknown, not zero.

    *Pricing.* S0 is the firing observation's bid (``bid_at_signal``), S1 the next
    observation's (``would_exit_price``); a lot with no readable price at either
    is left out of that mean and counted as unpriced.
    """
    from tbot.risk.exit_arms import (
        ARMS,
        INELIGIBLE_RESTART,
        ReportRow,
        _overlaps,
        arm_report,
        price_verdict,
    )
    from tbot.storage.exit_shadow import INELIGIBLE_RESTART_REASON

    arm_names = list(ARMS)
    by_lot: dict[tuple[str, dt.datetime], dict[str, Any]] = {}
    for t in trips:
        key = (t.occ_symbol, t.opened_at.astimezone(dt.UTC))
        lot = by_lot.setdefault(key, {
            "occ": t.occ_symbol, "opened_at": t.opened_at, "closed_at": t.closed_at,
            "net": 0.0, "venue": (t.entry_venue or "").lower() or "unknown",
            "day": t.opened_on, "rows": {}})
        lot["net"] += t.net
        lot["closed_at"] = max(lot["closed_at"], t.closed_at)

    arm_rows = [r for r in rows if r.rule in ARMS]
    since: dt.datetime | None = None
    since_by_arm: dict[str, dt.datetime | None] = dict.fromkeys(arm_names)
    last_write: dt.datetime | None = None
    unmatched = dict.fromkeys(arm_names, 0)
    open_rows = dict.fromkeys(arm_names, 0)
    for r in arm_rows:
        for raw in (r.recorded_at, r.resolved_at, r.would_exit_at):
            when = _parse_instant(raw)
            if when is not None and (last_write is None or when > last_write):
                last_write = when
        made = _parse_instant(r.recorded_at)
        if made is not None and (since is None or made < since):
            since = made
        own = since_by_arm[r.rule]
        if made is not None and (own is None or made < own):
            since_by_arm[r.rule] = made
        opened = _parse_instant(r.opened_at)
        lot = by_lot.get((r.occ_symbol, opened.astimezone(dt.UTC))) if opened else None
        if lot is None:
            if r.exit_reason == INELIGIBLE_RESTART_REASON or r.resolved:
                unmatched[r.rule] += 1
            else:
                open_rows[r.rule] += 1        # the lot is still held: nothing to pair yet
            continue
        lot["rows"][r.rule] = r
        lot["venue"] = (r.venue or lot["venue"]).lower()

    report_rows: list[Any] = []
    flags: dict[tuple[str, str], str] = {}
    before_first_write = 0
    half_cycle = cycle_s / 2.0
    for key, lot in by_lot.items():
        if since is not None and not lot["rows"] and lot["opened_at"] < since:
            before_first_write += 1
            continue
        if since is None:
            continue                          # nothing was ever written: nothing to grade
        lot_key = f"{lot['occ']}@{key[1].isoformat()}"
        for arm in arm_names:
            row = lot["rows"].get(arm)
            if row is None:
                own = since_by_arm[arm]
                if own is None or lot["opened_at"] < own:
                    # Not graded: this arm had written nothing yet when the lot opened (or
                    # has written nothing at all). Its history begins at its own first row.
                    continue
            d0: float | None = 0.0
            d1: float | None = 0.0
            status = "compared"
            flag = "silent"
            if row is not None and row.exit_reason == INELIGIBLE_RESTART_REASON:
                status, d0, d1, flag = INELIGIBLE_RESTART, None, None, "ineligible"
            elif row is not None:
                signalled = _parse_instant(row.signal_at)
                tied = (row.would_exit_price is None and row.would_exit_at is None
                        and signalled is not None
                        and (lot["closed_at"] - signalled).total_seconds() < half_cycle)
                if tied:
                    flag = "tied"            # fired in the real exit's own cycle: it won
                else:
                    pv = price_verdict(lot_price=row.avg_cost,
                                       bid_at_signal=row.bid_at_signal,
                                       next_bid=row.would_exit_price, qty=row.qty)
                    d0 = (None if pv.net_at_signal is None
                          else round(pv.net_at_signal - lot["net"], 4) + 0.0)
                    d1 = (None if pv.net_at_next is None
                          else round(pv.net_at_next - lot["net"], 4) + 0.0)
                    flag = "fired" if d1 is not None else "fired_unpriced"
            flags[(lot_key, arm)] = flag
            report_rows.append(ReportRow(
                lot["venue"], lot_key, arm, lot["day"], lot["opened_at"],
                lot["closed_at"], status, d0, d1, 0))

    summary = arm_report(report_rows, list(degraded), min_windows=min_windows,
                         min_days=min_days, venue=venue)
    arms_out: list[dict[str, Any]] = []
    for arm in arm_names:
        mine = [r for r in report_rows if r.arm == arm]
        live = [r for r in mine if r.venue == venue and not _overlaps(r, degraded)
                and r.status == "compared"]
        rep = summary.get(arm)
        counted = [flags[(r.lot_key, arm)] for r in live]
        s0_by_day: dict[Any, list[float]] = {}
        s1_by_day: dict[Any, list[float]] = {}
        for r in live:
            if r.diff_s0 is not None:
                s0_by_day.setdefault(r.market_date, []).append(r.diff_s0)
            if r.diff_s1 is not None:
                s1_by_day.setdefault(r.market_date, []).append(r.diff_s1)
        spec = ARMS[arm]
        arms_out.append({
            "arm": arm, "primary": spec.primary, "note": spec.note,
            # `NO_DATA` is not `INSUFFICIENT`: an arm that has written no row has no history
            # to be short of a floor on. It reads as what it is, never as zero lots of a
            # sample or as lots compared with no difference.
            "verdict": (rep.verdict if rep else
                        ("NO_DATA" if since_by_arm[arm] is None else "INSUFFICIENT")),
            "since": (since_by_arm[arm].isoformat()
                      if since_by_arm[arm] is not None else None),
            "lots": rep.lots if rep else 0,
            "fired": sum(1 for f in counted if f in ("fired", "fired_unpriced")),
            "fired_unpriced": sum(1 for f in counted if f == "fired_unpriced"),
            "tied_with_real": sum(1 for f in counted if f == "tied"),
            "mean_diff_s0": rep.mean_diff_s0 if rep else None,
            "mean_diff_s1": rep.mean_diff_s1 if rep else None,
            "se_s0": _clustered_se(s0_by_day), "se_s1": _clustered_se(s1_by_day),
            "sessions_s1": len(s1_by_day),
            "better_s1": rep.better_s1 if rep else 0,
            "worse_s1": rep.worse_s1 if rep else 0,
            "same_s1": rep.same_s1 if rep else 0,
            "s1_unpriced": rep.s1_unpriced if rep else 0,
            "independent_windows": rep.independent_windows if rep else 0,
            "trading_days": rep.trading_days if rep else 0,
            "min_windows": min_windows, "min_days": min_days,
            "excluded_other_venue": rep.excluded_other_venue if rep else 0,
            "excluded_degraded": rep.excluded_degraded if rep else 0,
            "ineligible_restart": rep.ineligible_restart if rep else 0,
            "rows_without_a_round_trip": unmatched[arm],
            "rows_on_lots_still_open": open_rows[arm],
        })
    return {
        "arms": arms_out, "since": since.isoformat() if since else None,
        "last_write": last_write, "rows": len(arm_rows),
        "lots_before_first_write": before_first_write,
    }


def _exit_arms_payload(state: DashboardState, view: CycleView,
                       now: dt.datetime) -> dict[str, Any]:
    """The body of ``GET /api/exit_arms``. Never raises."""
    from tbot.research.metrics import MIN_SAMPLE as MIN_WINDOWS
    from tbot.research.readiness import MIN_TRADING_DAYS as MIN_DAYS

    cfg = state.config or {}
    # The switch the engine reads, then the application's copy of it (older
    # configurations carry only that); neither readable is unknown, never off.
    raw = cfg.get("exit_arms_shadow_enabled")
    if not isinstance(raw, bool):
        raw = cfg.get("exit_arms_enabled")
    enabled = raw if isinstance(raw, bool) else None
    cycle_s = _cycle_seconds(cfg)
    base: dict[str, Any] = {
        "available": False, "note": None, "enabled": enabled,
        "switched_off": enabled is False, "venue": "webull",
        "floors": {"windows": MIN_WINDOWS, "days": MIN_DAYS},
        "pricing": ("S1 sells at the NEXT observation's bid and is the one a verdict "
                    "is judged on; S0 sells at the bid of the observation that fired. "
                    "Both after the $0.12 round-trip fee."),
        "computed_at": view.at.isoformat() if view.at is not None else None,
        "computed_age_s": (round(max(0.0, (now - view.at).total_seconds()), 1)
                           if view.at is not None else None),
        "cycle_seconds": cycle_s,
        "arms": None, "since": None, "rows": None,
        "last_write_at": None, "last_write_age_s": None,
        "lots_before_first_write": None,
    }
    base["stale"] = bool(base["computed_age_s"] is None
                         or base["computed_age_s"] > EXIT_ARMS_STALE_CYCLES * cycle_s)
    ok, facts = _ledger_cached(
        state, "exit_arms", view, market_date(now),
        lambda: _ro_read(state, _read_exit_arm_facts))
    if not ok:
        base["note"] = facts
        return base
    report = exit_arms_report(facts["rows"], facts["trips"], facts["degraded"],
                              cycle_s=cycle_s, min_windows=MIN_WINDOWS,
                              min_days=MIN_DAYS)
    last = report.pop("last_write")
    base.update(report)
    base["available"] = True
    base["last_write_at"] = last.isoformat() if last is not None else None
    base["last_write_age_s"] = (round(max(0.0, (now - last).total_seconds()), 1)
                                if last is not None else None)
    return base


AllTradesDays = Annotated[int, Query(ge=1, le=10)]
"""``?days=`` of ``/api/all_trades``: how many exchange sessions, newest first. Bounded like
``Limit``: a request outside 1 to 10 is a 422."""


def _all_trades_payload(state: DashboardState, view: CycleView, now: dt.datetime,
                        days: int) -> dict[str, Any]:
    """The body of ``GET /api/all_trades``. Never raises.

    Item 17 (18 Nov 2026): every trade the bot made or would have made, in four kinds that are
    never blended (:mod:`tbot.web.trades_view`). Two reads, kept apart on purpose:

    * the paper round trips through ``read_round_trips(state.conn)``, OUTSIDE ``_ro_read``: it
      takes ``write_lock()``, and inside the read-only block it would hold the dashboard's
      private lock while it waited for the trading loop's write (the same reason ``/api/trades``
      reads it there);
    * every other table, in ONE ``_ro_read`` on the private read-only connection.

    Both are cached per (published view, Eastern date) by :func:`_ledger_cached` and hold rows
    and instants only: every age is computed here, per request, so a stalled loop cannot freeze
    one. ``available: false`` with the reason in words when the ledger cannot be read, never an
    empty list.
    """
    from tbot.web import trades_view

    if state.conn is None:
        return {"available": False, "days": [], "note": "no ledger attached; nothing to read"}
    today = market_date(now)
    day_list = trades_view.session_days(now, days)

    def read_trips() -> tuple[bool, Any]:
        read = read_round_trips(state.conn)
        if read is None:
            return False, "the trade ledger could not be read"
        return True, read[0]

    trips_ok, trips = _ledger_cached(state, "all_trades_trips", view, today, read_trips)
    ok, facts = _ledger_cached(
        state, f"all_trades:{days}", view, today,
        lambda: _ro_read(state, lambda ro: trades_view.read_facts(ro, day_list)))
    if not ok:
        return {"available": False, "days": [], "note": facts}
    if not facts.complete:
        # A source that failed is read again on the next request, not held for the cycle.
        state._ledger_cache.pop(f"all_trades:{days}", None)
    out = trades_view.build(None, trips if trips_ok else None, now=now, days=days,
                            stale_cycles=EXIT_ARMS_STALE_CYCLES, config=state.config,
                            facts=facts)
    cycle_s = _cycle_seconds(state.config)
    age = (round(max(0.0, (now - view.at).total_seconds()), 1) if view.at is not None else None)
    out["cycle"] = {"at": view.at.astimezone(ET).isoformat() if view.at is not None else None,
                    "age_s": age, "cycle_seconds": cycle_s,
                    "stale": bool(age is None or age > EXIT_ARMS_STALE_CYCLES * cycle_s)}
    return out


# ---- the pre-market call, as the panel draws it (PM-B) ----
#
# docs/audit/DESIGN-premarket-predictor-2026-09-28.md section 9. The writer is
# ``PremarketRecorder`` (PM-C, behind ``premarket_recorder_enabled``, off by default),
# one row per morning in ``premarket_call``; this is the reader. It computes today's
# state against the calendar at REQUEST time, so a recorder that has died shows as
# SILENT instead of as the last thing it wrote. It carries no price, size, limit,
# contract, armed or holds field, and it changes nothing.

def _finite_or_none(value: Any) -> Any:
    """``value`` with every NaN and infinity replaced by ``None``, recursively.

    JSON has no NaN; a float that cannot be written must read as unknown, never as 0.
    """
    if isinstance(value, float):
        return value if math.isfinite(value) else None
    if isinstance(value, Mapping):
        return {k: _finite_or_none(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [_finite_or_none(v) for v in value]
    return value


def _premarket_view_lock_free(ro: sqlite3.Connection, now: dt.datetime):
    """``tbot.learning.premarket.build_view``, read on the dashboard's private connection
    WITHOUT ``write_lock()``.

    ``build_view`` goes through ``tbot.storage.premarket_call.get_row`` / ``rows_for``, and
    those take ``write_lock()`` even when handed a read-only connection: a request would
    wait on the trading loop's write while holding the dashboard's ``_ro_lock``, and every
    other private-connection panel would queue behind it. The ledger is in WAL mode; a
    reader on its own connection needs no such lock, so ONE ``SELECT`` runs here and the same
    pure functions (``analyze``, ``_today_view``) turn the rows into the same view.
    ``tests/test_premarket_panel.py`` pins this against ``build_view`` row for row.

    A ``sqlite3.Error`` is not caught: ``_ro_read`` closes the private connection and
    answers "could not be read", which is the only honest state. Never an empty report.
    """
    from tbot.compute import premarket as pm
    from tbot.learning import premarket as lp

    today = market_date(now)
    rows = [dict(r) for r in ro.execute(
        "SELECT * FROM premarket_call WHERE symbol = ? ORDER BY market_date ASC",
        (lp.SYMBOL,)).fetchall()]
    row = next((r for r in rows if r["market_date"] == today.isoformat()), None)
    report = lp.analyze(rows, symbol=lp.SYMBOL, today=today)
    banner = None
    if report.looks:
        latest = report.looks[-1]
        banner = f"Look {latest.look} reached {latest.reached_on}: {latest.status}"
    return lp.PremarketView(
        watch_only=True, never_trades=lp.WATCH_ONLY_SENTENCE,
        rule_version=pm.RULE_VERSION, rule=pm.rule_params(), as_of=now.isoformat(),
        today=lp._today_view(row, now), report=report, read_error=None,
        look_banner=banner)


def _premarket_payload(state: DashboardState, now: dt.datetime) -> dict[str, Any]:
    """The body of ``GET /api/premarket``. Never raises.

    ``available: false`` with the reason in words when the ledger cannot be read; never
    an empty report, and never a state of ``silent`` that is really "could not look".
    ``recorder_enabled`` is the key's own value: ``True``, ``False``, or ``None`` when it
    cannot be read -- never defaulted, because an unread switch is not a switched-off one.
    """
    from dataclasses import asdict

    from tbot.learning.premarket import WATCH_ONLY_SENTENCE

    raw = (state.config or {}).get("premarket_recorder_enabled")
    base: dict[str, Any] = {
        "available": False, "note": None, "watch_only": True,
        "never_trades": WATCH_ONLY_SENTENCE,
        "recorder_enabled": raw if isinstance(raw, bool) else None,
        "as_of": now.isoformat(),
    }
    ok, built = _ro_read(state, lambda ro: _premarket_view_lock_free(ro, now))
    if not ok:
        base["note"] = built
        return base
    body = _finite_or_none(asdict(built))
    body.update(available=True, note=None, recorder_enabled=base["recorder_enabled"])
    # `warn` is a property of the streak, so `asdict` does not carry it. It is served,
    # not recomputed in the page: the page draws what it is told.
    streak = built.report.process.outage if built.report is not None else None
    if streak is not None:
        body["report"]["process"]["outage"]["warn"] = streak.warn
    return body


# ---- cost alternatives: the nightly shadow ledger, read back ----
#
# UI-2b (docs/audit/research/cost-side-alternatives.md section 5.2). The writer is
# ``scripts/cost_alternatives_report.py``, run by hand once after the 16:05 ET
# close (nothing schedules it); it leaves ``cost_alternatives.json`` in the data
# directory. This is the reader. It reads that one file and nothing else, computes
# nothing the file does not already hold, and recommends nothing: the research's
# own verdict is to keep the single option as the control and gather the sample.

COST_ALTERNATIVES_FILE = "cost_alternatives.json"

_CA_HOLD_KEYS = ("30", "60", "90", "120")


def _last_close_at(now: dt.datetime) -> dt.datetime | None:
    """The most recent regular close at or before ``now``, from the exchange
    calendar. ``None`` if none is found within ten days (unknown, not 'never')."""
    day = market_date(now)
    for _ in range(10):
        session = session_for(day)
        if session is not None and session.close <= now:
            return session.close
        day -= dt.timedelta(days=1)
    return None


def _ca_unproduced(note: str, status: str, path: Path) -> dict[str, Any]:
    return {"available": False, "status": status, "note": note,
            "path": path.name, "structures": None}


def _cost_alternatives_payload(state: DashboardState, now: dt.datetime) -> dict[str, Any]:
    """The body of ``GET /api/cost_alternatives``. Never raises.

    Three honest states besides a good file: ``not_produced`` (no file),
    ``unreadable`` (a file that is not the report's shape) and ``ok``. A missing or
    broken file is never drawn as zeros.
    """
    import json

    from tbot.research import cost_alternatives as ca

    data_dir = (state.config or {}).get("data_dir") or str(Path.home() / ".trading-bot")
    path = Path(str(data_dir)).expanduser() / COST_ALTERNATIVES_FILE
    if not path.exists():
        return _ca_unproduced(
            "no report has been written: scripts/cost_alternatives_report.py writes this file "
            "by hand once after the close, and nothing schedules it", "not_produced", path)
    try:
        doc = json.loads(path.read_text())
    except (OSError, ValueError) as exc:
        return _ca_unproduced(f"the file could not be opened or parsed ({type(exc).__name__})",
                              "unreadable", path)
    summary = doc.get("summary") if isinstance(doc, dict) else None
    structures = summary.get("structures") if isinstance(summary, dict) else None
    if (not isinstance(structures, dict) or doc.get("schema") != ca.SCHEMA_VERSION
            or not all(isinstance(v, dict) for v in structures.values())):
        return _ca_unproduced(
            "the file is not a version-"
            f"{ca.SCHEMA_VERSION} cost-alternatives report", "unreadable", path)

    floor_n, floor_days = ca.GATE_WINDOWS, ca.GATE_SESSIONS

    def label(independent_n: Any, sessions: Any) -> str:
        enough = (isinstance(independent_n, int) and independent_n >= floor_n
                  and isinstance(sessions, int) and sessions >= floor_days)
        return "AT_FLOOR" if enough else "INSUFFICIENT"

    out_structs = []
    for name, block in structures.items():
        real = block.get("real_exit") or {}
        sessions = len(real.get("per_session") or [])
        holds = []
        for key in _CA_HOLD_KEYS:
            h = (block.get("holds") or {}).get(key)
            if not isinstance(h, dict):
                continue
            hsessions = len(h.get("per_session") or [])
            holds.append({
                "minutes": int(key), "n_full_hold": h.get("n_full_hold"),
                "excluded_cut_by_flatten": h.get("excluded_cut_by_flatten"),
                "independent_n": h.get("independent_n"),
                "sessions": hsessions,
                "label": label(h.get("independent_n"), hsessions),
                "mean_pnl_usd": h.get("mean_pnl_usd"),
                "carry": h.get("carry")})
        out_structs.append({
            "name": name,
            "execution": (ca.SINGLE_EXECUTION if name == ca.STRUCTURES[0]
                          else ca.COMBO_EXECUTION),
            "entries": block.get("entries"), "built": block.get("built"),
            "excluded": block.get("excluded") or {},
            "independent_n": real.get("independent_n"), "n": real.get("n"),
            # The report sums an empty list to 0: with nothing priced that is no
            # total at all, and zero would read as a measured break-even.
            "total_usd": (real.get("total_usd") if (real.get("n") or 0) > 0 else None),
            "per_session": real.get("per_session") or [],
            "sessions": sessions,
            "label": label(real.get("independent_n"), sessions),
            "holds": holds})

    generated = _parse_instant(doc.get("generated_at"))
    last_close = _last_close_at(now)
    stale = (generated is None or last_close is None or generated < last_close)
    control = next((s for s in out_structs if s["name"] == ca.STRUCTURES[0]), None)
    return {
        "available": True, "status": "ok", "note": None, "path": path.name,
        "generated_at": generated.isoformat() if generated else None,
        "generated_age_s": (round(max(0.0, (now - generated).total_seconds()), 1)
                            if generated else None),
        "stale": stale,
        "stale_reason": (
            "no report has been produced since the last close (it is written by "
            "hand once after 16:05 ET)" if stale and generated is not None
            else "its time of writing is missing or unreadable" if stale else None),
        "as_of_market_date": doc.get("as_of_market_date"),
        "venue": doc.get("venue"), "source": doc.get("source"),
        "price_basis": doc.get("price_basis"),
        "combo_execution": doc.get("combo_execution") or ca.COMBO_EXECUTION,
        "floors": {"windows": floor_n, "sessions": floor_days},
        "independent_n": summary.get("independent_n"),
        "sessions": control["sessions"] if control else None,
        "label": label(summary.get("independent_n"),
                       control["sessions"] if control else None),
        "structures": out_structs,
        "iv_ratio_statuses": summary.get("iv_ratio_statuses") or {},
        "notes": [str(n) for n in (doc.get("notes") or [])][:12],
    }


# ---- the historical event study: the file the study writes, read back ----
#
# EV-2 (docs/audit/research/event-study-build.md sections 4.4, 4.5). The writer is
# ``scripts/historical_event_study.py`` (once by hand, then nightly through the nightly
# runner); it leaves ``event_study.json`` in the data directory. This is the reader.
# It reads that one file and nothing else, computes nothing the file does not already
# hold, and recommends nothing: "measured; not a recommendation" is the study's own
# sentence and is passed on as written.
#
# What it adds is honesty about the file, never new results:
#   * a missing file is ``not_produced`` and a file that is not the study's shape is
#     ``unreadable``; neither is drawn as a table of zeros;
#   * the file is rewritten ONLY when its inputs change (the nightly run prints
#     "UP TO DATE" and writes nothing otherwise), so its age alone is not staleness.
#     It is called stale when the calendar module has changed since it was written,
#     when it carries no time of writing, or when it is older than the ceiling below;
#   * a cell the study labelled INSUFFICIENT is served with its n and the floor and no
#     number, and a FINDING is only passed on when the study's own pre-registered test
#     says so (n at the floor, Holm-adjusted p under alpha); anything else is demoted,
#     so a file edited or damaged into claiming a finding cannot become one here.

EVENT_STUDY_FILE = "event_study.json"
EVENT_STUDY_MAX_AGE_DAYS = 90
"""The ceiling on a file's age. The study has no measured cadence to take a percentile
of (one writer, and it rewrites only on a change of input), so this is the one thing
that does recur: Tesla's deliveries and earnings are quarterly, and a study older than a
quarter has missed at least one of them. A display ceiling, not a finding."""

_ES_MAX_BYTES = 16 * 1024 * 1024
_ES_LABELS = ("FINDING", "DESCRIPTION", "INSUFFICIENT")
_ES_RESULT_KEYS = frozenset({
    "median", "controls_median", "premium", "interval90", "multiple_of_controls_median",
    "median_signed_bp", "mean_signed_bp", "share", "controls_share", "median_bp",
    "mean_bp", "median_abs_bp", "steps", "settled_at_minute", "settled_interval90",
    "first_at_or_below_minute", "excess"})
"""Result numbers that an INSUFFICIENT cell must not carry: it shows its n and the floor."""
_ES_TEST_NUMBERS = ("z", "raw_p", "adjusted_p", "halves")


def _es_path(state: DashboardState) -> Path:
    data_dir = (state.config or {}).get("data_dir") or str(Path.home() / ".trading-bot")
    return Path(str(data_dir)).expanduser() / EVENT_STUDY_FILE


def _es_unproduced(note: str, status: str, path: Path) -> dict[str, Any]:
    return {"available": False, "status": status, "note": note,
            "path": path.name, "kinds": None}


def _es_int(value: object) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


def _es_num(value: object) -> bool:
    return isinstance(value, int | float) and not isinstance(value, bool) \
        and math.isfinite(value)


def _es_finite(obj: Any) -> Any:
    """The same structure with every non-finite float turned into ``None`` (unknown).

    ``json.loads`` accepts ``NaN`` and ``Infinity``; a response that carried one would
    fail to serialise and the endpoint would answer 500 for a file that merely held a
    bad number. An unknown is not a zero, so it becomes ``None``, never ``0``.
    """
    if isinstance(obj, float):
        return obj if math.isfinite(obj) else None
    if isinstance(obj, dict):
        return {str(k): _es_finite(v) for k, v in obj.items()}
    if isinstance(obj, list):
        return [_es_finite(v) for v in obj]
    return obj


def _es_shape_problem(doc: object, es: Any) -> str | None:
    """Why ``doc`` is not a version-``es.SCHEMA`` event study, or ``None`` if it is."""
    if not isinstance(doc, dict):
        return "the file is not a JSON object"
    if doc.get("schema") != es.SCHEMA or isinstance(doc.get("schema"), bool):
        return f"the file is not a version-{es.SCHEMA} event study"
    if doc.get("provenance") != es.PROVENANCE:
        return ("the file does not carry the provenance line "
                f"'{es.PROVENANCE}', so it is not read as this study")
    params = doc.get("parameters")
    if not isinstance(params, dict) or not _es_int(params.get("sample_floor")) \
            or params["sample_floor"] < 1 or not _es_num(params.get("alpha")):
        return "the file carries no usable sample floor and alpha"
    pre = doc.get("preregistered")
    tests = pre.get("tests") if isinstance(pre, dict) else None
    if not isinstance(tests, list) or not all(isinstance(t, dict) for t in tests):
        return "the file carries no pre-registered family"
    kinds = doc.get("kinds")
    if not isinstance(kinds, dict):
        return "the file carries no kinds"
    for kind in es.KINDS:
        block = kinds.get(kind)
        if not isinstance(block, dict) or not isinstance(block.get("minute_level"), dict) \
                or not isinstance(block.get("counts"), dict):
            return f"the file has no usable block for '{kind}'"
    return None


def _es_demote(cell: dict[str, Any], floor: int) -> None:
    """Take a label that is not earned down to the one the numbers support."""
    n = cell.get("n")
    cell["label"] = "INSUFFICIENT" if (_es_int(n) and n < floor) else "DESCRIPTION"


def _es_strip_if_insufficient(cell: dict[str, Any], floor: int) -> None:
    if cell.get("label") != "INSUFFICIENT":
        return
    for key in [k for k in cell if k in _ES_RESULT_KEYS]:
        del cell[key]
    for key in _ES_TEST_NUMBERS:
        if key in cell:
            cell[key] = None
    cell.setdefault("floor", floor)


def _es_halves_agree(halves: object, half_floor: object) -> bool:
    """Both halves of the events, split at the median date, at their own floor and with
    the same sign: the last condition of a finding, re-read from what the file holds."""
    if not isinstance(halves, list) or len(halves) < 2 \
            or not all(isinstance(h, dict) for h in halves):
        return False
    signs = {h.get("sign") for h in halves}
    if len(signs) != 1 or not signs <= {1, -1}:
        return False
    return not _es_int(half_floor) or all(_es_int(h.get("n")) and h["n"] >= half_floor
                                          for h in halves)


def _es_guard_labels(doc: dict[str, Any]) -> None:
    """Enforce, in place, that no label claims more than the study's own test earned.

    A FINDING stands only for a pre-registered test whose entry says FINDING with n at
    the floor and a Holm-adjusted p under alpha. Every other FINDING is demoted, an
    unknown label is called UNLABELLED, and an INSUFFICIENT cell loses any number.
    """
    floor, alpha = doc["parameters"]["sample_floor"], doc["parameters"]["alpha"]
    half_floor = doc["parameters"].get("half_floor")
    earned: set[object] = set()
    for test in doc["preregistered"]["tests"]:
        if test.get("label") == "FINDING":
            adjusted, n = test.get("adjusted_p"), test.get("n")
            if _es_num(adjusted) and adjusted < alpha and _es_int(n) and n >= floor \
                    and _es_halves_agree(test.get("halves"), half_floor):
                earned.add(test.get("id"))
                continue
            _es_demote(test, floor)
        elif test.get("label") not in _ES_LABELS:
            test["label"] = "UNLABELLED"
        _es_strip_if_insufficient(test, floor)

    def walk(node: Any) -> None:
        if isinstance(node, dict):
            if "label" in node and "n" in node:
                label = node.get("label")
                if label == "FINDING" and node.get("preregistered") not in earned:
                    _es_demote(node, floor)
                elif label not in _ES_LABELS:
                    node["label"] = "UNLABELLED"
                _es_strip_if_insufficient(node, floor)
            for value in node.values():
                walk(value)
        elif isinstance(node, list):
            for value in node:
                walk(value)

    walk(doc["kinds"])


def _event_study_read(state: DashboardState) -> tuple[str, dict[str, Any] | None, str | None, Path]:
    """``(status, document, note, path)``: the study's file as it stands. Never raises.

    ``status`` is ``not_produced`` (no file), ``unreadable`` (a file that is not this
    study's shape) or ``ok``, in which case the document has been scrubbed of
    non-finite numbers and its labels checked against the tests that earned them.
    """
    import json

    from tbot.research import event_study as es

    path = _es_path(state)
    try:
        if not path.exists():
            return ("not_produced", None,
                    "no study has been written: scripts/historical_event_study.py writes this "
                    "file (by hand once, then nightly through the nightly runner)", path)
        if path.stat().st_size > _ES_MAX_BYTES:
            return "unreadable", None, "the file is larger than any study the writer makes", path
        raw = json.loads(path.read_text())
    except (OSError, ValueError, RecursionError) as exc:
        return ("unreadable", None,
                f"the file could not be opened or parsed ({type(exc).__name__})", path)
    problem = _es_shape_problem(raw, es)
    if problem is not None:
        return "unreadable", None, problem, path
    doc = _es_finite(raw)
    _es_guard_labels(doc)
    return "ok", doc, None, path


def _es_age_text(seconds: float) -> str:
    days, rest = divmod(max(0.0, seconds), 86400.0)
    if days >= 1:
        return f"{int(days)} day{'' if int(days) == 1 else 's'}"
    hours = rest / 3600.0
    return f"{hours:.0f} h" if hours >= 1 else f"{rest / 60.0:.0f} min"


def _es_freshness(doc: dict[str, Any], now: dt.datetime) -> dict[str, Any]:
    """The file's age and whether it is current, with every reason it is not."""
    from tbot.research import event_calendar as cal

    reasons: list[str] = []
    written = _parse_instant(doc.get("as_of"))
    age_s = None
    if written is None:
        reasons.append("its time of writing is missing or unreadable")
    else:
        age_s = (now - written).total_seconds()
        if age_s < -300:
            reasons.append("its time of writing is in the future")
        elif age_s > EVENT_STUDY_MAX_AGE_DAYS * 86400:
            reasons.append(f"it is {_es_age_text(age_s)} old, past the "
                           f"{EVENT_STUDY_MAX_AGE_DAYS}-day ceiling (a quarter: Tesla's "
                           "deliveries and earnings are quarterly)")
    recorded = ((doc.get("inputs") or {}).get("calendar") or {}).get("digest")
    if not isinstance(recorded, str) or not recorded:
        reasons.append("it records no calendar fingerprint, so whether the calendar has "
                       "changed since cannot be checked")
    else:
        try:
            current = cal.calendar_digest()
        except Exception:                               # an unreadable calendar is unknown
            current = None
        if current is None:
            reasons.append("the current calendar could not be fingerprinted to compare")
        elif current != recorded:
            reasons.append("the event calendar has changed since the study was written")
    return {"as_of": written.astimezone(ET).isoformat() if written else None,
            "as_of_age_s": round(max(0.0, age_s), 1) if age_s is not None else None,
            "stale": bool(reasons), "stale_reasons": reasons}


def _event_study_payload(state: DashboardState, now: dt.datetime) -> dict[str, Any]:
    """The body of ``GET /api/event_study``. Never raises.

    Three honest states besides a good file: ``not_produced``, ``unreadable`` and ``ok``.
    """
    status, doc, note, path = _event_study_read(state)
    if doc is None:
        return _es_unproduced(note or "the study could not be read", status, path)
    inputs = doc.get("inputs") if isinstance(doc.get("inputs"), dict) else {}
    # The inputs and the calendar block are passed on whole, not rebuilt key by key: a
    # rebuilt block dropped ``q3_2026_earnings_date_verified_at_source`` (the file says
    # False) and the page answered "unknown", a softer answer than the study gave. A field
    # the writer adds under either then reaches the page without anyone remembering to copy
    # it. The defaults below only fill what the file does not hold.
    calendar = inputs.get("calendar") if isinstance(inputs.get("calendar"), dict) else {}
    params = doc["parameters"]
    return {
        "available": True, "status": "ok", "note": None, "path": path.name,
        **_es_freshness(doc, now),
        "cadence": {
            "rule": ("the study is rewritten only when its inputs change (the calendar, the "
                     "tape slices, the study's code or the bot's own windows); on any other "
                     "night the nightly run says UP TO DATE and writes nothing, so a file "
                     "that is days old can be current"),
            "max_age_days": EVENT_STUDY_MAX_AGE_DAYS},
        "provenance": doc["provenance"],
        "not_a_recommendation": doc.get("not_a_recommendation"),
        "parameters": params,
        "tape": doc.get("tape") if isinstance(doc.get("tape"), dict) else {},
        "inputs": {
            **inputs,
            "tape_slices": inputs.get("tape_slices") or [],
            "calendar": {
                **calendar,
                "source_hosts_and_robots_verdicts":
                    calendar.get("source_hosts_and_robots_verdicts") or {}}},
        "reconciliation_with_1_october_study":
            doc.get("reconciliation_with_1_october_study") or [],
        "preregistered": doc["preregistered"],
        "kinds": doc["kinds"],
    }


def _event_study_feature_row(state: DashboardState, today: str) -> tuple[str, str | None, str]:
    """The Feature-status row for the study, read off its file (never typed).

    Present and how old, or not produced yet; unreadable is DOWN and a file that is not
    current is DOWN too, with the reason first, so a stale study cannot read LIVE.
    """
    try:
        status, doc, note, path = _event_study_read(state)
        if doc is None:
            if status == "not_produced":
                return ("BUILDING", today,
                        f"built and tested, not produced yet: {path.name} is not in the data "
                        "directory. scripts/historical_event_study.py writes it (once by "
                        "hand, then nightly); the Learning tab reads it. Nothing in this "
                        "process runs the study")
            return DOWN, today, f"{path.name} is on disk and could not be used: {note}"
        fresh = _es_freshness(doc, dt.datetime.now(dt.UTC))
        tests = doc["preregistered"]["tests"]
        counts = {label: sum(1 for t in tests if t.get("label") == label)
                  for label in _ES_LABELS}
        age = fresh["as_of_age_s"]
        when = _parse_instant(fresh["as_of"])
        written = (f"{path.name} written "
                   f"{f'{when:%Y-%m-%d %H:%M} ET' if when else 'at an unknown time'} ("
                   f"{_es_age_text(age) if age is not None else 'age unknown'} ago)")
        family = (f"pre-registered family of {len(tests)}: {counts['FINDING']} FINDING, "
                  f"{counts['DESCRIPTION']} DESCRIPTION, {counts['INSUFFICIENT']} "
                  "INSUFFICIENT; measured, not a recommendation")
        if fresh["stale"]:
            return (DOWN, today,
                    f"NOT CURRENT: {'; '.join(fresh['stale_reasons'])}. {written}; {family}")
        return ("LIVE", today,
                f"{written}; {family}. Read by the Learning tab; rewritten only when its "
                "inputs change")
    except Exception as exc:                                    # a registry row never raises
        log.exception("event study feature row not readable")
        return DOWN, today, f"the study's file could not be read: {type(exc).__name__}"


# ---- LLM council: the nightly parameter-tuning review, read back ----
#
# A parallel build (not necessarily merged into this worktree yet) writes
# ``llm_council_board.json`` in the data directory after a nightly OpenRouter
# panel (3-4 models) reviews each parameter-tuning proposal
# (``tbot.learning.parameter_tuner``, CLAUDE.md section 5, TRADE-LEARNING-LOOP)
# for a reason the proposer itself cannot see: it never applies a value, only
# proposes one, and this is a second, independent opinion on that proposal --
# itself advisory, never a gate and never a write path to any setting. This is
# the reader. It reads that one file and nothing else, decides nothing and
# recommends nothing: the verdict shown is the panel's own, exactly as
# written.
#
# Built against the schema the task sketch handed to this reader -- this
# worktree carries no ``src/tbot/llm/param_council_board.py`` yet (checked:
# no commit on any local ref ever touched a path matching ``*council*``), so
# the shape below could not be confirmed against a real writer. Validation is
# therefore deliberately loose (a dict with an ``entries`` list) rather than
# pinned to an exact schema version the way ``_event_study_read`` pins
# ``ca.SCHEMA_VERSION``: a real writer landing with a slightly different but
# still-sane shape should still render, not go ``unreadable`` on a guess.

LLM_COUNCIL_BOARD_FILE = "llm_council_board.json"


def _llm_council_unavailable(note: str, status: str, path: Path) -> dict[str, Any]:
    return {"available": False, "status": status, "note": note,
            "path": path.name, "written_at": None, "entries": None}


def _llm_council_pct_of_range(key: object, current: object, proposed: object) -> float | None:
    """How big the proposed nudge is, as a share of the key's own bounds.

    ``None`` -- never 0 -- when the key is unknown or either value is not a
    number: CLAUDE.md section 2, unknown is not zero.
    """
    if (not isinstance(key, str) or isinstance(current, bool) or isinstance(proposed, bool)
            or not isinstance(current, (int, float)) or not isinstance(proposed, (int, float))):
        return None
    try:
        from tbot.storage.config_table import BOUNDS
    except Exception:
        return None
    bound = BOUNDS.get(key)
    if not bound:
        return None
    lo, hi = bound
    span = hi - lo
    if not span:
        return None
    return round((float(proposed) - float(current)) / span * 100.0, 2)


def _llm_council_direction(current: object, proposed: object) -> str | None:
    if (isinstance(current, bool) or isinstance(proposed, bool)
            or not isinstance(current, (int, float)) or not isinstance(proposed, (int, float))):
        return None
    if proposed > current:
        return "up"
    if proposed < current:
        return "down"
    return "unchanged"


def _llm_council_people(raw: object) -> list[dict[str, Any]]:
    """Every dict in a list, everything else dropped rather than guessed."""
    if not isinstance(raw, list):
        return []
    return [p for p in raw if isinstance(p, dict)]


def _llm_council_entry(raw: object) -> dict[str, Any] | None:
    """One review row, sanitised. ``None`` (and the row dropped) only when the
    file does not even carry a usable ``review_id`` -- never half a row drawn
    as though it were whole."""
    if not isinstance(raw, dict):
        return None
    review_id = raw.get("review_id")
    if not isinstance(review_id, str) or not review_id:
        return None
    current = raw.get("current_value")
    proposed = raw.get("proposed_value")
    key = raw.get("key")
    return {
        "review_id": review_id,
        "strategy": raw.get("strategy"),
        "key": key,
        "current_value": current,
        "proposed_value": proposed,
        "direction": _llm_council_direction(current, proposed),
        "pct_of_range": _llm_council_pct_of_range(key, current, proposed),
        "proposed_at": raw.get("proposed_at"),
        "verdict": raw.get("verdict"),
        "panel_asked": raw.get("panel_asked"),
        "panel_answered": raw.get("panel_answered"),
        "objections": _llm_council_people(raw.get("objections")),
        "all_answers": _llm_council_people(raw.get("all_answers")),
        "reviewed_at": raw.get("reviewed_at"),
    }


def _llm_council_payload(state: DashboardState, now: dt.datetime) -> dict[str, Any]:
    """The body of ``GET /api/llm_council``. Never raises.

    Reads ``llm_council_board.json`` fresh on every call -- nothing here caches
    it, so a board rewritten between two requests is visible on the very next
    one. Three honest states: ``not_produced`` (no file), ``unreadable`` (a
    file that is not this shape) and ``ok``. A malformed individual row is
    dropped, not drawn as a healthy one with blanks.
    """
    import json

    data_dir = (state.config or {}).get("data_dir") or str(Path.home() / ".trading-bot")
    path = Path(str(data_dir)).expanduser() / LLM_COUNCIL_BOARD_FILE
    if not path.exists():
        return _llm_council_unavailable(
            "no board has been written: the nightly LLM-council review writes this file "
            "after grading the parameter tuner's proposals, and nothing has produced one "
            "on this host yet", "not_produced", path)
    try:
        doc = json.loads(path.read_text())
    except (OSError, ValueError) as exc:
        return _llm_council_unavailable(
            f"the file could not be opened or parsed ({type(exc).__name__})",
            "unreadable", path)
    raw_entries = doc.get("entries") if isinstance(doc, dict) else None
    if not isinstance(raw_entries, list):
        return _llm_council_unavailable(
            "the file is not a council-board document (no 'entries' list)",
            "unreadable", path)
    entries = [row for raw in raw_entries if (row := _llm_council_entry(raw)) is not None]
    written_at = doc.get("written_at") if isinstance(doc.get("written_at"), str) else None
    written = _parse_instant(written_at) if written_at else None
    return {
        "available": True, "status": "ok", "note": None, "path": path.name,
        "schema": doc.get("schema"),
        "written_at": written_at,
        "written_age_s": (round(max(0.0, (now - written).total_seconds()), 1)
                          if written else None),
        "count": len(entries),
        "skipped": len(raw_entries) - len(entries),
        "entries": entries,
    }


# ---- daily review: the once-a-day, end-of-session per-strategy read-back ----
#
# ``tbot.llm.daily_review_board`` writes ``llm_daily_review_board.json`` in the data
# directory once a trading day, after that day's own close: for each real strategy
# (opening_drive, macd_rsi, long_term), a redacted summary of that day
# and a small free-model panel's closed read on it, logged only -- nothing here is
# applied to any setting. This is the reader, following the exact same tolerant,
# never-raise, "read fresh on every call" pattern ``_llm_council_payload`` already
# uses for the parameter-tuning council's own board a few hundred lines above.

DAILY_REVIEW_BOARD_FILE = "llm_daily_review_board.json"


def _daily_review_unavailable(note: str, status: str) -> dict[str, Any]:
    return {"available": False, "status": status, "note": note, "written_at": None,
            "days": None, "tokens": None}


def _daily_review_answer(raw: object) -> dict[str, Any] | None:
    if not isinstance(raw, dict):
        return None
    model_id = raw.get("model_id")
    if not isinstance(model_id, str) or not model_id:
        return None
    return {"model_id": model_id, "verdict": raw.get("verdict"),
            "category": raw.get("category"), "severity": raw.get("severity"),
            "reason": raw.get("reason")}


def _daily_review_question(raw: object) -> dict[str, Any]:
    if not isinstance(raw, dict):
        return {"asked": False, "verdict": None, "panel_asked": 0, "panel_answered": 0,
                "all_answers": []}
    answers_raw = raw.get("all_answers")
    answers = ([a for a in (_daily_review_answer(r) for r in answers_raw) if a is not None]
              if isinstance(answers_raw, list) else [])
    return {
        "asked": bool(raw.get("asked")),
        "verdict": raw.get("verdict"),
        "panel_asked": raw.get("panel_asked") if isinstance(raw.get("panel_asked"), int) else 0,
        "panel_answered": (raw.get("panel_answered")
                           if isinstance(raw.get("panel_answered"), int) else len(answers)),
        "all_answers": answers,
    }


def _daily_review_strategy_row(raw: object) -> dict[str, Any] | None:
    if not isinstance(raw, dict):
        return None
    strategy = raw.get("strategy")
    if not isinstance(strategy, str) or not strategy:
        return None
    return {
        "strategy": strategy,
        "trades_today": (raw.get("trades_today")
                         if isinstance(raw.get("trades_today"), int) else None),
        "trades_question": _daily_review_question(raw.get("trades_question")),
        "funnel_question": _daily_review_question(raw.get("funnel_question")),
    }


def _daily_review_day(raw: object) -> dict[str, Any] | None:
    """One day entry, sanitised, or ``None`` when it does not even carry a usable
    ``market_date`` -- never half a day drawn as though it were whole."""
    if not isinstance(raw, dict):
        return None
    market_date = raw.get("market_date")
    if not isinstance(market_date, str) or not market_date:
        return None
    strategies_raw = raw.get("strategies")
    strategies = ([s for s in (_daily_review_strategy_row(r) for r in strategies_raw)
                  if s is not None] if isinstance(strategies_raw, list) else [])
    tokens = raw.get("tokens") if isinstance(raw.get("tokens"), dict) else {}
    in_tok = tokens.get("input_tokens")
    out_tok = tokens.get("output_tokens")
    calls = tokens.get("calls")
    return {
        "market_date": market_date,
        "reviewed_at": raw.get("reviewed_at"),
        "strategies": strategies,
        "tokens": {
            "input_tokens": in_tok if isinstance(in_tok, int) else None,
            "output_tokens": out_tok if isinstance(out_tok, int) else None,
            "calls": calls if isinstance(calls, int) else None,
        },
    }


def _daily_review_day_token_total(days: list, market_date_iso: str) -> tuple[int, int] | None:
    """Mirrors ``tbot.llm.daily_review_board.day_token_total`` exactly (same reading:
    ``None``, never ``(0, 0)``, for a day with no entry or a malformed token block) --
    a mirror, not an import, for the same reason the LLM-council reader above builds
    its own board-shape reading rather than importing ``tbot.llm.param_council_board``:
    ``tests/test_model_layer_import_boundary.py``'s own ``ALLOWED_IMPORTERS`` permits
    ``tbot.web.api`` to take only ``tbot.agents.panel`` from the model layer, never any
    ``tbot.llm`` module."""
    for entry in days:
        if not isinstance(entry, dict) or entry.get("market_date") != market_date_iso:
            continue
        tokens = entry.get("tokens")
        if not isinstance(tokens, dict):
            return None
        in_tok, out_tok = tokens.get("input_tokens"), tokens.get("output_tokens")
        if isinstance(in_tok, int) and isinstance(out_tok, int):
            return in_tok, out_tok
        return None
    return None


def _daily_review_rolling_token_total(days: list, *, as_of_iso: str,
                                      trading_days: int = 7) -> tuple[int, int]:
    """Mirrors ``tbot.llm.daily_review_board.rolling_token_total`` exactly, for the
    same reason :func:`_daily_review_day_token_total` is a mirror and not an import."""
    eligible = [d for d in days if isinstance(d, dict) and isinstance(d.get("market_date"), str)
               and d["market_date"] <= as_of_iso]
    eligible.sort(key=lambda d: d["market_date"])
    window = eligible[-trading_days:] if trading_days > 0 else eligible
    total_in = total_out = 0
    for entry in window:
        tokens = entry.get("tokens")
        if not isinstance(tokens, dict):
            continue
        in_tok, out_tok = tokens.get("input_tokens"), tokens.get("output_tokens")
        if isinstance(in_tok, int):
            total_in += in_tok
        if isinstance(out_tok, int):
            total_out += out_tok
    return total_in, total_out


def _daily_review_payload(state: DashboardState, now: dt.datetime) -> dict[str, Any]:
    """The body of ``GET /api/daily_review``. Never raises.

    Reads ``llm_daily_review_board.json`` fresh on every call -- nothing here caches
    it. Three honest states: ``not_produced`` (no file), ``unreadable`` (a file that
    is not this shape) and ``ok``. A malformed individual day is dropped, not drawn
    as a healthy one with blanks. ``tokens`` surfaces today's and the trailing week's
    running total (the operator's own instruction, 9 Nov 2026: "keep a track of the
    tokens... use that less number"), computed by
    :func:`_daily_review_day_token_total`/:func:`_daily_review_rolling_token_total`
    (mirrors of ``tbot.llm.daily_review_board``'s own functions -- see their
    docstrings for why this reader cannot import that module directly).
    """
    import json

    data_dir = (state.config or {}).get("data_dir") or str(Path.home() / ".trading-bot")
    path = Path(str(data_dir)).expanduser() / DAILY_REVIEW_BOARD_FILE
    if not path.exists():
        return _daily_review_unavailable(
            "no board has been written: the daily review writes this file once a "
            "trading day, after that day's own close, and nothing has produced one "
            "on this host yet", "not_produced")
    try:
        doc = json.loads(path.read_text())
    except (OSError, ValueError) as exc:
        return _daily_review_unavailable(
            f"the file could not be opened or parsed ({type(exc).__name__})", "unreadable")
    raw_days = doc.get("days") if isinstance(doc, dict) else None
    if not isinstance(raw_days, list):
        return _daily_review_unavailable(
            "the file is not a daily-review-board document (no 'days' list)", "unreadable")
    days = [row for raw in raw_days if (row := _daily_review_day(raw)) is not None]
    written_at = doc.get("written_at") if isinstance(doc.get("written_at"), str) else None
    written = _parse_instant(written_at) if written_at else None
    today_iso = market_date(now).isoformat()
    today_tokens = _daily_review_day_token_total(raw_days, today_iso)
    week_in, week_out = _daily_review_rolling_token_total(raw_days, as_of_iso=today_iso)
    return {
        "available": True, "status": "ok", "note": None, "path": path.name,
        "schema": doc.get("schema"),
        "written_at": written_at,
        "written_age_s": (round(max(0.0, (now - written).total_seconds()), 1)
                          if written else None),
        "count": len(days),
        "skipped": len(raw_days) - len(days),
        "days": days,
        "tokens": {
            "today_input_tokens": today_tokens[0] if today_tokens else None,
            "today_output_tokens": today_tokens[1] if today_tokens else None,
            "trailing_7_day_input_tokens": week_in,
            "trailing_7_day_output_tokens": week_out,
        },
    }


# ---- llm console: the per-strategy, per-day merge (LLM-CONSOLE, 13 Nov 2026) ----
#
# Ties together what the two readers just above already read (the daily-review board and
# the council board), a new hand-rolled read of the day-chained discussion board
# (``tbot.llm.daily_review_discussion_board``, off limits to import here for the exact
# reason ``_daily_review_day_token_total``'s own docstring states -- the model-layer import
# boundary covers every module outside ``tbot.llm``, this sibling view included, not only
# ``tbot.web.api``), the daily-review gate state file, and the parameter tuner's live
# proposals/demotion verdict plus shadow auto-promotion's history (both under
# ``tbot.learning``, never the model layer, so these import freely, exactly like
# ``/api/parameter_proposals``/``/api/shadow_auto_promotions`` a few hundred lines below).
#
# Deliberately out of scope for this first cut (stated, not silently missing -- see the
# module docstring at the top of ``tests/test_llm_console_endpoint.py``): a zero-trade
# day's labelled reason (quiet/refused/outage) and the tuner's own 20-trade propose-floor
# progress count both need ``tbot.llm.daily_review_inputs.ReviewInputsDoor``-level reads,
# which this reader cannot reach.

DAILY_REVIEW_DISCUSSION_BOARD_FILE = "llm_daily_discussion_board.json"
DAILY_REVIEW_GATE_STATE_FILE = "daily_review_nightly.json"
LLM_CONSOLE_STRATEGIES: tuple[str, ...] = ("opening_drive", "macd_rsi", "long_term", "signal_desk")

# Mirrors ``tbot.llm.shadow.MAX_DAILY_REVIEW_ATTEMPTS`` exactly -- a literal copy, not an
# import, the same convention ``_daily_review_day_token_total`` already uses for that
# module's token-rollup logic.
_LLM_CONSOLE_MAX_REVIEW_ATTEMPTS = 3
# Mirrors ``tbot.llm.daily_review_discussion.PRIOR_NOTE_MAX_CHARS`` exactly, same reason.
_LLM_CONSOLE_PRIOR_NOTE_MAX_CHARS = 400


def _llm_console_discussion_reply(raw: object) -> dict[str, Any] | None:
    if not isinstance(raw, dict):
        return None
    model_id = raw.get("model_id")
    text = raw.get("text")
    if not isinstance(model_id, str) or not model_id or not isinstance(text, str):
        return None
    return {"model_id": model_id, "text": text}


def _llm_console_discussion_strategy_row(raw: object) -> dict[str, Any] | None:
    if not isinstance(raw, dict):
        return None
    strategy = raw.get("strategy")
    if not isinstance(strategy, str) or not strategy:
        return None
    replies_raw = raw.get("replies")
    replies = ([r for r in (_llm_console_discussion_reply(x) for x in replies_raw)
               if r is not None] if isinstance(replies_raw, list) else [])
    return {"strategy": strategy, "replies": replies}


def _llm_console_discussion_days(path: Path) -> list[dict[str, Any]]:
    """Every day entry in the discussion board, sanitised -- mirrors ``_daily_review_payload``'s
    own tolerant reading (missing/unreadable/malformed all become ``[]``, never an exception),
    for the sibling board this reader cannot import directly (see the module comment above)."""
    import json

    try:
        doc = json.loads(path.read_text())
    except (OSError, ValueError):
        return []
    if not isinstance(doc, dict) or doc.get("schema") != 1:
        return []
    raw_days = doc.get("days")
    if not isinstance(raw_days, list):
        return []
    out: list[dict[str, Any]] = []
    for raw in raw_days:
        if not isinstance(raw, dict):
            continue
        day_iso = raw.get("market_date")
        if not isinstance(day_iso, str) or not day_iso:
            continue
        rows_raw = raw.get("strategies")
        rows = ([r for r in (_llm_console_discussion_strategy_row(x) for x in rows_raw)
                if r is not None] if isinstance(rows_raw, list) else [])
        out.append({"market_date": day_iso, "strategies": rows})
    return out


def _llm_console_prior_note(days: list[dict[str, Any]], strategy: str, *, before: str) -> str | None:
    """Mirrors ``daily_review_discussion_board.prior_note_for`` exactly: the first reply's own
    text from the most recent day strictly before ``before`` that discussed ``strategy`` at
    all, capped, or ``None`` when no such day exists -- never a guessed or synthesised note."""
    candidates = [d for d in days if d["market_date"] < before]
    candidates.sort(key=lambda d: d["market_date"], reverse=True)
    for entry in candidates:
        for row in entry["strategies"]:
            if row["strategy"] != strategy:
                continue
            if row["replies"]:
                return row["replies"][0]["text"][:_LLM_CONSOLE_PRIOR_NOTE_MAX_CHARS]
    return None


def _llm_console_review_gate(path: Path, *, today: dt.date, now: dt.datetime) -> dict[str, Any]:
    """The daily-review gate's own state for ``today``, classified into one step.

    ``before_close``: today's session has not closed yet (or today is not a trading day at
    all). ``pending``: past close, no real attempt recorded yet for today. ``retrying``: a
    real attempt failed and more are still allowed. ``failed_out``: every allowed attempt
    failed. ``done``: the most recent recorded attempt for today succeeded. Read fresh on
    every call, the same posture every other panel in this file already takes.
    """
    import json

    session = session_for(today)
    try:
        doc = json.loads(path.read_text())
    except (OSError, ValueError):
        doc = None
    status = attempts = last_error = None
    if isinstance(doc, dict) and doc.get("last_review_date") == today.isoformat():
        raw_status = doc.get("status")
        raw_attempts = doc.get("attempts")
        if raw_status is None:
            # The pre-CONSOLE-RELIABILITY shape: writing this file at all meant done, on the
            # first and only attempt -- read back as exactly that, not a guess.
            status, attempts = "ok", 1
        elif raw_status in ("ok", "failed") and isinstance(raw_attempts, int) \
                and not isinstance(raw_attempts, bool) and raw_attempts >= 1:
            status, attempts = raw_status, raw_attempts
            raw_last_error = doc.get("last_error")
            last_error = raw_last_error if isinstance(raw_last_error, str) else None
    if status == "ok":
        step = "done"
    elif status == "failed":
        step = "failed_out" if attempts >= _LLM_CONSOLE_MAX_REVIEW_ATTEMPTS else "retrying"
    elif session is None or now < session.close:
        step = "before_close"
    else:
        step = "pending"
    return {"market_date": today.isoformat(), "step": step, "attempts": attempts,
            "last_error": last_error}


LLM_CONSOLE_HISTORY_FILE = "llm_console_history.json"
"""Mirrors ``tbot.llm.console_history.FILENAME``'s own value exactly, duplicated
rather than imported -- this reader may not import anything under ``tbot.llm``
(``tests/test_model_layer_import_boundary.py`` permits ``tbot.web.api`` only
``tbot.agents.panel`` from the model layer), the same reason ``LLM_COUNCIL_BOARD_FILE``/
``DAILY_REVIEW_BOARD_FILE`` above are plain filename constants, each read back with
their own small, independent JSON parse rather than the writer's own module."""


def _llm_console_history_days(path: Path) -> list[dict]:
    """``tbot.llm.console_history.read_history``'s own contract, reimplemented here
    for the same import-boundary reason every other LLM board reader in this file
    already duplicates its writer's read logic rather than importing it. Never
    raises; malformed, missing, or wrong-schema reads as ``[]``."""
    import json

    try:
        doc = json.loads(path.read_text())
    except (OSError, ValueError):
        return []
    if not isinstance(doc, dict) or doc.get("schema") != 1:
        return []
    days = doc.get("days")
    if not isinstance(days, list) or not all(isinstance(d, dict) for d in days):
        return []
    return days


def _llm_console_history(data_dir: str | Path, today: dt.date, *,
                         trading_days_back: int = 14,
                         review_dates: Collection[str] = (),
                         council_dates: Collection[str] = ()) -> list[dict[str, Any]]:
    """The last ``trading_days_back`` real trading dates ending at ``today``, newest
    first, each carrying both gates' own status for that day -- ``"ok"``, ``"failed"``,
    or ``"no_data"`` when a real trading day has no recorded entry/field at all.

    LLM-CONSOLE-HISTORY (15 Nov 2026): neither gate file ever kept more than "today"'s
    own state -- confirmed live, the daily-review gate claimed success through
    2026-11-13 while the board had no new day since 2026-11-09, with nothing anywhere
    to catch the divergence. This reduces the durable log
    :mod:`tbot.llm.console_history` writes into exactly that missing view. Walks
    backward via :func:`tbot.market_calendar.is_trading_day` -- never a naive weekday
    check, so a real exchange holiday is skipped exactly like a weekend, never shown
    as a gap.

    **P-12 (UI-N16, 21 Nov 2026): the same fact from the same source.** The log was the only source, so a day it
    never recorded read "no_data" while the Daily review and Console tables, which read the BOARDS, showed four
    reviewed rows for it. ``review_dates`` (the market dates of the daily review board's days that carry a strategy
    row) and ``council_dates`` (the Eastern dates the council board's entries were reviewed on) are what those
    tables read: a day with NO recorded status falls back to ``"ok"`` and the row says so
    (``daily_review_from_board`` / ``council_from_board``, present only then). A status the log DID record,
    ``"failed"`` included, is never overridden by a board. With neither given the rows are exactly as before.
    """
    by_date = {d["market_date"]: d for d in
              _llm_console_history_days(Path(data_dir).expanduser() / LLM_CONSOLE_HISTORY_FILE)}
    dates: list[dt.date] = []
    cursor = today
    while len(dates) < trading_days_back:
        if is_trading_day(cursor):
            dates.append(cursor)
        cursor -= dt.timedelta(days=1)
    out = []
    for d in dates:
        iso = d.isoformat()
        logged = by_date.get(iso) or {}
        row: dict[str, Any] = {"market_date": iso,
                               "daily_review_status": logged.get("daily_review_status") or "no_data",
                               "council_status": logged.get("council_status") or "no_data"}
        for status_key, board_dates, flag in (("daily_review_status", review_dates, "daily_review_from_board"),
                                              ("council_status", council_dates, "council_from_board")):
            if row[status_key] == "no_data" and iso in board_dates:
                row[status_key] = "ok"
                row[flag] = True
        out.append(row)
    return out


def _llm_console_payload(state: DashboardState, now: dt.datetime) -> dict[str, Any]:
    """The body of ``GET /api/llm_console``. Never raises.

    Groups the daily review + discussion boards, the tuner's live proposals and demotion
    verdict, and shadow auto-promotion's history by strategy, each strategy's own days newest
    first. An auto-promotion is attached to the day its own ``applied_at`` falls on (Eastern
    market date); a proposal has no per-day history of its own (``strategy_parameter_proposal``
    keeps only the one live row per key) and is shown at the strategy level instead, exactly
    as ``/api/parameter_proposals`` already shows it, never forced into an artificial day.

    Each proposal row also carries ``council_verdict`` (LLM-CONSOLE Feature 7, 14 Nov 2026):
    the council board's own verdict for that EXACT ``(strategy, key, current_value,
    proposed_value)``, or ``None`` when no matching review exists -- a stale council entry
    left over from a different pairing is never shown as backing the proposal on screen now.
    This is the display-time gate Feature 7's Apply/Reject button reads: a proposal with no
    real council reasoning on record renders with no button, never a guess.
    """
    import json

    if state.conn is None:
        return {"available": False, "note": "no ledger attached"}
    from tbot.learning.parameter_tuner import demotion_verdict, proposal_rows
    from tbot.shadow_learning.learning.shadow_auto_promotion import auto_promotion_rows

    data_dir = (state.config or {}).get("data_dir") or str(Path.home() / ".trading-bot")
    base = Path(str(data_dir)).expanduser()

    council_doc: dict | None = None
    try:
        council_doc = json.loads((base / LLM_COUNCIL_BOARD_FILE).read_text())
    except (OSError, ValueError):
        council_doc = None
    raw_council_entries = (
        (council_doc.get("entries") if isinstance(council_doc, dict) else None) or [])
    council_entries = [row for raw in raw_council_entries
                      if (row := _llm_council_entry(raw)) is not None]

    def _numbers_match(a: Any, b: Any) -> bool:
        try:
            return math.isclose(float(a), float(b), rel_tol=1e-9, abs_tol=1e-9)
        except (TypeError, ValueError):
            return False

    def _council_verdict(strategy: str, key: str, current_value: Any,
                         proposed_value: Any) -> str | None:
        for entry in council_entries:
            if (entry.get("strategy") == strategy and entry.get("key") == key
                    and _numbers_match(entry.get("current_value"), current_value)
                    and _numbers_match(entry.get("proposed_value"), proposed_value)):
                return entry.get("verdict")
        return None

    review_doc: dict | None = None
    try:
        review_doc = json.loads((base / DAILY_REVIEW_BOARD_FILE).read_text())
    except (OSError, ValueError):
        review_doc = None
    raw_review_days = (review_doc.get("days") if isinstance(review_doc, dict) else None) or []
    review_days = [row for raw in raw_review_days if (row := _daily_review_day(raw)) is not None]
    discussion_days = _llm_console_discussion_days(base / DAILY_REVIEW_DISCUSSION_BOARD_FILE)
    today = market_date(now)
    gate = _llm_console_review_gate(base / DAILY_REVIEW_GATE_STATE_FILE, today=today, now=now)

    def read(ro) -> dict[str, Any]:
        proposals_by_strategy: dict[str, list[dict]] = {s: [] for s in LLM_CONSOLE_STRATEGIES}
        for row in proposal_rows(ro):
            d = dict(row)
            if d.get("strategy") in proposals_by_strategy:
                d["council_verdict"] = _council_verdict(
                    d.get("strategy"), d.get("key"), d.get("current_value"),
                    d.get("proposed_value"))
                proposals_by_strategy[d["strategy"]].append(d)
        demotions: dict[str, dict[str, Any]] = {}
        for strategy in LLM_CONSOLE_STRATEGIES:
            verdict, reasons, n = demotion_verdict(ro, strategy)
            demotions[strategy] = {"verdict": verdict.value, "reasons": list(reasons),
                                   "independent_n": n}
        promotions_by_strategy: dict[str, list[dict]] = {s: [] for s in LLM_CONSOLE_STRATEGIES}
        for row in auto_promotion_rows(ro):
            d = dict(row)
            if d.get("strategy") in promotions_by_strategy:
                promotions_by_strategy[d["strategy"]].append(d)
        return {"proposals": proposals_by_strategy, "demotions": demotions,
                "auto_promotions": promotions_by_strategy}

    ok, result = _ro_read(state, read)
    if not ok:
        return {"available": False, "note": result}

    strategies: dict[str, Any] = {}
    for strategy in LLM_CONSOLE_STRATEGIES:
        days_by_date: dict[str, dict[str, Any]] = {}
        for day in review_days:
            for row in day["strategies"]:
                if row["strategy"] != strategy:
                    continue
                entry = days_by_date.setdefault(day["market_date"], {
                    "market_date": day["market_date"], "trades_today": row["trades_today"],
                    "review": None, "discussion": None, "auto_promotions": []})
                entry["review"] = {"trades_question": row["trades_question"],
                                   "funnel_question": row["funnel_question"]}
        for day in discussion_days:
            for row in day["strategies"]:
                if row["strategy"] != strategy:
                    continue
                entry = days_by_date.setdefault(day["market_date"], {
                    "market_date": day["market_date"], "trades_today": None,
                    "review": None, "discussion": None, "auto_promotions": []})
                entry["discussion"] = {
                    "replies": row["replies"],
                    "prior_note": _llm_console_prior_note(discussion_days, strategy,
                                                          before=day["market_date"])}
        for row in result["auto_promotions"].get(strategy, []):
            applied = _parse_instant(row.get("applied_at"))
            if applied is None:
                continue
            day_iso = market_date(applied).isoformat()
            entry = days_by_date.setdefault(day_iso, {
                "market_date": day_iso, "trades_today": None, "review": None,
                "discussion": None, "auto_promotions": []})
            entry["auto_promotions"].append(row)
        days = sorted(days_by_date.values(), key=lambda d: d["market_date"], reverse=True)
        strategies[strategy] = {
            "days": days,
            "proposals": result["proposals"].get(strategy, []),
            "demotion": result["demotions"].get(strategy),
            "auto_promotions": result["auto_promotions"].get(strategy, []),
        }

    # P-12: the dates the other two tables read (the review board's days with a strategy row; the council board's
    # entries by the Eastern date they were reviewed on, never the UTC date).
    council_dates = set()
    for entry in council_entries:
        reviewed = _parse_instant(entry.get("reviewed_at"))
        if reviewed is not None:
            council_dates.add(market_date(reviewed).isoformat())
    history = _llm_console_history(
        base, today, review_dates={d["market_date"] for d in review_days if d["strategies"]},
        council_dates=council_dates)
    return {"available": True, "gate": gate, "strategies": strategies, "history": history}


def _resolve_long_term_proposal(state: DashboardState, key: str, action: str) -> dict[str, Any]:
    """The body of both Apply and Reject (LLM-CONSOLE Feature 7, 14 Nov 2026) -- the FIRST
    write-capable route this dashboard has ever served (CLAUDE.md section 7: "an interface
    that can act on the bot is a second path to trading that bypasses the risk engine" -- a
    deliberate, narrow, operator-authorized exception, scoped to exactly these two actions on
    exactly `long_term`'s own whitelisted settings keys, nothing else on this page).

    Every actual decision is made by :func:`tbot.learning.long_term_proposal_resolution.
    resolve_proposal` -- the one function allowed to touch ``long_term_proposal_resolution``
    or call ``apply_row``; this function's own job is narrow: refuse unconditionally off the
    paper profile (re-checked here, independently of whatever ``state.config`` says, exactly
    as the module docstring describes), open a FRESH writable connection to the same ledger
    file the dashboard's own read-only connection already discovered (never the shared
    connection the trading loop itself uses -- CLAUDE.md section 6: "a background thread
    cannot use the main thread's SQLite connection"), build the settings-write closure the
    exact way ``python -m tbot.storage.config_sync`` itself does, and translate the result
    into this one HTTP-shaped answer.
    """
    try:
        from tbot.config import PAPER, active_profile
        profile = active_profile()
        if profile != PAPER:
            return {"available": False,
                    "note": f"refused: this host's active profile is {profile!r}, not paper "
                            f"-- long_term's own proposals may only ever be applied or "
                            f"dismissed on paper"}
        if state.conn is None:
            return {"available": False, "note": "no ledger attached"}

        ok, ro_path = _ro_read(state, lambda ro: state._ro_path)
        if not ok or not ro_path:
            return {"available": False, "note": "no ledger file to write to"}

        from tbot.learning.long_term_proposal_resolution import Refused, resolve_proposal
        from tbot.storage import config_sync
        from tbot.storage.db import connect

        write_table = config_sync._open_table()

        def apply_row(k: str, value: Any, note: str) -> Any:
            return config_sync.apply_tuned_row(write_table, k, value, note=note)

        write_conn = connect(ro_path)
        try:
            outcome = resolve_proposal(write_conn, key, action, config=(state.config or {}),
                                       apply_row=apply_row, now=dt.datetime.now(dt.UTC))
        finally:
            write_conn.close()

        if isinstance(outcome, Refused):
            return {"available": True, "resolved": False, "key": key, "note": outcome.reason}
        return {"available": True, "resolved": True, "key": outcome.key,
                "outcome": outcome.outcome, "old_value": outcome.old_value,
                "new_value": outcome.new_value, "resolved_at": outcome.resolved_at.isoformat()}
    except ValueError as exc:
        return {"available": False, "note": str(exc)}
    except Exception as exc:                    # this route never raises
        log.exception("long_term proposal %s for %r failed", action, key)
        return {"available": False,
                "note": f"the request could not be completed: {type(exc).__name__}"}


def _resolve_manual_close_request(state: DashboardState, occ_symbol: str) -> dict[str, Any]:
    """The body of the Sell button (LLM-CONSOLE Feature 7b, 14 Nov 2026) -- the second
    deliberate, narrow exception to CLAUDE.md section 7's read-only rule, reusing the SAME
    ``tbot.storage.manual_close.insert_request`` write path ``python -m tbot.ops.manual_close``
    itself already uses, never a second, divergent one. ``tbot.ops.manual_close``'s own
    docstring states "it imports nothing from ``tbot.web``, and the web layer imports nothing
    from here" -- honoured here by calling the STORAGE module's functions directly rather than
    that CLI module's own, so the two never need to import one another.

    The one check this function duplicates rather than shares -- "is this symbol currently
    open" -- is the same fresh portfolio rebuild ``tbot.ops.manual_close``'s own CLI already
    does privately (``load_fills``/``rebuild_portfolio``, never ``state.portfolio``'s own,
    possibly stale, cached view): CLAUDE.md section 4, "account state is recomputed for every
    candidate, never once per tick."
    """
    try:
        if state.conn is None:
            return {"available": False, "note": "no ledger attached"}
        cfg = state.config or {}
        if not bool(cfg.get("manual_close_enabled", True)):
            return {"available": True, "resolved": False,
                    "note": "refused: manual_close_enabled is false, so the bot ignores this "
                            "table"}

        ok, ro_path = _ro_read(state, lambda ro: state._ro_path)
        if not ok or not ro_path:
            return {"available": False, "note": "no ledger file to write to"}

        from tbot.storage.capital import load_capital_events
        from tbot.storage.db import connect
        from tbot.storage.manual_close import AlreadyPending, insert_request, table_present
        from tbot.storage.trades import load_fills, rebuild_portfolio

        now = dt.datetime.now(dt.UTC)
        write_conn = connect(ro_path)
        try:
            if not table_present(write_conn):
                return {"available": True, "resolved": False,
                        "note": "refused: this ledger has no manual_close_request table yet"}
            enabled = bool(cfg.get("capital_events_enabled", True))
            events = load_capital_events(write_conn, strict=True) if enabled else []
            fills = load_fills(write_conn, strict=True)
            pf = rebuild_portfolio(write_conn, float(cfg.get("capital", 0.0)), fills=fills,
                                   as_of=now, capital_events=list(events))
            held = {p.occ_symbol for p in pf.open_positions}
            if occ_symbol not in held:
                return {"available": True, "resolved": False,
                        "note": f"refused: {occ_symbol} is not a currently open position"}
            write_conn.execute("BEGIN IMMEDIATE")
            try:
                row = insert_request(write_conn, occ_symbol=occ_symbol, requested_at=now,
                                     source="dashboard")
            except AlreadyPending as exc:
                write_conn.execute("ROLLBACK")
                return {"available": True, "resolved": False, "note": str(exc)}
            except Exception:
                write_conn.execute("ROLLBACK")
                raise
            write_conn.execute("COMMIT")
        finally:
            write_conn.close()
        return {"available": True, "resolved": True, "occ_symbol": occ_symbol,
                "requested_at": row.requested_at}
    except Exception as exc:                    # this route never raises
        log.exception("manual close request for %r failed", occ_symbol)
        return {"available": False,
                "note": f"the request could not be completed: {type(exc).__name__}"}


def _resolve_run_now_request(state: DashboardState, strategy: str | None = None) -> dict[str, Any]:
    """The body of the "Run Council Now" button (RUN-NOW-TRIGGER, 15 Nov 2026) -- the THIRD
    write-capable route this dashboard has ever served, after Apply/Reject and Sell. Mirrors
    both of those for two different reasons: the independent paper-profile recheck is
    `_resolve_long_term_proposal`'s own pattern; the fresh-connection / `BEGIN IMMEDIATE`
    transaction shape is `_resolve_manual_close_request`'s own (which itself has NO profile
    check -- the two existing routes were each copying only part of the other's pattern, and
    this one combines both correctly).

    This function's job is narrow and ends here: it records that a click happened, in
    `run_now_request`, and nothing else. It never calls a model, never writes a proposal row,
    never writes a settings row -- the council/tuner/shadow-auto-promotion gates that actually
    act on this row each do so independently, on their own next cycle, in their own process.
    """
    try:
        from tbot.config import PAPER, active_profile
        profile = active_profile()
        if profile != PAPER:
            return {"available": False,
                    "note": f"refused: this host's active profile is {profile!r}, not paper "
                            f"-- the on-demand run-now trigger may only ever be used on paper"}
        if state.conn is None:
            return {"available": False, "note": "no ledger attached"}
        cfg = state.config or {}
        if not bool(cfg.get("run_now_trigger_enabled", True)):
            return {"available": True, "resolved": False,
                    "note": "refused: run_now_trigger_enabled is false"}

        if strategy is not None:
            from tbot.learning.tier_promotion import TUNABLE_KEYS
            if strategy not in TUNABLE_KEYS:
                return {"available": True, "resolved": False,
                        "note": f"refused: {strategy!r} is not one of this bot's own "
                                f"strategies"}

        ok, ro_path = _ro_read(state, lambda ro: state._ro_path)
        if not ok or not ro_path:
            return {"available": False, "note": "no ledger file to write to"}

        from tbot.storage.db import connect
        from tbot.storage.run_now_request import insert_run_now_request, table_present

        now = dt.datetime.now(dt.UTC)
        write_conn = connect(ro_path)
        try:
            if not table_present(write_conn):
                return {"available": True, "resolved": False,
                        "note": "refused: this ledger has no run_now_request table yet"}
            write_conn.execute("BEGIN IMMEDIATE")
            try:
                row = insert_run_now_request(write_conn, requested_at=now, source="dashboard",
                                             strategy=strategy)
            except Exception:
                write_conn.execute("ROLLBACK")
                raise
            write_conn.execute("COMMIT")
        finally:
            write_conn.close()
        return {"available": True, "resolved": True, "id": row.id,
                "requested_at": row.requested_at}
    except Exception as exc:                    # this route never raises
        log.exception("run now request failed")
        return {"available": False,
                "note": f"the request could not be completed: {type(exc).__name__}"}


# ---- switches: every on/off setting, read from the live configuration ----
#
# UI-2b. The Feature status table was typed in: it still named a chain source
# removed on 27 Sep beside a count of what was LIVE. This is generated instead,
# from ``config.DEFAULTS`` (every boolean key is a switch) and from the effective
# configuration this process runs with, so a new switch has a row the moment it
# exists. It only reads: the page changes nothing, it shows the line an operator
# would put in ``.env``.

_SWITCH_WHAT: dict[str, str] = {
    "dry_run": "Dry run: orders are decided and recorded but never sent anywhere.",
    "held_watch_suspend_warm": (
        "Held-position watch (publish only): while a lot is held, the chain scan's warm sweep "
        "(wings and GEX; no exit reads it) gives up its six batches so the scan and the watch "
        "fit one request window. Only meaningful while held_watch_mode is publish; the watch "
        "places no order and changes no exit."),
    "protective_orders_enabled": (
        "Standing sell: a venue-held stop for each open position, so it still closes "
        "if this machine stops."),
    "webull_session_scoped_protective_coid": (
        "Gives each session's standing sell its own client order id, so the venue "
        "cannot refuse it as a repeat of yesterday's."),
    "exit_trailing_enabled": (
        "Live trailing stop: lets a winner run past the fixed target and sells it "
        "when the price turns down."),
    "exit_arms_enabled": (
        "Mirror of exit_arms_shadow_enabled, copied at start so older readers say what "
        "is running. Changing this key does nothing: use TBOT_EXIT_ARMS_SHADOW_ENABLED."),
    "exit_arms_shadow_enabled": (
        "Exit arms (shadow): grades eight pre-set exit rules (HOLD60, HOLD30, GB30C, MOM3, TP8, "
        "CUT5, CUT10 and D7P5) against every real lot, from the recorded bid path. It sends no "
        "order and changes no exit. Higher take-profit levels and the dragging lock are studied "
        "OFFLINE from the recorded book (the exit replay), not here. On unless this is "
        "switched off."),
    "loser_cut_enabled": (
        "Loser cut: sells a long lot that is under its price paid, a few trading minutes "
        "(loser_cut_minutes) after its own fill, and has never printed a readable bid at or "
        "above paid + loser_cut_reach_dollars. Off by default and paper only: a prod profile "
        "runs with it off whatever a row says. Left off on 13 Oct 2026: on the recorded real "
        "lots the 10-minute cut cost more than it saved (below the sample floor, so not a "
        "finding). Turning it on is one row; arms CUT5 and CUT10 keep measuring it."),
    "giveback_enabled": (
        "Give-back: once a lot's fresh printed bid has been giveback_gate_dollars above the "
        "price paid, sells it when the bid has fallen giveback_fraction of its peak gain (at "
        "least two ticks) from the highest one, so a gain that turns is taken as it stands. "
        "On for paper since 13 Oct 2026 and paper only: a prod profile runs with it off "
        "whatever a row says. The operator's decision, not a finding; it sells on noise and "
        "cuts some winners."),
    "quick_profit_enabled": (
        "Quick profit: sells a long lot as soon as its BID is the larger of quick_profit_dollars "
        "and quick_profit_fraction of the price paid above that price (a fresh, printed bid "
        "only), instead of waiting for +50% or the clock; the cost gate reads the same number. "
        "Paper only: a prod profile runs with it off. Off puts the old exit ladder back; the "
        "cost gate then reads target_friction_multiple, so set that to 10 with it."),
    "learning_mode": (
        "Learning mode: lifts the cap on the chart path so it can collect graded "
        "outcomes; risks no extra money."),
    "opening_drive_enabled": (
        "Opening drive: the one live strategy, which buys on a move from the open."),
    "chart_gate_enabled": (
        "Chart gate (master switch): the opening drive reads the five-minute chart (closed bars: "
        "MACD histogram with the move and not shrinking, close on its side of the 20-bar EMA, RSI "
        "not exhausted) on every drive read and records the verdict. What it does with it is "
        "chart_gate_mode: record (paper default: records and refuses nothing, an unreadable "
        "chart included), veto (refuses a disagreeing or unreadable chart) or off. OFF here "
        "means no chart is read, in every mode; a prod profile runs it off whatever a row says. "
        "A decision on the operator's words, not a measured edge."),
    "drive_refire_directional": (
        "One-sided re-fire: a re-entry on the side the last fire was taken needs the move to have "
        "EXTENDED; a fade toward the open is momentum draining and is refused. Off puts back the "
        "symmetric rule (any change of the move counts as new). Paper only; prod runs it off."),
    # A TEMPLATE, filled from the running configuration by `_macd_rsi_switch_text` (UI-N8, 20 Nov
    # 2026). It typed in "09:35 to 15:00 ET", "(10) entries each day", "macd_rsi_min_dte (5)", a $30
    # target and "the Tesla report of 21 Oct 2026" while the rows said 15 entries and a window to
    # 15:55. Written in ASD-STE100 (tests/test_macd_rsi_config.py checks the sentences).
    "macd_rsi_enabled": (
        "MACD/RSI master switch. {mode_sentence} {window_sentence} The rule buys a CALL when "
        "RSI(14) is at or below macd_rsi_rsi_low. For a CALL, the MACD histogram must also be "
        "below zero and must have just started to rise. The rule buys a PUT when the opposite "
        "is true. The rule ignores a reading when ADX(14) is below macd_rsi_adx_flat. It "
        "records that reading as flat-ignored. The rule chooses a contract with at least "
        "macd_rsi_min_dte ({min_dte}) calendar days to expiry. It makes at most "
        "macd_rsi_max_fires_per_day ({fires}) entries each day. A MACD/RSI lot sells when a "
        "fresh, printed bid reaches the price paid plus macd_rsi_take_profit_dollars "
        "({target}). The operator's range for this target is $30 to $40. For these lots, "
        "this target replaces the quick-profit tier. A prod profile always sets this switch to "
        "OFF. A settings row cannot change this. The operator decided to run this rule. This is "
        "NOT a measured edge. The 8-year study of this repository found +0.58 bp at 30 minutes "
        "(t +0.25) for a similar entry. The same study found -4.77 bp (t -1.68) for a "
        "sell-on-reversal exit. Rule R17 is the event blackout, for earnings and deliveries. "
        "It applies to every order. To stop this strategy, set the settings row "
        "macd_rsi_enabled to false, and then restart. {r17_detail}"),
    "macd_rsi_indicator_exit_enabled": (
        "MACD/RSI indicator exit. This switch controls one sell rule. This rule runs on paper "
        "money only. The rule applies only to lots that the MACD/RSI strategy opened. The "
        "rule sells a lot only while it is in profit. A lot is in profit when a fresh, "
        "printed bid is above the price paid. For a CALL lot, the rule sells when RSI has "
        "just risen above macd_rsi_rsi_exit. The rule also sells a CALL lot when the MACD "
        "histogram has started to fall on a bar that closed after the fill. For a PUT lot, "
        "the two conditions are the opposite. The rule never sells at or below the price "
        "paid. A prod profile always sets this switch to OFF. A settings row cannot change "
        "this. The operator decided to use this rule. This is NOT a measured edge. The study "
        "of this repository found -4.77 bp (t -1.68) for a sell-on-reversal exit. This result "
        "is worse than a plain hold. To stop this rule, set the settings row "
        "macd_rsi_indicator_exit_enabled to false, and then restart."),
    "macd_rsi_watch_enabled": (
        "MACD/RSI page watcher (TSLA only). This switch controls one record-only watcher. The "
        "watcher places no order. From 08:00 ET it records a pre-market look for TSLA, with one "
        "bars request every five minutes before the open. In session it sends no request: it "
        "reads the bot's own TSLA bars for TSLA's second, record-only profile (learned_15m), "
        "and records a shadow trade for each signal, graded on the underlying in basis points. "
        "SPY and QQQ were removed on 20 Nov 2026. The MACD/RSI tab shows all of this. The "
        "watcher yields when the TSLA chain needs the request window. A prod profile always "
        "sets this switch to OFF. A settings row cannot change this. The operator decided to "
        "run this rule. This is NOT a measured edge. To stop the watcher, set the settings row "
        "macd_rsi_watch_enabled to false, and then restart."),
    "deliveries_blackout_intraday": (
        "Deliveries blackout: refuses new positions only for the 30 minutes after a "
        "deliveries release, not for days around it."),
    "signal_desk_enabled": (
        "Signal desk: runs the news/chart signal generators live, every check."),
    "signal_desk_conviction_enabled": "Signal desk: the conviction signal.",
    "signal_desk_momentum_enabled": "Signal desk: the momentum signal.",
    "signal_desk_mean_reversion_enabled": "Signal desk: the mean-reversion signal.",
    "signal_desk_macd_cross_enabled": "Signal desk: the MACD-cross signal.",
    "signal_desk_negative_gamma_enabled": "Signal desk: the negative-gamma signal.",
    "lab_enabled": (
        "Strategy lab: scores a board of paper strategies on every new chain, "
        "off the trading path."),
    "signal_grading_enabled": (
        "Signal grading: records every signal reading and grades it later "
        "against the underlying."),
    "option_book_enabled": (
        "Option book: records each contract quote of every chain to disk for "
        "research and replay."),
    "shadow_loop_enabled": (
        "Shadow loop: records what the bot would have bought and grades it after "
        "the hold."),
    "shadow_rich_lifted_enabled": (
        "Rich-skip what-if: when the opening drive fired and its rich-expiry skip left it "
        "nothing, records the top few contracts that passed every other rule as shadow "
        "rows (signal opening_drive_rich_lifted) and grades them after the hold. Places "
        "no order and moves no decision; rows are never mixed into the drive's own record. "
        "On unless this is switched off; the per-day ceiling is "
        "shadow_rich_lifted_max_rows_per_day."),
    "shadow_arms_enabled": (
        "Arms: on the first check the opening drive fires in a session, per direction, "
        "records the contract each of three arms (nearest expiry, 5-9 DTE, 10+ DTE) would "
        "have taken with the cost gate, the spread rule and the rich skip lifted, as shadow "
        "rows (signals opening_drive_arm_N0 / _L1 / _L2) graded after the hold. Places no "
        "order and moves no decision; evidence for the friction-ceiling decision, which has "
        "not been made. On unless this is switched off."),
    "shadow_confidence_refusal_enabled": (
        "Confidence-refusal what-if: when the opening drive's own earned confidence does not "
        "clear its acting threshold, records the one contract it would have bought as a "
        "shadow row (signal opening_drive_confidence_refused) and grades it after the hold. "
        "Places no order and moves no decision; rows are never mixed into the drive's own "
        "record or its freshness. On unless this is switched off; the per-day ceiling is "
        "shadow_confidence_refusal_max_rows_per_day."),
    "signal_desk_shadow_bar_enabled": (
        "Desk what-if rows: the signal desk, a shadow strategy that cannot act at the shared "
        "bar, records the contract it would pick for each view whose reading is at or over "
        "signal_desk_shadow_act_threshold and under that bar, as shadow rows (signals "
        "<tag>_below_bar) graded after the hold. Places no order and moves no decision; the "
        "shared bar and the chart cap are unchanged and the rows are never counted as the "
        "desk's own record. Paper only. On unless this is switched off; the per-day ceiling is "
        "shadow_signal_desk_max_rows_per_day."),
    "trade_postmortem_enabled": (
        "Trade post-mortem: explains each closed trade as move, volatility, decay, "
        "spread and fees."),
    "capital_events_enabled": (
        "Capital ledger: applies the deposits, withdrawals and reserve releases the "
        "operator has recorded, so the book, the caps and the Trades list follow them. "
        "Off ignores the table; with a withdrawal on record that overstates the money."),
    "news_persistence_enabled": "Keeps the news stories it reads instead of discarding them.",
    "llm_enabled": (
        "Model layer: lets a language model classify news. It never prices, sizes "
        "or decides."),
    "llm_jev_lower_enabled": (
        "Jev may refuse: a fresh Jev answer about the opening drive's next fire, from "
        "the sidecar's board file, may stop that one entry. It can only refuse, never "
        "add or enlarge an order. Host-only; off unless set in the environment."),
    "llm_jev_raise_enabled": (
        "Jev may raise: NOT BUILT. A model may make the bot do less, never more, so "
        "nothing reads this and changing it does nothing."),
    # UI-N9 (20 Nov 2026): the 20 switches that said "no description has been written", each one
    # sentence group from the dated entry of CLAUDE.md or the comment in config.py that built it.
    "paper_loss_halts_enabled": (
        "Loss halts on paper. Off is the paper default. The daily kill switch, the drawdown "
        "halt and the two-losing-days halt then do not stop trading. On lets all three halt "
        "when their own limits are reached. A prod profile always sets this switch to ON."),
    "paper_friction_budget_enabled": (
        "R7 day friction budget on paper. Off is the paper default. R7 then does not refuse a "
        "long_term buy. Every other strategy keeps R7. A prod profile always sets this switch "
        "to ON."),
    "trend_strength_enabled": (
        "Trend strength, record only. It records ADX(14) from the five-minute chart beside the "
        "opening drive's reading. It gates no entry and chooses no direction."),
    "long_term_enabled": (
        "Long-term strategy, paper money only. It buys TSLA calls or puts between "
        "long_term_min_dte and long_term_max_dte days out, up to long_term_max_fires_per_day a "
        "day. It has its own exit rules. A prod profile always sets this switch to OFF."),
    "long_term_same_day_only": (
        "Same-day sale for long_term. On tries to sell every lot the day it is bought, by the "
        "session-end flatten window. With no fresh printed bid it holds the lot, except in the last 10 minutes "
        "before the close while long_term_session_end_stale_ok is on. A sale that does not fill leaves it overnight. Off carries a lot to its target, its "
        "stop or its 45-day limit. A prod profile always sets this switch to ON."),
    "long_term_one_side_only": (
        "One side for long_term. On refuses a new long_term buy when an open long_term lot is on the other "
        "side. A call is not bought beside a put, and a put is not bought beside a call. A lot of the same "
        "side is still allowed. It only refuses. A prod profile always sets this switch to ON. To allow both "
        "sides, set the settings row long_term_one_side_only to false, and then restart."),
    "long_term_gate_first_shadow_enabled": (
        "Gate-first record for long_term, record only. On writes one record for each check with a priced "
        "long_term pick. If a risk rule refused the live pick, the record holds the first contract in rank "
        "order that passes every risk rule. It places no order and changes no pick. The rows are never "
        "counted as trades. A prod profile always sets this switch to OFF. To stop the record, set the "
        "settings row long_term_gate_first_shadow_enabled to false, and then restart."),
    "long_term_entry_record_enabled": (
        "Entry record for long_term, record only. On writes one record on the order of each long_term buy. It holds the "
        "gap and the climb of the day, the move the target and the stop need, and the ATM IV with its rank. It also "
        "copies what the drive's chart, MACD/RSI and the chart regime said. Nothing reads it to decide. To stop the "
        "record, set the settings row long_term_entry_record_enabled to false, and then restart."),
    # A template: `_profit_floor_switch_text` fills the three numbers from the configuration this process runs with (E2, 25 Nov
    # 2026: the level is a settings row, so a typed "(0%)" said that the floor sells at the price paid while it sold at +5%).
    "long_term_profit_floor_enabled": (
        "Profit floor for long_term, paper only. On is the paper default. A lot is armed when a fresh printed bid "
        "reaches long_term_profit_floor_arm ({arm}) above its price paid. An armed lot is sold at the first fresh "
        "printed bid at or below long_term_profit_floor_level ({level}) above its price paid. The target, the stop and "
        "the same-day sale keep their own labels. After a floor sale it opens no new long_term entry for "
        "long_term_profit_floor_pause_min ({pause}) trading minutes. A restart forgets which lots were armed. A prod profile always "
        "sets this switch to OFF. To stop it, set the settings row long_term_profit_floor_enabled to false, and "
        "then restart."),
    "long_term_session_end_stale_ok": (
        "Close sale for long_term, paper only. On is the paper default. A lot due for the same-day sale, with no "
        "fresh printed bid, is offered for sale in the last 10 minutes before the close. The offer is struck under "
        "the last known bid of today, even if that bid is old. The venue fills at its own bid. It is a must-fill "
        "offer, with twice exit_first_concession_ticks. A prod profile always sets this switch to OFF. To stop it, "
        "set the settings row long_term_session_end_stale_ok to false, and then restart."),
    "capability_events_enabled": (
        "Capability record. It writes each change of the capability level, and the reason, to "
        "the ledger. Only the --status command and the end-of-day review read it. It only "
        "records."),
    "manual_close_enabled": (
        "Sell request. It lets an operator queue the close of one open lot. The bot sells the "
        "lot through its own exit path. A prod profile always sets this switch to OFF."),
    "manual_close_fast_lane": (
        "Fast lane for a Sell request. The loop sees the request within seconds, and an "
        "exit-only pass reads the contract once. It sells the lot only off a fresh read. With no "
        "fresh read the pass sends nothing, and the next cycle sells the lot. Off makes the "
        "request wait for the next cycle. It needs manual_close_enabled and held_read_mode act. "
        "A prod profile always sets this switch to OFF."),
    "held_read_keep_trying": (
        "Held read that keeps trying, paper only. On, the price check for a held lot does not stop for a slow "
        "host. A timeout, a connection error or a server error holds nothing, so the read tries again at the next "
        "step. A rate limit (HTTP 429) holds it for 60 seconds, then 120, 300 and 900 seconds when it repeats. A "
        "refused access (HTTP 401 or 403) holds it for 60 seconds. The chain scan keeps its own pause. It "
        "places no order. Off holds the read as before. A prod profile always sets this switch to OFF."),
    "market_reading_enabled": (
        "Market lane, paper only. On, the bot records SPY and QQQ one-minute bars in session, after the tick. "
        "It sends one batched request each cycle, with its own breaker and its own time limit. A refusal there "
        "cannot stop the chain, the held read or the TSLA bars. It places no order, and nothing that trades reads "
        "the bars. It is not a measured edge. Off sends no request and writes no bar. A prod profile always sets "
        "this switch to OFF."),
    "premarket_recorder_enabled": (
        "Pre-market recorder. It records a gap reading before the open. It ships OFF because "
        "its price source is not a live Webull feed. It only records."),
    "learning_archive_enabled": (
        "Learning archive. On, each change to the learning state is kept as a locked, versioned copy in the data folder. "
        "A lost file is put back at boot from the newest good copy, never an invented one. It holds opening_drive's lock "
        "(fail closed) when an older copy is put back or the working file is shorter than the archive. It does the same when "
        "the lessons are lost with no good copy, unless this is plainly a first start. It places no order and writes no setting. Off writes no new version and restores nothing, and the archive folder stays. It runs on every profile, "
        "with no prod pin. On is the default."),
    "news_widened_direction_enabled": (
        "Widened news direction. On lets the wider headline wording decide the direction of a "
        "news story. Off keeps the old rules and records the wider reading beside them. Put "
        "the line in .env, because a settings row cannot change it."),
    "news_cluster_enabled": (
        "News path. On lets clustered news stories propose entries. Off ignores the news path. "
        "A prod profile always sets this switch to ON."),
    "llm_shadow_enabled": (
        "Model layer, shadow. A model reads and grades beside the bot. It never changes what "
        "the bot buys, sells or sizes. It does nothing until the sidecar has its key. Only the "
        "host can set it."),
    "llm_preopen_enabled": (
        "Model layer, pre-open hours. On lets the shadow layer call a model from "
        "llm_window_start_et (04:00 ET) before the open. Off starts its window at the open. It "
        "places no order. Only the host can set it."),
    "llm_mimo_enabled": (
        "Model layer, MiMo reader. It lets the shadow layer ask the MiMo model. It places no "
        "order. Only the host can set it."),
    "llm_jev_enabled": (
        "Model layer, Jev reader. It lets the shadow layer ask the Jev model. It places no "
        "order. Only the host can set it."),
    "shadow_auto_promotion_enabled": (
        "Shadow auto-promotion. Once a day, a tested change to the own setting of a shadow "
        "strategy that cleared 5 independent trades is written to the settings table. It never "
        "changes long_term. A prod profile always sets this switch to OFF."),
    "run_now_trigger_enabled": (
        "Run now. One click on the LLM Council page asks the council, the tuner and shadow "
        "auto-promotion to run on the next cycle. A prod profile always sets this switch to OFF."),
    "rule_loop_enabled": (
        "Nightly learning loop. After the close it replays every registered rule on the day's "
        "record and writes only its own files. It places no order. A prod profile always sets "
        "this switch to OFF."),
    "rule_promotion_gate_enabled": (
        "Apply gate. Apply of a long_term proposal needs an approved promotion in the nightly "
        "loop's database. Off puts Apply back as it was on 14 Nov 2026. A prod profile always "
        "sets this switch to ON."),
    "opening_drive_earn_back_override": (
        "Opening drive earn-back override. On lets the opening drive act below its confidence "
        "bar. Only an operator sets it, by hand, after reading the readiness line. A prod "
        "profile always sets this switch to OFF."),
}

def _switch_number(cfg: Mapping[str, Any], key: str) -> float | None:
    """A numeric dial as the running configuration holds it, else ``None`` (never a made-up zero)."""
    value = cfg.get(key, DEFAULTS.get(key))
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    number = float(value)
    return number if math.isfinite(number) else None


def _switch_plain_number(value: float | None) -> str:
    if value is None:
        return "unreadable"
    return str(int(value)) if value == int(value) else f"{value:g}"


def _macd_rsi_switch_text(cfg: Mapping[str, Any]) -> str:
    """The MACD/RSI master switch's words, filled from the configuration this process runs with.

    UI-N8 (20 Nov 2026). Never raises; a dial it cannot read is the word "unreadable" in the
    sentence it belongs to, never a default typed here.
    """
    from tbot.learning.tier_promotion import tier_from_mode

    def clock(minutes: float | None) -> str | None:
        if minutes is None:
            return None
        try:
            return (dt.datetime(2000, 1, 3, 9, 30) + dt.timedelta(minutes=minutes)).strftime("%H:%M")
        except (OverflowError, ValueError):       # P8: a dial of 1e13 minutes is not a clock time
            return None

    first = clock(_switch_number(cfg, "macd_rsi_first_signal_min"))
    last = clock(_switch_number(cfg, "macd_rsi_last_signal_min"))
    if first is not None and last is not None:
        window = (f"From {first} to {last} ET on a full trading day, the rule reads the newest "
                  "closed five-minute TSLA bar.")
    else:
        window = ("The entry window is unreadable: macd_rsi_first_signal_min or "
                  "macd_rsi_last_signal_min is not a number.")

    mode = cfg.get("macd_rsi_mode", DEFAULTS.get("macd_rsi_mode"))
    if mode == "act":
        mode_sentence = "It runs the operator's reversal rule on paper money only."
    elif tier_from_mode(mode) == "shadow" and mode == "shadow":
        mode_sentence = ("It runs the operator's reversal rule as a SHADOW strategy. "
                         "macd_rsi_mode is shadow, so each signal is graded as a what-if. "
                         "The bot sends no order for it.")
    else:
        mode_sentence = ("macd_rsi_mode is unreadable, so this text does not say if the rule "
                         "sends orders.")

    blackout = cfg.get("earnings_blackout_mode", DEFAULTS.get("earnings_blackout_mode"))
    # R17-EVERY-REPORT (21 Nov 2026): the same-day allowance covers every report, and this text is
    # built from the rule (`tbot.risk.r17_report`), never from a typed date: P8 had typed the date of
    # the one report the allowance was first approved for. The next-report sentence asks
    # `same_day_cutoff` for the next row; in full mode it says the window is refused whole.
    if blackout == "same_day":
        next_report = next_report_sentence()
    elif blackout == "full":
        next_report = "The next report's whole window is refused in this mode."
    else:
        next_report = "The running mode is unreadable, so this text does not say what R17 does."
    r17 = (f"earnings_blackout_mode is {blackout if isinstance(blackout, str) and blackout else 'unreadable'}. "
           "In full mode, R17 refuses every new position inside an earnings window. "
           f"{same_day_scope_words()} {next_report.rstrip('.')}.")
    target = _switch_number(cfg, "macd_rsi_take_profit_dollars")
    return _SWITCH_WHAT["macd_rsi_enabled"].format(
        mode_sentence=mode_sentence, window_sentence=window,
        min_dte=_switch_plain_number(_switch_number(cfg, "macd_rsi_min_dte")),
        fires=_switch_plain_number(_switch_number(cfg, "macd_rsi_max_fires_per_day")),
        target="unreadable" if target is None else f"${target:g}", r17_detail=r17)


def _profit_floor_switch_text(cfg: Mapping[str, Any]) -> str:
    """The profit floor switch's words, filled from the configuration this process runs with (E2, 25 Nov 2026).

    The arm and the level are percentages of the price paid and the pause is in trading minutes. A number it cannot read is the word
    "unreadable" in its own place, never a default typed here. Never raises."""
    def percent(key: str) -> str:
        number = _switch_number(cfg, key)
        return "unreadable" if number is None else f"{round(number * 100.0, 6):g}%"

    return _SWITCH_WHAT["long_term_profit_floor_enabled"].format(
        arm=percent("long_term_profit_floor_arm"), level=percent("long_term_profit_floor_level"),
        pause=_switch_plain_number(_switch_number(cfg, "long_term_profit_floor_pause_min")))


# Keys whose words depend on the running configuration: {key: builder(cfg) -> text}. The entry in
# `_SWITCH_WHAT` for such a key is the template the builder fills.
_SWITCH_WHAT_BUILT: dict[str, Any] = {"macd_rsi_enabled": _macd_rsi_switch_text,
                                      "long_term_profit_floor_enabled": _profit_floor_switch_text}


# Keys that are COPIES of another key, written by the application at start so older readers
# say what is running: {mirror: the key that really decides}. A TBOT_ line for the mirror
# does nothing (the copy is overwritten), so its row follows the real key and offers the
# real key's line (EA-2-FOLLOW-1 review, concern 2).
_MIRRORED_SWITCHES: dict[str, str] = {"exit_arms_enabled": "exit_arms_shadow_enabled"}

# (environment name, what it does, the line that turns it on, the line that turns
# it off). These are read by the code that consumes them from the process
# environment, not from ``config.DEFAULTS``, so they have no row in the table above.
_ENV_SWITCHES: tuple[tuple[str, str, str, str], ...] = (
    ("TBOT_ALLOW_WEBULL",
     "Arms the Webull paper venue. Read from the process's own environment at "
     "start (launchctl or the plist), never from .env.",
     "TBOT_ALLOW_WEBULL=1", "TBOT_ALLOW_WEBULL=0"),
    ("TBOT_ALLOW_REAL_MONEY",
     "Second consent a funded venue needs on top of its own arming switch.",
     "TBOT_ALLOW_REAL_MONEY=1", "TBOT_ALLOW_REAL_MONEY=0"),
    ("TBOT_WEBULL_QUOTES",
     "Webull option quotes overlay (sizes and a real quote time).",
     "TBOT_WEBULL_QUOTES=1", "TBOT_WEBULL_QUOTES=0"),
    ("TBOT_WEBULL_CHAIN",
     "Webull as the option-chain source.",
     "TBOT_WEBULL_CHAIN=1", "TBOT_WEBULL_CHAIN=0"),
    ("TBOT_WEBULL_BARS",
     "Webull one-minute stock bars: off, shadow (record and measure only) or on.",
     "TBOT_WEBULL_BARS=on", "TBOT_WEBULL_BARS=off"),
    ("TBOT_ALLOW_YAHOO",
     "Yahoo sources, which publish a blanket robots.txt disallow: a terms decision "
     "for the operator.",
     "TBOT_ALLOW_YAHOO=1", "TBOT_ALLOW_YAHOO=0"),
    ("TBOT_ALLOW_DATABENTO",
     "Lets this host spend its Databento grant on historical data.",
     "TBOT_ALLOW_DATABENTO=1", "TBOT_ALLOW_DATABENTO=0"),
    ("TBOT_STANDBY_PYTH",
     "Pyth as a standby vote on the underlying's price (default on).",
     "TBOT_STANDBY_PYTH=1", "TBOT_STANDBY_PYTH=0"),
    ("TBOT_STANDBY_STOCKANALYSIS",
     "stockanalysis as a standby quote on the underlying's price (default on).",
     "TBOT_STANDBY_STOCKANALYSIS=1", "TBOT_STANDBY_STOCKANALYSIS=0"),
)


def _read_settings_rows(config: Mapping[str, Any]) -> tuple[dict[str, Any] | None, str | None]:
    """The settings-table rows this host last loaded (its local copy), or
    ``(None, why)``. A missing copy is not an empty table."""
    import json

    data_dir = config.get("data_dir")
    if not data_dir:
        return None, "no data directory is configured, so the settings copy cannot be found"
    path = Path(str(data_dir)).expanduser() / "config_cache.json"
    if not path.exists():
        return None, "this host holds no copy of the settings table"
    try:
        rows = json.loads(path.read_text())
    except (OSError, ValueError) as exc:
        return None, f"the settings copy could not be read ({type(exc).__name__})"
    if not isinstance(rows, dict):
        return None, "the settings copy is not a table of settings"
    return rows, None


_HOST_SWITCH_ON = ("1", "true", "yes")
"""The one spelling of "on" a host arming switch has in this system (see
``broker.registry._ON``): anything else, ``false`` and ``0`` included, is off."""


def _host_switch_on(env: Mapping[str, str], name: str) -> bool:
    return str(env.get(name, "") or "").strip().lower() in _HOST_SWITCH_ON


_WEBULL_OFF_SPELLINGS = ("0", "false", "off", "no")


def _webull_feature_armed(env: Mapping[str, str], name: str) -> bool:
    """The Webull quotes module's ``armed_for`` for one switch: a non-empty value that is not an
    explicit off spelling arms."""
    value = str(env.get(name, "") or "").strip().lower()
    return value not in ("", *_WEBULL_OFF_SPELLINGS)


def _env_switch_value(name: str, env: Mapping[str, str]) -> tuple[bool | None, str | None]:
    """ON / OFF / ``None`` (unknown) for one environment-only switch, read by the
    function the consuming code itself uses. ``detail`` explains a surprise."""
    detail: str | None = None
    try:
        if name == "TBOT_ALLOW_WEBULL":
            from tbot import app as app_mod
            from tbot.broker.webull import webull_armed

            armed = bool(app_mod._WEBULL_ARMED_AT_START)
            if not armed and webull_armed(env):
                detail = ("set in .env but not in the process environment, so the "
                          "venue stays disarmed")
            return armed, detail
        if name in ("TBOT_ALLOW_REAL_MONEY", "TBOT_ALLOW_DATABENTO"):
            # Not imported from ``broker.registry`` / ``data.databento``: importing a
            # module whose functions nothing on the trading path calls would make
            # them look wired (the dead-symbol guard walks imports), hiding that
            # they are not. ``test_the_switches_panel_read_a_host_switch_differently``
            # pins this helper to both consumers for every spelling.
            return _host_switch_on(env, name), None
        if name in ("TBOT_WEBULL_QUOTES", "TBOT_WEBULL_CHAIN", "TBOT_WEBULL_BARS"):
            # Not imported from the Webull quotes module: a test keeps its
            # readers to one place, because a credential must not reach a second
            # place that can build a client, and a dashboard that only asks "is it
            # armed" has no need to. ``test_the_switches_panel_read_a_webull_switch_
            # differently_from_armed_for`` pins this helper to ``armed_for``.
            armed = _webull_feature_armed(env, name)
            if name == "TBOT_WEBULL_BARS" and armed:
                from tbot.app import bars_mode

                mode = bars_mode(env)
                detail = ("shadow: records and measures, decides nothing"
                          if mode == "shadow" else "on: decides on Webull's bars")
            return armed, detail
        if name == "TBOT_ALLOW_YAHOO":
            from tbot.data.sources import _yahoo_allowed

            return _yahoo_allowed(), None
        if name in ("TBOT_STANDBY_PYTH", "TBOT_STANDBY_STOCKANALYSIS"):
            from tbot.app import _standby_on

            return _standby_on(env, name), None
    except Exception as exc:                       # unreadable is unknown, never off
        log.info("switch %s could not be read: %s", name, type(exc).__name__)
        return None, f"could not be read ({type(exc).__name__})"
    return None, "no reader is known for this switch"


def _switch_label(value: bool | None) -> str:
    return "UNKNOWN" if value is None else ("ON" if value else "OFF")


# SEGREGATION step 4 (11 Nov 2026): the operator asked for one table for each strategy. The
# Switches page drew every switch in one flat table. This groups the SAME rows for display
# only: no switch is added or removed, and no value is read in a different way. The group
# comes from the name prefix only, so a new key goes to its strategy the moment it exists.
# (group id, name prefix, title). The order here is the order the page draws the tables in.
_SWITCH_GROUPS: tuple[tuple[str, str, str], ...] = (
    ("opening_drive", "opening_drive_", "Opening drive"),
    ("macd_rsi", "macd_rsi_", "MACD/RSI"),
    ("long_term", "long_term_", "Long-term"),
    ("signal_desk", "signal_desk_", "Signal desk"),
)
_SHARED_SWITCH_GROUP = "shared"
_SHARED_SWITCH_TITLE = "Shared (the whole bot, not one strategy)"
_SHARED_SWITCH_RULE = (
    "Switches whose name starts with no strategy prefix, and the host-environment switches. "
    "The group comes from the name only. A switch that serves one strategy but does not "
    "carry its prefix is in this table. Its description names the strategy.")


def _switch_group(name: str) -> str:
    """The display group of one Switches row: the first strategy whose prefix the name
    starts with, else ``shared``. Display only; nothing reads this to decide anything."""
    for group_id, prefix, _title in _SWITCH_GROUPS:
        if name.startswith(prefix):
            return group_id
    return _SHARED_SWITCH_GROUP


def _switch_groups(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Every display group, in draw order, with its title, its rule and its own counts.
    Every group is listed, also a group with no rows, so the page can say it is empty."""
    specs = [(gid, title, f"Switches whose name starts with {prefix}.")
             for gid, prefix, title in _SWITCH_GROUPS]
    specs.append((_SHARED_SWITCH_GROUP, _SHARED_SWITCH_TITLE, _SHARED_SWITCH_RULE))
    out: list[dict[str, Any]] = []
    for gid, title, rule in specs:
        mine = [r for r in rows if r.get("group") == gid]
        out.append({"id": gid, "title": title, "rule": rule,
                    "counts": {s: sum(1 for r in mine if r["state"] == s)
                               for s in ("ON", "OFF", "UNKNOWN")}})
    return out


def _cost_gate_payload(cfg: Mapping[str, Any], env: Mapping[str, str],
                       rows_table: Mapping[str, Any] | None) -> dict[str, Any]:
    """The effective cost gate for the Switches panel: the friction ceiling in dollars and where
    each of the override's four values came from (QUICK-PROFIT-2, F4). Never raises.

    The same reading the boot logs (:func:`tbot.risk.cost_gate.cost_gate_reading`), so the
    page and the log cannot say two different ceilings. A source is ``environment`` for a key
    the host environment sets, ``settings row`` for a key this host's copy of the settings
    table holds, ``default`` otherwise -- and when the copy of the table cannot be read, a
    value that is not the built-in default is ``unknown``, never ``default``.
    """
    try:
        from tbot.config import env_set_keys
        from tbot.risk.cost_gate import (
            CAP_KEYS,
            COST_GATE_KEYS,
            ENTRY_DECAY_KEYS,
            FRIDAY_KEYS,
            RICH_BAND_KEYS,
            cost_gate_reading,
        )
        from tbot.storage.config_sync import remedy_for

        pinned = env_set_keys(dict(env))
        sources: dict[str, str] = {}
        # The cost gate's four and, beside them, the operator's three caps of 13 Oct 2026
        # (STACK-1): one reading, one panel, so a stale row for any of the seven is said once.
        # And the entry decay horizon (DECAY-HORIZON, 13 Oct 2026), whose ceiling in percent of
        # premium a day is part of the same reading the boot logs. And the opening drive's
        # rich-expiry band (DRIVE-NEXT-BEST, 13 Oct 2026), the same reading again.
        # And FRIDAY-MODE's six keys (19 Oct 2026; three trade/fire counts reverted 27 Oct 2026),
        # whose stale rows are said in the same panel.
        for key in (*COST_GATE_KEYS, *CAP_KEYS, *ENTRY_DECAY_KEYS, *RICH_BAND_KEYS,
                    *FRIDAY_KEYS):
            built_in = DEFAULTS.get(key)
            if key in pinned:
                sources[key] = "environment"
            elif rows_table is None:
                sources[key] = ("default" if cfg.get(key) == built_in else
                                "unknown (no readable copy of the settings table)")
            elif key in rows_table:
                sources[key] = ("settings row" if rows_table[key] == built_in else
                                f"settings row (the built-in default is {built_in!r})")
            else:
                sources[key] = "default"
        reading = cost_gate_reading(cfg, sources, remedy=remedy_for)
        reading["available"] = True
        return reading
    except Exception as exc:                       # a panel never raises
        log.info("cost gate reading failed: %s", type(exc).__name__)
        return {"available": False,
                "note": f"the cost gate could not be read ({type(exc).__name__})"}


def _chart_gate_mode_detail(cfg: Mapping[str, Any]) -> str:
    """The chart gate's EFFECTIVE mode, for the Switches page: the switch and ``chart_gate_mode``
    are two keys and the page must not show one without the other (CHART-GATE). Read by the
    drive's own function, so the page and the trading path cannot say two things. Never raises."""
    try:
        from tbot.shadow_learning.compute.opening_drive import chart_gate_mode

        mode = chart_gate_mode(dict(cfg))
        asked = cfg.get("chart_gate_mode")
        words = {
            "record": "reads the chart and RECORDS the verdict; refuses nothing",
            "veto": "refuses a vetoed or unreadable chart",
            "off": "reads no chart",
        }[mode]
        return (f"effective mode: {mode.upper()} ({words}); chart_gate_mode={asked!r}. "
                f"The row back to the veto: chart_gate_mode veto.")
    except Exception as exc:                          # a panel never raises
        return f"the effective mode could not be read: {type(exc).__name__}"


def _earnings_blackout_detail(cfg: Mapping[str, Any], rows_table: Mapping[str, Any] | None,
                              env: Mapping[str, str], now: dt.datetime) -> str:
    """R17's EARNINGS window mode for the Switches page: the effective mode, where it came from,
    the next report and the cut-off (R17-SAME-DAY, 19 Oct 2026). ``earnings_blackout_mode`` is a
    word and not a switch, so it has no row of its own; it is said on the R17 row, the one this
    page already lists, in the boot line's own words (``tbot.risk.r17_report``), so the log and
    the page cannot differ. Never raises."""
    try:
        from tbot.risk.r17_report import earnings_blackout_reading

        reading = earnings_blackout_reading(cfg, DEFAULTS, rows_table or {}, env, now=now)
        extra = "; ".join(reading["notes"])
        return (f"R17 earnings window: {reading['text']}. [{reading['key']}="
                f"{reading['value']!r}, {reading['source']}{', ' + extra if extra else ''}]")
    except Exception as exc:                          # a panel never raises
        return f"the R17 earnings window mode could not be read: {type(exc).__name__}"


# ---- the string modes of the Switches page (P-14, RULES-13, 21 Nov 2026) ----

_MODE_KEYS = ("long_term_mode", "opening_drive_mode", "macd_rsi_mode", "signal_desk_mode", "held_read_mode",
              "held_watch_mode", "exit_trend_mode", "chart_gate_mode", "earnings_blackout_mode",
              "long_term_entry_read_mode")
"""The ten string settings the Switches page listed none of. ``tests/test_p21w2_switch_string_modes.py`` fails the
build when ``config_table.FORMATS`` gains a mode that is not here."""


def _mode_legal() -> dict[str, tuple[str, ...]]:
    from tbot import config as c

    return {"long_term_mode": tuple(c.PROPOSER_TIER_MODES), "opening_drive_mode": tuple(c.PROPOSER_TIER_MODES),
            "macd_rsi_mode": tuple(c.PROPOSER_TIER_MODES), "signal_desk_mode": tuple(c.PROPOSER_TIER_MODES),
            "held_read_mode": tuple(c.HELD_READ_MODES), "held_watch_mode": tuple(c.HELD_WATCH_MODES),
            "exit_trend_mode": tuple(c.TREND_MODES), "chart_gate_mode": tuple(c.CHART_GATE_MODES),
            "earnings_blackout_mode": tuple(c.EARNINGS_BLACKOUT_MODES),
            "long_term_entry_read_mode": tuple(c.LONG_TERM_ENTRY_READ_MODES)}


_MODE_LEGAL: dict[str, tuple[str, ...]] = _mode_legal()
"""Each mode's legal values: ``tbot.config``'s own tuples, which ``config_table.FORMATS`` validates against."""

_MODE_ROLLBACK: dict[str, str | None] = {
    "long_term_mode": None, "opening_drive_mode": "shadow", "macd_rsi_mode": "shadow",
    "signal_desk_mode": "shadow", "held_read_mode": "off", "held_watch_mode": "off", "exit_trend_mode": "off",
    "chart_gate_mode": "veto", "earnings_blackout_mode": "full", "long_term_entry_read_mode": "off"}
"""The documented way back for each mode (the dated entries of CLAUDE.md sections 3 to 7): ``shadow`` for the three
strategies that ship in shadow, ``off`` for the held reads and the chart-reading exit, ``full`` for the earnings
blackout, ``off`` for the long_term entry read (LONG-TERM-ENTRY-READ; ``read`` and ``shadow`` are steps down, not the
way back), and ``veto`` for the chart gate (``config.py``: "The one row back is `chart_gate_mode` veto";
``docs/chart-gate.md``). ``record`` is the paper default, so a line that said ``record`` changed nothing (W2).
``long_term_mode`` has NO way back through this key: ``shadow`` would STOP paper trading of ``long_term``; its
rollback is four other rows (``config.LONG_TERM_ROLLBACK``), said in ``rollback_note``."""

_MODE_WHAT: dict[str, str] = {
    "long_term_mode": "act: long_term may place a paper order. shadow: it reads the market and records graded "
                      "what-ifs and places none.",
    "opening_drive_mode": "act: the opening drive may place a paper order. shadow: it records graded what-ifs and "
                          "places none.",
    "macd_rsi_mode": "act: the MACD/RSI rule may place a paper order. shadow: each signal is graded as a "
                     "what-if and no order is sent.",
    "signal_desk_mode": "act: the signal desk may place a paper order. shadow: it records graded what-ifs and "
                        "places none.",
    "held_read_mode": "off: no in-cycle read of a held lot. shadow: the read is sent and logged and decides "
                      "nothing. act: a long_term lot, or a lot with a Sell request, with no fresh chain quote is "
                      "read once before the exit stage and may be sold off that read.",
    "held_watch_mode": "off: no watch between cycles. publish: the watch reads the held contracts between cycles "
                       "and publishes their marks. It places no order. act is reserved and refused.",
    "exit_trend_mode": "off: the chart-reading exit is not used. shadow: its verdict is computed and recorded, and "
                       "nothing is sold on it. act: a lot in profit is sold when the closed one-minute bars break "
                       "their own channel against it, never a loss.",
    "chart_gate_mode": "off: the chart is not read. record: the chart's verdict is recorded and nothing is refused. "
                       "veto: a disagreeing or unreadable chart is refused. chart_gate_enabled is the master "
                       "switch: false is off whatever this mode says (the boolean row above).",
    "earnings_blackout_mode": "full: R17 refuses every new position inside the earnings window. same_day: R17 "
                              f"allows a same-day entry for {SAME_DAY_SCOPE} (paper only).",
    "long_term_entry_read_mode": "off: a long_term entry is priced off the chain row, as before. shadow: the "
                                "contract is read fresh and the read is recorded, and nothing is decided on it. "
                                "read: the entry is priced off a fresh read of the chosen contract and every risk "
                                "rule judges that price again. read_resend: read, and a cancelled entry that filled "
                                "nothing is sent once more at a new fresh read. A prod profile always runs off."}

_MODE_VALUE_SAYS: dict[str, dict[str, str]] = {
    "long_term_mode": {
        "act": "long_term may place a paper order.",
        "shadow": "long_term places no order: it pauses paper trading of long_term and only records graded what-ifs."},
    "opening_drive_mode": {
        "act": "the opening drive may place a paper order.",
        "shadow": "the opening drive places no order and records graded what-ifs."},
    "macd_rsi_mode": {
        "act": "the MACD/RSI rule may place a paper order.",
        "shadow": "the MACD/RSI rule places no order; each signal is graded as a what-if."},
    "signal_desk_mode": {
        "act": "the signal desk may place a paper order.",
        "shadow": "the signal desk places no order and records graded what-ifs."},
    "held_read_mode": {
        "off": "no in-cycle read of a held lot; the exit stage sells only off the chain quote it already has.",
        "shadow": "the read is sent and logged and decides nothing.",
        "act": "a long_term lot, or a lot with a Sell request, with no fresh chain quote is read once before the "
               "exit stage and may be sold off that read."},
    "held_watch_mode": {
        "off": "no watch between cycles.",
        "publish": "the watch reads the held contracts between cycles and publishes their marks; it places no "
                   "order."},
    "exit_trend_mode": {
        "off": "the chart-reading exit is not used.",
        "shadow": "its verdict is computed and recorded and nothing is sold on it.",
        "act": "a lot in profit is sold when the closed one-minute bars break their own channel against it, never "
               "a loss."},
    "chart_gate_mode": {
        "off": "the chart is not read.",
        "record": "the chart's verdict is recorded and nothing is refused (the paper default).",
        "veto": "a disagreeing or unreadable chart refuses the entry."},
    "earnings_blackout_mode": {
        "full": "R17 refuses every new position inside the earnings window.",
        "same_day": f"R17 allows a same-day entry for {SAME_DAY_SCOPE} (paper only)."},
    "long_term_entry_read_mode": {
        "off": "a long_term entry is priced off the chain row, as before; no entry read is sent.",
        "shadow": "the chosen contract is read fresh and the read is recorded; the order is still priced off the "
                  "chain row.",
        "read": "the entry is priced off a fresh read of the chosen contract, and every risk rule judges that "
                "price again; a failed read falls back to the chain row.",
        "read_resend": "read, and a cancelled entry that filled nothing is sent once more at a new fresh read "
                       "(the paper default)."}}
"""What each legal value of each mode does, in the words of the dated entries, so a line the page offers never
changes more than it says (W2). ``tests/test_p21w2_switch_string_modes.py`` fails when a legal value has no line."""

_TIER_WORD = {"paper": "act", "shadow": "shadow"}
"""A live tier is ``paper`` or ``shadow`` (``tier_from_mode``); the mode word that makes it is ``act`` or ``shadow``."""


def _strategy_of_mode_key() -> dict[str, str]:
    try:
        from tbot.learning.tier_promotion import STRATEGY_MODE_KEYS

        return {key: strategy for strategy, key in STRATEGY_MODE_KEYS.items()}
    except Exception:                                  # pragma: no cover - a panel never raises
        return {}


_BOOT_ORIGIN_WORD = {"default": "built-in", "settings table": "settings table", "environment": "environment"}
"""How a mode row says where its BOOT copy came from while no live tier has been read. The built-in value is not
called "default" there; any other origin the row cannot name reads "origin not known"."""


def _unsigned_age_s(seconds: float | None) -> float | None:
    """An age in seconds, or ``None`` when it cannot be one: negative (a stamp ahead of the clock it is read
    against) or not a finite number.

    P3-2 (W3-PAGE, 21 Nov 2026; the W2-PAGE verifier's note N3). A stamp 3 seconds in the future says only that the
    read was very recent, so "0 s ago" would be a number nobody measured: the age is unknown, and the page says so.
    An old age is returned as it is: a stale read must look stale."""
    if seconds is None or isinstance(seconds, bool) or not math.isfinite(seconds) or seconds < 0:
        return None
    return seconds


def _live_age_s(live: Mapping[str, Any] | None, now: dt.datetime | None) -> float | None:
    """Seconds since the live tiers were read, from the request's own clock when it has one.

    ``None`` is unknown: no stamp, a naive stamp, or a stamp ahead of the clock (:func:`_unsigned_age_s`)."""
    if not isinstance(live, Mapping):
        return None
    try:
        as_of = live.get("as_of")
        if now is not None and isinstance(as_of, str):
            then = dt.datetime.fromisoformat(as_of)
            if then.tzinfo is not None and now.tzinfo is not None:
                age = _unsigned_age_s((now - then).total_seconds())
                return None if age is None else round(age, 1)
        stated = live.get("age_s")
        if isinstance(stated, bool) or not isinstance(stated, (int, float)):
            return None
        age = _unsigned_age_s(float(stated))
        return None if age is None else round(age, 1)
    except (TypeError, ValueError):
        return None


def _switch_modes(cfg: Mapping[str, Any], pinned: Collection[str], rows_table: Mapping[str, Any] | None,
                  live: Mapping[str, Any] | None = None, now: dt.datetime | None = None) -> list[dict[str, Any]]:
    """One row per string mode: its value, where it was set, the legal values and the lines that set each.

    A value that is not EXACTLY one of the legal strings (the way ``config_table.FORMATS`` and every reader judge it)
    is ``UNREADABLE`` and is shown as it is (``raw``), never read as the nearest mode: unknown is not "shadow".

    **The four strategy modes are the LIVE tiers (W1).** ``cfg`` is the boot copy: a pause written to the settings
    table while the bot runs changes the engine's tier at the next cycle and never ``cfg``. ``live`` is what
    ``/api/status`` serves (``_strategy_tiers_payload``: the tier the engine would apply now). With a live tier the row
    shows its word (``paper`` is ``act``) and says the boot word where it differs; with none read yet the row shows
    the boot value and says so, and says a settings-table row that disagrees. Never raises."""
    out: list[dict[str, Any]] = []
    of_key = _strategy_of_mode_key()
    tiers = live.get("tiers") if isinstance(live, Mapping) else None
    tiers = tiers if isinstance(tiers, Mapping) else None
    age = _live_age_s(live, now)
    for key in _MODE_KEYS:
        legal = _MODE_LEGAL[key]
        boot = cfg.get(key) if key in cfg else None
        boot_ok = isinstance(boot, str) and boot in legal
        row_value = rows_table.get(key) if isinstance(rows_table, Mapping) and key in rows_table else None
        if key in pinned:
            source = "environment"
        elif boot_ok and row_value == boot:
            source = "settings table"
        elif boot_ok and boot == DEFAULTS.get(key):
            source = "default"
        elif boot_ok:
            source = "unknown origin (not the built-in default, not set in the environment)"
        else:
            source = "unknown"
        note = ""
        strategy = of_key.get(key)
        tier = tiers.get(strategy) if tiers is not None and strategy is not None else None
        is_live = tier is not None
        if is_live:
            word = _TIER_WORD.get(tier) if isinstance(tier, str) else None
            readable = word is not None
            raw = word if readable else tier
            shown_age = f", read {age:g} s ago" if age is not None else ""
            source = f"live tier (what /api/status serves{shown_age})"
            if not boot_ok:
                note = (f"The boot copy of this setting is {repr(boot)[:60]}, not a legal word; the live tier is "
                        f"{tier}.")
            elif boot != word:
                said = (f"{tier} ({word})" if word != tier else tier) if readable else repr(tier)[:60]
                note = (f"The boot copy of this setting says {boot}; the live tier is {said}. "
                        f"The live tier is the one the engine applies.")
        else:
            readable = boot_ok
            raw = boot
            if strategy is not None:
                # P3-2 (N1): the origin of the boot copy, never the word "default" (it read as the state).
                origin = _BOOT_ORIGIN_WORD.get(source, "origin not known")
                source = f"boot value ({origin}; the live tier has not been read yet)"
            if boot_ok and isinstance(row_value, str) and row_value in legal and row_value != boot:
                when = ("The bot re-reads a strategy's tier from the settings while it runs, so the row may already be "
                        "in force; its live tier has not been read yet." if strategy is not None else
                        "This mode is read when the bot starts, so the row takes effect at the next restart.")
                note = f"The settings table row says {row_value}; the boot copy shown here says {boot}. {when}"
        out.append({
            "name": key, "env": f"TBOT_{key.upper()}", "kind": "mode",
            "state": raw if readable else "UNREADABLE", "value": raw if readable else None,
            "raw": None if readable else repr(raw)[:60],
            "source": source, "default": DEFAULTS.get(key), "legal": list(legal),
            "live": is_live, "live_age_s": age if is_live else None, "note": note,
            "rollback": (f"TBOT_{key.upper()}={_MODE_ROLLBACK[key]}" if _MODE_ROLLBACK[key] is not None else None),
            "rollback_note": _mode_rollback_note(key),
            "change_lines": [{"value": v, "line": f"TBOT_{key.upper()}={v}", "says": _MODE_VALUE_SAYS[key][v]}
                             for v in legal],
            "what": _MODE_WHAT[key]})
    return out


def _mode_rollback_note(key: str) -> str:
    """Why a mode has no single way-back line, and what its rollback is instead (``long_term_mode`` only)."""
    if key != "long_term_mode":
        return ""
    try:
        from tbot import config as c

        rows = ", ".join(f"{k} {str(v).lower() if isinstance(v, bool) else v}"
                         for k, v in c.LONG_TERM_ROLLBACK.items())
    except Exception:                                  # pragma: no cover - a panel never raises
        rows = "see LONG_TERM_ROLLBACK in config.py"
    return ("shadow here would stop paper trading of long_term, not put a setting back. The documented rollback of "
            f"the strategy is four other rows: {rows}.")


def _switches_payload(state: DashboardState, now: dt.datetime) -> dict[str, Any]:
    """The body of ``GET /api/switches``. Never raises.

    One row per boolean key of ``config.DEFAULTS`` plus the environment-only
    switches. ``state`` is ON or OFF only when the value was read as a real
    boolean; anything else is UNKNOWN, because unknown is not off.
    """
    import os

    from tbot.config import env_set_keys

    cfg = state.config or {}
    env = os.environ
    try:
        pinned = env_set_keys(dict(env))
    except Exception:                              # pragma: no cover - defensive
        pinned = frozenset()
    rows_table, table_note = _read_settings_rows(cfg)
    from tbot.storage.config_table import NOT_YET_READ as unread_keys

    rows: list[dict[str, Any]] = []
    for key, default in DEFAULTS.items():
        if not isinstance(default, bool):
            continue
        env_name = f"TBOT_{key.upper()}"
        # A mirrored key says what the REAL key says, and offers the real key's line.
        real = _MIRRORED_SWITCHES.get(key)
        if real is not None and isinstance(cfg.get(real), bool):
            value = cfg[real]
        else:
            value = cfg.get(key) if key in cfg else None
        known = isinstance(value, bool)
        # The line to put in .env names the REAL key; the row keeps its own name.
        line_name = f"TBOT_{real.upper()}" if real is not None else env_name
        if real is not None:
            source = f"mirrored from {real}"
        elif key in pinned:
            source = "environment"
        elif known and rows_table is not None and key in rows_table \
                and rows_table[key] == value:
            source = "settings table"
        elif known and value == default:
            source = "default"
        elif known:
            source = "unknown origin (not the built-in default, not set in the environment)"
        else:
            source = "unknown"
        label = _switch_label(value if known else None)
        on_line, off_line = f"{line_name}=true", f"{line_name}=false"
        detail: str | None = None
        if key == "chart_gate_enabled":
            detail = _chart_gate_mode_detail(cfg)
        elif key == "deliveries_blackout_intraday":
            detail = _earnings_blackout_detail(cfg, rows_table, env, now)
        rows.append({
            "name": key, "env": env_name, "kind": "config", "state": label,
            "source": source, "default": _switch_label(default),
            # A key the repository lists as unread is said to be unread: showing it
            # ON beside a description would claim it does something.
            "what": ("nothing reads this setting yet, so changing it does nothing"
                     if key in unread_keys else
                     _SWITCH_WHAT_BUILT[key](cfg) if key in _SWITCH_WHAT_BUILT else
                     _SWITCH_WHAT.get(key, "no description has been written for this switch yet")),
            "change_line": (off_line if label == "ON" else on_line if label == "OFF"
                            else f"{on_line} or {off_line}"),
            "mirror_of": real,
            "detail": detail})
    env_rows: list[dict[str, Any]] = []
    for env_name, what, on_line, off_line in _ENV_SWITCHES:
        value, detail = _env_switch_value(env_name, env)
        label = _switch_label(value)
        env_rows.append({
            "name": env_name.removeprefix("TBOT_").lower(), "env": env_name,
            "kind": "environment", "state": label,
            "source": "environment" if str(env.get(env_name, "")).strip() else "default",
            "default": None, "what": what,
            "change_line": (off_line if label == "ON" else on_line if label == "OFF"
                            else f"{on_line} or {off_line}"),
            "mirror_of": None,
            "detail": detail})
    # The environment-only switches lead: they arm the venue and the data sources, and
    # last in a 24-row table they sat below the fold of a scroll box (UI-2b follow-up).
    rows = env_rows + rows
    # Display grouping only (SEGREGATION step 4): one more key on each row, nothing else
    # changes. The row order stays as it is, so the environment-only rows still lead.
    for r in rows:
        r["group"] = _switch_group(r["name"])
    counts = {s: sum(1 for r in rows if r["state"] == s) for s in ("ON", "OFF", "UNKNOWN")}
    return {
        "available": True, "rows": rows, "counts": counts,
        "groups": _switch_groups(rows),
        # P-14 (RULES-13): the nine string modes, which no boolean row can show.
        "modes": _switch_modes(cfg, pinned, rows_table, _strategy_tiers_payload(state), now),
        "settings_copy_note": table_note,
        "cost_gate": _cost_gate_payload(cfg, env, rows_table),
        "computed_at": now.isoformat(),
        "note": ("Read from the configuration this process is running with. This page "
                 "changes nothing: to change a switch, put the line shown in .env and "
                 "restart. A TBOT_ line outranks a settings-table row."),
    }


# ---------------------------------------------------------- strategy status
# The three states the Features tab reports. Declared once so the endpoint,
# the row builder and the tests all name the same three strings rather than
# three independent copies that can drift apart.
STRATEGY_LIVE = "live"
STRATEGY_BUILT_OFF = "built_off"
STRATEGY_NOT_BUILT = "not_built"
STRATEGY_STATES = (STRATEGY_LIVE, STRATEGY_BUILT_OFF, STRATEGY_NOT_BUILT)


def _strategy_cfg_bool(cfg: Mapping[str, Any], key: str) -> bool:
    """The resolved value of a boolean switch, exactly as this process runs it.

    ``cfg`` is ``state.config`` -- already ``load_config()`` plus
    ``enforce_profile()``'s profile pins (``PROD_PINNED``, ``LONG_TERM_PINNED``,
    ``MACD_RSI_WATCH_PINNED``, ...), so a prod profile reads here exactly what
    it would trade on rather than a value this function reconstructs a second
    time. The only hand-written fallback is ``config.DEFAULTS`` itself, read
    live rather than copied, so a default that moves in ``config.py`` moves
    this row too without anyone remembering to update a list kept here.
    """
    return cfg.get(key, DEFAULTS.get(key)) is True


def _strategy_cfg_str(cfg: Mapping[str, Any], key: str) -> str:
    value = cfg.get(key, DEFAULTS.get(key))
    return "" if value is None else str(value)


def _strategy_status_rows(state: DashboardState) -> list[dict[str, Any]]:
    """One row per trading strategy or exit/risk feature this bot ships.

    Every ``status`` is computed from ``state.config`` -- the same resolved
    configuration ``/api/switches`` reads -- at request time, never asserted:
    flip the key that gates a row and the row flips with it, which is the
    difference between reading live config and shipping a list that goes
    stale the day a default changes. ``built_off`` covers two shapes CLAUDE.md
    section 4 both treats the same way: a dial shipped OFF
    (``loser_cut_enabled``) and a dial that is ON but only ever records rather
    than acting (``chart_gate_mode: record``; the SPY/QQQ watch, which places
    no real order at any setting of its flag). ``long_term`` additionally
    checks that a ``long_term_log`` is actually attached to this process,
    because a flag reading True while nothing is wired to record its lots is
    exactly the "the flag says true" failure this page exists to avoid
    (BLIND-RUN-BCD-W5 survivor 10, on the strategy lab and the Postgres
    mirror reading configuration rather than the process).
    """
    cfg = state.config or {}
    rows: list[dict[str, Any]] = []

    from tbot.learning.tier_promotion import STRATEGY_MODE_KEYS, tier_from_mode

    def _acts(strategy: str) -> bool:
        """Whether this strategy's mode may place an order (UI-N7, 20 Nov 2026): the exact string
        "act", read the way every other reader of the tier reads it (`tier_from_mode`). The
        catalogue read only `<strategy>_enabled`, so opening_drive and macd_rsi, which run in
        shadow mode and place no order, were drawn as LIVE."""
        key = STRATEGY_MODE_KEYS[strategy]
        return tier_from_mode(cfg.get(key, DEFAULTS.get(key))) == "paper"

    def _shadow_evidence(strategy: str, enabled_key: str) -> str:
        key = STRATEGY_MODE_KEYS[strategy]
        return (f"{enabled_key}=True but {key}={cfg.get(key, DEFAULTS.get(key))!r}: it reads the "
                "market and records graded what-ifs; it places no order at this tier.")

    opening_drive_on = _strategy_cfg_bool(cfg, "opening_drive_enabled")
    opening_drive_acts = opening_drive_on and _acts("opening_drive")
    rows.append({
        "name": "opening_drive",
        "description": ("Buys a TSLA call or put just after the open when "
                         "price, volume and option flow agree on a "
                         "direction."),
        "status": STRATEGY_LIVE if opening_drive_acts else STRATEGY_BUILT_OFF,
        "evidence": (f"opening_drive_enabled={opening_drive_on!r} in the running config."
                     if not opening_drive_on or opening_drive_acts
                     else _shadow_evidence("opening_drive", "opening_drive_enabled")),
    })

    macd_rsi_on = _strategy_cfg_bool(cfg, "macd_rsi_enabled")
    macd_rsi_acts = macd_rsi_on and _acts("macd_rsi")
    rows.append({
        "name": "macd_rsi",
        "description": ("Trades TSLA options off a MACD/RSI reversal signal "
                         "on 5-minute bars."),
        "status": STRATEGY_LIVE if macd_rsi_acts else STRATEGY_BUILT_OFF,
        "evidence": (f"macd_rsi_enabled={macd_rsi_on!r} in the running config."
                     if not macd_rsi_on or macd_rsi_acts
                     else _shadow_evidence("macd_rsi", "macd_rsi_enabled")),
    })

    long_term_on = _strategy_cfg_bool(cfg, "long_term_enabled")
    long_term_wired = getattr(state, "long_term_log", None) is not None
    if long_term_on and long_term_wired and not _acts("long_term"):
        long_term_status = STRATEGY_BUILT_OFF
        long_term_evidence = _shadow_evidence("long_term", "long_term_enabled")
    elif long_term_on and long_term_wired:
        long_term_status = STRATEGY_LIVE
        long_term_evidence = ("long_term_enabled=True and this process has a "
                               "long_term_log attached (the writer app.build() "
                               "wires the proposer to), so it can open and "
                               "track a lot (sold the same day while "
                               "long_term_same_day_only is on; carried to its "
                               "target, stop or max hold when it is off).")
    elif long_term_on:
        long_term_status = STRATEGY_BUILT_OFF
        long_term_evidence = ("long_term_enabled=True but no long_term_log is "
                               "attached to this process, so the flag alone "
                               "is not evidence the strategy can actually "
                               "record a lot.")
    else:
        long_term_status = STRATEGY_BUILT_OFF
        long_term_evidence = f"long_term_enabled={long_term_on!r} in the running config."
    rows.append({
        "name": "long_term",
        # UI-N7 (20 Nov 2026): the 27 Oct text ("2 to 4+ weeks ... instead of trading same-day") was
        # false from the restart of 18/19 Nov, when long_term_same_day_only came on (the paper default).
        "description": (
            "Buys a TSLA call or put 14 to 90 days out, aiming for a 15% gain, and sells it the "
            "same day (long_term_same_day_only is on)."
            if _strategy_cfg_bool(cfg, "long_term_same_day_only") else
            "Holds a TSLA call or put for 2 to 4+ weeks, aiming for a 15% gain, instead of "
            "trading same-day (long_term_same_day_only is off)."),
        "status": long_term_status,
        "evidence": long_term_evidence,
    })

    watch_on = _strategy_cfg_bool(cfg, "macd_rsi_watch_enabled")
    rows.append({
        "name": "macd_rsi_watch",
        "description": ("Records TSLA's pre-market MACD/RSI look and what a "
                         "second, learned profile would have done. It "
                         "places no order. SPY and QQQ were removed on "
                         "20 Nov 2026."),
        # Always built_off, at either value of the flag: the watcher
        # (`MacdRsiWatcher`) is wired into the cycle and "places no order" by
        # app.py's own comment, and nothing it writes is read by anything
        # that decides, so no setting of this flag can make this row LIVE.
        "status": STRATEGY_BUILT_OFF,
        "evidence": (f"macd_rsi_watch_enabled={watch_on!r}; wired into the "
                     "cycle every tick (app._run_macd_rsi_watcher), but it "
                     "is record-only by construction, not by this switch: "
                     "it has no order route at all."),
    })

    giveback_on = _strategy_cfg_bool(cfg, "giveback_enabled")
    rows.append({
        "name": "giveback_exit",
        "description": ("Sells a winning lot once the fresh bid gives back "
                         "a quarter of its peak gain from the highest bid "
                         "seen since the fill."),
        "status": STRATEGY_LIVE if giveback_on else STRATEGY_BUILT_OFF,
        "evidence": f"giveback_enabled={giveback_on!r} in the running config.",
    })

    chart_gate_on = _strategy_cfg_bool(cfg, "chart_gate_enabled")
    chart_gate_mode = _strategy_cfg_str(cfg, "chart_gate_mode")
    chart_gate_status = (STRATEGY_LIVE if chart_gate_on and chart_gate_mode == "veto"
                          else STRATEGY_BUILT_OFF)
    rows.append({
        "name": "chart_gate_macd_rsi",
        "description": ("Reads a candidate's own moving-average and RSI "
                         "channel before the opening drive buys it."),
        "status": chart_gate_status,
        "evidence": (f"chart_gate_enabled={chart_gate_on!r}, "
                     f"chart_gate_mode={chart_gate_mode!r} -- only "
                     "chart_gate_mode='veto' actually blocks a trade; "
                     "'record' logs the read and changes no decision."),
    })

    loser_cut_on = _strategy_cfg_bool(cfg, "loser_cut_enabled")
    rows.append({
        "name": "loser_cut",
        "description": ("Cuts a long lot early if it has not printed a bid "
                         "at least $5 above the price paid within 10 trading "
                         "minutes."),
        "status": STRATEGY_LIVE if loser_cut_on else STRATEGY_BUILT_OFF,
        "evidence": f"loser_cut_enabled={loser_cut_on!r} in the running config.",
    })

    quick_profit_on = _strategy_cfg_bool(cfg, "quick_profit_enabled")
    rows.append({
        "name": "quick_profit_exit",
        "description": ("Sells a winning lot early once it reaches a quick "
                         "profit target that scales with the price paid."),
        "status": STRATEGY_LIVE if quick_profit_on else STRATEGY_BUILT_OFF,
        "evidence": f"quick_profit_enabled={quick_profit_on!r} in the running config.",
    })

    blackout_mode = _strategy_cfg_str(cfg, "earnings_blackout_mode")
    rows.append({
        "name": "r17_same_day",
        "description": ("Allows a new position inside an earnings blackout window "
                         f"for {SAME_DAY_SCOPE}. It flattens every lot the "
                         "same session (paper only)."),
        "status": STRATEGY_LIVE if blackout_mode == "same_day" else STRATEGY_BUILT_OFF,
        "evidence": f"earnings_blackout_mode={blackout_mode!r} in the running config.",
    })

    protective_on = _strategy_cfg_bool(cfg, "protective_orders_enabled")
    rows.append({
        "name": "standing_sell_protective_stop",
        "description": ("Rests a real stop-limit order at the broker so a "
                         "position is still protected if this process stops "
                         "running."),
        "status": STRATEGY_LIVE if protective_on else STRATEGY_BUILT_OFF,
        "evidence": f"protective_orders_enabled={protective_on!r} in the running config.",
    })

    rows.append({
        "name": "multi_leg_spreads",
        "description": ("Multi-leg structures such as iron condors or "
                         "vertical spreads, named in research as a candidate "
                         "lead."),
        "status": STRATEGY_NOT_BUILT,
        "evidence": ("no config key, proposer or order path for a multi-leg "
                     "position exists anywhere in src/tbot; every strategy "
                     "here only ever buys a single long call or put."),
    })

    return rows


def _strategy_status_payload(state: DashboardState) -> dict[str, Any]:
    """The body of ``GET /api/strategy_status``. Never raises."""
    rows = _strategy_status_rows(state)
    counts = {s: sum(1 for r in rows if r["status"] == s) for s in STRATEGY_STATES}
    return {
        "available": True,
        "features": rows,
        "states": list(STRATEGY_STATES),
        "counts": counts,
        "note": ("Read from the configuration this process is running with, at "
                 "request time. `live` means the switch(es) that gate it are on "
                 "for this process's own profile; `built_off` means the code "
                 "exists and is wired into the cycle but is currently off, or "
                 "runs record-only and places no real order; `not_built` means "
                 "no implementation exists at all. This page changes nothing."),
    }


def _jev_readout(state: DashboardState, now: dt.datetime) -> dict[str, Any]:
    """The Jev sidecar's board, the hook's switches and today's hook outcomes.

    Read from the board file and the hook's own log in the data directory and from
    nothing else: no database, no model layer, no call. Absent is absent: a board
    that is missing, malformed or old says so and is never shown as healthy.
    ``board_age_s`` is the sidecar's own last write, so a dead sidecar is an old
    number here, drawn as stale by the page.
    """
    from tbot.risk.jev_hook import summary

    cfg = state.config or {}
    try:
        out = summary(cfg.get("data_dir"), now)
    except Exception as exc:                          # a panel never raises
        log.debug("jev board not readable", exc_info=True)
        out = {"available": False, "note": f"not readable: {type(exc).__name__}"}
    out["lower_enabled"] = cfg.get("llm_jev_lower_enabled") is True
    out["raise_enabled"] = False
    out["raise_note"] = "not built: a model may make the bot do less, never more"
    out["max_age_min"] = cfg.get("llm_jev_board_max_age_min")
    return out


# ---- positions, quote, chain age, calendar, mandate ----

def _days_to_expiry(occ_symbol: str, now: dt.datetime) -> int | None:
    """Whole calendar days from the market's Eastern date to the expiry.

    The exit rule's own count (``risk/exits.py``: ``days_left = (expiry -
    now.astimezone(ET).date()).days``), from the WALL CLOCK -- never from the
    chain's date, which at 08:00 on an expiry morning is still yesterday's
    session. ``None`` for a symbol that does not parse; never a raise.
    """
    from tbot.data.chain import parse_occ_symbol

    try:
        expiry = parse_occ_symbol(occ_symbol)[1]
    except (ValueError, TypeError):
        return None
    return (expiry - market_date(now)).days


def _regular_session_now(now: dt.datetime) -> bool:
    """Whether the regular session is on at this instant, from the exchange
    calendar. Not the vendor's word, and not the last check's flag: a loop that
    died at 15:59 must not keep an extended-hours chip hidden all evening."""
    session = session_for(market_date(now))
    return bool(session is not None and session.contains(now))


def _age_reason(snap, now: dt.datetime, floor: float | None) -> str | None:
    """Why the chain's age is what it is, from the same numbers as the floor.

    ``as fetched`` -- nothing beyond the claim; ``held since the last fetch`` --
    the claim plus the time this process has held the book exceeds the claim
    (the ordinary state between two fetches in session); ``market shut since the
    last close`` -- the exchange calendar's floor exceeds even that. Only the
    last one is a frozen market; the first two are not alarms.
    """
    claim = getattr(snap, "data_age_s", None) if snap is not None else None
    if claim is None or floor is None:
        return None
    ingest = getattr(snap, "ingest_ts", None)
    held = max(0.0, (now - ingest).total_seconds()) if ingest is not None else 0.0
    if floor > float(claim) + held + 1.0:
        return "market shut since the last close"
    if held > 1.0:
        return "held since the last fetch"
    return "as fetched"


def _chain_age_fields(state: DashboardState, snap, now: dt.datetime) -> dict[str, Any]:
    """The chain's age, exactly as `/api/market` serves it, for any payload
    built off the same snapshot -- so each caption carries the age of its OWN
    tables."""
    floor = _age_at_least_s(snap, now)
    return {
        "snapshot_ts": snap.snapshot_ts.isoformat(),
        "data_age_s": snap.data_age_s,
        "age_at_least_s": floor,
        "age_is_measured": snap.age_is_measured,
        "age_reason": _age_reason(snap, now, floor),
        "stale": (floor if floor is not None else snap.data_age_s) > float(
            state.config.get("max_chain_staleness_s", 1200)),
    }


def _chain_ceiling_note(text: str, config: Mapping[str, Any] | None) -> str:
    """The chain router's sentence, with the orders gate's limit beside it when the two differ.

    UIS-9 (20 Nov 2026). The router says "past the 20-minute ceiling" (its own `max_age_s`, 1200 s),
    while R9 and the STALE mark use `max_chain_staleness_s`, which the application clamps to 300 s. The
    sentence is the router's (a data module), so this adds the other number rather than rewriting it.
    Nothing is added when the sentence names no ceiling, when the limit cannot be read as a number, or
    when the two agree.
    """
    match = re.search(r"past the (\d+)-minute ceiling", text)
    if match is None:
        return text
    raw = (config or {}).get("max_chain_staleness_s")
    if isinstance(raw, bool) or not isinstance(raw, (int, float)) or not math.isfinite(raw) or raw <= 0:
        return text
    router_s = int(match.group(1)) * 60
    if abs(float(raw) - router_s) < 1.0:
        return text
    also = ", so this book is past that limit too" if float(raw) < router_s else ""
    return (f"{text} (the orders gate, R9, refuses a book older than {float(raw):.0f} s{also}; "
            f"{router_s // 60} minutes is only the router's own ceiling)")


def _calendar_payload(now: dt.datetime) -> list[dict[str, Any]]:
    """Each calendar's coverage, for the news panel and the header's chip.

    Read with ``quiet=True``: the warning sentence is still built and returned,
    but neither logged nor recorded as said. Unflagged, a page poll on the web
    thread could log the day's WARNING and take the loop's once-a-day slot for
    it -- a GET that changes state the loop reads.

    ``refuses_new_positions_when_blind`` is True for earnings only: R17 refuses
    every new position once the earnings calendar goes blind, while a deliveries
    or macro lapse refuses nothing (the engine only records a red check error).
    """
    from tbot.data.events import (
        deliveries_coverage,
        earnings_coverage,
        macro_schedule_coverage,
    )

    out = []
    for kind, fn, refuses in (("earnings", earnings_coverage, True),
                              ("deliveries", deliveries_coverage, False),
                              ("macro", macro_schedule_coverage, False)):
        cov = fn(now, quiet=True)
        ev = cov.event
        out.append({
            "kind": kind, "covered": cov.covered,
            "next": ({"name": ev.name, "when": ev.when.isoformat(),
                      "confirmed": ev.confirmed, "source": ev.source}
                     if ev is not None else None),
            "warning": cov.lead_time_warning,
            "lapse": cov.gap,
            "refuses_new_positions_when_blind": refuses,
        })
    return out


# ---- the capital ledger: money added, taken out or moved back into trading ----
#
# CAPITAL-UI (docs/audit/research/capital-ledger.md section 4.7 and its red team).
# Display only. Every figure below is computed here from the ledger's capital table, the
# round trips and ONE read of the live book; the page adds up nothing of its own and has
# no control. The table is READ (never written: the operator's command is the only
# writer, and this module does not import it).

RUNNING_BALANCE_LABEL = "realised book (at cost)"
"""What the Trades list's per-row balance IS. It is the starting capital, plus every
counted round trip's net after fees, plus the cash of every applied deposit and
withdrawal. It is neither cash nor marked equity: while another position is open it is
larger than ``/api/account.cash`` by what that position cost (the red team measured it
on 29 of 44 closes of the recorded ledger). It equals the cash only on a flat book."""

_BALANCE_BASIS = (
    "Realised book at cost: the starting capital, plus the net after fees of every "
    "round trip the mandate counts, plus money added, minus money taken out. It is "
    "not marked to market, so while another position is open it is higher than the "
    "account's cash by that position's cost; on a flat book the two are equal. A "
    "release of banked profit moves money inside the account and leaves it unchanged.")


def _book_of(pf):
    """ONE read of the live book (a ``Book``), or ``pf`` itself when it carries none.

    ``Portfolio.book`` is the account at a single instant; its docstring says a reader
    that needs more than one number takes it once. ``/api/account`` used to ask the
    portfolio seven questions in a row, and the loop thread rebinds the book on every
    fill and every capital event, so a read could pair the new cash with the old float.
    """
    return (getattr(pf, "book", None) or pf) if pf is not None else None


def _book_float(pf, book) -> float | None:
    """The float in force on this book, or ``None`` when it carries none."""
    value = getattr(book, "float_amount", None)
    if value is None and pf is not None:
        value = getattr(pf, "float_amount", None)
    return None if value is None else float(value)


def _effective_float(state: DashboardState) -> float | None:
    """The mandate the engine is sizing against, not the number in the settings table.

    With no capital event applied this IS the configured ``capital`` (so the figure is
    byte-identical to what every panel served before the ledger existed). Once money has
    been added, taken out or released, the book's float has moved and the configured
    figure is stale; ``/api/webull`` served it as "Float (ours)" regardless.
    """
    raw = state.config.get("capital")
    configured = float(raw) if raw is not None else None
    pf = state.portfolio
    book = _book_of(pf)
    if book is not None and tuple(getattr(book, "capital", ()) or ()):
        live = _book_float(pf, book)
        if live is not None:
            return live
    return configured


def _applied_cents(book, kinds: tuple[str, ...]) -> int:
    return sum(int(c.amount_cents) for c in (getattr(book, "capital", ()) or ())
               if c.kind in kinds)


def _capital_unknown_why(state: DashboardState) -> str | None:
    """Why the capital record cannot be trusted right now, or ``None`` when it can.

    ``capital_record_unknown`` is set at boot when the capital table could not be read:
    the book was then built WITHOUT the events, so a missing withdrawal would overstate
    every figure. It clears when the loop's next strict read succeeds.
    """
    if state.config.get("capital_record_unknown"):
        return ("the capital record could not be read when the bot started, so a deposit "
                "or a withdrawal may be missing from every figure here")
    return None


def _capital_block(state: DashboardState, pf, book, marks) -> dict[str, Any]:
    """``/api/account.capital``: where the book's money came from. One book, one instant."""
    enabled = bool(state.config.get("capital_events_enabled", True))
    unknown = _capital_unknown_why(state)
    if book is None or not hasattr(book, "capital"):
        return {"available": False, "enabled": enabled,
                "why": "this book carries no capital record"}
    if unknown is not None:
        return {"available": False, "enabled": enabled, "why": unknown}
    applied = tuple(book.capital or ())
    raw_starting = getattr(pf, "starting_cash", None)
    starting = float(raw_starting if raw_starting is not None
                     else state.config.get("capital") or 0.0)
    added = _applied_cents(book, ("deposit",)) / 100.0
    taken_out = _applied_cents(book, ("withdrawal",)) / 100.0
    released = _applied_cents(book, ("reserve_release",)) / 100.0
    contributed = starting + added - taken_out
    open_cost = sum(p.cost_basis() for p in book.open_positions)
    at_cost = float(book.cash) + open_cost
    refusals = dict(getattr(pf, "capital_refusals", None) or {})
    last = None
    if applied:
        newest = max(applied, key=lambda c: c.recorded_at)
        last = {"kind": newest.kind, "amount": round(newest.amount, 2),
                "at": newest.recorded_at.astimezone(ET).isoformat(),
                "effective_date": newest.effective_date.isoformat()}
    steps = [{"effective_date": c.effective_date.isoformat(), "kind": c.kind,
              "cash": round(c.cash_cents / 100.0, 2)}
             for c in sorted(applied, key=lambda c: c.recorded_at)
             if c.kind in ("deposit", "withdrawal")]
    return {
        "available": True,
        "enabled": enabled,
        "starting": round(starting, 2),
        "added": round(added, 2),
        "taken_out": round(taken_out, 2),
        "released": round(released, 2),
        "contributed": round(contributed, 2),
        "events": len(applied),
        # Rows the loop read and did NOT apply. With the switch off nothing is read, so the
        # count is unknown and said so (None), never a reassuring zero.
        "not_applied": len(refusals) if enabled else None,
        "last": last,
        # The book, at cost, as the Trades list's last row reads it, and what trading alone
        # made of it. Served so the Account panel prints them instead of adding them up.
        "book": round(at_cost, 2),
        "trading_net": round(at_cost - contributed, 2),
        "label": RUNNING_BALANCE_LABEL,
        # Each applied deposit and withdrawal with the Eastern date it counts from, so the
        # equity chart can step its line where the money moved.
        "steps": steps,
    }


def _per_trade_cap(state: DashboardState, book, marks) -> tuple[float | None, str | None]:
    """The dollar cap the proposer ranks under, and a sentence that says what it rests on.

    ``affordable_cap`` itself, handed the one book this request already took. ``(None,
    None)`` when it cannot be computed (a configuration without the sizing keys): a cap is
    not a figure to invent.
    """
    try:
        cap = float(affordable_cap(state.config, book, marks))
        frac = float(state.config["max_position_fraction"])
        base = max(0.0, min(float(book.float_equity(marks)), float(book.float_equity(None))))
        hard = per_contract_ceiling(state.config)
    except Exception:                                  # a panel never raises
        return None, None
    if not math.isfinite(cap):
        return None, None
    ceiling = f", at most ${hard:,.2f}" if math.isfinite(hard) else ""
    return round(cap, 2), f"{frac:.0%} of the ${base:,.2f} trading base{ceiling}"


def _long_term_cap(config: Mapping[str, Any] | None) -> dict[str, Any] | None:
    """``long_term``'s own per-contract cap and capital envelope from the running configuration."""
    cfg = config or {}

    def number(key: str) -> float | None:
        value = cfg.get(key, DEFAULTS.get(key))
        if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value):
            return None
        return float(value)

    per_contract = number("long_term_max_cost_per_contract")
    envelope = number("long_term_capital_dollars")
    if per_contract is None or envelope is None:
        return None
    # P14 (review, 21 Nov 2026): R2 reads a per-contract cap of zero (or less) as NO ceiling
    # (`per_contract_ceiling`) and R21 reads a zero envelope as none, so `None` here means "no ceiling" and
    # is not drawn as "$0.00". An unreadable dial is the whole value `None`, above.
    return {"enabled": cfg.get("long_term_enabled", DEFAULTS.get("long_term_enabled")) is True,
            "per_contract": per_contract if per_contract > 0 else None,
            "envelope": envelope if envelope > 0 else None}


def _trades_capital(state: DashboardState, ordered: Sequence, limit: int) -> dict[str, Any]:
    """The running balance, the capital rows and the order they sit in, for ``/api/trades``.

    ``ordered`` is EVERY closed round trip, newest first. The balances are cumulative, so
    they are computed over all of them and only then cut to the ``limit`` rows the page
    shows: a balance computed over the newest hundred would start from the wrong place.
    Chronology is by PARSED instants (``capital_timeline``), never by text.

    Never raises, and never serves an unknown as zero: a capital table that could not be
    read, a book nobody has published, or a record the boot could not read each make the
    running amount ``available: false`` with the reason, every balance ``None``, and the
    page says so.
    """
    cfg = state.config
    enabled = bool(cfg.get("capital_events_enabled", True))
    pf = state.portfolio
    book = _book_of(pf)
    n = len(ordered)
    chrono = list(reversed(ordered))
    raw = getattr(pf, "starting_cash", None) if pf is not None else None
    if raw is None:
        raw = cfg.get("capital")
    starting = float(raw) if raw is not None else None

    why = _capital_unknown_why(state)
    events = None
    if why is None:
        try:
            events = load_capital_events(state.conn, strict=True)
        except Exception as exc:                    # unreadable is not empty
            why = (f"the capital table could not be read ({type(exc).__name__}), so a "
                   "deposit or a withdrawal may be missing from every balance")
    if why is None and starting is None:
        why = "no starting capital is known to this page"
    if why is None and book is None and events:
        why = ("no book is published to this page yet, so which capital events were "
               "applied is unknown")
    unavailable = why is not None
    applied_keys = ({c.event_key for c in (getattr(book, "capital", ()) or ())}
                    if book is not None else set())
    refusals = dict(getattr(pf, "capital_refusals", None) or {}) if pf is not None else {}
    if unavailable:
        refusals = {e.event_key: why for e in (events or [])}
        applied_keys = set()
    try:
        tl = capital_timeline(chrono, events or [], applied_keys,
                              starting if starting is not None else 0.0,
                              enabled=enabled, refusals=refusals, complete=True)
    except Exception:                               # a panel never raises
        log.exception("the capital timeline could not be built")
        tl = capital_timeline(chrono, [], set(), starting or 0.0, enabled=enabled,
                              complete=True)
        why, unavailable = "the capital timeline could not be built", True

    trips = [dict(tl["trips"][n - 1 - i]) for i in range(n)]            # newest first again
    entries = []
    for e in tl["timeline"]:
        e = dict(e)
        if e["kind"] == "trade":
            e["trade"] = n - 1 - e["trade"]
        entries.append(e)
    if limit < n:                                   # the window the page shows
        cutoff = ordered[limit - 1].closed_at
        kept = []
        for e in entries:
            if e["kind"] == "trade":
                if e["trade"] < limit:
                    kept.append(e)
            elif e["kind"] == "start":
                continue
            else:
                at = _parse_instant(e.get("at"))
                if at is None or at >= cutoff:
                    kept.append(e)
        entries = kept
    running = dict(tl["running"])
    if unavailable:
        running.update({"available": False, "why": why, "book_now": None})
        if starting is None:
            running["starting"] = None
        for row in trips:
            row["balance_after"] = None
        for e in entries:
            if "balance_after" in e:
                e["balance_after"] = None
            if "balance_before" in e:
                e["balance_before"] = None
            if e["kind"] not in ("trade", "start"):
                e["text"] = f"recorded, whether it was applied is unknown: {why}"
        entries = [e for e in entries if e["kind"] != "start"]
    running["label"] = RUNNING_BALANCE_LABEL
    running["basis"] = _BALANCE_BASIS
    return {"rows": trips, "running": running, "timeline": entries}


def _mandate_basis(pf) -> dict[str, Any] | None:
    """What the mandate counts, served from the Portfolio's exclusion record.

    ``None`` when the book carries no record (not built by the ledger replay):
    unknown is not "counts every fill". Never recomputed here -- the record is
    the replay's, immutable, and describes the ledger as it stood at boot. On a
    store that is not a real desk the object is just ``real_desk: false`` and
    ``counts: every_fill``, and the shift and not-counted keys are absent, never
    zero-filled.
    """
    ex = getattr(pf, "mandate_exclusion", None) if pf is not None else None
    if ex is None:
        return None
    if not ex.real_desk:
        return {"real_desk": False, "counts": "every_fill"}
    return {
        "real_desk": True,
        "counts": "real_venue_fills_only",
        "not_counted": {
            "fills": ex.fills, "round_trips": ex.round_trips,
            "net": ex.net, "cross_venue_sells": ex.cross_venue_sells,
            "real_fills_without_counted_lot": ex.real_fills_without_counted_lot,
        },
        "shift": {"cash": ex.shift_cash, "reserve": ex.shift_reserve,
                  "float_equity": ex.shift_float_equity},
        "as_of": ex.as_of.isoformat() if ex.as_of is not None else None,
    }


def _book_age_s(view: CycleView, symbol: str) -> float | None:
    """The age ``Mark.effective_age_s`` gives a cycle's mark for ``symbol``, or ``None`` when unknown.

    That number is the engine's own, the one ``/api/freshness`` serves: the book's age for a
    recorded mark, and the age of the correction spot for a shifted one (what now sets its level).
    A contract with no detail row, a missing, non-numeric, negative, NaN or infinite age is
    unknown: unknown is not fresh.
    """
    row = view.marks_detail.get(symbol) if view.marks_detail else None
    age = getattr(row, "effective_age_s", None)
    if isinstance(age, bool) or not isinstance(age, (int, float)):
        return None
    age = float(age)
    return age if math.isfinite(age) and age >= 0.0 else None


def _cycle_mark_date(view: CycleView, symbol: str,
                     now: dt.datetime) -> tuple[dt.datetime | None, float | None]:
    """``(dated, book_age_s)`` for a cycle's mark of ``symbol``, or ``(None, None)`` when unknown.

    A cycle's mark is as old as the BOOK it was read from, not as old as the cycle (G13, 17 Nov
    2026: for 69 cycles the held lots were marked off the 09:16 pre-open book, up to 4,933 s old,
    and the page dated each mark with the cycle's own instant and called it fresh). The book's age
    was measured when ``get_marks`` ran (``view.marks_detail_at``), so the book's date is that
    instant minus the age. A view with no such instant falls back to the cycle's own instant,
    which is EARLIER than the read, so the date is older than the truth and never younger. The
    instant is capped at ``now``: a clock that ran ahead must not make a mark younger than the age
    the engine measured ("a measurement makes the book look older, never younger", CLAUDE.md
    sections 2 and 7).
    """
    age = _book_age_s(view, symbol)
    base = view.marks_detail_at or view.at
    if age is None or base is None or base.tzinfo is None:
        return None, None
    try:
        return min(base, now) - dt.timedelta(seconds=age), age
    except (OverflowError, ValueError):
        return None, None


def _watch_mark_dating(watch: WatchReading, quote: WatchedQuote | None,
                       now: dt.datetime) -> tuple[dt.datetime, float, float | None]:
    """``(dated, age_s, quote_age_s)`` for the watch's mark of one contract.

    The mark is dated by the OLDER of when this machine received the quote and when the venue
    says it last changed: the receipt time says when we ASKED, the venue's stamp is the only
    measured evidence of the content's age, and "a measurement makes the book look older, never
    younger" (CLAUDE.md sections 2, 7). A quote whose own stamp is older than the exits'
    fresh-bid bound never arrives here (`judge_held_quote` makes it a gap).
    """
    received_age = max(0.0, (now - watch.at).total_seconds())
    quoted_at = quote.quoted_at if quote is not None else None
    quote_age = None if quoted_at is None else max(0.0, (now - quoted_at).total_seconds())
    age = received_age if quote_age is None else max(received_age, quote_age)
    dated = watch.at if quoted_at is None else min(watch.at, quoted_at)
    return dated, age, quote_age


def _marks_with_watch(state: DashboardState, view: CycleView, now: dt.datetime):
    """The marks a request should price the book with, and where each came from (HELD-WATCH-A, G13).

    Returns ``(marks, meta)``. ``meta(symbol)`` answers the keys a row carries: ``marked_at`` (the
    instant the mark's price was quoted), ``mark_age_s``, ``mark_source`` (``watch`` or ``cycle``),
    ``mark_stale``, and the watch's own ``received_at`` / ``quote_stamp`` / ``quote_age_s``, with
    ``mark_basis`` in words. It is served with the watch OFF too: a cycle's mark is labelled with
    its own age whether or not a watch exists (G13, 17 Nov 2026).

    **Each mark is dated by its own book.** A cycle mark is dated ``marks_detail_at`` minus that
    contract's ``Mark.effective_age_s`` (see :func:`_cycle_mark_date`), never by the cycle's own
    instant: a cycle that ran a second ago on a book 80 minutes old has a mark 80 minutes old. A
    mark whose age is unknown is stale with no age, never fresh. ``mark_stale`` is judged on that
    age against twice the cycle length.

    **Newer wins, per contract.** A held contract takes the WATCH's mark only where its date
    (the older of receipt and the venue's stamp) is newer than the date of the cycle's mark for
    that contract, or where the cycle's mark has no known date, or where the cycle has no mark for
    it. It used to compare the watch's time with the cycle's own instant, so a cycle that
    published a mark 80 minutes old replaced a watch mark seconds old. A stopped watch's last
    mark keeps its true, growing age and is replaced the moment a cycle carries a newer one. The
    cycle's ``snapshot`` and every other part of the view are never replaced: this overlays
    prices on the way out and nothing else. A lot with no mark at all has no age (``None``) and no
    stale flag: there is nothing to date; ``/api/account`` names it in ``unpriceable``.

    With nothing published by the watch ``marks`` is ``view.marks`` itself, the very same object.
    Never raises: a reading that is not a reading leaves the cycle's marks, labelled the
    cycle's. Display only: no exit, order or engine code reads this.
    """
    cycle_at = view.at
    try:
        cycle_stale_s = 2.0 * float(state.config.get("cycle_seconds", 60) or 60)
    except Exception:                          # the label is display; its threshold has a default
        cycle_stale_s = 120.0
    watch = getattr(state, "watch", None)
    marks: Mapping[str, float] = view.marks
    taken: dict[str, WatchedQuote | None] = {}
    if watch is not None:
        try:
            merged = dict(view.marks)
            if watch.at is not None:
                for sym, value in watch.marks.items():
                    quote = watch.quotes.get(sym)
                    if sym in view.marks:
                        cycle_dated, _ = _cycle_mark_date(view, sym, now)
                        watch_dated, _, _ = _watch_mark_dating(watch, quote, now)
                        if cycle_dated is not None and not watch_dated > cycle_dated:
                            continue            # the cycle's mark is as new as the watch's, or newer
                    merged[sym] = value
                    taken[sym] = quote
            if taken:
                marks = merged
        except Exception:                   # the overlay is display; it never takes a panel down
            log.exception("the held-watch overlay could not be applied; the cycle's marks stand")
            watch, marks, taken = None, view.marks, {}

    def watch_meta(symbol: str) -> dict[str, Any]:
        q = taken[symbol]
        dated, age, quote_age = _watch_mark_dating(watch, q, now)
        stamp = q.stamp if q is not None else "unstamped"
        basis = (f"the venue's snapshot, received {watch.at.astimezone(ET):%H:%M:%S} ET "
                 f"between cycles")
        if q is not None:
            basis += f", bid {q.bid:.2f} / ask {q.ask:.2f}"
        if stamp == "stamped" and q is not None and q.quoted_at is not None:
            changed = max(0.0, (watch.at - q.quoted_at).total_seconds())
            basis += (f"; the venue stamped the quote's last change {changed:.0f}s "
                      f"before that, so the mark is dated by that stamp")
        elif stamp == "future":
            basis += ("; the venue stamped this quote in the FUTURE of this machine's "
                      "clock, a wrong stamp: its age is unknown and the age shown is "
                      "only when it was received")
        else:
            basis += ("; the venue did not stamp it, so its age is unknown and the age "
                      "shown is only when it was received")
        return {"marked_at": dated.isoformat(), "received_at": watch.at.isoformat(),
                "mark_age_s": round(age, 1), "mark_source": "watch",
                "mark_stale": age > WATCH_MARK_STALE_S, "quote_stamp": stamp,
                "quote_age_s": None if quote_age is None else round(quote_age, 1),
                "mark_basis": basis}

    def cycle_meta(symbol: str) -> dict[str, Any]:
        none = {"marked_at": None, "received_at": None, "mark_age_s": None,
                "quote_stamp": None, "quote_age_s": None}
        if symbol not in marks:
            return {**none, "mark_source": None, "mark_stale": None,
                    "mark_basis": "no mark for this contract from the cycle or the watch"}
        if cycle_at is None:
            # A mark with no cycle to date it by: unknown is stale, never fresh and never `None`.
            return {**none, "mark_source": "cycle", "mark_stale": True,
                    "mark_basis": ("no cycle has published a mark yet, so this mark has no "
                                   "instant to be dated by: its age is unknown and it is called "
                                   "stale")}
        watch_note = ("the watch has no newer reading of this contract" if watch is not None
                      else "the held-position watch is not publishing")
        dated, book_age = _cycle_mark_date(view, symbol, now)
        if dated is None:
            return {**none, "mark_source": "cycle", "mark_stale": True,
                    "mark_basis": (f"the cycle of {cycle_at.astimezone(ET):%H:%M:%S} ET; the age "
                                   f"of the book it priced this contract from is unknown, so "
                                   f"the mark is called stale and no age is shown; "
                                   f"{watch_note}")}
        age = max(0.0, (now - dated).total_seconds())
        kind = getattr(view.marks_detail.get(symbol), "basis", None)
        # By basis, because `effective_age_s` is the age of different things: the book for a
        # recorded mark, the correction spot for a shifted one (G13 review F3).
        source = "corrected to a spot print" if kind == "shifted" else "priced off a book"
        return {**none, "marked_at": dated.isoformat(), "mark_age_s": round(age, 1),
                "mark_source": "cycle", "mark_stale": age > cycle_stale_s,
                "mark_basis": (f"the cycle of {cycle_at.astimezone(ET):%H:%M:%S} ET, {source} "
                               f"that was {book_age:.0f}s old when the cycle read it, so dated "
                               f"{dated.astimezone(ET):%H:%M:%S} ET; {watch_note}")}

    def meta(symbol: str) -> dict[str, Any]:
        try:
            return watch_meta(symbol) if symbol in taken else cycle_meta(symbol)
        except Exception:                   # a label is display; it never takes a panel down
            log.exception("the age of the mark for %s could not be worked out", symbol)
            return {"marked_at": None, "received_at": None, "mark_age_s": None,
                    "mark_source": None, "mark_stale": True, "quote_stamp": None,
                    "quote_age_s": None, "mark_basis": "the age of this mark could not be worked out"}

    return marks, meta


def _drawdown_marks_note(state: DashboardState, pf, now: dt.datetime) -> dict[str, Any]:
    """Where the Drawdown panel's marked figures came from, for ``/api/drawdown`` (P-5, UIS-3, 21 Nov 2026).

    The engine's drawdown and kill-switch gates read the CYCLE's marks, so the panel's marked float equity is
    priced off them as well and this panel is NOT repriced off the held watch: a drawdown drawn off the watch
    beside a gate that reads the cycle would show a number the gate does not use. Instead it says so: the cycle's
    instant, the age of the oldest held lot's mark (each dated by its own book, :func:`_cycle_mark_date`), the
    lots whose mark has no known age (unknown is not zero), and the lots for which the watch holds a NEWER mark
    that the gate does not use. Display only; never raises."""
    view = state.view
    out: dict[str, Any] = {"basis": "cycle", "cycle_at": view.at.isoformat() if view.at else None,
                           "oldest_age_s": None, "unknown_age": [], "watch_newer": [], "held": 0,
                           "note": ("the halt and the kill switch are judged on the cycle's own marks, so the "
                                    "marked figures here are too; the held watch's newer prices are not used")}
    try:
        held = [p.occ_symbol for p in pf.open_positions]
        out["held"] = len(held)
        ages = []
        watch = getattr(state, "watch", None)
        for sym in held:
            dated, age = _cycle_mark_date(view, sym, now)
            if dated is None or age is None:
                out["unknown_age"].append(sym)
            else:
                ages.append(max(0.0, (now - dated).total_seconds()))
            if (watch is not None and watch.at is not None and sym in watch.marks
                    and (dated is None or _watch_mark_dating(watch, watch.quotes.get(sym), now)[0] > dated)):
                out["watch_newer"].append(sym)
        out["oldest_age_s"] = round(max(ages), 1) if ages else None
    except Exception:                          # a note is display; it never takes the panel down
        log.exception("the Drawdown panel's mark note could not be worked out")
        out["oldest_age_s"] = None
        out["unreadable"] = True
    return out


def _watch_health_row(state: DashboardState, now: dt.datetime) -> dict[str, Any] | None:
    """The watch as one more row of ``/api/health``, or ``None`` when it never published.

    Display only: it is built here, from the reading, and is not in the source registry, so it
    cannot move the capability ladder. It carries exactly the keys every other row does, so the
    page's one row renderer draws it. ``healthy`` means ticking with a fresh reading; ``degraded``
    means it says it is ticking and has gone quiet, or its last tick could not read; ``unknown``
    is what a watch that is not asking is, with the reason in ``detail`` -- idle on a flat book is
    not a fault and is not painted as one.
    """
    watch = getattr(state, "watch", None)
    if watch is None:
        return None
    try:
        age = (None if watch.at is None
               else max(0.0, (now - watch.at).total_seconds()))
        quiet_after = max(3.0 * watch.interval_s, WATCH_MARK_STALE_S)
        if watch.state == "on":
            gone_quiet = age is None or age > quiet_after
            status = "degraded" if gone_quiet or watch.skipped else "healthy"
        else:
            status = "unknown"
        # HELD-READ-EVERY-5S (22 Nov 2026): a refusal of access means no held price check can work. It is the one
        # reading drawn RED (the producer, ``WebullQuotes``, shares the words through ``tbot.data.held_read``); a
        # rate-limit wait is "degraded" like any tick that sent nothing. Words only: no new field, route or control.
        if HELD_REFUSED_WORDS in " ".join(x for x in (watch.reason, watch.skipped) if x):
            status = "dead"
        parts = [f"held watch {watch.state}"]
        if watch.reason:
            parts.append(watch.reason)
        if watch.skipped:
            parts.append(f"last tick skipped: {watch.skipped}")
        if watch.window_used is not None and watch.window_cap is not None:
            parts.append(f"option window {watch.window_used}/{watch.window_cap}")
        if watch.spot is not None:
            parts.append(f"TSLA {watch.spot:.2f}")
        parts.append(f"{watch.ticks} tick(s) this process every {watch.interval_s:g}s")
        return {
            "source": "held_watch",
            "status": status,
            "critical": False,
            "sparse": False,
            "staleness_s": age,
            "effective_staleness_s": age,
            "staleness_basis": ("wall clock since the watch last received a held quote; "
                                "not a source the ladder reads"),
            "expected_gap_s": watch.interval_s,
            "consecutive_failures": watch.failures,
            "consecutive_unusable": 0,
            "unusable_limit": None,
            "detail": "; ".join(parts),
        }
    except Exception:
        log.exception("the held-watch health row could not be built")
        return None


def create_app(state: DashboardState) -> FastAPI:
    app = FastAPI(title="Trading-Bot command centre", docs_url="/api/docs")
    app.add_middleware(_SecurityHeaders, docs_paths=frozenset(
        p for p in (app.docs_url, app.redoc_url,
                    app.swagger_ui_oauth2_redirect_url) if p))

    @app.exception_handler(Exception)
    async def _unhandled(request, exc):
        # An unhandled error is answered outside the middleware stack, so the
        # headers are put on it here. Same status and body as Starlette's own;
        # the exception is still re-raised after the response, and logged.
        return PlainTextResponse(
            "Internal Server Error", status_code=500,
            headers={**_SECURITY_HEADERS, "Content-Security-Policy": _PAGE_POLICY})

    @app.get("/api/status")
    def status() -> dict[str, Any]:
        now = dt.datetime.now(dt.UTC)
        session = session_for(now.astimezone(ET).date())
        view = state.view
        last = view.cycle
        # A fresh heartbeat says the loop ran a cycle a moment ago. It does not say it
        # has been running: on 16 Oct 2026 a host that slept for six hours woke, ran one
        # cycle, and this route read `live: true` over a session in which it had run
        # five. `live` is therefore the heartbeat AND the cadence not being `asleep`,
        # and `run_state` says `asleep` in the same case (the page draws the cadence
        # banner for it, not "BOT NOT RUNNING": the loop is turning again, it just was
        # not). A stale heartbeat keeps its own, harsher word.
        cad = _cadence_payload(state)
        asleep = cad is not None and cad.get("state") == "asleep"
        run_state = state.run_state
        if asleep and run_state in ("live", "starting"):
            run_state = "asleep"
        return {
            "live": state.is_live and not asleep,
            "heartbeat_age_s": _age(state.last_heartbeat),
            "run_state": run_state,
            # The loop's own rhythm: cycles in the last 30 minutes against the number
            # expected, the longest gap, the age of the last cycle, the state and since
            # when, the thresholds it was judged against, the host's power state and the
            # last gap it closed. Absent only when no guard is wired.
            "cadence": cad,
            # Every strategy's tier as the last cycle re-read it (R3a-F4): the global strip's
            # "Paused by you" reads this, because `config` below is the boot copy.
            "strategy_tiers": _strategy_tiers_payload(state),
            "level": str(last.level) if last else None,
            # None before any cycle has looked: "nobody has checked" is not a
            # measured "closed" (BLIND-RUN-BCD-W5, survivor 61).
            "market_open": bool(last.market_open) if last else None,
            # Whether the page the operator is reading is one cycle or two.
            # Staleness has always been reported here; a torn read is the same
            # class of lie and had no way to be seen at all.
            "view": view.as_json(),
            "session": (
                {
                    "open": session.open.isoformat(),
                    "close": session.close.isoformat(),
                    "early_close": session.is_early_close,
                }
                if session else None
            ),
            "dry_run": state.config.get("dry_run", True),
            "capital": state.config.get("capital"),
            # The float the engine is sizing against right now, beside the configured
            # figure: they differ once money has been added, taken out or released.
            "float": _effective_float(state),
            "symbol": state.config.get("symbol"),
            "cycles": len(view.cycles),
            # Which objective function is in force. An operator must be able to
            # see this without reading `.env`: paper is permitted to lose 80% of
            # the float buying observations, prod is capped at 30%, and the two
            # look identical from every other panel on this page. Served beside
            # the loss limits themselves so the claim can be checked rather than
            # trusted -- a badge reading "prod" above a 0.80 drawdown halt is
            # the failure this exists to make visible.
            "profile": state.config.get("profile", PAPER),
            "drawdown_halt_fraction": state.config.get("drawdown_halt_fraction"),
            "kill_switch_daily_loss_fraction":
                state.config.get("kill_switch_daily_loss_fraction"),
            # PAPER-LOSS-HALTS-OFF (18 Nov 2026): whether the three loss halts and R7 are OFF on
            # this paper profile, from the SAME fail-closed readers the engine uses. The limits
            # chip above reads these so a 0.80 drawdown halt that stops nothing is not shown as a
            # brake that is on.
            "paper_halts_off": paper_loss_halts_off(state.config),
            "paper_r7_off": paper_r7_off(state.config),
        }

    @app.get("/api/drawdown")
    def drawdown() -> dict[str, Any]:
        """The float, the reserve, how far the halt is, and how to clear it.

        Four numbers and a command, and every one is here because a warning that
        states a condition without the numbers behind it or the act that ends it
        gets read once. The panel is the operator's only view of a control that
        deliberately does not resolve itself.

        ``available`` false is "this page has nothing to tell you", which is not
        the same as "nothing is halted" and must not render as calm.

        Read only. There is no route that arms or clears this, by design.
        """
        pf = state.portfolio
        halt = state.drawdown_halt
        # PAPER-LOSS-HALTS-OFF (18 Nov 2026): said on every answer, from the same fail-closed
        # readers the engine uses. While True the numbers below are READINGS: the engine does not
        # arm, write or obey a latch, so `breached`, `latched` and `armed` describe a book or a
        # file that stops nothing, and the page must not draw them as a halt.
        paper_flags = {"paper_halts_off": paper_loss_halts_off(state.config),
                       "paper_r7_off": paper_r7_off(state.config)}
        if pf is None:
            return {"available": False,
                    "why": "no book is published to this page yet",
                    "clear_command": CLEAR_COMMAND, **paper_flags}
        fs = float_state(pf, state.config, state.view.marks)
        payload: dict[str, Any] = {
            "available": True,
            "clear_command": CLEAR_COMMAND,
            **fs.as_json(),
            # P-5 (UIS-3): the gate reads the CYCLE's marks, so this panel does too, and says so: where they
            # came from, how old they are, and whether the held watch has newer prices that the gate does not use.
            "marks": _drawdown_marks_note(state, pf, dt.datetime.now(dt.UTC)),
            "consecutive_losses": _streak_payload(state, pf),
            **paper_flags,
        }
        if halt is None:
            # Not wired, and said so. An engine with the numbers and no latch
            # cannot halt, and rendering that as "not halted" would be the
            # dashboard asserting a safety property nobody had built.
            payload.update({"latched": None, "armed": False,
                            "why": "no drawdown latch is wired to this page"})
            return payload
        record = halt.record()
        payload.update({
            "latched": record.halted,
            "armed": record.halted,
            "armed_at": record.armed_at,
            "reason": _without_latch_path(record.reason, halt),
            "cleared_at": record.cleared_at,
            "cleared_by": record.cleared_by,
            # What a past clear acknowledged. The halt arms again below it, so
            # a page that showed "not halted" without it would be describing a
            # desk as free when it is one loss from stopping.
            "resume_below": record.resume_below,
            # The state as it was when the halt latched, which is not the state
            # now. Both are served: an operator reading this hours later needs
            # to know what tripped it as well as where the book stands.
            "armed_state": record.state,
            "path": _latch_file_name(halt),
        })
        return payload

    @app.get("/api/account")
    def account() -> dict[str, Any]:
        pf = state.portfolio
        if pf is None:
            return {"available": False}
        today = market_date(dt.datetime.now(dt.UTC))
        # One marks mapping for every answer below, and it is taken first for
        # that reason. Read twice from the state they can be two different
        # cycles', which is how equity and the list of contracts that could not
        # be priced end up disagreeing about the same book -- an equity that
        # counts a position the line beneath it calls unpriceable. The friction
        # budget now depends on the same mapping, so it had to join them rather
        # than take a read of its own.
        view = state.view
        now_ = dt.datetime.now(dt.UTC)
        # HELD-WATCH-A / G13: priced per contract with the fresher DATED mark, the cycle's (dated
        # by its book) or the watch's. `marks` IS `view.marks` while the watch overlays nothing,
        # and `wmeta` always answers: the age keys are served with the watch off too.
        marks, wmeta = _marks_with_watch(state, view, now_)
        # ONE read of the book, and every figure below comes from it. This used to
        # ask the portfolio seven questions in a row (`pf.float_equity`, `pf.cash`,
        # `pf.equity`, `pf.reserve`, `pf.float_amount`, ...), and the loop thread
        # rebinds the book on every fill and every capital event: a read that
        # straddled one paired the NEW cash with the OLD float, so the panel could
        # show a book and a float that never existed together. `Portfolio.book` is
        # the account at a single instant (capital ledger red team, concern 4).
        book = _book_of(pf)
        # The budget R7 actually applies: a fraction of the LESSER of float equity
        # (marked) and the configured `capital` -- money above the mandate never
        # loosens a gate. After a deposit lifts float equity above `capital` the
        # page must keep showing the smaller figure the gate fires on; the larger
        # one is room the gate would refuse. This repository has already fixed the
        # same class of thing on the profit target: show the number that fires.
        basis = book.float_equity(marks)
        mandate = state.config.get("capital")
        if mandate:
            basis = min(basis, float(mandate))
        budget = basis * float(state.config.get("daily_friction_budget_fraction", 0))
        cap, cap_basis = _per_trade_cap(state, book, marks)
        try:
            manual_close_recent = _manual_close_recent(state, now_)
        except Exception:                    # a Sell hint never takes the account panel down
            log.exception("the manual_close_recent block of /api/account could not be built")
            manual_close_recent = None       # an explicit unknown, never [] ("no sales")
        try:
            capital_block = _capital_block(state, pf, book, marks)
        except Exception:                    # an extra block never takes the account panel down
            log.exception("the capital block of /api/account could not be built")
            capital_block = {"available": False,
                             "enabled": bool(state.config.get("capital_events_enabled", True)),
                             "why": "the capital block could not be built"}
        out = {
            "available": True,
            "cash": book.cash,
            "equity": book.equity(marks),
            # The split, beside the totals rather than instead of them. `cash`
            # and `equity` stay the whole book, because that is what the account
            # holds and a panel that quietly renamed them would be answering a
            # question about the mandate with a number about the account -- the
            # mistake the venue-balance box already exists to prevent. What the
            # risk engine actually sizes off is `float_equity`, and it is here
            # so the page can never show a gate against a figure it does not
            # display.
            "reserve": book.reserve,
            "float": _book_float(pf, book),
            "float_cash": book.float_cash,
            "float_equity": book.float_equity(marks),
            "realised_pnl": book.realised_pnl,
            "fees_paid": book.fees_paid,
            # Where the fee number came from, carried to the page.
            #
            # `FeeBasis` was stamped on every `FeeSchedule` and read by NOTHING
            # in src/ -- the repository's own named failure mode, "a component
            # that is built, tested and never called is not a feature". It
            # matters here more than most: the venue fee is INFERRED from one
            # account-level number across 24 fills, not read per fill, and a
            # figure the operator compares against a brokerage statement must
            # say which it is. "Data provenance travels with every result."
            "fee_basis": _fee_basis_now(),
            # Split by the venue that executed it, never summed across.
            # The operator held Webull's account screen (+$168.55) beside the
            # dashboard (+$103.95) and the two could not be reconciled, because
            # the headline adds ONE simulator round trip from before the venue
            # went live (-$65.08) to twelve real Webull ones (+$169.03). A
            # simulator is its own counterparty and its result is not evidence
            # about a market: "Data provenance travels with every result and
            # tiers are never blended."
            #
            # The totals above stay whole-book, because that is what the
            # account holds and renaming them would answer a question about the
            # mandate with a number about the account. The split sits beside
            # them so the page can show the venue figure on its own, which is
            # the only one comparable to a statement.
            "realised_by_venue": _realised_by_venue_counted(state.conn, pf),
            # What the mandate counts, from the Portfolio's own exclusion
            # record (Rule M): on a real desk a simulated fill is history and
            # is not booked. `None` when the book carries no record.
            "mandate_basis": _mandate_basis(pf),
            "friction_today": book.friction_spent(today),
            "friction_budget": budget,
            "open_positions": len(book.open_positions),
            "unpriceable": book.unpriceable(marks),
            # CAPITAL-UI. Where the book's money came from, and what one trade may
            # cost under it. Appended after every key the page already read.
            "capital": capital_block,
            "per_trade_cap": cap,
            "per_trade_cap_basis": cap_basis,
            # PAPER-4 (20 Nov 2026): `per_trade_cap` is the shared proposers' cap. `long_term` buys up to
            # its own per-contract cap inside its own envelope, which the panel never said. `None` when a
            # dial cannot be read as a number: a cap is not a figure to invent.
            "long_term_cap": _long_term_cap(state.config),
            # PAPER-LOSS-HALTS-OFF (18 Nov 2026): R7 is not enforced for a real-tier long_term buy
            # on this paper profile, so `friction_budget` above is a measure, not a gate for that
            # strategy. The page's friction bar reads these.
            "paper_halts_off": paper_loss_halts_off(state.config),
            "paper_r7_off": paper_r7_off(state.config),
            # N16 slice 1 (20 Nov 2026): the last five Sell requests of the last 24 hours, so a
            # sale that is "filled" stays on the page after its lot has left /api/positions.
            # `None` means the table could not be read; `[]` means read, none.
            "manual_close_recent": manual_close_recent,
        }
        # The book is exactly as old as its OLDEST mark: said once, beside the equity it
        # qualifies. Only the lots that HAVE a mark are dated (`unpriceable` names the rest),
        # and a mark whose age is unknown makes the book's age unknown and stale: the oldest
        # known age would understate it (G13).
        metas = [wmeta(p.occ_symbol) for p in book.open_positions if p.occ_symbol in marks]
        if metas:
            unknown = [m for m in metas if m.get("mark_age_s") is None]
            if unknown:
                out["marked_at"] = None
                out["mark_age_s"] = None
                out["mark_source"] = unknown[0]["mark_source"]
                out["mark_stale"] = True
                if unknown[0]["mark_source"] == "watch":
                    out["quote_stamp"] = unknown[0].get("quote_stamp")
            else:
                oldest = max(metas, key=lambda m: m["mark_age_s"])
                out["marked_at"] = oldest["marked_at"]
                out["mark_age_s"] = oldest["mark_age_s"]
                out["mark_source"] = oldest["mark_source"]
                out["mark_stale"] = any(m["mark_stale"] for m in metas)
                # P5 (review, 21 Nov 2026): whether the venue stamped the OLDEST mark's quote ("stamped",
                # "unstamped", "future"), for a watch mark only (a cycle mark has no venue stamp). Without it
                # the equity said "live 3 s old" for a quote whose age is only when it was received.
                if oldest["mark_source"] == "watch":
                    out["quote_stamp"] = oldest.get("quote_stamp")
        return out

    @app.get("/api/forecast")
    def forecast() -> dict[str, Any]:
        """How far TSLA is expected to move, and how often that has held.

        There is no direction field and there will not be one. A logistic model
        on 24 causal features scored 0.5019 against a 0.5051 base rate -- below
        "always guess up" -- with a Brier of 0.250134 against 0.250000 for a
        flat coin. The band is the part that survived: 79.66% realised against
        80% claimed, flat across the session and across nine quarters.
        """
        from tbot.compute.forecast import HORIZONS, band_for

        b = state.forecast
        if b is None:
            return {"available": False,
                    "why": "no measurable recent volatility yet"}
        out = {"available": True, "spot": b.spot,
               "volatility_1m": b.volatility, "horizons": [],
               **_last_bar(state.view)}
        for h in HORIZONS:
            for nominal in (0.80, 0.90):
                band = band_for(spot=b.spot, volatility=b.volatility,
                                horizon_min=h, nominal=nominal)
                if band is None:
                    continue
                out["horizons"].append({
                    "horizon_min": h, "nominal": nominal,
                    "low": band.low, "high": band.high,
                    "fraction": band.fraction,
                    "realised": band.realised,
                    "text": band.describe()})
        return out

    @app.get("/api/positions")
    def positions() -> list[dict[str, Any]]:
        """Open positions, with the price paid and the price that actually exits.

        **The target shown here is the trigger that fires.** It used to be ten
        times the *current* round-trip friction, recomputed on every request
        from whatever spread the book happened to be quoting -- so it wandered,
        and it was never the number any code compared a mark against.
        ``should_exit`` closes on ``(mark - entry) / entry >= target_fraction``,
        a fixed +50% of premium, and on the mirror-image -50% stop, and on a
        two-hour trading clock, and on theta, and on the session-end flatten.
        Ten times friction is a rule about which contracts may be *bought*
        (R6), not about when one is sold.

        Measured on the position this bot actually held on 2026-09-10: entry
        $2.52 at 09:46 ET, exited on TARGET at 10:17 with the engine's own
        words, "+55% against a +50% target". The trigger was $3.78. The panel
        showed $3.02, then $3.52, then $3.22 as the spread moved -- understating
        the real trigger by $26 to $76 per contract -- and at a mark of $3.52 it
        drew a full progress bar and "to go: $0.00" while the true distance was
        $0.26 a share and the true progress 79%. An operator reading that
        expects an exit that is not coming, and reads a correctly-held position
        as a stuck one.

        Across the 14 contracts on the live 14:23 book of the same day the
        friction figure is a median 37% of the real trigger (range 26%-77%), so
        this is not a rounding difference.

        The friction number is kept, because it answers a real question -- does
        a +50% move clear the cost of the round trip? -- but it is labelled as
        the cost floor it is and can never again be mistaken for the trigger.
        The precedent-derived variant is gone: nothing in the exit path has ever
        read it, and a target no code compares against is a number that can only
        mislead.

        Both limits are rounded in the direction that fires rather than to the
        nearest cent -- see ``_trigger_cent``, and house rule 4 on limits that
        rest forever a cent short of filling.
        """
        pf = state.portfolio
        if pf is None:
            return []
        view = state.view
        snap = view.snapshot
        by_symbol = {q.occ_symbol: q for q in snap.quotes} if snap else {}
        # The rules the engine holds, when it has published them, and the module
        # defaults otherwise -- with which one it was said in the row, because a
        # threshold read from a different object than the one deciding is the
        # defect this endpoint is being fixed for.
        rules = getattr(state, "exit_rules", None) or ExitRules()
        rules_from = ("the engine's own rules"
                      if getattr(state, "exit_rules", None) is not None
                      else "ExitRules defaults (the engine is built with them)")
        multiple = float(state.config.get("target_friction_multiple", 10))
        now = dt.datetime.now(dt.UTC)
        # HELD-WATCH-A / G13: the fresher DATED mark of the cycle's (dated by its book) and the
        # watch's, per contract, each with its own age. `marks` IS `view.marks` while the watch
        # overlays nothing, and `wmeta` always answers, so every row carries the age keys.
        marks, wmeta = _marks_with_watch(state, view, now)

        out = []
        # The engine's own last word on each position. Read defensively: the
        # dashboard is a separate process's view of a live object, and a page
        # that raised because an engine had not ticked yet would be a dashboard
        # that dies exactly when the bot is starting up.
        looks = state.exit_looks or {}
        # OPERATOR-MANUAL-CLOSE: read-only badge, from the SAME table
        # ``python -m tbot.ops.manual_close`` writes to. Display only -- this is a READ of a
        # request the operator already wrote from a separate process; the page itself cannot
        # write one (CLAUDE.md section 7, enforced by
        # ``tests/test_no_control_exists_anywhere_on_the_page.py``). ``{}`` on a read that
        # fails, so a pending request a reader could not confirm reads as "no badge", never
        # as a crash of the whole positions list.
        manual_close_pending = _manual_close_pending_requests(state)
        # F3 (28 Oct 2026): which lots are this strategy's own, read the SAME way
        # `tbot.paper_trading.web.long_term_view.payload` already does -- `LongTermLog.lot_side`, never
        # raising. `None` with no runtime wired (the strategy off, or a hand-built state),
        # exactly as `Engine._is_long_term_lot` defaults when its own hook is unwired.
        long_term_log = getattr(state, "long_term_log", None)
        for pos in pf.open_positions:
            look = looks.get(pos.occ_symbol)
            sell_state, sell_at, sell_detail = _manual_close_sell_state(
                state, pos.occ_symbol, manual_close_pending, now)
            mark = marks.get(pos.occ_symbol)
            quote = by_symbol.get(pos.occ_symbol)
            friction = quote.round_trip_friction() if quote else None
            entry = pos.avg_cost
            size = max(abs(pos.quantity), 1)
            try:
                long_term_side = long_term_log.lot_side(pos) if long_term_log is not None else None
            except Exception:
                long_term_side = None

            # The two price limits, on the engine's own comparison and rounded
            # in the direction that fires. See `_trigger_cent`.
            target_price = _trigger_cent(entry, rules.target_fraction, up=True)
            stop_price = _trigger_cent(entry, rules.stop_fraction, up=False)
            target_gain = ((target_price - entry) * 100.0 * size
                           if target_price is not None else None)
            progress = None
            if target_price is not None and mark is not None and target_price > entry:
                progress = max(0.0, min(1.0,
                    (mark - entry) / (target_price - entry)))

            # The cost floor: what R6 wanted of the trade when it was opened.
            # `None` where there is no quote to measure a spread from -- an
            # unmeasured friction is not a friction of zero, and a zero here
            # would render as "the target clears the cost" on no evidence.
            # QUICK-PROFIT: the other price limit that fires, on the BID, in dollars a
            # contract. Served beside the +50% target because it is the one that fires
            # first on nearly every contract this account can afford; the page used to
            # show only the +50% line, a trigger the position would not reach.
            quick_on = bool(getattr(rules, "quick_profit_enabled", False))
            # The lot's take-profit is the larger of the flat dollars and `quick_profit_fraction`
            # of the price paid (FRIDAY-MODE): the very function the ladder sells at and R6
            # compares friction against, so the price on the page is a price the ladder fires on.
            quick_dollars = quick_profit_target(
                float(getattr(rules, "quick_profit_dollars", 0.0) or 0.0),
                getattr(rules, "quick_profit_fraction", 0.0), entry)
            quick_price = (_quick_profit_cent(entry, quick_dollars)
                           if quick_on and pos.quantity > 0 else None)

            floor_gain = friction * multiple if friction else None
            floor_price = (entry + floor_gain / 100.0 / size
                           if floor_gain is not None else None)
            # R6's own answer for this position, from the one function R6 calls
            # (`tbot.risk.cost_gate.cost_gate`): the target it is held to is the SMALLEST of the
            # +50% ladder, the quick-profit tier and any stated target, not the +50% alone. The
            # panel used to compare the +50% against the cost floor, so with the $12 tier on it
            # said "the target clears it" for a position R6 would refuse (QUICK-PROFIT-2, F11).
            # `None` where there is no spread to measure: unknown is not a pass.
            floor_gate = (cost_gate(friction, entry, state.config)
                          if friction is not None and entry > 0 else None)
            clears_floor = None if floor_gate is None else floor_gate.ok

            # The values the row dict reads, as plain names rather than inlined -- so the
            # long-term branch below can override exactly these and nothing else (F3, 28 Oct
            # 2026). The ordinary path's own values, unchanged.
            target_fraction = rules.target_fraction
            stop_fraction = rules.stop_fraction
            target_basis = (f"+{rules.target_fraction:.0%} from the "
                            f"${entry:.2f} entry -- the exit rule that "
                            f"fires, from {rules_from}")
            quick_profit_basis = (
                f"sold when the BID is ${quick_dollars:.2f} a contract above the "
                f"${entry:.2f} paid -- the exit rule that fires first, from {rules_from}"
                if quick_price is not None else None)
            cost_floor_basis = (
                f"{multiple:g}x measured round-trip friction -- the cost "
                f"gate on opening (R6), not an exit trigger"
                if floor_gain is not None else
                "no quote in this cycle's book to measure the spread from")
            max_hold_hours_value = rules.max_hold_hours
            strategy_label = None

            # The clock is shown beside the price limits because it fires too:
            # of the five exits in this bot's ledger, two were TARGET, two were
            # TIME and one was STOP. Five is far below the thirty-observation
            # floor, so that is a count and not a rate, and it is here as the
            # reason to show the clock at all rather than as a finding.
            held_h = None
            if pos.opened_at is not None:
                try:
                    held_h = trading_hours_between(pos.opened_at, now)
                except ValueError:
                    held_h = None       # a naive timestamp is an error, not a 0

            # F3 (28 Oct 2026): a long-term lot's own numbers, not the shared ladder's.
            # Everything above this block is computed first and then OVERRIDDEN here rather
            # than branched around, so the ordinary path (every other lot, and every existing
            # test) stays byte for byte unchanged. Before this fix the page showed the shared
            # ladder's +50%/quick-profit/-25%/1-hour fields for a long-term lot -- numbers its
            # own exit (`tbot.paper_trading.risk.long_term_exits.decide`) never reads at all (CLAUDE.md
            # section 7: "stale data is always visibly stale" applies to the WRONG rule shown
            # as confidently as it does to a stale one).
            max_hold_days = None
            days_held = None
            event_flatten_lead_days = None
            hold_note = None
            same_day_only = None
            # LONG-TERM-PROFIT-FLOOR (24 Nov 2026): the bids at which the floor arms a lot and sells it, from the rung's own
            # comparisons. `None` for every lot that is not long_term's, and for a long_term lot while the floor is off.
            profit_floor_enabled = None
            profit_floor_arm_price = None
            profit_floor_price = None
            if long_term_side is not None:
                prof = long_term_profile_from_config(state.config)
                profit_floor_enabled = bool(prof.profit_floor_enabled)
                if profit_floor_enabled:
                    profit_floor_arm_price, profit_floor_price = profit_floor_prices(
                        entry, prof.profit_floor_arm, prof.profit_floor_level)
                target_price = _trigger_cent(entry, prof.take_profit_fraction, up=True)
                stop_price = _trigger_cent(entry, prof.stop_fraction, up=False)
                target_gain = ((target_price - entry) * 100.0 * size
                               if target_price is not None else None)
                progress = None
                if target_price is not None and mark is not None and target_price > entry:
                    progress = max(0.0, min(1.0, (mark - entry) / (target_price - entry)))
                target_fraction = prof.take_profit_fraction
                stop_fraction = prof.stop_fraction
                target_basis = (f"+{prof.take_profit_fraction:.0%} from the ${entry:.2f} "
                                f"entry -- this strategy's OWN target "
                                f"(long_term_take_profit_fraction), not the shared ladder's")
                # The quick-profit tier never reads a long-term lot (cost_gate.py bypasses it
                # for this strategy, and long_term_exits.decide has no notion of it either):
                # showing it would be exactly the F3 defect, so it is None here, not a number.
                quick_price = None
                quick_dollars = 0.0
                quick_profit_basis = None
                # R6's own answer for THIS lot (`cost_gate(..., long_term=True)`): its stated
                # target stands alone, never gated against the ladder's +50% or the tier --
                # the same call `tbot.app._long_term_intents` makes at entry time.
                floor_gate = (cost_gate(friction, entry, state.config,
                                       stated_target=target_gain, long_term=True)
                              if friction is not None and entry > 0
                              and target_gain is not None else None)
                clears_floor = None if floor_gate is None else floor_gate.ok
                cost_floor_basis = (
                    "the long-term strategy's own stated target, held alone against "
                    "measured round-trip friction (R6, long_term=True) -- not the shared "
                    "ladder's +50%/quick-profit tier"
                    if floor_gate is not None else
                    "no quote in this cycle's book to measure the spread from")
                # The shared ladder's hour clock does not apply to this strategy at all
                # (`long_term_exits.decide` has no `max_hold_hours` rung); shown as `None`
                # rather than a number from a rule that cannot fire, with the real calendar
                # ceiling served as `max_hold_days`/`days_held` instead.
                max_hold_hours_value = None
                strategy_label = "long_term"
                if pos.opened_at is not None:
                    try:
                        days_held = (now - pos.opened_at).total_seconds() / 86400.0
                    except TypeError:
                        days_held = None
                max_hold_days = prof.max_hold_days
                event_flatten_lead_days = prof.event_flatten_lead_days
                # LONG-TERM-SAME-DAY (18 Nov 2026): with the rule on, the 45-day ceiling above is
                # only a backstop, and the page must not read as a multi-week hold. The words come
                # from the rules the engine uses (the 20-minute flatten window; the two days before
                # a release flatten 10 minutes earlier), never a literal time.
                same_day_only = bool(prof.same_day_only)
                if same_day_only:
                    window = ExitRules().close_before_end_min
                    hold_note = (f"sold the same day, inside the last {window:g} minutes before the "
                                 f"close ({window + ExitRules().pre_release_extra_flatten_min:g} "
                                 f"before a release); the {prof.max_hold_days}-day hold is only a "
                                 f"backstop")

            row = {
                "symbol": pos.occ_symbol,
                # Days to the expiry from the WALL CLOCK's Eastern date, as the
                # exit rule counts them -- never from the chain's date.
                "dte": _days_to_expiry(pos.occ_symbol, now),
                "quantity": pos.quantity,
                # Which venue is holding this, from the fill that opened it.
                # `None` on a position replayed off a ledger written before the
                # venue column existed; the page renders that as unknown rather
                # than as the simulator, because a label nobody recorded is not
                # evidence that the paper venue filled it. A position whose
                # fills disagree carries both names -- see `Position.venue`.
                "venue": pos.venue,
                "bought_at": entry,
                "avg_cost": entry,
                "cost_basis": pos.cost_basis(),
                "mark": mark,
                "unrealised": pos.unrealised(mark),
                "opened_at": pos.opened_at.isoformat() if pos.opened_at else None,
                "sold_at": None,
                # The trigger. Named the same as before so every existing reader
                # keeps working, and now holding the number that actually fires.
                "target_price": round(target_price, 2) if target_price else None,
                "target_gain": round(target_gain, 2) if target_gain else None,
                "target_fraction": target_fraction,
                "target_basis": target_basis,
                # QUICK-PROFIT, served as what it is: a BID, not a mark. `None` when the
                # tier is off, so the page draws nothing rather than a stale promise. Also
                # `None` for a long-term lot (F3, 28 Oct 2026): that tier never reads one.
                "quick_profit_price": (round(quick_price, 2)
                                       if quick_price is not None else None),
                "quick_profit_dollars": quick_dollars if quick_price is not None else None,
                "quick_profit_basis": quick_profit_basis,
                "stop_price": round(stop_price, 2) if stop_price else None,
                "stop_fraction": stop_fraction,
                "progress": round(progress, 3) if progress is not None else None,
                "friction": round(friction, 2) if friction else None,
                # Kept, and labelled for what it is. It is not a trigger and
                # nothing compares a mark against it.
                "cost_floor_price": (round(floor_price, 2)
                                     if floor_price is not None else None),
                "cost_floor_gain": (round(floor_gain, 2)
                                    if floor_gain is not None else None),
                "cost_floor_clears": clears_floor,
                # The target R6 holds the position to, and which term it is (the quick-profit
                # tier, the ladder's +50%, the stated one, or -- for a long-term lot, F3, 28
                # Oct 2026 -- its own stated target alone): so the page can say what "clears"
                # was judged against.
                "cost_floor_target": (round(floor_gate.target, 2)
                                      if floor_gate is not None else None),
                "cost_floor_target_basis": (floor_gate.whose
                                            if floor_gate is not None else None),
                "cost_floor_basis": cost_floor_basis,
                "hours_held": round(held_h, 2) if held_h is not None else None,
                "max_hold_hours": max_hold_hours_value,
                # F3 (28 Oct 2026): a long-term lot's own calendar-day hold ceiling and
                # event-flatten lead -- `None` for every other lot, which has neither.
                "max_hold_days": max_hold_days,
                "days_held": round(days_held, 2) if days_held is not None else None,
                "event_flatten_lead_days": event_flatten_lead_days,
                # LONG-TERM-SAME-DAY: whether this lot is sold the day it is bought, and the words
                # for the page's hold column. `None` for every lot that is not long_term's.
                "same_day_only": same_day_only,
                "hold_note": hold_note,
                # LONG-TERM-PROFIT-FLOOR: display only. Armed or not is in `exit_detail` (the engine's memory is not the
                # page's to read): the page draws the two prices and says what they are.
                "profit_floor_enabled": profit_floor_enabled,
                "profit_floor_arm_price": profit_floor_arm_price,
                "profit_floor_price": profit_floor_price,
                # Which strategy opened this lot, when known -- `None` for every lot no
                # strategy-specific log claims (the ordinary drive/MACD-RSI/desk path).
                "strategy": strategy_label,
                # Why this position is still open, in the exit engine's own
                # words. Without it a trend-extended hold is indistinguishable
                # on the page from a stuck one: hours_held passes
                # max_hold_hours and nothing says that was a decision.
                "exit_reason": look[0] if look else None,
                "exit_detail": look[1] if look else None,
                # OPERATOR-MANUAL-CLOSE: read-only -- true once an operator has run
                # ``python -m tbot.ops.manual_close`` for this symbol and the bot has not yet
                # picked it up and resolved it. Never set or cleared by this page.
                "manual_close_pending": (pos.occ_symbol in manual_close_pending
                                         if manual_close_pending is not None else None),
                # N16 slice 1 (20 Nov 2026): where that request stands -- `requested`, `sent` or
                # `failed` (`None` with no pending request), when it was written, and the engine's
                # own words (or why it still waits). Text only; the page adds no control.
                "manual_close_state": sell_state,
                "manual_close_at": sell_at,
                "manual_close_detail": sell_detail,
                # F-S8: when the engine's last attempt was made (`sent` or `failed` only).
                "manual_close_attempt_at": _manual_close_attempt_at(state, pos.occ_symbol, sell_state),
            }
            # `marked_at`, `mark_age_s`, `mark_source`, `mark_stale`, `mark_basis` and the watch's
            # own `received_at`, `quote_stamp`, `quote_age_s`: on every row, with the watch off too.
            row.update(wmeta(pos.occ_symbol))
            out.append(row)
        return out

    @app.get("/api/freshness")
    def freshness() -> dict[str, Any]:
        """How old the book really is, and what correcting it would say.

        The rule this serves is "stale data is always visibly stale". The chain
        is fifteen minutes behind -- measured four ways -- and until yesterday
        it reported itself as under a minute old, so the dashboard was the last
        place an operator could have found out.

        The correction is computed every cycle and deliberately not acted on:
        it improves the exit *decision* but not the *fill*, which is still
        priced off the recorded bid. Showing the divergence is how a session's
        worth of evidence gets collected before anything is switched on, and a
        number nobody can see is not evidence.
        """
        # One view, so the book, the per-contract marks taken against it and
        # the independent quote that vetoes the correction are all the same
        # cycle's. This panel compares three numbers to each other; comparing
        # two cycles' worth would report a divergence nothing ever saw.
        view = state.view
        snap = view.snapshot
        detail = view.marks_detail
        q = view.quote

        book_spot = getattr(snap, "spot", None) if snap is not None else None
        live = getattr(snap, "underlying_last", None) if snap is not None else None
        check = getattr(q, "last", None) if q is not None else None
        # Whether that "live" price is live at all, which is not the same
        # question as whether it exists. Cboe publishes a `current_price` that
        # is measured to share the option book's own 900-second cutoff, so on a
        # Cboe cycle this panel would otherwise print a fifteen-minute-old
        # number under the label "TSLA actually" and a divergence of exactly
        # $0.00 -- a confident falsehood where it used to show an honest dash,
        # in the one panel whose whole purpose is "stale data is always visibly
        # stale". `None` means the source never said.
        realtime = (getattr(snap, "underlying_realtime", None)
                    if snap is not None else None)
        available = (getattr(snap, "correction_available", None)
                     if snap is not None else None)
        source_reason = (getattr(snap, "correction_unavailable_reason", None)
                         if snap is not None else None)

        # Only what the book holds.
        #
        # `shift_marks` returns a Mark for every quote that has a mid, which is
        # the whole chain -- so this rendered **4,659 rows on a flat account**,
        # re-serialised on every five-second poll, and buried the one line it
        # exists to show. The correction is only ever applied to held
        # contracts, so those are the only rows that can differ from the book.
        held = {p_.occ_symbol for p_ in state.portfolio.open_positions} \
            if getattr(state, "portfolio", None) is not None else set()

        rows = []
        for occ, m in sorted(detail.items()):
            if occ not in held:
                continue
            value = getattr(m, "value", None)
            recorded = getattr(m, "recorded", None)
            if value is None or recorded is None:
                continue
            rows.append({
                "occ_symbol": occ,
                "recorded": round(recorded, 4),
                "corrected": round(value, 4),
                "basis": getattr(m, "basis", "recorded"),
                "shift": round(getattr(m, "shift", 0.0), 4),
                "effective_age_s": getattr(m, "effective_age_s", None),
                # What acting on the correction would have changed, per
                # contract, so the operator can price the decision rather than
                # take it on faith.
                "divergence_dollars": round((value - recorded) * 100.0, 2),
            })

        shifted = [r for r in rows if r["basis"] == "shifted"]

        # Why nothing was corrected, when nothing was. The source-level answer
        # comes from the snapshot itself; the per-cycle one is recomputed
        # through the *same function shift_marks uses*, so the panel cannot
        # invent a reason the loop did not have. It is evaluated at request
        # time rather than cycle time, which can only matter within a minute of
        # the warmup or close boundary, and the per-contract `basis` column
        # below is the authoritative record either way.
        #
        # THE LOOP'S OWN INPUTS, not look-alikes (BLIND-RUN-BCD-W5, survivor
        # 56). This fed `underlying_last` where the loop feeds
        # `correction_spot`, the gap to ONE quote where the loop takes
        # `spot_rotation.gap_against` -- the widest gap across every fresh
        # source, because "a check that quotes its friendliest source is not a
        # check" -- and `underlying_last_ts` where the loop reads
        # `liveness_ts`. So a rotation source $1.40 away refused the
        # correction in the loop while this panel, asking the one quote that
        # agreed, showed no refusal. Mirrors `app.get_marks` line for line.
        #
        # A `ChainSnapshot` always carries `correction_spot` and `liveness_ts`,
        # and the running bot always publishes its `spot_rotation`, so every
        # production read takes the loop's inputs. The fallbacks below exist
        # only for a reader handed an object without them -- a duck-typed
        # book, a dashboard built with no rotation -- and they keep what this
        # panel did before rather than invent a third answer.
        reason = source_reason
        now_ = dt.datetime.now(dt.UTC)
        corr_live = (getattr(snap, "correction_spot", live)
                     if snap is not None else None)
        gap = None
        rotation = getattr(state, "spot_rotation", None)
        if snap is not None and rotation is not None:
            try:
                gap = rotation.gap_against(corr_live, now_)
            except Exception:                    # a panel never raises
                gap = None
        elif snap is not None and corr_live is not None and check:
            gap = abs(corr_live - check)
        if reason is None and snap is not None:
            stamp = getattr(snap, "liveness_ts",
                            getattr(snap, "underlying_last_ts", None))
            reason = refusal_reason(
                book_spot=book_spot, live_spot=corr_live,
                spot_disagreement=gap,
                live_spot_age_s=(max(0.0, (now_ - stamp).total_seconds())
                                 if stamp is not None else None),
                now=now_, book_age_s=getattr(snap, "data_age_s", None))
        return {
            "available": snap is not None,
            "book_age_s": getattr(snap, "data_age_s", None) if snap else None,
            # The floor, and it is the number the panel leads with. This panel's
            # whole subject is "how old the book really is", and it was reading
            # `data_age_s` -- the assumed 900 that is stamped whether the market
            # is open or shut. At 22:21 ET it printed "15 min" about a book
            # frozen since the 16:00 close: 6.4 hours, understated 25x, in the
            # one panel written to prevent exactly that. Same function as the
            # header, the router ceiling and R9; see `_age_at_least_s`.
            "book_age_at_least_s": _age_at_least_s(snap, dt.datetime.now(dt.UTC)),
            "book_age_is_measured": (getattr(snap, "age_is_measured", None)
                                     if snap else None),
            "book_spot": book_spot,
            "underlying_last": live,
            "independent_quote": check,
            # The veto. Above $0.75 nothing is corrected, because past that the
            # correction is measured to be worse than doing nothing. The gap
            # the LOOP vetoes on, across every fresh rotation source; the one
            # independent quote is `independent_quote` beside it.
            "spot_disagreement": (round(float(gap), 4)
                                  if gap is not None else None),
            # Only meaningful between two clocks. When the underlying shares
            # the book's cutoff the difference is identically zero, which reads
            # as "the book is up to date" and is the opposite of the truth.
            "spot_divergence": (round(live - book_spot, 4)
                                if live is not None and book_spot
                                and realtime is not False else None),
            # `None` where the source never said. False is a measurement:
            # this print is as old as the book beside it, so there is no
            # divergence to report -- the two numbers are one number.
            "underlying_last_is_realtime": realtime,
            "correction_available": available,
            "correction_refused_because": reason,
            # Describes what the engine actually did this cycle, not a
            # constant. This field was hardcoded "recorded" while the
            # correction was inert, and became a lie on the dashboard the
            # moment it was switched on -- which is the class of defect the
            # whole panel exists to prevent.
            "acting_on": ("corrected" if shifted else "recorded"),
            # The same treatment, one field along, and it was the field still
            # getting the old one. This described `SimulatedBroker._fill_price`
            # as a constant while the live venue was armed and the simulator
            # was never constructed -- a safety property published about a path
            # it is not in. Computed from the venue actually in play; see
            # `_fill_basis`.
            "fill_basis": _fill_basis(_venue_in_play(state)[0]),
            "marks": rows,
            "shifted_count": len(shifted),
            "largest_divergence_dollars": (
                max((abs(r["divergence_dollars"]) for r in shifted), default=0.0)),
        }

    @app.get("/api/quote")
    def quote() -> dict[str, Any]:
        """The underlying, including the extended session.

        Absent is absent. Between the after-hours close and the pre-market open
        no venue quotes this, the vendor's own flag goes false, and `extended`
        comes back None rather than the regular close wearing an extended
        label. A stale price shown as current reads as information and is not,
        so the age travels with it and the panel says when it is old.
        """
        q = state.view.quote
        if q is None:
            return {"available": False,
                    "note": "no quote yet; the underlying is fetched each cycle"}
        # Whether the regular session is on RIGHT NOW, from the exchange
        # calendar and this request's clock. It is what lets the header hide an
        # extended-hours chip in session without trusting the vendor's flag
        # (which never drops) or the last check's (which a dead loop freezes).
        return {"available": True, **q.as_dict(),
                "regular_session_now": _regular_session_now(
                    dt.datetime.now(dt.UTC))}

    @app.get("/api/potential")
    def potential(limit: Limit = 60) -> dict[str, Any]:
        """Everything the bot is currently looking at, strongest intent first.

        One box, so the answer to "what is it considering?" is a place rather
        than a scan across three tables. Rows are deduplicated by contract and
        ordered HELD, BUYING, CLOSE, WAITING, NO -- then by the engine's own
        confidence within each state.

        Only what is actually under consideration is listed: held, buying,
        close, waiting. ``NO`` and ``UNSCORED`` are **counted and not listed**,
        which is the difference between this box and the week table.

        That distinction is the whole point. Measured on the live chain, a
        400-row week table produced 18 rows waiting on a trigger and 297 that
        fail a rule unconditionally -- wrong tenor, under the premium floor,
        over the cap. Listing those 297 would bury the 18 the operator actually
        asked to see, and dropping the count entirely would make a short list
        read as "there is nothing out there". Counted but not listed is the
        honest middle, and the panel prints both numbers.
        """
        view = state.view
        snap = view.snapshot
        if snap is None:
            return {"available": False, "note": "no chain yet",
                    "rows": [], "counts": {}}
        asof = market_date(snap.snapshot_ts)
        ctx = _buy_context(state, view)
        by_symbol = {q.occ_symbol: q for q in snap.quotes}

        # The watchlist keyed by contract, so a row waiting on a trigger is
        # reachable. Its `confidence_if_triggered` is deliberately NOT carried
        # into `confidence`: it is what the score would be if the binding factor
        # reached its best, and printing it in the same column as a live score
        # would be the 40x-optimistic mistake this dashboard already made once.
        watches: dict[str, dict] = {}
        try:
            # The watchlist endpoint's own rows, not a reimplementation of
            # them. Two builders of the same list drift, and this one only
            # needs the trigger and the sentence naming what is outstanding.
            for w in (watchlist().get("watches") or []):
                occ = w.get("contract")
                if occ:
                    watches[occ] = w
        except Exception:
            log.debug("watchlist unavailable for the potential box", exc_info=True)
        ctx["watches"] = watches

        rows: list[dict[str, Any]] = []
        counts: dict[str, int] = {k: 0 for k in ORDER}
        table_limit = 400
        table = week_table(snap, asof, max_dte=state.config.get("max_dte", 45),
                           limit=table_limit)
        # The universe is the week table AND everything already under
        # consideration elsewhere: held, published as a signal, or waiting on
        # the watchlist. `week_table` drops a contract with no volume today or
        # more than 10% from spot and keeps the 400 busiest, so a HELD contract
        # could vanish from a box that promises "HELD first", and the counts
        # summed exactly to the truncation with nothing saying so
        # (BLIND-RUN-BCD-W5, survivor 53).
        listed = {r.occ_symbol for r in table}
        extra = []
        for occ in [*ctx["held"], *ctx["signals"], *watches]:
            q = by_symbol.get(occ)
            if occ in listed or q is None or not (q.mid or q.last):
                continue
            listed.add(occ)
            try:
                extra.append(_contract_row(q, snap.spot, asof))
            except Exception:                        # a panel never raises
                log.debug("could not build a row for %s", occ, exc_info=True)
        for r in [*table, *extra]:
            row = _week_row(r, by_symbol.get(r.occ_symbol), ctx)
            counts[row["buy"]["state"]] = counts.get(row["buy"]["state"], 0) + 1
            if row["buy"]["state"] in CONSIDERED:
                rows.append(row)

        rows.sort(key=lambda x: (ORDER.index(x["buy"]["state"]),
                                 -(x["buy"]["confidence"] or 0.0)))
        return {
            "available": True,
            # The published view these rows were ranked in, so the page can say
            # when its two columns came from different checks.
            "cycle_at": view.at.isoformat() if view.at is not None else None,
            "asof": asof.isoformat(),
            "threshold": ctx["threshold"],
            "cap": ctx["cap"],
            "dry_run": ctx["dry_run"],
            "may_open": ctx["may_open"],
            "counts": counts,
            # What the counts cover. `counted` is every row the box judged;
            # `truncated` says the week table hit its limit, so contracts past
            # it were never counted at all -- a limit said out loud.
            "universe": {"counted": len(table) + len(extra),
                         "week_table": len(table),
                         "added_outside_week_table": len(extra),
                         "week_table_limit": table_limit,
                         "truncated": len(table) >= table_limit,
                         "chain": len(snap.quotes)},
            "scored": len(ctx["signals"]),
            # THE LEARNED RATE, which is the only confidence here that was
            # earned rather than asserted. Every other score on this page is a
            # construction; this one is "of the times this tag said up, how
            # often did the price go up", which has a denominator and can be
            # checked. Below the 30-observation floor it reports how far it has
            # to go and never a number -- a score shown before it is earned is
            # the failure this whole surface exists to prevent.
            **_learned_block(state),
            "rows": rows[:limit],
            "total": len(rows),
        }

    @app.get("/api/pnl")
    def pnl() -> dict[str, Any]:
        """Realised profit and loss: today, this week, and the whole record.

        Realised only. Open positions are marked, and a headline number that
        moves with a quote rather than with a decision is a number that reads
        as performance while nothing has happened.

        Every window is on the market's date, which is Eastern. At 21:34 the
        UTC date is already tomorrow, so a UTC "today" shows an empty day
        beside a session that has just closed.
        """
        if state.conn is None:
            return {"available": False, "note": "no ledger"}
        # `read_round_trips`, not `load_round_trips`: an unreadable ledger
        # must not be reported as a realised P&L of zero, "available": True
        # (BLIND-RUN-REST3 survivor api-2#7). Unknown is not zero.
        read = read_round_trips(state.conn)
        if read is None:
            return {"available": False,
                    "note": "the trade ledger could not be read"}
        trips, orphans = read
        out = pnl_summary(trips, now=dt.datetime.now(dt.UTC))
        out["available"] = True
        # Surfaced rather than dropped: a sell with no recorded buy means the
        # ledger and the venue disagree about what was open.
        out["unmatched_sells"] = orphans
        out["orphan_orders"] = _orphan_orders(
            orphans, market_date(dt.datetime.now(dt.UTC)))
        return out

    @app.get("/api/shadow_pnl")
    def shadow_pnl() -> dict[str, Any]:
        """The shadow side's own P&L: today, this week, and the whole record.

        Mirrors `/api/pnl`'s shape, for the strategies that place no real
        order (`opening_drive`, `macd_rsi`, `signal_desk`'s five sub-signals).
        Every number is `graded_by_signal`'s own
        statistic -- a row count is not a sample size (CLAUDE.md section 5)
        -- never recomputed here. Read-only: no write path exists.

        **`long_term` is deliberately excluded**, even though its own
        shadow-tracked rows keep being recorded unchanged
        (SHADOW-LLM-PAPER-SPLIT, 6 Nov 2026: the operator's words, "whatever
        is in the shadow or learning, it shouldn't use any paper trade
        trading... it should be like virtual shadow only"). `long_term` is
        promoted (paper tier); its own record belongs on Paper Trading, not
        here.
        """
        try:
            return _shadow_pnl_payload(state, dt.datetime.now(dt.UTC))
        except Exception as exc:                    # a panel never raises
            log.exception("shadow P&L not readable")
            return {"available": False,
                    "note": f"the shadow P&L record could not be read: "
                            f"{type(exc).__name__}"}

    @app.get("/api/strategy_boxes")
    def strategy_boxes() -> dict[str, Any]:
        """One box per strategy: potential / open / closed / all trades.

        The operator's spec, 6 Nov 2026: each box's trade entries carry their
        own dollar P&L and their own open/close date and time -- never just a
        win/loss flag. `long_term`'s box is under `paper`; every other
        strategy and Strategy Lab's books are under `shadow` / `lab_books`
        -- the two sides never mix. Every figure here is read from an
        existing source (`shadow_prediction`, the real ledger, the live
        position list, the cycle's own ranked signals, the lab journal) --
        nothing is scored or computed a second time.

        `closed` and `all` are both windowed to the last
        `_TRADE_HISTORY_WINDOW_DAYS` days (TRADE-HISTORY-WINDOW, 7 Nov
        2026, the operator's own words: "only show me for the last 30
        days... everything you can store in the DB, that's a different
        thing"); everything older stays recorded, just not served here.
        """
        try:
            return _strategy_boxes_payload(
                state, dt.datetime.now(dt.UTC), signals_payload=signals(),
                macd_rsi_payload=macd_rsi())
        except Exception as exc:                    # a panel never raises
            log.exception("strategy boxes not readable")
            return {"available": False,
                    "note": f"the strategy boxes could not be read: "
                            f"{type(exc).__name__}"}

    @app.get("/api/parameter_proposals")
    def parameter_proposals() -> dict[str, Any]:
        """Every stored per-strategy parameter-tuning proposal, plus a live demotion
        verdict for every live shadow strategy (TRADE-LEARNING-LOOP, 7 Nov 2026).

        Read-only, like every other panel here. `proposals` is a plain read of
        `strategy_parameter_proposal` -- `tbot.learning.parameter_tuner.propose_nudge`/
        `record_proposal` have no scheduled caller yet (a later phase, not this one), so
        an empty list here is the honest, correct state today, never a bug to chase.
        `demotions` is computed fresh on every read (the same "re-run every cycle, it is
        a pure read" pattern `tier_promotion.compute_eligibility` already uses) -- nothing
        here is stored or stale.
        """
        try:
            if state.conn is None:
                return {"available": False, "note": "no ledger attached"}
            from tbot.learning.parameter_tuner import (
                demotion_verdict,
                proposal_history_for,
                proposal_rows,
            )
            from tbot.learning.tier_promotion import STRATEGY_TAGS

            def read(ro) -> dict[str, Any]:
                proposals = []
                # UI-N12 / F-UI2 (20 Nov 2026): a row of a strategy that no longer exists
                # (`strategy_space`, removed 12 Nov) is not listed as a proposal. The row is NOT
                # deleted: the table is the record. The count of what was left out is served, so the
                # page can say it.
                hidden_removed: dict[str, int] = {}
                for r in proposal_rows(ro):
                    if r["strategy"] not in STRATEGY_TAGS:
                        hidden_removed[r["strategy"]] = hidden_removed.get(r["strategy"], 0) + 1
                        continue
                    row = dict(r)
                    row["history"] = [dict(h) for h in
                                      proposal_history_for(ro, r["strategy"], r["key"])]
                    proposals.append(row)
                demotions: dict[str, Any] = {}
                for strategy in STRATEGY_TAGS:
                    verdict, reasons, n = demotion_verdict(ro, strategy)
                    demotions[strategy] = {"verdict": verdict.value,
                                           "reasons": list(reasons),
                                           "independent_n": n}
                return {"proposals": proposals, "demotions": demotions,
                        "hidden_removed": hidden_removed}

            ok, result = _ro_read(state, read)
            if not ok:
                return {"available": False, "note": result}
            return {"available": True, **result}
        except Exception as exc:                    # a panel never raises
            log.exception("parameter proposals not readable")
            return {"available": False,
                    "note": f"the parameter proposals could not be read: "
                            f"{type(exc).__name__}"}

    @app.get("/api/shadow_auto_promotions")
    def shadow_auto_promotions() -> dict[str, Any]:
        """Every automatic settings switch-over `tbot.shadow_learning.learning.shadow_auto_promotion` has
        ever made (SHADOW-AUTO-PROMOTE, 9 Nov 2026), newest first.

        Read-only, like every other panel here. Empty is the correct, honest state until
        the first candidate clears the operator's 5-trade floor with a genuinely positive
        verdict -- never a bug to chase. This is the "never silent" half CLAUDE.md section 5
        requires for this mechanism: a log line fires at the moment of each switch-over, and
        this row is how anyone looking at the dashboard later still sees it.
        """
        try:
            if state.conn is None:
                return {"available": False, "note": "no ledger attached"}
            from tbot.shadow_learning.learning.shadow_auto_promotion import auto_promotion_rows

            def read(ro) -> dict[str, Any]:
                return {"promotions": [dict(r) for r in auto_promotion_rows(ro)]}

            ok, result = _ro_read(state, read)
            if not ok:
                return {"available": False, "note": result}
            return {"available": True, **result}
        except Exception as exc:                    # a panel never raises
            log.exception("shadow auto-promotions not readable")
            return {"available": False,
                    "note": f"the shadow auto-promotions could not be read: "
                            f"{type(exc).__name__}"}

    @app.get("/api/drive_earn_back")
    def drive_earn_back() -> dict[str, Any]:
        """`opening_drive`'s real readiness to earn its way back into real trading
        (DRIVE-EARN-BACK, 11 Nov 2026), computed fresh on every request --
        `tier_promotion.compute_eligibility` is a pure read with no state of its own, the
        same way every other eligibility read in this codebase is served.

        Read-only, like every other panel here. This endpoint cannot change what the bot
        does: `opening_drive_earn_back_override` -- the one setting that can -- is read
        straight from the live config and shown alongside the readiness numbers, never
        written here or by anything this endpoint calls.
        """
        try:
            if state.conn is None:
                return {"available": False, "note": "no ledger attached"}
            from tbot.learning.tier_promotion import compute_eligibility

            now = dt.datetime.now(dt.UTC)

            def read(ro) -> dict[str, Any]:
                snap = compute_eligibility(ro, "opening_drive", now=now)
                return {
                    "strategy": snap.strategy,
                    "parameter_version": snap.parameter_version,
                    "window_started_at": (snap.window_started_at.isoformat()
                                          if snap.window_started_at else None),
                    "trading_days": snap.trading_days,
                    "trades": snap.trades,
                    "wins": snap.wins,
                    "losses": snap.losses,
                    "unknown": snap.unknown,
                    "win_rate": snap.win_rate,
                    "avg_pnl_dollars": snap.avg_pnl_dollars,
                    "eligible": snap.eligible,
                    "reasons": list(snap.reasons),
                }

            ok, result = _ro_read(state, read)
            if not ok:
                return {"available": False, "note": result}
            override = bool((state.config or {}).get("opening_drive_earn_back_override", False))
            return {"available": True, "override_active": override, **result}
        except Exception as exc:                    # a panel never raises
            log.exception("drive earn-back readiness not readable")
            return {"available": False,
                    "note": f"the drive earn-back readiness could not be read: "
                            f"{type(exc).__name__}"}

    @app.get("/api/model_proposed_books")
    def model_proposed_books() -> dict[str, Any]:
        """Every stored model-proposed Strategy Lab book, active and rejected alike
        (audit 2026-11-07 section 3.7).

        `tbot.shadow_learning.learning.model_proposed_books.proposal_rows` already returns both --
        nothing was ever wired to read a rejected row's reason anywhere, which is moot
        today (zero live proposals, no sidecar credential) but was silently wired to go
        dark the moment that changes. Read-only, like every other panel here; an empty
        list is the correct, current state, never a bug to chase.
        """
        try:
            if state.conn is None:
                return {"available": False, "note": "no ledger attached"}
            # Aliased: this module's own call-graph checker flattens every import in a
            # file to one name -> symbol map regardless of function scope (by design,
            # scripts/validate_requirements.py's own CallGraph._scan_imports docstring),
            # so a bare `proposal_rows` here would shadow `/api/parameter_proposals`'s
            # `from tbot.learning.parameter_tuner import ... proposal_rows` above and make
            # that one read as dead -- confirmed live by
            # tests/test_a_guard_with_no_caller_did_not_fail_the_build.py.
            from tbot.shadow_learning.learning.model_proposed_books import (
                proposal_rows as model_proposed_book_rows,
            )

            def read(ro) -> dict[str, Any]:
                return {"proposals": [dict(r) for r in model_proposed_book_rows(ro)]}

            ok, result = _ro_read(state, read)
            if not ok:
                return {"available": False, "note": result}
            return {"available": True, **result}
        except Exception as exc:                    # a panel never raises
            log.exception("model-proposed books not readable")
            return {"available": False,
                    "note": f"the model-proposed books could not be read: "
                            f"{type(exc).__name__}"}

    @app.get("/api/trades")
    def trades(limit: Limit = 100) -> dict[str, Any]:
        """Every closed round trip, newest first, with both halves of the why.

        The entry rationale and the exit rule were both already recorded on the
        order events and nothing read them back. A trade is only a lesson if
        you can say what you believed when you opened it and what made you
        close it.
        """
        if state.conn is None:
            return {"available": False, "trades": [], "note": "no ledger"}
        # `read_round_trips`, not `load_round_trips`: see /api/pnl.
        read = read_round_trips(state.conn)
        if read is None:
            return {"available": False, "trades": [],
                    "note": "the trade ledger could not be read"}
        trips, orphans = read
        # Newest first by the PARSED closing instant, before the limit is
        # applied. `reversed(trips)` was the ledger's own order, which is
        # `ORDER BY filled_at` as TEXT: two stamps in different offsets
        # (-04:00 summer, -05:00 winter) compare by their hour field before
        # their offset, so an autumn close could list before a summer one.
        ordered = sorted(trips, key=lambda t: t.closed_at, reverse=True)
        # Each trip's post-mortem is found by its own KEY (the order pair and
        # an ordinal), never by contract: a contract traded twice has two trips
        # and two different explanations. One read per published view, on the
        # private read-only connection; the loop never waits on it.
        now = dt.datetime.now(dt.UTC)
        keys = dict(zip(map(id, trips), trip_keys(trips), strict=True))
        pm_ok, stored = _ledger_cached(
            state, "postmortem", state.view, market_date(now),
            lambda: _ro_read(state, _read_postmortems_or_fail))
        out_rows = []
        stage = (_postmortem_stage(trips, list(keys.values()), stored, now)
                 if pm_ok else None)
        # LOT-CLOCK plan A4: the TIME limit is the one the engine runs (its published
        # rules, `ExitRules()` only when none is published, as `/api/positions` does),
        # so `clock_note` names the clock that really sold the lot.
        hold_limit = (getattr(state, "exit_rules", None) or ExitRules()).max_hold_hours
        # CAPITAL-UI. The running balance and the capital rows, computed once, over every
        # trip, before the limit cuts the list. Every key a row already carried is
        # untouched; `balance_after` and `counted` are appended after them.
        capital = _trades_capital(state, ordered, limit)
        # OPERATOR-MANUAL-CLOSE part B: did the price keep going the way the sale bet it
        # would, or against it, in the bounded window after. Read once for every trip about
        # to be served, keyed by the SAME (occ_symbol, closed_at) natural key the table itself
        # uses, so a contract closed twice never mixes the two traces.
        traces = _post_exit_traces_for(state, ordered[:limit])
        for i, t in enumerate(ordered[:limit]):
            row = t.as_row(max_hold_hours=hold_limit)
            row["postmortem"] = (_served_postmortem(t, stored.get(keys[id(t)]), now, stage)
                                 if pm_ok else None)
            row["balance_after"] = capital["rows"][i]["balance_after"]
            row["counted"] = capital["rows"][i]["counted"]
            row["post_exit_trace"] = traces.get((t.occ_symbol, t.closed_at.isoformat()), [])
            out_rows.append(row)
        out: dict[str, Any] = {"available": True, "trades": out_rows,
                               "count": len(trips), "unmatched_sells": orphans,
                               "running": capital["running"],
                               "timeline": capital["timeline"]}
        if pm_ok:
            out["postmortem_summary"] = _postmortem_summary(
                trips, list(keys.values()), stored, now)
            out["postmortem_note"] = None
        else:
            # A read that failed is not "none computed".
            out["postmortem_summary"] = None
            out["postmortem_note"] = (
                f"the trade post-mortems could not be read ({stored}); "
                "nothing here says whether they exist")
        return out

    @app.get("/api/money_confidence")
    def money_confidence_endpoint() -> dict[str, Any]:
        """How sure the ledger lets us be that each strategy makes money.

        MC-1 (docs/audit/DESIGN-money-confidence-2026-09-29.md). The round trips
        are read exactly as ``/api/trades`` reads them, and the counted
        real-venue filter, the one-observation-per-Eastern-day rule and the
        statistic all live in :mod:`tbot.learning.money_confidence`, so this
        handler adds nothing but the read and the time it was made. Display
        only: nothing that trades reads this, and the page has no control.

        An unreadable ledger is ``available: false``, never an empty result
        that would read as "no days yet".
        """
        if state.conn is None:
            return {"available": False, "note": "no ledger"}
        read = read_round_trips(state.conn)
        if read is None:
            return {"available": False,
                    "note": "the trade ledger could not be read"}
        trips, _orphans = read
        out = money_confidence(trips)
        out["available"] = True
        out["as_of"] = dt.datetime.now(dt.UTC).astimezone(ET).isoformat()
        return out

    @app.get("/api/webull")
    def webull(limit: Limit = 100) -> dict[str, Any]:
        """The Webull box: what was bought, what is left, and whether it is up.

        **This handler never calls Webull.** ``_serve`` runs the trading loop in
        a background thread and this server in the foreground, sharing only the
        dashboard state, "so a stalled request cannot delay a cycle". One live
        venue call per refresh would undo that: the page polls every five
        seconds, so an open browser tab would put a network round trip on the
        critical path of a 60-second cycle budget -- the same shape as the
        ``Crawl-delay`` sleep that pushed 8 of 22 live cycles past 601 seconds
        and had the dashboard reporting the bot as not running. Everything here
        is read off ``state``: the cached :class:`VenueStatus` the loop
        publishes, the portfolio, and the local ledger.

        **The mandate and the venue's balance are different money.** The
        operator is trading $1,000. The Webull paper account is funded with
        about $1,000,000. Every risk cap in this system is a fraction of the
        first, so the second appearing anywhere a cap is computed from would be
        wrong by three orders of magnitude. They are served under separate keys,
        the venue's figure is never summed with anything, and the panel puts it
        in its own box under its own heading.

        Three connection states, not two. ``connected`` is a claim and is only
        true on evidence the loop gathered; a venue nobody has checked is
        ``connection: "unknown"``, which the page renders as visibly dead rather
        than as a quiet default.
        """
        status = state.venue_status
        venue, venue_basis = _venue_in_play(state)
        # P-5 (UIS-3): ONE mapping for the held table, the stranded list and the mandate's equity, the same
        # fresher-dated mark per contract that /api/positions and /api/account use.
        marks, wmeta = _marks_with_watch(state, state.view, dt.datetime.now(dt.UTC))
        positions = _webull_positions(state, marks, wmeta)
        trades = _webull_trades(state, limit)
        halt = _venue_halt(state)
        # What a halt is actually costing. Not a count -- the symbol, the size
        # and the money, because "1 position stranded" is not something an
        # operator can act on and "TSLA260918C00380000 x1, $200 at cost" is.
        # Including positions whose venue was never recorded: they may be
        # held here, and a halt that cannot say so must not drop them.
        stranded = (positions + _unrecorded_venue_positions(state, marks, wmeta)
                    if halt["halted"] else [])
        stranded_cost = round(sum(p["cost_basis"] for p in stranded
                                  if p["cost_basis"] is not None), 2)

        if status is None:
            # NOT FIXED (BLIND-RUN-BCD-W5, survivor 63): `connected` should be
            # None here -- nobody checked, and a boolean consumer reads False as
            # a measured disconnection. tests/test_webull_panel.py, outside
            # this change, pins False; `connection: "unknown"` beside it is the
            # field the page reads. A strict xfail in tests/test_an_unknown_
            # was_served_as_a_definite_answer.py fails the day it is fixed.
            connection, connected, detail = "unknown", False, (
                "nothing has published a venue check to this dashboard, so "
                "whether Webull is reachable is unknown -- not 'yes', and not "
                "a measured 'no'")
            checked_at = None
        else:
            connected = bool(status.connected)
            connection = "connected" if connected else "disconnected"
            detail = _without_account_id(status.detail or "",
                                         getattr(status, "account", None))
            checked_at = status.checked_at

        # The balance's own stamp. A naive stamp is not guessed at: it is unknown.
        balance_at = getattr(status, "balance_at", None) if status is not None else None
        if not isinstance(balance_at, dt.datetime) or balance_at.tzinfo is None:
            balance_at = None
        has_balance = status is not None and status.balance is not None
        balance_stale = (None if (balance_at is None or not has_balance)
                         else _age(balance_at) > BALANCE_STALE_S)

        return {
            "venue": venue,
            "venue_basis": venue_basis,
            "is_webull": _is_webull(venue),
            "connected": connected,
            "connection": connection,
            "checked_at": checked_at.isoformat() if checked_at else None,
            "checked_age_s": _age(checked_at),
            "detail": detail,
            # ---- F4: the venue halt, and what it has stranded.
            "halted": halt["halted"],
            "halt_reason": _without_account_id(
                halt["reason"], getattr(status, "account", None)),
            "halt_basis": halt["basis"],
            "stranded": stranded,
            "stranded_cost_basis": stranded_cost,
            "halt_note": (
                "this desk halts entirely while the venue is unreachable --"
                " entries and exits alike. An open position stays open and"
                " CANNOT be closed until the venue answers again, because the"
                " position lives at the venue and no simulator can sell it."
                " The bot recovers by itself: the check is retaken every"
                " cycle."),
            "mandate": _webull_mandate(state, positions, marks),
            "positions": positions,
            "trades": trades["trades"],
            "trades_available": trades["available"],
            "trades_note": trades["note"],
            # What was offered against what executed, per population. The page
            # reads the sentence this was turned into, inside `trades_note`
            # directly under the table whose Limit and Fill columns it is the
            # difference of; the block itself is here so the figure can be
            # checked rather than only read.
            "slippage": trades.get("slippage"),
            "unmatched_sells": trades.get("unmatched_sells", []),
            # The VENUE's own money, kept apart from every figure above it.
            # `None` is "the venue has not told us", never zero -- an account
            # rendered as $0 reads as a funding failure that has not happened.
            "broker_balance": (status.balance if status is not None else None),
            "broker_balance_account": (_masked_account(status.account)
                                       if status is not None else None),
            # WHEN THE BALANCE ITSELF WAS FETCHED, never when the venue was last
            # asked how it was: `checked_at` is fresh every cycle and the balance
            # behind it is reused for up to 300 s. `None` is "the venue did not
            # say", and the page says so instead of showing the check time.
            "broker_balance_at": balance_at.isoformat() if balance_at else None,
            "broker_balance_age_s": (round(max(0.0, _age(balance_at)), 1)
                                     if balance_at else None),
            "broker_balance_as_of": balance_at.isoformat() if balance_at else None,
            "broker_balance_stale": balance_stale,
            "broker_balance_stale_after_s": BALANCE_STALE_S,
            "broker_balance_note": (
                "the venue's own reported account balance. The Webull paper "
                "account is funded with about $1,000,000; the mandate above is "
                "the operator's $1,000. These are different money and are "
                "never added, compared or used as a risk cap together."),
        }

    @app.get("/api/protection")
    def protection() -> dict[str, Any]:
        """The standing sell, per open position. **A window, not a console.**

        There is no companion route that places, reprices or cancels one, and
        there will not be. The temptation is specific and worth naming: a
        protective order is a SELL_TO_CLOSE, the one thing every halt, budget
        and kill switch exists to permit, so a "place it now" button beside a
        red row looks like pure risk reduction. It is not. ``protect`` is
        idempotent on its client order id but its *effect* is not serialised
        against the loop: a release fired from a browser while the loop is
        mid-cycle leaves the position naked with nobody watching, and a place
        fired against a position whose stop has just filled is short an option
        the account does not own. The engine does all of this in one thread. A
        tab does not. ``test_the_dashboard_cannot_touch_a_protective_order``
        fails the build rather than asking anyone to remember.
        """
        return _protection_payload(state)

    @app.get("/api/health")
    def health() -> list[dict[str, Any]]:
        """Every source, with the age of its content. Stale is always visible.

        Two ages, never one. ``staleness_s`` is the wall clock -- the honest
        answer to "when did this feed last say anything" -- and
        ``effective_staleness_s`` is the figure the status was actually decided
        on, which outside trading hours is smaller because a weekday cadence
        says nothing about a Sunday. A panel showing only the second would be
        the "looks fine while the feed is dead" failure with the fix's name on
        it, and one showing only the first cannot explain why a feed 13,681
        seconds behind reads healthy. ``staleness_basis`` says in words which
        clock was used, so the page never has to infer it.
        """
        now = dt.datetime.now(dt.UTC)
        if state.registry is None:
            # No registry means no sources to report; the watch's own row (built from its own
            # reading, and absent until it publishes) is still true and still served.
            only = _watch_health_row(state, now)
            return [] if only is None else [only]
        rows = [
            {
                "source": name,
                "status": str(h.status(now)),
                "critical": h.critical,
                "sparse": h.sparse,
                "staleness_s": h.staleness_s(now),
                # The age the status was judged on, and the words for why.
                "effective_staleness_s": h.effective_staleness_s(now),
                "staleness_basis": h.staleness_basis(now),
                "expected_gap_s": h.expected_gap_s,
                "consecutive_failures": h.consecutive_failures,
                # The other half of "a 200 is not health": successful fetches
                # in a row that parsed into nothing anyone could use.
                "consecutive_unusable": h.consecutive_unusable,
                "unusable_limit": h.unusable_limit,
                "detail": h.detail,
            }
            for name, h in sorted(state.registry.sources.items())
        ]
        # HELD-WATCH-A: the watch, as one more row built from its own reading, only once it has
        # published. Not a registry source: it cannot move the capability ladder.
        watch_row = _watch_health_row(state, now)
        if watch_row is not None:
            rows.append(watch_row)
        return rows

    @app.get("/api/market")
    def market() -> dict[str, Any]:
        snap = state.view.snapshot
        if snap is None:
            return {"available": False}
        asof = market_date(snap.snapshot_ts)
        g = compute_gex(snap)
        # `now=snap.snapshot_ts`: without a clock the profile falls back to
        # whole calendar days, so /api/market reported one flip level for the
        # whole session -- up to six hours stale by the close on the same
        # book `read_gamma_regime` (the trading path) already prices
        # continuously. CLAUDE.md 1: time to expiry is continuous, never
        # whole days.
        flip = zero_gamma_level(gamma_profile(snap, asof, points=15, now=snap.snapshot_ts))
        # `interval_flow` when the previous cycle's snapshot actually pairs
        # with this one (same source, in order, same market date); it is the
        # honest computation and was built, tested and never called
        # (compute-market#15). `compute_flow`'s cumulative-volume
        # approximation is the fallback, same as before this fix, and
        # `flow_kind` travels with the number so the page never reports one
        # as the other.
        prior = state.prior_snapshot
        flow_kind = "cumulative"
        f = compute_flow(snap, asof, max_dte=7)
        if (prior is not None and prior.source == snap.source
                and prior.snapshot_ts < snap.snapshot_ts):
            try:
                if market_date(prior.snapshot_ts) == asof:
                    f = interval_flow(prior, snap, asof, max_dte=7)
                    flow_kind = "interval"
            except ValueError:
                pass  # sources/ordering/date mismatch: keep the fallback
        now_ = dt.datetime.now(dt.UTC)
        age = _chain_age_fields(state, snap, now_)
        # UI-8, Data tab expansion (8 Nov 2026): the strike-by-strike detail
        # `gex["by_strike"]` and `flow["top"]` never carried -- a reader cannot
        # look up a strike's own open interest, volume or implied volatility in
        # either of those. Reuses `snap`, the SAME chain snapshot already read
        # above for `gex`/`flow`: no second fetch, no second source. ONE expiry
        # (the nearest tradeable one, never a past one), within the same 8%
        # near-the-money band `gex["by_strike"]` already filters to -- quoting
        # every expiry's every strike is not "detail", it is the 400-plus-row
        # noise that band already exists to cut. CLAUDE.md section 2: unknown
        # is never zero, so a side a parser did not publish volume/open
        # interest/IV for reports `None` on that field, exactly as
        # `flow["top"]` already does above.
        chain_band = 0.08
        # P-6 (UI-N6, 21 Nov 2026): an expiry whose MOMENT (16:00 Eastern of its own date, `expiry_moment`) has
        # passed is not drawn: the 0DTE expiry that ended at 16:00 was still the "nearest tradeable" one for the
        # rest of the evening. Judged on the moment, never on a UTC date (it is already tomorrow at 20:00 Eastern).
        # What was left out is served, so the page says so.
        listed = [e for e in snap.expiries() if e >= asof]
        chain_expiries = [e for e in listed if expiry_moment(e) > now_]
        expired_hidden = [e.isoformat() for e in listed if expiry_moment(e) <= now_]
        chain_expiry = chain_expiries[0] if chain_expiries else None
        chain_rows: list[dict[str, Any]] = []
        if chain_expiry is not None:
            by_strike_side: dict[tuple[float, str], OptionQuote] = {}
            for q in snap.quotes:
                if (q.expiry == chain_expiry
                        and abs(q.strike - snap.spot) / snap.spot <= chain_band):
                    by_strike_side[(q.strike, q.right)] = q

            def _leg(q: OptionQuote | None) -> dict[str, Any] | None:
                if q is None:
                    return None
                return {
                    "open_interest": (q.open_interest
                                      if getattr(q, "open_interest_known", True)
                                      else None),
                    "volume": q.volume if getattr(q, "volume_known", True) else None,
                    "iv": q.iv if getattr(q, "iv_known", True) else None,
                    "delta": q.delta,
                }

            for strike in sorted({k[0] for k in by_strike_side}):
                chain_rows.append({
                    "strike": strike,
                    "call": _leg(by_strike_side.get((strike, "C"))),
                    "put": _leg(by_strike_side.get((strike, "P"))),
                })
        return {
            "available": True,
            "source": snap.source,
            "spot": snap.spot,
            # THE PRICE THE HEADER SHOULD SHOW, and it is not `spot`.
            #
            # `spot` is the CHAIN's underlying, carried at an assumed 900s and
            # with `age_is_measured` False, so it only moves when the chain
            # refreshes -- which reads on the page as a frozen ticker, and was
            # reported as exactly that. Meanwhile the bot polls two independent
            # real-time sources every cycle and they agree to pennies: measured
            # this session, pyth $363.22 +/-$0.084 against stockanalysis
            # $363.20, while the chain still said $365.54. A $2.34 divergence
            # the system already measures and already prices conservatively
            # against, shown to the operator as a live quote.
            #
            # "Stale data is always visibly stale" is rule 7, and a header that
            # renders a fifteen-minute-old number with no age beside it is the
            # dashboard that looks fine while the feed is behind.
            **_realtime_spot(state),
            # A sudden move, for the banner. Carried with `acted` FALSE always:
            # buying the direction of a fast move measured 42.5-47.2% against
            # the ~53% an option needs, so this is recorded and graded, never
            # traded, and the page must not imply otherwise.
            "shock": (None if state.shock is None else {
                "direction": state.shock.direction,
                "move": state.shock.move,
                "window_min": state.shock.window_min,
                "reference": state.shock.reference,
                "spot": state.shock.spot,
                "text": state.shock.describe(),
                "acted": False,
            }),
            "snapshot_ts": age["snapshot_ts"],
            "data_age_s": age["data_age_s"],
            # What the page shows. `data_age_s` is an ASSUMED constant on every
            # source here, so outside the session it understates the truth by
            # up to 25x. See `_age_at_least_s`.
            "age_at_least_s": age["age_at_least_s"],
            "age_is_measured": age["age_is_measured"],
            # WHY the age is what it is: as fetched, held since the last fetch
            # (the ordinary state between two fetches in session), or the
            # market shut since the last close. Only the last is a frozen
            # market, and the header chip must not call the first two dead.
            "age_reason": age["age_reason"],
            "assumed_delay_s": snap.assumed_delay_s,
            # Decided on the FLOOR, the same age the chip's colour and the
            # gates read. On the assumed `data_age_s` the same frozen
            # after-close book flipped between stale and not stale with cycle
            # noise while it was six hours old (BLIND-RUN-BCD-W5, survivor 48).
            "stale": age["stale"],
            "contracts": len(snap.quotes),
            "gex": {
                "net": g.total, "call": g.call_total, "put": g.put_total,
                "call_wall": g.call_wall, "put_wall": g.put_wall,
                "flip": flip, "coverage": g.coverage,
                # Provenance travels with the number. Every field below is
                # already computed inside `GexResult` and was read by nobody, so
                # a GEX map reached the page looking like a measurement of
                # dealer positioning -- which nobody can make. `is_floor` says
                # rows with real exposure could not be priced and the totals
                # understate the book by an unknown amount; the two IV counts
                # say how much of it is the vendor's volatility and how much is
                # this repository's fitted surface; `oi_asof` names the session
                # whose close the open interest describes, stated rather than
                # computed as today-minus-one, which is wrong every Monday and
                # every holiday; `assumptions` carries the modelling choices in
                # words, including the unverifiable one that dealers are long
                # calls and short puts.
                "basis": str(g.basis), "spot_used": g.spot,
                "is_floor": g.is_floor,
                "vendor_iv": g.vendor_iv_contracts,
                "fitted_iv": g.fitted_iv_contracts,
                "oi_asof": g.oi_asof.isoformat() if g.oi_asof else None,
                "assumptions": list(g.assumptions),
                "by_strike": [
                    {"strike": s.strike, "call": s.call_gex, "put": s.put_gex,
                     "net": s.net}
                    for s in g.by_strike
                    if abs(s.strike - snap.spot) / snap.spot <= 0.08
                ],
            },
            "flow": {
                "kind": flow_kind,
                "call_volume": f.call_volume, "put_volume": f.put_volume,
                "put_call_ratio": f.put_call_volume_ratio,
                "call_premium_share": f.call_premium_share,
                # P-6 (UI-N6): why a value is missing, or None when it is not. The page drew a bare dash.
                **dict(zip(("put_call_ratio_why", "call_premium_share_why"), _flow_missing_reasons(f), strict=True)),
                "total_premium": f.total_premium,
                "top": [
                    # Unpublished is None, not the stand-in 0.0 (survivor 59).
                    {"strike": r.quote.strike, "right": r.quote.right,
                     "volume": (r.quote.volume
                                if getattr(r.quote, "volume_known", True) else None),
                     "open_interest": (
                         r.quote.open_interest
                         if getattr(r.quote, "open_interest_known", True) else None),
                     "vol_oi": r.vol_oi, "premium": r.premium, "unusual": r.unusual}
                    for r in f.top_by_premium(12)
                ],
            },
            "chain": {
                "expiry": chain_expiry.isoformat() if chain_expiry else None,
                "dte": (chain_expiry - asof).days if chain_expiry else None,
                "band": chain_band,
                "rows": chain_rows,
                "expired_hidden": expired_hidden,
            },
        }

    @app.get("/api/news")
    def news(limit: Limit = 12, max_age_h: WindowHours = 24.0) -> dict[str, Any]:
        """Breaking news, split into scheduled and unscheduled.

        The split matters because the two demand opposite trades. Scheduled news
        has its uncertainty already priced, which is why the front expiry can
        carry a volatility premium of thirty points. Unscheduled news is where
        the reaction has not happened yet.
        """
        now = dt.datetime.now(dt.UTC)
        # One view: the clusters, the ceiling that clips them and the book the
        # data-accuracy term is read off all come from one cycle. Read
        # separately they need not: the count printed at the top of this panel
        # is a count of `state.clusters` while the ceiling came from
        # `state.cycles[-1]`, and those two are rebound at different moments.
        view = state.view
        last = view.cycle
        clusters = view.clusters
        # The news panel shows the *unclipped* score. A halted bot has a zero
        # confidence ceiling, which is right for trading and useless for
        # reading: it made every headline display as 0%. The ceiling is
        # reported separately so the reason is visible.
        # None before any cycle: no ladder has set a level, and serving 1.0
        # asserted one nobody set (BLIND-RUN-BCD-W5, survivor 62).
        ceiling = last.level.confidence_ceiling if last else None
        # `band=`, not the bare default: an operator who has narrowed
        # `single_leg_delta_min` must not leave this panel scoring the
        # shipped configuration's band while the engine trades a narrower
        # one (compute-market#18).
        accuracy = (
            assess_data(view.snapshot, band=TradeableBand.from_config(state.config))
            if view.snapshot is not None else None
        )
        window = is_in_event_window(
            now, earnings_mode=earnings_blackout_mode(state.config))

        # Feeds return large archives: measured median item age across eight
        # live sources was 10 days. Showing that as "breaking news" is worse
        # than showing nothing, so anything older than the window is excluded
        # and the count of what was filtered is reported instead.
        cutoff = now - dt.timedelta(hours=max_age_h)
        fresh = [c for c in clusters
                 if c.first_seen is not None and c.first_seen >= cutoff]

        rows = []
        for cluster in fresh:
            score = score_cluster(cluster, now, ceiling=1.0)
            capped = (min(score.confidence, ceiling)
                      if ceiling is not None else None)
            timing = classify_timing(cluster, now=now)
            # Direction from the deterministic prior for the event class. A
            # hardcoded "unclear" blocked every reading regardless of evidence.
            # Resolved exactly as the engine does. Reading DIRECTIONAL_PRIOR
            # directly made the dashboard disagree with the decision it was
            # supposed to be showing: the prior maps 6 of 14 event classes and
            # none to UP, so every bullish story rendered as "unclear" and
            # permanently blocked here while the engine traded it.
            prior = direction_for_cluster(cluster)
            reading = explain(
                score.confidence,
                direction=prior,
                timing=timing,
                components=score.components,
                sources=sorted(cluster.origins),
                data=accuracy,
                in_event_window=window.name if window else None,
                # `learned=`: a calibrated band floor must actually classify
                # readings, not sit unread beside a frozen prior
                # (compute-market#18's sibling, learning-core#8).
                learned=getattr(state.calibration, "band_floors", None),
            )
            first = cluster.first_seen
            rows.append({
                "cluster_id": cluster.cluster_id,
                "headline": cluster.items[0].title if cluster.items else "",
                "extra_headlines": [i.title for i in cluster.items[1:4]],
                "event_class": str(cluster.event_class),
                "timing": str(timing),
                "sources": sorted(cluster.origins),
                "source_count": len(cluster.origins),
                "first_seen": first.isoformat() if first else None,
                "age_s": (now - first).total_seconds() if first else None,
                "direction": prior,
                "is_social_only": cluster.is_social_only,
                "history": _precedent_json(state, str(cluster.event_class)),
                "confidence": reading.confidence,
                "confidence_after_ceiling": (round(capped, 3)
                                             if capped is not None else None),
                "band": str(reading.band),
                "action": str(reading.action),
                "meaning": reading.meaning,
                "reasons": reading.reasons,
                "blockers": reading.blockers,
                "components": score.components,
            })
        # Social chatter is separated rather than mixed in. StockTwits alone
        # produced most of the recent volume in live testing, and at a 0.20
        # reliability prior it can never clear an action threshold, so letting
        # it fill the breaking-news panel hides the journalism underneath.
        social = [r for r in rows if r["is_social_only"]]
        reported = [r for r in rows if not r["is_social_only"]]
        reported.sort(key=lambda r: (-r["confidence"], r["age_s"] or 0))
        social.sort(key=lambda r: r["age_s"] or 0)

        return {
            "scheduled": [r for r in reported if r["timing"] == Timing.SCHEDULED][:limit],
            "unscheduled": [r for r in reported if r["timing"] == Timing.UNSCHEDULED][:limit],
            "unknown": [r for r in reported if r["timing"] == Timing.UNKNOWN][:limit],
            "social": social[:6],
            "social_count": len(social),
            "window_hours": max_age_h,
            "confidence_ceiling": ceiling,
            "fresh_clusters": len(fresh),
            "total_clusters": len(clusters),
            "filtered_as_old": len(clusters) - len(fresh),
            "event_window": (
                {"name": window.name, "when": window.when.isoformat(),
                 "kind": window.kind} if window else None
            ),
            "upcoming": [
                {"name": e.name, "when": e.when.isoformat(), "kind": e.kind,
                 "days": round((e.when - now).total_seconds() / 86400, 1),
                 # A date somebody extrapolated is not a date the company
                 # announced, and the page says which this is.
                 "confirmed": bool(e.confirmed), "source": e.source}
                for e in upcoming_events(now, days=120)
            ],
            # What each hard-coded calendar can still be trusted about, read
            # quietly (no log line, no once-a-day slot taken from the loop).
            "calendar": _calendar_payload(now),
        }

    @app.get("/api/contracts")
    def contracts() -> dict[str, Any]:
        """The compact per-contract view: this week, and the forward months."""
        view = state.view
        snap = view.snapshot
        if snap is None:
            return {"available": False}
        asof = market_date(snap.snapshot_ts)
        week = week_table(snap, asof)
        forward = forward_table(snap, asof)
        ctx = _buy_context(state, view)
        # The cap the proposer and R2 enforce, not the configured constant.
        # This read `max_cost_per_contract` while the same response's `limits`
        # served the live cap, so the table offered "the most-traded contract
        # this account could actually buy" at $227 against a $211.93 cap
        # (BLIND-RUN-BCD-W5, survivor 2).
        budget = float(ctx["cap"])
        by_symbol = {q.occ_symbol: q for q in snap.quotes}
        cfg = state.config or {}
        return {
            "available": True,
            "spot": snap.spot,
            "asof": asof.isoformat(),
            # The age of the chain THESE tables were built from, computed
            # exactly as `/api/market` computes it off the same snapshot, so
            # each caption on the page carries the age of its own payload.
            **_chain_age_fields(state, snap, dt.datetime.now(dt.UTC)),
            # The gates, shipped rather than hardcoded in the page. R4's own
            # docstring says the delta band is 0.40-0.65 and the config says
            # 0.08-0.65; the config is authoritative and the docstring is stale,
            # so a client that typed either number in would be wrong about one
            # of them.
            "limits": {
                "delta_min": cfg.get("single_leg_delta_min"),
                "delta_max": cfg.get("single_leg_delta_max"),
                "min_premium": cfg.get("min_premium"),
                "max_spread_fraction": cfg.get("max_spread_fraction"),
                "min_open_interest": cfg.get("min_open_interest"),
                "max_dte": cfg.get("max_dte"),
                "cap": ctx["cap"],
                "threshold": ctx["threshold"],
                "dry_run": ctx["dry_run"],
                "may_open": ctx["may_open"],
            },
            "week": [
                _week_row(r, by_symbol.get(r.occ_symbol), ctx)
                for r in week
            ],
            # A volume or open interest the source did not publish is served as
            # None, never as its stand-in 0.0, and an unknown-volume contract
            # is kept rather than silently filtered out as untraded
            # (BLIND-RUN-BCD-W5, survivor 59). It sorts after the published
            # ones within its expiry, since there is no volume to rank it by.
            "forward_contracts": [
                {"expiry": q.expiry.isoformat(),
                 "dte": (q.expiry - asof).days,
                 "strike": q.strike, "right": q.right,
                 "premium": q.mid or q.last, "cost": (q.mid or q.last) * 100,
                 "volume": q.volume if q.volume_known else None,
                 "open_interest": (q.open_interest if q.open_interest_known
                                   else None),
                 "vol_oi": ((q.volume / q.open_interest)
                            if q.volume_known and q.open_interest_known
                            and q.open_interest > 0 else None),
                 "iv": q.iv, "delta": q.delta}
                for q in sorted(
                    (x for x in snap.quotes
                     if 0 <= (x.expiry - asof).days <= 65
                     and (not x.volume_known or x.volume > 0)
                     and x.mid is not None
                     and abs(x.strike - snap.spot) / snap.spot <= 0.12),
                    key=lambda x: (x.expiry, not x.volume_known,
                                   -(x.volume * (x.mid or 0))),
                )[:120]
            ],
            "forward": [
                {"expiry": e.expiry.isoformat(), "dte": e.dte,
                 "call_oi": e.call_oi, "put_oi": e.put_oi,
                 "call_volume": e.call_volume, "put_volume": e.put_volume,
                 "put_call_volume": e.put_call_volume,
                 "net_gex": e.net_gex, "atm_iv": e.atm_iv, "lean": e.lean,
                 **_busiest_contract(snap, e.expiry, budget)}
                for e in forward
            ],
            "summary": _put_call_summary(snap, asof, budget),
        }

    @app.get("/api/signals")
    def signals(limit: Limit = 200) -> dict[str, Any]:
        """The cycle's own ranked signals, exactly as the engine used them.

        This used to re-derive everything at request time: re-scoring each news
        cluster with a fresh clock, ranking with ``ceiling=1.0`` where the
        engine passes the capability level's, calling ``rank_contracts`` with no
        ``act_threshold`` at all, and never applying ``apply_volatility``.

        Four consequences, all of them the panel disagreeing with the decision
        it exists to explain:

        * every ``action`` was decided at the module default of 0.75 while the
          same response reported ``threshold: 0.44``, so a 0.60 signal arrived
          as "hold" beside a stated bar of 44%;
        * confidences ran up to 30% above the engine's, because the volatility
          re-weight is bounded 0.70-1.10 and was missing;
        * degraded cycles scored higher here than in the engine;
        * one contract appeared once per news cluster, with a different
          confidence each time, so any join picked whichever came first.

        None of that is fixable by patching the re-derivation, because a second
        implementation of a decision is a second decision. The proposer
        publishes what it ranked; this serves it.
        """
        view = state.view
        sigs = list(view.signals)
        threshold = (view.signals_threshold if view.signals_threshold is not None
                     else _threshold_in_force(state))
        last_ranked_at = (view.signals_at.isoformat()
                          if isinstance(view.signals_at, dt.datetime) else None)
        # An earlier cycle's ranking is withheld, not served as this cycle's.
        # `state.signals` is written only by `propose`, so every cycle that
        # never called it (an engine halt, a tick that returned first) left the
        # previous list standing -- hours of "actionable" rows after the engine
        # stopped proposing (BLIND-RUN-BCD-W5, survivor 44). The age is still
        # served.
        stale_ranking = view.signals_current is False and bool(sigs)
        if stale_ranking:
            sigs = []
        if not sigs:
            # SAY WHICH ONE. This used to offer three candidate causes -- "no
            # chain, no reading, or nothing survived the funnel" -- and leave
            # the reader to guess, which on a quiet session is the whole
            # content of the panel. All three are decidable from state that is
            # already in hand, so the guess-list was a choice not to look.
            snap = getattr(state.view, "snapshot", None)
            quotes = len(getattr(snap, "quotes", ()) or ()) if snap else 0
            # `CycleView` never carried a `reading` attribute -- this always
            # read the `getattr` default, so the "a view was formed" branch
            # below was dead code and `had_reading` was always False
            # (BLIND-RUN-REST3 survivor api-2#3). `CycleResult.candidates`
            # is the real, already-published count of what `propose`
            # actually formed this cycle before ranking, so a positive count
            # is genuine evidence a view was formed.
            candidates = getattr(view.cycle, "candidates", None)
            reading = candidates if candidates else None
            if snap is None or not quotes:
                why = ("no option chain this cycle, so there was nothing to "
                       "rank at all")
            elif not reading:
                blocker = _binding_factor_note(state)
                why = (f"the chain had {quotes:,} contracts, but no strategy "
                       f"formed a view{blocker}")
            else:
                why = (f"a view was formed ({reading} candidate(s)), but none of "
                       f"the {quotes:,} contracts survived the affordability and liquidity "
                       f"funnel -- see the cost cap and the spread limit")
            if stale_ranking:
                why = (f"this cycle ranked nothing -- the engine returned before "
                       f"proposing -- and the last ranking, from an earlier "
                       f"cycle at {last_ranked_at or 'an unrecorded time'}, is "
                       f"not served as this one's")
            return {
                "available": False, "threshold": threshold, "signals": [],
                "actionable": 0, "contracts": quotes,
                "had_reading": reading is not None,
                "last_ranked_at": last_ranked_at,
                "desk": _signal_desk_block(view, dt.datetime.now(dt.UTC)),
                "note": why,
            }
        rows = [
            {
                "symbol": sig.row.occ_symbol, "strike": sig.row.strike,
                "right": sig.row.right, "expiry": sig.row.expiry.isoformat(),
                "dte": sig.row.dte, "cost": sig.row.cost,
                "direction": sig.direction, "confidence": sig.confidence,
                "news_factor": sig.news_factor,
                "conviction_factor": sig.conviction_factor,
                "flow_factor": sig.flow_factor,
                "precedent_factor": sig.precedent_factor,
                "regime_factor": sig.regime_factor,
                "data_factor": sig.data_factor,
                "carried_by": sig.carried_by, "agreement": sig.agreement,
                "action": sig.action, "quantity": sig.quantity,
                "reasons": list(sig.reasons), "blockers": list(sig.blockers),
                "actionable": sig.is_actionable,
            }
            for sig in index_signals(sigs).values()
        ]
        rows.sort(key=lambda r: -r["confidence"])
        actionable = [r for r in rows if r["actionable"]]
        return {
            "available": True,
            "threshold": threshold,
            "at": (view.signals_at.isoformat() if view.signals_at else None),
            "last_ranked_at": last_ranked_at,
            "desk": _signal_desk_block(view, dt.datetime.now(dt.UTC)),
            "signals": rows[:limit],
            "actionable": len(actionable),
            "note": ("" if actionable else
                     f"nothing reaches {threshold:.0%} this cycle"),
        }

    @app.get("/api/watchlist", response_model=None)
    def watchlist() -> dict:
        """Potential buys: what the bot would trade, and what is stopping it.

        Read-only, like everything else here. It proposes nothing and places
        nothing; the risk engine remains the only route to an order.

        Computed ONCE per published cycle. The page fetches this and
        ``/api/potential`` in the same refresh, and ``/api/potential`` builds
        its rows from this one, so the whole computation -- measured at 9 s
        per request on the live process -- ran twice per five-second poll,
        inside the process that runs the trading loop (BLIND-RUN-BCD-W5,
        survivor 54). The cache is keyed on the published view's identity, so
        a new cycle is always recomputed and a view assembled by the reader
        (nothing published yet) is never cached.
        """
        # One view: the book being ranked, the news reading applied to it and
        # the chart filter over it all come from one cycle, not a mixture.
        view = state.view
        cached = state._watch_cache
        if view.published and cached and cached[0] is view:
            return cached[1]
        payload = _watchlist_for(view)
        if view.published:
            state._watch_cache = (view, payload)
        return payload

    def _watchlist_for(view: CycleView) -> dict:
        import functools

        from tbot.compute.confidence import assess_data, explain
        from tbot.compute.contracts import week_table
        from tbot.compute.gex import walls_for_expiry
        from tbot.compute.timeto import market_date, years_to_expiry
        from tbot.compute.volatility import assess_volatility
        from tbot.compute.watchlist import build_two_sided_watchlist

        snap = view.snapshot
        if snap is None:
            return {"available": False, "note": "no chain snapshot yet"}
        asof = market_date(snap.snapshot_ts)
        cfg = state.config
        # `band=`: score the operator's actual tradeable band, not the
        # shipped default (compute-market#18).
        acc = assess_data(snap, band=TradeableBand.from_config(cfg))
        # Marks come off the view, not off the state: a handler reading a
        # per-cycle field directly can straddle two cycles, which is the whole
        # reason CycleView exists.
        cap = affordable_cap(cfg, getattr(state, "portfolio", None), view.marks)
        rows = [r for r in week_table(snap, asof, max_dte=45, limit=400,
                                      near_spot=0.25) if r.cost <= cap]
        if not rows:
            return {"available": False, "note": f"nothing at or under ${cap:.2f}"}

        # The live news reading, applied to both directions. A call and a put
        # are opposite trades, so each is scored under the reading it pays off
        # on rather than under one direction the caller happened to assume.
        best = 0.0
        for c in view.clusters:
            try:
                best = max(best, score_cluster(c, dt.datetime.now(dt.UTC),
                                               ceiling=1.0).confidence)
            except Exception:
                continue
        mk = lambda d: explain(  # noqa: E731
            best, direction=d, timing="unscheduled", components={},
            sources=["live"], data=acc,
            learned=getattr(state.calibration, "band_floors", None))
        regime = view.regime
        # The bar the desk decides with, the bot's own config for the R3 gate,
        # and the exit rules the engine holds. This ranked at the module's 0.75
        # while the desk acts at `learning_act_threshold` (0.40 live), gated on
        # a config `build_watchlist` loaded for itself, and quoted a fresh
        # `ExitRules()`'s horizon -- so READY was judged at a bar almost twice
        # the real one and "news at X%" named that bar (BLIND-RUN-BCD-W5,
        # survivor 52).
        act_threshold = _threshold_in_force(state)
        rules = getattr(state, "exit_rules", None) or ExitRules()
        hold_hours = rules.max_hold_hours
        rank = functools.partial(
            lambda rs, rd: rank_contracts(rs, rd, regime=regime, data=acc,
                                          act_threshold=act_threshold,
                                          show_threshold=0.0))
        watches = build_two_sided_watchlist(
            rows, reading_up=mk("up"), reading_down=mk("down"), spot=snap.spot,
            rank_fn=rank,
            walls={e: walls_for_expiry(snap, e) for e in {r.expiry for r in rows}},
            vols=assess_volatility(snap, asof, daily_closes=state.daily_closes),
            regime_direction=regime.direction if regime else "unclear",
            # Time to expiry is the cap on the horizon, not the horizon. The
            # watchlist computes the odds over the shorter of this and the hold
            # the exit rules allow, because a probability to expiry describes a
            # position the engine would have closed hours earlier.
            years_to={r.occ_symbol: years_to_expiry(snap.snapshot_ts, r.expiry)
                      for r in rows},
            thetas={q.occ_symbol: q.theta for q in snap.quotes if q.theta},
            # Derived from the learning data that exists; anything the bot
            # writes to the state directly wins over it.
            outcomes=_trigger_outcomes(state),
            asof=asof,
            limit=20,
            config=cfg,
            hold_hours=hold_hours,
            act_threshold=act_threshold,
        )
        return {
            "available": True,
            "spot": snap.spot,
            "news_now": round(best, 3),
            "hold_horizon_hours": hold_hours,
            "probability_note": (
                f"odds of touching the target within the {hold_hours:.0f} trading "
                f"hours the exit rules allow a position to be held, not by expiry"
            ),
            "outcomes_note": (
                "sample and hit_rate come from the learning loop. A count with no "
                "rate is its aggregate over resolved decisions: evidence about the "
                "bot, not about this kind of trigger, and never enough to validate "
                "a row"
            ),
            "watches": [
                {
                    "contract": w.row.occ_symbol,
                    "strike": w.row.strike, "right": w.row.right,
                    "dte": w.row.dte, "cost": round(w.row.cost, 2),
                    "direction": w.direction,
                    "trigger": str(w.trigger), "needs": w.detail,
                    "confidence_if_triggered": round(w.confidence_if_triggered, 3),
                    "target": w.wall,
                    "target_move": w.move_required,
                    "probability": w.probability,
                    "probability_to_expiry": w.probability_to_expiry,
                    "probability_horizon_hours": w.horizon_hours,
                    "decay_per_day": w.decay_per_day,
                    "decay_fraction": w.decay_fraction,
                    "days_to_half": w.days_to_half,
                    "decay_note": w.decay_note,
                    "decay_warning": w.decay_beats_the_wait,
                    "validated": w.is_validated,
                    "sample": w.sample,
                    "hit_rate": w.hit_rate,
                    "vol_note": w.vol_note,
                }
                for w in watches
            ],
        }

    @app.get("/api/resilience", response_model=None)
    def resilience() -> dict:
        """Whether the bot is up, and what it has had to survive.

        A dashboard that only shows green when things are fine is not much use.
        This shows the recoveries, because a bot that restarted nine times
        overnight is telling you something even though it is running now.
        """
        wd = state.watchdog
        return {
            "running": state.is_live,
            # Which process owns the data directory, asked of the kernel rather
            # than of a file: two bots on one directory both replay the ledger,
            # both write fills and both trade, and nothing raises -- the account
            # is otherwise the only place it shows up. `peek` is read-only in
            # the strict sense the dashboard requires: it opens the lockfile
            # O_RDONLY, creates neither directory nor file, and cannot release
            # the lock it is reporting on. That last property is specific to
            # `flock` and is pinned by test.
            "data_dir_owner": _data_dir_owner(state),
            # The off-machine copy of the trade record, and whether it is
            # actually being made. `PostgresMirror.status()` had no reader
            # anywhere in `src`: Supabase could have gone unreachable at 09:35
            # of a live session and no panel and no line would have said so,
            # while the connect breaker backed off to its 900-second cap.
            #
            # Read from what the loop published rather than asked here. The
            # reading opens the local queue database, and this page polls every
            # five seconds -- the same rule that keeps the venue check off the
            # request path, for the same reason.
            #
            # `None` means the loop has not published one, which is "nobody has
            # checked" and is rendered as that, never as healthy.
            "mirror": getattr(state, "mirror_status", None),
            # CACHE-BOOT-WARNING (25 Nov 2026): where the settings rows came from. A boot on the local copy looked like any other
            # boot, and the boot rows are never read again, so a process that started on the copy runs on it for its life. Read from
            # what the loop published (`ConfigTable.status()`, no I/O); ages are worked out here, at the request's clock, and no free
            # text is served. `None` is "no reading published", rendered as that and never as healthy.
            "settings": _settings_source_status(state),
            # LEARNING-ARCHIVE (22 Nov 2026): what the locked, versioned archive of the learning state holds. `None` is "no
            # archive in this process" (a reporting process, or the switch off), never "healthy". `stale` is true when the working
            # lessons.json was written more than five minutes after the last instant the archive CONFIRMED it (a new version, or a save
            # or a sweep that found the same bytes; fix round 1, S2), so a quiet restart or a weekend is not stale. Read from the
            # archive's in-memory manifest, with one `stat` of lessons.json; the manifest is read again only when its size changed
            # (another process appended to it).
            "learning_archive": _learning_archive_status(state),
            # HOST-CLOCK-ALARM (25 Nov 2026): the host clock's offset from the venue's stamps, bounded from the day's fills, as the loop
            # last published it. `None` is "nobody published a reading", never "ok"; `state` `unknown` is "no fill with a send time
            # today", never "ok" either. No order id and no path is served.
            "host_clock": _host_clock_status(state),
            "last_heartbeat": (state.last_heartbeat.isoformat()
                               if state.last_heartbeat else None),
            "idle_s": round(wd.idle_s, 1) if wd else None,
            "beats": wd.beats if wd else None,
            "stalled": wd.expired() if wd else False,
            "restarts": len(state.restarts),
            "recent": [
                {"at": r.at.isoformat(), "attempt": r.attempt,
                 "reason": r.reason, "backoff_s": round(r.backoff_s, 1)}
                for r in state.restarts[-10:]
            ],
        }

    @app.get("/api/blockers")
    def blockers() -> dict[str, Any]:
        """Why the bot is not trading, factor by factor.

        The score is a product, so one weak factor stops everything. This names
        which one, because a bot that silently never trades looks identical to a
        bot that is being patient.
        """
        now = dt.datetime.now(dt.UTC)
        # One view. This panel multiplies four factors together and then names
        # the smallest one, so factors measured off two different cycles do not
        # merely make the product wrong -- they can name the wrong constraint,
        # on the one panel whose entire job is naming the constraint.
        view = state.view
        snap = view.snapshot
        last = view.cycle
        # `band=`: score the operator's tuned tradeable band, not the shipped
        # default (compute-market#18).
        accuracy = (assess_data(snap, band=TradeableBand.from_config(state.config))
                    if snap is not None else None)

        best_news = 0.0
        best_headline = ""
        best_sources = 0
        # Tracked beside the three above rather than folded into them, so the
        # instrumentation exists even on a cycle where every cluster scores
        # 0.0. "The best story rated 0%" is a measurement; leaving the panel
        # blank there is how a fortnight went by with no record of how close
        # anything got.
        best_cluster: NewsCluster | None = None
        best_score = None
        for cluster in view.clusters:
            sc = score_cluster(cluster, now, ceiling=1.0)
            if sc.confidence > best_news:
                best_news = sc.confidence
                best_headline = cluster.items[0].title if cluster.items else ""
                best_sources = len(cluster.origins)
            if best_score is None or sc.confidence > best_score.confidence:
                best_cluster, best_score = cluster, sc

        # The chart, read for the direction of the story being scored, as
        # `decision.py` reads it. Always "up" here meant a bearish story was
        # multiplied by the bullish chart factor, so the panel could name the
        # chart as the constraint -- or clear it -- wrongly (BLIND-RUN-BCD-W5,
        # survivor 50). An unread chart is carried at 1.0, as the engine
        # carries it, and is served as UNMEASURED rather than as a measured
        # 100% (survivor 32).
        direction = (direction_for_cluster(best_cluster)
                     if best_cluster is not None else "unclear")
        regime_factor = 1.0
        regime_why = "no chart read"
        if view.regime is not None:
            regime_factor, regime_why = view.regime.factor(direction)

        # A news poll the engine SKIPPED is not a news reading of zero. The
        # engine records the skip on the cycle ("so news was not polled this
        # cycle") or the failure ("news: ..."), and this served both as a
        # measured 0.0 that became the binding factor (survivor 32).
        news_polled = _news_was_polled(last)

        # No snapshot is no measurement. It was a data factor of 0.0, which
        # tied with news at 0.0, and `min` then blamed the news for a block
        # whose real cause was that no chain existed (survivor 51).
        data_factor = accuracy.score if accuracy else None
        flow_factor, flow_why = _blocker_flow(
            view, state.config, getattr(state, "portfolio", None))
        # A flow factor that cannot be measured is carried through the product
        # at the same 0.5 the decision path uses for a contract with no open
        # interest to compare volume against. It is stated in the panel rather
        # than hidden, and it is never the old optimistic 0.95.
        assumed_flow = 0.5 if flow_factor is None else flow_factor
        # With no chain there is no product at all: an unmeasured factor must
        # never produce a measured-looking score.
        product = (None if data_factor is None
                   else best_news * assumed_flow * regime_factor * data_factor)
        ceiling = (None if data_factor is None
                   else 1.0 * assumed_flow * regime_factor * data_factor)
        threshold = _threshold_in_force(state)

        # Which of R, C and D is actually holding the best story down, read off
        # the published components by the same helper `/api/news_to_trade`
        # uses, so the two panels cannot word one constraint two ways.
        #
        # It replaces `"needs a second independent outlet" if best_sources < 2`,
        # which was wrong in both directions. A tier-one filing reaches
        # corroboration 1.0 from ONE origin -- the only route in this scorer
        # that clears the bar at all -- and was told to go and find a second
        # outlet. A two-origin story decaying past its half-life was told
        # nothing was missing. The origin count says nothing about which term
        # is smallest; the components say exactly.
        capping = _capping_term(best_score.components if best_score else None)
        news_detail = _news_instrumentation(
            best_cluster, best_score, capping, now,
            cluster_count=len(view.clusters))

        news_why = (f"best of {len(view.clusters)} clusters, {best_sources} "
                    f"source(s): {best_headline[:60]}"
                    if best_headline else "no Tesla-relevant clusters")
        chain_why = (_chain_ceiling_note(f"{state.chain_router.last.summary()}", state.config)
                     if state.chain_router is not None
                     and getattr(state.chain_router, "last", None) else "no chain")
        factors = [
            {"name": "news",
             "value": round(best_news, 3) if news_polled else None,
             "why": (news_why if news_polled else
                     f"not polled this cycle -- {_news_skip_reason(last)} -- so "
                     f"nothing was measured; the engine had no news thesis "
                     f"either, which is the conservative direction"),
             "assumed_for_product": (None if news_polled
                                     else round(best_news, 3)),
             # Nothing to fix about a story that already clears the bar in
             # force. A fresh tier-one filing scores ~0.93 with R and C both
             # pinned at 1.0, so recency is arithmetically its smallest term
             # and naming it would print "the story is decaying" beside the
             # one story in this scorer that is ready to trade.
             "fix": ("" if best_news >= threshold
                     else (capping or {}).get("fix", ""))},
            {"name": "flow",
             "value": round(flow_factor, 3) if flow_factor is not None else None,
             "why": flow_why,
             "assumed_for_product": None if flow_factor is not None else assumed_flow,
             "fix": ("a chain with an affordable contract that passes the "
                     "liquidity gate" if flow_factor is None else "")},
            {"name": "chart",
             "value": (round(regime_factor, 3) if view.regime is not None
                       else None),
             "why": (regime_why if view.regime is not None else
                     "no chart read -- carried at 1.0, as the engine carries an "
                     "absent chart, and not a measurement"),
             "assumed_for_product": None if view.regime is not None else 1.0,
             "fix": ""},
            {"name": "data",
             "value": round(data_factor, 3) if data_factor is not None else None,
             "why": (chain_why if data_factor is not None else
                     "no chain snapshot has been read, so there is no data "
                     "quality to measure"),
             "fix": ("a source with a published timestamp and two-sided quotes"
                     if data_factor is not None and data_factor < 0.70 else
                     "a chain snapshot" if data_factor is None else "")},
        ]
        # A factor with no measurement cannot be the binding one: naming it
        # would tell the operator to fix the thing the panel simply could not
        # read. It is reported as unmeasured instead.
        measured = [f for f in factors if f["value"] is not None]
        binding = min(measured, key=lambda f: f["value"]) if measured else None
        binding_name = binding["name"] if binding else "unmeasured"

        # Two ceilings, never blended, each carrying where it came from. The
        # first is arithmetic: what the product would be if news reached its
        # maximum of 1.0. The second is evidence: the best any story has
        # actually reached on this source list, from the news ledger.
        recorded = dict(_recorded_news_ceiling(state))
        best_recorded_news: float | None = None
        if recorded["sufficient"] and recorded["best_confidence"] is not None:
            # The live cycle counts too. The record must never claim the source
            # list cannot exceed a number this very cycle has exceeded -- the
            # ledger is written after the tick, so it lags by one.
            best_recorded_news = max(
                float(recorded["best_confidence"]), float(best_news))
        ceiling_recorded = (
            None if best_recorded_news is None or data_factor is None
            else best_recorded_news * assumed_flow * regime_factor * data_factor)
        # The number the ceiling was actually built from, published beside the
        # ledger's own so the two can never be confused: quoting the stored
        # 0.3340 while the ceiling was computed from a live 0.93 would be a
        # sentence about a different measurement than the one on the bar.
        recorded["best_including_this_cycle"] = best_recorded_news

        # None with no chain: nothing can be scored, so reachability is not
        # established in either direction.
        theoretically_reachable = None if ceiling is None else ceiling >= threshold
        # Below the sample floor, or with no ledger, this is None: unknown, and
        # unknown is not a refusal any more than it is a zero. Reachability
        # then falls back to the arithmetic ceiling and says so.
        measurably_reachable = (
            None if ceiling_recorded is None else ceiling_recorded >= threshold)
        reachable = (theoretically_reachable if measurably_reachable is None
                     else theoretically_reachable and measurably_reachable)
        if theoretically_reachable is None:
            reachable = None

        # Only blame the source list when NEWS is actually what binds. With a
        # live tier-one filing the payload publishes news 0.926 and
        # binding_factor "data", and this branch still said "no source on the
        # list has produced it" -- the same misattribution this endpoint was
        # changed to stop, one level down. The recorded ceiling is a fact about
        # history; it is not the constraint when this minute has already beaten
        # it.
        news_is_binding = str(binding_name or "").lower().startswith("news")
        if ceiling is None:
            verdict = (
                "NOT measurable: no chain snapshot has been read, so no score "
                "can be formed and no factor -- the news least of all -- is the "
                "constraint. The missing chain is.")
        elif measurably_reachable is False and news_is_binding:
            verdict = (
                f"NOT reachable on this source list: the best confidence any "
                f"story has ever reached here, this cycle included, is "
                f"{float(best_recorded_news):.0%} over "
                f"{recorded['sample']} recorded clusters, which arrives at "
                f"{ceiling_recorded:.0%} against a {threshold:.0%} bar. "
                f"Perfect news would give {ceiling:.0%}, but no source on the "
                f"list has produced it: the constraint is the SOURCE LIST, not "
                f"the story. Only a tier-one item "
                f"({', '.join(sorted(TIER1))}) reaches corroboration 1.0 from "
                f"a single origin."
            )
        elif measurably_reachable is False:
            # The record says no story here has cleared it; this cycle's own
            # news is not what binds. Report the binding factor, and say the
            # record is history rather than a verdict on now.
            verdict = (
                f"NOT reachable this cycle: the {binding_name} factor is the "
                f"constraint. Separately, no story on this source list has ever "
                f"reached the bar over {recorded['sample']} recorded clusters "
                f"-- but that is the record, not this minute, and news is not "
                f"what is binding right now.")
        elif not theoretically_reachable:
            verdict = (
                f"NOT reachable: even perfect news gives {ceiling:.0%}. "
                f"The {binding_name} factor is the constraint.")
        else:
            verdict = "reachable: waiting for a strong enough story"
        return {
            # None before any cycle has looked: "nobody has checked" is not a
            # measured "closed" (BLIND-RUN-BCD-W5, survivor 61).
            "market_open": bool(last.market_open) if last else None,
            "run_state": state.run_state,
            "level": str(last.level) if last else None,
            "threshold": threshold,
            "current_best": None if product is None else round(product, 3),
            "ceiling_with_perfect_news": (None if ceiling is None
                                          else round(ceiling, 3)),
            "ceiling_with_best_recorded_news": (
                None if ceiling_recorded is None else round(ceiling_recorded, 3)),
            "news_ceiling_measured": recorded,
            "news_detail": news_detail,
            "reachable": reachable,
            "reachable_in_theory": theoretically_reachable,
            "reachable_on_the_record": measurably_reachable,
            "factors": factors,
            "binding_factor": binding_name,
            "verdict": verdict,
            # P-3 (UIS-8): the risk rules that refuse a long_term buy, from the refusal ledger. The factors
            # above are the news path; this is the gate the only strategy that trades faces.
            "long_term_gate": _long_term_gate_payload(state, view, now),
            "chain_attempts": [
                a.describe() for a in
                (state.chain_router.last.attempts
                 if state.chain_router is not None
                 and getattr(state.chain_router, "last", None) else [])
            ],
            # Cumulative across cycles, unlike `chain_attempts` above (one
            # cycle only): which source keeps winning and which keeps losing
            # and why, so a run of fallback cycles onto the same source is
            # visible instead of only the latest one.
            #
            # Safe to copy without a lock even though the trading-loop thread
            # writes these same dict objects every ~60s cycle with no lock
            # held here: `ChainRouter._record_counts` never mutates
            # `source_wins` / `refusals` in place, it builds a whole new dict
            # and reassigns the attribute (see its docstring), so whatever
            # object this read observes is either the old, complete one or
            # the new, complete one -- never one caught mid-mutation. A plain
            # `dict(...)` copy here was previously the wrong pattern for a
            # dict that DOES get mutated in place; it is the right one for a
            # dict that is only ever swapped in whole.
            "chain_source_wins": dict(
                getattr(state.chain_router, "source_wins", None) or {}),
            "chain_refusals": {
                src: dict(reasons) for src, reasons in
                (getattr(state.chain_router, "refusals", None) or {}).items()
            },
        }

    @app.get("/api/news_to_trade")
    def news_to_trade(limit: Limit = 6) -> dict[str, Any]:
        """Story by story: will this one make it buy, and if not, what is missing?

        The operator asked for one box. News arrives, it gets rated, the chart
        either confirms the direction or does not, and out of that comes a buy
        or a reason there was not one. Every part of that already existed and
        no single panel showed the chain: `/api/news` had the confidence,
        `/api/blockers` had the factors that multiply it, and the 37% the data
        factor takes off appeared on no page at all.

        Read-only, like everything here. It names what is missing; it cannot
        supply it, and it cannot buy anything.

        Both readings are taken inside one request, so the news on this panel
        and the factors beside it come from one cycle rather than from two
        requests landing either side of a publish. `one_cycle` reports whether
        that held: the trading loop can publish while this handler runs, and a
        reading that spans two cycles says so rather than looking clean.

        Upstream and downstream, named rather than assumed. The input is
        published by the trading loop's `publish_cycle`, once per 60-second
        cycle, as the clusters, the snapshot and the chart read this reads back
        through `state.view`. The output is consumed by `renderNewsToTrade` in
        `web/static/index.html`, visible as the "Will this news make it buy?"
        section, fetched inside `refresh()` on the page's five-second poll.
        Across a restart it holds nothing: this endpoint persists nothing and
        remembers nothing, so a fresh process answers with no stories and says
        no cycle has finished rather than serving the last one it saw. Nothing
        here is per-venue, so there is no venue for a consumer to confuse.
        """
        view = state.view
        r = view.regime
        # The chart, read for each direction a story can carry. `regime.factor`
        # is the engine's own function -- `decision.py` calls exactly this to
        # ask whether the chart agrees with the direction it is scoring -- so
        # the panel and the decision cannot disagree about the chart.
        #
        # A missing chart is carried at 1.0 because that is what the engine
        # does with one, and it is labelled unread rather than printed as a
        # measurement.
        chart: dict[str, dict[str, Any]] = {}
        for d in ("up", "down", "unclear"):
            if r is None:
                chart[d] = {"factor": 1.0, "why": "no chart read available",
                            "verdict": "unread"}
                continue
            factor, why = r.factor(d)
            chart[d] = {
                "factor": round(float(factor), 3), "why": why,
                "verdict": ("no direction" if d not in ("up", "down")
                            else "with" if factor > 1.0
                            else "against" if factor < 1.0 else "neutral"),
            }

        # A wide read of the news buckets, narrowed to `limit` after the join:
        # the ordering is the news endpoint's own, and truncating before the
        # sort would pick from three separately-capped lists.
        payload = _news_to_trade(
            news(limit=24, max_age_h=24.0), blockers(),
            chart=chart, chart_measured=r is not None,
            data_measured=view.snapshot is not None, limit=limit)

        cycle = view.cycle
        now = dt.datetime.now(dt.UTC)
        payload["cycle_age_s"] = (
            round((now - cycle.at).total_seconds(), 1) if cycle else None)
        # The page polls every five seconds and the loop runs every sixty, so
        # this is a re-read of one cycle's published reading, not a stream. A
        # panel that implies otherwise invites the operator to watch it for a
        # move that cannot appear between polls.
        payload["cycle_seconds"] = float(
            (getattr(state, "config", None) or {}).get("cycle_seconds", 60))
        payload["one_cycle"] = state.view.cycle is cycle
        return payload

    @app.get("/api/regime")
    def regime() -> dict[str, Any]:
        """What the 5-minute chart says. A filter on news, never a signal alone.

        Intraday technical rules do not survive data-snooping correction once
        costs are included, so the chart adjusts a directional view rather than
        producing one.
        """
        view = state.view
        r = view.regime
        # The recorded Webull bars are served in BOTH branches: with no chart read
        # they are exactly what the reader needs to see (WB-E).
        try:
            bars = _bars_payload(state, view, dt.datetime.now(dt.UTC))
        except Exception as exc:                    # a panel never raises
            log.exception("the bars block could not be built")
            bars = {"recorded": False, "mode": None, "intervals": [],
                    "note": f"the recorded bars could not be read: {type(exc).__name__}"}
        if r is None:
            return {"available": False, "bars": bars,
                    "note": "no chart read yet; needs 250 five-minute bars to converge"}
        up_factor, up_why = r.factor("up")
        down_factor, down_why = r.factor("down")
        return {
            "available": True,
            "bars": bars,
            # Which bar this was read off, and how old it is.
            **_last_bar(view),
            "momentum": str(r.momentum),
            "extension": str(r.extension),
            "rsi": r.rsi,
            "macd": r.macd_line,
            "macd_signal": r.macd_signal,
            "macd_histogram": r.macd_histogram,
            "just_crossed": r.just_crossed,
            "bars_used": r.bars_used,
            "describe": r.describe(),
            "effect": {"up": {"factor": up_factor, "why": up_why},
                       "down": {"factor": down_factor, "why": down_why}},
            "note": "a filter on news, never an entry on its own",
        }

    @app.get("/api/intraday")
    def intraday() -> dict[str, Any]:
        """Today's regular-session five-minute bars, for the Graphs tab only.

        UI-3. The TSLA chart had no series to draw: ``/api/regime`` and
        ``/api/forecast`` serve an age and a verdict, never the bars. This
        serves the very series the chart read and the forecast band are built
        from (``view.intraday``), cut to the regular session of the market's
        own date (Eastern, from the exchange calendar -- early closes
        included), and nothing else: no signal, no level, no direction.

        Unknown is not zero: no series is ``available: false`` with the
        reason, and a series that ends before today's open is ``available:
        true`` with ``bars: []`` and the instant it does end, so the page can
        say "no bars yet today" rather than draw yesterday. The bars are held
        once per published view; their age is computed per request.
        """
        view = state.view
        series = getattr(view, "intraday", None)
        raw = getattr(series, "bars", None)
        if not raw:
            return {"available": False,
                    "note": "no five-minute series this cycle; nothing is drawn "
                            "rather than a line that was not measured",
                    **_last_bar(view)}
        now = dt.datetime.now(dt.UTC)
        day = market_date(now)

        def compute() -> tuple[bool, Any]:
            sess = session_for(day)
            bars = []
            for b in raw:
                ts = getattr(b, "ts", None)
                if not isinstance(ts, dt.datetime) or ts.tzinfo is None:
                    continue
                et = ts.astimezone(ET)
                if et.date() != day or not getattr(b, "is_regular_session", True):
                    continue
                if sess is not None and not (sess.open <= et < sess.close):
                    continue
                vals = [getattr(b, k, None) for k in ("open", "high", "low", "close")]
                # A bar with an unreadable price is a gap, never a zero.
                ok = all(isinstance(v, (int, float)) and not isinstance(v, bool)
                         and math.isfinite(v) and v > 0 for v in vals)
                bars.append({"t": et.isoformat(),
                             "o": vals[0] if ok else None,
                             "h": vals[1] if ok else None,
                             "l": vals[2] if ok else None,
                             "c": vals[3] if ok else None})
            return True, {
                "symbol": getattr(series, "symbol", None),
                "interval": getattr(series, "interval", None),
                "session_date": day.isoformat(),
                "session_open": sess.open.isoformat() if sess else None,
                "session_close": sess.close.isoformat() if sess else None,
                "bars": bars}

        _ok, held = _ledger_cached(state, "intraday", view, day, compute)
        return {"available": True, **held, **_last_bar(view),
                "note": "regular-session bars of the market's date, from the "
                        "same series the chart read is built on"}

    @app.get("/api/precedent")
    def precedent() -> dict[str, Any]:
        """How each news class has moved the stock before."""
        book = state.precedent
        if book is None:
            return {"available": False,
                    "note": "no precedent recorded yet; the bot has seen no outcomes"}
        return {
            "available": True,
            "summary": book.summary(),
            "classes": [
                {"event_class": p.event_class, "sample": p.sample,
                 "observed_sample": p.observed_sample,
                 "median_move": p.median_move, "up_rate": p.up_rate,
                 "direction": p.direction, "sufficient": p.sufficient,
                 "trustworthy": p.trustworthy, "describe": p.describe()}
                for p in book.all()
            ],
        }

    @app.get("/api/confidence")
    def confidence() -> dict[str, Any]:
        """What the confidence rate means, and how good the data behind it is."""
        snap = state.view.snapshot
        # `band=`: score the operator's tuned tradeable band, not the shipped
        # default (compute-market#18).
        accuracy = (assess_data(snap, band=TradeableBand.from_config(state.config))
                    if snap is not None else None)
        cal = state.calibration
        learned = getattr(cal, "band_floors", {}) if cal else {}
        # The age FLOOR beside the assumed staleness, and `tradeable` withheld
        # past the bot's own bound on it. This panel printed "Chain age 15m
        # assumed" and "Tradeable yes" about a book hours old while
        # `/api/blockers` and the chain chip beside it said it was too old to
        # open on (BLIND-RUN-BCD-W5, survivor 33). Display only: the gates
        # read the same floor themselves (R9), this only stops the page
        # contradicting them.
        floor_age = (_age_at_least_s(snap, dt.datetime.now(dt.UTC))
                     if snap is not None else None)
        too_old = (floor_age is not None and floor_age > float(
            (state.config or {}).get("max_chain_staleness_s", 1200)))
        return {
            "bands": [
                {"band": str(s.band), "floor": learned.get(str(s.band), s.floor),
                 "prior_floor": s.floor,
                 # NOT `str(s.band) in learned`: `calibration.band_floors`
                 # seeds every key from the priors
                 # (`band_floors=dict(prior_band_floors)`), so that
                 # membership test was True before a single observation was
                 # ever graded -- "any calibration exists, including one
                 # with zero adjustments" (BLIND-RUN-REST3 survivor
                 # learning-core#7). The real signal is whether the stored
                 # floor actually MOVED from the prior.
                 "learned": (str(s.band) in learned
                            and learned[str(s.band)] != s.floor),
                 "action": str(s.action), "size_multiplier": s.size_multiplier,
                 "delta_min": s.delta_min, "delta_max": s.delta_max,
                 "meaning": s.meaning}
                for s in sorted(BANDS, key=lambda b: -b.floor)
            ],
            "formula": "confidence = source reliability x corroboration x recency",
            "data_accuracy": (
                {"score": accuracy.score, "label": accuracy.label,
                 "staleness_s": accuracy.staleness_s,
                 # Whether that staleness was measured or assumed. It has been
                 # assumed on all 6,159 rows of the live `chain_summary`
                 # (queried read-only 2026-09-19T19:35Z), while the page printed
                 # it as a fact. "Stale data is always visibly stale" cuts both ways:
                 # a number nobody measured must not be drawn as one somebody
                 # did.
                 #
                 # `staleness_is_measured`, NOT `age_is_measured`: /api/market
                 # already serves `age_is_measured` and it means something
                 # else there -- whether the PUBLISHER stamped the book. Two
                 # endpoints serving one key for two questions is how a reader
                 # ends up answering the wrong one.
                 "staleness_is_measured": accuracy.staleness_is_measured,
                 "measured_age_s": accuracy.measured_age_s,
                 "measured_age_contracts": accuracy.measured_age_contracts,
                 "greeks_from_overlay": accuracy.greeks_from_overlay,
                 "greek_coverage": accuracy.greek_coverage,
                 "quotable_share": accuracy.quotable_share,
                 "sources_agreeing": accuracy.sources_agreeing,
                 "age_at_least_s": floor_age,
                 "past_staleness_bound": too_old,
                 "tradeable": bool(accuracy.is_tradeable) and not too_old,
                 "notes": accuracy.notes}
                if accuracy else None
            ),
        }

    @app.get("/api/learning")
    def learning() -> dict[str, Any]:
        """What the bot has learned, and what it is still refusing to conclude."""
        cal = state.calibration
        if cal is None:
            return {"available": False,
                    "note": "no calibration yet; every threshold at its prior",
                    "readiness": _readiness_view(state)}
        return {
            "available": True,
            # The gate between virtual money, paper money and real money. Shown
            # here rather than computed and filed away: a readiness verdict
            # nobody can see is a readiness verdict nobody acts on, and this
            # repository has a habit of building those.
            "readiness": _readiness_view(state),
            "observations": getattr(cal, "observations", 0),
            "is_learning": getattr(cal, "is_learning", False),
            "summary": cal.summary() if hasattr(cal, "summary") else "",
            "updated_at": getattr(cal, "updated_at", None),
            "adjustments": [
                {"key": a.key, "prior": a.prior, "learned": a.learned,
                 "sample": a.sample, "hit_rate": a.hit_rate,
                 "reason": a.reason, "describe": a.describe()}
                for a in getattr(cal, "adjustments", [])
            ],
            "source_weights": getattr(cal, "source_weights", {}),
            "class_direction": getattr(cal, "class_direction", {}),
            # Per-strategy grading, which `earned_confidence` reads to decide
            # whether a path has earned its confidence or must keep its prior.
            # It was computed on every cycle and served to nobody, so three
            # separate defects along the venue chain -- the writer, the pending
            # payload, the resolved payload -- each stayed invisible from the
            # page while the number that would have exposed them sat one
            # attribute away. Carried now, with the tier that was being lost.
            "path_performance": getattr(cal, "path_performance", None) or {},
            # DRIVE-LOCK (21 Nov 2026): the last record each path reached the floor with. The opening drive's gate
            # holds a path that was judged there and refused when a later change leaves it under the floor.
            "judged_at_floor": getattr(cal, "judged_at_floor", None) or {},
            # What the startup restatement changed in the PRIMARY store, and
            # when. It happens once, in `LearningLoop.load`, and on the live
            # record it rewrote `mean_reversion` from $710.17 to $228.67 and
            # `opening_drive` from -$56.32 to -$59.64 while growing its sample
            # from 3 to 8 -- with its return value discarded at the only call
            # site and no log line on the branch that changed something. A
            # figure that moves under the operator must be visible somewhere
            # the operator looks.
            "restatement": getattr(getattr(state, "learning_loop", None),
                                   "last_restatement", None),
            "model_error_abs": getattr(cal, "model_error_abs", None),
        }

    @app.get("/api/opening_drive")
    def opening_drive() -> dict[str, Any]:
        """What the clock and the tape said about the drive this cycle.

        Read-only, like every route here. The drive fires inside the entry
        window the configuration defines (``window``, read from
        ``opening_drive_first_entry_min`` and ``opening_drive_end_min``, never a
        typed time) on a move from the official open, so for most of the
        session the useful answer is *why it did not* -- which was computed
        every cycle and shown nowhere.
        """
        r = getattr(state, "opening_drive", None)
        window = _drive_window(state.config)
        if r is None:
            return {"available": False, "window": window,
                    "why": "no reading yet this session"}
        now = dt.datetime.now(dt.UTC)
        cycle_s = _cycle_seconds(state.config)
        view_at = state.view.at
        stale, stale_why, age_s = _drive_freshness(
            getattr(r, "at", None), view_at, now, cycle_s)
        return {
            "available": True,
            "window": window,
            # How old the reading is, and whether the proposer is still writing
            # it: `fires` is only rewritten when the proposer is reached, so it
            # stayed true through four halted cycles (TEN-SEC). Display only.
            "age_s": age_s,
            "cycle_seconds": cycle_s,
            "view_at": view_at.isoformat() if isinstance(view_at, dt.datetime) else None,
            "stale": stale,
            "stale_why": stale_why,
            "market_closed": not _regular_session_open(now),
            "at": getattr(r, "at", None).isoformat() if getattr(r, "at", None) else None,
            "fires": getattr(r, "fires", None),
            "in_window": getattr(r, "in_window", None),
            "direction": getattr(r, "direction", None),
            "move": getattr(r, "move", None),
            "session_open": getattr(r, "session_open", None),
            "last": getattr(r, "last", None),
            "bar_age_s": getattr(r, "bar_age_s", None),
            "why": getattr(r, "why", ""),
            # F15 (24 Nov 2026): the previous session's close and the move against it, beside the move from today's open
            # (``move``). The chip said "drive up" all day after a gap; it now says both. Read from the stored final
            # bars (``tbot.web.prior_close``), from ``config["data_dir"]`` only. Display only: nothing reads these but the chip.
            **drive_prior_close_fields((state.config or {}).get("data_dir"), getattr(r, "at", None),
                                       getattr(r, "session_open", None), getattr(r, "last", None)),
        }

    @app.get("/api/macd_rsi")
    def macd_rsi() -> dict[str, Any]:
        """The operator's MACD/RSI reversal rule, run on PAPER money: the last cycle's state and
        today's per-bar rows.

        Read-only, like every route here. The writer is ``Application._record_macd_rsi`` (the
        state, once a cycle, and the ``macd_rsi_bar`` rows); this reads the state and, on the
        private read-only connection, today's rows for the EASTERN market date. It carries its own
        age and a stale marker in session time, says so when no cycle has published yet, and
        says why the rows could not be read rather than serving an empty day. **A decision of the
        operator's, not a measured edge**; one GET is all there is, and no field here can reach
        a trade.
        """
        try:
            return _macd_rsi_payload(state, dt.datetime.now(dt.UTC))
        except Exception as exc:                    # a panel never raises
            log.exception("the MACD/RSI reading is not readable")
            built = f"The bot could not build the MACD/RSI reading: {type(exc).__name__}."
            return {"available": False, "state": None, "rows": [], "day": None,
                    "rows_error": built, "why": built,
                    "age_s": None, "stale": True,
                    "stale_why": "The endpoint failed. Nothing here is current.",
                    "market_closed": None, "cycle_seconds": _cycle_seconds(state.config)}

    @app.get("/api/cycles")
    def cycles(limit: Limit = 30) -> list[dict[str, Any]]:
        """One row per tick, with failures separated from normal behaviour.

        ``errors`` and ``notes`` come from the same engine list. Nothing is
        dropped -- every entry the engine recorded appears in exactly one of
        them -- but a cycle that declined to open inside the flatten window is
        not a cycle that went wrong, and a panel that cannot tell the two apart
        is a panel that reports a healthy afternoon in red.
        """
        out = []
        account = getattr(state.venue_status, "account", None)
        for c in state.view.cycles[-limit:]:
            out.append({
                "at": c.at.isoformat(),
                "level": str(c.level),
                "market_open": c.market_open,
                "news_items": c.news_items,
                "clusters": c.clusters,
                "top_confidence": c.top_confidence,
                "candidates": c.candidates,
                "orders": len(c.orders),
                "rejections": c.rejections,
                "errors": [_without_account_id(e, account) for e in c.errors
                           if not _is_normal_cycle_note(e)],
                "notes": [_without_account_id(e, account) for e in c.errors
                          if _is_normal_cycle_note(e)],
                "truncated": c.truncated,
                "elapsed_s": c.elapsed_s,
                "summary": c.summary(),
            })
        return list(reversed(out))

    @app.get("/api/refusals")
    def refusals(limit: Limit = 25) -> dict[str, Any]:
        """The refusal log out of the ledger. Every refusal, not the last fifty.

        ``record_rejection`` has written the ``rejection`` table since the
        ledger existed and nothing in ``src`` ever read it back -- a writer with
        no reader, which is the same defect as a component with no caller and
        the one this repository keeps paying for. The in-memory panel that used
        to sit beside it counted ``state.cycles`` -- this process's last fifty
        ticks, gone on restart -- and only the reason codes of contracts that were
        EVALUATED, while the four codes that are 99% of all refusals
        (``NO_CANDIDATE``, ``LEVEL_SHUT``, ``INGEST_SLOW``, ``DISCOVERY_SKIPPED``)
        go straight to this ledger. It was empty exactly when its question
        mattered, and its route is retired: this table is a strict superset.

        It is the densest thing a quiet session produces. On a day with no fills
        the refusals are not merely informative, they are the entire dataset.

        ``today`` (by rule, on the market's Eastern date) and ``writer`` (whether
        the recorder has gone quiet) come from a private read-only connection,
        once per published view -- the trading loop never waits on either.

        Read-only, like everything here: one SELECT, no write path exists. It
        never raises -- an unreadable ledger reports itself unreadable, because
        a panel that can break takes the page down with it, and ``total: null``
        rather than ``0`` because no ledger is not no refusals.
        """
        conn = state.conn
        empty: dict[str, Any] = {
            "available": False, "total": None, "rules": [], "recent": [],
            "today": None, "writer": None, "today_note": None,
            "note": "no ledger attached; the refusal log cannot be read",
        }
        if conn is None:
            return empty
        # Both reads under the write lock, and both row sets *consumed* inside
        # the guard. The trading loop and this request drive the same
        # connection object (`connect()` opens `check_same_thread=False`), and
        # the two live 500s on 2026-09-14 came from exactly this shape. The
        # comprehensions below used to sit outside the `try`, so a torn row
        # raised IndexError past the handler rather than being caught here.
        try:
            with write_lock():
                # The newest row per rule is joined on ``max(rejection_id)``
                # (insertion order), not read from bare columns beside three
                # min/max aggregates: SQLite documents that choice as
                # arbitrary when there is more than one, and ``max(as_of)`` is
                # a TEXT maximum, which does not order instants across offsets.
                rules = conn.execute(
                    """SELECT g.rule_code, g.n, g.first_seen,
                              r.as_of AS last_seen, r.detail
                         FROM (SELECT rule_code, count(*) AS n,
                                      min(as_of) AS first_seen,
                                      max(rejection_id) AS newest
                                 FROM rejection GROUP BY rule_code) g
                         JOIN rejection r ON r.rejection_id = g.newest
                     ORDER BY g.n DESC, g.rule_code"""
                ).fetchall()
                recent = conn.execute(
                    """SELECT r.as_of, r.rule_code, r.detail, c.occ_symbol
                         FROM rejection r
                    LEFT JOIN option_contract c ON c.contract_id = r.contract_id
                     ORDER BY r.rejection_id DESC
                        LIMIT ?""",
                    (max(1, min(int(limit), 200)),),
                ).fetchall()
            account = getattr(state.venue_status, "account", None)
            by_rule = [
                {"rule_code": r["rule_code"], "count": int(r["n"]),
                 "plain": _refusal_plain(str(r["rule_code"])),
                 "first_seen": r["first_seen"], "last_seen": r["last_seen"],
                 "detail": _without_account_id(r["detail"], account)}
                for r in rules
            ]
            latest = [
                {"as_of": r["as_of"], "rule_code": r["rule_code"],
                 "detail": _without_account_id(r["detail"], account),
                 "symbol": r["occ_symbol"]}
                for r in recent
            ]
            total = sum(int(r["n"]) for r in rules)
        except (sqlite3.Error, IndexError, ValueError, TypeError, KeyError) as exc:
            log.warning("refusal log not readable: %s", exc)
            return {**empty,
                    "note": f"the refusal log could not be read: {exc}"}

        # Today's count and the recorder's own witness come from the private
        # read-only connection, once per published view: the loop never waits
        # on either.
        extras = _refusal_ledger_extras(
            state, state.view, dt.datetime.now(dt.UTC))
        return {
            "available": True,
            "total": total,
            "rules": by_rule,
            "recent": latest,
            **extras,
            "note": ("every refusal ever recorded, from the ledger. A rule code "
                     "is a refusal to open, not a loss."),
        }

    @app.get("/api/shadow")
    def shadow() -> dict[str, Any]:
        """The forward shadow loop's top picks, graded after the hold.

        ``Application._record_shadow_loop`` writes a ``shadow_prediction`` row
        for the bot's top ranked candidates on every check that has any, and
        grades the due ones every check. Nothing read it back except an offline
        script, so the whole record was invisible on the one page anyone looks
        at. This is that reader.

        **A counterfactual, never an outcome.** Every row is modelled from the
        recorded option chain (bought at its limit, sold at the bid when the
        hold ends), before fees; none is a fill. Below the thirty
        non-overlapping holds CLAUDE.md section 5 names as the floor, the
        response carries NO win or loss split at all -- ``independent_wins``,
        ``win_rate`` and ``interval`` are null -- so the page cannot leak a
        finding the sample does not support.

        Read on a private read-only connection, cached per published view; every
        age and the waiting/due/overdue split are computed per request. Read
        only, like everything here: no write path exists.
        """
        try:
            return _shadow_payload(state, state.view, dt.datetime.now(dt.UTC))
        except Exception as exc:                    # a panel never raises
            log.exception("shadow record not readable")
            return {"available": False,
                    "note": f"the shadow record could not be read: "
                            f"{type(exc).__name__}"}

    @app.get("/api/exit_arms")
    def exit_arms() -> dict[str, Any]:
        """The live exit arms graded against the real exits, per arm.

        EA-4. The writer is ``Engine._exit_arms_step`` (behind
        ``exit_arms_shadow_enabled``, ON by default); this reads the ``exit_shadow`` rows
        and the ledger's round trips on the private read-only connection, once per
        published view, and pairs each lot with its real exit through
        ``tbot.risk.exit_arms``. A failed read is ``available: false`` with a note,
        never an empty table; below 30 independent windows over 15 trading days an
        arm is INSUFFICIENT and the response says so. Read-only: no write path.
        """
        try:
            return _exit_arms_payload(state, state.view, dt.datetime.now(dt.UTC))
        except Exception as exc:                    # a panel never raises
            log.exception("exit arms not readable")
            return {"available": False, "arms": None, "enabled": None,
                    "switched_off": False,
                    "note": f"the exit arms could not be read: {type(exc).__name__}"}

    @app.get("/api/all_trades")
    def all_trades(days: AllTradesDays = 5) -> dict[str, Any]:
        """Every trade made or would-have-made, by kind, for the last ``days`` sessions.

        Item 17. Four kinds, never blended: ``paper`` (real Webull round trips, after fees),
        ``shadow`` (own picks the risk rules allowed), ``what_if`` (counterfactuals and picks a
        named gate stopped) and ``blocked`` (signals that never reached a priced row). Independent
        counts per day, "insufficient" under 30, degraded windows excluded and counted, capped
        writers' ceilings and every source's own age. Read-only: no write path.
        """
        try:
            return _all_trades_payload(state, state.view, dt.datetime.now(dt.UTC), days)
        except Exception as exc:                    # a panel never raises
            log.exception("all trades not readable")
            return {"available": False, "days": [],
                    "note": f"the trades could not be read: {type(exc).__name__}"}

    @app.get("/api/premarket")
    def premarket() -> dict[str, Any]:
        """The pre-market call (watch only): today's state, the call, the inputs, the grade.

        PM-B. The writer is ``PremarketRecorder`` (off by default); this reads the
        ``premarket_call`` rows on the private read-only connection and computes today's
        state against the calendar at request time, so a recorder that has died reads
        SILENT and not as the last row it wrote. A failed read is ``available: false``
        with the reason in words, never an empty report. Read-only: no write path, and
        no field a trading path could act on.
        """
        try:
            return _premarket_payload(state, dt.datetime.now(dt.UTC))
        except Exception as exc:                    # a panel never raises
            log.exception("the pre-market call is not readable")
            return {"available": False, "watch_only": True, "recorder_enabled": None,
                    "never_trades": "Never places, sizes or blocks a trade.",
                    "note": f"the pre-market call could not be read: {type(exc).__name__}"}

    @app.get("/api/watch_macd_rsi")
    def watch_macd_rsi(symbol: str = "TSLA") -> dict[str, Any]:
        """One symbol's MACD/RSI page: live RSI/MACD/ADX on closed 5-minute bars, today's signals
        and what happened to each, the (shadow) trades, the pre-market look and the tallies.
        TSLA is the only watched symbol since 20 Nov 2026 (N13: SPY and QQQ were removed), so it
        is the default; any other symbol answers ``available: false``.

        The writer is ``MacdRsiWatcher`` (once a cycle, after the tick; record only); this reads the
        files it writes under ``<data_dir>/macd_rsi_watch/`` and the clock, nothing else. A symbol
        with no file is ``NO DATA``, a stale bar is ``STALE``, and a tally below 30 sessions is
        ``INSUFFICIENT``. ``symbol=all`` answers for every watched symbol at once (the dashboard's
        one read a refresh). Carries the paper-experiment line: the rule has shown no measured edge.
        Read-only: one GET, no write path, and no field a trading path could act on.
        """
        try:
            from tbot.web import macd_rsi_watch_view

            cfg = state.config or {}
            now = dt.datetime.now(dt.UTC)

            def traded(_symbol: str, day: dt.date) -> dict[str, Any]:
                # Asked for TSLA only: the trading path's own record.
                return _macd_rsi_tsla_view(state, day, now)

            if str(symbol).strip().lower() == "all":
                return macd_rsi_watch_view.payload_all(cfg, cfg.get("data_dir"), now,
                                                       traded_provider=traded)
            return macd_rsi_watch_view.payload(cfg, cfg.get("data_dir"), symbol, now,
                                               traded_provider=traded)
        except Exception as exc:                    # a panel never raises
            log.exception("the MACD/RSI page is not readable")
            return {"available": False,
                    "note": f"the MACD/RSI page could not be read: {type(exc).__name__}"}

    @app.get("/api/long_term")
    def long_term() -> dict[str, Any]:
        """The long-term strategy's page: open positions it holds and its closed-trade count.

        LONG-TERM (27 Oct 2026). The writer is the trading path's own ledger hook
        (``tbot.app._note_long_term``, record only); this reads ``tbot.paper_trading.storage.long_term_log.
        LongTermLog`` and the live book, nothing else. A statistic below 30 closed trades is
        INSUFFICIENT. Carries the paper-experiment line, the direction-source caveat (the
        opening drive's own short-horizon read, reused, unproven at this horizon) and the
        no-backtest caveat. Read-only: one GET, no write path, and no field a trading path
        could act on (CLAUDE.md section 7).
        """
        try:
            from tbot.paper_trading.web import long_term_view

            return long_term_view.payload(
                state.config, getattr(state, "long_term_log", None), state.portfolio,
                dt.datetime.now(dt.UTC))
        except Exception as exc:                    # a panel never raises
            log.exception("the long-term page is not readable")
            return {"available": False,
                    "note": f"the long-term page could not be read: {type(exc).__name__}"}

    @app.get("/api/rule_loop")
    def rule_loop() -> dict[str, Any]:
        """The learning loop's nightly report, read from the file the nightly writes.

        LEARNING-LOOP T3.5. ``rule_loop/latest.json`` under the data directory (and the
        automatic-pause state file beside it) is read, cached by modified time, with no
        shared connection and no lock. A missing, broken or unfinished report answers 200 with
        ``available: false`` and a plain note, never a 500 and never zeros; a report that does
        not cover the latest completed session is marked ``stale``. Every figure is a virtual
        replay, labelled so. Read-only: one GET, no write path, nothing a trading path could
        act on.
        """
        try:
            from tbot.web import rule_loop_view

            return rule_loop_view.payload(state.config, dt.datetime.now(dt.UTC))
        except Exception as exc:                    # a panel never raises
            log.exception("the loop report is not readable")
            return {"available": False, "status": "error", "labels": ["virtual replay, not paper"],
                    "note": f"the loop report could not be read: {type(exc).__name__}",
                    "stale": None, "age_s": None, "session_date": None, "written_at": None,
                    "latest_completed_session": None, "fresh_until": None, "due_session": None,
                    "due_by": None, "stale_reason": None, "report": None,
                    "auto_pause": {"state": "unreadable", "record": None,
                                   "note": "the automatic-pause state was not read"}}

    @app.get("/api/research_daily")
    def research_daily() -> dict[str, Any]:
        """The daily research run's report, read from the file the runner writes.

        ``scripts/research_daily.py`` writes ``research_daily/YYYY-MM-DD.json`` and a
        ``latest.json`` pointer into the data directory once after the close; this serves
        the report that pointer names with its age and the date it covers, and says it is
        NOT CURRENT when no run has been written since the last close. A missing file is
        ``{"available": false, "why": ...}``, never an empty table. Read-only: one GET, no
        write path, and no field a trading path could act on.
        """
        try:
            from tbot.research import research_daily_report as rdr

            return rdr.served_view((state.config or {}).get("data_dir"),
                                   dt.datetime.now(dt.UTC))
        except Exception as exc:                    # a panel never raises
            log.exception("research daily not readable")
            return {"available": False, "status": "unreadable", "steps": None,
                    "why": f"the daily research report could not be read: {type(exc).__name__}"}

    @app.get("/api/cost_alternatives")
    def cost_alternatives() -> dict[str, Any]:
        """The nightly cost-alternatives shadow ledger, read from its JSON.

        CA-1 writes ``cost_alternatives.json`` by hand once after the close; this
        serves what it holds with its own "as of" and a stale marker. A missing
        file is ``not_produced``, a broken one ``unreadable``: neither is zeros.
        It reports and recommends nothing.
        """
        try:
            return _cost_alternatives_payload(state, dt.datetime.now(dt.UTC))
        except Exception as exc:                    # a panel never raises
            log.exception("cost alternatives not readable")
            return {"available": False, "status": "unreadable", "structures": None,
                    "note": "the cost-alternatives report could not be read: "
                            f"{type(exc).__name__}"}

    @app.get("/api/event_study")
    def event_study() -> dict[str, Any]:
        """The historical event study, read from the JSON the study writes.

        ``scripts/historical_event_study.py`` writes ``event_study.json``; this serves
        what it holds with its own "as of", its age against the study's cadence and
        every reason it is not current. A missing file is ``not_produced``, a broken
        one ``unreadable``: neither is zeros. A cell the study called INSUFFICIENT
        stays INSUFFICIENT and carries no number. It recommends nothing and one GET
        is all there is.
        """
        try:
            return _event_study_payload(state, dt.datetime.now(dt.UTC))
        except Exception as exc:                    # a panel never raises
            log.exception("event study not readable")
            return {"available": False, "status": "unreadable", "kinds": None,
                    "note": "the event study could not be read: "
                            f"{type(exc).__name__}"}

    @app.get("/api/llm_council")
    def llm_council() -> dict[str, Any]:
        """The nightly LLM-council review of the parameter tuner's proposals.

        A parallel build writes ``llm_council_board.json``; this serves whatever it
        holds, read fresh on every call, with a per-review panel verdict and every
        model's own answer. A missing file is ``not_produced``, a broken one
        ``unreadable``: neither is an empty, healthy-looking board. It decides
        nothing and recommends nothing -- the verdict shown is the panel's own.
        """
        try:
            return _llm_council_payload(state, dt.datetime.now(dt.UTC))
        except Exception as exc:                    # a panel never raises
            log.exception("llm council board not readable")
            return {"available": False, "status": "unreadable", "entries": None,
                    "note": f"the llm council board could not be read: {type(exc).__name__}"}

    @app.get("/api/daily_review")
    def daily_review() -> dict[str, Any]:
        """The once-a-day, end-of-session read-back for each real strategy
        (opening_drive, macd_rsi, long_term): a redacted summary of
        that day and a small free-model panel's closed read on it
        (``tbot.llm.daily_review_board``), plus the running input/output token total
        for today and the trailing week (the operator's own instruction, 9 Nov 2026:
        "keep a track of the tokens... use that less number").

        Read-only, like ``/api/llm_council`` a few lines above and following the
        identical pattern: a missing file is ``not_produced``, a broken one
        ``unreadable``, read fresh on every call. This panel decides nothing and
        applies nothing -- every verdict shown is the panel's own, logged only.
        """
        try:
            return _daily_review_payload(state, dt.datetime.now(dt.UTC))
        except Exception as exc:                    # a panel never raises
            log.exception("daily review board not readable")
            return {"available": False, "status": "unreadable", "days": None, "tokens": None,
                    "note": f"the daily review board could not be read: {type(exc).__name__}"}

    @app.get("/api/llm_console")
    def llm_console() -> dict[str, Any]:
        """The per-strategy, per-day console (LLM-CONSOLE, 13 Nov 2026): the daily review and
        day-chained discussion boards, the parameter tuner's live proposals and demotion
        verdict, and shadow auto-promotion's history, merged by strategy -- see
        ``_llm_console_payload``'s own docstring for the exact merge and what is deliberately
        out of scope for this first cut.

        Read-only, like every other panel here. Decides nothing and applies nothing.
        """
        try:
            return _llm_console_payload(state, dt.datetime.now(dt.UTC))
        except Exception as exc:                    # a panel never raises
            log.exception("llm console not readable")
            return {"available": False,
                    "note": f"the llm console could not be read: {type(exc).__name__}"}

    @app.post("/api/long_term/council_proposals/{key}/apply")
    def long_term_council_proposal_apply(key: str) -> dict[str, Any]:
        """Apply `long_term`'s own live, council-reviewed proposal for `key` -- the FIRST
        write-capable route this dashboard has ever served (LLM-CONSOLE Feature 7, 14 Nov
        2026). See `_resolve_long_term_proposal`'s own docstring for the full safety
        discussion; every actual decision is made by `tbot.learning.
        long_term_proposal_resolution.resolve_proposal`, never by this route itself.
        """
        return _resolve_long_term_proposal(state, key, "apply")

    @app.post("/api/long_term/council_proposals/{key}/dismiss")
    def long_term_council_proposal_dismiss(key: str) -> dict[str, Any]:
        """Dismiss (reject) `long_term`'s own live proposal for `key` -- writes nothing to the
        settings table, only records the outcome. See `_resolve_long_term_proposal`."""
        return _resolve_long_term_proposal(state, key, "dismiss")

    @app.post("/api/manual_close/{occ_symbol}/request")
    def manual_close_request(occ_symbol: str) -> dict[str, Any]:
        """The Sell button (LLM-CONSOLE Feature 7b, 14 Nov 2026): queue a manual close of
        `occ_symbol` through the exact write path `python -m tbot.ops.manual_close` itself
        already uses. See `_resolve_manual_close_request`'s own docstring for the full
        discussion. Writing a request does not sell anything itself: the running bot picks it up
        through the same table a CLI-written request uses, within seconds when its fast lane is
        on (``fast_lane`` in the reply) and on its next cycle otherwise. The reply says which.
        """
        reply = _resolve_manual_close_request(state, occ_symbol)
        # N16 slice 1: whether a Sell is sent within seconds (the switch is on AND the loop's
        # poll is wired, published by the application at boot), so the page words its answer
        # from the server and not from a guess. `null` until the application has published it
        # (S7). A flag only: nothing here wakes the loop.
        flag = state.manual_close_fast_lane
        reply["fast_lane"] = flag if isinstance(flag, bool) else None
        return reply

    @app.post("/api/run_now_request")
    def run_now_request(strategy: str | None = Query(default=None)) -> dict[str, Any]:
        """The "Run Council Now" button (RUN-NOW-TRIGGER, 15 Nov 2026): record that the
        operator asked the council/tuner/shadow-auto-promotion pipeline to run on its next
        cycle instead of waiting for the once-a-trading-day cadence. See
        `_resolve_run_now_request`'s own docstring. Writing this row does not run anything
        itself; each gate picks it up independently on its own next cycle.

        `strategy` (RUN-NOW-TRIGGER-PER-STRATEGY, 16 Nov 2026) is an optional QUERY
        parameter -- never a request body, which the dashboard's own page-wide lock
        (`tests/test_no_control_exists_anywhere_on_the_page.py`) categorically forbids on
        this page, with no exception mechanism, for any fetch -- and, absent, `None`:
        unscoped, today's original behaviour, where all four `TUNABLE_KEYS` strategies get
        a fresh pass. Naming one of them scopes the click to just that strategy's own
        proposal, in all three gates.
        """
        return _resolve_run_now_request(state, strategy)

    @app.get("/api/switches")
    def switches() -> dict[str, Any]:
        """Every on/off switch, generated from the live effective configuration.

        One row per boolean key of ``config.DEFAULTS`` plus the environment-only
        switches: ON, OFF or UNKNOWN (never OFF for a value that could not be
        read), where the value comes from, what it does, and the ``.env`` line
        that would change it. Nothing here changes anything.
        """
        try:
            return _switches_payload(state, dt.datetime.now(dt.UTC))
        except Exception as exc:                    # a panel never raises
            log.exception("switches not readable")
            return {"available": False, "rows": None,
                    "note": f"the switches could not be read: {type(exc).__name__}"}

    @app.get("/api/router")
    def router() -> dict[str, Any]:
        """The model layer: rotation, daily quota and prompt refusals.

        This served ``state.router_status``, a field nothing in ``src`` or
        ``tests`` ever assigned, so it answered ``{"available": false}`` to
        every request the process ever received -- confirmed against the live
        bot on 2026-09-09 -- and no page fetched it. One route away,
        ``AgentPanel.status`` said in its own docstring that "the dashboard
        renders this dict" and had no production caller at all. The stub is
        replaced by the reader that was missing.

        Read-only, like everything here: the panel is reported and never
        touched. An interface that could switch the agent layer on would be a
        second path into the decision loop.

        ``available: false`` when the layer is off, which is a supported
        configuration and not a fault -- the deterministic path is the floor and
        does not need a model.
        """
        now = dt.datetime.now(dt.UTC)
        jev = _jev_readout(state, now)
        panel = getattr(state, "agents", None)
        if panel is None:
            return {"available": False, "jev": jev,
                    "note": ("the agent layer is off in this process -- no "
                             "OPENROUTER_API_KEY, or llm_enabled is false -- so "
                             "the deterministic path decides at its own "
                             "confidence ceiling")}
        try:
            status = panel.status(now)
            if status.get("gate") == "DenyAll":
                # Built with the L1 deny-all gate: it can never send, so "enabled" and
                # "available" would say something false about it. The reason is the
                # answer, and the page draws it as one.
                why = ("denied by the L1 gate: this layer's client was built with "
                       "DenyAll and every call is refused, so the deterministic path "
                       "decides")
                return {"available": False, "enabled": False, "gate": "DenyAll",
                        "why": why, "note": why, "jev": jev}
            return {"available": True, "jev": jev, **status}
        except Exception as exc:                   # never break the panel
            log.debug("agent layer status unavailable", exc_info=True)
            return {"available": False, "jev": jev,
                    "note": f"agent status not readable: {type(exc).__name__}"}

    @app.get("/api/lab")
    def lab() -> dict[str, Any]:
        """The Strategy Lab leaderboard. Read-only, like everything here.

        Reports the readiness verdict beside every row rather than under it. A
        leaderboard whose top line reads as a winner while the qualification
        sits in a field nobody opens is how a book with eleven trades gets
        quoted as a result.

        And it reports the **heartbeat** beside the zeros, which is the half
        that was missing. Twelve rows of "0 trades" is not a result, it is an
        absence, and this panel had no way to say which absence: a book that
        examined a thousand contracts and refused every one looked exactly like
        a book whose rule had no view, and both looked exactly like a lab that
        had stopped running. Each row now carries what it actually did, counted
        per cycle -- see `shadow_learning/research/lab_heartbeat`.
        """
        board = getattr(state, "lab", None)
        if board is None:
            return {"available": False, "note": "the strategy lab is not running"}
        marks = state.view.marks
        try:
            diag = board.diagnosis()
            per_book = {b.spec.book_id: board.book_diagnosis(b.spec.book_id)
                        for b in board.books}
        except Exception:                      # never break the panel
            log.debug("lab heartbeat unreadable", exc_info=True)
            diag, per_book = {}, {}
        return {
            "available": True,
            # The whole run, from the journal, not this process's counter. It
            # read `cycles: 2` on a session that had run hundreds, because the
            # supervisor restarts and the counter does not survive it --
            # understating the work done on the one panel whose job is to
            # explain an empty leaderboard.
            "cycles": getattr(board, "cycles_run", board.cycles),
            "cycles_this_process": board.cycles,
            "n_trials": board.n_trials,
            "heartbeat": diag,
            "diagnosis": lab_sentence(diag, books=len(board.books)) if diag
            else "no heartbeat recorded yet",
            "books": [
                {
                    "book": s.spec.book_id,
                    "name": s.spec.name,
                    # What separates this book from the others. Without it the
                    # panel shows twelve rows that differ only by an opaque id,
                    # and the reader cannot tell a strategy from its mirror --
                    # which is the whole comparison the pairs exist to make.
                    "signal": s.spec.signal,
                    "invert": s.spec.invert,
                    # What decided the entry. A clock-triggered book reports an
                    # act threshold of 0.00, which on its own reads as the
                    # loosest row on the board; it is not a threshold that was
                    # cleared, it is a book whose threshold is not the gate, and
                    # a payload that carried only the bar could not say which.
                    "trigger": s.spec.trigger,
                    "scheduled_at": (s.spec.schedule.clock()
                                     if s.spec.schedule else None),
                    "side": s.spec.schedule.side if s.spec.schedule else None,
                    "schedule": (s.spec.schedule.describe()
                                 if s.spec.schedule else None),
                    "delta": [s.spec.effective_delta_min,
                              s.spec.effective_delta_max],
                    "hypothesis": s.spec.hypothesis,
                    "dte": [s.spec.dte_min, s.spec.dte_max],
                    "max_cost_per_contract": s.spec.max_cost_per_contract,
                    "capital": s.spec.capital,
                    "hold_hours": s.spec.max_hold_hours,
                    "target": s.spec.target_fraction,
                    "trades": s.metrics.n_trades,
                    "net": round(s.metrics.total_pnl, 2),
                    # S8 (22 Nov 2026): `trades` and `net` count the judged
                    # trades only (taken at L3 or L4); `equity` is the whole
                    # book. These two say what the first two left out. For a
                    # book with no open position:
                    # equity - capital - net == unjudged_net. Additive keys.
                    "unjudged_trades": s.unjudged_trades,
                    "unjudged_net": round(s.unjudged_net, 2),
                    "equity": round(s.equity, 2),
                    "open_positions": s.open_positions,
                    # "hand" for the 24 books this repo declares directly, "model" for
                    # one that reached the registry through
                    # tbot.shadow_learning.learning.model_proposed_books.validate_proposal -- CLAUDE.md
                    # section 3 singles out a model-authored book for extra scrutiny, and
                    # until this existed a reader could not tell one apart on the one
                    # leaderboard built to watch it (audit 2026-11-07 section 3.8). Not
                    # the same thing as "provenance" below, which is price-data lineage.
                    "origin": s.spec.origin,
                    "provenance": s.metrics.provenance,
                    # Provenance is not only the price tier. A book acting at a
                    # lower bar than the desk is different evidence at the same
                    # confidence, so the bar travels with the row and the count
                    # that would also have cleared the desk travels beside it.
                    "gates": s.spec.gates,
                    "act_threshold": s.spec.bar,
                    "exploring": s.is_exploring,
                    "cleared_live_bar": s.cleared_live_bar,
                    "verdict": str(s.verdict),
                    "score": s.score,
                    "ready": s.readiness.ready,
                    "readiness": s.readiness.summary(),
                    "failures": s.readiness.failures,
                    # Why this row reads zero. Counted per cycle rather than
                    # inferred from the absence of trades.
                    "heartbeat": per_book.get(s.spec.book_id, {}),
                    "why": lab_sentence(per_book[s.spec.book_id], books=1,
                                        bar=s.spec.bar)
                    if per_book.get(s.spec.book_id, {}).get("cycles")
                    else "no cycle recorded for this book",
                }
                for s in board.leaderboard(marks=marks)
            ],
        }

    @app.get("/api/features")
    def features() -> dict[str, Any]:
        """What is running, what is built but unwired, and what is not built.

        The panel exists because "it has tests" was repeatedly mistaken for "it
        works": the reflection log, the calibrator and the LLM panel each had a
        passing suite and no call site. Anything short of a traced call path
        from the entry point is reported as BUILDING, and anything absent as
        PLANNED, so the operator is never left inferring a gap from silence.

        And then it drifted the other way. Every row here was hand-written, so
        the strategy lab was still reported PLANNED with the evidence "no module
        in src/tbot" on a process that was serving twelve of its books from
        ``/api/lab``. The rows that describe something attached to this state
        object are now read off it at request time; the rest stay asserted,
        because nothing in the process can check them.
        """
        derived = _derived_feature_rows(state)
        rows = []
        for name, status, since, why in FEATURES:
            if status == DERIVED or name in derived:
                status, since, why = derived[name]
            rows.append({"name": name, "state": status, "since": since,
                         "evidence": _fill_feature_text(why, state.config)})
        return {
            "features": rows,
            "states": ["LIVE", DOWN, "OFF", "BUILDING", "PLANNED"],
            "live": sum(1 for r in rows if r["state"] == "LIVE"),
            # Named, so a client can tell a measurement from a claim.
            "derived": sorted(derived),
            "note": ("LIVE means the call path was traced from the entry point "
                     "and read on a live run; DOWN means switched on in this "
                     "process and not working; OFF means built and wired and "
                     "switched off in this process; BUILDING means built and "
                     "tested with nothing calling it. `since` is when the state "
                     "was last verified, not a launch date, and a derived row "
                     "was verified at the moment it was served."),
        }

    @app.get("/api/strategy_status")
    def strategy_status() -> dict[str, Any]:
        """The bot's trading strategies and exit/risk features: live, built
        and wired but off or record-only, or never built.

        Distinct from ``/api/features`` above: that endpoint catalogues
        infrastructure (the reflection log, the Postgres mirror, the strategy
        lab); this one catalogues the strategies and exit rules that decide
        what gets bought and sold, named the way CLAUDE.md section 4 names
        them.

        Every ``status`` is read from ``state.config`` -- the same resolved
        configuration ``/api/switches`` reads -- at request time, never a
        hand-written list: flip ``giveback_enabled`` or ``chart_gate_mode`` in
        the settings table or the environment and this page's answer for that
        row flips with it. ``long_term`` additionally checks that a
        ``long_term_log`` is actually attached to this process, because a flag
        reading True while nothing is wired to record its lots is exactly the
        "the flag says true" failure this page exists to avoid (BLIND-RUN-BCD-
        W5 survivor 10). Read-only: one GET, no write path, and no field a
        trading path could act on (CLAUDE.md section 7).
        """
        try:
            return _strategy_status_payload(state)
        except Exception as exc:                    # a panel never raises
            log.exception("strategy status not readable")
            return {"available": False, "features": [],
                    "note": f"the strategy catalogue could not be read: {type(exc).__name__}"}

    @app.get("/", response_model=None)
    def index():
        page = _STATIC / "index.html"
        if not page.exists():
            return JSONResponse({"error": "dashboard not built"}, status_code=404)
        return FileResponse(page)

    # Segregation H: every /api route also answers at /api/<bucket>/<name>, from the same
    # handler (tbot.web.api_namespace). Additive: the old path stays live as an alias.
    add_namespaced_aliases(app)

    if _STATIC.exists():
        app.mount("/static", StaticFiles(directory=_STATIC), name="static")
    return app
