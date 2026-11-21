"""The sidecar: asks Jev, records the answer, grades it, and writes the board.

One process, separate from the bot, holding the only live gate and the only key.
It records and grades. It changes no order: the single thing it leaves for the
trading path is the board file (:mod:`tbot.llm.jev_board`), and what the trading
path may do with that file is decided, in code and behind two host-only switches
that are off, by :mod:`tbot.risk.jev_hook`.

What one pass does, in order, and what each step refuses to do:

1. **Idle when it should.** No key, a configuration problem, the kill file, a day
   with no session, a lost lock: each is a named state on the board, and nothing
   is sent. No key means the sidecar idles and says so; it does not exit (a clean
   exit nobody asked for is a failure).
2. **The plan.** At or after 03:55 ET and strictly before the open, the day's
   budget row is written once (the gate refuses every call on a day with no row).
3. **Pre-open news.** From 07:30 ET to the open, the top twelve news clusters of
   the night, paced to the gate's hourly cap so none is burned on a refusal.
4. **Session news.** A cluster whose stored confidence reaches 0.20 in session,
   once per story per day.
5. **Drive views.** For the drive's NEXT fire (fills in its own log, plus one):
   a blind question about the market's own tape, asked BEFORE that fire can
   happen, from the bot's own recorded spot. A fire that happened with no view
   asked before it is recorded MISSED, never asked late.
6. **Grade.** Every answered, ungraded view, in code, from recorded prices.
7. **The board and the heartbeat.** Written atomically at the end of every pass.

Also, inside the same ``ARMED`` branch as step 5, a trade-advisory step
(``_ask_trade_advisory``, TRADE-ADVISORY, 8 Nov 2026) asks Jev's opinion of the
newest un-opined candidate each real proposer (opening drive, MACD/RSI,
strategy space, long term) already produced that cycle, from the ledger's own
``shadow_prediction`` table (:mod:`tbot.llm.jev_trade_inputs`). Logged only, to
its own board (:mod:`tbot.llm.jev_trade_board`), read by nothing on the
trading path: see that module's docstring for the full design and the
honest statement of what it does not (and cannot) guarantee about timing.

Every send goes through ``DecisionClient`` and so through ``LiveGate`` (hours
window, plan, pinned id and price, per-host breaker, reservation under the
$0.10 day ceiling, kill file, owner check). There is no second path to a socket
in this module and a test reads the source to prove it.

The key: read from ``<data dir>/llm.env`` under ``OPENROUTER_SHADOW_KEY`` and from
nowhere else (never ``.env``, never the bot's own key), only if that file is mode
0600 and the user's own; held in memory, passed to the redactor, and never logged,
stored or put on the board.

WRITER / CYCLE: this module is the writer of ``jev_view`` rows and the board, every
pass (30 s in session, 60 s outside), in the process started by
``scripts/llm_shadow.py --serve``.
READER / VISIBLE: ``tbot.risk.jev_hook`` (rule R19, the dashboard's model readout),
``scripts/llm_shadow.py --report``.
RESTART: views and grades are on disk; the plan row is write-once; PENDING rows
become LOST_RESTART; nothing is re-asked (the call key is deterministic and the spend
ledger refuses a key it has seen).
"""

from __future__ import annotations

import dataclasses
import datetime as dt
import fcntl
import hashlib
import json
import logging
import logging.handlers
import os
import threading
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from pathlib import Path
from typing import TYPE_CHECKING

from tbot.agents.schemas import YesNo
from tbot.compute.timeto import market_date as market_date_of
from tbot.llm import (
    console_history,
    council_client,
    council_paid_models,
    council_paid_spend,
    daily_review_board,
    daily_review_discussion_board,
    daily_review_paid_spend,
    hours,
    jev_trade_board,
    jev_trade_view,
    param_council_board,
)
from tbot.llm.breaker import HostBreaker
from tbot.llm.budget import LlmSettings, compute_plan, model_enabled
from tbot.llm.catalog import ModelCatalog
from tbot.llm.client import extract_json, leaks_account_state, redact
from tbot.llm.daily_review import (
    REVIEW_MAX_OUT_TOKENS,
    REVIEW_PANEL_SIZE,
    ReviewQuestion,
    aggregate_too_strict,
    build_funnel_prompt,
    build_trades_prompt,
    parse_too_strict_reply,
    questions_for,
)
from tbot.llm.daily_review import (
    aggregate_trades as daily_review_aggregate_trades,
)
from tbot.llm.daily_review import (
    parse_trades_reply as daily_review_parse_trades_reply,
)
from tbot.llm.daily_review_client import post_review
from tbot.llm.daily_review_discussion import (
    MAX_DISCUSSION_OUT_TOKENS,
    DiscussionReply,
    build_discussion_prompt,
    clean_reply,
    run_discussion_rounds,
)
from tbot.llm.daily_review_inputs import (
    UNREADABLE_FIRES,
    ChainHealthNote,
    FunnelNote,
    GexSeriesNote,
    MarketDetailSummary,
    PriceActionNote,
    ReviewInputsDoor,
    last_completed_session_day,
    market_detail_summary,
    trades_today_for,
)
from tbot.llm.decision import DecisionClient
from tbot.llm.gate import Disposition, LiveGate, SettleInfo, resolve_shadow_key
from tbot.llm.hours import Phase
from tbot.llm.jev_board import BOARD_FILENAME, write_atomic, write_board
from tbot.llm.jev_grade import GradeState, grade
from tbot.llm.jev_inputs import (
    DRIVE_LOG_FILENAME,
    FAIL_CLOSED_SOURCES,
    Cluster,
    DriveState,
    Ledger,
    Unreadable,
    headlines_for,
    read_drive_log,
    tape_for,
)
from tbot.llm.jev_store import JevStore, StoreBusy, parse_et
from tbot.llm.jev_trade_inputs import JevTradeDoor
from tbot.llm.jev_view import (
    JEV_MODEL_ID,
    Kind,
    build_news_state,
    build_request,
    build_tape_state,
    drive_subject,
    news_subject,
)
from tbot.llm.param_council import (
    AggregateVerdict,
    ParamCouncilAnswer,
    aggregate,
    build_prompt,
    direction_of,
    parse_reply,
    range_pct_of,
    related_settings_for,
    strategy_trade_summary,
)
from tbot.llm.param_council_inputs import ProposalDoor, ProposedRow
from tbot.llm.prompt_shape import estimate_tokens
from tbot.llm.proposal_history_inputs import ProposalHistoryDoor
from tbot.llm.quota import QuotaLedger
from tbot.llm.router import DEFAULT_QUOTAS, NOT_SENT, FreeFirstRouter, ModelSpec
from tbot.llm.run_now_inputs import RunNowDoor
from tbot.llm.shadow_views import ViewStatus, outcome_of
from tbot.llm.spend import SpendLedger
from tbot.market_calendar import ET, Session, session_for

__all__ = [
    "ASKS_PER_PASS",
    "COUNCIL_SIZE",
    "COUNCIL_STATE_FILENAME",
    "DAILY_REVIEW_DELAY_AFTER_CLOSE",
    "KILL_FILENAME",
    "LOCK_FILENAME",
    "NEWS_TRIGGER_CONFIDENCE",
    "PREOPEN_ASK_FROM",
    "PREOPEN_TOP_N",
    "STORE_FILENAME",
    "TRADE_ASKS_PER_PASS",
    "TRADE_PANEL_SIZE",
    "PassReport",
    "Shadow",
    "SidecarLock",
    "configure_sidecar_logging",
    "load_key",
]

if TYPE_CHECKING:        # the sidecar never opens a socket of its own; DecisionClient does
    import httpx

log = logging.getLogger(__name__)

STORE_FILENAME = "llm.sqlite3"
LOCK_FILENAME = "llm.lock"
KILL_FILENAME = "llm.off"
KEY_NAME = "OPENROUTER_SHADOW_KEY"

NEWS_TRIGGER_CONFIDENCE = 0.20
"""A session cluster is asked once its stored (peak) confidence reaches this."""

PREOPEN_TOP_N = 12
PREOPEN_ASK_FROM = dt.time(7, 30)
"""Pre-open asks start here: 6 in the first hour and 6 in the next (the gate's
rolling hourly cap), all before the open, rather than a burst the gate refuses."""

SESSION_STORY_MAX_AGE_MIN = 120
ASKS_PER_PASS = 4
"""A pass sends at most this many requests, so one slow provider cannot starve the
heartbeat: the board is rewritten after every answer and at the end of the pass."""

TRADE_ASKS_PER_PASS = 4
"""The trade-advisory step's own budget per pass: at most this many NEW
CANDIDATES examined per pass (``tbot.llm.jev_trade_inputs.KNOWN_STRATEGIES``
has four members, so one per known strategy), so a pass with several fresh
candidates still cannot grow unbounded. Separate from ``ASKS_PER_PASS`` --
the pinned-model news/drive budget -- because this step runs after, and
independently of, that one.

**Unchanged by the panel revision, and deliberately not multiplied by
``TRADE_PANEL_SIZE``.** Each candidate counted against this cap now fans out
to up to ``TRADE_PANEL_SIZE`` model calls rather than one, so call volume
rises with the panel (worst case ``TRADE_ASKS_PER_PASS * TRADE_PANEL_SIZE`` =
16 calls a pass, against 4 before), but that fan-out is bounded by its OWN,
already-existing protections -- the SAME free-model quota ledger and the
SAME ``admit_council_call`` breaker the once-daily parameter council already
relies on for cost/rate-limit discipline (free models have no per-call
dollar price to ration; the risk is a vendor rate limit, not a bill), shared
rather than duplicated because it is the SAME real per-model external quota
either feature could exhaust. This constant's own job stays "how many
candidates does this pass even look at", unrelated to how many models each
one is shown to."""

TRADE_PANEL_SIZE = 4
"""The trade-advisory panel's size (TRADE-ADVISORY-PANEL, 9 Nov 2026): the
operator's own words, revising an earlier "start at 3, dial to 10 later"
approval, the same night, explicitly -- "3 or 4 models, not 5 or 6." Mirrors
:data:`COUNCIL_SIZE` exactly: the top this many usable free models by the
catalogue's own measured ranking (:meth:`tbot.llm.router.FreeFirstRouter.
candidates`), fewer if fewer are healthy tonight -- never a hard-coded model
name, and never a second selection mechanism beside the one
``_council_resolve_panel`` already uses (see
``Shadow._trade_resolve_panel``)."""

DRIVE_MAX_ORDINAL = 8
"""The most views asked for one date; ``opening_drive_max_fires_per_day`` is 8."""

DRIVE_LEAD_MIN = 5.0
"""Ask for a re-fire's view this long before its earliest possible time."""

PLAN_FROM = dt.time(3, 55)
SESSION_INTERVAL_S = 30.0
IDLE_INTERVAL_S = 60.0

COUNCIL_STATE_FILENAME = "council_nightly.json"
"""Gates ``_ask_council`` to one real attempt a trading day. The exact atomic-
write style of ``tbot.llm.jev_board.write_atomic`` (temp file in the same
directory, ``fsync``, ``os.replace``), reused directly rather than reimplemented:
``tbot.learning.parameter_tuner.NIGHTLY_STATE_FILENAME`` (the file this was asked
to mirror) does not exist anywhere in this worktree at the time this was written
-- a parallel build's module, landing by a separate merge -- so there was nothing
of its own to read; this is this module's equivalent, built on an atomic-write
helper this package already has and already tests."""
MAX_COUNCIL_ATTEMPTS = 3
"""CONSOLE-RELIABILITY (13 Nov 2026): mirrors :data:`MAX_DAILY_REVIEW_ATTEMPTS` exactly,
for the same shared-quota reason -- see that constant's own docstring."""
COUNCIL_SIZE = 4
"""The panel size: the top this many usable free models by the catalogue's own
measured ranking (``tbot.llm.router.FreeFirstRouter.candidates``), fewer if fewer
are healthy tonight -- never a hard-coded model name."""
COUNCIL_CALL_TIMEOUT_S = 10.0
"""Per call, no retry, no fail-over: the same default the old chat client used,
measured against the four free models that answered inside ten seconds on
2026-09-08 (``tbot.llm.router``)."""
COUNCIL_MAX_OUT_TOKENS = 900
"""Raised from 300 (8 Nov 2026) when the panel's per-model question count grew
from one to five, still in the SAME one call per model
(:meth:`Shadow._post_council`) -- never a second round trip. Five reasons at
``param_council.REASON_MAX_CHARS`` (160) each is up to 800 characters of reason
text alone, before the JSON keys/enum values/punctuation around them; 300 tokens
(the old budget, sized for one reason) would cut that off mid-reply before the
later questions ever rendered. Still enough room to leave some for hidden
reasoning before the budget runs out with nothing to show for it (the same
failure ``tbot.llm.client`` documents for the old free-model path) -- a model
that runs out of budget here is simply a reply :func:`tbot.llm.param_council.
parse_reply` cannot fully read, handled exactly like any other malformed
reply, never a special case."""
PRIMARY_MODELS_ENV = "TBOT_LLM_COUNCIL_PRIMARY_MODELS"
BACKUP_MODELS_ENV = "TBOT_LLM_COUNCIL_BACKUP_MODELS"
"""Comma-separated OpenRouter model ids, read from the process environment
(:meth:`Shadow._council_configured_models`) -- never a settings-table row, since
this process is the sidecar, not the main bot, and has no settings table of its
own to read. Unset (the shipped default) means every call below behaves exactly
as it did before these existed: the catalogue's own top :data:`COUNCIL_SIZE`,
tried once, no second tier. Set, the primary list is tried first; the backup
list is tried, once, ONLY when the primary panel came back empty or
``AggregateVerdict.INSUFFICIENT_PANEL`` for that one proposal -- never for a
proposal the primary panel already answered on. Neither list bypasses a
model's own breaker/quota checks: both are filtered through the SAME
``FreeFirstRouter.candidates`` ranking every other call already goes through,
so a configured model that is unhealthy tonight is skipped exactly as an
auto-picked one would be."""

DAILY_REVIEW_DELAY_AFTER_CLOSE = dt.timedelta(minutes=15)
"""``_ask_daily_review`` waits this long past the session's own close before its
first real attempt each day (DAILY-REVIEW-GAPS, 9 Nov 2026, the operator's own
words: "it has to run automatically once the market closes, 15 minutes after
market closes"). Almost certainly so the day's own end-of-day fills and
reconciliation have settled before the review reads them --
:mod:`tbot.llm.daily_review_inputs`'s own closed-trade and shadow-fire readers
read whatever the ledger holds at the instant the review runs, and that table
is still being written for a minute or more after the bell. A plain literal
minutes value, not a bare number inline at the call site."""

MAX_DAILY_REVIEW_ATTEMPTS = 3
"""CONSOLE-RELIABILITY (13 Nov 2026): ``_ask_daily_review`` retries a failed day up to
this many real attempts before giving up for that day. Bounded, not unlimited, for the
same reason retries were refused outright before this fix: the free-tier model-call
quota this feature's own panel calls into (``requests_per_day``, ``router.py``) is
shared with the parameter council and Jev's own per-trade advisory panel -- an
unbounded retry loop on a persistent failure could starve either of them for the rest
of the day. 3 is deliberately small: enough to ride out one transient blip (a brief
disk-full moment, a flaky model endpoint) without approaching a budget meant to last an
entire session."""

SIDECAR_DEFAULT_LOG_MAX_BYTES = 100_000_000
"""CONSOLE-RELIABILITY (13 Nov 2026): mirrors ``tbot.app.DEFAULT_LOG_MAX_BYTES`` exactly
-- deliberately duplicated rather than imported, matching this package's own existing
precedent of never cross-importing the main app module into the LLM layer (the sidecar
is explicitly a separate process throughout this plan)."""
SIDECAR_DEFAULT_LOG_BACKUP_COUNT = 20
"""Mirrors ``tbot.app.DEFAULT_LOG_BACKUP_COUNT`` exactly, same reason."""


def configure_sidecar_logging(level: int = logging.INFO, *, log_path: Path | None = None,
                              max_bytes: int = SIDECAR_DEFAULT_LOG_MAX_BYTES,
                              backup_count: int = SIDECAR_DEFAULT_LOG_BACKUP_COUNT) -> None:
    """The sidecar's own equivalent of ``tbot.app.configure_logging`` -- same ET
    timestamp stamping, same optional bounded ``RotatingFileHandler`` added ALONGSIDE
    the console handler, never in place of it. ``scripts/llm_shadow.py`` had zero
    logging configuration at all before this: any ``INFO``/``DEBUG`` call ``Shadow``'s
    own ``log = logging.getLogger(__name__)`` made while running ``--serve`` fell
    through to Python's ``logging.lastResort`` (``WARNING``+ only) and was silently
    dropped -- confirmed live: the sidecar's own log file stopped advancing after a
    disk-full incident and never recovered, even once disk space was freed, because
    nothing was configured to try writing again.

    ``log_path=None`` (the default) adds no file handler, matching
    ``tbot.app.configure_logging``'s own safe-by-default behavior.
    """
    logging.basicConfig(
        level=level, format="%(asctime)s ET %(levelname)-7s %(message)s",
        datefmt="%Y-%m-%d %H:%M:%S", force=True)
    logging.Formatter.converter = lambda *_: dt.datetime.now(ET).timetuple()
    if log_path is not None:
        Path(log_path).parent.mkdir(parents=True, exist_ok=True)
        handler = logging.handlers.RotatingFileHandler(
            log_path, maxBytes=max_bytes, backupCount=backup_count, encoding="utf-8")
        handler.setLevel(level)
        handler.setFormatter(logging.Formatter(
            fmt="%(asctime)s ET %(levelname)-7s %(message)s", datefmt="%Y-%m-%d %H:%M:%S"))
        logging.getLogger().addHandler(handler)


def load_key(environ: Mapping[str, str] | None = None) -> tuple[str, str]:
    """``(key, problem)``.

    ``key`` is ``''`` with a ``problem`` only when neither
    ``OPENROUTER_SHADOW_KEY`` nor ``OPENROUTER_API_KEY`` is in the
    environment. The value is never returned in the ``problem`` message.

    **Single source: the process environment, no dedicated file (8 Nov 2026,
    operator's own instruction, paper account only).** This module used to
    read a separate ``<data dir>/llm.env`` (mode 600, the user's own) and
    nothing else. The operator's own words, after repeatedly putting
    ``OPENROUTER_SHADOW_KEY`` in the repo's own ``.env`` instead: "There
    should be no fallback. All the key values should be from .env. I don't
    even know that it exists, right? ... just remove that particular thing
    and just read it from here." So the dedicated file is gone, not kept as
    a fallback: ``scripts/llm_shadow.py`` merges the repo's own ``.env`` into
    this process's environment via ``tbot.storage.postgres.load_dotenv`` --
    the same helper every other entry point in this repository already uses,
    never a second parser -- and this function reads ``OPENROUTER_SHADOW_KEY``
    from there directly.

    **One key for both, by the operator's own choice, made after hearing the
    tradeoff (8 Nov 2026, paper account only).** :func:`resolve_shadow_key`
    still refuses a shadow key equal to ``OPENROUTER_API_KEY`` -- that
    function's own contract is unchanged, and so is its own test suite. What
    changed is HERE: told plainly that keeping the two separate means a
    runaway council/Jev pass can never take the bot's own live news-reading
    down with it, the operator's own words were "just use whatever keys I
    have sent you ... that's it" -- so when :func:`resolve_shadow_key` finds
    no distinct shadow key (none set, or set equal to the bot's own), this
    function now falls back to ``OPENROUTER_API_KEY`` directly, rather than
    refusing. **Not claimed:** this removes the risk just explained to the
    operator -- it is a decision taken after hearing it, not evidence the
    risk is small. Rollback needs no code change: set a genuinely different
    ``OPENROUTER_SHADOW_KEY`` in ``.env`` and this function prefers it again,
    automatically, the moment :func:`resolve_shadow_key` can return it.
    """
    env = os.environ if environ is None else environ
    key = resolve_shadow_key(env)
    if key:
        return key, ""
    bots_key = str(env.get("OPENROUTER_API_KEY", "") or "").strip()
    if bots_key:
        return bots_key, ""
    return "", f"no {KEY_NAME} and no OPENROUTER_API_KEY in the environment"


# ------------------------------------------------------------- the council state
def _read_council_state(path: Path) -> dt.date | None:
    """The trading day the council last ran on, or ``None`` for "never" and for
    anything unreadable (a missing file, bad JSON, a non-date string): read as
    "not due yet is unproven", which means ``_ask_council`` tries again rather
    than silently skipping a day it never actually ran on."""
    try:
        text = path.read_text()
    except OSError:
        return None
    try:
        doc = json.loads(text)
    except ValueError:
        return None
    if not isinstance(doc, dict):
        return None
    raw = doc.get("last_nightly_run_date")
    if not isinstance(raw, str):
        return None
    try:
        return dt.date.fromisoformat(raw)
    except ValueError:
        return None


def _write_council_state(path: Path, day: dt.date) -> None:
    """Atomically, via ``jev_board.write_atomic`` -- the same helper, the same
    temp-file-plus-``fsync``-plus-``os.replace`` pattern already used and tested
    for the Jev board."""
    write_atomic(path, json.dumps({"schema": 1, "last_nightly_run_date": day.isoformat()}) + "\n")


@dataclass(frozen=True, slots=True)
class CouncilOutcome:
    """CONSOLE-RELIABILITY (13 Nov 2026): mirrors :class:`tbot.llm.daily_review_board.
    ReviewOutcome` exactly, for ``_ask_council``'s own gate. See that class's own
    docstring for the field meanings and the old-schema backward-compatibility rule.

    ``last_run_now_request_id`` (RUN-NOW-TRIGGER, 15 Nov 2026, schema 3): the highest
    ``run_now_request.id`` this gate has already acted on, or ``None`` -- including for
    any file written before this field existed (schema 1 or 2), which correctly reads as
    "never consumed any run-now request" rather than erroring or guessing."""

    date: dt.date
    status: str
    attempts: int
    last_error: str | None
    last_run_now_request_id: int | None = None


def _read_council_outcome(path: Path) -> CouncilOutcome | None:
    """Mirrors :func:`tbot.llm.daily_review_board.read_review_outcome` exactly, for the
    council's own state file (``last_nightly_run_date``, not ``last_review_date``)."""
    try:
        text = path.read_text()
    except OSError:
        return None
    try:
        doc = json.loads(text)
    except ValueError:
        return None
    if not isinstance(doc, dict):
        return None
    raw = doc.get("last_nightly_run_date")
    if not isinstance(raw, str):
        return None
    try:
        day = dt.date.fromisoformat(raw)
    except ValueError:
        return None
    status = doc.get("status")
    if status is None:
        return CouncilOutcome(date=day, status="ok", attempts=1, last_error=None)
    if status not in ("ok", "failed"):
        return None
    attempts = doc.get("attempts")
    if not isinstance(attempts, int) or isinstance(attempts, bool) or attempts < 1:
        return None
    last_error = doc.get("last_error")
    if last_error is not None and not isinstance(last_error, str):
        return None
    run_now_id = doc.get("last_run_now_request_id")     # absent on schema 1/2: None, correct
    if run_now_id is not None and (not isinstance(run_now_id, int)
                                   or isinstance(run_now_id, bool)):
        run_now_id = None
    return CouncilOutcome(date=day, status=status, attempts=attempts, last_error=last_error,
                          last_run_now_request_id=run_now_id)


def _write_council_outcome(path: Path, day: dt.date, *, status: str, attempts: int,
                           last_error: str | None,
                           last_run_now_request_id: int | None = None) -> None:
    """Mirrors :func:`tbot.llm.daily_review_board.write_review_outcome` exactly."""
    if status not in ("ok", "failed"):
        raise ValueError(f"status must be 'ok' or 'failed', got {status!r}")
    doc = {"schema": 3, "last_nightly_run_date": day.isoformat(), "status": status,
           "attempts": int(attempts), "last_error": last_error,
           "last_run_now_request_id": last_run_now_request_id}
    write_atomic(path, json.dumps(doc) + "\n")


class SidecarLock:
    """``flock`` on ``llm.lock``: one sidecar at a time, and the gate's owner proof.

    A file lock the OS drops when the process dies, so a crash never leaves a stale
    owner. It is not the bot's lock and never touches it.
    """

    def __init__(self, path: Path) -> None:
        self.path = Path(path)
        self._fd: int | None = None

    def acquire(self) -> bool:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        fd = os.open(self.path, os.O_RDWR | os.O_CREAT, 0o600)
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            os.close(fd)
            return False
        os.ftruncate(fd, 0)
        os.write(fd, f"{os.getpid()}\n".encode())
        self._fd = fd
        return True

    def held(self) -> bool:
        return self._fd is not None

    def release(self) -> None:
        if self._fd is not None:
            try:
                fcntl.flock(self._fd, fcntl.LOCK_UN)
            finally:
                os.close(self._fd)
                self._fd = None


class NoDailyReviewCredential(Exception):
    """QUIET-NIGHT-FIX (15 Nov 2026): no egress tonight -- a real failure to retry,
    never a silent success."""


class NoUsableDailyReviewPanel(Exception):
    """QUIET-NIGHT-FIX (15 Nov 2026): no model of any kind answered the daily review -- a
    real failure to retry, never a silent success.

    DAILY-REVIEW-PAID-FALLBACK (17 Nov 2026): raised only once no call answered at all in
    the whole pass, with the paid fallback (:mod:`tbot.llm.daily_review_paid_spend`) tried
    after the free panel (or in its place, when the free pool was empty). It used to be
    raised the moment the free pool was empty, before the paid fallback could run, which
    failed the review every day from 9 Nov 2026: the 04:00 ET per-trade advisory panel
    (``_ask_trade_advisory``: 16 candidate asks x 4 free models) books 64 free-tier
    requests a day against the 50-a-day allowance, so by the after-close review the free
    router lists no model."""


# --------------------------------------------------------------------- the pass
@dataclass
class PassReport:
    """What one pass did. Counted, so a quiet pass is distinguishable from a dead one."""

    at: dt.datetime
    state: str = "IDLE"
    reason: str = ""
    asked: int = 0
    answered: int = 0
    missed: int = 0
    deferred: int = 0
    graded: int = 0
    dropped_headlines: int = 0
    errors: list[str] = field(default_factory=list)


class Shadow:
    """The sidecar's whole state. Built once; :meth:`run_pass` is its only cycle."""

    def __init__(self, *, data_dir: Path, ledger_path: Path,
                 settings_fn: Callable[[], LlmSettings], key: str,
                 secrets: tuple[str, ...] = (), key_problem: str = "",
                 http_client: httpx.Client | None = None,
                 allowed_sources: frozenset[str] = FAIL_CLOSED_SOURCES,
                 refire_gap_min: float = 30.0) -> None:
        self.data_dir = Path(data_dir)
        self.board_path = self.data_dir / BOARD_FILENAME
        self.trade_board_path = self.data_dir / jev_trade_board.BOARD_FILENAME
        self.drive_log_path = self.data_dir / DRIVE_LOG_FILENAME
        self.kill_path = self.data_dir / KILL_FILENAME
        self.ledger = Ledger(ledger_path)
        # The operator's decision of Mon 5 Oct: Jev ONLY. This process builds a
        # decision client and no chat client, so it cannot call MiMo; it also never
        # lets the day's held budget reserve one, whatever the host's
        # ``llm_mimo_enabled`` says.
        self.settings_fn: Callable[[], LlmSettings] = (
            lambda: dataclasses.replace(settings_fn(), mimo_enabled=False))
        self.key, self.secrets, self.key_problem = key, secrets, key_problem
        self.allowed_sources = allowed_sources
        self.refire_gap_min = float(refire_gap_min)
        self._http = http_client
        self.lock = SidecarLock(self.data_dir / LOCK_FILENAME)
        self.store: JevStore | None = None
        self.spend: SpendLedger | None = None
        self.client: DecisionClient | None = None
        self.loop_n = 0
        self._plan_day: dt.date | None = None
        self.last_error = ""
        # The parameter-tuning council (TRADE-LEARNING-LOOP, CLAUDE.md section 5):
        # a rotating free-model roster, re-ranked on its own catalogue cadence, so
        # neither is built fresh every pass. ``council_door`` reads the SAME
        # trading ledger ``self.ledger`` already points at: ``strategy_parameter_
        # proposal`` is a table in it, not a separate file.
        self.catalog = ModelCatalog(api_key=self.key)
        self.council_door = ProposalDoor(ledger_path)
        self.run_now_door = RunNowDoor(ledger_path)
        self._council_quota_ledger_inst: QuotaLedger | None = None
        self._council_egress: council_client.Egress | None = None
        # The paid council panel's own real spend, on its own file -- never
        # llm.sqlite3 (Jev's and MiMo's combined day/month ceiling) and never
        # the free-tier request-quota ledger above (a different kind of cap,
        # for a different, free-only roster). See tbot.llm.council_paid_spend's
        # module docstring for why these three must stay apart.
        self._council_paid_spend_inst: SpendLedger | None = None
        # The daily review's own paid fallback (DAILY-REVIEW-GAPS, 9 Nov 2026): a
        # THIRD dedicated spend file, on purpose -- never llm.sqlite3 and never
        # the council's own council_paid_spend file (tbot.llm.
        # daily_review_paid_spend's module docstring).
        self._daily_review_paid_spend_inst: SpendLedger | None = None
        # DAILY-REVIEW-PAID-FALLBACK (17 Nov 2026): why the paid fallback's own spend
        # ledger refused a call during the CURRENT review pass, one entry per refusal code
        # ("DAY_USD", "MONTH_USD", ...) with the first detail seen. Reset at the start of
        # every `_run_daily_review` and read by it at the end, so a refusal is said on the
        # pass report and in the failure's own message, not only in a log line.
        self._daily_review_paid_refusals: dict[str, str] = {}
        # The prompts the leak gate refused in `_ask_review_panel` during the current pass
        # ("<strategy>/<question>"), reset with the refusals above and read at the end of
        # the pass, so the failure the pass raises can name its real cause.
        self._daily_review_leak_refusals: list[str] = []
        # Which real attempt of the day the current pass is (1, 2, 3), set by
        # `_ask_daily_review`. It is part of every paid call's key: a call that reached the
        # provider and failed leaves its spend-ledger row UNKNOWN, which is never sent twice
        # under the same key, so a retry pass needs a key of its own to ask again. The
        # ceilings still bind across attempts (an UNKNOWN row counts at its reserved worst
        # case), so a new key is not a new budget.
        self._daily_review_attempt = 1
        # TRADE-ADVISORY-PANEL, 9 Nov 2026: reads the SAME trading ledger through
        # its own read-only door, exactly the pattern `council_door` above already
        # uses. `_trade_panel_egress` is a THIRD, dedicated Egress -- not shared
        # with `_council_egress` -- for the same reason `_council_egress` is not
        # shared with DecisionClient's own worker pool: the parameter council runs
        # once a trading day, but the trade-advisory panel runs every pass, so it
        # must not hold up (or be held up by) the once-daily council's own worker
        # pool/timeout. It DOES share the council's own free-model quota ledger
        # (`_council_quota_ledger`) and the gate's `admit_council_call` admission,
        # deliberately: those track a real, shared external resource (a model's
        # own free-tier rate limit; the gate's shadow-off/kill-file/breaker
        # checks), not a per-feature budget, so splitting them would let the two
        # features jointly exceed a limit neither alone would.
        self.trade_door = JevTradeDoor(ledger_path)
        self._trade_panel_egress: council_client.Egress | None = None

    # ------------------------------------------------------------- lifecycle
    def start(self) -> str:
        """Take the lock and open the files. ``''`` when ready, else why not.

        The order is the whole safety story: the lock first (a second sidecar must
        not even open the spend ledger), then the files, then the sweep that retires
        anything a dead predecessor left PENDING.
        """
        if not self.lock.acquire():
            return "another sidecar holds llm.lock"
        try:
            self.data_dir.mkdir(parents=True, exist_ok=True)
            self.store = JevStore(self.data_dir / STORE_FILENAME)
            swept = self.store.sweep_lost_restart()
            if swept:
                log.warning("%d view(s) left PENDING by a previous run are LOST_RESTART "
                            "and will not be re-asked", swept)
            self.spend = SpendLedger(self.data_dir / STORE_FILENAME)
            # The lock proves the previous owner is gone, so nobody can still be
            # waiting on a RESERVED row: it becomes UNKNOWN (still counted at its
            # reservation, never re-sent). The sweep's own cutoff is two call
            # timeouts, so it is asked as of that long from now.
            timeout = float(self.settings_fn().call_timeout_s)
            orphans = self.spend.sweep_orphans(
                now=hours.wall_now() + dt.timedelta(seconds=2.0 * timeout))
            if orphans:
                log.warning("%d reserved call(s) left by a previous run are UNKNOWN and "
                            "stay counted", orphans)
            gate = LiveGate(self.settings_fn, self.spend, HostBreaker(),
                            self.spend.read_plan, self.lock.held, self.kill_path)
            if self.key:
                self.client = DecisionClient(
                    api_key=self.key, gate=gate,
                    timeout_s=float(self.settings_fn().call_timeout_s),
                    secrets=tuple({*self.secrets, self.key}), _client=self._http)
                # A council pass is once a trading day, not every pass in session,
                # so it gets its own Egress (its own worker pool and timeout) over
                # the SAME gate and the SAME transport client -- never a pinned
                # call's four workers held by a slow free model.
                self._council_egress = council_client.build_egress(
                    gate, self.key, client=self._http, timeout_s=COUNCIL_CALL_TIMEOUT_S)
                # The trade-advisory panel's own Egress (see `__init__`'s comment
                # on why it is not shared with `_council_egress`): same gate, same
                # transport client, its own worker pool and timeout.
                self._trade_panel_egress = council_client.build_egress(
                    gate, self.key, client=self._http, timeout_s=COUNCIL_CALL_TIMEOUT_S)
            return ""
        except Exception as exc:               # a start that cannot finish says why
            self.close()                       # whatever opened, and the lock
            return f"could not start: {type(exc).__name__}"

    def close(self) -> None:
        if self._trade_panel_egress is not None:
            self._trade_panel_egress.close()
            self._trade_panel_egress = None
        if self._council_egress is not None:
            self._council_egress.close()
            self._council_egress = None
        if self.client is not None:
            self.client.close()
            self.client = None
        if self.store is not None:
            self.store.close()
            self.store = None
        if self.spend is not None:
            self.spend.close()
            self.spend = None
        if self._council_quota_ledger_inst is not None:
            self._council_quota_ledger_inst.close()
            self._council_quota_ledger_inst = None
        if self._council_paid_spend_inst is not None:
            self._council_paid_spend_inst.close()
            self._council_paid_spend_inst = None
        if self._daily_review_paid_spend_inst is not None:
            self._daily_review_paid_spend_inst.close()
            self._daily_review_paid_spend_inst = None
        self.lock.release()

    # ------------------------------------------------------------------ pass
    def run_pass(self) -> PassReport:
        """One cycle. Never raises: a failing stage is recorded and the loop goes on."""
        now = hours.wall_now()
        report = PassReport(at=now)
        self.loop_n += 1
        day: dt.date | None = None
        session: Session | None = None
        drive: DriveState | None = None
        try:
            day = market_date_of(now)
            session = session_for(day)
            settings = self.settings_fn()
            state, reason = self._gate_state(settings, session, now)
            report.state, report.reason = state, reason
            if self.store is None:
                raise RuntimeError("the sidecar was not started")
            if state in ("ARMED", "NO_PLAN") and session is not None:
                self._write_plan(settings, session, now)
            if state == "ARMED" and session is not None and self.client is not None:
                drive = self._asks(report, settings, session, day, now)
                self._ask_trade_advisory(report, now)
            elif session is not None:
                drive = read_drive_log(self.drive_log_path, day)
            self._grade(report, now)
            self._ask_council(report, now)
            self._ask_daily_review(report, now)
        except Exception as exc:               # a cycle never raises
            self.last_error = f"{type(exc).__name__}"
            report.errors.append(self.last_error)
            if isinstance(exc, StoreBusy):
                report.reason = report.reason or "the llm file was busy"
            log.exception("sidecar pass failed")
        self._write_board(report, day, session, drive)
        return report

    def _gate_state(self, settings: LlmSettings, session: Session | None,
                    now: dt.datetime) -> tuple[str, str]:
        """The state this pass is in, before any step that could send."""
        if not self.lock.held():
            return "NOT_OWNER", "this process does not hold llm.lock"
        if not self.key:
            return "NO_KEY", self.key_problem or "no shadow key"
        if not settings.shadow_enabled or settings.problems:
            return "OFF", settings.off_reason or "llm_shadow_enabled is off"
        if not model_enabled(settings, JEV_MODEL_ID):
            return "OFF", "llm_jev_enabled is off"
        if self._kill_present():
            return "KILLED", f"{KILL_FILENAME} is present"
        if session is None:
            return "IDLE", "no session today"
        if not hours.rth_open(now, settings.window_start_et, settings.preopen_enabled):
            return "IDLE", "outside the model window"
        if self.spend is None or self.spend.read_plan(session.date) is None:
            plan_time = dt.datetime.combine(session.date, PLAN_FROM, tzinfo=ET)
            if now < session.open and now >= plan_time:
                return "ARMED", ""              # the plan is written this pass
            return "NO_PLAN", f"no plan row for {session.date.isoformat()}"
        return "ARMED", ""

    def _kill_present(self) -> bool:
        try:
            os.stat(self.kill_path)
            return True
        except FileNotFoundError:
            return False
        except OSError:
            return True                         # an unreadable kill file is a present one

    def _write_plan(self, settings: LlmSettings, session: Session, now: dt.datetime) -> None:
        """The day's held budget, once, strictly before the open and not before 03:55."""
        if self._plan_day == session.date or self.spend is None:
            return
        if now >= session.open or now < dt.datetime.combine(session.date, PLAN_FROM, tzinfo=ET):
            return
        plan = compute_plan(session, settings, market_date=session.date)
        self.spend.write_plan(plan)
        self._plan_day = session.date

    # ------------------------------------------------------------------ asks
    def _asks(self, report: PassReport, settings: LlmSettings, session: Session,
              day: dt.date, now: dt.datetime) -> DriveState:
        assert self.store is not None
        drive = read_drive_log(self.drive_log_path, day)
        if self.spend is None or self.spend.read_plan(day) is None:
            report.state, report.reason = "NO_PLAN", f"no plan row for {day.isoformat()}"
            return drive
        budget = ASKS_PER_PASS
        in_session = now >= session.open
        window_end = session.close - dt.timedelta(minutes=settings.window_end_margin_min)
        if now >= window_end:
            report.state, report.reason = "IDLE", "past the end of the news and drive window"
            return drive

        if in_session and drive.readable:
            budget = self._ask_drive(report, session, day, now, drive, budget)
        if budget > 0 and not in_session:
            budget = self._ask_preopen(report, session, day, now, budget)
        elif budget > 0 and in_session:
            budget = self._ask_session_news(report, session, day, now, settings, budget)
        return drive

    def _news_slots(self, now: dt.datetime, settings: LlmSettings) -> int:
        """How many NEWS calls the gate's rolling hourly cap still allows. Counted off
        the gate's own ledger with its own predicate, so a refusal is never spent."""
        assert self.store is not None
        used = self.store.calls_in_last_hour("NEWS", JEV_MODEL_ID, now)
        return max(0, settings.news_per_hour_cap - used)

    def _ask_preopen(self, report: PassReport, session: Session, day: dt.date,
                     now: dt.datetime, budget: int) -> int:
        assert self.store is not None
        if now < dt.datetime.combine(day, PREOPEN_ASK_FROM, tzinfo=ET):
            return budget
        settings = self.settings_fn()
        slots = self._news_slots(now, settings)
        already = self.store.count_views(day, Kind.NEWS.value, Phase.PREOPEN.value)
        if already >= PREOPEN_TOP_N or slots <= 0:
            return budget
        since = self._since_last_close(day, now)
        found = self.ledger.clusters(as_of=now, since=since, min_confidence=0.0,
                                     limit=PREOPEN_TOP_N * 3)
        if isinstance(found, Unreadable):
            report.errors.append(found.reason)
            report.reason = report.reason or found.reason
            return budget
        # Everything since the last close counts, a weekend included: a Monday's
        # pre-open stories were published on Friday evening or on Sunday.
        max_age = (now - since).total_seconds() / 60.0 + 30.0
        wanted = PREOPEN_TOP_N - already
        for cluster in found:
            if budget <= 0 or slots <= 0 or wanted <= 0:
                break
            if self._ask_story(report, cluster, Phase.PREOPEN, day, now, max_age):
                budget, slots, wanted = budget - 1, slots - 1, wanted - 1
        return budget

    @staticmethod
    def _since_last_close(day: dt.date, now: dt.datetime) -> dt.datetime:
        """The previous session's close, from the calendar; 36 hours back if the
        calendar cannot say."""
        prev = hours.last_sessions(day - dt.timedelta(days=1), 1)
        session = session_for(prev[0]) if prev else None
        return session.close if session is not None else now - dt.timedelta(hours=36)

    def _ask_session_news(self, report: PassReport, session: Session, day: dt.date,
                          now: dt.datetime, settings: LlmSettings, budget: int) -> int:
        assert self.store is not None
        slots = self._news_slots(now, settings)
        if slots <= 0:
            return budget
        # By first-write time a slowly built story is old before it is strong, so
        # candidates are every cluster since the last close; a story is FRESH when
        # its newest allowed headline is within SESSION_STORY_MAX_AGE_MIN of now.
        found = self.ledger.clusters(
            as_of=now, since=self._since_last_close(day, now),
            min_confidence=NEWS_TRIGGER_CONFIDENCE, limit=24)
        if isinstance(found, Unreadable):
            report.errors.append(found.reason)
            report.reason = report.reason or found.reason
            return budget
        for cluster in found:
            if budget <= 0 or slots <= 0:
                break
            if self._ask_story(report, cluster, Phase.SESSION, day, now,
                               SESSION_STORY_MAX_AGE_MIN):
                budget, slots = budget - 1, slots - 1
        return budget

    def _ask_story(self, report: PassReport, cluster: Cluster, phase: Phase,
                   day: dt.date, now: dt.datetime, max_age_min: float) -> bool:
        """Ask one story. ``True`` when a request was sent (it used a slot)."""
        assert self.store is not None
        headlines, hashes = headlines_for(cluster, now, allowed=self.allowed_sources,
                                          max_age_min=max_age_min)
        if not headlines or not hashes:
            return False
        story = self.store.story_key_for(hashes, day)
        subject = news_subject(story)
        if self.store.asked_on(subject, day):
            return False
        state, dropped = build_news_state(headlines, phase)
        report.dropped_headlines += dropped
        if not state:
            return False
        return self._send(report, Kind.NEWS, phase, subject, state, day)

    def _ask_drive(self, report: PassReport, session: Session, day: dt.date,
                   now: dt.datetime, drive: DriveState, budget: int) -> int:
        assert self.store is not None
        # A fire that happened with no view asked before it is recorded, never asked
        # late: a view asked after the fill could only be graded against a price the
        # fill itself had moved.
        for ordinal in range(1, min(drive.fires, DRIVE_MAX_ORDINAL) + 1):
            subject = drive_subject(day, ordinal)
            if not self.store.asked_on(subject, day):
                self.store.record_unasked(subject=subject, kind=Kind.DRIVE.value,
                                          phase=Phase.SESSION.value, market_date=day,
                                          at=now, reason="NO_VIEW_BEFORE_FIRE")
        ordinal = drive.next_ordinal
        if ordinal > DRIVE_MAX_ORDINAL or budget <= 0:
            return budget
        subject = drive_subject(day, ordinal)
        if self.store.asked_on(subject, day):
            return budget
        if ordinal >= 2 and drive.last_fire_at is not None:
            earliest = drive.last_fire_at + dt.timedelta(
                minutes=max(0.0, self.refire_gap_min - DRIVE_LEAD_MIN))
            if now < earliest:
                return budget
        points = self.ledger.spots(since=session.open, until=now)
        if isinstance(points, Unreadable):
            report.errors.append(points.reason)
            report.reason = report.reason or points.reason
            return budget
        tape = tape_for(points, now, session.open)
        if tape is None:
            return budget
        if self._send(report, Kind.DRIVE, Phase.SESSION, subject, build_tape_state(tape), day):
            budget -= 1
        return budget

    def _send(self, report: PassReport, kind: Kind, phase: Phase, subject: str,
              state: str, day: dt.date) -> bool:
        """Begin, send through the gate, finalise once. ``True`` when it left."""
        assert self.store is not None and self.client is not None
        request = build_request(kind, phase, subject, state)
        started = self.store.begin(
            subject=subject, phase=phase.value, kind=kind.value, market_date=day,
            asked_at=hours.wall_now(), prompt_version=request.prompt_version,
            state_text=state, call_key=request.call_key)
        if not started:
            return False
        reply = self.client.send(request)
        outcome = outcome_of(reply)
        answered_at = hours.wall_now()
        if outcome.transient:
            self.store.withdraw(subject, phase.value)
            report.deferred += 1
            report.reason = report.reason or outcome.reason
            return False
        report.asked += 1
        if outcome.status is ViewStatus.ANSWERED and outcome.answer is not None:
            self.store.answered(subject, phase.value, answer=outcome.answer,
                                answered_at=answered_at, latency_ms=outcome.latency_ms,
                                served_model=outcome.served_model)
            report.answered += 1
        else:
            self.store.missed(subject, phase.value, reason=outcome.reason,
                              answered_at=answered_at, latency_ms=outcome.latency_ms,
                              served_model=outcome.served_model)
            report.missed += 1
        return True

    # ------------------------------------------------------------ trade advisory
    def _ask_trade_advisory(self, report: PassReport, now: dt.datetime) -> None:
        """A small panel of free models' opinion of the newest un-opined
        candidate from each real proposer (TRADE-ADVISORY-PANEL, 9 Nov 2026,
        revising TRADE-ADVISORY, 8 Nov 2026 -- see
        :mod:`tbot.llm.jev_trade_view`'s docstring for the operator's own
        words and the full design). **Logged only: nothing here can delay,
        block or alter a real order.** The only thing this can ever change is
        the trade-advisory board (:mod:`tbot.llm.jev_trade_board`), read by
        nothing on the trading path (``tests/
        test_jev_trade_advisory_cannot_reach_the_live_desk.py``).

        A read failure, a parse failure, an empty panel or no credential
        leaves the real proposer's own cycle completely untouched and simply
        means nothing is logged this pass -- never a retry loop, never a
        wait, never an exception (mirrors every other step in this pass: a
        failing stage is recorded on ``report`` and the loop goes on).

        The admission (``gate.admit_council_call()``) is taken once for the
        whole pass -- covering every candidate x panel-model call below --
        exactly the way ``_ask_council`` takes one ticket for its whole
        nightly run, rather than once per underlying HTTP call: a cheap,
        single check (shadow off, owner proof, kill file, the council key's
        own breaker) decides whether this pass's trade-advisory step runs at
        all, while each individual call is still rechecked the same lighter
        way immediately before the socket (``tbot.llm.council_client``'s own
        docstring).
        """
        if self.store is None or not self.key or self._trade_panel_egress is None:
            return
        try:
            prior = jev_trade_board.read_board(self.trade_board_path) or []
        except Exception:
            prior = []
        seen = {e.get("subject") for e in prior if isinstance(e, dict)}
        rows = self.trade_door.candidates(as_of=now, limit=50)
        if isinstance(rows, Unreadable):
            report.errors.append(f"trade advisory: {rows.reason}")
            return
        fresh = [(jev_trade_view.subject_for(row.strategy, row.occ_symbol, row.cycle_at), row)
                for row in rows]
        fresh = [(subject, row) for subject, row in fresh if subject not in seen]
        if not fresh:
            return                                   # nothing new; skip before touching the gate
        assert self.client is not None                # built together with _trade_panel_egress
        gate = self.client.gate
        admission = gate.admit_council_call()
        if not admission.ok or admission.ticket is None:
            report.errors.append(f"trade advisory: {admission.refusal}")
            return
        ticket = admission.ticket
        try:
            self.catalog.refresh(now)
            router = FreeFirstRouter(ledger=self._council_quota_ledger(),
                                     models=list(self.catalog.models))
            panel = self._trade_resolve_panel(router, now)
            if not panel:
                report.errors.append("trade advisory: no usable free model tonight")
                return
            entries = list(prior)
            asked = 0
            for subject, row in fresh:
                if asked >= TRADE_ASKS_PER_PASS:
                    break
                candidate = jev_trade_view.TradeCandidateIn(
                    strategy=row.strategy, right=row.right, dte=row.dte,
                    confidence_pct=jev_trade_view.confidence_pct_for(row.confidence),
                    moneyness_bp=jev_trade_view.moneyness_bp_for(
                        row.right, row.strike, row.spot))
                prompt = jev_trade_view.build_panel_prompt(candidate)
                panel_answers: list[tuple[str, jev_trade_view.PanelAnswer]] = []
                for model in panel:
                    status, content = self._post_trade_panel(model, prompt, subject)
                    self._council_quota_ledger().record(
                        model.provider, now, tokens=0, spend_usd=0.0)
                    if status != 200 or not content:
                        continue                      # no reply: does not count as answered
                    payload = extract_json(content)
                    panel_answers.append((
                        model.model_id,
                        jev_trade_view.parse_panel_reply(payload if payload else {})))
                verdict = jev_trade_view.aggregate_panel(panel_answers)
                entries.append(jev_trade_board.entry_for(
                    subject=subject, strategy=row.strategy, occ_symbol=row.occ_symbol,
                    right=row.right, dte=row.dte, cycle_at=row.cycle_at,
                    panel_size=len(panel), answered=len(panel_answers),
                    aggregate_verdict=verdict.value,
                    panel=[{"model": model_id,
                            "verdict": answer.verdict.value if answer.verdict else None,
                            "conviction": answer.conviction.value if answer.conviction else None}
                           for model_id, answer in panel_answers],
                    asked_at=now))
                seen.add(subject)
                asked += 1
            if asked == 0:
                return                               # nothing new; the board is unchanged
            try:
                jev_trade_board.write_board(self.trade_board_path, entries, now=now)
            except Exception as exc:
                report.errors.append(f"trade advisory board not written: {type(exc).__name__}")
        finally:
            gate.settle(ticket, SettleInfo(Disposition.RELEASED))

    def _trade_resolve_panel(self, router: FreeFirstRouter, now: dt.datetime) -> list[ModelSpec]:
        """The top :data:`TRADE_PANEL_SIZE` usable free models, by the
        router's own measured ranking -- the exact selection line
        ``_council_resolve_panel`` uses for its own catalogue-based panel
        (``router.candidates(now)[:N]``), without that method's operator-
        configured primary/backup model-id override: the operator's own ask
        for this feature ("3 or 4 models") named no such override, and
        building one un-asked-for would be scope this task's own brief did
        not request. Callable the same way ``_council_resolve_panel`` is in
        its own tests (``Shadow._trade_resolve_panel(None, router, now)``):
        it does not touch ``self``.
        """
        return router.candidates(now)[:TRADE_PANEL_SIZE]

    def _post_trade_panel(self, model: ModelSpec, prompt: str, subject: str) -> tuple[int, str]:
        """One call through the one socket (:mod:`tbot.llm.council_client`,
        the only module ``src`` permits to open it), admitted by the SAME
        lighter gate the parameter council's own panel calls use. No retry,
        no fail-over: a failure is simply "did not answer", never worked
        around. Mirrors ``Shadow._post_council`` exactly, with a per-
        (candidate, model) call key in place of a per-(strategy, key, model,
        day) one."""
        assert self._trade_panel_egress is not None
        text = redact(prompt, (self.key,) if self.key else ())
        call_key = jev_trade_view.panel_call_key_for(subject, model.model_id)
        return council_client.post_council(
            self._trade_panel_egress, model, text, call_key=call_key,
            max_out_tokens=COUNCIL_MAX_OUT_TOKENS)

    # ----------------------------------------------------------------- grade
    def _grade(self, report: PassReport, now: dt.datetime) -> None:
        assert self.store is not None
        pending = self.store.ungraded()
        by_day: dict[str, list[dict]] = {}
        for row in pending:
            by_day.setdefault(row["market_date"], []).append(row)
        for day_text, rows in by_day.items():
            try:
                day = dt.date.fromisoformat(day_text)
            except ValueError:
                continue
            session = session_for(day)
            if session is None:
                continue
            # Point in time: never a reading from after the clock that is grading.
            points = self.ledger.spots(
                since=session.open - dt.timedelta(minutes=5),
                until=min(now, session.close + dt.timedelta(minutes=5)))
            if isinstance(points, Unreadable):
                report.errors.append(points.reason)
                continue
            for row in rows:
                answered_at = parse_et(row["answered_at"])
                if answered_at is None:
                    continue
                result = grade(word=YesNo(row["word"]), phase=Phase(row["phase"]),
                               answered_at=answered_at, points=points, session=session,
                               now=now)
                if result.state is GradeState.PENDING:
                    continue
                self.store.write_grade(
                    row["subject"], row["phase"], outcome=result.outcome,
                    unresolved_reason=result.reason or None, entry_at=result.entry_at,
                    entry_spot=result.entry_spot, exit_at=result.exit_at,
                    exit_spot=result.exit_spot, ret_bp=result.ret_bp, scored=result.scored,
                    graded_at=now)
                report.graded += 1

    # --------------------------------------------------------------- council
    def _council_quota_ledger(self) -> QuotaLedger:
        """Built once, lazily, on first use: the free-tier request quota the
        council's panel calls are booked against (``tbot.llm.quota``), on its own
        file so it is never confused with the old in-bot layer's own ledger."""
        if self._council_quota_ledger_inst is None:
            self._council_quota_ledger_inst = QuotaLedger(
                self.data_dir / "llm_council_quota.sqlite3", quotas=dict(DEFAULT_QUOTAS))
        return self._council_quota_ledger_inst

    def _council_paid_spend(self) -> SpendLedger:
        """Built once, lazily, on first use: the real dollar ledger the paid
        panel's calls reserve and settle against (:mod:`tbot.llm.
        council_paid_spend`), on its own file, mirroring how the free-tier
        quota ledger above already gets its own file rather than sharing
        ``llm.sqlite3``."""
        if self._council_paid_spend_inst is None:
            self._council_paid_spend_inst = SpendLedger(
                council_paid_spend.paid_ledger_path(self.data_dir))
        return self._council_paid_spend_inst

    def _daily_review_paid_spend(self) -> SpendLedger:
        """Built once, lazily, on first use: the real dollar ledger the daily
        review's own paid fallback reserves and settles against (:mod:`tbot.llm.
        daily_review_paid_spend`), on its own file -- never ``llm.sqlite3`` and
        never :data:`tbot.llm.council_paid_spend.FILENAME` (see that module's
        own docstring for why the three stay apart)."""
        if self._daily_review_paid_spend_inst is None:
            self._daily_review_paid_spend_inst = SpendLedger(
                daily_review_paid_spend.paid_ledger_path(self.data_dir))
        return self._daily_review_paid_spend_inst

    def _ask_council(self, report: PassReport, now: dt.datetime) -> None:
        """Once a trading day: ask a panel of free models for concrete objections
        to every pending parameter-tuning proposal.

        Never applies or acts on a reply (CLAUDE.md section 3): the only thing
        this leaves behind is the council's own board
        (:mod:`tbot.llm.param_council_board`), read by nothing on the trading
        path.

        CONSOLE-RELIABILITY (13 Nov 2026): a failure is recorded on ``report`` AND
        persisted, by name, to this module's own council gate state -- never silent.
        Confirmed live: before this fix, ``llm_council_board.json`` had never once been
        created on this host, because every day's one real attempt had failed silently,
        forever, with no retry and no visible trace of why. Up to
        :data:`MAX_COUNCIL_ATTEMPTS` real attempts are made the same day before giving
        up, mirroring :meth:`_ask_daily_review`'s own fix exactly, for the same
        shared-quota reason: nothing has been asked of a model yet when this decides to
        retry (a pre-call-only retry), never re-running a loop that already asked some
        questions this attempt.

        WEEKEND-GATE (14 Nov 2026): the "once a trading day" claim above was, until this
        fix, only ever enforced by the calendar date changing -- there was no
        :func:`tbot.market_calendar.session_for` check at all, unlike
        :meth:`_ask_daily_review`'s own. Confirmed live: ``council_nightly.json``
        advanced into a real Saturday on this host while every sibling nightly gate
        (daily_review, the parameter tuner, shadow_auto_promotion, drive_earn_back)
        correctly stopped at Friday. A pending proposal reviewed on a non-trading day
        would have made a real, metered call to the paid panel
        (:mod:`tbot.llm.council_paid_models`) for nothing to discuss.
        """
        try:
            day = market_date_of(now)
        except Exception:
            return
        state_path = self.data_dir / COUNCIL_STATE_FILENAME
        outcome = _read_council_outcome(state_path)
        today_outcome = outcome if outcome is not None and outcome.date == day else None
        already_consumed = outcome.last_run_now_request_id if outcome is not None else None
        pending_id = self.run_now_door.latest_request_id()
        run_now_pending = (
            pending_id is not None and pending_id != already_consumed
            and self._tuner_has_consumed_run_now_request(pending_id))
        if today_outcome is not None and (
                today_outcome.status == "ok"
                or today_outcome.attempts >= MAX_COUNCIL_ATTEMPTS
        ) and not run_now_pending:
            return                              # done for today, or out of retries
        session = session_for(day)
        if session is None:
            return                              # not a trading day; nothing to review
        if self.client is None or not self.key:
            return                              # no credential tonight; try again next pass
        gate = self.client.gate
        admission = gate.admit_council_call()
        if not admission.ok or admission.ticket is None:
            report.errors.append(f"council: {admission.refusal}")
            return                               # try again later this same day
        ticket = admission.ticket
        attempts = (today_outcome.attempts + 1) if today_outcome is not None else 1
        scope = (self.run_now_door.strategy_for_request(pending_id)
                if run_now_pending else None)
        normal_run_still_owed = today_outcome is None or (
            today_outcome.status != "ok" and today_outcome.attempts < MAX_COUNCIL_ATTEMPTS)
        if scope is not None and normal_run_still_owed:
            # G11 (17 Nov 2026): the day's normal run has not succeeded yet, because it has
            # not happened (no outcome today) or it failed and still has retries left. This
            # click's pass is then the day's run, and the `ok` stamp it writes ends the
            # day's normal run and its retries. A pass that named one strategy would leave
            # every other pending proposal unreviewed today; widen it to all of them. After
            # the day's normal run has succeeded, or its retries are spent, a named click
            # stays narrow, as the operator asked.
            scope = None
        try:
            self._run_council(report, now, day, force_fresh=run_now_pending, scope=scope)
        except Exception as exc:
            report.errors.append(f"council failed: {type(exc).__name__}")
            log.error("the council pass failed", exc_info=True)
            status, last_error = "failed", type(exc).__name__
        else:
            status, last_error = "ok", None
        finally:
            gate.settle(ticket, SettleInfo(Disposition.RELEASED))
        consumed_id = pending_id if run_now_pending else already_consumed
        _write_council_outcome(state_path, day, status=status, attempts=attempts,
                               last_error=last_error, last_run_now_request_id=consumed_id)
        console_history.record_outcome(
            self.data_dir / console_history.FILENAME, day,
            field="council_status", status=status, now=now)

    def _tuner_has_consumed_run_now_request(self, request_id: int) -> bool:
        """RUN-NOW-TRIGGER (15 Nov 2026): the cross-process race fix. Reads
        ``parameter_tuner_nightly.json`` -- the MAIN BOT's own state file, in this same
        ``data_dir`` -- via plain file I/O, never an import (``tbot.llm`` may not import
        ``tbot.learning``). Without this check, the council could review whatever
        ``strategy_parameter_proposal`` rows already exist -- possibly stale, pre-click
        ones -- before the main bot's own tuner pass has written the fresh proposal this
        click was meant to produce, permanently marking the id consumed with nothing new
        to show for it. ``False`` on anything unreadable: defer, never guess ready.
        """
        path = self.data_dir / "parameter_tuner_nightly.json"
        try:
            raw = json.loads(path.read_text())
        except (OSError, ValueError):
            return False
        consumed = raw.get("last_run_now_request_id") if isinstance(raw, dict) else None
        return (isinstance(consumed, int) and not isinstance(consumed, bool)
               and consumed >= request_id)

    def _council_configured_models(self, env_name: str) -> tuple[str, ...]:
        """The operator's own ordered model-id list for ``env_name``, or ``()`` when
        unset -- the shipped default, which leaves every behaviour below exactly as
        it was before this existed. ``PRIMARY_MODELS_ENV``/``BACKUP_MODELS_ENV`` are
        plain comma-separated OpenRouter model ids (not secrets, so read directly
        from the process environment, never through :func:`load_key`'s stricter,
        secret-file checks); blank entries and surrounding whitespace are dropped."""
        raw = os.environ.get(env_name, "")
        return tuple(m.strip() for m in raw.split(",") if m.strip())

    def _council_resolve_panel(self, router: FreeFirstRouter, now: dt.datetime,
                               model_ids: tuple[str, ...]) -> list[ModelSpec]:
        """Usable models from ``router.candidates(now)`` (so a configured model
        still has to clear the SAME breaker/quota checks every other one does),
        restricted to ``model_ids`` when given, in the router's own measured
        order -- never the operator's list order, so "best measured first" still
        holds even among a hand-picked subset. ``model_ids`` empty (the shipped
        default) falls back to the catalogue's own top :data:`COUNCIL_SIZE`."""
        usable = router.candidates(now)
        if not model_ids:
            return usable[:COUNCIL_SIZE]
        wanted = set(model_ids)
        return [m for m in usable if m.model_id in wanted][:COUNCIL_SIZE]

    def _run_council(self, report: PassReport, now: dt.datetime, day: dt.date, *,
                     force_fresh: bool = False, scope: str | None = None) -> None:
        if self._council_egress is None:
            report.errors.append("council: no egress (no credential)")
            return
        self.catalog.refresh(now)
        router = FreeFirstRouter(ledger=self._council_quota_ledger(),
                                 models=list(self.catalog.models))
        # PAID PANEL REPLACES THE FREE CATALOGUE AS PRIMARY (9 Nov 2026).
        # Tonight's real validation found the free catalogue answered 0 of 8
        # real calls; the operator supplied three paid models instead, each
        # confirmed working and cheap (tbot.llm.council_paid_models). They are
        # a fixed, hand-picked three, always all asked -- no rotation, no env
        # var, unlike the free catalogue's own subset mechanism below.
        #
        # PRIMARY_MODELS_ENV is deliberately no longer read here: it used to
        # restrict the (free) primary panel to a configured subset of the free
        # catalogue, and that question no longer applies once the primary
        # panel is a fixed paid three. The reader function
        # (_council_configured_models) and _council_resolve_panel stay, tested
        # and unchanged, because BACKUP_MODELS_ENV below still uses the
        # identical mechanism.
        #
        # The free catalogue is KEPT, not deleted, as the BACKUP panel,
        # unchanged from how it already worked: tried only when the primary
        # (now paid) panel comes back empty or INSUFFICIENT_PANEL for that one
        # proposal (_review_one, unchanged). This is a judgement call, not the
        # only defensible one -- replacing the free catalogue outright with no
        # fallback at all was considered and rejected: the paid panel's real
        # per-call cost is negligible (see tbot.llm.council_paid_spend's
        # module docstring: under half a cent across all three models for one
        # proposal), so there is no cost reason to drop a last-resort path,
        # and a free-catalogue outage is not perfectly correlated with an
        # OpenRouter-wide one the paid panel would also suffer -- keeping an
        # already-tested, already-shipped fallback costs nothing extra and
        # buys a small amount of resilience in the one failure mode (the paid
        # providers themselves going down) where it would matter.
        primary_panel = list(council_paid_models.resolve_paid_panel())
        backup_panel = self._council_resolve_panel(
            router, now, self._council_configured_models(BACKUP_MODELS_ENV))
        if not primary_panel and not backup_panel:
            report.errors.append("council: no usable model tonight")
            return
        rows = self.council_door.proposed(as_of=now)
        if isinstance(rows, Unreadable):
            report.errors.append(f"council: {rows.reason}")
            return
        if scope is not None:
            rows = [r for r in rows if r.strategy == scope]
        if not rows:
            return                               # nothing pending tonight
        board_path = self.data_dir / param_council_board.BOARD_FILENAME
        prior = param_council_board.read_board(board_path) or []
        prior_by_key = {(e.get("strategy"), e.get("key")): e for e in prior
                        if isinstance(e, dict)}
        entries: list[dict] = []
        for row in rows:
            existing = prior_by_key.get((row.strategy, row.key))
            if not force_fresh and existing is not None and (
                    param_council_board.matches_reviewed_proposal(
                        existing, current_value=row.current_value,
                        proposed_value=row.proposed_value)):
                entries.append(existing)          # unchanged since it was last reviewed
                continue
            entries.append(self._review_one(primary_panel, backup_panel, row, now, day))
        if scope is not None:
            # G11 (17 Nov 2026): a named pass reviewed one strategy only. It replaces that
            # strategy's entries and keeps every other strategy's as they were; writing
            # `entries` alone erased them until the next normal run. `prior` is `[]` for a
            # missing or unreadable board (`read_board` returns None, and the line above
            # turns that into `[]`), which is a fresh board.
            entries = param_council_board.merge_scoped_entries(prior, entries, scope=scope)
        param_council_board.write_board(board_path, entries, now=now)

    def _review_one(self, primary_panel: list[ModelSpec], backup_panel: list[ModelSpec],
                    row: ProposedRow, now: dt.datetime, day: dt.date) -> dict:
        """Ask the primary panel once, independently, no retry and no fail-over; only
        if THAT panel was empty or came back :attr:`AggregateVerdict.
        INSUFFICIENT_PANEL` is the backup panel tried, the same way, once. Whichever
        panel's result is used, it is reported whole -- never a mix of both panels'
        answers under one verdict, so a reader can always tell which panel actually
        answered. Returns one board entry (never partially written)."""
        asked, answers, verdict = self._council_ask_panel(primary_panel, row, now, day)
        if verdict is AggregateVerdict.INSUFFICIENT_PANEL and backup_panel:
            asked, answers, verdict = self._council_ask_panel(backup_panel, row, now, day)
        return param_council_board.council_entry(
            review_id=f"{row.strategy}/{row.key}/{day.isoformat()}", strategy=row.strategy,
            key=row.key, current_value=row.current_value, proposed_value=row.proposed_value,
            proposed_at=row.proposed_at, verdict=verdict, panel_asked=asked,
            all_answers=answers, reviewed_at=now)

    def _council_full_context(self, row: ProposedRow, day: dt.date | None) -> tuple[
            Mapping[str, str], str | None, str | None]:
        """Assembles the three pieces of real context the RUN-COUNCIL-NOW override adds:
        every live strategy's recent real trade history (:func:`strategy_trade_summary`,
        from :meth:`ReviewInputsDoor.recent_closed_trades`), TSLA's real day performance
        (:meth:`ReviewInputsDoor.price_action`), and this setting's own recommendation
        trend (:class:`ProposalHistoryDoor`, redacted to direction/magnitude, never a raw
        value -- the one thing besides the OCC symbol this override still never sends
        onto the wire). Each piece degrades to an honest "not available" on its own if
        unreadable; one missing piece never blocks the others.

        ``day`` is the SESSION the market line describes (the last completed one, chosen by
        :meth:`_council_ask_panel`), and the line names it. ``None``, or a session with no rows,
        gives no line: unknown is not a flat day.
        """
        door = ReviewInputsDoor(self.ledger.path)
        summaries: dict[str, str] = {}
        for strategy in ("opening_drive", "macd_rsi", "long_term", "signal_desk"):
            trades = door.recent_closed_trades(strategy, limit=8)
            if isinstance(trades, Unreadable):
                continue
            tuples = [(t.occ_symbol, t.net, None if t.net is None else t.net > 0)
                     for t in trades]
            summaries[strategy] = strategy_trade_summary(strategy, tuples)

        price = door.price_action(day) if day is not None else None
        market_summary = (
            f"TSLA's last completed regular session ({day.strftime('%a %d %b')}): opened "
            f"{price.open_spot:.2f}, high {price.high_spot:.2f}, low "
            f"{price.low_spot:.2f}, closed {price.close_spot:.2f} "
            f"({'+' if (price.pct_move or 0) >= 0 else ''}{price.pct_move:.2f}% within "
            f"that session)."
            if isinstance(price, PriceActionNote) and price.pct_move is not None else None)

        history_door = ProposalHistoryDoor(self.ledger.path)
        recent_values = history_door.recent(row.strategy, row.key, limit=6)
        prior_values = [v for v in recent_values if v != row.proposed_value]
        trend = None
        if prior_values:
            pct = range_pct_of(row.key, row.current_value, prior_values[0])
            direction = direction_of(row.current_value, prior_values[0])
            trend = (f"the most recent prior recommendation for this setting moved "
                    f"{direction} by about {pct}% of its allowed range" if pct is not None
                    else f"the most recent prior recommendation moved {direction}; its "
                         f"size as a share of the allowed range is not available")
        return summaries, market_summary, trend

    def _council_ask_panel(self, panel: list[ModelSpec], row: ProposedRow, now: dt.datetime,
                           day: dt.date) -> tuple[int, list[tuple[str, ParamCouncilAnswer]],
                                                  AggregateVerdict]:
        """One panel, asked once each, aggregated. ``(how many were asked, every
        answer received, the aggregate verdict)``.

        The prompt carries ``row``'s own ``independent_n``/``trading_days_spanned``
        (both ``None``, read as "not available", when :mod:`tbot.llm.
        param_council_inputs` could not measure them) and the strategy's own
        other active setting names (:func:`related_settings_for`) -- the same
        one prompt every panel model in ``panel`` is asked, in the SAME one call
        each (:meth:`_post_council`), never a second round trip for the other
        four questions. RUN-COUNCIL-NOW (15 Nov 2026): also the real trade/market/
        trend context from :meth:`_council_full_context`, refused outright
        (never scrubbed) if :func:`leaks_account_state` ever fires on the built
        prompt -- the same backstop :meth:`_run_daily_review` already has on its own
        enriched prompt, which this one lacked until now.
        """
        # L1 of the G4 review (20 Nov 2026): the council runs before today's open, so the market
        # context is the last COMPLETED session, not "today" (which has no row yet).
        market_day = last_completed_session_day(now) if now is not None else day
        trade_summaries, market_summary, trend = self._council_full_context(row, market_day)
        prompt = build_prompt(
            row.strategy, row.key, row.current_value, row.proposed_value,
            trading_days_spanned=row.trading_days_spanned, independent_n=row.independent_n,
            related_settings=related_settings_for(row.strategy, row.key),
            strategy_trade_summaries=trade_summaries, market_summary=market_summary,
            recent_proposal_trend=trend)
        if prompt is not None and leaks_account_state(prompt):
            # Refused rather than scrubbed, the same choice _ask_daily_review's own
            # backstop makes -- never logged with the matched text itself.
            return 0, [], AggregateVerdict.INSUFFICIENT_PANEL
        all_answers: list[tuple[str, ParamCouncilAnswer]] = []
        if prompt is not None:
            for model in panel:
                status, content = self._post_council(model, prompt, row, day)
                if model.free:
                    # Paid calls are deliberately NOT booked here: this ledger
                    # tracks the FREE tier's own per-provider request-rate
                    # quota (requests_per_minute/requests_per_day), shared by
                    # provider name ("openrouter") across every free model. A
                    # paid call recorded here would wrongly consume the free
                    # catalogue's own rate budget for an unrelated roster --
                    # see tbot.llm.council_paid_spend for where a paid call's
                    # real cost is actually booked instead.
                    self._council_quota_ledger().record(model.provider, now, tokens=0,
                                                         spend_usd=0.0)
                if status != 200 or not content:
                    continue                      # no reply: does not count as answered
                payload = extract_json(content)
                all_answers.append((model.model_id, parse_reply(payload if payload else {})))
        return len(panel), all_answers, aggregate(row.strategy, all_answers)

    def _post_council(self, model: ModelSpec, prompt: str, row: ProposedRow,
                      day: dt.date) -> tuple[int, str]:
        """One call through the one socket (:mod:`tbot.llm.council_client`,
        which sends through :mod:`tbot.llm.egress` -- the only module ``src``
        permits to open this socket, ``tests/test_llm_gate_hours.py``'s own
        ``test_a_decision_call_reached_the_wire_without_the_gate``). No retry,
        no fail-over: a failure is simply "did not answer", never worked
        around.

        ``model.free`` decides the path: a free model goes through
        :func:`tbot.llm.council_client.post_council`, unchanged from before
        this module existed. A paid model goes through :meth:`_post_council_paid`,
        which reserves and settles its real cost against the council's own
        dedicated spend ledger (:mod:`tbot.llm.council_paid_spend`) around the
        identical send -- the only thing that differs is whether real money is
        tracked around it, never what is sent or how it is admitted.
        """
        assert self._council_egress is not None
        text = redact(prompt, (self.key,) if self.key else ())
        call_key = f"council|{row.strategy}|{row.key}|{model.model_id}|{day.isoformat()}"
        if model.free:
            return council_client.post_council(
                self._council_egress, model, text, call_key=call_key,
                max_out_tokens=COUNCIL_MAX_OUT_TOKENS)
        return self._post_council_paid(model, text, call_key, day)

    def _post_council_paid(self, model: ModelSpec, prompt: str, call_key: str,
                           day: dt.date) -> tuple[int, str]:
        """One paid call, reserved before it is sent and settled from the real
        usage the provider reports, against the council's own dedicated
        ledger (:mod:`tbot.llm.council_paid_spend`) -- never ``llm.sqlite3``
        (CLAUDE.md section 3/4: no model call is free to make just because
        nothing here previously tracked its cost). A reservation refused by
        either dollar ceiling or backstop means this call is simply not sent,
        exactly like any other "did not answer" in this module.
        """
        assert self._council_egress is not None
        now = hours.wall_now()
        ledger = self._council_paid_spend()
        est_prompt_tokens = estimate_tokens(prompt)
        max_out = COUNCIL_MAX_OUT_TOKENS
        reserved = council_paid_spend.reserve_call(
            ledger, model=model, call_key=call_key, market_date=day.isoformat(),
            requested_at=now, prompt_sha256=hashlib.sha256(prompt.encode(
                "utf-8", "replace")).hexdigest(), prompt_chars=len(prompt),
            est_prompt_tokens=est_prompt_tokens, max_out_tokens=max_out)
        if not reserved.ok:
            log.warning("council: paid model %s refused by its own spend ledger (%s: %s)",
                       model.model_id, reserved.refusal, reserved.detail)
            return 0, ""
        status, content, info = council_client.post_council_metered(
            self._council_egress, model, prompt, call_key=call_key, max_out_tokens=max_out)
        if info is not None:
            # info.disposition is the transport's own real reading: SETTLED for
            # anything that actually generated (booked at the real usage, even
            # when the content itself was empty or unparseable -- the provider
            # still ran it, and unknown is not zero), RELEASED for a 4xx/429
            # rejected before generation, UNKNOWN for a 5xx/timeout (stays
            # counted at the reservation, exactly as a pinned call would).
            council_paid_spend.settle_call(
                ledger, call_key, disposition=info.disposition.value,
                http_status=info.http_status, outcome=info.outcome,
                prompt_tokens=info.prompt_tokens, completion_tokens=info.completion_tokens,
                reported_micro_usd=info.reported_micro_usd,
                served_model=info.served_model, latency_ms=info.latency_ms)
        else:
            # Nothing useful came back at all (no byte sent, cancelled, or the
            # council's own admission refused it after the reservation was
            # already written) -- release it, never book a cost for a call
            # that is not known to have reached the provider.
            council_paid_spend.settle_call(
                ledger, call_key, disposition="RELEASED", http_status=None,
                outcome="NOT_SENT")
        return status, content

    # ------------------------------------------------------------- daily review
    def _ask_daily_review(self, report: PassReport, now: dt.datetime) -> None:
        """Once a trading day, :data:`DAILY_REVIEW_DELAY_AFTER_CLOSE` after that
        day's own close: for each real strategy, ask a small panel of free models
        two closed questions about today only (CLAUDE.md section 3; the
        operator's own words, 9 Nov 2026, in :mod:`tbot.llm.daily_review`'s
        module docstring).

        Never applies or acts on a reply: the only thing this leaves behind is
        :mod:`tbot.llm.daily_review_board`'s own board, read by nothing on the
        trading path.

        CONSOLE-RELIABILITY (13 Nov 2026): a failure is recorded on ``report`` AND
        persisted, by name, to :mod:`tbot.llm.daily_review_board`'s own gate state --
        never silent. Up to :data:`MAX_DAILY_REVIEW_ATTEMPTS` real attempts are made
        the same day before giving up; this is a pre-call-only retry (nothing has been
        asked of a model yet when this decides to try again), matching the free-tier
        quota concern CLAUDE.md section 3's own council entries already name -- a day
        that failed PARTWAY through a strategy loop (one or more strategies already
        asked) is not retried from scratch by this gate; that is intentionally a
        separate, later fix (per-item resume), not this one.
        """
        try:
            day = market_date_of(now)
        except Exception:
            return
        state_path = self.data_dir / daily_review_board.STATE_FILENAME
        outcome = daily_review_board.read_review_outcome(state_path)
        today_outcome = outcome if outcome is not None and outcome.date == day else None
        if today_outcome is not None and (
                today_outcome.status == "ok"
                or today_outcome.attempts >= MAX_DAILY_REVIEW_ATTEMPTS):
            return                              # done for today, or out of retries
        session = session_for(day)
        if session is None:
            return                              # not a trading day; nothing to review
        if now < session.close + DAILY_REVIEW_DELAY_AFTER_CLOSE:
            return                              # not due until 15 minutes after the close
        if self.client is None or not self.key:
            return                              # no credential tonight; try again next pass
        gate = self.client.gate
        admission = gate.admit_council_call()
        if not admission.ok or admission.ticket is None:
            report.errors.append(f"daily_review: {admission.refusal}")
            return                               # try again later this same day
        ticket = admission.ticket
        attempts = (today_outcome.attempts + 1) if today_outcome is not None else 1
        self._daily_review_attempt = attempts
        try:
            self._run_daily_review(report, now, day)
        except Exception as exc:
            report.errors.append(f"daily review failed: {type(exc).__name__}: {str(exc)[:300]}")
            log.error("the daily review pass failed", exc_info=True)
            status, last_error = "failed", type(exc).__name__
        else:
            status, last_error = "ok", None
        finally:
            gate.settle(ticket, SettleInfo(Disposition.RELEASED))
        daily_review_board.write_review_outcome(
            state_path, day, status=status, attempts=attempts, last_error=last_error)
        console_history.record_outcome(
            self.data_dir / console_history.FILENAME, day,
            field="daily_review_status", status=status, now=now)

    def _run_daily_review(self, report: PassReport, now: dt.datetime, day: dt.date) -> None:
        """
        QUIET-NIGHT-FIX (15 Nov 2026): the two early exits below used to ``return``
        rather than raise, so a night with no credential or no usable free model was
        recorded by ``_ask_daily_review``'s own wrapper as a full "ok" -- confirmed
        live: the gate claimed success through 2026-11-13 while the board had not
        recorded a day since 2026-11-09. Each now raises its own named exception
        instead, so the existing retry/failure-visibility machinery applies to these
        two paths exactly as it already does to every other failure in this function.

        DAILY-REVIEW-PAID-FALLBACK (17 Nov 2026): the empty-free-pool exit no longer
        raises at once -- see the comment at ``free_panel_empty`` below. It raises
        :class:`NoUsableDailyReviewPanel` only after the paid fallback was also tried for
        every question and nothing answered.
        """
        if self._council_egress is None:
            report.errors.append("daily_review: no egress (no credential)")
            raise NoDailyReviewCredential("no egress (no credential)")
        self.catalog.refresh(now)
        router = FreeFirstRouter(ledger=self._council_quota_ledger(),
                                 models=list(self.catalog.models))
        panel = router.candidates(now)[:REVIEW_PANEL_SIZE]
        # DAILY-REVIEW-PAID-FALLBACK (17 Nov 2026): an empty free pool is NOT the end of the
        # review. The 04:00 ET per-trade advisory panel (`_ask_trade_advisory`: 16 candidate
        # asks x 4 free models a day) books 64 free-tier requests against the 50-a-day
        # allowance (64 on every day from 11 to 17 Nov), so by the after-close review the
        # free router lists no model at all -- and this used to raise here, before
        # `_ask_review_panel` (where the paid fallback lives, and which only runs per
        # question) was ever reached: the review failed every day from 9 Nov. An empty
        # `panel` now simply means every question goes straight to the paid fallback
        # (`_ask_review_panel`'s `if not answers` branch, unchanged). The pass still FAILS,
        # visibly, if the paid fallback also gave nothing (see the end of this function).
        free_panel_empty = not panel
        self._daily_review_paid_refusals = {}
        self._daily_review_leak_refusals = []
        strategy_failures: list[str] = []
        discussion_refused: list[str] = []
        if free_panel_empty:
            log.warning("daily_review: no usable free model tonight; the paid fallback "
                        "answers instead (its own ledger, $%.2f a day and $%.2f a month)",
                        daily_review_paid_spend.DAY_CEILING_USD,
                        daily_review_paid_spend.MONTH_CEILING_USD)
        answered_total = 0
        door = ReviewInputsDoor(self.ledger.path)
        chain = door.chain_health(day)
        # CONSOLE-RELIABILITY (13 Nov 2026): an all-day chain-data outage (e.g. the
        # option-chain snapshot never clearing its own coverage floor) must read as its
        # own distinct state, never silently folded into the same "unknown" a genuinely
        # boring, uneventful market day would also produce -- a model told "unknown"
        # cannot tell "nothing happened" apart from "the data feed was down."
        move_bucket = chain.move_bucket if isinstance(chain, ChainHealthNote) \
            else "data_unavailable"
        gex_regime = chain.gex_regime if isinstance(chain, ChainHealthNote) \
            else "data_unavailable"
        # The open discussion's own real-number inputs (COUNCIL-DISCUSSION, 9 Nov 2026):
        # one GEX series and one market-detail summary for the whole day, shared by
        # every strategy's own prompt below -- not per-strategy, the same way `chain`
        # above already is not.
        gex_series_note = door.gex_series(day)
        market_detail_note = market_detail_summary(self.data_dir, day)
        discussion_board_path = self.data_dir / daily_review_discussion_board.BOARD_FILENAME
        prior_discussion_days = daily_review_discussion_board.read_board(
            discussion_board_path) or []
        rows: list[dict] = []
        discussion_rows: list[dict] = []
        total_in = total_out = total_calls = 0
        for strategy in ("opening_drive", "macd_rsi", "long_term", "signal_desk"):
            # CONSOLE-RELIABILITY (13 Nov 2026): one strategy's own failure (a bad
            # fire-log read, a lookup that does not yet know every live strategy) must
            # never cost every OTHER strategy's already-obtained answers for today --
            # the same resilience CLAUDE.md section 6 already requires elsewhere ('a
            # cycle never raises; a failing stage is recorded and the loop continues'),
            # applied here to the whole per-strategy block, not just the one escape
            # hatch `trades >= UNREADABLE_FIRES` already had on its own.
            try:
                trades = trades_today_for(strategy, self.data_dir, day,
                                          ledger_path=self.ledger.path)
                if trades >= UNREADABLE_FIRES:
                    report.errors.append(f"daily_review: {strategy} fire log unreadable")
                    continue                         # unknown is not zero; try again tomorrow
                questions = questions_for(trades)
                trades_verdict: str | None = None
                trades_panel_asked = 0
                trades_all: list[tuple[str, str, str, str, str]] = []
                funnel_verdict: str | None = None
                funnel_panel_asked = 0
                funnel_all: list[tuple[str, str, str]] = []
                # DAILY-REVIEW-CONFIDENCE-COUNT (10 Nov 2026): the checks this strategy's own
                # confidence gate refused, read APART from the funnel (which grades only the
                # strategy's own tag) and said under its own label in both prompts below. `None`
                # for a strategy with no such count, and for an unreadable one (unknown is not
                # zero, so nothing is said rather than a guessed number).
                refused_note = door.confidence_refusals(day, strategy)
                refused_by_confidence = refused_note if isinstance(refused_note, int) else None

                if ReviewQuestion.TRADES_REASONABLE in questions:
                    prompt = build_trades_prompt(strategy, trades, move_bucket, gex_regime)
                    if prompt is not None:
                        answers, (ci, co, cc) = self._ask_review_panel(
                            panel, strategy, "trades_reasonable", prompt, day, now)
                        total_in += ci or 0
                        total_out += co or 0
                        total_calls += cc
                        answered_total += len(answers)
                        # `answers` is raw reply text; `parse_reply` (aliased
                        # `daily_review_parse_trades_reply`) takes an already-JSON-decoded
                        # payload, exactly like every other caller of it in this package
                        # (`_council_ask_panel`'s own `extract_json(content)` step) -- without
                        # this, every reply here is read as a bare string, never a Mapping,
                        # and parses as REVIEW regardless of what the model actually said.
                        parsed = [(m, daily_review_parse_trades_reply(extract_json(c) or {}))
                                 for m, c in answers]
                        # The models actually asked for this question: the free panel, plus
                        # the paid fallback's own calls when it ran. Never `len(panel)`
                        # alone -- an empty free pool with three paid answers would read
                        # "3 answered of 0 asked" on the board.
                        trades_panel_asked = cc
                        trades_all = [(m, a.verdict.value, a.category.value, a.severity.value,
                                      a.reason) for m, a in parsed]
                        trades_verdict = daily_review_aggregate_trades(strategy, parsed).value

                if ReviewQuestion.FUNNEL_TOO_STRICT in questions:
                    note = door.funnel(day, strategy)
                    funnel_note = note if isinstance(note, FunnelNote) else None
                    seen = funnel_note.candidates_seen if funnel_note else 0
                    passed = funnel_note.risk_passed if funnel_note else 0
                    top_rule = funnel_note.top_refusing_rule if funnel_note else None
                    prompt = (build_funnel_prompt(strategy, trades, seen, passed, top_rule,
                                                  refused_by_confidence=refused_by_confidence)
                             if funnel_note is not None else None)
                    if prompt is not None:
                        answers, (ci, co, cc) = self._ask_review_panel(
                            panel, strategy, "funnel_too_strict", prompt, day, now)
                        total_in += ci or 0
                        total_out += co or 0
                        total_calls += cc
                        answered_total += len(answers)
                        strict_answers: list[tuple[str, object]] = []
                        for model_id, content in answers:
                            payload = extract_json(content)
                            parsed_answer = parse_too_strict_reply(payload if payload else {})
                            if parsed_answer is not None:
                                strict_answers.append((model_id, parsed_answer))
                        funnel_panel_asked = cc
                        funnel_all = [(m, a.verdict.value, a.reason) for m, a in strict_answers]
                        funnel_verdict = aggregate_too_strict(strategy, strict_answers).value

                rows.append(daily_review_board.strategy_entry(
                    strategy=strategy, trades_today=trades,
                    trades_verdict=trades_verdict, trades_panel_asked=trades_panel_asked,
                    trades_all_answers=trades_all,
                    funnel_verdict=funnel_verdict, funnel_panel_asked=funnel_panel_asked,
                    funnel_all_answers=funnel_all))

                # The open discussion (COUNCIL-DISCUSSION, 9 Nov 2026): the operator's own
                # words, "send all the trades... all the gex values... let them discuss...
                # wanted this to be done every day." Runs regardless of `trades` -- a
                # zero-trade day is exactly the case the operator asked to see discussed
                # ("if it doesn't do trades... send everything"), not a case to skip.
                closed_trades = door.closed_trades(day, strategy)
                trades_for_prompt = closed_trades if isinstance(closed_trades, list) else ()
                fires = door.shadow_fires(day, strategy)
                fires_for_prompt = fires if isinstance(fires, list) else ()
                prior_note = daily_review_discussion_board.prior_note_for(
                    prior_discussion_days, strategy, before=day)

                # MULTI-ROUND-DISCUSSION (9 Nov 2026): the operator's own words, "10 or 15
                # turns, but intelligent turns... it has to intelligently stop." `ask_round`
                # is this strategy's own closure over the panel and the fixed prompt inputs;
                # `run_discussion_rounds` owns the stopping rule (verdict -- here, reply --
                # stability after at least two rounds, else the hard ceiling), never how a
                # round is asked or what it costs. `nonlocal` because these three accumulate
                # across every strategy and every question in this whole pass, not just this
                # strategy's own discussion.
                discussion_panel_asked = 0
                discussion_prompt_refused = False

                def ask_round(round_number: int,
                             previous_round_replies: tuple[DiscussionReply, ...], *,
                             _strategy: str = strategy, _trades: tuple = tuple(trades_for_prompt),
                             _fires: tuple | None = (
                                 tuple(fires_for_prompt) if fires_for_prompt is not None else None),
                             _prior_note: str | None = prior_note,
                             _refused_by_confidence: int | None = refused_by_confidence
                             ) -> dict[str, str]:
                    # Every loop-scoped value this closure needs is bound as a default
                    # argument, evaluated once per strategy when `ask_round` is DEFINED, never
                    # read fresh off the enclosing `for strategy in (...)` loop at CALL time --
                    # `ruff`'s B023 exists for exactly the bug this would otherwise risk (every
                    # round of every strategy silently reading the LAST strategy's own inputs),
                    # even though `run_discussion_rounds` below is in fact called synchronously,
                    # within this same iteration, before the loop ever advances.
                    nonlocal total_in, total_out, total_calls, discussion_panel_asked
                    nonlocal discussion_prompt_refused, answered_total
                    prompt = build_discussion_prompt(
                        _strategy, day.isoformat(), trades=_trades, fires=_fires,
                        gex=gex_series_note if isinstance(gex_series_note, GexSeriesNote) else None,
                        market_detail=(market_detail_note if isinstance(
                            market_detail_note, MarketDetailSummary) else None),
                        prior_note=_prior_note, refused_by_confidence=_refused_by_confidence,
                        round_number=round_number,
                        previous_round_replies=previous_round_replies)
                    if prompt is None:
                        return {}
                    if leaks_account_state(prompt):
                        # Refused rather than scrubbed, the same choice `leaks_account_state`'s
                        # own docstring states for every other caller of it in this package --
                        # never logged with the matched text itself.
                        discussion_prompt_refused = True
                        return {}
                    answers, (ci, co, cc) = self._ask_review_panel(
                        panel, _strategy, f"discussion_r{round_number}", prompt, day, now,
                        max_out_tokens=MAX_DISCUSSION_OUT_TOKENS)
                    discussion_panel_asked = cc
                    total_in += ci or 0
                    total_out += co or 0
                    total_calls += cc
                    out: dict[str, str] = {}
                    for model_id, content in answers:
                        reply = clean_reply(model_id, content)
                        if reply is not None:
                            out[model_id] = reply.text
                    # Only a reply with words is an answer (LEARN-7): a model that sent "{}" or
                    # '{"": {"": ""}}' says nothing, and counting it here let a night in which
                    # nobody said anything read as a night that was answered.
                    answered_total += len(out)
                    return out

                final_replies_by_model, rounds_run = run_discussion_rounds(ask_round)
                discussion_replies = [DiscussionReply(m, t)
                                      for m, t in final_replies_by_model.items()]
                if discussion_prompt_refused:
                    discussion_refused.append(strategy)
                    report.errors.append(f"daily_review discussion: {strategy} prompt "
                                         f"refused by the account-state leak gate")
                discussion_rows.append(daily_review_discussion_board.strategy_entry(
                    strategy=strategy, trades_today=trades,
                    fires_today=(len(fires_for_prompt) if fires_for_prompt is not None else None),
                    panel_asked=discussion_panel_asked, replies=discussion_replies,
                    rounds_run=rounds_run))
            except Exception as exc:
                strategy_failures.append(f"{strategy}: {type(exc).__name__}")
                report.errors.append(
                    f"daily_review: {strategy} failed: {type(exc).__name__}")
                log.error("the daily review's own per-strategy pass failed: %s",
                         strategy, exc_info=True)
                continue

        # DAILY-REVIEW-PAID-FALLBACK (17 Nov 2026): a ceiling the paid fallback's own ledger
        # refused on is SAID, with the ledger's own reason, on the pass report -- never only
        # in a log line -- and so is a prompt the leak gate refused; both go into the failure
        # below when they left the whole night unanswered.
        causes: list[str] = []
        if self._daily_review_paid_refusals:
            refusal_note = "; ".join(
                f"{code}: {detail}" for code, detail in self._daily_review_paid_refusals.items())
            report.errors.append(
                f"daily_review: paid fallback refused by its own spend ledger ({refusal_note})")
            causes.append(f"paid fallback refused ({refusal_note})")
        if self._daily_review_leak_refusals:
            report.errors.append(
                "daily_review: prompt refused by the account-state leak gate: "
                + ", ".join(self._daily_review_leak_refusals))
        refused_prompts = [*self._daily_review_leak_refusals,
                           *(f"{name}/discussion" for name in discussion_refused)]
        if refused_prompts:
            causes.append("prompt refused by the account-state leak gate: "
                          + ", ".join(refused_prompts))
        if strategy_failures:
            causes.append("strategy failed: " + ", ".join(strategy_failures))
        if answered_total == 0 and (free_panel_empty or total_calls > 0):
            # Nothing was written yet. A night in which no model answered anything, free or
            # paid, is a failure to retry (QUIET-NIGHT-FIX), never a board of empty verdicts
            # recorded as a successful day -- whatever the free pool held. (`total_calls`
            # counts calls actually sent; a pass that asked nothing at all, with a free pool
            # that existed, has nothing to say about a model and is left as it always was.)
            head = ("no usable free model tonight and the paid fallback gave no answer"
                    if free_panel_empty else
                    f"no model answered tonight ({len(panel)} free model(s) and the paid "
                    f"fallback were asked)")
            reason = head + (f" ({'; '.join(causes)})" if causes else "")
            report.errors.append(f"daily_review: {reason}")
            raise NoUsableDailyReviewPanel(reason)

        daily_review_discussion_board.write_board(
            discussion_board_path,
            [*[d for d in prior_discussion_days if d.get("market_date") != day.isoformat()],
             daily_review_discussion_board.day_entry(
                 market_date=day, reviewed_at=now, strategies=discussion_rows)],
            now=now)

        board_path = self.data_dir / daily_review_board.BOARD_FILENAME
        prior_days = daily_review_board.read_board(board_path) or []
        prior_days = [d for d in prior_days if d.get("market_date") != day.isoformat()]
        entry = daily_review_board.day_entry(
            market_date=day, reviewed_at=now, strategies=rows,
            input_tokens=total_in, output_tokens=total_out, calls=total_calls)
        all_days = [*prior_days, entry]
        daily_review_board.write_board(board_path, all_days, now=now)
        # The operator's own words, 9 Nov 2026: "just keep a track of the tokens as
        # well. We have to use that less number." Logged here, at the source, beside
        # the dashboard's own read of the same two functions (`/api/daily_review`
        # cannot import this module -- `tests/test_model_layer_import_boundary.py`
        # permits `tbot.web.api` only `tbot.agents.panel` from the model layer -- so
        # its reader mirrors this same arithmetic locally rather than calling it; this
        # is these two functions' own real caller).
        today_tokens = daily_review_board.day_token_total(all_days, day)
        week_in, week_out = daily_review_board.rolling_token_total(all_days, as_of=day)
        log.info(
            "daily review %s: %d input / %d output tokens today (%d call(s)); "
            "trailing 7 trading days %d input / %d output",
            day.isoformat(), today_tokens[0] if today_tokens else 0,
            today_tokens[1] if today_tokens else 0, total_calls, week_in, week_out)

    def _ask_review_panel(self, panel: list[ModelSpec], strategy: str, question: str,
                          prompt: str, day: dt.date, now: dt.datetime,
                          max_out_tokens: int = REVIEW_MAX_OUT_TOKENS
                          ) -> tuple[list[tuple[str, str]], tuple[int, int, int]]:
        """One panel, asked once each, for one question. ``(every (model_id, content)
        that answered with a usable 200, (summed input tokens, summed output tokens,
        calls made))``. Token sums are ``0`` rather than ``None`` here purely as the
        running accumulator's identity element; a call that reported no usable count
        contributes 0 to the sum, which is why the running total is a SUM over calls,
        never a single call's own count read back (CLAUDE.md section 2 applies to one
        call's own reported figure, not to an accumulator that must start somewhere).

        ``max_out_tokens`` defaults to the two closed questions' own
        :data:`REVIEW_MAX_OUT_TOKENS`; the open discussion passes its own, larger
        :data:`~tbot.llm.daily_review_discussion.MAX_DISCUSSION_OUT_TOKENS` (prose,
        not one short JSON object).

        **Paid fallback (DAILY-REVIEW-GAPS, 9 Nov 2026).** The operator's own
        words, asked directly: "Yes, fall back to paid models when free ones
        fail" -- confirmed, cost accepted ("a few cents a day at most"). When the
        free ``panel`` above answers with zero usable replies for THIS question,
        it is retried, once, against the council's own proven paid three
        (:func:`tbot.llm.council_paid_models.resolve_paid_panel`), through the
        exact same metered path the parameter council's own paid panel already
        uses (:meth:`_post_daily_review_paid`), booking real cost on this
        review's own dedicated ledger (:mod:`tbot.llm.daily_review_paid_spend`),
        never on ``llm.sqlite3`` or on the council's own paid-panel file. Never
        retried when the free panel already returned at least one usable
        answer -- the fallback exists for a silent panel, not a second opinion
        on an answer it already has.

        DAILY-REVIEW-PAID-FALLBACK (17 Nov 2026): an EMPTY ``panel`` (the free pool
        had no model at all tonight) is a silent panel too, so it goes straight to
        the paid fallback, with ``calls`` counting only the paid calls made. A prompt
        that trips :func:`leaks_account_state` is refused before either path and
        nothing is sent."""
        text = redact(prompt, (self.key,) if self.key else ())
        if leaks_account_state(text):
            # DAILY-REVIEW-PAID-FALLBACK (17 Nov 2026): every prompt is public (CLAUDE.md
            # section 3), and this function is now the one door to BOTH the free panel and
            # the paid fallback, so the account-state backstop sits here, once, before
            # either. Refused rather than scrubbed, the choice `leaks_account_state`'s own
            # docstring states for every caller; the matched text is never logged.
            log.warning("daily_review: a %s prompt for %s was refused by the account-state "
                        "leak gate; nothing was sent", question, strategy)
            self._daily_review_leak_refusals.append(f"{strategy}/{question}")
            return [], (0, 0, 0)
        answers: list[tuple[str, str]] = []
        total_in = total_out = 0
        for model in panel:
            call_key = f"daily_review|{strategy}|{question}|{model.model_id}|{day.isoformat()}"
            reply = post_review(self._council_egress, model, text, call_key=call_key,
                                max_out_tokens=max_out_tokens)
            self._council_quota_ledger().record(model.provider, now, tokens=0, spend_usd=0.0)
            total_in += reply.input_tokens or 0
            total_out += reply.output_tokens or 0
            if reply.status == 200 and reply.content:
                answers.append((model.model_id, reply.content))
        calls = len(panel)
        if not answers and self._council_egress is not None:
            for model in council_paid_models.resolve_paid_panel():
                # The attempt number is part of the key: see `_daily_review_attempt`.
                call_key = (f"daily_review_paid|{strategy}|{question}|"
                           f"{model.model_id}|{day.isoformat()}|a{self._daily_review_attempt}")
                status, content, in_tok, out_tok = self._post_daily_review_paid(
                    model, text, call_key, day, max_out_tokens)
                if status == NOT_SENT:
                    # The paid ledger refused it (a ceiling or a backstop): it never left
                    # this process, so it is not a call that was asked, and it is not
                    # counted -- `panel_asked` and the board's call total say what was sent.
                    continue
                calls += 1
                total_in += in_tok or 0
                total_out += out_tok or 0
                if status == 200 and content:
                    answers.append((model.model_id, content))
        return answers, (total_in, total_out, calls)

    def _post_daily_review_paid(self, model: ModelSpec, prompt: str, call_key: str,
                                day: dt.date, max_out_tokens: int
                                ) -> tuple[int, str, int | None, int | None]:
        """One paid call for the daily review's own fallback: reserved before it
        is sent and settled from the real usage the provider reports, against
        this review's own dedicated ledger (:mod:`tbot.llm.
        daily_review_paid_spend`) -- never ``llm.sqlite3`` and never the
        council's own paid-panel file. Mirrors :meth:`_post_council_paid`
        exactly, except it also returns the real ``(prompt_tokens,
        completion_tokens)`` the provider reported, so the daily review's own
        token accounting (the operator's own "keep a track of the tokens")
        covers a paid fallback call the same way it already covers a free one.

        A reservation refused by either dollar ceiling or backstop means this
        call is simply not sent -- ``(NOT_SENT, "", None, None)``, the router's own
        "never left this process" status, so the caller does not count it as a call
        that was asked (the reason is kept for the pass report).
        """
        assert self._council_egress is not None
        now = hours.wall_now()
        ledger = self._daily_review_paid_spend()
        est_prompt_tokens = estimate_tokens(prompt)
        reserved = daily_review_paid_spend.reserve_call(
            ledger, model=model, call_key=call_key, market_date=day.isoformat(),
            requested_at=now, prompt_sha256=hashlib.sha256(prompt.encode(
                "utf-8", "replace")).hexdigest(), prompt_chars=len(prompt),
            est_prompt_tokens=est_prompt_tokens, max_out_tokens=max_out_tokens)
        if not reserved.ok:
            log.warning(
                "daily_review: paid fallback model %s refused by its own spend "
                "ledger (%s: %s)", model.model_id, reserved.refusal, reserved.detail)
            # One line per refusal CODE, with the first detail seen: the detail's own
            # numbers change call to call, and 200 lines saying the same thing say it once.
            self._daily_review_paid_refusals.setdefault(
                str(reserved.refusal), str(reserved.detail))
            return NOT_SENT, "", None, None
        status, content, info = council_client.post_council_metered(
            self._council_egress, model, prompt, call_key=call_key,
            max_out_tokens=max_out_tokens)
        if info is not None:
            daily_review_paid_spend.settle_call(
                ledger, call_key, disposition=info.disposition.value,
                http_status=info.http_status, outcome=info.outcome,
                prompt_tokens=info.prompt_tokens, completion_tokens=info.completion_tokens,
                reported_micro_usd=info.reported_micro_usd,
                served_model=info.served_model, latency_ms=info.latency_ms)
            return status, content, info.prompt_tokens, info.completion_tokens
        daily_review_paid_spend.settle_call(
            ledger, call_key, disposition="RELEASED", http_status=None, outcome="NOT_SENT")
        return status, content, None, None

    # ----------------------------------------------------------------- board
    def _write_board(self, report: PassReport, day: dt.date | None,
                     session: Session | None, drive: DriveState | None) -> None:
        """The heartbeat and the answers, atomically. A failure is recorded, never raised."""
        try:
            rows = self.store.answered_rows(limit=200) if self.store is not None else []
            header_day = day if (session is not None and drive is not None
                                 and drive.readable) else None
            write_board(self.board_path, rows, now=report.at, state=report.state,
                        reason=report.reason or self.last_error,
                        drive_date=header_day,
                        next_ordinal=drive.next_ordinal if header_day and drive else None,
                        record=self.store.record() if self.store is not None else None,
                        counts=(self.store.counts(day) if self.store is not None
                                and day is not None else None))
        except Exception as exc:
            self.last_error = f"board not written: {type(exc).__name__}"
            report.errors.append(self.last_error)
            log.error("the board could not be written", exc_info=True)

    # ----------------------------------------------------------------- serve
    def serve(self, stop: threading.Event, *, interval_s: float | None = None) -> None:
        """Run passes until ``stop`` is set. Returns only when asked to."""
        while not stop.is_set():
            report = self.run_pass()
            wait = interval_s if interval_s is not None else (
                SESSION_INTERVAL_S if report.state == "ARMED" else IDLE_INTERVAL_S)
            stop.wait(wait)

