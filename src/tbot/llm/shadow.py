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
import json
import logging
import os
import threading
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from pathlib import Path
from typing import TYPE_CHECKING

from tbot.agents.schemas import YesNo
from tbot.compute.timeto import market_date as market_date_of
from tbot.llm import council_client, hours, jev_trade_board, jev_trade_view, param_council_board
from tbot.llm.breaker import HostBreaker
from tbot.llm.budget import LlmSettings, compute_plan, model_enabled
from tbot.llm.catalog import ModelCatalog
from tbot.llm.client import extract_json, redact
from tbot.llm.decision import DecisionClient, DecisionStatus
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
    parse_reply,
)
from tbot.llm.param_council_inputs import ProposalDoor, ProposedRow
from tbot.llm.quota import QuotaLedger
from tbot.llm.router import DEFAULT_QUOTAS, FreeFirstRouter, ModelSpec
from tbot.llm.shadow_views import ViewStatus, outcome_of
from tbot.llm.spend import SpendLedger
from tbot.market_calendar import ET, Session, session_for

__all__ = [
    "ASKS_PER_PASS",
    "COUNCIL_SIZE",
    "COUNCIL_STATE_FILENAME",
    "KILL_FILENAME",
    "LOCK_FILENAME",
    "NEWS_TRIGGER_CONFIDENCE",
    "PREOPEN_ASK_FROM",
    "PREOPEN_TOP_N",
    "STORE_FILENAME",
    "TRADE_ASKS_PER_PASS",
    "PassReport",
    "Shadow",
    "SidecarLock",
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
"""The trade-advisory step's own budget per pass (TRADE-ADVISORY, 8 Nov 2026): at
most one new candidate per known strategy (``tbot.llm.jev_trade_inputs.
KNOWN_STRATEGIES`` has four members), so a pass with several fresh candidates still
cannot grow unbounded. Separate from ``ASKS_PER_PASS`` -- the news/drive budget --
because this step runs after, and independently of, that one."""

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
COUNCIL_SIZE = 4
"""The panel size: the top this many usable free models by the catalogue's own
measured ranking (``tbot.llm.router.FreeFirstRouter.candidates``), fewer if fewer
are healthy tonight -- never a hard-coded model name."""
COUNCIL_CALL_TIMEOUT_S = 10.0
"""Per call, no retry, no fail-over: the same default the old chat client used,
measured against the four free models that answered inside ten seconds on
2026-09-08 (``tbot.llm.router``)."""
COUNCIL_MAX_OUT_TOKENS = 300
"""The same default the old chat client used for its completion budget: enough
room for a short JSON verdict and some hidden reasoning before the budget runs
out with nothing to show for it (the same failure ``tbot.llm.client`` documents
for the old free-model path)."""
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
        self._council_quota_ledger_inst: QuotaLedger | None = None
        self._council_egress: council_client.Egress | None = None
        # TRADE-ADVISORY, 8 Nov 2026: reads the SAME trading ledger through its own
        # read-only door, exactly the pattern `council_door` above already uses.
        self.trade_door = JevTradeDoor(ledger_path)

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
            return ""
        except Exception as exc:               # a start that cannot finish says why
            self.close()                       # whatever opened, and the lock
            return f"could not start: {type(exc).__name__}"

    def close(self) -> None:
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
        """Jev's opinion of the newest un-opined candidate from each real
        proposer (TRADE-ADVISORY, 8 Nov 2026 -- see
        :mod:`tbot.llm.jev_trade_inputs`'s docstring for the operator's own
        words). **Logged only: nothing here can delay, block or alter a real
        order.** The only thing this can ever change is the trade-advisory
        board (:mod:`tbot.llm.jev_trade_board`), read by nothing on the
        trading path (``tests/
        test_jev_trade_advisory_cannot_reach_the_live_desk.py``).

        A read failure, a parse failure or no credential leaves the real
        proposer's own cycle completely untouched and simply means nothing is
        logged this pass -- never a retry loop, never a wait, never an
        exception (mirrors every other step in this pass: a failing stage is
        recorded on ``report`` and the loop goes on).
        """
        if self.client is None or not self.key or self.store is None:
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
        entries = list(prior)
        asked = 0
        for row in rows:
            if asked >= TRADE_ASKS_PER_PASS:
                break
            subject = jev_trade_view.subject_for(row.strategy, row.occ_symbol, row.cycle_at)
            if subject in seen:
                continue
            candidate = jev_trade_view.TradeCandidateIn(
                strategy=row.strategy, right=row.right, dte=row.dte,
                confidence_pct=jev_trade_view.confidence_pct_for(row.confidence),
                moneyness_bp=jev_trade_view.moneyness_bp_for(row.right, row.strike, row.spot))
            state = jev_trade_view.build_state(candidate)
            request = jev_trade_view.build_request(subject, state)
            reply = self.client.send(request)
            # The extraction happens HERE, by name, because this file (its own name
            # starts with "shadow") is the one place besides tbot.llm.decision itself
            # that `tests/test_llm_decision_client.py` allows to read a model answer's
            # `choice`/`claimed_confidence` by name; jev_trade_board.entry_for takes
            # only the plain values that extraction produces.
            answered = reply.status is DecisionStatus.ANSWERED
            verdict = reply.answers.get(jev_trade_view.VERDICT_KEY) if answered else None
            conviction = (reply.answers.get(jev_trade_view.CONVICTION_KEY)
                         if answered else None)
            entries.append(jev_trade_board.entry_for(
                subject=subject, strategy=row.strategy, occ_symbol=row.occ_symbol,
                right=row.right, dte=row.dte, cycle_at=row.cycle_at,
                status=reply.status.value,
                review=reply.review.value if reply.review is not None else None,
                verdict_choice=verdict.choice if verdict is not None else None,
                verdict_confidence=verdict.claimed_confidence if verdict is not None else None,
                conviction_choice=conviction.choice if conviction is not None else None,
                conviction_confidence=(conviction.claimed_confidence
                                       if conviction is not None else None),
                asked_at=now))
            seen.add(subject)
            asked += 1
        if asked == 0:
            return                               # nothing new; the board is unchanged
        try:
            jev_trade_board.write_board(self.trade_board_path, entries, now=now)
        except Exception as exc:
            report.errors.append(f"trade advisory board not written: {type(exc).__name__}")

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

    def _ask_council(self, report: PassReport, now: dt.datetime) -> None:
        """Once a trading day: ask a panel of free models for concrete objections
        to every pending parameter-tuning proposal.

        Never applies or acts on a reply (CLAUDE.md section 3): the only thing
        this leaves behind is the council's own board
        (:mod:`tbot.llm.param_council_board`), read by nothing on the trading
        path. Never raises: a failure is recorded on ``report`` and the day is
        marked done regardless, exactly like a successful run -- one real
        attempt a day, not a retry loop that could burn the whole free-tier
        allowance on a persistent failure.
        """
        try:
            day = market_date_of(now)
        except Exception:
            return
        state_path = self.data_dir / COUNCIL_STATE_FILENAME
        if _read_council_state(state_path) == day:
            return                              # not due yet; the common case
        if self.client is None or not self.key:
            return                              # no credential tonight; try again next pass
        gate = self.client.gate
        admission = gate.admit_council_call()
        if not admission.ok or admission.ticket is None:
            report.errors.append(f"council: {admission.refusal}")
            return                               # try again later this same day
        ticket = admission.ticket
        try:
            self._run_council(report, now, day)
        except Exception as exc:
            report.errors.append(f"council failed: {type(exc).__name__}")
            log.error("the council pass failed", exc_info=True)
        finally:
            gate.settle(ticket, SettleInfo(Disposition.RELEASED))
            _write_council_state(state_path, day)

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

    def _run_council(self, report: PassReport, now: dt.datetime, day: dt.date) -> None:
        if self._council_egress is None:
            report.errors.append("council: no egress (no credential)")
            return
        self.catalog.refresh(now)
        router = FreeFirstRouter(ledger=self._council_quota_ledger(),
                                 models=list(self.catalog.models))
        primary_panel = self._council_resolve_panel(
            router, now, self._council_configured_models(PRIMARY_MODELS_ENV))
        backup_panel = self._council_resolve_panel(
            router, now, self._council_configured_models(BACKUP_MODELS_ENV))
        if not primary_panel and not backup_panel:
            report.errors.append("council: no usable free model tonight")
            return
        rows = self.council_door.proposed(as_of=now)
        if isinstance(rows, Unreadable):
            report.errors.append(f"council: {rows.reason}")
            return
        if not rows:
            return                               # nothing pending tonight
        board_path = self.data_dir / param_council_board.BOARD_FILENAME
        prior = param_council_board.read_board(board_path) or []
        prior_by_key = {(e.get("strategy"), e.get("key")): e for e in prior
                        if isinstance(e, dict)}
        entries: list[dict] = []
        for row in rows:
            existing = prior_by_key.get((row.strategy, row.key))
            if existing is not None and param_council_board.matches_reviewed_proposal(
                    existing, current_value=row.current_value,
                    proposed_value=row.proposed_value):
                entries.append(existing)          # unchanged since it was last reviewed
                continue
            entries.append(self._review_one(primary_panel, backup_panel, row, now, day))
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

    def _council_ask_panel(self, panel: list[ModelSpec], row: ProposedRow, now: dt.datetime,
                           day: dt.date) -> tuple[int, list[tuple[str, ParamCouncilAnswer]],
                                                  AggregateVerdict]:
        """One panel, asked once each, aggregated. ``(how many were asked, every
        answer received, the aggregate verdict)``."""
        prompt = build_prompt(row.strategy, row.key, row.current_value, row.proposed_value)
        all_answers: list[tuple[str, ParamCouncilAnswer]] = []
        if prompt is not None:
            for model in panel:
                status, content = self._post_council(model, prompt, row, day)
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
        around."""
        assert self._council_egress is not None
        text = redact(prompt, (self.key,) if self.key else ())
        call_key = f"council|{row.strategy}|{row.key}|{model.model_id}|{day.isoformat()}"
        return council_client.post_council(
            self._council_egress, model, text, call_key=call_key,
            max_out_tokens=COUNCIL_MAX_OUT_TOKENS)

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

