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
import logging
import os
import stat
import threading
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from pathlib import Path
from typing import TYPE_CHECKING

from tbot.agents.schemas import YesNo
from tbot.compute.timeto import market_date as market_date_of
from tbot.llm import hours
from tbot.llm.breaker import HostBreaker
from tbot.llm.budget import LlmSettings, compute_plan, model_enabled
from tbot.llm.decision import DecisionClient
from tbot.llm.gate import LiveGate, resolve_shadow_key
from tbot.llm.hours import Phase
from tbot.llm.jev_board import BOARD_FILENAME, write_board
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
from tbot.llm.jev_view import (
    JEV_MODEL_ID,
    Kind,
    build_news_state,
    build_request,
    build_tape_state,
    drive_subject,
    news_subject,
)
from tbot.llm.shadow_views import ViewStatus, outcome_of
from tbot.llm.spend import SpendLedger
from tbot.market_calendar import ET, Session, session_for

__all__ = [
    "ASKS_PER_PASS",
    "ENV_FILENAME",
    "KILL_FILENAME",
    "LOCK_FILENAME",
    "NEWS_TRIGGER_CONFIDENCE",
    "PREOPEN_ASK_FROM",
    "PREOPEN_TOP_N",
    "STORE_FILENAME",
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
ENV_FILENAME = "llm.env"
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

DRIVE_MAX_ORDINAL = 8
"""The most views asked for one date; ``opening_drive_max_fires_per_day`` is 8."""

DRIVE_LEAD_MIN = 5.0
"""Ask for a re-fire's view this long before its earliest possible time."""

PLAN_FROM = dt.time(3, 55)
SESSION_INTERVAL_S = 30.0
IDLE_INTERVAL_S = 60.0


# ------------------------------------------------------------------ the secrets
def _parse_env(text: str) -> dict[str, str]:
    """``NAME=value`` lines; ``#`` comments; one layer of matching quotes removed.
    A small reader of its own: no dotenv, no expansion, no environment write."""
    out: dict[str, str] = {}
    for raw in text.splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        name, _, value = line.partition("=")
        name = name.removeprefix("export ").strip()
        value = value.strip()
        if len(value) >= 2 and value[0] == value[-1] and value[0] in "'\"":
            value = value[1:-1]
        if name:
            out[name] = value
    return out


def load_key(path: Path, environ: Mapping[str, str] | None = None
             ) -> tuple[str, tuple[str, ...], str]:
    """``(key, every secret value in the file, problem)``.

    ``key`` is ``''`` with a ``problem`` for: no file, a file that is not mode 0600
    and the user's own, an unreadable file, no ``OPENROUTER_SHADOW_KEY``, or a shadow
    key equal to the bot's own. The file's contents are never returned in a message.
    """
    env = os.environ if environ is None else environ
    try:
        info = os.stat(path)
    except FileNotFoundError:
        return "", (), f"no {path.name}"
    except OSError as exc:
        return "", (), f"{path.name} is not readable ({type(exc).__name__})"
    if not stat.S_ISREG(info.st_mode):
        return "", (), f"{path.name} is not a regular file"
    if info.st_mode & 0o077 or info.st_uid != os.getuid():
        return "", (), f"{path.name} must be mode 600 and owned by this user"
    try:
        values = _parse_env(path.read_text())
    except (OSError, UnicodeDecodeError) as exc:
        return "", (), f"{path.name} is not readable ({type(exc).__name__})"
    secrets = tuple(v for v in values.values() if v)
    key = resolve_shadow_key({**values, "OPENROUTER_API_KEY":
                              str(env.get("OPENROUTER_API_KEY", "") or "")})
    if not key:
        if values.get(KEY_NAME):
            return "", secrets, f"{KEY_NAME} is the bot's own key; refusing to share it"
        return "", secrets, f"no {KEY_NAME} in {path.name}"
    return key, secrets, ""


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
            return ""
        except Exception as exc:               # a start that cannot finish says why
            self.close()                       # whatever opened, and the lock
            return f"could not start: {type(exc).__name__}"

    def close(self) -> None:
        if self.client is not None:
            self.client.close()
            self.client = None
        if self.store is not None:
            self.store.close()
            self.store = None
        if self.spend is not None:
            self.spend.close()
            self.spend = None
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
            elif session is not None:
                drive = read_drive_log(self.drive_log_path, day)
            self._grade(report, now)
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

