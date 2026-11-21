"""The bot's own cadence, and the hours in which it was not running.

**The mistake this module exists for.** Six of the last twelve trading sessions
to 16 Oct 2026 (2, 6, 9, 12, 15 and 16 Oct) were effectively lost because the
host Mac slept with its lid shut. In ``logs/tbot.err.log`` the 60-second cycle
ran 388-389 times on a healthy day and 5, 6, 6, 20, 104 and 5 times on the lost
ones. The machine woke for 45 seconds once an hour and the bot ran a cycle in
most of those wakes; each cycle refreshes the heartbeat, so ``/api/status`` read
``live: true`` for about three minutes after every one, over a session in which
the loop had run five times. ``caffeinate -dim`` does not touch the lid. The
operator learned two days later by counting log lines. That is CLAUDE.md 7
("a dashboard that looks fine while the feed is dead is worse than one that is
obviously broken") and CLAUDE.md 6 ("supervise for silence, not only for
exceptions") in one incident.

**What already existed (OPS-D1), and what this adds.** ``tbot.ops.hostclock``
measures wall-clock minus monotonic time inside a cycle and between two cycle
starts, refuses to send an order on a cycle that slept, and forces a reconcile
with the venue after a wake. It writes to the log, the cycle record and the
``rejection`` table. It raises no banner, no status field, no ladder impairment
and no degraded window, and it cannot see a stall in which the monotonic clock
kept running. This module builds on it (it reuses ``hidden_seconds`` and the same
``(wall, monotonic)`` clock pair) and adds the four things it lacked: a measure of
the loop's own cadence in session time, a state the page and the ladder read, a
recorded degraded window, and a poll thread that notices a wake within seconds so
the first cycle starts at once inside a 45-second dark wake.

**What it is not.** It does not prevent the machine sleeping. Nothing in software
overrides a closed lid. The remedy is the operator's. It cannot alert while the
host is asleep either: every detector here runs on the machine that was asleep, and
only an off-host dead-man's switch could (an operator decision, not built). It
places nothing, sizes nothing, prices nothing, writes no host setting and spawns no
``caffeinate``. The one thing it feeds the trading path is the status of a single
registry row (:class:`tbot.ops.health.CadenceSource`); the ladder's own rules decide
what that means for an entry.

**The clocks, said plainly.** ``time.monotonic()`` on macOS does not advance while
the machine sleeps. The watchdog, the loop's ``Event.wait`` and every per-cycle
budget run on it, so to them a 42-hour sleep is zero seconds long. This module
judges on the wall clock, and on the difference between the two where the cause
matters (:class:`WakeWatcher`).

The classes of a gap, in session seconds (the exchange calendar, never a list of
dates), against thresholds measured on the record::

    ok     <= 90 s    (1.5 periods)   within healthy jitter
    late   >  90 s                    warn: the page says so, the ladder reads the
                                      host_cadence source degraded (half size)
    act    >= 120 s   (2 periods)     the ladder reads it dead: no new entries
    asleep >= 180 s   (3 periods)     "slept between cycles" -- the same line the
                                      OPS-D1 between-cycle wake uses

The page shows ``ok``, ``late`` (both ``late`` and ``act``, with ``entries_blocked``
saying which), ``asleep`` and ``outside_session`` (the exchange is shut: nothing is
judged). Two readings share the arithmetic and answer different questions:

* the **ladder** (:meth:`CadenceMonitor.ladder_state`) is the class of the one gap
  this cycle's start closed. It is fixed when the cycle begins, so a slow ingest
  later in the same cycle cannot move it, and the next on-time cycle reads ``ok``
  and the ladder's own two-confirmation upgrade does the rest.
* the **page** (:meth:`CadenceMonitor.snapshot`) is the class of the gap open
  *now* (the last cycle's age, which keeps growing while the loop is silent and is
  therefore the only reading that can say "stalled" to a page served by a process
  whose loop is not turning) joined with the gap the loop most recently closed,
  held for :data:`RECOVERY_CYCLES` on-time cycles so the first paint after a wake
  never reads as healthy.

Writer: ``Application._observe_cadence`` once per cycle on the loop thread, the
instant after ``Engine.begin_cycle`` and before ``Engine.tick``; the poll thread
(:class:`WakeWatcher`) is a second writer of one fact, the last wake. Readers: the
capability ladder, ``/api/status`` ``cadence``, the dashboard's global strip, the
``session_gap`` WARNING and the degraded windows the shadow record excludes
(``storage.host_gap``). Across a restart the instants are memory and the last one is
also on disk, so the first cycle after a long wall-clock gap is a recorded gap; see
``docs/host-cadence.md``.

Standard library plus the exchange calendar, on purpose: this is read by the ladder
every cycle and by the page every few seconds, and must not be able to fail because
something else did. Every public function is total.
"""

from __future__ import annotations

import contextlib
import dataclasses
import datetime as dt
import logging
import math
import os
import re
import shutil
import subprocess
import threading
from collections import deque
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from functools import lru_cache

from tbot.market_calendar import ET, Session, market_seconds_between, session_for

log = logging.getLogger(__name__)

__all__ = [
    "ACT",
    "ACT_FACTOR_DEFAULT",
    "ACT_FACTOR_KEY",
    "ASLEEP",
    "ASLEEP_S_DEFAULT",
    "ASLEEP_S_KEY",
    "COLD_START_GRACE_S",
    "GAP_NOTICE_S",
    "HOST_CADENCE_SOURCE_NAME",
    "LATE",
    "LATE_FACTOR_DEFAULT",
    "LATE_FACTOR_KEY",
    "OK",
    "OUTSIDE",
    "RECOVERY_CYCLES",
    "UNKNOWN",
    "WINDOW_S",
    "CadenceMonitor",
    "CadenceSnapshot",
    "Gap",
    "PowerReader",
    "PowerState",
    "Thresholds",
    "WakeSeen",
    "WakeWatcher",
    "classify",
    "page_state",
    "parse_ioreg_clamshell",
    "parse_pmset_batt",
    "run_ioreg",
    "run_pmset",
    "span_text",
    "thresholds",
]

HOST_CADENCE_SOURCE_NAME = "host_cadence"
"""The pseudo-source's name in the registry, on ``/api/health`` and in
``source_health``. Critical: a loop that is not turning is the one failure every
other source's freshness check is blind to, because they are only judged when a
cycle runs."""

OK, LATE, ACT, ASLEEP = "ok", "late", "act", "asleep"
OUTSIDE, UNKNOWN = "outside_session", "unknown"
_RANK = {OK: 0, LATE: 1, ACT: 2, ASLEEP: 3}

LATE_FACTOR_KEY = "cadence_late_factor"
ACT_FACTOR_KEY = "cadence_act_factor"
ASLEEP_S_KEY = "cadence_asleep_s"

LATE_FACTOR_DEFAULT = 1.5
ACT_FACTOR_DEFAULT = 2.0
ASLEEP_S_DEFAULT = 180.0
LATE_FACTOR_RANGE = (1.5, 10.0)
ACT_FACTOR_RANGE = (1.5, 10.0)
ASLEEP_S_RANGE = (120.0, 3_600.0)
"""The three thresholds, from the record and not from taste (CLAUDE.md 2: the
90th percentile, never the median).

MEASURED, read-only, from ``logs/tbot.err.log`` and the 16 Oct cadence audit
(``docs/audit/research/cadence-audit-2026-10-16.md``, 5a): on healthy sessions
since 21 Sep, 5,425 in-session start-to-start gaps have p50 60 s, p99 61 s, p99.9
63.6 s and a **maximum of 72 s** (1.2 periods), with zero gaps over 90, 120 or
180 s. Before 21 Sep (a previous ingest budget) 7 of 8,910 gaps exceeded 90 s, so
the warn line does not go lower. So: **warn at 90 s** (1.5 periods, ``late``),
**act at 120 s** (2 periods, the ladder stops entries) and **call it asleep at
180 s** (3 periods, the same line as the OPS-D1 between-cycle wake). Each has more
than 1.25x headroom over the worst healthy gap and fires on the second missed
beat at the latest. The two factors scale with ``cycle_seconds``; the asleep line
is raised to at least one period past the act line when the cadence is slow (see
:func:`thresholds`), so the classes can never overlap or invert.

Bounded 1.5 to 10 periods and 120 to 3,600 s: below 1.5 an ordinary slow cycle
would raise the guard and an operator would learn to ignore it; above those the
guard would not speak before the session is gone.
"""

WINDOW_S = 1_800.0
"""The window the page's ``cycles_last_30m`` and ``longest_gap_s`` describe."""

RECOVERY_CYCLES = 3
"""On-time cycles after a closed gap before the page reads ``ok`` again.

The ladder's upgrade needs two confirming evaluations after the cycle that moved
it down, so it is back at L4 on the third cycle (the gap-closing cycle, then two
more). The page holds one beat longer than that rather than a beat shorter: a
header that said ``live`` while the desk was still refusing entries would be the
dashboard reading healthier than the desk is.
"""

COLD_START_GRACE_S = 600.0
"""How long a process that has run no cycle at all may be silent before the page
calls it asleep. The first cycle is the slow one (every feed is fetched cold, and
``build`` has just run), so the threshold for "no cycle yet" is not the steady-state
one."""

GAP_NOTICE_S = 24 * 3600.0
"""How long the host's last wake stays on the page as a record (``last_wake``).

It no longer governs the missed-cycles notice (N1, 20 Nov 2026). A closed gap is a
fact about the session it happened in, so its notice follows the exchange calendar
and the Eastern date, never an age: see :func:`_gap_view`. It is shown, undated,
for the rest of the day it closed on; shown with its date until 30 minutes after
the next session opens (or for as long as no session has run); then it is history
(``host_gap`` keeps it). On 19 Nov the 24-hour age showed 18 Nov's gap, with times
only, on top of the session it did not belong to."""

_MAX_GAP_DAYS = 10
"""``market_seconds_between`` returns the plain wall clock past ten days, which
would turn a long absence into a session's worth of "gap". A silence that long is
a process that was not installed, not a session the bot lost."""

_KEEP_CYCLES = 256
_KEEP_GAPS = 64

_said: set[str] = set()


def _say_once(key: str, message: str) -> None:
    """ERROR once per process per reason: an unreadable calendar must not be
    silent and must not be said every cycle either."""
    if key in _said:
        return
    _said.add(key)
    log.error("cadence guard: %s", message)


# ------------------------------------------------------------------ thresholds
@dataclass(frozen=True, slots=True)
class Thresholds:
    """The numbers every judgement here is made against, in seconds."""

    period_s: float
    late_after_s: float
    act_after_s: float
    asleep_after_s: float

    def as_json(self) -> dict[str, float]:
        return {"cycle_period_s": self.period_s, "late_after_s": self.late_after_s,
                "act_after_s": self.act_after_s, "asleep_after_s": self.asleep_after_s}


def _number(raw: object, default: float, lo: float, hi: float) -> float:
    """``raw`` as a float inside ``[lo, hi]``, else ``default``. Never raises.

    A bool, a non-number, NaN, infinity or a value outside the range falls back
    to the default: the settings table and the environment loader refuse such a
    value before it gets here, and this is the last line for a hand-built
    config. A limit that a typo can switch off is not a limit.
    """
    if isinstance(raw, bool) or not isinstance(raw, (int, float)):
        return default
    value = float(raw)
    if not math.isfinite(value) or not lo <= value <= hi:
        return default
    return value


def thresholds(config: Mapping[str, object] | None) -> Thresholds:
    """The period and the three lines for ``config``. Never raises.

    ``late_after_s`` and ``act_after_s`` are factors of the period; the act line
    is never below the late line, and ``asleep_after_s`` is ``cadence_asleep_s``
    raised to at least one period past the act line (at a 300 s period 2 periods is
    already 600 s, and a 180 s "asleep" would sit inside "late").
    """
    cfg: Mapping[str, object] = config if isinstance(config, Mapping) else {}
    period = _number(cfg.get("cycle_seconds"), 60.0, 1.0, 86_400.0)
    late = _number(cfg.get(LATE_FACTOR_KEY), LATE_FACTOR_DEFAULT,
                   *LATE_FACTOR_RANGE) * period
    act = max(late, _number(cfg.get(ACT_FACTOR_KEY), ACT_FACTOR_DEFAULT,
                            *ACT_FACTOR_RANGE) * period)
    asleep = max(_number(cfg.get(ASLEEP_S_KEY), ASLEEP_S_DEFAULT, *ASLEEP_S_RANGE),
                 act + period)
    return Thresholds(period_s=period, late_after_s=late, act_after_s=act,
                      asleep_after_s=asleep)


def classify(in_session_gap_s: float | None, th: Thresholds) -> str:
    """The class a gap of this many in-session seconds is.

    ``ok`` up to and including ``late_after_s`` ("within 1.5 periods"); ``late``
    over it; ``act`` at ``act_after_s`` or more; ``asleep`` at ``asleep_after_s`` or
    more. ``None`` and anything that is not a finite number read as ``ok``: an
    unmeasured gap is not evidence of one, and the caller says separately when it
    could not measure.
    """
    if (in_session_gap_s is None or isinstance(in_session_gap_s, bool)
            or not math.isfinite(in_session_gap_s)):
        return OK
    if in_session_gap_s >= th.asleep_after_s:
        return ASLEEP
    if in_session_gap_s >= th.act_after_s:
        return ACT
    if in_session_gap_s > th.late_after_s:
        return LATE
    return OK


def page_state(klass: str) -> str:
    """The state the page shows for a class: ``act`` is a ``late`` that also stops
    entries, and ``entries_blocked`` says so beside it."""
    return LATE if klass == ACT else klass


def span_text(seconds: float) -> str:
    """A duration in the words the banner uses: ``41 minutes``, ``90 seconds``."""
    try:
        s = max(0, round(float(seconds)))
    except (TypeError, ValueError, OverflowError):
        return "an unknown time"
    if s < 120:
        return f"{s} seconds"
    m = s // 60
    if m < 120:
        return f"{m} minutes"
    h, rem = divmod(m, 60)
    return f"{h} h {rem:02d} min"


def _et(when: dt.datetime) -> str:
    return when.astimezone(ET).strftime("%H:%M")


_WEEKDAYS = ("Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun")
_MONTHS = ("Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec")


def _day_text(day: dt.date) -> str:
    """``Wed 18 Nov``. Fixed English names and ``day.day`` (no zero padding): never
    ``strftime``, whose names follow the locale and whose ``%d`` pads."""
    return f"{_WEEKDAYS[day.weekday()]} {day.day} {_MONTHS[day.month - 1]}"


def _market_day(when: dt.datetime) -> dt.date:
    """The Eastern market date of an instant: never the UTC date (at 21:34 ET the UTC
    date is already tomorrow). The same one line as ``tbot.compute.timeto.market_date``,
    kept here because this module may import only the exchange calendar and the host
    clock (``test_the_guards_own_modules_import_no_decision_module``); a test pins that
    the two agree."""
    if when.tzinfo is None:
        raise ValueError("timestamp must be timezone-aware")
    return when.astimezone(ET).date()


def _et_dated(when: dt.datetime) -> str:
    """``Wed 18 Nov 15:58``: for a gap whose two ends fall on different Eastern days."""
    local = when.astimezone(ET)
    return f"{_day_text(local.date())} {local.strftime('%H:%M')}"


def _utc_iso(when: dt.datetime) -> str:
    return when.astimezone(dt.UTC).isoformat()


# ----------------------------------------------------------------------- power
@dataclass(frozen=True, slots=True)
class PowerState:
    """Where the host's power comes from, and whether its lid is shut.

    ``unknown`` is its own answer for each field: a Mac whose ``pmset`` is absent
    or slow, or a desktop with no clamshell, is not "on AC with the lid open".
    """

    state: str                       # "ac" | "battery" | "unknown"
    charge_pct: int | None = None
    detail: str = ""
    read_at: dt.datetime | None = None
    lid: str = "unknown"             # "open" | "closed" | "unknown"

    def as_json(self) -> dict[str, object]:
        return {"state": self.state, "charge_pct": self.charge_pct,
                "detail": self.detail, "lid": self.lid,
                "read_at": None if self.read_at is None else _utc_iso(self.read_at)}

    @property
    def on_battery(self) -> bool:
        return self.state == "battery"


_UNKNOWN_POWER = PowerState("unknown", None, "not read yet")


def parse_pmset_batt(text: str | None, *, at: dt.datetime | None = None) -> PowerState:
    """``pmset -g batt`` as a :class:`PowerState`. Never raises.

    The first line names the source: ``Now drawing from 'AC Power'`` or
    ``'Battery Power'`` (or ``'UPS Power'``, read as AC: a machine on a UPS is not
    one a closed lid sleeps on battery). The battery line carries the charge and
    whether it is charging. A desktop prints the first line only, so a missing
    charge is ``None`` and never 0 -- unknown is not zero. Anything that names
    neither source is ``unknown``.
    """
    if not text or not isinstance(text, str):
        return PowerState("unknown", None, "pmset gave no output", at)
    low = text.lower()
    if "battery power" in low:
        state = "battery"
    elif "ac power" in low or "ups power" in low:
        state = "ac"
    else:
        return PowerState("unknown", None, "pmset output not understood", at)
    charge = None
    m = re.search(r"(\d{1,3})\s*%", text)
    if m:
        value = int(m.group(1))
        charge = value if 0 <= value <= 100 else None
    detail = ""
    for word in ("discharging", "finishing charge", "not charging", "charging",
                 "charged"):
        if word in low:
            detail = word
            break
    return PowerState(state, charge, detail, at)


def parse_ioreg_clamshell(text: str | None) -> str:
    """``ioreg -r -k AppleClamshellState -d1`` as ``open``, ``closed`` or
    ``unknown``. Never raises.

    ``"AppleClamshellState" = Yes`` is a closed lid, ``No`` an open one. Any other
    output -- a desktop with no clamshell, an empty reply, a format change -- is
    ``unknown`` and never ``open``: reading what could not be read as the
    comfortable answer is the optimistic default CLAUDE.md 2 forbids.
    """
    if not text or not isinstance(text, str):
        return "unknown"
    m = re.search(r'"AppleClamshellState"\s*=\s*(Yes|No)\b', text)
    if m is None:
        return "unknown"
    return "closed" if m.group(1) == "Yes" else "open"


def _run_readonly(argv: list[str], timeout_s: float) -> str | None:
    """Run one read-only command with a timeout and return its stdout, or ``None``
    for a missing binary, a timeout, a non-zero exit or anything else. Never raises."""
    try:
        proc = subprocess.run(argv, capture_output=True, text=True,
                              timeout=timeout_s, check=False,
                              stdin=subprocess.DEVNULL)
    except (subprocess.TimeoutExpired, OSError, ValueError):
        return None
    except Exception:                                   # nothing may reach a cycle
        return None
    return proc.stdout if proc.returncode == 0 else None


def _binary(name: str) -> str | None:
    path = f"/usr/bin/{name}" if name == "pmset" else f"/usr/sbin/{name}"
    return path if os.path.exists(path) else shutil.which(name)


def run_pmset(timeout_s: float = 2.0) -> str | None:
    """``pmset -g batt``: read-only, 2 s timeout, ``None`` on any failure.

    The caller reads ``None`` as ``unknown``. It writes no host setting and spawns
    no ``caffeinate``; it runs on :class:`PowerReader`'s background thread and never
    on the cycle.
    """
    exe = _binary("pmset")
    return None if exe is None else _run_readonly([exe, "-g", "batt"], timeout_s)


def run_ioreg(timeout_s: float = 2.0) -> str | None:
    """``ioreg -r -k AppleClamshellState -d1``: the lid, read-only, 2 s timeout,
    ``None`` on any failure. Same rules as :func:`run_pmset`."""
    exe = _binary("ioreg")
    return None if exe is None else _run_readonly(
        [exe, "-r", "-k", "AppleClamshellState", "-d1"], timeout_s)


def _utcnow() -> dt.datetime:
    return dt.datetime.now(dt.UTC)


class PowerReader:
    """The power state and the lid, cached, refreshed off the hot path.

    :meth:`read` never blocks and never raises: it returns the cache and, when the
    cache is older than ``every_s`` (five minutes) and no refresh is in flight,
    starts one on a daemon thread. The first read therefore answers ``unknown`` and
    the next one (a cycle or a page poll later) the real state. :meth:`invalidate`
    makes the next read refresh at once -- the poll thread calls it after every
    detected wake, which is when the lid and the charger are most worth knowing.

    The wall clock ages the cache, not the monotonic one: monotonic time does not
    advance while the machine sleeps, so a cache aged on it would still be "fresh"
    after a night on a battery that became AC.

    The two runners are the only things that can touch the host and both are
    injectable, so a test never spawns a process; by default they are
    :func:`run_pmset` and :func:`run_ioreg`, looked up at call time.
    """

    def __init__(self, runner: Callable[[], str | None] | None = None, *,
                 lid_runner: Callable[[], str | None] | None = None,
                 every_s: float = 300.0, clock: Callable[[], dt.datetime] = _utcnow
                 ) -> None:
        self._runner = runner
        self._lid_runner = lid_runner
        self.every_s = float(every_s)
        self._clock = clock
        self._lock = threading.Lock()
        self._state = _UNKNOWN_POWER
        self._started_at: dt.datetime | None = None
        self._inflight = False

    def _run(self) -> PowerState:
        now = self._clock()
        try:
            text = (self._runner or run_pmset)()
        except Exception:
            text = None
        try:
            lid_text = (self._lid_runner or run_ioreg)()
        except Exception:
            lid_text = None
        lid = parse_ioreg_clamshell(lid_text)
        if text is None:
            return PowerState("unknown", None, "pmset is absent or did not answer",
                              now, lid)
        return dataclasses.replace(parse_pmset_batt(text, at=now), lid=lid)

    def _refresh_thread(self) -> None:
        try:
            state = self._run()
        except Exception:
            state = PowerState("unknown", None, "the power read failed", self._clock())
        with self._lock:
            self._state = state
            self._inflight = False

    def refresh_now(self) -> PowerState:
        """Read it synchronously, once (the boot's read). Bounded by the runners'
        timeouts. Never raises."""
        with self._lock:
            if self._inflight:
                return self._state
            self._inflight = True
            self._started_at = self._clock()
        self._refresh_thread()
        with self._lock:
            return self._state

    def invalidate(self) -> None:
        """Make the next :meth:`read` refresh, whatever the cache's age."""
        with self._lock:
            self._started_at = None

    def read(self) -> PowerState:
        """The cached state; schedules a refresh when it is old. Never blocks."""
        try:
            now = self._clock()
            with self._lock:
                due = (not self._inflight and (
                    self._started_at is None
                    or (now - self._started_at).total_seconds() >= self.every_s
                    or now < self._started_at))
                state = self._state
                if due:
                    self._inflight = True
                    self._started_at = now
            if due:
                threading.Thread(target=self._refresh_thread, daemon=True,
                                 name="tbot-power").start()
            return state
        except Exception:
            return _UNKNOWN_POWER


# ------------------------------------------------------------------------ wake
@dataclass(frozen=True, slots=True)
class WakeSeen:
    """The host was asleep: the wall clock ran ``hidden_s`` ahead of the monotonic."""

    at: dt.datetime
    hidden_s: float


class WakeWatcher:
    """A short poll of wall-minus-monotonic that notices a wake within seconds.

    The loop's own wait is ``Event.wait`` on the monotonic clock, which does not
    advance while the host sleeps. A 45-second dark wake therefore spends most of
    its life finishing the wait the loop went to sleep in, and the cycle that would
    have run has seconds left. This thread reads both clocks every ``poll_s``
    (5 s); the first poll after a wake sees the whole sleep as hidden time (about
    3,600 s after a dark wake, against a healthy reading of under a second) and
    calls ``on_wake``, which the application uses to cut the wait short so the cycle
    starts at once. It also tells the monitor, so the session gap can say the host
    slept and for how long.

    **It decides nothing and sends nothing.** :meth:`poll_once` is a pure
    comparison of two readings against the previous two and never raises; the
    thread is a daemon and ends when ``should_stop`` is true or :meth:`stop` is
    called. The threshold is the existing ``host_sleep_gap_s`` (20 s): the same
    definition of "the host slept" everywhere.
    """

    def __init__(self, clock: Callable[[], tuple[dt.datetime, float]], *,
                 threshold_s: float, poll_s: float = 5.0,
                 on_wake: Callable[[WakeSeen], None] | None = None,
                 should_stop: Callable[[], bool] | None = None) -> None:
        self._clock = clock
        self.threshold_s = float(threshold_s)
        self.poll_s = float(poll_s)
        self._on_wake = on_wake
        self._should_stop = should_stop
        self._halt = threading.Event()
        self._thread: threading.Thread | None = None
        self._prev: tuple[dt.datetime, float] | None = None

    def poll_once(self) -> WakeSeen | None:
        """Compare the clocks with the previous poll's. Never raises."""
        from tbot.ops.hostclock import hidden_seconds
        try:
            wall, mono = self._clock()
            prev, self._prev = self._prev, (wall, mono)
            if prev is None:
                return None
            hidden = hidden_seconds(prev[0], prev[1], wall, mono)
            if hidden <= self.threshold_s:
                return None
            seen = WakeSeen(at=wall.astimezone(dt.UTC), hidden_s=hidden)
        except Exception as exc:
            _say_once("wake-poll", f"the wake poll could not read the clocks "
                      f"({type(exc).__name__}); wakes are not noticed until it can")
            return None
        if self._on_wake is not None:
            try:
                self._on_wake(seen)
            except Exception:
                log.exception("the wake handler failed; the poll goes on")
        return seen

    def _run(self) -> None:
        self.poll_once()                       # the baseline reading
        while not self._halt.wait(self.poll_s):
            if self._should_stop is not None and self._should_stop():
                return
            self.poll_once()

    def start(self) -> None:
        """Start the daemon thread once; a second call while it lives is a no-op."""
        if self._thread is not None and self._thread.is_alive():
            return
        self._halt.clear()
        self._thread = threading.Thread(target=self._run, daemon=True,
                                        name="tbot-wake-watch")
        self._thread.start()

    def stop(self) -> None:
        self._halt.set()

    @property
    def alive(self) -> bool:
        return self._thread is not None and self._thread.is_alive()


# ------------------------------------------------------------------------- gaps
@dataclass(frozen=True, slots=True)
class Gap:
    """A stretch of the session in which no cycle began, closed by one that did."""

    start: dt.datetime          # the last cycle before it (UTC)
    end: dt.datetime            # the cycle that closed it (UTC)
    wall_s: float               # end - start
    in_session_s: float         # the part of it inside a regular session
    state: str                  # LATE, ACT or ASLEEP
    after_restart: bool = False  # the previous cycle was read from disk
    slept_s: float | None = None  # the wake poll's hidden time, when it saw one in the gap

    @property
    def entries_blocked(self) -> bool:
        """The ladder refused new entries on the cycle that closed this gap."""
        return self.state in (ACT, ASLEEP)

    def message(self, dated: bool = False) -> str:
        """The sentence the WARNING, the page and the record all use.

        ``dated`` is for a gap whose two ends fall on different Eastern days (a stall
        across the close): "from 15:58 to 09:31" would read as one afternoon, so each
        end then carries its day. Every other caller keeps the times-only form.
        """
        cause = (" (this process had just started; the last cycle on disk was the "
                 "previous process's)" if self.after_restart else "")
        slept = ("" if self.slept_s is None else
                 f" (the host slept: its wall clock ran {span_text(self.slept_s)} "
                 f"ahead of its monotonic clock)")
        ends = (f"{_et_dated(self.start)} to {_et_dated(self.end)}" if dated
                else f"{_et(self.start)} to {_et(self.end)}")
        return (f"no cycle began from {ends} ET "
                f"({span_text(self.in_session_s)} of the session){cause}{slept}")


@dataclass(frozen=True, slots=True)
class CadenceSnapshot:
    """What the page is told. Built by :meth:`CadenceMonitor.snapshot`."""

    state: str
    in_session: bool
    cycles_last_30m: int
    expected: int
    longest_gap_s: float | None
    last_cycle_age_s: float | None
    since: dt.datetime | None
    thresholds: Thresholds
    entries_blocked: bool
    message: str
    power: PowerState
    last_gap: dict | None
    last_wake: dict | None
    at: dt.datetime

    def as_json(self) -> dict[str, object]:
        return {
            "state": self.state,
            "in_session": self.in_session,
            "cycles_last_30m": self.cycles_last_30m,
            "expected": self.expected,
            "longest_gap_s": self.longest_gap_s,
            "last_cycle_age_s": self.last_cycle_age_s,
            "since": None if self.since is None else _utc_iso(self.since),
            **self.thresholds.as_json(),
            "entries_blocked": self.entries_blocked,
            "message": self.message,
            "power": self.power.as_json(),
            "last_gap": self.last_gap,
            "last_wake": self.last_wake,
            "as_of": _utc_iso(self.at),
        }


@dataclass(slots=True)
class _Cycle:
    wall: dt.datetime
    gap_s: float | None         # in-session seconds since the previous cycle
    in_session: bool


# ------------------------------------------------------------------ gap notice
@dataclass(frozen=True, slots=True)
class GapView:
    """How the page words one closed gap (N1): its Eastern date, whether that is today,
    the day words a notice from an earlier day starts with, and whether its two ends
    need their own dates."""

    day: dt.date | None         # the Eastern market date of the cycle that closed it
    is_today: bool | None       # None: the reading could not be dated (PG-P11)
    day_words: str | None       # "yesterday, Wed 18 Nov", "Fri 13 Nov" or None
    dated: bool                 # start and end fall on different Eastern days


@lru_cache(maxsize=32)
def _previous_session_date(today: dt.date) -> dt.date | None:
    """The last trading session before ``today``, read from the exchange calendar
    (never "the previous weekday": Thanksgiving, Good Friday, 3 Jul 2026). ``None``
    when none falls inside ``_MAX_GAP_DAYS``. Raises when the calendar cannot answer,
    and a raise is not cached."""
    for back in range(1, _MAX_GAP_DAYS + 1):
        day = today - dt.timedelta(days=back)
        if session_for(day) is not None:
            return day
    return None


def _gap_view(g: Gap, at: dt.datetime, sess: Session | None) -> GapView | None:
    """Whether the page still shows ``g`` as of ``at``, and in what words. Total.

    Date and calendar, never an age (N1, 20 Nov 2026). ``day`` is the Eastern date of
    the cycle that closed the gap and ``today`` that of ``at``, both through
    ``_market_day``: the UTC date is already tomorrow from 19:00 or 20:00 ET.

    * a reading that cannot be dated at all (a naive ``at``, a gap stamp with no zone):
      shown, undated, with ``is_today`` and, for a stamp with no zone, ``day`` left ``None``.
      Unknown is not "an earlier day" and not a date guessed from the host's zone (PG-P11).
    * ``day >= today`` (a later date is clock skew: show it): shown, undated.
    * ``day < today``: shown, dated, while no trading session has run since ``day``, up
      to 30 minutes (``WINDOW_S``, the page's own window) after today's open; for as long
      as today has no session it stays; otherwise it is history and ``host_gap`` keeps it.

    ``sess`` is today's session, or ``None``. An unreadable calendar shows the notice and
    says so once: a gap is never hidden because the calendar failed.
    """
    try:
        today = _market_day(at)
        day = _market_day(g.end)
        dated = _market_day(g.start) != day
        if day >= today:
            return GapView(day=day, is_today=True, day_words=None, dated=dated)
        words = None
        if not dated:
            words = ("yesterday, " if day == today - dt.timedelta(days=1) else "") + _day_text(day)
        view = GapView(day=day, is_today=False, day_words=words, dated=dated)
        try:
            previous = _previous_session_date(today)
        except Exception as exc:
            _say_once("gap-notice", f"the exchange calendar could not say which session "
                      f"came before {today} ({type(exc).__name__}); the missed-cycles "
                      f"notice is shown whatever its age")
            return view
        if previous is not None and previous > day:
            return None                              # a whole session has run since
        if sess is not None and at >= sess.open + dt.timedelta(seconds=WINDOW_S):
            return None                              # today's session has run on time
        return view
    except Exception as exc:
        _say_once("gap-notice", f"the missed-cycles notice could not be dated "
                  f"({type(exc).__name__}); it is shown as it is")
        # Total, and honest: the gap's own date only when its stamp carries a zone (a naive
        # `astimezone` would read the host's zone, and "is today" is not known here).
        day = None
        with contextlib.suppress(Exception):
            day = _market_day(g.end)
        return GapView(day=day, is_today=None, day_words=None, dated=False)


# ---------------------------------------------------------------------- monitor
class CadenceMonitor:
    """The loop's own rhythm. One per process, written by the loop, read by many.

    ``clock`` is the ``(wall, monotonic)`` pair the engine's own sleep guard reads
    (:data:`tbot.ops.hostclock.HostClock`), so one fake serves a whole test and a
    machine can be put to sleep without sleeping. Thread-safe: the loop thread
    writes, the page's threads read, the wake poll writes one field, and one lock
    covers all of it.
    """

    def __init__(self, config: Mapping[str, object] | None = None, *,
                 clock: Callable[[], tuple[dt.datetime, float]] | None = None,
                 power: PowerReader | None = None) -> None:
        from tbot.ops.hostclock import real_host_clock
        self.th = thresholds(config)
        self._clock = clock or real_host_clock
        self.power = power if power is not None else PowerReader()
        self._lock = threading.Lock()
        self._cycles: deque[_Cycle] = deque(maxlen=_KEEP_CYCLES)
        self._gaps: deque[Gap] = deque(maxlen=_KEEP_GAPS)
        self._prior: dt.datetime | None = None
        self._since_gap: int | None = None
        self._ladder: str | None = None
        self._wake: WakeSeen | None = None
        self._born = self._wall()

    # ----------------------------------------------------------------- clocks
    def _wall(self) -> dt.datetime:
        wall, _ = self._clock()
        if wall.tzinfo is None:
            raise ValueError("the cadence clock must be timezone-aware")
        return wall.astimezone(dt.UTC)

    # ---------------------------------------------------------------- seeding
    def seed(self, prior_cycle: dt.datetime | None,
             recent_gaps: list[Gap] | None = None) -> None:
        """Teach a fresh process what the disk remembers, before its first cycle.

        ``prior_cycle`` is the last cycle instant the previous process wrote
        (``storage.host_gap.last_cycle_instant``): the first :meth:`observe`
        measures against it, so a restart in the middle of a session is a
        recorded gap and not a clean slate. ``recent_gaps`` are closed gaps the
        store already holds, so the page's notice survives the restart. A naive
        instant is refused (and said), never guessed at.
        """
        with self._lock:
            if prior_cycle is not None:
                if prior_cycle.tzinfo is None:
                    _say_once("naive-prior", "the last recorded cycle instant is "
                              "not timezone-aware and was not used")
                else:
                    self._prior = prior_cycle.astimezone(dt.UTC)
            for g in recent_gaps or ():
                self._gaps.append(g)

    def note_wake(self, seen: WakeSeen) -> None:
        """The wake poll saw the host come back. Remembered for the next gap's
        evidence and for the page; the power cache is told to refresh, because the
        lid and the charger are most worth knowing now."""
        with self._lock:
            self._wake = seen
        self.power.invalidate()

    def last_wake(self) -> WakeSeen | None:
        with self._lock:
            return self._wake

    # ----------------------------------------------------------------- writer
    def observe(self, wall: dt.datetime | None = None) -> Gap | None:
        """Record that a cycle is beginning now. Returns the gap it closed, if any.

        Called once per cycle on the loop thread. The gap is judged on its
        in-session part (``market_seconds_between``): a night, a weekend and a
        holiday are not gaps, and a stall that straddles the close is judged on
        the session minutes it cost. Never raises; an unreadable calendar is said
        once and leaves the ladder reading ``unknown``, never ``ok``.
        """
        try:
            now = (self._wall() if wall is None else self._aware(wall))
        except Exception as exc:
            _say_once("clock", f"the clock could not be read ({type(exc).__name__}); "
                      f"cadence is not judged")
            with self._lock:
                self._ladder = None
            return None
        gap: Gap | None = None
        ladder: str | None = OK
        gap_s: float | None = None
        try:
            with self._lock:
                previous = self._cycles[-1].wall if self._cycles else None
                restart = False
                if previous is None and self._prior is not None:
                    previous, restart = self._prior, True
                woke = self._wake
            if previous is not None:
                raw = (now - previous).total_seconds()
                if 0 < raw <= _MAX_GAP_DAYS * 86_400:
                    gap_s = market_seconds_between(previous, now)
                    klass = classify(gap_s, self.th)
                    ladder = klass
                    if klass != OK:
                        slept = (woke.hidden_s if woke is not None
                                 and previous < woke.at <= now + dt.timedelta(seconds=30)
                                 else None)
                        gap = Gap(start=previous, end=now, wall_s=raw,
                                  in_session_s=gap_s, state=klass,
                                  after_restart=restart, slept_s=slept)
            in_session = _in_session(now)
        except Exception as exc:
            _say_once("calendar", f"the exchange calendar could not be read "
                      f"({type(exc).__name__}); cadence is not judged")
            ladder, in_session = None, False
        with self._lock:
            self._cycles.append(_Cycle(now, gap_s, in_session))
            self._prior = None
            if gap is not None:
                self._gaps.append(gap)
                self._since_gap = 0
            elif self._since_gap is not None:
                self._since_gap += 1
            self._ladder = ladder
        return gap

    @staticmethod
    def _aware(wall: dt.datetime) -> dt.datetime:
        if wall.tzinfo is None:
            raise ValueError("a cycle instant must be timezone-aware")
        return wall.astimezone(dt.UTC)

    # ---------------------------------------------------------------- readers
    def ladder_state(self) -> str | None:
        """The class (``ok``/``late``/``act``/``asleep``) of the gap the latest
        cycle start closed. ``None`` before any cycle has begun (nothing has been
        asked) or when it could not be judged. Does not depend on the clock: it is
        fixed at the cycle's start."""
        with self._lock:
            return self._ladder

    def last_cycle(self) -> dt.datetime | None:
        with self._lock:
            return self._cycles[-1].wall if self._cycles else None

    def snapshot(self, now: dt.datetime | None = None, *,
                 open_positions: int | None = None) -> CadenceSnapshot:
        """The page's reading as of ``now`` (default: the monitor's own clock).

        ``open_positions`` is the count the caller knows of, used only to make
        the sentence say what is at stake; it changes no state. Never raises.
        """
        try:
            at = self._wall() if now is None else self._aware(now)
        except Exception:
            at = dt.datetime.now(dt.UTC)
        try:
            return self._snapshot(at, open_positions)
        except Exception as exc:
            _say_once("snapshot", f"the cadence could not be assessed "
                      f"({type(exc).__name__}); the page says so")
            return CadenceSnapshot(
                state=UNKNOWN, in_session=False, cycles_last_30m=0, expected=0,
                longest_gap_s=None, last_cycle_age_s=None, since=None,
                thresholds=self.th, entries_blocked=False,
                message=("the bot's cycle cadence could not be assessed, so this "
                         "page cannot say whether it is running on time"),
                power=self.power.read(), last_gap=None, last_wake=None, at=at)

    def _snapshot(self, at: dt.datetime, open_positions: int | None) -> CadenceSnapshot:
        th = self.th
        with self._lock:
            cycles = list(self._cycles)
            gaps = list(self._gaps)
            since_gap = self._since_gap
            born = self._born
            woke = self._wake
        local = at.astimezone(ET)
        sess = session_for(local.date())
        in_session = sess is not None and sess.contains(at)

        # --- the open gap: the last cycle's age, the only thing that grows while
        # the loop is silent.
        last = cycles[-1].wall if cycles else None
        base = last if last is not None else born
        age = max(0.0, (at - base).total_seconds())
        open_in_session = market_seconds_between(base, at) if age > 0 else 0.0
        if last is None:
            # No cycle has begun in this process. A cold first cycle is slow, so
            # only a silence that no cold start explains is called asleep.
            open_class = ASLEEP if open_in_session >= max(
                th.asleep_after_s, COLD_START_GRACE_S) else OK
        else:
            open_class = classify(open_in_session, th)

        # --- the gap the loop most recently closed, held while it recovers.
        held: Gap | None = None
        if gaps and since_gap is not None and since_gap < RECOVERY_CYCLES:
            held = gaps[-1]
        held_class = held.state if held is not None else OK

        open_dominates = open_class != OK and _RANK[open_class] >= _RANK[held_class]
        worst = open_class if open_dominates else held_class
        state = page_state(worst) if in_session else OUTSIDE
        blocked = in_session and _RANK[worst] >= _RANK[ACT]
        since: dt.datetime | None = None
        if state in (LATE, ASLEEP):
            since = base if (open_dominates or held is None) else held.start

        # --- the 30-minute window.
        floor = at - dt.timedelta(seconds=WINDOW_S)
        recent = [c for c in cycles if c.wall >= floor and c.wall <= at]
        counted = sum(1 for c in recent if c.in_session)
        expected = int(market_seconds_between(floor, at) // th.period_s)
        spans = [c.gap_s for c in recent if c.gap_s is not None]
        spans.append(open_in_session)
        longest = (round(max(spans), 1) if (recent or last is not None) else None)

        notice = None
        if gaps:
            view = _gap_view(gaps[-1], at, sess)
            if view is not None:
                notice = self._gap_json(gaps[-1], view)
        wake_json = None
        if woke is not None and (at - woke.at).total_seconds() <= GAP_NOTICE_S:
            wake_json = {"at": _utc_iso(woke.at), "at_et": _et(woke.at),
                         "hidden_s": round(woke.hidden_s, 1)}

        return CadenceSnapshot(
            state=state, in_session=in_session, cycles_last_30m=counted,
            expected=expected, longest_gap_s=longest,
            last_cycle_age_s=None if last is None else round(age, 1),
            since=since, thresholds=th, entries_blocked=blocked,
            message=self._message(state, blocked, open_dominates, held, age,
                                  last is not None, open_positions),
            power=self.power.read(), last_gap=notice, last_wake=wake_json, at=at)

    @staticmethod
    def _gap_json(g: Gap, view: GapView) -> dict[str, object]:
        prefix = f"{view.day_words}: " if view.day_words else ""
        return {
            "start": _utc_iso(g.start), "end": _utc_iso(g.end),
            "start_et": _et(g.start), "end_et": _et(g.end),
            "wall_s": round(g.wall_s, 1), "in_session_s": round(g.in_session_s, 1),
            "state": page_state(g.state), "entries_blocked": g.entries_blocked,
            "after_restart": g.after_restart,
            "date_et": None if view.day is None else view.day.isoformat(),
            "is_today": view.is_today,
            "day_words": view.day_words,
            "notice": (f"{prefix}{g.message(dated=view.dated)}: exits and entries were "
                       f"not evaluated in that time, and nothing was watching any open "
                       f"position"),
        }

    def _message(self, state: str, blocked: bool, open_dominates: bool,
                 held: Gap | None, age: float, has_cycle: bool,
                 open_positions: int | None) -> str:
        """The plain-words sentence for the banner, or ``""`` when nothing is wrong."""
        if state not in (LATE, ASLEEP):
            return ""
        stake = ("" if not open_positions else
                 f" ({open_positions} open position{'s' if open_positions != 1 else ''})")
        withheld = "; no new entry is proposed until it recovers" if blocked else ""
        if open_dominates or held is None:
            if state == ASLEEP:
                head = (f"the bot has not run a cycle for {span_text(age)}" if has_cycle
                        else f"the bot has run no cycle since this process started "
                             f"{span_text(age)} ago")
                text = (f"{head}; it is not watching the market or any position"
                        f"{stake}{withheld}")
            else:
                text = (f"the bot's last cycle began {span_text(age)} ago against one "
                        f"every {span_text(self.th.period_s)}; it is running late and "
                        f"its reading of the market is that old{stake}{withheld}")
        else:
            # A gap across the close or the night reads "15:58 to 09:31" as one afternoon:
            # each end then carries its day (the page draws this sentence, not the notice,
            # while the state is late or asleep).
            across = _market_day(held.start) != _market_day(held.end)
            began, ended = ((_et_dated(held.start), _et_dated(held.end)) if across
                            else (_et(held.start), _et(held.end)))
            text = (f"the bot ran again at {ended} ET after "
                    f"{span_text(held.in_session_s)} with no cycle "
                    f"({began} to {ended} ET); the market and any "
                    f"open position were not watched in that time{stake}{withheld}")
        power = self.power.read()
        if power.lid == "closed":
            text += "; the lid is closed"
        if power.on_battery:
            text += ("; on battery: a closed lid will put this Mac to sleep"
                     + ("" if power.charge_pct is None else f" ({power.charge_pct}%)"))
        return text


def _in_session(when: dt.datetime) -> bool:
    local = when.astimezone(ET)
    sess = session_for(local.date())
    return sess is not None and sess.contains(when)
