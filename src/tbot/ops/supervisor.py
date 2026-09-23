"""Staying online through failures that were not anticipated.

The rest of the system handles *expected* failure: a dead feed degrades the
capability level, an open circuit stops calling a host, a slow cycle is
truncated. This module handles the other kind, the failure nobody wrote a
branch for. A library raises something new after an upgrade, the Mac sleeps,
the network vanishes mid-request, memory is exhausted, the process is killed.

The design rule is that **no failure is fatal and no failure is silent**. Three
layers, each catching what the one below it cannot:

1. ``Watchdog`` — the loop is alive but stuck. Nothing raises, so no handler
   fires; the heartbeat simply stops advancing. Only an outside observer can
   see this, which is why it is a separate object with its own clock.
2. ``Supervisor`` — the loop raised something unhandled, or the watchdog
   declared it stuck. Restart it, back off so a hard-down dependency is not
   hammered, and keep restarting for as long as the operator wants it running.
3. ``Checkpoint`` — the process is gone entirely. What it knew must survive on
   disk so the replacement resumes rather than starting blind.

Two properties matter more than the mechanics.

**Backoff must be bounded, and it must reset.** Unbounded exponential backoff
means an outage at 09:31 leaves the bot asleep past the close. The cap is one
minute: a failing dependency gets breathing room, and the bot is never more
than a minute from being useful again.

**A restart must not re-enter the market blind.** Restarting is only safe
because the engine reconciles with the venue before its first decision. The
supervisor therefore clears the reconciliation flag on every restart, so a
crash between placing and recording an order cannot become a duplicate
position. Losing money to a duplicate is worse than staying down.
"""

from __future__ import annotations

import contextlib
import datetime as dt
import json
import logging
import os
import random
import tempfile
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path

log = logging.getLogger(__name__)

__all__ = ["Checkpoint", "Restart", "Supervisor", "Watchdog"]


# --------------------------------------------------------------------- watchdog
class Watchdog:
    """Detects a loop that has stopped making progress without raising.

    A hung HTTP read with no timeout, a deadlock, a library spinning on a retry
    of its own: none of these raise, so no exception handler fires. The only
    evidence is that the heartbeat stops advancing, and only something outside
    the loop can notice that.

    ``beat`` is called by the loop each cycle. ``expired`` is asked by the
    supervisor, which is not blocked by whatever the loop is stuck on.

    **A stall leaves a mark that beating cannot rub out.** The observer in
    ``_serve`` beats the watchdog itself once it has declared a stall, so the
    warning fires once rather than every thirty seconds -- and that resets the
    clock and advances ``beats``. Every reading taken afterwards therefore said
    the loop was fine: ``expired()`` false, the cycle counter still climbing.
    ``stalls`` is monotonic for that reason. It is the only evidence that
    survives the reset, and it is what the supervisor reads to name the restart.
    """

    def __init__(self, timeout_s: float = 300.0):
        self.timeout_s = timeout_s
        self._last = time.monotonic()
        self._lock = threading.Lock()
        self.beats = 0
        self.stalls = 0
        """Stall episodes since the process started. Never decremented."""
        self.last_stall_idle_s: float | None = None
        self._stall_open = False

    def beat(self) -> None:
        with self._lock:
            self._last = time.monotonic()
            self.beats += 1
            # Progress ends the episode, so the next expiry counts as a new one.
            # The count of episodes stands.
            self._stall_open = False

    @property
    def idle_s(self) -> float:
        with self._lock:
            return time.monotonic() - self._last

    def expired(self) -> bool:
        """Whether the heartbeat has stopped, latching the fact that it had.

        Counted once per episode rather than once per call: this is asked by the
        watch thread every thirty seconds *and* by every dashboard poll, so
        counting each call would make the number a measure of how often somebody
        looked.
        """
        idle = self.idle_s
        if idle <= self.timeout_s:
            return False
        with self._lock:
            if not self._stall_open:
                self._stall_open = True
                self.stalls += 1
                self.last_stall_idle_s = idle
        return True


# ------------------------------------------------------------------ checkpoint
class Checkpoint:
    """State that survives the process.

    Written atomically. A checkpoint half-written during a crash is worse than
    none, because it looks valid and is not, so the write goes to a temporary
    file in the same directory and is renamed over the target. Rename inside one
    filesystem is atomic, so a reader sees either the whole old file or the
    whole new one.

    A corrupt or unreadable checkpoint is treated as absent. Refusing to start
    because the memory of the last run is damaged would be the resilience layer
    causing the outage it exists to prevent.
    """

    def __init__(self, path: str | Path):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)

    def save(self, state: dict) -> bool:
        """Publish ``state`` atomically; False, never a raise, if it could not.

        **A failed save removes its own temporary file.** It used not to, and
        the likeliest cause of a failed save is a full disk: this runs every
        cycle, so each 60-second cycle left another orphan ``*.tmp`` beside the
        ledger and made the condition that caused the failure worse.
        """
        payload = dict(state)
        payload["saved_at"] = dt.datetime.now(dt.UTC).isoformat()
        tmp: str | None = None
        try:
            fd, tmp = tempfile.mkstemp(dir=self.path.parent, suffix=".tmp")
            with os.fdopen(fd, "w") as fh:
                json.dump(payload, fh, indent=2, default=str)
                fh.flush()
                os.fsync(fh.fileno())
            os.replace(tmp, self.path)
            return True
        except Exception as exc:                       # never fatal
            if tmp is not None:
                with contextlib.suppress(OSError):
                    os.unlink(tmp)
            log.warning("checkpoint save failed: %s", exc)
            return False

    def load(self) -> dict:
        """The last saved state, or ``{}`` if there is none that can be used.

        **Valid JSON is not a checkpoint unless it is an object.** ``save`` only
        ever writes one, but a file holding ``[1]`` used to come back as a list,
        and the boot path's ``prior.get(...)`` raised before the supervisor
        started -- a crash launchd relaunched into, since only the loop rewrites
        the file. Anything but an object is treated as absent, like corruption.
        """
        try:
            if not self.path.exists():
                return {}
            data = json.loads(self.path.read_text())
        except Exception as exc:
            log.warning("checkpoint unreadable, starting fresh: %s", exc)
            return {}
        if not isinstance(data, dict):
            log.warning("checkpoint is a JSON %s, not an object; starting fresh",
                        type(data).__name__)
            return {}
        return data


# ------------------------------------------------------------------ supervisor
@dataclass(frozen=True, slots=True)
class Restart:
    """One restart, kept so the operator can see the pattern."""

    at: dt.datetime
    attempt: int
    reason: str
    backoff_s: float

    def describe(self) -> str:
        return (f"{self.at:%H:%M:%S} restart #{self.attempt} after {self.reason} "
                f"(waited {self.backoff_s:.0f}s)")


@dataclass
class Supervisor:
    """Keeps a callable running through anything it throws.

    ``backoff_cap_s`` defaults to 60. The instinct is to let backoff grow
    without limit, which is right for a batch job and wrong here: an outage at
    the open would leave the bot asleep for hours and the trading day is
    finite. One minute is long enough to stop hammering a dead dependency and
    short enough that recovery is never far away.

    ``max_restarts`` defaults to ``None``, meaning never stop. A trading system
    that gives up at 3 a.m. and is found dead at the open has failed at its one
    job. Set an integer only in tests.
    """

    run: Callable[[], None]
    watchdog: Watchdog | None = None
    on_restart: Callable[[Restart], None] | None = None
    backoff_base_s: float = 1.0
    backoff_cap_s: float = 60.0
    max_restarts: int | None = None
    stable_after_s: float = 300.0
    sleep: Callable[[float], None] = time.sleep
    now: Callable[[], dt.datetime] = lambda: dt.datetime.now(dt.UTC)
    restarts: list[Restart] = field(default_factory=list)
    stop_requested: bool = False

    def request_stop(self) -> None:
        self.stop_requested = True

    def _backoff(self, attempt: int) -> float:
        """Exponential with jitter, capped.

        Jitter matters even for one process: without it every restart hits the
        same upstream at the same offset after an outage, and a source that is
        recovering gets a synchronised burst at exactly the wrong moment.
        """
        raw = min(self.backoff_base_s * (2 ** max(attempt - 1, 0)), self.backoff_cap_s)
        return raw * (0.5 + random.random() * 0.5)

    def _why_it_returned(self, stalls_before: int) -> str:
        """Name a return that nothing raised for.

        "Clean exit" was used for both endings, and they are not the same event.
        A loop asked to come back by the watchdog returns exactly as a loop that
        finished normally does -- `_serve`'s watch thread sets a flag and `run`
        breaks on it -- so the one failure the watchdog exists to catch reached
        `/api/resilience` as `reason: "clean exit"`, beside `stalled: false` and
        a beat counter still climbing, because the watch thread had beaten the
        watchdog on its way out.

        The watchdog is asked here rather than trusted to have been asked: the
        observer is a daemon thread on a thirty-second sleep and may be gone, or
        the loop may have returned before it looked. `expired()` latches, so
        asking is also what records the episode.
        """
        wd = self.watchdog
        if wd is None:
            return "clean exit"
        wd.expired()
        if wd.stalls > stalls_before:
            idle = wd.last_stall_idle_s
            return (f"stall: no heartbeat for "
                    f"{idle if idle is not None else wd.timeout_s:.0f}s")
        return "clean exit"                    # returned without being asked to

    def supervise(self) -> int:
        """Run until stopped. Returns how many restarts it took.

        A run that lasted longer than ``stable_after_s`` resets the backoff:
        the process proved it can stay up, so the next unrelated failure should
        not inherit the delay earned by an earlier bad patch.
        """
        attempt = 0
        while not self.stop_requested:
            started = time.monotonic()
            reason = ""
            stalls_before = self.watchdog.stalls if self.watchdog is not None else 0
            try:
                self.run()
                if self.stop_requested:
                    break
                reason = self._why_it_returned(stalls_before)
            except KeyboardInterrupt:
                log.info("interrupted by operator; not restarting")
                break
            except BaseException as exc:       # deliberately everything
                reason = f"{type(exc).__name__}: {exc}"
                log.exception("supervised loop failed: %s", reason)

            if self.stop_requested:
                break
            if time.monotonic() - started >= self.stable_after_s:
                attempt = 0                    # it had proved itself stable
            attempt += 1
            if self.max_restarts is not None and attempt > self.max_restarts:
                log.error("giving up after %d restarts", attempt - 1)
                break

            wait = self._backoff(attempt)
            record = Restart(at=self.now(), attempt=attempt, reason=reason,
                             backoff_s=wait)
            self.restarts.append(record)
            log.warning("%s", record.describe())
            if self.on_restart is not None:
                try:
                    self.on_restart(record)
                except Exception:              # a hook must not stop recovery
                    log.exception("restart hook failed; continuing anyway")
            self.sleep(wait)
        return len(self.restarts)
